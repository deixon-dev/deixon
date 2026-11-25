"""A GIL switch window ends where the later call's own loads end.

Join double-read confirmations once passed
their switch check on a switch point "inside the blocking call ``self.__thread.join``, before
its effect" — but the AttributeError is raised by the re-load *before* ``join`` is entered, so
only a switch *between* the two loads serves the race (straight-line LOAD_ATTRs, no
CALL/JUMP_BACKWARD/RESUME between): those races are free-threaded only. The window is now undecided when its only switch point lies
inside the later call after the call's own loads on its line — never confirmed on the GIL by
that switch, and never "no switch point" either (the in-call switch exists; it may serve a
failure the call's effect raises).
"""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

JOIN = """\
    import threading

    class Manager:
        def start(self):
            self.__thread = threading.Thread(target=self.run)
            self.__thread.start()

        def join(self):
            if self.__thread is not None:
                self.__thread.join()

        def run(self):
            self.work()
            self.__thread = None

        def work(self):
            pass
    """

WAIT = """\
    class Gate:
        def ready(self):
            import threading
            self.evt = threading.Event()

        def pause(self):
            if self.armed:
                ready = self.evt
                ready.wait()

        def arm(self):
            self.armed = True
    """


def _facts(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(tmp_path))


def _line(tmp_path: Path, needle: str) -> int:
    text = (tmp_path / "pkg" / "m.py").read_text()
    return next(i for i, l in enumerate(text.splitlines(), 1) if needle in l)


def test_the_join_double_read_window_is_undecided_not_confirmed(tmp_path):
    facts = _facts(tmp_path, JOIN)
    check = _line(tmp_path, "if self.__thread is not None:")
    reread = _line(tmp_path, "self.__thread.join()")
    ok, why = facts.switch_window("pkg.m.Manager.join", check, reread)
    assert ok is None, why
    assert "before the call is entered" in why


def test_a_bare_name_blocking_call_still_has_its_switch_inside(tmp_path):
    # ``ready.wait()`` (confirm.py's documented case): no attribute chain on the call's line loads
    # anything the failure could read, so the race is on the call's effect and the in-call switch serves.
    facts = _facts(tmp_path, WAIT)
    check = _line(tmp_path, "if self.armed:")
    use = _line(tmp_path, "ready.wait()")
    ok, why = facts.switch_window("pkg.m.Gate.pause", check, use)
    assert ok is True, why
    assert "inside the blocking call" in why


def test_a_switch_on_another_line_still_serves_despite_the_call(tmp_path):
    # a switch before the later line runs before the call's loads, so it serves either reading.
    src = JOIN.replace("            if self.__thread is not None:\n",
                       "            if self.__thread is not None:\n                self.work()\n")
    facts = _facts(tmp_path, src)
    check = _line(tmp_path, "if self.__thread is not None:")
    reread = _line(tmp_path, "self.__thread.join()")
    ok, why = facts.switch_window("pkg.m.Manager.join", check, reread)
    assert ok is True, why
    assert "switch point between them" in why


def test_from_the_entry_the_join_re_read_is_reached_past_resume(tmp_path):
    # entry .. re-read: the in-call switch no longer decides it; the function's RESUME does.
    facts = _facts(tmp_path, JOIN)
    reread = _line(tmp_path, "self.__thread.join()")
    ok, why = facts.switch_window("pkg.m.Manager.join", None, reread)
    assert ok is True, why
    assert "RESUME" in why and "inside the access" not in why
