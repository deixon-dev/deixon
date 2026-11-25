"""The project-loop overlay finds callback loops it missed and drops structures that are not loops, by code structure only
(``concurrency.py`` header, "Project event loops"; names still only raise confidence).

Coverage, each shape written here as a small package of our own:
- a queue drained through a helper that calls its parameter (``self._run_callback(self._callbacks.popleft())``);
- callables stored wrapped (``functools.partial(wrap(callback), *args)`` with ``wrap`` returning a callable of its
  argument): the stored callable is still the parameter's, followed to the callers;
- an object registry (``map[fd] = self`` in ``add_channel``; ``obj = map.get(fd)``; ``obj.handle_read_event()``
  through a helper, under a module-level ``while map:`` loop), and a hand-off slot drained by one of the registered
  objects' handlers (a trigger's thunks);
- a loop whose while loop is in an object it builds (a poller made in ``__init__``), reached through a callable
  passed by ``**dict(...)``.
Precision: done-callbacks a future runs once (no while loop of its own), callbacks configured in ``__init__``, a
``threading.Thread`` subclass's ``run`` loop, a backlog loop (``while self._pending: ...pop``), a retry loop that
takes one item and breaks, and a callable called only in an ``except`` handler are not project loops.

Each rule's test fails without that rule and passes now; the controls (a shape just outside each rule, and the
loops that must stay loops) pass on both. Fixtures are written to ``tmp_path`` and read statically, never run."""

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


# ----------------------------------------------------------------------------------------------- coverage

IOLOOP = """\
    import collections
    import functools


    def wrap(fn):
        if fn is None:
            return fn

        def wrapped(*args, **kwargs):
            return fn(*args, **kwargs)
        return wrapped


    class Loop:
        def __init__(self):
            self._callbacks = collections.deque()
            self._running = False

        def add_callback(self, callback, *args):
            self._callbacks.append({store})

        def _run_callback(self, callback):
            try:
                callback()
            except Exception:
                pass

        def start(self):
            self._running = True
            while True:
                for i in range(len(self._callbacks)):
    {drain}
                if not self._running:
                    break
"""
HELPER_DRAIN = "                self._run_callback(self._callbacks.popleft())"
DIRECT_DRAIN = "                cb = self._callbacks.popleft()\n                    cb()"
# a helper that keeps its parameter and never calls it: no drain
KEEPER = IOLOOP.replace("            try:\n                callback()\n            except Exception:\n                pass",
                        "            self.last = callback")

APP = """\
    from pkg.loop.ioloop import Loop


    class Counter:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.items = {}

        def schedule(self, k):
            self.loop.add_callback(self.add, k)
            self.loop.add_callback(self.drop, k)

        def add(self, k):
            self.items[k] = 1

        def drop(self, k):
            if k in self.items:
                del self.items[k]
"""
LOOP = "loop:pkg.loop.ioloop.Loop"


def _ioloop(store, drain, base=IOLOOP):
    return base.format(store=store, drain=drain)


def test_a_queue_drained_through_a_helper_that_calls_its_parameter(tmp_path):
    """tornado <= 4.5 shape: the popped callable is passed to ``_run_callback``, which calls it."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": _ioloop("callback", HELPER_DRAIN), "pkg/app/counter.py": APP})
    loop = facts.project_loops[LOOP]
    assert loop["drains"] == {"pkg.loop.ioloop.Loop._callbacks": ["pkg.loop.ioloop.Loop.start"]}
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.counter.Counter.items"]
    assert c.project_loop == LOOP and set(c.callbacks) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}


def test_a_helper_that_does_not_call_its_parameter_drains_nothing(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": _ioloop("callback", HELPER_DRAIN, KEEPER),
                              "pkg/app/counter.py": APP})
    assert LOOP not in facts.project_loops and not facts.loop_candidates


def test_a_callable_stored_wrapped_is_still_the_parameters(tmp_path):
    """``functools.partial(wrap(callback), *args)``: ``wrap`` returns ``fn`` or a nested function that calls it."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": _ioloop("functools.partial(wrap(callback), *args)", DIRECT_DRAIN),
                              "pkg/app/counter.py": APP})
    loop = facts.project_loops[LOOP]
    assert "pkg.loop.ioloop.Loop.add_callback" in loop["handoff_methods"]
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}
    assert [c for c in facts.loop_candidates if c.state == "pkg.app.counter.Counter.items"]


