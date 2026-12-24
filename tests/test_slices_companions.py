"""Companions and the budget in choose_slices (survey/slices.py).

A companion pair is linked by a shared function or writer, a shared state item, or a join (one proposal's
function waits on a context that runs the other's functions); pairs may chain into one group, and a group
is one slot against ``depth_slices``. Fixtures are synthetic and read statically, never run."""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import (SliceChoiceRefused, choose_slices, propose_slices, slices_dir,
                                            write_proposals)

FIX = Path(__file__).resolve().parent / "fixtures" / "slices"


def _joined(tmp_path):
    root = tmp_path / "joined"
    shutil.copytree(FIX / "joined", root)
    res = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    write_proposals(root, res)
    by = {p.state[0].rsplit(".", 1)[-1]: p for p in res}
    return root, res, by


def test_relations_name_the_join_from_the_concurrency_facts(tmp_path):
    _, _, by = _joined(tmp_path)
    count, pending = by["count"], by["pending"]
    # Restarter.stop joins the thread that runs Debouncer.run
    [w] = count.relations["waits"]
    assert w["function"] == "jn.watch.Restarter.stop" and w["op"] == "join"
    assert w["waits_on"] == ["thread:jn.watch.Debouncer.run"]
    assert pending.relations["runs_in"] == ["thread:jn.watch.Debouncer.run"]
    assert "caller" not in count.relations["runs_in"] + pending.relations["runs_in"]
    # no shared function, writer or state: only the join links them
    inv = lambda p: set(p.functions) | {x for ws in p.writers.values() for x in ws}  # noqa: E731
    assert not inv(count) & inv(pending)
    assert not (set(count.relations["accesses"]) | set(count.state)) & \
        (set(pending.relations["accesses"]) | set(pending.state))


def test_a_join_links_companions(tmp_path):
    root, res, by = _joined(tmp_path)
    count, pending, n = by["count"], by["pending"], by["n"]
    above = [{"id": p.id, "reason": "x"} for p in res if p.rank < count.rank and p.id != pending.id]
    rest = [{"id": p.id, "reason": "x"} for p in res   # the eligible tail below the pair
            if p.rank >= count.rank and p.id not in (count.id, pending.id)]
    screen = _screen([p.id for p in res])
    out = choose_slices(root, [count.id], above + rest, companions=[[count.id, pending.id]], screened=screen)
    [link] = out["record"]["companion_links"]
    assert link["how"].startswith("join: jn.watch.Restarter.stop waits on thread:jn.watch.Debouncer.run")
    assert out["record"]["companion_groups"] == [{"members": sorted([count.id, pending.id],
                                                                     key=lambda i: next(p.rank for p in res if p.id == i)),
                                                  "counted": pending.id, "slots": 1}]
    assert out["budget"]["slots"] == 1 and "companion group" in out["budget"]["counting"]
    # an unlinked pair is refused
    with pytest.raises(SliceChoiceRefused, match="not linked"):
        choose_slices(root, [count.id], above, companions=[[count.id, n.id]], screened=screen)


def test_without_the_relations_the_join_pair_is_refused(tmp_path):
    """Control: the link comes from the recorded join, not from anything else in the proposals."""
    root, res, by = _joined(tmp_path)
    p = slices_dir(root) / "proposals.json"
    data = json.loads(p.read_text())
    for x in data["scored_proposals"]:
        x["relations"]["waits"] = []
    p.write_text(json.dumps(data))
    with pytest.raises(SliceChoiceRefused, match="not linked"):
        choose_slices(root, [by["pending"].id], [], companions=[[by["count"].id, by["pending"].id]],
                      screened=_screen([p.id for p in res]))


# ----------------------------------------------------------------------------- synthetic proposals.json

def _prop(i, *, functions=(), writers=None, state=(), accesses=(), runs_in=(), waits=(), track="scored", tr=None,
          floor=False):
    return {"id": f"sl-{i}", "rank": i, "track": track, "track_rank": tr or i, "score": 10.0 - i, "why": "w",
            "properties": ["lost update"], "meta_patterns": [], "state": list(state), "functions": list(functions),
            "writers": writers or {}, "modules": ["m"], "needs_composition": False, "contexts": [],
            "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {}, "signals": [],
            "floor": floor,
            "relations": {"accesses": list(accesses), "runs_in": list(runs_in), "waits": list(waits)}}


def _write(tmp_path, props, depth=3, screen=50):
    root = tmp_path / "syn"
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "proposals.json").write_text(json.dumps({"scored_proposals": props, "pattern_proposals": [],
                                                  "budget": {"depth_slices": depth, "screen_slices": screen,
                                                             "from": "default"}}))
    return root


def _screen(ids, verdict="survivor", reason="read it: a glance could not falsify it"):
    return [{"id": i, "verdict": verdict, "reason": reason} for i in ids]


