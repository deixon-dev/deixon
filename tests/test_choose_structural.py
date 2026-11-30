"""``choose_slices`` takes the sequential and structural tracks.

A structural screen was once refused ("unknown proposal ids"). Sequential ids may be
chosen, skipped, screened and paired, the bar applies within the track, and neither the screen's coverage rule
nor the eligibility gate reaches them. Structural ids are scored:
own depth budget (top 2), own screen (all, capped at 25), shared 1.5 threshold. Fixtures are synthetic."""

import json

import pytest

from deixon_engine.survey.slices import SliceChoiceRefused, choose_slices


def _prop(pid, rank, track, score=0.0, eligible=None):
    p = {"id": pid, "rank": rank, "track": track, "track_rank": rank, "score": score, "why": "w",
         "properties": ["invariant"], "meta_patterns": [], "state": [f"m.C.f{rank}"], "functions": [f"m.C.g{rank}"],
         "writers": {}, "modules": ["m"], "needs_composition": False, "contexts": [], "sharing_questions": [],
         "gil": "n/a", "hints": [], "structure": {"fields": ["a", "b"]} if track == "structural" else {},
         "signals": []}
    if eligible is not None:
        p["eligible"] = eligible
    return p


def _write(tmp_path, scored, structural=(), sequential=()):
    root = tmp_path / "syn"
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "proposals.json").write_text(json.dumps({
        "scored_proposals": list(scored), "pattern_proposals": [], "sequential_proposals": list(sequential),
        "structural_proposals": list(structural),
        "budget": {"depth_slices": 3, "screen_slices": 2, "from": "default"}}))
    return root, d


def _scored():
    return [_prop("sl-s1", 1, "scored", 5.0, True), _prop("sl-s2", 2, "scored", 4.0, True)]


def _structural():
    return [_prop("sl-t1", 1, "structural", eligible=False), _prop("sl-t2", 2, "structural", eligible=False)]


def _sv(ids, verdict="survivor"):
    return [{"id": i, "verdict": verdict, "reason": "read it"} for i in ids]


def test_structural_ids_can_be_screened_and_skipped(tmp_path):
    root, d = _write(tmp_path, _scored(), _structural())
    out = choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "lower value"}, {"id": "sl-t2", "reason": "glance"}],
                        screened=_sv(["sl-s1", "sl-s2", "sl-t2"]) + _sv(["sl-t1"], "falsified"))
    rec = json.loads((d / "choices.jsonl").read_text().splitlines()[-1])
    assert {s["id"] for s in rec["screen"]} == {"sl-s1", "sl-s2", "sl-t1", "sl-t2"}
    assert {s["id"] for s in rec["skipped"]} == {"sl-s2", "sl-t2"}
    assert out["record"]["chosen"] == [{"id": "sl-s1", "rank": 1, "track": "scored", "track_rank": 1}]


def test_a_below_threshold_structural_survivor_needs_no_over_budget_reason(tmp_path):
    root, d = _write(tmp_path, _scored(), _structural())
    skips = [{"id": "sl-s1", "reason": "x"}, {"id": "sl-s2", "reason": "x"}]
    out = choose_slices(root, ["sl-t1"], skips, screened=_sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"]))
    assert (d / "sl-t1.yaml").exists()
    assert out["record"]["chosen"][0]["track"] == "structural"
    assert out["budget"]["slots"] == 1
    assert out["record"]["budget"]["below_threshold_survivors"] == ["sl-t1"]


def test_skip_folded_into_names_a_chosen_proposal_and_is_recorded(tmp_path):
    root, d = _write(tmp_path, _scored(), _structural())
    out = choose_slices(root, ["sl-s1", "sl-t1"],
                        [{"id": "sl-s2", "reason": "covered by the lifecycle slice",
                          "folded_into": "sl-s1"},
                         {"id": "sl-t2", "reason": "glance"}],
                        screened=_sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"]))
    rec = json.loads((d / "choices.jsonl").read_text().splitlines()[-1])
    skip = next(s for s in rec["skipped"] if s["id"] == "sl-s2")
    assert skip["folded_into"] == "sl-s1"
    assert "folded_into" not in next(s for s in rec["skipped"] if s["id"] == "sl-t2")


def test_folded_into_unknown_or_unchosen_is_refused(tmp_path):
    root, d = _write(tmp_path, _scored(), _structural())
    allv = _sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"])
    with pytest.raises(SliceChoiceRefused, match="not a proposal id"):
        choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "x", "folded_into": "sl-nope"}],
                      screened=allv)
    with pytest.raises(SliceChoiceRefused, match="not chosen"):
        choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "x", "folded_into": "sl-t1"}],
                      screened=allv)


