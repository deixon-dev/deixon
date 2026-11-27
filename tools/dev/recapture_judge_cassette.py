#!/usr/bin/env python3
"""Re-record the judge api-backend cassette (tests/test_judge_cassette.py).

Makes real litellm completion calls through the engine's own ``_run_api`` and
records request kwargs + the response object's dumped fields + cost + versions
to ``tests/fixtures/judge/litellm_completion.json``. The replay tests pin those
bytes, so the field paths the engine reads are real ones.

Needs the judge extra (``pip install "deixon-engine[judge]"``) and a local
ollama backend with a pulled model (no provider key, no cost). Re-record when
LITELLM_MIN moves or the backend's litellm touchpoints change.

Provider choice needs no cassette of its own: the backend has no
provider-specific branches, so any backend exercises the same code;
credentials and model names stay the person's own ``probe_api`` check.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import litellm  # noqa: E402
from importlib.metadata import version as _dist_version  # noqa: E402

from deixon_engine import judge as J  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "judge" / "litellm_completion.json"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="qwen2.5-coder:7b", help="ollama model tag (must be pulled)")
    ap.add_argument("--out", type=Path, default=OUT, help="cassette path to write")
    a = ap.parse_args()

    calls: list = []
    orig = litellm.completion

    def spy(**kw):
        calls.append(kw)
        return orig(**kw)

    litellm.completion = spy

    rf = J._response_format({"type": "object", "required": ["items"],
                                     "properties": {"items": {"type": "array"}}}, "screen-v1")

    def one(prompt, response_format=None):
        text, usage, cost = J._run_api("ollama", a.model, "sk-test-cassette", prompt, timeout=120,
                                       response_format=response_format)
        kw = dict(calls[-1])
        assert kw.pop("api_key") == "sk-test-cassette"
        return text, usage, cost, kw

    prose = one("In one sentence: what is a thread pool?")
    exact = one('Reply with exactly: {"items": []}', response_format=rf)
    resp = orig(model=f"ollama/{a.model}",
                messages=[{"role": "user", "content": 'Reply with exactly: {"items": []}'}],
                api_key="sk-test-cassette", timeout=120, max_tokens=8000, response_format=rf)
    try:
        litellm.telemetry = False
        telemetry_ok = True
    except AttributeError:
        telemetry_ok = False

    def dump(r):
        if hasattr(r, "model_dump"):
            return json.loads(json.dumps(r.model_dump(), default=str))
        return json.loads(json.dumps(r.to_dict(), default=str))

    def types(r):
        out = {"response": type(r).__name__}
        try:
            out["choice"] = type(r.choices[0]).__name__
            out["message"] = type(r.choices[0].message).__name__
            out["usage"] = type(r.usage).__name__
        except Exception:
            pass
        return out

    cassette = {
        "meta": {
            "litellm_version": _dist_version("litellm"),
            "litellm_min_required": list(J.LITELLM_MIN),
            "model": f"ollama/{a.model}",
            "telemetry_assignable": telemetry_ok,
            "response_types": types(resp),
        },
        "request": exact[3],
        "response": dump(resp),
        "usage": exact[1],
        "cost": exact[2],
        "prose_text": prose[0],
        "exact_text": exact[0],
    }
    if prose[0].strip().startswith("{"):
        print("warning: prose call came back parseable; re-run for a retry fixture", file=sys.stderr)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(cassette, indent=1) + "\n")
    print("wrote", a.out)


main()
