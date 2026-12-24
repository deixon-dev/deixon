"""``.deixon/policy.yaml``: the user's budget for the first look and the periodic sweep.

    first_look:
      depth_slices: 3          # backstop cap on choose_slices slots; top modules for layer 3 (report.py)
      depth_threshold: 1.5     # eligibility floor: proposals at/above this post-MMR score must be
                               # chosen, skipped with a reason, or screened-falsified; below it needs a reason
      screen_slices: 50        # proposals screened (cheap falsification) before depth; 0 disables;
                               # "all" reads every proposal; the default 50 scales: top 10% of each
                               # track, floor 50; an explicit non-50 number stays literal
      depth_fraction: 0.15     # full read: depth budget max(depth_slices, ceil(f * survivors)); absent = off
      depth_max: 30            # full read: cap on that budget; absent = no cap
      reserved_severity_slot: true  # on a full read, one slot goes to the most severe survivor
                               # (consequence desc, then product asc); absent/false = off
      checker_seconds: 600     # total checker time layer 3 may spend
    sweep:
      every_days: 14           # a module unexamined this long is due
      modules_per_sweep: 2
    golden:                    # the baseline's horizon: past either, a review's golden block claims nothing
      max_behind_commits: 100  # absent = no horizon on commits
      max_behind_days: 30      # absent = no horizon on days
    evidence:                  # written by the choose_evidence_policy tool, from the person's answer
      modes: [static, run_local]
      test_environment: staging          # required with run_test_env; never production
      observations: [logs/app.jsonl]     # required with observations
      bug_requires: reproduced on the code
      decided_by: {action: ..., request_id: ..., client: ..., at: ...}
    judge:                       # written by the choose_judge / judge_setup tools, from the person's answer
      enabled: false             # direct-model backends may answer
      backends: [hand-back]      # the order tried
      provider: anthropic        # both or neither: litellm provider prefix + model id, for the api backend
      model: claude-x
      budget_tokens: 50000       # per-call token cap (absent: the engine default)
      allow_uncalibrated: false  # tabled judgment + untested model may answer, flagged
      uncalibrated_requires_consensus: true  # ...only with corroborating runs
      decided_by: {action: ..., request_id: ..., client: ..., at: ...}

Unknown keys and wrong types are refused, so a misspelt budget is not silently ignored.

The evidence section counts only with a ``decided_by`` record from MCP elicitation: modes that
run code must be a person's choice, so a section without it (written by an agent, say) is
ignored, the policy stays static only, and the first look lists the choice as an open approval.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..errors import Refusal
from ..evidence import LEVELS, MODES, default_bug_level, rank, reachable
from ..layout import state_path


class PolicyError(Refusal):
    pass


@dataclass(frozen=True)
class Evidence:
    """What the person allowed deixon to do to gather evidence (``evidence.py``)."""
    modes: tuple[str, ...] = ("static",)
    test_environment: str | None = None
    observations: tuple[str, ...] = ()
    bug_requires: str = "statically confirmed"
    decided_by: dict | None = None            # elicitation provenance; None = nobody chose yet

    @property
    def chosen(self) -> bool:
        return self.decided_by is not None

    def allows(self, mode: str) -> bool:
        return mode == "static" or (self.chosen and mode in self.modes)


@dataclass(frozen=True)
class Judge:
    """The person's direct-model choice (``judge:``): whether direct backends may answer narrow
    judgement calls, and in which order. A decline is a recorded answer too, so the question is
    never asked again either way."""
    enabled: bool = False
    backends: tuple[str, ...] = ("hand-back",)
    provider: str | None = None               # litellm provider prefix (any: checked at call time)
    model: str | None = None                  # the provider's model id; with provider, both or neither
    budget_tokens: int | None = None          # per-call token cap (None: the engine default)
    allow_uncalibrated: bool = False          # tabled version + unlisted model may answer, flagged
    uncalibrated_requires_consensus: bool = True   # ...only with corroborating runs (agree 2)
    decided_by: dict | None = None            # elicitation provenance; None = nobody chose yet

    @property
    def chosen(self) -> bool:
        return self.decided_by is not None


@dataclass(frozen=True)
class Policy:
    depth_slices: int = 3
    depth_threshold: float = 1.5
    structural_depth_slices: int = 2          # own depth budget for the scored structural track
    structural_screen_slices: int | str = "all"   # capped at STRUCTURAL_SCREEN_CAP below
    screen_slices: int | str = 50              # an integer, or "all"; the default 50 scales
    checker_seconds: int = 600
    depth_fraction: float | None = None        # full read only
    depth_max: int | None = None
    reserved_severity_slot: bool = False      # full read only
    every_days: int = 14
    modules_per_sweep: int = 2
    max_behind_commits: int | None = None    # the golden horizon: past it, a review claims nothing (None = none)
    max_behind_days: int | None = None       # same, in days between the approval's commit and the head
    evidence: Evidence = field(default_factory=Evidence)
    judge: Judge = field(default_factory=Judge)
    #: this tree's registry folder (absolute, or relative to the tree); None unconfigured
    registry: str | None = None
    #: weaker first_look values the file holds that no elicitation record backs, ((key, value), ...); the
    #: defaults are used in their place
    unbacked: tuple = ()


SCREEN_ALL = "all"
_KEYS = {"first_look": {"depth_slices", "depth_threshold", "structural_depth_slices",
                        "structural_screen_slices", "screen_slices", "checker_seconds", "depth_fraction",
                        "depth_max", "reserved_severity_slot", "decided_by"},
         "sweep": {"every_days", "modules_per_sweep"},
         "golden": {"max_behind_commits", "max_behind_days"}}
_EVIDENCE_KEYS = {"modes", "test_environment", "observations", "bug_requires", "decided_by"}
_JUDGE_KEYS = {"enabled", "backends", "provider", "model", "budget_tokens", "allow_uncalibrated",
               "uncalibrated_requires_consensus", "decided_by"}


def parse_judge(items, where: str = "judge") -> Judge:
    """Validate a judge section. A section without ``decided_by`` is not a person's choice:
    it yields the hand-back default (callers report it as an open approval)."""
    from ..judge import BACKENDS
    if not isinstance(items, dict):
        raise PolicyError(f"{where}: expected a mapping")
    unknown = set(items) - _JUDGE_KEYS
    if unknown:
        raise PolicyError(f"{where}: unknown key(s) {sorted(unknown)} (known: {sorted(_JUDGE_KEYS)})")
    enabled = items.get("enabled", False)
    if not isinstance(enabled, bool):
        raise PolicyError(f"{where}.enabled must be true or false, got {enabled!r}")
    backends = items.get("backends", ["hand-back"])
    if not isinstance(backends, list) or not backends or any(not isinstance(b, str) for b in backends):
        raise PolicyError(f"{where}.backends must be a non-empty list of backend names, got {backends!r}")
    bad = [b for b in backends if b not in BACKENDS]
    if bad:
        raise PolicyError(f"{where}.backends names unknown backend(s) {bad} (known: {list(BACKENDS)})")
    provider, model = items.get("provider"), items.get("model")
    for name, v in (("provider", provider), ("model", model)):
        if v is not None and (not isinstance(v, str) or not v.strip()):
            raise PolicyError(f"{where}.{name} must be a non-empty string, got {v!r}")
    if (provider is None) != (model is None):
        which = "provider without a model" if model is None else "model without a provider"
        raise PolicyError(f"{where}: {which} is unusable; set both or neither")
    budget = items.get("budget_tokens")
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or budget < 0):
        raise PolicyError(f"{where}.budget_tokens must be a non-negative integer, got {budget!r}")
    allow = items.get("allow_uncalibrated", False)
    if not isinstance(allow, bool):
        raise PolicyError(f"{where}.allow_uncalibrated must be true or false, got {allow!r}")
    consensus = items.get("uncalibrated_requires_consensus", True)
    if not isinstance(consensus, bool):
        raise PolicyError(f"{where}.uncalibrated_requires_consensus must be true or false, got {consensus!r}")
    decided = items.get("decided_by")
    if decided is None:
        return Judge()
    if not isinstance(decided, dict) or not decided.get("request_id") or not decided.get("action"):
        raise PolicyError(f"{where}.decided_by must be the elicitation record (action, request_id, ...)")
    return Judge(enabled, tuple(dict.fromkeys(backends)), (provider or "").strip() or None,
                 (model or "").strip() or None, budget, allow, consensus, dict(decided))


def parse_evidence(items, where: str = "evidence") -> Evidence:
    """Validate an evidence section. A section without ``decided_by`` is not a person's choice:
    it yields the static-only default (callers report it as an open approval)."""
    if not isinstance(items, dict):
        raise PolicyError(f"{where}: expected a mapping")
    unknown = set(items) - _EVIDENCE_KEYS
    if unknown:
        raise PolicyError(f"{where}: unknown key(s) {sorted(unknown)} (known: {sorted(_EVIDENCE_KEYS)})")
    modes = items.get("modes", ["static"])
    if not isinstance(modes, list) or not modes or any(m not in MODES for m in modes):
        raise PolicyError(f"{where}.modes must be a non-empty list of {list(MODES)}, got {modes!r}")
    modes = tuple(dict.fromkeys(["static", *modes]))
    env = items.get("test_environment")
    if "run_test_env" in modes:
        if not isinstance(env, str) or not env.strip():
            raise PolicyError(f"{where}: run_test_env needs test_environment, the environment to run against")
        if {"prod", "production"} & set(re.split(r"[^a-z0-9]+", env.lower())):
            raise PolicyError(f"{where}: test_environment {env!r} names production; replays may write data, so "
                              "production is never a target")
    elif env is not None:
        raise PolicyError(f"{where}: test_environment is set but run_test_env is not among the modes")
    obs = items.get("observations", [])
    if not isinstance(obs, list) or any(not isinstance(o, str) for o in obs):
        raise PolicyError(f"{where}.observations must be a list of paths")
    if "observations" in modes and not obs:
        raise PolicyError(f"{where}: the observations mode needs the log or trace paths to read")
    level = items.get("bug_requires", default_bug_level(modes))
    if level not in LEVELS:
        raise PolicyError(f"{where}.bug_requires must be one of {list(LEVELS)}, got {level!r}")
    if level not in reachable(modes):
        raise PolicyError(f"{where}.bug_requires {level!r} cannot be reached with modes {list(modes)} "
                          f"(reachable: {list(reachable(modes))})")
    if rank(level) < rank("statically confirmed"):
        raise PolicyError(f"{where}.bug_requires: a model-level counterexample is never a bug")
    decided = items.get("decided_by")
    if decided is None:
        return Evidence()
    if not isinstance(decided, dict) or not decided.get("request_id") or not decided.get("action"):
        raise PolicyError(f"{where}.decided_by must be the elicitation record (action, request_id, ...)")
    return Evidence(modes, env, tuple(obs), level, dict(decided))


def _first_look_value(p, section: str, k: str, v):
    """One validated ``first_look``/``sweep``/``golden`` value (a full read adds ``screen_slices: all``,
    ``depth_fraction``, ``depth_max``)."""
    if k == "depth_threshold":
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise PolicyError(f"{p}: {section}.{k} must be a non-negative number, got {v!r}")
        return float(v)
    if k == "screen_slices" and v == SCREEN_ALL:
        return SCREEN_ALL
    if k == "structural_screen_slices" and v == SCREEN_ALL:
        return SCREEN_ALL
    if k == "depth_fraction":
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1:
            raise PolicyError(f"{p}: {section}.{k} must be a number in (0, 1], got {v!r}")
        return float(v)
    if k == "depth_max":
        if not isinstance(v, int) or isinstance(v, bool) or v < 1:
            raise PolicyError(f"{p}: {section}.{k} must be a positive integer, got {v!r}")
        return v
    if k == "reserved_severity_slot":
        if not isinstance(v, bool):
            raise PolicyError(f"{p}: {section}.{k} must be true or false, got {v!r}")
        return v
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        extra = " or 'all'" if k in ("screen_slices", "structural_screen_slices") else ""
        raise PolicyError(f"{p}: {section}.{k} must be a non-negative integer{extra}, got {v!r}")
    return v


def weaker(k: str, v) -> bool:
    """Whether a first_look value reads less than the
    default. An explicit ``screen_slices`` other than the default 50 is literal and stops the 10% scaling, so any
    number but 50 counts as weaker (``all`` reads more); ``depth_fraction`` and ``reserved_severity_slot`` never do."""
    d = Policy()
    if k == "depth_slices":
        return v < d.depth_slices
    if k == "structural_depth_slices":
        return v < d.structural_depth_slices
    if k == "structural_screen_slices":
        return v != SCREEN_ALL
    if k == "depth_threshold":
        return v > d.depth_threshold
    if k == "checker_seconds":
        return v < d.checker_seconds
    if k == "screen_slices":
        return v != SCREEN_ALL and v != d.screen_slices
    if k == "depth_max":
        return v < d.depth_slices
    return False


def backed(record) -> bool:
    """An elicitation record of the person's yes."""
    return isinstance(record, dict) and record.get("action") == "accept" and bool(record.get("request_id"))


