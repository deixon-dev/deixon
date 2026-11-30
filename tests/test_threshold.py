"""Depth-threshold eligibility (post-MMR score >= depth_threshold, default 1.5,
plus a one-hop discounted-kin exemption) and advisory severity.

The obligation (choose_slices O1-O3): every eligible proposal must be chosen, skipped
with a reason, or screened-falsified; a discounted kin may cluster-skip citing its
representative; choosing below the threshold needs over_budget_reason. Rank order is
untouched: severity gates nothing and orders nothing (ordering by it was measured and gave no gain).
"""
import json
from policy_helper import person_chose  # a weaker setting the person chose

import pytest

from deixon_engine.survey import slices as S
from deixon_engine.survey.policy import Policy, PolicyError, load_policy
from deixon_engine.survey.slices import SliceChoiceRefused, choose_slices

A, B, C, D = "sl-aaaaaaaaaa", "sl-bbbbbbbbbb", "sl-cccccccccc", "sl-dddddddddd"


def _prop(pid, score, *, tr=1, kin=(), elig=None, props=("lost update",)):
    d = {"id": pid, "rank": tr, "track": "race", "track_rank": tr, "score": score, "why": "w",
         "properties": list(props), "meta_patterns": [], "state": ["m.A.x"], "functions": ["m.A.f"],
         "writers": {}, "modules": ["m"], "needs_composition": False, "contexts": [],
         "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {}, "signals": [],
         "discounted_kin": [{"id": k} for k in kin]}
    if elig is not None:
        d["eligible"] = elig
        d["eligible_why"] = "test flag"
    return d


def _write(root, props, *, depth=3, threshold=1.5, screen=50, old_budget=False):
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    budget = {"depth_slices": depth, "screen_slices": screen, "from": "test"}
    if not old_budget:
        budget["depth_threshold"] = threshold
    (d / "proposals.json").write_text(json.dumps({"proposals": props, "pattern_proposals": [],
                                                  "budget": budget}))
    return root


def _screen(ids):
    return [{"id": i, "verdict": "survivor", "reason": "read it"} for i in ids]


def test_default_threshold_is_1_5():
    assert S.DEPTH_THRESHOLD == 1.5
    assert Policy().depth_threshold == 1.5


def test_policy_parses_threshold_and_refuses_bad_types(tmp_path):
    pol = tmp_path / ".deixon" / "policy.yaml"
    pol.parent.mkdir(parents=True)
    pol.write_text("first_look:\n  depth_threshold: 2.5\n")
    person_chose(tmp_path)
    assert load_policy(tmp_path).depth_threshold == 2.5
    pol.write_text("first_look:\n  depth_threshold: 2\n")
    person_chose(tmp_path)
    assert load_policy(tmp_path).depth_threshold == 2.0
    for bad in ("true", "'x'", "-1", "[1]"):
        pol.write_text(f"first_look:\n  depth_threshold: {bad}\n")
        with pytest.raises(PolicyError, match="non-negative number"):
            load_policy(tmp_path)


@pytest.mark.parametrize("props,sev,why", [
    (["lost update"], 3, "lost update"),
    (["deadlock freedom"], 3, "deadlock freedom"),
    (["mutual exclusion"], 2, "mutual exclusion"),
    (["orphaned reference"], 2, "orphaned reference"),
    (["ordering"], 2, "ordering"),
    (["mutual exclusion", "lost update"], 3, "lost update"),
    (["defined before use"], 2, "unmapped: middle"),
    ([], 2, "unmapped: middle"),
])
def test_severity_map_pins(props, sev, why):
    assert S._severity_of(props) == (sev, why)


def _ns(pid, score, props=("lost update",), kin=()):
    from types import SimpleNamespace
    return SimpleNamespace(id=pid, score=score, properties=list(props),
                           discounted_kin=[{"id": k} for k in kin],
                           severity=0, severity_why="", eligible=False, eligible_why="")


def test_assign_eligibility_threshold_boundary():
    a, b = _ns(A, 1.5), _ns(B, 1.499)
    S._assign_eligibility([a, b], 1.5)
    assert (a.eligible, b.eligible) == (True, False)
    assert a.eligible_why == "score 1.5 >= 1.5" and b.eligible_why == ""


def test_kin_exemption_is_one_hop_not_transitive():
    rep = _ns(A, 3.0, kin=[B])
    kin = _ns(B, 1.0, kin=[C])
    kinkin = _ns(C, 1.0)
    S._assign_eligibility([rep, kin, kinkin], 1.5)
    assert rep.eligible and kin.eligible and not kinkin.eligible
    assert kin.eligible_why == f"kin of {A} (score 3.0 >= 1.5)"


def test_obligation_refuses_unaccounted_eligible(tmp_path):
    root = _write(tmp_path, [_prop(A, 5.0, tr=1, elig=True), _prop(B, 4.0, tr=2, elig=True),
                             _prop(C, 3.0, tr=3, elig=True)])
    screen = _screen([A, B, C])
    with pytest.raises(SliceChoiceRefused, match="eligible for depth"):
        choose_slices(root, [A], [], screened=screen)
    out = choose_slices(root, [A], [{"id": B, "reason": "x"}, {"id": C, "reason": "x"}], screened=screen)
    assert out["record"]["budget"]["eligible"] == 3
    assert out["record"]["budget"]["eligible_accounted"] == 3


