"""Confirm matches ``self.response`` to the attribute, not the method.

When ``Application.response`` is both a handler method (whose write is
``_finished``) and an instance attribute (written by tuple unpacking at wsgi.py:130);
confirm resolved the spec's tag to the method and never matched the unpacking
write, a mismatch on a real race. The attribute member now coexists with the
method, the facts record the unpacked write, and the tag maps to the attribute.
"""

import textwrap
from pathlib import Path

from deixon_engine.confirm import _Code, _map_variable
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.tla.text import read_module

APP = """\
class Application:
    def getRequestResponse(self, environ):
        return object(), object()

    def __call__(self, environ):
        self.request, self.response = self.getRequestResponse(environ)
        return self.response

    def response(self, event):
        self._finished = True
        return True
"""

SPEC = """---- MODULE Resp ----
EXTENDS Naturals

VARIABLES
    \\* @code pkg.m.Application.response
    resp,
    pc
====
"""


def _pkg(tmp_path: Path):
    root = tmp_path / "r114"
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(textwrap.dedent(APP))
    return root


def test_attribute_member_coexists_with_the_method(tmp_path):
    index = build_index(_pkg(tmp_path))
    assert index.symbols["pkg.m.Application.response"].kind == "method"
    member = index.members().get("pkg.m.Application.response")
    assert member is not None and member.kind == "attribute"


def test_facts_record_the_unpacked_attribute_write(tmp_path):
    index = build_index(_pkg(tmp_path))
    facts = concurrency_facts(index)
    accs = [(a["rw"], a["state"]) for a in facts.functions["pkg.m.Application.__call__"]["accesses"]]
    assert ("write", "pkg.m.Application.response") in accs
    assert ("read", "pkg.m.Application.response") in accs


def test_tag_maps_to_the_attribute(tmp_path):
    index = build_index(_pkg(tmp_path))
    code = _Code(index, concurrency_facts(index))
    m = _map_variable(code, read_module(SPEC), "resp")
    assert m.problem is None, m.problem
    assert [a for _, a in m.attrs] == ["response"]
    assert "pkg.m.Application.response" in m.states


def test_control_a_pure_method_tag_stays_coarse(tmp_path):
    index = build_index(_pkg(tmp_path))
    code = _Code(index, concurrency_facts(index))
    spec = SPEC.replace("pkg.m.Application.response", "pkg.m.Application.getRequestResponse")
    m = _map_variable(code, read_module(spec), "resp")
    assert not m.attrs and m.functions == {"pkg.m.Application.getRequestResponse"}
