"""The report tools read a Java tree as Java.

The tree is ``tests/fixtures/java/rmw`` (package ``rm``: ``Counter.inc`` reads then writes ``x`` from threads it
starts) plus a second package ``other`` and a spec citing ``rm.Counter``, all in the module's one state folder. A
Python fixture (``tests/fixtures/shop``) checks that the Python path is the one it was."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.survey.census import census, clone_boundary, load_shared
from deixon_engine.survey.coverage import coverage_block, coverage_map, parse_summary

FIX = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")

SPEC = r"""---- MODULE Lost ----
EXTENDS Integers

VARIABLES
    \* @code rm.Counter.x
    x,
    \* @ghost
    v,
    pc

vars == <<x, v, pc>>
T == {1, 2}

TypeOK == x \in 0..2 /\ v \in [T -> 0..2] /\ pc \in [T -> {"read", "write", "done"}]

Init == x = 0 /\ v = [t \in T |-> 0] /\ pc = [t \in T |-> "read"]

\* @code rm.Counter.inc
Read(t) == pc[t] = "read" /\ v' = [v EXCEPT ![t] = x] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED x

\* @code rm.Counter.inc
Write(t) == pc[t] = "write" /\ x' = v[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED v

Done == (\A t \in T : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in T : Read(t) \/ Write(t)) \/ Done

Spec == Init /\ [][Next]_vars

\* Two increments count two.
BothCount == (\A t \in T : pc[t] = "done") => x = 2
====
"""
CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT BothCount\n"


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path_factory.mktemp("jr1") / "rmw"
    shutil.copytree(FIX / "java" / "rmw", root)
    note_stateless(str(root), "report-tool tests run outside a run")
    other = root / "src" / "main" / "java" / "other"
    other.mkdir(parents=True)
    (other / "Idle.java").write_text("package other;\n\npublic class Idle {\n    int n;\n\n    public void bump() {\n"
                                     "        n = n + 1;\n    }\n\n    public void reset() {\n        n = 0;\n    }\n}\n")
    state = root / ".deixon"
    state.mkdir(exist_ok=True)
    (state / "Lost.tla").write_text(SPEC)
    (state / "Lost.cfg").write_text(CFG)
    return str(root)


def test_coverage_counts_the_java_files_and_finds_the_specs_bundle(tree):
    out = _tool("coverage")(tree)
    assert out["parse"]["files"] == 2
    rows = {m["bundle"]: m for m in out["modules"]}
    assert rows["rm"]["specs"] == [".deixon/Lost.tla"]


def test_a_java_spec_counts_only_for_the_bundle_it_cites(tree):
    rows = {m["bundle"]: m for m in _tool("coverage")(tree)["modules"]}
    assert rows["other"]["specs"] == [] and rows["other"]["depth"] == "census only"


def test_clone_boundary_counts_java_files_and_says_python_does_not_apply(tree):
    out = _tool("clone_boundary_report")(tree)
    assert "2 files" in out["denominator"]
    assert out["python_target"].startswith("n/a: Java") and out["python2_evidence"] == []


def test_first_look_checks_the_java_spec_and_maps_coverage(tree):
    out = _tool("first_look_report")(tree, profile="library")
    checked = out["depth"]["checked"]
    assert [c["spec"] for c in checked] == [".deixon/Lost.tla"]
    assert len(out["sections"]["4_coverage_map"]) == 2
    assert "Java file" in out["sections"]["3_structural_weaknesses"]["census"]["boundary"]["denominator"]


def test_concurrency_facts_are_the_java_candidates(tree):
    out = _tool("concurrency_facts")(tree)
    assert any(c["state"] == "rm.Counter.x" for c in out["candidates"])
    assert "not applied" in _tool("concurrency_facts")(tree, bundle="rm")["note"]


def test_usage_questions_group_the_java_sharing_questions_by_public_object(tree):
    # the Java usage questions replaced the per-class answer: the counter's question is asked of the public object that reaches it
    out = _tool("usage_questions")(tree)
    assert out["objects"] and not out["residual"]
    assert any(o["questions"][0]["subject"].startswith("usage:") for o in out["objects"])


def test_option_checklist_reads_java_and_keeps_the_question(tree):
    # a Java options reader replaced not_available; this tree reads no option
    out = _tool("option_checklist")(tree)
    assert out["options"] == [] and "not_available" not in out and "read statically from the Java facts" in out["note"]
    assert out["question"]["id"] == "F1"


def test_the_python_path_is_unchanged(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop", root)
    note_stateless(str(root), "report-tool tests run outside a run")
    index = build_index(root)
    c = census(index, [], load_shared(root))
    want = {"modules": [asdict(r) for r in coverage_map(index, c)], "parse": parse_summary(index)}
    assert _tool("coverage")(str(root)) == {**want, "report_block": coverage_block(want),
                                           "next": "include the map last in the report, unedited, then call "
                                                   "first_look_report"}
    assert _tool("clone_boundary_report")(str(root)) == asdict(clone_boundary(index, load_shared(root)))
    assert "note" not in _tool("usage_questions")(str(root))
    assert "not_available" not in _tool("option_checklist")(str(root))
    assert json.dumps(_tool("concurrency_facts")(str(root)))
