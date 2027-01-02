"""MCP wiring for triage (hunt_symptoms, gate_change, mine_history, gate_hook): tools
registered with and without Java, each running on synthetic trees, refusals for
bad inputs, and one shell-CLI run."""

import json
import subprocess
from pathlib import Path

from deixon_engine.mcp.headless import call_tool
from deixon_engine.mcp import server as srv
from deixon_engine.survey.store import SpecStore

TRIAGE = ["gate_change", "gate_hook", "hunt_symptoms", "mine_history"]
NO_JAVA = ["Java 17 or later is required: java is not installed or not on PATH; no verdict is possible"]

T_PY = """import threading

def setup():
    t = threading.Thread(target=run)
    t.start()

def run():
    print("run")
"""

DIFF = "--- a/pkg/t.py\n+++ b/pkg/t.py\n@@ -4,1 +4,1 @@\n"


def _tree(root: Path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "t.py").write_text(T_PY)
    note_stateless(str(root), "triage tools run outside a run in tests")
    return root


def _tools(problems=None):
    kw = {} if problems is None else {"prerequisite_problems": problems}
    return srv.build_server(**kw)._tool_manager._tools


def _git(repo: Path, *args: str):
    env = {"GIT_CONFIG_NOSYSTEM": "1", "HOME": str(repo), "PATH": "/usr/bin:/bin"}
    subprocess.run(["git", *args], cwd=repo, check=True, env=env, timeout=60,
                   capture_output=True)


# ---------------------------------------------------------------- registration


def test_triage_tools_registered_with_and_without_java():
    assert all(t in _tools() for t in TRIAGE)
    assert all(t in _tools(list(NO_JAVA)) for t in TRIAGE)
    assert "tla_check" not in _tools(list(NO_JAVA))


# ---------------------------------------------------------------- behaviour


def test_hunt_symptoms_freezes_and_reports(tmp_path, admitting_pool):
    fn = _tools()["hunt_symptoms"].fn
    out = fn(root=str(_tree(tmp_path)), store=str(tmp_path / "store"), top=3)
    assert SpecStore(tmp_path / "store").has(out["fingerprint"])
    assert out["total"] == len(out["top"]) or out["total"] >= len(out["top"])
    bad = fn(root=str(tmp_path / "missing"), store=str(tmp_path / "store"))
    assert bad["refused"] == "InvalidPath"


def _gate_files(tmp_path: Path):
    from deixon_engine.index.python import build_index
    root = _tree(tmp_path)
    index = build_index(root)
    mod = next(s.name for s in index.symbols.values() if s.kind == "module" and s.file == "pkg/t.py")
    store = SpecStore(tmp_path / "store")
    fp = store.save_snapshot(root, {"proposals": [{"id": "S1", "functions": [f"{mod}.setup"],
                                                   "modules": [mod],
                                                   "meta_patterns": ["mutual-exclusion"]}],
                                    "pattern_proposals": []})["fingerprint"]
    diff = tmp_path / "c.diff"
    diff.write_text(DIFF)
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps({"kind": "feature", "prose": "add worker", "items": [
        {"id": "I1", "text": "one holder", "properties": ["mutual-exclusion"],
         "status": "grounded", "grounding": {"slices": ["S1"], "bundles": []},
         "property": {"id": "Golden.mutual-exclusion", "kind": "feature",
                      "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}]}))
    return {"store": str(tmp_path / "store"), "baseline": fp, "root": str(root),
            "diff_path": str(diff), "intent_path": str(intent)}


def test_gate_change_passes_and_refuses(tmp_path, admitting_pool):
    fn = _tools()["gate_change"].fn
    args = _gate_files(tmp_path)
    _tools()["refine_intent"].fn(root=args["root"], intent_path=args["intent_path"])
    out = fn(**args)
    assert out["verdict"] == "PASS"
    assert [b["id"] for b in out["guardrails"]["bundles"]] == ["new-thread"]
    unknown = fn(**{**args, "baseline": "0" * 64})
    assert unknown["refused"] == "GateError" and "unknown baseline" in unknown["reason"]
    # every refusal leaves by the one funnel, which says where the call's scratch went (§2.3)
    assert set(unknown) == {"refused", "reason", "run_dir", "run_dir_kept"}
    assert unknown["run_dir_kept"] is False
    bad = fn(**{**args, "diff_path": str(tmp_path / "missing.diff")})
    assert bad["refused"] == "InvalidPath"


def test_mine_history_reports_and_gate_hook_prints(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    repo = tmp_path / "r"
    repo.mkdir()
    note_stateless(str(repo), "triage tools run outside a run in tests")
    _git(repo, "init", "-q", ".")
    (repo / "w.py").write_text("x = 1\n")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fix x")
    out = _tools()["mine_history"].fn(root=str(repo))
    assert out["fix_commits"] == 1 and out["baseline"] is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _tools()["mine_history"].fn(root=str(tmp_path / "missing"))["refused"] == "InvalidPath"
    args = _gate_files(tmp_path)
    hook = _tools()["gate_hook"].fn(store=args["store"], baseline=args["baseline"], root=args["root"],
                                    intent=args["intent_path"], base_commit="abc123")
    assert hook["hook"].startswith("#!/bin/sh") and 'BASE="abc123"' in hook["hook"]
    missing = _tools()["gate_hook"].fn(store=args["store"], baseline="0" * 64, root=args["root"],
                                       intent=args["intent_path"])
    assert missing["refused"] == "GateError"


def test_triage_tools_run_without_java_and_headless(monkeypatch, tmp_path, admitting_pool):
    monkeypatch.setattr(srv, "check_prerequisites", lambda **k: list(NO_JAVA))
    tools = srv.build_server()._tool_manager._tools
    out = tools["hunt_symptoms"].fn(root=str(_tree(tmp_path)), store=str(tmp_path / "store"))
    assert "fingerprint" in out
    res = call_tool("mine_history", {"root": str(tmp_path)})
    assert res["status"].startswith("no history")
