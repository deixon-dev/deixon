"""Claim counters on the scored and structural tracks (0.8.0 D2, §4 item 5).

B reads the pre-clip claim count (behavior-identical under the saturating constants) while a
binding clip appends a "more" signal. Fixtures are synthetic packages built by
``silence_counters_fixtures``, read statically and never run.
"""

import re

import silence_counters_fixtures as fx
from deixon_engine.survey.slices import CLAIM_CAP, CLAIM_EACH, MAX_CLAIMS

_NUM = r"E=([\d.]+).*?B=([\d.]+); H=([\d.]+).*?P=([\d.]+).*?score=.*?=([\d.]+)$"


def _parse(breakdown):
    e, b, h, p, score = (float(x) for x in re.match(_NUM, breakdown).groups())
    return e, b, h, p, score


def test_scored_claims_clip_counts_all_and_signals_the_drop(tmp_path):
    assert MAX_CLAIMS == 12
    (p,) = fx.propose_of(fx.pool_tree(tmp_path / "t"))
    assert len(p.hints) == 12
    assert sum(s.kind == "claim" for s in p.signals) == 12
    [more] = [s for s in p.signals if s.kind == "more"]
    assert (more.source, more.detail, more.effect, more.contribution) == (
        "propose_slices", "3 more claims not shown (12 of 15 as hints); B counts all 15",
        "hint", 0.0)
    e, b, h, q, score = _parse(p.score_breakdown)
    assert b == min(CLAIM_CAP, CLAIM_EACH * 15) == min(CLAIM_CAP, CLAIM_EACH * 12) == 0.60
    assert score == round((e + min(CLAIM_CAP, CLAIM_EACH * 12)) * h * q, 3) == 2.228


def test_structural_claims_clip_counts_all_and_signals_the_drop(tmp_path):
    (p,) = fx.propose_of(fx.struct_tree(tmp_path / "t")).structural
    assert p.hints == []                                        # the structural track sets no hints
    assert sum(s.kind == "claim" for s in p.signals) == 12     # 12 shown + 3 dropped: none eaten
    [more] = [s for s in p.signals if s.kind == "more"]
    assert (more.source, more.detail, more.effect, more.contribution) == (
        "propose_slices structural", "3 more claims not shown (12 of 15 as hints); B counts all 15",
        "hint", 0.0)
    e, b, h, q, score = _parse(p.score_breakdown)
    assert b == min(CLAIM_CAP, CLAIM_EACH * 15) == min(CLAIM_CAP, CLAIM_EACH * 12) == 0.60
    assert score == round((e + min(CLAIM_CAP, CLAIM_EACH * 12)) * h * q, 3) == 2.85
