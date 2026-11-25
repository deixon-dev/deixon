"""The switch catalog learns cffi, and the before-entry downgrade fires only on a receiver re-dereference.

- A call through a cffi handle releases the GIL, so it is a switch point inside (a window's
  ``raw_send`` reaches a C ``*_send`` through cffi).
- The before-entry downgrade (a switch inside the later call cannot serve a failure raised before entry) applies
  only when the call re-dereferences the window's own item through its receiver (``self.__thread.join()``
  re-reads the checked ``__thread``). A load of anything else, or of the item as an argument
  (``free(self.serialqueue)``), leaves the failure to the call's effect, which the in-call switch serves.
"""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CFFI = """\
    class Serial:
        def raw_send(self, cmd):
            q = self.cmd_queue
            self.ffi_lib.serialqueue_send(cmd)

    class Clock:
        def __init__(self):
            self.serial = Serial()

        def tick(self):
            self.serial.raw_send(self.cmd)
            self.pending += 1
    """

ARG = """\
    class PD:
        def send(self):
            if self.buf is not None:
                self.q.put(self.buf)

        def zap(self):
            self.buf = None
    """

def _facts(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(tmp_path))


def _line(tmp_path: Path, needle: str) -> int:
    text = (tmp_path / "pkg" / "m.py").read_text()
    return next(i for i, l in enumerate(text.splitlines(), 1) if needle in l)


def test_a_cffi_call_inside_serves_the_window_through_blocks_inside(tmp_path):
    facts = _facts(tmp_path, CFFI)
    send = _line(tmp_path, "self.serial.raw_send(self.cmd)")
    count = _line(tmp_path, "self.pending += 1")
    ok, why = facts.switch_window("pkg.m.Clock.tick", send, count)
    assert ok is True, why
    assert "blocks inside: cffi" in why


def test_a_cffi_call_has_a_pre_switch_inside_before_its_effect(tmp_path):
    facts = _facts(tmp_path, CFFI)
    first = _line(tmp_path, "q = self.cmd_queue")
    send = _line(tmp_path, "self.ffi_lib.serialqueue_send(cmd)")
    ok, why = facts.switch_window("pkg.m.Serial.raw_send", first, send)
    assert ok is True, why
    assert "inside the cffi call" in why


FREED = """\
    class Reader:
        def disconnect(self):
            self.ffi_lib.serialqueue_free()
            t = self.background_thread
    """


def test_a_cffi_call_at_the_window_start_counts_its_return_switch(tmp_path):
    # serialqueue_free at the window's start. The cffi ``pre`` records the
    # before-effect park, but the C return still switches after the effect, inside the window — the first
    # ``pre`` wrongly disqualified it (the window went True -> False, the leg confirmed -> uncertain).
    facts = _facts(tmp_path, FREED)
    free = _line(tmp_path, "self.ffi_lib.serialqueue_free()")
    use = _line(tmp_path, "t = self.background_thread")
    ok, why = facts.switch_window("pkg.m.Reader.disconnect", free, use)
    assert ok is True, why
    assert "serialqueue_free" in why


def test_does_not_fire_when_the_item_is_an_argument(tmp_path):
    # PD's case: the failure (a second send/free) is on the call's effect, not on loading the argument.
    facts = _facts(tmp_path, ARG)
    check = _line(tmp_path, "if self.buf is not None:")
    use = _line(tmp_path, "self.q.put(self.buf)")
    ok, why = facts.switch_window("pkg.m.PD.send", check, use)
    assert ok is True, why
    assert "switch point inside the second access" in why


PY2 = """\
    print 'starting'

    class C:
        def bump(self):
            self.x += 1

        def zap(self):
            self.x = 0
    """


def test_a_python2_tree_judges_windows_by_every_boundary_switches(tmp_path):
    # the += window has no 3.14 switch point but is open on Python 2 tick-GIL.
    facts = _facts(tmp_path, PY2)
    assert facts.runtime == "cpython2-gil"
    assert "between any two bytecodes" in facts.switch_analysis
    line = _line(tmp_path, "self.x += 1")
    ok, why = facts.switch_window("pkg.m.C.bump", line, line)
    assert ok is True, why
    assert "between any two bytecodes" in why


def test_an_explicit_runtime_overrides_detection_both_ways(tmp_path):
    facts = _facts(tmp_path, PY2)
    line = _line(tmp_path, "self.x += 1")
    py3 = concurrency_facts(build_index(tmp_path), runtime="cpython-gil")
    assert py3.runtime == "cpython-gil"
    assert py3.switch_window("pkg.m.C.bump", line, line)[0] is False
    py2 = concurrency_facts(build_index(tmp_path), runtime="cpython2-gil")
    assert py2.runtime == "cpython2-gil"
    assert py2.switch_window("pkg.m.C.bump", line, line)[0] is True
