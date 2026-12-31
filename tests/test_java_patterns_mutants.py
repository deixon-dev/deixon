"""Mutation checks for the Java pattern detectors (``facts/java_patterns.py``).

Every Java detector has a constructed fixture pair in this module: a positive case that must be
reported and a negative control that must stay quiet. The fixture is written to a temporary tree,
extracted once, and run through the shipped detector module. ``EXPECTED`` is the hand-written set
of ``(kind, function)`` positives; the detector's kind list is not imported.

Each row in ``MUTANTS`` names one patch. The detector rows delete one rule in a copy of the
shipped source, load the copy under a scratch name and run it on the same fixture, where the
expectations must fail. The fixture-pair row removes one negative half of a fixture pair from a
copy of the tree and shows that the pair check goes red while the positive still fires.
"""

from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.facts import java_patterns as jp_mod
from deixon_engine.facts.java_patterns import java_patterns
from deixon_engine.index.java import JAR, extract, java_inputs

SRC = Path(jp_mod.__file__)

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

DETECTOR_KINDS = (
    "lock-order-cycle",
    "split-critical-section",
    "partial-update-on-throw",
    "dynamic-lock-order",
    "argument-reread",
    "stale-install",
    "arithmetic-retry",
    "wait-cycle",
    "reentrant-protocol-mutates-shared-resource",
)

PROPERTIES = {
    "lock-order-cycle": "deadlock freedom",
    "split-critical-section": "lost update",
    "partial-update-on-throw": "lost update",
    "dynamic-lock-order": "deadlock freedom",
    "argument-reread": "lost update",
    "stale-install": "lost update",
    "arithmetic-retry": "lost update",
    "wait-cycle": "deadlock freedom",
    "reentrant-protocol-mutates-shared-resource": "exactly-once",
}

