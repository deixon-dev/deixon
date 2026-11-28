"""checker/graph: the state-graph builder keeps the cfg's symmetry set, and refuses
dumps too large to parse instead of hanging the caller.

An agent-written spec with 4 bookings under Permutations(Bk) shows why: so plain TLC finishes in 17s while the graph dump
without symmetry is 4.5 GB — and the 300s timeout covers only the TLC subprocess, not
the pure-Python parse, so export_scenarios (hence every snapshot and refine_done) hung.
"""

from pathlib import Path

import pytest

from deixon_engine.checker.graph import state_graph
from deixon_engine.errors import SpecError
from deixon_engine.refine.scenarios import export_scenarios

FIX = Path(__file__).resolve().parent / "fixtures" / "graph_sym"

TINY_TLA = """---- MODULE SymTiny ----
EXTENDS Integers, FiniteSets, TLC
CONSTANT S
VARIABLE up
Init == up = {}
Toggle(s) == IF s \\in up THEN up' = up \\ {s} ELSE up' = up \\cup {s}
Next == \\E s \\in S : Toggle(s)
Spec == Init /\\ [][Next]_up
Sym == Permutations(S)
====
"""

TINY_CFG = """SPECIFICATION Spec
CONSTANTS S = {s1, s2, s3}
SYMMETRY Sym
"""


@pytest.fixture(scope="module")
def tiny():
    import tempfile
    with tempfile.TemporaryDirectory(prefix="dxe-test-sym-") as d:
        (Path(d) / "SymTiny.tla").write_text(TINY_TLA)
        (Path(d) / "SymTiny.cfg").write_text(TINY_CFG)
        yield Path(d)


def test_graph_uses_quotient_under_symmetry(tiny):
    g = state_graph(tiny / "SymTiny.tla", tiny / "SymTiny.cfg", timeout=120)
    # 2^3 = 8 concrete states, but only |up| = 0..3 under full permutation.
    assert len(g.states) == 4


def test_oversized_dump_refuses_fast(tiny):
    with pytest.raises(SpecError, match="too large to parse"):
        state_graph(tiny / "SymTiny.tla", tiny / "SymTiny.cfg", timeout=120,
                    max_dot_bytes=10)


def test_sched1_spec_exports():
    # The voiding spec: 207 MB quotient dump, ~30s end to end. Without symmetry
    # this is a 4.5 GB dump whose parse never finishes.
    g = state_graph(FIX / "Scheduler.tla", FIX / "Scheduler.cfg", timeout=300)
    assert len(g.states) > 1000
    sc = export_scenarios(FIX / "Scheduler.tla", FIX / "Scheduler.cfg")
    assert len(sc) > 0
    assert all(s.when for s in sc)
