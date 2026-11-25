"""Container reads are recorded as accesses.

A subscript load (``d[k]``), ``d.get(k)``, the read half of ``d[k] += 1`` and of ``pop``,
and iteration (``for``/comprehension over a container or a values()/items()/keys() view)
read the container. Before this, only subscript stores and mutator calls were recorded,
so check-then-act across ``d[k]`` and iteration-vs-mutation (an ``outstanding`` map, say)
were invisible. Nothing is imported or run.
"""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

PKG = '''\
import threading


class WQ:
    def __init__(self):
        self.tasks = {}
        self.tasks_lock = threading.Lock()

    def submit(self, tid, fut):
        with self.tasks_lock:
            self.tasks[tid] = fut

    def outstanding(self):
        n = 0
        for fut in self.tasks.values():
            if not fut.done():
                n += 1
        return n

    def fetch(self, tid):
        return self.tasks[tid]

    def get(self, tid):
        return self.tasks.get(tid)

    def bump(self, tid):
        self.tasks[tid] += 1

    def drop(self, tid):
        return self.tasks.pop(tid)

    def names(self):
        return [t.name for t in self.tasks]
'''

TASKS = "pkg.wq.WQ.tasks"


@pytest.fixture(scope="module")
def facts(tmp_path_factory):
    root = tmp_path_factory.mktemp("r133l1")
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "wq.py").write_text(textwrap.dedent(PKG))
    return concurrency_facts(build_index(root))


def _accs(facts, func):
    return [a for a in facts.functions[func]["accesses"] if a["state"] == TASKS]


def test_subscript_load_is_an_item_read(facts):
    accs = _accs(facts, "pkg.wq.WQ.fetch")
    assert [(a["rw"], a["via"]) for a in accs].count(("read", "item")) == 1


def test_get_is_an_item_read(facts):
    accs = _accs(facts, "pkg.wq.WQ.get")
    assert ("read", "item") in [(a["rw"], a["via"]) for a in accs]


def test_for_over_values_is_an_iter_read(facts):
    vias = [(a["rw"], a["via"]) for a in _accs(facts, "pkg.wq.WQ.outstanding")]
    assert ("read", "iter") in vias
    assert ("read", "attribute") in vias      # the base read stays: the walk is unchanged


def test_comprehension_over_container_is_an_iter_read(facts):
    vias = [(a["rw"], a["via"]) for a in _accs(facts, "pkg.wq.WQ.names")]
    assert ("read", "iter") in vias


def test_augassign_subscript_reads_then_writes(facts):
    rws = [(a["rw"], a["via"]) for a in _accs(facts, "pkg.wq.WQ.bump")]
    assert ("read", "item") in rws and ("write", "item") in rws


def test_pop_reads_and_writes(facts):
    rws = [(a["rw"], a["via"]) for a in _accs(facts, "pkg.wq.WQ.drop")]
    assert ("read", "item") in rws and ("write", "pop") in rws


def test_store_is_unchanged(facts):
    rws = [(a["rw"], a["via"]) for a in _accs(facts, "pkg.wq.WQ.submit")]
    assert rws.count(("write", "item")) == 1
    assert not [r for r in rws if r[0] == "read" and r[1] == "item"]


PKG_LOCKED = '''\
import threading


class WQ:
    def __init__(self):
        self.tasks = {}
        self.tasks_lock = threading.Lock()

    def submit(self, tid, fut):
        with self.tasks_lock:
            self.tasks[tid] = fut

    def outstanding(self):
        n = 0
        with self.tasks_lock:
            for fut in self.tasks.values():
                if not fut.done():
                    n += 1
        return n
'''


def _cand_state(facts):
    return {c.state: c for c in facts.candidates}


PKG_CC = '''\
import threading


class WQ:
    def __init__(self):
        self.tasks = {}
        self.tasks_lock = threading.Lock()

    def submit(self, tid, fut):
        with self.tasks_lock:
            self.tasks[tid] = fut

    def outstanding(self):
        n = 0
        for fut in self.tasks.values():
            if not fut.done():
                n += 1
        return n
'''


def _facts_of(tmp_path, src):
    root = tmp_path / "cc"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "wq.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(root))


def test_unlocked_iteration_vs_write_is_a_caller_caller_candidate(tmp_path):
    facts = _facts_of(tmp_path, PKG_CC)
    c = _cand_state(facts).get(TASKS)
    assert c is not None and c.kind == "caller-caller"
    fns = {a.function for p in c.pairs for a in p}
    assert {"pkg.wq.WQ.outstanding", "pkg.wq.WQ.submit"} <= fns
    # iteration spans switch points: reachable, although no single-access window switches
    assert c.gil == "reachable" and "spans switch points" in c.gil_note


def test_locked_iteration_is_no_candidate(tmp_path):
    root = tmp_path / "locked"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "wq.py").write_text(textwrap.dedent(PKG_LOCKED))
    facts = concurrency_facts(build_index(root))
    assert TASKS not in _cand_state(facts)


PKG_CB = '''\
class Memo:
    def __init__(self):
        self.memo = {}

    def run(self, fut):
        fut.add_done_callback(self._done)

    def _done(self, fut):
        key = fut.tag
        old = self.memo.get(key)
        self.memo[key] = (old or 0) + 1
'''

