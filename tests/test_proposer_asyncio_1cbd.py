"""Slice proposer: asyncio contexts that matter for ranking.

In an asyncio-only library every proposal used to say "gil: reachable" and carry "two user threads" caller-vs-caller
signals: synchronous code reached from tasks was judged by the thread rules, although on one event loop it never
suspends. A candidate whose every access runs on one loop (tasks, loop callbacks, caller code reached only through
coroutines, or any caller code of an asyncio-only package) is now ``one_loop``: its windows are judged by the asyncio
rules (a suspension between the check and the use), the proposal says ``gil: n/a (one event loop)``, and a window with
no suspension is "no window" (``concurrency.py`` module docstring, "One event loop"; ``slices.py``, ONE_LOOP_GIL).
Thread pairs keep the thread rules. Fixtures are synthetic, written to ``tmp_path`` and read statically, never run."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import ONE_LOOP_GIL, propose_slices

# a background task the library starts on itself, racing a public coroutine across an await (check-then-act);
# a second item that a task and three synchronous public writers touch with a call between check and use, but no
# await: GIL-reachable under the thread rules, no window on one loop
CONSUMER = """\
    import asyncio


    class Consumer:
        def __init__(self, loop):
            self._loop = loop
            self._pending = None
            self._offsets = {}
            self._task = asyncio.ensure_future(self._routine(), loop=loop)

        async def _routine(self):
            while True:
                if self._pending is None:
                    await asyncio.sleep(0.1)
                    self._pending = []
                self._bump()

        def _bump(self):
            if "n" not in self._offsets:
                self._log("bump")
                self._offsets = {"n": 1}

        def _log(self, m):
            print(m)

        async def subscribe(self, topics):
            self._pending = list(topics)

        def seek(self, n):
            self._log("seek")
            self._offsets = {"n": n}

        def reset(self):
            self._log("reset")
            self._offsets = {}
"""

# a caller-vs-caller sharing candidate: two synchronous public methods, no task, no thread-safety intent
REGISTRY = """\
    class Registry:
        def __init__(self):
            self._items = {}

        def add(self, k):
            if k not in self._items:
                self._note(k)
                self._items[k] = 1

        def drop(self, k):
            self._note(k)
            self._items = {}

        def _note(self, k):
            print(k)
"""

# the same task/coroutine pair without the await: on one loop nothing can run between the check and the use
NO_AWAIT = CONSUMER.replace("                    await asyncio.sleep(0.1)\n", "")

# a thread racing a public method (threads only)
THREADED = """\
    import threading


    class Worker:
        def __init__(self):
            self._count = 0

        def start(self):
            threading.Thread(target=self._run).start()

        def _run(self):
            while True:
                n = self._count
                self._log(n)
                self._count = n + 1

        def _log(self, n):
            print(n)

        def reset(self):
            self._count = 0
"""

# a task started through a project helper that passes its parameter to ensure_future
HELPER = """\
    import asyncio


    class Fetcher:
        def __init__(self):
            self._buf = None
            self._start(self._fetch_routine())

        def _start(self, coro):
            return asyncio.ensure_future(coro)

        async def _fetch_routine(self):
            while True:
                if self._buf is None:
                    await asyncio.sleep(1)
                    self._buf = []

        async def getone(self):
            self._buf = None
