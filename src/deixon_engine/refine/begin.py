"""The entry prompt: what are we doing here.

``begin_run`` (the MCP tool) calls this first in a project. When a run is
already active its state is reported instead of prompting again; otherwise the
person picks a goal — a new system (offered only when the folder holds no
code), a new capability, specifying a new feature, a bug fix, a first use
on existing code, or reviewing a change — and the answer routes into the workflow (skill
``workflow``) at its entry. Specs stay behind the scenes throughout:
the person is told their code must pass machine-checked guardrails, and the English
acceptance scenarios are the contract they read.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..errors import Refusal, StateTreeRefused
from ..layout import STATE, require_state_dir, state_path
from .questions import QuestionLog


class RunNotBegun(Refusal):
    """A stateful tool was called where no run began and no bypass was recorded."""

SOURCE_SUFFIXES = frozenset({".py", ".java"})
PROJECT_MARKERS = frozenset({"pyproject.toml", "setup.py", "setup.cfg", "pom.xml", "build.gradle",
                             "build.gradle.kts", "package.json", "go.mod", "Cargo.toml", "Makefile"})
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "target", "build",
                       "dist", STATE, ".idea", ".vscode"})
_SCAN_CAP = 5000

QUESTION = "What are we doing?"
QUESTION_EMPTY = "No code here. Describe a new system to build?"
DETAILS = (f"Machine-checked guardrails; specs in {STATE}/; "
           "English scenarios are the contract.")
CHOICES_CODE = ("New capability", "Bug fix for a failure", "New feature",
                "First use on existing code", "Review a change")
CHOICES_EMPTY = ("Yes, start",)

GOALS_CODE = ("capability", "bugfix", "feature", "adoption", "review")
GOALS_EMPTY = ("new-system",)

FRAMING = ("I'll verify the design with formal models as I go — Alloy for structure, TLA+ for "
           f"behavior — and the code must satisfy them. Specs live in {STATE}/ if you want to "
           "review; the acceptance scenarios in plain English are the contract.")

ROUTES = {
    "new-system": {"skill": "workflow", "entry": "E1",
                   "flow": "greenfield-run.md (E1: S1 requirements, S2 hand-off, S3-S5 to golden)",
                   "first": "invite a description in their own words (one line is fine), then draft "
                            "and confirm its requirements (S1)"},
    "capability": {"skill": "workflow", "entry": "E2",
                   "flow": "use-cases.md use-case 3 (E2: grounded delta, S1-S5)",
                   "first": "ask what to add (draft the intent as a guess from a one-liner), then "
                            "declare the intent and receive its guardrails"},
    "bugfix": {"skill": "workflow", "entry": "E2",
               "flow": "use-cases.md use-case 2 (E2: report to requirement and property, "
                       "fails-before/holds-after)",
               "first": "ask for the symptom or trace (offer a first-look triage when they have none), "
                        "then draft the requirement and the property it must fail before the fix"},
    "feature": {"skill": "workflow", "entry": "E2",
                "flow": "greenfield-run.md (E2: a feature in an existing system, grounded delta)",
                "first": "ask which feature to specify (a short name for its folder under "
                         f"{STATE}/features/), confirm the existing behaviour it relies on as context "
                         "requirements, then draft and confirm the feature's own requirements"},
    "adoption": {"skill": "workflow", "entry": "E0",
                 "flow": "first-look triage, then the workflow to the first golden copy",
                 "first": "offer a first-look triage over the risky areas (one line on what worries "
                          "them is fine), then pin down the top area toward the first golden copy"},
    "review": {"skill": "workflow", "entry": "E3",
               "flow": "review-diff.md (E3: the diff against the golden copy, lazy-check touched slices)",
               "first": "ask which change to review (the working tree, a commit range, or a PR), "
                        "export its two trees, and review the diff against the golden copy"},
}


def has_code(root: str | Path) -> bool:
    """Whether ``root`` holds an existing project: sources or a project marker outside the
    skipped directories (environments, build outputs, state folders, hidden trees)."""
    root = Path(root)
    stack = [root]
    seen = 0
    while stack and seen < _SCAN_CAP:
        try:
            entries = list(stack.pop().iterdir())
        except OSError:
            continue
        for e in entries:
            seen += 1
            name = e.name
            if name.startswith(".") and e.is_dir():
                continue
            if e.is_dir():
                if name not in SKIP_DIRS:
                    stack.append(e)
            elif name in PROJECT_MARKERS or e.suffix in SOURCE_SUFFIXES:
                return True
    return False


def run_state(root: str | Path) -> dict | None:
    """The active run's state, or None when no run ever started here (no questions asked and
    no answers file). ``begin_run`` prompts only in the None case."""
    try:
        questions = QuestionLog(root).questions()
    except (OSError, ValueError):
        questions = {}
    answers = state_path(root, "answers.yaml")
    try:
        answers_file = answers.exists()
    except OSError:
        answers_file = False
    if not questions and not answers_file:
        return None
    asked = len(questions)
    answered = sum(1 for q in questions.values() if q.status == "answered")
    return {"questions_asked": asked, "questions_answered": answered, "answers_file": answers_file}


STATELESS_MAX_BYTES = 4096


def _state_json(root: Path, name: str, *, max_bytes: int, what: str):
    """The parsed JSON of a state file under ``.deixon``, or None when the file is genuinely absent.

    Every other shape refuses by name (``StateTreeRefused``): a ``.deixon`` that is not a directory, a
    state file that is a directory, bytes the reader cannot decode, JSON it cannot parse, or a record over
    ``max_bytes``. A malformed entry must never read as "no state" — that absence is an answer a gate
    downstream would accept."""
    require_state_dir(root)
    state = state_path(root, name)
    try:
        text = state.read_text()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateTreeRefused(f"{name} cannot be read ({exc.strerror or type(exc).__name__}): {what}")
    if len(text.encode("utf-8")) > max_bytes:
        raise StateTreeRefused(
            f"{name} is {len(text.encode('utf-8'))} bytes, over its {max_bytes}-byte bound: {what}")
    try:
        return json.loads(text)
    except ValueError as exc:
        raise StateTreeRefused(f"{name} is not JSON ({exc}): {what}")


def _refuse_non_file(state: Path, name: str) -> None:
    """A state file that exists but is a directory refuses, so a write never becomes a bare ``OSError``."""
    try:
        if state.exists() and not state.is_file():
            raise StateTreeRefused(f"{name} is not a file, so the engine cannot write its record; "
                                   "repair or remove it")
    except OSError:
        pass


def note_stateless(root: str | Path, reason: str) -> dict:
    """Record that ``root`` is used for one-shot calls with no run: the explicit
    bypass around ``require_run``. Refuses an empty reason. A later ``begin_run``
    supersedes the bypass (a bypassed run can never complete)."""
    if not str(reason).strip():
        raise RunNotBegun("a stateless bypass needs a reason: why this work needs no run")
    root = Path(root)
    if not root.is_dir():
        raise RunNotBegun(f"not a directory: {root}")
    require_state_dir(root)
    state = state_path(root, "stateless.json")
    _refuse_non_file(state, "stateless.json")
    state.parent.mkdir(parents=True, exist_ok=True)
    rec = {"reason": str(reason).strip(), "at": time.time()}
    state.write_text(json.dumps(rec, sort_keys=True) + "\n")
    return {"stateless": True, **rec}


def stateless(root: str | Path) -> dict | None:
    """The recorded bypass, or None when this root was never bypassed. A malformed or wrong-type
    record is refused by name, never read as no bypass."""
    rec = _state_json(Path(root), "stateless.json", max_bytes=STATELESS_MAX_BYTES,
                      what="the stateless bypass must be a JSON object with a reason")
    if rec is None:
        return None
    if not isinstance(rec, dict) or not rec.get("reason"):
        raise StateTreeRefused("stateless.json is not a stateless record (a JSON object with a reason); "
                               "repair or remove it, or record a real reason with note_stateless")
    return rec


def clear_stateless(root: str | Path) -> None:
    """Drop the bypass: a real run supersedes one-shot use. Never raises."""
    try:
        state_path(root, "stateless.json").unlink()
    except OSError:
        pass


def record_entry(root: str | Path, goal: str, entry: str, skill: str) -> dict:
    """Record where the run entered (goal, entry, skill): completion gates read it
    (an E2 run completes only over a gated diff). Overwrites on re-entry.
    ``skill_sha_at_start`` pins the skill's bytes, so a resume after an upgrade can tell
    the agent its cached read went stale (``resume_skill_hint``)."""
    from ..mcp.skills import skill_sha
    rec = {"goal": goal, "entry": entry, "skill": skill, "at": time.time(),
           "skill_sha_at_start": skill_sha(skill)}
    state = state_path(root, "entry.json")
    _refuse_non_file(state, "entry.json")
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def read_entry(root: str | Path) -> dict | None:
    """The recorded entry, or None (runs begun before entries were recorded). A malformed or wrong-type
    record is refused by name, never read as no entry."""
    rec = _state_json(Path(root), "entry.json", max_bytes=STATELESS_MAX_BYTES,
                      what="the run entry must be a JSON object with a goal, entry and skill")
    if rec is None:
        return None
    if not isinstance(rec, dict) or not rec.get("entry"):
        raise StateTreeRefused("entry.json is not a run-entry record (a JSON object with an entry); "
                               "repair or remove it")
    return rec


def resume_skill_hint(root: str | Path) -> dict:
    """The skill-sha resume hint for the ``begin_run`` returning reply: ``skill_sha_at_start``
    (the entry record's pin) plus ``skill_sha_now`` (today's bytes), with ``next`` naming a
    re-read when they differ. Never raises: a resume hint must not brick a run, so an
    unreadable record reads as no hint (every gate that needs the entry still refuses it
    by name), a renamed or removed skill reads as stale, and a pre-schema record (no pin)
    is baselined at today's bytes so it nags exactly once."""
    try:
        entry = read_entry(root)
    except (Refusal, OSError, ValueError):
        return {}
    if not entry or not entry.get("skill"):
        return {}
    skill = entry["skill"]
    from ..mcp.skills import skill_sha
    try:
        now = skill_sha(skill)
    except (Refusal, OSError, ValueError):
        return {"skill_sha_at_start": entry.get("skill_sha_at_start"), "skill_sha_now": None,
                "next": f"the {skill!r} skill this run began with is gone or renamed; "
                        "re-read the skill for this work before continuing"}
    start = entry.get("skill_sha_at_start")
    if start is None:
        try:
            state = state_path(root, "entry.json")
            state.write_text(json.dumps({**entry, "skill_sha_at_start": now}, sort_keys=True) + "\n")
        except (OSError, ValueError):
            pass
        return {"skill_sha_at_start": None, "skill_sha_now": now,
                "next": f"this run began before skill versions were recorded; re-read the {skill!r} "
                        f"skill before continuing: read_skill(\"{skill}\")"}
    if start != now:
        return {"skill_sha_at_start": start, "skill_sha_now": now,
                "next": f"the {skill!r} skill changed since this run began; re-read it before "
                        f"continuing: read_skill(\"{skill}\")"}
    return {"skill_sha_at_start": start, "skill_sha_now": now}


