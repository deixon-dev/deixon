"""Arithmetic retry in Java, on the pattern track. A capped delay computed with
Math.min/max and written to a retry-deadline field fires; a bare write with no
cap, a cap with no deadline write, and a jittered computation stay silent.
The proposal carries the livelock meta-pattern, whose remedies name jitter.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import propose_slices

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

FIX = Path(__file__).resolve().parent / "fixtures" / "java" / "retryarith"


def _found(inputs):
    return [p for p in inputs.patterns if p.kind == "arithmetic-retry"]


def test_capped_delay_to_deadline_field_fires():
    (p,) = _found(java_inputs(FIX))
    assert p.function == "rq.RetryQueue.fail"
    assert p.state == "rq.RetryQueue.Job.availableAtMs"
    assert p.property == "lost update"
    assert "Math.min" in p.evidence and "no jitter in sight" in p.evidence


def test_bare_write_cap_only_and_jittered_stay_silent():
    fns = {p.function for p in _found(java_inputs(FIX))}
    assert "rq.RetryQueue.stamp" not in fns
    assert "rq.RetryQueue.clamp" not in fns
    assert "rq.RetryQueue.failJittered" not in fns


def test_the_retry_is_a_pattern_track_proposal_with_jitter_remedy():
    head = java_inputs(FIX)
    props = propose_slices(head.index, facts=head.facts, patterns=lambda ix: head.patterns,
                           census_risk=head.census_risk, history_root=None)
    hits = [p for p in props if p.track == "pattern" and "livelock" in p.meta_patterns
            and any(s.kind == "pattern" and "arithmetic-retry" in s.source for s in p.signals)]
    assert hits, [(p.id, p.track, p.meta_patterns) for p in props]
    remedies = [a["remedy"] for p in hits for a in p.actions if a["action"] == "fix"]
    assert any("jitter" in r for r in remedies), remedies