def test_a_function_that_does_not_return_a_callable_of_its_argument_is_no_wrapper(tmp_path):
    """Control: ``describe(fn)`` returns a string, so what is stored is not ``callback``."""
    io = _ioloop("functools.partial(describe(callback), *args)", DIRECT_DRAIN).replace(
        "    def wrap(fn):", "    def describe(fn):\n        return repr(fn)\n\n\n    def wrap(fn):")
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": io, "pkg/app/counter.py": APP})
    assert not facts.project_loops.get(LOOP, {}).get("callbacks")
    assert not facts.loop_candidates


CORE = """\
    import select
    import threading

    socket_map = {}


    def readwrite(obj, flags):
        if flags & 1:
            obj.handle_read_event()
        if flags & 4:
            obj.handle_write_event()


    def poll(timeout=0.0, map=None):
        if map is None:
            map = socket_map
        for fd, flags in select.poll().poll(timeout):
            obj = map.get(fd)
            if obj is None:
                continue
            readwrite(obj, flags)


    def loop(timeout=30.0, map=None):
        if map is None:
            map = socket_map
        poll_fun = poll
    {run}


    class dispatcher:
        def __init__(self, map=None):
            self._map = socket_map if map is None else map
            self._fileno = None

        def add_channel(self, map=None):
            if map is None:
                map = self._map
            map[self._fileno] = self

        def handle_read_event(self):
            self.handle_read()

        def handle_write_event(self):
            self.handle_write()

        def handle_read(self):
            pass

        def handle_write(self):
            pass


    class Trigger:
        def __init__(self):
            self.lock = threading.Lock()
            self.thunks = []

        def pull_trigger(self, thunk=None):
            if thunk:
                with self.lock:
                    self.thunks.append(thunk)

        def handle_read(self):
            with self.lock:
                for thunk in self.thunks:
                    thunk()
                self.thunks = []


    class trigger(Trigger, dispatcher):
        def __init__(self, map=None):
            Trigger.__init__(self)
            dispatcher.__init__(self, map)
"""
WHILE_RUN = "    while map:\n            poll_fun(timeout, map)"
ONCE_RUN = "    poll_fun(timeout, map)"
CHANNEL = """\
    from pkg.loop.core import dispatcher


    class Channel(dispatcher):
        def __init__(self, map=None):
            dispatcher.__init__(self, map)
            self.pending = []

        def handle_read(self):
            self.pending.append(1)

        def handle_write(self):
            if self.pending:
                self.pending.pop(0)

        def done(self):
            pass
"""
REG = "loop:pkg.loop.core.dispatcher"


def _core(run):
    return CORE.replace("{run}", run)