def test_shared_state_links_companions(tmp_path):
    root = _write(tmp_path, [
        _prop(1, functions=["m.A.f"], state=["m.A.x"], accesses=["m.A.x", "m.Box.items"]),
        _prop(2, functions=["m.B.g"], state=["m.B.y"], accesses=["m.B.y"]),
        _prop(3, functions=["m.C.h"], state=["m.C.z"], accesses=["m.C.z", "m.Box.items"])])
    screen = _screen(["sl-1", "sl-2", "sl-3"])
    out = choose_slices(root, ["sl-1"], [{"id": "sl-2", "reason": "x"}], companions=[["sl-1", "sl-3"]],
                        screened=screen)
    assert out["record"]["companion_links"][0]["how"].startswith("share state m.Box.items")
    with pytest.raises(SliceChoiceRefused, match="not linked"):
        choose_slices(root, ["sl-1"], [], companions=[["sl-1", "sl-2"]], screened=screen)


def test_a_start_shared_item_links_companions(tmp_path):
    # relations.accesses now reads start-/process-shared rows (the three-list fix), so a pair
    # sharing only a start-shared item links as "share state" instead of being refused
    from types import SimpleNamespace

    from deixon_engine.survey.slices import _relations
    facts = SimpleNamespace(functions={
        "m.A.f": {"accesses": [], "start_shared": [{"state": "m.Buf.items", "via": "attribute"}],
                  "process_shared": [], "calls": []},
        "m.B.g": {"accesses": [], "start_shared": [{"state": "m.Buf.items", "via": "attribute"}],
                  "process_shared": [], "calls": []},
    })
    rel = _relations(facts, SimpleNamespace(ctx_of={}), ["m.A.f", "m.B.g"])
    assert "m.Buf.items" in rel["accesses"]
    root = _write(tmp_path, [
        _prop(1, functions=["m.A.f"], state=["m.A.x"], accesses=rel["accesses"]),
        _prop(2, functions=["m.B.g"], state=["m.B.y"], accesses=rel["accesses"])])
    out = choose_slices(root, ["sl-1"], [], companions=[["sl-1", "sl-2"]], screened=_screen(["sl-1", "sl-2"]))
    assert out["record"]["companion_links"][0]["how"].startswith("share state m.Buf.items")


def test_the_refusal_names_the_four_checked_limbs(tmp_path):
    root = _write(tmp_path, [
        _prop(1, functions=["m.A.f"], state=["m.A.x"]),
        _prop(2, functions=["m.B.g"], state=["m.B.y"])])
    with pytest.raises(SliceChoiceRefused, match=r"functions or writers, accesses \(including "
                                                r"start-/process-shared\), waits, or calls overlap"):
        choose_slices(root, [], [], companions=[["sl-1", "sl-2"]], screened=_screen(["sl-1", "sl-2"]))


def test_companions_chain_into_one_group_and_one_slot(tmp_path):
    root = _write(tmp_path, [
        _prop(1, functions=["m.A.stop"], waits=[{"function": "m.A.stop", "line": 9, "call": "self._t.join",
                                                 "op": "join", "waits_on": ["thread:m.B.run"]}]),
        _prop(2, functions=["m.X.f"]),
        _prop(3, functions=["m.B.run"], runs_in=["thread:m.B.run"]),
        _prop(4, functions=["m.Y.f"]),
        _prop(5, functions=["m.A.stop", "m.A.close"]),
        _prop(6, functions=["m.Z.f"])])
    # A-B by a join, A-C by a shared function: a chain, one group headed by #1
    screen = _screen([f"sl-{i}" for i in range(1, 7)])
    tail = [{"id": i, "reason": "x"} for i in ("sl-2", "sl-4", "sl-6")]   # eligible outside the chain
    out = choose_slices(root, [], tail, companions=[["sl-1", "sl-3"], ["sl-1", "sl-5"]], screened=screen)
    rec = out["record"]
    assert rec["companion_groups"] == [{"members": ["sl-1", "sl-3", "sl-5"], "counted": "sl-1", "slots": 1}]
    assert {c["companion"]: c["chosen"] for c in rec["companions"]} == {"sl-3": "sl-1", "sl-5": "sl-1"}
    assert rec["tracks"]["scored"]["accounted_above_track_rank"] == 1        # only the head raises the bar
    assert rec["budget"]["slots"] == 1 and not rec["budget"]["over_budget"]
    # the chain joins at the second member too ([a, b], [b, c])
    out = choose_slices(root, [], tail, companions=[["sl-3", "sl-1"], ["sl-5", "sl-1"]], screened=screen)
    assert out["record"]["companion_groups"][0]["members"] == ["sl-1", "sl-3", "sl-5"]


