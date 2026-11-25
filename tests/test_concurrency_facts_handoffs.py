"""Static concurrency facts (src/deixon_engine/index/concurrency.py): hand-off contexts (executors,
timers, asyncio loops, project event loops), stored-callable dispatch, writes the facts used to miss
(heapq/bisect, Event.set/clear) and blocking calls.

Every fixture is a small synthetic package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

POOLS = '''
import threading
import time
from concurrent.futures import ThreadPoolExecutor


class Worker:
    def __init__(self):
        self._one = ThreadPoolExecutor(max_workers=1)
        self._many = ThreadPoolExecutor(max_workers=4)
        self.a = 0
        self.b = 0

    def run_one(self):
        self._one.submit(self._inc_a)
        self._one.submit(self._dec_a)

    def run_many(self):
        self._many.submit(self._inc_b)
        self._many.submit(self._dec_b)

    def _inc_a(self):
        self.a = self.a + 1

    def _dec_a(self):
        self.a = self.a - 1

    def _inc_b(self):
        self.b = self.b + 1

    def _dec_b(self):
        self.b = self.b - 1

    def later(self):
        t = threading.Timer(1.0, self._tick)
        t.start()
        return t

    def _tick(self):
        return 1

    def stop(self):
        self._many.shutdown(wait=True)            # SHUTDOWN-WAIT
        self._one.shutdown(wait=False)            # SHUTDOWN-NOWAIT
        time.sleep(0.1)                           # SLEEP
'''

ASYNC = '''
import asyncio


class Bridge:
    def __init__(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop
        self.n = 0

    def poke(self):
        self._loop.call_soon_threadsafe(self._on_poke)
        self._loop.call_later(1.0, self._on_poke)

    def _on_poke(self):
        self.n += 1
'''

LOOPS = '''
import collections
import heapq
import threading


class _Timeout:
    def __init__(self, deadline, callback):
        self.deadline = deadline
        self.callback = callback


class Loop:
    def __init__(self):
        self._callbacks = collections.deque()
        self._heap = []
        self._stopping = False

    def add_callback_threadsafe(self, callback):
        self._callbacks.append(callback)

    add_callback = add_callback_threadsafe

    def call_later(self, delay, callback):
        heapq.heappush(self._heap, _Timeout(delay, callback))

    def run(self):
        while not self._stopping:
            self.process()

    def process(self):
        for _ in range(len(self._callbacks)):
            cb = self._callbacks.popleft()
            cb()
        ready = []
        while self._heap and self._heap[0].deadline <= 0:
            t = heapq.heappop(self._heap)
            ready.append(t)
        for t in ready:
            t.callback()
            t.callback = None


class Client:
    """Hands work to a loop that a thread of its own runs."""

    def __init__(self):
        self._lock = threading.Lock()
        self._loop = Loop()
        self.state = 0
        self._thread = threading.Thread(target=self._loop.run)
        self._thread.start()

    def request(self):
        with self._lock:
            self._loop.add_callback(self._on_done)       # HANDOFF-UNDER-LOCK

    def _on_done(self):
        self.state = 1                                    # ON-DONE-WRITE

    def schedule(self, fn):
        self._loop.call_later(0, fn)

    def later(self):
        self.schedule(self._on_timer)

    def _on_timer(self):
        self.state = 2

    def close(self):
        self._thread.join()                               # JOIN-LOOP


class Bare:
    """A loop that no thread start runs: some caller thread runs it."""

    def __init__(self):
        self._loop = Loop()
        self.x = 0

    def go(self):
        self._loop.add_callback_threadsafe(self._on_go)

    def _on_go(self):
        self.x = 1

    def pump(self):
        self._loop.run()


class Signal:
    """An observer: notify() calls its listeners on the caller's thread, no loop runs it."""

    def __init__(self):
        self._listeners = []
        self.seen = 0

    def connect(self, fn):
        self._listeners.append(fn)

    def notify(self):
        for fn in self._listeners:
            fn()

    def setup(self):
        self.connect(self._on_signal)

    def _on_signal(self):
        self.seen += 1


class Eager:
    """Named like a hand-off, but calls the callable at once: a plain call."""

    def add_callback(self, cb):
        cb()

    def use(self):
        self.add_callback(self._now)

    def _now(self):
        return 1
'''

BARE = '''
import collections
import threading


class Reactor:
    def __init__(self):
        self._ready = collections.deque()
        self._lock = threading.Lock()
        self._running = True

    def defer(self, fn):
        with self._lock:
            self._ready.append(fn)

    def run_forever(self):
        while self._running:
            self._tick()

    def _tick(self):
        while self._ready:
            self._ready.popleft()()


