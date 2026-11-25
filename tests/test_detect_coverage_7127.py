"""The project-loop overlay's coverage of older callback-loop shapes (tornado <= 4.1's IOLoop style), by code
structure only (``concurrency.py`` header, "Project event loops").

Each shape is written here as a small package of our own (no tornado code):
- a callable stored through a wrapper that returns a ``functools.partial`` *subclass*, of the parameter itself or of
  a nested function bound to it, which calls it by name or through ``*args``;
- a drain whose local is re-bound to ``None`` after the drain (``callbacks = callback = None``, to release them);
- a callable stored on an element object that is queued into the loop's container and called after it is taken out
  (``t = heapq.heappop(self._timeouts)``; ``self._run_callback(t.callback)``), also through a local list;
- an untyped attribute receiver (``self.loop = loop or current()``) resolved by interface, as an untyped parameter is.

Each test fails without these rules and passes now; each has a refuting control just outside the
rule. Fixtures are written to ``tmp_path`` and read statically, never run."""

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


def _loops(facts):
    return {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}


LOOP = "loop:pkg.loop.ioloop.Loop"

# ------------------------------------------------------------------------- a functools.partial subclass wrapper

CTX = """\
    import functools
    import threading

    _state = threading.local()


    class _Wrapper(functools.partial):
        pass


    def wrap(fn):
        if fn is None or fn.__class__ is _Wrapper:
            return fn
{wrapped}
        if getattr(_state, "contexts", None):
            return _Wrapper(wrapped, fn, _state.contexts)
        return _Wrapper(fn)
"""
WRAPPED_ARGS = """\
        def wrapped(*args, **kwargs):
            callback, contexts, args = args[0], args[1], args[2:]
            callback(*args, **kwargs)
"""
WRAPPED_NAMED = """\
        def wrapped(callback, contexts, *args, **kwargs):
            callback(*args, **kwargs)
"""
# the nested function keeps the callable and never calls it: the returned object does not call ``fn``
WRAPPED_KEEPS = """\
        def wrapped(callback, contexts, *args, **kwargs):
            _state.kept = callback
"""

QUEUE_LOOP = """\
    from pkg.loop.context import wrap


    class Loop:
        def __init__(self):
            self._callbacks = []
            self._running = False

        def add_callback(self, callback):
            self._callbacks.append(wrap(callback))

        def _run_callback(self, callback):
            try:
                callback()
            except Exception:
                pass

        def start(self):
            self._running = True
            while True:
                callbacks = self._callbacks
                self._callbacks = []
                for callback in callbacks:
                    self._run_callback(callback)
{release}
                if not self._running:
                    break
"""

APP = """\
    from pkg.loop.ioloop import Loop


    class Counter:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.items = {}

        def schedule(self, k):
            self.loop.add_callback(self.add)
            self.loop.add_callback(self.drop)

        def add(self):
            self.items[1] = 1

        def drop(self):
            if 1 in self.items:
                del self.items[1]
"""


def _queue(wrapped=WRAPPED_ARGS, release="", base=None):
    return {"pkg/loop/context.py": CTX.format(wrapped=wrapped),
            "pkg/loop/ioloop.py": (base or QUEUE_LOOP).format(release=release), "pkg/app/counter.py": APP}


def test_a_partial_subclass_of_a_nested_function_that_calls_its_args_element_is_a_wrapper(tmp_path):
    """tornado <= 4.0: ``wrap`` returns ``_StackContextWrapper(wrapped, fn, contexts)`` (a ``functools.partial``
    subclass) or ``_StackContextWrapper(fn)``; ``wrapped`` takes ``callback = args[0]`` and calls it. Calling either
    object calls ``fn``, so ``self._callbacks.append(wrap(callback))`` stores ``callback``."""
    facts = _facts(tmp_path, _queue())
    loop = facts.project_loops[LOOP]
    assert loop["drains"] == {"pkg.loop.ioloop.Loop._callbacks": ["pkg.loop.ioloop.Loop.start"]}
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}
    assert {c.state for c in facts.loop_candidates} == {"pkg.app.counter.Counter.items"}


def test_a_partial_subclass_of_a_nested_function_that_calls_its_named_parameter_is_a_wrapper(tmp_path):
    """tornado 2011: ``def wrapped(callback, contexts, *args, **kwargs): callback(*args, **kwargs)``."""
    facts = _facts(tmp_path, _queue(WRAPPED_NAMED))
    assert set(facts.project_loops[LOOP]["callbacks"]) == {"pkg.app.counter.Counter.add",
                                                           "pkg.app.counter.Counter.drop"}


def test_control_a_bound_nested_function_that_never_calls_the_callable_is_no_wrapper(tmp_path):
    """Refuting control: the nested function only keeps the callable, so the stored object never runs ``fn``."""
    facts = _facts(tmp_path, _queue(WRAPPED_KEEPS))
    assert LOOP not in facts.project_loops and not facts.loop_candidates


