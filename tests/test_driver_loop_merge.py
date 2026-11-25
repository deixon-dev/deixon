"""Project loops one driver loop drains are one loop (``concurrency.py`` header, "Project event loops").

An asyncore-style ``_IOLoop.loop`` runs ``while socket_map: poll(timeout); sched_poll()``: ``poll`` drains the registry of
``AsyncChat`` channels and ``sched.poll`` drains the ``_CallLater`` timers. The two were two loop ids, so a timer
callback against a channel callback was no one-loop candidate and ``@loop`` could name only one of them. Now loops with
the same outer drivers (functions whose while loops reach their drains, not themselves inside another driver's while
loop) are one loop, ``loop:<the drivers' class>``, and the member loops' ids are its aliases, which confirm's
``@loop`` resolution accepts as well. Loops driven apart (each by its own thread's while loop) stay apart.

Each coverage test fails without the merge and passes now; the controls pass on both. Fixtures are written
to ``tmp_path`` and read statically, never run."""

import textwrap
import types

from deixon_engine.confirm import _project_loop_of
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


SCHED = """\
    import heapq
    import time


    class Scheduler:
        def __init__(self):
            self._tasks = []

        def register(self, what):
            heapq.heappush(self._tasks, what)

        def poll(self):
            now = time.monotonic()
            calls = []
            while self._tasks:
                if now < self._tasks[0].timeout:
                    break
                call = heapq.heappop(self._tasks)
                if not call.cancelled:
                    calls.append(call)
            for call in calls:
                call.call()


    class Timer:
        def __init__(self, seconds, target, *args, **kwargs):
            self._target = target
            self._args = args
            self.timeout = time.monotonic() + seconds
            self.cancelled = False
            self._sched = kwargs.pop("_scheduler")
            self._sched.register(self)

        def __lt__(self, other):
            return self.timeout < other.timeout

        def call(self):
            self._target(*self._args)
"""

POLLER = """\
    import select

    from pkg.loop.sched import Scheduler, Timer


    class BasePoller:
        def __init__(self):
            self.socket_map = {}
            self.sched = Scheduler()

        def register(self, fd, instance, events):
            raise NotImplementedError("must be implemented in subclass")

        def poll(self, timeout):
            raise NotImplementedError("must be implemented in subclass")

        def call_later(self, seconds, target, *args, **kwargs):
            kwargs["_scheduler"] = self.sched
            return Timer(seconds, target, *args, **kwargs)

    {driver}


    class SelectPoller(BasePoller):
        def __init__(self):
            BasePoller.__init__(self)
            self._r = []

        def register(self, fd, instance, events):
            if fd not in self.socket_map:
                self.socket_map[fd] = instance
                self._r.append(fd)

        def poll(self, timeout):
            r, _, _ = select.select(self._r, [], [], timeout)
            smap_get = self.socket_map.get
            for fd in r:
                obj = smap_get(fd)
                if obj is None or not obj.readable():
                    continue
                obj.handle_read()
"""
# one while loop drains both: the registry (``poll``) and the timers (``sched.poll``)
ONE_DRIVER = """\
        def loop(self, timeout=None):
            poll = self.poll
            socket_map = self.socket_map
            sched_poll = self.sched.poll
            while socket_map:
                poll(timeout)
                sched_poll()"""
# the timers drained by a while loop of their own, which runs inside the outer driver's loop: still one loop
NESTED_DRIVER = """\
        def loop(self, timeout=None):
            while self.socket_map:
                self.poll(timeout)
                self._run_timers()

        def _run_timers(self):
            rounds = 0
            while rounds < 3:
                rounds += 1
                self.sched.poll()"""
# control: each drain has a thread of its own, each with its own while loop
TWO_THREADS = """\
        def start(self):
            threading.Thread(target=self._io_loop).start()
            threading.Thread(target=self._timer_loop).start()

        def _io_loop(self):
            while self.socket_map:
                self.poll(1.0)

        def _timer_loop(self):
            while True:
                self.sched.poll()"""

CHANNEL = """\
    import asynchat


    class Channel(asynchat.async_chat):
        def __init__(self, sock=None, poller=None):
            asynchat.async_chat.__init__(self, sock)
            self.poller = poller
            self._fileno = sock.fileno()

        def add_channel(self, map=None, events=None):
            self.poller.register(self._fileno, self, events or 1)
"""

SESSION = """\
    from pkg.loop.channel import Channel


    class Session(Channel):
        def __init__(self, sock, poller):
            Channel.__init__(self, sock, poller)
            self.buffer = []
            self.idle = self.poller.call_later(30, self.on_idle)

        def readable(self):
            return True

        def handle_read(self):
            self.buffer.append(self.recv(512))

        def on_idle(self):
            self.buffer = []
"""
MERGED = "loop:pkg.loop.poller.BasePoller"
REG = "loop:pkg.loop.channel.Channel"
TIMERS = "loop:pkg.loop.sched.Timer"


