"""The judge interface: hand-back answers, every call recorded and replayable."""
import hashlib
import json
import os
import sys
import types
from types import SimpleNamespace

import pytest

from deixon_engine import judge as jd
from deixon_engine.errors import Refusal
from deixon_engine.judge import (
    BACKENDS,
    DEFAULT_BUDGET_TOKENS,
    JUDGE_ENV,
    KEY_ENV,
    MAX_API_OUTPUT_TOKENS,
    MAX_INPUT_BYTES,
    READER_ENV,
    JudgeBudgetRefused,
    JudgeCall,
    JudgeRefused,
    _extract_json,
    _run_command,
    _schema_error,
    backend_status,
    check_budget,
    effective_order,
    judge,
    judge_command,
    read_key,
    spend,
)
from deixon_engine.layout import state_path
from test_judge_policy import DECIDED, _write as _write_policy


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    monkeypatch.delenv(JUDGE_ENV, raising=False)
    monkeypatch.delenv(READER_ENV, raising=False)
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv("DEIXON_JUDGE_FRESH", raising=False)


def _call(**kw):
    args = dict(call_id="c1", prompt_version="screen-v1", prompt="Is this slice plausible?",
                schema={"type": "object"}, input={"slice": "s-1"})
    args.update(kw)
    return JudgeCall(**args)


def test_hand_back_returns_the_brief_package(tmp_path):
    out = judge(tmp_path, _call())
    assert out["status"] == "ok"
    assert out["call_id"] == "c1"
    assert out["output"] == {"brief": "Is this slice plausible?", "input": {"slice": "s-1"},
                             "schema": {"type": "object"}}
    assert out["usage"] == {"tokens_in": 0, "tokens_out": 0}
    assert out["provenance"]["backend"] == "hand-back" and out["provenance"]["model"] is None
    assert set(out["provenance"]) == {"backend", "model", "prompt_hash", "input_hash", "at"}


def test_the_call_is_recorded_hash_keyed_without_key_material(tmp_path):
    out = judge(tmp_path, _call())
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert set(rec) == {"call_id", "prompt_version", "prompt_hash", "input_hash", "schema_hash", "backend",
                        "model", "input", "schema", "output", "usage", "cost_usd", "budget_tokens",
                        "attempts", "skipped", "duration_s", "at", "provenance", "consensus",
                        "temperature", "seed", "response_format"}
    assert rec["consensus"] == {"agree": 1, "runs": 1, "verdict": "agreed"} == out["consensus"]
    assert rec["attempts"] == 1 and out["attempts"] == 1
    assert [s["backend"] for s in rec["skipped"]] == ["command"]   # unconfigured, reported
    assert out["skipped"] == rec["skipped"]
    assert not any("key" in k for k in rec)      # no key material may ever gain a field here
    assert rec["input_hash"] == hashlib.sha256(b'{"slice":"s-1"}').hexdigest()
    assert rec["prompt_hash"] == hashlib.sha256("Is this slice plausible?".encode()).hexdigest()
    assert rec["schema_hash"] == hashlib.sha256(b'{"type":"object"}').hexdigest()
    assert rec["output"] == out["output"] and rec["cost_usd"] is None and rec["duration_s"] >= 0
    assert rec["budget_tokens"] == DEFAULT_BUDGET_TOKENS and rec["provenance"] == out["provenance"]


def test_an_explicit_budget_is_recorded(tmp_path):
    judge(tmp_path, _call(budget_tokens=7))
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert rec["budget_tokens"] == 7


def test_an_identical_call_replays_without_recording_again(tmp_path):
    first = judge(tmp_path, _call())
    second = judge(tmp_path, _call())
    assert second["status"] == "replayed" and second["output"] == first["output"]
    assert second["usage"] == first["usage"] and second["provenance"]["replayed"] is True
    assert len(state_path(tmp_path, "judge.jsonl").read_text().splitlines()) == 1


def test_a_changed_input_or_prompt_version_calls_again(tmp_path):
    judge(tmp_path, _call())
    assert judge(tmp_path, _call(input={"slice": "s-2"}))["status"] == "ok"
    assert judge(tmp_path, _call(prompt_version="screen-v2"))["status"] == "ok"
    assert len(state_path(tmp_path, "judge.jsonl").read_text().splitlines()) == 3


def test_corrupt_lines_are_skipped(tmp_path):
    p = state_path(tmp_path, "judge.jsonl")
    p.parent.mkdir(parents=True)
    p.write_text("not json\n" + json.dumps({"prompt_version": "screen-v1"}) + "\n")
    out = judge(tmp_path, _call())   # no crash, no false replay
    assert out["status"] == "ok"


def test_effective_order_prefers_the_persons_order_then_command_then_hand_back():
    # unchosen: today's reader contract (a set command runs); api needs an explicit yes
    assert effective_order(False, False, ["hand-back"]) == ("command", "hand-back")
    # an explicit no is hand-back only, whatever the order says
    assert effective_order(True, False, ["api", "command", "hand-back"]) == ("hand-back",)
    assert effective_order(True, True, ["api", "hand-back"]) == ("api", "hand-back")
    assert effective_order(True, True, ["nope", "hand-back", "hand-back"]) == ("hand-back",)
    assert effective_order(True, True, []) == ("hand-back",)
    assert set(BACKENDS) == {"api", "command", "hand-back"}


