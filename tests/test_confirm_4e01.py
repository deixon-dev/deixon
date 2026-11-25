"""Confirm side: the sharing question asked about one object when the race's state is
class-level or external.

A transport's ``Channel._queue_cache`` is a class attribute (one dict for every Channel), and the filesystem
transport's Channels share a directory (external state). confirm_counterexample's contexts check still said
"depends on: Is one `...Channel` object used by several threads at once?", but the race needs no shared object:
separate Channel objects on separate threads race on the class's dict or the directory. Now, when every variable
the race needs is class-level, module-level or external, the contexts check passes on that ground, the question
is not a dependency, and the assumption says the threads may use separate objects.

The package is written here and never imported: confirm.py reads it with ast. TLC runs for real.
"""

import re

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CORE = '''"""Class-level and external-state transport shapes. Never imported or run."""

import os
import shutil


class Chan:
    _cache = {}

    def __init__(self, d):
        self.d = d
        self._own = {}

    def bind(self, q, v):
        self._cache[q] = v

    def delete(self, q):
        self._cache.pop(q, None)

    def bind_own(self, q, v):
        self._own[q] = v

    def delete_own(self, q):
        self._own.pop(q, None)

    def put(self, name):
        shutil.move(name, os.path.join(self.d, name))

    def get(self, name):
        os.remove(name)


class Counter:
    def __init__(self):
        self._value = 0

    def inc(self):
        self._value += 1

    def reset(self):
        self._value = 0


class Pool:
    _n = Counter()

    def open(self):
        self._n.inc()

    def close(self):
        self._n.reset()


class Shadow:
    _cache = {}

    def reset(self):
        self._cache = {}

    def bind(self, q, v):
        self._cache[q] = v

    def delete(self, q):
        self._cache.pop(q, None)
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Unfinished\n"


def scheduled(name, variables, init, actions, order, pcs, types_of):
    """A spec whose one behaviour runs ``order`` (thread names), each thread's actions in turn (as in
    tests/test_confirm_0e07.py)."""
    decl = "".join(f"    \\* {tag}\n    {v},\n" for v, tag in variables)
    names = [v for v, _ in variables] + ["sched", "pc"]
    acts, nxt = [], []
    for act, at, frm, body in actions:
        acts.append(f"""\\* @at shapp/core.py: {at}
{act}(t) == sched /= <<>> /\\ Head(sched) = t /\\ pc[t] = "{frm}" /\\ sched' = Tail(sched) {body}
""")
        nxt.append(f"(\\E t \\in Threads : {act}(t))")
    pc_init = "(" + " @@ ".join(f'"{t}" :> "{p}"' for t, p in pcs.items()) + ")"
    labels = sorted({frm for _, _, frm, _ in actions} | {x for *_, body in actions for x in re.findall(r'"(\w+)"', body)})
    types = [f"{v} \\in {types_of[v]}" for v, _ in variables]
    return f"""---- MODULE {name} ----
EXTENDS Naturals, Sequences, TLC, FiniteSets

VARIABLES
{decl}    \\* @ghost
    sched,
    pc

Threads == {{{", ".join(f'"{t}"' for t in pcs)}}}

vars == <<{", ".join(names)}>>

Init == /\\ sched = <<{", ".join(f'"{t}"' for t in order)}>>
        /\\ pc = {pc_init}
{"".join(f"        /{chr(92)} {i}{chr(10)}" for i in init)}
{"".join(acts)}
Next == {" \\/ ".join(nxt)}

Spec == Init /\\ [][Next]_vars

TypeOK == /\\ Len(sched) <= {len(order)} /\\ \\A i \\in 1..Len(sched) : sched[i] \\in Threads
          /\\ pc \\in [Threads -> {{{", ".join(f'"{x}"' for x in labels)}}}]
{"".join(f"          /{chr(92)} {x}{chr(10)}" for x in types)}
Unfinished == sched /= <<>>
====
"""


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "shapp"
    (root / "shapp" / ".deixon").mkdir(parents=True)
    (root / "shapp" / "__init__.py").write_text("")
    (root / "shapp" / "core.py").write_text(CORE)
    # a test module builds its own Counter (as a transport's unit tests build an AtomicCounter):
    # not a construction by the library
    (root / "shapp" / "test_core.py").write_text("from shapp.core import Counter\n\n\n"
                                                  "def test_counter():\n    Counter().inc()\n")
    return root


def _confirm(app, name, tag, bind_at, delete_at, answers=None):
    """Thread a binds twice around thread b's delete; the variable is the dict both write."""
    index = build_index(app)
    facts = concurrency_facts(index)
    text = scheduled(
        name, [("n", tag)], ["n = 0"],
        [("Bind", bind_at, "bind", "/\\ n' = n + 1 /\\ pc' = [pc EXCEPT ![t] = \"bind2\"]"),
         ("Bind2", bind_at, "bind2", "/\\ n' = n + 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"]"),
         ("Delete", delete_at, "delete", "/\\ n' = 0 /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
        ["a", "b", "a"], {"a": "bind", "b": "delete"}, {"n": "0..3"})
    d = app / "shapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("shapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime="cpython-gil",
                                  facts=facts, answers=answers)


def _contexts(c):
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts"]


def _sharing_deps(c):
    return [d for d in c.depends_on if "sharing:" in d]


def test_a_class_attribute_race_does_not_depend_on_one_object(app):
    c = _confirm(app, "ClsCache", "@code shapp.core.Chan._cache",
                 "self._cache[q] = v within Chan.bind", "self._cache.pop(q, None) within Chan.delete")
    ctx = _contexts(c)
    assert ctx and all(ch.status == "pass" and ch.detail.get("scope") == "shared" for ch in ctx), \
        [(ch.status, ch.reason) for ch in ctx]
    assert "class attribute shapp.core.Chan._cache" in ctx[0].reason and "shapp/core.py:8" in ctx[0].reason
    assert not _sharing_deps(c), c.depends_on
    assert not any("one shared object" in a or "unanswered sharing question" in a for a in c.assumptions)
    assert any("may use separate objects" in a for a in c.assumptions), c.assumptions
    # an answer that one Chan is NOT shared does not refute a race on the class's dict
    no = _confirm(app, "ClsCache", "@code shapp.core.Chan._cache", "self._cache[q] = v within Chan.bind",
                  "self._cache.pop(q, None) within Chan.delete", answers={"shapp.core.Chan": {"shared": False}})
    assert all(ch.status == "pass" for ch in _contexts(no)) and no.verdict == c.verdict, no.verdict
    # control: the same answer refutes the per-object race
    own = _confirm(app, "OwnCache", "@code shapp.core.Chan._own", "self._own[q] = v within Chan.bind_own",
                   "self._own.pop(q, None) within Chan.delete_own", answers={"shapp.core.Chan": {"shared": False}})
    assert own.verdict == "refuted", own.verdict


def test_external_state_race_does_not_depend_on_one_object(app):
    c = _confirm(app, "ExtDir", "@external shutil.move os.remove",
                 "shutil.move(name, os.path.join(self.d, name)) within Chan.put", "os.remove(name) within Chan.get")
    ctx = _contexts(c)
    assert ctx and all(ch.status == "pass" and "n (external state)" in ch.reason for ch in ctx), \
        [(ch.status, ch.reason) for ch in ctx]
    assert not _sharing_deps(c), c.depends_on


def test_an_instance_attribute_race_still_asks_about_one_object(app):
    # control: self._own is set in __init__, one dict per object: the question applies
    c = _confirm(app, "OwnCache", "@code shapp.core.Chan._own",
                 "self._own[q] = v within Chan.bind_own", "self._own.pop(q, None) within Chan.delete_own")
    ctx = _contexts(c)
    assert ctx and all(ch.status == "depends" for ch in ctx), [(ch.status, ch.reason) for ch in ctx]
    assert _sharing_deps(c) == ["Is one `shapp.core.Chan` object used by several threads at once? "
                                "[sharing:shapp.core.Chan]"], c.depends_on


def test_a_class_attribute_rebound_on_an_object_is_per_object(app):
    # control: Shadow.reset assigns self._cache, after which the object has its own dict
    c = _confirm(app, "Shadowed", "@code shapp.core.Shadow._cache",
                 "self._cache[q] = v within Shadow.bind", "self._cache.pop(q, None) within Shadow.delete")
    ctx = _contexts(c)
    assert ctx and all(ch.status == "depends" for ch in ctx), [(ch.status, ch.reason) for ch in ctx]
    assert _sharing_deps(c), c.depends_on


def test_an_object_held_only_in_a_class_attribute_is_shared(app):
    # gcpubsub ``Channel._n_channels = AtomicCounter()``: the counter's ``_value`` is one for every Channel
    c = _confirm(app, "ClsCounter", "@code shapp.core.Counter._value",
                 "self._value += 1 within Counter.inc", "self._value = 0 within Counter.reset")
    ctx = _contexts(c)
    assert ctx and all(ch.status == "pass" and ch.detail.get("scope") == "shared" for ch in ctx), \
        [(ch.status, ch.reason) for ch in ctx]
    assert "shapp.core.Counter is constructed only at shapp/core.py:45 (the class body of Pool)" in ctx[0].reason, \
        ctx[0].reason
    assert not _sharing_deps(c), c.depends_on