PKG_ONESHOT = '''\
import atexit


class Once:
    def __init__(self):
        self.memo = {}
        atexit.register(self._cleanup)

    def _cleanup(self):
        old = self.memo.get("k")
        self.memo["k"] = (old or 0) + 1
'''


def test_same_callback_rmw_pairs_when_reentrant(tmp_path):
    facts = _facts_of(tmp_path, PKG_CB)
    c = _cand_state(facts).get("pkg.wq.Memo.memo")
    assert c is not None and c.kind == "cross-context"
    assert c.depends_on_sharing and c.question
    assert any("runs twice at once" in n for n in c.notes)


def test_same_callback_rmw_does_not_pair_when_one_shot(tmp_path):
    facts = _facts_of(tmp_path, PKG_ONESHOT)
    assert "pkg.wq.Once.memo" not in _cand_state(facts)


PKG_ELEM = '''\
import threading


class DFK:
    def __init__(self):
        self.tasks = {}
        self.lock = threading.Lock()

    def submit(self, tid):
        rec = {"status": "new"}
        self.tasks[tid] = rec
        self.launch(rec)

    def poll(self, tid):
        rec = self.tasks[tid]
        self.launch(rec)

    def launch(self, rec):
        if rec["status"] == "new":
            with self.lock:
                rec["status"] = "run"
'''

PKG_ELEM_MIXED = '''\
import threading


class DFK:
    def __init__(self):
        self.tasks = {}
        self.lock = threading.Lock()

    def submit(self, tid):
        rec = {"status": "new"}
        self.tasks[tid] = rec
        self.launch(rec)

    def fresh(self):
        self.launch({})

    def launch(self, rec):
        if rec["status"] == "new":
            with self.lock:
                rec["status"] = "run"
'''

PKG_ELEM_KEYS = '''\
import threading


class DFK:
    def __init__(self):
        self.tasks = {}
        self.lock = threading.Lock()

    def sweep(self):
        for tid in self.tasks:
            self.touch(tid)

    def touch(self, tid):
        self.seen.add(tid)
'''

ELEM = "pkg.wq.DFK.tasks[]"


def test_param_bound_to_elements_pairs_on_elem_state(tmp_path):
    facts = _facts_of(tmp_path, PKG_ELEM)
    c = _cand_state(facts).get(ELEM)
    assert c is not None and c.kind == "caller-read-then-write"
    assert {a.function for p in c.pairs for a in p} == {"pkg.wq.DFK.launch"}


def test_disagreeing_site_voids_the_bind(tmp_path):
    facts = _facts_of(tmp_path, PKG_ELEM_MIXED)
    assert ELEM not in _cand_state(facts)


def test_keys_never_bind_elements(tmp_path):
    facts = _facts_of(tmp_path, PKG_ELEM_KEYS)
    assert ELEM not in _cand_state(facts)
    assert "pkg.wq.DFK.tasks" not in _cand_state(facts)


PKG_PROP = '''\
import threading


class Base:
    def __init__(self):
        self._tasks = {}
        self.tasks_lock = threading.Lock()

    @property
    def tasks(self):
        return self._tasks


class WQ(Base):
    def submit(self, tid, fut):
        with self.tasks_lock:
            self.tasks[tid] = fut

    def outstanding(self):
        n = 0
        for fut in self.tasks.values():
            if not fut.done():
                n += 1
        return n
'''

PKG_PROP_SETTER = '''\
import threading


class WQ:
    def __init__(self):
        self._tasks = {}

    @property
    def tasks(self):
        return self._tasks

    @tasks.setter
    def tasks(self, v):
        self._tasks = v

    def submit(self, tid, fut):
        self.tasks[tid] = fut

    def outstanding(self):
        return len(self.tasks)
'''


def test_property_for_backing_attr_is_state(tmp_path):
    facts = _facts_of(tmp_path, PKG_PROP)
    c = _cand_state(facts).get("pkg.wq.Base._tasks")
    assert c is not None and c.kind == "caller-caller"
    fns = {a.function for p in c.pairs for a in p}
    assert {"pkg.wq.WQ.outstanding", "pkg.wq.WQ.submit"} <= fns


def test_property_with_setter_stays_skipped(tmp_path):
    facts = _facts_of(tmp_path, PKG_PROP_SETTER)
    assert "pkg.wq.WQ._tasks" not in _cand_state(facts)


PKG_SAMPLE = '''\
class Busy:
    def __init__(self):
        self.tasks = {}

    def a(self, k, v):
        self.tasks[k] = v

    def b(self, k, v):
        self.tasks[k] = v

    def c(self, k, v):
        self.tasks[k] = v

    def zzz(self):
        return len(self.tasks)
'''


def test_iter_pair_survives_sampling(tmp_path):
    # six same-module write pairs plus the iteration conflict: the iteration side (alphabetically
    # last) survives the caller-pairs sample of six because mutating during iteration raises
    src = PKG_SAMPLE.replace("return len(self.tasks)",
                             "n = 0\n        for v in self.tasks.values():\n            n += 1\n        return n")
    facts = _facts_of(tmp_path, src)
    c = _cand_state(facts).get("pkg.wq.Busy.tasks")
    assert c is not None and c.caller_caller
    assert "pkg.wq.Busy.zzz" in {a.function for p in (c.caller_pairs or []) for a in p}
