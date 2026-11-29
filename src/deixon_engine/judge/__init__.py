"""One interface for narrow model judgements, with several backends.

Each judgement the engine needs becomes a judge call: a fixed prompt (versioned
with this code), a JSON output schema, and a small bounded input (one slice, one
finding, one question). How the call gets answered is the person's configured
backend order (``survey/policy.py``'s ``judge:`` section); whichever backend
answers, the engine owns the prompt, the schema, validation, the recorded
hash-keyed response, and the provenance label.

Backends: ``hand-back`` returns the brief to the person's agent (as today; always
available, the default, needing no key); ``command`` runs the person's agent CLI in an
empty folder with only the brief; ``api`` calls the provider named in the policy through
the LiteLLM judge extra with the person's key. A judge output is a proposal, never a
verdict (Rule 5): it can rank, screen or ask, but never confirm, refute or drop.

Spending rules, enforced here: the api backend never answers without an explicit yes
(a key alone is not consent); every attempt shares the call's token budget (refused
before a call it cannot afford); the key is read fresh per call and never logged,
recorded or echoed.

Sampling controls (``temperature``, ``seed``) ride on the call: the api backend passes
set values through and omits unset ones (provider default); the command backend cannot
honor them (the caller's command owns sampling). Both join replay identity and the record.
Sampling is per-call only, deliberately: variance is each caller's tactic (the probe pins 0,
readers keep the default), not a project constraint, so there are no policy defaults.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path

#: backends a call may name (``survey/policy.py`` validates the order against these).
BACKENDS = ("api", "command", "hand-back")

#: the person's judge command (the server's environment, so the agent cannot change it).
JUDGE_ENV = "DEIXON_JUDGE_COMMAND"
#: readers' alias for it: existing fresh-reader setups keep working unchanged.
READER_ENV = "DEIXON_READER_COMMAND"
#: names the file holding the provider key (the key itself never sits in config or env).
KEY_ENV = "DEIXON_JUDGE_KEY"

#: oldest LiteLLM the api backend trusts (its completion shape is what the arm reads).
LITELLM_MIN = (1, 111)

#: tries per call (parse and schema failures only; transport errors fail fast, unretried).
MAX_ATTEMPTS = 3
#: one api answer may use this many output tokens (narrow schema-bound answers; bigger
#: work is chunked by the caller).
MAX_API_OUTPUT_TOKENS = 8000

#: constrained decoding is strict: providers that cannot enforce the schema refuse loudly
#: instead of answering unconstrained (a silent fallback would reintroduce the failure class).
STRICT_JSON_SCHEMA = True
#: a model answer bigger than this is refused, never truncated (hand-back is engine-built
#: from the validated input, so bounded by construction and exempt).
MAX_OUTPUT_BYTES = 100_000

#: per-call token cap when neither the call nor the policy sets one.
DEFAULT_BUDGET_TOKENS = 50_000

#: a narrow call carries one slice, finding or question (~KBs); more is a caller bug,
#: refused, never silently truncated.
MAX_INPUT_BYTES = 100_000

#: a hung provider must not hang a run; a CLI reader keeps run_reader's allowance.
API_TIMEOUT = 120.0
COMMAND_TIMEOUT = 600.0

JUDGE_LOG = "judge.jsonl"

#: the record's exact written fields (the test pins this set, so key material can never
#: gain a field silently). Reads require less: pre-consensus records replay as single agreed runs.
_RECORD_KEYS = frozenset({"call_id", "prompt_version", "prompt_hash", "input_hash", "schema_hash",
                          "backend", "model", "input", "schema", "output", "usage", "cost_usd",
                          "budget_tokens", "attempts", "skipped", "duration_s", "at", "provenance",
                          "consensus", "temperature", "seed", "response_format"})
_RECORD_REQUIRED = _RECORD_KEYS - {"consensus", "temperature", "seed", "response_format"}


class JudgeRefused(Refusal):
    """A judge call was refused: a malformed call, an oversize input, or no backend that can answer."""


class JudgeBudgetRefused(JudgeRefused):
    """A judge call would cost more than its remaining budget."""


@dataclass(frozen=True)
class JudgeCall:
    """One narrow judgement: what to answer (``input``), how (``prompt`` + ``schema``), within what
    budget and time. ``prompt_version`` pins the prompt text (fixed in the engine); ``call_id`` names
    the call. A ``None`` schema means a text answer (no JSON validation). ``agree``/``max_runs``
    ask for consensus (that many matching answers within that many runs, stopping early); ``compare``
    decides what matching means (equality by default). The consensus upgrade for unproven models
    requires an explicit ``compare``: without one the call is refused, never silently upgraded.
    ``temperature``/``seed`` pass to the api
    backend when set (provider default when not); the command backend cannot honor them.
    ``allow_uncalibrated`` (None: the policy's) lets a tabled version answer on an unlisted model,
    flagged; it never bypasses a refuted model."""
    call_id: str
    prompt_version: str
    prompt: str
    schema: dict | None
    input: dict
    budget_tokens: int | None = None
    timeout_s: float | None = None
    agree: int = 1
    max_runs: int = 1
    compare: Callable[[dict, dict], bool] | None = None
    temperature: float | None = None
    seed: int | None = None
    allow_uncalibrated: bool | None = None


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _hash(obj) -> str:
    raw = obj.encode() if isinstance(obj, str) else _canonical(obj)
    return hashlib.sha256(raw).hexdigest()


def check_budget(remaining_tokens: int, cost_tokens: int) -> None:
    """Refuse a call whose cost exceeds its remaining budget. The seam stage-2 backends
    charge their metered costs against; hand-back costs nothing, so it never trips here."""
    if cost_tokens > remaining_tokens:
        raise JudgeBudgetRefused(f"this call costs {cost_tokens} tokens against {remaining_tokens} "
                                 "remaining: over budget")


def effective_order(chosen: bool, enabled: bool, backends) -> tuple[str, ...]:
    """The backends a call tries, in order: the person's order once they chose, hand-back only
    on an explicit no, and (unchosen) command-then-hand-back — today's reader contract, where a
    set command runs. The api backend never appears without an explicit yes: a key alone is not
    consent to spend."""
    if not chosen:
        return ("command", "hand-back")
    if not enabled:
        return ("hand-back",)
    return tuple(dict.fromkeys(b for b in backends if b in BACKENDS)) or ("hand-back",)


def judge_command() -> tuple[str, list[str]] | None:
    """The person's judge command: ``DEIXON_JUDGE_COMMAND``, else ``DEIXON_READER_COMMAND``
    (the readers' alias). Refused when set but unparseable, so a typo never silently
    disables it."""
    for name in (JUDGE_ENV, READER_ENV):
        v = os.environ.get(name, "").strip()
        if not v:
            continue
        try:
            return name, shlex.split(v)
        except ValueError as exc:
            raise JudgeRefused(f"could not parse {name}={v!r}: {exc}")
    return None


def read_key() -> str | None:
    """The provider key (the file ``DEIXON_JUDGE_KEY`` names), read fresh per call. None when
    unset; refused when set but unusable. Never logged, never recorded, never echoed."""
    v = os.environ.get(KEY_ENV, "").strip()
    if not v:
        return None
    p = Path(v).expanduser()
    if not p.is_file():
        raise JudgeRefused(f"{KEY_ENV} names a file that does not exist: {v}")
    try:
        content = p.read_text().strip()
    except OSError as exc:
        raise JudgeRefused(f"{KEY_ENV} names a file that cannot be read: {v} ({exc})")
    if not content:
        raise JudgeRefused(f"{KEY_ENV} names a file that holds no key: {v}")
    return content


def backend_status() -> dict:
    """Each backend: whether it is configured (credential present and usable) and why not.
    Names settings only; key content never appears here."""
    try:
        found = judge_command()
    except JudgeRefused as exc:
        command: dict = {"configured": False, "reason": str(exc)}
    else:
        command = {"configured": found is not None,
                   "reason": f"{found[0]} is set" if found else
                             f"not set: the person sets {JUDGE_ENV} (or {READER_ENV}) in the "
                             "server's environment"}
    try:
        key = read_key()
    except JudgeRefused as exc:
        api: dict = {"configured": False, "reason": str(exc)}
    else:
        api = {"configured": key is not None,
               "reason": f"{KEY_ENV} is set" if key else
                         f"not set: the person sets {KEY_ENV} to name the provider-key file"}
    return {"api": api, "command": command, "hand-back": {"configured": True,
                                                         "reason": "always available"}}


def _litellm():
    """The litellm module (the judge extra), telemetry off, or what to install."""
    try:
        import litellm
    except ImportError:
        raise JudgeRefused("the api backend needs the judge extra: install it with the Python running "
                           f"this server, `{sys.executable} -m pip install \"deixon-engine[judge]\"`, then call again")
    try:
        litellm.telemetry = False
    except AttributeError:
        pass
    os.environ.setdefault("LITELLM_TELEMETRY_DISABLED", "true")
    ver = str(getattr(litellm, "__version__", "") or "")
    if not ver:
        try:
            from importlib.metadata import version as _dist_version
            ver = _dist_version("litellm")
        except Exception:
            pass            # uninstalled or unreadable metadata: fall through unparseable
    try:
        nums = tuple(int(p) for p in ver.split(".")[:2])
    except ValueError:
        return litellm      # unparseable version: proceed; failures surface from the call
    if len(nums) < 2 or nums < LITELLM_MIN:
        raise JudgeRefused(f"litellm {ver} is too old for the api backend (need >= 1.111): upgrade with "
                           f"`{sys.executable} -m pip install -U \"deixon-engine[judge]\"`")
    return litellm


def _run_command(command: list[str], prompt: str, *, timeout: float) -> str:
    """Run a judge command on one prompt, in a new empty folder, and return what it printed."""
    with tempfile.TemporaryDirectory(prefix="dx-judge-") as d:
        try:
            r = subprocess.run([*command, prompt], cwd=d, capture_output=True, text=True, timeout=timeout,
                               stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            raise JudgeRefused(f"the judge command {command[0]!r} was not found")
        except subprocess.TimeoutExpired:
            raise JudgeRefused(f"the judge command ran past {timeout:.0f}s")
    if r.returncode != 0:
        raise JudgeRefused(f"the judge command exited {r.returncode}: {(r.stderr or r.stdout)[:300]}")
    return r.stdout


#: the calibration table's version: the loader refuses anything else (fail closed: a gate it cannot
#: read must not silently pass).
CALIBRATION_VERSION = 1


def _parse_table(raw: str, where: str) -> dict:
    """The parsed calibration table, validated and normalized (missing entry lists default to empty).
    Refused when unparsable, the wrong version, or structurally wrong."""
    try:
        table = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise JudgeRefused(f"the judge calibration table is not JSON ({where}): {exc}") from exc
    if not isinstance(table, dict):
        raise JudgeRefused(f"the judge calibration table ({where}) is not an object: refusing the "
                           "api backend")
    version, judgments = table.get("version"), table.get("judgments")
    if isinstance(version, bool) or version != CALIBRATION_VERSION \
            or not isinstance(judgments, dict):
        raise JudgeRefused(f"the judge calibration table ({where}) is not a version-"
                           f"{CALIBRATION_VERSION} table: refusing the api backend")
    for prompt_version, entry in judgments.items():
        if not isinstance(entry, dict):
            raise JudgeRefused(f"the judge calibration table ({where}) has a non-object entry for "
                               f"{prompt_version}: refusing the api backend")
        for key in ("calibrated", "refuted"):
            items = entry.setdefault(key, [])
            if not isinstance(items, list) or any(not isinstance(i, dict)
                                                  or not isinstance(i.get("model"), str)
                                                  for i in items):
                raise JudgeRefused(f"the judge calibration table ({where}) has a malformed {key} list "
                                   f"for {prompt_version}: refusing the api backend")
    return table


def _read_table(path) -> dict:
    """The calibration table at ``path`` (the file form; the shipped table comes from resources)."""
    try:
        raw = Path(path).read_text()
    except OSError as exc:
        raise JudgeRefused(f"the judge calibration table is unreadable ({path}): {exc}") from exc
    return _parse_table(raw, str(path))


def _calibration_table() -> dict:
    """The shipped calibration table (``calibrated.json`` beside this module): which api models
    demonstrated which judgments' bar, and which were refuted. Read fresh per call: the file is
    tiny, and judge calls are rare and heavy."""
    from importlib.resources import files
    try:
        raw = files(__name__).joinpath("calibrated.json").read_text()
    except OSError as exc:
        raise JudgeRefused(f"the shipped judge calibration table is unreadable: {exc}") from exc
    return _parse_table(raw, "the shipped judge calibration table")


def _calibration_gate(prompt_version: str, model_id: str, allow: bool = False,
                      ) -> tuple[str | None, str | None, bool]:
    """The api backend's calibration verdict for one judgment type and model: a skip reason (or None),
    the provenance flag the record must carry (or None), and whether the tier (not the override)
    permitted the answer. A tabled version answers only on a calibrated model — refuted models name
    their result and are never re-enabled, with or without the override — while an unknown version
    answers but flags, so novelty stays auditable without breaking new callers. ``allow`` (the
    person's explicit override) answers an unlisted model with the uncalibrated-model flag; so does a
    ``verified`` tier, since a machine re-judges every output. Any other tier value reads unverified."""
    entry = _calibration_table()["judgments"].get(prompt_version)
    if entry is None:
        return None, "uncalibrated-judgment", False
    if any(c["model"] == model_id for c in entry["calibrated"]):
        return None, None, False
    for ref in entry["refuted"]:
        if ref["model"] == model_id:
            return (f"{model_id} is not calibrated for {prompt_version} (refuted {ref.get('measured')}: "
                    f"{ref.get('result')})", None, False)
    if entry.get("tier") == "verified":
        return None, "uncalibrated-model", True
    if allow:
        return None, "uncalibrated-model", False
    return f"{model_id} is not calibrated for {prompt_version}", None, False


def _response_format(schema: dict, name: str) -> dict:
    """The OpenAI-compatible constrained-decoding envelope for one output schema (strict).
    Provider-agnostic: litellm translates it per provider, and a provider that cannot
    enforce it refuses loudly instead of answering unconstrained."""
    return {"type": "json_schema",
            "json_schema": {"name": name, "schema": schema, "strict": STRICT_JSON_SCHEMA}}


def _run_api(provider: str, model: str, key: str, prompt: str, *, timeout: float,
             temperature: float | None = None, seed: int | None = None,
             response_format: dict | None = None):
    """One provider call through the judge extra: (text, usage, cost or None). Provider errors
    fail fast, unretried; an unusable cost lookup degrades to None, never fails the call.
    Sampling controls pass through only when set, so an unset call sends exactly the
    long-standing kwargs."""
    llm = _litellm()
    kwargs: dict = {"model": f"{provider}/{model}", "messages": [{"role": "user", "content": prompt}],
                    "api_key": key, "timeout": timeout, "max_tokens": MAX_API_OUTPUT_TOKENS}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if seed is not None:
        kwargs["seed"] = seed
    if response_format is not None:
        kwargs["response_format"] = response_format
    try:
        resp = llm.completion(**kwargs)
    except Exception as exc:
        scrubbed = str(exc).replace(key, "[key withheld]") if key else str(exc)
        raise JudgeRefused(f"the {provider} call failed: {scrubbed}")
    try:
        text = resp.choices[0].message.content or ""
    except (AttributeError, IndexError, TypeError):
        text = ""
    usage = {"tokens_in": getattr(getattr(resp, "usage", None), "prompt_tokens", 0) or 0,
             "tokens_out": getattr(getattr(resp, "usage", None), "completion_tokens", 0) or 0}
    try:
        cost = llm.completion_cost(resp)
    except Exception:
        cost = None
    return text, usage, cost


def probe_api(root: str | Path, provider: str, model: str, key: str, *, timeout: float = 60.0) -> dict:
    """Verify a provider key and model with one tiny call (recorded like any call). Refused when
    the call fails or answers nothing usable. Pinned to temperature 0: verification wants the
    model's most determined answer, since small models ramble refusals at default temperature."""
    t0 = time.monotonic()
    call = JudgeCall(call_id=f"probe-{int(t0 * 1000)}", prompt_version="judge-probe-v1",
                     prompt="Reply with exactly: {}", schema={"type": "object"}, input={},
                     budget_tokens=DEFAULT_BUDGET_TOKENS, temperature=0.0)
    rf = _response_format(call.schema, call.prompt_version)
    text, usage, cost = _run_api(provider, model, key, call.prompt, timeout=timeout,
                                 temperature=call.temperature, response_format=rf)
    obj = _extract_json(text)
    if obj is None:
        raise JudgeRefused(f"the {provider} probe got no usable answer (key, model, or account problem?)")
    return _record(root, call, DEFAULT_BUDGET_TOKENS, _hash(call.prompt), _hash(call.input),
                   _hash(call.schema), t0, obj, usage, cost, "api", f"{provider}/{model}", 1, [],
                   dict(_SINGLE_CONSENSUS), rf)


#: the tryout: two tiny schema-bound calls that smoke-test the person's model (exact JSON format,
#: trivial reasoning). Constructed fixtures, passable by any competent model: a failure means the
#: model ignores formats or instructions, which formalize and screening judgments need.
TRYOUT_CHECKS = (
    {"name": "format", "prompt_version": "judge-tryout-format-v1",
     "prompt": 'Reply with exactly: {"items": []}',
     "schema": {"type": "object", "required": ["items"], "properties": {"items": {"type": "array"}}},
     "want": {"items": []}},
    {"name": "reason", "prompt_version": "judge-tryout-reason-v1",
     "prompt": 'Reply with JSON only: {"larger": N}. Which is larger: 7 or 12?',
     "schema": {"type": "object", "required": ["larger"], "properties": {"larger": {"type": "integer"}}},
     "want": {"larger": 12}},
)


def tryout_api(root: str | Path, *, timeout: float = 60.0) -> dict:
    """Run the tryout checks through the recorded api choice and report each one's pass or fail.
    Never refuses for a failed check: failures are reported with advice, and the choice stands
    (a failed tryout advises, it never unconfigures). Recorded like any call, so the evidence is
    in judge.jsonl. The caller ensures a recorded api backend and key exist."""
    checks = []
    for i, check in enumerate(TRYOUT_CHECKS):
        call = JudgeCall(call_id=f"tryout-{check['name']}-{int(time.monotonic() * 1000)}-{i}",
                         prompt_version=check["prompt_version"], prompt=check["prompt"],
                         schema=dict(check["schema"]), input={}, timeout_s=timeout)
        try:
            res = judge(root, call, only=("api",), replay=False)
        except JudgeRefused as exc:
            checks.append({"name": check["name"], "passed": False, "reason": str(exc),
                           "attempts": 0, "usage": {"tokens_in": 0, "tokens_out": 0},
                           "output": None})
            continue
        checks.append({"name": check["name"], "passed": res["output"] == check["want"],
                       "attempts": res["attempts"], "usage": res["usage"], "output": res["output"],
                       **({} if res["output"] == check["want"]
                          else {"reason": f"expected {check['want']}, got {res['output']}"})})
    passed = sum(1 for c in checks if c["passed"])
    if passed == len(checks):
        advice = ("Both tryout checks passed: the model follows output formats and simple instructions. "
                  "This is a smoke test, not a quality grade — measured judgments still need their calibration.")
    else:
        failed = ", ".join(c["name"] for c in checks if not c["passed"])
        advice = (f"The model failed {len(checks) - passed} of {len(checks)} tryout checks ({failed}): it likely "
                  "ignores output formats or instructions, which formalize and screening judgments need. Options: "
                  "use the command backend (your agent CLI) instead, try another model with judge_setup again, or "
                  "proceed anyway — the calibration gate still guards measured judgments. The choice stands.")
        if any("over budget" in c.get("reason", "") for c in checks):
            advice += (f" The failures are over-budget refusals, not model failures: worst-case accounting needs "
                       f"a per-call budget over {MAX_API_OUTPUT_TOKENS} tokens before any api call runs — raise it "
                       "with judge_setup again.")
    return {"status": "tryout", "passed": passed, "total": len(checks), "checks": checks,
            "advice": advice}


def _extract_json(text: str) -> dict | None:
    """The first JSON object in ``text``: inside fenced blocks first, then the bare text. None
    when none. Objects only: narrow answers are mappings."""
    fences = re.findall(r"```[A-Za-z]*\n(.*?)```", text, re.S)
    for chunk in fences + [text]:
        for m in re.finditer(r"\{", chunk):
            try:
                obj, _ = json.JSONDecoder().raw_decode(chunk[m.start():])
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


_TYPES = {"object": dict, "array": list, "string": str, "null": type(None)}

_SCHEMA_TYPES = frozenset({"object", "array", "string", "number", "integer", "boolean", "null"})


def _check_schema_shape(schema, path: str = "$") -> None:
    """Refuse a malformed output schema (an engine bug: schemas are fixed in the callers)."""
    if not isinstance(schema, dict):
        raise JudgeRefused(f"bad output schema: {path} must be a mapping, got {schema!r}")
    t = schema.get("type")
    if t is not None and t not in _SCHEMA_TYPES:
        raise JudgeRefused(f"bad output schema: {path}.type {t!r} is not one of {sorted(_SCHEMA_TYPES)}")
    props = schema.get("properties", {})
    if not isinstance(props, dict) or any(not isinstance(v, dict) for v in props.values()):
        raise JudgeRefused(f"bad output schema: {path}.properties must map names to mappings")
    for k, v in props.items():
        _check_schema_shape(v, f"{path}.{k}")
    req = schema.get("required", [])
    if not isinstance(req, list) or any(not isinstance(k, str) for k in req):
        raise JudgeRefused(f"bad output schema: {path}.required must be a list of names")
    if "items" in schema:
        _check_schema_shape(schema["items"], f"{path}[]")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise JudgeRefused(f"bad output schema: {path}.enum must be a list")
    if "minLength" in schema and (not isinstance(schema["minLength"], int)
                                  or isinstance(schema["minLength"], bool) or schema["minLength"] < 0):
        raise JudgeRefused(f"bad output schema: {path}.minLength must be a non-negative integer")


_ARTICLE = {"object": "an", "array": "an", "string": "a", "number": "a", "integer": "an", "boolean": "a"}


def _must_be(path: str, t: str, obj) -> str:
    return f"{path} must be {_ARTICLE[t]} {t}, got {obj!r}" if t in _ARTICLE else f"{path} must be null, got {obj!r}"


def _schema_error(schema: dict, obj, path: str = "$") -> str | None:
    """Why ``obj`` violates ``schema`` (the small subset judges use: type, properties, required,
    items, enum, minLength; unknown keywords ignored), or None. Schemas themselves are checked
    at entry."""
    t = schema.get("type")
    if t in _TYPES and not isinstance(obj, _TYPES[t]):
        return _must_be(path, t, obj)
    if t == "number" and (isinstance(obj, bool) or not isinstance(obj, (int, float))):
        return _must_be(path, t, obj)
    if t == "integer" and (isinstance(obj, bool) or not isinstance(obj, int)):
        return _must_be(path, t, obj)
    if t == "boolean" and not isinstance(obj, bool):
        return _must_be(path, t, obj)
    if t == "object" or "properties" in schema or "required" in schema:
        if not isinstance(obj, dict):
            return _must_be(path, "object", obj)
        for k in schema.get("required", []):
            if k not in obj:
                return f"{path} is missing required {k!r}"
        for k, sub in schema.get("properties", {}).items():
            if k in obj:
                err = _schema_error(sub, obj[k], f"{path}.{k}")
                if err:
                    return err
    if t == "array" or "items" in schema:
        if not isinstance(obj, list):
            return f"{path} must be an array, got {obj!r}"
        for i, v in enumerate(obj):
            err = _schema_error(schema.get("items", {}), v, f"{path}[{i}]")
            if err:
                return err
    if "enum" in schema and obj not in schema["enum"]:
        return f"{path} must be one of {schema['enum']!r}, got {obj!r}"
    if "minLength" in schema and isinstance(obj, str) and len(obj) < schema["minLength"]:
        return f"{path} must be at least {schema['minLength']} characters, got {obj!r}"
    return None


def _records(root: str | Path) -> list[dict]:
    """The recorded calls (latest last); a missing log reads as none, and a line that is not
    a full record is skipped, never half-read."""
    p = state_path(root, JUDGE_LOG)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict) and _RECORD_REQUIRED <= set(r):
            out.append(r)
    return out


_SINGLE_CONSENSUS = {"agree": 1, "runs": 1, "verdict": "agreed"}


def _fresh_forced() -> bool:
    """Whether DEIXON_JUDGE_FRESH asks for fresh calls: replay is skipped, but calls are
    still recorded (the latest record wins, so auditing stays exact)."""
    return bool(os.environ.get("DEIXON_JUDGE_FRESH", "").strip())


def _replay(records: list[dict], *, prompt_version: str, prompt_hash: str, input_hash: str,
            schema_hash: str, backend: str, model: str | None,
            temperature: float | None, seed: int | None) -> dict | None:
    """The latest record an identical call left (same version, prompt and schema bytes, input,
    backend, model, and sampling controls), or None. A replayed run answers from the record
    instead of calling again."""
    for r in reversed(records):
        if (r["prompt_version"], r["prompt_hash"], r["input_hash"], r["schema_hash"],
                r["backend"], r["model"], r.get("temperature"), r.get("seed")) == \
                (prompt_version, prompt_hash, input_hash, schema_hash,
                 backend, model, temperature, seed):
            return r
    return None


def spend(root: str | Path) -> dict:
    """Recorded judge usage so far: calls with their token counts (costs arrive with metered backends)."""
    calls, tin, tout, costs = 0, 0, 0, []
    for r in _records(root):
        calls += 1
        u = r.get("usage") or {}
        tin += u.get("tokens_in", 0) or 0
        tout += u.get("tokens_out", 0) or 0
        if r.get("cost_usd") is not None:
            costs.append(r["cost_usd"])
    return {"calls": calls, "tokens_in": tin, "tokens_out": tout,
            "cost_usd": sum(costs) if costs else None}


def _agreement(outputs: list[dict], agree: int, compare) -> dict | None:
    """The first output with agree-1 matches among the rest, or None. Equality by default."""
    eq = compare if compare is not None else lambda a, b: a == b
    for i, cand in enumerate(outputs):
        if sum(1 for j, other in enumerate(outputs) if j != i and eq(cand, other)) >= agree - 1:
            return cand
    return None


def judge(root: str | Path, call: JudgeCall, *, only=None, replay: bool = True) -> dict:
    """Run one judge call: replay it when an identical call is recorded (unless ``replay`` is
    off — fresh readers never share answers — or DEIXON_JUDGE_FRESH is set), else answer it with
    the first configured backend
    in range and record it. ``only`` narrows the person's order (a caller that needs an
    engine-run answer); it never widens it. Returns the output with its usage, provenance,
    attempts, and which backends were skipped with why."""
    t0 = time.monotonic()
    for field in ("call_id", "prompt_version", "prompt"):
        if not isinstance(getattr(call, field), str) or not getattr(call, field).strip():
            raise JudgeRefused(f"a judge call needs a non-empty {field}")
    if call.schema is not None:
        _check_schema_shape(call.schema)
    if not isinstance(call.input, dict):
        raise JudgeRefused("a judge call needs its input as a mapping")
    if len(_canonical(call.input)) > MAX_INPUT_BYTES:
        raise JudgeRefused(f"the input is over the {MAX_INPUT_BYTES}-byte bound for one narrow call")
    if only is not None:
        only = tuple(only)
        if not only:
            raise JudgeRefused("only narrows to nothing: name the backends the call needs")
        bad = [b for b in only if b not in BACKENDS]
        if bad:
            raise JudgeRefused(f"only names unknown backend(s) {bad} (known: {list(BACKENDS)})")
    timeout = call.timeout_s
    if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                                or timeout <= 0):
        raise JudgeRefused(f"timeout_s must be a positive number of seconds, got {timeout!r}")
    agree, max_runs = call.agree, call.max_runs
    if isinstance(agree, bool) or not isinstance(agree, int) or agree < 1:
        raise JudgeRefused(f"agree must be a positive integer, got {agree!r}")
    if isinstance(max_runs, bool) or not isinstance(max_runs, int) or max_runs < 1:
        raise JudgeRefused(f"max_runs must be a positive integer, got {max_runs!r}")
    if agree > max_runs:
        raise JudgeRefused(f"agree ({agree}) exceeds max_runs ({max_runs}): unsatisfiable")
    if call.compare is not None and not callable(call.compare):
        raise JudgeRefused(f"compare must be a callable or None, got {call.compare!r}")
    if call.temperature is not None and (isinstance(call.temperature, bool)
                                         or not isinstance(call.temperature, (int, float))):
        raise JudgeRefused(f"temperature must be a number or None, got {call.temperature!r}")
    if call.seed is not None and (isinstance(call.seed, bool) or not isinstance(call.seed, int)
                                  or call.seed < 0):
        raise JudgeRefused(f"seed must be a non-negative integer or None, got {call.seed!r}")
    if call.allow_uncalibrated is not None and not isinstance(call.allow_uncalibrated, bool):
        raise JudgeRefused(f"allow_uncalibrated must be true, false, or None, "
                           f"got {call.allow_uncalibrated!r}")
    from ..survey.policy import load_policy
    pol = load_policy(root).judge
    policy_order = effective_order(pol.chosen, pol.enabled, pol.backends)
    order = [b for b in (only if only is not None else policy_order) if b in set(policy_order)]
    if not order:
        raise JudgeRefused(f"the judge choice ({', '.join(policy_order)}) allows none of "
                           f"{sorted(set(only or ()))}")
    budget = call.budget_tokens if call.budget_tokens is not None else \
        (pol.budget_tokens if pol.budget_tokens is not None else DEFAULT_BUDGET_TOKENS)
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise JudgeRefused(f"budget_tokens must be a non-negative integer, got {budget!r}")
    prompt_hash, input_hash = _hash(call.prompt), _hash(call.input)
    schema_hash = _hash(call.schema if call.schema is not None else {})
    st = backend_status()
    skipped = [{"backend": b, "reason": st[b]["reason"]} for b in order if not st[b]["configured"]]
    runnable = next((b for b in order if st[b]["configured"]), None)
    if runnable is None:
        raise JudgeRefused("no judge backend can answer: "
                           + "; ".join(f"{s['backend']}: {s['reason']}" for s in skipped))
    if replay and not _fresh_forced():
        records = _records(root)
        for backend in order:
            rec = _replay(records, prompt_version=call.prompt_version, input_hash=input_hash,
                          backend=backend, model=_model_for(pol, backend),
                          prompt_hash=prompt_hash, schema_hash=schema_hash,
                          temperature=call.temperature, seed=call.seed)
            if rec is not None:
                return {"status": "replayed", "call_id": call.call_id, "output": rec["output"],
                        "usage": rec["usage"], "provenance": {**rec["provenance"], "replayed": True},
                        "attempts": rec["attempts"], "skipped": [],
                        "consensus": rec.get("consensus", dict(_SINGLE_CONSENSUS))}
    if runnable == "api" and not (pol.provider and pol.model):
        raise JudgeRefused("the api backend needs provider and model in the judge: policy section "
                           "(judge_setup writes them)")
    allow = call.allow_uncalibrated if call.allow_uncalibrated is not None else pol.allow_uncalibrated
    allow_source = "call" if call.allow_uncalibrated is not None else "policy"
    calibration_flag, tier_ok, upgraded = None, False, False
    agree0, max0 = agree, max_runs
    if runnable == "api":
        reason, calibration_flag, tier_ok = _calibration_gate(call.prompt_version,
                                                              f"{pol.provider}/{pol.model}", allow)
        if call.allow_uncalibrated is False and calibration_flag == "uncalibrated-model":
            reason, calibration_flag, tier_ok = (
                f"the call forbids uncalibrated models for {call.prompt_version}", None, False)
        if reason is not None:
            skipped.append({"backend": "api", "reason": reason})
            rest = order[order.index("api") + 1:]
            runnable = next((b for b in rest if st[b]["configured"]), None)
            if runnable is None:
                raise JudgeRefused("no judge backend can answer: "
                                   + "; ".join(f"{s['backend']}: {s['reason']}" for s in skipped))
        elif (calibration_flag == "uncalibrated-model" and pol.uncalibrated_requires_consensus
                and agree < 2):
            if call.compare is None:
                raise JudgeRefused(
                    f"consensus upgrade needs an explicit compare for {call.prompt_version}: "
                    "default equality splits free-text answers on wording alone, which is not "
                    "agreement. Pass compare= to the call, or set "
                    "uncalibrated_requires_consensus false to answer single-flagged.")
            agree, max_runs, upgraded = 2, max(3, max_runs), True
    if runnable == "hand-back" and agree > 1:
        raise JudgeRefused("consensus needs a model backend (hand-back answers are identical)")
    candidates = [b for b in order[order.index(runnable):] if st[b]["configured"]]
    remaining, tin, tout, costs, executions = budget, 0, 0, [], 0
    first_error: JudgeRefused | None = None
    key: str | None = None
    argv: list[str] | None = None
    model_id: str | None = None
    for backend in candidates:
        if backend == "hand-back":
            if agree > 1:
                skipped.append({"backend": "hand-back",
                                "reason": "hand-back answers are identical: consensus needs a model backend"})
                continue
            return _record(root, call, budget, prompt_hash, input_hash, schema_hash, t0,
                           {"brief": call.prompt, "input": call.input, "schema": call.schema},
                           {"tokens_in": tin, "tokens_out": tout},
                           sum(costs) if costs else None, "hand-back", None, executions + 1,
                           skipped, dict(_SINGLE_CONSENSUS), None)
        rf = (_response_format(call.schema, call.prompt_version)
              if backend == "api" and call.schema is not None else None)
        outs: list = []
        try:
            if backend == "api":
                key = read_key()
                if key is None:
                    raise JudgeRefused("the api key is no longer available")
                model_id = f"{pol.provider}/{pol.model}"
                argv = None
            else:
                key = None
                found = judge_command()
                argv = found[1] if found else None
                if argv is None:
                    raise JudgeRefused("the judge command is no longer configured")
                model_id = os.path.basename(argv[0])
            wait = timeout if timeout is not None else (API_TIMEOUT if backend == "api"
                                                        else COMMAND_TIMEOUT)
            estimate = (len(call.prompt) // 4 + MAX_API_OUTPUT_TOKENS) if backend == "api" else 0
            try:
                check_budget(remaining, max_runs * estimate)   # the worst case, before spending anything
            except JudgeBudgetRefused as exc:
                if upgraded:
                    raise JudgeBudgetRefused(
                        f"{exc} (consensus-upgraded to {agree} of {max_runs} for an unproven model)") from exc
                raise
            for _ in range(max_runs):
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    check_budget(remaining, estimate)
                    if backend == "api":
                        assert key is not None
                        raw, usage, cost = _run_api(pol.provider, pol.model, key, call.prompt,
                                                    timeout=wait, temperature=call.temperature,
                                                    seed=call.seed, response_format=rf)
                    else:
                        assert argv is not None
                        raw = _run_command(argv, call.prompt, timeout=wait)
                        usage, cost = {"tokens_in": 0, "tokens_out": 0}, None
                    executions += 1
                    tin += usage["tokens_in"]
                    tout += usage["tokens_out"]
                    remaining -= usage["tokens_in"] + usage["tokens_out"]
                    if cost is not None:
                        costs.append(cost)
                    if len(raw.encode()) > MAX_OUTPUT_BYTES:
                        raise JudgeRefused(f"the {backend} answer is {len(raw.encode())} bytes, over the "
                                           f"{MAX_OUTPUT_BYTES}-byte record cap")
                    if not raw.strip():
                        last_error = "empty answer"
                        continue
                    if call.schema is None:
                        output = {"text": raw}
                        break
                    obj = _extract_json(raw)
                    if obj is None:
                        last_error = "no JSON object in the answer"
                        continue
                    err = _schema_error(call.schema, obj)
                    if err is None:
                        output = obj
                        break
                    last_error = err
                else:
                    raise JudgeRefused(f"the {backend} answer was not usable after {MAX_ATTEMPTS} "
                                       f"tries: {last_error}")
                outs.append(output)
                agreed = _agreement(outs, agree, call.compare)
                if agreed is not None:
                    break
            else:
                agreed = None
        except JudgeRefused as exc:
            if first_error is None:
                first_error = exc
            note = f"{backend} failed: {exc}"
            if outs:
                note += f"; {len(outs)} partial output{'s' if len(outs) > 1 else ''} dropped"
            skipped.append({"backend": backend, "reason": note})
            calibration_flag, tier_ok, upgraded = None, False, False
            agree, max_runs = agree0, max0   # later backends answer on the caller's terms
            continue
        usage = {"tokens_in": tin, "tokens_out": tout}
        source = allow_source if calibration_flag == "uncalibrated-model" and not tier_ok else None
        if agreed is None:
            return _record(root, call, budget, prompt_hash, input_hash, schema_hash, t0, {"split": outs},
                           usage, sum(costs) if costs else None, backend, model_id, executions, skipped,
                           {"agree": agree, "runs": len(outs), "verdict": "split"}, rf, status="split",
                           calibration_flag=calibration_flag, allow_source=source, tier_ok=tier_ok,
                           consensus_upgraded=upgraded)
        return _record(root, call, budget, prompt_hash, input_hash, schema_hash, t0, agreed,
                       usage, sum(costs) if costs else None, backend, model_id, executions, skipped,
                       {"agree": agree, "runs": len(outs), "verdict": "agreed"}, rf,
                       calibration_flag=calibration_flag, allow_source=source, tier_ok=tier_ok,
                       consensus_upgraded=upgraded)
    assert first_error is not None      # candidates tried at least one backend: it failed or returned
    trail = "; ".join(f"{s['backend']}: {s['reason']}" for s in skipped)
    raise type(first_error)(f"no judge backend could answer: {first_error} "
                            f"(tried: {trail}; {tin + tout} tokens spent)")


def _model_for(pol, backend: str) -> str | None:
    """The model id replay matches on: the policy's provider/model for api, the command's
    program for command, none for hand-back."""
    if backend == "api" and pol.provider and pol.model:
        return f"{pol.provider}/{pol.model}"
    if backend == "command":
        try:
            found = judge_command()
        except JudgeRefused:
            return None
        return os.path.basename(found[1][0]) if found else None
    return None


def _record(root, call, budget, prompt_hash, input_hash, schema_hash, t0, output, usage, cost,
            backend, model, attempts, skipped, consensus, response_format, status: str = "ok",
            calibration_flag: str | None = None, allow_source: str | None = None,
            tier_ok: bool = False, consensus_upgraded: bool = False) -> dict:
    """Append one call's record and return the result shaped for the caller."""
    provenance = {"backend": backend, "model": model, "prompt_hash": prompt_hash,
                  "input_hash": input_hash, "at": time.time()}
    if calibration_flag is not None:
        provenance[calibration_flag] = True
    if allow_source is not None:
        provenance["allow_source"] = allow_source
    if tier_ok:
        provenance["tier"] = "verified"
    if consensus_upgraded:
        provenance["consensus-upgraded"] = True
    record = {"call_id": call.call_id, "prompt_version": call.prompt_version, "prompt_hash": prompt_hash,
              "input_hash": input_hash, "schema_hash": schema_hash, "backend": backend, "model": model,
              "input": call.input, "schema": call.schema, "output": output, "usage": usage,
              "cost_usd": cost, "budget_tokens": budget, "attempts": attempts, "skipped": skipped,
              "consensus": consensus, "temperature": call.temperature, "seed": call.seed,
              "response_format": response_format,
              "duration_s": time.monotonic() - t0, "at": provenance["at"], "provenance": provenance}
    p = state_path(root, JUDGE_LOG)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    return {"status": status, "call_id": call.call_id, "output": output, "usage": usage,
            "provenance": provenance, "attempts": attempts, "skipped": skipped, "consensus": consensus}
