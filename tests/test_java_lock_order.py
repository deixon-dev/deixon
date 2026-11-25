"""Lock-order cycles in Java, on the pattern track. The trees are
the Java deadlock fixture and the change-at-a-distance scenario T3 (tools/dev/scenarios/t3-lock-order), its head laid
over its base."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import propose_slices

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

REPO = Path(__file__).resolve().parents[1]
DEADLOCK = REPO / "tests" / "fixtures" / "java" / "deadlock"
T3 = REPO / "tools" / "dev" / "scenarios" / "t3-lock-order"


def _cycles(inputs):
    return [p for p in inputs.patterns if p.kind == "lock-order-cycle"]


@pytest.fixture(scope="module")
def t3(tmp_path_factory):
    base, head = tmp_path_factory.mktemp("t3") / "base", tmp_path_factory.mktemp("t3") / "head"
    shutil.copytree(T3 / "base", base)
    shutil.copytree(T3 / "base", head)
    shutil.copytree(T3 / "head", head, dirs_exist_ok=True)
    return java_inputs(base), java_inputs(head)


def test_two_opposite_synchronized_orders_are_one_cycle():
    found = _cycles(java_inputs(DEADLOCK))
    order = [p for p in found if p.function.startswith("dl.Deadlocks.Order.")]
    assert len(order) == 1
    assert {order[0].function, *order[0].functions} == {"dl.Deadlocks.Order.ab", "dl.Deadlocks.Order.ba"}
    assert order[0].property == "deadlock freedom"


def test_a_trylock_inside_makes_no_cycle():
    assert not [p for p in _cycles(java_inputs(DEADLOCK)) if ".Try." in p.function]


def test_t3s_change_closes_a_cycle_through_a_call(t3):
    base, head = t3
    assert _cycles(base) == []
    (p,) = _cycles(head)
    assert {p.function, *p.functions} == {"t3.Cache.evict", "t3.Stats.snapshot"}
    assert "calls t3.Stats.recordEviction, which takes t3.Stats.statsLock" in p.evidence


def test_the_cycle_is_a_pattern_track_proposal(t3):
    _, head = t3
    props = propose_slices(head.index, facts=head.facts, patterns=lambda ix: head.patterns,
                           census_risk=head.census_risk, history_root=None)
    hits = [p for p in props if p.track == "pattern" and "deadlock" in p.meta_patterns
            and any(s.kind == "pattern" and "lock-order-cycle" in s.source for s in p.signals)]
    assert hits, [(p.id, p.track, p.meta_patterns) for p in props]


# a critical section split between a read and a write of a field
T2 = REPO / "tools" / "dev" / "scenarios" / "t2-lock-narrowed"

SPLITS = """package sp;

public class Acct {
    private final Object lock = new Object();
    private final Object other = new Object();
    int n;
    int m;

    void together() {
        synchronized (lock) {
            n = n + 1;
        }
        synchronized (lock) {
            m = 0;
        }
    }

    void twoLocks() {
        int seen;
        synchronized (lock) {
            seen = m;
        }
        synchronized (other) {
            m = seen + 1;
        }
    }
}
"""


def _splits(inputs):
    return [p for p in inputs.patterns if p.kind == "split-critical-section"]


@pytest.fixture(scope="module")
def t2(tmp_path_factory):
    base, head = tmp_path_factory.mktemp("t2") / "base", tmp_path_factory.mktemp("t2") / "head"
    shutil.copytree(T2 / "base", base)
    shutil.copytree(T2 / "base", head)
    shutil.copytree(T2 / "head", head, dirs_exist_ok=True)
    return java_inputs(base), java_inputs(head)


def test_t2s_narrowed_lock_is_a_split_critical_section(t2):
    base, head = t2
    assert _splits(base) == []
    (p,) = _splits(head)
    assert (p.function, p.state, p.property) == ("t2.Ledger.withdraw", "t2.Ledger.balance", "lost update")


def test_one_block_or_two_locks_is_no_split(tmp_path):
    # ``together`` has two blocks so the rule looks at it (added after mutant 2 survived a one-block version)
    root = tmp_path / "sp"
    (root / "src" / "main" / "java" / "sp").mkdir(parents=True)
    (root / "src" / "main" / "java" / "sp" / "Acct.java").write_text(SPLITS)
    found = _splits(java_inputs(root))
    assert not [p for p in found if p.function == "sp.Acct.together"]
    assert not [p for p in found if p.function == "sp.Acct.twoLocks"]


def test_the_split_is_an_atomicity_proposal(t2):
    _, head = t2
    props = propose_slices(head.index, facts=head.facts, patterns=lambda ix: head.patterns,
                           census_risk=head.census_risk, history_root=None)
    assert [p for p in props if p.track == "pattern" and "atomicity" in p.meta_patterns
            and any(s.kind == "pattern" and "split-critical-section" in s.source for s in p.signals)]


# a critical section left half updated when a throw releases it

PU_SRC = """package pu;

public class Bank {
    static class Audit {
        void record(Account a, Account b, long x) throws Exception {
        }
    }

    static class Account {
        long balance;
    }

    private final Object lock = new Object();
    private final Audit audit = new Audit();
    long debits;
    long credits;

    void viaCall(Account from, Account to, long x) throws Exception {
        synchronized (lock) {
            debits += x;
            audit.record(from, to, x);
            credits += x;
        }
    }

    void viaThrow(long x) {
        synchronized (lock) {
            debits += x;
            if (x > 100) {
                throw new IllegalArgumentException("too much");
            }
            credits += x;
        }
    }

    void throwFirst(Account from, Account to, long x) throws Exception {
        synchronized (lock) {
            audit.record(from, to, x);
            debits += x;
            credits += x;
        }
    }

