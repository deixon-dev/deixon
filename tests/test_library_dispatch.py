"""A project registry loop whose drain hands each registered object to a library function (``_read(obj)``,
``_read = asyncore.read``).

The engine models asyncore / asynchat as a small library dispatch table (``concurrency.py``: ``_LIB_OBJ_CALLS``,
``_LIB_SELF_CALLS``). ``asyncore.read(obj)`` calls ``obj.handle_read_event()`` (and ``handle_error()``), which in
``asyncore.dispatcher`` calls ``handle_accept`` / ``handle_connect_event`` / ``handle_read``; ``asynchat.async_chat``'s
``handle_read`` calls ``collect_incoming_data`` and ``found_terminator``. Each name is looked up on the registered
class first: a project definition wins, and only a name inherited from the library runs the library's method. So
the project methods the library calls become callbacks of the registry's loop, and a project method that runs a
library method on ``self`` (``asynchat.async_chat.handle_read(self)``) reaches the overrides it calls.

Controls: a library function outside the table hands nothing; a class defining ``handle_read_event`` itself is not
expanded through the library.

Each coverage test fails without the library dispatch table and passes now; the controls pass on both. Fixtures are
written to ``tmp_path`` and read statically, never run."""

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


POLLER = """\
    import asyncore
    import select

    _read = {read}
    _write = asyncore.write


    class Poller:
        def __init__(self):
            self.socket_map = {}
            self._r = []
            self._w = []

        def register(self, fd, instance, events):
            self.socket_map[fd] = instance
            self._r.append(fd)

        def unregister(self, fd):
            self.socket_map.pop(fd, None)

        def loop(self, timeout=None):
            while self.socket_map:
                self.poll(timeout)

        def poll(self, timeout):
            r, w, _ = select.select(self._r, self._w, [], timeout)
            smap_get = self.socket_map.get
            for fd in r:
                obj = smap_get(fd)
                if obj is None or not obj.readable():
                    continue
                _read(obj)
            for fd in w:
                obj = smap_get(fd)
                if obj is None or not obj.writable():
                    continue
                _write(obj)
"""

CHANNEL = """\
    import asynchat


    class Channel(asynchat.async_chat):
        def __init__(self, sock=None, poller=None):
            asynchat.async_chat.__init__(self, sock)
            self.poller = poller
            self._fileno = sock.fileno()

        def add_channel(self, map=None, events=None):
            self.poller.register(self._fileno, self, events)

        def del_channel(self, map=None):
            self.poller.unregister(self._fileno)

        def handle_read(self):
            asynchat.async_chat.handle_read(self)
"""

SESSION = """\
    from pkg.loop.channel import Channel


    class Session(Channel):
        def __init__(self, sock, poller):
            Channel.__init__(self, sock, poller)
            self.lines = []
            self.closed = False

        def readable(self):
            return not self.closed

        def writable(self):
            return bool(self.lines)

        def found_terminator(self):
            self.lines.append("x")

        def handle_write(self):
            if self.lines:
                self.lines.pop(0)

        def handle_close(self):
            self.closed = True
            self.lines = []
"""
REG = "loop:pkg.loop.channel.Channel"


def _files(read="asyncore.read", session=SESSION, channel=CHANNEL):
    return {"pkg/loop/poller.py": POLLER.replace("{read}", read), "pkg/loop/channel.py": channel,
            "pkg/app/session.py": session}


def test_asyncore_read_and_write_make_the_handlers_event_methods_callbacks(tmp_path):
    """``_read(obj)`` -> ``handle_read_event`` (library) -> ``handle_read`` (the project's ``Channel.handle_read``);
    ``_write(obj)`` -> ``handle_write`` (``Session``'s); ``handle_error`` (library) -> ``handle_close`` (``Session``'s)."""
    facts = _facts(tmp_path, _files())
    loop = {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}[REG]
    cbs = set(loop["callbacks"])
    assert {"pkg.loop.channel.Channel.handle_read", "pkg.app.session.Session.handle_write",
            "pkg.app.session.Session.handle_close"} <= cbs
    lib = loop["registry"]["library_dispatch"]
    assert set(lib) == {"asyncore.read", "asyncore.write"}
    assert "pkg.loop.channel.Channel.handle_read" in lib["asyncore.read"]
    assert "pkg.app.session.Session.handle_write" in lib["asyncore.write"]
    # the drain's own calls are unchanged
    assert loop["registry"]["methods_called"] == ["readable", "writable"]


def test_a_library_method_run_on_self_reaches_the_overrides_it_calls(tmp_path):
    """``Channel.handle_read`` runs ``asynchat.async_chat.handle_read(self)``, which calls ``found_terminator``: the
    session's ``lines`` pair puts ``found_terminator`` (in ``handle_read``'s run) against ``handle_write``."""
    facts = _facts(tmp_path, _files())
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.app.session.Session.lines"]
    assert c.project_loop == REG and c.one_loop
    assert "pkg.app.session.Session.found_terminator" in c.writers
    assert {"pkg.loop.channel.Channel.handle_read", "pkg.app.session.Session.handle_write"} <= set(c.callbacks)


def test_a_library_function_outside_the_table_dispatches_nothing(tmp_path):
    """Control: ``_read = asyncore.compact_traceback`` is not a dispatching function: only the drain's own calls
    (``readable``, ``writable``) are callbacks."""
    facts = _facts(tmp_path, _files(read="asyncore.compact_traceback"))
    loop = {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}[REG]
    assert "pkg.loop.channel.Channel.handle_read" not in loop["callbacks"]
    assert "library_dispatch" not in loop["registry"] or set(loop["registry"]["library_dispatch"]) == {
        "asyncore.write"}


def test_a_project_event_method_is_not_expanded_through_the_library(tmp_path):
    """Control: a class defining ``handle_read_event`` itself (here one that never calls ``handle_read``) is what
    ``asyncore.read`` runs; the library's ``handle_read_event`` -> ``handle_read`` does not apply to it, so its
    ``handle_read`` is no callback."""
    session = SESSION + """\

        def handle_read_event(self):
            self.closed = False

        def handle_read(self):
            self.lines.append("y")
    """
    channel = CHANNEL.split("        def handle_read(self):")[0]
    facts = _facts(tmp_path, _files(session=session, channel=channel))
    loop = {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}[REG]
    assert "pkg.app.session.Session.handle_read_event" in loop["registry"]["library_dispatch"]["asyncore.read"]
    assert "pkg.app.session.Session.handle_read" not in loop["callbacks"]
