"""Facts: threads running an asyncio loop, queues a worker thread drains, and at-fork callbacks.

1. A ``threading.Thread`` whose target runs ``asyncio.run(self._serve())`` runs that loop on its own thread, and the
callbacks the loop dispatches (``asyncio.start_unix_server(self._handle_client)``) run there too. The facts called the
handlers "caller context" (a control socket's server, say), so the bug became a sharing question the code
already answers. Now the thread context follows the coroutine and the server callback, the separate async-task context
is dropped, a library loop context bound to that thread's running loop (``self._loop = asyncio.get_running_loop()``;
``call_soon_threadsafe(self._shutdown)``) joins the thread, and a task started only on that loop is judged with the
thread by the one-loop rules.

2. An object put on a queue that a thread's loop pops and calls methods on is handed to that thread (a WSGI server:
``HTTPChannel.received`` -> ``server.add_task(self)`` -> ``queue.append`` ... ``handler_thread``: ``task =
queue.popleft(); task.service()``), by structure; the receiver of ``self.server.add_task`` has no class, and every
project ``add_task`` forwards its parameter to the queue (the spawner rule's name fallback).

3. ``os.register_at_fork`` callbacks run on the thread that calls ``os.fork()``.

Each rule test fails without these rules and passes now; the controls pass on both. Fixtures are
our own packages, written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _facts(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return concurrency_facts(build_index(str(root)))


def _ctx(f, cid):
    return next((c for c in f.contexts if c.id == cid), None)


def _cand(f, state):
    return next((c for c in f.candidates if c.state == state), None)


# ----------------------------------------------------------------------------- a thread running one asyncio loop

CTL = """\
    import asyncio
    import threading

    from pkg.handlers import Handlers


    class ControlServer:
        def __init__(self, arbiter):
            self.arbiter = arbiter
            self.handlers = Handlers(arbiter)
            self._loop = None
            self._server = None
            self._thread = None
            self.ticks = 0

        def start(self):
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

        def stop(self):
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._shutdown)

        def _shutdown(self):
            if self._server is not None:
                self._server.close()

        def _run_loop(self):
            asyncio.run(self._serve())

        async def _serve(self):
            self._loop = asyncio.get_running_loop()
            self._server = await asyncio.start_unix_server(self._handle_client, path="/tmp/ctl.sock")
            await self._server.serve_forever()

        async def _handle_client(self, reader, writer):
            line = await reader.readline()
            asyncio.create_task(self._tick())
            n = self.ticks
            await writer.drain()
            self.ticks = n + 1
            writer.write(self._dispatch(line))

        async def _tick(self):
            self.ticks = 0

        def _dispatch(self, line):
            return self.handlers.worker_add(1)
"""
HANDLERS = """\
    class Handlers:
        def __init__(self, arbiter):
            self.arbiter = arbiter

        def worker_add(self, n):
            old = self.arbiter.count
            self.arbiter.count = old + n
            return b"ok"
"""
ARBITER = """\
    from pkg.ctl import ControlServer


    class Arbiter:
        def __init__(self):
            self.count = 1
            self.ctl = None

        def run(self):
            self.ctl = ControlServer(self)
            self.ctl.start()

        def handle_ttin(self):
            self.count = self.count + 1
"""
T = "thread:pkg.ctl.ControlServer._run_loop"


def _ctl(tmp_path, extra=None):
    return _facts(tmp_path, {"pkg/ctl.py": CTL, "pkg/handlers.py": HANDLERS, "pkg/arbiter.py": ARBITER,
                             **(extra or {})})


def test_thread_runs_its_asyncio_loop_and_the_server_callbacks(tmp_path):
    f = _ctl(tmp_path)
    t = _ctx(f, T)
    assert t is not None and t.kind == "thread"
    reach = set(f._engine.closures[T][0])
    # the coroutine asyncio.run runs, the server's client callback, and what it calls, run on this thread
    assert {"pkg.ctl.ControlServer._serve", "pkg.ctl.ControlServer._handle_client",
            "pkg.handlers.Handlers.worker_add"} <= reach
    # its work is the thread's: no separate async-task context for _serve
    assert _ctx(f, "async-task:pkg.ctl.ControlServer._serve") is None
    assert "runs an asyncio event loop on this thread" in t.note


def test_the_handlers_race_the_main_thread_as_a_thread_not_a_sharing_question(tmp_path):
    c = _cand(_ctl(tmp_path), "pkg.arbiter.Arbiter.count")
    assert c is not None
    assert c.kind == "cross-context" and T in c.contexts and "caller" in c.contexts
    assert not c.depends_on_sharing and not c.one_loop
    assert any(a.function == "pkg.handlers.Handlers.worker_add" and a.context == T for p in c.pairs for a in p)


def test_a_library_loop_bound_to_the_threads_running_loop_is_that_thread(tmp_path):
    f = _ctl(tmp_path)
    assert _ctx(f, "loop:pkg.ctl.ControlServer._loop") is None
    assert "pkg.ctl.ControlServer._shutdown" in _ctx(f, T).entries
    hs = [h for h in f.handoffs("pkg.ctl.ControlServer.stop") if "pkg.ctl.ControlServer._shutdown" in h["targets"]]
    assert hs and all(h["contexts"] == [T] for h in hs)


def test_a_task_on_that_loop_is_one_loop_with_the_thread(tmp_path):
    """``_tick`` is a task the thread's loop runs; with ``_handle_client`` (the thread) it takes turns on one loop: the
    asyncio rules judge the window (``n = self.ticks; await ...; self.ticks = n + 1``: a suspension)."""
    f = _ctl(tmp_path)
    c = _cand(f, "pkg.ctl.ControlServer.ticks")
    assert c is not None and c.one_loop, (c and c.contexts)
    assert "the asyncio event loop the thread" in c.loop_note
    assert c.gil == "reachable"                                   # the await between the read and the write


def test_a_task_whose_state_another_thread_also_writes_gets_the_thread_rules(tmp_path):
    """The other half of "one-loop rules among its own tasks, thread rules against other threads": a public ``reset``
    (the user's threads) also writes ``ticks``: not one loop. Without these rules it was labelled one loop (no thread
    context reached ``ticks``, because the control thread reached nothing)."""
    ctl = CTL + """
        def reset(self):
            self.ticks = 0
