"""A change's new proposals are flagged as touched by it. Fixture
``tests/fixtures/java/newctx/{base,head}``: ``nc.Counter.bump`` is called at base only from ``Service``'s one-worker
executor; head adds ``Extra``, whose pool calls it too, and changes no existing file. ``nc.Racy.x`` is a race at both."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine.guard import hook
from deixon_engine.index.java import JAR
from deixon_engine.index.tree import tree_index
from deixon_engine.mcp.server import build_server
from deixon_engine.review.diff import review, touched_symbols
from deixon_engine.review.touched import NEW, base_proposals, touched_proposals

F = Path(__file__).parent / "fixtures" / "java" / "newctx"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "PATH": "/usr/bin:/bin:/opt/homebrew/bin"}


@pytest.fixture()
def trees(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    shutil.copytree(F / "base", tmp_path / "base")
    shutil.copytree(F / "head", tmp_path / "head")
    for v in ("base", "head"):
        note_stateless(str(tmp_path / v), "proposal tests run outside a run")
    return tmp_path / "base", tmp_path / "head"


def _flags(base, head, with_base=True):
    b, h = tree_index(base), tree_index(head)
    return touched_proposals(head, h, touched_symbols(b, h),
                             base_proposals=base_proposals(base, b) if with_base else None)


def test_review_flags_the_proposal_the_new_context_creates(trees):
    base, head = trees
    res = review(base, head, service="nc")["touched_proposals"]
    new = [f for f in res["proposals"] if f["how"] == NEW]
    assert [f["state"] for f in new] == [["nc.Counter.n"]] and new[0]["touched_by"] == []
    assert "1 new with this change" in res["note"]


def test_a_proposal_whose_state_the_base_covers_is_not_new(trees):
    res = _flags(*trees)
    assert not any(f["state"] == ["nc.Racy.x"] for f in res["proposals"])


def test_without_the_base_proposals_nothing_is_flagged_new(trees):
    res = _flags(*trees, with_base=False)
    assert not any(f["how"] == NEW for f in res["proposals"])
    assert "base proposals not compared" in res["note"]


def test_the_lazy_check_takes_the_new_proposal(trees):
    base, head = trees
    lazy = build_server(prerequisite_problems=[])._tool_manager._tools["lazy_check"].fn
    out = lazy(base_root=str(base), head_root=str(head))
    assert [s["how"] for s in out["slices"]] == [NEW]
    assert Path(out["slices"][0]["path"]).exists() and "nc.Counter.n" in out["slices"][0]["text"]


def test_the_lazy_check_names_any_head_proposal(trees):
    base, head = trees
    racy = next(p for p in base_proposals(head, tree_index(head)) if p["state"] == ["nc.Racy.x"])
    lazy = build_server(prerequisite_problems=[])._tool_manager._tools["lazy_check"].fn
    out = lazy(base_root=str(base), head_root=str(head), proposal=racy["id"])
    assert [(s["id"], s["how"]) for s in out["slices"]] == [(racy["id"], "named")]


def test_the_hook_s_recheck_names_the_new_proposal(tmp_path):
    repo = tmp_path / "r"
    shutil.copytree(F / "base", repo)

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True,
                              env=ENV).stdout.strip()
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")
    hook.run(str(repo), "src", "golden.json", git("rev-parse", "HEAD"))      # the parent's proposals are cached
    shutil.copy(F / "head/src/main/java/nc/Extra.java", repo / "src/main/java/nc/Extra.java")
    git("add", "-A")
    git("commit", "-qm", "extra")
    section = hook.run(str(repo), "src", "golden.json", git("rev-parse", "HEAD")).read_text().split(
        "touched proposals:")[1]
    after = section.split("updated with the commit's own proposals:")[1]
    assert "1 new with this change" in after and "nc.Counter.n" in after and "new with this change" in after
