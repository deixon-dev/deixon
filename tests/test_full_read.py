"""``screen_slices: all`` reads every proposal; survivors carry
three ratings and are ordered by them; a hashed 10% of the falsified verdicts need a second read, and a second
``survivor`` keeps the proposal; the bar follows the judgement order and one ``below_budget_reason`` covers the
survivors below it; ``depth_fraction`` and ``depth_max`` set the budget; ``set_scan_policy`` stores the answer."""
import hashlib
import json
import math

import pytest
import yaml

from deixon_engine.survey.policy import PolicyError, load_policy, write_first_look
from deixon_engine.survey.slices import SECOND_READ_SHARE, SliceChoiceRefused, choose_slices

IDS = [f"sl-{i:02d}" for i in range(1, 13)]
SURV, FALS = IDS[:5], IDS[5:]
# ratings (plausibility, consequence, exposure): judgement order IDS[4], IDS[2], IDS[0], IDS[3], IDS[1]
RATE = {IDS[0]: (2, 2, 2), IDS[1]: (1, 1, 1), IDS[2]: (3, 3, 1), IDS[3]: (2, 2, 1), IDS[4]: (3, 3, 3)}
ORDER = [IDS[4], IDS[2], IDS[0], IDS[3], IDS[1]]
WHY = "below the depth budget in judgement order"


def _prop(pid, tr):
    return {"id": pid, "rank": tr, "track": "scored", "track_rank": tr, "score": 3.0, "why": "w",
            "properties": ["lost update"], "meta_patterns": [], "state": [f"m.A.x{tr}"], "functions": [f"m.A.f{tr}"],
            "writers": {}, "modules": ["m"], "needs_composition": False, "contexts": [], "sharing_questions": [],
            "gil": "reachable", "hints": [], "structure": {}, "signals": []}


def _write(root, **budget):
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    b = {"depth_slices": 3, "screen_slices": "all", "depth_threshold": 1.5, "from": "test", **budget}
    (d / "proposals.json").write_text(json.dumps({"proposals": [_prop(p, i) for i, p in enumerate(IDS, 1)],
                                                  "pattern_proposals": [], "budget": b}))
    return root


def _sample():
    return sorted(FALS, key=lambda k: hashlib.sha1(k.encode()).hexdigest())[:math.ceil(SECOND_READ_SHARE * len(FALS))]


def _screen(second=None, skip_rating=None, omit=None):
    out = []
    for p in IDS:
        if p == omit:
            continue
        if p in SURV:
            e = {"id": p, "verdict": "survivor", "reason": "could not rule it out"}
            if p != skip_rating:
                e.update(zip(("plausibility", "consequence", "exposure"), RATE[p]))
        else:
            e = {"id": p, "verdict": "falsified", "reason": "every write holds the lock"}
            if p in _sample():
                e["second"] = second or {"verdict": "falsified", "reason": "agreed: the lock orders them"}
        out.append(e)
    return out


def _record(root):
    return json.loads((root / ".deixon/slices/choices.jsonl").read_text().splitlines()[-1])


def test_the_policy_takes_all_a_fraction_and_a_cap(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon/policy.yaml").write_text(yaml.safe_dump(
        {"first_look": {"screen_slices": "all", "depth_fraction": 0.15, "depth_max": 30}}))
    pol = load_policy(tmp_path)
    assert (pol.screen_slices, pol.depth_fraction, pol.depth_max) == ("all", 0.15, 30)
    for bad in ({"screen_slices": "every"}, {"depth_fraction": 0}, {"depth_fraction": 1.5}, {"depth_max": 0}):
        (tmp_path / ".deixon/policy.yaml").write_text(yaml.safe_dump({"first_look": bad}))
        with pytest.raises(PolicyError):
            load_policy(tmp_path)


def test_write_first_look_keeps_the_other_sections_and_clears_with_none(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon/policy.yaml").write_text(yaml.safe_dump(
        {"first_look": {"depth_slices": 4}, "sweep": {"every_days": 7}}))
    write_first_look(tmp_path, screen_slices="all", depth_fraction=0.2, depth_max=12)
    data = yaml.safe_load((tmp_path / ".deixon/policy.yaml").read_text())
    assert data["sweep"] == {"every_days": 7}
    assert data["first_look"] == {"depth_slices": 4, "screen_slices": "all", "depth_fraction": 0.2, "depth_max": 12}
    write_first_look(tmp_path, depth_max=None)
    assert "depth_max" not in yaml.safe_load((tmp_path / ".deixon/policy.yaml").read_text())["first_look"]
    with pytest.raises(PolicyError):
        write_first_look(tmp_path, depth_fraction=2)
    with pytest.raises(PolicyError):
        write_first_look(tmp_path, nonsense=1)


def test_a_full_read_screens_every_proposal(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match=IDS[11]):
        choose_slices(root, [ORDER[0]], [], screened=_screen(omit=IDS[11]), below_budget_reason=WHY)


def test_every_survivor_is_rated(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match=f"unrated: {IDS[3]}"):
        choose_slices(root, [ORDER[0]], [], screened=_screen(skip_rating=IDS[3]), below_budget_reason=WHY)