"""
    c = _cand(_facts(tmp_path, {"pkg/ctl.py": ctl, "pkg/handlers.py": HANDLERS, "pkg/arbiter.py": ARBITER}),
              "pkg.ctl.ControlServer.ticks")
    assert c is not None and not c.one_loop and T in c.contexts


def test_control_asyncio_run_on_the_main_thread_stays_an_async_task(tmp_path):
    """Refuting control: ``asyncio.run`` called from public code (the user's thread) keeps its async-task context, and
    the caller context does not follow the coroutine or the server callback."""
    main = """\
        import asyncio


        class Main:
            def __init__(self):
                self.hits = 0

            def run(self):
                asyncio.run(self._serve())

            async def _serve(self):
                await asyncio.start_server(self._on_client, port=0)

            async def _on_client(self, reader, writer):
                self.hits = self.hits + 1
    """
    f = _facts(tmp_path, {"pkg/main.py": main})
    assert _ctx(f, "async-task:pkg.main.Main._serve") is not None
    assert "pkg.main.Main._serve" not in f._engine.closures["caller"][0]
    assert "pkg.main.Main._on_client" not in f._engine.closures["caller"][0]


# ----------------------------------------------------------------------------- a queue a worker thread drains

DISPATCH = """\
    import threading
    from collections import deque


    class Dispatcher:
        def __init__(self):
            self.queue = deque()
            self.lock = threading.Lock()
            self.cv = threading.Condition(self.lock)

        def start_new_thread(self, target, n):
            threading.Thread(target=target, args=(n,)).start()

        def set_thread_count(self, count):
            for n in range(count):
                self.start_new_thread(self.handler_thread, n)

        def handler_thread(self, n):
            while True:
                with self.lock:
                    while not self.queue:
                        self.cv.wait()
                    task = self.queue.popleft()
                task.service()

        def add_task(self, task):
            with self.lock:
                self.queue.append(task)
                self.cv.notify()
"""
SERVER = """\
    from pkg.task import Dispatcher


    class Server:
        def __init__(self):
            self.task_dispatcher = Dispatcher()
            self.task_dispatcher.set_thread_count(4)

        def add_task(self, task):
            self.task_dispatcher.add_task(task)
"""
CHANNEL = """\
    class Channel:
        def __init__(self, server):
            self.server = server
            self.requests = []
            self.will_close = False

        def received(self, data):
            if self.will_close:
                return
            self.requests.append(data)
            self.server.add_task(self)

        def service(self):
            while self.requests:
                self.requests.pop(0)
            self.will_close = True
"""
W = "thread:pkg.task.Dispatcher.handler_thread"


def _waitress(tmp_path, extra=None):
    return _facts(tmp_path, {"pkg/task.py": DISPATCH, "pkg/server.py": SERVER, "pkg/channel.py": CHANNEL,
                             **(extra or {})})


def test_a_queued_object_runs_its_methods_on_the_worker_thread(tmp_path):
    f = _waitress(tmp_path)
    assert "pkg.channel.Channel.service" in f._engine.closures[W][0]
    # a worker thread's work, not a caller entry
    assert "pkg.channel.Channel.service" not in _ctx(f, "caller").entries
    hs = [h for h in f.handoffs("pkg.channel.Channel.received") if h["kind"] == "queue"]
    assert hs and hs[0]["targets"] == ["pkg.channel.Channel.service"] and hs[0]["contexts"] == [W]
    assert hs[0]["confidence"] == "structure+name"


def test_the_channel_races_the_worker_as_a_thread_not_a_sharing_question(tmp_path):
    f = _waitress(tmp_path)
    for state in ("pkg.channel.Channel.will_close", "pkg.channel.Channel.requests"):
        c = _cand(f, state)
        assert c is not None and c.kind == "cross-context" and W in c.contexts and not c.depends_on_sharing, state


def test_control_a_same_named_method_that_does_not_forward_blocks_the_name_fallback(tmp_path):
    """Refuting control: another class's ``add_task`` keeps its argument to itself, so ``self.server.add_task`` (no
    class) may be either: nothing is dispatched to the worker."""
    other = """\
        class Recorder:
            def __init__(self):
                self.items = []

            def add_task(self, task):
                self.items.append(task)
    """
    f = _waitress(tmp_path, {"pkg/other.py": other})
    assert "pkg.channel.Channel.service" not in f._engine.closures[W][0]


def test_control_a_pop_outside_a_while_loop_is_no_drain(tmp_path):
    """Refuting control: the worker pops once, outside any while loop: no queue drain."""
    once = DISPATCH.replace("""\
            while True:
                with self.lock:
                    while not self.queue:
                        self.cv.wait()
                    task = self.queue.popleft()
                task.service()