def write_first_look(root: str | Path, *, decided_by: dict | None = None, **keys) -> Path:
    """Set ``first_look`` keys in ``.deixon/policy.yaml`` (``None`` removes a key), validated as
    ``load_policy`` validates them; every other key and section is kept. ``decided_by`` (the person's
    elicitation record) is stored for each weaker key written with it; a key written without it loses any earlier
    record, so a person's yes never backs a value they did not see."""
    p = state_path(root, "policy.yaml")
    data = (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}
    if not isinstance(data, dict):
        raise PolicyError(f"{p}: expected a mapping")
    fl = dict(data.get("first_look") or {})
    records = dict(fl.pop("decided_by", None) or {})
    for k, v in keys.items():
        if k not in _KEYS["first_look"] or k == "decided_by":
            raise PolicyError(f"unknown key first_look.{k} (known: {sorted(_KEYS['first_look'] - {'decided_by'})})")
        records.pop(k, None)
        if v is None:
            fl.pop(k, None)
        else:
            fl[k] = _first_look_value(p, "first_look", k, v)
            if decided_by is not None and weaker(k, fl[k]):
                records[k] = {**decided_by, "value": fl[k]}
    if records:
        fl["decided_by"] = records
    data["first_look"] = fl
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    load_policy(root)                              # the whole file still loads
    return p


