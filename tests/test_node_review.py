"""Lazy check, change review, goldens and the guard hook run end-to-end on Node trees."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "confirm"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX, base)
    shutil.copytree(FIX, head)
    for r in (base, head):
        note_stateless(str(r), "node review tests run outside a run")
    return base, head


def test_lazy_check_flags_a_touched_node_slice(tools, pair):
    base, head = pair
    p = head / "counter.js"
    p.write_text(p.read_text().replace("total = t + 1;", "total = t + 2;"))
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and out["slices"]
    assert list((head / ".deixon" / "lazy").glob("*/")) != []


def test_lazy_check_is_quiet_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and not out["slices"]


def test_review_diff_names_unmodelled_node_change(tools, pair):
    base, head = pair
    (head / "counter.js").write_text((base / "counter.js").read_text() + "\nfunction extra() {}\n")
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out
    assert "extra" in json.dumps(out)


def test_review_diff_is_clean_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out and not out["touched_proposals"]["proposals"]


def test_review_diff_rechecks_a_committed_node_spec(tools, pair):
    from deixon_engine.index.node import node_inputs
    base, head = pair
    ix = node_inputs(str(head)).index
    bundle = "+".join(ix.bundles[0])
    sk = tools["generate_skeleton"].fn(root=str(head), bundle=bundle, functions=["counter.bump"],
                                       module="BumpSlice")
    for root in (base, head):
        d = root / ".deixon"
        d.mkdir(exist_ok=True)
        (d / "BumpSlice.tla").write_text(sk["text"])
        (d / "BumpSlice.cfg").write_text("INIT Init\nNEXT Next\n")
    (head / "counter.js").write_text((head / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out
    assert "BumpSlice.tla" in json.dumps(out["modules"])


def _git(repo: Path, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture()
def repo(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    note_stateless(str(repo), "node review tests run outside a run")
    shutil.copy(FIX / "package.json", repo / "pkg" / "package.json")
    shutil.copy(FIX / "counter.js", repo / "pkg" / "counter.js")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    return repo


def test_golden_approve_then_silent_run_on_node(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    data = asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))   # async: asks the person
    assert data["slices"], "expected slices in the store"
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD", head="HEAD")
    assert out["exit"] == 0 and "no temporal or structural change" in out["report"]
    assert out["stats"]["rederived"] is False


def test_golden_run_sees_a_node_change(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))         # async: asks the person
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    _git(repo, "commit", "-qam", "two")
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD~1")
    assert "shape unchanged, literal/identifier changed in function" in out["report"], out["report"]


def test_golden_run_reports_node_body_drift(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))         # async: asks the person
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "const t = total;", "const t = total;\n  const u = t * 2;"))
    _git(repo, "commit", "-qam", "two")
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD~1")
    assert "drifted" in out["report"]


def _wait_for(path, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        if path.exists():
            return path.read_text()
        time.sleep(0.2)
    return None


def test_guard_hook_reports_a_node_commit(tools, repo, tmp_path):
    from deixon_engine.guard import hook, jit
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    p = hook.install(str(repo), "pkg", "golden.json")
    assert hook.MARKER in p.read_text()
    env = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": os.environ.get("HOME", "/tmp")}
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "two"], capture_output=True, text=True,
                   env=env, timeout=60)
    end = time.time() + 90
    found = []
    while time.time() < end and not found:
        d = repo / ".git" / "deixon-guard"
        found = list(d.glob("*")) if d.exists() else []
        if not found:
            time.sleep(0.5)
    assert found, "expected a guard report for the commit"
