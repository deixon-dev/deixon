"""Two more project-loop shapes, found by structure only (``concurrency.py`` header, "Project event loops"; names never decide).

1. *Registration through a parameter.* A loop method stores its parameter into a container
   (``register(self, fd, instance, events)``: ``self.socket_map[fd] = instance``) and a handler passes itself
   (``self.poller.register(self._fileno, self, events)``). The loop's drain takes the objects back out
   (``obj = smap_get(fd)`` with ``smap_get = self.socket_map.get``) and calls their methods under a while loop of
   its own code: those methods, as each subclass of the registering class defines them, are the loop's callbacks.
   The registering call may go through an untyped receiver (``self.poller = poller``); it is then resolved by
   interface (every member used on the receiver, and the arity of every call on it, fits one class hierarchy only).
2. *An element-method drain to a stored callable.* A heap of objects that register themselves
   (``self._sched.register(self)``; ``heapq.heappush(self._tasks, what)``) is drained through a method of each element
   (``for call in calls: call.call()``), and that method calls a callable the element stores (``self._target(...)``).
   The stored callables (``loop.call_later(1, self.on_timeout)``) are the loop's callbacks, each a run of its own.

Controls: the same structures with no while loop that keeps taking work are no project loop, and the registered
methods of a registry whose drain no while loop reaches get no ordering candidate.

Each coverage test fails without these rules and passes now. Fixtures are written to
``tmp_path`` and read statically, never run."""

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


# ----------------------------------------------------------------------- 1. registration through a parameter

POLLER = """\
    import select


    class BasePoller:
        READ = 1
        WRITE = 2

        def __init__(self):
            self.socket_map = {}

        def register(self, fd, instance, events):
            raise NotImplementedError("must be implemented in subclass")

        def unregister(self, fd):
            raise NotImplementedError("must be implemented in subclass")

        def poll(self, timeout):
            raise NotImplementedError("must be implemented in subclass")

        def loop(self, timeout=None):
            poll = self.poll
            socket_map = self.socket_map
    {run}


    class SelectPoller(BasePoller):
        def __init__(self):
            BasePoller.__init__(self)
            self._r = []

        def register(self, fd, instance, events):
            if fd not in self.socket_map:
                self.socket_map[fd] = instance
                self._r.append(fd)

        def unregister(self, fd):
            self.socket_map.pop(fd, None)

        def poll(self, timeout):
            r, _, _ = select.select(self._r, [], [], timeout)
            smap_get = self.socket_map.get
            for fd in r:
                obj = smap_get(fd)
                if obj is None or not obj.readable():
                    continue
                obj.handle_read()
"""
WHILE_RUN = "        while socket_map:\n                poll(timeout)"
ONCE_RUN = "        if socket_map:\n                poll(timeout)"

CHANNEL = """\
    import asynchat


    class Channel(asynchat.async_chat):
        def __init__(self, sock=None, poller=None):
            asynchat.async_chat.__init__(self, sock)
            self.poller = poller
            self._fileno = sock.fileno()

        def add_channel(self, map=None, events=None):
            self.poller.register(self._fileno, self, events or self.poller.READ)

        def del_channel(self, map=None):
            self.poller.unregister(self._fileno)
"""

SESSION = """\
    from pkg.loop.channel import Channel


    class Session(Channel):
        def __init__(self, sock, poller):
            Channel.__init__(self, sock, poller)
            self.buffer = []

        def readable(self):
            return len(self.buffer) < 10

        def handle_read(self):
            self.buffer.append(self.recv(512))
"""
REG = "loop:pkg.loop.channel.Channel"


