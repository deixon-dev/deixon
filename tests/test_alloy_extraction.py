"""Mechanical Op_ bodies for Alloy skeletons."""

import ast
import textwrap

from deixon_engine.skeleton.extract import extract_class, extract_method, verify

F = {"items": "set Elem", "by_id": "Elem -> lone Elem", "n": "Int"}


def _fn(src):
    return ast.parse(textwrap.dedent(src)).body[0]


def _m(body, args="self, x", name="m"):
    return _fn(f"def {name}({args}):\n{textwrap.indent(textwrap.dedent(body), '    ')}")


def test_set_ops_translate():
    assert extract_method(_m("self.items.append(x)"), F).lines == ["s2.items = s.items + x"]
    assert extract_method(_m("self.items.add(x)"), F).lines == ["s2.items = s.items + x"]
    assert extract_method(_m("self.items.remove(x)"), F).lines == ["s2.items = s.items - x"]
    assert extract_method(_m("self.items.clear()"), F).lines == ["no s2.items"]
    e = extract_method(_m("self.items.pop()"), F)
    assert e.lines == ["some picked: s.items | s2.items = s.items - picked"]
    assert e.params == []
    e = extract_method(_m("self.items.extend(xs)", args="self, xs"), F)
    assert e.lines == ["s2.items = s.items + xs"] and e.params == [("xs", "set Elem")]


def test_map_ops_translate():
    assert extract_method(_m("self.by_id[k] = v", args="self, k, v"), F).lines == [
        "s2.by_id = s.by_id ++ k -> v"]
    assert extract_method(_m("del self.by_id[k]", args="self, k"), F).lines == [
        "s2.by_id = s.by_id - (k <: s.by_id)"]
    assert extract_method(_m("self.by_id.pop(k)", args="self, k"), F).lines == [
        "s2.by_id = s.by_id - (k <: s.by_id)"]
    e = extract_method(_m("self.by_id.setdefault(k, v)", args="self, k, v"), F)
    assert "implies s2.by_id = s.by_id else" in e.lines[0]


def test_empty_resets_translate():
    assert extract_method(_m("self.items = []", args="self"), F).lines == ["no s2.items"]
    assert extract_method(_m("self.items = list()", args="self"), F).lines == ["no s2.items"]
    assert extract_method(_m("self.by_id = {}", args="self"), F).lines == ["no s2.by_id"]
    assert extract_method(_m("self.by_id = dict()", args="self"), F).lines == ["no s2.by_id"]
    assert extract_method(_m("self.items = [x]", args="self"), F) is None


def test_int_assigns_translate():
    assert extract_method(_m("self.n = 0", args="self"), F).lines == ["s2.n = 0"]
    assert extract_method(_m("self.n = x"), F).lines == ["s2.n = x"]
    assert extract_method(_m("self.n = self.n + 1", args="self"), F).lines == ["s2.n = plus[s.n, 1]"]
    assert extract_method(_m("self.n += 1", args="self"), F).lines == ["s2.n = plus[s.n, 1]"]
    assert extract_method(_m("self.n = len(self.items)", args="self"), F).lines == ["s2.n = #(s.items)"]


def test_guards_become_preconditions():
    e = extract_method(_m("if self.n == 0:\n    return\nself.items.append(x)"), F)
    assert e.lines[0] == "(not (s.n = 0))" and e.lines[1] == "s2.items = s.items + x"
    e = extract_method(_m("assert self.n > 0\nself.n -= 1", args="self"), F)
    assert e.lines[0] == "(s.n > 0)"
    e = extract_method(_m("if x not in self.items:\n    raise KeyError(x)\nself.items.remove(x)"), F)
    assert e.lines[0] == "(not (x not in s.items))"
    e = extract_method(_m("if k in self.by_id:\n    return\nself.by_id[k] = v", args="self, k, v"), F)
    assert e.lines[0] == "(not (some k.(s.by_id)))"


def test_pure_bool_is_a_guard_pred():
    e = extract_method(_m("return len(self.items) == 0", args="self"), F)
    assert (e.kind, e.lines) == ("guard", ["#(s.items) = 0"])
    assert extract_method(_m("return self.n", args="self"), F) is None
    assert extract_method(_m("return self.items", args="self"), F) is None