FIXTURE_FILES = {
    "order/OrderDesk.java": """package order;

public class OrderDesk {
    private final Object alpha = new Object();
    private final Object beta = new Object();
    int counter;

    void first() {
        synchronized (alpha) {
            synchronized (beta) {
                counter++;
            }
        }
    }

    void second() {
        synchronized (beta) {
            synchronized (alpha) {
                counter--;
            }
        }
    }

    void solo() {
        synchronized (alpha) {
            counter++;
        }
    }
}
""",
    "split/SplitLedger.java": """package split;

public class SplitLedger {
    private final Object gate = new Object();
    private final Object other = new Object();
    int balance;
    int seen;

    void checkThenWrite() {
        int local;
        synchronized (gate) {
            local = balance;
        }
        synchronized (gate) {
            balance = local + 1;
        }
    }

    void oneBlock() {
        synchronized (gate) {
            seen = balance + 1;
        }
    }

    void otherLock() {
        int local;
        synchronized (gate) {
            local = seen;
        }
        synchronized (other) {
            seen = local + 1;
        }
    }
}
""",
    "thrower/ThrowDesk.java": """package thrower;

public class ThrowDesk {
    private final Object gate = new Object();
    int debits;
    int credits;

    void audit() throws Exception {
        throw new Exception("stop");
    }

    void commit() throws Exception {
        synchronized (gate) {
            debits += 1;
            audit();
            credits += 1;
        }
    }

    void failFirst() throws Exception {
        synchronized (gate) {
            audit();
            debits += 1;
            credits += 1;
        }
    }
}
""",
    "mover/Mover.java": """package mover;

public class Mover {
    long position;

    static void push(Mover first, Mover second) {
        synchronized (first) {
            synchronized (second) {
                first.position = second.position + 1;
            }
        }
    }

    static void same(Mover only) {
        synchronized (only) {
            synchronized (only) {
                only.position += 1;
            }
        }
    }
}
""",
    "trace/TraceReader.java": """package trace;

public class TraceReader {
    int measure(Throwable problem) {
        int count = problem.getStackTrace().length;
        return count + problem.getStackTrace().length;
    }

    int once(Throwable fault) {
        return fault.getStackTrace().length;
    }

    int local() {
        Throwable mine = new Throwable();
        return mine.getStackTrace().length + mine.getStackTrace().length;
    }
}
""",
    "pump/Pump.java": """package pump;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;

public class Pump {
    private final ConcurrentLinkedQueue<String> slots = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> active = new AtomicReference<>();

    boolean isDone() {
        return active.get() != null;
    }

    void place() {
        String head = slots.peek();
        active.compareAndSet(null, head);
    }

    void guarded() {
        String head = slots.peek();
        active.compareAndSet(null, head);
        if (isDone()) {
            slots.remove();
        }
    }

    void evict() {
        slots.remove();
    }
}
""",
    "retry/Backoff.java": """package retry;

public class Backoff {
    private long retryAt;

    void schedule(long baseMs) {
        long capped = Math.min(baseMs, 5000L);
        retryAt = System.currentTimeMillis() + capped;
    }

    void scheduleJittered(long baseMs, java.util.Random rng) {
        long capped = Math.min(baseMs, 5000L) + rng.nextInt(50);
        retryAt = System.currentTimeMillis() + capped;
    }

    void plainWrite(long baseMs) {
        long capped = Math.min(baseMs, 5000L);
        lastDelay = capped;
    }

    private long lastDelay;

    Backoff() {
        retryAt = Math.min(1L, 2L);
    }
}
""",
    "harbor/Sluice.java": """package harbor;

public class Sluice {
    private boolean raised = false;

    public synchronized void awaitOpen() throws InterruptedException {
        while (!raised) {
            wait();
        }
    }

    public synchronized void release() {
        raised = true;
        notifyAll();
    }
}
""",
    "harbor/Controller.java": """package harbor;
import far.Registry;

public class Controller {
    private final Sluice sluice;
    private final Registry registry;

    public Controller(Sluice sluice, Registry registry) {
        this.sluice = sluice;
        this.registry = registry;
    }

    public void stopAll() {
        registry.close();
    }

    public void shutdown() throws Exception {
        stopAll();
        sluice.release();
    }
}
""",
    "beacon/Agent.java": """package beacon;
import far.PluginBase;
import harbor.Sluice;

public class Agent extends PluginBase {
    private final Sluice sluice;

    public Agent(Sluice sluice) {
        this.sluice = sluice;
    }

    public void onTick() throws InterruptedException {
        sluice.awaitOpen();
    }
}
""",
    "harbor/TimedSluice.java": """package harbor;

public class TimedSluice {
    private boolean open = false;

    public synchronized void awaitBriefly() throws InterruptedException {
        while (!open) {
            wait(50);
        }
    }

    public synchronized void release() {
        open = true;
        notifyAll();
    }
}
""",
    "harbor/BareSluice.java": """package harbor;

public class BareSluice {
    public synchronized void awaitAlways() throws InterruptedException {
        wait();
    }
}
""",
    "reentrant/GoodSession.java": """package reentrant;

public class GoodSession {
    private boolean active = false;
    private int cursor = 0;

    public GoodSession iterator() {
        if (active) {
            return this;
        }
        active = true;
        cursor = 0;
        return this;
    }
}
""",
    "reentrant/BadSession.java": """package reentrant;

public class BadSession {
    private int cursor = -1;

    public BadSession iterator() {
        cursor = 0;
        return this;
    }
}
""",
}

#: The hand-written positives: one ``(kind, function)`` per detector, matching the fixture.
EXPECTED = {
    ("lock-order-cycle", "order.OrderDesk.first"),
    ("split-critical-section", "split.SplitLedger.checkThenWrite"),
    ("partial-update-on-throw", "thrower.ThrowDesk.commit"),
    ("dynamic-lock-order", "mover.Mover.push"),
    ("argument-reread", "trace.TraceReader.measure"),
    ("stale-install", "pump.Pump.place"),
    ("arithmetic-retry", "retry.Backoff.schedule"),
    ("wait-cycle", "harbor.Sluice.awaitOpen"),
    ("reentrant-protocol-mutates-shared-resource", "reentrant.BadSession.iterator"),
}

