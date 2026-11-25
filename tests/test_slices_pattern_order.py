"""On a Java tree the pattern track is ordered by each pattern kind's
screen record, then by score; a kind with no record takes the pooled base rate; a Python tree keeps the score
order; ``rank`` and the scored track never move."""

from __future__ import annotations

import shutil
from types import SimpleNamespace

import pytest

from deixon_engine.index.patterns import Pattern
from deixon_engine.survey import slices as S


def _p(rank: int, *kinds: str, track: str = "pattern"):
    sig = [SimpleNamespace(kind="pattern", source=f"bug_patterns {k} at a.java:1") for k in kinds]
    return SimpleNamespace(rank=rank, track=track, track_rank=rank, signals=sig)


def test_the_priors_are_the_run_33_screen_record():
    assert S.KIND_SCREEN["java"] == {"partial-update-on-throw": (31, 45), "lock-order-cycle": (25, 231),
                                     "split-critical-section": (1, 24)}
    assert S.KIND_BASE["java"] == (375, 1345)
    assert round(S._kind_prior(_p(1, "partial-update-on-throw"), "java"), 3) == 0.681
    assert round(S._kind_prior(_p(1, "lock-order-cycle"), "java"), 3) == 0.112
    assert round(S._kind_prior(_p(1, "argument-reread"), "java"), 3) == 0.279          # no record: the base rate
    assert round(S._kind_prior(_p(1, "lock-order-cycle", "partial-update-on-throw"), "java"), 3) == 0.681   # best kind


def test_a_java_track_is_ordered_by_prior_then_rank():
    ps = [_p(1, "lock-order-cycle"), _p(2, "lock-order-cycle"), _p(3, "argument-reread"),
          _p(4, "split-critical-section"), _p(5, "partial-update-on-throw"), _p(6, "partial-update-on-throw")]
    other = _p(7, track="scored")
    S._order_pattern_track(ps + [other], "java")
    assert [p.track_rank for p in ps] == [4, 5, 3, 6, 1, 2]
    assert [p.rank for p in ps] == [1, 2, 3, 4, 5, 6] and other.track_rank == 7


def test_a_python_track_keeps_the_score_order():
    ps = [_p(1, "lock-order-cycle"), _p(2, "partial-update-on-throw")]
    S._order_pattern_track(ps, "python")
    assert [p.track_rank for p in ps] == [1, 2]


SRC = """package u;

public class A {
    int x;
    int y;

    public synchronized void f() {
        x = 1;
    }

    public synchronized void g() {
        y = 1;
    }
}
"""


def _patterns(prefix: str, file: str):
    return [Pattern("lock-order-cycle", f"{prefix}.A.f", file, 8, f"{prefix}.A.x", "deadlock freedom", "cycle one"),
            Pattern("lock-order-cycle", f"{prefix}.A.f", file, 8, f"{prefix}.A.x", "deadlock freedom", "cycle two"),
            Pattern("partial-update-on-throw", f"{prefix}.A.g", file, 12, f"{prefix}.A.y", "lost update", "half")]


@pytest.mark.skipif(shutil.which("java") is None or not __import__("deixon_engine.index.java", fromlist=["JAR"]).JAR.exists(),
                    reason="needs java and the Java extractor jar")
def test_propose_slices_orders_and_lists_a_java_pattern_track(tmp_path):
    from deixon_engine.index.java import java_inputs
    (tmp_path / "src/main/java/u").mkdir(parents=True)
    (tmp_path / "src/main/java/u/A.java").write_text(SRC)
    i = java_inputs(tmp_path)
    pats = _patterns("u", "src/main/java/u/A.java")
    props = S.propose_slices(i.index, root=tmp_path, facts=i.facts, patterns=lambda ix: pats,
                             census_risk=i.census_risk, history_root=None)
    loc = next(p for p in props if "u.A.x" in p.state)
    pu = next(p for p in props if "u.A.y" in p.state)
    assert loc.score > pu.score and loc.rank < pu.rank                    # the score order is unchanged
    assert (pu.track_rank, loc.track_rank) == (1, 2)                      # the track follows the kinds' record
    listed = [p["id"] for p in props.to_dict()["pattern_proposals"]]
    assert listed.index(pu.id) < listed.index(loc.id)


def test_propose_slices_keeps_a_python_pattern_track_in_score_order(tmp_path):
    from deixon_engine.index.python import build_index
    (tmp_path / "m.py").write_text("class A:\n    def f(self):\n        self.x = 1\n\n    def g(self):\n        self.y = 1\n")
    pats = [Pattern("lock-order-cycle", "m.A.f", "m.py", 3, "m.A.x", "deadlock freedom", "cycle one"),
            Pattern("lock-order-cycle", "m.A.f", "m.py", 3, "m.A.x", "deadlock freedom", "cycle two"),
            Pattern("partial-update-on-throw", "m.A.g", "m.py", 6, "m.A.y", "lost update", "half")]
    props = S.propose_slices(build_index(tmp_path), root=tmp_path, patterns=lambda ix: pats, history_root=None)
    loc = next(p for p in props if "m.A.x" in p.state)
    pu = next(p for p in props if "m.A.y" in p.state)
    assert loc.rank < pu.rank and loc.track_rank < pu.track_rank
