"""Mutator calls on subscript receivers record the container write."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = """\
class C:
    def __init__(self):
        self.d = {}
        self.items = []

    def sub_add(self, k, v):
        self.d[k].add(v)

    def sub_pop(self, k):
        return self.d.pop(k)

    def direct(self, v):
        self.items.append(v)

    def nested(self, k1, k2, v):
        self.d[k1][k2].add(v)
"""


def _accs(tmp_path, fn):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(CODE))
    facts = concurrency_facts(build_index(str(tmp_path)))
    return [(a.get("state"), a.get("rw")) for a in facts.functions[fn].get("accesses", [])]


def test_subscript_receiver_mutator_writes_the_container(tmp_path):
    accs = _accs(tmp_path, "pkg.m.C.sub_add")
    assert ("pkg.m.C.d", "write") in accs


def test_nested_subscript_unwraps_to_the_container(tmp_path):
    accs = _accs(tmp_path, "pkg.m.C.nested")
    assert ("pkg.m.C.d", "write") in accs


def test_direct_mutators_unchanged(tmp_path):
    assert ("pkg.m.C.items", "write") in _accs(tmp_path, "pkg.m.C.direct")
    assert ("pkg.m.C.d", "write") in _accs(tmp_path, "pkg.m.C.sub_pop")
