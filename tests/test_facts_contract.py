"""The dxfacts contract (``facts/contract.py``) round-trips the inputs ``propose_slices`` takes, and refuses what
it does not know."""
import dataclasses
import json
from pathlib import Path

import pytest

from deixon_engine.facts.contract import (_CLASSES, ContractError, Inputs, dump, dumps, from_python, load,
                                             loads)
from deixon_engine.index.concurrency import LoopCandidate
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures"
TREES = [FIX / "concurrency" / "registration", FIX / "concurrency" / "start_join", FIX / "concurrency" / "basic"]   # basic: locks, asyncio


@pytest.fixture(scope="module", params=TREES, ids=lambda p: p.name)
def inputs(request):
    return from_python(build_index(str(request.param)))


def test_round_trip_gives_equal_objects(inputs):
    back = loads(dumps(inputs))
    assert back.index == inputs.index
    assert back.facts == inputs.facts
    assert back.facts.functions == inputs.facts.functions
    assert back.patterns == inputs.patterns and back.census_risk == inputs.census_risk
    assert back.facts._derived == inputs.facts._derived
    assert dumps(back) == dumps(inputs)                      # deterministic, and stable over a second trip


def test_round_trip_gives_the_same_proposals(inputs):
    def run(i):
        d = propose_slices(i.index, facts=i.facts, patterns=lambda ix: i.patterns, census_risk=i.census_risk,
                           root=inputs.index.root, history_root=None).to_dict()
        d.get("sources", {}).pop("seconds", None)
        d.pop("seconds", None)
        return json.dumps(d, sort_keys=True, default=str)
    assert run(loads(dumps(inputs))) == run(inputs)


def test_candidate_subclasses_survive():
    from deixon_engine.index.concurrency import Access, ConcurrencyFacts
    a = Access("m.C.x", "write", "m.C.f", "m.py", 3, [], "attribute", context="caller")
    lc = LoopCandidate("m.C.x", "cross-context", ["caller"], [[a, a]], [a], [], [], "unknown", "", False,
                       project_loop="loop:m.L")
    facts = ConcurrencyFacts("/r", None, "py", "none", [], [lc], [], {}, 0, 0.0, [], loop_candidates=[lc])
    ix = build_index(str(TREES[0]))
    back = load(json.loads(json.dumps(dump(Inputs("python", ix, facts)))))
    assert type(back.facts.candidates[0]) is LoopCandidate and back.facts.loop_candidates == [lc]


def test_every_field_of_every_contract_type_is_written(inputs):
    seen: dict[str, set] = {}

    def walk(v):
        if isinstance(v, dict):
            if "__t" in v:
                seen.setdefault(v["__t"], set()).update(k for k in v if k != "__t")
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(dump(inputs))
    for name, keys in seen.items():
        want = {f.name for f in dataclasses.fields(_CLASSES[name]) if f.compare or not f.name.startswith("_")}
        assert keys == want, name


@pytest.mark.parametrize("change, msg", [
    (lambda d: d.update(dxfacts=2), "version"),
    (lambda d: d.update(language="cobol"), "language"),
    (lambda d: d["facts"].update({"__t": "Popen"}), "unknown type"),
    (lambda d: d["facts"].update(surprise=1), "unknown fields"),
    (lambda d: d["extras"].update(_engine={}), "unknown extra"),
])
def test_refuses_what_it_does_not_know(inputs, change, msg):
    d = json.loads(dumps(inputs))
    change(d)
    with pytest.raises(ContractError, match=msg):
        load(d)
