"""Python 2 switch rules on request (shim half), and a worker's prologue before
its first point is not inside any pause. Builds ``Recorder``s directly."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shims" / "python"))

from dxshim.gil import Instr, Pause, Recorder, ThreadLog, analyse, switch_points  # noqa: E402

CODE = (lambda: None).__code__


def _instr(seq, opname, acc):
    return Instr(seq, CODE, 0, opname, None, 0, 1, acc)


def _rec(order):
    """D parks at its first point (park 1, release 10) having read ``x``; M writes ``x`` three times. In
    ``order="prologue"`` M's writes precede M's first park (the shape under test); in ``order="posted"`` M parks
    first (control: the writes count)."""
    rec = Recorder()
    d, m = ThreadLog("D"), ThreadLog("M")
    d.opcodes = m.opcodes = 1
    d.instrs = [_instr(0, "LOAD_ATTR", (("r", "attr", "x", None),))]
    d.pauses = [Pause(1, 1, "d1", "d.py", 1)]
    d.pauses[0].release = 10
    m.instrs = [_instr(2, "STORE_ATTR", (("w", "attr", "x", None),)),
                _instr(3, "STORE_ATTR", (("w", "attr", "x", None),)),
                _instr(4, "STORE_ATTR", (("w", "attr", "x", None),))]
    m.pauses = [Pause(3 if order == "prologue" else 0, 6 if order == "prologue" else 0, "m1", "m.py", 1)]
    rec.logs = {"D": d, "M": m}
    return rec


def test_a_prologue_before_the_first_point_is_not_inside_any_pause():
    """M's writes precede M's first park, so they can always be ordered before D parked: D's pause is not a
    forced interleaving (no entry), and the finding is reachable, not null."""
    out = analyse(_rec("prologue"))
    assert [e for e in out["pauses"] if e["thread"] == "D"] == []
    assert out["gil_reachable"] is True


def test_writes_after_the_first_park_still_count():
    """Control: the same writes after M's first park are inside D's pause, so D's pause is judged."""
    out = analyse(_rec("posted"))
    assert [e for e in out["pauses"] if e["thread"] == "D"] != []


def test_py2_makes_every_instruction_boundary_a_switch_point():
    log = ThreadLog("D")
    log.instrs = [_instr(0, "LOAD_ATTR", ()), _instr(1, "LOAD_ATTR", ())]
    pts = switch_points(log, switch_model="py2")
    assert [i for i, _ in pts] == [0, 1, 2]
    assert all("Python 2" in desc for _, desc in pts[1:])
    plain = switch_points(log)
    assert [i for i, _ in plain] == [0]


def test_py2_judges_every_recorded_pause_reachable_and_names_the_model():
    out = analyse(_rec("posted"), switch_model="py2")
    assert out["switch_model"] == "py2"
    assert out["pauses"] and all(p["verdict"] == "reachable" for p in out["pauses"])
    assert out["gil_reachable"] is True


def test_an_unknown_switch_model_is_refused():
    log = ThreadLog("D")
    with pytest.raises(ValueError, match="switch_model must be one of"):
        switch_points(log, switch_model="pypy")


@pytest.mark.skipif(sys.implementation.name != "cpython", reason="recording interpreter is CPython-only")
def test_default_judgement_is_unchanged_by_the_model_flag():
    out = analyse(_rec("posted"))
    assert out["switch_model"] == "cpython3"
