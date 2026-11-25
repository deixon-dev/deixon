"""dxshim.gil: a pause is "unreachable" under the GIL only with positive knowledge.

A call whose callee is (or may be) Python code has a switch point at the callee's entry (RESUME), before its
effect. The tracer records that RESUME when it traces the callee; when it did not (the callee's entry was not
recorded), the switch point is still counted, so an unseen entry never makes a pause "unreachable".
Synthetic instruction streams only: nothing is traced.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shims" / "python"))

from dxshim import gil  # noqa: E402

CODE = compile("x = 1\n", "synthetic.py", "exec")


def stream(*ops):
    """A thread log of (opname, depth, call info) instructions."""
    log = gil.ThreadLog("A")
    for k, (op, depth, call) in enumerate(ops):
        i = gil.Instr(k, CODE, 2 * k, op, 0, depth, 1)
        i.call = call
        log.instrs.append(i)
    return log


def points(log):
    return [i for i, _ in gil.switch_points(log)]


def test_a_python_callee_whose_entry_was_recorded_switches_only_at_its_resume():
    log = stream(("STORE_ATTR", 1, None), ("CALL", 1, {"kind": "py", "name": "f", "block": False}),
                 ("RESUME", 2, None), ("STORE_ATTR", 2, None))
    log.instrs[2].argval = 0
    assert points(log) == [0, 3]          # thread start; after the callee's RESUME


def test_a_python_callee_whose_entry_was_not_recorded_still_has_a_switch_point_at_its_entry():
    log = stream(("STORE_ATTR", 1, None), ("CALL", 1, {"kind": "py", "name": "f", "block": False}),
                 ("STORE_ATTR", 1, None))
    pts = gil.switch_points(log)
    assert 2 in [i for i, _ in pts]
    assert any("RESUME was not recorded" in d for _, d in pts)


def test_an_unidentified_callee_counts_its_entry_and_its_return():
    log = stream(("STORE_ATTR", 1, None), ("CALL", 1, None), ("STORE_ATTR", 1, None))
    descs = [d for _, d in gil.switch_points(log)]
    assert any("an unidentified callee" in d and "not recorded" in d for d in descs)
    assert any(d.startswith("after the call") for d in descs)


def test_a_c_callee_switches_after_it_returns_only():
    log = stream(("STORE_ATTR", 1, None), ("CALL", 1, {"kind": "c", "name": "deque.append", "block": False}),
                 ("STORE_ATTR", 1, None))
    pts = gil.switch_points(log)
    assert [i for i, _ in pts] == [0, 2]
    assert not any("not recorded" in d for _, d in pts)