def test_an_object_registry_drained_under_a_while_loop_is_a_project_loop(tmp_path):
    """waitress's wasyncore shape: objects register themselves into the map; a module-level ``while map:`` loop
    (through ``poll_fun = poll``) takes them out by fd and calls their handlers through a helper."""
    facts = _facts(tmp_path, {"pkg/loop/core.py": _core(WHILE_RUN), "pkg/app/channel.py": CHANNEL})
    loop = facts.project_loops[REG]
    assert loop["registry"]["drains"] == ["pkg.loop.core.poll"]
    assert loop["registry"]["methods_called"] == ["handle_read_event", "handle_write_event"]
    assert loop["registry"]["registrations"][0]["function"] == "pkg.loop.core.dispatcher.add_channel"
    assert {"pkg.loop.core.dispatcher.handle_read_event", "pkg.loop.core.dispatcher.handle_write_event"} <= \
        set(loop["callbacks"])
    # the subclass's handlers run inside those runs: an ordering candidate on its state
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.channel.Channel.pending"]
    assert c.project_loop == REG and "pkg.app.channel.Channel.handle_write" in c.readers
    # the trigger's thunks are drained by one of the registered objects' handlers (``trigger`` mixes ``Trigger``
    # into a dispatcher): a hand-off slot of that loop; ``pull_trigger`` is public and takes a lock
    t = facts.project_loops["loop:pkg.loop.core.Trigger"]
    assert t["drains"] == {"pkg.loop.core.Trigger.thunks": ["pkg.loop.core.Trigger.handle_read"]}
    assert {"function": "pkg.loop.core.Trigger.pull_trigger", "why": "public and takes a lock"} in t["cross_thread"]


def test_a_registry_not_drained_under_a_while_loop_is_no_project_loop(tmp_path):
    """Control: ``loop()`` polls once. Nothing takes work repeatedly, so neither the registry nor the trigger's
    thunks (drained by a handler of a registry that is no loop) are a project loop."""
    facts = _facts(tmp_path, {"pkg/loop/core.py": _core(ONCE_RUN), "pkg/app/channel.py": CHANNEL})
    assert not _loops(facts) and not facts.loop_candidates


def test_registry_links_need_a_common_origin_and_the_registering_classs_interface(tmp_path):
    """Controls: objects taken from another container (``other_map``), or used through a member the registering
    class does not have, are not the registry's."""
    other = _core(WHILE_RUN).replace("socket_map = {}", "socket_map = {}\n    other_map = {}").replace(
        "        if map is None:\n            map = socket_map\n        for fd", "        map = other_map\n        for fd")
    assert REG not in _facts(tmp_path / "a", {"pkg/loop/core.py": other, "pkg/app/channel.py": CHANNEL}).project_loops
    odd = _core(WHILE_RUN).replace("            readwrite(obj, flags)",
                                             "            readwrite(obj, flags)\n            obj.frobnicate()")
    assert REG not in _facts(tmp_path / "b", {"pkg/loop/core.py": odd, "pkg/app/channel.py": CHANNEL}).project_loops


POLLER_LOOP = """\
    import collections


    class _Poller:
        def __init__(self, get_wait, process_timeouts):
            self._get_wait = get_wait
            self._process_timeouts = process_timeouts
            self._stopping = False

        def start(self):
            while not self._stopping:
                self._process_timeouts()


    class IOLoop:
        def __init__(self):
            self._callbacks = collections.deque()
            self._poller = self._get_poller(self._wait, self.process_timeouts)

        @staticmethod
        def _get_poller(get_wait, process_timeouts):
            kwargs = dict(get_wait=get_wait, process_timeouts=process_timeouts)
            return _Poller(**kwargs)

        def _wait(self):
            return 0

        def add_callback_threadsafe(self, callback):
            self._callbacks.append(callback)

        def process_timeouts(self):
            for _ in range(len(self._callbacks)):
                callback = self._callbacks.popleft()
                callback()

        def start(self):
            self._poller.start()
"""
POLLER_APP = APP.replace("from pkg.loop.ioloop import Loop", "from pkg.loop.ioloop import IOLoop as Loop").replace(
    "self.loop.add_callback(", "self.loop.add_callback_threadsafe(")


