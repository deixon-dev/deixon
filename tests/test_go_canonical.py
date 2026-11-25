"""The guard's canonical form for Go bodies (shared token machine)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.guard import go_canonical as gc
from deixon_engine.index.go import go_inputs

FIX = Path(__file__).parent / "fixtures" / "go" / "confirm"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


def _body(text: str) -> gc.GoBody:
    return gc.GoBody("m", tuple(gc._func_body(gc.tokens(text))))


def test_tokenizer_reads_go():
    toks = gc.tokens('x := `raw\nstr` // comment\nch <- 1')
    assert ("lit", "`raw\nstr`") in toks and ("op", "<-") in toks
    assert not any("comment" in t for _, t in toks)
    assert ("op", ";") in toks                      # newline insertion after 1


def test_newlines_split_statements_parens_do_not():
    two = _body("func f() {\na := 1\nb := 2\n}")
    assert len(gc.statements(two.tokens)) == 2
    one = _body("func f() {\ng(x,\ny)\n}")
    assert len(gc.statements(one.tokens)) == 1


def test_canon_id_is_rename_invariant_and_shape_sensitive():
    a = _body("func Add(n int) int { total := n + 1; return total }")
    b = _body("func Add(x int) int { total := x + 1; return total }")
    c = _body("func Add(n int) int { total := n + 2; return total }")
    assert gc.canon_id(a) == gc.canon_id(b)
    assert gc.canon_id(a, shape=False) != gc.canon_id(c, shape=False)
    assert gc.canon_id(a, shape=True) == gc.canon_id(c, shape=True)
    assert gc.canon_id(a, keep_attrs={"total"}) != gc.canon_id(b, keep_attrs={"other"})


def test_signatures_read_go_assigns_and_kinds():
    b = _body("func f() { x := 1\nif x > 0 { y = x } }")
    sig = gc.statement_signature_multiset(b)
    assert ("expr", (), ("x",)) in sig and any(k == "if" for k, _, _ in sig)
    kept = gc.statement_signature_multiset(b, keep_attrs={"y"})
    assert ("expr", (), ("*",)) in kept and ("if", (), ("y",)) in kept


def test_callees_resolve_by_tail():
    b = _body("func f() { Add(1); Nope(2) }")
    assert gc.callees(b, {"pkg.Add", "other.Add", "solo.Nope"}) == {"solo.Nope"}


def test_function_bodies_cover_methods_and_literals():
    bodies = gc.function_bodies(FIX, go_inputs(FIX).index)
    assert "Add" in bodies and "Run$func@16:5" in bodies
    assert gc.canon_id(bodies["Add"]) == gc.canon_id(bodies["Bump"])


def test_nested_literal_body_starts_at_its_func(tmp_path):
    import shutil

    root = tmp_path / "tree"
    root.mkdir()
    shutil.copy(FIX / "go.mod", root / "go.mod")
    (root / "m.go").write_text('package confirm\n\nfunc F() {\n\tM := map[string]func() int{"k": func() int { return 7 }}\n\t_ = M\n}\n')
    bodies = gc.function_bodies(root, go_inputs(root).index)
    lits = [q for q in bodies if "$func@" in q]
    assert len(lits) == 1
    solo = gc.GoBody("s", tuple(gc._func_body(gc.tokens("func() int { return 7 }"))))
    assert gc.canon_id(bodies[lits[0]]) == gc.canon_id(solo)


def test_broken_spans_yield_empty_bodies_never_crash():
    assert gc._func_body(gc.tokens("func broken(((")) == []
    assert gc.canon_id(gc.GoBody("m", ())) == gc.canon_id(gc.GoBody("n", ()))
