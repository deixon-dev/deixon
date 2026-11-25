"""The project-loop overlay labelled a future's state "one event loop"
although a done-callback that writes it (``chain``'s ``copy``) runs on an executor thread.

``f.add_done_callback(cb)`` is a *callback* context (``concurrency.py`` header, "Execution contexts"), and the overlay's
cross-thread rule counted only thread, pool, greenlet and ``atexit``/``signal`` callback contexts as threads. But a
``concurrent.futures.Future`` runs its done-callbacks on the thread that completes it, an executor's worker. Now a
done-callback is a thread context for the overlay when the future it is registered on may be an executor's: its value
comes from an executor (``x.submit(...)``), or user code passes it in (a public function's parameter, "user") in a
package that hands work to an executor itself. Every item its run reaches keeps the thread rules: no
``LoopCandidate``, so no one-loop label. A future the project builds itself (``Future()``) is completed by project code
the call edges follow, and keeps the loop rules.

Each test fails without this rule and passes now; the controls pass on both. Fixtures are our
own packages, written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _facts(root, files):
    files = {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/app/__init__.py": "", **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return concurrency_facts(build_index(str(root)))


LOOP = "loop:pkg.loop.ioloop.Loop"
IOLOOP = """\
    class Loop:
        def __init__(self):
            self._callbacks = []
            self._running = False

        def add_callback(self, callback):
            self._callbacks.append(callback)

        def start(self):
            self._running = True
            while self._running:
                callbacks = self._callbacks
                self._callbacks = []
                for cb in callbacks:
                    cb()
"""
FUTURES = """\
    class Future:
        def __init__(self):
            self._done = False
            self._result = None

        def done(self):
            return self._done

        def result(self):
            return self._result

        def set_result(self, result):
            self._result = result
            self._done = True


    def chain(a, b):
        def copy(future):
            if b.done():
                return
            b.set_result(future.result())
        a.add_done_callback(copy)


    def with_timeout(future):
        result = Future()
        chain(future, result)
        return result
"""
OWN = """\
    def chain_own(b):
        a = Future()

        def copy(future):
            if b.done():
                return
            b.set_result(future.result())
        a.add_done_callback(copy)


    def with_timeout(future):
        result = Future()
        chain_own(result)
        return result
"""
BASE = FUTURES.split("\n\n\n    def chain")[0] + "\n"
WORKER = """\
    import concurrent.futures

    from pkg.app.futures import Future
    from pkg.loop.ioloop import Loop


    class Worker:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.fut = Future()
            self.executor = concurrent.futures.ThreadPoolExecutor(2)

        def go(self):
            self.loop.add_callback(self.poll)
            self.loop.add_callback(self.finish)

        def poll(self):
            if not self.fut.done():
                self.loop.add_callback(self.poll)

        def finish(self):
            self.fut.set_result(1)

        def work(self, fn):
            return self.executor.submit(fn)
"""
NO_EXECUTOR = WORKER.replace("            return self.executor.submit(fn)", "            return fn()")
STATE = "pkg.app.futures.Future._done"


def test_a_done_callback_on_a_user_future_in_a_package_with_an_executor_keeps_the_thread_rules(tmp_path):
    """``chain(a, b)`` is public: ``a`` is whatever user code passes, and the package hands work to an executor, so
    ``a`` may be a ``concurrent.futures.Future`` whose ``copy`` runs on a worker thread and writes ``Future._done``."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/futures.py": FUTURES,
                              "pkg/app/worker.py": WORKER})
    loop = facts.project_loops[LOOP]
    assert {"pkg.app.worker.Worker.poll", "pkg.app.worker.Worker.finish"} <= set(loop["callbacks"])
    (site,) = loop["done_callback_threads"]
    assert site["function"] == "pkg.app.futures.chain" and site["callbacks"] == ["pkg.app.futures.chain.copy"]
    assert not [c for c in facts.loop_candidates if c.state == STATE]
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.futures.Future._result"]


def test_a_done_callback_on_an_executors_future_keeps_the_thread_rules(tmp_path):
    """The receiver's value comes from ``executor.submit(...)`` (class ``ext:submit``): a worker completes it."""
    worker = WORKER + """\

        def watch(self, fn):
            f = self.executor.submit(fn)
            f.add_done_callback(self.done)

        def done(self, f):
            self.fut.set_result(2)
"""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/futures.py": BASE,
                              "pkg/app/worker.py": worker})
    (site,) = facts.project_loops[LOOP]["done_callback_threads"]
    assert site["function"] == "pkg.app.worker.Worker.watch" and site["why"] == "a value an executor returns"
    assert not [c for c in facts.loop_candidates if c.state == STATE]


def test_control_without_an_executor_the_item_stays_one_loop(tmp_path):
    """Refuting control: the same ``chain`` in a package that never hands work to an executor: nothing shows another
    thread completes the future, and ``Future._done`` keeps its one-loop candidate."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/futures.py": FUTURES,
                              "pkg/app/worker.py": NO_EXECUTOR})
    assert facts.project_loops[LOOP].get("done_callback_threads", []) == []
    (c,) = [c for c in facts.loop_candidates if c.state == STATE]
    assert c.one_loop


def test_control_a_future_the_project_builds_stays_one_loop(tmp_path):
    """Refuting control: ``a = Future()`` is the project's own future, completed by project code the call edges
    follow; its done-callback is not a thread."""
    futures = BASE + "\n\n" + OWN
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/futures.py": futures,
                              "pkg/app/worker.py": WORKER})
    assert facts.project_loops[LOOP].get("done_callback_threads", []) == []
    (c,) = [c for c in facts.loop_candidates if c.state == STATE]
    assert c.one_loop
