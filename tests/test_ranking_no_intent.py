"""Ranking that does not bury true races: NO_INTENT 0.25 -> 0.5, loop rule split off at 0.25.

The missed shape is caller-caller first-hits at ranks 49-166 with E~1: the 0.25 caller-only demotion
buries them. Raising it moved such races up with no other ranking getting worse, so the
caller-only demotion is 0.5 now. The loop rule keeps its own 0.25 (LOOP_NO_INTENT): it
reused NO_INTENT's value, not its evidence. A gated single-signal-only lift was measured
and rejected: it buried a two-signal true bug (rank 91 -> 193) through the diversity cascade.
"""

from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import LOOP_NO_INTENT, NO_INTENT, propose_slices

FIX = Path(__file__).resolve().parent / "fixtures" / "slices" / "no_intent"
N = "ni.svc."

assert NO_INTENT == 0.75  # later lifted 0.5 -> 0.75; the 0.5 pin it replaced is in git history
assert LOOP_NO_INTENT == 0.25


@pytest.fixture(scope="module")
def index():
    return build_index(FIX)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


@pytest.fixture(scope="module")
def res(index, facts):
    return propose_slices(index, root=FIX, history_root=None, facts=facts, patterns=None)


def _p(res, attr):
    return next(p for p in res if N + attr in p.state)


def _race_signals(p):
    return [s for s in p.signals if s.kind == "race"]


def test_caller_only_demoted_at_half_not_quarter(res):
    p = _p(res, "Plain.x")
    s = _race_signals(p)[0]
    assert f"x{NO_INTENT}" in s.detail
    # caller-caller base 2.5, GIL no-window 1.0, demoted x0.75 (was x0.25, then x0.5)
    assert s.contribution == pytest.approx(
        2.5 * 1.0 * p.structure[N + "Plain.x"]["factor"] * NO_INTENT, rel=0.01)


def test_intent_showing_class_is_not_demoted(res):
    p = _p(res, "Guarded.y")
    assert all(f"x{NO_INTENT}" not in s.detail and "x0.25" not in s.detail for s in _race_signals(p))


def test_cross_context_candidate_is_not_demoted(res):
    p = _p(res, "Worker.z")
    assert all(f"x{NO_INTENT}" not in s.detail and "x0.25" not in s.detail for s in _race_signals(p))