#: The fixture pair per detector: (positive function, negative control function).
FIXTURE_PAIRS = {
    "lock-order-cycle": ("order.OrderDesk.first", "order.OrderDesk.solo"),
    "split-critical-section": ("split.SplitLedger.checkThenWrite", "split.SplitLedger.oneBlock"),
    "partial-update-on-throw": ("thrower.ThrowDesk.commit", "thrower.ThrowDesk.failFirst"),
    "dynamic-lock-order": ("mover.Mover.push", "mover.Mover.same"),
    "argument-reread": ("trace.TraceReader.measure", "trace.TraceReader.once"),
    "stale-install": ("pump.Pump.place", "pump.Pump.guarded"),
    "arithmetic-retry": ("retry.Backoff.schedule", "retry.Backoff.scheduleJittered"),
    "wait-cycle": ("harbor.Sluice.awaitOpen", "harbor.TimedSluice.awaitBriefly"),
    "reentrant-protocol-mutates-shared-resource": ("reentrant.BadSession.iterator", "reentrant.GoodSession.iterator"),
}

#: Extra negative shapes that must draw no finding at all.
QUIET = {
    "order.OrderDesk.solo",
    "split.SplitLedger.oneBlock",
    "split.SplitLedger.otherLock",
    "thrower.ThrowDesk.failFirst",
    "mover.Mover.same",
    "trace.TraceReader.once",
    "trace.TraceReader.local",
    "pump.Pump.guarded",
    "retry.Backoff.scheduleJittered",
    "retry.Backoff.plainWrite",
    "harbor.TimedSluice.awaitBriefly",
    "harbor.BareSluice.awaitAlways",
    "reentrant.GoodSession.iterator",
}

#: One source patch per detector, plus one fixture-pair patch. The keys are the rows the replay drives.
MUTANTS = {
    "lock-order-cycle rule deleted": (
        "    es = _edges(q)\n    cycles, truncated = _cycles(es)",
        "    es = _edges(q)\n    cycles, truncated = [], set()"),
    "split-critical-section rule deleted": (
        '                    if s2 is None or s2[1] <= s1[2] or (r["state"], lock) in seen:',
        "                    if True:"),
    "partial-update-on-throw rule deleted": (
        '                    if not later or _handled(g, t, w1["state"], later[0]["line"], writes):',
        "                    if True:"),
    "dynamic-lock-order rule deleted": (
        "        if len(mons) < 2:",
        "        if True:"),
    "argument-reread rule deleted": (
        "        if len(ss) < 2:",
        "        if True:"),
    "stale-install rule deleted": (
        "        if not half:",
        "        if True:"),
    "arithmetic-retry rule deleted": (
        "        if not caps:",
        "        if True:"),
    "wait-cycle rule deleted": (
        "            if not (states and notifies and writes):",
        "            if True:"),
    "reentrant-rule-deleted": (
        "        if reads:\n            continue                                    # guarded: reads an active flag before the write\n",
        "        if False:\n            continue\n"),
    "fixture-pair-reduced-to-one": (
        "    void solo() {\n        synchronized (alpha) {\n            counter++;\n        }\n    }",
        ""),
}

FIXTURE_ROW = "fixture-pair-reduced-to-one"

ROW_LABELS = {
    "lock-order-cycle rule deleted",
    "split-critical-section rule deleted",
    "partial-update-on-throw rule deleted",
    "dynamic-lock-order rule deleted",
    "argument-reread rule deleted",
    "stale-install rule deleted",
    "arithmetic-retry rule deleted",
    "wait-cycle rule deleted",
    "reentrant-rule-deleted",
    "fixture-pair-reduced-to-one",
}


def failures(found) -> list[str]:
    """What is wrong with a run over the fixture: a missing positive, or any extra finding."""
    got = {(p.kind, p.function) for p in found}
    return [f"missing {x}" for x in sorted(EXPECTED - got)] + [f"extra {x}" for x in sorted(got - EXPECTED)]


