"""Threads the code starts through a stored factory,
and listener callbacks run on the thread that dispatches them (``concurrency.py`` header, "Execution contexts" and
"Hand-offs"; names never decide).

1. *A stored thread factory* (a messaging client's ``self.create_thread_fc = default_create_thread``;
   ``self.create_thread_fc(self.__receiver_loop)``). A call of a callable stored on an object, no project callee,
   whose every candidate (the values stored into that attribute, followed through a parameter stored there to what
   project call sites pass, and through ``a or b``) is a spawner of one kind, starts that kind of context on its
   argument. A stored value that is not a project function, or a candidate that starts nothing, gives no context.
2. *Collection dispatch* (a client's listeners). A method called on a local bound by ``for`` over a container's
   ``values()`` / ``items()`` is a call edge to that method of the classes put into the container (the queue
   forwarders); a computed name on it (``getattr(listener, "on_%s" % frame_type)``) is computed-name dispatch, spelled
   per call site, now also through ``%`` and a guard ``if frame_type in ("connected", "message")``. Listener
   methods a thread's dispatching code reaches run in that thread's context (public ones stay caller entries).

Each coverage test fails without these rules and passes now; the controls pass on both. Fixtures are
written to ``tmp_path`` and read statically, never run."""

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


UTILS = """\
    import threading


    def default_create_thread(callback):
        thread = threading.Thread(None, callback)
        thread.daemon = True
        thread.start()
        return thread


    def run_inline(callback):
        callback()
        return None
"""

CONN = """\
    from pkg.utils import default_create_thread, run_inline


    class Connection:
        def __init__(self):
            self.receipts = {}
            self.running = False
            self.create_thread_fc = {stored}

        def override_threading(self, create_thread_fc):
            self.create_thread_fc = create_thread_fc

        def start(self):
            self.running = True
            self.create_thread_fc(self._receiver_loop)

        def send(self, receipt):
            self.receipts[receipt] = None

        def _receiver_loop(self):
            while self.running:
                self._on_receipt("r")

        def _on_receipt(self, receipt):
            if receipt in self.receipts:
                del self.receipts[receipt]
"""
LOOP = "pkg.conn.Connection._receiver_loop"
THREAD = "thread:" + LOOP


def _conn(stored="default_create_thread", extra=""):
    return {"pkg/utils.py": UTILS, "pkg/conn.py": CONN.replace("{stored}", stored) + extra}


def _receipts(facts):
    return [c for c in facts.candidates if c.state == "pkg.conn.Connection.receipts"]


def test_a_thread_started_through_a_stored_factory_is_a_thread_context(tmp_path):
    """Shape a: the receiver thread is the library's own, so the receipts pair needs no sharing question."""
    facts = _facts(tmp_path, _conn())
    (ctx,) = [c for c in facts.contexts if c.id == THREAD]
    assert ctx.kind == "thread" and ctx.entries == [LOOP]
    assert "self.create_thread_fc -> pkg.utils.default_create_thread()" in ctx.evidence[0]
    assert "every candidate the code stores there (pkg.utils.default_create_thread)" in ctx.note
    assert THREAD in facts.contexts_reaching("pkg.conn.Connection._on_receipt")
    (c,) = _receipts(facts)
    assert set(c.contexts) == {"caller", THREAD}
    assert not c.depends_on_sharing and not c.question


def test_a_parameter_stored_beside_a_default_counts_what_project_sites_pass(tmp_path):
    """``self.create_thread_fc = create_thread_fc or default_create_thread``: no project site passes the parameter,
    so the default is the only candidate; the note says the user's value is assumed to do the same."""
    conn = CONN.replace("    def __init__(self):", "    def __init__(self, create_thread_fc=None):")
    conn = conn.replace("{stored}", "create_thread_fc or default_create_thread")
    app = """\
        from pkg.conn import Connection


        def make():
            return Connection()
    """
    facts = _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/conn.py": conn, "pkg/app.py": app})
    (ctx,) = [c for c in facts.contexts if c.id == THREAD]
    assert "a value the user passes (pkg.conn.Connection.override_threading(create_thread_fc))" in ctx.note


