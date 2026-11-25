"""An object confined to one thread. A pinger a thread builds and holds only as a private iterator,
tested or advanced, is not paired with the caller's use of the same public class; look-alikes whose object can
leave the thread still are."""
import ast
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import _advancer_def, _parents, _tested, concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "concurrency" / "confined"


@pytest.fixture(scope="module")
def facts():
    return concurrency_facts(build_index(str(FIX)))


@pytest.fixture(scope="module")
def thread_paired(facts):
    """state -> the functions with an access in a pair that has a thread context on one side."""
    out = {}
    for c in facts.candidates:
        for a, b in c.pairs:
            if "thread:" in a.context + b.context:
                out.setdefault(c.state, set()).update(x.function.rsplit(".", 1)[-1] for x in (a, b))
    return out


@pytest.mark.parametrize("cls", ["KPinger", "DPinger"])
def test_confined_pinger_is_not_paired_with_its_thread(thread_paired, cls):
    assert f"conf.pinger.{cls}.last" not in thread_paired


@pytest.mark.parametrize("cls", ["LeakPinger", "SelfPinger", "PubPinger", "CopyPinger", "PokePinger", "LoopPinger",
                                 "KeptPinger"])
def test_look_alikes_that_can_leave_the_thread_still_pair(thread_paired, cls):
    assert "__iter__" in thread_paired.get(f"conf.pinger.{cls}.last", set())


def test_shape_keeps_its_caller_pairs_with_a_sharing_question(facts):
    # a user who shares one KPinger between threads still races: the caller's own pairs stay
    c = next(c for c in facts.candidates if c.state == "conf.pinger.KPinger.last")
    assert c.pairs and all(a.context == b.context == "caller" for a, b in c.pairs)
    assert c.depends_on_sharing


def _load(src: str):
    tree = ast.parse(src)
    parent = _parents(tree)
    return next(n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "_it"), parent


@pytest.mark.parametrize("src", ["if self._it:\n    pass", "while self._it is not None:\n    pass",
                                 "x = 1 if not self._it else 2", "if a and self._it:\n    pass",
                                 "y = self._it is None"])
def test_truth_uses(src):
    assert _tested(*_load(src))


@pytest.mark.parametrize("src", ["x = self._it", "x = a or self._it", "f(self._it)", "self._it.send(1)",
                                 "y = self._it == None", "return [self._it]"])
def test_uses_that_are_not_truth_tests(src):
    assert not _tested(*_load(src if not src.startswith("return") else "def f():\n    " + src))


def test_advancer_defs():
    ok = ["def f(it):\n    return it.next()", "def f(it):\n    return it.__next__()", "def f(it):\n    return next(it)"]
    bad = ["def f(it):\n    return it", "def f(it, d):\n    return next(it, d)", "def f(it):\n    keep(it)\n    return next(it)",
           "def f(it):\n    return other.next()", "def f(it):\n    return next(it, None)"]
    assert all(_advancer_def(ast.parse(s).body[0]) for s in ok)
    assert not any(_advancer_def(ast.parse(s).body[0]) for s in bad)