def test_a_handler_that_registers_itself_through_a_parameter_is_a_registry_loop(tmp_path):
    """pyftpdlib-style: ``register(fd, instance, events)`` stores its parameter; the handler passes ``self`` through
    an untyped receiver; the drain uses a bound-method alias of the map's ``get``; the registering class inherits
    ``readable`` from a library base, and its subclass defines it."""
    facts = _facts(tmp_path, {"pkg/loop/poller.py": POLLER.replace("{run}", WHILE_RUN),
                              "pkg/loop/channel.py": CHANNEL, "pkg/app/session.py": SESSION})
    loop = _loops(facts)[REG]
    assert loop["registry"]["drains"] == ["pkg.loop.poller.SelectPoller.poll"]
    assert loop["registry"]["methods_called"] == ["handle_read", "readable"]
    (reg,) = loop["registry"]["registrations"]
    assert reg["function"] == "pkg.loop.channel.Channel.add_channel"
    assert {"pkg.app.session.Session.readable", "pkg.app.session.Session.handle_read"} <= set(loop["callbacks"])
    # the two handlers are two runs of the loop: one runs whole before the other
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.session.Session.buffer"]
    assert c.project_loop == REG and c.one_loop
    assert "pkg.app.session.Session.readable" in c.readers
    assert "pkg.app.session.Session.handle_read" in c.writers


def test_a_registry_whose_drain_no_while_loop_reaches_is_no_project_loop(tmp_path):
    """Control: the same registration and drain, but ``loop()`` polls once: nothing keeps taking work."""
    facts = _facts(tmp_path, {"pkg/loop/poller.py": POLLER.replace("{run}", ONCE_RUN),
                              "pkg/loop/channel.py": CHANNEL, "pkg/app/session.py": SESSION})
    assert REG not in _loops(facts)
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.session.Session.buffer"]


def test_a_parameter_stored_but_never_passed_self_registers_nothing(tmp_path):
    """Control: the handler passes another object (its socket), not itself. Nothing ties the objects the drain
    takes out to the handler class, so its methods are no callbacks."""
    channel = CHANNEL.replace("register(self._fileno, self, ", "register(self._fileno, self.socket, ")
    facts = _facts(tmp_path, {"pkg/loop/poller.py": POLLER.replace("{run}", WHILE_RUN),
                              "pkg/loop/channel.py": channel, "pkg/app/session.py": SESSION})
    assert REG not in _loops(facts)


# --------------------------------------------------------- 2. element-method drain to a stored callable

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

        def cancel(self):
            self.cancelled = True
            self._target = None


    class Loop:
        def __init__(self):
            self.sched = Scheduler()
            self.running = True

        def call_later(self, seconds, target, *args, **kwargs):
            kwargs["_scheduler"] = self.sched
            return Timer(seconds, target, *args, **kwargs)

        def run(self):
            sched_poll = self.sched.poll
    {run}
"""
SCHED_WHILE = "        while self.running:\n                sched_poll()"
SCHED_ONCE = "        if self.running:\n                sched_poll()"

CLIENT = """\
    class Client:
        def __init__(self, loop):
            self.loop = loop
            self.pending = []
            self.timer = None

        def start(self):
            self.timer = self.loop.call_later(5, self.on_timeout)
            self.loop.call_later(0, self.flush)

        def on_timeout(self):
            self.pending = []

        def flush(self):
            if self.pending:
                self.pending.pop(0)
