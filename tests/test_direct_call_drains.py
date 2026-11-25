"""A container-of-handlers project loop, drained by direct stored-callable calls
(``concurrency.py`` header, "Project event loops"; by structure, names never decide).

Shapes a select-based reactor shows (without these rules ``loop:reactor.SelectReactor`` is a loop context but not a
project loop, so its ordering bugs are never proposed):

1. *A direct stored-callable call on a container element*: ``t.callback(eventtime)`` / ``hdl.read_callback(
   eventtime)`` in a loop, where the local holds an element of containers of one project class (taken out,
   iterated directly, or bound from ``x.get(k[, default])``), and the attribute holds callables handed in (no
   method or property of the element class; the constructor stores a parameter there). The attribute is an
   element slot of the container's loop; the call is a run of its own, cut from the drain's run.
2. *Copy-append-rebind stores* (``ts = list(self._t); ts.append(v); self._t = ts``): the appended values are
   elements of the slot (``_pl_elem_classes``), so the element class above is known.
3. *Values/items drains* (``for h in self._d.values()``; ``for k, h in self._d.items()``): the iterated values
   are elements too.
4. *Method hand-offs*: a setter method's parameter store into the element attribute (``arm(self, fn)``) hands
   callbacks in like a constructor's. (Already followed on base when the receiver is typed and iterated; locked
   here against the new rule's reorder.)

What the slot holds (handed-in or fixed) is the fill rules' decision, as for other drains: fixed stores from
``__init__`` alone are configuration (no loop). A method- or property-named attribute never fills (no container
key). A call the type rules resolve is a method call even when the container's elements store the same name.

The shape 1-3 coverage tests fail without these rules and pass now; shape 4 and
the ``test_control_*`` tests pass on both. Fixtures are written to ``tmp_path`` and read statically, never run."""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _facts(root, files):
    return concurrency_facts(_write(root, files))


def _loops(facts):
    return {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}


def _cand(facts, state):
    cs = [c for c in facts.loop_candidates if c.state == state]
    return cs[0] if len(cs) == 1 else None


# ----------------------------------------------------------------------------- 1. timers: rebind + direct call

LOOP_A = """\
    class Timer:
        def __init__(self, callback, waketime):
            self.callback = callback
            self.waketime = waketime
            self.is_running = False


    class Loop:
        def __init__(self):
            self._timers = []
            self._next = 9999.
            self._process = False

        def register_timer(self, callback, waketime=9999.):
            t = Timer(callback, waketime)
            timers = list(self._timers)
            timers.append(t)
            self._timers = timers
            self._next = min(self._next, waketime)
            return t

        def _check_timers(self, eventtime):
            for t in self._timers:
                if eventtime >= t.waketime:
                    t.waketime = 9999.
                    t.is_running = True
                    t.waketime = t.callback(eventtime)
                    t.is_running = False

        def run(self):
            self._process = True
            while self._process:
                self._check_timers(0.)
"""

APP_A = """\
    from pkg.loop import Loop


    class Gauge:
        def __init__(self):
            self.value = 0
            self.loop = Loop()
            self.loop.register_timer(self.sample)
            self.loop.register_timer(self.reset)

        def sample(self, eventtime):
            self.value += 1
            return eventtime + 1.

        def reset(self, eventtime):
            self.value = 0
            return eventtime + 5.
"""

APP_A_IFACE = """\
    class Gauge:
        def __init__(self, loop):
            self.value = 0
            loop.register_timer(self.sample)
            loop.register_timer(self.reset)

        def sample(self, eventtime):
            self.value += 1
            return eventtime + 1.

        def reset(self, eventtime):
            self.value = 0
            return eventtime + 5.
"""


def _a_files():
    return {"pkg/loop.py": LOOP_A, "pkg/app.py": APP_A}


def test_a_timer_loop_detected(tmp_path):
    assert set(_loops(_facts(tmp_path, _a_files()))) == {"loop:pkg.loop.Loop"}


def test_a_timer_callbacks(tmp_path):
    cbs = _loops(_facts(tmp_path, _a_files()))["loop:pkg.loop.Loop"]["callbacks"]
    assert sorted(cbs) == ["pkg.app.Gauge.reset", "pkg.app.Gauge.sample"]


