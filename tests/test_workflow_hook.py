"""The check-in trigger (E3).

The pre-push hook runs the drift check on the active specs-R and the golden check,
both warn-only. Golden wiring is pinned with a stubbed runner; the golden
check itself is covered by its own tests.
"""

import shutil
from pathlib import Path

from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.mcp import server as srv
from deixon_engine.survey.gate import hook_text
from deixon_engine.survey.store import SpecStore
from deixon_engine.workflow.active import record_active
from deixon_engine.workflow.hook import main

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"


def _tree(name, run):
    for f in ("requirements.md", "Vault.tla", "Vault.cfg", "vault.py"):
        shutil.copy(FIX / name / f, run / f)
    return run


def _activate(run):
    record_active(run, module=str(run / "Vault.tla"), cfg=str(run / "Vault.cfg"),
                  requirements=str(run / "requirements.md"))
    DeploymentStore(run).record_answer("vault", "none", "python_runtime", "cpython-gil",
                                       via="elicitation", elicitation={"action": "accept"})


def test_hook_text_names_both_calls(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "hook tool runs outside a run in tests")
    text = hook_text(store=SpecStore(tmp_path / "store"), baseline="fp", root=str(tmp_path),
                     intent="intent.json", base_commit="abc123", golden_store="gs",
                     golden_pkg="gp", service="vault", profile="none")
    assert "drift_check" in text and "golden_run" in text
    assert 'GSTORE="gs"' in text and "--service vault --profile none" in text
    out = srv.build_server()._tool_manager._tools["gate_hook"].fn(
        store=str(tmp_path / "store"), baseline="fp", root=str(tmp_path),
        intent="intent.json", base_commit="abc123", golden_store="gs", golden_pkg="gp")
    assert "drift_check" in out["hook"] and "golden_run" in out["hook"]


def test_hook_run_without_active_skips_quietly(tmp_path, capsys):
    assert main(["--root", str(tmp_path), "--base", "b", "--head", "h"]) == 0
    out = capsys.readouterr().out
    assert "no active specs-R; skipped" in out and "golden: not configured; skipped" in out


def test_hook_run_with_active_runs_drift(tmp_path, capsys):
    _tree("faithful", tmp_path)
    _activate(tmp_path)
    assert main(["--root", str(tmp_path), "--service", "vault", "--profile", "none",
                 "--base", "b", "--head", "h"]) == 0
    assert "deixon drift: 0 candidate(s)" in capsys.readouterr().out


def test_hook_warn_never_blocks(tmp_path, capsys):
    _tree("guard-drift", tmp_path)
    _activate(tmp_path)
    assert main(["--root", str(tmp_path), "--service", "vault", "--profile", "none"]) == 0
    out = capsys.readouterr().out
    assert "1 candidate(s)" in out and "blocking" in out


def test_hook_golden_wiring_and_warn_on_error(tmp_path, capsys, monkeypatch):
    import deixon_engine.workflow.hook as hook
    from deixon_engine.mcp import headless
    _tree("faithful", tmp_path)
    _activate(tmp_path)
    seen = {}

    def fake(tool, args, timeout):
        seen[tool] = args
        return {"exit": 0, "report": {"verdict": "PASS"}, "stats": {}, "candidates": []}
    monkeypatch.setattr(headless, "call_tool", fake)
    assert main(["--root", str(tmp_path), "--base", "b0", "--head", "h1",
                 "--golden-store", "gs", "--golden-pkg", "gp",
                 "--service", "vault", "--profile", "none"]) == 0
    assert seen["golden_run"] == {"repo": str(tmp_path), "base": "b0", "head": "h1",
                                  "pkg": "gp", "store": "gs", "gate": False}
    assert "deixon golden: exit=0" in capsys.readouterr().out

    def boom(*a, **k):
        raise RuntimeError("no git here")
    monkeypatch.setattr(headless, "call_tool", boom)
    assert main(["--root", str(tmp_path), "--base", "b0", "--head", "h1",
                 "--golden-store", "gs", "--golden-pkg", "gp"]) == 0
    assert "deixon golden: error" in capsys.readouterr().out
    assert hook.HOOK_EXTRA.count("drift_check") >= 1