def test_obligation_lists_five_then_a_count(tmp_path):
    ids = [f"sl-{i:010x}" for i in range(8)]
    root = _write(tmp_path, [_prop(i, 5.0 - j * 0.1, tr=j + 1, elig=True) for j, i in enumerate(ids)])
    with pytest.raises(SliceChoiceRefused, match=r"and 2 more") as e:
        choose_slices(root, [ids[0]], [], screened=_screen(ids))
    assert "(depth-eligible)" in str(e.value)


def test_screened_falsified_counts_as_accounted(tmp_path):
    root = _write(tmp_path, [_prop(A, 5.0, tr=1, elig=True), _prop(B, 4.0, tr=2, elig=True),
                             _prop(C, 3.0, tr=3, elig=True)])
    screen = _screen([A, B]) + [{"id": C, "verdict": "falsified", "reason": "no second writer"}]
    out = choose_slices(root, [A], [{"id": B, "reason": "x"}], screened=screen)
    assert out["record"]["budget"]["eligible_accounted"] == 3


def test_cluster_skip_cites_its_representative(tmp_path):
    root = _write(tmp_path, [_prop(A, 5.0, tr=1, kin=[B], elig=True), _prop(B, 1.0, tr=2, elig=False),
                             _prop(C, 4.0, tr=3, elig=True), _prop(D, 1.0, tr=4, elig=False)])
    screen = _screen([A, B, C, D])
    out = choose_slices(root, [A, C], [{"id": B, "reason": f"kin of {A}"}], screened=screen)
    assert out["record"]["budget"]["eligible_accounted"] == 3   # B exempt via A; D ineligible, unowed
    with pytest.raises(SliceChoiceRefused, match="not a proposal id"):
        choose_slices(root, [A, C], [{"id": B, "reason": "kin of sl-ffffffffff"}], screened=screen)
    with pytest.raises(SliceChoiceRefused, match="not depth-eligible"):
        choose_slices(root, [A, C], [{"id": B, "reason": f"kin of {D}"}], screened=screen)
    with pytest.raises(SliceChoiceRefused, match="does not list it"):
        choose_slices(root, [A, C], [{"id": B, "reason": f"kin of {C}"}], screened=screen)
    with pytest.raises(SliceChoiceRefused, match="itself unaccounted"):
        choose_slices(root, [C], [{"id": B, "reason": f"kin of {A}"},
                                  {"id": D, "reason": "x"}], screened=screen)


def test_below_threshold_survivor_needs_no_reason_but_unscreened_still_refuses(tmp_path):
    root = _write(tmp_path, [_prop(A, 5.0, tr=1, elig=True), _prop(D, 1.0, tr=2, elig=False)])
    screen = _screen([A, D])
    out = choose_slices(root, [A, D], [], screened=screen)
    assert out["record"]["budget"]["below_threshold_chosen"] == []
    assert out["record"]["budget"]["below_threshold_survivors"] == [D]
    assert out["record"]["budget"]["below_threshold_reason"] is None
    with pytest.raises(SliceChoiceRefused, match="chosen without a screen verdict"):
        choose_slices(root, [A, D], [], screened=_screen([A]))
    out = choose_slices(root, [A, D], [], over_budget_reason="a hunch about teardown", screened=screen)
    assert out["record"]["budget"]["over_budget_reason"] is None   # slots fit; survivor bypass needs no reason


def test_old_proposals_file_recomputes_eligibility(tmp_path):
    root = _write(tmp_path / "plain", [_prop(A, 5.0, tr=1), _prop(D, 1.0, tr=2)], old_budget=True)
    screen = _screen([A, D])
    choose_slices(root, [A], [], screened=screen)   # D recomputes ineligible: no obligation
    root = _write(tmp_path / "kin", [_prop(A, 5.0, tr=1, kin=[D]), _prop(D, 1.0, tr=2)], old_budget=True)
    with pytest.raises(SliceChoiceRefused, match="eligible for depth"):
        choose_slices(root, [A], [], screened=screen)   # the kin exemption recomputes too
    choose_slices(root, [A], [{"id": D, "reason": "x"}], screened=screen)


def test_propose_marks_eligibility_and_severity_on_a_fixture(tmp_path):
    import shutil
    from pathlib import Path
    from deixon_engine.index.python import build_index
    from deixon_engine.survey.slices import propose_slices, write_proposals
    fix = Path(__file__).resolve().parent / "fixtures" / "slices" / "single"
    root = tmp_path / "single"
    shutil.copytree(fix, root)
    res = propose_slices(build_index(str(root)), root=str(root), history_root=None)
    assert res.budget["depth_threshold"] == 1.5
    assert [p.eligible for p in res] == [True, True, True]
    assert all(p.severity in (2, 3) and p.severity_why for p in res)
    assert all(p.eligible_why for p in res if p.eligible)
    write_proposals(root, res)


def test_policy_threshold_flows_into_eligibility(tmp_path):
    import shutil
    from pathlib import Path
    from deixon_engine.index.python import build_index
    from deixon_engine.survey.slices import propose_slices
    fix = Path(__file__).resolve().parent / "fixtures" / "slices" / "single"
    root = tmp_path / "single"
    shutil.copytree(fix, root)
    (root / ".deixon").mkdir(parents=True)
    (root / ".deixon" / "policy.yaml").write_text("first_look:\n  depth_threshold: 2.5\n")
    person_chose(root)
    res = propose_slices(build_index(str(root)), root=str(root), history_root=None)
    assert res.budget["depth_threshold"] == 2.5
    assert [p.eligible for p in res] == [True, True, False]   # 8.96 / 5.70 / 1.69
