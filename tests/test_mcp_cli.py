"""The shell wrapper over the MCP tools: same functions, and elicitation tools refused."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _cli(*args):
    r = subprocess.run([sys.executable, "-m", "deixon_engine.mcp.cli", *args], cwd=ROOT, capture_output=True,
                       text=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, timeout=120)
    return r.returncode, r.stdout


def test_lists_the_server_tools():
    code, out = _cli("--list")
    assert code == 0 and "generate_skeleton:" in out and "composition_check:" in out


def test_a_tool_runs_with_json_arguments(tmp_path):
    import shutil

    from deixon_engine.refine.begin import note_stateless
    work = tmp_path / "shop"
    shutil.copytree(ROOT / "tests/fixtures/shop", work)
    note_stateless(str(work), "cli smoke test runs outside a run")
    code, out = _cli("clone_boundary_report", json.dumps({"root": str(work)}))
    assert code == 0 and "unparsed_files" in json.loads(out)


def test_tools_that_ask_the_person_are_refused():
    for tool in ("ask_user", "ask_deployment_question", "confirm_deployment_model", "accept_scenarios"):
        code, out = _cli(tool, "{}")
        assert code == 2 and "elicitation" in json.loads(out)["refused"], tool


# the CLI and the server start the memory guard

def test_cli_main_starts_the_memory_guard(monkeypatch):
    import deixon_engine.mcp.cli as cli
    seen = {}
    monkeypatch.setattr("deixon_engine.memguard.start", lambda **kw: seen.update(kw) or None)
    assert cli.main(["--list"]) == 0
    assert "out" in seen


def test_server_main_starts_the_memory_guard(monkeypatch):
    import deixon_engine.mcp.server as server
    seen = []
    monkeypatch.setattr("deixon_engine.memguard.start", lambda *a, **k: seen.append((a, k)) or None)
    monkeypatch.setattr(server, "build_server", lambda **kw: type("S", (), {"run": lambda self, t: seen.append(t)})())
    server.main()
    assert seen and seen[0] == ((), {})


# A main-thread memory refusal reaches the shell caller as JSON with exit 2, and a
# watchdog that never started is said aloud instead of running silently unguarded.


def test_cli_reports_a_memory_refusal_as_json_with_exit_2(monkeypatch, capsys):
    import deixon_engine.mcp.cli as cli
    from deixon_engine import memguard

    def _raise(argv):
        raise memguard.MemoryLimitExceeded(5000.0, 4096)

    monkeypatch.setattr(cli, "_call", _raise)
    assert cli.main(["propose_slices", "{}"]) == 2
    doc = json.loads(capsys.readouterr().out)
    assert doc["refused"] == "MemoryLimit" and "4096" in doc["reason"] and "5000" in doc["reason"]


def test_cli_warns_when_the_watchdog_did_not_start(monkeypatch, capsys):
    import deixon_engine.mcp.cli as cli

    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    monkeypatch.setattr("deixon_engine.memguard.start", lambda **kw: None)
    assert cli.main(["--list"]) == 0
    assert "unguarded" in capsys.readouterr().err
