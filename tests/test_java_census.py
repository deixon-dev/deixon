"""``census_report`` reads a Java tree. Fixtures:
``tests/fixtures/java/pools`` (seven counters, each bumped by read-then-write, started from pools) and
``tests/fixtures/java/deadlock`` (``synchronized`` blocks)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.raw import NOT_DETECTED
from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.mcp.server import build_server

FX = Path(__file__).parent / "fixtures" / "java"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def _census(tmp_path, name):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / name
    shutil.copytree(FX / name, root)
    note_stateless(str(root), "census tests run outside a run")
    return build_server(prerequisite_problems=[])._tool_manager._tools["census_report"].fn(root=str(root)), root


def test_the_census_counts_the_java_tree(tmp_path):
    c, _ = _census(tmp_path, "pools")
    assert c["counts"]["modules"] >= 1 and c["counts"]["files"] == 15
    assert c["concurrency"]["contexts"] >= 7 and c["concurrency"]["candidates"] >= 1


def test_boundary_names_java_and_reads_no_history(tmp_path):
    c, _ = _census(tmp_path, "pools")
    assert "Java file(s)" in c["boundary"]["denominator"]
    assert c["boundary"]["history"] == "none: the Java census reads no history"
    assert "no interpreter lock" in c["boundary"]["switch_note"]


def test_workers_and_locks_are_listed(tmp_path):
    c, _ = _census(tmp_path, "pools")
    assert len(c["sites"]["worker"]) == 7 and {s["function"] for s in c["sites"]["worker"]} >= {"wp.Sized.go"}
    d, _ = _census(tmp_path, "deadlock")
    assert d["counts"]["lock_sites"] > 0 and all(s["note"] == "in-process" for s in d["sites"]["lock"])


def test_check_then_act_names_each_counter(tmp_path):
    c, _ = _census(tmp_path, "pools")
    assert {s["target"] for s in c["sites"]["check-then-act"]} == {f"wp.Count{x}.n" for x in "ABCDEFG"}


def test_the_report_says_what_java_cannot_count_and_keeps_the_proposer_s_prior(tmp_path):
    c, root = _census(tmp_path, "pools")
    assert c["not_detected"] == NOT_DETECTED
    assert c["risk"] == java_inputs(root).census_risk


def test_a_constructor_write_does_not_make_a_second_writer(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    src = tmp_path / "cw" / "src" / "main" / "java" / "cw"
    src.mkdir(parents=True)
    note_stateless(str(tmp_path / "cw"), "census tests run outside a run")
    (src / "Cell.java").write_text("package cw;\n\npublic class Cell {\n    private int x;\n\n    public Cell() {\n"
                                   "        x = 1;\n    }\n\n    public void set() {\n        x = 2;\n    }\n\n"
                                   "    public void reset() {\n        x = 0;\n    }\n}\n")
    c = build_server(prerequisite_problems=[])._tool_manager._tools["census_report"].fn(root=str(tmp_path / "cw"))
    assert c["multi_writer_attributes"] == {"cw.Cell.x": ["cw.Cell.reset", "cw.Cell.set"]}
