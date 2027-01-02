"""Guided judge setup: detect what exists, walk through the key, verify, write the choice."""
import asyncio
import json
import sys
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine import judge as jd
from deixon_engine.mcp.server import build_server
from deixon_engine.survey.policy import load_policy

FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    monkeypatch.delenv(jd.KEY_ENV, raising=False)


def _call(server, tool, args, *, elicit=None):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if isinstance(args.get("root"), str) and _P(args["root"]).is_dir():
        note_stateless(args["root"], "judge tests run outside a run")

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _answer(content, action="accept"):
    async def elicit(ctx, params):
        return mt.ElicitResult(action=action, content=content)
    return elicit


def _typed(*answers):
    queue = list(answers)

    async def elicit(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})
    return elicit


def _key_file(tmp_path, monkeypatch, content="sk-test"):
    (tmp_path / "k.key").write_text(content)
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))


def test_setup_status_reports_backends_choice_and_guide(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path)})
    assert out["status"] == "setup-status"
    assert set(out["backends"]) == {"api", "command", "hand-back"}
    assert out["backends"]["hand-back"]["configured"] is True
    assert out["choice"] == {"chosen": False, "enabled": False, "backends": ["hand-back"],
                             "provider": None, "model": None, "budget_tokens": None}
    assert "deixon-engine[judge]" in out["guide"]["install_extra"] and sys.executable in out["guide"]["install_extra"]
    steps = out["guide"]["key_steps"]
    assert set(steps) == {"anthropic", "openai", "gemini"}
    assert "console.anthropic.com" in steps["anthropic"] and "platform.openai.com" in steps["openai"]
    assert "aistudio.google.com" in steps["gemini"] and jd.KEY_ENV in out["guide"]["server_snippet"]
    assert "action" in out["next"] and "enable" in out["next"]


def test_setup_status_survives_a_malformed_policy(tmp_path, admitting_pool):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("judge: [1, 2]\n")
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path)})
    assert "expected a mapping" in out["policy_error"] and out["backends"]["hand-back"]["configured"] is True


def test_setup_status_works_headless(tmp_path):
    from deixon_engine.mcp.headless import call_tool
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "judge tests run outside a run")
    out = call_tool("judge_setup", {"root": str(tmp_path), "action": "status"})
    assert out["status"] == "setup-status"


def test_judge_status_reports_backend_status(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_status", {"root": str(tmp_path)})
    assert set(out["backend_status"]) == {"api", "command", "hand-back"}
    assert out["backend_status"]["command"]["configured"] is False


def test_enable_needs_a_key_first_and_asks_nothing(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed())     # empty queue: any elicitation attempt fails loudly
    assert out["status"] == "need_key" and "anthropic" in out["guide"]["key_steps"]


def test_enable_writes_the_choice_after_a_probe(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch)
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("anthropic", "claude-x", "7000", "no"))
    assert out["status"] == "enabled" and out["probe"]["model"] == "anthropic/claude-x"
    j = load_policy(tmp_path).judge
    assert j.chosen and j.enabled and (j.provider, j.model, j.budget_tokens) == ("anthropic", "claude-x", 7000)
    assert j.allow_uncalibrated is False
    assert j.backends == ("api", "hand-back") and j.decided_by["action"] == "accept"
    assert "prove" in out and len(out["prove"]) > 20
    recs = (tmp_path / ".deixon" / "judge.jsonl").read_text().splitlines()
    assert len(recs) == 1 and json.loads(recs[0])["prompt_version"] == "judge-probe-v1"


def test_enable_includes_a_configured_command(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch)
    _key_file(tmp_path, monkeypatch)
    monkeypatch.setenv(jd.JUDGE_ENV, f"{sys.executable} -c 'print(1)'")
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("openai", "g", "50000", "no"))
    assert out["status"] == "enabled"
    assert load_policy(tmp_path).judge.backends == ("api", "command", "hand-back")


def test_enable_decline_writes_nothing(tmp_path, monkeypatch, admitting_pool):
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_answer(None, "decline"))
    assert out["status"] == "not_enabled"
    assert not load_policy(tmp_path).judge.chosen
    assert not (tmp_path / ".deixon" / "judge.jsonl").exists()


