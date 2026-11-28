"""The api backend against a recorded real litellm round-trip.

``tests/fixtures/judge/litellm_completion.json`` holds one real completion call
(ollama backend, local, free) made through the engine's own ``_run_api``: the
request kwargs as the engine sent them, the response object's dumped fields,
its usage and cost, and the litellm version. These tests replay those bytes
instead of a hand-written fake, so the field paths the engine reads
(``choices[0].message.content``, ``usage.prompt_tokens``/``completion_tokens``)
are real ones, and the kwargs are ones a real ``completion()`` accepted.

Provider/model choice needs no cassette of its own: the backend has no
provider-specific branches (the model string is interpolated, nothing else),
so ollama exercises the same code any provider would; credentials and model
names stay the person's own ``probe_api`` check. Content strings vary freely
(the engine's JSON parsing is content-agnostic): mutated envelopes below keep
the recorded envelope and swap only the content, except where a test names
the mutation it pins.

Re-record when LITELLM_MIN moves or the backend's litellm touchpoints change:
run ``tools/dev/recapture_judge_cassette.py`` with ollama up and a model
pulled, and confirm the new cassette's response still carries the fields
``_run_api`` reads.

The last test below is the live complement: with ``DEIXON_JUDGE_LIVE=1`` and a
reachable ollama it makes a real call through ``judge()`` and asserts the
envelope (success, non-empty content, sane usage and cost). It never runs in
CI (no ollama there) and asserts nothing about content, which sampling
controls. Provider-specific behavior stays the person's own ``probe_api``.
"""
import copy
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.judge import (
    KEY_ENV,
    LITELLM_MIN,
    JudgeCall,
    JudgeRefused,
    judge,
)
from deixon_engine.layout import state_path
from test_judge_policy import DECIDED, _write as _write_policy

FIX = Path(__file__).resolve().parent / "fixtures" / "judge" / "litellm_completion.json"


def _cassette():
    return json.loads(FIX.read_text())


def _ns(obj):
    if isinstance(obj, dict):
        return SimpleNamespace(**{k: _ns(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return [_ns(v) for v in obj]
    return obj


def _replay(monkeypatch, script, version=None, cost=None):
    """A litellm module replaying cassette envelopes. Each script entry is a content
    string, a (content, envelope-mutation) pair, or a callable taking the prompt and
    returning the content; the mutation edits the recorded envelope dict before it is
    served (use it to pin one defensive branch at a time)."""
    data = _cassette()
    calls = []
    pending = list(script)
    mod = types.ModuleType("litellm")
    mod.__version__ = version if version is not None else data["meta"]["litellm_version"]
    mod.telemetry = True

    def completion(**kw):
        calls.append(kw)
        entry = pending.pop(0) if pending else data["exact_text"]
        if callable(entry):
            prompt = (kw.get("messages") or [{}])[0].get("content", "")
            entry = entry(prompt)
        content, mutate = entry if isinstance(entry, tuple) else (entry, None)
        env = copy.deepcopy(data["response"])
        env["choices"][0]["message"]["content"] = content
        if mutate:
            mutate(env)
        return _ns(env)

    mod.completion = completion
    mod.completion_cost = lambda resp: data["cost"] if cost is None else cost
    monkeypatch.setitem(sys.modules, "litellm", mod)
    return calls


def _call(**kw):
    args = dict(call_id="c1", prompt_version="screen-v1", prompt="Is this slice plausible?",
                schema={"type": "object"}, input={"slice": "s-1"})
    args.update(kw)
    return JudgeCall(**args)


def _api_policy(root):
    return _write_policy(root, {"enabled": True, "backends": ["api", "hand-back"],
                                "provider": "ollama", "model": "qwen2.5-coder:7b",
                                "decided_by": dict(DECIDED)})


def _key_file(tmp_path, monkeypatch, content="sk-test"):
    (tmp_path / "k.key").write_text(content)
    monkeypatch.setenv(KEY_ENV, str(tmp_path / "k.key"))


def _recorded(root):
    lines = state_path(root, "judge.jsonl").read_text().splitlines()
    assert len(lines) == 1
    return json.loads(lines[0])


def test_replay_answers_and_records_real_usage_cost_and_kwargs(tmp_path, monkeypatch):
    data = _cassette()
    calls = _replay(monkeypatch, [data["exact_text"]])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema={"type": "object", "required": ["items"],
                                        "properties": {"items": {"type": "array"}}}),
                only=("api",))
    assert out["output"] == {"items": []}
    assert out["usage"] == {"tokens_in": data["usage"]["tokens_in"],
                            "tokens_out": data["usage"]["tokens_out"]}
    assert out["usage"]["tokens_in"] > 0                       # real counts, not stub constants
    assert len(calls) == 1
    for k, v in data["request"].items():
        if k == "messages":
            continue                                           # the prompt varies per call, by design
        assert calls[0][k] == v, k                             # kwargs a real call accepted
    assert calls[0]["messages"] == [{"role": "user", "content": "Is this slice plausible?"}]
    assert calls[0]["api_key"] == "sk-test"
    assert set(calls[0]) == set(data["request"]) | {"api_key"}   # no kwarg the cassette never saw
    rec = _recorded(tmp_path)
    assert rec["usage"] == out["usage"] and rec["cost_usd"] == data["cost"]


def test_replay_retries_recorded_prose_then_succeeds(tmp_path, monkeypatch):
    data = _cassette()
    calls = _replay(monkeypatch, [data["prose_text"], data["exact_text"]])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema={"type": "object", "required": ["items"],
                                        "properties": {"items": {"type": "array"}}}),
                only=("api",))
    assert out["output"] == {"items": []} and len(calls) == 2
    rec = _recorded(tmp_path)
    assert rec["attempts"] == 2
    assert rec["usage"] == {"tokens_in": 2 * data["usage"]["tokens_in"],
                            "tokens_out": 2 * data["usage"]["tokens_out"]}