class Service:
    def __init__(self):
        self._reactor = Reactor()
        self.count = 0

    def bump(self):
        self._reactor.defer(self._on_bump)

    def _on_bump(self):
        self.count += 1                                   # BUMP-WRITE

    def reset(self):
        self.count = 0

    def serve(self):
        self._reactor.run_forever()
'''

WRITES = '''
import bisect
import heapq
import queue
import threading


class Item:
    def __init__(self, k):
        self.k = k
        self.done = False


class Sched:
    def __init__(self):
        self._heap = []
        self._sorted = []
        self._ev = threading.Event()
        self._lock = threading.Lock()
        self._q = queue.Queue()
        self.v = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def push(self, k):
        heapq.heappush(self._heap, Item(k))               # HEAPPUSH
        bisect.insort(self._sorted, k)                    # INSORT

    def pop(self):
        it = heapq.heappop(self._heap)                    # HEAPPOP
        it.done = True                                    # ELEMENT-WRITE
        heapq.heapify(self._heap)                         # HEAPIFY

    def signal(self):
        self._ev.set()                                    # EVENT-SET
        self._ev.clear()                                  # EVENT-CLEAR

    def _run(self):
        self._ev.wait()                                   # EVENT-WAIT
        self._q.get()                                     # QUEUE-GET
        self._q.get(block=False)                          # QUEUE-NOWAIT
        self.v = 1

    def local_event(self):
        ready = threading.Event()

        def _cb():
            ready.set()                                   # LOCAL-SET
        threading.Thread(target=_cb).start()
        ready.wait(timeout=5)                             # LOCAL-WAIT

    def _helper(self):
        self._ev.wait()

    def step(self):
        self._helper()                                    # CALL-BLOCKING-HELPER
        self.v = 2                                        # WRITE-AFTER-HELPER

    def _quiet(self):
        return 0

    def step_quiet(self):
        self._quiet()                                     # CALL-QUIET-HELPER
        self.v = 3                                        # WRITE-AFTER-QUIET
