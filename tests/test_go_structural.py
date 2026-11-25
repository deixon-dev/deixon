"""Structural candidates from Go struct rows (``index/structure.py`` ``go_structural``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.go import go_inputs

FIX = Path(__file__).parent / "fixtures" / "go" / "alloy"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def structural():
    return go_inputs(FIX).facts._derived["structural"]


def test_co_write_and_invariant_doc_fire(structural):
    (cand,) = [c for c in structural if c["class"] == "Registry"]
    assert cand["rules"] == ["co-write", "invariant doc"]
    assert cand["fields"] == ["names", "owners"]
    assert cand["state"] == ["Registry.names", "Registry.owners"]
    assert "one method writes names, owners together" in cand["evidence"]
    assert "in sync" in cand["evidence"]


def test_a_struct_with_no_containers_or_invariant_is_quiet(structural):
    assert [c for c in structural if c["class"] == "Plain"] == []
