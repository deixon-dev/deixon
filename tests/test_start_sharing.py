"""Process-level concurrency, phase 1: objects shared with a
started thread or pool task, by reachability, ordered by start and join (``index/start_sharing.py``).

A typical ``cli.main``: the log-watcher thread is given a FRESH list literal of pipe connections; the
watcher takes them back from ``multiprocessing.connection.wait`` and polls, reads and closes them; ``main`` closes the
same connections, through another list, BEFORE it joins the watcher. Its fixed version closes them AFTER the
join. Every "not shared" case here sits beside its shared twin, so each test fails on an engine without start sharing (no
candidate at all) and on one that over-shares.

Every fixture is a small package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

import deixon_engine.index.concurrency as conc
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CASES = '''
"""Start-sharing shapes (tests/test_start_sharing.py). Never imported or run."""
import functools
import multiprocessing
import multiprocessing.connection
import queue
import selectors
import threading
from threading import Thread


def watch(log, pipes):
    while pipes:
        try:
            for conn in multiprocessing.connection.wait(pipes, timeout=1):
                while conn.poll():
                    log.append(conn.recv_bytes())
        except (EOFError, OSError):
            pipes = [p for p in pipes if not p.closed]


def close_before_join(log):
    """The elements of a fresh list closed by the starter before the join."""
    workers = []
    for _ in range(2):
        r, w = multiprocessing.Pipe(duplex=False)
        workers.append(r)
    head, tail = multiprocessing.Pipe(duplex=False)
    t = Thread(target=watch, args=(log, [head, *workers]), daemon=False)
    t.start()
    for p in [head, tail, *workers]:
        p.close()                                   # CLOSE-BEFORE
    t.join()


def close_after_join(log):
    """Fixed: the same, closed after the join."""
    workers = []
    for _ in range(2):
        r, w = multiprocessing.Pipe(duplex=False)
        workers.append(r)
    head, tail = multiprocessing.Pipe(duplex=False)
    t = Thread(target=watch, args=(log, [head, *workers]), daemon=False)
    t.start()
    t.join()
    for p in [head, tail, *workers]:
        p.close()                                   # CLOSE-AFTER


def close_after_timed_join(log):
    """join(timeout) does not order: the thread may still run."""
    head, tail = multiprocessing.Pipe(duplex=False)
    t = Thread(target=watch, args=(log, [head]))
    t.start()
    t.join(timeout=1)
    head.close()                                    # CLOSE-TIMED


def close_after_loop_join(log):
    """Threads started and joined in loops: the join loop orders what follows it."""
    head, tail = multiprocessing.Pipe(duplex=False)
    threads = []
    for _ in range(2):
        t = Thread(target=watch, args=(log, [head]))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    head.close()                                    # CLOSE-LOOP-JOINED


def total(data):
    n = 0
    for v in data:
        n += v
    return n


def read_only():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    seen = data.count(2)                            # READ-ONLY
    t.join()
    return seen


def written_by_starter():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    data.append(4)                                  # STARTER-APPEND
    t.join()


def consume(q):
    while True:
        item = q.get()
        if item is None:
            return


def queue_handoff():
    q = queue.Queue()
    t = threading.Thread(target=consume, args=(q,))
    t.start()
    q.put(1)                                        # QUEUE-PUT
    q.put(None)
    t.join()


def drain(q):
    while q:
        q.pop()                                     # LIST-POP


def list_handoff():
    q = []
    t = threading.Thread(target=drain, args=(q,))
    t.start()
    q.append(1)                                     # LIST-APPEND
    t.join()


def fill(buf):
    buf.append(1)                                   # FILL


def closures():
    stop = False
    buf = []
    other = []
    third = []

    def loop():
        while not stop:                             # CELL-READ
            buf.append(0)                           # CAPTURED-APPEND
    t = threading.Thread(target=loop)
    t.start()
    t2 = threading.Thread(target=lambda: fill(other))
    t2.start()
    t3 = threading.Thread(target=functools.partial(fill, third))
    t3.start()
    buf.clear()                                     # STARTER-CLEAR
    other.clear()                                   # LAMBDA-CLEAR
    third.clear()                                   # PARTIAL-CLEAR
    stop = True                                     # CELL-WRITE
    t.join()


def finish(pipes):
    for conn in multiprocessing.connection.wait(pipes):
        conn.close()                                # WAIT-CLOSE


def selector_rule():
    r, w = multiprocessing.Pipe(duplex=False)
    t = threading.Thread(target=finish, args=([r],))
    t.start()
    ready = r.poll()                                # STARTER-POLL
    t.join()
    return ready


def via_selector(sel):
    for key, mask in sel.select():
        key.fileobj.close()                         # KEY-CLOSE


def selector_keys():
    """A watcher shape: the selector's keys give back the registered objects."""
    sel = selectors.DefaultSelector()
    r, w = multiprocessing.Pipe()
    sel.register(r, selectors.EVENT_READ)
    t = threading.Thread(target=via_selector, args=(sel,))
    t.start()
    r.send_bytes(b"x")                              # SEL-SEND
    t.join()


