"""``choose_slices(scope="scoped")`` screens what is chosen plus the floor quota.

The full multi-track screen (top-50 scored + top-50 pattern + top-25 structural) is correct for
production first-looks and prohibitive for pilots (87 verdicts for 2 chosen slices). Scoped mode keeps
the two load-bearing rules — every chosen proposal is a screened survivor, and the floor quota (5
screened low-history proposals per track: unexamined code triggers looking, never skipping) — and
records everything else as scoped debt through the below-screen machinery. Opt-in per call, recorded
as such; the default full mode is byte-for-byte unchanged.
"""
import json

import pytest

from deixon_engine.survey.slices import SliceChoiceRefused, choose_slices

IDS = [f"sl-{c * 10}" for c in "abcdef"]
PATS = ["sl-p1", "sl-p2"]
STRUCTS = ["sl-t1", "sl-t2"]
WHY = "scoped pilot screen; the full read is owed"


def _prop(pid, tr, score=3.0, track="scored", floor=False):
    p = {"id": pid, "rank": tr, "track": track, "track_rank": tr, "score": score, "why": "w",
         "properties": ["lost update"], "meta_patterns": [], "state": [f"m.A.{pid[-1]}"],
         "functions": [f"m.A.f{tr}"], "writers": {}, "modules": ["m"], "needs_composition": False,
         "contexts": [], "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {},
         "signals": []}
    if floor:
        p["floor"] = True
    return p


def _write(root, *, screen=6):
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    scored = [_prop(pid, i, floor=(pid in (IDS[4], IDS[5]))) for i, pid in enumerate(IDS, 1)]
    pats = [_prop(PATS[0], 1, track="pattern"), _prop(PATS[1], 2, track="pattern", floor=True)]
    structs = [dict(_prop(s, i, track="structural"), structure={"fields": ["a", "b"]}, eligible=True)
               for i, s in enumerate(STRUCTS, 1)]
    (d / "proposals.json").write_text(json.dumps({
        "scored_proposals": scored, "pattern_proposals": pats, "structural_proposals": structs,
        "budget": {"depth_slices": 3, "screen_slices": screen, "depth_threshold": 1.5, "from": "test"}}))
    return root


def _screen(*ids):
    return [{"id": i, "verdict": "survivor", "reason": "read it"} for i in ids]


def _record(root):
    return [json.loads(ln) for ln in (root / ".deixon/slices/choices.jsonl").read_text().splitlines()][-1]


def test_scoped_screens_only_chosen_plus_floor(tmp_path):
    root = _write(tmp_path)
    verdicts = _screen(IDS[0], IDS[4], IDS[5], PATS[1])
    deferred = [{"id": i, "reason": "real signal, modeling deferred to the full look"}
                for i in (IDS[4], IDS[5], PATS[1])]
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}] + deferred, screened=verdicts,
                  below_screen_reason=WHY, scope="scoped")
    rec = _record(root)
    assert rec["scope"] == "scoped"
    assert {s["id"] for s in rec["screen"]} == {IDS[0], IDS[4], IDS[5], PATS[1]}
    skips = {s["id"]: s for s in rec["skipped"]}
    # explicit skips (read and deferred) are not scoped debt; unread proposals are
    for i in (IDS[1], IDS[4], IDS[5], PATS[1]):
        assert skips[i].get("scoped") is None
    for i in (IDS[2], IDS[3], PATS[0], STRUCTS[0], STRUCTS[1]):
        assert (skips[i]["reason"], skips[i]["below_screen"], skips[i]["scoped"]) == (WHY, True, True)
    assert rec["below_screen"] == {"reason": WHY, "count": 5}


def test_full_mode_needs_the_whole_screen_for_the_same_call(tmp_path):
    root = _write(tmp_path)
    verdicts = _screen(IDS[0], IDS[4], IDS[5], PATS[1])
    with pytest.raises(SliceChoiceRefused, match="carry no verdict"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=verdicts,
                      below_screen_reason=WHY)


def test_scoped_still_refuses_an_unscreened_floor(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="coverage floor"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}],
                      screened=_screen(IDS[0], IDS[4], PATS[1]),
                      below_screen_reason=WHY, scope="scoped")


def test_scoped_still_refuses_an_unscreened_choice(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="chosen without a screen verdict"):
        choose_slices(root, [IDS[0], IDS[2]], [{"id": IDS[1], "reason": "r"}],
                      screened=_screen(IDS[0], IDS[4], IDS[5], PATS[1]),
                      below_screen_reason=WHY, scope="scoped")


def test_scoped_refuses_a_full_read_and_a_disabled_screen(tmp_path):
    root = _write(tmp_path / "fr", screen="all")
    with pytest.raises(SliceChoiceRefused, match="full read"):
        choose_slices(root, [IDS[0]], [], screened=_screen(IDS[0]), scope="scoped")
    root = _write(tmp_path / "ds", screen=0)
    with pytest.raises(SliceChoiceRefused, match="disabled"):
        choose_slices(root, [IDS[0]], [], screened=_screen(IDS[0]), scope="scoped")


def test_unknown_scope_is_refused(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="scope"):
        choose_slices(root, [IDS[0]], [], screened=_screen(IDS[0]), scope="pilot")


def test_full_mode_record_carries_no_scope(tmp_path):
    root = _write(tmp_path)
    # the full screen wants a verdict per in-screen proposal; falsified verdicts also settle the bar
    screened = ([{"id": IDS[0], "verdict": "survivor", "reason": "read it"}] +
                [{"id": i, "verdict": "falsified", "reason": "no second writer"}
                 for i in IDS[1:] + PATS + STRUCTS])
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=screened,
                  below_screen_reason=WHY)
    rec = _record(root)
    assert "scope" not in rec
    assert all("scoped" not in s for s in rec["skipped"])
