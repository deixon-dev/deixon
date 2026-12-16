"""Every TLC run is deterministic, so a counterexample and the confirmation id built from it repeat.

Found when two back-to-back confirmations of the same liveness cfg (ConnWaiters_progress)
gave different schedules, ids and, for some, verdicts (uncertain vs confirmed). The engine already ran TLC with one
worker and a fresh metadir; the remaining cause was TLC's fingerprint polynomial (``-fp``), which it picks at random
on every run. Single-worker BFS makes a safety trace independent of it, but the liveness checker's search for a
violating cycle is not: the lasso it reports changed with the polynomial. Every command line the engine builds now
carries ``-workers 1 -fp 0 -seed 0`` (``checker.tlc.DETERMINISM``).

The equality cases run each TLC invocation in a fresh Python interpreter under its own ``PYTHONHASHSEED``, so a
hash-order leak in the Python half of the confirmation id is visible and not hidden by reusing one process."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import write_tla
from deixon_engine.checker import graph as graph_mod
from deixon_engine.checker import tlc as tlc_mod
from deixon_engine.checker.process import ProcessResult
from deixon_engine.errors import SpecError

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "deixon_engine"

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

RUN_TLC_IN_A_PROCESS = """\
import json, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1])
from deixon_engine.checker.tlc import run_tlc
run = run_tlc(sys.argv[2], sys.argv[3], timeout=120)
trace = [[s.index, s.action, list(s.args), sorted(s.values.items())] for s in run.trace]
print(json.dumps({"outcome": run.outcome, "violated": run.violated, "trace": trace,
                  "back_to_state": run.back_to_state,
                  "pinned": "with fp 0 and seed 0" in run.raw.stdout}, sort_keys=True))
"""

GRAPH_IN_A_PROCESS = """\
import json, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1])
from deixon_engine.checker import graph as graph_mod
g = graph_mod.state_graph(sys.argv[2], sys.argv[3], timeout=120)
print(json.dumps({"text": g.text, "initial": g.initial, "edges": g.edges}, sort_keys=True))
"""


CONFIRM_IN_A_PROCESS = """\
import json, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1])
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
root = sys.argv[2]; d = root + "/confapp/.deixon/"
run = run_tlc(d + "Counter.tla", d + "Counter.cfg", timeout=120)
index = build_index(root)
c = confirm_counterexample(index, run, d + "Counter.tla", d + "Counter.cfg", runtime="cpython-gil",
                           answers={"confapp.counters.Counter": {"shared": True}},
                           facts=concurrency_facts(index))
trace = [[s.index, s.action, list(s.args), sorted(s.values.items())] for s in run.trace]
print(json.dumps({"outcome": run.outcome, "violated": run.violated, "trace": trace,
                  "back_to_state": run.back_to_state, "id": c.id, "verdict": c.verdict,
                  "schedule": c.schedule}, sort_keys=True))
"""


def _python_env(seed: int) -> dict:
    return {**os.environ, "PYTHONHASHSEED": str(seed),
            "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT / "shims" / "python")])}


def _in_a_process(script: str, args: list[str], seed: int) -> dict:
    env = _python_env(seed)
    run = subprocess.run([sys.executable, "-B", "-c", script, *args], capture_output=True, text=True,
                         env=env, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def _trace(record: dict):
    return [(s[0], s[1], tuple(s[2]), tuple(tuple(kv) for kv in s[3])) for s in record["trace"]], \
        record["back_to_state"]


def test_a_liveness_counterexample_is_the_same_on_every_run(tmp_path):
    m, c = write_tla(tmp_path, "Lasso", LASSO, LASSO_CFG)
    runs = [_in_a_process(RUN_TLC_IN_A_PROCESS, [str(ROOT / "src"), str(m), str(c)], seed)
            for seed in range(6)]
    assert {r["outcome"] for r in runs} == {"property"} and {r["violated"] for r in runs} == {"Settles"}
    assert all(r["trace"] for r in runs)
    first = _trace(runs[0])
    assert all(_trace(r) == first for r in runs[1:]), [len(r["trace"]) for r in runs]
    assert runs[0]["pinned"]


def test_the_state_graph_names_its_states_the_same_on_every_run(tmp_path):
    """The dot dump names each state by its fingerprint: with a random polynomial the names changed per run."""
    m, c = write_tla(tmp_path, "Lasso", LASSO, LASSO_CFG)
    first = _in_a_process(GRAPH_IN_A_PROCESS, [str(ROOT / "src"), str(m), str(c)], 0)
    second = _in_a_process(GRAPH_IN_A_PROCESS, [str(ROOT / "src"), str(m), str(c)], 1)
    assert first["text"] and first["initial"] and first["edges"], "the fixture produced no state graph"
    assert first == second



def test_the_confirmation_id_and_trace_are_the_same_in_two_processes_with_two_seeds(tmp_path):
    """The temporal confirmation (trace, violated property, schedule, id) repeats across fresh interpreters
    under different PYTHONHASHSEEDs: the whole counterexample is deterministic, not only TLC's output."""
    root = tmp_path / "confapp"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "confirm" / "confapp", root)
    runs = [_in_a_process(CONFIRM_IN_A_PROCESS, [str(ROOT / "src"), str(root)], seed) for seed in (0, 1)]
    assert {r["outcome"] for r in runs} == {"invariant"}
    assert {r["violated"] for r in runs} == {"NoLostUpdate"}
    assert {r["verdict"] for r in runs} == {"confirmed"}
    assert all(r["trace"] and r["id"] for r in runs)
    assert runs[0]["schedule"] == [["a", "read"], ["b", "read"], ["a", "write"], ["b", "write"]]
    assert _trace(runs[0]) == _trace(runs[1])
    assert runs[0]["id"] == runs[1]["id"]
    assert runs[0]["schedule"] == runs[1]["schedule"]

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