"""


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _run(root, files):
    _write(root, {"pkg/__init__.py": "", **files})
    index = build_index(str(root))
    facts = concurrency_facts(index)
    return facts, propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)


def _cand(facts, suffix):
    return next(c for c in facts.candidates if c.state.endswith(suffix))


def _prop(props, suffix):
    return next(p for p in props if any(s.endswith(suffix) for s in p.state))


def _race_labels(p):
    return [s.label for s in p.signals if s.kind == "race"]


def test_task_vs_user_coroutine_across_an_await_is_a_one_loop_candidate(tmp_path):
    facts, props = _run(tmp_path, {"pkg/consumer.py": CONSUMER, "pkg/registry.py": REGISTRY})
    assert facts.asyncio_only
    c = _cand(facts, "Consumer._pending")
    assert c.kind == "cross-context" and "caller" in c.contexts
    assert any(x.startswith("async-task:") and x.endswith("Consumer._routine") for x in c.contexts)
    assert c.one_loop and c.gil == "reachable" and "GIL n/a" in c.gil_note
    p = _prop(props, "Consumer._pending")
    assert p.gil == ONE_LOOP_GIL
    assert any(lab.startswith("one event loop: a suspension") for lab in _race_labels(p))
    assert not any("free-threaded" in lab or "needs sharing" in lab for lab in _race_labels(p))
    assert "on one event loop" in p.why
    # ranked above the caller-vs-caller sharing candidate
    reg = _prop(props, "Registry._items")
    assert p.rank < reg.rank


def test_one_loop_window_beats_a_thread_rule_window_without_an_await(tmp_path):
    """``_offsets`` has more writers (a higher structure factor) and, under the thread rules, a GIL-reachable window
    (a call between check and use); on one loop that window has no suspension, so the await race ranks above it."""
    facts, props = _run(tmp_path, {"pkg/consumer.py": CONSUMER})
    off = _cand(facts, "Consumer._offsets")
    assert off.one_loop and off.gil == "unreachable"
    assert off.caller_gil != "reachable"           # two user tasks cannot interleave without a suspension
    p_off, p_pend = _prop(props, "Consumer._offsets"), _prop(props, "Consumer._pending")
    assert p_off.gil == ONE_LOOP_GIL
    assert any("no window (no suspension" in lab for lab in _race_labels(p_off))
    assert p_pend.rank < p_off.rank


def test_same_pair_without_an_await_has_no_window(tmp_path):
    facts, props = _run(tmp_path, {"pkg/consumer.py": NO_AWAIT})
    c = _cand(facts, "Consumer._pending")
    assert c.one_loop and c.gil == "unreachable"
    assert "not a race on one event loop" in c.gil_note
    p = _prop(props, "Consumer._pending")
    assert p.gil == ONE_LOOP_GIL
    labs = _race_labels(p)
    assert labs and all(lab.startswith("one event loop: no window") for lab in labs)
    assert not any("free-threaded" in lab for lab in labs)


def test_thread_pair_keeps_the_thread_rules(tmp_path):
    facts, props = _run(tmp_path, {"pkg/worker.py": THREADED})
    assert not facts.asyncio_only
    c = _cand(facts, "Worker._count")
    assert not c.one_loop and c.gil == "reachable" and "GIL n/a" not in c.gil_note
    p = _prop(props, "Worker._count")
    assert p.gil == "reachable"
    assert not any(lab.startswith("one event loop") for lab in _race_labels(p))


def test_mixed_package_thread_pair_and_sync_caller_keep_thread_rules(tmp_path):
    """Threads and a loop in one package: the thread pair keeps the thread rules; coroutine-only code is on the loop.
    Since ``test_one_loop_scope_fc7f.py``: synchronous public code on an item that loop code uses and no
    thread context reaches (``_offsets``: the thread runs ``Worker._run`` only) is now assumed loop-side too."""
    facts, props = _run(tmp_path, {"pkg/worker.py": THREADED, "pkg/consumer.py": CONSUMER})
    assert not facts.asyncio_only
    assert not _cand(facts, "Worker._count").one_loop
    assert _cand(facts, "Worker._count").gil == "reachable"
    off = _cand(facts, "Consumer._offsets")     # seek/reset: synchronous public writers, thread-callable
    assert off.one_loop and "no thread context of the package reaches" in off.loop_note
    assert _cand(facts, "Consumer._pending").one_loop
    assert _prop(props, "Worker._count").gil == "reachable"


def test_task_started_through_a_helper_is_its_own_context(tmp_path):
    facts, _ = _run(tmp_path, {"pkg/fetcher.py": HELPER})
    ids = [c.id for c in facts.contexts]
    assert any(x.startswith("async-task:") and x.endswith("Fetcher._fetch_routine") for x in ids), ids
    assert not any(x.startswith("async-task:?") for x in ids), ids
    c = _cand(facts, "Fetcher._buf")
    assert c.kind == "cross-context" and c.one_loop and c.gil == "reachable"


def test_coroutine_handed_to_a_task_is_not_caller_code(tmp_path):
    """``Consumer.__init__`` is public and starts ``ensure_future(self._routine())``: the call only creates the
    coroutine, so the caller context does not reach the routine's body; no "two user tasks" pair is built on the task's
    own code (a ``Fetcher.__init__`` used to make the whole fetch routine caller code)."""
    facts, _ = _run(tmp_path, {"pkg/consumer.py": CONSUMER})
    c = _cand(facts, "Consumer._pending")
    caller_fns = {a.function for p in c.pairs + c.caller_pairs for a in p if a.context == "caller"}
    assert caller_fns == {"pkg.consumer.Consumer.subscribe"}, caller_fns
    task_fns = {a.function for p in c.pairs for a in p if a.context.startswith("async-task:")}
    assert task_fns == {"pkg.consumer.Consumer._routine"}