def require_run(root: str | Path) -> None:
    """Refuse stateful work where no run began: no questions asked, no answers
    file, and no recorded bypass. The agent either begins a run (entry routing,
    the skill, the flow) or records why this work needs none. A missing directory
    passes: path validation stays the tool's (InvalidPath), not the gate's."""
    if not Path(root).is_dir():
        return
    if run_state(root) is None and stateless(root) is None:
        raise RunNotBegun(
            "no run began here: call begin_run first (it routes the work to its skill "
            "and flow), or record why this work needs no run with note_stateless")


def entry_prompt(code: bool) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    """(question, details, choices, goals) for a folder with (or without) code. The new-system
    goal is offered only when there is no code; both forms fit the person's form limit."""
    if code:
        return QUESTION, DETAILS, CHOICES_CODE, GOALS_CODE
    return QUESTION_EMPTY, DETAILS, CHOICES_EMPTY, GOALS_EMPTY


def route_for(goal: str) -> dict:
    """The skill, flow, and first step carrying ``goal``, with the framing line the agent
    relays to the person once."""
    skill = ROUTES[goal]["skill"]           # the server serves it; read it before the first step
    return {"goal": goal, **ROUTES[goal], "skill_uri": f"skill://deixon/{skill}",
            "read_first": f"read_skill(\"{skill}\")", "framing": FRAMING}
