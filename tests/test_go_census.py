"""The census of a Go tree (``facts/raw.py`` ``go_census``)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.raw import GO_NOT_DETECTED, go_census
from deixon_engine.index.go import extract

FIX = Path(__file__).parent / "fixtures" / "go" / "locks"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def census():
    return json.loads(go_census(extract(FIX), FIX).to_json())


def test_lock_worker_and_check_sites_are_counted(census):
    sites = census["sites"]
    assert {(s["function"], s["target"]) for s in sites["lock"]} == {
        ("Counter.Inc", "mutex:Counter.mu"), ("Counter.Get", "mutex:Counter.mu")}
    assert [(s["function"], s["target"]) for s in sites["worker"]] == [("Run", "Counter.Inc")]
    assert sites["check-then-act"] and all(s["file"] == "counter.go" for s in sites["check-then-act"])
    for kind in ("retry", "timeout", "consumer", "in-process-state"):
        assert sites[kind] == []


def test_boundary_names_go_and_reads_no_history(census):
    assert "Go file(s)" in census["boundary"]["denominator"]
    assert census["boundary"]["history"] == "none: the Go census reads no history"
    assert "goroutines may interleave" in census["boundary"]["switch_note"]
    assert GO_NOT_DETECTED.startswith("Go: no detector for SQL writes")


def test_census_counts_the_universe(census):
    assert census["counts"]["files"] == 1 and census["counts"]["modules"] == 1
    assert census["counts"]["workers"] == 1 and census["counts"]["lock_sites"] == 2
    assert census["counts"]["check_then_act"] == 1
    assert census["counts"]["lock_sites_in_process"] == 2 and census["counts"]["lock_sites_database"] == 0