@pytest.mark.parametrize("kw, message", [
    ({"call_id": ""}, "call_id"),
    ({"call_id": "  "}, "call_id"),
    ({"prompt_version": ""}, "prompt_version"),
    ({"prompt": ""}, "prompt"),
    ({"schema": []}, "schema"),
    ({"schema": {"type": "strnig"}}, "bad output schema"),
    ({"input": []}, "input"),
    ({"input": {"big": "x" * MAX_INPUT_BYTES}}, "bound"),
    ({"budget_tokens": -1}, "budget"),
    ({"budget_tokens": True}, "budget"),
    ({"budget_tokens": "50"}, "budget"),
])
def test_malformed_calls_are_refused(tmp_path, kw, message):
    with pytest.raises(JudgeRefused, match=message):
        judge(tmp_path, _call(**kw))


def test_the_budget_gate_fires():
    check_budget(10, 0)
    check_budget(10, 10)
    with pytest.raises(JudgeBudgetRefused, match="over budget"):
        check_budget(0, 5)
    with pytest.raises(JudgeRefused):   # a budget refusal is a refusal
        check_budget(3, 4)


def test_the_refusals_are_refusals():
    assert issubclass(JudgeBudgetRefused, JudgeRefused) and issubclass(JudgeRefused, Refusal)


def test_an_unchosen_tree_answers_hand_back(tmp_path):
    assert judge(tmp_path, _call())["provenance"]["backend"] == "hand-back"


def test_fresh_env_skips_replay_but_still_records(tmp_path, monkeypatch):
    judge(tmp_path, _call())
    monkeypatch.setenv("DEIXON_JUDGE_FRESH", "1")
    out = judge(tmp_path, _call())
    assert out["status"] == "ok"
    assert len(state_path(tmp_path, "judge.jsonl").read_text().splitlines()) == 2
    monkeypatch.setenv("DEIXON_JUDGE_FRESH", "  ")
    assert judge(tmp_path, _call())["status"] == "replayed"


def test_spend_sums_recorded_usage(tmp_path):
    assert spend(tmp_path) == {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": None}
    judge(tmp_path, _call())
    judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}))
    assert spend(tmp_path) == {"calls": 2, "tokens_in": 0, "tokens_out": 0, "cost_usd": None}


# ---------------------------------------------------------------- stage 2: configuration

def test_judge_command_prefers_the_general_setting_then_the_readers_alias(monkeypatch):
    assert judge_command() is None
    monkeypatch.setenv(READER_ENV, "claude -p")
    assert judge_command() == (READER_ENV, ["claude", "-p"])
    monkeypatch.setenv(JUDGE_ENV, "codex exec")
    assert judge_command() == (JUDGE_ENV, ["codex", "exec"])


def test_judge_command_refuses_unparseable_quoting(monkeypatch):
    monkeypatch.setenv(JUDGE_ENV, 'claude "unterminated')
    with pytest.raises(JudgeRefused, match="could not parse"):
        judge_command()


def test_read_key_needs_a_file_with_a_key_in_it(tmp_path, monkeypatch):
    assert read_key() is None
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "missing.key"))
    with pytest.raises(JudgeRefused, match="does not exist"):
        read_key()
    (tmp_path / "empty.key").write_text("  \n")
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "empty.key"))
    with pytest.raises(JudgeRefused, match="holds no key"):
        read_key()
    (tmp_path / "k.key").write_text("  sk-test\n")
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "k.key"))
    assert read_key() == "sk-test"


def test_backend_status_reports_each_backend_without_key_material(tmp_path, monkeypatch):
    st = backend_status()
    assert st["command"] == {"configured": False, "reason": f"not set: the person sets {JUDGE_ENV} "
                                                            f"(or {READER_ENV}) in the server's environment"}
    assert st["api"]["configured"] is False and KEY_ENV in st["api"]["reason"]
    assert st["hand-back"] == {"configured": True, "reason": "always available"}
    monkeypatch.setenv(JUDGE_ENV, "codex exec")
    (tmp_path / "k.key").write_text("sk-canary-backend")
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "k.key"))
    st = backend_status()
    assert st["command"] == {"configured": True, "reason": f"{JUDGE_ENV} is set"}
    assert st["api"]["configured"] is True
    assert "sk-canary-backend" not in json.dumps(st)


def test_a_malformed_command_is_reported_not_silent(monkeypatch):
    monkeypatch.setenv(JUDGE_ENV, 'claude "unterminated')
    st = backend_status()
    assert st["command"]["configured"] is False and "could not parse" in st["command"]["reason"]


# ---------------------------------------------------------------- stage 2: extraction and validation

JUDGE_SCHEMA = {"type": "object", "required": ["items"],
                "properties": {"items": {"type": "array"}, "nonce": {"type": "string"}}}


def test_extract_json_finds_the_object_in_chatter():
    assert _extract_json('{"a": 1}') == {"a": 1}
    fenced = 'Sure.\n```json\n{"nonce": "x", "items": []}\n```\nDone.'
    assert _extract_json(fenced) == {"nonce": "x", "items": []}
    bare = 'Here you go: {"nonce": "x", "items": []} thanks'
    assert _extract_json(bare) == {"nonce": "x", "items": []}
    assert _extract_json("no json here") is None
    assert _extract_json("[1, 2]") is None      # objects only: narrow answers are mappings
    assert _extract_json('{"a": }') is None


@pytest.mark.parametrize("obj", [
    {"items": []}, {"items": [1], "nonce": "n"}, {"items": [], "extra": True},
])
def test_schema_accepts_valid_objects(obj):
    assert _schema_error(JUDGE_SCHEMA, obj) is None


