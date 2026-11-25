import json
"""Hotspot diversification of the slice proposer's ranked list (survey/slices.py, "Diversity").

Without it, one connector-pool slice ranked first in every tree of a project's history and took a slot each time,
while the real fixes lay in other subsystems. The order is now re-ranked greedily: each step places
the proposal with the highest ``score_raw * (1 - LAMBDA * overlap)``, overlap measured against what is placed
above it. Fixtures are synthetic and read statically, never run."""

from pathlib import Path

from deixon_engine.index.python import build_index
from deixon_engine.survey import slices as S
from deixon_engine.survey.slices import SliceProposal, choose_slices, diversify, propose_slices, write_proposals

POOL = '''import threading


class Pool:
    def __init__(self):
        self._waiters = []
        self._acquired = set()
        self._t = threading.Thread(target=self._reap)
        self._t.start()

    def acquire(self, x):
        if x not in self._acquired:
            self._acquired.add(x)
            self._waiters.append(x)

    def release(self, x):
        self._acquired.discard(x)
        if self._waiters:
            self._waiters.pop()

    def _reap(self):
        while True:
            self._acquired.clear()
            self._waiters.clear()
'''
SOCK = '''

class Sock:
    def __init__(self):
        self._sent = []
        threading.Thread(target=self._run).start()

    def send(self, x):
        if x not in self._sent:
            print(x)
            self._sent.append(x)

    def _run(self):
        while True:
            self._sent.clear()
'''


def _tree(tmp_path: Path, source: str) -> Path:
    root = tmp_path / "hot"
    (root / "hp").mkdir(parents=True)
    (root / "hp" / "__init__.py").write_text("")
    (root / "hp" / "pool.py").write_text(source)
    return root


def _propose(root):
    res = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    return res, {p.state[0].rsplit(".", 1)[-1]: p for p in res}


def _p(pid, score, state, functions, subsystem):
    return SliceProposal(id=pid, rank=0, score=score, why="", properties=[], state=list(state),
                         functions=list(functions), writers={}, contexts=[], modules=["m"], needs_composition=False,
                         sharing_questions=[], gil="reachable", signals=[], subsystems=[subsystem])


# ----------------------------------------------------------------------------- the re-rank itself

def test_a_distinct_cooler_proposal_moves_above_a_near_duplicate():
    a = _p("sl-a", 10.0, ["m.C._a"], ["m.C.f", "m.C.g"], "m.C")
    b = _p("sl-b", 9.5, ["m.C._b"], ["m.C.f", "m.C.g"], "m.C")        # near-duplicate of a: same code, same class
    d = _p("sl-d", 8.0, ["n.D._x"], ["n.D.h"], "n.D")                  # cooler, another subsystem
    out = diversify([a, b, d])
    assert [p.id for p in out] == ["sl-a", "sl-d", "sl-b"]
    assert (b.score_raw, b.rank_raw) == (9.5, 2) and b.score == round(9.5 * (1 - 0.5 * 2 / 3), 3)
    assert b.diversity.startswith("discounted x0.667 (overlap 0.67, lambda 0.5) for overlap with #1 sl-a")
    assert "functions m.C.f, m.C.g [1.00]" in b.diversity and "subsystem m.C [1.00]" in b.diversity
    assert d.diversity.startswith("moved up from raw rank 3") and d.score == d.score_raw == 8.0
    assert a.diversity == "" and a.score == 10.0


def test_lambda_zero_is_the_raw_order():
    ps = [_p("sl-a", 10.0, ["m.C._a"], ["m.C.f"], "m.C"), _p("sl-b", 9.5, ["m.C._b"], ["m.C.f"], "m.C"),
          _p("sl-d", 8.0, ["n.D._x"], ["n.D.h"], "n.D"), _p("sl-c", 9.5, ["m.C._c"], ["m.C.f"], "m.C")]
    out = diversify(ps, lam=0)
    assert [p.id for p in out] == ["sl-a", "sl-b", "sl-c", "sl-d"]
    assert all(p.score == p.score_raw and p.diversity == "" for p in out)