def test_the_hashed_sample_needs_a_second_read(tmp_path):
    root = _write(tmp_path)
    screened = [{k: v for k, v in e.items() if k != "second"} for e in _screen()]
    with pytest.raises(SliceChoiceRefused, match=f"owed: {_sample()[0]}"):
        choose_slices(root, [ORDER[0]], [], screened=screened, below_budget_reason=WHY)
    choose_slices(root, [ORDER[0]], [], screened=_screen(), below_budget_reason=WHY)
    rec = _record(root)
    assert rec["second_reads"] == {"sampled": _sample(), "agreed": 1, "overturned": []}
    assert next(s for s in rec["screen"] if s["id"] == _sample()[0])["second"]["verdict"] == "falsified"


def test_a_second_survivor_overturns_the_falsification(tmp_path):
    root = _write(tmp_path)
    k = _sample()[0]
    with pytest.raises(SliceChoiceRefused, match="ratings"):
        choose_slices(root, [ORDER[0]], [], screened=_screen({"verdict": "survivor", "reason": "the lock is not held"}),
                      below_budget_reason=WHY)
    sec = {"verdict": "survivor", "reason": "the read path takes no lock", "plausibility": 3, "consequence": 3,
           "exposure": 3}
    choose_slices(root, [k], [{"id": ORDER[0], "reason": "same lock as the chosen one"}], screened=_screen(sec),
                  below_budget_reason=WHY)
    rec = _record(root)
    assert rec["second_reads"]["overturned"] == [k]
    assert [j["id"] for j in rec["judgement"]][:2] == [ORDER[0], k]          # 27 each: plausibility, then rank
    assert rec["chosen"][0]["id"] == k


def test_the_bar_follows_the_judgement_order(tmp_path):
    root = _write(tmp_path)
    choose_slices(root, [ORDER[0]], [], screened=_screen(), below_budget_reason=WHY)   # the worst-ranked survivor
    rec = _record(root)
    assert [j["id"] for j in rec["judgement"]] == ORDER and rec["judgement"][0]["plausibility"] == 3
    assert {s["id"] for s in rec["skipped"] if s.get("below_budget")} == set(ORDER[1:])
    assert rec["below_budget"] == {"reason": WHY, "count": 4}
    with pytest.raises(SliceChoiceRefused, match=f"judgement #1 {ORDER[0]}, judgement #2 {ORDER[1]}"):
        choose_slices(root, [ORDER[2]], [], screened=_screen(), below_budget_reason=WHY)
    choose_slices(root, [ORDER[2]], [{"id": ORDER[0], "reason": "a"}, {"id": ORDER[1], "reason": "b"}],
                  screened=_screen(), below_budget_reason=WHY)
    assert {s["id"] for s in _record(root)["skipped"] if s.get("below_budget")} == set(ORDER[3:])


def test_without_below_budget_reason_each_survivor_below_needs_a_skip(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="eligible for depth"):
        choose_slices(root, [ORDER[0]], [], screened=_screen())


def test_the_fraction_sets_the_budget_with_the_floor_and_the_cap(tmp_path):
    ok = [{"id": x, "reason": "r"} for x in ORDER[3:]]
    root = _write(tmp_path / "a", depth_slices=1, depth_fraction=0.5)           # max(1, ceil(2.5)) = 3
    choose_slices(root, ORDER[:3], [], screened=_screen(), below_budget_reason=WHY)
    assert _record(root)["budget"]["depth_slices"] == 3 and _record(root)["budget"]["survivors"] == 5
    with pytest.raises(SliceChoiceRefused, match="slots chosen"):
        choose_slices(root, ORDER[:4], [{"id": ORDER[4], "reason": "r"}], screened=_screen())
    root = _write(tmp_path / "b", depth_slices=3, depth_fraction=0.1)           # the floor: max(3, 1) = 3
    choose_slices(root, ORDER[:3], ok, screened=_screen())
    root = _write(tmp_path / "c", depth_slices=1, depth_fraction=1.0, depth_max=2)   # the cap: min(5, 2) = 2
    with pytest.raises(SliceChoiceRefused, match="slots chosen"):
        choose_slices(root, ORDER[:3], ok, screened=_screen())


def test_the_policy_takes_reserved_severity_slot(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon/policy.yaml").write_text(yaml.safe_dump(
        {"first_look": {"screen_slices": "all", "reserved_severity_slot": True}}))
    assert load_policy(tmp_path).reserved_severity_slot is True
    (tmp_path / ".deixon/policy.yaml").write_text(yaml.safe_dump(
        {"first_look": {"reserved_severity_slot": "yes"}}))
    with pytest.raises(PolicyError):
        load_policy(tmp_path)


# The reserved severity slot. Severity order is consequence desc, then product asc (the most severe
# survivor least likely chosen otherwise): sl-03 (3,3,1) outranks sl-05 (3,3,3), so the pick is sl-03.
def test_reserved_severity_slot_refuses_without_the_pick(tmp_path):
    root = _write(tmp_path, reserved_severity_slot=True)
    with pytest.raises(SliceChoiceRefused, match="sl-03.*reserved|reserved.*sl-03"):
        choose_slices(root, [ORDER[0]], [], screened=_screen(), below_budget_reason=WHY)


