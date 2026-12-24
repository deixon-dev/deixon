"""The kin counter plus the eligibility ordering fix (0.8.0 D2, §4 item 4).

Eligibility reads the full kin list (``_assign_eligibility`` runs before ``_select_kin``); the
narrowing records its dropped ids in ``kin_dropped_ids`` and appends a "more" signal. Fixtures are
synthetic packages built by ``silence_counters_fixtures``, read statically and never run.
"""

import silence_counters_fixtures as fx
from deixon_engine.survey.slices import KIN_CAP


def test_dropped_kin_are_counted_signalled_and_eligible(tmp_path):
    assert KIN_CAP == 8
    root = fx.bank_tree(tmp_path / "t", 14)
    fx.bank_policy(root)
    res = fx.propose_of(root)
    assert len(res) == 14
    top = res[0]
    assert len(top.discounted_kin) == 8
    by_rank = {p.id: p for p in res}
    dropped = top.kin_dropped_ids
    assert [by_rank[i].rank for i in dropped] == [2, 3, 4, 13, 14]   # rank order, both sides
    below_screen = [i for i in [e["id"] for e in top.discounted_kin] + dropped
                    if by_rank[i].track_rank > 4]
    assert len(below_screen) == 10 > 8
    [more] = [s for s in top.signals if s.kind == "more"]
    assert (more.source, more.detail, more.effect, more.contribution) == (
        "propose_slices",
        "5 more kin not shown (8 of 13 kept); eligibility reads all 13; dropped ids in kin_dropped_ids",
        "hint", 0.0)
    for i in dropped:
        p = by_rank[i]
        assert p.score < 3.0                                   # below the threshold: kinship or nothing
        assert p.eligible and p.eligible_why == f"kin of {top.id} (score {top.score} >= 3.0)"


def test_short_kin_lists_keep_the_old_behavior_exactly(tmp_path):
    root = fx.bank_tree(tmp_path / "t", 3)
    fx.bank_policy(root)
    res = fx.propose_of(root)
    assert [len(p.discounted_kin) for p in res] == [2, 0, 0]
    assert all(p.kin_dropped_ids == [] for p in res)
    assert not [s for p in res for s in p.signals if s.kind == "more"]
    reps = {p.id for p in res if p.score >= 3.0}            # the narrowed-list exemption, as before
    for p in res:
        assert p.eligible == (p.id in reps or
                              any(p.id in {k["id"] for k in q.discounted_kin} for q in res
                                  if q.id in reps))
