"""Static concurrency facts (src/deixon_engine/index/concurrency.py): writes through container
elements, explicit and try-lock locksets, context-free entry locksets, and caller-vs-caller race
candidates.

Every fixture is a small synthetic package written to a temporary directory; nothing is imported
or run.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

ELEMENTS = '''
import collections
import threading


class Msg:
    def __init__(self, mid):
        self.mid = mid
        self.state = 0


class Other:
    def __init__(self):
        self.state = 0


class Store:
    def __init__(self):
        self._lock = threading.Lock()
        self._msgs = collections.OrderedDict()
        self._q = collections.deque()
        self._mixed = {}
        self._keys = {}
        self._maybe = {}
        self._unk = {}

    def start(self):
        threading.Thread(target=self._loop).start()

    def add(self, mid):
        message = Msg(mid)
        self._msgs[message.mid] = message
        self._q.append(Msg(mid))

    def reset(self):
        for m in self._msgs.values():
            m.state = 1                                   # ELEM-VALUES

    def one(self, k):
        m = self._msgs[k]
        m.state = 2                                       # ELEM-INDEX

    def pairs(self):
        for k, m in self._msgs.items():
            m.state = 3                                   # ELEM-ITEMS

    def popped(self, k):
        self._msgs.pop(k).state = 4                       # ELEM-POP

    def _loop(self):
        for m in self._q:
            m.state = 5                                   # ELEM-DEQUE
        self._q.popleft().state = 6                       # ELEM-POPLEFT

    def mixed_add(self, k):
        self._mixed[k] = Msg(k)
        self._mixed[k + 1] = Other()

    def mixed(self):
        for m in self._mixed.values():
            m.state = 7                                   # ELEM-MIXED

    def maybe_add(self, k):
        self._maybe[k] = Msg(k)
        self._maybe[k + 1] = None

    def maybe(self):
        for m in self._maybe.values():
            m.state = 9                                   # ELEM-MAYBE

    def unk_add(self, k, v):
        self._unk[k] = Msg(k)
        self._unk[k + 1] = v                              # a value of unknown class

    def unk(self):
        for m in self._unk.values():
            m.state = 10                                  # ELEM-UNKNOWN

    def keys_add(self, k):
        self._keys[k] = Msg(k)

    def keys(self):
        for k in self._keys:
            k.state = 8                                   # ELEM-KEYS
'''

LOCKS = '''
import threading
import time


class Pump:
    def __init__(self):
        self._lock = threading.Lock()
        self._other = threading.Lock()
        self.cur = None
        self.pos = 0
        self.go = True

    def start(self):
        threading.Thread(target=self._write).start()

    def _write(self):
        self._lock.acquire()
        while self.cur:
            try:
                n = self.send()
            except ValueError:
                self._lock.release()
                return 1
            if n == 0:
                self._lock.release()
                return 2
            self.pos += n                                 # HELD-AFTER-EARLY-RELEASE
        self._lock.release()
        self.cur = None                                   # NOT-HELD-AFTER-RELEASE
        return 0

    def send(self):
        return 1

    def fin(self):
        self._lock.acquire()
        try:
            self.pos = 1                                  # HELD-IN-TRY
        finally:
            self._lock.release()
        self.pos = 2                                      # NOT-HELD-AFTER-FINALLY

    def trylock(self):
        with self._other:
            if self._lock.acquire(False):
                self.cur = 1                              # HELD-IN-TRYLOCK
                self._lock.release()
            else:
                self.cur = 2                              # NOT-HELD-IN-TRYLOCK-ELSE

    def trylock_return(self):
        if not self._lock.acquire(blocking=False):
            self.cur = 3                                  # NOT-HELD-BEFORE-RETURN
            return
        self.cur = 4                                      # HELD-AFTER-NEGATED-TRYLOCK
        self._lock.release()

    def dropped(self):
        self._lock.acquire(False)
        self.cur = 5                                      # NOT-HELD-DROPPED-TRYLOCK

    def loop_reacquire(self):
        self._lock.acquire()
        while self.go:
            self.pos = 6                                  # HELD-LOOP-REACQUIRE
            self._lock.release()
            time.sleep(0)
            self._lock.acquire()
        self._lock.release()

    def loop_release(self):
        self._lock.acquire()
        for _ in range(3):
            self.pos = 7                                  # NOT-HELD-LOOP-RELEASE
            self._lock.release()
'''

ENTRY = '''
import threading


class Box:
    def __init__(self):
        self._lock = threading.Lock()
        self.items = []
        self.count = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        with self._lock:
            self._push(1)

    def put(self, x):
        with self._lock:
            self._push(x)

    def _push(self, x):
        self.items.append(x)                              # ENTRY-HELPER
        self._deeper()

    def _deeper(self):
        self.count += 1                                   # ENTRY-DEEPER

    def loose(self):
        self._half()

    def locked(self):
        with self._lock:
            self._half()

    def _half(self):
        self.count = 0                                    # ENTRY-HALF

    def helper(self):
        self.count = 2                                    # ENTRY-PUBLIC
'''

CALLERS = '''
import threading


class Gen:
    def __init__(self):
        self._lock = threading.Lock()
        self._last = 0
        self.name = ""
        self.mode = 0
        self.safe = 0
        self.seen = 0
        self.ticks = 0

    def start(self):
        threading.Thread(target=self._net).start()

    def _net(self):
        return self.seen + self._last

    def _next(self):
        n = self._last + 1                                # CC-RMW: read, a call, then the write
        self._note(n)
        self._last = n
        self.seen = self._last
        return self._last

    def _note(self, n):
        return n

    def tick_a(self):
        self.ticks += 1                                   # CC-ATOMIC: no switch point under the GIL

    def tick_b(self):
        self.ticks += 2

    def publish(self):
        return self._next()

    def subscribe(self):
        return self._next()

    def set_a(self):
        self.mode = 1                                     # CC-WRITER-A

    def set_b(self):
        self.mode = 2                                     # CC-WRITER-B

    def rename(self, n):
        self.name = n                                     # CC-SINGLE

    def guarded_a(self):
        with self._lock:
            self.safe = 1

    def guarded_b(self):
        with self._lock:
            self.safe = 2
'''


def line_of(text: str, tag: str) -> int:
    return next(i for i, l in enumerate(textwrap.dedent(text).splitlines(), 1) if tag in l)


@pytest.fixture(scope="module")
def facts(tmp_path_factory):
    root = tmp_path_factory.mktemp("conc_fix")
    pkg = root / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    for name, src in (("elements", ELEMENTS), ("locks", LOCKS), ("entry", ENTRY), ("callers", CALLERS)):
        (pkg / f"{name}.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(root))


def writes_at(facts, func, line):
    return [a for a in facts.functions[func]["accesses"] if a["rw"] == "write" and a["line"] == line]


def cand(facts, state):
    return next((c for c in facts.candidates if c.state == state), None)


# ----------------------------------------------------------------------------- container elements

@pytest.mark.parametrize("func,tag", [
    ("reset", "ELEM-VALUES"), ("one", "ELEM-INDEX"), ("pairs", "ELEM-ITEMS"), ("popped", "ELEM-POP"),
    ("_loop", "ELEM-DEQUE"), ("_loop", "ELEM-POPLEFT"),
])
def test_a_write_through_a_container_element_is_attributed_to_the_element_class(facts, func, tag):
    ws = writes_at(facts, f"pkg.elements.Store.{func}", line_of(ELEMENTS, tag))
    assert [w["state"] for w in ws if w["state"].endswith(".state")] == ["pkg.elements.Msg.state"]


def test_stores_that_disagree_leave_the_element_unknown(facts):
    assert writes_at(facts, "pkg.elements.Store.mixed", line_of(ELEMENTS, "ELEM-MIXED")) == []
    assert writes_at(facts, "pkg.elements.Store.maybe", line_of(ELEMENTS, "ELEM-MAYBE")) == []   # Msg or None
    assert writes_at(facts, "pkg.elements.Store.unk", line_of(ELEMENTS, "ELEM-UNKNOWN")) == []   # Msg or ?


def test_iterating_a_mapping_yields_its_keys_not_its_values(facts):
    assert writes_at(facts, "pkg.elements.Store.keys", line_of(ELEMENTS, "ELEM-KEYS")) == []


def test_element_writes_from_two_contexts_form_a_candidate(facts):
    c = cand(facts, "pkg.elements.Msg.state")
    assert c is not None and c.kind == "cross-context"
    assert any(a.function == "pkg.elements.Store._loop" for p in c.pairs for a in p)


# ----------------------------------------------------------------------------- explicit locks

LOCK = "pkg.locks.Pump._lock"


@pytest.mark.parametrize("func,tag,held", [
    ("_write", "HELD-AFTER-EARLY-RELEASE", True),
    ("_write", "NOT-HELD-AFTER-RELEASE", False),
    ("fin", "HELD-IN-TRY", True),
    ("fin", "NOT-HELD-AFTER-FINALLY", False),
    ("trylock", "HELD-IN-TRYLOCK", True),
    ("trylock", "NOT-HELD-IN-TRYLOCK-ELSE", False),
    ("trylock_return", "NOT-HELD-BEFORE-RETURN", False),
    ("trylock_return", "HELD-AFTER-NEGATED-TRYLOCK", True),
    ("dropped", "NOT-HELD-DROPPED-TRYLOCK", False),
    ("loop_reacquire", "HELD-LOOP-REACQUIRE", True),
    ("loop_release", "NOT-HELD-LOOP-RELEASE", False),
])
def test_explicit_acquire_release_and_try_locks(facts, func, tag, held):
    q, line = f"pkg.locks.Pump.{func}", line_of(LOCKS, tag)
    ws = writes_at(facts, q, line)
    assert ws, (func, tag)
    assert all((LOCK in w["locks"]) is held for w in ws), ws
    assert (LOCK in facts.locks_at(q, line)) is held            # the per-line query agrees with the walk


def test_a_release_on_a_path_that_returns_does_not_end_the_lock_for_the_rest(facts):
    c = cand(facts, "pkg.locks.Pump.pos")
    w = [a for a in c.accesses if a.function == "pkg.locks.Pump._write" and a.rw == "write"]
    assert w and all(LOCK in a.locks for a in w)


def test_try_lock_acquisitions_are_marked(facts):
    acq = facts.acquisitions("pkg.locks.Pump.trylock")
    assert ("pkg.locks.Pump._other", line_of(LOCKS, "def trylock(self)") + 1, frozenset(), False) in acq
    tries = [a for a in acq if a[0] == LOCK]
    assert len(tries) == 1 and tries[0][3] is True and tries[0][2] == frozenset({"pkg.locks.Pump._other"})
    assert [a[3] for a in facts.acquisitions("pkg.locks.Pump.trylock_return")] == [True]
    assert [a[3] for a in facts.acquisitions("pkg.locks.Pump.fin")] == [False]
    detail = facts.functions["pkg.locks.Pump.trylock"]["acquires"]
    assert {(d["lock"], d["try"]) for d in detail} == {("pkg.locks.Pump._other", False), (LOCK, True)}


# ----------------------------------------------------------------------------- entry locksets

BOX = "pkg.entry.Box._lock"


def test_a_helper_always_called_under_a_lock_holds_it_on_entry(facts):
    assert facts.entry_locks("pkg.entry.Box._push") == frozenset({BOX})
    assert facts.entry_locks("pkg.entry.Box._deeper") == frozenset({BOX})      # transitively, fixpoint
    d = facts.functions["pkg.entry.Box._deeper"]
    assert d["entry_locks"] == [BOX]
    assert [a["locks_with_entry"] for a in d["accesses"] if a["rw"] == "write"] == [[BOX]]
    assert [a["locks"] for a in d["accesses"] if a["rw"] == "write"] == [[]]   # the local lockset is unchanged


def test_one_unlocked_call_site_or_a_public_function_holds_nothing_on_entry(facts):
    assert facts.entry_locks("pkg.entry.Box._half") == frozenset()
    assert facts.entry_locks("pkg.entry.Box.helper") == frozenset()
    assert facts.entry_locks("pkg.entry.Box._run") == frozenset()               # a thread entry


def test_a_helper_under_its_callers_lock_is_no_candidate(facts):
    assert cand(facts, "pkg.entry.Box.items") is None


# ----------------------------------------------------------------------------- caller vs caller

def test_a_read_modify_write_from_public_methods_carries_caller_pairs(facts):
    c = cand(facts, "pkg.callers.Gen._last")
    assert c is not None and c.caller_caller and c.caller_pairs
    assert all(a.context == "caller" for p in c.caller_pairs for a in p)
    assert all(any(a.rw == "write" for a in p) for p in c.caller_pairs)
    assert c.caller_gil == "reachable"


def test_caller_pairs_are_kept_beside_cross_context_pairs(facts):
    c = cand(facts, "pkg.callers.Gen._last")
    assert c.kind == "cross-context" and c.caller_caller           # the thread reads it too
    assert any(n.startswith("caller-vs-caller") for n in c.notes)
    seen = cand(facts, "pkg.callers.Gen.seen")
    assert seen is not None and seen.kind == "cross-context"
    assert not seen.caller_caller and seen.caller_pairs == []      # one writer, no read-then-write


def test_caller_pairs_whose_windows_have_no_switch_point_are_dropped(facts):
    c = cand(facts, "pkg.callers.Gen.ticks")                       # += only: GIL-unreachable
    assert c is not None and c.kind == "caller-read-then-write" and c.gil == "unreachable"
    assert not c.caller_caller and c.caller_pairs == [] and c.caller_gil == "unreachable"


def test_two_public_writers_with_no_common_lock_are_a_caller_caller_candidate(facts):
    c = cand(facts, "pkg.callers.Gen.mode")
    assert c is not None and c.kind == "caller-caller" and c.contexts == ["caller", "caller"]
    assert c.caller_caller and c.depends_on_sharing and c.question
    fns = {a.function for p in c.caller_pairs for a in p}
    assert fns == {"pkg.callers.Gen.set_a", "pkg.callers.Gen.set_b"}
    assert facts.counts()["candidates_caller_caller"] >= 2


def test_a_single_writer_or_a_common_lock_gives_no_caller_caller_candidate(facts):
    assert cand(facts, "pkg.callers.Gen.name") is None
    assert cand(facts, "pkg.callers.Gen.safe") is None


def test_write_lockset_ignores_unlocked_reads(tmp_path):
    pkg = tmp_path / "wl"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "m.py").write_text(textwrap.dedent('''
        import threading

        class Q:
            def __init__(self):
                self._lock = threading.Lock()
                self.items = []

            def start(self):
                threading.Thread(target=self._drain).start()

            def _drain(self):
                with self._lock:
                    self.items.pop()

            def size(self):
                return len(self.items)
    '''))
    f = concurrency_facts(build_index(tmp_path))
    c = cand(f, "wl.m.Q.items")
    assert c is not None and c.common_lockset == [] and c.write_lockset == ["wl.m.Q._lock"]
    assert any("every write holds wl.m.Q._lock" in n for n in c.notes)
