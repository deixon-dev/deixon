"""``choose_slices(below_screen_reason=...)`` accounts, with one
reason, for every depth-eligible proposal below the screen that is not chosen, skipped or screened, and records each
as a skip, so the debt stays per proposal. It never covers a proposal inside the screen."""
import json

import pytest

from deixon_engine.survey.slices import SliceChoiceRefused, _scaled_depth, choose_slices

IDS = [f"sl-{c * 10}" for c in "abcdef"]
WHY = "below the screen, not examined in this look"


def _prop(pid, tr, score=3.0, track="scored"):
    return {"id": pid, "rank": tr, "track": track, "track_rank": tr, "score": score, "why": "w",
            "properties": ["lost update"], "meta_patterns": [], "state": [f"m.A.{pid[-1]}"],
            "functions": [f"m.A.f{tr}"], "writers": {}, "modules": ["m"], "needs_composition": False,
            "contexts": [], "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {}, "signals": []}


def _write(root, *, screen=2, low=None, pattern=()):
    """Six scored proposals, all eligible (score 3) unless ``low`` names one at score 0.5; a screen of ``screen``."""
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    props = [_prop(pid, i, 0.5 if pid == low else 3.0) for i, pid in enumerate(IDS, 1)]
    pats = [_prop(pid, i, 0.0, "pattern") for i, pid in enumerate(pattern, 1)]
    (d / "proposals.json").write_text(json.dumps({"proposals": props, "pattern_proposals": pats, "budget": {
        "depth_slices": 3, "screen_slices": screen, "depth_threshold": 1.5, "from": "test"}}))
    return root


def _screen(*ids):
    return [{"id": i, "verdict": "survivor", "reason": "read it"} for i in ids]


def _record(root):
    return [json.loads(ln) for ln in (root / ".deixon/slices/choices.jsonl").read_text().splitlines()][-1]


def test_one_reason_accounts_for_everything_below_the_screen(tmp_path):
    root = _write(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="eligible for depth"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]))
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]),
                  below_screen_reason=WHY)
    rec = _record(root)
    assert {s["id"]: (s["reason"], s.get("below_screen")) for s in rec["skipped"]} == {
        IDS[1]: ("r", None), **{i: (WHY, True) for i in IDS[2:]}}
    assert rec["below_screen"] == {"reason": WHY, "count": 4}
    assert rec["budget"]["eligible_accounted"] == 6


def test_explicit_skips_and_screen_verdicts_win(tmp_path):
    root = _write(tmp_path)
    screened = _screen(*IDS[:2]) + [{"id": IDS[3], "verdict": "falsified", "reason": "no second writer"}]
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}, {"id": IDS[2], "reason": "own reason"}],
                  screened=screened, below_screen_reason=WHY)
    rec = _record(root)
    skipped = {s["id"]: s["reason"] for s in rec["skipped"]}
    assert skipped[IDS[2]] == "own reason" and IDS[3] not in skipped
    assert {i for i, r in skipped.items() if r == WHY} == set(IDS[4:]) and rec["below_screen"]["count"] == 2


def test_it_never_covers_a_proposal_inside_the_screen(tmp_path):
    root = _write(tmp_path, screen=3)
    with pytest.raises(SliceChoiceRefused) as e:
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:3]),
                      below_screen_reason=WHY)
    assert IDS[2] in str(e.value) and IDS[3] not in str(e.value)


def test_a_proposal_the_gate_does_not_ask_for_is_not_recorded(tmp_path):
    root = _write(tmp_path, low=IDS[5])
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]),
                  below_screen_reason=WHY)
    assert IDS[5] not in {s["id"] for s in _record(root)["skipped"]}


def test_pattern_track_proposals_below_the_screen_are_covered(tmp_path):
    pats = ["sl-p1", "sl-p2", "sl-p3"]
    root = _write(tmp_path, pattern=pats)
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}],
                  screened=_screen(*IDS[:2], *pats[:2]), below_screen_reason=WHY)
    assert "sl-p3" not in {s["id"] for s in _record(root)["skipped"]}         # score 0: not eligible
    root2 = _write(tmp_path / "t2", pattern=pats)
    data = json.loads((root2 / ".deixon/slices/proposals.json").read_text())
    for x in data["pattern_proposals"]:
        x["score"] = 3.0
    (root2 / ".deixon/slices/proposals.json").write_text(json.dumps(data))
    choose_slices(root2, [IDS[0]], [{"id": i, "reason": "r"} for i in (IDS[1], *pats[:2])],
                  screened=_screen(*IDS[:2], *pats[:2]), below_screen_reason=WHY)
    assert "sl-p3" in {s["id"] for s in _record(root2)["skipped"] if s.get("below_screen")}


@pytest.mark.parametrize("why, screen, match", [("", 2, "non-empty"), ("   ", 2, "non-empty"),
                                                (f"kin of {IDS[0]}", 2, "kin of"), (WHY, 0, "disabled")])
