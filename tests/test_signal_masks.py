"""Process-level concurrency, phase 4: signal masks at
start sites, inherited by new threads, and one gated rank signal (``index/signal_masks.py``, ``survey/slices.py``).

A typical ``__main__.main`` starts a log-watcher thread with the signals unblocked, installs handlers
and parks the main thread in ``os.waitpid(pid, 0)``: a signal another thread takes leaves the handler unrun. Each case
below sits beside its twin (blocked / unblocked start, unbounded / timed wait, inherited / unblocked by the thread
itself), so each test fails on an engine without signal masks (no ``signal_facts``) and on one that ignores the block, counts
a timed wait, drops inheritance, attaches the signal where it does not belong or lets it refute. The tests read only
public fields (``signal_facts``, ``candidates``, the proposals).

Every fixture is a small package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

import deixon_engine.index.concurrency as conc
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

CASES = '''
"""Signal-mask shapes (tests/test_signal_masks.py). Never imported or run."""
import os
import signal
import threading

SIGS = {signal.SIGINT, signal.SIGTERM}


def handler(signum, frame):
    return signum


def unblocked_wait(pid):
    running = True

    def watch():
        while running:                              # U-READ
            pass

    t = threading.Thread(target=watch)
    t.start()                                       # U-START
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    os.waitpid(pid, 0)                              # U-WAIT
    running = False                                 # U-STOP
    t.join()


def blocked_wait(pid):
    running = True

    def watch():
        while running:                              # B-READ
            pass

    signal.pthread_sigmask(signal.SIG_BLOCK, SIGS)
    t = threading.Thread(target=watch)
    t.start()                                       # B-START
    signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGS)
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    os.waitpid(pid, 0)                              # B-WAIT
    running = False                                 # B-STOP
    t.join()


def timed_wait():
    running = True

    def watch():
        while running:                              # T-READ
            pass

    t = threading.Thread(target=watch)
    t.start()                                       # T-START
    w = threading.Thread(target=idle)
    w.start()
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    while w.is_alive():
        w.join(timeout=1)                           # T-WAIT
    running = False                                 # T-STOP
    t.join(timeout=1)


def inner():
    return 0


def outer():
    b = threading.Thread(target=inner)
    b.start()                                       # I-INNER-START


def inherit_main(pid):
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGS)
    a = threading.Thread(target=outer)
    a.start()                                       # I-OUTER-START
    signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGS)
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    os.waitpid(pid, 0)                              # I-WAIT


def inner2():
    return 0


def outer2():
    signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGS)
    b = threading.Thread(target=inner2)
    b.start()                                       # C-INNER-START


def inherit_control(pid):
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGS)
    a = threading.Thread(target=outer2)
    a.start()                                       # C-OUTER-START
    signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGS)
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)
    os.waitpid(pid, 0)                              # C-WAIT


def idle():
    return 0


def no_handler_wait(pid):
    running = True

    def watch():
        while running:                              # N-READ
            pass

    t = threading.Thread(target=watch)
    t.start()                                       # N-START
    os.waitpid(pid, 0)                              # N-WAIT
    running = False
    t.join()


def lone_wait(pid):
    t = threading.Thread(target=idle)
    t.start()                                       # L-START
    signal.signal(signal.SIGTERM, handler)
    os.waitpid(pid, 0)                              # L-WAIT
'''

PKG = "sigapp.cases"
LABEL = "not confirmable, platform-dependent"


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("sigmask") / "sigmask"
    pkg = r / "sigapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Signal-mask fixtures."""\n')
    (pkg / "cases.py").write_text(textwrap.dedent(CASES))
    return r


@pytest.fixture(scope="module")
def facts(root):
    return concurrency_facts(build_index(root))


@pytest.fixture(scope="module")
def slices(root, facts):
    return propose_slices(build_index(root), root=root, patterns=None, history_root=None, facts=facts)