@pytest.mark.parametrize("obj, message", [
    ([], "must be an object"),
    ({"nonce": "n"}, "missing required 'items'"),
    ({"items": {}}, "items.*must be an array"),
    ({"items": [], "nonce": 7}, "nonce.*must be a string"),
])
def test_schema_rejects_bad_objects(obj, message):
    import re
    assert re.search(message, _schema_error(JUDGE_SCHEMA, obj))


def test_schema_checks_types_enums_and_nesting():
    assert _schema_error({"type": "string"}, 7) == "$ must be a string, got 7"
    assert _schema_error({"type": "integer"}, True) is not None     # bool is not an integer
    assert _schema_error({"type": "integer"}, 7) is None
    assert _schema_error({"type": "boolean"}, 1) is not None
    assert _schema_error({"enum": ["a", "b"]}, "c") == "$ must be one of ['a', 'b'], got 'c'"
    nested = {"type": "object", "properties": {"o": {"type": "object", "required": ["x"]}}}
    assert _schema_error(nested, {"o": {}}) == "$.o is missing required 'x'"
    assert _schema_error({"type": "object", "unknown_keyword": 1}, {}) is None   # ignored, forward-compatible
    assert _schema_error({"type": "string", "minLength": 1}, "") == \
        "$ must be at least 1 characters, got ''"
    assert _schema_error({"type": "string", "minLength": 1}, "x") is None
    with pytest.raises(JudgeRefused, match="minLength must be a non-negative integer"):
        jd._check_schema_shape({"type": "string", "minLength": -1})


# ---------------------------------------------------------------- stage 2: dispatch

def _policy_enabled(root, backends=("api", "command", "hand-back"), **kw):
    return _write_policy(root, {"enabled": True, "backends": list(backends),
                                "decided_by": dict(DECIDED), **kw})


def test_only_narrows_and_never_widens(tmp_path, monkeypatch):
    _policy_enabled(tmp_path)
    monkeypatch.setenv(JUDGE_ENV, f"{sys.executable} -c 'print(1)'")
    out = judge(tmp_path, _call(schema=None), only=("command",))
    assert out["provenance"]["backend"] == "command"
    (tmp_path / "k.key").write_text("sk-x")
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "k.key"))
    monkeypatch.delenv(JUDGE_ENV)          # unchosen tree below; api needs an explicit yes
    (tmp_path / ".deixon" / "policy.yaml").unlink()
    with pytest.raises(JudgeRefused, match="allows none of"):
        judge(tmp_path, _call(schema=None), only=("api",))
    with pytest.raises(JudgeRefused, match="narrows to nothing"):
        judge(tmp_path, _call(), only=())
    with pytest.raises(JudgeRefused, match="unknown backend"):
        judge(tmp_path, _call(), only=("nope",))


def test_replay_false_runs_again(tmp_path):
    judge(tmp_path, _call(), replay=False)
    out = judge(tmp_path, _call(), replay=False)
    assert out["status"] == "ok"
    assert len(state_path(tmp_path, "judge.jsonl").read_text().splitlines()) == 2


def test_all_unconfigured_backends_refuse_with_reasons(tmp_path):
    _policy_enabled(tmp_path, backends=("api",))
    with pytest.raises(JudgeRefused, match="no judge backend can answer"):
        judge(tmp_path, _call(schema=None))
    try:
        judge(tmp_path, _call(schema=None))
    except JudgeRefused as exc:
        assert KEY_ENV in str(exc)


# ---------------------------------------------------------------- stage 2: command backend

def _fake_script(tmp_path, name, body):
    p = tmp_path / name
    p.write_text("import json, os, sys\n" + body)
    return [sys.executable, str(p)]


def _counting_wrapper(tmp_path, monkeypatch, inner_body):
    """A fake command counting its runs in a log file; returns (command, log path)."""
    log = tmp_path / "runs.log"
    monkeypatch.setenv("FAKE_JUDGE_LOG", str(log))
    cmd = _fake_script(tmp_path, "fake.py",
                       'open(os.environ["FAKE_JUDGE_LOG"], "a").write("run\\n")\n' + inner_body)
    return cmd, log


def _runs(log):
    return len(log.read_text().splitlines()) if log.exists() else 0


def test_command_backend_answers_and_records(tmp_path, monkeypatch):
    cmd, _ = _counting_wrapper(tmp_path, monkeypatch, 'print(json.dumps({"items": [1]}))')
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("command",))
    assert out["status"] == "ok" and out["output"] == {"items": [1]}
    assert out["provenance"]["backend"] == "command"
    assert out["provenance"]["model"] == os.path.basename(sys.executable)
    assert out["usage"] == {"tokens_in": 0, "tokens_out": 0}
    assert out["skipped"] == []


def test_command_chatter_is_extracted_and_empty_retries(tmp_path, monkeypatch):
    cmd, log = _counting_wrapper(tmp_path, monkeypatch,
                                 'print("Sure.\\n```json\\n{\\"items\\": []}\\n```")')
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("command",))
    assert out["output"] == {"items": []} and _runs(log) == 1
    cmd, log = _counting_wrapper(tmp_path, monkeypatch, "pass")
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    (tmp_path / ".deixon" / "judge.jsonl").unlink()      # a fresh call, not a replay
    log.unlink()                                                  # and a fresh run count
    with pytest.raises(JudgeRefused, match="after 3 tries"):
        judge(tmp_path, _call(call_id="c-empty", schema=JUDGE_SCHEMA), only=("command",))
    assert _runs(log) == 3


