"""Discounted-kin pointers (survey/slices.py, "Diversity").

The diversity discount hides below-screen kin from the ranked list; each proposal now points at
the kin below it whose discount it contributed to, so an agent viewing a top proposal can find
them (and choose them as companions, one slot). Recording is append-only: it never moves the
order or the scores. Fixtures are synthetic and read statically, never run."""

from deixon_engine.survey.slices import KIN_CAP, SliceProposal, _select_kin, diversify


def _p(pid, score, state, functions, subsystem):
    return SliceProposal(id=pid, rank=0, score=score, why="", properties=[], state=list(state),
                         functions=list(functions), writers={}, contexts=[], modules=["m"], needs_composition=False,
                         sharing_questions=[], gil="reachable", signals=[], subsystems=[subsystem])


def test_diversify_records_kin_without_moving_order_or_scores():
    a = _p("sl-a", 10.0, ["m.C._a"], ["m.C.f", "m.C.g"], "m.C")
    b = _p("sl-b", 9.5, ["m.C._b"], ["m.C.f", "m.C.g"], "m.C")        # near-duplicate of a
    d = _p("sl-d", 8.0, ["n.D._x"], ["n.D.h"], "n.D")                  # cooler, another subsystem
    out = diversify([a, b, d])
    assert [p.id for p in out] == ["sl-a", "sl-d", "sl-b"]
    assert b.score == round(9.5 * (1 - 0.5 * 2 / 3), 3) and d.score == d.score_raw == 8.0
    [kin] = a.discounted_kin
    assert kin["id"] == "sl-b" and kin["rank"] == 3
    assert kin["shared"] == {"state": [], "functions": ["m.C.f", "m.C.g"], "subsystems": ["m.C"]}
    assert d.discounted_kin == [] and b.discounted_kin == []   # nothing placed below them shares back up


def test_diversify_attributes_each_shared_item_to_its_first_holder():
    a = _p("sl-a", 10.0, ["m.C._a"], ["m.C.f"], "m.C")
    b = _p("sl-b", 9.0, ["m.C._b"], ["m.C.f", "m.C.g"], "m.C")
    c = _p("sl-c", 8.0, ["m.C._c"], ["m.C.g", "m.C.h"], "m.C")
    diversify([a, b, c])
    assert [e["id"] for e in a.discounted_kin] == ["sl-b", "sl-c"]            # f, then the class, first held by a
    assert a.discounted_kin[0]["shared"]["functions"] == ["m.C.f"]
    assert a.discounted_kin[1]["shared"] == {"state": [], "functions": [], "subsystems": ["m.C"]}
    assert [e["id"] for e in b.discounted_kin] == ["sl-c"]                    # g first held by b
    assert b.discounted_kin[0]["shared"]["functions"] == ["m.C.g"]


def _tracked(pid, rank, track_rank):
    p = _p(pid, 1.0, ["m.C._x"], ["m.C.f"], "m.C")
    p.rank, p.track, p.track_rank = rank, "scored", track_rank
    return p


def test_select_kin_prefers_below_screen_kin_and_attaches_track_rank():
    assert KIN_CAP == 8
    top = _tracked("sl-top", 1, 1)
    kin_ids = [f"sl-k{i:02d}" for i in range(10)]
    for i, kid in enumerate(kin_ids):
        top.discounted_kin.append({"id": kid, "rank": 2 + i,
                                   "shared": {"state": [], "functions": ["m.C.f"], "subsystems": []}})
    others = [_tracked(kid, 2 + i, tr) for i, (kid, tr) in
              enumerate(zip(kin_ids, [2, 3, 4, 51, 52, 53, 5, 6, 54, 55]))]
    _select_kin([top] + others, 50)
    kept = [e["id"] for e in top.discounted_kin]
    assert len(kept) == 8
    for kid, tr in (("sl-k03", 51), ("sl-k04", 52), ("sl-k05", 53), ("sl-k08", 54), ("sl-k09", 55)):
        assert kid in kept                                             # every below-screen kin survives the cap
    by_id = {e["id"]: e for e in top.discounted_kin}
    assert by_id["sl-k03"]["track_rank"] == 51 and by_id["sl-k00"]["track_rank"] == 2
    assert [e["rank"] for e in top.discounted_kin] == sorted(e["rank"] for e in top.discounted_kin)


def test_select_kin_with_screen_disabled_keeps_the_nearest():
    top = _tracked("sl-top", 1, 1)
    for i in range(10):
        top.discounted_kin.append({"id": f"sl-k{i:02d}", "rank": 2 + i,
                                   "shared": {"state": [], "functions": [], "subsystems": ["m.C"]}})
    others = [_tracked(f"sl-k{i:02d}", 2 + i, 2 + i) for i in range(10)]
    _select_kin([top] + others, 0)
    assert [e["id"] for e in top.discounted_kin] == [f"sl-k{i:02d}" for i in range(8)]


def test_select_kin_leaves_short_lists_whole(tmp_path):
    from pathlib import Path

    from deixon_engine.index.python import build_index
    from deixon_engine.survey.slices import propose_slices

    pool = ('import threading\n\n\nclass Pool:\n    def __init__(self):\n        self._waiters = []\n'
            '        self._acquired = set()\n        self._t = threading.Thread(target=self._reap)\n'
            '        self._t.start()\n    def acquire(self, x):\n        self._acquired.add(x)\n'
            '        self._waiters.append(x)\n    def release(self, x):\n        self._acquired.discard(x)\n'
            '        self._waiters.pop()\n    def _reap(self):\n        while True:\n'
            '            self._acquired.clear()\n            self._waiters.clear()\n')
    root = tmp_path / "hot"
    (root / "hp").mkdir(parents=True)
    (root / "hp" / "__init__.py").write_text("")
    (root / "hp" / "pool.py").write_text(pool)
    res = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    assert [p.rank for p in res] == [1, 2]                        # order untouched by the bookkeeping
    [kin] = res[0].discounted_kin
    assert kin["id"] == res[1].id and kin["rank"] == 2 and kin["track_rank"] == 2
    assert kin["shared"]["functions"] and res[1].discounted_kin == []
    d = res.to_dict()["scored_proposals"][0]
    assert d["discounted_kin"][0]["id"] == res[1].id