'''


def line_of(text: str, tag: str) -> int:
    return next(i for i, l in enumerate(textwrap.dedent(text).splitlines(), 1) if tag in l)


@pytest.fixture(scope="module")
def facts(tmp_path_factory):
    root = tmp_path_factory.mktemp("conc_handoff")
    pkg = root / "hp"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    for name, src in (("pools", POOLS), ("aio", ASYNC), ("loops", LOOPS), ("bare", BARE), ("writes", WRITES)):
        (pkg / f"{name}.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(root))


def ctx(facts, cid):
    return next((c for c in facts.contexts if c.id == cid), None)


def cand(facts, state):
    return next((c for c in facts.candidates if c.state == state), None)


def writes_at(facts, func, line):
    return [a for a in facts.functions[func]["accesses"] if a["rw"] == "write" and a["line"] == line]


# ----------------------------------------------------------------------------- thread-like hand-offs

def test_an_executor_attribute_is_one_pool_context_with_its_workers(facts):
    one = ctx(facts, "pool:hp.pools.Worker._one")
    many = ctx(facts, "pool:hp.pools.Worker._many")
    assert one is not None and many is not None
    assert one.kind == "thread" and one.handoff == "pool" and one.workers == 1
    assert sorted(one.entries) == ["hp.pools.Worker._dec_a", "hp.pools.Worker._inc_a"]
    assert many.workers == 4 and len(many.evidence) == 2


def test_tasks_of_a_one_worker_pool_do_not_race_each_other_but_of_a_many_worker_pool_do(facts):
    a, b = cand(facts, "hp.pools.Worker.a"), cand(facts, "hp.pools.Worker.b")
    assert a is None                                              # one worker: _inc_a and _dec_a never overlap
    assert b is not None and b.contexts == ["pool:hp.pools.Worker._many"]
    assert any("two workers of one executor" in n for n in b.notes)


def test_a_timer_is_a_thread_and_every_start_is_recorded_as_a_handoff(facts):
    h = facts.handoffs("hp.pools.Worker.later")
    assert [(x["targets"], x["kind"], x["contexts"]) for x in h] == \
        [(["hp.pools.Worker._tick"], "thread", ["thread:hp.pools.Worker._tick"])]
    sub = facts.handoffs("hp.pools.Worker.run_one")
    assert {x["contexts"][0] for x in sub} == {"pool:hp.pools.Worker._one"}
    assert facts.functions["hp.pools.Worker.run_one"]["handoffs"] == sub


# ----------------------------------------------------------------------------- asyncio loop hand-offs

def test_asyncio_loop_handoffs_run_on_the_loop_context(facts):
    c = ctx(facts, "loop:hp.aio.Bridge._loop")
    assert c is not None and c.kind == "callback" and c.model == "asyncio" and c.handoff == "loop"
    assert c.entries == ["hp.aio.Bridge._on_poke"] and len(c.evidence) == 2
    assert "caller" not in facts.contexts_reaching("hp.aio.Bridge._on_poke")


# ----------------------------------------------------------------------------- project event loops

def test_a_callable_queued_on_a_thread_run_loop_runs_in_that_thread(facts):
    reach = facts.contexts_reaching("hp.loops.Client._on_done")
    assert set(reach) == {"thread:hp.loops.Loop.run"}
    assert reach["thread:hp.loops.Loop.run"] == frozenset()      # not under the lock it was handed off under


def test_a_handoff_is_not_a_call_edge_and_carries_the_locks_it_was_made_under(facts):
    d = facts.functions["hp.loops.Client.request"]
    assert not any("hp.loops.Client._on_done" in c["targets"] for c in d["calls"])
    [h] = d["handoffs"]
    assert h["targets"] == ["hp.loops.Client._on_done"] and h["kind"] == "loop"
    assert h["contexts"] == ["thread:hp.loops.Loop.run"] and h["locks"] == ["hp.loops.Client._lock"]
    assert h["slots"] == ["hp.loops.Loop._callbacks"] and h["confidence"] == "structure+name"
    assert facts.entry_locks("hp.loops.Client._on_done") == frozenset()
    w = writes_at(facts, "hp.loops.Client._on_done", line_of(LOOPS, "ON-DONE-WRITE"))
    assert w and w[0]["locks_with_entry"] == []


def test_the_drain_is_a_dispatch_edge_to_the_union_of_the_queued_callables(facts):
    drains = [c for c in facts.functions["hp.loops.Loop.process"]["calls"] if c["status"].startswith("drain:")]
    by_slot = {c["status"]: set(c["targets"]) for c in drains}
    assert by_slot["drain:hp.loops.Loop._callbacks"] == {"hp.loops.Client._on_done", "hp.loops.Bare._on_go"}
    # forwarded through a wrapper parameter and stored on a timer object popped from a heap
    assert by_slot["drain:hp.loops._Timeout.callback"] == {"hp.loops.Client._on_timer"}
    assert set(facts.contexts_reaching("hp.loops.Client._on_timer")) >= {"thread:hp.loops.Loop.run"}
    assert "caller" not in facts.contexts_reaching("hp.loops.Client._on_timer")


def test_a_loop_no_thread_runs_is_a_marked_caller_context(facts):
    loop = ctx(facts, "loop:hp.bare.Reactor")
    assert loop is not None and loop.kind == "caller" and loop.loop_thread and loop.handoff == "loop"
    assert loop.entries == ["hp.bare.Reactor._tick"]
    assert set(facts.contexts_reaching("hp.bare.Service._on_bump")) == {"loop:hp.bare.Reactor"}
    # the loop thread and the user's threads are distinct contexts: reset() races the queued _on_bump
    c = cand(facts, "hp.bare.Service.count")
    assert c is not None and c.kind == "cross-context" and c.contexts == ["caller", "loop:hp.bare.Reactor"]
    # Bare's loop is Loop, which Client's thread runs: its callables run there
    assert "thread:hp.loops.Loop.run" in facts.contexts_reaching("hp.loops.Bare._on_go")
    assert "caller" not in facts.contexts_reaching("hp.loops.Bare._on_go")
    assert ctx(facts, "loop:hp.loops.Loop") is None


def test_an_observer_is_not_an_event_loop(facts):
    d = facts.functions["hp.loops.Signal.notify"]
    statuses = [c["status"] for c in d["calls"] if "hp.loops.Signal._on_signal" in c["targets"]]
    assert statuses and all(s.startswith("dispatch:") for s in statuses)
    assert "caller" in facts.contexts_reaching("hp.loops.Signal._on_signal")
    assert facts.handoffs("hp.loops.Signal.setup") == []


def test_a_method_named_like_a_handoff_that_calls_at_once_is_a_call(facts):
    assert facts.handoffs("hp.loops.Eager.use") == []
    assert any("hp.loops.Eager._now" in c["targets"] for c in facts.functions["hp.loops.Eager.use"]["calls"])


def test_a_class_level_method_alias_resolves(facts):
    calls = facts.functions["hp.loops.Bare.go"]["calls"]
    assert any(c["targets"] == ["hp.loops.Loop.add_callback_threadsafe"] for c in calls)


# ----------------------------------------------------------------------------- writes

@pytest.mark.parametrize("func,tag,state,via", [
    ("push", "HEAPPUSH", "hp.writes.Sched._heap", "heappush"),
    ("push", "INSORT", "hp.writes.Sched._sorted", "insort"),
    ("pop", "HEAPPOP", "hp.writes.Sched._heap", "heappop"),
    ("pop", "HEAPIFY", "hp.writes.Sched._heap", "heapify"),
    ("pop", "ELEMENT-WRITE", "hp.writes.Item.done", "attribute"),
    ("signal", "EVENT-SET", "hp.writes.Sched._ev", "set"),
    ("signal", "EVENT-CLEAR", "hp.writes.Sched._ev", "clear"),
    ("local_event._cb", "LOCAL-SET", "hp.writes.Sched.local_event.ready", "set"),
])
def test_module_function_heap_and_sync_object_writes(facts, func, tag, state, via):
    ws = writes_at(facts, f"hp.writes.Sched.{func}", line_of(WRITES, tag))
    assert (state, via) in [(w["state"], w["via"]) for w in ws], ws


def test_event_wait_is_a_read_and_sync_object_accesses_form_no_candidate(facts):
    rs = [a for a in facts.functions["hp.writes.Sched._run"]["accesses"]
          if a["line"] == line_of(WRITES, "EVENT-WAIT") and a["via"] == "wait"]
    assert [r["rw"] for r in rs] == ["read"]
    assert cand(facts, "hp.writes.Sched._ev") is None
    assert cand(facts, "hp.writes.Sched.local_event.ready") is None


# ----------------------------------------------------------------------------- blocking calls

def blocking(facts, func, tag=None, text=WRITES):
    bs = facts.blocking_calls(func, transitive=False)
    return [b for b in bs if tag is None or b["line"] == line_of(text, tag)]


def test_blocking_calls_are_recorded_with_what_they_wait_on(facts):
    [w] = blocking(facts, "hp.writes.Sched._run", "EVENT-WAIT")
    assert (w["op"], w["on"], w["timeout"]) == ("wait", "Event", False)
    assert "caller" in w["waits_on"]                              # signal() is public: the callers set it
    [g] = blocking(facts, "hp.writes.Sched._run", "QUEUE-GET")
    assert (g["op"], g["on"]) == ("queue-get", "Queue")
    assert blocking(facts, "hp.writes.Sched._run", "QUEUE-NOWAIT") == []
    [lw] = blocking(facts, "hp.writes.Sched.local_event", "LOCAL-WAIT")
    assert lw["timeout"] is True and lw["waits_on"] == ["thread:hp.writes.Sched.local_event._cb"]


def test_join_waits_on_the_thread_and_shutdown_on_the_pool(facts):
    [j] = blocking(facts, "hp.loops.Client.close", "JOIN-LOOP", LOOPS)
    assert (j["op"], j["on"], j["waits_on"]) == ("join", "Thread", ["thread:hp.loops.Loop.run"])
    [s] = blocking(facts, "hp.pools.Worker.stop", "SHUTDOWN-WAIT", POOLS)
    assert (s["op"], s["waits_on"]) == ("shutdown", ["pool:hp.pools.Worker._many"])
    assert blocking(facts, "hp.pools.Worker.stop", "SHUTDOWN-NOWAIT", POOLS) == []
    [z] = blocking(facts, "hp.pools.Worker.stop", "SLEEP", POOLS)
    assert z["op"] == "sleep"


def test_a_lock_taken_with_with_is_a_blocking_acquire(facts):
    bs = blocking(facts, "hp.loops.Client.request")
    assert [(b["op"], b["on"], b["call"]) for b in bs] == [("acquire", "Lock", "with self._lock")]


def test_blocking_through_a_callee_is_recorded_with_the_callee(facts):
    bs = facts.blocking_calls("hp.writes.Sched.step")
    assert [(b["op"], b["via"], b["line"]) for b in bs] == \
        [("wait", "hp.writes.Sched._helper", line_of(WRITES, "CALL-BLOCKING-HELPER"))]
    assert facts.functions["hp.writes.Sched.step"]["blocks_via"] == \
        [{"line": line_of(WRITES, "CALL-BLOCKING-HELPER"), "callee": "hp.writes.Sched._helper", "ops": ["wait"]}]
    assert facts.blocking_calls("hp.writes.Sched.step", transitive=False) == []


def test_a_call_that_blocks_inside_is_a_switch_point_after_its_effects(facts):
    sw, why = facts.switch_window("hp.writes.Sched.step", line_of(WRITES, "CALL-BLOCKING-HELPER"),
                                  line_of(WRITES, "WRITE-AFTER-HELPER"), "threads")
    assert sw is True and "blocks inside" in why
    sw, why = facts.switch_window("hp.writes.Sched.step_quiet", line_of(WRITES, "CALL-QUIET-HELPER"),
                                  line_of(WRITES, "WRITE-AFTER-QUIET"), "threads")
    assert sw is False                                             # a Python callee switches only at its RESUME
