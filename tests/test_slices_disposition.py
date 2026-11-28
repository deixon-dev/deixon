"""Two-list disposition: fix priority and eval priority over the frozen evidence rank.

Every proposal carries a heuristic-v0 ``depth_value`` (uncertainty x stakes /
cost), a ``disposition`` (fix | screen | eval | closed), and ``fix_rank`` /
``eval_rank`` advisory orderings. The evidence ``rank`` is untouched and the
choose bar still reads it; the tool's ``view`` only re-sorts the returned
lists. Weights are v0 (tuned against measured depth outcomes later); these
tests pin the mechanics, not the constants' exact values.
"""

import pytest

from deixon_engine.mcp.server import build_server
from deixon_engine.survey.slices import SliceProposal, _assign_disposition, propose_slices
from deixon_engine.index.python import build_index

IV = "tests/fixtures/slices/intent"


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _p(pid, *, score=3.0, track="race", track_rank=1, gil="reachable", floor=False,
       comp=False, writers=("w",), contexts=("caller",), questions=(), status="open"):
    return SliceProposal(
        id=pid, rank=0, score=score, why="", properties=[], state=[pid], functions=[],
        writers={"s": list(writers)}, contexts=list(contexts), track=track, track_rank=track_rank,
        gil=gil, floor=floor, needs_composition=comp, modules=[], signals=[],
        sharing_questions=[{"id": q, "question": q} for q in questions], status=status)


def _run(props, answers=None, owner_of=None):
    _assign_disposition(props, answers, owner_of or {})
    return {p.id: p for p in props}


def test_unknown_gil_open_questions_and_floor_raise_depth_value():
    base = _p("b", track_rank=1)
    unc = _p("u", track_rank=1, gil="unknown")
    qs = _p("q", track_rank=1, questions=("Q1", "Q2"))
    fl = _p("f", track_rank=1, floor=True)
    d = _run([base, unc, qs, fl])
    assert d["u"].depth_value > d["b"].depth_value
    assert d["q"].depth_value > d["b"].depth_value
    assert d["f"].depth_value > d["b"].depth_value


def test_open_questions_cap_and_cost_denominator():
    three = _p("t", track_rank=1, questions=("Q1", "Q2", "Q3"))
    four = _p("f", track_rank=1, questions=("Q1", "Q2", "Q3", "Q4"))
    comp = _p("c", track_rank=1, questions=("Q1",), comp=True)
    plain = _p("p", track_rank=1, questions=("Q1",))
    d = _run([three, four, comp, plain])
    assert d["f"].depth_value == d["t"].depth_value      # the cap binds at three questions
    assert d["c"].depth_value < d["p"].depth_value        # composition costs more per slot


def test_top_half_counts_double_and_floor_is_screen_only():
    # eight-strong track: ranks 1-4 top half, ranks 7-8 bottom quartile
    props = [_p(f"p{i}", score=9.0 - i, track_rank=i,
                questions=() if i % 2 else ("Q1",)) for i in range(1, 9)]
    d = _run(props)
    top = _p("top", score=5.0, track_rank=1, questions=("Q1",))
    bot = _p("bot", score=5.0, track_rank=6, questions=("Q1",))
    e = _run([top, bot])
    assert e["top"].depth_value == pytest.approx(2 * e["bot"].depth_value, abs=0.002)
    assert [d[f"p{i}"].disposition for i in (7, 8)] == ["screen", "screen"]
    assert d["p1"].disposition == "fix"      # top half, ungated
    assert d["p2"].disposition == "eval"     # top half, gated and open


def test_a_settled_yes_gate_promotes_to_fix_and_no_gates_close_by_status():
    props = [_p("g", score=5.0, track_rank=1, questions=("Q1",)),
             _p("c", score=5.0, track_rank=2, questions=("Q1",), status="closed")]
    d = _run(props, answers={"o": {"shared": True}}, owner_of={"Q1": "o"})
    assert d["g"].disposition == "fix"       # the finding is real: fix it
    assert d["c"].disposition == "closed"
    assert d["c"].depth_value == 0           # settled-against questions add no uncertainty


def test_small_tracks_have_no_floor():
    d = _run([_p(f"p{i}", score=4.0 - i, track_rank=i) for i in range(1, 4)])
    assert [d[f"p{i}"].disposition for i in range(1, 4)] == ["fix", "fix", "eval"]


def test_fix_rank_actionable_first_eval_rank_depth_value_first():
    a = _p("strong-open", score=6.0, track_rank=2, questions=("Q1",))
    b = _p("strong-shut", score=5.0, track_rank=1, questions=())
    c = _p("weak-open", score=1.0, track_rank=6, gil="unknown",
           questions=("Q1", "Q2", "Q3"))
    d = _p("mid", score=4.0, track_rank=3, questions=())
    e = _p("low", score=3.0, track_rank=4, questions=())
    f = _p("lower", score=2.0, track_rank=5, questions=())
    r = _run([a, b, c, d, e, f])
    assert [p.disposition for p in (a, b, c)] == ["eval", "fix", "screen"]
    assert [p.id for p in sorted(r.values(), key=lambda p: p.fix_rank)] == \
        ["strong-shut", "mid", "strong-open", "low", "lower", "weak-open"]
    assert [p.id for p in sorted(r.values(), key=lambda p: p.eval_rank)] == \
        ["strong-open", "strong-shut", "mid", "low", "lower", "weak-open"]


def test_ranks_are_permutations_and_evidence_rank_is_by_score():
    res = propose_slices(build_index(IV), root=IV, history_root=None)
    assert [p.rank for p in res] == list(range(1, len(res) + 1))
    assert [p.score for p in res] == sorted((p.score for p in res), reverse=True)
    assert sorted(p.fix_rank for p in res) == list(range(1, len(res) + 1))
    assert sorted(p.eval_rank for p in res) == list(range(1, len(res) + 1))
    assert all(p.disposition in ("fix", "screen", "eval", "closed") for p in res)
    # bottom quartile of the 10-strong race track is screen-only
    assert [p.disposition for p in res if p.track_rank in (8, 9, 10)] == \
        ["screen", "screen", "screen"]


def test_unknown_view_is_refused():
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import _check_view
    with pytest.raises(Refusal, match="unknown view 'bogus'"):
        _check_view("bogus")
    assert _check_view("eval") == "eval"


def test_view_sorts_without_moving_ranks(tmp_path):
    # the intent fixture, copied so the tool can write beside it
    import shutil
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "iv"
    shutil.copytree(IV, root)
    note_stateless(str(root), "disposition tests run outside a run")
    ev = _tool("propose_slices")(root=str(root), limit=None, view="eval")
    fx = _tool("propose_slices")(root=str(root), limit=None, view="fix")
    assert [p["eval_rank"] for p in ev["scored_proposals"]] == \
        sorted(p["eval_rank"] for p in ev["scored_proposals"])
    assert [p["fix_rank"] for p in fx["scored_proposals"]] == \
        sorted(p["fix_rank"] for p in fx["scored_proposals"])
    assert {p["id"] for p in ev["scored_proposals"]} == {p["id"] for p in fx["scored_proposals"]}
    assert all(p["rank"] for p in ev["scored_proposals"])     # ranks kept in every view