def test_command_schema_invalid_retries_then_refuses(tmp_path, monkeypatch):
    cmd, log = _counting_wrapper(tmp_path, monkeypatch, 'print(json.dumps({"wrong": 1}))')
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    with pytest.raises(JudgeRefused, match="after 3 tries.*required"):
        judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("command",))
    assert _runs(log) == 3


def test_command_schema_none_returns_raw_text(tmp_path, monkeypatch):
    monkeypatch.setenv(JUDGE_ENV, f"{sys.executable} -c 'print(1)'")
    out = judge(tmp_path, _call(schema=None), only=("command",))
    assert out["output"] == {"text": "1\n"}


def test_command_runs_isolated_with_a_timeout_and_reports_failure(tmp_path):
    with pytest.raises(JudgeRefused, match="was not found"):
        _run_command(["/no/such/judge-binary"], "hi", timeout=5)
    with pytest.raises(JudgeRefused, match="ran past"):
        _run_command([sys.executable, "-c", "import time; time.sleep(5)"], "hi", timeout=0.5)
    with pytest.raises(JudgeRefused, match="exited 4"):
        _run_command([sys.executable, "-c", "import sys; sys.exit(4)"], "hi", timeout=5)
    (tmp_path / "m.py").write_text("import os\nprint(os.listdir('.'))\n")
    assert _run_command([sys.executable, str(tmp_path / "m.py")], "hi", timeout=30).strip() == "[]"


def test_command_timeout_does_not_retry(tmp_path, monkeypatch):
    cmd, log = _counting_wrapper(tmp_path, monkeypatch, "import time; time.sleep(5)")
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    with pytest.raises(JudgeRefused, match="ran past"):
        judge(tmp_path, _call(schema=None, timeout_s=0.5), only=("command",))
    assert _runs(log) == 1


def test_oversize_command_output_refuses(tmp_path, monkeypatch):
    cmd, _ = _counting_wrapper(tmp_path, monkeypatch, 'print("x" * 101000)')
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    with pytest.raises(JudgeRefused, match="over the .* record cap"):
        judge(tmp_path, _call(schema=None), only=("command",))


# ---------------------------------------------------------------- stage 2: api backend

def _stub_litellm(monkeypatch, script=None, version="1.111.0", cost=0.002):
    """A litellm module answering from a script (each entry a response dict or an exception)."""
    calls = []
    script = list(script or [])
    default = {"content": '{"items": []}', "prompt_tokens": 10, "completion_tokens": 5,
               "model": "anthropic/claude-x"}
    mod = types.ModuleType("litellm")
    mod.__version__ = version
    mod.telemetry = True

    def completion(**kw):
        calls.append(kw)
        item = script.pop(0) if script else default
        if callable(item):
            prompt = (kw.get("messages") or [{}])[0].get("content", "")
            item = item(prompt)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=item["content"]))],
            usage=SimpleNamespace(prompt_tokens=item["prompt_tokens"],
                                  completion_tokens=item["completion_tokens"],
                                  total_tokens=item["prompt_tokens"] + item["completion_tokens"]),
            model=item["model"])

    mod.completion = completion
    mod.completion_cost = lambda resp: cost
    monkeypatch.setitem(sys.modules, "litellm", mod)
    return calls


def _api_policy(root, provider="anthropic", model="claude-x", backends=("api", "hand-back"),
                allow=False, requires=True):
    return _write_policy(root, {"enabled": True, "backends": list(backends), "provider": provider,
                                "model": model, "allow_uncalibrated": allow,
                                "uncalibrated_requires_consensus": requires,
                                "decided_by": dict(DECIDED)})


def _key_file(tmp_path, monkeypatch, content="sk-test"):
    (tmp_path / "k.key").write_text(content)
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "k.key"))


def test_api_backend_answers_and_records(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("api",))
    assert out["status"] == "ok" and out["output"] == {"items": []}
    assert out["usage"] == {"tokens_in": 10, "tokens_out": 5}
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["model"] == "anthropic/claude-x"
    assert len(calls) == 1 and calls[0]["model"] == "anthropic/claude-x"
    assert calls[0]["api_key"] == "sk-test" and calls[0]["timeout"] == 120
    assert calls[0]["max_tokens"] == MAX_API_OUTPUT_TOKENS
    assert calls[0]["messages"] == [{"role": "user", "content": "Is this slice plausible?"}]
    assert sys.modules["litellm"].telemetry is False
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert rec["usage"] == {"tokens_in": 10, "tokens_out": 5} and rec["cost_usd"] == 0.002


def test_api_key_never_reaches_a_record_result_or_status(tmp_path, monkeypatch):
    from deixon_engine.judge import backend_status, spend
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch, "sk-canary-XYZ-123")
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("api",))
    blob = state_path(tmp_path, "judge.jsonl").read_text() + json.dumps(out) \
        + json.dumps(backend_status()) + json.dumps(spend(tmp_path))
    assert "sk-canary-XYZ-123" not in blob


def test_api_missing_litellm_refuses_with_install_instructions(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "litellm", None)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="judge extra"):
        judge(tmp_path, _call(schema=None), only=("api",))


def test_api_too_old_litellm_refuses(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch, version="1.0")
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="too old"):
        judge(tmp_path, _call(schema=None), only=("api",))


def test_api_provider_error_refuses_without_retry(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[Exception("bad key")])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="anthropic call failed: bad key"):
        judge(tmp_path, _call(schema=None), only=("api",))
    assert len(calls) == 1


def test_api_budget_refuses_before_calling(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeBudgetRefused, match="over budget"):
        judge(tmp_path, _call(schema=None, budget_tokens=1), only=("api",))
    assert calls == []