def line_of(rel: str, needle: str) -> int:
    return next(i for i, line in enumerate(FIXTURE_FILES[rel].splitlines(), 1) if needle in line)


def by(found, kind: str, function: str):
    return [p for p in found if p.kind == kind and p.function == function]


def check_fixture_pairs(found, raw):
    names = {f["q"] for f in raw["functions"]}
    hits = {(p.kind, p.function) for p in found}
    for kind, (positive, negative) in sorted(FIXTURE_PAIRS.items()):
        assert (kind, positive) in EXPECTED, f"{kind}: positive {positive} is not in EXPECTED"
        assert (kind, positive) in hits, f"{kind}: positive fixture {positive} did not fire"
        assert negative in names, f"{kind}: negative fixture {negative} is absent from the tree"
        assert (kind, negative) not in hits, f"{kind}: negative fixture {negative} fired"


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("rj_patterns") / "tree"
    for rel, text in FIXTURE_FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture(scope="module")
def raw(tree):
    return extract(tree)


@pytest.fixture(scope="module")
def found(raw, tree):
    return java_patterns(raw, tree)


# ----------------------------------------------------------------------------- the whole run

def test_exactly_the_positives(found):
    assert failures(found) == []


def test_fields_are_well_formed(found, tree):
    for p in found:
        assert p.kind in DETECTOR_KINDS and p.property == PROPERTIES[p.kind]
        assert p.file.endswith(".java") and (tree / p.file).is_file() and p.line > 0
        assert p.evidence and "\n" not in p.evidence


def test_every_detector_kind_has_a_positive(found):
    assert {p.kind for p in found} == set(DETECTOR_KINDS)


def test_java_inputs_wires_every_detector(tree):
    wired = {(p.kind, p.function) for p in java_inputs(tree).patterns}
    assert wired == EXPECTED


def test_every_detector_has_a_positive_and_a_negative_fixture(found, raw):
    check_fixture_pairs(found, raw)


def test_negative_controls_stay_quiet(found):
    quiet = {(kind, name) for kind in DETECTOR_KINDS for name in QUIET}
    assert {(p.kind, p.function) for p in found} & quiet == set()


# ----------------------------------------------------------------------------- per detector

def test_lock_order_cycle(found):
    [p] = by(found, "lock-order-cycle", "order.OrderDesk.first")
    assert p.line == line_of("order/OrderDesk.java", "synchronized (beta) {")
    assert p.state == "order.OrderDesk.alpha"
    assert p.property == "deadlock freedom"
    assert "cycle of 2" in p.evidence and "order.OrderDesk.second" in p.evidence
    assert not by(found, "lock-order-cycle", "order.OrderDesk.solo")


def test_split_critical_section(found):
    [p] = by(found, "split-critical-section", "split.SplitLedger.checkThenWrite")
    assert p.line == line_of("split/SplitLedger.java", "balance = local + 1;")
    assert p.state == "split.SplitLedger.balance"
    assert p.property == "lost update"
    assert "released between the check and the act" in p.evidence and "line 12" in p.evidence
    assert not by(found, "split-critical-section", "split.SplitLedger.oneBlock")
    assert not by(found, "split-critical-section", "split.SplitLedger.otherLock")


def test_partial_update_on_throw(found):
    [p] = by(found, "partial-update-on-throw", "thrower.ThrowDesk.commit")
    assert p.line == line_of("thrower/ThrowDesk.java", "audit();")
    assert p.state == "thrower.ThrowDesk.debits"
    assert p.property == "lost update"
    assert "which can throw" in p.evidence and "line 16" in p.evidence
    assert not by(found, "partial-update-on-throw", "thrower.ThrowDesk.failFirst")


def test_dynamic_lock_order(found):
    [p] = by(found, "dynamic-lock-order", "mover.Mover.push")
    assert p.line == line_of("mover/Mover.java", "synchronized (second) {")
    assert p.state == "mover.Mover"
    assert p.property == "deadlock freedom"
    assert "two mover.Mover objects" in p.evidence
    assert not by(found, "dynamic-lock-order", "mover.Mover.same")