def test_a_timer_candidate(tmp_path):
    c = _cand(_facts(tmp_path, _a_files()), "pkg.app.Gauge.value")
    assert c is not None and c.one_loop and not c.caller_only
    assert c.callbacks == ["pkg.app.Gauge.reset", "pkg.app.Gauge.sample"]
    assert c.readers == ["pkg.app.Gauge.sample"]  # `+=` reads
    assert c.writers == ["pkg.app.Gauge.reset", "pkg.app.Gauge.sample"]
    assert c.gil == "no-window"


def test_a_timer_question(tmp_path):
    q = _loops(_facts(tmp_path, _a_files()))["loop:pkg.loop.Loop"]["question"]
    assert "register_timer" in q and "loop's thread" in q


def test_a_interface_receiver(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop.py": LOOP_A, "pkg/app.py": APP_A_IFACE})
    loops = _loops(facts)
    assert set(loops) == {"loop:pkg.loop.Loop"}
    assert sorted(loops["loop:pkg.loop.Loop"]["callbacks"]) == [
        "pkg.app.Gauge.reset", "pkg.app.Gauge.sample"]
    c = _cand(facts, "pkg.app.Gauge.value")
    assert c is not None and c.one_loop


# ----------------------------------------------------------------------------- 2. fds: dict of handlers + .get

LOOP_B = """\
    class Handler:
        def __init__(self, fd, on_read, on_write):
            self.fd = fd
            self.on_read = on_read
            self.on_write = on_write


    class Poller:
        def __init__(self):
            self._handlers = {}
            self._dummy = Handler(-1, (lambda e: None), (lambda e: None))
            self._process = False

        def register_fd(self, fd, on_read, on_write=None):
            h = Handler(fd, on_read, on_write)
            self._handlers[fd] = h
            return h

        def _check_fds(self, eventtime, events):
            for fd, kind in events:
                hdl = self._handlers.get(fd, self._dummy)
                if kind == 1:
                    hdl.on_read(eventtime)
                else:
                    hdl.on_write(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._check_fds(0., [])
"""

APP_B = """\
    from pkg.poll import Poller


    class Meter:
        def __init__(self):
            self.count = 0
            self.poller = Poller()
            self.poller.register_fd(3, self.readable, self.writable)

        def readable(self, eventtime):
            self.count += 1

        def writable(self, eventtime):
            self.count = 0
"""


def _b_files():
    return {"pkg/poll.py": LOOP_B, "pkg/app.py": APP_B}


def test_b_fd_loop_detected(tmp_path):
    assert set(_loops(_facts(tmp_path, _b_files()))) == {"loop:pkg.poll.Poller"}


def test_b_fd_callbacks(tmp_path):
    cbs = _loops(_facts(tmp_path, _b_files()))["loop:pkg.poll.Poller"]["callbacks"]
    assert sorted(cbs) == ["pkg.app.Meter.readable", "pkg.app.Meter.writable"]


def test_b_fd_candidate(tmp_path):
    c = _cand(_facts(tmp_path, _b_files()), "pkg.app.Meter.count")
    assert c is not None and c.one_loop and not c.caller_only
    assert c.callbacks == ["pkg.app.Meter.readable", "pkg.app.Meter.writable"]
    assert "<drain>" not in c.callbacks


# ----------------------------------------------------------------------------- controls (pass on base and work)

LOOP_A_NOWHILE = LOOP_A.replace("""\
        def run(self):
            self._process = True
            while self._process:
                self._check_timers(0.)
""", """\
        def run(self):
            self._process = True
            self._check_timers(0.)
""")


def test_control_no_while_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/loop.py": LOOP_A_NOWHILE, "pkg/app.py": APP_A})) == {}


LOOP_A_FIXED = LOOP_A.replace("""\
    class Timer:
        def __init__(self, callback, waketime):
            self.callback = callback
            self.waketime = waketime
            self.is_running = False
""", """\
    def tick(eventtime):
        return eventtime + 1.


    class Timer:
        def __init__(self, waketime):
            self.callback = tick
            self.waketime = waketime
            self.is_running = False
""").replace("t = Timer(callback, waketime)", "t = Timer(waketime)")


def test_control_fixed_callback_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/loop.py": LOOP_A_FIXED, "pkg/app.py": APP_A})) == {}


LOOP_A_THREAD = "import threading\n\n\n" + LOOP_A.replace(
    "class Loop:", "class Loop(threading.Thread):")


def test_control_thread_subclass_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/loop.py": LOOP_A_THREAD, "pkg/app.py": APP_A})) == {}


LOOP_A_NOREBIND = LOOP_A.replace("""\
            t = Timer(callback, waketime)
            timers = list(self._timers)
            timers.append(t)
            self._timers = timers
""", """\
            t = Timer(callback, waketime)
            timers = list(self._timers)
            self._timers = timers
""")


def test_control_rebind_without_append_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/loop.py": LOOP_A_NOREBIND, "pkg/app.py": APP_A})) == {}


LOOP_C_METHOD = """\
    class Worker:
        def __init__(self, fd):
            self.fd = fd

        def run(self, eventtime):
            self.fd = eventtime


    class Pool:
        def __init__(self):
            self._workers = {}
            self._process = False

        def register(self, k):
            w = Worker(k)
            self._workers[k] = w
            return w

        def _check(self, eventtime, keys):
            for k in keys:
                w = self._workers.get(k)
                w.run(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._check(0., [])
"""

APP_C = """\
    from pkg.pool import Pool


    class Top:
        def __init__(self):
            self.pool = Pool()
            self.pool.register(1)
"""


def test_control_method_call_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/pool.py": LOOP_C_METHOD, "pkg/app.py": APP_C})) == {}


LOOP_D_ATTR = """\
    class Holder:
        def __init__(self, handler):
            self.handler = handler
            self._process = False

        def run(self):
            self._process = True
            while self._process:
                self.handler.callback(0.)
"""

APP_D = """\
    from pkg.hold import Holder


    class Box:
        def __init__(self):
            self.holder = Holder(self)
            self.n = 0

        def callback(self, eventtime):
            self.n += 1
"""


def test_control_plain_attribute_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/hold.py": LOOP_D_ATTR, "pkg/app.py": APP_D})) == {}


# ----------------------------------------------------------------------------- 3. values/items drains

# Two element slots (holder entries are slot-keyed and shared across calls, so one slot per shape keeps
# the branches independently testable).
LOOP_E = """\
    class VHandler:
        def __init__(self, on_event):
            self.on_event = on_event


    class IHandler:
        def __init__(self, on_item):
            self.on_item = on_item


    class Bus:
        def __init__(self):
            self._vhs = {}
            self._ihs = {}
            self._process = False

        def subscribe_v(self, key, on_event):
            self._vhs[key] = VHandler(on_event)

        def subscribe_i(self, key, on_item):
            self._ihs[key] = IHandler(on_item)

        def _broadcast_values(self, eventtime):
            for h in self._vhs.values():
                h.on_event(eventtime)

        def _broadcast_items(self, eventtime):
            for key, h in self._ihs.items():
                h.on_item(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._broadcast_values(0.)
                self._broadcast_items(0.)
"""

APP_E = """\
    from pkg.bus import Bus


    class Counter:
        def __init__(self):
            self.nv = 0
            self.ni = 0
            self.bus = Bus()
            self.bus.subscribe_v("a", self.v_first)
            self.bus.subscribe_v("b", self.v_second)
            self.bus.subscribe_i("c", self.i_first)
            self.bus.subscribe_i("d", self.i_second)

        def v_first(self, eventtime):
            self.nv += 1

        def v_second(self, eventtime):
            self.nv = 0

        def i_first(self, eventtime):
            self.ni += 1

        def i_second(self, eventtime):
            self.ni = 0
"""


def test_e_values_and_items_drains(tmp_path):
    facts = _facts(tmp_path, {"pkg/bus.py": LOOP_E, "pkg/app.py": APP_E})
    loops = _loops(facts)
    assert set(loops) == {"loop:pkg.bus.Bus"}
    drains = loops["loop:pkg.bus.Bus"]["drains"]
    got = {q for qs in drains.values() for q in qs}
    assert {"pkg.bus.Bus._broadcast_values", "pkg.bus.Bus._broadcast_items"} <= got
    assert sorted(loops["loop:pkg.bus.Bus"]["callbacks"]) == [
        "pkg.app.Counter.i_first", "pkg.app.Counter.i_second",
        "pkg.app.Counter.v_first", "pkg.app.Counter.v_second"]
    for st in ("pkg.app.Counter.nv", "pkg.app.Counter.ni"):
        c = _cand(facts, st)
        assert c is not None and c.one_loop


# ----------------------------------------------------------------------------- 4. method hand-offs (a setter method)

LOOP_F = """\
    class Box:
        def __init__(self):
            self.cb = None

        def arm(self, fn):
            self.cb = fn


    class Hub:
        def __init__(self):
            self._boxes = []
            self._process = False

        def add(self, box):
            self._boxes.append(box)

        def _fire(self, eventtime):
            for b in self._boxes:
                b.cb(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._fire(0.)
"""

APP_F = """\
    from pkg.hub import Box, Hub


    class Panel:
        def __init__(self):
            self.n = 0
            self.hub = Hub()
            first, second = Box(), Box()
            self.hub.add(first)
            self.hub.add(second)
            first.arm(self.raise_)
            second.arm(self.lower)

        def raise_(self, eventtime):
            self.n += 1

        def lower(self, eventtime):
            self.n = 0
"""


def test_f_method_handoff_already_followed(tmp_path):
    # typed + for-iterated + a setter method's parameter store already drains on base (slot keys + holders);
    # locked against the new rule's reorder (its duplicate site must change nothing).
    facts = _facts(tmp_path, {"pkg/hub.py": LOOP_F, "pkg/app.py": APP_F})
    loops = _loops(facts)
    assert set(loops) == {"loop:pkg.hub.Hub"}
    assert sorted(loops["loop:pkg.hub.Hub"]["callbacks"]) == [
        "pkg.app.Panel.lower", "pkg.app.Panel.raise_"]
    c = _cand(facts, "pkg.app.Panel.n")
    assert c is not None and c.one_loop


# ----------------------------------------------------------------------------- corners (pass on base and work)

# a method-named attribute never fills (no container key), so a shadowed method drains nothing even
# though the rule's shape matches. The rebind keeps the receiver untyped, so the rule is reached.
LOOP_G_SHADOW = """\
    class Job:
        def __init__(self, run):
            self.run = run

        def run(self, eventtime):
            pass


    class Sched:
        def __init__(self):
            self._items = []
            self._process = False

        def add(self, item):
            items = list(self._items)
            items.append(item)
            self._items = items

        def _fire(self, eventtime):
            for w in self._items:
                w.run(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._fire(0.)
"""

APP_G = """\
    from pkg.sched import Job, Sched


    class Top:
        def __init__(self):
            self.sched = Sched()
            self.sched.add(Job(self.work))

        def work(self, eventtime):
            pass
"""


def test_control_shadowed_method_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/sched.py": LOOP_G_SHADOW, "pkg/app.py": APP_G})) == {}


# a property-named attribute never fills either (no container key).
LOOP_H_PROP = """\
    class Task:
        def __init__(self, fn):
            self.fn = fn

        @property
        def fn(self):
            return self._fn

        @fn.setter
        def fn(self, v):
            self._fn = v


    class Sched:
        def __init__(self):
            self._items = []
            self._process = False

        def add(self, item):
            items = list(self._items)
            items.append(item)
            self._items = items

        def _fire(self, eventtime):
            for w in self._items:
                w.fn(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._fire(0.)
"""

APP_H = """\
    from pkg.sched import Sched, Task


    class Top:
        def __init__(self):
            self.sched = Sched()
            self.sched.add(Task(self.work))

        def work(self, eventtime):
            pass
"""


def test_control_property_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/sched.py": LOOP_H_PROP, "pkg/app.py": APP_H})) == {}


# a call the type rules resolve is a method call, even when the container's elements store the same name:
# the type (primary) wins over the overlay. Without the guard the container reading would drain.
LOOP_I_CONTRA = """\
    class H:
        def __init__(self, m):
            self.m = m


    class W:
        def m(self, eventtime):
            pass


    class Hub:
        def __init__(self):
            self._hs = {}
            self._process = False

        def register(self, k, fn):
            self._hs[k] = H(fn)

        def _fire(self, eventtime, keys):
            for k in keys:
                x = W()
                x = self._hs.get(k)
                x.m(eventtime)

        def run(self):
            self._process = True
            while self._process:
                self._fire(0., [])
"""

APP_I = """\
    from pkg.hub import Hub


    class Top:
        def __init__(self):
            self.hub = Hub()
            self.hub.register(1, self.work)

        def work(self, eventtime):
            pass
"""


def test_control_resolved_call_no_loop(tmp_path):
    assert _loops(_facts(tmp_path, {"pkg/hub.py": LOOP_I_CONTRA, "pkg/app.py": APP_I})) == {}