def test_a_loop_whose_while_loop_is_in_an_object_it_builds(tmp_path):
    """pika's select_connection shape: ``IOLoop`` builds its poller in ``__init__`` and hands it
    ``self.process_timeouts`` through ``**dict(...)``; the poller's ``while`` loop calls it, and it drains the
    IOLoop's queue. The loop's own code includes the poller."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": POLLER_LOOP, "pkg/app/counter.py": POLLER_APP})
    loop = facts.project_loops["loop:pkg.loop.ioloop.IOLoop"]
    assert loop["drains"] == {"pkg.loop.ioloop.IOLoop._callbacks": ["pkg.loop.ioloop.IOLoop.process_timeouts"]}
    assert set(loop["callbacks"]) == {"pkg.app.counter.Counter.add", "pkg.app.counter.Counter.drop"}


# ---------------------------------------------------------------------------------------------- precision

FUTURE = """\
    class Future:
        def __init__(self):
            self._callbacks = []
            self._done = False

        def add_done_callback(self, fn):
            if self._done:
                fn(self)
            else:
                self._callbacks.append(fn)

        def set_result(self, result):
            self._done = True
            for cb in self._callbacks:
                cb(self)
            self._callbacks = None


    class Runner:
        def __init__(self):
            self.results = {}

        def run(self):
            while True:
                f = Future()
                f.add_done_callback(self.on_done)
                f.add_done_callback(self.on_other)
                f.set_result(1)

        def on_done(self, f):
            self.results[f] = 1

        def on_other(self, f):
            self.results.pop(f, None)
"""
# the twin: the class that owns the callbacks runs the while loop that drains them
OWN_LOOP = FUTURE.replace("""        def set_result(self, result):
            self._done = True
            for cb in self._callbacks:
                cb(self)
            self._callbacks = None""", """        def set_result(self, result):
            self._done = True

        def run_forever(self):
            while True:
                for cb in self._callbacks:
                    cb(self)""")


def test_done_callbacks_run_once_by_a_future_are_no_project_loop(tmp_path):
    """tornado's ``concurrent.Future`` shape: ``set_result`` runs the list once; the only ``while`` loop that reaches
    it is another class's (``Runner.run``), not the Future's own."""
    facts = _facts(tmp_path, {"pkg/loop/future.py": FUTURE})
    assert "loop:pkg.loop.future.Future" not in facts.project_loops and not facts.loop_candidates


def test_a_while_loop_in_the_slots_own_class_still_makes_a_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/future.py": OWN_LOOP})
    assert "loop:pkg.loop.future.Future" in facts.project_loops


PARSER = """\
    class Parser:
        def __init__(self, on_header=None, on_body=None):
            self._on_header = on_header
            self._on_body = on_body
            self._lines = []

        def feed(self, data):
            self._lines.extend(data)
            while self._more():
                self._on_header(data)
                self._on_body(data)

        def _more(self):
            return False
    {setter}

    class Protocol:
        def __init__(self):
            self.headers = []
            self.parser = Parser(on_header=self._on_header, on_body=self._on_body)

        def _on_header(self, h):
            self.headers.append(h)

        def _on_body(self, b):
            self.headers.clear()

        def data_received(self, d):
            self.parser.feed(d)
"""
SETTER = """
        def set_handlers(self, on_header, on_body):
            self._on_header = on_header
            self._on_body = on_body
"""


def test_callbacks_configured_in_init_are_no_hand_off_queue(tmp_path):
    """gunicorn's callback parser shape: the slots are set once, in ``__init__``, from constructor parameters, and
    called synchronously while parsing input."""
    facts = _facts(tmp_path, {"pkg/loop/parser.py": PARSER.format(setter="")})
    assert "loop:pkg.loop.parser.Parser" not in facts.project_loops and not facts.loop_candidates


def test_callbacks_also_set_after_construction_stay_a_hand_off(tmp_path):
    """Control: a method other than the constructor stores into the same slots."""
    facts = _facts(tmp_path, {"pkg/loop/parser.py": PARSER.format(setter=SETTER)})
    assert "loop:pkg.loop.parser.Parser" in facts.project_loops


RELOADER = """\
    import threading


    class Reloader({base}):
        def __init__(self):
            {init}
            self._callback = None

        def set_callback(self, callback):
            self._callback = callback

        def run(self):
            while True:
                self._callback("file")


    class App:
        def __init__(self):
            self.files = []
            r = Reloader()
            r.set_callback(self.reload)

        def reload(self, f):
            self.files.append(f)