def test_api_needs_provider_and_model_in_policy(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch)
    _key_file(tmp_path, monkeypatch)
    _write_policy(tmp_path, {"enabled": True, "backends": ["api"], "decided_by": dict(DECIDED)})
    with pytest.raises(JudgeRefused, match="provider and model"):
        judge(tmp_path, _call(schema=None), only=("api",))


def test_api_retries_unparseable_then_succeeds(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[
        {"content": "thinking out loud, no json", "prompt_tokens": 10, "completion_tokens": 5,
         "model": "anthropic/claude-x"},
        {"content": '{"items": [1]}', "prompt_tokens": 10, "completion_tokens": 5,
         "model": "anthropic/claude-x"}])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("api",))
    assert out["output"] == {"items": [1]} and len(calls) == 2
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert rec["attempts"] == 2 and rec["usage"] == {"tokens_in": 20, "tokens_out": 10}


def test_bad_schemas_refuse_at_entry_not_after_retries(tmp_path):
    from deixon_engine.judge import _check_schema_shape
    with pytest.raises(JudgeRefused, match="bad output schema"):
        judge(tmp_path, _call(schema={"type": "strnig"}))
    with pytest.raises(JudgeRefused, match="must be a mapping"):
        _check_schema_shape([])
    with pytest.raises(JudgeRefused, match="properties must map"):
        _check_schema_shape({"properties": {"a": 1}})


def test_litellm_guard_refuses_directly(monkeypatch):
    from deixon_engine.judge import _litellm
    monkeypatch.setitem(sys.modules, "litellm", None)
    with pytest.raises(JudgeRefused, match="judge extra"):
        _litellm()


def test_run_api_refuses_directly(monkeypatch):
    from deixon_engine.judge import _run_api
    _stub_litellm(monkeypatch, script=[Exception("boom")])
    with pytest.raises(JudgeRefused, match="call failed: boom"):
        _run_api("openai", "g", "sk-x", "hi", timeout=5)


# ---------------------------------------------------------------- consensus

def _resp(n, **kw):
    d = {"content": json.dumps({"items": [n]}), "prompt_tokens": 10, "completion_tokens": 5,
         "model": "anthropic/claude-x"}
    d.update(kw)
    return d


def _jcall(**kw):
    args = dict(call_id="k1", prompt_version="v1", prompt="p", schema=JUDGE_SCHEMA,
                input={}, agree=2, max_runs=3)
    args.update(kw)
    return JudgeCall(**args)


@pytest.mark.parametrize("kw, message", [
    ({"agree": 0}, "agree"), ({"max_runs": 0}, "max_runs"), ({"agree": 3, "max_runs": 2}, "agree"),
    ({"agree": True}, "agree"), ({"max_runs": "3"}, "max_runs"), ({"compare": 7}, "compare"),
])
def test_consensus_settings_are_validated(tmp_path, kw, message):
    with pytest.raises(JudgeRefused, match=message):
        judge(tmp_path, _jcall(**kw))


def test_agreement_stops_early_and_first_agreer_wins(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[_resp(1), _resp(1), _resp(2)])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _jcall(), only=("api",))
    assert out["status"] == "ok" and out["output"] == {"items": [1]} and len(calls) == 2
    assert out["consensus"] == {"agree": 2, "runs": 2, "verdict": "agreed"}


def test_third_run_breaks_toward_a_majority(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[_resp(1), _resp(2), _resp(1)])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _jcall(), only=("api",))
    assert out["status"] == "ok" and out["output"] == {"items": [1]} and len(calls) == 3
    assert out["consensus"]["verdict"] == "agreed" and out["usage"] == {"tokens_in": 30, "tokens_out": 15}


def test_three_way_split_escalates_with_all_outputs(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[_resp(1), _resp(2), _resp(3)])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _jcall(), only=("api",))
    assert out["status"] == "split" and len(calls) == 3
    assert out["output"] == {"split": [{"items": [1]}, {"items": [2]}, {"items": [3]}]}
    assert out["consensus"] == {"agree": 2, "runs": 3, "verdict": "split"}
    again = judge(tmp_path, _jcall())
    assert again["status"] == "replayed" and again["output"] == out["output"]
    assert again["consensus"]["verdict"] == "split"


def test_custom_comparator_decides_agreement(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch, script=[_resp(1), _resp(1, content=json.dumps({"items": [1], "n": 2}))])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    same_items = lambda a, b: a["items"] == b["items"]
    out = judge(tmp_path, _jcall(compare=same_items), only=("api",))
    assert out["status"] == "ok" and out["output"] == {"items": [1]} and len(calls) == 2


def test_consensus_budget_covers_all_runs_upfront(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeBudgetRefused, match="over budget"):
        judge(tmp_path, _jcall(budget_tokens=100), only=("api",))
    assert calls == []


def test_consensus_needs_a_model_backend(tmp_path):
    with pytest.raises(JudgeRefused, match="needs a model backend"):
        judge(tmp_path, _jcall(), only=("hand-back",))