def _files(driver):
    poller = POLLER.replace("    {driver}", textwrap.indent(textwrap.dedent(driver), "        ").rstrip())
    if "threading" in driver:
        poller = "    import threading\n" + poller
    return {"pkg/loop/sched.py": SCHED, "pkg/loop/poller.py": poller, "pkg/loop/channel.py": CHANNEL,
            "pkg/app/session.py": SESSION}


def test_loops_one_while_loop_drains_are_one_loop_named_by_the_drivers_class(tmp_path):
    facts = _facts(tmp_path, _files(ONE_DRIVER))
    loops = _loops(facts)
    assert set(loops) == {MERGED}
    loop = loops[MERGED]
    assert loop["class"] == "pkg.loop.poller.BasePoller"
    assert loop["aliases"] == [REG, TIMERS]
    assert loop["merged"]["drivers"] == ["pkg.loop.poller.BasePoller.loop"]
    assert set(loop["members"]) == {REG, TIMERS}
    assert loop["members"][REG]["registry"]["drains"] == ["pkg.loop.poller.SelectPoller.poll"]
    assert loop["members"][TIMERS]["registry"]["drains"] == ["pkg.loop.sched.Scheduler.poll"]
    # both loops' callbacks are the merged loop's
    assert {"pkg.app.session.Session.handle_read", "pkg.app.session.Session.on_idle"} <= set(loop["callbacks"])


def test_a_timer_callback_against_a_channel_callback_is_one_loop_candidate(tmp_path):
    """The idle timer's callback empties the buffer a read callback appends to: two runs of one loop, so an ordering
    candidate of the merged loop (before the merge: the timer loop and the channel loop each saw only one side)."""
    facts = _facts(tmp_path, _files(ONE_DRIVER))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.session.Session.buffer"]
    assert c.project_loop == MERGED and c.one_loop and not c.caller_only
    assert {"pkg.app.session.Session.handle_read", "pkg.app.session.Session.on_idle"} <= set(c.callbacks)
    assert c.gil == "no-window"
    assert "`Channel`" in c.loop_question and "`Timer`" in c.loop_question


def test_a_driver_inside_the_outer_drivers_loop_does_not_split_the_loop(tmp_path):
    """``_run_timers``' while loop drains the timers only, but it runs inside ``loop``'s while loop, which drains
    both: the outer driver decides, so the loops are still one."""
    facts = _facts(tmp_path, _files(NESTED_DRIVER))
    loops = _loops(facts)
    assert set(loops) == {MERGED}
    assert loops[MERGED]["merged"]["drivers"] == ["pkg.loop.poller.BasePoller.loop"]


def test_loops_driven_by_two_threads_stay_two_loops(tmp_path):
    """Control: the registry and the timers each drained by a thread of its own: their callbacks may run at once,
    so they are not merged, and no timer-vs-read candidate is claimed one-loop."""
    facts = _facts(tmp_path, _files(TWO_THREADS))
    loops = _loops(facts)
    assert {REG, TIMERS} <= set(loops)
    assert MERGED not in loops
    assert not any(v.get("aliases") for v in loops.values())
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.session.Session.buffer" and c.one_loop
                and {"pkg.app.session.Session.handle_read", "pkg.app.session.Session.on_idle"} <= set(c.callbacks)]


def test_confirm_resolves_the_merged_loop_by_its_name_its_aliases_and_the_drivers_subclass(tmp_path):
    facts = _facts(tmp_path, _files(ONE_DRIVER))
    code = types.SimpleNamespace(facts=facts, eng=facts._engine)
    for name in ("pkg.loop.poller.BasePoller", MERGED, "pkg.loop.channel.Channel", "loop:pkg.loop.sched.Timer",
                 "pkg.loop.poller.SelectPoller"):
        cid, info, how = _project_loop_of(code, name)
        assert cid == MERGED, (name, how)
        assert info["aliases"] == [REG, TIMERS]
    _, _, how = _project_loop_of(code, "pkg.loop.channel.Channel")
    assert "is its alias)" in how


def test_confirm_does_not_resolve_a_class_no_loop_names(tmp_path):
    """Control: a project class that is neither a loop, an alias nor the driver's subclass names no loop."""
    facts = _facts(tmp_path, _files(ONE_DRIVER))
    code = types.SimpleNamespace(facts=facts, eng=facts._engine)
    cid, info, how = _project_loop_of(code, "pkg.loop.sched.Scheduler")
    assert cid is None and info is None