def via_queue(q):
    conn = q.get()
    conn.close()                                    # QUEUE-CLOSE


def queue_elements():
    """The queue is internally locked (no item), but what goes through it is the object put in."""
    q = queue.Queue()
    r, w = multiprocessing.Pipe()
    q.put(r)
    t = threading.Thread(target=via_queue, args=(q,))
    t.start()
    r.poll()                                        # QUEUE-POLL
    t.join()


def check_close(conn):
    if not conn.closed:                             # CHECK-CLOSED
        conn.close()                                # THEN-CLOSE


def starter_closes():
    a, b = multiprocessing.Pipe()
    t = threading.Thread(target=check_close, args=(a,))
    t.start()
    a.close()                                       # STARTER-CLOSE
    t.join()


class Counter:
    """An attribute race the existing rules find (not start sharing): unchanged by it."""

    def __init__(self):
        self.n = 0

    def bump(self):
        self.n += 1

    def run(self):
        t = threading.Thread(target=self.bump)
        t.start()
        self.n = 5
        t.join()
'''


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("sharestart") / "share"
    pkg = r / "shareapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Start-sharing fixtures."""\n')
    (pkg / "cases.py").write_text(textwrap.dedent(CASES))
    return r


@pytest.fixture(scope="module")
def facts(root):
    return concurrency_facts(build_index(root))


def line(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def cands(facts, starter: str):
    """The candidates on items start sharing names for objects of ``starter`` (``shareapp.cases.<starter>.<...>``)."""
    pre = f"shareapp.cases.{starter}."
    return [c for c in facts.candidates if c.state.startswith(pre)]


def pair_lines(c) -> set[tuple]:
    return {(a.function.rsplit(".", 1)[-1], a.line, a.rw) for p in c.pairs for a in p}


def test_fresh_list_element_closed_by_starter_is_shared(facts):
    cs = cands(facts, "close_before_join")
    states = sorted(c.state for c in cs)
    # the elements (each by its allocation site), not the fresh list literal that carried them
    assert any(s.endswith(".head@" + str(line("CLOSE-BEFORE") - 4)) for s in states), states
    assert any(".r@" in s for s in states), states
    assert not any("<list@" in s for s in states), states
    for c in cs:
        assert c.kind == "cross-context" and not c.depends_on_sharing
        assert set(c.contexts) == {"caller", "thread:shareapp.cases.watch"}
        lines = pair_lines(c)
        assert ("close_before_join", line("CLOSE-BEFORE"), "write") in lines
        assert any(f == "watch" for f, _, _ in lines)
        assert c.gil != "unreachable"
        assert any("shared with a started thread or pool task" in n for n in c.notes)


def test_join_ordered_use_not_shared(facts):
    assert cands(facts, "close_before_join")                 # the twin: before the join
    assert cands(facts, "close_after_join") == []            # the fixed version: after the join
    timed = cands(facts, "close_after_timed_join")           # join(timeout) orders nothing
    assert timed and ("close_after_timed_join", line("CLOSE-TIMED"), "write") in pair_lines(timed[0])
    assert cands(facts, "close_after_loop_join") == []       # joined in a loop over the started threads


def test_read_only_argument_not_shared(facts):
    assert cands(facts, "read_only") == []
    w = cands(facts, "written_by_starter")
    assert len(w) == 1 and ("written_by_starter", line("STARTER-APPEND"), "write") in pair_lines(w[0])


def test_queue_handoff_not_shared(facts):
    assert cands(facts, "queue_handoff") == []
    lst = cands(facts, "list_handoff")
    assert len(lst) == 1
    assert {("list_handoff", line("LIST-APPEND"), "write"), ("drain", line("LIST-POP"), "write")} <= pair_lines(lst[0])


def test_closure_capture_shared(facts):
    cs = {c.state.rsplit(".", 1)[-1]: c for c in cands(facts, "closures")}
    assert "stop" in cs, sorted(cs)                          # the closure cell, rebound before the join
    assert {("closures", line("CELL-WRITE"), "write"), ("loop", line("CELL-READ"), "read")} <= pair_lines(cs["stop"])
    buf = [c for k, c in cs.items() if k.startswith("buf@")]
    assert buf and {("closures", line("STARTER-CLEAR"), "write"),
                    ("loop", line("CAPTURED-APPEND"), "write")} <= pair_lines(buf[0])
    lam = [c for k, c in cs.items() if k.startswith("other@")]       # a lambda capture
    assert lam and {("closures", line("LAMBDA-CLEAR"), "write"), ("fill", line("FILL"), "write")} <= pair_lines(lam[0])
    par = [c for k, c in cs.items() if k.startswith("third@")]       # functools.partial
    assert par and {("closures", line("PARTIAL-CLEAR"), "write"), ("fill", line("FILL"), "write")} <= pair_lines(par[0])


def test_selector_rule_element_returned_by_wait(facts):
    """Elements come back from ``multiprocessing.connection.wait``, a selector's keys and
    ``queue.get``: the watcher closes what the library call returned."""
    cs = cands(facts, "selector_rule")
    assert len(cs) == 1 and cs[0].state.startswith("shareapp.cases.selector_rule.r@")
    assert {("selector_rule", line("STARTER-POLL"), "read"), ("finish", line("WAIT-CLOSE"), "write")} <= pair_lines(cs[0])
    sk = cands(facts, "selector_keys")                       # selectors: key.fileobj is the registered object
    assert len(sk) == 1 and sk[0].state.startswith("shareapp.cases.selector_keys.r@")
    assert {("selector_keys", line("SEL-SEND"), "read"), ("via_selector", line("KEY-CLOSE"), "write")} <= pair_lines(sk[0])
    qe = cands(facts, "queue_elements")                      # queue.get gives back what was put
    assert len(qe) == 1 and qe[0].state.startswith("shareapp.cases.queue_elements.r@")
    assert {("queue_elements", line("QUEUE-POLL"), "read"), ("via_queue", line("QUEUE-CLOSE"), "write")} <= pair_lines(qe[0])


def test_pair_never_refuted(root, facts, monkeypatch):
    # a check-then-close the thread rules call GIL-unreachable: an I/O object is relabelled toward n/a, never refuted
    cs = cands(facts, "starter_closes")
    assert len(cs) == 1
    c = cs[0]
    assert ("check_close", line("THEN-CLOSE"), "write") in pair_lines(c)
    assert c.gil != "unreachable" and "GIL n/a" in c.gil_note
    assert any(w.switch is False for w in c.windows)          # what the thread rules alone would have said
    # nothing start sharing does removes or changes another candidate
    monkeypatch.setattr(conc, "START_SHARING", False)
    off = concurrency_facts(build_index(root))
    assert not any(c.state.startswith("shareapp.cases.") and "@" in c.state for c in off.candidates)
    mine = {c.state for c in facts.candidates if any("shared with a started thread or pool task" in n for n in c.notes)}
    on = [c for c in facts.candidates if c.state not in mine]
    assert "shareapp.cases.Counter.n" in {c.state for c in on}
    key = lambda c: (c.state, c.kind, c.gil, c.score, tuple(c.contexts), len(c.pairs), tuple(c.notes))  # noqa: E731
    assert sorted(map(key, on)) == sorted(map(key, off.candidates))
