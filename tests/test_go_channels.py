"""First-class channel rows in the raw doc (extractor ``channels`` section)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.go import extract

FIX = Path(__file__).parent / "fixtures" / "go" / "patterns"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def channels():
    return extract(FIX)["channels"]


def test_allocs_name_make_sites(channels):
    assert {(a["function"], a["name"], a["kind"]) for a in channels["allocs"]} >= {
        ("DoubleClose", "ch", "make"), ("CloseOnce", "ch", "make"), ("SendAfterClose", "ch", "make")}


def test_ops_carry_kinds_values_and_lines(channels):
    ops = {(o["function"], o["line"], o["kind"], o["value"]) for o in channels["ops"]}
    assert ("DoubleClose", 8, "close", "ch") in ops and ("DoubleClose", 9, "close", "ch") in ops
    assert ("SendAfterClose", 23, "send", "ch") in ops
    assert [o for o in channels["ops"] if o["function"] == "SelectLoop" and o["kind"] == "recv"] != []


def test_select_and_range_recvs_are_single_rows(channels):
    recvs = [(o["function"], o["line"]) for o in channels["ops"] if o["kind"] == "recv"]
    assert len(recvs) == len(set(recvs))


def test_select_statements_carry_the_default_arm(channels):
    sels = {(o["function"], o["line"], o["kind"], o.get("default")) for o in channels["ops"]
            if o["kind"] == "select"}
    assert ("SelectLoop", 29, "select", False) in sels
    assert ("SelectDefault", 72, "select", True) in sels


def test_calls_carry_params_recv_and_argtexts():
    raw = extract(FIX)
    fns = {f["q"]: f for f in raw["functions"]}
    assert fns["SelectLoop"]["params"] == ["done", "work"]
    closes = [c for c in fns["DoubleClose"]["calls"] if c["method"] == "close"]
    assert closes and closes[0]["argtexts"] == ["ch"]
