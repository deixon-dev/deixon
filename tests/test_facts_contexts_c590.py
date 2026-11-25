"""Facts: execution contexts a task-queue worker shows.

1. ``from threading import Thread`` in ``pkg/middleware/time_limit.py`` was read as Python 2's implicit relative
import of a sibling ``pkg/threading.py``, which binds no ``Thread``; so no ``Thread`` subclass of the package
(worker, consumer, timeout manager) was a thread. The implicit
reading is kept only where it works: the sibling binds the imported name (``from``) or every attribute the file uses
on it (``import``).

2. ``for message in self.consumer`` calls the consumer's ``__iter__`` and ``__next__``.

3. ``broker.emit_before("process_message", ...)`` dispatches ``getattr(middleware, "before_" + signal)``
over the registered middleware: a computed-name dispatch, spelled per call site.

4. ``for child in chain(self.consumers.values(), self.workers): child.pause()`` in a public method: the
elements of ``itertools.chain`` are its arguments' elements, so the caller context reaches each ``pause``.

5. (``EventLoopThread.run_coroutine``) A thread that runs a library loop (``self.loop.run_forever()``) runs
the coroutines handed to it with ``asyncio.run_coroutine_threadsafe(coro, self.loop)`` and the callbacks handed with
``self.loop.call_soon_threadsafe(cb)``; the submitting code stays in its own context.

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


def _ids(f):
    return {c.id for c in f.contexts}


def _reach(f, q):
    return set(f.contexts_reaching(q))


# ----------------------------------------------------------------------------- a sibling shadowing a stdlib name

SHADOW = """\
    import ctypes


    class Interrupt(BaseException):
        pass


    def raise_in(thread_id, exc):
        return ctypes.pythonapi.PyThreadState_SetAsyncExc(thread_id, exc)
"""

MANAGER = """\
    import time
    from threading import Thread


    class Manager(Thread):
        def __init__(self):
            super().__init__(daemon=True)
            self.deadlines = {}

        def add(self, key, when):
            self.deadlines[key] = when

        def _handle(self):
            for key, when in list(self.deadlines.items()):
                if when < time.monotonic():
                    del self.deadlines[key]

        def run(self):
            while True:
                self._handle()
                time.sleep(1)
"""


def test_from_import_of_a_name_the_sibling_lacks_is_the_stdlib(tmp_path):
    f = _facts(tmp_path, {"pkg/threading.py": SHADOW, "pkg/manager.py": MANAGER})
    assert "thread:pkg.manager.Manager.run" in _ids(f)
    assert _reach(f, "pkg.manager.Manager._handle") == {"thread:pkg.manager.Manager.run"}
    c = next(c for c in f.candidates if c.state == "pkg.manager.Manager.deadlines")
    assert "thread:pkg.manager.Manager.run" in c.contexts


PLAIN = """\
    import threading


    class Pump:
        def __init__(self):
            self.n = 0

        def start(self):
            threading.Thread(target=self._loop, daemon=True).start()

        def _loop(self):
            while True:
                self.n += 1

        def reset(self):
            self.n = 0
"""


def test_plain_import_using_a_name_the_sibling_lacks_is_the_stdlib(tmp_path):
    f = _facts(tmp_path, {"pkg/threading.py": SHADOW, "pkg/pump.py": PLAIN})
    assert "thread:pkg.pump.Pump._loop" in _ids(f)


SIBLING_THREAD = """\
    class Thread:
        def __init__(self, target=None):
            self.target = target

        def start(self):
            pass
"""


def test_control_a_sibling_that_binds_the_name_keeps_the_implicit_reading(tmp_path):
    # Python 2 code whose sibling ``threading.py`` defines ``Thread``: the import works as the sibling (unchanged)
    f = _facts(tmp_path, {"pkg/threading.py": SIBLING_THREAD, "pkg/manager.py": MANAGER})
    assert not any(c.kind == "thread" for c in f.contexts)


def test_control_no_sibling_is_unchanged(tmp_path):
    f = _facts(tmp_path, {"pkg/manager.py": MANAGER})
    assert "thread:pkg.manager.Manager.run" in _ids(f)


# ----------------------------------------------------------------------------- the iterator protocol

CONSUMER = """\
    import threading


    class Consumer:
        def __init__(self):
            self.refc = 0

        def __iter__(self):
            return self

        def __next__(self):
            self.refc += 1
            return self.refc

        def ack(self):
            self.refc -= 1


    class ConsumerThread(threading.Thread):
        def __init__(self):
            super().__init__()
            self.consumer = Consumer()

        def run(self):
            for message in self.consumer:
                self.consumer.ack()