def test_a_star_imported_default_factory_is_found(tmp_path):
    """Shape b: ``from stomp.utils import *`` brings ``default_create_thread`` in."""
    files = _conn()
    files["pkg/conn.py"] = files["pkg/conn.py"].replace(
        "from pkg.utils import default_create_thread, run_inline", "from pkg.utils import *")
    facts = _facts(tmp_path, files)
    assert THREAD in {c.id for c in facts.contexts}


def test_a_stored_callable_that_starts_nothing_is_no_context(tmp_path):
    """Control: the stored callable runs its argument on the calling thread."""
    facts = _facts(tmp_path, _conn(stored="run_inline"))
    assert THREAD not in {c.id for c in facts.contexts}
    assert not facts.contexts_reaching(LOOP)


def test_a_project_site_passing_a_non_spawner_cancels_the_factory(tmp_path):
    """Control: the default starts a thread, but project code also installs one that does not; which runs is not
    known statically, so no context starts."""
    extra = """\


    def setup(conn: Connection):
        conn.override_threading(run_inline)
    """
    facts = _facts(tmp_path, _conn(extra=extra))
    assert THREAD not in {c.id for c in facts.contexts}


def test_a_stored_lambda_is_not_followed(tmp_path):
    """Control: a value that is no project function (a lambda) may do anything: no context."""
    extra = """\


    def setup(conn: Connection):
        conn.override_threading(lambda cb: cb())
    """
    facts = _facts(tmp_path, _conn(extra=extra))
    assert THREAD not in {c.id for c in facts.contexts}


# ----------------------------------------------------------------------- 2. collection dispatch ------

TRANSPORT = """\
    from pkg.utils import default_create_thread


    class Transport:
        def __init__(self):
            self.listeners = {}
            self.running = False
            self.create_thread_fc = default_create_thread

        def set_listener(self, name, listener):
            self.listeners[name] = listener

        def start(self):
            self.running = True
            self.create_thread_fc(self._receiver_loop)
            self._notify("connecting")

        def send(self, frame):
            for listener in self.listeners.values():
                listener.on_send(frame)

        def _receiver_loop(self):
            while self.running:
                frame_type = self._read()
                if frame_type in ("connected", "message"):
                    self._notify(frame_type)
                for {loopvar} in {iter}:
                    listener.on_heartbeat()

        def _read(self):
            return "message"

        def _notify(self, frame_type):
            for _, listener in sorted(self.listeners.items()):
                notify_func = getattr(listener, "on_%s" % frame_type, None)
                if notify_func:
                    notify_func()
"""
LISTENER = """\
    class Listener:
        def on_connecting(self):
            pass

        def on_connected(self):
            pass

        def on_message(self):
            pass

        def on_send(self, frame):
            pass

        def on_heartbeat(self):
            pass


    class Stats(Listener):
        def __init__(self):
            self.messages = 0
            self.beats = 0
            self.sent = 0

        def on_message(self):
            self.messages += 1

        def on_heartbeat(self):
            self.beats += 1

        def on_send(self, frame):
            self.sent += 1

        def report(self):
            return self.messages, self.beats
"""
APP = """\
    from pkg.listener import Stats
    from pkg.transport import Transport


    class App:
        def __init__(self):
            self.transport = Transport()
            self.stats = Stats()
            self.transport.set_listener("stats", self.stats)
"""
RECV = "thread:pkg.transport.Transport._receiver_loop"


def _transport(tmp_path, loopvar="listener", it="self.listeners.values()"):
    return _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/listener.py": LISTENER, "pkg/app.py": APP,
                             "pkg/transport.py": TRANSPORT.replace("{loopvar}", loopvar).replace("{iter}", it)})


