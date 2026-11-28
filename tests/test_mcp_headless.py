"""The headless client: one tool call through a spawned server.

Covers the paths the git hook depends on: a successful call's parsed dict, the timeout kill,
an unknown tool as HeadlessError (never a traceback), and a person-needing tool arriving as
its refusal (answers never come from here).
"""

import os
import shutil
from pathlib import Path

import pytest

from deixon_engine.mcp.headless import HeadlessError, HeadlessTimeout, call_tool

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "shop"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    w = tmp_path / "shop"
    shutil.copytree(FIX, w)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(w), "headless tests run outside a run")
    return w


def test_call_returns_the_parsed_result_dict(work):
    out = call_tool("clone_boundary_report", {"root": str(work)}, timeout=120)
    assert isinstance(out, dict) and "unparsed_files" in out


def test_zero_timeout_kills_without_calling(work):
    with pytest.raises(HeadlessTimeout, match="did not answer"):
        call_tool("clone_boundary_report", {"root": str(work)}, timeout=0)


def test_unknown_tool_is_a_headless_error(work):
    with pytest.raises(HeadlessError, match="no_such_tool_xyz"):
        call_tool("no_such_tool_xyz", {}, timeout=120)


def test_a_person_needing_tool_arrives_as_its_refusal(work):
    out = call_tool("ask_user", {"root": str(work), "kind": "custom", "question": "How many?",
                                   "requirement_ids": ["R1"]}, timeout=120)
    assert out["status"] == "open" and out["id"]
