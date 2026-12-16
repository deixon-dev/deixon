"""The Go extractor (``tools/go-extract/``) emits the raw layer and ``go_inputs`` builds facts from it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import deixon_engine.index.go as G
from deixon_engine.facts.contract import dumps, loads
from deixon_engine.index.go import GoError, extract, go_inputs, helper

FIX = Path(__file__).parent / "fixtures" / "go"
ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def binary():
    return helper()


@pytest.fixture(scope="module")
def locks():
    return extract(FIX / "locks")


@pytest.fixture(scope="module")
def starts():
    return extract(FIX / "starts")


@pytest.fixture(scope="module")
def races():
    return extract(FIX / "races")


def by_q(raw):
    return {f["q"]: f for f in raw["functions"]}


def test_q_names_classes_and_calls(locks):
    fns = by_q(locks)
    assert sorted(fns) == ["Counter.Get", "Counter.Inc", "Run", "UnsafeInc"]
    assert fns["Counter.Inc"]["class"] == "Counter" and fns["Run"]["class"] == ""
    assert [c["name"] for c in locks["classes"]] == ["Counter"]
    assert [f["name"] for f in locks["classes"][0]["fields"]] == ["mu", "n"]
    run = [c for c in fns["Run"]["calls"] if c["status"] == "proj"]
    assert sorted(t for c in run for t in c["targets"]) == ["Counter.Inc", "Counter.Inc"]


def test_lock_spans_cover_the_critical_sections(locks):
    fns = by_q(locks)
    inc = fns["Counter.Inc"]
    assert [(a["lock"], a["line"], a["end"]) for a in inc["acquires"]] == [("mutex:Counter.mu", 17, 19)]
    assert {tuple(sorted(a["held"])) for a in inc["accesses"] if a["state"] == "Counter.n"} == \
        {("mutex:Counter.mu",)}
    get = fns["Counter.Get"]
    assert [(a["lock"], a["line"], a["end"]) for a in get["acquires"]] == [("mutex:Counter.mu", 23, 26)]
    assert fns["UnsafeInc"]["acquires"] == []


def test_go_statements_start_threads_and_literals_get_own_functions(starts):
    lits = [q for q in by_q(starts) if "$func@" in q]
    assert [(s["kind"], s["function"], s["targets"]) for s in starts["starts"]] == [
        ("thread", "Launch", ["Add"]), ("thread", "Launch", lits)]
    lits = [q for q in by_q(starts) if "$func@" in q]
    assert len(lits) == 1 and by_q(starts)[lits[0]]["kind"] == "lambda"


def test_cross_package_calls_and_state_resolve():
    raw = extract(FIX / "xpkg")
    fns = by_q(raw)
    assert sorted(fns) == ["Run", "sub.Bump"]
    targets = [t for c in fns["Run"]["calls"] if c["status"] == "proj" for t in c["targets"]]
    assert targets == ["sub.Bump", "sub.Bump"]
    assert [a["state"] for a in fns["sub.Bump"]["accesses"]] == ["sub.Shared", "sub.Shared"]
    inp = go_inputs(FIX / "xpkg")
    assert "sub.Shared" in {c.state for c in inp.facts.candidates}


def test_locals_never_become_global_item_states(tmp_path):
    root = tmp_path / "t"
    root.mkdir()
    (root / "go.mod").write_text("module example.com/t\n\ngo 1.22\n")
    (root / "m.go").write_text("package main\n\nfunc f() int {\n\tret := map[string]int{}\n\tret[\"a\"] = 1\n\treturn ret[\"a\"]\n}\n\n"
                               "func g() int {\n\tret := map[string]int{}\n\tret[\"b\"] = 2\n\treturn ret[\"b\"]\n}\n")
    raw = extract(root)
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert "ret" not in states and not [s for s in states if s == "ret[...]"]


def test_map_elements_are_item_states(races):
    fns = by_q(races)
    acc = [(a["state"], a["rw"], a["via"]) for a in fns["Remember"]["accesses"]]
    assert ("seen", "read", "item") in acc and ("seen", "write", "item") in acc


def test_inputs_pair_the_race_and_spare_the_locked_counter():
    inp = go_inputs(FIX / "races")
    assert inp.language == "go"
    states = {c.state for c in inp.facts.candidates}
    assert "count" in states
    assert any(lim.startswith("v0: ") for lim in inp.facts.limits)
    assert {c.id.split(":")[0] for c in inp.facts.contexts} >= {"thread", "caller"}
    locked = go_inputs(FIX / "locks")
    assert "Counter.n" not in {c.state for c in locked.facts.candidates}


def test_inputs_round_trip_with_stable_bytes():
    inp = go_inputs(FIX / "starts")
    assert loads(dumps(inp)).facts.candidates == inp.facts.candidates
    assert dumps(loads(dumps(inp))) == dumps(inp)


def test_rows_are_sorted_by_line(locks):
    for f in locks["functions"]:
        assert [c["line"] for c in f["calls"]] == sorted(c["line"] for c in f["calls"])
        assert [(a["line"], a["state"]) for a in f["accesses"]] == \
            sorted((a["line"], a["state"]) for a in f["accesses"])


def test_extract_twice_is_byte_identical(binary, tmp_path):
    a = subprocess.run([str(binary), str(FIX / "locks")], capture_output=True, text=True, timeout=300)
    b = subprocess.run([str(binary), str(FIX / "locks")], capture_output=True, text=True, timeout=300)
    assert a.returncode == 0 and a.stdout == b.stdout
    assert extract(FIX / "locks") == extract(FIX / "locks")


def test_exclusions_leave_out_vendor_testdata_dotdirs_and_test_files(tmp_path):
    root = tmp_path / "t"
    (root / "vendor" / "x").mkdir(parents=True)
    (root / "vendor" / "x" / "v.go").write_text("package x\n")
    (root / "testdata").mkdir()
    (root / "testdata" / "d.go").write_text("package x\n")
    (root / ".hid").mkdir()
    (root / ".hid" / "h.go").write_text("package x\n")
    (root / "go.mod").write_text("module example.com/t\n\ngo 1.22\n")
    (root / "main.go").write_text("package main\nfunc main() {}\n")
    (root / "main_test.go").write_text("package main\n")
    paths = sorted(f["path"] for f in extract(root)["files"])
    assert paths == ["main.go"]


def test_a_module_less_tree_loads_in_gopath_mode(tmp_path):
    root = tmp_path / "t"
    (root / "sub").mkdir(parents=True)
    (root / "main.go").write_text("package main\n\nvar count int\n\nfunc Bump() {\n\tcount++\n}\n")
    (root / "sub" / "pkg.go").write_text("package sub\n\nfunc Add() int {\n\treturn 1\n}\n")
    raw = extract(root)
    assert {f["path"] for f in raw["files"]} == {"main.go", "sub/pkg.go"}
    assert all(f["error"] is None for f in raw["files"])
    assert sorted(f["q"] for f in raw["functions"]) == ["Bump", "sub.Add"]


def test_an_unparsable_file_is_an_error_row_not_a_crash():
    raw = extract(FIX / "badparse")
    by_path = {f["path"]: f for f in raw["files"]}
    assert by_path["bad.go"]["error"] and not by_path["good.go"]["error"]
    assert "Ok" in by_q(raw)


def test_sf_go_extract_overrides_the_binary(binary, tmp_path, monkeypatch):
    other = tmp_path / "custom-extract"
    shutil.copy2(binary, other)
    monkeypatch.setenv("DX_GO_EXTRACT", str(other))
    assert extract(FIX / "starts") == extract(FIX / "starts", other)


def test_no_toolchain_refuses_with_goerror(binary, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("DEIXON_GO", raising=False)
    with pytest.raises(GoError):
        extract(FIX / "starts", binary)


def test_go_probe_refuses_without_a_toolchain(tmp_path, monkeypatch):
    from deixon_engine.checker.process import BackendUnavailable, go
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("DEIXON_GO", raising=False)
    with pytest.raises(BackendUnavailable):
        go()


def test_nested_modules_load_and_pair_across_the_boundary():
    """Every go.mod loads; a race pair split across two modules
    shares one qualified state (the path index bridges type universes)."""
    raw = extract(FIX / "multimod")
    assert {f["path"]: f["error"] for f in raw["files"]} == {"root.go": None, "sub/sub.go": None}
    assert "module_errors" not in raw
    fns = by_q(raw)
    assert sorted(fns) == ["Hit", "Run", "sub.Bump", "sub.Get"]
    assert {a["state"] for a in fns["Hit"]["accesses"]} == {"sub.Global"}
    assert {a["state"] for a in fns["sub.Bump"]["accesses"]} == {"sub.Global"}
    inp = go_inputs(FIX / "multimod")
    assert "sub.Global" in {c.state for c in inp.facts.candidates}


def test_same_named_globals_in_two_packages_never_pair():
    """Package-level composites key package-qualified, so two
    packages' same-named maps are two states, not one."""
    raw = extract(FIX / "twovar")
    fns = by_q(raw)
    assert {a["state"] for a in fns["a.Put"]["accesses"]} == {"a.Cache"}
    assert {a["state"] for a in fns["b.Put"]["accesses"]} == {"b.Cache"}


