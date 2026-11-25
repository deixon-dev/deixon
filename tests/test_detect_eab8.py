"""A server's accept handler that the loop keeps running after the
server's ``stop()`` is a caller-vs-loop-callback ordering on one loop, and the project-loop overlay missed the pair
for two structural reasons:

1. *A call of a parameter.* The accept handler is a function defined inside ``add_accept_handler(sock, callback)``
   that calls ``callback(conn)``, a closure variable; the call graph leaves it unresolved, so the handler's run never
   reached ``Server._handle_connection``. A run now follows a call of its own or an enclosing function's parameter
   to the callables the resolved call sites pass for it (directly, forwarded, or read from a slot holding stored
   callables), never into a drained slot's callables (each is a run of its own).
2. *Caller code is no run.* ``Server.stop()`` is public caller code that calls into the loop
   (``self.loop.remove_handler(fd)``); the overlay paired only runs with runs. A public function that calls a
   loop method (not a hand-off method, not a constructor, not one whose call runs the loop) is now a *caller step*:
   its loop calls' accesses pair with the runs' (``LoopCandidate.caller_steps`` / ``step_pairs``; a candidate whose
   every pair is such a step is ``caller_only`` and is not labelled one event loop), and slices list the steps among
   the proposal's functions. Ranking and labels only: nothing is refuted.

Each test fails without these rules and passes now, with refuting controls. Fixtures are our own
packages, written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices


def _write(root, files):
    files = {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/app/__init__.py": "", **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _facts(root, files):
    _write(root, files)
    return concurrency_facts(build_index(str(root)))


LOOP = "loop:pkg.loop.ioloop.Loop"
IOLOOP = """\
    class Loop:
        def __init__(self):
            self._handlers = {}
            self._callbacks = []
            self._running = False

        def add_handler(self, fd, handler):
            self._handlers[fd] = handler

        def remove_handler(self, fd):
            self._handlers.pop(fd, None)

        def add_callback(self, callback):
            self._callbacks.append(callback)

        def _poll(self):
            return []

        def _run_callback(self, callback):
            try:
                callback()
            except Exception:
                pass

        def start(self):
            self._running = True
            while self._running:
                callbacks = self._callbacks
                self._callbacks = []
                for cb in callbacks:
                    self._run_callback(cb)
                for fd in self._poll():
                    self._handlers[fd](fd)
"""
SERVER = """\
    from pkg.loop.ioloop import Loop


    def add_accept_handler(sock, callback, loop: Loop):
        def accept_handler(fd):
            for i in range(8):
                conn = sock.accept()
{call}
        loop.add_handler(sock.fileno(), accept_handler)


    class Server:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.sockets = {{}}
            self.conns = []

        def add_sockets(self, sockets):
            for sock in sockets:
                self.sockets[sock.fileno()] = sock
                add_accept_handler(sock, self._handle_connection, self.loop)

        def _handle_connection(self, conn):
            self.conns.append(conn)

        def reap(self):
            self.loop.add_callback(self._reap)

        def _reap(self):
            self.conns = []

        def stop(self):
            for fd in list(self.sockets):
                self.loop.remove_handler(fd)
"""
CALLS = "                callback(conn)"
KEEPS = "                accept_handler.pending = (callback, conn)"


def test_a_run_follows_a_call_of_an_enclosing_functions_parameter(tmp_path):
    """The accept handler's run reaches ``Server._handle_connection`` (passed as ``callback`` by ``add_sockets``),
    so its append to ``Server.conns`` pairs with the ``_reap`` callback's store."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": SERVER.format(call=CALLS)})
    assert "pkg.app.server.add_accept_handler.accept_handler" in facts.project_loops[LOOP]["callbacks"]
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.server.Server.conns"]
    assert set(c.callbacks) == {"pkg.app.server.add_accept_handler.accept_handler", "pkg.app.server.Server._reap"}
    assert "pkg.app.server.Server._handle_connection" in c.writers and c.one_loop


def test_control_a_parameter_the_handler_never_calls_reaches_nothing(tmp_path):
    """Refuting control: the handler only keeps the callable; nothing it runs touches ``Server.conns``."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": SERVER.format(call=KEEPS)})
    assert not [c for c in facts.loop_candidates if c.state == "pkg.app.server.Server.conns"]


def test_a_drained_slots_callables_stay_runs_of_their_own(tmp_path):
    """Control on rule 1: ``self._run_callback(cb)`` in the drain passes a value taken out of the loop's queue to a
    helper that calls its parameter; the drain's run never grows into the callbacks' (a pair inside one run would hide
    their order), so ``Server.conns`` pairs two runs, not the drain."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": SERVER.format(call=CALLS)})
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.server.Server.conns"]
    assert "<drain>" not in c.callbacks


def test_caller_code_that_removes_a_handler_pairs_with_the_loops_dispatch(tmp_path):
    """``Server.stop`` calls ``self.loop.remove_handler(fd)``, writing ``Loop._handlers``, which the loop's drain reads
    to dispatch the accept handler: a caller step against a run. No two runs conflict on it, so the candidate is
    ``caller_only``, not one-loop."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": SERVER.format(call=CALLS)})
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.loop.ioloop.Loop._handlers"]
    assert c.caller_only and not c.one_loop and c.caller_steps == ["pkg.app.server.Server.stop"]
    assert c.callbacks == ["<drain>"] and c.project_loop == LOOP
    (y, x) = c.step_pairs[0]
    assert y.context == "caller" and y.function == "pkg.loop.ioloop.Loop.remove_handler" and y.rw == "write"
    assert y.path[0] == "pkg.app.server.Server.stop (caller step)"
    assert x.function == "pkg.loop.ioloop.Loop.start" and x.rw == "read"


def test_slices_list_the_caller_step_and_do_not_label_it_one_loop(tmp_path):
    _write(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": SERVER.format(call=CALLS)})
    index = build_index(str(tmp_path))
    props = propose_slices(index, root=tmp_path, patterns=None, history_root=None, facts=concurrency_facts(index))
    (p,) = [p for p in props if "pkg.loop.ioloop.Loop._handlers" in p.state]
    assert "pkg.app.server.Server.stop" in p.functions
    labels = [s.label for s in p.signals if "project-loop" in s.source]
    assert labels and all("caller code vs a loop callback" in x and not x.startswith("one event loop") for x in labels)


CONTROLS = """\
    from pkg.loop.ioloop import Loop


    class Configured:
        def initialize(self):
            pass


    class Owner:
        def __init__(self, loop: Loop):
            self.loop = loop
            self.loop.remove_handler(3)

        def queue(self, f):
            self.loop.add_callback(f)

        def run(self):
            self.loop.remove_handler(4)
            self.loop.start()


    def handle(fd):
        pass


    def register(loop: Loop):
        loop.add_handler(1, handle)
"""


def test_control_constructors_hand_offs_and_loop_runners_are_no_caller_steps(tmp_path):
    """Refuting controls: ``Owner.__init__`` (a constructor: nothing of the new object is pending), ``Owner.queue``
    (only a hand-off method: the loop's own queue order) and ``Owner.run`` (its call runs the loop: it is the loop, not
    a step between callbacks) call into the loop but are not caller steps, so no ``Loop._handlers`` candidate."""
    facts = _facts(tmp_path, {"pkg/loop/ioloop.py": IOLOOP, "pkg/app/owner.py": CONTROLS})
    assert LOOP in facts.project_loops
    assert not [c for c in facts.loop_candidates if c.state == "pkg.loop.ioloop.Loop._handlers"]
    assert not any(c.caller_steps for c in facts.loop_candidates)
