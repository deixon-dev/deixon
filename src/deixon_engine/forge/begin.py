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

from pathlib import Path

from ..layout import STATE, state_path
from .questions import QuestionLog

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
