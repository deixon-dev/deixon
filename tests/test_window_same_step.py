"""A thread that takes the same step twice at one line has called the function twice; the code between the two
is the rest of the first call and the start of the second, not one statement (a separate rule covers two different steps split
from one statement). Found by the drift check (``SSHChannel._accept_data`` anchored at its window test, the buffer
append 14 lines below)."""

from __future__ import annotations

import textwrap
from pathlib import Path

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''
class Chan:
    def __init__(self):
        self.window = 4
        self.paused = True
        self.buf = []

    def accept(self, data):
        if len(data) > self.window:
            raise ValueError("window exceeded")
        if self.paused:
            self.buf.append(data)
'''

SPEC = '''---- MODULE Chan ----
EXTENDS Naturals, Sequences
VARIABLES
    \\* @code Chan.buf
    buf,
    pc
Threads == {{"p"}}
vars == <<buf, pc>>
TypeOK == Len(buf) <= 2 /\\ pc \\in [Threads -> 0..2]
Init == buf = <<>> /\\ pc = [t \\in Threads |-> 0]
\\* @code Chan.accept
\\* @at wpkg/chan.py: {anchor} within Chan.accept
{second}Accept(t) == /\\ pc[t] < 2 /\\ buf' = Append(buf, 1) /\\ pc' = [pc EXCEPT ![t] = pc[t] + 1]
Next == \\E t \\in Threads : Accept(t)
Spec == Init /\\ [][Next]_vars
\\* At most one buffered chunk while paused.
OneChunk == Len(buf) < 2
====
'''


def _confirm(tmp_path: Path, anchor: str):
    (tmp_path / "wpkg").mkdir()
    (tmp_path / "wpkg" / "__init__.py").write_text("")
    (tmp_path / "wpkg" / "chan.py").write_text(textwrap.dedent(CODE))
    d = tmp_path / "wpkg" / ".deixon"
    d.mkdir()
    spec = d / "Chan.tla"
    spec.write_text(SPEC.format(anchor=anchor, second=""))
    (d / "Chan.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT OneChunk\n")
    index = build_index(tmp_path)
    _, run, _ = check_module_spec(index, ("wpkg",), spec, d / "Chan.cfg", None, falsify=False)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(index, run, spec, d / "Chan.cfg", runtime="cpython-gil",
                                  facts=concurrency_facts(index))


def test_the_same_step_again_at_one_line_reads_the_rest_of_the_call(tmp_path):
    c = _confirm(tmp_path, "if len(data) > self.window:")
    assert [s[1] for s in c.schedule] == ["accept", "accept"]
    eff = [e for e in c.effects if e.kind == "effects" and e.detail.get("variable") == "buf"]
    assert eff and all(e.status == "pass" for e in eff), [(e.status, e.reason) for e in eff]
    assert not any("one statement" in e.reason for e in c.effects)


def test_the_window_is_named_as_a_second_call(tmp_path):
    c = _confirm(tmp_path, "if len(data) > self.window:")
    first = next(e for e in c.effects if e.kind == "effects" and e.detail.get("step") == 0)
    assert first.detail.get("how") == "a second call of the function (the same step again)", first.detail


def test_two_different_steps_on_one_line_stay_one_statement():
    """The two-steps-one-statement case is untouched: different steps anchored on one line split one statement."""
    from deixon_engine.confirm import _Loc, _segments

    class Code:
        def lines_of(self, f):
            return (1, 20)
    a, b = _Loc("load", "m.py", 9, "m.f", "@at"), _Loc("call", "m.py", 9, "m.f", "@at")
    import deixon_engine.confirm as c
    old = c._loop_at
    c._loop_at = lambda code, f, line: None
    try:
        assert _segments(Code(), a, b) == ([("m.f", 9, 10)], "one statement (both locations on one line)")
        same = _Loc("load", "m.py", 9, "m.f", "@at")
        assert _segments(Code(), a, same) == ([("m.f", 9, 21), ("m.f", 1, 9)],
                                              "a second call of the function (the same step again)")
    finally:
        c._loop_at = old
