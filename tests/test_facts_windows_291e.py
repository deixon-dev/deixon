"""Facts: windows that span calls.

The thread-rule window analysis judged a check and its use only inside one function. A server's control socket reads
``num_workers`` through a property getter and writes it back through the setter (``num_workers = property(_get, _set)``,
a form the facts did not know): the only window inside a function was the setter's own ``old = self._n; self._n = v``,
with no switch point, so the lost update read "free-threaded only" although it is reachable with the GIL.
Now (1) a class-body ``x = property(fget, fset)`` is a property like the decorator forms, and (2) a candidate's window
also runs from a read (its own, or inside a callee: a call, a property read) to a write (its own, or inside a callee one
or two calls deep: a call, a property write) across the calls in between: a write inside a Python callee follows its
RESUME, a switch point before the write. Plain attribute operations with no call between them keep their verdict
(a worker's ``self.nr += 1``, free-threaded only).

Then, in the main facts: a done-callback registered on a future an executor thread may complete runs on that
thread, so the items it touches keep the thread rules and lose the "one event loop" label (tornado's ``chain_future``
``copy``; moving them gave "free-threaded only" until the windows spanned calls).

Each rule test fails without these rules and passes now; the controls pass on both."""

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


def _cand(f, state):
    return next((c for c in f.candidates if c.state == state), None)


ARBITER = """\
    import threading


    class Arbiter:
        def __init__(self):
            self._num_workers = 1

        def _get_num_workers(self):
            return self._num_workers

        def _set_num_workers(self, value):
            old = self._num_workers
            self._num_workers = value
        num_workers = property(_get_num_workers, _set_num_workers)

        def handle_ttin(self):
            self.num_workers += 1


    class Handlers:
        def __init__(self, arbiter: Arbiter):
            self.arbiter = arbiter

        def worker_add(self, count):
            old = self.arbiter.num_workers
            self.arbiter.num_workers += count
            return old


    def serve(handlers: Handlers):
        threading.Thread(target=handlers.worker_add, args=(1,)).start()
"""


def test_a_property_call_form_is_a_property(tmp_path):
    f = _facts(tmp_path, {"pkg/arb.py": ARBITER})
    assert _cand(f, "pkg.arb.Arbiter.num_workers") is None       # no longer a plain attribute
    calls = f.functions["pkg.arb.Handlers.worker_add"]["calls"]
    targets = {t for c in calls for t in c["targets"]}
    assert {"pkg.arb.Arbiter._get_num_workers", "pkg.arb.Arbiter._set_num_workers"} <= targets


def test_the_window_spans_the_getter_and_setter_calls(tmp_path):
    c = _cand(_facts(tmp_path, {"pkg/arb.py": ARBITER}), "pkg.arb.Arbiter._num_workers")
    assert c is not None and c.kind == "cross-context"
    assert c.gil == "reachable", [(w.function, w.first, w.second, w.switch) for w in c.windows]
    w = next(w for w in c.windows if w.function == "pkg.arb.Handlers.worker_add")
    assert w.switch is True and "across calls" in w.reason
    assert "inside pkg.arb.Arbiter._get_num_workers" in w.first and "inside pkg.arb.Arbiter._set_num_workers" in w.second
    # the setter's own window stays as it was: no switch point between its two lines
    own = [x for x in c.windows if x.function == "pkg.arb.Arbiter._set_num_workers"]
    assert own and all(x.switch is False for x in own)


PLAIN = """\
    import threading


    class Worker:
        def __init__(self):
            self.nr = 0
            self.total = 0

        def handle(self):
            self.nr += 1

        def reset(self):
            self.nr = 0

        def snapshot(self):
            n = self.current()
            self.total = n + 1

        def current(self):
            return self.total


    def serve(w: Worker):
        threading.Thread(target=w.handle).start()
        threading.Thread(target=w.handle).start()
        threading.Thread(target=w.snapshot).start()
"""


def test_control_plain_attribute_ops_with_no_call_stay_unreachable(tmp_path):
    """Refuting control: ``self.nr += 1`` has no call between its read and write (a worker's ``nr``,
    free-threaded only)."""
    c = _cand(_facts(tmp_path, {"pkg/w.py": PLAIN}), "pkg.w.Worker.nr")
    assert c is not None and c.gil == "unreachable"


