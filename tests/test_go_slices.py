"""Slice history and why-text on Go trees (``survey/slices.py`` Go branches)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine.index.go import go_inputs
from deixon_engine.survey.slices import GO_WINDOW, function_history, propose_slices

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


MAIN = 'package main\n\nvar count int\n\nfunc Bump() {\n\tcount++\n}\n\nfunc main() {\n\tBump()\n}\n'
PKG = 'package sub\n\nvar N int\n\nfunc Add() {\n\tN++\n}\n'


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "hist"
    (root / "sub").mkdir(parents=True)
    (root / "go.mod").write_text("module example.com/hist\n\ngo 1.22\n")
    (root / "main.go").write_text(MAIN)
    (root / "sub" / "pkg.go").write_text(PKG)
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "initial import")
    (root / "main.go").write_text(MAIN.replace("\tcount++\n", "\tcount += 1\n"))
    _git(root, "commit", "-q", "-am", "Fix race in Bump")
    (root / "sub" / "pkg.go").write_text(PKG.replace("\tN++\n", "\tN++ // bump\n"))
    _git(root, "commit", "-q", "-am", "tweak Add comment")
    return root


def test_history_attributes_go_hunks_by_extractor_q_names(tmp_path):
    h = function_history(go_inputs(_repo(tmp_path)).index)
    assert h.available and h.scanned == 3
    assert h.commits["Bump"] == 2 and h.fixes["Bump"] == 1
    assert h.commits["sub.Add"] == 2 and h.fixes.get("sub.Add", 0) == 0


def test_go_proposals_carry_the_go_window_sentence(tmp_path):
    inp = go_inputs(_repo(tmp_path))
    res = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                         census_risk=inp.census_risk, root=str(inp.index.root), history_root=None)
    assert res, "the Bump race must propose"
    assert GO_WINDOW in res[0].why and "GIL" not in res[0].why