def test_old_records_replay_as_single_agreed_runs(tmp_path):
    rec = {"call_id": "c0", "prompt_version": "screen-v1", "prompt_hash": "h", "input_hash": "i",
           "schema_hash": "s", "backend": "hand-back", "model": None, "input": {"slice": "s-1"},
           "schema": {"type": "object"}, "output": {"x": 1}, "usage": {"tokens_in": 0, "tokens_out": 0},
           "cost_usd": None, "budget_tokens": 50000, "attempts": 1, "skipped": [],
           "duration_s": 0.0, "at": 0.0,
           "provenance": {"backend": "hand-back", "model": None, "prompt_hash": "h", "input_hash": "i"}}
    import hashlib
    call = _call()
    rec["prompt_hash"] = hashlib.sha256(call.prompt.encode()).hexdigest()
    rec["input_hash"] = hashlib.sha256(b'{"slice":"s-1"}').hexdigest()
    rec["schema_hash"] = hashlib.sha256(b'{"type":"object"}').hexdigest()
    rec["provenance"]["prompt_hash"] = rec["prompt_hash"]
    rec["provenance"]["input_hash"] = rec["input_hash"]
    p = state_path(tmp_path, "judge.jsonl")
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(rec) + "\n")
    out = judge(tmp_path, call)
    assert out["status"] == "replayed" and out["output"] == {"x": 1}
    assert out["consensus"] == {"agree": 1, "runs": 1, "verdict": "agreed"}


def test_probe_api_records_a_successful_probe(tmp_path, monkeypatch):
    from deixon_engine.judge import probe_api
    calls = _stub_litellm(monkeypatch)
    out = probe_api(tmp_path, "anthropic", "claude-x", "sk-test")
    assert out["status"] == "ok" and out["provenance"]["model"] == "anthropic/claude-x"
    assert calls[0]["temperature"] == 0.0 and "seed" not in calls[0]   # verification wants determinism
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert rec["prompt_version"] == "judge-probe-v1" and rec["output"] == {"items": []}
    assert rec["temperature"] == 0.0 and rec["seed"] is None


def test_probe_api_refuses_an_unusable_answer(tmp_path, monkeypatch):
    from deixon_engine.judge import probe_api
    _stub_litellm(monkeypatch, script=[{"content": "junk", "prompt_tokens": 1, "completion_tokens": 1,
                                        "model": "m"}])
    with pytest.raises(JudgeRefused, match="no usable answer"):
        probe_api(tmp_path, "anthropic", "claude-x", "sk-test")


# ---------------------------------------------------------------- sampling controls

@pytest.mark.parametrize("kw, message", [
    ({"temperature": "hot"}, "temperature"),
    ({"temperature": True}, "temperature"),
    ({"seed": 1.5}, "seed"),
    ({"seed": True}, "seed"),
    ({"seed": -1}, "seed"),
])
def test_sampling_settings_are_validated(tmp_path, kw, message):
    with pytest.raises(JudgeRefused, match=message):
        judge(tmp_path, _call(**kw))


def test_api_passes_sampling_controls_and_omits_unset(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    judge(tmp_path, _call(schema=JUDGE_SCHEMA, temperature=0.2, seed=7), only=("api",))
    assert calls[0]["temperature"] == 0.2 and calls[0]["seed"] == 7
    judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}, schema=JUDGE_SCHEMA), only=("api",))
    assert "temperature" not in calls[1] and "seed" not in calls[1]


def test_sampling_controls_join_replay_identity_and_record(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    base = dict(schema=JUDGE_SCHEMA, temperature=0.2, seed=7)
    assert judge(tmp_path, _call(**base), only=("api",))["status"] == "ok"
    other_temp = _call(call_id="c2", schema=JUDGE_SCHEMA, temperature=0.9, seed=7)
    assert judge(tmp_path, other_temp, only=("api",))["status"] == "ok"
    same = _call(call_id="c3", schema=JUDGE_SCHEMA, temperature=0.2, seed=7)
    assert judge(tmp_path, same, only=("api",))["status"] == "replayed"
    other_seed = _call(call_id="c4", schema=JUDGE_SCHEMA, temperature=0.2, seed=8)
    assert judge(tmp_path, other_seed, only=("api",))["status"] == "ok"
    recs = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert [(r["temperature"], r["seed"]) for r in recs] == [(0.2, 7), (0.9, 7), (0.2, 8)]


def test_command_backend_ignores_sampling_but_records_it(tmp_path, monkeypatch):
    monkeypatch.setenv(JUDGE_ENV, f"{sys.executable} -c 'print(1)'")
    out = judge(tmp_path, _call(schema=None, temperature=0.0, seed=1), only=("command",))
    assert out["status"] == "ok" and out["output"] == {"text": "1\n"}
    (rec,) = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert rec["temperature"] == 0.0 and rec["seed"] == 1


# ---------------------------------------------------------------- constrained decoding

def test_response_format_sent_iff_schema_present(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("api",))
    rf = calls[0].get("response_format")
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["name"] == "screen-v1" and rf["json_schema"]["schema"] == JUDGE_SCHEMA
    judge(tmp_path, _call(call_id="c2", schema=None, input={"s": "x"}), only=("api",))
    assert "response_format" not in calls[1]


def test_record_reflects_response_format(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    judge(tmp_path, _call(schema=JUDGE_SCHEMA), only=("api",))
    judge(tmp_path, _call(call_id="c2", schema=None, input={"s": "x"}), only=("api",))
    recs = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert recs[0]["response_format"]["json_schema"]["strict"] is True
    assert recs[1]["response_format"] is None
    assert "response_format" in recs[0]


def test_probe_sends_response_format(tmp_path, monkeypatch):
    from deixon_engine.judge import probe_api
    calls = _stub_litellm(monkeypatch)
    probe_api(tmp_path, "anthropic", "claude-x", "sk-test")
    rf = calls[0].get("response_format")
    assert rf["json_schema"] == {"name": "judge-probe-v1", "schema": {"type": "object"}, "strict": True}


def test_replay_matches_prompt_and_schema_bytes(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    base = dict(schema=JUDGE_SCHEMA)
    assert judge(tmp_path, _call(**base), only=("api",))["status"] == "ok"
    other_prompt = _call(call_id="c2", prompt="Something else?", **base)
    assert judge(tmp_path, other_prompt, only=("api",))["status"] == "ok"
    other_schema = _call(call_id="c3", schema={"type": "object"})
    assert judge(tmp_path, other_schema, only=("api",))["status"] == "ok"
    same = _call(call_id="c4", **base)
    assert judge(tmp_path, same, only=("api",))["status"] == "replayed"


def _table(screen, tier=None, **kw):
    entry = {"calibrated": [], "refuted": []}
    if tier is not None:
        entry["tier"] = tier
    entry.update(kw)
    return {"version": 1, "judgments": {screen: entry}}


def test_api_skipped_when_model_not_calibrated_falls_through_to_hand_back(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", calibrated=[{"model": "anthropic/claude-y", "measured": "2026-11-27",
                                               "bar": "screens slices like the readers"}]))
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api", "hand-back"))
    assert calls == []                                     # the api backend never ran
    assert out["provenance"]["backend"] == "hand-back"
    skipped = {s["backend"]: s["reason"] for s in out["skipped"]}
    assert "anthropic/claude-x" in skipped["api"] and "screen-v1" in skipped["api"]