"""


def test_a_thread_subclasss_run_loop_is_a_thread_context_not_a_project_loop(tmp_path):
    """gunicorn's reloader shape: the drain runs on the thread ``run`` starts, which the thread rules model."""
    src = RELOADER.format(base="threading.Thread", init="super().__init__()")
    facts = _facts(tmp_path, {"pkg/loop/reloader.py": src})
    assert "loop:pkg.loop.reloader.Reloader" not in facts.project_loops
    assert any(c.kind == "thread" and "pkg.loop.reloader.Reloader.run" in c.entries for c in facts.contexts)


def test_the_same_run_loop_without_the_thread_base_is_a_project_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/reloader.py": RELOADER.format(base="object", init="pass")})
    assert "loop:pkg.loop.reloader.Reloader" in facts.project_loops


DISPATCH = """\
    import collections


    class Channel:
        def __init__(self):
            self._consumers = {{}}
            self._pending = collections.deque()
            self._running = True

        def basic_consume(self, tag, callback):
            self._consumers[tag] = callback

        def on_deliver(self, tag, msg):
            self._pending.append(msg)
    {loop}
"""
BACKLOG = """
        def flush(self, tag):
            while self._pending:
                self._consumers[tag](self._pending.popleft())
"""
WORKLOOP = """
        def flush(self, tag):
            while self._running:
                self._consumers[tag](self._pending.popleft())
"""
RETRY = """
        def flush(self, tag):
            while 1:
                try:
                    msg = self._pending.popleft()
                except IndexError:
                    continue
                else:
                    self._consumers[tag](msg)
                    break
"""
EXCEPT = """
        def flush(self, tag):
            while self._running:
                try:
                    self._pending.popleft()
                except IndexError:
                    self._consumers[tag](None)
"""
CONSUMER = """\
    from pkg.loop.channel import Channel


    class Consumer:
        def __init__(self, ch: Channel):
            self.seen = []
            ch.basic_consume("a", self.on_a)
            ch.basic_consume("b", self.on_b)

        def on_a(self, m):
            self.seen.append(m)

        def on_b(self, m):
            self.seen.clear()
"""
CH = "loop:pkg.loop.channel.Channel"


def _channel(tmp_path, loop):
    return _facts(tmp_path, {"pkg/loop/channel.py": DISPATCH.format(loop=loop), "pkg/app/consumer.py": CONSUMER})


def test_a_backlog_loop_is_no_project_loop(tmp_path):
    """pika's ``_on_deliver`` shape: ``while self._pending:`` stops when the backlog it pops is empty."""
    assert CH not in _channel(tmp_path, BACKLOG).project_loops


def test_a_retry_loop_that_takes_one_item_and_breaks_is_no_project_loop(tmp_path):
    """A pool's ``Resource.acquire`` shape: ``while 1:`` ... the drained call's block ends with ``break``."""
    assert CH not in _channel(tmp_path, RETRY).project_loops


def test_a_callable_called_only_in_an_except_handler_is_no_drain(tmp_path):
    """tornado's curl client shape: the queued callback is called only to report a failure."""
    assert CH not in _channel(tmp_path, EXCEPT).project_loops


def test_a_loop_that_keeps_taking_work_is_a_project_loop(tmp_path):
    """Control for the three above: the same dispatch inside ``while self._running:``."""
    facts = _channel(tmp_path, WORKLOOP)
    assert set(facts.project_loops[CH]["callbacks"]) == {"pkg.app.consumer.Consumer.on_a",
                                                         "pkg.app.consumer.Consumer.on_b"}
    assert [c for c in facts.loop_candidates if c.state == "pkg.app.consumer.Consumer.seen"]