def test_argument_reread(found):
    [p] = by(found, "argument-reread", "trace.TraceReader.measure")
    assert p.line == line_of("trace/TraceReader.java", "problem.getStackTrace()")
    assert p.state == "java.lang.Throwable.stackTrace"
    assert p.property == "lost update"
    assert "getStackTrace() is read at" in p.evidence and "line 6" in p.evidence
    assert p.functions == ()
    assert not by(found, "argument-reread", "trace.TraceReader.once")
    assert not by(found, "argument-reread", "trace.TraceReader.local")


def test_stale_install(found):
    [p] = by(found, "stale-install", "pump.Pump.place")
    assert p.line == line_of("pump/Pump.java", "active.compareAndSet(null, head);")
    assert p.state == "pump.Pump.active"
    assert p.property == "lost update"
    assert "slots.peek()" in p.evidence and "pump.Pump.evict" in p.evidence
    assert "nothing rechecks a done state" in p.evidence
    assert not by(found, "stale-install", "pump.Pump.guarded")


#: S01-shape constructed fixture (0.8.1 E1): the queue field is statically typed
#: ``Queue``, so the extractor resolves the completion-half ``remove(Object)`` to its
#: declaring interface ``java.util.Collection`` while ``peek`` stays ``java.util.Queue``.
#: Its own tree: the shared fixture's EXPECTED/pair pins count one positive per detector.
S01_FIXTURE_FILES = {
    "vpump/ValuePump.java": """package vpump;
import java.util.Queue;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.atomic.AtomicReference;

public class ValuePump {
    private final Queue<String> slots = new ConcurrentLinkedQueue<>();
    private final AtomicReference<String> active = new AtomicReference<>();

    boolean isDone() {
        return active.get() != null;
    }

    void place() {
        String head = slots.peek();
        active.compareAndSet(null, head);
    }

    void guarded() {
        String head = slots.peek();
        active.compareAndSet(null, head);
        if (isDone()) {
            slots.remove(head);
        }
    }

    void evict(String done) {
        slots.remove(done);
    }
}
""",
}


def s01_line_of(rel: str, needle: str) -> int:
    return next(i for i, line in enumerate(S01_FIXTURE_FILES[rel].splitlines(), 1) if needle in line)


@pytest.fixture(scope="module")
def s01_tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("rj_s01") / "tree"
    for rel, text in S01_FIXTURE_FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture(scope="module")
def s01_raw(s01_tree):
    return extract(s01_tree)


@pytest.fixture(scope="module")
def s01_found(s01_raw, s01_tree):
    return java_patterns(s01_raw, s01_tree)


def test_stale_install_collection_remove(s01_found, s01_raw):
    """The S01 shape must fire: Queue-typed field, peek + CAS install, remove(Object)
    completion half resolving to java.util.Collection. Misses pre-fix, fires post-fix."""
    removes = [c for g in s01_raw["functions"] for c in g.get("calls", [])
               if (c.get("method") or "") == "remove" and c.get("status") == "ext"]
    assert removes, "fixture has no ext remove call"
    assert {c.get("rtype") for c in removes} == {"java.util.Collection"}, (
        "S01 shape requires the remove(Object) rtype to be exactly java.util.Collection; "
        f"got {[c.get('rtype') for c in removes]}")
    [p] = by(s01_found, "stale-install", "vpump.ValuePump.place")
    assert p.line == s01_line_of("vpump/ValuePump.java", "active.compareAndSet(null, head);")
    assert p.state == "vpump.ValuePump.active"
    assert p.property == "lost update"
    assert "slots.peek()" in p.evidence and "vpump.ValuePump.evict" in p.evidence
    assert "nothing rechecks a done state" in p.evidence
    assert not by(s01_found, "stale-install", "vpump.ValuePump.guarded")


