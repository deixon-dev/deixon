"""Demotion recalibration: NO_INTENT 0.5 -> 0.75.

Demotion-suppressed scores (GIL no-switch x caller-only compounding to
~0.15) buried genuine caller-caller races below any depth line. The value
was adopted only because raising it moved known races up the ranking with
none moving down, and the top 5 stayed identical on 4 development trees
(flooding check). GIL-unreachable 0.3->0.5 and a 0.25 compound floor were
measured and rejected (no gain).
"""

from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import NO_INTENT, propose_slices

FIX = Path(__file__).resolve().parent / "fixtures" / "slices" / "no_intent"
N = "ni.svc."

assert NO_INTENT == 0.75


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


def test_nointent_is_three_quarters():
    assert NO_INTENT == 0.75


def test_caller_only_contribution_uses_lifted_value(res):
    p = _p(res, "Plain.x")
    s = next(s for s in p.signals if s.kind == "race")
    assert "x0.75" in s.detail
    assert s.contribution == pytest.approx(
        2.5 * 1.0 * p.structure[N + "Plain.x"]["factor"] * 0.75, rel=0.01)


def test_lifted_candidate_outscores_half_demoted(res):
    p = _p(res, "Plain.x")
    s = next(s for s in p.signals if s.kind == "race")
    half = 2.5 * 1.0 * p.structure[N + "Plain.x"]["factor"] * 0.5
    assert s.contribution > half