def load_policy(root: str | Path) -> Policy:
    p = state_path(root, "policy.yaml")
    if not p.exists():
        return Policy()
    data = yaml.safe_load(p.read_text()) or {}
    if not isinstance(data, dict):
        raise PolicyError(f"{p}: expected a mapping")
    values = {}
    for section, items in data.items():
        if section == "evidence":
            from ..driver.backing import evidence_backed, pinned
            if pinned() is not None and (items or {}).get("decided_by") and not evidence_backed(root, items):
                continue                  # an evidence choice no signed envelope backs is not a choice
            values["evidence"] = parse_evidence(items or {}, f"{p}: evidence")
            continue
        if section == "registry":
            if items is not None and not isinstance(items, str):
                raise PolicyError(f"{p}: registry must be a path string, not {items!r}")
            values["registry"] = items
            continue
        if section == "judge":
            from ..driver.backing import judge_backed, pinned
            if pinned() is not None and (items or {}).get("decided_by") and not judge_backed(root, items):
                continue                  # a judge choice no signed envelope backs is not a choice
            values["judge"] = parse_judge(items or {}, f"{p}: judge")
            continue
        if section not in _KEYS:
            raise PolicyError(f"{p}: unknown section {section!r} "
                              f"(known: {sorted(_KEYS) + ['evidence', 'judge', 'registry']})")
        records = (items or {}).get("decided_by") if section == "first_look" else None
        if records is not None and not isinstance(records, dict):
            raise PolicyError(f"{p}: first_look.decided_by must map each setting to the person's elicitation record")
        for k, v in (items or {}).items():
            if k not in _KEYS[section]:
                raise PolicyError(f"{p}: unknown key {section}.{k} (known: {sorted(_KEYS[section])})")
            if k == "decided_by":
                continue
            v = _first_look_value(p, section, k, v)
            if section == "first_look" and weaker(k, v):
                rec = (records or {}).get(k)
                if not (backed(rec) and rec.get("value") == v):
                    values.setdefault("unbacked", ())
                    values["unbacked"] = values["unbacked"] + ((k, v),)
                    continue          # a weaker value nobody backed: the default is used
            values[k] = v
    return Policy(**values)