def test_control_a_class_that_is_not_a_partial_is_no_wrapper(tmp_path):
    """Refuting control: the same shape returning an object of a plain class (not a ``functools.partial``)."""
    files = _queue()
    files["pkg/loop/context.py"] = files["pkg/loop/context.py"].replace("class _Wrapper(functools.partial):",
                                                                        "class _Wrapper(object):")
    facts = _facts(tmp_path, files)
    assert LOOP not in facts.project_loops and not facts.loop_candidates


# ----------------------------------------------------------------------------- a local released to None


def test_a_drain_local_released_to_none_still_names_the_queue(tmp_path):
    """tornado 4.x: after the drain, ``callbacks = callback = None`` releases them for the garbage collector. None
    names no container and holds no callable, so ``callbacks`` still names ``self._callbacks``."""
    facts = _facts(tmp_path, _queue(release="                callbacks = callback = None"))
    loop = facts.project_loops[LOOP]
    assert loop["drains"] == {"pkg.loop.ioloop.Loop._callbacks": ["pkg.loop.ioloop.Loop.start"]}
    assert {c.state for c in facts.loop_candidates} == {"pkg.app.counter.Counter.items"}


def test_control_a_local_rebound_to_another_value_names_nothing(tmp_path):
    """Refuting control: re-bound to something else (an unknown call's result), the local may hold anything."""
    facts = _facts(tmp_path, _queue(release="                callbacks = callback = self._other()"))
    assert LOOP not in facts.project_loops


# ------------------------------------------------------------------- a callable on a queued element object

TIMEOUT_LOOP = """\
    import heapq


    class _Timeout:
        def __init__(self, deadline, callback):
            self.deadline = deadline
            self.callback = callback

        def __lt__(self, other):
            return self.deadline < other.deadline


    class Loop:
        def __init__(self):
            self._timeouts = []
            self._running = False

        def add_timeout(self, deadline, callback):
            timeout = _Timeout(deadline, callback)
            heapq.heappush(self._timeouts, timeout)
            return timeout

        def remove_timeout(self, timeout):
            timeout.callback = None

        def _run_callback(self, callback):
            try:
                callback()
            except Exception:
                pass

        def start(self):
            self._running = True
            while True:
{drain}
                if not self._running:
                    break
"""
POP_DRAIN = """\
                while self._timeouts and self._timeouts[0].deadline <= 0:
                    timeout = heapq.heappop(self._timeouts)
                    self._run_callback(timeout.callback)"""
LIST_DRAIN = """\
                due = []
                while self._timeouts:
                    due.append(heapq.heappop(self._timeouts))
                for timeout in due:
                    if timeout.callback is not None:
                        self._run_callback(timeout.callback)
                timeout = None"""
TIMER_APP = """\
    from pkg.loop.ioloop import Loop


    class Counter:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.items = {}

        def schedule(self, k):
            self.loop.add_timeout(1, self.add)
            self.loop.add_timeout(2, self.drop)

        def add(self):
            self.items[1] = 1

        def drop(self):
            if 1 in self.items:
                del self.items[1]
"""


def test_an_element_callback_taken_out_of_the_loops_heap_is_the_loops_hand_off(tmp_path):
    """tornado's timeouts: ``_Timeout(deadline, callback)`` (a constructor slot, "configuration" alone) is pushed into
    ``Loop._timeouts`` and the loop pops it and runs ``timeout.callback``: the callback is handed to Loop's loop."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": TIMEOUT_LOOP.format(drain=POP_DRAIN),
                              "pkg/app/counter.py": TIMER_APP})
    loop = facts.project_loops[LOOP]
    assert loop["drains"] == {"pkg.loop.ioloop._Timeout.callback": ["pkg.loop.ioloop.Loop.start"]}
    assert "pkg.loop.ioloop.Loop.add_timeout" in loop["handoff_methods"]
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}
    assert "loop:pkg.loop.ioloop._Timeout" not in facts.project_loops
    assert "pkg.app.counter.Counter.items" in {c.state for c in facts.loop_candidates}


def test_an_element_callback_taken_out_through_a_local_list_of_pops(tmp_path):
    """tornado 4.x: ``due.append(heapq.heappop(self._timeouts))``, then ``for timeout in due: ...timeout.callback``;
    the element's class comes from the heap's element classes."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": TIMEOUT_LOOP.format(drain=LIST_DRAIN),
                              "pkg/app/counter.py": TIMER_APP})
    loop = facts.project_loops[LOOP]
    assert loop["drains"] == {"pkg.loop.ioloop._Timeout.callback": ["pkg.loop.ioloop.Loop.start"]}
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}


SELF_TIMER = """\
    class Timer:
        def __init__(self, callback):
            self.callback = callback
            self.running = True

        def run(self):
            while self.running:
                self.callback()
"""
SELF_TIMER_APP = """\
    from pkg.loop.timer import Timer


    class Counter:
        def __init__(self):
            self.items = {}
            self.t1 = Timer(self.add)
            self.t2 = Timer(self.drop)

        def add(self):
            self.items[1] = 1

        def drop(self):
            if 1 in self.items:
                del self.items[1]
"""