""", """\
            with self.lock:
                self.cv.wait()
            task = self.queue.popleft()
            task.service()
""")
    assert once != DISPATCH
    f = _facts(tmp_path, {"pkg/task.py": once, "pkg/server.py": SERVER, "pkg/channel.py": CHANNEL})
    assert "pkg.channel.Channel.service" not in f._engine.closures[W][0]


# ----------------------------------------------------------------------------- at-fork callbacks

FORK = """\
    import os
    import threading

    _active = set()
    _state = {"registered": False}


    def _register():
        if _state["registered"]:
            return
        _state["registered"] = True
        os.register_at_fork(before=_before_fork, after_in_parent=_after_parent, after_in_child=_after_child)


    def _before_fork():
        for s in list(_active):
            s._stop_for_fork()


    def _after_parent():
        for s in list(_active):
            s._restart()


    def _after_child():
        _active.clear()


    class Server:
        def __init__(self):
            self._running = False
            self._thread = None
            _register()

        def start(self):
            self._running = True
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
            _active.add(self)

        def _run(self):
            while self._running:
                pass
            self._thread = None

        def _stop_for_fork(self):
            self._running = False
            self._thread = None

        def _restart(self):
            self._running = True
"""
SPAWN = """\
    import os


    class Arbiter:
        def spawn_worker(self):
            pid = os.fork()
            return pid
"""


def test_at_fork_callbacks_run_where_os_fork_is_called(tmp_path):
    f = _facts(tmp_path, {"pkg/srv.py": FORK, "pkg/arbiter.py": SPAWN})
    reach = set(f._engine.closures["caller"][0])
    assert {"pkg.srv._before_fork", "pkg.srv._after_parent",
            "pkg.srv.Server._stop_for_fork", "pkg.srv.Server._restart"} <= reach
    # ``after_in_child`` runs in the child, an entry of the fork child's process context, no longer
    # a call edge of the forking thread
    assert "pkg.srv._after_child" not in reach
    child = [c for c in f.process_contexts if c.id.startswith("fork:pkg.arbiter.Arbiter.spawn_worker")]
    assert child and "pkg.srv._after_child" in child[0].entries
    c = _cand(f, "pkg.srv.Server._thread")
    assert c is not None and any(a.function == "pkg.srv.Server._stop_for_fork" for p in c.pairs for a in p)


def test_control_no_fork_site_leaves_them_unreached(tmp_path):
    """Refuting control: nothing in the project forks: the callbacks run in no context."""
    f = _facts(tmp_path, {"pkg/srv.py": FORK})
    reached = set()
    for entry, _ in f._engine.closures.values():
        reached |= set(entry)
    assert "pkg.srv._before_fork" not in reached and "pkg.srv.Server._stop_for_fork" not in reached


FORK_IN_TASK = """\
    import asyncio
    import os
    import threading

    _servers = set()


    def _before_fork():
        for s in list(_servers):
            s._stop_for_fork()


    os.register_at_fork(before=_before_fork)


    class Server:
        def __init__(self):
            self._thread = None

        def start(self):
            self._thread = threading.Thread(target=print)
            _servers.add(self)

        def _stop_for_fork(self):
            self._thread = None


    class Arbiter:
        def run(self):
            asyncio.run(self._main())

        async def _main(self):
            await asyncio.sleep(0)
            os.fork()
"""


def test_control_a_fork_from_a_task_is_no_evidence_that_loop_code_owns_the_item(tmp_path):
    """Refuting control: the fork happens in an asyncio task, so ``_stop_for_fork`` runs on the loop's thread; that does
    not make ``Server._thread`` loop state, and the user's ``start()`` keeps the thread rules (no one-loop label)."""
    c = _cand(_facts(tmp_path, {"pkg/srv.py": FORK_IN_TASK}), "pkg.srv.Server._thread")
    assert not (c is not None and c.one_loop)        # (without the at-fork rule there is no candidate: no fork edge at all)