"""


def test_for_loop_over_a_project_iterator_reaches_next(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": CONSUMER})
    t = "thread:pkg.c.ConsumerThread.run"
    assert t in _reach(f, "pkg.c.Consumer.__next__")
    assert t in _reach(f, "pkg.c.Consumer.__iter__")


NEXT_CALL = CONSUMER.replace("            for message in self.consumer:\n                self.consumer.ack()",
                             "            while True:\n                next(self.consumer)\n                self.consumer.ack()")


def test_next_builtin_reaches_next(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": NEXT_CALL})
    assert "thread:pkg.c.ConsumerThread.run" in _reach(f, "pkg.c.Consumer.__next__")


GEN_ITER = CONSUMER.replace("        def __iter__(self):\n            return self",
                            "        def __iter__(self):\n            while True:\n                yield self.refc")


def test_generator_iter_runs_its_own_body(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": GEN_ITER})
    assert "thread:pkg.c.ConsumerThread.run" in _reach(f, "pkg.c.Consumer.__iter__")


def test_control_a_generator_iter_is_not_followed_by_next(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": GEN_ITER})
    assert "thread:pkg.c.ConsumerThread.run" not in _reach(f, "pkg.c.Consumer.__next__")


LIB_ITER = """\
    import threading


    class Box:
        def __next__(self):
            return 1


    class T(threading.Thread):
        def __init__(self):
            super().__init__()
            self.items = []

        def run(self):
            for x in self.items:
                pass
"""


def test_control_a_library_iterable_adds_nothing(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": LIB_ITER})
    assert "thread:pkg.c.T.run" not in _reach(f, "pkg.c.Box.__next__")


# ----------------------------------------------------------------------------- computed-name dispatch

BROKER = """\
    import threading


    class Middleware:
        def before_process(self, broker, message):
            pass

        def before_boot(self, broker, worker):
            pass


    class TimeLimit(Middleware):
        def __init__(self):
            self.deadlines = {}

        def before_process(self, broker, message):
            self.deadlines[message] = 1

        def before_boot(self, broker, worker):
            self.deadlines.clear()


    class Broker:
        def __init__(self):
            self.middleware = []

        def add_middleware(self, middleware):
            self.middleware.append(middleware)

        def emit_before(self, signal, *args):
            for middleware in self.middleware:
                getattr(middleware, "before_" + signal)(self, *args)


    class _WorkerThread(threading.Thread):
        def __init__(self, broker):
            super().__init__()
            self.broker = broker

        def run(self):
            while True:
                self.broker.emit_before("process", object())


    class Worker:
        def __init__(self, broker: Broker):
            self.broker = broker
            self.broker.add_middleware(Middleware())

        def start(self):
            self.broker.emit_before("boot", self)
            _WorkerThread(self.broker).start()
"""


def test_getattr_dispatch_reaches_the_hook_the_site_names(tmp_path):
    f = _facts(tmp_path, {"pkg/b.py": BROKER})
    t = "thread:pkg.b._WorkerThread.run"
    assert t in _reach(f, "pkg.b.TimeLimit.before_process")      # a subclass the user registers: protocol call
    assert t in _reach(f, "pkg.b.Middleware.before_process")


def test_control_dispatch_is_per_site(tmp_path):
    # the worker thread names "process" only; "boot" is the caller's: the thread does not run before_boot
    f = _facts(tmp_path, {"pkg/b.py": BROKER})
    assert "thread:pkg.b._WorkerThread.run" not in _reach(f, "pkg.b.TimeLimit.before_boot")


NONLIT = BROKER.replace('self.broker.emit_before("process", object())', 'self.broker.emit_before(self.name, object())')


def test_control_a_non_literal_name_resolves_nothing(tmp_path):
    f = _facts(tmp_path, {"pkg/b.py": NONLIT})
    assert "thread:pkg.b._WorkerThread.run" not in _reach(f, "pkg.b.TimeLimit.before_process")


FSTR = BROKER.replace('getattr(middleware, "before_" + signal)(self, *args)',
                      'hook = getattr(middleware, f"before_{signal}")\n                hook(self, *args)')


def test_fstring_name_through_a_local(tmp_path):
    f = _facts(tmp_path, {"pkg/b.py": FSTR})
    assert "thread:pkg.b._WorkerThread.run" in _reach(f, "pkg.b.TimeLimit.before_process")


# ----------------------------------------------------------------------------- itertools.chain elements

PAUSE = """\
    import threading
    from itertools import chain


    class _ConsumerThread(threading.Thread):
        def __init__(self):
            super().__init__()
            self.paused = False
            self.paused_event = threading.Event()

        def pause(self):
            self.paused = True
            self.paused_event.clear()

        def run(self):
            while True:
                if self.paused:
                    self.paused_event.set()


    class _WorkerThread(threading.Thread):
        def __init__(self):
            super().__init__()
            self.paused = False

        def pause(self):
            self.paused = True

        def run(self):
            while not self.paused:
                pass


    class Worker:
        def __init__(self):
            self.consumers = {}
            self.workers = []

        def add(self, name):
            self.consumers[name] = _ConsumerThread()
            self.workers.append(_WorkerThread())

        def pause(self):
            for child in chain(self.consumers.values(), self.workers):
                child.pause()