def test_reserved_severity_slot_accepts_the_pick(tmp_path):
    root = _write(tmp_path, reserved_severity_slot=True)
    choose_slices(root, [ORDER[0], IDS[2]], [], screened=_screen(), below_budget_reason=WHY)
    rec = _record(root)
    assert rec["reserved_slot"]["pick"] == IDS[2] and rec["reserved_slot"]["chosen"] is True


def test_reserved_severity_slot_override_is_recorded(tmp_path):
    root = _write(tmp_path, reserved_severity_slot=True)
    choose_slices(root, [ORDER[0]], [], screened=_screen(), below_budget_reason=WHY,
                  reserved_override_reason="sl-03's consequence is wrong: the crash needs a dead config")
    rec = _record(root)
    assert rec["reserved_slot"]["chosen"] is False
    assert "dead config" in rec["reserved_slot"]["override_reason"]


def test_reserved_severity_slot_off_by_default(tmp_path):
    root = _write(tmp_path)
    choose_slices(root, [ORDER[0]], [], screened=_screen(), below_budget_reason=WHY)
    assert "reserved_slot" not in _record(root)


def test_an_integer_screen_is_unchanged(tmp_path):
    root = _write(tmp_path, screen_slices=2)
    with pytest.raises(SliceChoiceRefused, match="needs a full read"):
        choose_slices(root, [IDS[0]], [], screened=_screen()[:2], below_budget_reason=WHY)
    rec_before = choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}],
                               screened=[{"id": i, "verdict": "survivor", "reason": "x"} for i in IDS[:2]],
                               below_screen_reason="not examined")["record"]
    assert "judgement" not in rec_before and "second_reads" not in rec_before
    assert "survivors" not in rec_before["budget"]


def test_a_full_read_refuses_below_screen_reason(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="nothing below the screen"):
        choose_slices(root, [ORDER[0]], [], screened=_screen(), below_screen_reason=WHY)


def test_propose_slices_with_a_full_read_names_it(tmp_path):
    from deixon_engine.index.python import build_index
    from deixon_engine.survey.slices import propose_slices
    (tmp_path / "m.py").write_text("import threading\n\n\nclass A:\n    def f(self):\n        self.x = self.x + 1\n\n"
                                   "    def reset(self):\n        self.x = 0\n\n    def go(self):\n"
                                   "        threading.Thread(target=self.f).start()\n")
    write_first_look(tmp_path, screen_slices="all", depth_fraction=0.2)
    props = propose_slices(build_index(tmp_path), root=tmp_path, history_root=None)
    note = next(n for n in props.notes if n.startswith("full read"))
    assert "screen every proposal" in note and "depth_fraction 0.2" in note
    d = props.to_dict()
    assert d["budget"]["screen_slices"] == "all" and d["budget"]["depth_fraction"] == 0.2


def test_the_value_and_rating_checks_refuse_bad_input():
    from deixon_engine.survey.policy import _first_look_value
    from deixon_engine.survey.slices import _ratings
    assert _first_look_value("p", "first_look", "screen_slices", "all") == "all"
    with pytest.raises(PolicyError):
        _first_look_value("p", "first_look", "screen_slices", -1)
    with pytest.raises(PolicyError):
        _first_look_value("p", "first_look", "depth_max", True)
    assert _ratings({"plausibility": 1, "consequence": 2, "exposure": 3}, "x") == (1, 2, 3)
    with pytest.raises(SliceChoiceRefused):
        _ratings({"plausibility": 4, "consequence": 2, "exposure": 3}, "x")
    with pytest.raises(SliceChoiceRefused):
        _ratings({"plausibility": 1, "consequence": 2}, "x")


def _scan_policy_fn():
    import asyncio
    from deixon_engine.mcp.server import build_server
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["set_scan_policy"].fn
    return lambda *a, **k: asyncio.run(fn(*a, **k))                     # async: it may ask the person


# Opt-in: the full-scan setup stores the person's reserve-slot answer.
def test_set_scan_policy_stores_the_reserve_slot_answer(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "full-read tests run outside a run")
    fn = _scan_policy_fn()
    out = fn(str(tmp_path), screen_slices="all", depth_fraction=0.15, depth_max=10,
             reserved_severity_slot=True)
    assert out["first_look"]["reserved_severity_slot"] is True
    assert load_policy(tmp_path).reserved_severity_slot is True
    out = fn(str(tmp_path), reserved_severity_slot=False)
    assert out["first_look"]["reserved_severity_slot"] is False
    assert load_policy(tmp_path).reserved_severity_slot is False


def test_set_scan_policy_clears_the_reserve_slot(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "full-read tests run outside a run")
    fn = _scan_policy_fn()
    fn(str(tmp_path), reserved_severity_slot=True)
    assert load_policy(tmp_path).reserved_severity_slot is True
    fn(str(tmp_path), clear=["reserved_severity_slot"])
    assert load_policy(tmp_path).reserved_severity_slot is False