def test_receiver_paths_pair_across_methods_on_the_parent():
    """Receiver-rooted paths key by receiver TYPE, and a
    write dirties its direct base: Fail/Succ (and the closure) meet on
    Stats.Counts with writes."""
    raw = extract(FIX / "recvalias")
    fns = by_q(raw)
    writes = {q: {a["state"] for a in f["accesses"] if a["rw"] == "write"} for q, f in fns.items()}
    assert writes["Stats.Succ"] == {"Stats.Counts", "Stats.Counts.Ok"}
    assert writes["Stats.Fail"] == {"Stats.Counts", "Stats.Counts.Fail"}
    lits = [q for q in fns if "$func@" in q]
    assert len(lits) == 1 and writes[lits[0]] == {"Stats.Counts", "Stats.Counts.Ok"}
    inp = go_inputs(FIX / "recvalias")
    assert "Stats.Counts" in {c.state for c in inp.facts.candidates}


def test_a_nested_module_that_fails_is_named_not_silent(tmp_path):
    """A nested module whose load fails outright is named in
    module_errors, its files carry the error, and the rest still loads."""
    root = tmp_path / "tree"
    shutil.copytree(FIX / "twovar", root)
    bad = root / "bad"
    bad.mkdir()
    (bad / "go.mod").write_text("this is not a go.mod\n")
    (bad / "bad.go").write_text("package bad\n\nfunc Bad() {}\n")
    raw = extract(root)
    assert [m["module"] for m in raw.get("module_errors", [])] == ["bad"]
    by_path = {f["path"]: f["error"] for f in raw["files"]}
    assert by_path["bad/bad.go"].startswith("module bad failed to load")
    assert by_path["a/a.go"] is None and by_path["b/b.go"] is None
    assert "a.Put" in by_q(raw) and "bad.Bad" not in by_q(raw)


