"""The thread scheduler's tracer remembered the statement a
thread parked at by ``id(frame)`` and never forgot it when the call ended. CPython reuses a finished frame's id for
the next frame, so a later call of the same function whose frame got that id did not stop at the line it had stopped
at before, and nothing said so: the replay went on along another path and its check judged that path.

The record now belongs to a call (made new when a call starts, dropped when it ends; a generator keeps it across a
yield), and a replay whose thread runs through the step the counterexample leaves it about to take, without the
scheduler stopping it there, reports that it left the counterexample's path instead of going on.

Whether CPython actually reuses a frame's id depends on what else was allocated in between, so these tests make the
reuse certain by giving the colliding frames one record key (``_reuse``) instead of waiting for the allocator.
"""

import os

import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.repro import reproduce

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

import dxshim.scheduler as S  # noqa: E402
from dxshim.scheduler import DeterministicScheduler, ScheduleError  # noqa: E402


def put(box, v):
    box.append((v, id(sys._getframe())))          # @step put


def keep_second(box, keep, v):
    box.append((v, id(sys._getframe()), keep.append(sys._getframe()) if v == 2 else None))   # @step put


def _reuse(monkeypatch, group):
    """File every frame ``group`` maps to the same value under one record key, as when CPython gives a new call a
    finished call's frame id; a frame it maps to None keeps its own id."""
    monkeypatch.setattr(S, "_call_key", lambda frame: id(frame) if (g := group(frame)) is None else ("reused", g))


def _puts(frame):
    return 0 if frame.f_code is put.__code__ else None


def _fix_off(monkeypatch):
    """The mutant: the tracer's record is never renewed or dropped per call (keyed by the frame's id alone)."""
    monkeypatch.setattr(S, "_fresh_call", lambda frame: False)
    monkeypatch.setattr(S, "_call_ends", lambda frame: False)


def test_a_second_call_whose_frame_reuses_the_first_calls_id_stops_at_the_scheduled_line(monkeypatch):
    _reuse(monkeypatch, _puts)
    box, seen = [], []

    def w():
        put(box, 1)
        put(box, 2)

    def r():
        seen.append(len(box))                     # @step read

    sched = DeterministicScheduler({"w": w, "r": r}, timeout=2.0)
    sched.run([("w", "put"), ("r", "read"), ("w", "put")])
    assert sched.log == [("w", "put"), ("r", "read"), ("w", "put")]
    assert seen == [1]                            # r ran while w was stopped at its second put, before it


def test_a_stop_a_reused_frame_id_skipped_is_not_taken_at_a_later_call_silently(monkeypatch):
    # call 2 reuses call 1's frame id; call 3 gets a new one. The old tracer skipped call 2's stop and stopped at
    # call 3 instead, and the schedule seemed followed: r then saw 2 puts, not 1
    _reuse(monkeypatch, lambda f: 0 if f.f_code is keep_second.__code__ and f.f_locals.get("v") in (1, 2) else None)
    box, keep, seen = [], [], []

    def w():
        for v in (1, 2, 3):
            keep_second(box, keep, v)

    def r():
        seen.append(len(box))                     # @step read

    sched = DeterministicScheduler({"w": w, "r": r}, timeout=2.0)
    sched.run([("w", "put"), ("w", "put"), ("r", "read")])
    assert seen == [2]                            # w stopped at its 2nd call's put after two releases, not its 3rd


def test_a_generator_keeps_its_stop_across_a_yield_and_parks_once_per_arrival():
    out = []

    def gen():
        for i in range(2):
            got = (yield i)                       # @step take
            out.append(got)

    def w():
        g = gen()
        next(g)
        g.send("a")
        try:
            g.send("b")
        except StopIteration:
            pass

    sched = DeterministicScheduler({"w": w}, timeout=2.0)
    sched.run([("w", "take"), ("w", "take")])
    assert out == ["a", "b"] and sched.log == [("w", "take"), ("w", "take")]


def combine(a, b):
    return (a, b)


def test_a_statement_over_several_lines_holding_a_yield_parks_once_across_the_yield():
    # the statement runs its first line again after the yield returns (when ``combine`` is called): that is the same
    # arrival, in the same call, so the generator's record must outlive the yield
    out = []

    def gen():
        for i in range(2):
            got = combine(                        # @step take
                (yield i),
                i)
            out.append(got)

    def w():
        g = gen()
        next(g)
        g.send("a")
        try:
            g.send("b")
        except StopIteration:
            pass

    seen = []

    def r():
        seen.append(len(out))                     # @step read

    sched = DeterministicScheduler({"w": w, "r": r}, timeout=2.0)
    sched.run([("w", "take"), ("r", "read"), ("w", "take")])
    assert seen == [1]                            # w's first statement had finished: it parked at its second arrival
    assert out == [("a", 0), ("b", 1)]