def test_control_an_element_callback_its_own_object_calls_stays_configuration(tmp_path):
    """Refuting control: a callback set in the constructor and called by the object itself, never taken out of a
    container, is configuration, not a loop's hand-off."""
    facts = _facts(tmp_path, {"pkg/loop/timer.py": SELF_TIMER, "pkg/app/counter.py": SELF_TIMER_APP})
    assert not _loops(facts) and not facts.loop_candidates


# -------------------------------------------------------------------------------- an untyped attribute receiver

HANDLER_LOOP = """\
    class Loop:
        def __init__(self):
            self._handlers = {}
            self._running = False
            self.add_handler(0, self._consume)

        def add_handler(self, fd, handler):
            self._handlers[fd] = handler

        def remove_handler(self, fd):
            self._handlers.pop(fd, None)

        def _consume(self, fd):
            pass

        def _poll(self):
            return []

        def start(self):
            self._running = True
            while self._running:
                for fd in self._poll():
                    self._handlers[fd](fd)
"""
ATTR_APP = """\
    import threading

    _local = threading.local()


    def current():
        return getattr(_local, "loop", None)


    class Stream:
        def __init__(self, fd, loop=None):
            self.fd = fd
            self.loop = loop or current()
            self.buf = []

        def watch(self):
            self.loop.add_handler(self.fd, self._on_read)
            self.loop.add_handler(self.fd + 1, self._on_close)

        def unwatch(self):
            self.loop.{member}(self.fd)

        def _on_read(self, fd):
            self.buf.append(fd)

        def _on_close(self, fd):
            self.buf = []
"""


def test_an_untyped_attribute_receiver_resolves_to_the_loop_by_interface(tmp_path):
    """tornado: ``self.io_loop = io_loop or IOLoop.current()``, whose value no type rule follows; every member the
    code uses on ``self.loop`` belongs to Loop alone, and one hands off (``add_handler``)."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": HANDLER_LOOP,
                              "pkg/app/stream.py": ATTR_APP.format(member="remove_handler")})
    loop = facts.project_loops[LOOP]
    assert {"pkg.app.stream.Stream._on_read", "pkg.app.stream.Stream._on_close"} <= set(loop["callbacks"])
    (rec,) = [r for r in loop["receivers"] if r.get("attribute")]
    assert rec["attribute"] == "pkg.app.stream.Stream.loop" and rec["confidence"] == "structure+interface"
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.stream.Stream.buf"]
    assert c.confidence == "structure+interface"


def test_control_an_attribute_using_a_member_the_loop_lacks_resolves_nothing(tmp_path):
    """Refuting control: one member used on ``self.loop`` (``unregister``) is no Loop member: nothing resolves."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": HANDLER_LOOP,
                              "pkg/app/stream.py": ATTR_APP.format(member="unregister")})
    loop = facts.project_loops[LOOP]
    assert set(loop["callbacks"]) == {"pkg.loop.ioloop.Loop._consume"}
    assert not [r for r in loop["receivers"] if r.get("attribute")]
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.stream.Stream.buf"]


SET_LOOP = """\
    class Loop:
        def __init__(self):
            self._ready = []
            self._running = False

        def add(self, callback):
            self._ready.append(callback)

        def remove(self, callback):
            if callback in self._ready:
                self._ready.remove(callback)

        def start(self):
            self._running = True
            while self._running:
                ready = self._ready
                self._ready = []
                for cb in ready:
                    cb()
"""
SET_APP = """\
    class Consumer:
        def __init__(self):
            self.pending = {value}
            self.seen = []

        def track(self):
            self.pending.add(self.on_item)

        def untrack(self):
            self.pending.remove(self.on_item)

        def on_item(self):
            self.seen.append(1)
"""


def test_control_an_attribute_holding_a_library_value_is_no_receiver(tmp_path):
    """Refuting control: ``self.pending = set()`` uses only ``add`` / ``remove``, which the loop also
    has, and ``add`` hands off; but the attribute's value has a class (a set), so the interface rule never applies.
    The same attribute with no known class (an unknown call's result) does resolve."""
    typed = _facts(tmp_path / "typed", {"pkg/loop/ioloop.py": SET_LOOP, "pkg/app/consumer.py": SET_APP.format(value="set()")})
    assert not [r for r in typed.project_loops.get(LOOP, {}).get("receivers", []) if r.get("attribute")]
    assert "pkg.app.consumer.Consumer.on_item" not in typed.project_loops.get(LOOP, {}).get("callbacks", [])
    untyped = _facts(tmp_path / "untyped", {"pkg/loop/ioloop.py": SET_LOOP,
                                            "pkg/app/consumer.py": SET_APP.format(value="make_pending()")})
    assert "pkg.app.consumer.Consumer.on_item" in untyped.project_loops[LOOP]["callbacks"]