def test_fence_rejects():
    assert extract_method(_m("for x in items:\n    self.items.append(x)"), F) is None
    assert extract_method(_m("self._helper()\nself.items.append(x)"), F) is None
    assert extract_method(_m("self.missing.append(x)"), F) is None
    assert extract_method(_m("self.n = x", args="self, x=0"), F) is None
    assert extract_method(_fn("@deco\ndef m(self, x):\n    self.items.append(x)\n"), F) is None
    assert extract_method(_m("self.items.append(x)\nself.n = x"), F) is None  # x: Elem and Int
    assert extract_method(_m("if self.n:\n    self.items.append(x)\nelse:\n    pass"), F) is None
    assert extract_method(_m("pass", args="self"), F) is None


def test_async_enters_and_awaits_fail():
    tree = ast.parse("class C:\n    async def add(self, x):\n        self.items.append(x)\n"
                     "    async def get(self, x):\n        return await self.fetch(x)\n")
    assert extract_class(tree, "C", F)["add"].kind == "op"
    assert extract_class(tree, "C", F)["get"] is None


def test_logging_and_printing_are_ignored():
    e = extract_method(_m('LOGGER.debug("add %s", x)\nself.items.append(x)'), F)
    assert e.lines == ["s2.items = s.items + x"]
    assert e.dropped == ["line 2: LOGGER.debug(...) call not modelled (touches no modelled state)"]
    e = extract_method(_m('print(x)\nself.items.append(x)'), F)
    assert e.lines == ["s2.items = s.items + x"]
    assert e.dropped == ["line 2: print(...) call not modelled (touches no modelled state)"]
    assert extract_method(_m('self.log(x)\nself.items.append(x)'), F) is None


def test_params_typed_by_use():
    e = extract_method(_m("self.by_id[k] = v\nself.n = m", args="self, k, v, m"), F)
    assert sorted(e.params) == [("k", "Elem"), ("m", "Int"), ("v", "Elem")]
    assert e.touched == {"by_id", "n"}


def test_verify_catches_mismatches():
    tree = ast.parse("class C:\n    def add(self, x):\n        self.items.append(x)\n")
    good = extract_method(tree.body[0].body[0], F)
    assert verify(tree, "C", "add", good) is None
    bad = extract_method(tree.body[0].body[0], F)
    bad.touched.add("nope")
    assert "nope" in verify(tree, "C", "add", bad)
    bad2 = extract_method(tree.body[0].body[0], F)
    bad2.params.append(("ghost", "Elem"))
    assert "ghost" in verify(tree, "C", "add", bad2)
    assert "missing" in verify(tree, "C", "missing", good)


def test_class_level_and_docstrings_ignored():
    tree = ast.parse('class C:\n    """Doc.\"\"\"\n    def add(self, x):\n        """Add."""\n        self.items.append(x)\n')
    assert extract_class(tree, "C", F)["add"].kind == "op"
    assert extract_class(tree, "Nope", F) == {}


def test_generated_skeleton_carries_extracted_bodies_and_solves(tmp_path):
    from deixon_engine.checker.alloy import run_alloy_text
    from deixon_engine.index.python import build_index
    from deixon_engine.skeleton.alloy import generate
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent("""\
        class Bag:
            def __init__(self):
                self.items = []
                self.n = 0

            def add(self, x):
                self.items.append(x)
                self.n += 1

            def clear(self):
                self.items.clear()
                self.n = 0

            def is_empty(self):
                return len(self.items) == 0

            def complex(self, x, f):
                return f(x, self.n)
        """))
    sk = generate(build_index(str(tmp_path)), "pkg.m.Bag", pattern="consistency-coherence")
    assert sk.elements["extracted"] == ["add", "clear"]
    assert sk.elements["guards"] == ["is_empty"]
    assert "pred Op_add[s, s2: State, t: Thread, x: Elem]" in sk.text
    assert "s2.items = s.items + x and s2.n = plus[s.n, 1]" in sk.text
    assert "pred is_empty[s: State]" in sk.text
    assert "TODO semantics: Bag.complex" in sk.text
    assert "some x: Elem | Op_add[s, s2, t, x]" in sk.text
    run = run_alloy_text(sk.text, timeout=120)
    assert run.by_label("Witness").sat is True
