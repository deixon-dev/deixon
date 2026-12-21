"""The extern seam check pairs Lean decls with C functions and gates mismatches."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"
ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()


def _doc(*externs):
    return {"lean_trust": {"extern": list(externs)}}


def _ext(decl, sym, arity, params, result, kind="standard", backend="all", inst=False):
    return {"decl": decl, "sym": sym, "kind": kind, "backend": backend, "lean_arity": arity,
            "lean_params": params, "lean_result": result, "has_instances": inst}


NAT = "CONST(Nat)"


def test_ok_pair_and_gate_passes(tmp_path):
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text("lean_obj_res good(b_lean_obj_arg n) { return n; }\n")
    rep = check(_doc(_ext("M.good", "good", 1, [NAT], NAT)), [tmp_path / "c"])
    assert [r["decl"] for r in rep["ok"]] == ["M.good"]
    assert gate(rep) == []


def test_arity_and_type_mismatches_fail_the_gate(tmp_path):
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text(
        "lean_obj_res arity(b_lean_obj_arg a) { return a; }\n"
        "int typed(b_lean_obj_arg a) { return 0; }\n")
    rep = check(_doc(_ext("M.ar", "arity", 2, [NAT, NAT], NAT),
                      _ext("M.ty", "typed", 1, [NAT], NAT)), [tmp_path / "c"])
    by_decl = {m["decl"]: m for m in rep["mismatch"]}
    assert "arity: lean 2 vs C 1" in by_decl["M.ar"]["problems"][0]
    assert any("return: lean obj vs C int" in p for p in by_decl["M.ty"]["problems"])
    assert len(gate(rep)) == 2


def test_missing_dup_and_unpaired_c(tmp_path):
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text(
        "int dup(int x) { return x; }\nint dup(int x) { return x; }\nint unused(int x) { return x; }\n")
    rep = check(_doc(_ext("M.m", "missing", 0, [], NAT)), [tmp_path / "c"])
    assert [u["decl"] for u in rep["unpaired_lean"]] == ["M.m"]
    assert [d["sym"] for d in rep["dup_c"]] == ["dup"]
    assert "unused" in rep["unpaired_c"]
    assert len(gate(rep)) == 2


def test_overloads_and_cross_file_statics_are_not_dups(tmp_path):
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "o.cpp").write_text("int over(int x) { return x; }\nint over(int x, int y) { return x; }\n")
    (tmp_path / "a" / "h.c").write_text("static int h(int x) { return x; }\n")
    (tmp_path / "b" / "h.c").write_text("static int h(int x) { return x + 1; }\n")
    rep = check(_doc(), [tmp_path / "a", tmp_path / "b"])
    assert rep["dup_c"] == [] and rep["overloads"] == ["over"] and gate(rep) == []


def test_needs_human_kinds_do_not_fail(tmp_path):
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text("int x(int y) { return y; }\n")
    rep = check(_doc(_ext("M.a", None, 0, [], NAT, kind="adhoc"),
                      _ext("M.b", "x", 1, [NAT], NAT, backend="llvm"),
                      _ext("M.c", "x", 1, [NAT], NAT, inst=True)), [tmp_path / "c"])
    assert len(rep["needs_human"]) == 3 and gate(rep) == []


def test_unparseable_c_is_counted_never_silent(tmp_path):
    from deixon_engine.review.lean_seam import check
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text(
        "int var(int x, ...) { return x; }\n"
        "int fp(void (*cb)(int)) { return 0; }\n"
        "int kr(x) int x; { return x; }\n"
        "int call(int x) { return x; }\n"
        "int user(int x) { return call(x); }\n")
    rep = check(_doc(), [tmp_path / "c"])
    assert sorted(u["reason"] for u in rep["unsupported_c"]) == [
        "K&R definition", "function pointer", "variadic"]
    assert "call" not in [u["name"] for u in rep["unsupported_c"]]
    assert sorted(rep["unpaired_c"]) == ["call", "user"]


def test_fixture_good_bad_missing_dup():
    from conftest import lean_facts_doc
    from deixon_engine.review.lean_seam import check, gate
    rep = check(lean_facts_doc(FIX), [FIX / "c"])
    assert [r["decl"] for r in rep["ok"]] == ["Confirm.goodExt"]
    assert [(m["decl"], m["problems"]) for m in rep["mismatch"]] == [
        ("Confirm.arityExt", ["arity: lean 2 vs C 1"])]
    assert [u["decl"] for u in rep["unpaired_lean"]] == ["Confirm.missingExt"]
    assert len(gate(rep)) == 3


def test_gradeless_or_externless_doc_refuses():
    import pytest

    from deixon_engine.review.lean_seam import SeamRefused, check
    for bad in ({}, {"lean_trust": {}}, {"lean_trust": {"extern": None}}):
        with pytest.raises(SeamRefused, match="closed extern list"):
            check(bad, [])
    with pytest.raises(SeamRefused, match="facts document"):
        check(None, [])


def test_weak_shaped_doc_refuses_as_weak():
    import pytest

    from deixon_engine.index.lean_text import emit_tree
    from deixon_engine.review.lean_seam import SeamRefused, check
    stripped = emit_tree({"A.lean": "def f : Nat := 1\n"})
    del stripped["provenance"]
    for bad in (stripped, {"lean_trust": {"grade": "weak", "extern": []}},
                {"lean_trust": {"extern_spotted": []}}):
        with pytest.raises(SeamRefused, match="weak grade"):
            check(bad, [])


def test_a_declaration_with_no_return_type_is_counted_not_a_crash(tmp_path):
    """A real header holds lines the single-line signature regex half-matches (a macro body, a prefix that
    is only whitespace). Reaching the seam on a real tree is what made this reachable, so it is pinned."""
    from deixon_engine.review.lean_seam import check, gate
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.h").write_text(
        "lean_obj_res good(b_lean_obj_arg n) { return n; }\n"
        # the shape that crashed on Lean's own include/lean/lean.h: a call, not a declaration
        "    atomic_store_explicit((_Atomic(int)*)(&(o)->m_rc), rc, memory_order_seq_cst);\n")
    rep = check(_doc(_ext("M.good", "good", 1, [NAT], NAT)), [tmp_path / "c"])
    assert [r["decl"] for r in rep["ok"]] == ["M.good"]
    assert any("no readable return type" in s for s in rep["suspicious"]), rep["suspicious"]
    assert gate(rep) == []


# ---------------------------------------------------------------- mutation rows and replay

MUTATIONS = {
    "arity-check-dropped": (
        "review/lean_seam.py",
        '    if len(c["params"]) != extern["lean_arity"]:\n'
        '        problems.append(f"arity: lean {extern[\'lean_arity\']} vs C {len(c[\'params\'])}")',
        '    if False:  # mutation: the arity check is dropped, a binary lean decl against a unary C stub conforms\n'
        '        problems.append(f"arity: lean {extern[\'lean_arity\']} vs C {len(c[\'params\'])}")',
        "test_fixture_good_bad_missing_dup",
    ),
    "unpaired-extern-dropped": (
        "review/lean_seam.py",
        '        if sym is None or sym not in by_sym:\n'
        '            unpaired_lean.append({"decl": decl, "sym": sym})\n'
        '            continue',
        '        if sym is None or sym not in by_sym:\n'
        '            continue  # mutation: an unpaired lean extern is silently dropped, never gated',
        "test_missing_dup_and_unpaired_c",
    ),
    "duplicate-check-dropped": (
        "review/lean_seam.py",
        '        for g in groups.values():\n'
        '            if len(g) > 1:\n'
        '                dup_c.append({"sym": s, "at": [f"{x[\'file\']}:{x[\'line\']}" for x in g]})',
        '        for g in groups.values():\n'
        '            if False:  # mutation: the duplicate definition check is dropped\n'
        '                dup_c.append({"sym": s, "at": [f"{x[\'file\']}:{x[\'line\']}" for x in g]})',
        "test_missing_dup_and_unpaired_c",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"arity-check-dropped", "unpaired-extern-dropped", "duplicate-check-dropped"}
    assert len(MUTATIONS) == 3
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
