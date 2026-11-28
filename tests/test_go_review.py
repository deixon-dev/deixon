"""Lazy check, change review and goldens run end-to-end on Go trees."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "go" / "confirm"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def pair(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX, base)
    shutil.copytree(FIX, head)
    for r in (base, head):
        note_stateless(str(r), "go review tests run outside a run")
    return base, head


def test_lazy_check_flags_a_touched_go_slice(tools, pair):
    base, head = pair
    p = head / "counter.go"
    p.write_text(p.read_text().replace("func Bump() {\n\tTotal++\n}",
                                       "func Bump() {\n\tTotal += 2\n}"))
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and out["slices"]
    assert list((head / ".deixon" / "lazy").glob("*/")) != []


def test_lazy_check_is_quiet_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and not out["slices"]


def test_review_diff_names_unmodelled_go_change(tools, pair):
    base, head = pair
    (head / "counter.go").write_text((base / "counter.go").read_text() + "\nfunc Extra() {}\n")
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out
    assert "Extra" in __import__("json").dumps(out)


def test_review_diff_is_clean_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out and not out["touched_proposals"]["proposals"]


def _git(repo: Path, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture()
def repo(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    note_stateless(str(repo), "go review tests run outside a run")
    shutil.copy(FIX / "go.mod", repo / "pkg" / "go.mod")
    shutil.copy(FIX / "counter.go", repo / "pkg" / "counter.go")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    return repo


def test_golden_approve_then_silent_run_on_go(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    data = asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))   # async: it may ask the person
    assert data["slices"], "expected slices in the store"
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD", head="HEAD")
    assert out["exit"] == 0 and "no temporal or structural change" in out["report"]
    assert out["stats"]["rederived"] is False


def test_golden_run_sees_a_go_change(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))         # async: it may ask the person
    (repo / "pkg" / "counter.go").write_text((repo / "pkg" / "counter.go").read_text().replace(
        "func Bump() {\n\tTotal++\n}", "func Bump() {\n\tTotal += 2\n}"))
    _git(repo, "commit", "-qam", "two")
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD~1")
    assert out["exit"] != 0 or out["report"] != ""