def test_control_a_read_inside_a_returning_getter_then_a_plain_write_stays_unreachable(tmp_path):
    """Refuting control: ``n = self.current(); self.total = n + 1``: the call happens before the read (its RESUME is
    before the getter's load), and nothing between the getter's read and the caller's write can switch. A call is a
    switch point only where it lies between the check and the use."""
    c = _cand(_facts(tmp_path, {"pkg/w.py": PLAIN}), "pkg.w.Worker.total")
    assert c is not None
    span = [w for w in c.windows if w.function == "pkg.w.Worker.snapshot"]
    assert all(w.switch is False for w in span)
    # (without call-spanning windows there was no window here at all: "no-window")
    assert c.gil in ("unreachable", "no-window"), [(w.function, w.first, w.second, w.switch) for w in c.windows]


# ----------------------------------------------------------------------------- done-callbacks in the main facts, with call-spanning windows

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
            self._set_done()

        def _set_done(self):
            self._done = True


    def chain(a, b):
        def copy(future):
            if b.done():
                return
            b.set_result(future.result())
        a.add_done_callback(copy)
"""
WORKER = """\
    import asyncio
    import concurrent.futures

    from pkg.futures import Future, chain


    class Worker:
        def __init__(self):
            self.fut = Future()
            self.loop = asyncio.get_event_loop()
            self.executor = concurrent.futures.ThreadPoolExecutor(2)

        def go(self):
            self.loop.call_soon(self.finish)

        def finish(self):
            if not self.fut.done():
                self.fut.set_result(1)

        def work(self, fn):
            chain(self.executor.submit(fn), self.fut)
"""
NO_EXECUTOR = WORKER.replace("            chain(self.executor.submit(fn), self.fut)", "            chain(fn(), self.fut)")


def test_an_executor_threads_done_callback_moves_the_item_to_the_thread_rules_reachable(tmp_path):
    """``chain`` is public, so ``a`` may be an executor's future: ``copy`` runs on a worker thread. ``Future._done``
    loses the one-loop label, and ``copy``'s ``b.done()`` ... ``b.set_result(...)`` (-> ``_set_done``) is a window
    across calls with the setter's RESUME in it: reachable, not "free-threaded only"."""
    f = _facts(tmp_path, {"pkg/futures.py": FUTURES, "pkg/worker.py": WORKER})
    c = _cand(f, "pkg.futures.Future._done")
    assert c is not None and not c.one_loop
    assert c.gil == "reachable", [(w.function, w.first, w.second, w.switch) for w in c.windows]
    w = next(w for w in c.windows if w.function == "pkg.futures.chain.copy")
    assert w.switch is True and "inside pkg.futures.Future.done" in w.first


def test_control_without_an_executor_the_item_stays_one_loop(tmp_path):
    """Refuting control: no executor in the package: nothing shows another thread completes ``a``; the item keeps the
    one-loop label (asyncio-only package)."""
    f = _facts(tmp_path, {"pkg/futures.py": FUTURES, "pkg/worker.py": NO_EXECUTOR})
    c = _cand(f, "pkg.futures.Future._done")
    assert c is not None and c.one_loop


TWO_UPDATES = """\
    import threading


    class Images:
        def __init__(self):
            self.done = 0

        def resize(self):
            self.done += 1

        def thumbnail(self):
            self.done += 1

        def process(self):
            self.resize()
            self.thumbnail()


    def serve(i: Images):
        threading.Thread(target=i.process).start()
        threading.Thread(target=i.resize).start()
"""


def test_control_a_callee_that_updates_the_item_itself_is_no_check(tmp_path):
    """Refuting control: ``resize`` reads ``done`` only for its own ``+=``; that read is no check returned to
    ``process``, so ``process`` (two such calls) has no window across calls, and the verdict stays the per-function
    one."""
    c = _cand(_facts(tmp_path, {"pkg/img.py": TWO_UPDATES}), "pkg.img.Images.done")
    assert c is not None
    assert not [w for w in c.windows if w.function == "pkg.img.Images.process"]
    assert c.gil == "unreachable"