def test_the_budget_is_checked_and_an_override_is_recorded(tmp_path):
    root = _write(tmp_path, [_prop(i, functions=[f"m.F{i}.f"]) for i in range(1, 6)] + [
        _prop(6, functions=["m.F1.f", "m.G.g"])], depth=3)
    four = ["sl-1", "sl-2", "sl-3", "sl-4"]
    screen = _screen([f"sl-{i}" for i in range(1, 7)])
    with pytest.raises(SliceChoiceRefused, match=r"4 slots chosen against depth_slices = 3"):
        choose_slices(root, four, [], screened=screen)
    with pytest.raises(SliceChoiceRefused, match="over_budget_reason"):
        choose_slices(root, four, [], over_budget_reason="   ", screened=screen)
    out = choose_slices(root, four, [{"id": p, "reason": "x"} for p in ("sl-5", "sl-6")],
                        over_budget_reason="two independent subsystems, each needs its own spec",
                        screened=screen)   # sl-5/sl-6 are eligible below the bar
    assert out["record"]["budget"] == {"depth_slices": 3, "depth_threshold": 1.5, "screen_slices": 50,
                                       "structural_depth_slices": 2, "structural_screen_slices": "all",
                                       "floor_quota": 5, "slots": 4, "eligible": 6, "eligible_accounted": 6,
                                       "counting": out["budget"]["counting"], "over_budget": True,
                                       "over_budget_reason": "two independent subsystems, each needs its own spec",
                                       "structural_over_budget": False,
                                       "structural_over_budget_reason": None,
                                       "below_threshold_chosen": [], "below_threshold_reason": None,
                                       "below_threshold_survivors": []}
    # a companion pair is one slot: three proposals plus a companion fit the budget of 3
    out = choose_slices(root, ["sl-1", "sl-2", "sl-3"], [{"id": p, "reason": "x"} for p in ("sl-4", "sl-5")],
                        companions=[["sl-1", "sl-6"]], screened=screen)
    assert out["record"]["budget"]["slots"] == 3 and out["record"]["budget"]["over_budget_reason"] is None
    # own slices count one each
    mine = {"description": "d", "functions": ["m.Q.q"], "property": "p", "reason": "r"}
    with pytest.raises(SliceChoiceRefused, match="4 slots"):
        choose_slices(root, ["sl-1", "sl-2", "sl-3"], [{"id": "sl-4", "reason": "x"}], [mine], screened=screen)
    # a missing skip and the budget are reported together
    with pytest.raises(SliceChoiceRefused) as e:
        choose_slices(root, ["sl-2", "sl-3", "sl-4", "sl-5"], [], screened=screen)
    assert "neither chosen nor skipped" in str(e.value) and "5 slots" not in str(e.value) and "4 slots" in str(e.value)


def test_the_coverage_floor_needs_low_history_proposals_screened(tmp_path):
    props = [_prop(i, functions=[f"m.F{i}.f"], floor=(i >= 4)) for i in range(1, 7)]
    root = _write(tmp_path, props, screen=2)
    with pytest.raises(SliceChoiceRefused, match=r"coverage floor needs 3 screened of the 3"):
        choose_slices(root, ["sl-1"], [], screened=_screen(["sl-1", "sl-2"]))
    tail = [{"id": f"sl-{i}", "reason": "x"} for i in range(2, 7)]   # eligible tail
    out = choose_slices(root, ["sl-1"], tail, screened=_screen(["sl-1", "sl-2", "sl-4", "sl-5", "sl-6"]))
    assert out["record"]["budget"]["floor_quota"] == 5


def test_the_floor_quota_is_five_when_more_are_marked(tmp_path):
    props = [_prop(i, functions=[f"m.F{i}.f"], floor=True) for i in range(1, 8)]
    root = _write(tmp_path, props, screen=2)
    with pytest.raises(SliceChoiceRefused, match=r"coverage floor needs 5 screened of the 7"):
        choose_slices(root, ["sl-1"], [], screened=_screen(["sl-1", "sl-2", "sl-3", "sl-4"]))
    tail = [{"id": f"sl-{i}", "reason": "x"} for i in range(2, 8)]   # eligible tail
    out = choose_slices(root, ["sl-1"], tail, screened=_screen([f"sl-{i}" for i in range(1, 7)]))
    assert len(out["record"]["screen"]) == 6


def test_an_old_proposals_file_without_relations_still_takes_shared_function_companions(tmp_path):
    props = [_prop(1, functions=["m.A.f"]), _prop(2, functions=["m.A.f", "m.A.g"])]
    for x in props:
        del x["relations"]
    root = _write(tmp_path, props)
    out = choose_slices(root, [], [], companions=[["sl-1", "sl-2"]], screened=_screen(["sl-1", "sl-2"]))
    assert out["record"]["companion_links"][0]["how"] == "share function or writer m.A.f"