class RunNotAllowed(Refusal):
    pass


#: The recorded-call replay re-executes frozen reproduce calls with this set: the only path on which
#: running code is still allowed, so old recorded calls keep replaying. Fresh invocations refuse
#: regardless of the policy (deixon is static-only).
REPLAY_ENVS = ("DEIXON_REPLAY",)


def require_running_allowed(root: str | Path, mode: str = "run_local") -> Evidence:
    """Refuse to execute the user's code.

    Static-only: fresh invocations always refuse, whatever the
    policy records. The replay sets ``DEIXON_REPLAY`` and keeps the old
    policy check."""
    if not any(os.environ.get(e) for e in REPLAY_ENVS):
        raise RunNotAllowed(
            "deixon is static-only (no code execution): the reproduce tools refuse fresh invocations; "
            "confirm the counterexample statically with confirm_counterexample")
    ev = load_policy(root).evidence
    if not ev.allows(mode):
        raise RunNotAllowed(
            f"the evidence policy does not allow {mode}: "
            + ("nobody has chosen how deixon may gather evidence, so it reads code only; ask the person with "
               "choose_evidence_policy" if not ev.chosen else
               f"the person chose {list(ev.modes)}") + ". The counterexample stays a model-level finding.")
    return ev


def write_evidence(root: str | Path, items: dict) -> Evidence:
    """Store the person's evidence choice (validated; it must carry its elicitation record),
    keeping the policy's other sections."""
    if not isinstance(items, dict) or not items.get("decided_by"):
        raise PolicyError("an evidence choice is stored only with the elicitation record of the person who made it")
    ev = parse_evidence(items)
    p = state_path(root, "policy.yaml")
    data = (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}
    data["evidence"] = {k: v for k, v in items.items() if v not in (None, [], "")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    load_policy(root)                      # the whole file still loads
    return ev


def write_judge(root: str | Path, items: dict) -> Judge:
    """Store the person's judge choice (validated; it must carry its elicitation record),
    keeping the policy's other sections."""
    if not isinstance(items, dict) or not items.get("decided_by"):
        raise PolicyError("a judge choice is stored only with the elicitation record of the person who made it")
    j = parse_judge(items)
    p = state_path(root, "policy.yaml")
    data = (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}
    data["judge"] = {k: v for k, v in items.items() if v not in (None, [], "")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    load_policy(root)                      # the whole file still loads
    return j
