"""The lock-order cycle blowup as a regression test (in-suite).

2.6M uncapped lock-order cycles on a large Java tree once stacked gigabytes
and crashed the host. The cap (``MAX_PER_START``) is unit-tested; this proves
the bound holds end to end through the real pipeline: a lock-dense Java tree
extracts, builds patterns, and proposes with bounded output instead of
enumerating every simple cycle.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.java_patterns import MAX_PER_START
from deixon_engine.index.java import JAR, java_inputs

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

N_LOCKS = 12


def _tree(root: Path) -> Path:
    pkg = root / "src" / "main" / "java" / "load"
    pkg.mkdir(parents=True)
    fields = "\n".join(f"    private final Object a{i} = new Object();" for i in range(N_LOCKS))
    methods = []
    for i in range(N_LOCKS):
        for j in range(N_LOCKS):
            if i != j:
                methods.append("    public void m%d_%d() {\n        synchronized (a%d) {\n"
                               "            synchronized (a%d) { touch(); }\n        }\n    }" % (i, j, i, j))
    body = "\n".join(methods)
    (pkg / "Dense.java").write_text(
        f"package load;\n\npublic class Dense {{\n{fields}\n\n    private int x;\n    private void touch() {{ x++; }}\n\n{body}\n}}\n")
    return root


def test_dense_lock_orders_stay_capped_end_to_end(tmp_path):
    from deixon_engine.facts import java_patterns as jp
    root = _tree(tmp_path / "dense")
    inp = java_inputs(root)
    cycles = [p for p in inp.patterns if p.kind == "lock-order-cycle"]
    # uncapped, K12 holds P(12,2)+P(12,3)+P(12,4) = 13,332 simple cycles of length 2-4
    assert len(cycles) <= N_LOCKS * MAX_PER_START, len(cycles)
    assert any(f"kept the {MAX_PER_START} shortest" in p.evidence for p in cycles)


def test_propose_completes_on_the_dense_tree(tmp_path):
    from deixon_engine.survey.slices import propose_slices
    root = _tree(tmp_path / "dense")
    inp = java_inputs(root)
    res = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                         census_risk=inp.census_risk, root=str(root))
    assert res.to_dict()["scored_proposals"] != []
