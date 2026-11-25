"""Surfaced slices: catalogue remedies, per-proposal actions, and answer-grounded status.

Every proposal carries what the person can do with it (confirm at depth, fix
guidance gated by its sharing questions, dismiss with a reason), so the full
list is usable without spending depth on all of it. A proposal whose every
signal is gated by questions answered not-shared is closed (grounding in
``closed_by``); anything ungated stays open; answers never move the ranking.
``partition_closed`` moves closed proposals of a tool result into a
``closed_by_answers`` appendix, ranks kept.
"""

import copy

import pytest

from deixon_engine.catalogue import by_id, load, parse
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import partition_closed, propose_slices

IV = "tests/fixtures/slices/intent"


def _entry(**kw):
    base = {"id": "x", "number": 99, "domain": "temporal", "kind": "safety", "formalism": "tla",
            "summary": "s", "template": "t", "assumptions": [], "questions": ["q?"],
            "code_signals": [], "aliases": [], "overlaps": [], "remedies": ["Fix it."]}
    base.update(kw)
    return {"meta_patterns": [base]}


def test_every_shipped_meta_pattern_has_a_remedy():
    assert len(load()) == 19
    for m in load():
        assert m.remedies, m.id
        assert all(r.strip() for r in m.remedies)


def test_remedies_must_be_non_empty_strings_but_may_be_absent_as_guidance():
    assert parse(_entry(remedies=[]))[0].remedies == ()
    with pytest.raises(Exception, match="remedies must be a list of non-empty strings"):
        parse(_entry(remedies=["ok", "  "]))
    with pytest.raises(Exception, match="remedies must be a list of non-empty strings"):
        parse(_entry(remedies="fix it"))


def _counter(res):
    return next(p for p in res if p.state and p.state[0] == "iv.plain.Counter.n")


def _box(res):
    return next(p for p in res if p.state and p.state[0] == "iv.plain.Box.items")


def test_actions_confirm_fix_and_dismiss_with_gates():
    res = propose_slices(build_index(IV), root=IV, history_root=None)
    c = _counter(res)
    kinds = [a["action"] for a in c.actions]
    assert kinds[0] == "confirm" and kinds[-1] == "dismiss"
    fixes = [a for a in c.actions if a["action"] == "fix"]
    assert fixes and all(a["from"] in c.meta_patterns for a in fixes)
    # the Counter signal is gated by its sharing question: every fix carries the gate text
    sq = next(q for q in c.sharing_questions)
    assert all(a["gate"] == [sq["question"]] for a in fixes)
    assert all("Guidance, not a verdict" in a["detail"] for a in fixes)
    # the Box cross-context race is ungated: its fixes apply outright
    b = _box(res)
    assert b.sharing_questions == []
    assert [a for a in b.actions if a["action"] == "fix"]
    assert all(a["gate"] is None for a in b.actions if a["action"] == "fix")


def test_no_answers_leaves_every_proposal_open():
    res = propose_slices(build_index(IV), root=IV, history_root=None)
    assert res and all(p.status == "open" and p.closed_by == [] for p in res)


def test_a_not_shared_answer_closes_only_the_proposals_it_gates():
    index = build_index(IV)
    facts = concurrency_facts(index)
    about = {q.id: q.about for q in facts.questions}
    owner = about["Q2"]          # the Counter sharing question's owner
    res = propose_slices(index, root=IV, history_root=None, facts=facts,
                         answers={owner: {"shared": False}})
    c = _counter(res)
    assert c.status == "closed"
    assert [g["id"] for g in c.closed_by] == ["Q2"]
    # the ungated Box proposal and the other gated ones stay open
    assert _box(res).status == "open"
    assert next(p for p in res if p.state[0] == "iv.plain.Claimed.n").status == "open"


def test_a_shared_answer_and_a_lifecycle_only_record_close_nothing():
    index = build_index(IV)
    facts = concurrency_facts(index)
    about = {q.id: q.about for q in facts.questions}
    res = propose_slices(index, root=IV, history_root=None, facts=facts,
                         answers={about["Q2"]: {"shared": True}})
    assert _counter(res).status == "open"
    res = propose_slices(index, root=IV, history_root=None, facts=facts,
                         answers={about["Q2"]: {"lifecycle": "x"}})
    assert _counter(res).status == "open"


def test_answers_never_move_the_ranking():
    index = build_index(IV)
    facts = concurrency_facts(index)
    about = {q.id: q.about for q in facts.questions}
    plain = propose_slices(index, root=IV, history_root=None, facts=facts)
    answered = propose_slices(index, root=IV, history_root=None, facts=facts,
                              answers={o: {"shared": False} for o in set(about.values())})
    assert [(p.id, p.rank, p.score) for p in plain] == [(p.id, p.rank, p.score) for p in answered]


def test_partition_closed_moves_closed_proposals_ranks_kept():
    index = build_index(IV)
    facts = concurrency_facts(index)
    about = {q.id: q.about for q in facts.questions}
    res = propose_slices(index, root=IV, history_root=None, facts=facts,
                         answers={about["Q2"]: {"shared": False}})
    d = partition_closed(res.to_dict(limit=None))
    assert d["closed_by_answers"] and all(p["status"] == "closed" for p in d["closed_by_answers"])
    assert all(p["status"] == "open" for p in d["scored_proposals"])
    assert d["tracks"]["scored"]["closed"] == len(d["closed_by_answers"])
    assert d["tracks"]["scored"]["shown"] == len(d["scored_proposals"])
    # ranks kept: the appendix is presentation only
    assert {p["id"] for p in d["scored_proposals"]} | {p["id"] for p in d["closed_by_answers"]} == \
        {p.id for p in res}
    keep = copy.deepcopy(d)
    keep["closed_by_answers"] = []
    assert [p["rank"] for p in keep["scored_proposals"]] == sorted(p["rank"] for p in keep["scored_proposals"])


def test_partition_closed_with_nothing_closed_adds_nothing():
    res = propose_slices(build_index(IV), root=IV, history_root=None)
    before = res.to_dict(limit=None)
    d = partition_closed(copy.deepcopy(before))
    assert d == before and "closed_by_answers" not in d