def test_the_locks_fixture_yields_fact_rows(locks):
    """The per-language fixture is not empty: at least one fact row comes out of it."""
    assert locks["functions"], "the Go fixture yielded no function fact rows"
    assert locks["classes"], "the Go fixture yielded no class fact rows"


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "fixture-emptied-of-its-facts": (
        "index/go.py",
        '    return go_cache.cached_raw(root, tool=tool, runtime=binary, argv=[str(tool), str(root)], timeout=timeout,\n                               err=GoError, missing_msg=f"the Go extractor is not built: {tool} is missing",\n                               failed_msg="the Go extractor failed")\n',
        '    raw = go_cache.cached_raw(root, tool=tool, runtime=binary, argv=[str(tool), str(root)], timeout=timeout,\n                              err=GoError, missing_msg=f"the Go extractor is not built: {tool} is missing",\n                              failed_msg="the Go extractor failed")\n    return {**raw, "functions": [], "classes": [], "starts": []}   # mutation: the fixture\'s facts are emptied\n',
        "test_the_locks_fixture_yields_fact_rows",
    ),
    "unparseable-file-raised-as-fatal": (
        "index/go.py",
        '    return go_cache.cached_raw(root, tool=tool, runtime=binary, argv=[str(tool), str(root)], timeout=timeout,\n                               err=GoError, missing_msg=f"the Go extractor is not built: {tool} is missing",\n                               failed_msg="the Go extractor failed")\n',
        '    raw = go_cache.cached_raw(root, tool=tool, runtime=binary, argv=[str(tool), str(root)], timeout=timeout,\n                              err=GoError, missing_msg=f"the Go extractor is not built: {tool} is missing",\n                              failed_msg="the Go extractor failed")\n    if any(f.get("error") for f in raw.get("files", [])):\n        raise GoError(next(f["error"] for f in raw["files"] if f.get("error")))\n    return raw\n',
        "test_an_unparsable_file_is_an_error_row_not_a_crash",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"fixture-emptied-of-its-facts", "unparseable-file-raised-as-fatal"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