def test_a_single_hotspot_with_no_alternatives_is_unchanged():
    ps = [_p("sl-a", 10.0, ["m.C._a"], ["m.C.f", "m.C.g"], "m.C"),
          _p("sl-b", 9.0, ["m.C._b"], ["m.C.f", "m.C.g"], "m.C"),
          _p("sl-c", 8.0, ["m.C._c"], ["m.C.f", "m.C.g"], "m.C")]
    out = diversify(ps)
    assert [p.id for p in out] == ["sl-a", "sl-b", "sl-c"]
    assert [p.rank_raw for p in out] == [1, 2, 3]
    assert out[1].score < out[1].score_raw          # discounted, but nothing else to place


# ----------------------------------------------------------------------------- through propose_slices

def test_the_proposer_ranks_the_other_subsystem_second(tmp_path):
    res, by = _propose(_tree(tmp_path, POOL + SOCK))
    acq, wai, sent = by["_acquired"], by["_waiters"], by["_sent"]
    # raw order: the two pool items (equal raw score) above the socket
    assert acq.score_raw == wai.score_raw > sent.score_raw
    assert [p.rank_raw for p in (acq, wai, sent)] == [1, 2, 3]
    assert [p.rank for p in (acq, sent, wai)] == [1, 2, 3]
    assert [p.track_rank for p in (acq, sent, wai)] == [1, 2, 3]
    assert acq.subsystems == wai.subsystems == ["hp.pool.Pool"] and sent.subsystems == ["hp.pool.Sock"]
    assert wai.score < wai.score_raw and "for overlap with #1 " + acq.id in wai.diversity
    assert S.weights()["diversity"]["lambda"] == S.DIVERSITY_LAMBDA == 0.5
    d = res.to_dict()["scored_proposals"][2]
    assert d["id"] == wai.id and d["score_raw"] == wai.score_raw and d["rank_raw"] == 2 and d["diversity"]


def test_companions_stay_together_after_the_re_rank(tmp_path):
    root = _tree(tmp_path, POOL + SOCK)
    res, by = _propose(root)
    write_proposals(root, res)
    acq, wai, sent = by["_acquired"], by["_waiters"], by["_sent"]
    assert acq.rank < sent.rank < wai.rank
    assert "may be chosen as that proposal's companion (one slot)" in wai.diversity
    # the discounted pool item is still chosen with #1 in one slot (the eligible proposals
    # outside the pair, including the socket between them, each need a reason of their own)
    struct_ids = [p["id"] for p in json.loads((root / ".deixon" / "slices" / "proposals.json").read_text())
                  ["structural_proposals"]]
    screen = [{"id": p.id, "verdict": "survivor", "reason": "read it"} for p in res]
    screen += [{"id": i, "verdict": "survivor", "reason": "read it"} for i in struct_ids]
    rest = [{"id": p.id, "reason": "eligible outside this companion pair"}
            for p in res if p.id not in (acq.id, wai.id)]
    rest += [{"id": i, "reason": "structural track: out of scope for this temporal companion check"}
             for i in struct_ids]
    out = choose_slices(root, [acq.id, wai.id], rest, companions=[[acq.id, wai.id]], screened=screen)
    assert out["budget"]["slots"] == 1
    [link] = out["record"]["companion_links"]
    assert link["how"].startswith("share function or writer")
    assert out["record"]["companion_groups"] == [{"members": [acq.id, wai.id], "counted": acq.id, "slots": 1}]


def test_a_single_hotspot_codebase_keeps_its_order(tmp_path):
    res, _ = _propose(_tree(tmp_path, POOL))
    assert len(res) == 2
    assert [p.rank for p in res] == [p.rank_raw for p in res] == [1, 2]