def test_arithmetic_retry(found):
    [p] = by(found, "arithmetic-retry", "retry.Backoff.schedule")
    assert p.line == line_of("retry/Backoff.java", "retryAt = System.currentTimeMillis() + capped;")
    assert p.state == "retry.Backoff.retryAt"
    assert p.property == "lost update"
    assert "Math.min" in p.evidence and "no jitter in sight" in p.evidence
    assert not by(found, "arithmetic-retry", "retry.Backoff.scheduleJittered")
    assert not by(found, "arithmetic-retry", "retry.Backoff.plainWrite")


def test_wait_cycle(found):
    [p] = by(found, "wait-cycle", "harbor.Sluice.awaitOpen")
    assert p.line == line_of("harbor/Sluice.java", "wait();")
    assert p.state == "harbor.Sluice.raised"
    assert p.property == "deadlock freedom"
    assert "waits for harbor.Sluice.release" in p.evidence and "registry.close()" in p.evidence
    assert "beacon.Agent.onTick" in p.evidence
    assert not by(found, "wait-cycle", "harbor.TimedSluice.awaitBriefly")
    assert not by(found, "wait-cycle", "harbor.BareSluice.awaitAlways")


def test_reentrant_protocol_mutates_shared_resource(found):
    [p] = by(found, "reentrant-protocol-mutates-shared-resource", "reentrant.BadSession.iterator")
    assert p.line == line_of("reentrant/BadSession.java", "cursor = 0;")
    assert p.state == "reentrant.BadSession.cursor"
    assert p.property == "exactly-once" and "reentrant protocol method" in p.evidence
    assert not by(found, "reentrant-protocol-mutates-shared-resource", "reentrant.GoodSession.iterator")


# ----------------------------------------------------------------------------- mutation checks

def load_mutant(source: str):
    name = "deixon_engine.facts._java_patterns_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "deixon_engine.facts"
    sys.modules[name] = mod
    try:
        exec(compile(source, str(SRC) + " (mutant)", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mod


def test_mutant_table_has_one_row_per_detector_and_the_fixture_pair_row():
    assert set(MUTANTS) == ROW_LABELS
    assert len(EXPECTED) == len(DETECTOR_KINDS)


def test_mutant_rows_and_fixture_pairs_match_detector_kinds():
    """One detector row and one fixture pair per kind, plus the single fixture-pair mutation row
    (Python's length-pin style)."""
    assert len(FIXTURE_PAIRS) == len(DETECTOR_KINDS)
    assert len(MUTANTS) == len(DETECTOR_KINDS) + 1


def test_the_fixture_is_unmutated_control(raw, tree, found):
    assert failures(found) == []
    assert failures(load_mutant(SRC.read_text()).java_patterns(raw, tree)) == []


@pytest.mark.parametrize("label", sorted(MUTANTS))
def test_mutant_is_caught(label, raw, tree, found, tmp_path):
    old, new = MUTANTS[label]
    if label == FIXTURE_ROW:
        rel = "order/OrderDesk.java"
        assert FIXTURE_FILES[rel].count(old) == 1, "fixture-pair site not found exactly once"
        reduced = tmp_path / "reduced"
        shutil.copytree(tree, reduced, ignore=shutil.ignore_patterns(".deixon"))
        target = reduced / rel
        text = target.read_text()
        assert text.count(old) == 1, "fixture-pair site not found exactly once in the copy"
        target.write_text(text.replace(old, new))
        mutant_raw = extract(reduced)
        mutant_found = java_patterns(mutant_raw, reduced)
        assert failures(mutant_found) == [], "the positive still fires after the pair is reduced"
        with pytest.raises(AssertionError):
            test_every_detector_has_a_positive_and_a_negative_fixture(mutant_found, mutant_raw)
        return
    source = SRC.read_text()
    assert source.count(old) == 1, f"mutation site for {label!r} not found exactly once"
    mutant = load_mutant(source.replace(old, new))
    failed = failures(mutant.java_patterns(raw, tree))
    assert failed, f"mutant {label!r} survived"
    if label == "wait-cycle rule deleted":
        assert "missing ('wait-cycle', 'harbor.Sluice.awaitOpen')" in failed
