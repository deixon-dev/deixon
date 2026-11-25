"""Java inputs feed ``propose_slices`` unchanged, round-trip through the facts contract, and are deterministic."""
import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.contract import dumps, loads
from deixon_engine.index.java import JAR, extract, java_inputs
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures" / "java" / "v0"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def _run(i):
    d = propose_slices(i.index, facts=i.facts, patterns=lambda ix: i.patterns, census_risk=i.census_risk,
                       root=FIX, history_root=None).to_dict()
    d.get("sources", {}).pop("seconds", None)
    d.pop("seconds", None)
    return json.dumps(d, sort_keys=True, default=str)


@pytest.fixture(scope="module")
def inputs():
    return java_inputs(FIX)


def test_proposals_name_the_racy_fields(inputs):
    d = json.loads(_run(inputs))
    text = json.dumps(d["scored_proposals"])
    for state in ("fx.Locks.Plain.x", "fx.Pools.Task.x", "fx.Caller.Base.x"):
        assert state in text
    assert "fx.Locks.Synced.x" not in text


def test_round_trip_through_the_contract(inputs):
    back = loads(dumps(inputs))
    assert back.index == inputs.index and back.facts == inputs.facts
    assert _run(back) == _run(inputs)


def test_extractor_output_is_deterministic():
    assert json.dumps(extract(FIX), sort_keys=True) == json.dumps(extract(FIX), sort_keys=True)
