"""Every TLC run is deterministic, so a counterexample and the confirmation id built from it repeat.

Found when two back-to-back confirmations of the same liveness cfg (ConnWaiters_progress)
gave different schedules, ids and, for some, verdicts (uncertain vs confirmed). The engine already ran TLC with one
worker and a fresh metadir; the remaining cause was TLC's fingerprint polynomial (``-fp``), which it picks at random
on every run. Single-worker BFS makes a safety trace independent of it, but the liveness checker's search for a
violating cycle is not: the lasso it reports changed with the polynomial. Every command line the engine builds now
carries ``-workers 1 -fp 0 -seed 0`` (``checker.tlc.DETERMINISM``)."""

from pathlib import Path

import pytest

from conftest import write_tla
from deixon_engine.checker import graph as graph_mod
from deixon_engine.checker import tlc as tlc_mod
from deixon_engine.checker.process import ProcessResult
from deixon_engine.errors import SpecError

SRC = Path(__file__).resolve().parents[1] / "src" / "deixon_engine"

# a fair spec that never settles: many cycles violate the property, and which lasso TLC reports depends on the
# fingerprint polynomial (measured: -fp 0..10, 50, 100 gave 7 distinct traces)
LASSO = """---- MODULE Lasso ----
EXTENDS Naturals
VARIABLES x, y
vars == <<x, y>>
Init == x = 0 /\\ y = 0
StepX == x' = (x + 1) % 4 /\\ UNCHANGED y
StepY == y' = (y + 1) % 3 /\\ UNCHANGED x
Jump == x' = (x + 2) % 4 /\\ y' = (y + 2) % 3
Next == StepX \\/ StepY \\/ Jump
Spec == Init /\\ [][Next]_vars /\\ WF_vars(Next)
Settles == <>[](x = 0 /\\ y = 0)
====
"""
LASSO_CFG = "SPECIFICATION Spec\nPROPERTY Settles\n"


def _trace(run):
    return [(s.index, s.action, s.args, tuple(sorted(s.values.items()))) for s in run.trace], run.back_to_state


def test_a_liveness_counterexample_is_the_same_on_every_run(tmp_path):
    m, c = write_tla(tmp_path, "Lasso", LASSO, LASSO_CFG)
    runs = [tlc_mod.run_tlc(m, c, timeout=120) for _ in range(6)]
    assert {r.outcome for r in runs} == {"property"} and {r.violated for r in runs} == {"Settles"}
    assert all(r.trace for r in runs)
    first = _trace(runs[0])
    assert all(_trace(r) == first for r in runs[1:]), [len(r.trace) for r in runs]
    assert "with fp 0 and seed 0" in runs[0].raw.stdout


def test_the_state_graph_names_its_states_the_same_on_every_run(tmp_path):
    """The dot dump names each state by its fingerprint: with a random polynomial the names changed per run."""
    m, c = write_tla(tmp_path, "Lasso", LASSO, LASSO_CFG)
    g1, g2 = graph_mod.state_graph(m, c, timeout=120), graph_mod.state_graph(m, c, timeout=120)
    assert g1.text == g2.text and g1.initial == g2.initial and g1.edges == g2.edges


def _capture(monkeypatch):
    cmds = []

    def fake_run(cmd, *, timeout, cwd=None):
        cmds.append(list(cmd))
        return ProcessResult(0, "", "", False, 0.0)
    monkeypatch.setattr(tlc_mod, "run", fake_run)
    monkeypatch.setattr(graph_mod, "run", fake_run)
    return cmds


def _assert_deterministic(cmd):
    assert "tlc2.TLC" in cmd
    opts = cmd[cmd.index("tlc2.TLC") + 1:]
    pairs = {opts[i]: opts[i + 1] for i in range(len(opts) - 1) if opts[i].startswith("-")}
    assert pairs.get("-workers") == "1", cmd
    assert pairs.get("-fp") == "0", cmd
    assert pairs.get("-seed") == "0", cmd
    assert "-metadir" in pairs, cmd


def test_every_tlc_command_line_carries_the_determinism_options(tmp_path, monkeypatch):
    m, c = write_tla(tmp_path, "Lasso", LASSO, LASSO_CFG)
    cmds = _capture(monkeypatch)
    tlc_mod.run_tlc(m, c, timeout=60)
    tlc_mod.run_tlc(m, c, timeout=60, deadlock=False, library=[tmp_path])
    with pytest.raises(SpecError):                      # the fake run writes no dot file
        graph_mod.state_graph(m, c, timeout=60)
    assert len(cmds) == 3
    for cmd in cmds:
        _assert_deterministic(cmd)
    # a fresh metadir per run: no state carried from one run to the next
    metas = [cmd[cmd.index("-metadir") + 1] for cmd in cmds[:2]]
    assert metas[0] != metas[1]


def test_no_other_module_builds_a_tlc_command_line():
    """Every TLC run goes through run_tlc or state_graph, the two builders the test above checks."""
    builders = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*.py") if "tlc2.TLC" in p.read_text())
    assert builders == ["checker/graph.py", "checker/tlc.py"]
    for name in builders:
        text = (SRC / name).read_text()
        assert text.count('"tlc2.TLC"') == 1 and '"tlc2.TLC",\n               *DETERMINISM' in text, name
