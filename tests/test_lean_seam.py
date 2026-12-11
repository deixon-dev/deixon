"""The extern seam check pairs Lean decls with C functions and gates mismatches."""

from __future__ import annotations

from pathlib import Path

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"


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
