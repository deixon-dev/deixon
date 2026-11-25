"""Switch attribution for same-line pauses.

A lost-offset bug: the thread's two pauses sit on one line
(``self.base_position[pos] += delta``: the LOAD half and the STORE half, two
model actions one line), and the switch check credited "the loop back-edge at
line 587 between its two pauses at line 597". The agent's bytecode dispute is
right: within one execution of the line for one element there is no switch
point (``LOAD_ATTR, BINARY_SUBSCR, BINARY_OP, STORE_SUBSCR``), and the two
pauses are one pass, not two iterations. Two changes:

1. ``_wraps``: paused twice at one location wraps round the loop (or out of
   the function and in again) only when the next step is the same action
   again. "Changed something" no longer counts: a step's own effect is not
   code run between the pauses, and different actions on one line in a row
   are one pass of a finer-than-line model.
2. ``_Code.window``: a window from an instruction to itself is empty — no
   switch point — instead of "no path within one iteration" through the
   back-edge. True round trips never reach it (they go through ``_switch_wrap``).

The original case (``test_two_pauses_at_one_loop_header_have_the_back_edge_
between_them``: ``iter ... iter``, the same action twice) still wraps."""

import textwrap
from pathlib import Path
from types import SimpleNamespace

from deixon_engine.confirm import _wraps
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _loc(step, line):
    return SimpleNamespace(step=step, file="m.py", line=line, func="pkg.m.f", source="")


def _step(name, changed):
    return SimpleNamespace(k=0, thread="t", step=name, action=name, changed=changed,
                           mentions=[], state=0)


def test_same_action_twice_still_wraps():
    st = _step("iter", ["x"])
    assert _wraps(st, _step("iter", ["x"]), _loc("iter", 10), _loc("iter", 10)) is True


def test_different_actions_one_line_do_not_wrap():
    st = _step("OffsetLoad", ["base_tmp"])
    nxt = _step("OffsetStore", ["base_position"])
    assert _wraps(st, nxt, _loc("OffsetLoad", 597), _loc("OffsetStore", 597)) is False


def test_different_lines_do_not_wrap():
    st = _step("a", ["x"])
    assert _wraps(st, _step("b", ["x"]), _loc("a", 10), _loc("b", 11)) is False


def _facts(root):
    (Path(root) / "pkg").mkdir(parents=True, exist_ok=True)
    (Path(root) / "pkg" / "__init__.py").write_text("")
    (Path(root) / "pkg" / "m.py").write_text(textwrap.dedent("""\
        class P:
            def __init__(self):
                self.base_position = [0.0, 0.0]
            def bump(self, pos, delta):
                for _ in range(2):
                    self.base_position[pos] += delta
    """))
    return concurrency_facts(build_index(str(root)))


def test_window_from_an_instruction_to_itself_is_empty(tmp_path):
    facts = _facts(tmp_path)
    line = next(i for i, l in enumerate((Path(tmp_path) / "pkg" / "m.py").read_text().splitlines(), 1)
                if "+=" in l)
    ok, why = facts.switch_window("pkg.m.P.bump", line, line, "threads")
    assert ok is False, (ok, why)
    assert "no switch point" in why, why