def test_enable_probe_failure_writes_nothing_and_scrubs_the_key(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _key_file(tmp_path, monkeypatch, "sk-live-9x-reject-me")
    _stub_litellm(monkeypatch, script=[Exception("key sk-live-9x-reject-me rejected")])
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("anthropic", "claude-x", "7000", "no"))
    assert out["status"] == "probe_failed" and "[key withheld]" in out["reason"]
    assert "sk-live-9x-reject-me" not in json.dumps(out)
    assert not load_policy(tmp_path).judge.chosen


def test_enable_reasks_a_bad_budget(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch)
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("anthropic", "claude-x", "50k", "7000", "no"))
    assert out["status"] == "enabled"
    assert load_policy(tmp_path).judge.budget_tokens == 7000


def test_unknown_action_is_unusable(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "frobnicate"})
    assert out["status"] == "unusable" and "frobnicate" in out["reason"]


def test_enable_without_elicitation_points_at_the_answers_file(tmp_path, monkeypatch, admitting_pool):
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"})
    assert out["status"] == "unusable" and "answers.yaml" in out["reason"]


def test_enable_records_the_uncalibrated_override_when_allowed(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch)
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("anthropic", "claude-x", "7000", "yes"))
    assert out["status"] == "enabled"
    assert load_policy(tmp_path).judge.allow_uncalibrated is True


def _ok(content):
    return {"content": content, "prompt_tokens": 10, "completion_tokens": 5,
            "model": "anthropic/claude-x"}


def _enable_for_tryout(server, tmp_path):
    return _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                 elicit=_typed("anthropic", "claude-x", "50000", "no"))


def test_tryout_reports_per_check_results_and_records_them(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch, script=[_ok('{"ok": true}'), _ok('{"items": []}'),
                                         _ok('{"larger": 12}')])
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    assert _enable_for_tryout(server, tmp_path)["status"] == "enabled"
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "tryout"})
    assert out["status"] == "tryout" and out["passed"] == 2 and out["total"] == 2
    assert [c["passed"] for c in out["checks"]] == [True, True]
    assert all(c["attempts"] == 1 for c in out["checks"])
    recs = [json.loads(ln) for ln in (tmp_path / ".deixon" / "judge.jsonl").read_text().splitlines()]
    assert [r["prompt_version"] for r in recs] == ["judge-probe-v1", "judge-tryout-format-v1",
                                                  "judge-tryout-reason-v1"]


def test_tryout_failure_advises_and_never_unconfigures(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    bad = _ok("sure, whatever you say")
    _stub_litellm(monkeypatch, script=[_ok('{"ok": true}')] + [dict(bad) for _ in range(6)])
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    assert _enable_for_tryout(server, tmp_path)["status"] == "enabled"
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "tryout"})
    assert out["status"] == "tryout" and out["passed"] == 0
    assert "command backend" in out["advice"] and "another model" in out["advice"]
    assert load_policy(tmp_path).judge.enabled is True   # advice only: the choice stands


def test_tryout_names_the_budget_when_accounting_refuses(tmp_path, monkeypatch, admitting_pool):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch, script=[_ok('{"ok": true}')])
    _key_file(tmp_path, monkeypatch)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("anthropic", "claude-x", "7000", "no"))
    assert out["status"] == "enabled"
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "tryout"})
    assert out["passed"] == 0 and "over-budget refusals, not model failures" in out["advice"]


def test_tryout_needs_a_recorded_api_choice_and_a_key(tmp_path, monkeypatch, admitting_pool):
    from deixon_engine.survey.policy import write_judge
    from test_judge_policy import DECIDED
    server = build_server(prerequisite_problems=[])
    _key_file(tmp_path, monkeypatch)
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "tryout"})
    assert out["status"] == "unusable" and "enable" in out["reason"]
    write_judge(tmp_path, {"enabled": True, "backends": ["api", "hand-back"], "provider": "anthropic",
                           "model": "claude-x", "decided_by": dict(DECIDED)})
    monkeypatch.delenv(jd.KEY_ENV)
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "tryout"})
    assert out["status"] == "need_key"