    void restored(Account from, Account to, long x) throws Exception {
        synchronized (lock) {
            debits += x;
            try {
                audit.record(from, to, x);
            } catch (Exception e) {
                debits -= x;
                throw e;
            }
            credits += x;
        }
    }

    void absorbed(Account from, Account to, long x) {
        synchronized (lock) {
            debits += x;
            try {
                audit.record(from, to, x);
            } catch (Exception e) {
                // logged and ignored
            }
            credits += x;
        }
    }
}
"""


@pytest.fixture(scope="module")
def pu(tmp_path_factory):
    root = tmp_path_factory.mktemp("pu1") / "tree"
    (root / "src" / "main" / "java" / "pu").mkdir(parents=True)
    (root / "src" / "main" / "java" / "pu" / "Bank.java").write_text(PU_SRC)
    return java_inputs(root)


def _partial(inputs):
    return sorted((p.function.rsplit(".", 1)[-1], p.state.rsplit(".", 1)[-1], p.line)
                  for p in inputs.patterns if p.kind == "partial-update-on-throw")


def test_a_throw_between_two_writes_of_a_section_is_a_partial_update(pu):
    found = _partial(pu)
    assert ("viaCall", "debits", 21) in found
    assert ("viaThrow", "debits", 30) in found


def test_a_throw_before_the_first_write_is_none(pu):
    assert not [p for p in _partial(pu) if p[0] == "throwFirst"]


def test_a_restoring_or_absorbing_handler_is_none(pu):
    assert not [p for p in _partial(pu) if p[0] in ("restored", "absorbed")]


def test_the_partial_update_is_an_atomicity_proposal(pu):
    props = propose_slices(pu.index, facts=pu.facts, patterns=lambda ix: pu.patterns, census_risk=pu.census_risk,
                           history_root=None)
    assert [p for p in props if p.track == "pattern" and "atomicity" in p.meta_patterns
            and any(s.kind == "pattern" and "partial-update-on-throw" in s.source for s in p.signals)]


# nested monitors on two objects of one type the caller chooses

DL_SRC = """package dl;

public class Account {
    long balance;
    long id;
    private final Object lockA = new Object();
    private final Object lockB = new Object();
    final java.util.concurrent.locks.ReentrantLock lock = new java.util.concurrent.locks.ReentrantLock();

    static void transfer(Account from, Account to, long x) {
        synchronized (from) {
            synchronized (to) {
                from.balance -= x;
                to.balance += x;
            }
        }
    }

    void absorb(Account other) {
        synchronized (this) {
            synchronized (other) {
                balance += other.balance;
            }
        }
    }

    static void ordered(Account from, Account to, long x) {
        int fromHash = System.identityHashCode(from);
        int toHash = System.identityHashCode(to);
        if (fromHash < toHash) {
            synchronized (from) {
                synchronized (to) {
                    from.balance -= x;
                }
            }
        } else {
            synchronized (to) {
                synchronized (from) {
                    from.balance -= x;
                }
            }
        }
    }

    static void byGuard(Account from, Account to, long x) {
        if (from.id == to.id) {
            return;
        }
        synchronized (from) {
            synchronized (to) {
                from.balance -= x;
            }
        }
    }

    static void mixed(Account a, Object tag) {
        synchronized (a) {
            synchronized (tag) {
                a.balance += 1;
            }
        }
    }

    static void twice(Account a) {
        synchronized (a) {
            synchronized (a) {
                a.balance += 1;
            }
        }
    }

    static void viaLocks(Account from, Account to, long x) {
        from.lock.lock();
        try {
            to.lock.lock();
            try {
                from.balance -= x;
            } finally {
                to.lock.unlock();
            }
        } finally {
            from.lock.unlock();
        }
    }