def test_it_is_refused_without_a_screen_a_reason_or_as_a_kin_citation(tmp_path, why, screen, match):
    root = _write(tmp_path, screen=screen)
    with pytest.raises(SliceChoiceRefused, match=match):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}],
                      screened=_screen(*IDS[:2]) if screen else None, below_screen_reason=why)


def test_it_is_not_a_screen_verdict(tmp_path):
    root = _write(tmp_path, screen=2)
    with pytest.raises(SliceChoiceRefused, match="carry no verdict"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(IDS[0]),
                      below_screen_reason=WHY)


def test_the_tool_passes_it_through(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    root = _write(tmp_path)
    note_stateless(str(root), "slice tests run outside a run")
    out = build_server(prerequisite_problems=[])._tool_manager._tools["choose_slices"].fn(
        root=str(root), chosen=[IDS[0]], skipped=[{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]),
        below_screen_reason=WHY)
    assert out["record"]["below_screen"]["count"] == 4


def test_it_does_not_satisfy_the_coverage_floor(tmp_path):
    root = _write(tmp_path)
    p = root / ".deixon/slices/proposals.json"
    data = json.loads(p.read_text())
    data["proposals"][5]["floor"] = True                       # a low-history proposal below the screen
    p.write_text(json.dumps(data))
    with pytest.raises(SliceChoiceRefused, match="coverage floor"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]),
                      below_screen_reason=WHY)
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}],
                  screened=_screen(*IDS[:2]) + [{"id": IDS[5], "verdict": "falsified", "reason": "read: one writer"}],
                  below_screen_reason=WHY)
    assert IDS[5] not in {s["id"] for s in _record(root)["skipped"]}


def _write_many(root, n, *, screen=50, track="scored", pats=()):
    """``n`` eligible proposals on one track with a budgeted screen."""
    ids = [f"sl-{i:06d}" for i in range(n)]
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    props = [_prop(pid, i, 3.0, track) for i, pid in enumerate(ids, 1)]
    pat_props = [_prop(pid, i, 3.0, "pattern") for i, pid in enumerate(pats, 1)]
    (d / "proposals.json").write_text(json.dumps({"proposals": props, "pattern_proposals": pat_props, "budget": {
        "depth_slices": 3, "screen_slices": screen, "depth_threshold": 1.5, "from": "test"}}))
    return root, ids


def _screen_top(ids, depth, survivor):
    """Screen the top ``depth``: ``survivor`` survives, the rest falsify (falsified counts as skipped)."""
    return ([{"id": survivor, "verdict": "survivor", "reason": "read it"}]
            + [{"id": i, "verdict": "falsified", "reason": "one writer"} for i in ids[:depth] if i != survivor])


def test_scaled_depth_unit():
    assert (_scaled_depth(50, 40), _scaled_depth(50, 500), _scaled_depth(50, 600)) == (50, 50, 60)
    assert _scaled_depth(20, 600) == 20                    # explicit numbers stay literal
    assert _scaled_depth(0, 600) == 0
    assert _scaled_depth("all", 600) == float("inf")


def test_default_screen_scales_to_top_ten_percent(tmp_path):
    root, ids = _write_many(tmp_path, 600)
    choose_slices(root, [ids[0]], [], screened=_screen_top(ids, 60, ids[0]),
                  below_screen_reason=WHY)
    assert _record(root)["below_screen"] == {"reason": WHY, "count": 540}


def test_rank_55_unscreened_refuses_on_a_600_track(tmp_path):
    root, ids = _write_many(tmp_path, 600)
    missing_55 = [s for s in _screen_top(ids, 60, ids[0]) if s["id"] != ids[54]]
    with pytest.raises(SliceChoiceRefused, match=r"scored #55"):
        choose_slices(root, [ids[0]], [], screened=missing_55,
                      below_screen_reason=WHY)


def test_floor_holds_on_small_tracks(tmp_path):
    root, ids = _write_many(tmp_path, 60)
    choose_slices(root, [ids[0]], [], screened=_screen_top(ids, 50, ids[0]),
                  below_screen_reason=WHY)
    assert _record(root)["below_screen"] == {"reason": WHY, "count": 10}


def test_explicit_small_screen_stays_literal(tmp_path):
    root, ids = _write_many(tmp_path, 600, screen=20)
    choose_slices(root, [ids[0]], [], screened=_screen_top(ids, 20, ids[0]),
                  below_screen_reason=WHY)
    assert _record(root)["below_screen"] == {"reason": WHY, "count": 580}


def test_refusal_names_per_track_depths(tmp_path):
    root, ids = _write_many(tmp_path, 600, pats=["sl-p1", "sl-p2"])
    screened = _screen_top(ids, 50, ids[0]) + _screen("sl-p1", "sl-p2")
    with pytest.raises(SliceChoiceRefused, match=r"top 60 scored / 50 pattern"):
        choose_slices(root, [ids[0]], [], screened=screened,
                      below_screen_reason=WHY)
