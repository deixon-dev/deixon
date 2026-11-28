"""Six small Java fixes to messages and tags. Fixtures are
written here: a Java tree with a ``synchronized (mutex)`` block and an unlocked writer, read statically."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.lints.tla import lint_variable_kinds
from deixon_engine.mcp.server import _question_table, build_server, resolve_question_fast
from deixon_engine.queries import JavaQueries
from deixon_engine.repro import _confirmation_kind
from deixon_engine.tla.cfg import TlcConfig
from deixon_engine.tla.text import read_module

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")

GATE = """package org.example.gate;

public class Gate {
    private final Object mutex = new Object();
    int n;
    int last;

    public void inc() {
        synchronized (mutex) {
            int v = n;
            n = v + 1;
            last = v;
        }
    }

    public void force() {
        n = 5;
    }
}
"""

SPEC = r"""---- MODULE GateHold ----
EXTENDS Integers

VARIABLES
    \* @code org.example.gate.Gate.n
    n,
    \* @code monitor:org.example.gate.Gate.mutex
    owner,
    \* @ghost
    seen,
    pc

vars == <<n, owner, seen, pc>>

Init == n = 0 /\ owner = "none" /\ seen = 0 /\ pc = [t \in {"i", "f"} |-> "start"]

\* @code org.example.gate.Gate.inc
\* @at src/main/java/org/example/gate/Gate.java: synchronized (mutex) { within Gate.inc
Lock == pc["i"] = "start" /\ owner = "none" /\ owner' = "i" /\ pc' = [pc EXCEPT !["i"] = "read"] /\ UNCHANGED <<n, seen>>

\* @code org.example.gate.Gate.inc
\* @at src/main/java/org/example/gate/Gate.java: int v = n; within Gate.inc
Read == pc["i"] = "read" /\ seen' = n /\ pc' = [pc EXCEPT !["i"] = "write"] /\ UNCHANGED <<n, owner>>

\* @code org.example.gate.Gate.inc
\* @at src/main/java/org/example/gate/Gate.java: n = v + 1; within Gate.inc
Write == pc["i"] = "write" /\ n' = seen + 1 /\ pc' = [pc EXCEPT !["i"] = "unlock"] /\ UNCHANGED <<owner, seen>>

\* @code org.example.gate.Gate.inc
\* @at src/main/java/org/example/gate/Gate.java: last = v; within Gate.inc
Unlock == pc["i"] = "unlock" /\ owner' = "none" /\ pc' = [pc EXCEPT !["i"] = "done"] /\ UNCHANGED <<n, seen>>

\* @code org.example.gate.Gate.force
\* @at src/main/java/org/example/gate/Gate.java: n = 5; within Gate.force
Force == pc["f"] = "start" /\ n' = 5 /\ pc' = [pc EXCEPT !["f"] = "done"] /\ UNCHANGED <<owner, seen>>

Done == (\A t \in {"i", "f"} : pc[t] = "done") /\ UNCHANGED vars

Next == Lock \/ Read \/ Write \/ Unlock \/ Force \/ Done

Spec == Init /\ [][Next]_vars

\* The force is never lost under the increment.
Forced == pc["f"] = "done" /\ pc["i"] = "done" => n >= 5
====
"""


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path_factory.mktemp("tx1") / "gate"
    src = root / "src" / "main" / "java" / "org" / "example" / "gate"
    src.mkdir(parents=True)
    (src / "Gate.java").write_text(GATE)
    note_stateless(str(root), "text-fix tests run outside a run")
    return root


def test_the_first_look_no_longer_asks_for_the_retired_evidence_policy(gate):
    out = _tool("first_look_report")(str(gate), profile="library")
    assert not any("choose_evidence_policy" in line for line in out["approvals_open"])


def test_a_java_library_names_its_jvm_and_a_python_one_its_interpreter(gate, tmp_path):
    assert "java runtime: unknown" in DeploymentModel.library("g", gate).label()
    py = tmp_path / "py"
    (py / "pkg").mkdir(parents=True)
    (py / "pkg" / "__init__.py").write_text("")
    assert "python runtime: unknown" in DeploymentModel.library("p", py).label()


def test_a_record_without_a_kind_keeps_its_own_reason():
    kind, why = _confirmation_kind({"schedule": [["1", "a"], ["2", "b"]], "kind": None,
                                    "kind_reason": "not decided for Java (J4a): the whole-call re-check is Python's"})
    assert kind == "undetermined" and why.startswith("not decided for Java")


def test_external_names_outside_the_java_packages_are_libraries(gate):
    index = java_inputs(gate).index

    def lint(name):
        mod = read_module(f"---- MODULE M ----\nVARIABLES\n    \\* @external {name}\n    conn\nInit == TRUE\n====\n")
        return [f.code for f in lint_variable_kinds(mod, TlcConfig(), code_index=index)]
    assert lint("org.thirdparty.Conn.close") == []
    assert lint("org.example.gate.Missing.go") == ["TAG-EXTERNAL-UNRESOLVED"]


def test_java_sharing_questions_resolve(gate, tmp_path):
    root = tmp_path / "gate"
    shutil.copytree(gate, root)
    t = _question_table(str(root))
    qids = [q for q in t["sharing"] if q.startswith("Q")]
    assert qids, t
    assert resolve_question_fast(str(root), qids[0])[0]
    owner, text = resolve_question_fast(str(root), "sharing:org.example.gate.Gate")
    assert owner == "org.example.gate.Gate" and text


def test_a_monitor_field_tag_matches_a_synchronized_field_block(gate, tmp_path):
    spec, cfg = tmp_path / "GateHold.tla", tmp_path / "GateHold.cfg"
    spec.write_text(SPEC)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Forced\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant"
    c = confirm_counterexample(JavaQueries(gate), run, spec, cfg)
    owner = [e for e in c.effects if "writes owner" in e.reason]
    assert owner and all(e.status == "pass" for e in owner), [e.reason for e in owner]