def test_a_statement_that_runs_its_first_line_again_is_no_evidence_of_leaving_the_path():
    # released from a statement over several lines, the thread runs that statement's first line again, then ends:
    # the same arrival, not a new one at the expected step
    box = []

    def w():
        box.append(                               # @step put
            combine(1, 2))

    sched = DeterministicScheduler({"w": w}, timeout=2.0)
    sched.run([("w", "put")], expect={"w": "put"})
    assert box == [(1, 2)]


def test_a_replay_that_runs_through_the_step_the_counterexample_leaves_it_at_says_so(monkeypatch):
    # the deviation channel holds without the fix too: with the tracer's record keyed by frame id alone, w runs
    # through its second put unstopped and finishes; the scheduler reports that instead of returning
    _fix_off(monkeypatch)
    _reuse(monkeypatch, _puts)
    box, seen = [], []

    def w():
        put(box, 1)
        put(box, 2)

    def r():
        seen.append(len(box))                     # @step read

    sched = DeterministicScheduler({"w": w, "r": r}, timeout=2.0)
    with pytest.raises(ScheduleError, match=r"left the counterexample's path.*w about to take step 'put'.*finished"):
        sched.run([("w", "put"), ("r", "read")], expect={"w": "put"})


def test_a_thread_that_finishes_without_reaching_the_expected_steps_line_is_not_a_deviation():
    # a model that loops longer than the harness's worker: the worker ends in unlabelled code, which is no evidence
    box = []

    def w():
        put(box, 1)

    sched = DeterministicScheduler({"w": w}, timeout=2.0)
    sched.run([("w", "put")], expect={"w": "put"})
    assert [v for v, _ in box] == [1]


# ---------------------------------------------------------------- end to end, through reproduce()

MOD = '''
class Batch:
    def __init__(self):
        self.vals = []

    def put(self, v):
        self.vals.append(v)
'''

HARNESS = '''
from dxshim.scheduler import locate
import {pkg}.mod as M


def setup(copies):
    return {{"b": M.Batch(), "seen": []}}


def workers(ctx, threads):
    def w():
        for v in (1, 2):
            ctx["b"].put(v)

    def h():
        ctx["seen"].append(len(ctx["b"].vals))      # @step read
    fns = {{"w": w, "h": h}}
    return {{t: fns[t] for t in threads}}


def points():
    return {{locate(M, "self.vals.append(v)", within="Batch.put"): "put"}}


def check(ctx, results):
    return "h saw a partial batch of 1" if ctx["seen"] == [1] else None
'''


def _project(tmp_path):
    pkg = "r64batch"
    root = tmp_path / "proj"
    (root / pkg).mkdir(parents=True)
    (root / pkg / "__init__.py").write_text("")
    (root / pkg / "mod.py").write_text(MOD)
    (root / ".deixon").mkdir()
    h = root / ".deixon" / "harness_batch.py"
    h.write_text(HARNESS.format(pkg=pkg))
    return root, h


def _run() -> TLCRun:
    # PlusCal's convention: a thread's pc names its next step. w puts twice (pc stays "put"); the violation is h's read
    # between: the counterexample leaves w about to take its second put
    def st(i, action, w, h, args=()):
        return TraceState(i, action, {"pc": f'[w |-> "{w}", h |-> "{h}"]'}, args)
    trace = (st(1, "Init", "put", "read"), st(2, "Put", "put", "read", ("w",)), st(3, "Read", "put", "done", ("h",)))
    return TLCRun("invariant", "Whole", 12, 5, 5, 2, trace, None, {}, False, "", None)


def test_the_replay_stops_at_the_second_put_and_reproduces_the_modelled_failure(tmp_path):
    root, h = _project(tmp_path)
    rep = reproduce(_run(), h, root=root, copies=1, subject="Batch", runs=2)
    assert rep.schedule == [("w", "put"), ("h", "read")]
    assert rep.error is None and rep.failures == ["h saw a partial batch of 1"] * 2
    assert rep.reproduced and rep.kind == "race"


def test_without_the_fix_the_replay_reports_leaving_the_path_instead_of_judging_another_one(tmp_path, monkeypatch):
    _fix_off(monkeypatch)
    _reuse(monkeypatch, lambda f: 0 if f.f_code.co_name == "put"
           and f.f_code.co_filename.endswith(os.path.join("r64batch", "mod.py")) else None)
    root, h = _project(tmp_path)
    rep = reproduce(_run(), h, root=root, copies=1, subject="Batch", runs=2, isolate=False)
    assert not rep.reproduced
    assert "the schedule could not be followed on the real code: the replay left the counterexample's path" \
        in (rep.error or "")
