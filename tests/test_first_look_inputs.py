"""First-look inputs: empty, syntax-error, dedupe, polyglot and temporal-boundary classes.

Every input class must reach a report instead of an exception. An empty tree has no files to find
anything in, so every finding list is empty and the coverage map is empty. A syntax-error file is
reported as unparseable -- named with its line and error in the coverage summary and the depth
counts -- and the rest of the first look still runs. A shared spec/cfg pair visited under two bundles
is emitted once with both bundles folded into the one entry (dedupe), and a polyglot tree takes the
layout precedence java > go > python (here pom.xml + go.mod + Python: Java wins). The temporal
boundary classes that decide a confirmation verdict (one vs two worker contexts, a lock before vs
after the write, GIL vs free-threaded, unknown runtime) are replayed in
tests/test_temporal_replay.py against tests/test_confirm.py.

The ``MUTATIONS`` rows at the bottom are the rule-12 half: each patches one anchor in a copy of the
engine (the anchor is asserted to match the shipped source exactly once) and runs the one named test
in a subprocess. ``test_mutations_replay`` drives every row and runs an unpatched control first.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from deixon_engine.survey.coverage import UNPARSED
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

# a file ``ast.parse`` rejects even after the index's Python 2 rewrite
SYNTAX_ERROR_SOURCE = "def tally(:\n    return 1\n"


def test_empty_tree_reports_no_findings_and_does_not_raise(tmp_path):
    """A ``tmp_path`` with nothing in it: no findings, no raise, and the report says there are 0 modules."""
    assert list(tmp_path.iterdir()) == []
    out = first_look(tmp_path, "empty", policy=Policy(depth_slices=1, checker_seconds=0))
    sections = out["sections"]
    assert sections["1_bugs"] == []
    assert sections["2_model_level_findings"] == []
    assert sections["4_coverage_map"] == []
    summary = sections["4_coverage_summary"]
    assert summary["files"] == 0 and summary["unparsed"] == 0
    assert summary["unparsed_files"] == []
    assert out["depth"]["checked"] == []
    assert out["depth"]["parse"]["files"] == 0
    assert "0 modules" in out["scope"]


def test_syntax_error_tree_is_reported_unparsed_and_not_fatal(tmp_path):
    """A tree with a syntax-error ``.py``: reported as unparseable, no findings, no raise."""
    root = tmp_path / "syntax"
    root.mkdir()
    (root / "tally.py").write_text(SYNTAX_ERROR_SOURCE)
    out = first_look(root, "syntax", policy=Policy(depth_slices=1, checker_seconds=0))
    sections = out["sections"]
    assert sections["1_bugs"] == []
    assert sections["2_model_level_findings"] == []
    summary = sections["4_coverage_summary"]
    assert summary["files"] == 1 and summary["unparsed"] == 1
    assert len(summary["unparsed_files"]) == 1
    assert summary["unparsed_files"][0].startswith("tally.py:1 ")
    assert "1 of 1 file(s) could not be parsed" in summary["note"]
    rows = sections["4_coverage_map"]
    assert [r["state"] for r in rows] == [UNPARSED]
    row = rows[0]
    assert row["bundle"] == "tally" and row["file"] == "tally.py"
    assert row["parse_error"].startswith("line 1: ")
    assert row["unparsed_files"] == ["tally.py"]
    depth = out["depth"]
    assert depth["parse"]["unparsed"] == 1
    assert "outside every depth check" in depth["parse"]["depth_note"]
    assert "1 of them unparsed" in out["scope"]


def test_shared_spec_pair_is_deduplicated_across_bundles(tmp_path, monkeypatch):
    """One .deixon spec pair visited under two bundles is emitted once with both bundles folded in."""
    from types import SimpleNamespace

    from deixon_engine.survey import report as flr

    root = tmp_path / "dedupe"
    root.mkdir()
    mod = ("import threading\n\n\nclass {name}:\n    def __init__(self):\n"
           "        self._lock = threading.Lock()\n        self.val = 0\n")
    (root / "a.py").write_text(mod.format(name="A"))
    (root / "b.py").write_text(mod.format(name="B"))
    d = root / ".deixon"
    d.mkdir()
    (d / "Sh.tla").write_text(
        "---- MODULE Sh ----\nEXTENDS Integers\nVARIABLE x\nInit == x = 0\nNext == x' = x + 1\n"
        "Spec == Init /\\ [][Next]_x\nTypeOK == x \\in Nat\n====\n")
    (d / "Sh.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    calls = []

    def fake_check(index, bundle, spec, cfg, profile, timeout=None):
        calls.append(bundle)
        return SimpleNamespace(outcome="clean", violated=None, subject="Sh", strength=lambda: "spec",
                               falsified={"TypeOK": "m1"}, unrefuted=()), object(), []

    monkeypatch.setattr(flr, "check_module_spec", fake_check)
    monkeypatch.setattr(flr, "run_warnings", lambda run, mod, cfg: [])
    out = first_look(root, "dedupe", policy=Policy(depth_slices=2, checker_seconds=600))
    assert len(calls) == 1, calls
    checked = out["depth"]["checked"]
    assert len(checked) == 1, checked
    assert sorted(checked[0]["bundle"]) == ["a", "b"], checked[0]


def test_polyglot_tree_uses_layout_precedence_java_over_go_over_python(tmp_path):
    """A tree carrying Java, Go and Python takes the Java branch (precedence java > go > python)."""
    root = tmp_path / "poly"
    root.mkdir()
    (root / "pom.xml").write_text("<project/>\n")
    (root / "go.mod").write_text("module example.com/x\n\ngo 1.22\n")
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text("x = 1\n")
    (root / "A.java").write_text("package p; class A { int n; void f() { n += 1; } }\n")
    out = first_look(root, "poly", policy=Policy(depth_slices=0, checker_seconds=0))
    assert "1 Java file(s)" in out["scope"], out["scope"]
    bundles = {r["bundle"] for r in out["sections"]["4_coverage_map"]}
    assert bundles and "pkg" not in bundles and "m" not in bundles, bundles


# ------------------------------------------------------------------ rule 12: mutation rows and replay

MUTATIONS = {
    "empty-tree-fatal": (
        "index/python.py",
        "    srcs = _source_roots(root)\n",
        "    srcs = _source_roots(root)\n"
        "    if not any(f for s in srcs for f in _walk(s)):\n"
        '        raise RuntimeError("no python files in tree")\n',
        "test_empty_tree_reports_no_findings_and_does_not_raise",
    ),
    "syntax-error-tree-fatal": (
        "index/python.py",
        "            if p2 is None:\n"
        '                b.sites.append(Site("unparsed-file", module, dotted, rel, getattr(exc, "lineno", 0) or 0, "",\n'
        '                                    str(getattr(exc, "msg", exc))))\n'
        '                b.trees[rel] = ast.parse("")\n'
        "                continue\n",
        "            if p2 is None:\n"
        "                raise\n",
        "test_syntax_error_tree_is_reported_unparsed_and_not_fatal",
    ),
    "dedupe-shared-spec-doubled": (
        "survey/report.py",
        "            if pair in seen_pairs:\n",
        "            if False:\n",
        "test_shared_spec_pair_is_deduplicated_across_bundles",
    ),
    "polyglot-python-before-java": (
        "survey/report.py",
        "    java = is_java_tree(root)\n"
        "    go = not java and is_go_tree(root)\n"
        "    node = not java and not go and is_node_tree(root)\n",
        "    java = False\n"
        "    go = False\n"
        "    node = False\n",
        "test_polyglot_tree_uses_layout_precedence_java_over_go_over_python",
    ),
}


def test_mutations_are_input_class_rows_with_unique_anchors():
    """One row per input class, the named row present, and each anchor matches shipped source once."""
    assert set(MUTATIONS) == {"empty-tree-fatal", "syntax-error-tree-fatal",
                              "dedupe-shared-spec-doubled", "polyglot-python-before-java"}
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


def _pytest(selection: str, mutant: Path) -> subprocess.CompletedProcess:
    """Named test(s) of this file, in a subprocess importing the engine from ``mutant`` and never the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", selection, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    errors = [ln.strip() for ln in lines
              if ln.startswith("E ") and ("Error" in ln or "assert " in ln)]
    if errors:
        return errors[-1]
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row fails the test it names; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