def test_replay_without_usage_records_zeros(tmp_path, monkeypatch):
    def drop_usage(env):
        del env["usage"]

    data = _cassette()
    _replay(monkeypatch, [(data["exact_text"], drop_usage)])
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    out = judge(tmp_path, _call(schema={"type": "object", "required": ["items"],
                                        "properties": {"items": {"type": "array"}}}),
                only=("api",))
    assert out["output"] == {"items": []}
    assert out["usage"] == {"tokens_in": 0, "tokens_out": 0}


def test_replay_with_no_choices_refuses_after_three_tries(tmp_path, monkeypatch):
    def drop_choices(env):
        env["choices"] = []

    data = _cassette()
    calls = _replay(monkeypatch, [(data["exact_text"], drop_choices)] * 3)
    _api_policy(tmp_path)
    _key_file(tmp_path, monkeypatch)
    with pytest.raises(JudgeRefused, match="not usable after 3 tries: empty answer"):
        judge(tmp_path, _call(schema={"type": "object", "required": ["items"],
                                      "properties": {"items": {"type": "array"}}}),
              only=("api",))
    assert len(calls) == 3


def test_cassette_meets_the_version_floor():
    data = _cassette()
    nums = tuple(int(p) for p in data["meta"]["litellm_version"].split(".")[:2])
    assert nums >= tuple(LITELLM_MIN)


def test_version_falls_back_to_installed_metadata_without_dunder_version(monkeypatch):
    """Real litellm lost ``__version__``; the gate reads installed metadata then."""
    import importlib.metadata

    from deixon_engine.judge import _litellm

    mod = types.ModuleType("litellm")          # no __version__ attribute, like the real one
    monkeypatch.setitem(sys.modules, "litellm", mod)
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "1.0")
    with pytest.raises(JudgeRefused, match="too old"):
        _litellm()
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "1.200.0")
    assert _litellm() is mod


def _live_model():
    """A model tag for the live test, or the reason to skip: no flag, no judge
    extra, unreachable ollama, or no pulled model. Stdlib HTTP only."""
    import os
    import urllib.request

    if os.environ.get("DEIXON_JUDGE_LIVE") != "1":
        return None, "needs DEIXON_JUDGE_LIVE=1"
    if os.environ.get("DEIXON_JUDGE_LIVE_MODEL"):
        return os.environ["DEIXON_JUDGE_LIVE_MODEL"], None
    import importlib.util

    if importlib.util.find_spec("litellm") is None:
        return None, "needs the judge extra installed"
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=10) as r:
            tags = json.loads(r.read()).get("models", [])
    except Exception:
        return None, "ollama not reachable at localhost:11434"
    names = [m["name"] for m in tags if m.get("name")]
    if not names:
        return None, "ollama has no pulled model"
    return names[0], None


def test_live_ollama_round_trip_envelope(tmp_path, monkeypatch):
    model, why = _live_model()
    if model is None:
        pytest.skip(why)
    _write_policy(tmp_path, {"enabled": True, "backends": ["api", "hand-back"],
                             "provider": "ollama", "model": model,
                             "decided_by": dict(DECIDED)})
    _key_file(tmp_path, monkeypatch, "sk-live-test-unused")
    out = judge(tmp_path, _call(prompt="Reply with exactly: {}", schema=None), only=("api",))
    assert out["status"] == "ok" and out["provenance"]["backend"] == "api"
    assert isinstance(out["output"]["text"], str) and out["output"]["text"].strip()
    assert out["usage"]["tokens_in"] > 0 and out["usage"]["tokens_out"] >= 0
    rec = _recorded(tmp_path)
    assert rec["cost_usd"] is None or isinstance(rec["cost_usd"], float)