def test_a_refuted_model_is_skipped_with_its_result_named(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", refuted=[{"model": "anthropic/claude-x", "measured": "2026-11-27",
                                            "result": "invented findings"}]))
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api", "hand-back"))
    assert calls == [] and out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "refuted" in reason and "invented findings" in reason


def test_an_unknown_prompt_version_answers_but_flags_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: {"version": 1, "judgments": {}})
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api",))
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["uncalibrated-judgment"] is True


def test_a_calibrated_model_answers_with_no_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", calibrated=[{"model": "anthropic/claude-x", "measured": "2026-11-27",
                                               "bar": "screens slices like the readers"}]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api",))
    assert out["provenance"]["backend"] == "api"
    assert "uncalibrated-judgment" not in out["provenance"]


def test_a_broken_calibration_table_refuses_the_api_backend(tmp_path, monkeypatch):
    bad = tmp_path / "calibrated.json"
    bad.write_text("not json")
    with pytest.raises(JudgeRefused, match="calibration"):
        jd._read_table(bad)
    with pytest.raises(JudgeRefused, match="not JSON"):
        jd._parse_table("not json", "test-table")
    bad.write_text(json.dumps({"version": 2, "judgments": {}}))
    with pytest.raises(JudgeRefused, match="calibration"):
        jd._read_table(bad)

    import importlib.resources as _res

    class _Missing:
        def joinpath(self, name):
            raise OSError("no table here")

    monkeypatch.setattr(_res, "files", lambda pkg: _Missing())
    with pytest.raises(JudgeRefused, match="unreadable"):
        jd._calibration_table()

    def broken():
        raise JudgeRefused("the shipped judge calibration table is unreadable: boom")

    monkeypatch.setattr(jd, "_calibration_table", broken)
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="calibration"):
        judge(tmp_path, _call(), only=("api",))


# ------------------------------------------------------- stage 3a: the override

OTHER = {"model": "anthropic/claude-y", "measured": "2026-11-27", "bar": "screens like the readers"}


def test_policy_allow_answers_an_unlisted_model_flagged_with_its_source(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table("screen-v1", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path, allow=True)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(compare=lambda a, b: a == b), only=("api",))
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["uncalibrated-model"] is True
    assert out["provenance"]["allow_source"] == "policy"


def test_call_allow_widens_and_call_deny_narrows_one_call(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table("screen-v1", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(allow_uncalibrated=True, compare=lambda a, b: a == b),
                only=("api",), replay=False)
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["allow_source"] == "call"
    _api_policy(tmp_path, allow=True)
    out = judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}, allow_uncalibrated=False),
                only=("api", "hand-back"), replay=False)
    assert out["provenance"]["backend"] == "hand-back"
    assert [s["backend"] for s in out["skipped"]] == ["api"]


def test_refuted_stays_hard_under_allow(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", refuted=[{"model": "anthropic/claude-x", "measured": "2026-11-27",
                                            "result": "invented findings"}]))
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path, allow=True)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(allow_uncalibrated=True), only=("api", "hand-back"))
    assert calls == [] and out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "refuted" in reason


@pytest.mark.parametrize("kw, message", [
    ({"allow_uncalibrated": "yes"}, "allow_uncalibrated"),
    ({"allow_uncalibrated": 1}, "allow_uncalibrated"),
])
def test_call_allow_is_validated(tmp_path, kw, message):
    with pytest.raises(JudgeRefused, match=message):
        judge(tmp_path, _call(**kw))


# ------------------------------------------------- stage 3b: failure fallthrough

def test_api_failure_falls_through_to_hand_back(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch, script=[Exception("boom")])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api", "hand-back"))
    assert out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "boom" in reason
    assert out["usage"] == {"tokens_in": 0, "tokens_out": 0} and out["attempts"] == 1


def test_unusable_api_output_falls_through_after_retries_carrying_spend(tmp_path, monkeypatch):
    bad = {"content": "not json", "prompt_tokens": 10, "completion_tokens": 5,
           "model": "anthropic/claude-x"}
    _stub_litellm(monkeypatch, script=[dict(bad) for _ in range(3)])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api", "hand-back"))
    assert out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "not usable after 3 tries" in reason
    assert out["usage"] == {"tokens_in": 30, "tokens_out": 15} and out["attempts"] == 4