def test_the_bar_applies_within_the_structural_track(tmp_path):
    root, _ = _write(tmp_path, _scored(), _structural())
    skips = [{"id": "sl-s1", "reason": "x"}, {"id": "sl-s2", "reason": "x"}]
    allv = _sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"])
    with pytest.raises(SliceChoiceRefused, match=r"structural track #2.*structural #1 sl-t1"):
        choose_slices(root, ["sl-t2"], skips, screened=allv)
    out = choose_slices(root, ["sl-t2"], skips + [{"id": "sl-t1", "reason": "fields set once"}],
                        screened=_sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"]),
                        over_budget_reason="below threshold, modelling anyway")
    assert out["record"]["chosen"][0]["id"] == "sl-t2"


def test_unscreened_top_structural_blocks_until_screened(tmp_path):
    root, _ = _write(tmp_path, _scored(), _structural())
    with pytest.raises(SliceChoiceRefused, match="structural #1 sl-t1"):
        choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "x"}], screened=_sv(["sl-s1", "sl-s2"]))
    out = choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "x"}],
                        screened=_sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2"]))
    assert out["record"]["chosen"][0]["id"] == "sl-s1"


def test_a_sequential_id_is_accepted_the_same_way(tmp_path):
    root, d = _write(tmp_path, _scored(), sequential=[_prop("sl-q1", 1, "sequential", eligible=False)])
    choose_slices(root, ["sl-q1"], [{"id": "sl-s1", "reason": "x"}, {"id": "sl-s2", "reason": "x"}],
                  screened=_sv(["sl-s1", "sl-s2", "sl-q1"]))
    assert (d / "sl-q1.yaml").exists()


def test_an_id_in_no_track_is_still_unknown(tmp_path):
    root, _ = _write(tmp_path, _scored(), _structural())
    with pytest.raises(SliceChoiceRefused, match="unknown proposal ids"):
        choose_slices(root, ["sl-s1"], [{"id": "sl-s2", "reason": "x"}], screened=_sv(["sl-s1", "sl-s2", "sl-nope"]))


def _structural3():
    return [_prop("sl-t1", 1, "structural", 3.0, True), _prop("sl-t2", 2, "structural", 2.0, True),
            _prop("sl-t3", 3, "structural", 1.0, False)]


def test_structural_depth_budget_is_separate_from_temporal(tmp_path):
    root, _ = _write(tmp_path, _scored(), _structural3())
    allv = _sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2", "sl-t3"])
    out = choose_slices(root, ["sl-s1", "sl-t1", "sl-t2"],
                        [{"id": "sl-s2", "reason": "x"}, {"id": "sl-t3", "reason": "thin"}],
                        screened=allv)
    assert out["record"]["budget"]["structural_over_budget"] is False
    with pytest.raises(SliceChoiceRefused, match="structural slots chosen against structural_depth_slices = 2"):
        choose_slices(root, ["sl-t1", "sl-t2", "sl-t3"],
                      [{"id": "sl-s1", "reason": "x"}, {"id": "sl-s2", "reason": "x"}],
                      screened=allv)
    # ...unless the reason covers it: one reason clears both pools
    out = choose_slices(root, ["sl-t1", "sl-t2", "sl-t3"],
                        [{"id": "sl-s1", "reason": "x"}, {"id": "sl-s2", "reason": "x"}],
                        screened=allv, over_budget_reason="three Alloy models this tree")
    assert out["record"]["budget"]["structural_over_budget"] is True


def test_mixed_track_companions_are_refused(tmp_path):
    root, _ = _write(tmp_path, _scored(), _structural3())
    with pytest.raises(SliceChoiceRefused, match="one spec cannot be both Alloy and TLA"):
        choose_slices(root, ["sl-s1", "sl-t1"], [{"id": "sl-s2", "reason": "x"}],
                      companions=[["sl-s1", "sl-t1"]],
                      screened=_sv(["sl-s1", "sl-s2", "sl-t1", "sl-t2", "sl-t3"]))