"""
TIMERS = "loop:pkg.loop.sched.Timer"


def test_an_element_method_drain_makes_the_stored_callables_callbacks(tmp_path):
    """The scheduler drains a heap of self-registered timers through ``call.call()``; ``call`` calls the timer's
    stored ``_target``. Each callable handed to ``call_later`` is a run of its own."""
    facts = _facts(tmp_path, {"pkg/loop/sched.py": SCHED.replace("{run}", SCHED_WHILE),
                              "pkg/app/client.py": CLIENT})
    loop = _loops(facts)[TIMERS]
    assert loop["registry"]["drains"] == ["pkg.loop.sched.Scheduler.poll"]
    assert loop["registry"]["methods_called"] == ["call"]
    assert {"pkg.app.client.Client.on_timeout", "pkg.app.client.Client.flush"} <= set(loop["callbacks"])
    assert loop["registry"]["stored_callables"] == {"pkg.loop.sched.Timer._target": [
        "pkg.app.client.Client.flush", "pkg.app.client.Client.on_timeout"]}
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.client.Client.pending"]
    assert c.project_loop == TIMERS and c.one_loop
    assert set(c.callbacks) == {"pkg.app.client.Client.on_timeout", "pkg.app.client.Client.flush"}


def test_an_element_method_drain_no_while_loop_reaches_is_no_project_loop(tmp_path):
    """Control: ``run()`` polls the scheduler once."""
    facts = _facts(tmp_path, {"pkg/loop/sched.py": SCHED.replace("{run}", SCHED_ONCE),
                              "pkg/app/client.py": CLIENT})
    assert TIMERS not in _loops(facts)
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.client.Client.pending"]


def test_both_shapes_in_one_package_are_told_apart_by_arity(tmp_path):
    """``self._sched.register(self)`` (one argument) and ``self.poller.register(fd, self, events)`` (three) name
    methods of the same name on two unrelated classes. An untyped receiver resolves by interface only to the class
    whose methods accept every call made on it: the timers register with the scheduler, the channels with the
    poller."""
    facts = _facts(tmp_path, {"pkg/loop/poller.py": POLLER.replace("{run}", WHILE_RUN),
                              "pkg/loop/channel.py": CHANNEL, "pkg/app/session.py": SESSION,
                              "pkg/loop/sched.py": SCHED.replace("{run}", SCHED_WHILE),
                              "pkg/app/client.py": CLIENT})
    loops = _loops(facts)
    assert loops[REG]["registry"]["registrations"][0]["function"] == "pkg.loop.channel.Channel.add_channel"
    assert loops[TIMERS]["registry"]["registrations"][0]["function"] == "pkg.loop.sched.Timer.__init__"
    assert "pkg.app.client.Client.flush" not in loops[REG]["callbacks"]
    assert "pkg.app.session.Session.readable" not in loops[TIMERS]["callbacks"]


def test_the_drained_list_may_name_its_elements_differently(tmp_path):
    """The heap's elements are popped into ``call`` and collected in ``calls``; the drain names them ``due``: the
    list is filled only with elements taken out of the heap, so ``due`` is one of them."""
    sched = SCHED.replace("{run}", SCHED_WHILE).replace("for call in calls:\n                call.call()",
                                                        "for due in calls:\n                due.call()")
    facts = _facts(tmp_path, {"pkg/loop/sched.py": sched, "pkg/app/client.py": CLIENT})
    loop = _loops(facts)[TIMERS]
    assert loop["registry"]["drains"] == ["pkg.loop.sched.Scheduler.poll"]
    assert {"pkg.app.client.Client.on_timeout", "pkg.app.client.Client.flush"} <= set(loop["callbacks"])


def test_a_stored_callable_is_a_run_of_its_own_not_part_of_the_method_that_calls_it(tmp_path):
    """With a typed receiver the call graph itself dispatches ``self._target(...)`` to the stored callables. They
    are still runs of their own: the element method's run stops at that call, so no pair puts a callback against
    the same code reached through ``Timer.call``."""
    client = CLIENT.replace("    class Client:\n        def __init__(self, loop):",
                            "    from pkg.loop.sched import Loop\n\n\n"
                            "    class Client:\n        def __init__(self, loop: Loop):")
    facts = _facts(tmp_path, {"pkg/loop/sched.py": SCHED.replace("{run}", SCHED_WHILE), "pkg/app/client.py": client})
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.client.Client.pending"]
    assert c.project_loop == TIMERS
    assert set(c.callbacks) == {"pkg.app.client.Client.on_timeout", "pkg.app.client.Client.flush"}


def test_an_interface_two_unrelated_hierarchies_fit_resolves_nothing(tmp_path):
    """Control: another class with the same ``register(what)`` makes ``self._sched`` ambiguous: names never decide,
    so the timers register nowhere and no loop is found."""
    other = """\
        class Registry:
            def __init__(self):
                self.items = set()

            def register(self, what):
                self.items.add(what)

            def unregister(self, what):
                self.items.discard(what)
    """
    sched = SCHED.replace("{run}", SCHED_WHILE)
    facts = _facts(tmp_path, {"pkg/loop/sched.py": sched, "pkg/app/client.py": CLIENT,
                              "pkg/zz/__init__.py": "", "pkg/zz/registry.py": other})
    assert TIMERS not in _loops(facts)
    # without the other class, the same package is a loop
    facts = _facts(tmp_path / "x", {"pkg/loop/sched.py": sched, "pkg/app/client.py": CLIENT})
    assert TIMERS in _loops(facts)