    void fields() {
        synchronized (lockA) {
            synchronized (lockB) {
                balance += 1;
            }
        }
    }
}
"""


@pytest.fixture(scope="module")
def dl(tmp_path_factory):
    root = tmp_path_factory.mktemp("dl1") / "tree"
    (root / "src" / "main" / "java" / "dl").mkdir(parents=True)
    (root / "src" / "main" / "java" / "dl" / "Account.java").write_text(DL_SRC)
    return java_inputs(root)


def _dynamic(inputs):
    return sorted((p.function.rsplit(".", 1)[-1], p.line) for p in inputs.patterns if p.kind == "dynamic-lock-order")


def test_nested_monitors_on_two_caller_chosen_objects_of_one_type(dl):
    found = _dynamic(dl)
    assert ("transfer", 12) in found
    assert ("absorb", 21) in found
    assert ("viaLocks", 75) in found


def test_both_orders_or_a_guard_naming_both_is_none(dl):
    assert not [p for p in _dynamic(dl) if p[0] in ("ordered", "byGuard")]


def test_other_types_the_same_object_or_two_fields_are_none(dl):
    assert not [p for p in _dynamic(dl) if p[0] in ("mixed", "twice", "fields")]


def test_the_nesting_is_a_deadlock_proposal(dl):
    props = propose_slices(dl.index, facts=dl.facts, patterns=lambda ix: dl.patterns, census_risk=dl.census_risk,
                           history_root=None)
    assert [p for p in props if p.track == "pattern" and "deadlock" in p.meta_patterns
            and any(s.kind == "pattern" and "dynamic-lock-order" in s.source for s in p.signals)]


# at most 20 lock-order cycles per starting lock, shortest first

def _old_cycles(edges):
    """The enumeration before the cap: every simple cycle up to MAX_CYCLE, found from its least lock."""
    from deixon_engine.facts.java_patterns import MAX_CYCLE
    nxt = {}
    for a, b in edges:
        nxt.setdefault(a, set()).add(b)
    found = set()

    def walk(start, path):
        for n in sorted(nxt.get(path[-1], ())):
            if n == start and len(path) >= 2:
                found.add(tuple(path))
            elif n not in path and n > start and len(path) < MAX_CYCLE:
                walk(start, path + [n])
    for s in sorted(nxt):
        walk(s, [s])
    return sorted(found)


def test_a_dense_graph_keeps_20_shortest_per_start_with_the_last_marked(monkeypatch):
    from deixon_engine.facts import java_patterns as jp
    assert jp.MAX_PER_START == 20
    locks = [f"L{i:02d}" for i in range(8)]
    edges = {(a, b): [("f.Ev", 10, f"takes {b}")] for a in locks for b in locks if a != b}
    cycles, truncated = jp._cycles(dict(edges))
    old = _old_cycles(dict(edges))
    assert len(old) > 20
    for s in sorted({c[0] for c in cycles}):
        own = sorted([c for c in cycles if c[0] == s], key=lambda c: (len(c), c))
        want = sorted([c for c in old if c[0] == s], key=lambda c: (len(c), c))[:20]
        assert own == want and len(own) <= 20
        assert (s in truncated) == (len([c for c in old if c[0] == s]) > 20)
    assert cycles == sorted(cycles)
    # the 21st decides truncation, and the last kept of each truncated start is marked
    monkeypatch.setattr(jp, "_edges", lambda q: edges)

    class _R:
        fns = {"f.Ev": {"file": "Ev.java"}}
    pats = jp.lock_order_cycles(type("Q", (), {"r": _R()})())
    marked = [p for p in pats if "omitted" in p.evidence]
    assert {p.state for p in marked} == truncated
    for p in marked:
        assert p.evidence.endswith(f"; further cycles from {p.state} omitted (kept the 20 shortest)")
        own = sorted([c for c in cycles if c[0] == p.state], key=lambda c: (len(c), c))
        assert f"a cycle of {len(own[-1])}" in p.evidence


def test_a_sparse_graph_returns_todays_cycles_unmarked():
    from deixon_engine.facts import java_patterns as jp
    edges = {("A", "B"): 1, ("B", "C"): 1, ("C", "A"): 1, ("A", "C"): 1, ("C", "B"): 1, ("B", "A"): 1}
    cycles, truncated = jp._cycles(dict(edges))
    assert truncated == set()
    assert cycles == _old_cycles(dict(edges))


def test_the_deadlock_fixture_and_t3_keep_their_cycles_with_no_marker(t3):
    base, head = t3
    assert _cycles(base) == []
    pats = _cycles(head) + _cycles(java_inputs(DEADLOCK))
    assert pats and not [p for p in pats if "omitted" in p.evidence]


# completion-wait cycles in Java.
CW_GATE = """package a;
public class Gate {
    private boolean open = false;
    public synchronized void await() throws InterruptedException {
        while (!open) {
            wait();
        }
    }
    public synchronized void signal() {
        open = true;
        notifyAll();
    }
    public Gate() {
        open = false;
    }
}
"""
CW_CLOSER = """package a;
import ext.Registry;
public class Closer {
    private final Gate gate;
    private final Registry registry;
    private final LocalGate local;
    public Closer(Gate gate, Registry registry, LocalGate local) {
        this.gate = gate;
        this.registry = registry;
        this.local = local;
    }
    public void stopAll() {
        registry.close();
    }
    public void stopMystery() {
        helper.stop();
    }
    public void shutdown() throws Exception {
        stopAll();
        gate.signal();
    }
    public void shutdownLocal() throws Exception {
        stopAll();
        local.signal();
    }
    public void flipped() throws Exception {
        gate.signal();
        stopAll();
    }
}
"""
CW_BASE = """package a;
public class Base {
    public void stop() {
    }
    public static class Sub extends Base {
        public void down() {
            super.shutdown();
        }
    }
}
"""
CW_LOCAL_PLUGIN = """package a;
import ext.PluginBase;
public class LocalPlugin extends PluginBase {
    private final LocalGate local;
    public LocalPlugin(LocalGate local) {
        this.local = local;
    }
    public void onEvent() throws InterruptedException {
        local.await();
    }
}
"""
CW_PLAIN = """package b;
import a.Gate;
public class Plain {
    private final Gate gate;
    public Plain(Gate gate) {
        this.gate = gate;
    }
    public void entry() throws InterruptedException {
        gate.await();
    }
}
"""
CW_ENTRY = """package b;
import ext.PluginBase;
import a.Gate;
public class Plugin extends PluginBase {
    private final Gate gate;
    public Plugin(Gate gate) {
        this.gate = gate;
    }
    public void onQuery() throws InterruptedException {
        gate.await();
    }
}
"""
CW_TIMED = """package a;
public class TimedGate {
    private boolean open = false;
    public synchronized void await() throws InterruptedException {
        while (!open) {
            wait(100);
        }
    }
    public synchronized void signal() {
        open = true;
        notifyAll();
    }
}
"""
CW_OWNER = """package a;
public class OwnerGate {
    private boolean open = false;
    private Thread owner;
    public OwnerGate() {
        open = false;
    }
    public synchronized void await() throws InterruptedException {
        if (owner != Thread.currentThread()) {
            return;
        }
        while (!open) {
            wait();
        }
    }
    public synchronized void signal() {
        open = true;
        notifyAll();
    }
}
"""
CW_BARE = """package a;
public class BareGate {
    public synchronized void await() throws InterruptedException {
        wait();
    }
}
"""
CW_SPIN = """package a;
public class SpinGate {
    public synchronized void await() throws InterruptedException {
        while (true) {
            wait();
        }
    }
}
"""
CW_LOCAL = """package a;
public class LocalGate {
    private boolean ready = false;
    public synchronized void await() throws InterruptedException {
        while (!ready) {
            wait();
        }
    }
    public synchronized void signal() {
        ready = true;
        notifyAll();
    }
    public void direct() throws InterruptedException {
        await();
    }
}
"""


@pytest.fixture(scope="module")
def wc(tmp_path_factory):
    root = tmp_path_factory.mktemp("cw1") / "tree"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir(parents=True)
    (root / "a" / "Gate.java").write_text(CW_GATE)
    (root / "a" / "Closer.java").write_text(CW_CLOSER)
    (root / "b" / "Plugin.java").write_text(CW_ENTRY)
    (root / "a" / "TimedGate.java").write_text(CW_TIMED)
    (root / "a" / "OwnerGate.java").write_text(CW_OWNER)
    (root / "a" / "BareGate.java").write_text(CW_BARE)
    (root / "a" / "SpinGate.java").write_text(CW_SPIN)
    (root / "a" / "LocalGate.java").write_text(CW_LOCAL)
    (root / "a" / "Base.java").write_text(CW_BASE)
    (root / "a" / "LocalPlugin.java").write_text(CW_LOCAL_PLUGIN)
    (root / "b" / "Plain.java").write_text(CW_PLAIN)
    inputs = java_inputs(root)
    inputs.root = root                                    # edge-level tests rebuild queries from it
    return inputs


def _waits(inputs):
    return sorted((p.function.rsplit(".", 1)[-1], p.line) for p in inputs.patterns if p.kind == "wait-cycle")


def test_guarded_wait_plus_external_close_is_a_wait_cycle(wc):
    found = _waits(wc)
    assert ("await", 6) in found


def test_timed_owneronly_bare_waits_make_no_pattern(wc):
    found = _waits(wc)
    assert len(found) == 1, found


def test_same_module_entry_makes_no_pattern(wc):
    assert not [p for p in wc.patterns if p.kind == "wait-cycle" and p.function == "a.LocalGate.await"]


def test_the_cycle_names_guard_notify_join_and_entry(wc):
    pat = [p for p in wc.patterns if p.kind == "wait-cycle"][0]
    assert pat.state == "a.Gate.open"
    assert "notify" in pat.evidence and "registry.close()" in pat.evidence
    assert "shutdown reaches" in pat.evidence and "onQuery" in pat.evidence


def _queries(wc):
    from deixon_engine.index.java import extract
    from deixon_engine.queries import JavaQueries
    return JavaQueries(wc.root, extract(wc.root))


def test_timed_owneronly_bare_waits_make_no_edge(wc):
    from deixon_engine.facts.java_patterns import _guarded_waits
    found = {e["waiter"] for e in _guarded_waits(_queries(wc))}
    assert found == {"a.Gate.await", "a.LocalGate.await"}


def test_construction_write_is_not_a_completer(wc):
    from deixon_engine.facts.java_patterns import _guarded_waits
    edge = next(e for e in _guarded_waits(_queries(wc)) if e["waiter"] == "a.Gate.await")
    assert edge["completers"] == ["a.Gate.signal"]


def test_unknown_and_project_base_lifecycle_calls_make_no_join(wc):
    from deixon_engine.facts.java_patterns import _join_waits
    found = {(j["waiter"], j["line"]) for j in _join_waits(_queries(wc))}
    assert ("a.Closer.stopAll", 13) in found
    assert not [w for w in found if w[0] in ("a.Closer.stopMystery", "a.Base.Sub.down")]


def test_the_cycle_is_a_deadlock_proposal(wc):
    props = propose_slices(wc.index, facts=wc.facts, patterns=lambda ix: wc.patterns, census_risk=wc.census_risk,
                           history_root=None)
    assert [p for p in props if p.track == "pattern" and "deadlock" in p.meta_patterns
            and any(s.kind == "pattern" and "wait-cycle" in s.source for s in p.signals)]


# completion-wait, typed joins with party order, catch exclusion.
CW2_GATE = """package c;
public class LatchGate {
    private boolean ready = false;
    public synchronized void await() throws InterruptedException {
        while (!ready) {
            wait();
        }
    }
    public synchronized void signal() {
        ready = true;
        notifyAll();
    }
}
"""
CW2_HOLDER = """package c;
import java.util.concurrent.CountDownLatch;
public class Holder {
    private final CountDownLatch latch = new CountDownLatch(1);
    private final LatchGate gate;
    public Holder(LatchGate gate) {
        this.gate = gate;
    }
    public void awaitParty() throws InterruptedException {
        latch.await();
    }
    public void releaseParty() {
        latch.countDown();
    }
    public int depth() {
        return (int) latch.getCount();
    }
    public void runDown() throws InterruptedException {
        awaitParty();
        gate.signal();
    }
}
"""
CW2_PARTY = """package d;
import c.Holder;
import c.LatchGate;
import ext.PluginBase;
public class Party extends PluginBase {
    private final LatchGate gate;
    private final Holder holder;
    public Party(LatchGate gate, Holder holder) {
        this.gate = gate;
        this.holder = holder;
    }
    public void onEvent() throws InterruptedException {
        gate.await();
        holder.releaseParty();
    }
}
"""
CW2_SAFE = """package c;
import ext.Registry;
public class SafeCloser {
    private final Registry registry;
    private final LatchGate gate;
    public SafeCloser(Registry registry, LatchGate gate) {
        this.registry = registry;
        this.gate = gate;
    }
    private void arm() {
    }
    public void stopSafely() {
        try {
            arm();
        } catch (Exception e) {
            registry.close();
        }
    }
    public void shut() throws Exception {
        stopSafely();
        gate.signal();
    }
}
"""
CW2_DEEP = """package c;
import ext.Registry;
public class DeepCloser {
    private final Registry registry;
    private final LatchGate gate;
    public DeepCloser(Registry registry, LatchGate gate) {
        this.registry = registry;
        this.gate = gate;
    }
    private void work() {
    }
    public void stop() {
        registry.close();
    }
    public void mid() {
        try {
            work();
        } catch (Exception e) {
            stop();
        }
    }
    public void shutDeep() throws Exception {
        mid();
        gate.signal();
    }
}
"""
CW2_TRY = """package c;
import ext.Registry;
public class TryCloser {
    private final Registry registry;
    private final LatchGate gate;
    public TryCloser(Registry registry, LatchGate gate) {
        this.registry = registry;
        this.gate = gate;
    }
    private void note() {
    }
    public void stopPlain() {
        try {
            registry.close();
        } catch (Exception e) {
            note();
        }
    }
    public void shutPlain() throws Exception {
        stopPlain();
        gate.signal();
    }
}
"""
CW2_JOINER = """package c;
public class Joiner {
    private final Thread worker;
    private final LatchGate gate;
    public Joiner(Thread worker, LatchGate gate) {
        this.worker = worker;
        this.gate = gate;
    }
    public void joinThread() throws InterruptedException {
        worker.join();
    }
    public void joinShut() throws Exception {
        joinThread();
        gate.signal();
    }
}
"""
CW2_LOCAL = """package c;
import java.util.concurrent.CountDownLatch;
public class LocalSync {
    public void go() throws InterruptedException {
        CountDownLatch box = new CountDownLatch(1);
        box.await();
        box.countDown();
    }
}
"""
CW2_TWO = """package c;
import java.util.concurrent.CountDownLatch;
public class TwoLatch {
    private final CountDownLatch latchA = new CountDownLatch(1);
    private final CountDownLatch latchB = new CountDownLatch(1);
    private final LatchGate gate;
    public TwoLatch(LatchGate gate) {
        this.gate = gate;
    }
    public void waitA() throws InterruptedException {
        latchA.await();
    }
    public void freeB() {
        latchB.countDown();
    }
    public void useBoth() throws Exception {
        waitA();
        gate.signal();
    }
}
"""
CW2_GATE2 = """package c;
public class LatchGate2 {
    private boolean done = false;
    public synchronized void await() throws InterruptedException {
        while (!done) {
            wait();
        }
    }
    public synchronized void signal() {
        done = true;
        notifyAll();
    }
}
"""
CW2_HOLDER2 = """package c;
import java.util.concurrent.CountDownLatch;
public class Holder2 {
    private final CountDownLatch latch2 = new CountDownLatch(1);
    private final LatchGate2 gate;
    public Holder2(LatchGate2 gate) {
        this.gate = gate;
    }
    public void await2() throws InterruptedException {
        latch2.await();
    }
    public void free2() {
        latch2.countDown();
    }
    public void run2() throws Exception {
        await2();
        gate.signal();
    }
}
"""
CW2_FLIPPED = """package d;
import c.Holder2;
import c.LatchGate2;
import ext.PluginBase;
public class Flipped extends PluginBase {
    private final LatchGate2 gate;
    private final Holder2 holder;
    public Flipped(LatchGate2 gate, Holder2 holder) {
        this.gate = gate;
        this.holder = holder;
    }
    public void onFlipped() throws InterruptedException {
        holder.free2();
        gate.await();
    }
}
"""


@pytest.fixture(scope="module")
def wc2(tmp_path_factory):
    root = tmp_path_factory.mktemp("cw2") / "tree"
    (root / "c").mkdir(parents=True)
    (root / "d").mkdir(parents=True)
    (root / "c" / "LatchGate.java").write_text(CW2_GATE)
    (root / "c" / "Holder.java").write_text(CW2_HOLDER)
    (root / "d" / "Party.java").write_text(CW2_PARTY)
    (root / "c" / "SafeCloser.java").write_text(CW2_SAFE)
    (root / "c" / "DeepCloser.java").write_text(CW2_DEEP)
    (root / "c" / "TryCloser.java").write_text(CW2_TRY)
    (root / "c" / "Joiner.java").write_text(CW2_JOINER)
    (root / "c" / "LocalSync.java").write_text(CW2_LOCAL)
    (root / "c" / "TwoLatch.java").write_text(CW2_TWO)
    (root / "c" / "LatchGate2.java").write_text(CW2_GATE2)
    (root / "c" / "Holder2.java").write_text(CW2_HOLDER2)
    (root / "d" / "Flipped.java").write_text(CW2_FLIPPED)
    inputs = java_inputs(root)
    inputs.root = root
    return inputs


def _wc2(wc2):
    return [p for p in wc2.patterns if p.kind == "wait-cycle"]


def test_typed_latch_pair_with_party_order_is_a_wait_cycle(wc2):
    found = [p for p in _wc2(wc2) if "party order" in p.evidence]
    assert len(found) == 1, [(p.function, p.evidence[:120]) for p in _wc2(wc2)]
    pat = found[0]
    assert pat.function == "c.LatchGate.await"
    assert "runDown reaches" in pat.evidence and "onEvent" in pat.evidence
    assert "c.Holder.releaseParty" in pat.evidence and "c.Holder.latch" in pat.evidence


def test_join_in_try_body_still_pairs(wc2):
    found = [p for p in _wc2(wc2) if "taken to block" in p.evidence]
    assert len(found) == 1, [(p.function, p.evidence[:120]) for p in _wc2(wc2)]
    assert "shutPlain reaches" in found[0].evidence


def test_catch_only_joins_make_no_pattern(wc2):
    ev = " ".join(p.evidence for p in _wc2(wc2))
    assert "shut reaches" not in ev and "shutDeep reaches" not in ev
    assert "joinShut reaches" not in ev and "useBoth reaches" not in ev
    assert not [p for p in _wc2(wc2) if p.function == "c.LatchGate2.await"]


def test_typed_pairs_link_same_field_only(wc2):
    from deixon_engine.facts.java_patterns import _typed_pairs
    pairs = {(t["waiter"], tuple(sorted(a for a, _ in t["parties"]))) for t in _typed_pairs(_queries(wc2))}
    assert ("c.Holder.awaitParty", ("c.Holder.releaseParty",)) in pairs
    assert ("c.Holder2.await2", ("c.Holder2.free2",)) in pairs
    assert not [w for w, _ in pairs if w in ("c.Joiner.joinThread", "c.LocalSync.go", "c.TwoLatch.waitA")]


def test_catch_sited_close_makes_no_join_edge(wc2):
    from deixon_engine.facts.java_patterns import _join_waits
    found = {(j["waiter"], j["line"]) for j in _join_waits(_queries(wc2))}
    assert ("c.TryCloser.stopPlain", 14) in found
    assert not [w for w in found if w[0] == "c.SafeCloser.stopSafely"]


def test_typed_cycle_is_a_deadlock_proposal(wc2):
    props = propose_slices(wc2.index, facts=wc2.facts, patterns=lambda ix: wc2.patterns,
                           census_risk=wc2.census_risk, history_root=None)
    hits = [p for p in props if p.track == "pattern" and "deadlock" in p.meta_patterns
            and any(s.kind == "pattern" and "wait-cycle" in s.source and "party order" in s.detail
                    for s in p.signals)]
    assert hits


# completion-wait: P-order spanning two merged overloads never executes.
CW3_HOLDER = """package c;
import java.util.concurrent.CountDownLatch;
public class Holder {
    private final CountDownLatch latch = new CountDownLatch(1);
    public void awaitParty() throws InterruptedException {
        latch.await();
    }
    public void releaseParty() {
        latch.countDown();
    }
}
"""
CW3_OVER = """package c;
public class Over {
    private final Holder holder;
    private final LatchGate gate;
    public Over(Holder holder, LatchGate gate) {
        this.holder = holder;
        this.gate = gate;
    }
    public void serve(int x) throws InterruptedException {
        holder.awaitParty();
    }
    public void serve(String s) throws Exception {
        gate.signal();
    }
}
"""


CW3_CATCH = """package c;
public class CatchComp {
    private final Holder holder;
    private final LatchGate gate;
    public CatchComp(Holder holder, LatchGate gate) {
        this.holder = holder;
        this.gate = gate;
    }
    private void work() {
    }
    public void helper() {
        try {
            work();
        } catch (Exception e) {
            gate.signal();
        }
    }
    public void run3() throws Exception {
        holder.awaitParty();
        helper();
    }
}
"""


@pytest.fixture(scope="module")
def wc3(tmp_path_factory):
    root = tmp_path_factory.mktemp("cw3") / "tree"
    (root / "c").mkdir(parents=True)
    (root / "d").mkdir(parents=True)
    (root / "c" / "LatchGate.java").write_text(CW2_GATE)
    (root / "c" / "Holder.java").write_text(CW3_HOLDER)
    (root / "d" / "Party.java").write_text(CW2_PARTY)
    (root / "c" / "TryCloser.java").write_text(CW2_TRY)
    (root / "c" / "Over.java").write_text(CW3_OVER)
    (root / "c" / "CatchComp.java").write_text(CW3_CATCH)
    inputs = java_inputs(root)
    inputs.root = root
    return inputs


def test_order_across_merged_overloads_makes_no_pattern(wc3):
    found = [p for p in wc3.patterns if p.kind == "wait-cycle"]
    assert len(found) == 1, [(p.function, p.evidence[:100]) for p in found]
    assert "shutPlain reaches" in found[0].evidence


def test_catch_only_completion_makes_no_pattern(wc3):
    ev = " ".join(p.evidence for p in wc3.patterns if p.kind == "wait-cycle")
    assert "run3 reaches" not in ev


# completion-wait: dispatch-clean reach,
# min-hops completion, done-before-block.
CW4_GATEA = """package e;
public class GateA {
    private boolean done = false;
    public synchronized void await() throws InterruptedException {
        while (!done) {
            wait();
        }
    }
    public synchronized void signal() {
        done = true;
        notifyAll();
    }
}
"""
CW4_GATEB = """package e;
public class GateB {
    private boolean done = false;
    public synchronized void await() throws InterruptedException {
        while (!done) {
            wait();
        }
    }
    public synchronized void aFar() {
        done = true;
        notifyAll();
    }
    public synchronized void zNear() {
        done = true;
        notifyAll();
    }
}
"""
CW4_GATEC = """package e;
public class GateC {
    private boolean done = false;
    private final Closer4 closer;
    public GateC(Closer4 closer) {
        this.closer = closer;
    }
    public synchronized void await() throws InterruptedException {
        while (!done) {
            wait();
        }
    }
    public void signalAndClose() throws Exception {
        synchronized (this) {
            done = true;
            notifyAll();
        }
        closer.stopAll();
    }
}
"""
CW4_CLOSER = """package e;
import ext.Registry;
public class Closer4 {
    private final Registry registry;
    public Closer4(Registry registry) {
        this.registry = registry;
    }
    public void stopAll() throws Exception {
        registry.close();
    }
}
"""
CW4_PARTY = """package f;
import e.GateA;
import e.GateB;
import e.GateC;
import e.GateD;
import ext.PluginBase;
public class Party4 extends PluginBase {
    private final GateA a;
    private final GateB b;
    private final GateC c;
    private final GateD d;
    public Party4(GateA a, GateB b, GateC c, GateD d) {
        this.a = a;
        this.b = b;
        this.c = c;
        this.d = d;
    }
    public void onEvent() throws InterruptedException {
        a.await();
        b.await();
        c.await();
        d.await();
    }
}
"""
CW4_P21 = """package e;
public class P21 {
    private final Closer4 closer;
    private final GateA gate;
    public P21(Closer4 closer, GateA gate) {
        this.closer = closer;
        this.gate = gate;
    }
    public void shut21() throws Exception {
        closer.stopAll();
        gate.signal();
    }
}
"""
CW4_P19 = """package e;
public class P19 {
    private final GateC gate;
    public P19(GateC gate) {
        this.gate = gate;
    }
    public void shut19() throws Exception {
        gate.signalAndClose();
        gate.signalAndClose();
    }
}
"""
CW4_MID = """package e;
public class Mid20 {
    private final Closer4 closer;
    private final Help20 help;
    public Mid20(Closer4 closer, Help20 help) {
        this.closer = closer;
        this.help = help;
    }
    public void go() throws Exception {
        help.help();
        closer.stopAll();
    }
}
"""
CW4_GATED = """package e;
public class GateD {
    private boolean done = false;
    public synchronized void await() throws InterruptedException {
        while (!done) {
            wait();
        }
    }
    public synchronized void signalD() {
        done = true;
        notifyAll();
    }
}
"""
CW4_HELP = """package e;
public class Help20 {
    private final GateD gate;
    public Help20(GateD gate) {
        this.gate = gate;
    }
    public void help() {
        gate.signalD();
    }
}
"""
CW4_P20 = """package e;
public class P20 {
    private final Mid20 mid;
    private final GateD gate;
    public P20(Mid20 mid, GateD gate) {
        this.mid = mid;
        this.gate = gate;
    }
    public void shut20() throws Exception {
        mid.go();
        gate.signalD();
    }
}
"""
CW4_SVC = """package e;
public interface SvcIface {
    void go() throws Exception;
}
"""
CW4_SVCH = """package e;
public class SvcH implements SvcIface {
    private final GateB gate;
    public SvcH(GateB gate) {
        this.gate = gate;
    }
    public void go() {
        gate.zNear();
    }
}
"""
CW4_SVCN = """package e;
public class N18 {
    private final GateB gate;
    public N18(GateB gate) {
        this.gate = gate;
    }
    public void go() {
        gate.aFar();
    }
}
"""
CW4_SVCM = """package e;
public class SvcM2 implements SvcIface {
    private final GateB gate;
    private final N18 next;
    public SvcM2(GateB gate, N18 next) {
        this.gate = gate;
        this.next = next;
    }
    public void go() {
        try {
            next.go();
        } catch (Exception e) {
            gate.aFar();
        }
    }
}
"""
CW4_P18 = """package e;
public class P18 {
    private final Closer4 closer;
    private final SvcIface svc;
    public P18(Closer4 closer, SvcIface svc) {
        this.closer = closer;
        this.svc = svc;
    }
    public void shut18() throws Exception {
        closer.stopAll();
        svc.go();
    }
}
"""
CW4_IHANDLER = """package e;
public interface IHandler {
    void handle() throws Exception;
}
"""
CW4_H3 = """package e;
public class H3 implements IHandler {
    private final Closer4 closer;
    public H3(Closer4 closer) {
        this.closer = closer;
    }
    public void handle() throws Exception {
        closer.stopAll();
    }
}
"""
CW4_HNOOP = """package e;
public class HNOP implements IHandler {
    public void handle() {
    }
}
"""
CW4_ROUTER = """package e;
public class Router17 {
    private final IHandler handler;
    private final GateA gate;
    public Router17(IHandler handler, GateA gate) {
        this.handler = handler;
        this.gate = gate;
    }
    public void mega() throws Exception {
        handler.handle();
        gate.signal();
    }
}
"""


@pytest.fixture(scope="module")
def wc4(tmp_path_factory):
    root = tmp_path_factory.mktemp("cw4") / "tree"
    (root / "e").mkdir(parents=True)
    (root / "f").mkdir(parents=True)
    files = {"GateA.java": CW4_GATEA, "GateB.java": CW4_GATEB, "GateC.java": CW4_GATEC,
             "GateD.java": CW4_GATED,
             "Closer4.java": CW4_CLOSER, "P21.java": CW4_P21, "P19.java": CW4_P19,
             "Mid20.java": CW4_MID, "Help20.java": CW4_HELP, "P20.java": CW4_P20,
             "SvcIface.java": CW4_SVC, "SvcH.java": CW4_SVCH, "SvcM2.java": CW4_SVCM,
             "N18.java": CW4_SVCN, "P18.java": CW4_P18, "IHandler.java": CW4_IHANDLER,
             "H3.java": CW4_H3, "Router17.java": CW4_ROUTER}
    for name, text in files.items():
        (root / "e" / name).write_text(text)
    for i in [1, 2, 4, 5, 6, 7, 8, 9]:
        (root / "e" / f"H{i}.java").write_text(CW4_HNOOP.replace("HNOP", f"H{i}"))
    (root / "f" / "Party4.java").write_text(CW4_PARTY)
    inputs = java_inputs(root)
    inputs.root = root
    return inputs


def _wc4(wc4):
    return [p for p in wc4.patterns if p.kind == "wait-cycle"]


def test_megamorphic_route_cut_from_normal_reach(wc4):
    from deixon_engine.facts.java_patterns import _reach_normal
    rn = _reach_normal(_queries(wc4))
    mega = rn["e.Router17.mega"]
    assert "e.Closer4.stopAll" not in mega          # 9-impl fan-out: dispatch, not a path
    assert "e.GateA.signal" in mega                 # the clean hop survives


def test_min_hops_completion_wins_over_name(wc4):
    found = [p for p in _wc4(wc4) if p.function == "e.GateB.await"]
    assert len(found) == 1, [(p.function, p.evidence[:120]) for p in _wc4(wc4)]
    assert "waits for e.GateB.zNear" in found[0].evidence      # 1 hop, not aFar's 2


def test_x_hop_completing_the_guard_kills_the_pair(wc4):
    assert not [p for p in _wc4(wc4) if p.function == "e.GateC.await"]


def test_upstream_completion_kills_the_pair(wc4):
    assert not [p for p in _wc4(wc4) if p.function == "e.GateD.await"]


def test_clean_pair_survives_v3(wc4):
    found = [p for p in _wc4(wc4) if p.function == "e.GateA.await"]
    assert len(found) == 1 and "shut21 reaches" in found[0].evidence


def test_depths_are_shortest_paths_whatever_the_set_order():
    from deixon_engine.facts.java_patterns import _depths_to
    callers = {"d": {"s", "l"}, "l": {"m"}, "m": {"x"}, "s": {"x"}}
    assert _depths_to(callers, "d") == {"d": 0, "s": 1, "l": 1, "m": 2, "x": 2}


# peek-then-CAS stale install.
SI_STALE = """package s;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;
public class StalePump {
    private final ConcurrentLinkedQueue<String> jobs = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> current = new AtomicReference<>();
    public void pump() {
        String next = jobs.peek();
        current.compareAndSet(null, next);
    }
    public void drain() {
        jobs.remove();
    }
}
"""
SI_GUARDED = """package s;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;
public class GuardedPump {
    private final ConcurrentLinkedQueue<String> jobs = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> current = new AtomicReference<>();
    private boolean isDone(String s) {
        return s == null;
    }
    public void drive() {
        String next = jobs.peek();
        current.compareAndSet(null, next);
        if (isDone(next)) {
            drain();
        }
    }
    public void drain() {
        jobs.remove();
    }
}
"""
SI_LONELY = """package s;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;
public class LonelyPump {
    private final ConcurrentLinkedQueue<String> jobs = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> current = new AtomicReference<>();
    public void drive() {
        String next = jobs.peek();
        current.compareAndSet(null, next);
    }
}
"""
SI_POLL = """package s;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;
public class PollPump {
    private final ConcurrentLinkedQueue<String> jobs = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> current = new AtomicReference<>();
    public void drive() {
        String next = jobs.poll();
        current.compareAndSet(null, next);
    }
    public void drain() {
        jobs.remove();
    }
}
"""
SI_REVERSED = """package s;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;
public class ReversedPump {
    private final ConcurrentLinkedQueue<String> jobs = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> current = new AtomicReference<>();
    public void drive() {
        current.compareAndSet(null, null);
        String next = jobs.peek();
    }
    public void drain() {
        jobs.remove();
    }
}
"""


@pytest.fixture(scope="module")
def si(tmp_path_factory):
    root = tmp_path_factory.mktemp("si") / "tree"
    (root / "s").mkdir(parents=True)
    (root / "s" / "StalePump.java").write_text(SI_STALE)
    (root / "s" / "GuardedPump.java").write_text(SI_GUARDED)
    (root / "s" / "LonelyPump.java").write_text(SI_LONELY)
    (root / "s" / "PollPump.java").write_text(SI_POLL)
    (root / "s" / "ReversedPump.java").write_text(SI_REVERSED)
    inputs = java_inputs(root)
    inputs.root = root
    return inputs


def test_peek_then_cas_without_recheck_is_a_stale_install(si):
    found = [p for p in si.patterns if p.kind == "stale-install"]
    assert len(found) == 1, [(p.function, p.line) for p in found]
    pat = found[0]
    assert (pat.function, pat.line) == ("s.StalePump.pump", 9)
    assert pat.state == "s.StalePump.current"
    assert "line 8" in pat.evidence and "s.StalePump.drain" in pat.evidence
    assert "nothing rechecks a done state" in pat.evidence


def test_guarded_lonely_poll_reversed_make_no_stale_install(si):
    fns = {p.function for p in si.patterns if p.kind == "stale-install"}
    assert not (fns & {"s.GuardedPump.drive", "s.LonelyPump.drive", "s.PollPump.drive",
                       "s.ReversedPump.drive"})


def test_stale_install_is_a_lost_update_proposal(si):
    props = propose_slices(si.index, facts=si.facts, patterns=lambda ix: si.patterns,
                           census_risk=si.census_risk, history_root=None)
    hits = [p for p in props if p.track == "pattern" and "atomicity" in p.meta_patterns
            and any(s.kind == "pattern" and "stale-install" in s.source for s in p.signals)]
    assert hits and any("s.StalePump.pump" in p.functions for p in hits)


def _fork_raw() -> dict:
    """``main`` calls ``f0`` then ``g0``; ``f0`` calls ``f1``."""
    from deixon_engine.facts.raw import RAW_VERSION

    def fn(q, calls):
        return {"q": q, "kind": "method", "public": q == "p.C.main", "file": "p/C.java",
                "class": "p.C", "calls": calls, "accesses": [], "acquires": []}

    def call(t):
        return {"status": "proj", "targets": [t], "args": [], "line": 1, "held": []}

    return {"dxfacts_raw": RAW_VERSION, "language": "java",
            "functions": [fn("p.C.main", [call("p.C.f0"), call("p.C.g0")]),
                          fn("p.C.f0", [call("p.C.f1")]),
                          fn("p.C.g0", []),
                          fn("p.C.f1", [])],
            "classes": [], "starts": []}


def test_region_lists_functions_in_visit_order():
    # a characterization test (passes before and after the optimization): region order is observable (ordered Site
    # lists), so the membership-index optimization must keep the visit order byte for byte
    from deixon_engine.queries import JavaQueries

    q = JavaQueries(".", _fork_raw())
    assert q.region("p.C.main") == ["p.C.main", "p.C.g0", "p.C.f0", "p.C.f1"]
    assert q.region("p.C.main") is q.region("p.C.main")