"""


def test_chain_elements_let_the_public_caller_reach_pause(tmp_path):
    f = _facts(tmp_path, {"pkg/w.py": PAUSE})
    assert "caller" in _reach(f, "pkg.w._ConsumerThread.pause")
    assert "caller" in _reach(f, "pkg.w._WorkerThread.pause")
    c = next(c for c in f.candidates if c.state == "pkg.w._ConsumerThread.paused")
    assert set(c.contexts) == {"caller", "thread:pkg.w._ConsumerThread.run"}


UNKNOWN_ARG = PAUSE.replace("chain(self.consumers.values(), self.workers)", "chain(self.consumers.values(), self.extra)")


def test_control_chain_with_an_unknown_argument_types_nothing(tmp_path):
    f = _facts(tmp_path, {"pkg/w.py": UNKNOWN_ARG.replace("            self.workers = []",
                                                         "            self.workers = []\n            self.extra = []")})
    assert "caller" not in _reach(f, "pkg.w._ConsumerThread.pause")


# ----------------------------------------------------------------------------- a thread running a library loop

LOOP_THREAD = """\
    import asyncio
    import threading


    class EventLoopThread(threading.Thread):
        def __init__(self):
            super().__init__()
            self.loop = asyncio.new_event_loop()
            self.done = 0

        def run(self):
            self.loop.run_forever()

        def run_coroutine(self, coro):
            future = asyncio.run_coroutine_threadsafe(coro, self.loop)
            return future.result()

        def submit(self):
            asyncio.run_coroutine_threadsafe(self._work(), self.loop).result()

        def tick(self):
            self.loop.call_soon_threadsafe(self._tick)

        def via_helper(self):
            return self.run_coroutine(self._other())

        def value(self):
            return self.done

        async def _work(self):
            self.done += 1

        async def _other(self):
            self.done -= 1

        def _tick(self):
            self.done = 0
"""


def test_coroutines_and_callbacks_handed_to_a_thread_loop_run_on_the_thread(tmp_path):
    f = _facts(tmp_path, {"pkg/aio.py": LOOP_THREAD})
    t = "thread:pkg.aio.EventLoopThread.run"
    assert t in _ids(f)
    for q in ("pkg.aio.EventLoopThread._work", "pkg.aio.EventLoopThread._other", "pkg.aio.EventLoopThread._tick"):
        assert _reach(f, q) == {t}, q
    assert not any(c.kind == "async-task" for c in f.contexts)
    assert not any(c.id.startswith("loop:") for c in f.contexts)
    # the submitting calls stay in the caller's context, and the thread rules judge the item
    assert "caller" in _reach(f, "pkg.aio.EventLoopThread.submit")
    c = next(c for c in f.candidates if c.state == "pkg.aio.EventLoopThread.done")
    assert t in c.contexts and not c.one_loop


CALLER_RUNS = LOOP_THREAD.replace("""        def run(self):
            self.loop.run_forever()
""", """        def serve(self):
            self.loop.run_forever()
""")


def test_control_a_loop_the_callers_run_keeps_its_contexts(tmp_path):
    # no thread runs the loop (a public ``serve`` does): the async-task and loop contexts stay as before
    f = _facts(tmp_path, {"pkg/aio.py": CALLER_RUNS})
    assert any(c.kind == "async-task" and "pkg.aio.EventLoopThread._work" in c.entries for c in f.contexts)
    assert any(c.id.startswith("loop:") for c in f.contexts)


OTHER_LOOP = LOOP_THREAD.replace("asyncio.run_coroutine_threadsafe(self._work(), self.loop)",
                                 "asyncio.run_coroutine_threadsafe(self._work(), self.other)").replace(
    "            self.done = 0\n\n        def run(self)", "            self.done = 0\n            self.other = None\n\n        def run(self)")


def test_control_a_coroutine_handed_to_another_loop_keeps_its_task(tmp_path):
    f = _facts(tmp_path, {"pkg/aio.py": OTHER_LOOP})
    assert any(c.kind == "async-task" and c.entries == ["pkg.aio.EventLoopThread._work"] for c in f.contexts)
    assert "thread:pkg.aio.EventLoopThread.run" not in _reach(f, "pkg.aio.EventLoopThread._work")