def test_listener_methods_a_thread_dispatches_run_on_that_thread(tmp_path):
    """Shape b: ``on_message`` (computed name) and ``on_heartbeat`` (direct call) run on the receiver thread. They
    stay caller entries too (public methods), so each pair is the receiver thread against a user thread, with no
    sharing question."""
    facts = _transport(tmp_path)
    for m in ("on_message", "on_heartbeat"):
        assert set(facts.contexts_reaching(f"pkg.listener.Stats.{m}")) == {RECV, "caller"}, m
    for st in ("messages", "beats"):
        (c,) = [c for c in facts.candidates if c.state == f"pkg.listener.Stats.{st}"]
        assert set(c.contexts) == {"caller", RECV} and not c.depends_on_sharing, st


def test_a_computed_listener_name_is_spelled_per_site_through_a_guard(tmp_path):
    """``getattr(listener, "on_%s" % frame_type)``: the receiver loop's guarded site names ``on_connected`` and
    ``on_message``; ``start()``'s site names ``on_connecting``, on the caller's thread."""
    facts = _transport(tmp_path)
    assert RECV in facts.contexts_reaching("pkg.listener.Listener.on_connected")
    assert RECV not in facts.contexts_reaching("pkg.listener.Listener.on_connecting")
    assert "caller" in facts.contexts_reaching("pkg.listener.Listener.on_connecting")


def test_a_dispatch_site_a_user_thread_reaches_keeps_the_caller(tmp_path):
    """Control: ``send()`` is public, so ``on_send`` stays the caller's, and the receiver thread does not run it."""
    facts = _transport(tmp_path)
    assert set(facts.contexts_reaching("pkg.listener.Stats.on_send")) == {"caller"}


def test_iterating_a_mapping_yields_keys_not_listeners(tmp_path):
    """Control: ``for listener in self.listeners`` iterates the names: no dispatch to the listeners."""
    facts = _transport(tmp_path, it="self.listeners")
    assert RECV not in facts.contexts_reaching("pkg.listener.Stats.on_heartbeat")


LOGGER = """\
    class Logger:
        def __init__(self):
            self.lines = []

        def on_message(self):
            self.lines.append("message")

        def on_heartbeat(self):
            self.lines.append("beat")

        def dump(self):
            return list(self.lines)
"""


def test_listeners_of_unrelated_classes_are_found_through_the_stores(tmp_path):
    """The container holds objects of two unrelated classes, so the type rules give its elements no class and leave
    ``listener.on_heartbeat()`` unresolved; the stores (``set_listener`` forwarding to ``self.listeners[name]``) give
    both classes, for the direct call and for the computed name."""
    app = APP.replace("from pkg.listener import Stats", "from pkg.listener import Stats\n    from pkg.logger import Logger")
    app += "            self.transport.set_listener(\"log\", Logger())\n"
    facts = _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/listener.py": LISTENER, "pkg/logger.py": LOGGER,
                              "pkg/app.py": app,
                              "pkg/transport.py": TRANSPORT.replace("{loopvar}", "listener").replace(
                                  "{iter}", "self.listeners.values()")})
    for m in ("pkg.logger.Logger.on_heartbeat", "pkg.logger.Logger.on_message", "pkg.listener.Stats.on_heartbeat",
              "pkg.listener.Stats.on_message"):
        assert RECV in facts.contexts_reaching(m), m
    (c,) = [c for c in facts.candidates if c.state == "pkg.logger.Logger.lines"]
    assert RECV in c.contexts and not c.depends_on_sharing



def test_a_listener_stored_only_through_a_by_name_forwarder_is_not_followed(tmp_path):
    """Control: ``attach(t)`` registers a ``Logger`` on a receiver of no known class, so only the by-name fallback
    links it to ``Transport.set_listener``. Names never decide: the receiver thread does not reach ``Logger``."""
    app = """\
        from pkg.logger import Logger


        def attach(t):
            t.set_listener("log", Logger())
    """
    facts = _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/listener.py": LISTENER, "pkg/logger.py": LOGGER,
                              "pkg/app.py": app,
                              "pkg/transport.py": TRANSPORT.replace("{loopvar}", "listener").replace(
                                  "{iter}", "self.listeners.values()")})
    assert RECV not in facts.contexts_reaching("pkg.logger.Logger.on_heartbeat")