def line(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def start(facts, tag: str) -> dict:
    sf = getattr(facts, "signal_facts", {}) or {}
    got = [s for s in sf.get("starts", []) if s["start"] == f"sigapp/cases.py:{line(tag)}"]
    assert len(got) == 1, (tag, sf.get("starts"))
    return got[0]


def waits(facts, fn: str) -> list:
    sf = getattr(facts, "signal_facts", {}) or {}
    return [w for w in sf.get("waits", []) if w["function"] == f"{PKG}.{fn}"]


def signalled(slices, fn: str) -> list:
    """(proposal, signal) for every signal-mask signal naming ``fn``'s wait."""
    out = []
    for p in slices:
        for s in p.signals:
            if "signal delivery" in s.source and f"({PKG}.{fn})" in s.source:
                out.append((p, s))
    return out


def test_block_start_unblock_is_not_signalled(facts, slices):
    s = start(facts, "B-START")
    assert s["kind"] == "thread" and s["status"] == "blocked", s
    assert s["mask"] == ["{SIGINT, SIGTERM}"] and "unblocked_with_handlers" not in s["facts"]
    assert waits(facts, "blocked_wait") == []
    assert signalled(slices, "blocked_wait") == []
    # the candidate on the closure cell is there all the same, without the signal
    assert any(p.state == [f"{PKG}.blocked_wait.running"] for p in slices)


def test_unblocked_start_with_handlers_and_unbounded_wait_is_signalled(root, facts, slices, monkeypatch):
    s = start(facts, "U-START")
    assert s["status"] == "unblocked" and s["mask"] == ["{} (nothing blocked)"]
    assert "unblocked_with_handlers" in s["facts"]
    ws = waits(facts, "unblocked_wait")
    assert len(ws) == 1 and ws[0]["wait"] == f"sigapp/cases.py:{line('U-WAIT')}", ws
    assert ws[0]["call"] == "os.waitpid(pid, 0)" and ws[0]["handled"] == ["SIGINT", "SIGTERM"]
    assert ws[0]["contexts"] == [f"thread:{PKG}.unblocked_wait.watch"]
    assert LABEL in ws[0]["label"] and "FreeBSD/macOS" in ws[0]["label"]
    # the twin with no handler installed: the same start and wait, no signal (nothing waits to run)
    assert start(facts, "N-START")["status"] in ("nothing blocked", "unblocked")
    assert waits(facts, "no_handler_wait") == [] and signalled(slices, "no_handler_wait") == []
    got = signalled(slices, "unblocked_wait")
    assert len(got) == 1, got
    p, sig = got[0]
    assert p.state == [f"{PKG}.unblocked_wait.running"]
    assert sig.label.startswith(LABEL) and "os.waitpid(pid, 0)" in sig.detail
    # weighted like the project loops' no-window factor: half the cross-context weight times S
    st = next(iter(p.structure.values()))["factor"]
    assert abs(sig.contribution - 3.0 * 0.5 * st) < 1e-3
    # the signal raises the proposal (same id) against the engine without signal masks
    monkeypatch.setattr(conc, "SIGNAL_MASKS", False)
    off = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    q = next(x for x in off if x.id == p.id)
    assert p.score > q.score and not any("signal delivery" in x.source for x in q.signals)


def test_timed_join_is_not_signalled(facts, slices):
    s = start(facts, "T-START")
    assert s["status"] == "unblocked" and "unblocked_with_handlers" in s["facts"]   # the fact stands
    assert waits(facts, "timed_wait") == []                                          # but join(timeout=1) wakes
    assert signalled(slices, "timed_wait") == []
    assert any(p.state == [f"{PKG}.timed_wait.running"] for p in slices)


def test_thread_started_by_a_blocked_thread_inherits(facts):
    a = start(facts, "I-OUTER-START")
    b = start(facts, "I-INNER-START")
    assert a["status"] == "blocked" and b["status"] == "blocked", (a, b)
    assert b["mask"] == ["{SIGINT, SIGTERM}"]                    # outer() never blocks: it inherited the mask
    assert waits(facts, "inherit_main") == []
    # the twin: the started thread unblocks before it starts its own: that thread receives, and the wait fires
    assert start(facts, "C-OUTER-START")["status"] == "blocked"
    assert start(facts, "C-INNER-START")["status"] == "unblocked"
    ws = waits(facts, "inherit_control")
    assert len(ws) == 1 and any(f"cases.py:{line('C-INNER-START')}" in r and "started by the thread" in r
                                for r in ws[0]["receivers"]), ws


def test_never_a_candidate_alone_never_a_refutation(root, facts, slices, monkeypatch):
    ws = waits(facts, "lone_wait")
    assert len(ws) == 1                                          # the fact is there
    assert signalled(slices, "lone_wait") == []                  # but no candidate touches it: no proposal, no signal
    assert not any(f"{PKG}.lone_wait" in f for p in slices for f in p.functions)
    assert signalled(slices, "unblocked_wait")                   # (signal masks are on)
    monkeypatch.setattr(conc, "SIGNAL_MASKS", False)
    off_facts = concurrency_facts(build_index(root))
    off = propose_slices(build_index(root), root=root, patterns=None, history_root=None, facts=off_facts)
    # candidates and questions identical: signal masks add no candidate, drops none, changes no verdict
    key = lambda c: (c.state, c.kind, c.gil, c.gil_note, c.score, tuple(c.contexts), len(c.pairs), tuple(c.notes))  # noqa: E731
    assert sorted(map(key, facts.candidates)) == sorted(map(key, off_facts.candidates))
    assert [q.id for q in facts.questions] == [q.id for q in off_facts.questions]
    # the same proposals (ids), the same verdicts; a score (before diversity) only rises, and only where the signal is
    on = {p.id: p for p in slices}
    assert set(on) == {p.id for p in off}
    for q in off:
        p = on[q.id]
        assert p.gil == q.gil and p.state == q.state
        mine = any("signal delivery" in s.source for s in p.signals)
        assert (p.score_raw > q.score_raw) if mine else (p.score_raw == q.score_raw), (p.state, p.score_raw,
                                                                                         q.score_raw)
