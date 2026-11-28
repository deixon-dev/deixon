"""The golden store is wired to the sv/MCP surface -- the guard core
lives in deixon_engine.guard and golden_review/golden_approve/golden_run
are MCP tools over it."""

from deixon_engine.guard import jit as guard_jit
from deixon_engine.mcp.server import build_server
from test_golden_jit import BUGGY
from test_golden_jit_review import _repo


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_guard_core_importable_from_engine():
    assert callable(guard_jit.review) and callable(guard_jit.approve) and callable(guard_jit.run)
    from deixon_engine.guard.rank import rank_items, render  # noqa: F401
    from deixon_engine.guard.canonical import canonical_diff  # noqa: F401


def test_golden_tools_end_to_end(tmp_path):
    from test_golden_jit import FIXED
    from deixon_engine.refine.begin import note_stateless
    repo = _repo(tmp_path, FIXED)
    note_stateless(str(repo), "guard tests run outside a run")
    store = str(repo / "golden.json")
    import asyncio
    review = asyncio.run(_tool("golden_review")(repo=str(repo), pkg="pkg", store=store,
                                                     properties=["Counter.tla:Counter.cfg"]))
    assert "PROPERTY REVIEW" in review["sheet"], review
    assert review["records"][0]["verdict"] != "confirmed"
    from test_golden_accept import _ctx
    ok = asyncio.run(_tool("golden_review")(repo=str(repo), pkg="pkg", store=store,
                                                  properties=["Counter.tla:Counter.cfg"], decision="accept",
                                                  ctx=_ctx("yes")))
    assert "ACCEPTED" in ok["sheet"]
    import asyncio
    appr = asyncio.run(_tool("golden_approve")(repo=str(repo), pkg="pkg", store=store,
                                               properties=["Counter.tla:Counter.cfg"]))   # async: it may ask the person
    assert appr["properties"], appr
    import subprocess
    import textwrap
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    from test_golden_jit import _commit
    _commit(repo, "regression")
    out = _tool("golden_run")(repo=str(repo), pkg="pkg", store=store,
                              base="HEAD~1", head="HEAD", gate=True)
    assert out["exit"] == 1 and out["stats"]["blocking"] == 1, out