def test_budget_exhausted_on_api_falls_through_to_free_hand_back(tmp_path, monkeypatch):
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(budget_tokens=5), only=("api", "hand-back"))
    assert calls == []                                     # the worst-case check fires first
    assert out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "over budget" in reason


def test_all_backends_failing_surfaces_first_error_with_spend_and_trail(tmp_path, monkeypatch):
    _stub_litellm(monkeypatch, script=[Exception("boom")])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused) as ei:
        judge(tmp_path, _call(), only=("api",))
    assert "could answer" in str(ei.value) and "boom" in str(ei.value)
    assert "0 tokens spent" in str(ei.value) and "api" in str(ei.value)


def test_fallthrough_restarts_consensus_and_notes_dropped_partials(tmp_path, monkeypatch):
    good = {"content": '{"items": []}', "prompt_tokens": 10, "completion_tokens": 5,
            "model": "anthropic/claude-x"}
    _stub_litellm(monkeypatch, script=[good, Exception("boom")])
    cmd, log = _counting_wrapper(tmp_path, monkeypatch, 'print(json.dumps({"items": [1]}))')
    monkeypatch.setenv(JUDGE_ENV, " ".join(cmd))
    _api_policy(tmp_path, backends=("api", "command", "hand-back"))
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema=JUDGE_SCHEMA, agree=2, max_runs=3), only=("api", "command"))
    assert out["provenance"]["backend"] == "command"
    assert out["consensus"] == {"agree": 2, "runs": 2, "verdict": "agreed"}
    assert out["output"] == {"items": [1]} and _runs(log) == 2
    assert out["usage"] == {"tokens_in": 10, "tokens_out": 5} and out["attempts"] == 3
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "boom" in reason and "1 partial output dropped" in reason


# ------------------------------------------------- tiers + unproven consensus

def test_verified_tier_answers_unlisted_with_tier_marker_and_upgraded_consensus(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="verified", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(compare=lambda a, b: a == b), only=("api",))
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["uncalibrated-model"] is True
    assert out["provenance"]["tier"] == "verified"
    assert "allow_source" not in out["provenance"]
    assert out["provenance"]["consensus-upgraded"] is True
    assert out["consensus"] == {"agree": 2, "runs": 2, "verdict": "agreed"}
    assert out["attempts"] == 2


def test_upgrade_without_compare_is_refused_not_silently_exact_matched(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="verified", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="explicit compare"):
        judge(tmp_path, _call(), only=("api",))


def test_explicit_call_deny_blocks_tier_leniency(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="verified", calibrated=[OTHER]))
    calls = _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(allow_uncalibrated=False), only=("api", "hand-back"))
    assert calls == [] and out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "forbids" in reason and "screen-v1" in reason


def test_garbage_tier_and_refuted_on_verified_tier_stay_strict(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="whatever", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api", "hand-back"), replay=False)
    assert out["provenance"]["backend"] == "hand-back"      # unknown tier reads unverified
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", tier="verified",
        refuted=[{"model": "anthropic/claude-x", "measured": "2026-11-27", "result": "bad"}]))
    out = judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}), only=("api", "hand-back"),
                replay=False)
    assert out["provenance"]["backend"] == "hand-back"
    (reason,) = [s["reason"] for s in out["skipped"] if s["backend"] == "api"]
    assert "refuted" in reason


def test_proven_and_unknown_answers_stay_single(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: _table(
        "screen-v1", calibrated=[{"model": "anthropic/claude-x", "measured": "2026-11-27",
                                               "bar": "b"}]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api",), replay=False)
    assert out["attempts"] == 1 and "consensus-upgraded" not in out["provenance"]
    monkeypatch.setattr(jd, "_calibration_table", lambda: {"version": 1, "judgments": {}})
    out = judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}), only=("api",), replay=False)
    assert out["attempts"] == 1 and out["provenance"]["uncalibrated-judgment"] is True
    assert "consensus-upgraded" not in out["provenance"]


def test_unknown_versions_ignore_allow_and_deny(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table", lambda: {"version": 1, "judgments": {}})
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(allow_uncalibrated=True), only=("api",), replay=False)
    assert out["provenance"]["uncalibrated-judgment"] is True
    assert "uncalibrated-model" not in out["provenance"] and "allow_source" not in out["provenance"]
    out = judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}, allow_uncalibrated=False),
                only=("api",), replay=False)
    assert out["provenance"]["backend"] == "api"
    assert out["provenance"]["uncalibrated-judgment"] is True


def test_policy_false_disables_the_upgrade(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="verified", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path, requires=False)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(), only=("api",))
    assert out["attempts"] == 1 and out["provenance"]["tier"] == "verified"
    assert "consensus-upgraded" not in out["provenance"]


def test_upgraded_budget_names_the_upgrade_as_cause(tmp_path, monkeypatch):
    monkeypatch.setattr(jd, "_calibration_table",
                        lambda: _table("screen-v1", tier="verified", calibrated=[OTHER]))
    _stub_litellm(monkeypatch)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeBudgetRefused, match="consensus-upgraded"):
        judge(tmp_path, _call(budget_tokens=9000, compare=lambda a, b: a == b), only=("api",))
    _api_policy(tmp_path, requires=False)          # the same budget fits a single run
    out = judge(tmp_path, _call(call_id="c2", input={"slice": "s-2"}), only=("api",))
    assert out["provenance"]["backend"] == "api" and out["attempts"] == 1
