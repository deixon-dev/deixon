"""The MCP server: the engine's tools for the user's agent.

Thin by design: every tool calls the engine and returns plain data. The gates live in the
engine; this layer adds the one gate only a server can hold — answers and approvals are
taken from the person by MCP elicitation, and no tool accepts an answer from the agent.

Run with ``python -m deixon_engine.mcp`` (stdio).
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
import os
import re
import sys
import time
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, StrictInt

from mcp.server.mcpserver import Context, MCPServer

from ..confirm import BRANCHES as BRANCHES_NOTE
from .skills import INSTRUCTIONS as SKILL_INSTRUCTIONS, URI as SKILL_URI, note_served, skill_list, skill_names, skill_sha, skill_text, skill_title

from ..compose.check import check_module_spec, module_complete_schedule
from ..compose.interfaces import (
    bind_client,
    check_refinement,
    dependants as _dependants,
    library,
    promote as _promote,
    publish_interface,
    recheck_plan as _recheck_plan,
    stale_dependants,
)
from ..deploy.infer import SERVER_PROFILE, no_deployment, propose, server_reading
from ..deploy.model import (DIMENSIONS, LIBRARY_DIMENSIONS, LIBRARY_PROFILE, LIBRARY_PROFILES, QUESTIONS,
                            library_dimensions, question as question_text, tree_language,
                            DeploymentModel, canonical_profile)
from ..deploy.answers import (AnswersFileError, QuestionAnswers, answered_by, answers_path, load_answers_file,
                               provenance, resolve_typed, yes_no, yes_no_unknown)
from ..deploy.store import DeploymentStore, apply_answers_file, file_profile
from ..elicitations import open_questions as _open_elicitations, record_asked, has_open_library_questions
from ..errors import OperationRefused, Refusal, shown_path
from ..findings import contract as FC
from ..findings import report as FR
from ..findings import store as FS
from .. import progress
from .. import provenance as P
from .. import rundir
from ..progress import ProgressMiddleware
from ..refine.analysis import QUESTION_KINDS, analyse_alloy, done
from ..refine.begin import clear_stateless, entry_prompt, has_code, note_stateless as record_stateless, read_entry, record_entry, require_run, route_for, run_state
from ..refine.questions import (CHOICES_HINT, QuestionLog, QuestionRefused, _one_line, check_question_text,  # noqa: F401
                               question_form)
from .text_forms import DISCUSS_REASON, _asks_help, elicit_text, send_form
from ..gates import OverconstrainedModel, check_alloy, check_tla
from ..hints import append_hint
from ..index.concurrency import concurrency_facts as static_concurrency_facts
from ..index.python import build_index


JAVA_SWITCH = "Java: no interpreter lock; any two statements of different threads may interleave"


def _java_census(root: str):
    """A Java tree's census from the extractor's facts, as ``census_report`` gives it."""
    from ..facts.raw import java_census
    from ..index.java import extract
    return java_census(extract(root), root)


def _java_inputs(root: str):
    """The dxfacts inputs (index, facts, patterns, census) of a Java tree, or None for any other tree."""
    from ..index.java import is_java_tree, java_inputs
    return java_inputs(root) if is_java_tree(root) else None


def _go_inputs(root: str):
    """The dxfacts inputs of a Go tree, or None for any other tree (never a Java tree: callers check Java first)."""
    from ..index.go import go_inputs, is_go_tree
    return go_inputs(root) if is_go_tree(root) else None


def _go_census(root: str):
    """A Go tree's census from the extractor's facts, as ``census_report`` gives it."""
    from ..facts.raw import go_census
    from ..index.go import extract
    return go_census(extract(root), root)


def _node_inputs(root: str):
    """The dxfacts inputs of a Node tree, or None for any other tree (callers check Java/Go first)."""
    from ..index.node import is_node_tree, node_inputs
    return node_inputs(root) if is_node_tree(root) else None


def _node_census(root: str):
    """A Node tree's census from the extractor's facts, as ``census_report`` gives it."""
    from ..facts.raw import node_census
    from ..index.node import extract
    return node_census(extract(root), root)


def _lean_inputs(root: str):
    """The dxfacts inputs of a Lean tree, or None for any other tree (callers check the rest first)."""
    from ..index.lean import is_lean_tree, lean_inputs
    return lean_inputs(root) if is_lean_tree(root) else None


def _lean_census(root: str):
    """A Lean tree's census from the extractor's facts, as ``census_report`` gives it."""
    from ..facts.raw import lean_census
    from ..index.lean import extract
    return lean_census(extract(root), root)


def _proposal_index(root: str):
    """``(ext, index)``: the tree's dxfacts inputs (None on the legacy Python path) and the index proposals
    are hashed on. ``next_sweep_modules`` recomputes lapses on it, and ``propose_slices`` records ``code_hash``
    on the same expression inline (its one ``_inputs_for`` call also gives the language), so the two agree on
    every language."""
    ext, _ = _inputs_for(root)
    return ext, (ext.index if ext is not None else build_index(root))


def _inputs_for(root: str):
    """The dxfacts inputs of a Java, Go, Node or Lean tree with its language.
    Java first, then Go, Node, Lean. A tree that is none of these is routed through raw v2 rows
    by default (the Python emitter; byte-identical to the direct pipeline by the differential gate), unless
    DEIXON_NATIVE_PYTHON is set (escape hatch: the legacy direct pipeline)."""
    java = _java_inputs(root)
    if java is not None:
        return java, "java"
    go = _go_inputs(root)
    if go is not None:
        return go, "go"
    node = _node_inputs(root)
    if node is not None:
        return node, "node"
    lean = _lean_inputs(root)
    if lean is not None:
        return lean, "lean"
    if os.environ.get("DEIXON_NATIVE_PYTHON"):
        return None, None
    from ..facts.pyemit import inputs as _py_inputs
    return _py_inputs(root), "python"


#: The on-demand model-slice card per detected language (skills-policy rollout 5): the tools
#: that see the tree's language name the run's card in ``next``. Lean has no card; it reads
#: the router. ``None`` is the legacy direct pipeline, which is a Python tree.
MODEL_SLICE_CARDS = {"python": "model-slice-python", "java": "model-slice-java",
                     "go": "model-slice-go", "node": "model-slice-node"}


def _model_slice_card(lang: str | None) -> str:
    """The model-slice card the run reads: its language's, else the router."""
    return MODEL_SLICE_CARDS.get(lang or "python", "model-slice")


#: G1-1 condensed cfg-forms clause appended to ``generate_skeleton``'s ``next`` (frozen at build).
#: C1/C2/C3-decision/C4/C7 forms only — no W1–W4 text, no Init/guard content. The delivery test
#: pins its C1/C3/C4 substrings and the size gate its line bound; any change to these bytes after
#: freeze is a re-pin event recorded in the seal.
SKELETON_NEXT_CFG_FORMS = (
    "Cfg forms before refining: `SPECIFICATION <spec-definition-name>`; "
    "`INVARIANT`/`PROPERTY` entries are bare names; `Spec` is never an `INVARIANT` — "
    "declare each definition by its kind or by use, or tag it `@not-checked <reason>`; "
    "`tla_check` takes file paths for `module` and `cfg`. "
    "Full forms: the cfg-forms block in your modelling card."
)


#: G1-3 check-cadence advisory, one sentence appended to ``generate_skeleton``'s ``next``.
#: Routing-independent: constructed here in server.py, never read from a skill file. The two
#: numbers (5 and 3) are seal-frozen placeholders (N_first=5, N_blind=3); the text form is
#: fixed and the seal may substitute the values.
_CADENCE_NEXT = (
    "Check cadence: call `tla_check` right after the first complete draft "
    "(one whose `Init` is written, not `FALSE` or missing; where at least one "
    "action of yours is reached by `Next`; and whose `.cfg` is present), within "
    "the first 5 write/edit turns to the spec; between checks, at most 3 "
    "consecutive write/edit turns to `.tla`/`.cfg` may pass (any `tla_check` "
    "resets the count, whatever it returns); and each repair edit made in "
    "response to a check result (error or verdict) is followed by a re-check "
    "before further polish."
)


#: The refine step card per done-reason fragment (F1c): ``refine_done`` names the cards its
#: reasons point at. Fragments are stable reason prefixes; anything unmapped reads the router.
REFINE_REASON_CARDS = (
    ("inputs-undeclared:", "refine-step-7b"),
    ("inputs-confirm:", "refine-step-7b"),
    ("unknown-input:", "refine-step-7b"),
    ("unstated-guard:", "refine-step-7"),
    ("can-get-stuck:", "refine-step-7"),
    ("never-served:", "refine-step-7"),
    ("interaction:", "refine-step-7"),
    ("lint:", "refine-step-4"),
    ("question(s) still open", "refine-step-5"),
    ("scenario(s) not yet accepted", "refine-step-8"),
    ("in no feature slice", "refine-step-0"),
    ("no @req tag on a property shown able to fail", "refine-step-2"),
    ("analysis over budget", "refine-step-4"),
    ("NFR assumption owed", "refine-step-1b"),
    ("fresh reading owed", "refine-step-6b"),
    ("fresh restatement owed", "refine-step-6b"),
    ("reading-differs not asked", "refine-step-6b"),
    ("unclear not asked", "refine-step-6b"),
    ("requirement-removed", "refine-step-8"),
)

#: The refine step card per open-question kind (F1c): ``open_questions`` names the cards its
#: open refine questions point at. Unmapped kinds read the router.
REFINE_KIND_CARDS = {
    "contradiction": "refine-step-5", "allowed": "refine-step-5", "never-applies": "refine-step-5",
    "consequence": "refine-step-5", "vacuous": "refine-step-5", "gap": "refine-step-5",
    "already-true": "refine-step-5", "unformalizable": "refine-step-5",
    "uncovered": "refine-step-4",
    "can-get-stuck": "refine-step-7", "never-served": "refine-step-7",
    "interaction": "refine-step-7", "unstated-guard": "refine-step-7",
    "unknown-input": "refine-step-7b", "inputs-confirm": "refine-step-7b",
    "reading-differs": "refine-step-6b", "unclear": "refine-step-6b",
    "story-unclear": "refine-step-6b",
    "requirement-removed": "refine-step-8",
}


def _refine_cards_for_reasons(reasons: list[str]) -> list[str]:
    """Up to three step cards the reasons point at, in reason order; else the router."""
    cards = []
    for reason in reasons:
        for fragment, card in REFINE_REASON_CARDS:
            if fragment in reason and card not in cards:
                cards.append(card)
                break
    return cards[:3] or ["refine-requirements"]


def _refine_cards_for_kinds(kinds) -> list[str]:
    """Up to three step cards the open kinds point at, in question order."""
    cards = []
    for kind in kinds:
        card = REFINE_KIND_CARDS.get(kind, "refine-requirements")
        if card not in cards:
            cards.append(card)
    return cards[:3]


def coverage_report(root: str, service: str | None = None) -> dict:
    """The ``coverage`` tool's reply as a plain function, so the prose gate checks a draft's pasted
    block against the same bytes the tool serves. ``report_block`` is the paste-ready tail of the
    first-look report (``survey.coverage.coverage_block``); it renders ``modules`` and ``parse`` only."""
    from ..survey.coverage import coverage_block
    ext, lang = _inputs_for(root)
    if ext is not None and lang in ("java", "go", "node", "lean"):  # the extractor's index, with its census
        cen = _java_census(root) if lang == "java" else _go_census(root) if lang == "go" \
            else _node_census(root) if lang == "node" else _lean_census(root)
        out = {"modules": [asdict(r) for r in coverage_map(ext.index, cen)],
               "parse": parse_summary(ext.index)}
    else:
        index = ext.index if ext is not None else build_index(root)   # Python-through-raw flows here
        store = DeploymentStore(root)
        models = [store.load(service, p) for p in store.profiles(service)] if service else []
        rows = coverage_map(index, census(index, models, load_shared(root)))
        out = {"modules": [asdict(r) for r in rows], "parse": parse_summary(index)}
    out["report_block"] = coverage_block(out)
    return out
from ..layout import STATE, module_spec_dir, registry_for, state_dir, state_path, state_rel
from ..layout import state_inventory as _layout_state_inventory
from ..prereqs import check_prerequisites
from ..repro import (DETERMINISTIC, GIL_UNREACHABLE, FindingLog, complete_schedule, failing_test, reproduce,
                     require_thread_steps)
from ..skeleton.tla import generate, merge, slice_coverage
from ..survey.bundles import BundleError
from ..survey.census import census, clone_boundary, load_shared
from ..survey.coverage import coverage_map, parse_summary
from ..survey.gate import GateError, gate, hook_text
from ..survey.hunt import hunt
from ..survey.miner import mine
from ..survey.policy import load_policy, require_running_allowed, write_evidence, write_judge
from ..survey.store import SpecStore


class Answer(BaseModel):
    answer: str = Field(description="Your answer, in your own words")


_NUMBER = re.compile(r"^[#(]?\s*(\d+)\s*[.)]?$")


def _plain(text: str) -> str:
    return text.strip().strip("\"'`\u201c\u201d\u2018\u2019").strip().rstrip(".").strip().casefold()


def match_choice(typed: str, choices: list[str]) -> str | None:
    """The offered choice a typed answer names: its full text (case, surrounding spaces and quotes, and a
    trailing '.' ignored) or its number (``2``, ``2.``, ``#2``, ``(2)``). Anything else -- part of a choice, a
    qualified choice, two numbers, free text -- names none, and None is returned."""
    m = _NUMBER.match(typed.strip())
    if m:
        n = int(m.group(1))
        return choices[n - 1] if 1 <= n <= len(choices) else None
    plain = _plain(typed)
    hits = [c for c in choices if _plain(c) == plain]
    return hits[0] if len(hits) == 1 else None


class ScenarioAnswer(BaseModel):
    answer: str = Field(description="Type yes to accept it, or say what should happen instead")


ACCEPT_WORDS = {"yes", "y", "accept", "accepted", "ok"}


class Accept(BaseModel):
    accepted: bool = Field(description="Is this the behaviour you want?")
    comment: str = Field(default="", description="If not, what should happen instead")


class EvidenceChoice(BaseModel):
    # asked as five short forms, each within FORM_LIMIT; the first carries EVIDENCE_QUESTION
    run_local: bool = Field(default=False, description="May it replay counterexamples by running your code on this "
                            "machine, with stand-ins for outside services?")
    run_test_env: bool = Field(default=False, description="May it replay against real services in a test "
                               "environment you name next? Never production.")
    # asked only after a Yes to run_test_env (an answer after a No is refused)
    test_environment: str = Field(default="", description="Which test environment should it use?",
                                  json_schema_extra={"only_if": "run_test_env", "words": True})
    observations: str = Field(default="", description="Logs or traces it may read instead of running anything: "
                              "paths, comma-separated", json_schema_extra={"words": True})
    # a numbered pick-one like the others (a quoted list invites "1")
    bug_requires: Literal["default", "statically confirmed", "reproduced on the code", "reproduced against real services",
                          "observed in the system"] = Field(
        default="default", description="What must a finding reach to be reported as a bug?")


class JudgeSetupAnswer(BaseModel):
    # asked as short forms (provider, model unless other needs its prefix too, budget); the first carries the message
    provider: Literal["anthropic", "openai", "gemini", "other"] = Field(description="Whose API answers judge calls?")
    other_provider: str = Field(default="", description="The provider prefix, when other",
                                json_schema_extra={"only_if": "provider=other", "words": True})
    model: str = Field(description="The model id, as the provider names it", json_schema_extra={"words": True})
    budget_tokens: float = Field(default=50000, description="Per-call token cap")
    allow_uncalibrated: Literal["yes", "no"] = Field(
        default="no", description="A model with no calibration record on a measured judgment: allow it "
                                  "anyway (its answers are flagged)?")


class SharingAnswer(BaseModel):
    shared: Literal["yes", "no", "unknown"] = Field(
        description="No means each thread has its own, or only one thread uses it")
    comment: str = Field(default="", description="Anything that qualifies the answer")


class Confirm(BaseModel):
    confirmed: bool = Field(description="Right? If not: No, then the fixes (No, threads: 8)")
    corrections: str = Field(default="", description="If not, what is wrong: one correction per line or separated by "
                             "';', as '<dimension>: <value>' (threads: 8) or 'profile: <profile>' (profile: library)")


# the two deployment questions (free text let "why do you care?" be stored as the Python runtime)
# with fixed answer words are numbered choices, asked again when unclear, each with a form text of its own
class RuntimeAnswer(BaseModel):
    runtime: Literal["cpython-gil", "cpython-free-threaded", "pypy", "cpython2-gil", "unknown"] = Field()


class SpecialisationAnswer(BaseModel):
    specialisation: Literal["warmed", "unwarmed", "unknown"] = Field()


CHOICE_DIMENSIONS = {
    "python_runtime": (RuntimeAnswer, "runtime", "Which Python runs this code? cpython-gil: the usual build; "
                       "cpython-free-threaded: 3.13t/3.14t or PYTHON_GIL=0."),
    "gil_specialisation": (SpecialisationAnswer, "specialisation", "Does this code run long enough for CPython to "
                           "specialise calls such as len()? warmed: yes, long-running; unwarmed: no, short-lived "
                           "or cold."),
}


# typed answers (deployment questions, step 1): one schema per kind of question (``deploy/answers.py``)
class StartMethodAnswer(BaseModel):
    method: Literal["fork", "spawn", "forkserver", "unknown"] = Field()   # the question and choices say it
    comment: str = Field(default="", description="Anything that qualifies the answer")


class TargetAnswer(BaseModel):
    function: str = Field(description="The dotted name of the function the process runs (pkg.mod.worker)")
    comment: str = Field(default="", description="Anything that qualifies the answer")


class YesNoAnswer(BaseModel):
    yes: bool = Field()                                                # the question and choices say it
    comment: str = Field(default="", description="Anything that qualifies the answer")


class YesNoUnknownAnswer(BaseModel):
    """Yes/no for typed code-mode questions: unknown closes the question with the worst case assumed.
    Governance tools (withdraw, scan policy, golden drops, intent) keep `YesNoAnswer`: unsure must block there."""
    yes: Literal["yes", "no", "unknown"] = Field()
    comment: str = Field(default="", description="Anything that qualifies the answer")


class UsageAnswer(BaseModel):
    use: Literal["none", "loop", "threads", "both", "unknown"] = Field()   # bare, like StartMethod: the message
    comment: str = Field(default="", description="Anything that qualifies the answer")   # explains; a description
                                                                                         # line would breach FORM_LIMIT


class OptionAnswer(BaseModel):
    value: str = Field(description="The value you set, or 'default' for the code default")
    comment: str = Field(default="", description="Anything that qualifies the answer")


class ProgressAnswer(BaseModel):
    expects_return: Literal["yes", "no", "unknown"] = Field()      # bare: the message asks it already
    within_s: float = Field(default=0, ge=0, description="Within how many seconds, if a bound matters (0: no bound)",
                            json_schema_extra={"only_if": "expects_return=yes"})
    comment: str = Field(default="", description="Anything that qualifies the answer")


class SigtermAnswer(BaseModel):
    on_sigterm: Literal["drain", "kill", "no", "unknown"] = Field(
        description="drain: finish in-flight work, then exit; kill: stop at any point; no: not a concern")
    comment: str = Field(default="", description="Anything that qualifies the answer")


class ScopeAnswer(BaseModel):
    status: Literal["used", "unused", "unknown"] = Field()         # bare: the message explains
    comment: str = Field(default="", description="Anything that qualifies the answer")


class LoopThreadAnswer(BaseModel):
    who: Literal["library_thread", "own_thread", "caller_thread", "unknown"] = Field()   # bare (FORM_LIMIT)
    comment: str = Field(default="", description="Anything that qualifies the answer")


class ReentrantAnswer(BaseModel):
    choice: Literal["refuse", "serialize", "independent-resources"] = Field()   # the question and choices say it
    comment: str = Field(default="", description="Anything that qualifies the answer")


TYPED_SCHEMA = {"loop_thread": (LoopThreadAnswer, "who"),
                "scope": (ScopeAnswer, "status"), "start_method": (StartMethodAnswer, "method"), "process_target": (TargetAnswer, "function"),
                "process_lock": (YesNoUnknownAnswer, "yes"), "loop": (YesNoUnknownAnswer, "yes"),
                "lifecycle": (YesNoUnknownAnswer, "yes"),
                "usage": (UsageAnswer, "use"), "option": (OptionAnswer, "value"),
                "progress": (ProgressAnswer, None), "failure": (YesNoUnknownAnswer, "yes"),
                "reentrant": (ReentrantAnswer, "choice")}


def _typed_schema(kind: str, subject: str):
    """(schema, the answer from the elicited data) for a typed question (F4's answer has two fields; F5's sigterm
    is drain / kill / no)."""
    if kind == "progress":
        return ProgressAnswer, lambda d: {"expects_return": d.expects_return, "within_s": d.within_s or None}
    if subject == "failure:sigterm":
        return SigtermAnswer, lambda d: d.on_sigterm
    schema, field_name = TYPED_SCHEMA[kind]
    return schema, lambda d: getattr(d, field_name)


def _temporal_answers(root: str) -> tuple[dict, str | None]:
    """The person's F4/F5 answers by subject (``progress:``/``failure:``) for the skeleton, and the reason the answers
    file was refused (malformed: none of it is read), or None. A bad driver envelope raises instead of degrading."""
    from ..driver import DriverRefused
    try:
        load_answers_file(root)
        refused = None
    except AnswersFileError as exc:
        refused = str(exc)
    try:
        qa = QuestionAnswers(root).all()
    except DriverRefused:
        raise                                   # a bad envelope refuses; it never degrades to unread
    except Refusal:
        qa = {}
    return {k: v for k, v in qa.items() if k.startswith(("progress:", "failure:"))}, refused


def _confirmation_group(v) -> str:
    """Where a dimension's value came from, as a page shows it: the file it was read from, answered, or not
    applicable (its long reason stays in the stored model)."""
    if v.status == "inferred":
        src = v.source.split("#")[0]
        return f"read from {src}" if "/" in src or "." in src else f"inferred ({src})"
    return v.status.replace("-", " ")


def missing_observation(root: str, text: str) -> str | None:
    """The note to ask again with when an observations answer names a path that is not a file or folder under
    the project root (so an "answer" is not taken as a log path), or None. Paths are comma-
    separated and relative to the root; an absolute one must also lie under it. 'none' or nothing names none."""
    if text.strip().casefold() in {"", "none", "-", "n/a"}:
        return None
    top = Path(root).resolve()
    for item in (x.strip() for x in text.split(",")):
        if not item:
            continue
        p = (top / item).resolve()                        # an absolute item replaces the root
        if not p.is_relative_to(top) or not p.exists():
            shown = item if len(item) <= 30 else "..." + item[-30:]       # a path's end names it
            return f"{shown!r} is no file or folder under the project."
    return None


def confirmation_pages(m) -> list[str]:
    """The deployment model to confirm laid out as short forms, each within ``FORM_LIMIT`` with the Yes/No
    question: a header (``shop (prod), part 1 of 3:``), then the dimensions grouped by where their value came from
    (``read from deploy/prod/shop.yaml: instances = 2-12; processes = 2``; ``not applicable: cache; sessions``).
    Every dimension of ``text_for_confirmation()`` is on exactly one page, so all pages together show what is
    confirmed; the full sources stay in the stored model, and the pages shown go in the evidence."""
    from .text_forms import _form, _plan
    from ..refine.questions import FORM_LIMIT
    item = _plan(Confirm)[0]
    kind = ", a library" if m.kind == "library" else ""
    rows = [(_confirmation_group(m.values[d]), d, m.values[d].value) for d in m.dimensions()]
    order = list(dict.fromkeys(g for g, _, _ in rows))
    rows.sort(key=lambda r: order.index(r[0]))            # one group's dimensions together, in dimension order

    def render(page, i, n):
        groups: dict[str, list[str]] = {}
        for g, d, v in page:
            groups.setdefault(g, []).append(f"{d} = {v}" if v else d)
        return "\n".join([f"{m.service} ({m.profile}{kind})" + (f", part {i} of {n}:" if n > 1 else ":")]
                         + [f"{g}: " + "; ".join(ds) for g, ds in groups.items()])

    pages: list[list] = [[]]
    for row in rows:
        trial = pages[-1] + [row]
        if pages[-1] and len(_form(render(trial, 99, 99), item, True, 1, 1)) > FORM_LIMIT:
            pages.append([row])
        else:
            pages[-1] = trial
    return [render(p, i, len(pages)) for i, p in enumerate(pages, 1)]


EVIDENCE_QUESTION = ("How may deixon gather evidence? It may always read your code, and it never runs "
                     "against production.")      # the detail is in the five short forms
JUDGE_QUESTION = ("May deixon call a model directly for small judgement steps (screening, triage, fresh "
                  "readers)? Default no: your agent does them as today. You can turn this on later.")
JUDGE_SETUP_MESSAGE = ("Whose API answers judge calls, which model, the per-call token cap, and "
                         "whether untested models may answer?")
_JUDGE_KEY_STEPS = {
    "anthropic": ("Create an API key at https://console.anthropic.com/ (API keys) and save it — nothing "
                  "else — in a file only you can read, e.g. /path/to/judge.key."),
    "openai": ("Create an API key at https://platform.openai.com/api-keys and save it — nothing else — "
               "in a file only you can read, e.g. /path/to/judge.key."),
    "gemini": ("Create an API key at https://aistudio.google.com/apikey (no GCP project needed) and save "
               "it — nothing else — in a file only you can read, e.g. /path/to/judge.key."),
}


def _nonempty_note(text: str) -> str | None:
    """Ask-again note unless ``text`` names something."""
    return None if text.strip() else "name it (this one takes your own words)"


def _budget_note(text: str) -> str | None:
    """Ask-again note unless ``text`` is a plain positive whole number of tokens."""
    s = text.strip()
    if re.search(r"[a-zA-Z]", s):
        return "type the number plainly, e.g. 50000"
    try:
        v = float(s)
    except ValueError:
        return f"{text!r} is not a number"
    if v < 1 or not v.is_integer():
        return "a whole number of tokens, at least 1"
    return None


def _elicitation_blocked(ctx, legacy: str, tail: str) -> str | None:
    """Why the person cannot be asked through MCP elicitation, or None when it can go ahead.

    Missing client support keeps the legacy sentence; a negotiated protocol version that forbids
    server-to-client requests names its version, so a 2026-07-28 downgrade reads as one. Callers
    check pinned driver mode first."""
    if ctx is None:                     # a headless caller passes no context: nobody can be asked
        return legacy
    caps = ctx.session.client_capabilities
    if caps is None or getattr(caps, "elicitation", None) is None:
        return legacy
    if not ctx.session.can_send_request:
        version = getattr(ctx.session, "protocol_version", None)
        if version is None:
            return legacy
        return f"protocol {version} does not allow the server to send requests to the client, {tail}"
    return None


def _elicitation_ready(ctx) -> str | None:
    from ..driver.backing import pinned
    if pinned() is not None:
        return ("pinned driver mode (DEIXON_DRIVER_PUBKEY is set): no person is asked; the question goes to the "
                "driver through open_questions and comes back in a signed driver.json")
    return _elicitation_blocked(ctx, "this client does not support MCP elicitation, so the question cannot reach "
                                     "the person; nothing is approved (no fallback)",
                                "so the question cannot reach the person; nothing is approved (no fallback)")


def _evidence(ctx, action: str) -> dict:
    info = getattr(ctx.session.client_params, "client_info", None)
    return {"action": action, "request_id": str(ctx.request_id), "client": getattr(info, "name", None),
            "client_version": getattr(info, "version", None), "at": time.time()}


def _bundle(index, name: str) -> tuple[str, ...]:
    b = next((b for b in index.bundles if "+".join(b) == name or name in b), None)
    if b is None:
        raise Refusal(f"no module or bundle named {name!r} in this clone")
    return b


def _slice_record(root: str, slice_id: str) -> dict:
    """A slice's record: ``.deixon/slices/<id>.yaml`` (written by choose_slices), else the proposal of that
    id in ``proposals.json``; refused when neither has it."""
    import json
    import yaml
    from ..survey.slices import slices_dir
    d = slices_dir(root)
    y = d / f"{slice_id}.yaml"
    if y.is_file():
        rec = yaml.safe_load(y.read_text()) or {}
        if isinstance(rec, dict):
            return rec
    p = d / "proposals.json"
    if p.is_file():
        data = json.loads(p.read_text())
        from ..survey.slices import scored_of
        for rec in scored_of(data) + (data.get("pattern_proposals") or []) if isinstance(data, dict) else data:
            if rec.get("id") == slice_id:
                return rec
    raise Refusal(f"no slice {slice_id!r}: neither {y} nor a proposal of that id in {p}; give functions= instead")


def _structural_lazy(base_root: str, head_root: str, f: dict) -> dict:
    """A structural proposal's lazy check: the Alloy skeleton of its class under its pattern, on each tree, written
    to ``<tree>/<state folder>/lazy/<id>/<Model>.als``. A side whose tree lacks the class says so."""
    from ..skeleton.alloy import generate
    cls, pattern = f["state"][0].rsplit(".", 1)[0], f["meta_patterns"][0]
    out = {"kind": "alloy", "class": cls, "pattern": pattern}
    for side, root in (("head", head_root), ("base", base_root)):
        java = _java_inputs(root)
        index = java.index if java is not None else build_index(root)
        try:
            sk = generate(index, cls, pattern=pattern)
        except Refusal as exc:
            out[f"{side}_refused"] = str(exc)
            continue
        d = state_path(root, "lazy", f["id"])
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sk.name}.als").write_text(sk.text)
        out[f"{side}_path"] = str(d / f"{sk.name}.als")
        if side == "head":
            out.update(module=sk.name, path=out["head_path"], text=sk.text)
    if "head_path" not in out:
        out["refused"] = out.get("head_refused", "no skeleton for the head tree")
    return out


def _slice_module_name(rec: dict) -> str:
    """A TLA+ module name for a slice: its first state item's class and attribute (``IOLoop._callbacks`` ->
    ``IOLoopCallbacks``), else its first function's, else its id."""
    from ..skeleton.tla import camel
    ref = (rec.get("state") or [None])[0] or (rec.get("functions") or [None])[0]
    if ref:
        parts = [p for p in str(ref).split("#")[0].split(".") if p]
        name = "".join(camel(p) for p in parts[-2:])
        if re.fullmatch(r"[A-Za-z_]\w*", name or ""):
            return name
    return "Slice" + re.sub(r"\W", "", camel(str(rec.get("id", "x"))))


def _bundle_of_spec(index, module: str) -> tuple[str, ...] | None:
    """The bundle whose spec directory holds ``module`` (the deepest, for nested packages)."""
    path = Path(module).resolve()
    owners = [b for b in index.bundles if module_spec_dir(index, b).resolve() in path.parents]
    return max(owners, key=lambda b: len(module_spec_dir(index, b).parts), default=None)


def _control(control: list | None) -> list | None:
    """A control from JSON: thread names (a serial order) or [thread, step] pairs (a schedule)."""
    if control is None or all(isinstance(c, str) for c in control):
        return control
    return [(str(t), str(s)) for t, s in control]


def _reproduction(rep, v, harness: str, root: str) -> dict:
    out = {"reproduction": asdict(rep), "verdict": _verdict(v),
           "failing_test": failing_test(rep, harness, root) if rep.reproduced or rep.deterministic else None}
    if rep.deterministic:
        out["finding_kind"] = DETERMINISTIC
    # can CPython with the GIL produce this interleaving? per forced pause, and overall
    out["gil"], out["gil_reachable"] = rep.gil, rep.gil_reachable
    if rep.gil_reachable is False:
        out["gil_note"] = GIL_UNREACHABLE
    elif rep.gil_reachable is None and (rep.gil or {}).get("note"):
        # this trace needs a switch GIL CPython cannot make, but another schedule of the same failure may not:
        # the finding is uncertain (GIL), never "free-threaded only"
        out["gil_note"] = rep.gil["note"]
    return out


def _model(root: str, service: str | None, profile: str | None, index=None):
    """The deployment model a verdict is bound to (``_model_basis``, without the basis)."""
    return _model_basis(root, service, profile, index)[0]


def _model_basis(root: str, service: str | None, profile: str | None, index=None) -> tuple[object, dict | None]:
    """(the deployment model a verdict is bound to, how it was chosen or None).

    With ``service`` and ``profile`` passed: that profile's model (``_passed_model``); basis ``{"how": "passed"}``
    when there is a model. With either missing (otherwise the answers file's runtime would reach confirm only through
    ``service``/``profile``):

    - the answers file's ``deployment.profile`` (and ``service``, when it names one) chooses: its stored model, or,
      when none is stored, the model ``propose`` infers for that profile (a library's: ``DeploymentModel.library``)
      with the file applied, never written; basis ``how: "answers-file"`` (a verified driver envelope's profile
      chooses the same way; basis ``how: "driver-envelope"``);
    - otherwise the one *confirmed* stored model (by a person or the file); basis ``how: "only confirmed model"``;
    - several candidates: no model, basis ``how: "several"`` listing them (pass service and profile);
    - nothing to choose from: no model; basis None when there is neither an answers file nor a stored model (every
      output as before), else ``how: "none"`` with the reason.
    A ``service`` or ``profile`` passed alone narrows the candidates."""
    if service and profile:
        m = _passed_model(root, service, profile)
        return m, ({"how": "passed", "service": service, "profile": canonical_profile(profile)}
                   if m is not None else None)
    store = DeploymentStore(root)
    merged, sources, fprov = _union(root)
    dprov = sources.get("profile")
    services = sorted(d.name for d in store.dir.iterdir() if d.is_dir()) if store.dir.is_dir() else []
    stored = [(s, p) for s in services for p in store.profiles(s)
              if (not service or s == service) and (not profile or canonical_profile(p) == canonical_profile(profile))]
    if not merged and not stored:
        return None, None
    dep = (merged or {}).get("deployment") or {}
    fp = canonical_profile(str(dep.get("profile") or "").strip()) if str(dep.get("profile") or "").strip() else ""
    dsvc = str(dep["service"]) if dep.get("service") else None
    use_file = bool(fp) and (not profile or canonical_profile(profile) == fp) and (not service or not dsvc or
                                                                                    dsvc == service)
    if use_file:
        client = (dprov or fprov)["client"]
        voice = "the driver envelope" if dprov else "the answers file"
        whose = "the driver envelope's" if dprov else "the file's"
        how = "driver-envelope" if dprov else "answers-file"
        cands = [(s, p) for s, p in stored if canonical_profile(p) == fp and (not dsvc or s == dsvc)]
        if len(cands) > 1:
            return None, {"how": "several", "candidates": [f"{s}/{p}" for s, p in cands],
                          "note": f"{voice} ({client}) names profile {fp!r} and {len(cands)} services store "
                                  f"it: pass service and profile"}
        where = Path((dprov or fprov)["file"]).relative_to(root).as_posix() if dprov else \
            state_rel(root, "answers.yaml")
        if cands:
            s, p = cands[0]
            return store.load(s, p), {"how": how, "service": s, "profile": p, "stored": True,
                                      "note": f"profile {fp!r} from {where} (decided by {client}); its stored model"}
        svc = dsvc or service or (services[0] if len(services) == 1 else Path(root).resolve().name)
        m = None
        if fp == LIBRARY_PROFILE:
            m = DeploymentModel.library(svc, root)
        else:
            try:
                m = propose(root, svc, index=index if index is not None else build_index(root)).get(fp)
            except Refusal:
                m = None
            if m is None:
                m = DeploymentModel(svc, fp, language=tree_language(root))
        m = apply_answers_file(m, root)
        return m, {"how": how, "service": svc, "profile": fp, "stored": False,
                   "note": f"profile {fp!r} from {where} (decided by {client}); no model stored for it, so the "
                           f"model inferred for it with {whose} answers applied (not written)"}
    confirmed = [(s, p) for s, p in stored if store.load(s, p).confirmed]
    if len(confirmed) == 1:
        s, p = confirmed[0]
        return store.load(s, p), {"how": "only confirmed model", "service": s, "profile": p, "stored": True,
                                  "note": f"{s}/{p} is the only confirmed deployment model stored"}
    if len(confirmed) > 1:
        return None, {"how": "several", "candidates": [f"{s}/{p}" for s, p in confirmed],
                      "note": f"{len(confirmed)} confirmed deployment models are stored: pass service and profile"}
    why = ("stored deployment models are unconfirmed (" + ", ".join(f"{s}/{p}" for s, p in stored) + ")") if stored \
        else "the answers file states no deployment profile"
    return None, {"how": "none", "note": f"no model chosen: {why}; pass service and profile"}


def _passed_model(root: str, service: str, profile: str):
    """The deployment model of a passed service and profile. A library (profile ``library``, or ``none`` once a
    library question has been asked) with no answers stored yet is checked as an unstored, unconfirmed library
    model, so its verdicts say "library (UNCONFIRMED)" rather than "none"; ``none`` with no library question
    asked is checked as a single process with no model."""
    store = DeploymentStore(root)
    if profile in LIBRARY_PROFILES and not store.path(service, profile).exists():
        if canonical_profile(profile) == profile or has_open_library_questions(root, service):
            return apply_answers_file(DeploymentModel.library(service, root), root)
        return None            # no library answers stored yet: checked as a single process, as with no model
    return store.load(service, profile)


def _cfg_bound(model, cfg) -> tuple[object, str | None]:
    """The model a check of ``cfg`` runs under: when the cfg declares ``Instances = N`` and the profile would check
    another count, the cfg's N is checked and the difference is returned to report (otherwise a cfg's ``Instances = 1``
    would be replaced by an unconfirmed profile's 2, said only inside the profile line)."""
    if model is None:
        return model, None
    from ..tla.cfg import load_cfg
    try:
        declared = str(load_cfg(cfg).constants.get("Instances", "")).strip()
    except Exception:                    # noqa: BLE001 - an unreadable cfg is the check's own error to report
        return model, None
    if not declared.isdigit():
        return model, None
    return model.bound_to_cfg(int(declared))


# -- spec and cfg paths ----------------------------------------------------------------------

class PathRefused(Refusal):
    """A spec or cfg argument names no file, or more than one."""


def _spec_dirs(index, bundle: tuple[str, ...] | None) -> list[Path]:
    """Where bare spec and cfg names are looked up: the bundle's spec directories (each member's), or
    every bundle's when no bundle is given."""
    bundles = [bundle] if bundle else list(index.bundles)
    out = []
    for b in bundles:
        for m in b:
            d = module_spec_dir(index, (m,))
            if d.is_dir() and d not in out:
                out.append(d)
    return out


def resolve_spec_path(name: str, suffix: str, *, root: str | Path | None = None, index=None,
                      bundle: tuple[str, ...] | None = None, beside: Path | None = None,
                      extra: list[Path] | None = None) -> str:
    """The file a spec or cfg argument names. A path that exists (absolute, or relative to the working
    directory or to ``root``) is used as given. A bare name (``TsCancel``, ``TsCancel.cfg``) is looked up,
    with ``suffix`` added when missing, beside ``beside`` (the spec, for its cfg) and in the bundle's spec
    directories (every bundle's when none is given). Refused, listing the candidates, when it names no
    file or more than one."""
    p = Path(name)
    tries = [p] + ([Path(root) / p] if root is not None and not p.is_absolute() else [])
    for t in tries:
        if t.is_file():
            return str(t.resolve())
    dirs: list[Path] = []
    if beside is not None:
        dirs.append(beside)
    if index is not None:
        dirs += [d for d in _spec_dirs(index, bundle) if d not in dirs]
    dirs += [d for d in (extra or []) if d.is_dir() and d not in dirs]
    fname = p.name if p.name.endswith(suffix) else p.name + suffix
    bare = len(p.parts) == 1
    hits = []
    if bare:
        hits = sorted({(d / fname).resolve() for d in dirs if (d / fname).is_file()})
        if beside is not None and (beside / fname).is_file():
            return str((beside / fname).resolve())
        if len(hits) == 1:
            return str(hits[0])
    where = ", ".join(str(d) for d in dirs) or "(no spec directory)"
    if len(hits) > 1:
        raise PathRefused(f"{name!r} is ambiguous: it names {len(hits)} files ({', '.join(map(str, hits))}); "
                          "pass the path")
    candidates = sorted({f.name for d in dirs for f in d.glob(f"*{suffix}")})
    raise PathRefused(f"no {suffix} file {name!r}: not a path that exists" + (f", and not in {where}" if bare and dirs
                      else "") + (f". Candidates: {', '.join(candidates)}" if candidates else ""))


def _paths(root, index, bundle, module: str, cfg: str | None, suffix: str = ".tla") -> tuple[str, str | None]:
    """A spec argument and its cfg as files (``resolve_spec_path``): the cfg is looked up beside the spec
    first. ``root`` without an index looks in ``<root>/.deixon`` (composition specs)."""
    extra = [state_dir(root)] if root is not None and index is None else None
    m = resolve_spec_path(module, suffix, root=root, index=index, bundle=bundle, extra=extra)
    c = resolve_spec_path(cfg, ".cfg", root=root, index=index, bundle=bundle, beside=Path(m).parent,
                          extra=extra) if cfg is not None else None
    return m, c


# -- questions asked by elicitation ------------------------------------------------------------

def _deployment_kind(profile: str) -> str:
    return "library" if profile in LIBRARY_PROFILES else "deployment"


def _ask_record(root: str, kind: str, about: dict, question: str, outcome: str = "asked",
                reason: str | None = None) -> None:
    """Record a question asked by elicitation (``elicitations.record_asked``); never fails the tool."""
    try:
        record_asked(root, kind, about, question, outcome=outcome, reason=reason)
    except (OSError, ValueError):
        pass


def _paused_for_discussion(root, kind: str | None, about: dict, question: str, result, tool: str) -> dict:
    """The paused-for-discussion answer: what the person asked, quoted back, with what to do next.
    Nothing is recorded as an answer; with a kind, the question stays open until answered. Raw forms
    carry the answer, not typed text."""
    if kind is not None:
        _ask_record(root, kind, about, question, "discuss", result.reason)
    if hasattr(result, "typed"):
        their_question = dict(result.typed)
    else:
        their_question = {"answer": result.data.answer}
    return {"paused_for_discussion": True,
            "their_question": their_question,
            "next": f"explain the question and its options in chat, in plain words, then call {tool} again; "
                    "never answer for the person"}


async def _moved_set_yes(repo: str, store: str, pkg: str, refusal, ctx) -> tuple[dict | None, dict | None]:
    """The person's yes for a slice set that moved while its derivation input did not: ``(their record,
    None)`` when they accept it, ``(None, the answer to return)`` when they do not, cannot be asked, or
    ask to discuss it. Reached only after ``approve`` refused, so nothing is written until a person says
    yes. The question names the recorded input, the count, the first ids and the fingerprint of the whole
    moved set -- a form has a length limit -- and says that a yes covers **all** the ids, not only the ones
    shown; the answer returns the full list so it is in the transcript. The store records the acceptance,
    bound to that fingerprint, so a yes given for other ids cannot be spent on this set."""
    d = getattr(refusal, "derivation", None) or {}
    moved = getattr(refusal, "moved", None) or []
    ids = [m.get("id") if isinstance(m, dict) else m for m in moved]
    fp = getattr(refusal, "fp", None) or ""
    where = (f"input {str(d.get('input'))[:8]}, engine {d.get('engine')}, {d.get('interpreter')}"
             if d else "the input this store records")
    about = {"store": str(store), "pkg": pkg, "derivation": d or None, "moved_fp": fp or None}
    shown = ", ".join(str(i)[:24] for i in ids[:2])           # a form shows at most 280 characters
    question = (f"Store {pkg}'s slice set anyway? {where}: {len(ids)} slice ids differ "
                f"({shown}{' ...' if len(ids) > 2 else ''}). Yes covers all {len(ids)} ids, "
                f"fingerprint {fp[:12]}.")
    why_not = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
    if why_not:
        _ask_record(repo, "golden-moved-set", about, question, "refused", why_not)
        return None, {"refused": "MovedSetNeedsThePerson",
                      "reason": f"approving a moved slice set needs the person's yes, and they cannot be "
                                f"asked: {why_not}", "recorded_as_open": True,
                      "moved": ids, "moved_fp": fp}
    _ask_record(repo, "golden-moved-set", about, question)
    result = await elicit_text(ctx, question, YesNoAnswer)
    if result.action == "discuss":
        return None, {"status": "refused", "reason": result.reason, "moved": ids, "moved_fp": fp,
                      **_paused_for_discussion(repo, "golden-moved-set", about, question, result, "golden_approve")}
    if result.action != "accept":
        _ask_record(repo, "golden-moved-set", about, question, "declined", result.reason)
        return None, {"refused": "MovedSetNeedsThePerson", "reason": result.reason, "moved": ids, "moved_fp": fp}
    if not result.data.yes:
        return None, {"refused": "MovedSetNeedsThePerson", "reason": "the person said no",
                      "moved": ids, "moved_fp": fp}
    return {**_evidence(ctx, "accept"), "typed": result.typed}, None


async def _cleared_yes(repo: str, store: str, pkg: str, refusal, ctx) -> tuple[dict | None, dict | None]:
    """The person's yes for an approval over newly failing curated verdicts: ``(their record,
    None)`` when they accept it, ``(None, the answer to return)`` when they do not, cannot be asked, or
    ask to discuss it. Reached only after ``approve`` refused, so nothing is written until a person says
    yes. The question quotes every cleared claim with its old and new verdict; the answer returns the full
    flips so they are in the transcript. The store records the acceptance, bound to that fingerprint, so a
    yes given for other verdicts cannot be spent on this set."""
    flips = getattr(refusal, "flips", None) or []
    fp = getattr(refusal, "fp", None) or ""
    about = {"store": str(store), "pkg": pkg, "flips": flips, "cleared_fp": fp or None}
    shown = "; ".join(f"{f.get('spec')}:{f.get('cfg')} ({f.get('was')} -> {f.get('now')}): "
                      f"{f.get('claim') or '(no claim recorded)'}" for f in flips)
    question = (f"Approve {pkg} over {len(flips)} newly failing propert{'y' if len(flips) == 1 else 'ies'}? "
                f"{shown} Yes covers all {len(flips)}, fingerprint {fp[:12]}.")
    why_not = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
    if why_not:
        _ask_record(repo, "golden-cleared", about, question, "refused", why_not)
        return None, {"refused": "ClearedNeedsThePerson",
                      "reason": f"approving over newly failing properties needs the person's yes, and they cannot "
                                f"be asked: {why_not}", "recorded_as_open": True,
                      "flips": flips, "cleared_fp": fp}
    _ask_record(repo, "golden-cleared", about, question)
    result = await elicit_text(ctx, question, YesNoAnswer)
    if result.action == "discuss":
        return None, {"status": "refused", "reason": result.reason, "flips": flips, "cleared_fp": fp,
                      **_paused_for_discussion(repo, "golden-cleared", about, question, result, "golden_approve")}
    if result.action != "accept":
        _ask_record(repo, "golden-cleared", about, question, "declined", result.reason)
        return None, {"refused": "ClearedNeedsThePerson", "reason": result.reason, "flips": flips, "cleared_fp": fp}
    if not result.data.yes:
        return None, {"refused": "ClearedNeedsThePerson", "reason": "the person said no",
                      "flips": flips, "cleared_fp": fp}
    return {**_evidence(ctx, "accept"), "typed": result.typed}, None


def _moved_set_changed(asked: str, again) -> dict:
    """The moved set came back different from the one the person was asked about: their yes covers exactly the ids
    it listed, so this set is refused without asking again. One question per call."""
    return {"refused": "MovedSetChanged", "was": asked, "now": again.fp,
            "reason": "the moved set came back different from the one you were asked about: your "
                      "yes covers exactly the ids it listed, so this set is refused without asking "
                      "again",
            "moved": [m.get("id") if isinstance(m, dict) else m for m in again.moved]}


def _cleared_set_changed(asked: str, again) -> dict:
    """The approve-diff came back different from the one the person was asked about: their yes covers exactly the
    verdicts it listed, so this set is refused without asking again. One question per call."""
    return {"refused": "ClearedSetChanged", "was": asked, "now": again.fp,
            "reason": "the changed verdicts came back different from the ones you were asked about: your "
                      "yes covers exactly the verdicts it listed, so this set is refused without asking "
                      "again",
            "flips": getattr(again, "flips", None) or []}


def record_refused_elicitation(tool: str, args: dict, reason: str) -> list[dict]:
    """Record the questions a tool that cannot reach the person would have asked, as open questions.
    ``confirm_deployment_model`` also calls this for the dimensions owed while unconfirmed.
    Returns what was recorded."""
    from ..deploy.model import QUESTIONS, question as question_text
    root = args.get("root")
    if not root:
        return []
    out = []
    try:
        if tool == "ask_deployment_question" and args.get("dimension") in QUESTIONS:
            prof = canonical_profile(args.get("profile", "none"))
            about = {"service": args.get("service"), "profile": prof, "dimension": args["dimension"]}
            out.append((_deployment_kind(args.get("profile", "none")), about, question_text(args["dimension"], root)))
        elif tool == "confirm_deployment_model":
            prof = canonical_profile(args.get("profile", "none"))
            store = DeploymentStore(root)
            m = store.load(args.get("service"), prof) if store.path(args.get("service"), prof).exists() else None
            if m is not None and m.unknown():
                # a model with unknown dimensions cannot be confirmed: what is owed is each dimension's question,
                # never a confirmation (the tool itself returns "unconfirmed" without asking)
                for d in m.unknown():
                    out.append((_deployment_kind(prof), {"service": args.get("service"), "profile": prof,
                                                         "dimension": d}, question_text(d, root)))
            elif m is not None:
                out.append(("confirm-deployment", {"service": args.get("service"), "profile": prof},
                            f"Is the {prof} deployment model of {args.get('service')} right?"))
        elif tool == "answer_sharing_question" and str(args.get("question_id", "")).startswith("loop:"):
            subject, _, text = resolve_typed_fast(root, args["question_id"])
            out.append(("question", {"subject": subject}, text))
        elif tool == "answer_sharing_question" and args.get("question_id"):
            owner, text = resolve_question_fast(root, args["question_id"])
            out.append(("sharing", {"owner": owner}, text))
        elif tool == "answer_question" and args.get("question_id"):
            subject, _, text = resolve_typed_fast(root, args["question_id"])
            out.append(("question", {"subject": subject}, text))
        elif tool == "choose_evidence_policy":
            out.append(("evidence-policy", {}, EVIDENCE_QUESTION))
        elif tool == "choose_judge":
            out.append(("judge-mode", {}, JUDGE_QUESTION))
        elif tool == "ask_user" and args.get("question"):
            # a question the person could not read is not recorded either (QuestionRefused is a Refusal)
            check_question_text(args["question"], args.get("details") or "", args.get("scenario"), args.get("choices"))
            QuestionLog(root).ask(args.get("kind", "custom"), args["question"], args.get("requirement_ids") or [],
                                  args.get("scenario"), args.get("details") or "", args.get("choices"))
            return [{"kind": args.get("kind", "custom"), "question": args["question"]}]
    except Refusal:
        return []
    for kind, about, text in out:
        _ask_record(root, kind, about, text, outcome="refused", reason=reason)
    return [{"kind": k, "about": a, "question": t} for k, a, t in out]


# -- question resolution without re-indexing -----------------------------------------------------------------
#
# Headless answer_question took 10-90 s per call: every call (and its refusal record) rebuilt the index and the
# concurrency facts, twice on a refusal, although only a facts question id (QP<n>, QL<n>, Q<n>) or a project loop
# needs them; a subject (option:<name>, usage:<object>, progress:<op> ...) resolves without facts. Facts are cached
# per root and fingerprint in the process, and the ids' resolutions in ``.deixon/cache/questions.json`` for the
# headless callers (a new process per call). The fingerprint covers every non-hidden file under the root (path, size,
# mtime), the answers files' bytes (the facts read them) and the engine's own sources.

_FACTS_CACHE: dict[str, tuple[str, object, object]] = {}   # resolved root -> (fingerprint, index, facts)
_TABLES: dict[str, dict] = {}                               # resolved root -> question table
_ENGINE_STAMP: list[bytes] = []
_TABLE_VERSION = 4          # a Java tree's table comes from the extractor's facts


def _engine_stamp() -> bytes:
    if not _ENGINE_STAMP:
        h = hashlib.sha256()
        pkg = Path(__file__).resolve().parent.parent
        for f in sorted(pkg.rglob("*.py")):
            try:
                st = f.stat()
            except OSError:
                continue
            h.update(f"{f.relative_to(pkg)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
        _ENGINE_STAMP.append(h.digest())
    return _ENGINE_STAMP[0]


def _fingerprint(root: str | Path) -> str:
    r = Path(root).resolve()
    h = hashlib.sha256(_engine_stamp())
    for dirpath, dirnames, filenames in os.walk(r):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for f in sorted(filenames):
            p = os.path.join(dirpath, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            h.update(f"{os.path.relpath(p, r)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    for name in ("answers.json", "answers.yaml"):
        p = state_path(r, name)
        try:
            h.update(name.encode() + b"\0" + (p.read_bytes() if p.is_file() else b"-"))
        except OSError:
            h.update(name.encode() + b"\0?")
    return h.hexdigest()


def _cached_facts(root: str, fp: str | None = None):
    """The concurrency facts of ``root``, computed once per fingerprint in this process. Readers only: the question
    paths resolve ids and derive sharing from them, and never change them."""
    key = str(Path(root).resolve())
    fp = fp or _fingerprint(root)
    hit = _FACTS_CACHE.get(key)
    if hit is not None and hit[0] == fp:
        return hit[2]
    inputs, lang = _inputs_for(root)
    if inputs is not None:
        # a Java or Go tree's questions are the extractor's facts' (the ids propose_slices lists), and its
        # classes and packages are the ones ``sharing:<class>`` may name
        index, facts = inputs.index, inputs.facts
    else:
        index = build_index(root)
        facts = static_concurrency_facts(index)
    if inputs is None or lang == "python":
        # Python names owners the same way (parseable modules only,
        # like the engine table it replaces); resolve_question prefers it.
        # the raw-facts form: the proven form on both branches (the java/go index.keys form differs).
        from ..survey.census import _module_dotted
        facts._owners = ({s.name for s in index.symbols.values() if s.kind == "class"},
                         set(_module_dotted(index).values()))
    else:
        facts._owners = ({s.name for s in index.symbols.values() if s.kind == "class"}, set(index.modules))
    if len(_FACTS_CACHE) >= 4:
        _FACTS_CACHE.pop(next(iter(_FACTS_CACHE)))
    _FACTS_CACHE[key] = (fp, index, facts)
    return facts


def _question_table(root: str) -> dict:
    """{"typed": {id: [subject, kind, text]}, "sharing": {id: [owner, text]}} for every facts question id and project
    loop (and its aliases) of ``root`` at its current fingerprint: from this process, else from
    ``.deixon/cache/questions.json``, else computed from the facts and written there (best effort)."""
    from ..sharing import resolve_question
    key = str(Path(root).resolve())
    fp = _fingerprint(root)
    t = _TABLES.get(key)
    if t is not None and t.get("fingerprint") == fp:
        return t
    path = state_path(root, "cache", "questions.json")
    try:
        t = json.loads(path.read_text())
        if t.get("fingerprint") == fp and t.get("version") == _TABLE_VERSION:
            _TABLES[key] = t
            return t
    except (OSError, ValueError, AttributeError):
        pass
    facts = _cached_facts(root, fp)
    typed, sharing = {}, {}
    ids = list(getattr(facts, "_question_subjects", {}) or {})
    project_loops = {k: v for k, v in (getattr(facts, "project_loops", None) or {}).items()
                     if k.startswith("loop:") and isinstance(v, dict)}       # not ambiguous_receivers (a list)
    for cid, v in sorted(project_loops.items()):
        ids += [cid] + [a for a in (v.get("aliases") or ()) if isinstance(a, str)]
    for qid in ids:
        try:
            typed[qid] = list(resolve_typed(facts, qid))
        except Refusal:
            pass
    for q in facts.questions:
        try:
            sharing[q.id] = list(resolve_question(facts, q.id))
        except Refusal:
            pass
    for qid in ids:
        if qid.startswith("loop:"):
            try:
                sharing[qid] = list(resolve_question(facts, qid))
            except Refusal:
                pass
    loops = {cid: {"aliases": [a for a in (v.get("aliases") or ()) if isinstance(a, str)]}
             for cid, v in sorted(project_loops.items())}
    t = {"version": _TABLE_VERSION, "fingerprint": fp, "typed": typed, "sharing": sharing, "loops": loops}
    _TABLES[key] = t
    try:
        if not path.parent.parent.is_dir():
            raise OSError("no state folder yet: nothing is created for a cache")
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(t, sort_keys=True))
        os.replace(tmp, path)
    except OSError:
        pass
    return t


class _TableFacts:
    """What a refusal for an id the question table lacks reads of the facts: no questions, no subjects, the detected
    loops (the refusal names them). The table holds every id the facts resolve, so a miss is a refusal."""

    def __init__(self, t: dict):
        self.questions, self._question_subjects, self.project_loops = [], {}, t.get("loops") or {}


def _typed_needs_facts(question_id: str) -> bool:
    return bool(re.fullmatch(r"Q[PL]\d+", question_id)) or question_id.startswith("loop:")


def resolve_typed_fast(root: str, question_id: str) -> tuple[str, str, str]:
    """``answers.resolve_typed`` without the facts when the id does not need them (a subject), and from the cached
    question table when it does; the facts' own resolution (and its refusal) for an id the table lacks."""
    if not _typed_needs_facts(question_id):
        return resolve_typed(None, question_id)
    t = _question_table(root)
    hit = t["typed"].get(question_id)
    if hit is not None:
        return tuple(hit)
    return resolve_typed(_TableFacts(t), question_id)            # not an id of these facts: their refusal


def resolve_question_fast(root: str, question_id: str) -> tuple[str, str]:
    """``sharing.resolve_question`` from the cached question table, else from the cached facts."""
    from ..sharing import resolve_question
    t = _question_table(root)
    hit = t["sharing"].get(question_id)
    if hit is not None:
        return tuple(hit)
    if question_id.startswith("sharing:"):
        return resolve_question(_cached_facts(root), question_id)   # any class or module of the code
    return resolve_question(_TableFacts(t), question_id)            # not an id of these facts: their refusal


# -- answers without elicitation: the person's headless answers file, and answers already stored -------------------

def _file(root: str) -> dict | None:
    """The person's headless answers file (``deploy/answers.py``), or None (none, or malformed: never read)."""
    try:
        return load_answers_file(root)
    except AnswersFileError:
        return None


def _union(root: str) -> tuple[dict, dict, dict | None]:
    """(the answers file merged with the verified driver envelope, per-key driver sources, the file's
    provenance or None). A present-but-bad envelope raises ``DriverRefused`` — never silently ignored."""
    from ..driver.envelope import union_answers
    af = _file(root)
    merged, sources = union_answers(root, af)
    return merged, sources, (provenance(af) if af else None)


def _record_driver_free_answer(root: str, log, q):
    """Record the driver's free-text answer for the open refine question ``q`` (``ask_user``, ``begin_run``):
    the answered question, or None (no envelope, or none for it). A present-but-bad envelope raises."""
    from ..driver.envelope import driver_provenance, load_envelope
    env = load_envelope(root)
    if env is None or q.id not in (env["payload"].get("free") or {}):
        return None
    typed = env["payload"]["free"][q.id]
    picked = match_choice(typed, q.choices) if q.choices else None
    return log.record_answer(q.id, picked or typed, via="driver-envelope",
                             elicitation=driver_provenance(root))


def _freeze_flag(root: str, *provs: dict | None) -> dict:
    """``{"freeze_changed": True}`` when any answers-file provenance's bytes are no longer the frozen
    file's: its bytes differ from the record's (``late()``: read from other bytes, or recorded before a
    re-freeze moved the record), or from the file as it stands now (changed since the answer; a deleted file
    counts as changed, so it flags). Absent
    otherwise: an unedited file adds no key. Driver-envelope provenance never flags (the freeze is the
    file's only), and a provenance without its hash cannot be compared, so it stays quiet."""
    from ..refine.frozen import file_sha, late
    now = file_sha(root)
    for prov in provs:
        sha = (prov or {}).get("sha256")
        if (prov or {}).get("via") == "answers-file" and sha is not None \
                and (late(root, prov) is True or sha != now):
            return {"freeze_changed": True}
    return {}


def _answers_file_warn(root: str) -> dict:
    """``begin_run``'s loud-freeze note: ``{"answers_file": {"why_not", "recover"}}`` when a present
    answers file does not count, else ``{}``: a warning on the reply, never a refusal — a refusal here
    would brick every run with a stray file. Silent in pinned driver mode (the file is never read there,
    so there is nothing to recover)."""
    from ..driver.backing import pinned
    if pinned() is not None:
        return {}
    from ..refine.frozen import recovery, why_not
    why = why_not(root)
    if why is None:
        return {}
    out: dict = {"why_not": why}
    if (recover := recovery(root)) is not None:
        out["recover"] = recover
    return {"answers_file": out}


async def _refreeze_note(root: str, ctx) -> tuple[dict | None, dict]:
    """``begin_run(fresh=true)``'s re-freeze question, asked only when the recorded freeze no longer matches
    the file (changed or written since, or read before any freeze): ``(None, {"refreeze": ...})`` when the
    run may proceed, else the reply to return now. The question names the sha256 of the file now, and a yes
    replaces the record with exactly those bytes (source ``person``, the elicitation evidence): a file
    rewritten while the question was open is refused (``RefreezeBytesMoved``), record unchanged, and the next
    ``fresh=true`` asks again. Anything else keeps it. Interactive: no or a decline refuses the re-freeze
    (``RefreezeNeedsThePerson``, naming the way out); headless: the run proceeds with the loud flag (status
    ``refused``, the elicitation log's word for a question that could not be asked), so CI is not bricked."""
    from ..driver.backing import pinned
    from ..refine.frozen import FIRST_READ, RefreezeBytesMoved, file_sha, no_way_out, record, refreeze, why_not
    if pinned() is not None:
        return None, {}
    rec = record(root)
    now = file_sha(root)
    if now is None or rec is None or (rec.get("sha256") == now and rec.get("source") != FIRST_READ):
        return None, {}
    why = why_not(root) or "the frozen file changed"
    about = {"sha_frozen": rec.get("sha256"), "sha_now": now, "why_not": why}
    frozen = rec.get("sha256")
    question = (f"Re-freeze answers file {now[:12]} (frozen {frozen[:12] if frozen else 'none'})? "
                f"{why}. Yes binds these bytes.")      # fits the 280-character form for every asked why_not
    unaskable = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
    if unaskable:
        _ask_record(root, "refreeze", about, question, "refused", unaskable)
        return None, {"refreeze": {
            "status": "refused",
            "reason": f"the person cannot be asked ({unaskable}): the freeze is unchanged and the file still "
                      "does not count"}}
    _ask_record(root, "refreeze", about, question)
    result = await elicit_text(ctx, question, YesNoAnswer)
    if result.action == "discuss":
        return ({"status": "refused", "reason": result.reason,
                 **_paused_for_discussion(root, "refreeze", about, question, result, "begin_run")}, {})
    if result.action != "accept":
        _ask_record(root, "refreeze", about, question, "declined", result.reason)
        return ({"refused": "RefreezeNeedsThePerson",
                 "reason": f"{result.reason}: the freeze is unchanged and the file still does not count; "
                           f"{no_way_out(root)}"}, {})
    if not result.data.yes:
        _ask_record(root, "refreeze", about, question, "declined", "the person said no")
        return ({"refused": "RefreezeNeedsThePerson",
                 "reason": "the person said no: the freeze is unchanged and the file still does not count; "
                           f"{no_way_out(root)}"}, {})
    ev = {**_evidence(ctx, "accept"), "typed": result.typed}
    try:
        refreeze(root, evidence=ev, asked_sha=now)     # bound to the bytes the question showed
    except RefreezeBytesMoved as exc:
        _ask_record(root, "refreeze", about, question, "refused", str(exc))
        return ({"refused": type(exc).__name__, "reason": str(exc)}, {})
    _ask_record(root, "refreeze", about, question, "answered", f"re-frozen by {ev.get('client')}")
    return None, {"refreeze": {"status": "re-frozen", "by": ev.get("client"), "sha256": now,
                               "previous_sha256": rec.get("sha256")}}


def headless_answer(tool: str, args: dict, *, elicitable: bool) -> dict | None:
    """The result of an elicitation tool without asking: the answer the person's answers file gives (recorded in
    the store it belongs to, labelled with the file's client), or, when the person cannot be asked (``elicitable``
    False: a client without elicitation, or a headless caller), the answer already stored. An evidence policy the person
    already chose (``policy.yaml`` with ``decided_by``) is never asked again. None when the person must be asked."""
    root = args.get("root")
    if not root:
        return None
    try:
        if tool == "choose_evidence_policy":
            return _headless_policy(root)
        if tool == "choose_judge":
            return _headless_judge(root)
        if tool == "judge_setup" and args.get("action", "status") == "status":
            return _judge_setup_status(root)
        if tool == "ask_deployment_question":
            return _headless_dimension(root, args.get("service"), args.get("profile", "none"), args.get("dimension"),
                                       elicitable)
        if tool == "confirm_deployment_model":
            return _headless_confirm(root, args.get("service"), args.get("profile", "none"), elicitable)
        if tool == "answer_sharing_question" and str(args.get("question_id", "")).startswith("loop:"):
            return _headless_typed(root, args["question_id"], elicitable)
        if tool == "answer_sharing_question" and args.get("question_id"):
            return _headless_sharing(root, args["question_id"], elicitable)
        if tool == "answer_question" and args.get("question_id"):
            return _headless_typed(root, args["question_id"], elicitable)
        if tool == "ask_user" and args.get("kind") and args.get("question") is not None:
            return _headless_questions(root, args["kind"], args["question"], args.get("requirement_ids") or [],
                                       args.get("scenario"), args.get("details"), args.get("choices"))
    except Refusal as exc:
        return _refusal(exc)
    return None


def _headless_policy(root: str) -> dict | None:
    ev = load_policy(root).evidence
    if ev.chosen:
        by = ev.decided_by or {}
        return {"status": "chosen", "evidence": asdict(ev), "already_chosen": True,
                "note": "the person already chose (policy.yaml records decided_by); not asked again"
                        + (f"; answered by {by['client']}" if by.get("via") in ("answers-file", "driver-envelope")
                           else ""),
                **_freeze_flag(root, by)}
    merged, sources, fprov = _union(root)
    dprov = sources.get("evidence")
    mev = merged.get("evidence")
    if not isinstance(mev, dict) or (dprov is None and fprov is None):
        return None
    prov = dprov or fprov
    items = {k: v for k, v in mev.items() if k != "decided_by"}
    items.setdefault("modes", ["static"])
    ev = write_evidence(root, {**items, "decided_by": prov})
    _ask_record(root, "evidence-policy", {}, EVIDENCE_QUESTION, "answered", f"answered by {prov['client']}")
    return {"status": "chosen", "evidence": asdict(ev), "answered_by": prov["client"],
            **_freeze_flag(root, prov)}


def _headless_judge(root: str) -> dict | None:
    j = load_policy(root).judge
    if j.chosen:
        by = j.decided_by or {}
        return {"status": "chosen", "judge": asdict(j), "already_chosen": True,
                "note": "the person already chose (policy.yaml records decided_by); not asked again"
                        + ("; they declined: direct calls stay off" if by.get("action") != "accept" else "")
                        + (f"; answered by {by['client']}" if by.get("via") in ("answers-file", "driver-envelope")
                           else ""),
                **_freeze_flag(root, by)}
    merged, sources, fprov = _union(root)
    dprov = sources.get("judge")
    mjudge = merged.get("judge")
    if not isinstance(mjudge, dict) or (dprov is None and fprov is None):
        return None
    prov = dprov or fprov
    items = {k: v for k, v in mjudge.items() if k != "decided_by"}
    if "enabled" in items:
        items["enabled"] = yes_no(items["enabled"])   # yes/no/true/false/1/0 spellings, like sharing answers
    items.setdefault("backends", ["api", "command", "hand-back"])   # absent: try everything configured
    # (differs from elicitation-yes, which records hand-back-only until judge_setup: a headless
    # chooser names full config or accepts everything; api fails closed without key+model. E1 ruling.)
    j = write_judge(root, {**items, "decided_by": prov})
    _ask_record(root, "judge-mode", {}, JUDGE_QUESTION, "answered", f"answered by {prov['client']}")
    return {"status": "chosen", "judge": asdict(j), "answered_by": prov["client"],
            **_freeze_flag(root, prov)}


def _judge_setup_status(root: str) -> dict:
    """What judge setup has to work with: backend credentials, the recorded choice (if the policy
    parses), and the install and key guide. Never raises: a malformed policy is reported, not fatal."""
    from ..judge import KEY_ENV, backend_status
    try:
        j = load_policy(root).judge
        choice: dict | None = {"chosen": j.chosen, "enabled": j.enabled, "backends": list(j.backends),
                               "provider": j.provider, "model": j.model, "budget_tokens": j.budget_tokens}
        policy_error = None
    except Refusal as exc:
        choice, policy_error = None, f"{type(exc).__name__}: {exc}"
    out: dict = {"status": "setup-status", "backends": backend_status(), "choice": choice,
                 "guide": {"install_extra": f"{sys.executable} -m pip install \"deixon-engine[judge]\"",
                           "key_steps": dict(_JUDGE_KEY_STEPS),
                           "server_snippet": '{"mcpServers": {"deixon": {"env": '
                                              f'{{"{KEY_ENV}": "/path/to/judge.key"}}}}}}',
                           "budgets": "token caps only: each call refuses before spending past its cap"},
                 "next": "create the key (guide above), then call judge_setup(root, action='enable')"}
    if policy_error is not None:
        out["policy_error"] = policy_error
    return out


def _judge_tryout(root: str) -> dict:
    """Smoke-test the recorded api model, or say why there is nothing to test."""
    from ..judge import read_key, tryout_api
    try:
        j = load_policy(root).judge
    except Refusal as exc:
        return _refusal(exc)
    if not (j.chosen and j.enabled and "api" in j.backends and j.provider and j.model):
        return {"status": "unusable",
                "reason": "no recorded api choice to try out: "
                          "call judge_setup(root, action='enable') first"}
    try:
        key = read_key()
    except Refusal:
        key = None
    if key is None:
        setup = _judge_setup_status(root)
        return {"status": "need_key", "backends": setup["backends"], "guide": setup["guide"],
                "note": "recreate the key (guide above), restart the agent session so the server sees it, "
                        "then call judge_setup(root, action='tryout') again"}
    return tryout_api(root)


def _headless_dimension(root, service, profile, dimension, elicitable) -> dict | None:
    store = DeploymentStore(root)
    stored = store.load(service, profile) if store.path(service, profile).exists() else None
    _, sources, fprov = _union(root)
    # Non-library profiles need a stored model to attach answers to (only library models synthesize,
    # so the envelope/file answer waits when none is proposed yet): None here keeps the question open
    # and the agent proposes, then the re-ask succeeds. Same requirement as elicitation (record_answer
    # raises there); the difference is loud-vs-silent, and silence is this function's fall-through
    # contract, not loss — the envelope answer waits in the file. E2 ruling.
    m = stored if stored is not None else (apply_answers_file(DeploymentModel.library(service, root), root)
                                           if profile in LIBRARY_PROFILES else None)
    if m is None or dimension not in m.values:
        return None
    v = m.values[dimension]
    from_file = v.status == "answered" and v.source.endswith(("(answers.yaml)", "(driver.json)"))
    dprov = sources.get(f"dimension:{dimension}")
    if from_file and (fprov or dprov):
        prov, via = ((dprov, "driver-envelope") if dprov else (fprov, "answers-file"))
        raw = store.load_stored(service, profile) if stored is not None else None
        if raw is None or raw.values[dimension].status != "answered":
            m = store.record_answer(service, profile, dimension, v.value, via=via, elicitation=prov)
        return {"status": "answered", "label": m.label(), "still_unknown": m.unknown(),
                "answered_by": prov["client"], **_freeze_flag(root, prov)}
    if not elicitable and v.status == "answered":
        return {"status": "answered", "label": m.label(), "still_unknown": m.unknown(), "already_answered": True,
                **_freeze_flag(root, v.elicitation)}
    return None


def _headless_confirm(root, service, profile, elicitable) -> dict | None:
    fix = file_profile(root, service, profile)
    if fix is not None:
        # the answers file's deployment.profile corrects the proposed one (a person's elicited answer or
        # confirmation of the proposed profile would win: file_profile is None then). The file's profile is confirmed
        # as it would be when passed, and the result says the profile changed and who changed it.
        res = _headless_confirm(root, service, fix["profile"], elicitable)
        out = dict(res) if res is not None else {
            "status": "unconfirmed", "reason": f"the answers file's profile {fix['profile']!r} has no model the file "
                                               f"can confirm: propose_deployment_model, then confirm that profile"}
        out["label"] = (out["label"] + "; " if out.get("label") else "") + fix["label"]
        out.update(profile_correction=fix["profile"], corrected_by=fix["client"],
                   note=f"the answers file ({fix['client']}) says the profile is {fix['profile']!r}, not "
                        f"{fix['was']!r}: pass profile={fix['profile']!r} to later tools")
        return out
    store = DeploymentStore(root)
    merged, sources, fprov = _union(root)
    dprov = sources.get("confirm")
    if not store.path(service, profile).exists():
        if not (merged and profile in LIBRARY_PROFILES):
            return None
        lib = apply_answers_file(DeploymentModel.library(service, root), root)
        for d in lib.dimensions():                # the library's model is created by its first answer
            if lib.values[d].status == "answered":
                _headless_dimension(root, service, profile, d, elicitable)
        if not store.path(service, profile).exists():
            return None
    m = store.load(service, profile)
    raw = store.load_stored(service, profile)
    if raw.confirmed and not elicitable:
        return {"status": "confirmed", "label": m.label(), "already_confirmed": True}
    if (fprov or dprov) and m.confirmed and not raw.confirmed:
        prov, via = ((dprov, "driver-envelope") if dprov else (fprov, "answers-file"))
        for d in m.dimensions():                  # each voice's answers (and corrections) are stored first
            if raw.values[d].status != "answered" and m.values[d].status == "answered":
                dp = sources.get(f"dimension:{d}", fprov)
                store.record_answer(service, profile, d, m.values[d].value, via=dp["via"], elicitation=dp)
        shown = store.load_stored(service, profile).text_for_confirmation()
        m = store.confirm(service, profile, shown=shown, via=via, elicitation=prov)
        return {"status": "confirmed", "label": m.label(), "answered_by": prov["client"],
                **_freeze_flag(root, prov)}
    return None


def _headless_questions(root, kind, question, requirement_ids, scenario, details, choices) -> dict | None:
    """The answers file's ``questions:`` entry for an ``ask_user`` question (recorded, labelled with the
    file's client), or a stored answer. None when neither has it: the person is asked."""
    from ..refine.questions import QuestionLog
    from ..deploy.answers import question_answer
    log = QuestionLog(root)
    q = log.ask(kind, question, requirement_ids, scenario, details or "", choices)
    if q.status == "answered":
        return {"id": q.id, "status": "answered", "answer": q.answer}
    rec = question_answer(root, q.id)
    if rec is None:
        return None
    dq = log.record_answer(q.id, rec["answer"], via="answers-file", elicitation=rec["elicitation"])
    out = {"id": dq.id, "status": "answered", "answer": dq.answer, "via": "answers-file",
           **_freeze_flag(root, rec["elicitation"])}
    if dq.choices and dq.answer not in dq.choices:
        out["needs_follow_up"] = ("the answer does not name exactly one of the offered choices: confirm "
                                  "what it means with a follow-up question that shows the exact edit, "
                                  "before editing anything")
    return out


def _headless_sharing(root, question_id, elicitable) -> dict | None:
    from ..sharing import SharingAnswers, resolve_question
    from ..deploy.usage import derived_sharing
    merged, sources, fprov = _union(root)
    if not merged and elicitable:
        return None                               # the person is asked
    owner, text = resolve_question_fast(root, question_id)
    sa = SharingAnswers(root)
    have = sa.get(owner)
    if merged:
        dprov = sources.get(f"sharing:{owner}")
        v = (merged.get("sharing") or {}).get(owner)
        rec = None
        if v is not None and yes_no_unknown(v) is not None:
            prov, via = ((dprov, "driver-envelope") if dprov else (fprov, "answers-file"))
            rec = sa.record(owner, text, yes_no_unknown(v), "", via=via, elicitation=prov)
        elif have is None:
            facts = _cached_facts(root)
            fams = None
            # _owners now exists for Python too, so the Java/Go check is the runtime, not its presence.
            if getattr(facts, "_owners", None) is not None and getattr(facts, "runtime", "") in ("java", "go", "node"):
                if getattr(facts, "runtime", "") == "go":
                    from ..deploy.go_usage import go_families
                    fams = go_families(root, facts=facts)
                elif getattr(facts, "runtime", "") == "node":
                    from ..deploy.node_usage import node_families
                    fams = node_families(root, facts=facts)
                else:
                    from ..deploy.java_usage import java_families
                    fams = java_families(root, facts=facts)
            d = derived_sharing(facts, QuestionAnswers(root).all(), fams).get(owner)
            if d is not None and "shared" in d and d.get("elicitation", {}).get("via") in ("answers-file",
                                                                                           "driver-envelope"):
                dv = d["elicitation"]
                rec = sa.record(owner, text, d["shared"], d["comment"], via=dv["via"], elicitation=dv)
        if rec is not None:
            return {"status": "answered", "about": owner, "question": text, "shared": rec["shared"],
                    "answered_by": rec["elicitation"]["client"],
                    **({"comment": rec["comment"]} if rec.get("comment") else {}),
                    **_freeze_flag(root, rec["elicitation"])}
    if have is not None and not elicitable:
        return {"status": "answered", "about": owner, "question": text, "shared": have["shared"],
                "already_answered": True, **_freeze_flag(root, have.get("elicitation"))}
    return None


def _headless_typed(root, question_id, elicitable) -> dict | None:
    if elicitable and _file(root) is None:
        from ..driver.envelope import load_envelope
        if load_envelope(root) is None:
            return None                           # the person is asked
    subject, kind, text = resolve_typed_fast(root, question_id)
    qa = QuestionAnswers(root)
    stored = qa.stored().get(subject)
    rec = qa.all().get(subject)
    if rec is not None and stored is None and (rec.get("elicitation") or {}).get("via") in ("answers-file",
                                                                                            "driver-envelope"):
        via = rec["elicitation"]["via"]
        stored = qa.record(subject, text, rec["answer"], "", via=via, elicitation=rec["elicitation"])
        return {"status": "answered", "subject": subject, "kind": kind, "question": text, "answer": stored["answer"],
                "answered_by": rec["elicitation"]["client"], **_freeze_flag(root, rec["elicitation"])}
    if stored is not None and not elicitable:
        return {"status": "answered", "subject": subject, "kind": kind, "question": text, "answer": stored["answer"],
                "already_answered": True, "by": answered_by(stored), **_freeze_flag(root, stored.get("elicitation"))}
    if kind == "option" and rec is None and stored is None:
        from ..deploy.answers import unlisted_by, unlisted_default
        un = unlisted_default(root)
        if un is not None:
            # the file says every option it does not list is at its code default. Not recorded as an explicit
            # answer: the effects module reads the default only where it is unambiguous (deploy/effects.py)
            voice = "the driver envelope" if un["elicitation"].get("via") == "driver-envelope" else "the answers file"
            return {"status": "answered", "subject": subject, "kind": kind, "question": text, "answer": "default",
                    "answered_by": un["elicitation"]["client"], "by": unlisted_by(un), "unlisted": True,
                    **_freeze_flag(root, un["elicitation"]),
                    "note": f"{voice} says options it does not list are at their code defaults "
                            "(options._unlisted: default): read this option as 'default (answered)', not "
                            "'not stated'; option_checklist gives its code default"}
    return None


def _sharing_answers(root: str, index):
    """The sharing answers a static confirmation reads, and the facts computed for them (None when not computed):
    the per-class answers (``SharingAnswers``) as before when no answers file and no F2 answer exist (so a
    verdict reads exactly what it read before); otherwise those merged over the answers file's ``sharing`` section
    and the answers F2 derives for the classes reached from an answered public object (``deploy/usage.py``)."""
    from ..driver import DriverRefused
    from ..sharing import SharingAnswers, sharing_text
    from ..deploy.usage import derived_sharing
    sa = SharingAnswers(root)
    merged_af, sources, fprov = _union(root)
    try:
        qa = QuestionAnswers(root).all()
    except DriverRefused:
        raise                                   # a bad envelope refuses; it never degrades to unread
    except Refusal:
        qa = {}
    # F2 (a) or (b): a lifecycle-only answer is derived too, not only a usage answer
    usage = any(k.startswith(("usage:", "lifecycle:")) for k in qa)
    file_sharing = (merged_af or {}).get("sharing") or {}
    if not usage and not file_sharing:
        return sa, None
    fams = None
    java = _java_inputs(root) if usage else None
    if java is not None:            # a Java tree's facts and public objects come from the extractor
        from ..deploy.java_usage import java_families
        facts = java.facts
        fams = java_families(root, facts=facts)
    elif usage and (node := _node_inputs(root)) is not None:  # Node's, the same way
        facts = node.facts
        from ..deploy.node_usage import node_families
        fams = node_families(root, facts=facts)
    else:
        facts = static_concurrency_facts(index) if usage else None
    merged = dict(derived_sharing(facts, qa, fams)) if usage else {}
    if file_sharing:
        for owner, v in file_sharing.items():
            if yes_no_unknown(v) is not None:
                prov = sources.get(f"sharing:{owner}", fprov)
                voice = "driver envelope" if prov["via"] == "driver-envelope" else "answers file"
                merged[owner] = {"question": sharing_text(owner), "shared": yes_no_unknown(v), "comment": voice,
                                 "elicitation": prov}
    merged.update(sa.all())                       # the person's elicited per-class answers win
    return merged, facts


def _check_view(view: str) -> str:
    """The ``propose_slices`` view, refused unless one of the three orderings."""
    if view not in ("evidence", "fix", "eval"):
        raise Refusal(f"unknown view {view!r}: evidence, fix, or eval")
    return view


def _mark_answered(root: str, index, out: dict, sharing=None) -> None:
    """Mark each proposal's sharing questions answered by the person (``_sharing_answers``): {"shared", "by"}.
    Nothing is added when no answer exists, so the proposals keep their bytes."""
    from ..sharing import SharingAnswers
    answers, facts = sharing if sharing is not None else _sharing_answers(root, index)
    if isinstance(answers, SharingAnswers) or not answers:
        return                                    # no answers file and no F2 answer: the proposals as before
    facts = facts or static_concurrency_facts(index)
    owner = {q.id: q.about for q in facts.questions}
    for key in ("scored_proposals", "pattern_proposals"):
        for p in out.get(key) or []:
            for q in p.get("sharing_questions") or []:
                a = answers.get(owner.get(q.get("id"), ""))
                if a is not None and "shared" in a:       # a lifecycle-only record answers no sharing question
                    by = (a.get("derived_from") or [None])[0]
                    q["answered"] = {"shared": a.get("shared"), "by": answered_by(a) + (f" via {by}" if by else "")}


def _verdict(v) -> dict:
    d = asdict(v)
    if d.get("placeholders") is None:
        d.pop("placeholders", None)      # an Alloy verdict: the census counts TLA+ actions only
    d["strength"] = v.strength()
    return d


def _with_trace(out: dict, v, run, module) -> dict:
    """A violated or deadlocked verdict with TLC's counterexample, one line per state (``render.render_trace``:
    each step's action, the @code symbols it models, and the variables that changed)."""
    if v.outcome in ("violated", "deadlock") and run is not None and getattr(run, "trace", None):
        from ..render import render_trace
        from ..tla.text import load_module
        try:
            mod = load_module(module)
        except (OSError, UnicodeDecodeError):
            mod = None
        out["trace"] = render_trace(run, mod)
    return out


def _with_warnings(out: dict, run, module, cfg) -> dict:
    """Add what a lint downgraded to a warning (``lints.tla.run_warnings``), when anything was."""
    from ..lints.tla import run_warnings
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module
    try:
        warnings = run_warnings(run, load_module(module), load_cfg(cfg)) if run is not None else []
    except (OSError, UnicodeDecodeError):
        warnings = []
    if warnings:
        out["warnings"] = [str(w) for w in warnings]
    return out


#: True while a gated tool runs inside another tool's call (``_needs_run``): the run bound is the caller's, so a
#: refusal there is the inner tool's body, never the close of the call it is part of.
_INNER_CALL: ContextVar[bool] = ContextVar("deixon_inner_call", default=False)


def _refusal(exc: Refusal) -> dict:
    """The one funnel every expected failure leaves by, and where the run's scratch went (§2.3).

    The bound run is closed here, with the exception's *own* text as its ``reason``, and only then is
    ``run_dir`` added to the body — the order is the mechanism: a reason read after the body already cites
    the run dir would make every refusal self-citing, and keep rule 2 would be true of all of them. ``close``
    is idempotent, so a run a step already closed (a declared ceiling refuses and closes) reports what that
    close decided. With no run bound (a tool outside ``_needs_run``) the body is the refusal alone."""
    out = {"refused": type(exc).__name__, "reason": str(exc)}
    # G1-2: append one [deixon-hint] line strictly after the verbatim solver/engine
    # output block when a covered class matched (silence otherwise). The pre-delimiter
    # bytes -- ``str(exc)`` -- are untouched; the hint is the response appendage only,
    # never the run-close reason below.
    out["reason"] = append_hint(out["reason"])
    if isinstance(exc, OverconstrainedModel):
        out["core"] = {k: [asdict(f) for f in v] for k, v in exc.core.items()}
    if _INNER_CALL.get():
        # the caller's run stays open, its close deciding it: told here what this call's own close would have
        # kept (a launched checker's evidence), and the body says where that scratch will be
        out.update(rundir.inner_refusal(str(exc)))
        return out
    closed = rundir.close(failed=True, reason=str(exc))
    answered = _answered(closed)
    if answered is not None:
        # the run was killed at a bound: that crossing is the answer, not what its death looked like to
        # whichever tool was parsing the output (§2.4). A call whose checker the sampler stopped must name
        # the unit it crossed, the numbers, and where the scratch went — never a bare failure of the checker.
        return answered
    if closed:
        out["run_dir"] = closed["run_dir"]
        out["run_dir_kept"] = bool(closed["run_dir_kept"])
    return out


def _answered(closed: dict) -> dict | None:
    """The refusal body for a call whose run the sampler answered, or ``None`` for an ordinary close (§2.4).

    "Kill the writer, keep the answer": when a run's checker was killed at a bound, the verdict the tool was
    about to return was computed by a process that no longer exists — so the *answer* is the crossing, not
    the verdict. ``rundir.close`` reports the sampler's refusal in its own result (and keeps the dir, because
    a killed writer's dir is the evidence), and this is the one place it becomes the call's body."""
    if not closed or "refused" not in closed:
        return None
    return {"refused": closed["refused"], "reason": closed["reason"],
            "run_dir": closed["run_dir"], "run_dir_kept": bool(closed["run_dir_kept"])}


def _os_refusal(exc: OSError, operation: str) -> dict:
    """An ``OSError`` at a tool boundary as a refusal that names the operation and the file's place in the
    project: never a traceback, never the machine's absolute path (``errors.shown_path``)."""
    what = exc.strerror or type(exc).__name__
    where = f" ({shown_path(exc.filename)})" if getattr(exc, "filename", None) else ""
    return _refusal(OperationRefused(f"{operation}: {what}{where}"))


def that_refuses(handler):
    """The floor every tool leaves by: a ``Refusal`` is a body, an ``OSError`` a typed refusal, the rest raises.

    Applied where a tool is registered (``_refusing_tools`` below), never one handler at a time, so every tool
    the server serves answers ``{"refused": ...}`` for a refusal raised anywhere inside it — a tool added later
    is covered without being listed. A handler keeps its own ``try/except Refusal`` only where it must *continue*
    after a refusal (a partial result, a block reported beside a verdict); this is the floor, not the ceiling.
    Everything that is neither a ``Refusal`` nor an ``OSError`` propagates, so an engine defect still looks like
    one instead of arriving as a refusal the person is told to act on. ``functools.wraps`` keeps the signature
    the tool's schema is built from.
    """
    operation = handler.__name__

    if inspect.iscoroutinefunction(handler):
        @functools.wraps(handler)
        async def aw(*args, **kwargs):
            try:
                return await handler(*args, **kwargs)
            except Refusal as exc:
                return _refusal(exc)
            except OSError as exc:
                return _os_refusal(exc, operation)
        return aw

    @functools.wraps(handler)
    def w(*args, **kwargs):
        try:
            return handler(*args, **kwargs)
        except Refusal as exc:
            return _refusal(exc)
        except OSError as exc:
            return _os_refusal(exc, operation)
    return w


def _refusing_tools(register):
    """The server's ``tool`` registrar with ``that_refuses`` under it.

    ``build_server`` installs this once, so every ``@server.tool()`` in it registers a handler the floor
    wraps: the mapping from an exception to a body lives in one place, and a tool added to that function
    later needs no edit to be covered. Only ``server.tool`` is replaced; resources and prompts serve text,
    not tool answers.
    """
    @functools.wraps(register)
    def deco(*args, **kwargs):
        def register_one(handler):
            return register(*args, **kwargs)(that_refuses(handler))
        return register_one
    return deco


def _needs_run(param: str = "root"):
    """Gate a tool on a begun (or bypassed) run at its path argument, and give the call a run dir of its own.

    The refusal keeps the {"refused": ...} shape; functools.wraps preserves the signature the tool schema is
    built from. A None path skips the gate (the tool resolves its own context) and takes no run. The run opens
    *after* the gate passes, so a tree that has not begun a run costs no pool slot, and it closes on the way
    out — done on a normal return, failed with the exception's text on a raise, and classified by ``_refusal``
    when the refusal is the body rather than an exception (§2.3). ``kind`` is the tool's own name, so the
    record and the refusal's ``run_dir`` say which tool's call it was.

    A gated tool called from inside another tool's call (``lazy_check`` building its skeletons with
    ``generate_skeleton``) is part of that call: it passes its own gate and runs in the caller's run, taking no
    second slot and no second admission. The decisions its own close made stay its own: a refusal pins the keep
    its run would have had on the caller's run (``rundir.inner_refusal``), and a crossing the sampler published
    while it ran is its answer, not the verdict it computed (``rundir.crossing``). A raise goes to the caller."""
    def deco(func):
        sig = inspect.signature(func)
        kind = func.__name__

        def _path(args, kwargs):
            try:
                return sig.bind_partial(*args, **kwargs).arguments.get(param)
            except TypeError:
                return None

        def _begin(path):
            """The gate, then the run: a refusal body to return, or None with the run bound."""
            if path is None:
                return None
            try:
                require_run(path)
                rundir.open(kind=kind)
            except Refusal as exc:
                return _refusal(exc)
            return None

        def _failed(exc: BaseException) -> None:
            rundir.close(failed=True, reason=f"{type(exc).__name__}: {exc}")

        def _gate(path):
            """An inner call's gate: a refusal body to return, or None. No run opens: the caller's is bound."""
            if path is None:
                return None
            try:
                require_run(path)
            except Refusal as exc:
                return _refusal(exc)
            return None

        if inspect.iscoroutinefunction(func):
            @functools.wraps(func)
            async def aw(*args, **kwargs):
                if rundir.current() is not None:             # inside another tool's call: its run
                    token = _INNER_CALL.set(True)
                    try:
                        refused = _gate(_path(args, kwargs))
                        out = refused if refused is not None else await func(*args, **kwargs)
                    finally:
                        _INNER_CALL.reset(token)
                    return rundir.crossing() or out           # a killed writer's verdict is not the answer
                refused = _begin(_path(args, kwargs))
                if refused is not None:
                    return refused
                try:
                    out = await func(*args, **kwargs)
                except BaseException as exc:
                    _failed(exc)
                    raise
                return _answered(rundir.close()) or out
            return aw

        @functools.wraps(func)
        def sw(*args, **kwargs):
            if rundir.current() is not None:                 # inside another tool's call: its run
                token = _INNER_CALL.set(True)
                try:
                    refused = _gate(_path(args, kwargs))
                    out = refused if refused is not None else func(*args, **kwargs)
                finally:
                    _INNER_CALL.reset(token)
                return rundir.crossing() or out               # a killed writer's verdict is not the answer
            refused = _begin(_path(args, kwargs))
            if refused is not None:
                return refused
            try:
                out = func(*args, **kwargs)
            except BaseException as exc:
                _failed(exc)
                raise
            # the run is closed *before* the answer is chosen: a sampler's crossing (§2.4) replaces a
            # verdict, because the checker that produced it was killed at a bound
            return _answered(rundir.close()) or out
        return sw
    return deco


# -- the finding contract on the tool surface ---------------------------------------------------------------
#
# The engine enforces the contract (§2.1's record, §2.2's eight clauses, §2.3's matrix, §2.5's store and
# disposition log, §2.7's report) in ``findings/``.  These helpers are the tool surface's one way in: they call
# that module and re-implement none of it — no second fingerprint, no second refusal sentence, no second
# locator vocabulary.  A finding a person files through ``report_finding`` therefore carries the contract's
# identity, and the identity of a finding the store already holds is the one a ruling is keyed by.


class FindingContractRefused(Refusal):
    """A finding, a ruling or a report the contract refuses (§2.2, §2.7): the refusal is the mechanism."""


def _findings_dir(root: str | Path) -> Path:
    """§2.5's store, its round records and its disposition log, under the project's state folder."""
    return state_dir(root) / "findings"


def _contract_store(root: str | Path) -> FS.Store:
    return FS.Store(_findings_dir(root))


def _sealed_probe_budget() -> int:
    """§2.3b's budget, read from the sealed pre-run record **at the call**.

    An absent or unreadable record is a refusal, never a default: the budget refuses rather than truncates,
    and a figure chosen here would be a number no record carries.
    """
    try:
        value = int(FC.sealed_probe_budget()["value"])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise FindingContractRefused(
            "the sealed pre-run record that sets the probe budget is missing or unreadable "
            f"(findings/probe-budget.yaml: {type(exc).__name__}: {exc}); §2.3b refuses rather than truncates, "
            "so nothing is recorded")
    if value <= 0:
        raise FindingContractRefused(
            f"the sealed pre-run record states no usable probe budget ({value}); the constant is the "
            "recording's, and a budget of zero would refuse every unit")
    return value


def _contract_unit(root: str | Path, mode: str, unit: dict, predicate: str | None) -> tuple[dict, dict]:
    """§2.1's unit and the text its ``text_digest`` is computed over, or the contract's refusal.

    The digest is computed from the tree and never supplied (§2.3b), so a finding cannot carry an identity
    its own source does not produce.  The second value is the encoding the record names — path → the text it
    was read from — which is what makes §2.2 clause 3's resolution half a check rather than a sentence.
    """
    if mode == "code":
        path = FC.normalise_path(str((unit or {}).get("path") or ""))
        function = str((unit or {}).get("function") or "")
        if not path or not function:
            raise FindingContractRefused(
                "a code unit is {path, function}: the claim is about one function of one file, and the unit "
                "key (§2.4) is those two and nothing else")
        try:
            source = (Path(root) / path).read_text(encoding="utf-8")
        except OSError as exc:
            raise FindingContractRefused(f"the unit's source cannot be read: {path} ({type(exc).__name__}: {exc})")
        try:
            digest = FC.text_digest(source, function)
        except (KeyError, SyntaxError) as exc:
            raise FindingContractRefused(
                f"the unit is not in this tree's source: {path}::{function} ({type(exc).__name__}: {exc}); "
                "the text digest is computed over the unit, never supplied")
        return {"path": path, "function": function, "text_digest": digest}, {path: source}
    req = str((unit or {}).get("req") or "")
    if not req:
        raise FindingContractRefused("a requirements unit is {req}: the @req identifier the claim is about")
    if not str(predicate or "").strip():
        raise FindingContractRefused(
            f"the unit's text digest is the model predicate for {req}: pass predicate, the encoding the claim "
            "is about (§2.3), so the digest is computed here and not supplied")
    return {"req": req, "text_digest": FC.requirements_text_digest(str(predicate))}, {}


def _require_contract_arguments(mode, unit, basis) -> None:
    """mode, unit and basis are the record's identity: two of the three is not a record to complete here."""
    if mode is None or unit is None or basis is None:
        raise FindingContractRefused(
            "a contract finding names mode, unit and basis together: the record's identity is (mode, kind, the "
            "unit key, direction) and a component guessed here would move every fingerprint this tool minted")


def _contract_record(root, *, mode: str, kind: str, unit: dict, basis: str, predicate: str | None,
                     direction: str, witness, locator, confirm_ref) -> tuple[dict, dict]:
    """Mint the record with the contract's own constructor, then put it through §2.2 and §2.3b.

    ``mint_record`` is the only constructor of a finding record, so ``fingerprint`` and ``shape`` recompute by
    construction rather than being trusted; ``validate`` is §2.2's one validator, so what a caller is refused
    with is the contract's sentence and not this layer's paraphrase of it.
    """
    budget = _sealed_probe_budget()
    if not str(kind or "").strip():
        raise FindingContractRefused(
            "a contract finding names its kind: pass kind (a requirements kind) or catalogue (a code-mode "
            "pattern id); §2.1's enum is closed per mode and a default chosen here would be a guess")
    unit_record, sources = _contract_unit(root, mode, unit, predicate)
    if locator is None:
        # §2.3: "A finding whose basis is read carries locator: none (read) — a person's reading has no
        # structural address".  Every other cell that is not `none` needs the producer's locator, so a
        # missing one is refused naming the cell instead of being filled in here.
        if basis != "read":
            try:
                cell = FC.matrix_cell(2, mode, basis, kind, FC.language_of({"mode": mode, "unit": unit_record}))
            except LookupError:
                raise FindingContractRefused(
                    f"no §6 language row for {unit_record.get('path') or unit_record.get('req')!r}: §2.3's "
                    "matrix is a function of its five keys, and this tuple has no cell to read a locator rule from")
            raise FindingContractRefused(
                f"the locator is missing: §2.3's matrix puts a {basis} {mode} finding of this kind in the "
                f"{cell!r} cell, and locator 'none' is legal only where the cell states a reason; pass the "
                "locator the producer minted (a sites member, or no-single-site)")
        locator = FC.no_locator("read")
    record = FC.mint_record(mode=mode, kind=kind, unit=unit_record, basis=basis, direction=direction,
                            witness="none" if witness is None else witness, locator=locator,
                            confirm_ref=confirm_ref)
    try:
        refusals = list(FC.validate(record, source=FC.source_for(record, sources)))
    except LookupError:
        # §2.3's matrix is a function of its five keys; a path outside §6's language rows has no cell. That is
        # a refusal and not a crash, and it is not a cell the validator may invent.
        raise FindingContractRefused(
            f"no §6 language row for {unit_record.get('path') or unit_record.get('req')!r}: §2.3's matrix is a "
            f"function of its five keys and ({mode}, {basis}) has no cell for this path; §6 states the rows")
    probes = record["locator"].get("probes")
    if isinstance(probes, int):
        # §2.3b: probes is a count whose denominator is the sealed budget, so it is refused against it
        over_budget = FC.probe_budget_refusal(record, probes, budget)
        if over_budget is not None:
            refusals.append(over_budget)
    if refusals:
        raise FindingContractRefused("; ".join(r.line() for r in refusals))
    return record, sources


def _contract_sighting(record: dict, round_label: str) -> FS.Sighting:
    """§2.0's sighting, with §2.7's relation computed against **no change**: filing a finding is not a report.

    A subject that resolves is ``outside`` here — there is no diff under review, and ``outside`` says exactly
    that ("no file of the subject is in the diff's changed set").  ``unknown`` is not used as a stand-in for
    "nobody asked": it is a claim that the subject left the tree, and this layer may not make it.
    """
    key = FC.unit_key(record)
    locator = record["locator"]
    sites = {(key, tuple(locator["path"])): ()} if locator["kind"] == "sites" else {}
    subject = FR.relation(record, FR.MappingHead(units={key: ()}, sites=sites), FR.Diff())
    relation_value, _, address = subject.address.partition("|")
    return FS.Sighting(round=round_label, shape=record["shape"],
                       text_digest=record["unit"]["text_digest"], locator=locator,
                       relation=relation_value, address=address or "unresolved",
                       baseline="open", weight="advisory", state="new")


def _contract_review_block(base_root: str, head_root: str) -> dict:
    """§2.7's report over the change under review, from the contract's store: seven blocks, six equations.

    E2's denominator is a round's **stored or counted** handed-in number, so a round record that exists and
    carries no ``handed_in`` is a count without its denominator and the block is refused rather than closed
    against a fallback.  A block whose equations do not close is refused too: a report that prints counts which
    do not balance is a claim exceeding its evidence, which is what §2.7 exists to prevent.  The round the
    block renders is recorded with its handed-in count if no round record holds it yet — that number is the
    next round's E2 denominator, and a renderer that printed a denominator it never wrote would leave the next
    round nothing to read.
    """
    if not (_findings_dir(head_root) / "entries").is_dir():
        return {"stored": False,
                "note": (f"no contract round is stored under {STATE}/findings: the tool's findings are empty, "
                         "and an empty block is not a claim that the change is clean")}
    store = _contract_store(head_root)
    labels = store.rounds_with_sightings()
    if not labels:
        return {"stored": False, "note": f"{STATE}/findings holds no sighting yet"}
    label = labels[-1]
    stored_round = store.round_record(label)
    if stored_round is not None and "handed_in" not in stored_round:
        raise FindingContractRefused(
            f"the stored round {label!r} carries no handed-in count: that number is E2's denominator, and a "
            "count printed without its denominator is refused (§2.7)")
    previous_label = labels[-2] if len(labels) > 1 else None
    previous_round = store.round_record(previous_label) if previous_label is not None else None
    if previous_round is not None and "handed_in" not in previous_round:
        raise FindingContractRefused(
            f"the stored round {previous_label!r} carries no handed-in count, so E2's denominator is unknown: "
            "a count without its denominator is refused (§2.7)")
    entries = store.entries()
    currents = [FS.current_of(entry) for entry in sorted(entries.values(), key=lambda e: e.fingerprint)
                if entry.sightings and entry.last.round == label]
    previous = store.previous_entries(label)
    comparison = FS.compare(previous, currents, dispositions=store.dispositions,
                            suppressed=set(store.baseline.active(label)))
    heads = FR.MappingHead(units={FC.unit_key(c.record): () for c in currents},
                           sites={(FC.unit_key(c.record), tuple(c.locator["path"])): ()
                                  for c in currents if c.locator["kind"] == "sites"})
    report = FR.build(label, currents, comparison, diff=_tree_changes(base_root, head_root), head=heads,
                      store=store)
    failed = [equation.line() for equation in report.equations() if not equation.ok]
    if failed:
        raise FindingContractRefused(
            "the report's counts do not close, so it is refused rather than printed: " + "; ".join(failed))
    if stored_round is None:
        store.record_round({"round": label, "handed_in": report.handed_in, "suppressed": report.suppressed,
                            "suppressed_with_predecessor": report.suppressed_with_predecessor,
                            "unknown": report.extent["unknown"],
                            "records": sorted(current.fingerprint for current in currents)})
    return {"stored": True, "round": label, "text": report.render(),
            "equations": [{"name": e.name, "lhs": e.lhs, "rhs": e.rhs, "ok": e.ok} for e in report.equations()],
            "previous_round": previous_label,
            "previous_handed_in": report.previous_handed_in,
            "denominator": (f"the round record for {label}" if stored_round is not None
                            else f"counted from {label}'s own sightings and now recorded")}


def _tree_changes(base_root: str, head_root: str) -> FR.Diff:
    """The change as ``review_diff`` already computes it: the changed files, and each one's added lines.

    The changed *set* is the review layer's own answer (``review.diff.changed_files``), not a second diff: §10
    refuses a second computation of the same thing.  Only the added-line ranges are read here, and only for
    the files that differ, because §2.7's ladder needs them to decide ``introduced``.
    """
    import difflib
    from ..review.diff import changed_files
    suffixes = (".py", ".java", ".go", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".lean", ".als", ".tla")
    changed: list[str] = []
    added: dict[str, set[int]] = {}
    for rel in changed_files(Path(base_root), Path(head_root), suffixes):
        try:
            before = (Path(base_root) / rel).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            before = []
        try:
            after = (Path(head_root) / rel).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue                                  # the file left the head tree: nothing is added
        lines: set[int] = set()
        matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
        for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
            if tag in ("insert", "replace"):
                lines.update(range(j1 + 1, j2 + 1))   # 1-based, as a diff's added side is counted
        changed.append(rel)
        added[rel] = lines
    return FR.Diff.of(changed, added)


# tools that only read or write the finding/question records, never running a checker: they are
# registered even when the prerequisites fail, so a finding can still be recorded without Java
ALWAYS_AVAILABLE_TOOLS = frozenset({"report_finding", "record_disposition", "withdraw_finding", "open_questions",
                                    "hunt_symptoms",
                                           "gate_change", "mine_history", "gate_hook",
                                           "collect_issue_bundle",
                                           "redact_issue_bundle", "review_issue_bundle", "file_issue",
                                           "driver_envelope_info", "accept_intent_item",   # the gate's companion
                                           "note_stateless",   # the session bypass needs no checker
                                           "override_block",   # the BLOCK override needs no checker
                                           "check_report_draft",   # the prose gate needs no checker
                                           "override_regen",   # the regen waiver needs no checker
                                           "read_skill"})   # the skills need no checker


def _has_usage_answers(root: str) -> bool:
    """Whether usage/lifecycle answers exist for ``root`` (the raw-facts carve-out peek). Never raises: a
    read failure answers False and the tool proceeds (its own answers read then behaves as before)."""
    try:
        qa = QuestionAnswers(root).all()
    except Exception:                             # noqa: BLE001 - see docstring
        return False
    return any(k.startswith(("usage:", "lifecycle:")) for k in qa)


def _with_admission(out: dict, root: str, module: str, cfg: str) -> dict:
    """A security slice's admission beside its confirmation, when a manifest names this spec.

    The gates are the product's (``security/gates.py``): six binary checks over the tree's facts, the controls'
    outcomes, the confirmation and the review. The block is added only when a manifest exists for the
    spec's name, so every other confirmation is unchanged. A manifest that cannot be read is **not** reported
    in the block: it refuses the admission of every **Java** spec in the tree -- the one the manifest pins and
    an unrelated one alike -- and so costs the temporal verdict for each of those. It goes no further than
    Java: this function is reached from the Java arm of ``confirm_counterexample`` only. The Python, Go, Node
    and Lean arms call ``security.admission.refuse_non_java`` instead, which refuses a spec a manifest names
    (``SecurityProfileJavaOnly``: every profile is Java-only) and leaves every other spec's confirmation as it
    was; ``generate_skeleton`` never reads a manifest at all. Within Java,
    that is this class's fail-closed rule -- the module the manifest pins is in bytes nothing can read, so no
    Java spec can be told from the one it was written for, and answering "no admission" for the others would
    be the fail-open the nine refusals closed.

    The order is the mechanism: the admission is read **before** the confirmation is recorded, and it is handed
    the confirmation the person is shown (``out["confirmation"]``, exactly the record ``FindingLog`` writes)
    rather than looking one up in ``confirmations.jsonl``. A refusal therefore leaves no confirmation behind:
    the call that reads as refused wrote none. A ``Refusal`` is re-raised for the tool's floor to answer; only
    a failure that is not a refusal is reported in the block, which is what keeps the temporal verdict.
    """
    record = out.get("confirmation") or {}
    try:
        from ..security.admission import for_module
        block = for_module(root, module, cfg, confirmation=record or None)
    except Refusal:
        raise                        # the tool's floor answers it; nothing has been recorded
    except Exception as exc:         # noqa: BLE001 - the security record never breaks the confirmation
        block = {"refused": "SecurityManifestRefused", "reason": f"{type(exc).__name__}: {exc}"}
    if record:
        from ..repro import FindingLog
        FindingLog(root).record_confirmation_record(record)
    if block:
        out["admission"] = block
    return out


def _run_external_check(root: str, spec: str | None, cfg: str | None, model: str | None,
                        bundle: str | None, problems: list[str], confirm, *, require_written: bool = False) -> dict:
    """The deixon static check ``verify_external_finding`` maps an external claim to.

    A TLA+ pair (``spec``+``cfg``) runs through ``confirm_counterexample`` when ``bundle`` names a
    bundle to bind against, else through ``check_tla``; an Alloy ``model`` runs through ``check_alloy``
    (structural findings are model-level only, never reproduced on code). The returned record is the
    one ``external.verify`` consumes: ``evidence`` is a deixon provenance record, ``verdict`` is the
    checker's word, and ``confirmation`` carries the schedule a static confirmation recorded (or
    ``None``). Nothing is run against the user's code: these are model/static checks only.
    With ``require_written`` (``verify_external_finding`` and ``verify_fix`` pass it), a clean TLA+ run on an
    unwritten skeleton is refused (``require_agent_action``) on both routes, never read as "refuted"; a clean
    Alloy run on an unwritten model is refused the same way.
    """
    if problems:
        raise Refusal(f"checkers unavailable: {'; '.join(problems[:3])}")
    if model:
        mpath = Path(model) if Path(model).is_absolute() else Path(root) / model
        if not mpath.is_file():
            raise Refusal(f"the Alloy model is not a file: {model}")
        _v, cmds = check_alloy(str(mpath), profile="none", neighbours={}, mode="code")
        if any(getattr(c, "counterexample", None) for c in cmds):
            return {"evidence": P.evidence(level="model-level"),
                    "verdict": "violated", "confirmation": None,
                    "reasons": ["an Alloy counterexample exists (model-level)"]}
        if require_written:
            from ..skeleton.tla import require_agent_action
            require_agent_action(mpath, "clean")
        return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
                "confirmation": None, "reasons": ["no Alloy counterexample found"]}
    if spec and cfg:
        module = Path(spec) if Path(spec).is_absolute() else Path(root) / spec
        cpath = Path(cfg) if Path(cfg).is_absolute() else Path(root) / cfg
        if not module.is_file():
            raise Refusal(f"the TLA+ spec is not a file: {spec}")
        if not cpath.is_file():
            raise Refusal(f"the TLA+ cfg is not a file: {cfg}")
        if bundle:
            try:
                confirmed = confirm(root=root, bundle=bundle, module=str(module), cfg=str(cpath))
            except Refusal:
                confirmed = None
            if confirmed is not None and not confirmed.get("refused"):
                conf = confirmed.get("confirmation") or {}
                if conf.get("verdict") == "confirmed":
                    return {"evidence": P.evidence(level="statically-confirmed"),
                            "verdict": "confirmed", "confirmation": conf,
                            "reasons": conf.get("reasons") or ["statically confirmed against the code"]}
                verdict = (confirmed.get("verdict") or {}).get("outcome")
                if verdict in ("violated", "deadlock"):
                    return {"evidence": P.evidence(level="model-level"), "verdict": str(verdict),
                            "confirmation": conf, "reasons": conf.get("reasons") or []}
                if require_written and verdict == "clean":
                    from ..skeleton.tla import require_agent_action
                    require_agent_action(module, "clean")
                if verdict == "clean":
                    return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
                            "confirmation": conf, "reasons": conf.get("reasons") or []}
                return {"evidence": P.evidence(level="uncertain"), "verdict": verdict or "unknown",
                        "confirmation": conf, "reasons": conf.get("reasons") or []}
        v, run = check_tla(str(module), str(cpath), profile="none", neighbours={})
        outcome = str(getattr(v, "outcome", ""))
        if require_written:
            from ..skeleton.tla import require_agent_action
            require_agent_action(module, outcome)
        if outcome in ("violated", "deadlock"):
            return {"evidence": P.evidence(level="model-level"), "verdict": outcome,
                    "confirmation": None,
                    "reasons": [f"TLC {outcome}: a counterexample exists (model-level)"]}
        if outcome == "clean":
            return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
                    "confirmation": None, "reasons": ["the model held: no counterexample"]}
        return {"evidence": P.evidence(level="uncertain"), "verdict": outcome or "unknown",
                "confirmation": None, "reasons": []}
    raise Refusal("one check target is required: spec+cfg (TLA+) or model (Alloy)")


def build_server(*, prerequisite_problems: list[str] | None = None) -> MCPServer:
    problems = check_prerequisites() if prerequisite_problems is None else prerequisite_problems
    server = MCPServer("deixon", instructions=SKILL_INSTRUCTIONS, middleware=[ProgressMiddleware()])
    # the instructions go out at initialize, once per server: count them as served context
    note_served(len(SKILL_INSTRUCTIONS.encode("utf-8")))
    # the one place an exception becomes a tool's body: every @server.tool() below registers through the
    # floor, so no handler here can answer a caller with a transport error, and a tool added later is
    # covered without a list of names to keep current (the property test in tests/test_tool_refusal_boundary.py)
    server.tool = _refusing_tools(server.tool)

    # the agent skills, served three more ways than the wheel's folder (mcp/skills.py)
    @server.tool()
    def read_skill(name: str | None = None) -> dict:
        """Read one of deixon's agent skills: the rules for using its tools, which a MUST in it binds. Without
        ``name``, lists the skills (name, title, resource uri, sha256). Read 'start' first unless the person names
        a task. Re-read skills after upgrading the package; a changed sha256 means the cached text is stale."""
        if name is None:
            payload = {"skills": skill_list()}
            note_served(len(json.dumps(payload).encode("utf-8")))
            return payload
        try:
            text = skill_text(name)
        except Refusal as exc:
            return _refusal(exc)
        note_served(len(text.encode("utf-8")))
        return {"name": name, "title": skill_title(name), "uri": SKILL_URI.format(name=name),
                "sha256": skill_sha(name), "text": text}

    def _served_by(n: str):
        def _served() -> str:
            text = skill_text(n)
            note_served(len(text.encode("utf-8")))
            return text
        return _served

    for _name in skill_names():
        _served = _served_by(_name)
        server.resource(SKILL_URI.format(name=_name), name=f"skill-{_name}", title=skill_title(_name),
                        description=f"deixon agent skill: {skill_title(_name)}",
                        mime_type="text/markdown")(_served)
        server.prompt(name=f"skill-{_name}", title=skill_title(_name),
                      description=f"Load the deixon skill: {skill_title(_name)}")(_served)

    @server.tool()
    def note_stateless(root: str, reason: str) -> dict:
        """Record that this root is used for one-shot calls with no run: the explicit bypass
        around the session gate (stateful tools refuse where no run began). Needs no checkers.
        A later begin_run supersedes the bypass; a bypassed run can never complete."""
        try:
            return record_stateless(root, reason)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def prerequisites() -> dict:
        """Report whether Java and Python meet the minimum versions. Checking tools exist only if they do;
        the always-available tools (findings, questions, hunt, gate, miner, issue reporting) need no checkers."""
        return {"ok": not problems, "problems": problems}

    @server.tool()
    @_needs_run()
    def report_finding(root: str, title: str = "", status: str = "", subject: str = "", property: str = "",
                       catalogue: str = "", reproduction_id: str | None = None, profile: str = "none",
                       confirmation_id: str | None = None, supersedes: str | None = None,
                       mode: str | None = None, unit: dict | None = None, basis: str | None = None,
                       direction: str = "none", witness: dict | None = None,
                       locator: dict | None = None, confirm_ref: dict | None = None,
                       predicate: str | None = None, kind: str | None = None, round: str = "r1") -> dict:
        """Record a finding as the finding contract's record (0.7.0): ``mode`` (code|requirements), ``unit``
        ({path, function} or {req}), ``basis`` (confirmed|proposed|read), and the fields the record carries —
        ``direction``, ``witness``, ``locator``, ``confirm_ref``. The record is minted by the contract's own
        constructor, so ``fingerprint`` (its identity: mode, kind, unit key, direction) and ``shape`` (that
        plus the unit's text digest and the locator) are computed from the tree and never supplied; the reply
        prints both, and a ruling is keyed by the fingerprint. ``kind`` defaults to ``catalogue`` (the
        catalogue id is a code-mode kind); a requirements finding names ``kind`` and passes ``predicate``, the
        model predicate its text digest is computed over. ``locator`` is the producer's — a sites member
        ({kind, path: [ordinals], span_digest, probes}) or no-single-site ({kind, probes}) — and is required
        wherever §2.3's matrix requires one; only ``basis`` read may omit it, and then it is none (read). A
        locator whose ordinals do not resolve in the unit's source, whose span digest is another span's, or
        whose probes exceed the sealed probe-budget record is refused with the contract's own reason, in one
        line per refusal carrying mode, kind, unit key, direction and the field that failed. ``title`` is a
        rendering input and never enters the record. Without ``mode``, ``unit`` and ``basis`` the 0.6.0 record
        is written as before (`status`, `subject`, `property`, `catalogue`, `reproduction_id`,
        `confirmation_id`/`supersedes`), and that record is not the contract's: pass the three to mint one."""
        if mode is None and unit is None and basis is None:
            log = FindingLog(root)
            kwargs = dict(title=title, status=status, subject=subject, property=property, catalogue=catalogue,
                          reproduction_id=reproduction_id, profile=profile, confirmation_id=confirmation_id)
            if supersedes is not None and str(supersedes).strip():
                kwargs["supersedes"] = supersedes
            try:
                return log.report(**kwargs)
            except TypeError as exc:
                if "supersedes" in kwargs and "supersedes" in str(exc):
                    return {"refused": "Unsupported", "reason": "this engine's finding log cannot supersede a "
                                                                "finding yet; record the new finding without "
                                                                "supersedes"}
                raise
            except Refusal as exc:
                return _refusal(exc)
        try:
            _require_contract_arguments(mode, unit, basis)
            record, sources = _contract_record(root, mode=mode, kind=kind or catalogue, unit=unit, basis=basis,
                                               predicate=predicate, direction=direction, witness=witness,
                                               locator=locator, confirm_ref=confirm_ref)
            sighting = _contract_sighting(record, round)
            entry = _contract_store(root).write(record, sighting, sources=sources)
        except FS.Refused as exc:                    # the store's own refusal, kept in its own words
            return {"refused": "FindingContractRefused", "reason": str(exc)}
        except Refusal as exc:
            return _refusal(exc)
        return {"contract": FC.SCHEMA, "record": record, "sighting": sighting.as_dict(),
                "fingerprint": record["fingerprint"], "shape": record["shape"],
                "store": f"{STATE}/findings", "round": round, "sightings": len(entry.sightings),
                "first_seen": entry.sightings[0].round, "title": title}

    @server.tool()
    @_needs_run()
    def record_disposition(root: str, fingerprint: str, disposition: str, who: str, round: str,
                           reason: str, supersedes: str | None = None) -> dict:
        """Write one disposition line — a person's ruling on a finding the contract's store holds — and nothing
        else. ``disposition`` is one of ``fixed``, ``withdrawn-by-person`` or ``owner-ruled``; ``open`` is the
        absence of a ruling, so it is not a value here. ``fingerprint`` is the identity ``report_finding``
        printed, and the log refuses one the store does not hold: a ruling that names no finding would be a
        line no report can ever read. ``who`` is the person's name and the log refuses a machine writer
        (renderer, comparison, producer, engine), ``round`` is the round the ruling is made on (a label, never
        a clock) and ``reason`` is required. The log is append-only: a second ruling for one finding needs
        ``supersedes``, naming the id of the line it replaces (the id is printed by the ruling's reply and by
        ``effective``), so changing one's mind is a new line and the history survives. A disappearance with a
        ruling is ``gone-closed``, with its word and its person printed; with none it is
        ``gone-unexplained``. ``withdraw_finding`` is the 0.6.0 log's tool; this one writes the contract's."""
        directory = _findings_dir(root)
        if not (directory / "dispositions.jsonl").parent.is_dir():
            return {"refused": "DispositionRefused",
                    "reason": (f"no finding contract store is here ({STATE}/findings): a ruling is about a "
                               "record the store holds, so report the finding first")}
        store = _contract_store(root)
        key = str(fingerprint or "").strip()
        if not key:
            return {"refused": "DispositionRefused", "reason": "a ruling names the finding's fingerprint"}
        try:
            entry = store.read(key)
        except (OSError, ValueError) as exc:
            return {"refused": "DispositionRefused",
                    "reason": f"the store's entry for {key} cannot be read ({type(exc).__name__}: {exc})"}
        if entry is None:
            return {"refused": "DispositionRefused",
                    "reason": (f"no recorded finding has fingerprint {key}: a ruling is keyed by the finding's "
                               f"identity, and the store under {STATE}/findings holds none of that key")}
        line = {"schema": FC.SCHEMA, "fingerprint": key, "disposition": disposition, "who": who,
                "round": round, "reason": reason}
        if supersedes is not None and str(supersedes).strip():
            line["supersedes"] = str(supersedes).strip()
        try:
            written = store.dispositions.append(line)
        except FS.Refused as exc:
            return {"refused": "DispositionRefused", "reason": str(exc)}
        return {"status": "recorded", "line": written,
                "log": f"{STATE}/findings/dispositions.jsonl",
                "effective": store.dispositions.effective(key)}

    @server.tool()
    @_needs_run()
    async def withdraw_finding(root: str, finding: str, reason: str, ctx: Context = None) -> dict:
        """Withdraw a recorded finding that no longer stands (a spec corrected after the finding, a claim refuted
        on reading). ``finding`` is its index (0-based, as listed with the findings) or its title when one
        finding in force has it; ``reason`` (required, non-empty) says why. The log is append-only: a withdrawal
        record is added, the finding is kept as it was, and the first-look report lists it under
        ``withdrawn_findings`` instead. A bug, a deterministic defect, or any statically confirmed finding is
        withdrawn only with the person's yes: this tool asks them by elicitation, quoting the finding and
        your reason. Until they say yes (no elicitation possible, declined, or no), the finding stays in force,
        marked ``withdrawal_proposed``, and the question stays open. Refused for an unknown or already withdrawn
        finding, an ambiguous title, or an empty reason. To replace a finding with a corrected one at evidence
        at least as strong, pass ``supersedes`` to ``report_finding`` instead."""
        from ..repro import PERSON_KEPT, protected
        log = FindingLog(root)
        try:
            if not str(reason or "").strip():
                return {"withdrawn": log.withdraw(finding, reason)}        # refused: needs a reason
            i = log._resolve(finding)
            f = log._indexed()[i]
            if not protected(f):
                return {"withdrawn": log.withdraw(i, reason)}
        except Refusal as exc:
            return _refusal(exc)
        about = {"finding": i}
        question = (f"Withdraw finding {i}, the {f.get('status')} \"{f.get('title')}\" (evidence: "
                    f"{f.get('evidence')})? The agent's reason: {str(reason).strip()}")
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "withdraw-finding", about, question, "refused", why)
            rec = log.propose_withdrawal(i, reason, "refused", why)
            return {"status": "kept", "reason": why, "withdrawal_proposed": rec, "recorded_as_open": True}
        _ask_record(root, "withdraw-finding", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "kept", "reason": result.reason,
                    **_paused_for_discussion(root, "withdraw-finding", about, question, result,
                                             "withdraw_finding")}
        if result.action != "accept":
            _ask_record(root, "withdraw-finding", about, question, "declined", result.reason)
            rec = log.propose_withdrawal(i, reason, "declined", result.reason)
            return {"status": "kept", "reason": result.reason, "withdrawal_proposed": rec}
        if not result.data.yes:
            rec = log.propose_withdrawal(i, reason, PERSON_KEPT, result.data.comment or None)
            return {"status": "kept", "reason": "the person said no", "withdrawal_proposed": rec}
        try:
            return {"withdrawn": log.withdraw(i, reason, decided_by={**_evidence(ctx, "accept"),
                                                                     "typed": result.typed,
                                                                     "comment": result.data.comment})}
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def open_questions(root: str) -> dict:
        """Every question asked of the person that has no answer yet: requirements questions (ask_user), and
        every question code mode asked by elicitation — deployment and library questions, deployment
        confirmations, sharing questions and the evidence policy — including those refused because no
        elicitation was possible (a client without elicitation, or a headless caller), recorded at the refusal.
        Each code-mode entry names the tool that asks it and why it is still open."""
        from ..refine.analysis import origin_of
        refine = [{**asdict(q), "tool": "ask_user", "origin": origin_of(q.kind)} for q in QuestionLog(root).open()]
        # as EGM's synthesizer does, without merging: open questions from different origins about one requirement,
        # to put to the person together; each keeps its own origin, so a checker's verdict is never read as a
        # reader's opinion or the other way round
        by_req: dict[str, list[str]] = {}
        for q in refine:
            for r in q["requirement_ids"]:
                by_req.setdefault(r, []).append(q["id"])
        together = {r: ids for r, ids in by_req.items() if len(ids) > 1}
        out = {"open": refine + _open_elicitations(root),
               **({"ask_together": together} if together else {})}
        if refine:
            cards = ", ".join(f'read_skill("{c}")'
                              for c in _refine_cards_for_kinds([q["kind"] for q in refine]))
            out["next"] = f"ask each through ask_user, then re-run refine_done (cards: {cards})"
        elif out["open"]:
            out["next"] = "answer each through the tool it names"
        else:
            out["next"] = "none open; re-run refine_done"
        return out

    @server.tool()
    def driver_envelope_info(root: str) -> dict:
        """The bot-team driver envelope's state (``driver.json``): whether one is present, whether its
        signature verifies against the configured public key, and which sections it covers. The framework
        loop reads this before re-presenting open questions to the driver. Never refuses. Needs no checkers."""
        from ..driver.envelope import envelope_info
        return envelope_info(root)

    @server.tool()
    @_needs_run()
    def hunt_symptoms(root: str, store: str, top: StrictInt = 10) -> dict:
        """Survey a tree for temporal/structural symptoms, freeze the ranked slices as a baseline
        snapshot, and report counts plus the top slices. The offered initial run: no diff or
        intent needed, never blocks. Needs no checkers. Infrastructure, not a workflow
        entry: it freezes baselines for gate_change; triage runs through propose_slices."""
        if not Path(root).is_dir():
            return {"refused": "InvalidPath", "reason": f"not a directory: {root}"}
        return hunt(root, SpecStore(store), top=top)

    @server.tool()
    @_needs_run()
    async def accept_intent_item(intent_path: str, item: str, root: str | None = None,
                                 ctx: Context = None) -> dict:
        """Ask the person to accept one intent item without grounding, and record their answer in the intent file.
        The change gate (``gate_change``) counts an ``accepted-ungrounded`` item only with the person's
        record this tool writes (``acceptance.decided_by``); one the agent marked itself BLOCKs. An
        ``unformalizable`` item — one no checker can falsify — is accepted the same way and stays labelled
        ``unformalizable`` with their record. Their yes sets the item ``accepted-ungrounded`` (or keeps it
        ``unformalizable``) with the record; their no sets it ``blocked``, saying so; with no elicitation
        possible, or a decline, nothing is written and the question stays open (``root``, default the intent
        file's folder, holds the question log)."""
        from datetime import date as _date
        p = Path(intent_path)
        if not p.is_file():
            return {"refused": "InvalidPath", "reason": f"intent is not a file: {intent_path}"}
        try:
            rec = json.loads(p.read_text())
        except json.JSONDecodeError as exc:
            return {"refused": "InvalidIntent", "reason": f"cannot read intent {intent_path}: {exc}"}
        it = next((x for x in (rec.get("items") or []) if isinstance(x, dict) and x.get("id") == item), None)
        if it is None:
            return {"refused": "UnknownItem", "reason": f"no item {item!r} in {intent_path}"}
        where = root or str(p.parent)
        about = {"intent": str(p.resolve()), "item": item}
        unformalizable = it.get("status") == "unformalizable"
        if unformalizable:
            question = (f"Accept intent item '{item}' as unformalizable (no checker can falsify it)? "
                        f"Its text: {it.get('text')} (why: {it.get('reason') or 'no reason given'})")
            what = "unformalizable"
        else:
            props = ", ".join(it.get("properties") or []) or "none"
            question = (f"Accept intent item '{item}' with nothing grounding it? Its text: {it.get('text')} "
                        f"(asserted properties: {props})")
            what = "ungrounded"
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(where, "intent-accept", about, question, "refused", why)
            return {"refused": "AcceptNeedsThePerson", "reason": f"accepting an item {what} needs the person's "
                    f"yes, and they cannot be asked: {why}", "recorded_as_open": True}
        _ask_record(where, "intent-accept", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not accepted", "reason": result.reason,
                    **_paused_for_discussion(where, "intent-accept", about, question, result,
                                             "accept_intent_item")}
        if result.action != "accept":
            _ask_record(where, "intent-accept", about, question, "declined", result.reason)
            return {"status": "not accepted", "reason": result.reason}
        if not result.data.yes:
            it["status"] = "blocked"
            it["reason"] = "the person did not accept it without grounding"
            it.pop("acceptance", None)
            p.write_text(json.dumps(rec, indent=1) + "\n")
            return {"status": "blocked", "item": it}
        ev = {**_evidence(ctx, "accept"), "typed": result.typed}
        it["status"] = "unformalizable" if unformalizable else "accepted-ungrounded"
        it["acceptance"] = {"by": ev.get("client") or "the person", "date": _date.today().isoformat(),
                            "decided_by": ev}
        p.write_text(json.dumps(rec, indent=1) + "\n")
        return {"status": "accepted", "item": it}

    @server.tool()
    @_needs_run()
    def gate_change(store: str, baseline: str, root: str, diff_path: str, intent_path: str | None = None,
                    overlay: str | None = None) -> dict:
        """Gate a change against a frozen baseline: resolves the diff to affected slices, fired
        change-shape bundles, and intent grounding, and renders PASS/BLOCK with the guardrail
        set to discharge. A BLOCK is recorded and stands until a later PASS over the same diff
        or the person's override (override_block); workflow_done refuses while one stands.
        With an intent record the report also carries ``provenance`` (slice d): the requirement <-> property
        map per item (its property binding and verdict, or labelled unformalizable with the person's yes), every
        affected slice mapped to the item that requests it or labelled ``unrequested change``, and the recorded
        gaps/questions/answers from the refinement loop. Refused while the intent has no ``refine_intent`` run
        on record for its current content. Needs no checkers."""
        from ..refine.intent import IntentUnrefined, require_refined
        from ..workflow.blocks import record as record_verdict
        if not Path(root).is_dir():
            return {"refused": "InvalidPath", "reason": f"not a directory: {root}"}
        for label, path in (("diff", diff_path), ("intent", intent_path), ("overlay", overlay)):
            if path is not None and not Path(path).is_file():
                return {"refused": "InvalidPath", "reason": f"{label} is not a file: {path}"}
        if intent_path is not None:
            try:
                require_refined(root, intent_path)
            except IntentUnrefined as exc:
                return _refusal(exc)
        try:
            diff_text = Path(diff_path).read_text()
            out = gate(store=SpecStore(store), baseline=baseline, root=root,
                       diff=diff_text, intent_path=intent_path, overlay=overlay)
        except (GateError, BundleError) as exc:
            return _refusal(exc)
        sha = hashlib.sha256(diff_text.encode()).hexdigest()
        out["standing_blocks"] = record_verdict(root, sha, out["verdict"],
                                                out.get("reasons", []), baseline)["standing"]
        return out

    @server.tool()
    @_needs_run()
    def mine_history(root: str, store: str | None = None, max_commits: StrictInt | None = None,
                     top_idioms: StrictInt = 25) -> dict:
        """Mine a repo's fix history into bundle co-occurrence, trigger-idiom candidates,
        calibration inputs, and (with a store) a frozen baseline. Candidates only, never
        adoptions. Needs no checkers."""
        if not Path(root).is_dir():
            return {"refused": "InvalidPath", "reason": f"not a directory: {root}"}
        return mine(root, SpecStore(store) if store else None, top_idioms=top_idioms,
                    max_commits=max_commits)

    @server.tool()
    @_needs_run()
    def gate_hook(store: str, baseline: str, root: str, intent: str, base_commit: str | None = None,
                  overlay: str | None = None, golden_store: str | None = None,
                  golden_pkg: str | None = None, service: str | None = None,
                  profile: str | None = None) -> dict:
        """Print a pre-push hook script (warn mode) with the project's gate args baked in.
        The hook also runs the workflow drift check on the active specs-R and the golden check
        (both warn-only; each skips quietly when it has nothing to check). Needs no checkers."""
        try:
            return {"hook": hook_text(store=SpecStore(store), baseline=baseline, root=root,
                                      intent=intent, base_commit=base_commit, overlay=overlay,
                                      golden_store=golden_store, golden_pkg=golden_pkg,
                                      service=service, profile=profile)}
        except (GateError, BundleError) as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def collect_issue_bundle(root: str, tool: str, error: str, spec_paths: list[str] | None = None,
                             extra_files: list[str] | None = None, args: dict | None = None,
                             note: str = "", impact: dict | None = None) -> dict:
        """Start an issue report: copy the failing tool's context into a local bundle under
        <root>/.deixon/issues/. Nothing leaves the machine; raw files stay local-only and
        are never zipped. ``impact`` is the reported-impact record (consequence, triggers,
        reachability, counter-case, not-established); omitted, the honest not-established
        form is recorded. Needs no checkers."""
        from ..diagnostics.bundle import collect_bundle
        try:
            return collect_bundle(root, tool, error, spec_paths, extra_files, args, note, impact=impact)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def redact_issue_bundle(bundle: str, rename_map: dict[str, str] | None = None,
                            allowlist: dict[str, str] | None = None) -> dict:
        """Rename every project token in the bundle to neutral names, rewrite redacted/,
        and scan for leaks plus unmapped identifiers. ``rename_map`` pins replacements;
        ``allowlist`` keeps tokens verbatim, each with a recorded reason. Re-run after
        the person adds tokens or reasons. Needs no checkers."""
        from ..diagnostics.redact import redact_bundle
        try:
            return redact_bundle(bundle, rename_map, allowlist)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def review_issue_bundle(bundle: str, decision: str | None = None) -> dict:
        """Present the bundle for the person's review (files, map, scan, repro, approvals).
        Omit ``decision`` to present only. ``decision`` approve records the approval over
        the current digest (any later change voids it); reject records nothing shippable.
        Pass the person's own word. Bot teams: ``decision`` driver applies the verified driver
        envelope's approval (a relayed approve is refused then). Needs no checkers."""
        from ..diagnostics.bundle import record_review, review_sheet
        try:
            if decision is None:
                return review_sheet(bundle)
            if decision in ("driver", "approve"):
                from ..driver.decisions import resolve_issue_approve
                decision = resolve_issue_approve(bundle, decision)
            return record_review(bundle, decision)
        except Refusal as exc:
            return _refusal(exc)

    from ..diagnostics.github import DEFAULT_REPO as _ISSUE_REPO

    @server.tool()
    @_needs_run("repo")
    async def file_issue(bundle: str, title: str = "", body_extra: str = "",
                         repo: str = _ISSUE_REPO, decision: str | None = None,
                         ctx: Context = None) -> dict:
        """File the issue on GitHub. Omit ``decision`` to preview (title, body, zip listing,
        gh status). ``decision`` file requires a matching approval, a clean re-scan, and a
        verified repro (or a recorded no-repro reason), then asks the person (title and repo
        quoted) and files on yes; then creates the issue and uploads the context zip via the
        person's own gh CLI. Without gh or auth, returns paste-ready text instead (nothing
        leaves, so nothing is asked). Bot teams: ``decision`` driver files with the verified
        driver envelope's repo/title/body (a relayed file is refused then). Needs no checkers."""
        from ..diagnostics.github import file_issue as _file, filing_gates
        try:
            driver = decision == "driver"
            if decision in ("driver", "file"):
                from ..driver.decisions import resolve_filing
                repo, title, body_extra, decision = resolve_filing(bundle, repo, title, body_extra, decision)
            decided = {"via": "driver"} if driver else None
            if decision == "file" and decided is None:
                try:
                    upload = filing_gates(bundle, repo, title, body_extra)
                except Refusal as exc:
                    return _refusal(exc)
                if upload:
                    about = {"bundle": str(bundle)}
                    question = f"File this issue in {repo}: {title}?"
                    why = _elicitation_ready(ctx) if ctx is not None else \
                        "no MCP client: the person cannot be asked here"
                    if why:
                        _ask_record(Path(bundle).parent.parent.parent, "issue-file", about, question,
                                    "refused", why)
                        return {"refused": "FileNeedsThePerson",
                                "reason": f"filing an issue needs the person's yes, and they cannot be asked: {why}",
                                "recorded_as_open": True}
                    _ask_record(Path(bundle).parent.parent.parent, "issue-file", about, question)
                    result = await elicit_text(ctx, question, YesNoAnswer)
                    if result.action == "discuss":
                        return {"status": "not-filed", "reason": result.reason,
                                **_paused_for_discussion(Path(bundle).parent.parent.parent, "issue-file", about,
                                                         question, result, "file_issue")}
                    if result.action != "accept":
                        _ask_record(Path(bundle).parent.parent.parent, "issue-file", about, question,
                                    "declined", result.reason)
                        return {"status": "not-filed", "reason": result.reason}
                    if not result.data.yes:
                        return {"status": "not-filed", "reason": "the person said no"}
                    decided = {**_evidence(ctx, "accept"), "typed": result.typed}
            return _file(bundle, repo, title, body_extra, decision, filed_decided_by=decided)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def override_block(root: str, reason: str, ctx: Context = None) -> dict:
        """Override the standing merge-gate BLOCKs — or waive the gate requirement on an
        E2 run the gate never ran on: elicitation only. The person's yes records the
        override with its reason; without it nothing is written, and the question
        stays open. Needs no checkers."""
        from ..workflow.blocks import BlockRefused, gate_waived, has_verdicts, override, standing
        held = standing(root)
        waive_gate = not held and (read_entry(root) or {}).get("entry") == "E2" \
            and not has_verdicts(root) and not gate_waived(root)
        if not held and not waive_gate:
            return {"refused": "BlockRefused", "reason": "no BLOCK stands here: nothing to override"}
        if not str(reason).strip():
            return {"refused": "BlockRefused",
                    "reason": "an override needs a reason: why the BLOCKs stand down"}
        shas = [h.get("diff_sha", "") for h in held]
        if waive_gate:
            question = (f"Let this E2 run complete without ever gating its diff? {reason}")
            about = {"shas": shas, "reason": reason, "waive_gate": True}
        else:
            first = (held[0].get("reasons") or ["no reason recorded"])[0]
            question = (f"Let {len(held)} merge-gate BLOCK(s) stand down ({', '.join(s[:12] for s in shas)})? "
                        f"First: {first} {reason}")
            about = {"shas": shas, "reason": reason}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "override-block", about, question, "refused", why)
            return {"refused": "OverrideNeedsThePerson",
                    "reason": f"an override needs the person's yes, and they cannot be asked: {why}",
                    "recorded_as_open": True}
        _ask_record(root, "override-block", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not-overridden", "reason": result.reason,
                    **_paused_for_discussion(root, "override-block", about, question, result, "override_block")}
        if result.action != "accept":
            _ask_record(root, "override-block", about, question, "declined", result.reason)
            return {"status": "not-overridden", "reason": result.reason}
        if not result.data.yes:
            return {"status": "not-overridden", "reason": "the person said no"}
        decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            rec = override(root, reason, decided)
        except BlockRefused as exc:
            return _refusal(exc)
        return {"status": "overridden", "override": rec}

    @server.tool()
    @_needs_run()
    def check_report_draft(root: str, kind: str, text: str,
                           must_contain: list[str] | None = None,
                           quotes: list[dict] | None = None) -> dict:
        """Check a report draft before the person reads it: no solver syntax leaks, every
        exact phrase the skill owes (``must_contain``) is present, and every quoted finding
        (``quotes``: {"finding", "status", optional "confirmation" id with "verdict"}) matches
        a finding in force with a matching verdict. A ``first-look`` draft owes the coverage
        block (the ``coverage`` reply's ``report_block``) last, unedited. A pass is recorded.
        Needs no checkers."""
        from ..review.prose import check_draft
        return check_draft(root, kind, text, must_contain, quotes)

    @server.tool()
    @_needs_run()
    async def override_regen(root: str, path: str, reason: str, ctx: Context = None) -> dict:
        """Waive this exact spec state for one regen: elicitation only. The person's yes
        records the waiver with its reason; without it nothing is written, and the
        question stays open. The waiver spends itself: later edits need marking or a
        new waiver. Needs no checkers."""
        import hashlib
        from ..skeleton.regen import RegenRefused, deltas, record_waiver
        spec = Path(path)
        if not spec.is_file():
            return {"refused": "RegenRefused", "reason": f"not a file: {path}"}
        current = spec.read_text()
        found = deltas(root, spec, current)
        if not found:
            return {"refused": "RegenRefused", "reason": "no unmarked deltas here: nothing to waive"}
        if not str(reason).strip():
            return {"refused": "RegenRefused",
                    "reason": "a regen waiver needs a reason: why this state may go"}
        sha = hashlib.sha256(current.encode()).hexdigest()
        question = (f"Let the next regen of {spec.name} destroy unmarked work ({'; '.join(found)})? {reason}")
        about = {"path": str(spec), "reason": reason}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "override-regen", about, question, "refused", why)
            return {"refused": "RegenNeedsThePerson",
                    "reason": f"a regen waiver needs the person's yes, and they cannot be asked: {why}",
                    "recorded_as_open": True}
        _ask_record(root, "override-regen", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not-overridden", "reason": result.reason,
                    **_paused_for_discussion(root, "override-regen", about, question, result, "override_regen")}
        if result.action != "accept":
            _ask_record(root, "override-regen", about, question, "declined", result.reason)
            return {"status": "not-overridden", "reason": result.reason}
        if not result.data.yes:
            return {"status": "not-overridden", "reason": "the person said no"}
        decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            rec = record_waiver(root, spec, sha, reason, decided)
        except RegenRefused as exc:
            return _refusal(exc)
        return {"status": "overridden", "override": rec}

    if problems:
        return server

    @server.tool()
    @_needs_run()
    def verify_external_finding(root: str, text: str, source: str = "external observation",
                                trace: str | None = None, issue: str | None = None,
                                revision: str | None = None, spec: str | None = None,
                                cfg: str | None = None, model: str | None = None,
                                bundle: str | None = None) -> dict:
        """Verify an external finding (another tool's claim, a pasted trace, an issue reference) against the
        code statically, never running it. Returns confirmed / model-level / uncertain with a provenance note,
        assumptions, limits, the T5 reproducer outline and the T6 impact block; the external claim stays
        labelled external-unverified and is printed beside, never as, deixon's evidence. Preview only: it
        never posts or files an issue, but a bundle run may record a local confirmation under the tree.
        Map it with spec+cfg (TLA+) or model (Alloy); bundle adds a static confirmation.
        Refused for a missing target, an empty claim, a half-pair (spec without cfg) or an unmappable check
        target; the text-only path needs no checkers."""
        from .. import external as X
        finding = X.ExternalFinding(text=text, source=source, trace=trace, issue=issue, root=root,
                                    revision=revision, spec=spec, cfg=cfg, model=model, bundle=bundle)
        check = None
        if spec or model:
            def check():
                def _confirm(**kw):
                    return confirm_counterexample(**kw)
                return _run_external_check(root, spec, cfg, model, bundle, problems, _confirm,
                                           require_written=True)
        try:
            return X.verify(finding, deixon_check=check).to_dict()
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def verify_fix(root: str, spec: str | None = None, cfg: str | None = None, model: str | None = None,
                   bundle: str | None = None, confirmation_id: str | None = None, filing: str | None = None,
                   merged: bool = False, on_main: bool = False, revision: str | None = None,
                   original_spec_text: str | None = None, original_cfg_text: str | None = None) -> dict:
        """Re-check a fix against the fixed tree, statically and never running the user's code. Returns
        fixed-confirmed / still-present / model-changed / uncertain with deixon evidence, the exact command,
        limits and a provenance note. The literal rule is enforced as the computed ``resolution``: verified
        only when ``merged`` AND ``on_main`` AND the verdict is fixed-confirmed. ``confirmation_id`` loads the
        original trace from the tree's local log; ``original_spec_text``/``original_cfg_text`` detect a spec or
        cfg change (a changed spec reports model-changed, a changed cfg reports uncertain). The result is
        recorded in the tree's local verify-fix log only: nothing is posted or filed. Refused for a missing
        tree or target, a half-pair, or a check that cannot map."""
        from .. import verify_fix as VF
        from ..repro import FindingLog
        original = None
        if confirmation_id:
            original = FindingLog(root).confirmation(confirmation_id)
            if original is None:
                return _refusal(Refusal(f"no static confirmation {confirmation_id!r} is recorded; run "
                                        "confirm_counterexample first"))
        request = VF.FixRequest(root=root, spec=spec, cfg=cfg, model=model, bundle=bundle, original=original,
                                original_spec_text=original_spec_text, original_cfg_text=original_cfg_text,
                                filing=filing, merged=merged, on_main=on_main, revision=revision)
        check = None
        if spec or model:
            def check():
                return _run_external_check(root, spec, cfg, model, bundle, problems,
                                           lambda **kw: confirm_counterexample(**kw), require_written=True)
        try:
            return VF.verify(request, check=check, log=VF.FixLog(root)).to_dict()
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def verify_issue_repro(bundle: str, entry: str, raw_spec: str = "", redacted_spec: str = "",
                           raw_cfg: str = "", redacted_cfg: str = "", reason: str = "",
                           timeout: float = 120) -> dict:
        """Prove the redacted repro fails exactly like the raw one: runs ``entry``
        (check_tla, check_alloy, lint_tla, lint_alloy) on both specs in an isolated
        context and compares outcome signatures. ``entry`` none records why no
        isolated repro exists. A mismatch refuses filing until fixed."""
        from ..diagnostics.verify import verify_repro
        try:
            return verify_repro(bundle, entry, raw_spec, redacted_spec, raw_cfg, redacted_cfg,
                                reason, timeout)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run("repo")
    async def golden_review(repo: str, pkg: str, store: str, properties: list[str] | None = None,
                            alloy_properties: list[str] | None = None, decision: str | None = None,
                            ref: str = "HEAD", ctx: Context = None) -> dict:
        """Present candidate golden properties for human review (the step between an agent
        authoring a property and it becoming a blocking baseline): each candidate's English
        claim, its current verdict and its counterexample. ``properties`` are TLA candidates
        as "Spec.tla:Spec.cfg", ``alloy_properties`` structural ones as "Model.als:Check",
        both in <pkg>/.deixon/. ``decision`` accept asks the person, quoting each claim, and
        records the baselines on yes (refused when a property lacks an English claim comment,
        or a per-domain limit would be crossed; no elicitation possible: refused, the question
        stays open); revise/reject record nothing; omit to present only. Bot teams: ``decision``
        driver applies the verified driver envelope's golden acceptances (a relayed accept is
        refused then)."""
        from ..guard.jit import missing_claims, review as _review
        props = [tuple(x.split(":", 1)) for x in (properties or [])]
        alloy = [tuple(x.split(":", 1)) for x in (alloy_properties or [])]
        driver = decision == "driver"
        if decision in ("driver", "accept"):
            from ..driver.decisions import resolve_golden
            presented = [(p[0], p[1] if len(p) > 1 else "", "tla") for p in props]
            presented += [(p[0], p[1] if len(p) > 1 else "", "als") for p in alloy]
            try:
                decision = resolve_golden(repo, presented, decision)
            except Refusal as exc:
                return {"refused": "DriverRefused", "reason": str(exc)}
        decided = {"via": "driver"} if driver else None
        if decision == "accept" and decided is None:
            try:
                sheet0, records0 = _review(repo, ref, pkg, Path(store), props, None, alloy)
            except ValueError as e:
                return {"refused": "ReviewRefused", "reason": str(e)}
            except Refusal as exc:             # a repository that is not one: the refusal, not a crash
                return _refusal(exc)
            missing = missing_claims(records0)
            if missing:
                return {"refused": "ReviewRefused",
                        "reason": f"no English claim comment above the definition of: {', '.join(missing)}"}
            shown = " | ".join(f"{r['spec']}:{r['cfg']}: "
                               + "; ".join(f"{c['name']}: {c['claim'] or c['name']}" for c in r["claims"])
                               for r in records0)
            about = {"store": str(store),
                     "properties": [f"{r['spec']}:{r['cfg']}:{r['lang']}" for r in records0]}
            question = f"Accept these properties as golden baselines? {shown}"
            why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
            if why:
                _ask_record(repo, "golden-accept", about, question, "refused", why)
                return {"refused": "AcceptNeedsThePerson",
                        "reason": f"accepting golden properties needs the person's yes, and they cannot be asked: {why}",
                        "recorded_as_open": True}
            _ask_record(repo, "golden-accept", about, question)
            result = await elicit_text(ctx, question, YesNoAnswer)
            if result.action == "discuss":
                return {"status": "presented", "reason": result.reason, "sheet": sheet0, "records": records0,
                        **_paused_for_discussion(repo, "golden-accept", about, question, result,
                                                 "golden_review")}
            if result.action != "accept":
                _ask_record(repo, "golden-accept", about, question, "declined", result.reason)
                return {"status": "presented", "reason": result.reason, "sheet": sheet0, "records": records0}
            if not result.data.yes:
                return {"status": "presented", "reason": "the person said no",
                        "sheet": sheet0, "records": records0}
            decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            sheet, records = _review(repo, ref, pkg, Path(store), props, decision, alloy,
                                     accept_decided_by=decided)
        except ValueError as e:
            return {"refused": "ReviewRefused", "reason": str(e)}
        except Refusal as exc:                 # a repository that is not one: the refusal, not a crash
            return _refusal(exc)
        return {"sheet": sheet, "records": records}

    @server.tool()
    @_needs_run("repo")
    async def golden_approve(repo: str, pkg: str, store: str, ref: str = "HEAD",
                             properties: list[str] | None = None, alloy_properties: list[str] | None = None,
                             temporal_limit: StrictInt | None = None, structural_limit: StrictInt | None = None,
                             drop_properties: list[str] | None = None,
                             drop_alloy_properties: list[str] | None = None, sign: bool = False,
                             ctx: Context = None) -> dict:
        """Snapshot a repo revision into the golden store: every modelled slice's canonical hash plus
        every accepted property, each re-checked at ``ref``. Properties are TLA "Spec:Cfg" or Alloy
        "Model:Check"; a passed one must already be accepted through golden_review, or nothing is
        written. A property leaves only when named in ``drop_properties`` / ``drop_alloy_properties``
        (files gone at ``ref`` are refused until dropped); drops need the person's yes by elicitation
        (no elicitation: refused, question open; their no: kept). Drops are logged; per-domain limits
        cap holdings. An approval over a property that newly fails versus the store needs the person's
        yes the same way, quoting each cleared claim (no elicitation: refused, question open; their no:
        refused); cleared verdicts are logged. With a registry the approval names who decided; ``sign`` signs it
        (DEIXON_DRIVER_KEY names the key file). It records and returns the derivation input it read
        (``derivation``: the digest of the exported archive's members, the engine digest, the interpreter
        and the language); a set that came back different under that same input is refused for a language
        whose record is complete for that derivation's inputs (Python), unless the person accepts exactly
        the ids it listed, asked here and bound to their fingerprint; for a language whose record is not
        (Java, Go, Node) it is written and noted, in ``moved_noted`` and on every later run."""
        from ..guard.jit import (ClearedItemsRefused, MovedSetRefused, alloy_claims, approve as _approve,
                                    property_claims)

        def pairs(xs):
            return [tuple(x.split(":", 1)) for x in (xs or [])]
        from ..driver.decisions import require_golden_backed
        try:
            require_golden_backed(repo, store)
        except Refusal as exc:
            return {"refused": "DriverRefused", "reason": str(exc)}
        drops = [(s, c, "tla") for s, c in pairs(drop_properties)] + \
                [(s, c, "alloy") for s, c in pairs(drop_alloy_properties)]
        decided = None
        if drops:
            sd = state_dir(Path(repo) / pkg)
            shown = []
            for s, c, lang in drops:
                try:
                    claims = (property_claims(sd / s, sd / c) if lang == "tla" else alloy_claims(sd / s, c))
                    text = "; ".join(cl["claim"] or cl["name"] for cl in claims) or "(no claim found)"
                except (OSError, ValueError):
                    text = "(its files are gone)"
                shown.append(f"{s}:{c}: {text}")
            about = {"store": str(store), "drops": [f"{s}:{c}:{lang}" for s, c, lang in drops]}
            question = ("Stop the commit guard checking these accepted properties? " + " | ".join(shown))
            why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
            if why:
                _ask_record(repo, "golden-drop", about, question, "refused", why)
                return {"refused": "DropNeedsThePerson", "reason": f"dropping a guard property needs the person's "
                        f"yes, and they cannot be asked: {why}", "recorded_as_open": True}
            _ask_record(repo, "golden-drop", about, question)
            result = await elicit_text(ctx, question, YesNoAnswer)
            if result.action == "discuss":
                return {"status": "kept", "reason": result.reason,
                        **_paused_for_discussion(repo, "golden-drop", about, question, result,
                                                 "golden_approve")}
            if result.action != "accept":
                _ask_record(repo, "golden-drop", about, question, "declined", result.reason)
                return {"status": "kept", "reason": result.reason}
            if not result.data.yes:
                sp = Path(store)
                data = json.loads(sp.read_text()) if sp.exists() else {}
                data["kept_by_person"] = list(data.get("kept_by_person") or []) + about["drops"]
                sp.write_text(json.dumps(data, indent=1) + "\n")
                return {"status": "kept", "reason": "the person said no"}
            decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        signer = None
        if sign:
            from ..driver.identity import load_signing_key
            try:
                signer = load_signing_key()
            except Refusal as exc:
                return _refusal(exc)
        try:
            d = _approve(repo, ref, pkg, Path(store), pairs(properties), pairs(alloy_properties),
                         temporal_limit, structural_limit, pairs(drop_properties),
                         pairs(drop_alloy_properties), drop_decided_by=decided, signer=signer)
        except MovedSetRefused as e:
            asked = e.fp
            yes, stopped = await _moved_set_yes(repo, store, pkg, e, ctx)
            if stopped is not None:
                return stopped
            try:                          # the person's yes, bound to the ids they were shown
                d = _approve(repo, ref, pkg, Path(store), pairs(properties), pairs(alloy_properties),
                             temporal_limit, structural_limit, pairs(drop_properties),
                             pairs(drop_alloy_properties), drop_decided_by=decided, signer=signer,
                             moved_set_decided_by={**yes, "moved_fp": asked})
            except MovedSetRefused as again:      # the ids moved since the question: one question per call
                return _moved_set_changed(asked, again)
            except ClearedItemsRefused as ce:     # the moved set stood, but a verdict newly failed: ask that too
                casked = ce.fp
                cyes, cstopped = await _cleared_yes(repo, store, pkg, ce, ctx)
                if cstopped is not None:
                    return cstopped
                try:                  # both yeses, each bound to what its question showed
                    d = _approve(repo, ref, pkg, Path(store), pairs(properties), pairs(alloy_properties),
                                 temporal_limit, structural_limit, pairs(drop_properties),
                                 pairs(drop_alloy_properties), drop_decided_by=decided, signer=signer,
                                 moved_set_decided_by={**yes, "moved_fp": asked},
                                 cleared_decided_by={**cyes, "cleared_fp": casked})
                except MovedSetRefused as once_more:
                    return _moved_set_changed(asked, once_more)
                except ClearedItemsRefused as once_more:
                    return _cleared_set_changed(casked, once_more)
                except ValueError as once_more:
                    return {"refused": "ApproveRefused", "reason": str(once_more)}
            except ValueError as again:
                return {"refused": "ApproveRefused", "reason": str(again)}
        except ClearedItemsRefused as e:
            asked = e.fp
            yes, stopped = await _cleared_yes(repo, store, pkg, e, ctx)
            if stopped is not None:
                return stopped
            try:                          # the person's yes, bound to the verdicts they were shown
                d = _approve(repo, ref, pkg, Path(store), pairs(properties), pairs(alloy_properties),
                             temporal_limit, structural_limit, pairs(drop_properties),
                             pairs(drop_alloy_properties), drop_decided_by=decided, signer=signer,
                             cleared_decided_by={**yes, "cleared_fp": asked})
            except ClearedItemsRefused as again:  # the verdicts moved since the question: one question per call
                return _cleared_set_changed(asked, again)
            except ValueError as again:
                return {"refused": "ApproveRefused", "reason": str(again)}
        except ValueError as e:
            return {"refused": "ApproveRefused", "reason": str(e)}
        except Refusal as exc:
            # Here, not for the floor: ``_refusal`` closes the call's run, and the run dir it names belongs
            # in this body. The tool's floor (``that_refuses``) sits *outside* ``_needs_run``, which has
            # already closed the run and reset the binding by the time an exception reaches it -- so the
            # floor's ``_refusal`` finds no run to close and answers the reason alone, dropping the
            # ``run_dir``/``run_dir_kept`` a store or a pointer nothing can read must still name.
            return _refusal(exc)
        return {"slices": len(d["slices"]), "ref": d["ref"], "derivation": d.get("derivation"),
                "properties": d["properties"], "limits": d.get("limits", {}),
                **({"dropped": d["dropped"]} if d.get("dropped") else {}),
                **({"accepted_moved": d["accepted_moved"]} if d.get("accepted_moved") else {}),
                **({"moved_noted": d["moved_noted"]} if d.get("moved_noted") else {})}

    @server.tool()
    @_needs_run("repo")
    def golden_run(repo: str, pkg: str, store: str, base: str, head: str = "HEAD",
                   gate: bool = False) -> dict:
        """The just-in-time change guard over base..head: regenerates modelled slices on both
        revisions, diffs them canonically, re-checks every golden property, and renders the
        ranked report (BLOCKING/WARN/FYI; silent when nothing modelled changed). With
        ``gate``, a property that held at approval and confirms a defect now blocks.
        Unchanged work is skipped: when nothing under ``pkg`` changed, no slice is re-derived
        (``stats.rederived`` false); a property whose inputs are those it was approved on reuses
        its approval verdict (``stats.properties_reused``). A TLA property's inputs include every
        Python file in the repository, because its confirmation indexes the whole tree. The store's
        derivation input is reported in ``stats.derivation``; a store that records none (approved
        before this engine recorded one) is not checked, and the report says so in one line rather
        than reading as a check. A set a person accepted over a moved one is printed every run
        (``ACCEPTED OVER A MOVED SET``), as is a moved set written for a language whose record cannot
        vouch for its runtime (``NOTED A MOVED SET``). This run is the guard, and the guard is
        advisory: BLOCKING is the guard's word. The review's refusal (``review_diff``/``review_commits``)
        is that same rule narrowed to a clean base — an approved property that held and now confirms a
        defect, the base being clean — so a person reading a break in a change they are reviewing reads
        it in the review, not here. The narrowing is what says *this change* did it: the guard marks a
        break it finds, the review refuses only one it can place in the change, and reports a break
        already in the base as a warning."""
        from ..guard.jit import run as _run
        from ..driver.decisions import require_golden_backed
        try:
            require_golden_backed(repo, store)
        except Refusal as exc:
            return {"refused": "DriverRefused", "reason": str(exc)}
        try:
            code, report, stats = _run(repo, base, head, pkg, Path(store), gate=gate)
        except Refusal as exc:                 # a repository or revision git cannot export: the refusal
            return _refusal(exc)
        return {"exit": code, "report": report, "stats": stats}

    @server.tool()
    @_needs_run("repo")
    def propose_contracts(repo: str, pkg: str, proposals: list[dict] | None = None) -> dict:
        """Propose contract properties for the golden store: list the stated contract claims readable
        at ``<repo>/<pkg>`` (docstring thread-safety claims, stated preconditions, stated contracts)
        and check each authored candidate in ``proposals`` (``spec``/``cfg``/``name`` in
        ``<pkg>/.deixon/``, with its English claim comment above the definition) against the checker.
        ``offerable`` holds only candidates that held in a bounded run and a mutant refuted -- so each
        can fail; a falsified candidate is dropped (a finding about the proposal, not a filed finding),
        an unrefuted or claim-less one is not offered. Returns ``golden_review_properties`` for
        ``golden_review``; nothing joins the store here -- the person's accept there is the only intake."""
        from ..survey.contract_proposals import propose_contracts as _propose
        try:
            return _propose(repo, pkg, proposals or [])
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def sim_compact(root: str) -> dict:
        """Fold the SIM log's superseded lines into its archive: the live entries stay, folded lines move
        verbatim to ``sim-log.archive.jsonl``, and a digest line in the live file records the move (how many,
        their checksum, when). Returns ``before_bytes``, ``after_bytes``, ``folded`` and ``live``; a second run
        folds nothing. It holds the lock every SIM-log writer holds, so an append made meanwhile waits and lands
        after the rewrite rather than being erased by it. Refuses a log line it cannot read, and a log whose
        digests count folded lines the archive no longer holds."""
        from ..guard.jit import sim_compact as _compact
        try:
            return _compact(root)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def tla_check(module: str, cfg: str, profile: str = "none", neighbours: dict | None = None) -> dict:
        """Lint, model-check and falsify a TLA+ module. Returns a verdict that names its bounds (with TLC's
        counterexample under ``trace`` when a property is violated or the model deadlocks), or a refusal.
        ``warnings`` lists what a lint downgraded (a dead action in a cfg marked ``\\* @control <reason>``).
        The verdict carries ``placeholders`` (actions still FALSE) and refuses nothing on it.
        Steps are located by ``@at <file>: <fragment> [within <Class.method>] [occurrence N]``
        tags on the actions (model-slice skill, section 5) or ``<Spec>.points.json`` beside the
        spec; the lint refuses an ``@at`` that does not name exactly one line. ``within`` limits
        the search to one function or method (``Transport.run``); ``occurrence N`` picks the N-th
        matching line."""
        try:
            module, cfg = _paths(None, None, None, module, cfg)
            v, run = check_tla(module, cfg, profile=profile, neighbours=neighbours or {})
        except Refusal as exc:
            return _refusal(exc)
        return _with_warnings(_with_trace(_verdict(v), v, run, module), run, module, cfg)

    @server.tool()
    def alloy_check(model: str, mode: str = "requirements", profile: str = "none",
                    neighbours: dict | None = None) -> dict:
        """Lint, solve and falsify an Alloy model. ``mode`` is "requirements" (a model from a requirements document) or
        "code" (a model of code: every fact must cite its enforcing source with @code). An unsatisfiable witness comes back with its core. A violated check
        comes back with its counterexample (``counterexample[<check>]``: ``lines`` to read, and the raw ``instance``)."""
        try:
            model, _ = _paths(None, None, None, model, None, ".als")
            v, cmds = check_alloy(model, profile=profile, neighbours=neighbours or {}, mode=mode)
            out = _verdict(v)
            from ..checker.alloy import render_instance
            cex = {c.label: {"lines": render_instance(c.instance), "instance": c.instance}
                   for c in cmds if c.counterexample}        # what broke each violated check
            if cex:
                out["counterexample"] = cex
            return out
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    def analyse_requirements(model: str, requirements: str) -> dict:
        """Requirements-mode analysis of an Alloy model against its requirements document: contradictions,
        'is this allowed?' situations, rules that can never apply, uncovered and vacuous requirements."""
        try:
            model, _ = _paths(None, None, None, model, None, ".als")
            report = analyse_alloy(model, requirements)
        except Refusal as exc:                       # a model Alloy refuses to parse is a refusal, not a crash
            return _refusal(exc)
        return {"findings": [asdict(f) for f in report.findings], "coverage": report.coverage,
                "falsified": sorted(report.alloy_falsified)}

    @server.tool()
    @_needs_run()
    async def ask_user(root: str, kind: str, question: str, requirement_ids: list[str],
                       scenario: list[str] | None = None, details: str | None = None,
                       choices: list[str] | None = None, ctx: Context = None) -> dict:
        """Ask the person a question and record their answer. The answer is collected by MCP
        elicitation from the person directly, or from a verified driver envelope's free answers (bot teams);
        this tool takes no answer from the agent.
        ``question`` is the one question, shown first; ``details`` the background under it; ``choices`` the
        possible answers when there is a small set, listed numbered in the form's text, to be typed or copied
        (a plain text field, which every client that shows forms shows). A typed choice or its number is
        recorded as that choice; any other answer comes back with ``needs_follow_up``: confirm what it means,
        showing the exact edit, before editing anything. A question-shaped answer ('what?') pauses for
        discussion instead of recording: the question stays open."""
        if kind not in QUESTION_KINDS + ("custom",):
            return {"refused": "AnswerRefused", "reason": f"unknown question kind {kind!r}"}
        try:
            check_question_text(question, details or "", scenario, choices)    # the person's words only
        except QuestionRefused as exc:
            return {"refused": "QuestionRefused", "reason": str(exc)}
        log = QuestionLog(root)
        q = log.ask(kind, question, requirement_ids, scenario, details or "", choices)
        if q.status == "answered":
            return {"id": q.id, "status": "answered", "answer": q.answer}
        from ..driver import DriverRefused
        try:
            dq = _record_driver_free_answer(root, log, q)
        except DriverRefused as exc:
            return {"refused": "DriverRefused", "reason": str(exc)}
        if dq is not None:
            out = {"id": dq.id, "status": "answered", "answer": dq.answer, "via": "driver-envelope"}
            if dq.choices and dq.answer not in dq.choices:
                out["needs_follow_up"] = ("the answer does not name exactly one of the offered choices: confirm "
                                          "what it means with a follow-up question that shows the exact edit, "
                                          "before editing anything")
            return out
        fq = headless_answer("ask_user", {"root": root, "kind": kind, "question": question,
                                         "requirement_ids": requirement_ids, "scenario": scenario,
                                         "details": details or "", "choices": choices},
                             elicitable=_elicitation_ready(ctx) is None)
        if fq is not None:
            return fq
        from ..driver.backing import pinned
        if pinned() is not None:
            return {"id": q.id, "status": "open", "reason": _elicitation_ready(ctx)}
        why = _elicitation_blocked(ctx, "this client does not support MCP elicitation, so the question cannot "
                                            "reach the person; it stays open (no fallback)",
                                   "so the question cannot reach the person; it stays open (no fallback)")
        if why is not None:
            return {"id": q.id, "status": "open", "reason": why}
        message = question_form(q.text, q.details, q.scenario, q.choices)
        try:
            result = await send_form(ctx, message, Answer)              # checked by check_question_text
        except QuestionRefused as exc:
            return {"refused": "QuestionRefused", "reason": str(exc)}
        if result.action != "accept":
            return {"id": q.id, "status": "open", "reason": f"the person chose to {result.action}"}
        info = getattr(ctx.session.client_params, "client_info", None)
        typed = result.data.answer
        if _asks_help(typed, anchored=True):
            return {"id": q.id, "status": "open", "reason": DISCUSS_REASON,
                    **_paused_for_discussion(root, None, {"question": q.id}, question, result,
                                             "ask_user")}
        picked = match_choice(typed, q.choices) if q.choices else None
        follow_up = bool(q.choices) and picked is None
        q = log.record_answer(q.id, picked or typed, via="elicitation",
                              elicitation={"action": result.action, "request_id": str(ctx.request_id),
                                           **({"typed": typed} if q.choices else {}),
                                           "client": getattr(info, "name", None),
                                           "client_version": getattr(info, "version", None), "at": time.time()})
        out = {"id": q.id, "status": "answered", "answer": q.answer}
        if follow_up:
            out["needs_follow_up"] = ("the answer does not name exactly one of the offered choices: confirm what it "
                                      "means with a follow-up question that shows the exact edit, before editing "
                                      "anything")
        return out

    @server.tool()
    @_needs_run()
    def integration_status(root: str, peer_tools: list[str] | None = None) -> dict:
        """Detect optional complementary integrations: SDD spec directories in the repo (Spec Kit,
        Kiro, OpenSpec), Petra's solver tools in the calling agent's tool list, the Elephant-Goldfish Model
        (its files, or egm-* skills among the names you pass in ``peer_tools``), and Lean packages (their
        modules). Reports what is found, the recorded choices, and what is owed an offer (each offered once,
        recorded in .deixon/integrations.yaml). Detection runs every session; offers never repeat."""
        from ..integrations.record import detect
        try:
            return detect(root, peer_tools)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def set_integration(root: str, name: str, enabled: bool, options: dict | None = None) -> dict:
        """Record the person's choice for an optional integration (``sdd``, ``petra``, ``egm``,
        ``fresh-readers``, ``thread``, ``lean``), and that the offer was made. ``egm`` takes ``options``
        ``{"upstream": bool, "downstream": bool}``, the person's answer to each. ``thread`` and ``lean`` are never
        auto-read: their readers refuse until this records the yes. Refused for unknown integrations or options."""
        from ..integrations.record import set_choice
        try:
            return set_choice(root, name, enabled, options)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def read_egm_source(root: str, path: str | None = None) -> dict:
        """EGM upstream: read the Elephant-Goldfish Model's design docs (or one, ``path``) as requirements input,
        each section labelled what / how / unsure. Number only the 'what'. Records the files' hashes, so
        ``integration_status`` reports drift. Refused unless the person chose EGM upstream."""
        from ..integrations.egm import read_egm_source as read
        try:
            return read(root, path)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def export_for_egm(root: str, requirements: str, model: str | None = None, scenarios: str | None = None,
                       out_dir: str | None = None) -> dict:
        """EGM downstream: write deixon-constraints.md into EGM's artifact directory for its reviewers: per
        requirement id, the spec elements carrying it and its accepted scenarios, the open questions and the bounds,
        naming (never copying) the requirements document. Refused unless the person chose EGM downstream."""
        from ..integrations.egm import export_for_egm as export
        try:
            return export(root, requirements, model, scenarios, out_dir)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def read_lean_source(root: str, path: str | None = None) -> dict:
        """Lean as requirements input: read a Lean package (or one relative ``.lean`` file or subdirectory via
        ``path``) through the existing Lean facts path, starting no toolchain. Returns grade, facts reader and
        limits first, then ``files``, ``omitted``, public theorem/lemma ``candidates`` (doc, statement, proof
        basis, ``@lean`` anchor), context rows, counts, the verbatim ``trust`` inventory and ``next``. Each file
        read is hash-recorded for drift. Refused until the person chose ``lean``; a bad or stale export refuses
        without falling back to text."""
        from ..integrations.lean import read_lean_source as read
        try:
            return read(root, path)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def reader_brief(root: str, kind: str, requirements: str, model: str | None = None,
                     items: list[dict] | None = None) -> dict:
        """After EGM's Goldfish: the whole prompt for a NEW subagent that never saw this conversation.
        ``formalize`` (needs ``model``): the reader writes Alloy facts over the model's vocabulary, for
        ``compare_readings``. ``restate``: it restates each requirement, for ``record_reading``. ``stories``
        (needs ``items`` [{id, text}]): it says what each drafted question or scenario describes. Keep the returned
        ``canary`` to yourself: a reading that copies it came from a forked context and is refused."""
        from ..refine.readings import brief
        try:
            return brief(root, kind, requirements, model, items)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def compare_readings(root: str, model: str, requirements: str, readings: list[str]) -> dict:
        """Alloy compares your model with each fresh reader's facts (and the readers with each other),
        requirement by requirement. A requirement whose readings allow different situations is ambiguous: each
        ``reading-differs`` finding carries the situation; ask it (ask_user, kind reading-differs)."""
        from ..refine.readings import compare_readings as compare
        try:
            model, _ = _paths(root, None, None, model, None, ".als")
            return compare(root, model, requirements, readings)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def record_reading(root: str, requirements: str, reading: dict | str) -> dict:
        """Record a fresh reader's ``restate`` or ``stories`` answer (its JSON). Returns the items it marked
        unclear, to ask (kind ``unclear`` or ``story-unclear``). Refused when it answers no brief, an earlier
        version of the document, copies the canary, or skips an id."""
        from ..refine.readings import record_reading as record
        try:
            return record(root, requirements, reading)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def run_fresh_readers(root: str, model: str, requirements: str, readers: StrictInt = 2,
                            formalize_variant: str = "carried-only") -> dict:
        """The engine runs the fresh readers. With an engine-run backend configured (a judge command in the
        server's environment — ``DEIXON_JUDGE_COMMAND``, e.g. ``claude -p`` (``DEIXON_READER_COMMAND`` still
        works as the readers' alias) — or the API chosen with ``judge_setup``), the engine runs every reader
        itself, each seeing only its brief, compares the formalize readings with your model, and records the
        restatement. Then only these readings count for the done-gates. Ask each finding as usual. Refused with
        no engine-run backend: then hand the briefs to fresh subagents (``reader_brief``).
        ``formalize_variant``: ``carried-only`` (default) shows readers only carried requirements' text;
        ``full`` shows the whole document. Each formalize answer is type-checked, repaired twice at most
        with Alloy's error, and stripped of unlisted ids with warnings; report ``warnings`` in passing."""
        from ..refine.readings import run_fresh_readers as run
        try:
            model, _ = _paths(root, None, None, model, None, ".als")
            return run(root, model, requirements, readers=readers, formalize_variant=formalize_variant)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def read_thread_source(root: str, path: str, proposal: str | None = None,
                            slice: str | dict | None = None, page: StrictInt | None = None) -> dict:
        """Read one markdown thread file as a ledger of citations: rows, one per message, each with the id, date,
        author, byte range, own-text length, the first own line verbatim, its slice ids, ``repeats`` and
        ``later_same_words``, and the sentences of its own text that match the one fixed ``rejected`` vocabulary. No
        row is a sentence this tool wrote: it quotes the source verbatim or counts it. ``proposal=<message id>``
        selects the message carrying the proposal and makes it the one region that is sliced; ``slice=<slice id>``
        reads one of those slices, and ``slice={"start": n, "end": m}`` reads a byte range of the file in
        ≤2,048-byte pieces with ``next_range``; ``page`` selects one page of the rows. Records the file's hash, so
        ``integration_status`` reports drift since, and ``changed`` says what the record held before this call.
        Refused until the person chose this reader (set_integration(name="thread"))."""
        from ..integrations.thread import read_thread_source as read
        try:
            return read(root, path, proposal=proposal, slice=slice,
                        page=1 if page is None else page)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def instruction_slices(root: str) -> dict:
        """Read one review-root as an instruction-code blend (an agentic AI system whose behaviour comes from
        instructions and code in any proportion): its measured composition percentage (instruction share 0..100,
        poles refused with a construct-scope note), boundary, quoted anchors, joined rows, refusals, census and
        model verdict. There is no correspondence between instructions and code to check; the reader never runs
        the user's code, tool or server."""
        from ..blend.composition import measure_composition
        from ..blend.report import instruction_slices as blend_slices
        try:
            measured = measure_composition(root)
            if measured["verdict"] == "REFUSED":
                return {"refused": "BlendRefused",
                        "reason": f"{Path(root)}: {measured['scope_note']}",
                        "composition": measured}
            return blend_slices(root)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def read_sdd_source(root: str, kind: str, proposals: bool = False) -> dict:
        """Read one SDD source (``spec-kit``, ``kiro``, ``openspec``) into labeled markdown text for
        numbering into requirements. Number the ``files`` (truth) only. Openspec ``changes/`` files
        read solely with ``proposals=True``, land in ``proposals`` marked ``(proposal)`` in the text,
        and are never numbered; ``changes/archive/`` never reads. Duplicate FR ids across files are
        renumbered with the source map in ``renumbered``. Spec-kit and kiro files sort into ``roles``:
        number ``what`` files only, never ``how`` files; ``constraints`` files are system context for
        the NFR/C slot. Signals extract into ``open_questions`` (``[NEEDS CLARIFICATION]`` markers),
        ``scenarios`` (Given/When/Then, EARS ``WHEN/THEN`` and OpenSpec ``Scenario:`` blocks, each with
        its form) and ``nfr`` (``SC-###`` lines): ask the first, model each scenario as a ``@req``-tagged
        action for the existing scenario acceptance, carry the last into the NFR pass.
        Every file read is hash-recorded; ``integration_status`` reports drift since.
        Refused when the marker directory holds no specs."""
        from ..integrations.sdd import read_kind
        try:
            return read_kind(root, kind, proposals=proposals).asdict()
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    async def begin_run(root: str, fresh: bool = False, ctx: Context = None) -> dict:
        """Start a run by asking the person what they are doing here. Asked once per project: with a
        run already active the state is reported instead (``fresh`` starts over). A folder with code
        offers a new capability, specifying a new feature, a bug fix, a first use on existing code,
        or reviewing a change; only an empty folder offers a new system. The answer
        routes to the skill and flow that carry it; specs stay behind the scenes throughout, with the
        English acceptance scenarios as the contract the person reads. Every reply carries
        ``answers_file`` (why a present file does not count, with the recovery action) when one does
        not count. With ``fresh=true`` and a recorded freeze the file no longer matches, the person is
        asked to re-freeze it as it is now: their yes replaces the record, anything else keeps it."""
        from ..refine.frozen import freeze
        # the answers file the run begins with (recorded once). Before the returning check: a person's file
        # placed before the run makes run_state non-empty, which would skip the freeze
        freeze(root)
        if not fresh:
            state = run_state(root)
            if state is not None:
                return {"status": "returning", **state,
                        "hint": "a run is already active here; call begin_run with fresh=true to start over",
                        **_answers_file_warn(root)}
        extra: dict = {}
        if fresh:
            halt, extra = await _refreeze_note(root, ctx)
            if halt is not None:
                return {**halt, **_answers_file_warn(root)}
        loud = _answers_file_warn(root)
        clear_stateless(root)   # a real run supersedes one-shot use
        code = has_code(root)
        question, details, choices, goals = entry_prompt(code)
        try:
            check_question_text(question, details, None, list(choices))
        except QuestionRefused as exc:
            return {"refused": "QuestionRefused", "reason": str(exc), **extra, **loud}
        log = QuestionLog(root)
        q = log.ask("begin", question, [], None, details, list(choices))
        if q.status == "open":
            from ..driver import DriverRefused
            try:
                dq = _record_driver_free_answer(root, log, q)
            except DriverRefused as exc:
                return {"refused": "DriverRefused", "reason": str(exc), **extra, **loud}
            if dq is not None:
                q = dq
        if q.status == "answered":
            picked = match_choice(q.answer, list(choices))
            if picked is None:
                return {"id": q.id, "status": "answered", "answer": q.answer,
                        "needs_follow_up": "the recorded answer names no offered choice: confirm what it means "
                                           "before routing anywhere", **extra, **loud}
            route = route_for(goals[list(choices).index(picked)])
            record_entry(root, route["goal"], route["entry"], route["skill"])
            return {"id": q.id, "status": "started", **route, **extra, **loud}
        from ..driver.backing import pinned
        if pinned() is not None:                # the driver answers; the agent must not pick for it
            return {"id": q.id, "status": "open", "question": question, "details": details,
                    "choices": list(choices), "reason": _elicitation_ready(ctx) + "; do not pick a goal yourself",
                    **extra, **loud}
        why = _elicitation_blocked(ctx, "this client does not support MCP elicitation: ask the question yourself, "
                                            "in these words, and carry on down the goal the person picks (it stays open)",
                                   "ask the question yourself, in these words, and carry on down the goal the person "
                                   "picks (it stays open)")
        if why is not None:
            return {"id": q.id, "status": "open", "question": question, "details": details,
                    "choices": list(choices), "reason": why, **extra, **loud}
        message = question_form(q.text, q.details, q.scenario, q.choices)
        try:
            result = await send_form(ctx, message, Answer)
        except QuestionRefused as exc:
            return {"refused": "QuestionRefused", "reason": str(exc), **extra, **loud}
        if result.action != "accept":
            return {"id": q.id, "status": "open", "reason": f"the person chose to {result.action}",
                    **extra, **loud}
        info = getattr(ctx.session.client_params, "client_info", None)
        typed = result.data.answer
        picked = match_choice(typed, q.choices) if q.choices else None
        q = log.record_answer(q.id, picked or typed, via="elicitation",
                              elicitation={"action": result.action, "request_id": str(ctx.request_id),
                                           "typed": typed, "client": getattr(info, "name", None),
                                           "client_version": getattr(info, "version", None), "at": time.time()})
        if picked is None:
            return {"id": q.id, "status": "answered", "answer": q.answer,
                    "needs_follow_up": "the answer names no offered choice: confirm what it means with a "
                                       "follow-up, before routing anywhere", **extra, **loud}
        route = route_for(goals[q.choices.index(picked)])
        record_entry(root, route["goal"], route["entry"], route["skill"])
        return {"id": q.id, "status": "started", **route, **extra, **loud}

    @server.tool()
    @_needs_run()
    def tutorial_spec(root: str, module: str | None = None, cfg: str | None = None,
                      model: str | None = None, slice: str | None = None,
                      requirements: str | None = None, side_by_side: bool = False) -> dict:
        """Walk a person through a spec they never learned to read: why its slice was chosen, the
        goal in the properties' claim words, a tour of the blocks, and how each variable and step
        maps to code. Name either ``module`` (+``cfg``) for TLA+ or ``model`` for Alloy. ``slice``
        names a brief to explain (else the matching brief is found); ``requirements`` names the
        doc whose lines the spec's @req tags quote. ``side_by_side`` pairs spec/code excerpts;
        without it the walkthrough ends in that offer."""
        from ..tutorial import tutorial_alloy, tutorial_tla
        if bool(module) == bool(model):
            return _refusal(Refusal("name either module (+cfg) for a TLA+ walkthrough or model for an "
                                    "Alloy one, not both and not neither"))
        try:
            if model is not None:
                return tutorial_alloy(root, model, slice=slice, requirements=requirements,
                                      side_by_side=side_by_side)
            from ..tla.cfg import load_cfg
            c = None
            if cfg is not None:
                cp = Path(cfg)
                c = load_cfg(cp if cp.is_absolute() else Path(root) / cp)
            return tutorial_tla(root, module, c, slice=slice, requirements=requirements,
                                side_by_side=side_by_side)
        except Refusal as exc:
            return _refusal(exc)

    # ---------------------------------------------------------------- deixon TLA+

    @server.tool()
    @_needs_run()
    def analyse_behaviour(module: str, cfg: str, requirements: str, root: str | None = None) -> dict:
        """deixon on the TLA+ spec of a requirements document: states that can get stuck, requests
        that may never be served, requirements that interact badly — each with its story — and which
        requirements are carried by a property shown able to fail.
        ``unknown-input``: a step tagged ``@input name: words`` depends on an outside outcome; the finding
        gives the exact question, choices and requirement ids to pass to ``ask_user`` (kind ``unknown-input``),
        unchanged: the answer is found by that text. ``root`` is where the answers are (without it, every input is
        asked). An answer of Stop or Wait needs a Next step tagged ``@unknown name`` (with ``@req``) that fires.
        ``inputs-undeclared`` (step 3): no step is tagged ``@input`` and Next does not say ``@inputs none:
        <why>``; tag each step that depends on something outside the system, or declare none. ``inputs-confirm``
        (step 4): the person has not confirmed that claim; ask the exact ``ask_user`` call it gives, unchanged, or
        act on their answer. ``inputs`` reports what the spec says (each input and its question, or the "none" and
        its why) and ``confirmed``, the person's answer to the claim."""
        from ..refine.behaviour import analyse_tla
        from ..refine.requirements import load_requirements
        try:
            module, cfg = _paths(None, None, None, module, cfg)
            reqs = load_requirements(requirements)
            r = analyse_tla(module, cfg, reqs, root=root)
        except Refusal as exc:
            return _refusal(exc)
        if root:                                  # the requirements the person may be asked about are seen
            from ..refine.ledger import seen
            seen(root, requirements, reqs)
        return {"findings": [asdict(f) for f in r.findings], "coverage": r.coverage,
                "falsifiable": r.falsifiable, "unrefuted": r.unrefuted, "inputs": r.inputs}

    @server.tool()
    def export_acceptance_scenarios(module: str, cfg: str, out_dir: str) -> dict:
        """Write scenarios.feature and scenarios.json: one given/when/then scenario per
        requirement-carrying action, labelled with its requirement IDs."""
        from ..refine.scenarios import export_scenarios, feature_text, scenarios_json
        try:
            module, cfg = _paths(None, None, None, module, cfg)
            sc = export_scenarios(module, cfg)
        except Refusal as exc:
            return _refusal(exc)
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        name = Path(module).stem
        (out / "scenarios.feature").write_text(feature_text(name, sc))
        (out / "scenarios.json").write_text(scenarios_json(sc))
        return {"scenarios": [s.id for s in sc], "feature": str(out / "scenarios.feature")}

    @server.tool()
    @_needs_run()
    def export_handoff(root: str, requirements: str, module: str, cfg: str,
                       out_dir: str | None = None, alloy_model: str | None = None) -> dict:
        """Write the hand-off package for a coding agent: the refined requirements,
        the acceptance scenarios and an engine-written prompt, under .deixon/handoff/<name>/
        (or out_dir). Specs-R itself is left out on purpose. Refused while the requirements
        are not done. Marks specs-R active for the drift check. ``alloy_model`` credits
        requirements its Alloy asserts show able to fail, and is recorded for the carry into specs-I."""
        from ..workflow.handoff import export_handoff as _export
        try:
            module_p, cfg_p = _paths(root, None, None, module, cfg)
            req = Path(requirements)
            if not req.is_absolute():
                req = Path(root) / req
            am = None
            if alloy_model:
                am = Path(alloy_model)
                if not am.is_absolute():
                    am = Path(root) / am
            return _export(root, req, module_p, cfg_p, out_dir, am)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def check_binding(root: str, module: str, cfg: str, alloy_model: str | None = None) -> dict:
        """Check specs-R's @code/@at binding against the code: bound and unbound
        actions, per-action coverage and unbound code. Refuses on any tag that does not
        resolve. Several @at tags per action are allowed (a read step and a write step
        located apart)."""
        from ..workflow.binding import check_binding as _check
        try:
            module_p, cfg_p = _paths(root, None, None, module, cfg)
            am = None
            if alloy_model is not None:
                am, _ = _paths(root, None, None, alloy_model, None, ".als")
            return _check(root, module_p, cfg_p, am)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def drift_check(root: str, module: str, cfg: str, service: str | None = None,
                    profile: str | None = None, alloy_model: str | None = None) -> dict:
        """Check the code against a bound specs-R for drift: guard, write
        and atomicity candidates per bound action, not-implemented candidates for unbound
        actions, and the unbound code, which goes through code mode. Refuses on an unresolvable binding.
        Checks are per action; cross-action interleavings belong to the carry check and code mode.
        ``alloy_model`` (or the hand-off record's when omitted) resolves Alloy @code and
        surfaces unbound Alloy elements; structural satisfaction is not checked."""
        from ..workflow.drift import drift_check as _drift
        try:
            module_p, cfg_p = _paths(root, None, None, module, cfg)
            am = _paths(root, None, None, alloy_model, None, ".als")[0] if alloy_model else None
            return _drift(root, module_p, cfg_p, service, profile, am)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def split_skeleton(root: str, module: str, cfg: str, action: str) -> dict:
        """Write the mechanical split of one splittable specs-R action: its
        read and write steps over two threads with a per-thread pc and read temps. The
        agent completes it as in model-slice. Refuses without an atomicity candidate from drift_check."""
        from ..workflow.split import split_skeleton as _split
        try:
            module_p, cfg_p = _paths(root, None, None, module, cfg)
            return _split(root, module_p, cfg_p, action)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def check_split(root: str, module: str, cfg: str, split_module: str,
                    service: str | None = None, profile: str | None = None) -> dict:
        """Run specs-R's safety properties against a split (split_skeleton's). A violation
        is statically confirmed against the code and returns a drift with a NOT EXECUTED
        test outline; a split no property observes is recorded harmless with its bounds.
        Liveness properties are reported not checked, never judged."""
        from ..workflow.split import check_split as _check
        try:
            module_p, cfg_p = _paths(root, None, None, module, cfg)
            sm, _ = _paths(root, None, None, split_module, None)
            return _check(root, module_p, cfg_p, sm, service=service, profile=profile)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def check_grounding(root: str, feature: str, module: str, cfg: str,
                        store: str | None = None, requirements: str | None = None,
                        intent: str | None = None) -> dict:
        """Verify a feature's grounding: every ``@grounded`` target
        names a published interface operation or an accepted golden property, the
        feature instances its interfaces instead of re-stating them, and named
        golden properties are re-checked with the feature composed. Requirements
        prose may carry ``@grounded`` markers too (``requirements``); interfaces
        resolve published-first with the feature home as fallback; unlisted
        goldens are additionally verified automatically; partial coverage is
        disclosed per target. ``intent`` (the change-intent record) grounds each
        feature item's ``property`` binding against the delta requirement model's
        ``@req`` properties (piece b), refusing an item whose property names
        nothing there."""
        from ..workflow.grounding import check_grounding as _ground
        try:
            return _ground(root, feature, module, cfg, store=store, requirements=requirements,
                           intent=intent)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def property_fails_on_golden(root: str, bundle: str, module: str, cfg: str,
                                 service: str | None = None,
                                 profile: str | None = None,
                                 kind: str = "bugfix") -> dict:
        """The intent-property gate (a change with stated intent): for a bug-fix item run the property
        on the golden specs-I and, when it fails, statically confirm the counterexample against the code
        (fails-before/holds-after across the fix); for a feature item run it at head and report whether it
        holds (``holds``), with ``witness`` left for the agent's own run/falsifiable assert to supply — a
        hold with no witness is not a witness, so the binding reads BLOCK until one is recorded."""
        from ..workflow.bugfix import feature_property as _feature
        from ..workflow.bugfix import property_fails as _gate
        if kind == "feature":
            return _feature(check=lambda: module_check(root, bundle, module, cfg, service, profile))
        if kind != "bugfix":
            return {"refused": "Refusal",
                    "reason": f"kind must be 'bugfix' or 'feature', got {kind!r}"}
        return _gate(check=lambda: module_check(root, bundle, module, cfg, service, profile),
                     confirm=lambda: confirm_counterexample(root, bundle, module, cfg, service,
                                                            profile))

    @server.tool()
    @_needs_run()
    def recover_requirements(root: str) -> dict:
        """Draft numbered requirement stubs from confirmed code-mode properties
        (adopting an existing system): each ``bug`` / ``deterministic defect`` finding
        becomes an R-numbered stub for the person to accept and word. Persists
        the record (stable ids, dispositions) under workflow/recovered.json."""
        from ..workflow.recover import recover_requirements as _recover
        try:
            return _recover(root)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def accept_recovered(root: str, stub: str, wording: str, ctx: Context = None) -> dict:
        """Accept one recovered requirement stub, worded in the person's words:
        elicitation only. Without their yes nothing is written, and the question stays open."""
        from ..workflow.recover import StubRefused, accept_recovered as _accept, stub_info
        try:
            info = stub_info(root, stub)
        except StubRefused as exc:
            return _refusal(exc)
        if not str(wording).strip():
            return {"refused": "StubRefused",
                    "reason": "accepting a stub needs its wording: the requirement in the person's words"}
        question = (f"Accept {info['id']} as a requirement, worded: {wording} "
                    f"(recovered: {info['sentence']})?")
        about = {"stub": info["id"], "wording": wording}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "accept-stub", about, question, "refused", why)
            return {"refused": "StubNeedsThePerson",
                    "reason": f"accepting a stub needs the person's yes, and they cannot be asked: {why}",
                    "recorded_as_open": True}
        _ask_record(root, "accept-stub", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not-accepted", "reason": result.reason,
                    **_paused_for_discussion(root, "accept-stub", about, question, result, "accept_recovered")}
        if result.action != "accept":
            _ask_record(root, "accept-stub", about, question, "declined", result.reason)
            return {"status": "not-accepted", "reason": result.reason}
        if not result.data.yes:
            return {"status": "not-accepted", "reason": "the person said no"}
        decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            rec = _accept(root, stub, wording, decided)
        except StubRefused as exc:
            return _refusal(exc)
        return {"status": "accepted", "stub": rec}

    @server.tool()
    @_needs_run()
    async def drop_recovered(root: str, stub: str, reason: str, ctx: Context = None) -> dict:
        """Drop one recovered requirement stub with its reason: elicitation only.
        A dropped stub needs no guarding property. Without their yes nothing is
        written, and the question stays open."""
        from ..workflow.recover import StubRefused, drop_recovered as _drop, stub_info
        try:
            info = stub_info(root, stub)
        except StubRefused as exc:
            return _refusal(exc)
        if not str(reason).strip():
            return {"refused": "StubRefused",
                    "reason": "dropping a stub needs a reason: why this requirement stays out"}
        question = f"Drop {info['id']} ({info['sentence']})? {reason}"
        about = {"stub": info["id"], "reason": reason}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "drop-stub", about, question, "refused", why)
            return {"refused": "StubNeedsThePerson",
                    "reason": f"dropping a stub needs the person's yes, and they cannot be asked: {why}",
                    "recorded_as_open": True}
        _ask_record(root, "drop-stub", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not-dropped", "reason": result.reason,
                    **_paused_for_discussion(root, "drop-stub", about, question, result, "drop_recovered")}
        if result.action != "accept":
            _ask_record(root, "drop-stub", about, question, "declined", result.reason)
            return {"status": "not-dropped", "reason": result.reason}
        if not result.data.yes:
            return {"status": "not-dropped", "reason": "the person said no"}
        decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            rec = _drop(root, stub, reason, decided)
        except StubRefused as exc:
            return _refusal(exc)
        return {"status": "dropped", "stub": rec}

    @server.tool()
    @_needs_run()
    def workflow_done(root: str, service: str | None = None,
                      profile: str | None = None) -> dict:
        """The done-gate over the active specs-R: blocking drifts,
        uncertain candidates, unanswered drift questions and removed requirements.
        Re-runs the drift check, so a fix clears its drift on re-run."""
        from ..workflow.resolution import workflow_done as _done
        try:
            return _done(root, service, profile)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def carry_properties(root: str, specs_r_module: str, specs_r_cfg: str, specs_i_root: str,
                         alloy_model: str | None = None) -> dict:
        """List every @req property of specs-R with its carry status into specs-I:
        carried (holds and falsifiable), waived, failing, unrefuted (counts as not
        carried) or missing. Unknown @carried-from names are listed invalid."""
        from ..workflow.carry import carry_properties as _carry
        try:
            return _carry(root, specs_r_module, specs_r_cfg, specs_i_root, alloy_model)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def waive_property(root: str, property: str, reason: str, ctx: Context = None) -> dict:
        """Waive one @req property from carry-over: elicitation only. The
        person's yes records the waiver with its reason; without it nothing is written,
        and the question stays open."""
        from ..workflow.waivers import WaiverRefused, record_waiver, waivable
        try:
            info = waivable(root, property)
        except WaiverRefused as exc:
            return _refusal(exc)
        if not str(reason).strip():
            return {"refused": "WaiverRefused",
                    "reason": "a waiver needs a reason: why this property stays out"}
        question = (f"Leave {info['name']} ({', '.join(info['req'])}) out of the golden "
                    f"copy? {reason}")
        about = {"property": info["name"], "reason": reason}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            _ask_record(root, "waive-property", about, question, "refused", why)
            return {"refused": "WaiverNeedsThePerson",
                    "reason": f"a waiver needs the person's yes, and they cannot be asked: {why}",
                    "recorded_as_open": True}
        _ask_record(root, "waive-property", about, question)
        result = await elicit_text(ctx, question, YesNoAnswer)
        if result.action == "discuss":
            return {"status": "not-waived", "reason": result.reason,
                    **_paused_for_discussion(root, "waive-property", about, question, result, "waive_property")}
        if result.action != "accept":
            _ask_record(root, "waive-property", about, question, "declined", result.reason)
            return {"status": "not-waived", "reason": result.reason}
        if not result.data.yes:
            return {"status": "not-waived", "reason": "the person said no"}
        decided = {**_evidence(ctx, "accept"), "typed": result.typed}
        try:
            rec = record_waiver(root, property, reason, decided)
        except WaiverRefused as exc:
            return _refusal(exc)
        return {"status": "waived", "waiver": rec}

    @server.tool()
    @_needs_run()
    def archive_specs_r(root: str, entry: str) -> dict:
        """Archive specs-R after the golden approval: move the model files under
        .deixon/archive/<date>-<entry>/ and consume the active and approval records.
        The requirements document stays. Refused without a matching approval."""
        from ..workflow.archive import archive_specs_r as _archive
        try:
            return _archive(root, entry)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def accept_scenarios(root: str, module: str, cfg: str, ctx: Context = None) -> dict:
        """Show each scenario not yet accepted to the person and record their answer: by MCP
        elicitation, from the headless answers file's accepted scenarios (``{digest, quote}`` with
        the person's quoted words; since 2026-11-09, for sessions whose client has no
        elicitation channel), or from a verified driver envelope's (bot teams). A re-run files
        quotes added since onto already-accepted scenarios (``quoted_via_file``)."""
        from ..driver.envelope import driver_provenance, load_envelope
        from ..refine.scenarios import ScenarioLog, export_scenarios
        log = ScenarioLog(root)
        try:
            module, cfg = _paths(root, None, None, module, cfg)
            af = load_answers_file(root, frozen=False)     # scenario acceptance is audited, not frozen
            env = load_envelope(root)
        except Refusal as exc:
            return _refusal(exc)
        pending = log.unaccepted(export_scenarios(module, cfg))
        via_file, via_driver, quoted = [], [], []
        dfiled = {(d or "").strip() for d in ((env["payload"].get("scenarios") or {}).get("accepted", [])
                                              if env else [])}
        if af is not None or dfiled:
            filed = {}           # digest -> the person's quoted words, or None for a bare digest entry
            if af is not None:
                for e in (af.get("scenarios") or {}).get("accepted", []):
                    if isinstance(e, dict):
                        filed[e["digest"].strip()] = e["quote"]
                    else:
                        filed.setdefault(e.strip(), None)
            dprov = driver_provenance(root) if dfiled else None
            for s in pending:
                if s.digest() in dfiled:
                    log.accept(s, via="driver-envelope", elicitation=dprov)
                    via_driver.append(s.id)
                elif s.digest() in filed:
                    log.accept(s, via="answers-file", elicitation=provenance(af), quote=filed[s.digest()])
                    via_file.append(s.id)
            if af is not None:      # a re-run files late quotes onto already-accepted scenarios
                have = {e["digest"] for e in log._events() if e.get("via") == "answers-file"}
                unquoted = have - {e["digest"] for e in log._events()
                                   if e.get("via") == "answers-file" and e.get("quote")}
                for s in export_scenarios(module, cfg):
                    if filed.get(s.digest()) and s.digest() in unquoted:
                        log.accept(s, via="answers-file", elicitation=provenance(af),
                                   quote=filed[s.digest()])
                        quoted.append(s.id)
            pending = log.unaccepted(export_scenarios(module, cfg))
        if not pending:
            out = {"unaccepted": [], "accepted_via_file": via_file, "accepted_via_driver": via_driver}
            if quoted:
                out["quoted_via_file"] = quoted
            return out
        if (why := _elicitation_ready(ctx)):
            out = {"unaccepted": [s.id for s in pending], "accepted_via_file": via_file,
                   "accepted_via_driver": via_driver, "reason": why}
            if quoted:
                out["quoted_via_file"] = quoted
            return out
        from ..refine.questions import QuestionRefused
        from ..refine.scenarios import check_scenario_text
        rejected, still, not_shown = [], [], []
        for s in pending:
            # the person reads plain Given/When/Then, never the TLA+ text; answered in a text field
            # (some clients handle only text fields)
            shown = s.plain()
            try:
                check_scenario_text(shown)
            except QuestionRefused as exc:
                not_shown.append({"id": s.id, "reason": str(exc)})
                continue
            result = await send_form(ctx, shown, ScenarioAnswer)        # checked above
            if result.action != "accept":
                still.append(s.id)
                continue
            typed = result.data.answer
            if typed.strip().rstrip(".").strip().casefold() in ACCEPT_WORDS:
                log.accept(s, via="elicitation", elicitation={**_evidence(ctx, "accept"), "typed": typed}, shown=shown)
            else:
                rejected.append({"id": s.id, "comment": typed})
        out = {"unaccepted": still + [r["id"] for r in rejected] + [n["id"] for n in not_shown],
               "accepted_via_file": via_file, "accepted_via_driver": via_driver, "rejected": rejected}
        if not_shown:
            out["not_shown"] = not_shown
        if quoted:
            out["quoted_via_file"] = quoted
        return out

    @server.tool()
    @_needs_run()
    def design_slice_status(root: str, requirements: str, models: list[str] | None = None) -> dict:
        """Monitor design-slice creation on a greenfield run: the ``## Feature`` slices, functional
        requirements in no slice, per-slice @req coverage from the given model files, and whether the
        requirement count warrants slicing. Static only; the agent proposes slices, this enforces the bar."""
        from ..refine.slices import monitor_files
        try:
            req = Path(requirements)
            if not req.is_absolute():
                req = Path(root) / req
            mps = []
            for m in models or []:
                mp = Path(m)
                mps.append(mp if mp.is_absolute() else Path(root) / mp)
            return monitor_files(req, mps or None).asdict()
        except (OSError, ValueError) as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def refine_done(root: str, module: str, cfg: str, requirements: str,
                   alloy_model: str | None = None) -> dict:
        """Is the requirements refinement done on the TLA+ side? Lists every reason it is not. ``inputs`` is what
        the spec says about outside inputs and ``confirmed``, the person's answer to it (``inputs-confirm``).
        ``assumed`` lists context requirements, stated by the person, not checked against the code.
        ``alloy_model`` credits requirements its Alloy asserts show able to fail."""
        from ..falsify import alloy_falsified_reqs
        from ..refine.behaviour import analyse_tla, requirements_done
        from ..refine.requirements import load_requirements
        from ..refine.scenarios import ScenarioLog, export_scenarios, transcription_reasons
        try:
            module, cfg = _paths(root, None, None, module, cfg)
            am = _paths(root, None, None, alloy_model, None, ".als")[0] if alloy_model else None
        except Refusal as exc:
            return _refusal(exc)
        reqs = load_requirements(requirements)
        r = analyse_tla(module, cfg, reqs, root=root)
        exported = export_scenarios(module, cfg)
        pending = ScenarioLog(root).unaccepted(exported)
        alloy = alloy_falsified_reqs(am) if am else frozenset()
        ok, reasons = requirements_done(reqs, r, open_questions=len(QuestionLog(root).open()),
                                        unaccepted_scenarios=len(pending), alloy_falsifiable=alloy)
        from ..refine.ledger import check as removals
        from ..refine.nfr import done_reasons
        from ..refine.readings import done_reasons as readers_owed
        from ..integrations.lean import lean_anchor_reasons, lean_anchors_summary
        reasons = reasons + done_reasons(root) + readers_owed(root, requirements) + removals(root, requirements, reqs) + \
            lean_anchor_reasons(root, reqs) + transcription_reasons(root, exported)
        from ..refine.frozen import late
        seen = {}        # one row per digest: a late quote files a second event, the quoted one lists
        for e in ScenarioLog(root)._events():
            if e.get("via") == "answers-file":
                prev = seen.get(e["digest"])
                if prev is None or (not prev.get("quote") and e.get("quote")):
                    seen[e["digest"]] = e
        via_file = [{"scenario": e["id"], "client": e.get("client"), "file": e.get("file"),
                     "quote": e.get("quote"), "after_run_began": late(root, e)}
                    for e in seen.values()]
        out = {"done": ok and not reasons, "reasons": reasons, "inputs": r.inputs}
        if (lean_summary := lean_anchors_summary(root, reqs)):
            out["lean_anchors"] = lean_summary
        from ..refine.requirements import assumed as _assumed
        if (listed := _assumed(reqs)):        # shown, never a reason to block
            out["assumed"] = listed
        if via_file:                          # shown to the person in the final report (skill step 8)
            out["accepted_via_answers_file"] = via_file
        from ..refine.readings import proof
        if (fresh := proof(root, requirements)):          # whether the readings are proven fresh
            out["fresh_readings"] = fresh
        if out["done"]:
            out["next"] = 'done: write the final report (read_skill("refine-step-8"))'
        else:
            cards = ", ".join(f'read_skill("{c}")' for c in _refine_cards_for_reasons(reasons))
            out["next"] = f"settle each reason, then re-run refine_done (cards: {cards})"
        return out

    @server.tool()
    @_needs_run()
    def model_derived_tests(module: str, cfg: str, adapter: str, root: str | None = None) -> dict:
        """Run the spec's behaviours against the code through the adapter: every transition (positive) and
        every forbidden step in reachable states (negative), plus the acceptance scenarios."""
        from ..refine.scenarios import export_scenarios
        from ..testgen.model_tests import refuse_lean_tree, run_model_tests
        try:
            # static-only (2026-12-06-lean-static-only): the adapter is loaded in this process with the
            # project root on sys.path, so on a Lean tree it could drive `lake`/`lean`. There is no Lean
            # adapter, and deixon never runs a Lean tree, so this refuses before an adapter is loaded. The
            # refusal is raised in `refuse_lean_tree`, not in this closure: Rule 2's negative test can name
            # a function, and a literal raise here would also mark `build_server` as a refusing function.
            refuse_lean_tree(root)
            module, cfg = _paths(root, None, None, module, cfg)
            sc = export_scenarios(module, cfg)
            r = run_model_tests(module, cfg, adapter, root=root, scenarios=sc)
        except Refusal as exc:
            return _refusal(exc)
        return {"positive": r.positive, "negative": r.negative, "scenarios": r.scenarios,
                "failures": [asdict(f) for f in r.failures[:50]], "failed": len(r.failures)}

    # ---------------------------------------------------------------- code mode

    def _first_look_questions(root: str, index) -> dict:
        """F1 (options checklist) and F2 (usage and lifecycle per public object) for the first look; each says why
        when it cannot be built."""
        from ..deploy.options import f1_question, option_checklist as _options
        from ..deploy.usage import usage_questions as _usage
        from ..index.go import is_go_tree
        from ..index.java import is_java_tree
        from ..index.node import is_node_tree
        raw = fams = None
        try:
            if is_java_tree(root):                # the Java inputs, as option_checklist and usage_questions read
                from ..facts.raw import inputs_from_raw
                from ..index.java import extract
                raw = extract(root)
                java = inputs_from_raw(raw, root)
                facts, index = java.facts, java.index
            else:
                facts = static_concurrency_facts(index)
        except Exception as exc:                  # noqa: BLE001 - the deployment model never fails on the facts
            return {"unavailable": f"the concurrency facts could not be built ({type(exc).__name__}: {exc})"}
        out = {}
        try:
            if not is_java_tree(root) and is_go_tree(root):    # the F1 verdict, not an empty checklist
                from ..deploy.options import go_option_checklist
                out["F1"] = go_option_checklist()["question"]
            elif raw is not None:
                from ..deploy.java_options import java_option_checklist
                out["F1"] = f1_question(java_option_checklist(raw, facts))
            else:
                out["F1"] = f1_question(_options(facts))
        except Exception as exc:                  # noqa: BLE001
            out["F1"] = {"unavailable": f"{type(exc).__name__}: {exc}"}
        try:
            if raw is not None:
                from ..deploy.java_usage import java_families
                fams = java_families(root, facts=facts)
            elif not is_java_tree(root) and is_go_tree(root):   # Go families from the extractor's facts
                from ..deploy.go_usage import go_families
                from ..facts.raw import inputs_from_raw
                from ..index.go import extract as go_extract
                go_raw = go_extract(root)
                facts = inputs_from_raw(go_raw, root).facts
                fams = go_families(root, facts=facts)
            elif not is_java_tree(root) and not is_go_tree(root) and is_node_tree(root):
                from ..deploy.node_usage import node_families
                from ..facts.raw import inputs_from_raw
                from ..index.node import extract as node_extract
                node_raw = node_extract(root)
                facts = inputs_from_raw(node_raw, root).facts
                fams = node_families(root, facts=facts)
            u = _usage(facts, fams)
            out["F2"] = {"id": "F2", "objects": [{"object": o["object"], "covers": o["covers"],
                                                  "questions": o["questions"]} for o in u["objects"]],
                         "residual_sharing_questions": u["residual"],
                         "default": "yes to both (several threads and loop tasks; close concurrent with use): "
                                    "today's worst case",
                         "answer_with": "answer_question(root, 'usage:<object>' / 'lifecycle:<object>'), or usage: in "
                                        f"{STATE}/answers.yaml"}
        except Exception as exc:                  # noqa: BLE001
            out["F2"] = {"unavailable": f"{type(exc).__name__}: {exc}"}
        try:
            out.update(_temporal_questions(root, index))
        except Exception as exc:                  # noqa: BLE001
            out["F4"] = out["F5"] = {"unavailable": f"{type(exc).__name__}: {exc}"}
        return out

    def _temporal_questions(root: str, index) -> dict:
        """F4 (progress and timeouts, per operation) and F5 (failure model), with the answers stored."""
        from ..deploy.temporal import f4_question, f5_question, failure_guesses, progress_candidates
        from ..driver import DriverRefused
        inputs, lang = _inputs_for(root)
        if lang == "go":                # Go names over the Go index (a Python index of it is empty)
            index = inputs.index
        if lang == "node":              # Node names over the Node index (a Python index of it is empty)
            index = inputs.index
        if lang == "lean":              # Lean names over the Lean index (a Python index of it is empty)
            index = inputs.index
        try:
            qa = QuestionAnswers(root).all()
        except DriverRefused:
            raise                                   # a bad envelope refuses; it never degrades to unread
        except Refusal:
            qa = {}
        done = lambda pre: {k[len(pre):]: {"answer": v["answer"], "by": answered_by(v)}   # noqa: E731
                            for k, v in sorted(qa.items()) if k.startswith(pre)}
        return {"F4": f4_question(progress_candidates(index), done("progress:")),
                "F5": f5_question(failure_guesses(index), done("failure:"))}

    @server.tool()
    @_needs_run()
    def propose_deployment_model(root: str, service: str, questions: bool = True) -> dict:
        """Infer a deployment model per profile from manifests and configuration, store it UNCONFIRMED,
        and list the questions a person must answer. Answers and confirmation come only by elicitation.
        A server with a command-line entry point (a console script or ``__main__.py`` reaching a listening socket
        and a serving loop) and no deployment files gets profile ``server``, with its ``evidence``; when the package
        is also importable as a library, ``library`` is listed beside it as an option with its questions.
        ``first_look_questions`` (unless ``questions`` is False) holds F1, the options checklist ("which of these
        options do you set to non-default values?", ``option_checklist``), and F2, the usage and lifecycle questions
        per public object (``usage_questions``), which replace the free-text library_usage and the per-class
        sharing questions they cover; and F4 (progress and timeouts) and F5 (failure model), ``temporal_questions``."""
        from ..survey.firstlook import reached_next
        index = build_index(root)
        store = DeploymentStore(root)
        out = {}
        for prof, m in propose(root, service, index=index).items():
            store.save_proposal(m)
            m = store.load(service, prof)
            out[prof] = {"label": m.label(), "model": m.text_for_confirmation(),
                         "questions": [{"dimension": d, "question": q} for d, q in m.questions()]}
        if SERVER_PROFILE in out:
            # a server with a command-line entry point: its evidence, and library as the other reading
            # when the package is also importable as one
            srv = server_reading(root) or {}
            out[SERVER_PROFILE]["evidence"] = srv.get("evidence", [])
            stored = store.path(service, LIBRARY_PROFILE).exists()
            if srv.get("library") or stored:
                lib = store.load(service, LIBRARY_PROFILE) if stored else None
                why = f"also importable as a library ({srv['library']})" if srv.get("library") else \
                    "library answers are stored"
                out[LIBRARY_PROFILE] = {
                    "option": True,
                    "note": f"{why}: if the person says it is used as one, pass profile '{LIBRARY_PROFILE}' and ask "
                            f"its questions; nothing is stored for it until answered",
                    "questions": [{"dimension": d, "question": question_text(d, root)} for d in library_dimensions(root)
                                  if lib is None or d in lib.unknown()]}
                if lib is not None:
                    out[LIBRARY_PROFILE].update(label=lib.label(), model=lib.text_for_confirmation())
            else:
                no_export = ("no exported API shows the package used as one" if _inputs_for(root)[1] == "go"
                             else "no __init__ export, README or docs import shows the package used as one")
                out[SERVER_PROFILE]["note"] = (
                    f"library not proposed: {no_export}; "
                    f"if the person says applications import it, pass profile '{LIBRARY_PROFILE}' instead")
        for prof in [k for k, v in out.items() if isinstance(v, dict) and "label" in v and not v.get("option")]:
            fix = file_profile(root, service, prof)
            if fix is not None:
                # the person's answers file names another profile; confirm_deployment_model on this one
                # reports the file's
                out[prof]["profile_correction"] = {"profile": fix["profile"], "by": fix["label"],
                                                   "note": f"the answers file ({fix['client']}) says the profile is "
                                                           f"{fix['profile']!r}: pass profile={fix['profile']!r}"}
        if out:
            if questions:
                out["first_look_questions"] = _first_look_questions(root, index)
            out["next"] = reached_next(root, 1)
            return out
        # nothing to propose: say so, and what to ask (a library's questions, under profile "library")
        res = no_deployment(root, service)
        if store.path(service, "library").exists():
            m = store.load(service, "library")
            res["library"] = {"label": m.label(), "model": m.text_for_confirmation()}
            res["questions"] = [q for q in res["questions"] if q["dimension"] in m.unknown()]
        if questions:
            res["first_look_questions"] = _first_look_questions(root, index)
        res["next"] = reached_next(root, 1)
        return res

    @server.tool()
    @_needs_run()
    async def ask_deployment_question(root: str, service: str, profile: str, dimension: str,
                                      ctx: Context = None) -> dict:
        """Ask the person one open deployment question. The answer comes by elicitation, never from the agent.
        For a library (propose_deployment_model found no deployment files) use profile 'library' (or 'none'):
        it needs no stored model, and its dimensions are python_runtime, gil_specialisation and library_usage."""
        allowed = DIMENSIONS + (("library_usage",) if profile in LIBRARY_PROFILES else ())
        from ..deploy.model import QUESTIONS, GREENFIELD_DIMENSIONS, question as question_text
        try:
            _stored = DeploymentStore(root).load_stored(service, profile)
        except Refusal:
            _stored = None
        if _stored is not None and _stored.kind == "greenfield":
            allowed = allowed + GREENFIELD_DIMENSIONS
        if dimension not in allowed:
            return {"refused": "Refusal", "reason": f"unknown dimension {dimension!r}"}

        kind, about = _deployment_kind(profile), {"service": service, "profile": canonical_profile(profile),
                                                  "dimension": dimension}
        # the person's answers file answers it (or, with no way to ask, it is already answered): no question
        h = headless_answer("ask_deployment_question", {"root": root, "service": service, "profile": profile,
                                                        "dimension": dimension}, elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, kind, about, question_text(dimension, root), "refused", why)
            return {"status": "open", "reason": why, "recorded_as_open": True}
        _ask_record(root, kind, about, question_text(dimension, root))
        if dimension in CHOICE_DIMENSIONS:              # numbered choices, asked again when unclear
            schema, name, text = CHOICE_DIMENSIONS[dimension]
            chosen = await elicit_text(ctx, f"{service} ({profile}): {text}", schema)
            if chosen.action == "discuss":
                return {"status": "open", "reason": chosen.reason,
                        **_paused_for_discussion(root, kind, about, question_text(dimension, root), chosen,
                                                 "ask_deployment_question")}
            if chosen.action != "accept":
                _ask_record(root, kind, about, question_text(dimension, root), "declined", chosen.reason)
                return {"status": "open", "reason": chosen.reason}
            answer, evidence = getattr(chosen.data, name), {**_evidence(ctx, "accept"), "typed": chosen.typed}
        else:
            try:
                result = await send_form(ctx, f"{service} ({profile}): {question_text(dimension, root)}", Answer)
            except QuestionRefused as exc:
                _ask_record(root, kind, about, question_text(dimension, root), "refused", str(exc))
                return {"status": "open", "reason": f"{exc}; nothing was asked"}
            if result.action != "accept":
                _ask_record(root, kind, about, question_text(dimension, root), "declined",
                            f"the person chose to {result.action}")
                return {"status": "open", "reason": f"the person chose to {result.action}"}
            if _asks_help(result.data.answer, anchored=True):
                _ask_record(root, kind, about, question_text(dimension, root), "discuss", DISCUSS_REASON)
                return {"status": "open", "reason": DISCUSS_REASON,
                        **_paused_for_discussion(root, None, about, question_text(dimension, root), result,
                                                 "ask_deployment_question")}
            answer, evidence = result.data.answer, {**_evidence(ctx, result.action), "typed": result.data.answer}
        try:
            m = DeploymentStore(root).record_answer(service, profile, dimension, answer,
                                                    via="elicitation", elicitation=evidence)
        except Refusal as exc:
            return _refusal(exc)
        return {"status": "answered", "label": m.label(), "still_unknown": m.unknown()}

    @server.tool()
    @_needs_run()
    async def confirm_deployment_model(root: str, service: str, profile: str, ctx: Context = None) -> dict:
        """Show the person the stored deployment model and record their confirmation, by elicitation only.
        When the person does not confirm, their ``corrections`` are read: '<dimension>: <value>' lines (or ';'-
        separated) are recorded as their answers (the model then needs confirming again), and 'profile: <profile>'
        is returned as ``profile_correction`` (use that profile from now on); what cannot be read is returned under
        ``unparsed``."""
        store = DeploymentStore(root)
        h = headless_answer("confirm_deployment_model", {"root": root, "service": service, "profile": profile},
                            elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        try:
            m = store.load(service, profile)
        except Refusal as exc:
            return _refusal(exc)
        if m.unknown():
            record_refused_elicitation("confirm_deployment_model",
                                       {"root": root, "service": service, "profile": profile},
                                       f"unanswered dimensions: {', '.join(m.unknown())}")
            return {"status": "unconfirmed", "reason": f"unanswered dimensions: {', '.join(m.unknown())}"}
        about = {"service": service, "profile": canonical_profile(profile)}
        question = f"Is the {about['profile']} deployment model of {service} right?"
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, "confirm-deployment", about, question, "refused", why)
            return {"status": "unconfirmed", "reason": why, "recorded_as_open": True}
        _ask_record(root, "confirm-deployment", about, question)
        shown = m.text_for_confirmation()
        # one short form per page; confirmed only when every page is right, the corrections read together
        confirmed, fixes, typed, pages = True, [], [], confirmation_pages(m)
        for page in pages:
            result = await elicit_text(ctx, page, Confirm)              # text forms only
            if result.action == "discuss":
                return {"status": "unconfirmed", "reason": result.reason,
                        **_paused_for_discussion(root, None, {}, page, result, "confirm_deployment_model")}
            if result.action != "accept":
                return {"status": "unconfirmed", "reason": result.reason}
            typed.append(result.typed)
            if not result.data.confirmed:
                confirmed = False
                if result.data.corrections.strip():
                    fixes.append(result.data.corrections.strip())
        typed = typed if len(typed) > 1 else typed[0]                   # one page: recorded as before
        corrections = "\n".join(fixes)
        if not confirmed:
            from ..deploy.model import parse_corrections
            dims, prof, rest = parse_corrections(corrections, m.dimensions())
            applied = {}
            for d, v in dims.items():
                try:
                    m = store.record_answer(service, profile, d, v, via="elicitation",
                                            elicitation={**_evidence(ctx, "accept"), "typed": typed})
                    applied[d] = v
                except Refusal as exc:
                    rest = (rest + "; " if rest else "") + f"{d}: {v} ({exc})"
            out = {"status": "unconfirmed", "reason": f"the person corrected it: {corrections}",
                   "label": m.label(), "still_unknown": m.unknown()}
            if applied:
                out["corrections_applied"] = applied
                out["note"] = "the corrected dimensions are recorded as the person's answers; confirm the model again"
            if prof:
                out["profile_correction"] = prof
                out["note"] = (out.get("note", "") + "; " if out.get("note") else "") + \
                    f"the person says the profile is {prof!r}: pass profile={prof!r} to later tools"
            if rest:
                out["unparsed"] = rest
            return out
        try:
            m = store.confirm(service, profile, shown=shown, via="elicitation",
                              elicitation={**_evidence(ctx, "accept"), "typed": typed, "pages": pages})
        except Refusal as exc:
            return _refusal(exc)
        return {"status": "confirmed", "label": m.label()}

    @server.tool()
    @_needs_run()
    def preview_worst_case(root: str, service: str) -> dict:
        """Show the worst-case blanket for a first look without asking anything: every open
        question that takes an unsure answer, grouped with its worst-case value, already-answered, and what has
        no worst case (options, targets, scope, greenfield). The agent shows this table in chat;
        ``assume_worst_case`` then takes one approval for all of it. Works headless (no elicitation)."""
        from ..deploy.blanket import collect
        try:
            return collect(root, service)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def assume_worst_case(root: str, service: str, ctx: Context = None) -> dict:
        """Assume the worst case for every open question that takes an unsure answer, with one approval: deployment
        dims ('worst case' / 'unknown'), sharing, usage, lifecycle, loop-thread, progress, failure,
        start-method, lock and loop questions ('unknown'). Re-enumerates fresh (never trusts a stale
        preview), asks one Yes/No elicitation quoting the counts, records each with that elicitation,
        confirms the covered models, and appends the audit record. Never overwrites an existing answer;
        nothing-open asks nothing; a decline records nothing. F1 options, targets and scope stay open."""
        from ..deploy.blanket import approval_message, collect, record_approval
        try:
            plan = collect(root, service)
        except Refusal as exc:
            return _refusal(exc)
        if not plan["subjects"] and not plan["deployment"]:
            return {"status": "nothing-open", "service": service,
                    "already_answered": plan.get("already_answered", [])}
        why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
        if why:
            return {"status": "open",
                    "reason": f"{why}; ask per-question instead (each records itself open)",
                    "subjects": len(plan["subjects"]), "models": len(plan["deployment"])}
        result = await elicit_text(ctx, approval_message(plan), YesNoAnswer)
        if result.action == "discuss":
            return {"status": "open", "reason": result.reason,
                    **_paused_for_discussion(root, None, {}, approval_message(plan), result,
                                             "assume_worst_case")}
        if result.action != "accept":
            return {"status": "open", "reason": result.reason}
        if not result.data.yes:
            return {"status": "open", "reason": "the person said no"}
        try:
            return record_approval(root, plan, {**_evidence(ctx, "accept"), "typed": result.typed})
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def choose_evidence_policy(root: str, ctx: Context = None) -> dict:
        """Retired: deixon is static-only. It reads the person's code and never runs it, and a bug must be
        statically confirmed (confirm_counterexample). Do not call this tool. A call still records the person's
        answer, but the recorded choice is inert: the reproduce tools refuse every fresh call whatever it says."""
        h = headless_answer("choose_evidence_policy", {"root": root}, elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, "evidence-policy", {}, EVIDENCE_QUESTION, "refused", why)
            return {"status": "unchosen", "reason": why, "evidence": asdict(load_policy(root).evidence),
                    "recorded_as_open": True}
        _ask_record(root, "evidence-policy", {}, EVIDENCE_QUESTION)
        result = await elicit_text(ctx, EVIDENCE_QUESTION, EvidenceChoice,     # text forms only
                                   checks={"observations": lambda t: missing_observation(root, t)})
        if result.action == "discuss":
            return {"status": "unchosen", "reason": result.reason,
                    **_paused_for_discussion(root, "evidence-policy", {}, EVIDENCE_QUESTION, result,
                                             "choose_evidence_policy")}
        if result.action != "accept":
            _ask_record(root, "evidence-policy", {}, EVIDENCE_QUESTION, "declined", result.reason)
            return {"status": "unchosen", "reason": result.reason}
        d = result.data
        modes = ["static"] + [m for m, on in (("run_local", d.run_local), ("run_test_env", d.run_test_env),
                                              ("observations", bool(d.observations.strip()))) if on]
        items = {"modes": modes, "test_environment": d.test_environment.strip() or None,
                 "observations": [o.strip() for o in d.observations.split(",") if o.strip()],
                 "bug_requires": None if d.bug_requires == "default" else d.bug_requires,
                 "decided_by": {**_evidence(ctx, "accept"), "typed": result.typed}}
        try:
            ev = write_evidence(root, {k: v for k, v in items.items() if v is not None})
        except Refusal as exc:
            return {"status": "unchosen", "reason": f"the answer was not usable: {exc}"}
        return {"status": "chosen", "evidence": asdict(ev)}

    @server.tool()
    @_needs_run()
    async def choose_judge(root: str, ctx: Context = None) -> dict:
        """Ask the person whether deixon may call a model directly for small judgement steps (screening,
        triage, fresh readers). By elicitation only: an agent cannot choose. The default is no (the agent
        does them as today); a no, decline or cancellation is recorded too, so the question is never asked
        again — the choice can still be changed later. Once policy.yaml records the choice (``decided_by``),
        it is not asked again: the recorded choice is returned."""
        h = headless_answer("choose_judge", {"root": root}, elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, "judge-mode", {}, JUDGE_QUESTION, "refused", why)
            return {"status": "unchosen", "reason": why, "judge": asdict(load_policy(root).judge),
                    "recorded_as_open": True}
        _ask_record(root, "judge-mode", {}, JUDGE_QUESTION)
        result = await elicit_text(ctx, JUDGE_QUESTION, YesNoAnswer)     # text forms only
        if result.action == "discuss":
            return {"status": "unchosen", "reason": result.reason,
                    **_paused_for_discussion(root, "judge-mode", {}, JUDGE_QUESTION, result, "choose_judge")}
        if result.action != "accept":
            _ask_record(root, "judge-mode", {}, JUDGE_QUESTION, "declined", result.reason)
            if result.action not in ("decline", "cancel"):
                return {"status": "unchosen", "reason": result.reason}
            try:
                j = write_judge(root, {"enabled": False, "backends": ["hand-back"],
                                       "decided_by": {**_evidence(ctx, result.action), "typed": result.typed}})
            except Refusal as exc:
                return {"status": "unchosen", "reason": f"the answer was not usable: {exc}"}
            return {"status": "chosen", "judge": asdict(j),
                    "note": "the person declined: direct calls stay off (hand-back); never asked again"}
        try:
            # A yes records hand-back-only (stage 1: consent without configuration); judge_setup
            # adds backends once provider/model/key exist. Headless bare-yes defaults the other way
            # (try everything configured): intended divergence, both fail safe (E1 ruling).
            j = write_judge(root, {"enabled": result.data.yes, "backends": ["hand-back"],
                                   "decided_by": {**_evidence(ctx, "accept"), "typed": result.typed}})
        except Refusal as exc:
            return {"status": "unchosen", "reason": f"the answer was not usable: {exc}"}
        return {"status": "chosen", "judge": asdict(j)}

    @server.tool()
    @_needs_run()
    def judge_status(root: str) -> dict:
        """The judge choice and spend so far: whether the person chose, whether direct calls are on, the
        backend order, and recorded calls with their token counts. Never asks; needs no checker."""
        from ..cost import summary as cost_summary
        from ..judge import BACKENDS, backend_status, effective_order, spend
        try:
            j = load_policy(root).judge
        except Refusal as exc:
            return _refusal(exc)
        return {"chosen": j.chosen, "enabled": j.enabled, "backends": list(j.backends),
                "allow_uncalibrated": j.allow_uncalibrated,
                "uncalibrated_requires_consensus": j.uncalibrated_requires_consensus,
                "effective_order": list(effective_order(j.chosen, j.enabled, j.backends)),
                "decided_by": j.decided_by, "available_backends": list(BACKENDS),
                "backend_status": backend_status(), "spend": spend(root),
                "cost": cost_summary(root),
                "note": ("call choose_judge(root) to change the choice" if j.chosen else
                         "no choice recorded yet: call choose_judge(root) to ask the person")}

    @server.tool()
    @_needs_run()
    async def judge_setup(root: str, action: str = "status", ctx: Context = None) -> dict:
        """Set up direct-model judge backends, guided. ``status`` (default) reports what exists — the
        command, the key file, the judge extra, the recorded choice — with per-provider key steps; it
        never asks, so it works headless. ``enable`` verifies the key with one tiny probe call and
        records provider, model, and token budget from the person's answers. ``tryout`` smoke-tests the
        recorded api model with two tiny checks and reports pass or fail with advice; it never asks and
        never unconfigures."""
        if action not in ("status", "enable", "tryout"):
            return {"status": "unusable", "reason": f"unknown action {action!r} (status, enable, tryout)"}
        h = headless_answer("judge_setup", {"root": root, "action": action},
                            elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        if action == "status":
            return _judge_setup_status(root)
        if action == "tryout":
            return _judge_tryout(root)
        if (why := _elicitation_ready(ctx)):
            return {"status": "unusable", "reason": why + "; answer headlessly with the judge: section of "
                                                    f"{STATE}/answers.yaml instead"}
        from ..judge import JudgeRefused, backend_status, probe_api, read_key
        try:
            key = read_key()
        except Refusal:
            key = None
        if key is None:
            setup = _judge_setup_status(root)
            return {"status": "need_key", "backends": setup["backends"], "guide": setup["guide"],
                    "note": "create the key (guide above), restart the agent session so the server sees it, "
                            "then call judge_setup(root, action='enable') again"}
        result = await elicit_text(ctx, JUDGE_SETUP_MESSAGE, JudgeSetupAnswer,
                                   checks={"model": _nonempty_note, "other_provider": _nonempty_note,
                                           "budget_tokens": _budget_note})
        if result.action == "discuss":
            return {"status": "not_enabled", "reason": result.reason,
                    **_paused_for_discussion(root, None, {}, JUDGE_SETUP_MESSAGE, result, "judge_setup")}
        if result.action != "accept":
            return {"status": "not_enabled", "reason": result.reason}
        d = result.data
        provider = d.other_provider.strip() if d.provider == "other" else d.provider
        try:
            probe = probe_api(root, provider, d.model.strip(), key)
        except Refusal as exc:
            return {"status": "probe_failed", "reason": str(exc)}
        st = backend_status()
        backends = ["api"] + (["command"] if st["command"]["configured"] else []) + ["hand-back"]
        try:
            j = write_judge(root, {"enabled": True, "backends": backends, "provider": provider,
                                   "model": d.model.strip(), "budget_tokens": int(d.budget_tokens),
                                   "allow_uncalibrated": d.allow_uncalibrated == "yes",
                                   "decided_by": {**_evidence(ctx, "accept"), "typed": result.typed}})
        except Refusal as exc:
            return {"status": "unusable", "reason": f"the answer was not usable: {exc}"}
        return {"status": "enabled", "judge": asdict(j),
                "probe": {"model": probe["provenance"]["model"], "usage": probe["usage"]},
                "prove": ("Prove it before depending on it: run one narrow step both ways — engine-run "
                          "readers against agent-run readings on the same document — and compare agreement and "
                          "tokens. The judge-setup skill walks through it.")}

    @server.tool()
    @_needs_run()
    def census_report(root: str, service: str | None = None) -> dict:
        """Layer 1 of the first look: counted structural weaknesses and deployment mismatches (not bugs). On a Java
        tree the census comes from the extractor's facts, and ``not_detected`` names the kinds Java has no
        detector for; on a Go tree likewise with the Go census; on a Node tree likewise; on a Lean tree
        likewise with the text-weak census."""
        import json
        from ..index.go import is_go_tree
        from ..survey.firstlook import reached_next
        from ..index.java import is_java_tree
        from ..index.lean import is_lean_tree
        from ..index.node import is_node_tree
        if is_java_tree(root):
            from ..facts.raw import NOT_DETECTED, java_census
            from ..index.java import extract
            out = json.loads(java_census(extract(root), root).to_json())
            out["not_detected"] = NOT_DETECTED
            out["next"] = reached_next(root, 2)
            return out
        if is_go_tree(root):        # the Go census, as java_census reads Java
            from ..facts.raw import GO_NOT_DETECTED
            out = json.loads(_go_census(root).to_json())
            out["not_detected"] = GO_NOT_DETECTED
            out["next"] = reached_next(root, 2)
            return out
        if is_node_tree(root):      # the Node census, as go_census reads Go
            from ..facts.raw import NODE_NOT_DETECTED
            out = json.loads(_node_census(root).to_json())
            out["not_detected"] = NODE_NOT_DETECTED
            out["next"] = reached_next(root, 2)
            return out
        if is_lean_tree(root):      # the Lean census, as node_census reads Node
            from ..facts.raw import LEAN_NOT_DETECTED
            out = json.loads(_lean_census(root).to_json())
            out["not_detected"] = LEAN_NOT_DETECTED
            out["next"] = reached_next(root, 2)
            return out
        index = build_index(root)
        store = DeploymentStore(root)
        models = [store.load(service, p) for p in store.profiles(service)] if service else []
        c = census(index, models, load_shared(root))
        import json
        out = json.loads(c.to_json())
        out["next"] = reached_next(root, 2)
        return out

    @server.tool()
    @_needs_run()
    def concurrency_facts(root: str, bundle: str | None = None, detail: bool = False) -> dict:
        """Static concurrency facts, read from the code without running it: execution contexts (threads,
        callbacks, asyncio tasks, greenlets, the user's caller threads), race candidates with their locksets and
        GIL switch-point windows, and sharing questions for the person. ``bundle`` limits the report to one
        module or bundle; ``detail`` adds every function's calls, accesses and switch points."""
        import json
        ext, lang = _inputs_for(root)
        if bundle and lang == "python":
            ext = None      # bundle filtering needs whole-tree native analysis, not placed facts
        if ext is not None:        # the extractor's facts, as propose_slices reads them
            out = json.loads(ext.facts.to_json(detail=detail))
            if bundle:
                noun = {"java": "Java", "go": "Go", "lean": "Lean"}.get(lang, "Node")
                out["note"] = (f"bundle {bundle!r} is not applied on a {noun} tree: "
                               "these are the whole tree's facts")
            return out
        try:
            facts = static_concurrency_facts(build_index(root), bundle)
        except Refusal as exc:
            return _refusal(exc)
        return json.loads(facts.to_json(detail=detail))

    @server.tool()
    @_needs_run()
    def bug_patterns(root: str) -> dict:
        """Static bug-pattern hits, read from the code without running it: a condition wait with no re-check
        loop, a closure in a loop that captures the loop variable, something created and not cleaned up on an
        early exit, a cycle in lock order, a callback run while a lock is held. Each names the catalogue
        property it threatens. A hit is a place to look, not a bug."""
        from ..index.patterns import bug_patterns as find
        return {"patterns": [asdict(p) for p in find(build_index(root))]}

    @server.tool()
    @_needs_run()
    def coverage(root: str, service: str | None = None) -> dict:
        """The coverage map: examined (census only / partial spec), present but unexamined, not in this clone,
        and not indexed (unparsed): each file the index could not parse, even through its Python 2 rewrite, in a
        row of its own with ``file`` and ``parse_error`` (its functions are in neither ``modelled`` nor
        ``unmodelled``). ``parse`` counts the files, the unparsed ones and those parsed only through the Python 2
        rewrite. ``report_block`` is the map as one paste-ready text block: the first-look report carries it
        last, unedited, and the prose gate checks it byte for byte."""
        from ..survey.firstlook import reached_next
        out = coverage_report(root, service)
        out["next"] = reached_next(root, 4)
        return out

    @server.tool()
    @progress.tracked("propose_slices", progress.propose_slices_stages)
    @_needs_run()
    def propose_slices(root: str, limit: StrictInt | None = 20, view: str = "evidence") -> dict:
        """Ranked slice proposals for the depth stage, read statically: race candidates and bug
        patterns weighted by git history, with docstring claims as hints. Each lists properties,
        state, functions, writers, modules, composition need, and person ``actions``. Saved to
        proposals.json; the top ``limit`` are returned (null returns all). ``view`` re-sorts
        (evidence/fix/eval); ranks are kept and the choose bar reads ``rank``. Sharing answers
        settle questions in place (``answered``) and move fully-settled proposals to
        ``closed_by_answers``; the ranking itself is unchanged. ``owed_due`` lists the owed due
        items at this run's start: owed skips from earlier runs plus lapsed settlements, oldest
        first, five per track, the page turning once per run that recorded a choice. A malformed
        ``entry.json`` refuses before anything is written."""
        try:                          # a view outside the three is a refusal the caller reads, not an error
            _check_view(view)
        except Refusal as exc:
            return _refusal(exc)
        from ..cost import summary as cost_summary
        from ..sharing import SharingAnswers
        from ..survey.refutations import owed_due
        from ..survey.slices import partition_closed
        from ..survey.slices import propose_slices as _propose, write_proposals
        from ..survey.refutations import run_started_at
        run_start = run_started_at(root)   # a malformed entry.json refuses here, before proposals.json is written
        ext, lang = _inputs_for(root)
        index = ext.index if ext is not None else build_index(root)
        if ext is None:
            progress.complete_stage("index")
        sharing = _sharing_answers(root, index)
        raw = sharing[0]
        answers = None if isinstance(raw, SharingAnswers) or not raw else raw
        if ext is not None:        # a Java/Go tree's facts come from the extractor (dxfacts), not Python
            res = _propose(index, facts=ext.facts, patterns=lambda ix: ext.patterns, census_risk=ext.census_risk,
                           root=root, answers=answers)
        else:
            res = _propose(index, root=root, answers=answers)
        path = write_proposals(root, res)
        out = res.to_dict(limit=limit)
        out["saved"] = str(path)
        _mark_answered(root, index, out, sharing=sharing)
        out = partition_closed(out)
        key = {"evidence": "rank", "fix": "fix_rank", "eval": "eval_rank"}[view]
        for lst in ("scored_proposals", "pattern_proposals"):
            out[lst] = sorted(out.get(lst) or [], key=lambda p: p.get(key, p.get("rank", 0)))
        out["next"] = ("read the run's modelling card before refining slices: "
                       f"read_skill(\"{_model_slice_card(lang)}\"); then screen and record the choice "
                       "with choose_slices (step 3)")
        live = [p.to_dict() for p in list(res) + list(res.init) + list(res.structural)]
        out["owed_due"] = owed_due(root, live, run_start=run_start)
        out["cost"] = cost_summary(root)
        return out

    @server.tool()
    @_needs_run()
    def choose_slices(root: str, chosen: list[str], skipped: list[dict] | None = None,
                      own: list[dict] | None = None, companions: list[list[str]] | None = None,
                      over_budget_reason: str | None = None, screened: list[dict] | None = None,
                      below_screen_reason: str | None = None, below_budget_reason: str | None = None,
                      reserved_override_reason: str | None = None, scope: str | None = None) -> dict:
        """Record which proposed slices you will model (first-look skill: the screen and the choice).
        Refused unless every proposal ranked above your lowest-ranked choice in its track is chosen
        or skipped with a non-empty reason; depth-eligible proposals below it need the same, and
        ``screened`` verdicts ({id, verdict, reason}; 'survivor' or 'falsified') must cover the screen.
        The structural track is barred separately with its own depth budget; companions never span
        tracks. ``skipped`` is a LIST of ``{"id": <proposal id>, "reason": <non-empty text>}``,
        never a map from id to reason; ``screened`` is a LIST of ``{"id", "verdict", "reason"}``.
        ``companions`` pairs model in one spec; ``own`` adds your own reading (displaced proposals
        need reasons too). One
        ``below_screen_reason`` covers all unexamined depth-eligible proposals below the screen as owed
        debt; one ``below_budget_reason`` covers unchosen survivors below your lowest choice (judgement
        order on a full read). A discounted kin may be skipped as ``kin of <id>`` (the cited id must
        be eligible and itself accounted for). Over-budget and below-threshold choices need
        ``over_budget_reason``; with a reserved severity slot the pick must be chosen or refused via
        ``reserved_override_reason``. ``scope`` "scoped" screens only the choice plus the floor quota,
        recording the rest as scoped debt. Writes .deixon/slices/<id>.yaml per chosen slice and appends
        the record to choices.jsonl."""
        from ..survey.firstlook import reached_next
        from ..survey.slices import choose_slices as _choose
        try:
            out = _choose(root, chosen, skipped or [], own, companions=companions,
                           over_budget_reason=over_budget_reason, screened=screened,
                           below_screen_reason=below_screen_reason, below_budget_reason=below_budget_reason,
                           reserved_override_reason=reserved_override_reason, scope=scope)
        except Refusal as exc:
            return _refusal(exc)
        out["next"] = reached_next(root, 3)
        return out

    @server.tool()
    @_needs_run()
    async def set_scan_policy(root: str, screen_slices: StrictInt | str | None = None, depth_fraction: float | None = None,
                              depth_max: StrictInt | None = None, reserved_severity_slot: bool | None = None,
                              clear: list[str] | None = None, ctx: Context = None) -> dict:
        """Store the person's answer for a full scan in .deixon/policy.yaml (first_look), as the default the
        next scans use, including the commit guard and review_diff, which never ask. Ask the person in chat first:
        whether to read every proposal (``screen_slices`` "all", or a number per track; default 50 scales to top
        10% per track, floor 50), the share of
        screen survivors to model (``depth_fraction``: a share in (0, 1]; the release policy uses 0.10–0.25),
        a cap (``depth_max``), and whether
        one modelled case goes to the most severe survivor whatever its rank (``reserved_severity_slot``). The
        budget is max(depth_slices, ceil(depth_fraction × survivors)), capped by ``depth_max``.
        ``clear`` names keys to remove (back to the default). Other keys and sections are kept; values are
        validated as the policy loader validates them. A setting that reads less than the default (a
        screen number other than 50, the screen off with 0, a depth cap below 3) counts only with the person's
        yes: this tool asks them by elicitation; until they say yes (no elicitation possible, or declined) it is
        stored but not in force, the default is used, and the question stays open; their no leaves it out."""
        from ..survey.policy import _first_look_value, load_policy, weaker, write_first_look
        keys = {k: v for k, v in (("screen_slices", screen_slices), ("depth_fraction", depth_fraction),
                                  ("depth_max", depth_max), ("reserved_severity_slot", reserved_severity_slot))
                if v is not None}
        keys.update({k: None for k in clear or []})
        try:
            weak = {k: _first_look_value("set_scan_policy", "first_look", k, v) for k, v in keys.items()
                    if v is not None}
            weak = {k: v for k, v in weak.items() if weaker(k, v)}
        except Refusal as exc:
            return _refusal(exc)

        def written(path, status: str, **extra) -> dict:
            pol = load_policy(root)
            return {"path": str(path), "status": status, **extra,
                    "first_look": {"screen_slices": pol.screen_slices, "depth_slices": pol.depth_slices,
                                   "depth_fraction": pol.depth_fraction, "depth_max": pol.depth_max,
                                   "reserved_severity_slot": pol.reserved_severity_slot},
                    **({"not_in_force": [{"key": k, "value": v} for k, v in pol.unbacked]} if pol.unbacked else {})}
        try:
            if not weak:
                return written(write_first_look(root, **keys), "stored")
            shown = "; ".join(f"{k} = {v}" for k, v in weak.items())
            about = {"settings": weak}
            question = (f"Narrow the first look to: {shown}? Each reads less of the code than the default "
                        "(screen 50 scaled to the top 10% of each track, 3 depth slices).")
            why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
            if why:
                _ask_record(root, "scan-policy", about, question, "refused", why)
                return written(write_first_look(root, **keys), "not in force", reason=why, recorded_as_open=True)
            _ask_record(root, "scan-policy", about, question)
            result = await elicit_text(ctx, question, YesNoAnswer)
            if result.action == "discuss":
                return written(write_first_look(root, **keys), "not in force", reason=result.reason,
                               **_paused_for_discussion(root, "scan-policy", about, question, result,
                                                        "set_scan_policy"))
            if result.action != "accept":
                _ask_record(root, "scan-policy", about, question, "declined", result.reason)
                return written(write_first_look(root, **keys), "not in force", reason=result.reason)
            if not result.data.yes:
                rest = {k: v for k, v in keys.items() if k not in weak}
                path = write_first_look(root, **rest) if rest else state_path(root, "policy.yaml")
                return written(path, "the person said no", left_out=weak)
            return written(write_first_look(root, decided_by={**_evidence(ctx, "accept"), "typed": result.typed},
                                            **keys), "stored with the person's yes")
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def clone_boundary_report(root: str) -> dict:
        """What this clone holds and lacks: absent imports, shallow/sparse/partial clone, the denominator."""
        java = _java_inputs(root)
        if java is None:
            return asdict(clone_boundary(build_index(root), load_shared(root)))
        out = asdict(clone_boundary(java.index, load_shared(root)))   # a Java tree's own counts
        out.update(python_target="n/a: Java (no interpreter lock)", python2_evidence=[], switch_note=JAVA_SWITCH)
        return out

    @server.tool()
    @_needs_run()
    def state_inventory(root: str) -> dict:
        """What deixon has stored under a tree: state kinds present with class, size and writer."""
        return _layout_state_inventory(root)

    @server.tool()
    @_needs_run()
    def generate_skeleton(root: str, bundle: str, service: str | None = None, profile: str | None = None,
                          write: bool = False, functions: list[str] | None = None,
                          module: str | None = None, slice: str | None = None) -> dict:
        """The mechanical TLA+ skeleton of one slice (the default) or of a whole module, byte-identical for the
        same code.
        Per slice (use this): ``slice`` is a slice id from choose_slices, or pass ``functions``
        yourself (dotted names, private ones allowed; the proposer's ``#<line>`` suffix is accepted
        and dropped). One candidate action per listed function (helpers only they call are inlined);
        VARIABLES for the slice's racing state and acquired locks only — what else they write is named
        under ``not_declared`` for you to add. ``module`` names the module and file (default: from the
        slice's state). Without either: one skeleton for the whole bundle, a FALSE placeholder per
        exported operation (small modules only).
        ``write`` defaults to False (nothing written, skeleton as ``text``); with write=True the file
        lands in the bundle's spec directory (never the repository root's ``.deixon/``) and merges onto
        any existing spec (generated replaced, agent elements kept; skips listed under ``skipped`` —
        model-slice skill, section 1). With ``slice`` the result also carries ``coverage`` of the
        slice's racing state (a warning, never a refusal). ``placeholders`` counts the actions still FALSE
        (``{count, of, actions}``; after a merge, the merged spec's), as the header's last line does."""
        inputs, lang = _inputs_for(root)      # Go trees reach the skeleton's Go branch
        index = inputs.index if inputs is not None else build_index(root)
        try:
            b = _bundle(index, bundle)
            state = None
            if slice:
                rec = _slice_record(root, slice)
                functions = list(dict.fromkeys(list(functions or []) + list(rec.get("functions") or []) +
                                               [w for ws in (rec.get("writers") or {}).values() for w in ws] +
                                               [r for rs in (rec.get("readers") or {}).values() for r in rs]))
                state = list(rec.get("state") or []) + [s for s in (rec.get("writers") or {}) if s not in
                                                        (rec.get("state") or [])]
                if module is None:
                    module = _slice_module_name(rec)
            # Python keeps the None-when-no-functions semantic (native->through-raw);
            # Java/Go keep always-facts.
            facts_error = None
            if functions:
                if inputs is not None:
                    facts = inputs.facts
                else:
                    try:
                        from ..index.concurrency import concurrency_facts
                        facts = concurrency_facts(index)
                    except Exception as exc:     # noqa: BLE001 - the skeleton falls back to the ast rule, naming why
                        facts, facts_error = None, f"{type(exc).__name__}: {exc}"
            elif lang in ("java", "go", "lean"):
                facts = inputs.facts
            else:
                facts = None
            temporal, file_refused = _temporal_answers(root)
            sk = generate(index, b, _model(root, service, profile, index), functions=functions or None, module=module,
                          state=state, facts=facts, temporal=temporal or None, slice_id=slice,
                          facts_error=facts_error)
        except Refusal as exc:
            return _refusal(exc)
        from ..survey.coverage import placeholder_census
        out = {"module": sk.name, "text": sk.text, "spec_dir": str(module_spec_dir(index, b)),
               "placeholders": placeholder_census(sk.text).to_dict()}
        if sk.slice is not None and sk.slice.get("deployment"):
            # option and scope answers (deploy/effects.py): listed functions or code in them that do not run
            out["deployment"] = sk.slice["deployment"]
        if temporal:
            # F4/F5 (step 3): the answers the scaffold was built from
            out["temporal"] = {k: {"answer": v["answer"], "by": answered_by(v)} for k, v in sorted(temporal.items())}
        if file_refused:
            out["answers_file_refused"] = file_refused
        if sk.slice is not None:
            out.update(declared=sk.slice["declared"], not_declared=sk.slice["not_declared"],
                       inlined=sk.slice["inlined"], locks=sk.slice["locks"], state_from=sk.slice["source"])
            if sk.slice.get("facts_error"):
                out["facts_error"] = sk.slice["facts_error"]    # why state_from is "ast", never a silent fallback
            if sk.slice.get("container_inlined"):
                out["container_inlined"] = sk.slice["container_inlined"]
            if sk.slice.get("container_holders"):
                out["container_holders"] = sk.slice["container_holders"]
            if slice:
                # does the skeleton declare the slice's racing state? Warn-only: a deliberately
                # narrow spec stays legal, but a disjoint one models something other than the slice
                canon = (lambda s: facts.canonical(s)) if facts is not None else None  # noqa: E731
                out["coverage"] = slice_coverage(rec.get("state"), rec.get("writers"), sk.slice, canon)
            # an attribute written on an object whose class the index cannot tell, and class attributes
            # every instance shares
            if sk.slice.get("untyped"):
                out["untyped"] = sk.slice["untyped"]
            if sk.slice.get("class_level"):
                out["class_level"] = sk.slice["class_level"]
        else:
            out["note"] = ("one skeleton for the whole bundle; for a slice pass slice= (or functions= and module=): "
                           "one spec per slice")
        if write:
            from ..skeleton.regen import pending_revisits, read_last_gen, require_preserved, write_last_gen
            from ..skeleton.regen import write_snapshot
            path = module_spec_dir(index, b) / f"{sk.name}.tla"
            # Read the revisit store before anything is written: a store nothing can read is a refusal
            # body, and a refusal that came after the spec was rewritten would leave this regen's output
            # beside a mapping that describes the spec before it -- and every later regen behind the same
            # wall, with nothing in the tree saying which file to repair or remove.
            try:
                pending_revisits(path)
            except Refusal as exc:
                return _refusal(exc)
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.exists():
                    require_preserved(root, path)
                    mp = path.parent / "mapping.json"
                    old_mapping = json.loads(mp.read_text()) if mp.exists() else None
                    res = merge(path.read_text(), sk.text, index, old_mapping,
                                canonical=facts.canonical if facts is not None else None,
                                last_gen=read_last_gen(root, path))
                    path.write_text(res.text)
                    write_snapshot(root, path, res.text)
                    write_last_gen(root, path, sk.text)
                    from ..skeleton.regen import update_pending_revisits
                    pending = update_pending_revisits(path, res.text, res.revisit, old_mapping, index)
                    from ..skeleton.tla import refresh_mapping
                    mp.write_text(json.dumps(refresh_mapping(res.text, index, old_mapping, pending),
                                             indent=1, sort_keys=True))
                    out.update(kept=res.kept, replaced=res.replaced, removed=res.removed, revisit=res.revisit,
                               skipped=res.skipped, pending_revisits=[e["detail"] for e in pending],
                               placeholders=placeholder_census(res.text).to_dict())   # the merged spec's figure
                else:
                    path.write_text(sk.text)
                    write_snapshot(root, path, sk.text)
                    write_last_gen(root, path, sk.text)
                    from ..skeleton.tla import record_mapping
                    (path.parent / "mapping.json").write_text(
                        json.dumps(record_mapping(sk.text, index), indent=1, sort_keys=True))
                    stale = path.parent / "revisits.json"
                    if stale.exists():
                        stale.unlink()          # the spec is new; no element stands revisited
                    out["pending_revisits"] = []
            except Refusal as exc:
                return _refusal(exc)               # a refusal is the body, never an exception out of the tool
            out["path"] = str(path)
        out["next"] = ("read the run's modelling card before refining the skeleton: "
                       f"read_skill(\"{_model_slice_card(lang)}\")  " + SKELETON_NEXT_CFG_FORMS
                       + " " + _CADENCE_NEXT)
        return out

    @server.tool()
    @_needs_run()
    def module_check(root: str, bundle: str, module: str, cfg: str, service: str | None = None,
                     profile: str | None = None, touched: list[str] | None = None,
                     backend: str | None = None, apalache_length: StrictInt | None = None,
                     apalache_timeout: float | None = None) -> dict:
        """Check a module spec under a deployment profile, against its neighbours' interfaces. A violated
        property or a deadlock comes with TLC's counterexample under ``trace``, one line per state. A clean
        verdict over a slice-linked spec with unmodelled writers is refused (model them, or declare
        ``narrow-scope: <why>`` in the spec); the verdict carries its ``scope``. A clean verdict on a
        skeleton in which no action is the agent's is refused (``PlaceholderRefused``); every verdict
        carries ``placeholders``, the count of actions still FALSE.
        ``backend`` selects the checker: "tlc" (default behaviour), "apalache" (symbolic, bounded;
        needs Snowcat ``@type`` annotations in the spec), or omitted/"auto" (TLC first, with automatic
        escalation to Apalache when TLC times out on an annotated spec; only violations are adopted,
        so a bounded hold never flows downstream dressed as exhaustive). A clean Apalache verdict
        carries a ``grade``: ``inductive`` when Apalache's inductive check (Init, then one Next step
        from the invariants' conjunction) passes, else ``bounded hold`` to the stated length; a
        bounded hold never reads as exhaustive. ``apalache_length`` bounds
        the symbolic run in steps (default 10); ``apalache_timeout`` caps it in seconds.
        A cfg's ``Instances = N`` is checked as declared when the profile states no instance count (its worst case
        of 2 is a default); a profile that states its instances (a manifest's replicas, an answer) still sets the
        count. Either way a difference between the two is reported under ``profile_difference``.
        ``module`` and ``cfg`` are paths, or bare names (``TsCancel``, ``TsCancel.cfg``) looked up in the
        bundle's spec directories (the cfg beside the spec first); refused, with the candidates, when a
        name matches no file or several.
        Steps are located by ``@at <file>: <fragment> [within <Class.method>] [occurrence N]``
        tags on the actions (model-slice skill, section 5) or ``<Spec>.points.json`` beside the
        spec; the lint refuses an ``@at`` that does not name exactly one line. ``within`` limits
        the search to one function or method (``Transport.run``); ``occurrence N`` picks the N-th
        matching line."""
        if backend is None:
            backend = "auto"
        if backend not in ("auto", "tlc", "apalache"):
            return {"refused": "Refusal",
                    "reason": f"backend must be 'auto', 'tlc' or 'apalache', got {backend!r}"}
        inputs, _lang = _inputs_for(root)      # Go trees check through their own index (F2's shape)
        index = inputs.index if inputs is not None else build_index(root)
        try:
            b = _bundle(index, bundle)
            module, cfg = _paths(root, index, b, module, cfg)
            from ..skeleton.regen import require_no_pending_revisits
            require_no_pending_revisits(module, index)
            from ..skeleton.tla import require_classified
            require_classified(module, cfg)
            from ..skeleton.tla import require_claims
            require_claims(module, cfg)
            from ..skeleton.tla import require_code_tags
            require_code_tags(module)
            model, basis = _model_basis(root, service, profile, index)
            model, difference = _cfg_bound(model, cfg)
            v, run, notes = check_module_spec(index, b, module, cfg, model, touched=touched or [],
                                              backend=backend, apalache_length=apalache_length or 10,
                                              apalache_timeout=apalache_timeout)
            from ..skeleton.tla import require_scope_covered
            scope = require_scope_covered(root, module, index, v.outcome)
            from ..skeleton.tla import require_agent_action
            require_agent_action(module, v.outcome)      # every backend's exit, Apalache's included
        except Refusal as exc:
            return _refusal(exc)
        out = {**_verdict(v), "notes": notes}
        if scope is not None:
            out["scope"] = scope
        if basis is not None and basis.get("how") != "passed":
            out["deployment_model"] = basis       # chosen without service/profile (or why none was)
        if difference:
            out["profile_difference"] = difference
            out["notes"] = [difference] + list(notes)
        return _with_warnings(_with_trace(out, v, run, module), run, module, cfg)

    @server.tool()
    @_needs_run()
    def publish_module_interface(root: str, bundle: str, interface: str, module_spec: str) -> dict:
        """Publish a module's interface (refused for absent modules and assumed interfaces)."""
        index = build_index(root)
        try:
            b = _bundle(index, bundle)
            module_spec = resolve_spec_path(module_spec, ".tla", root=root, index=index, bundle=b)
            rec = publish_interface(index, b, interface, module_spec=module_spec)
            out = asdict(rec)
            # with a registry, the new version leaves LATEST alone until promoted;
            # recheck lists the dependants pinned to something else.
            out["recheck"] = stale_dependants(root, rec.bundle, rec.version) \
                if registry_for(root) is not None else []
            return out
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def refinement_check(root: str, module: str, cfg: str, interface: str, service: str | None = None,
                         profile: str | None = None, bundle: str | None = None) -> dict:
        """Does the module spec imply its published interface? Checked by TLC as a PROPERTY. The module's
        assumed interfaces resolve from its bundle (``bundle``, or the bundle whose spec directory holds it)."""
        index = build_index(root)
        m = _model(root, service, profile)
        try:
            module, cfg = _paths(root, index, _bundle(index, bundle) if bundle else None, module, cfg)
            interface = resolve_spec_path(interface, ".tla", root=root, index=index,
                                          extra=[state_path(root, "interfaces")])
            client = _bundle(index, bundle) if bundle else _bundle_of_spec(index, module)
            v, _ = check_refinement(module, cfg, interface, profile=m.label() if m else "none",
                                    lib=library(index, client))
        except Refusal as exc:
            return _refusal(exc)
        return _verdict(v)

    @server.tool()
    @_needs_run()
    def bind_interface_client(root: str, provider: str, client: str) -> dict:
        """Record that a client bundle relies on a provider's interface, pinning its version."""
        try:
            return asdict(bind_client(Path(root), provider, client))
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def dependants(root: str, provider: str) -> dict:
        """Who pins a provider's interface: clients with their pinned versions."""
        return {"provider": provider, "dependants": _dependants(root, provider)}

    @server.tool()
    @_needs_run()
    def recheck_plan(root: str, provider: str, version: str) -> dict:
        """The checks to run in this client tree against provider@version."""
        try:
            return _recheck_plan(root, provider, version)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    async def promote_interface(root: str, provider: str, version: str,
                                client_trees: dict | None = None, waive: list[str] | None = None,
                                ctx: Context = None) -> dict:
        """Move a provider's LATEST to a published version: stale dependants with known
        trees re-check first, and any fail or unknown blocks unless waived. ``client_trees``
        maps client root ids to paths; ``waive`` names root ids to waive (each needs the
        person's yes by elicitation, recorded in that tree)."""
        from ..workflow.waivers import record_recheck_waiver
        waived_here: list[str] = []
        try:
            deps = {d["client_root_id"]: d["client"] for d in _dependants(root, provider)}
        except Refusal as exc:
            return _refusal(exc)
        for rid in waive or []:
            tree = (client_trees or {}).get(rid)
            if tree is None:
                return {"refused": "UnknownClientTree",
                        "reason": f"no tree given for client root id {rid}"}
            name = deps.get(rid, rid)
            about = {"provider": provider, "version": version, "client": name, "tree": str(tree)}
            question = (f"Promote {provider}@{version} despite {name}'s failing or unknown "
                        f"re-check in {tree}? A waiver covers this version only.")
            why = _elicitation_ready(ctx) if ctx is not None else "no MCP client: the person cannot be asked here"
            if why:
                _ask_record(root, "promote-waive", about, question, "refused", why)
                return {"refused": "WaiveNeedsThePerson",
                        "reason": f"waiving a re-check needs the person's yes, and they cannot be "
                                f"asked: {why}",
                        "recorded_as_open": True, "waived_so_far": waived_here}
            _ask_record(root, "promote-waive", about, question)
            result = await elicit_text(ctx, question, YesNoAnswer)
            if result.action == "discuss":
                return {"status": "kept", "reason": result.reason, "waived_so_far": waived_here,
                        **_paused_for_discussion(root, "promote-waive", about, question, result,
                                                 "promote_interface")}
            if result.action != "accept" or not result.data.yes:
                _ask_record(root, "promote-waive", about, question, "declined",
                            result.reason if result.action != "accept" else "the person said no")
                return {"status": "kept", "reason": result.reason, "waived_so_far": waived_here}
            try:
                record_recheck_waiver(tree, provider, version,
                                      {**_evidence(ctx, "accept"), "typed": result.typed},
                                      reason=result.data.comment, client=name)
            except Refusal as exc:
                return _refusal(exc)
            waived_here.append(rid)
        try:
            out = _promote(root, provider, version, client_trees)
        except Refusal as exc:
            return _refusal(exc)
        out["waived_here"] = waived_here
        return out

    @server.tool()
    @_needs_run()
    def reproduce_counterexample(root: str, bundle: str, module: str, cfg: str, harness: str,
                                 service: str | None = None, profile: str | None = None,
                                 touched: list[str] | None = None, control: list | None = None) -> dict:
        """Retired: deixon is static-only and never runs the person's code. Every fresh call is refused; only
        replaying a recorded run reaches the replay below. Confirm a counterexample with confirm_counterexample.

        What a recorded run's replay does: run the module spec; replay its counterexample on the real code under
        the deterministic scheduler, then a control; record the reproduction and return a failing test.

        The control defaults to the threads one after another in sorted name order (a deadlock: the
        model's shortest completing schedule); ``control`` overrides it with a serial order or a schedule.
        Serial orders break ties: failure everywhere with two threads in play is still a race; one thread
        only is deterministic; some orders only is ``order_dependent``. The result's ``kind`` is
        ``deterministic``, ``race`` (with a GIL verdict) or ``order_dependent`` (with ``passing_order``).
        A worker exception the ``check`` does not read is a harness error, never a property failure.
        A relative ``harness`` resolves against the spec's directory, then ``root``.

        **One event loop.** A loop harness (``LOOP = True``, or ``async def`` workers) runs its
        workers as tasks of one asyncio event loop in one OS thread (``mode`` "loop"); the schedule picks which task
        resumes at each await, ``CANCEL`` steps cancel a task at its await, and a task that blocks the loop's thread
        is a hang starting "loop-blocked" that names it. Put points at the innermost await of the code under test
        (not inside asyncio); a task's first step is named by a ``# @step`` marker on the worker's ``async def``
        line. ``setup`` and ``check`` may be ``async def``. The spec's ``\\* @loop`` tag names the loop.
        A loop replay's kind is ``ordering`` or ``deterministic``, with ``gil_reachable`` "n/a"; never ``race``.
        Refused on every fresh call (static-only), whatever the evidence policy records.
        """
        try:
            require_running_allowed(root)
        except Refusal as exc:
            return _refusal(exc)
        index = build_index(root)
        model = _model(root, service, profile)
        from ..deploy.model import python_runtime
        try:
            b = _bundle(index, bundle)
            module, cfg = _paths(root, index, b, module, cfg)
            model, _ = _cfg_bound(model, cfg)      # the cfg's Instances, as module_check checks it
            v, run, _ = check_module_spec(index, b, module, cfg, model, touched=touched or [], falsify=False)
            copies = int(v.bounds.get("Instances", "1")) if str(v.bounds.get("Instances", "1")).isdigit() else 1
            control, source = _control(control), "given"
            if run.outcome == "deadlock" and control is None:
                control, source = module_complete_schedule(index, b, module, cfg, model), \
                    "the model's completing schedule (complete_schedule)"
            # the spec lets the replay test whether the failure needs a GIL-unreachable pause
            # the deployment model's runtime judges the replay's pauses too
            rep = reproduce(run, harness, root=root, copies=copies, subject=v.subject, control=control,
                            control_source=source, spec_dir=Path(module).parent, spec=module, cfg=cfg,
                            deployment=model, library=library(index, b),
                            switch_model="py2" if python_runtime(model) == "cpython2-gil" else "cpython3")
        except Refusal as exc:
            return _refusal(exc)
        FindingLog(root).record_reproduction(rep)
        return _reproduction(rep, v, rep.harness or harness, root)

    @server.tool()
    @_needs_run()
    def reproduce_composition_counterexample(root: str, spec: str, cfg: str, harness: str,
                                             control: list | None = None) -> dict:
        """Retired: deixon is static-only and never runs the person's code. Every fresh call is refused; only
        replaying a recorded run reaches the replay below. Confirm with confirm_composition_counterexample.

        What a recorded run's replay does: reproduce_counterexample for a composition spec: run it over the
        published interfaces and replay its counterexample on the real code. A relative ``harness`` resolves against the spec's directory, then
        ``root``. Refused unless every step is one thread's step, the thread a key of the spec's per-thread pc
        (a step parameterised by an order id or a key cannot be bound). A loop harness and the spec's ``@loop``
        tags work as in reproduce_counterexample (one event loop: kind ``ordering`` or ``deterministic``, GIL n/a;
        points at the code's own awaits, first steps (an ``async def`` line marker), serial CANCEL delivery, serial
        orders checked against the spec (``serial_skipped``), async ``setup``/``check`` and import failures as
        there; the harness is never imported in this server's process)."""
        try:
            require_running_allowed(root)
        except Refusal as exc:
            return _refusal(exc)
        from ..compose.composition import _interface_dirs, check_composition
        from ..layout import platform_dir
        try:
            spec, cfg = _paths(root, None, None, spec, cfg)
            v, run = check_composition(spec, cfg, root=root, falsify=False)
            require_thread_steps(run)            # a clean run has no steps; reproduce refuses it
            copies = int(v.bounds.get("Instances", "1")) if str(v.bounds.get("Instances", "1")).isdigit() else 1
            control, source = _control(control), "given"
            if run.outcome == "deadlock" and control is None:
                control = complete_schedule(spec, cfg, library=_interface_dirs(Path(root)) + [platform_dir()])
                source = "the model's completing schedule (complete_schedule)"
            rep = reproduce(run, harness, root=root, copies=copies, subject=v.subject, control=control,
                            control_source=source, spec_dir=Path(spec).parent, spec=spec, cfg=cfg,
                            library=_interface_dirs(Path(root)) + [platform_dir()])
        except Refusal as exc:
            return _refusal(exc)
        FindingLog(root).record_reproduction(rep)
        return _reproduction(rep, v, rep.harness or harness, root)

    def _runtime_judged(conf, model, basis: dict | None) -> dict:
        """Which runtime(s) a confirmation judged, and why: the model's python_runtime and where the model came
        from (``_model_basis``)."""
        judged = [conf.runtime] if conf.runtime != "unknown" else (list(conf.by_runtime) or ["unknown"])
        how = (basis or {}).get("how")
        if model is None:
            why = "no deployment model" + (f" ({basis['note']})" if basis and basis.get("note") else
                                           " (no service/profile passed, no answers file, no stored model)")
            why += ": the runtime is unknown, so each runtime's verdict is given"
        else:
            v = model.values["python_runtime"]
            src = "passed service/profile" if how == "passed" else (basis or {}).get("note", "")
            why = (f"python_runtime {v.value or '(none)'} [{v.status}: {v.source}] of deployment model "
                   f"{model.service}/{model.profile} ({'confirmed' if model.confirmed else 'UNCONFIRMED'}; {src})")
            if conf.runtime == "unknown":
                why += (": not a runtime the switch rules know (cpython-gil, cpython-free-threaded, pypy, "
                        "cpython2-gil), so each runtime's verdict is given")
            gs = model.values["gil_specialisation"]
            if gs.status != "unknown":
                why += (f"; inline specialisation {gs.value or '(none)'} [{gs.status}: {gs.source}] "
                        "(gil_specialisation: decides whether an inline-specialisable call can "
                        "switch threads)")
        out = {"runtimes": judged, "why": why}
        if model is not None:
            out["model"] = f"{model.service}/{model.profile}"
        if how and how != "passed":
            out["chosen"] = how
        if basis and basis.get("candidates"):
            out["candidates"] = basis["candidates"]
        return out

    def _confirmation(conf, v) -> dict:
        out = {"confirmation": conf.to_dict(), "verdict": _verdict(v) if v is not None else None,
               "evidence": conf.evidence, "branch_conditions": BRANCHES_NOTE}
        if conf.verdict != "confirmed":
            out["finding_kind"] = "model-level finding (not statically confirmed: " + conf.verdict + ")"
        elif conf.kind == "deterministic":
            # shown single-threaded
            out["finding_kind"] = DETERMINISTIC
        return out

    @server.tool()
    @_needs_run()
    def generate_alloy_skeleton(root: str, class_ref: str, pattern: str, module: str | None = None,
                                write: bool = False) -> dict:
        """The structural (Alloy) skeleton of one class, Python, Java, Node or Lean, under a structural
        meta-pattern: relational-properties, hierarchy-containment, consistency-coherence, access-control or
        constraint-satisfaction. Its State has the class's containers as relations (a map as ``Elem -> lone Elem``)
        and its integers as Int; one Op_ predicate per public method, with frame conditions; a trace fact citing the
        operations (@code); the pattern's assert with its claim slot. Write the operations' semantics and the assert,
        then alloy_check it (mode "code"). ``write`` puts it in the class's bundle spec directory as
        ``<module>.als``, where review_diff re-checks it; else the text comes back and nothing is written."""
        from ..skeleton.alloy import generate
        from ..layout import module_spec_dir
        java = _java_inputs(root)
        node = _node_inputs(root) if java is None else None   # Node (Go keeps the old path: its own gap)
        lean = _lean_inputs(root) if java is None and node is None else None
        index = java.index if java is not None else node.index if node is not None \
            else lean.index if lean is not None else build_index(root)
        try:
            sk = generate(index, class_ref, pattern=pattern, module=module)
        except Refusal as exc:
            return _refusal(exc)
        out = {"module": sk.name, "text": sk.text, "fields": sk.elements["fields"],
               "operations": sk.elements["operations"], "omitted": list(sk.skipped)}
        if write:
            from ..skeleton.regen import require_preserved, write_snapshot
            sym = index.resolve(class_ref)
            d = module_spec_dir(index, (sym.module,))
            d.mkdir(parents=True, exist_ok=True)
            path = d / f"{sk.name}.als"
            if path.exists():
                try:
                    require_preserved(root, path)
                except Refusal as exc:
                    return _refusal(exc)
            path.write_text(sk.text)
            write_snapshot(root, path, sk.text)
            out["path"] = str(path)
        return out

    @server.tool()
    @_needs_run("base_root")
    def lazy_check(base_root: str, head_root: str, budget: StrictInt = 3, proposal: str | None = None) -> dict:
        """The lazy check: for the slice proposals a change touches (base -> head, as review_diff's
        touched_proposals, which flags the proposals new with the change too), the first ``budget`` unscreened ones
        (or the named ``proposal``, any of the head tree's): a per-slice skeleton of
        the head tree, written under <head>/.deixon/lazy/<id>/, with the property templates and questions of the
        proposal's meta-patterns and the touched functions. Nothing is checked: refine the skeleton
        (deixon_engine/skills/model-slice.md), then tla_check it and confirm_on_both. A flag is not a finding."""
        from ..catalogue import CatalogueError, by_id
        from ..index.tree import tree_index
        from ..review.diff import touched_symbols
        from ..review.lazy import pick
        from ..review.touched import base_proposals, named_proposal, touched_proposals
        from ..layout import decisions_from
        base_i, head_i = tree_index(Path(base_root)), tree_index(Path(head_root))
        with decisions_from(head_root, base_root):        # statuses and answers are the base's
            flags = touched_proposals(head_root, head_i, touched_symbols(base_i, head_i),
                                      base_proposals=base_proposals(base_root, base_i))   # new ones flagged
        picked = pick(flags["proposals"], budget, proposal)
        if proposal and not picked:                         # any head proposal may be named
            named = named_proposal(head_root, head_i, proposal)
            picked = [named] if named else []
        out = []
        for f in picked:
            sym = head_i.symbols.get(f["functions"][0]) if f["functions"] else None
            entry = {"id": f["id"], "track": f["track"], "touched_by": f["touched_by"], "how": f["how"],
                     "properties": f["properties"]}
            if f["track"] == "structural":                     # an Alloy model on each tree, not a TLA+ slice
                entry.update(_structural_lazy(base_root, head_root, f))
            elif sym is None:
                out.append({**entry, "refused": "the proposal's functions are not in the head tree"})
                continue
            else:
                sk = generate_skeleton(root=head_root, bundle=sym.module, functions=f["functions"],
                                       module=_slice_module_name(f))      # named from the slice, not its bundle
                if sk.get("refused"):
                    entry.update(refused=sk["refused"], reason=sk.get("reason"))
                else:
                    d = state_path(head_root, "lazy", f["id"])
                    d.mkdir(parents=True, exist_ok=True)
                    (d / f"{sk['module']}.tla").write_text(sk["text"])
                    entry.update(module=sk["module"], path=str(d / f"{sk['module']}.tla"), text=sk["text"],
                                 bundle=sym.module, placeholders=sk.get("placeholders"))
            templates = []
            for m in f.get("meta_patterns", []):
                try:
                    mp = by_id(m)
                except CatalogueError:
                    continue
                templates.append({"meta_pattern": m, "template": mp.template, "questions": list(mp.questions)})
            entry["templates"] = templates
            out.append(entry)
        return {"slices": out, "touched": flags["note"],
                "next": "refine each skeleton into the property, tla_check it, then confirm_on_both(base_root, "
                        "head_root, bundle, spec, cfg, proposal); a structural slice (kind alloy): write each tree's "
                        "operations (head adds the touched callers' paths) and the claim, then alloy_on_both(base_root, "
                        "head_root, base_model, head_model, proposal)"}

    @server.tool()
    @_needs_run("base_root")
    def alloy_on_both(base_root: str, head_root: str, base_model: str, head_model: str,
                      proposal: str | None = None) -> dict:
        """A structural lazy check's verdict: alloy_check (mode "code") on the base tree's model and on the head
        tree's (paths relative to each root, or absolute). A side is violated (a counterexample), holds, or open (a
        refusal, a lint rejection, an error). Classes the pair as confirm_on_both does, violated standing for confirmed:
        introduced (violated only at head), fixed (only at base), existing (both), neither, or open. Appends the result
        to <head>/<state folder>/slices/lazy.jsonl (with ``proposal``), which review's touched_proposals reads.
        Model-level only: a structural finding is never reproduced on code (static-only)."""
        from ..review.lazy import classify, record
        sides = {}
        for side, root, model in (("head", head_root, head_model), ("base", base_root, base_model)):
            path = Path(model) if Path(model).is_absolute() else Path(root) / model
            r = alloy_check(model=str(path), mode="code")
            outcome = None if r.get("refused") else r.get("outcome")
            verdict = {"violated": "violated", "clean": "holds"}.get(outcome, "open")
            cex = next(iter((r.get("counterexample") or {}).values()), {}).get("lines")
            sides[side] = {"verdict": verdict, "outcome": outcome, "violated": r.get("violated"),
                           "counterexample": cex, "reason": r.get("reason") or r.get("refused")}
        sure = {"violated": "confirmed", "holds": "refuted"}
        cls = classify(sure.get(sides["head"]["verdict"]), sure.get(sides["base"]["verdict"]))
        rec = record(head_root, {"id": proposal, "kind": "alloy", "class": cls,
                                 "head": sides["head"]["verdict"], "base": sides["base"]["verdict"]})
        return {"class": cls, "evidence": "model-level (Alloy): never reproduced on code under the static-only rulings",
                "head": sides["head"], "base": sides["base"], "recorded": str(rec)}

    @server.tool()
    @_needs_run("base_root")
    def confirm_on_both(base_root: str, head_root: str, bundle: str, spec: str, cfg: str,
                        proposal: str | None = None) -> dict:
        """The lazy check's verdict: confirm one spec's counterexample statically on the head tree and on the
        base tree (``spec``/``cfg`` are paths relative to the head root; base always gets head's current copy at the
        same place, replacing a differing one, and ``base_copy`` says which). Classes the pair: introduced (confirmed only at head), fixed (only at base), existing (both),
        neither, or open (a side uncertain, mismatch or refused). Appends the result to
        <head>/.deixon/slices/lazy.jsonl (with ``proposal`` when given), which review's touched_proposals reads."""
        import shutil
        from ..review.lazy import classify, record
        sides, copied = {}, {}
        for side, root in (("head", head_root), ("base", base_root)):
            for rel in (spec, cfg):
                src, dst = Path(head_root) / rel, Path(root) / rel
                if side != "base" or not src.exists():
                    continue
                # base always confirms head's spec; a copy left by an earlier run would be stale
                if not dst.exists():
                    copied[rel] = "copied"
                elif dst.read_bytes() != src.read_bytes():
                    copied[rel] = "replaced (base's copy differed)"
                else:
                    copied[rel] = "same"
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, dst)
            r = confirm_counterexample(root=root, bundle=bundle, module=str(Path(root) / spec),
                                       cfg=str(Path(root) / cfg))
            c = r.get("confirmation") or {}
            sides[side] = {"verdict": c.get("verdict") or r.get("refused"), "id": c.get("id"),
                           "reasons": c.get("reasons") or ([r.get("reason")] if r.get("reason") else []),
                           "evidence": c.get("evidence")}
        cls = classify(sides["head"]["verdict"], sides["base"]["verdict"])
        rec = record(head_root, {"id": proposal, "spec": spec, "class": cls,
                                 "head": sides["head"]["verdict"], "base": sides["base"]["verdict"]})
        return {"class": cls, "head": sides["head"], "base": sides["base"], "recorded": str(rec), "base_copy": copied}

    @server.tool()
    @_needs_run()
    def confirm_counterexample(root: str, bundle: str, module: str, cfg: str, service: str | None = None,
                               profile: str | None = None) -> dict:
        """Statically confirm a module spec's counterexample against the code, without running anything:
        runs the spec to get TLC's trace, then checks each preemption and each step's writes against
        the code. A confirmed result carries `minimal_bounds` beside the trace: the smallest numeric
        cfg bounds at which the same violation still reproduces, or the original bounds with a note saying
        the search stopped. It never changes the verdict. Steps are located by @at tags or <Spec>.points.json. Returns confirmed / refuted /
        uncertain with reasons, assumptions and open questions; branch conditions are checked only in
        part. A confirmed result is "statically confirmed" evidence. The runtime is judged from the
        deployment model (service/profile), else the answers file, else the stored model, else unknown
        with both verdicts; ``runtime_judged`` says what was judged. On Go trees no runtime is judged.
        ``@loop`` threads are judged by the asyncio rules (model-slice-python skill, "One event loop")."""
        from ..confirm import confirm_counterexample as _confirm
        from ..deploy.model import gil_specialisation, python_runtime
        from ..security.admission import refuse_non_java
        inputs, lang = _inputs_for(root)
        index = inputs.index if inputs is not None else build_index(root)
        try:
            from ..confirm_lean import refuse_if_weak_tree
            refuse_if_weak_tree(root, inputs=inputs, lang=lang)
            model, basis = _model_basis(root, service, profile, index)
            b = _bundle(index, bundle)
            module, cfg = _paths(root, index, b, module, cfg)
            from ..skeleton.regen import require_no_pending_revisits
            require_no_pending_revisits(module, index)
            from ..skeleton.tla import require_classified
            require_classified(module, cfg)
            from ..skeleton.tla import require_claims
            require_claims(module, cfg)
            from ..skeleton.tla import require_code_tags
            require_code_tags(module)
            model, _ = _cfg_bound(model, cfg)      # the cfg's Instances, as module_check checks it
            v, run, _ = check_module_spec(index, b, module, cfg, model, falsify=False)
            if lang == "java":              # Java's checks, through the query interface
                from ..confirm_java import confirm_counterexample as _confirm_java
                from ..queries import JavaQueries
                conf = _confirm_java(JavaQueries(root), run, module, cfg, subject=v.subject)
                # recorded by _with_admission, after the admission it is handed has been read
                return _with_admission(_confirmation(conf, v), root, module, cfg)
            if lang == "go":                # Go's checks, through the same interface
                from ..confirm_go import confirm_counterexample as _confirm_go
                from ..queries import GoQueries
                conf = _confirm_go(GoQueries(root), run, module, cfg, subject=v.subject)
                refuse_non_java(root, module, "go")        # a manifest naming this spec: Java-only
                FindingLog(root).record_confirmation(conf)
                return _confirmation(conf, v)
            if lang == "node":            # Node's checks, through the same interface
                from ..confirm_node import confirm_counterexample as _confirm_node
                from ..queries import NodeQueries
                conf = _confirm_node(NodeQueries(root), run, module, cfg, subject=v.subject)
                refuse_non_java(root, module, "node")      # a manifest naming this spec: Java-only
                FindingLog(root).record_confirmation(conf)
                return _confirmation(conf, v)
            if lang == "lean":            # Lean's checks, through the same interface
                from ..confirm_lean import confirm_counterexample as _confirm_lean
                from ..queries import LeanQueries
                conf = _confirm_lean(LeanQueries(root), run, module, cfg, subject=v.subject)
                refuse_non_java(root, module, "lean")      # a manifest naming this spec: Java-only
                FindingLog(root).record_confirmation(conf)
                return _confirmation(conf, v)
            # the re-check of whether the failure needs a pause is bound to the same deployment
            # profile and published interfaces the spec was checked under
            answers, facts = _sharing_answers(root, index)
            conf = _confirm(index, run, module, cfg, runtime=python_runtime(model), answers=answers,
                            subject=v.subject, deployment=model, library=library(index, b),
                            gil_profile=gil_specialisation(model),
                            **({"facts": facts} if facts is not None else {}))
            refuse_non_java(root, module, "python")     # a manifest naming this spec: Java-only
        except Refusal as exc:
            return _refusal(exc)
        FindingLog(root).record_confirmation(conf)
        out = _confirmation(conf, v)
        if model is not None or basis is not None:
            out["runtime_judged"] = _runtime_judged(conf, model, basis)
        return out

    @server.tool()
    @_needs_run()
    def confirm_composition_counterexample(root: str, spec: str, cfg: str, service: str | None = None,
                                           profile: str | None = None) -> dict:
        """confirm_counterexample for a composition spec: run it over the published interfaces, then check its
        counterexample against the code statically. Refused unless every step is one thread's step, the thread a
        key of the spec's per-thread pc. Steps are located by @at tags or <Spec>.points.json beside the spec."""
        from ..compose.composition import check_composition
        from ..confirm import confirm_counterexample as _confirm
        from ..deploy.model import gil_specialisation, python_runtime
        try:
            from ..confirm_lean import refuse_if_weak_tree
            # Revisit site 1 of 2 (step-2 review, condition 3): this one takes elaborated passthrough. A
            # text-read Lean tree still refuses here by what it is; with a person-exported document the
            # gate opens and the checks below run over Lean's own query interface.
            inputs, lang = _inputs_for(root)
            refuse_if_weak_tree(root, inputs=inputs, lang=lang)
            model, basis = _model_basis(root, service, profile)
            spec, cfg = _paths(root, None, None, spec, cfg)
            v, run = check_composition(spec, cfg, root=root, falsify=False)
            require_thread_steps(run)
            if lang == "lean":          # Lean's checks, through the same interface the module path uses
                from ..confirm_lean import confirm_counterexample as _confirm_lean
                from ..queries import LeanQueries
                conf = _confirm_lean(LeanQueries(root), run, spec, cfg, subject=v.subject)
            else:
                index = build_index(root)
                answers, facts = _sharing_answers(root, index)
                conf = _confirm(index, run, spec, cfg, runtime=python_runtime(model), answers=answers,
                                subject=v.subject, deployment=model,
                                gil_profile=gil_specialisation(model),
                                **({"facts": facts} if facts is not None else {}))
        except Refusal as exc:
            return _refusal(exc)
        FindingLog(root).record_confirmation(conf)
        out = _confirmation(conf, v)
        if model is not None or basis is not None:
            out["runtime_judged"] = _runtime_judged(conf, model, basis)
        return out

    @server.tool()
    @_needs_run()
    def confirm_alloy_instance(root: str, model: str, check: str) -> dict:
        """Statically confirm an Alloy code-model's counterexample against the code, without running anything:
        runs the model through alloy_check (mode "code") to get the violating check's instance, then maps every
        atom and field through the model's -- @code tags to index symbols, attributes each trace step to the Op_
        whose frame it fits, and checks each step's method and writes against the code. Returns confirmed /
        refuted / uncertain with the reasons; op-sequence adjacency is beyond the per-op bound (not_checked). A
        confirmed result is evidence "statically confirmed" (report_finding with confirmation_id and status
        'structural defect'). Allowed under a static-only evidence policy. Only skeleton-trace models
        (util/ordering over State) are confirmed; anything else is uncertain, never refused."""
        from ..confirm_alloy import confirm_alloy_instance as _confirm_alloy
        from ..repro import STRUCTURAL_LABEL
        try:
            from ..confirm_lean import refuse_if_weak_tree
            from ..index.lean import is_lean_tree
            if is_lean_tree(root):
                # Revisit site 2 of 2 (step-2 review, condition 3): this refusal STAYS. The condition's
                # trigger was "until typed fields land", and they have landed (the exporter emits
                # structures' field types, so a Lean Alloy *skeleton* now generates through this same
                # choke) — but instance confirmation needs more than the skeleton: it attributes each
                # trace step to the `Op_` whose frame fits, and Lean has no mechanical `Op_` bodies
                # (skeleton/alloy.py's Lean arm emits stubs), so every step would be unattributable.
                # Lifting this is the Alloy side of the Lean track, not part of step 2. Tree-only, so no
                # extraction runs before this refusal.
                refuse_if_weak_tree(root)
            als, _ = _paths(None, None, None, model, None, ".als")
            inputs, _ = _inputs_for(root)
            index = inputs.index if inputs is not None else build_index(root)
            _, facts = _sharing_answers(root, index)
            if facts is None:
                from ..index.concurrency import concurrency_facts
                facts = concurrency_facts(index)
            conf = _confirm_alloy(index, facts, als, check)
        except Refusal as exc:
            return _refusal(exc)
        FindingLog(root).record_confirmation(conf)
        out = {"confirmation": conf.to_dict(), "evidence": conf.evidence}
        if conf.verdict != "confirmed":
            out["finding_kind"] = "model-level finding (not statically confirmed: " + conf.verdict + ")"
        else:
            out["finding_kind"] = STRUCTURAL_LABEL
        return out

    @server.tool()
    @_needs_run()
    async def answer_sharing_question(root: str, question_id: str, ctx: Context = None) -> dict:
        """Ask the person one sharing question — is one object of this class used by several threads at once?
        — by elicitation, and record the answer for static confirmations. ``question_id`` is a concurrency
        facts question (Q<n>) or one a confirmation listed (sharing:<class>). ``loop:<class>`` asks a project event
        loop's question ("are its callbacks and hand-offs called only from the loop's thread?", yes/no) and
        stores it for the facts and confirmations, as ``answer_question`` does. The answer comes from the person,
        never from the agent."""
        from ..sharing import SharingAnswers, resolve_question
        if question_id.startswith("loop:"):
            return await answer_question(root, question_id, ctx)
        h = headless_answer("answer_sharing_question", {"root": root, "question_id": question_id},
                            elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        try:
            owner, text = resolve_question_fast(root, question_id)
        except Refusal as exc:
            return _refusal(exc)
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, "sharing", {"owner": owner}, text, "refused", why)
            return {"status": "open", "reason": why, "recorded_as_open": True}
        _ask_record(root, "sharing", {"owner": owner}, text)
        result = await elicit_text(ctx, text, SharingAnswer)              # text forms only
        if result.action == "discuss":
            return {"status": "open", "reason": result.reason,
                    **_paused_for_discussion(root, "sharing", {"owner": owner}, text, result,
                                             "answer_sharing_question")}
        if result.action != "accept":
            _ask_record(root, "sharing", {"owner": owner}, text, "declined", result.reason)
            return {"status": "open", "reason": result.reason}
        try:
            rec = SharingAnswers(root).record(owner, text, result.data.shared, result.data.comment,
                                              via="elicitation",
                                              elicitation={**_evidence(ctx, "accept"), "typed": result.typed})
        except Refusal as exc:
            return _refusal(exc)
        return {"status": "answered", "about": owner, "question": text, "shared": rec["shared"]}

    @server.tool()
    @_needs_run()
    async def answer_question(root: str, question_id: str, ctx: Context = None) -> dict:
        """Ask the person one typed question by elicitation and store the answer, keyed by its stable
        subject. ``question_id``: ``QP<n>`` (a process start's method, or an unresolved target's
        function); ``QL<n>`` (is the lock one object, held around both accesses? yes/no);
        ``loop:<class>`` (yes/no); ``option:<name>``, ``usage:``/``F2:``, ``lifecycle:``, or a bare
        subject; ``progress:``/``F4:`` and ``failure:``/``F5:`` drive the skeleton's fairness and
        failure scaffold (kinds in ``temporal_questions``). With ``.deixon/answers.yaml`` present,
        its answer is recorded instead, labelled with its client."""
        h = headless_answer("answer_question", {"root": root, "question_id": question_id},
                            elicitable=_elicitation_ready(ctx) is None)
        if h is not None:
            return h
        try:
            subject, kind, text = resolve_typed_fast(root, question_id)
        except Refusal as exc:
            return _refusal(exc)
        about = {"subject": subject}
        if (why := _elicitation_ready(ctx)):
            _ask_record(root, "question", about, text, "refused", why)
            return {"status": "open", "subject": subject, "reason": why, "recorded_as_open": True}
        _ask_record(root, "question", about, text)
        schema, value_of = _typed_schema(kind, subject)
        result = await elicit_text(ctx, text, schema)                     # text forms only
        if result.action == "discuss":
            return {"status": "open", "subject": subject, "reason": result.reason,
                    **_paused_for_discussion(root, "question", about, text, result, "answer_question")}
        if result.action != "accept":
            _ask_record(root, "question", about, text, "declined", result.reason)
            return {"status": "open", "subject": subject, "reason": result.reason}
        try:
            rec = QuestionAnswers(root).record(subject, text, value_of(result.data),
                                               getattr(result.data, "comment", ""), via="elicitation",
                                               elicitation={**_evidence(ctx, "accept"), "typed": result.typed})
        except Refusal as exc:
            return _refusal(exc)
        return {"status": "answered", "subject": subject, "kind": kind, "question": text, "answer": rec["answer"]}

    @server.tool()
    @_needs_run()
    def option_checklist(root: str, functions: list[str] | None = None, limit: StrictInt = 40) -> dict:
        """F1, the options checklist: behaviour-changing options read statically -- keyword defaults of public entry
        points (constructors included), command-line flags (argparse, click), environment variables, settings
        constants -- that a branch test or a wait/timer in project code reads, each with its code default and
        ``file:line``, the guards (function, line, test) and ``reach``: the race-candidate state accessed under the
        guarded branch, and the guarded functions. ``functions`` keeps the options guarding those functions. Also
        returns the first look's F1 question ("which do you set to non-default values?") and the answers stored
        (``answer_question(root, 'option:<name>')`` or ``options:`` in .deixon/answers.yaml)."""
        from ..deploy.options import f1_question, option_checklist as _options
        from ..index.go import is_go_tree
        from ..index.java import is_java_tree
        from ..index.node import is_node_tree
        try:
            if is_java_tree(root):            # system properties, environment variables, property keys
                from ..deploy.java_options import java_option_checklist
                from ..facts.raw import inputs_from_raw
                from ..index.java import extract
                raw = extract(root)
                out = java_option_checklist(raw, inputs_from_raw(raw, root).facts, functions=functions, limit=limit)
            elif is_go_tree(root):            # F1 needs guards; the Go extractor reads none
                from ..deploy.options import go_option_checklist
                return go_option_checklist()
            elif is_node_tree(root):          # F1 needs guards; the Node extractor reads none
                from ..deploy.options import node_option_checklist
                return node_option_checklist()
            else:
                facts = static_concurrency_facts(build_index(root))
                out = _options(facts, functions=functions, limit=limit)
        except Refusal as exc:
            return _refusal(exc)
        out["question"] = f1_question(out)
        answered = {k[len("option:"):]: {"value": v["answer"], "by": answered_by(v)}
                    for k, v in QuestionAnswers(root).all().items() if k.startswith("option:")}
        from ..deploy.answers import unlisted_by, unlisted_default
        un = unlisted_default(root)
        if un is not None:
            # options the file does not list are answered "default" (each with its code default)
            for r in out.get("options") or []:
                if r["name"] not in answered:
                    answered[r["name"]] = {"value": "default", "code_default": r["default"], "by": unlisted_by(un),
                                           "unlisted": True}
            dep = getattr(facts, "deployment", None) or {}
            out["unlisted"] = {"answer": "default", "by": unlisted_by(un),
                               "note": "every option the answers file does not list is at its code default: read it "
                                       "as 'default (answered)', not 'not stated'. It makes code inactive only where "
                                       "the default is unambiguous and the option is a setting (not a keyword "
                                       "default callers pass, not runtime state)",
                               **{k: v for k, v in (dep.get("options_unlisted") or {}).items()
                                  if k in ("acted_on", "ambiguous_not_answered")}}
        if answered:
            out["answered"] = answered
            dep = getattr(facts, "deployment", None) or {}
            # what the answered values do (deploy/effects.py): the code regions they make inactive, and the
            # guards whose evaluation is ambiguous (recorded, never acted on)
            out["inactive"] = dep.get("inactive", [])
            out["ambiguous"] = dep.get("ambiguous", [])
        return out

    @server.tool()
    @_needs_run()
    def usage_questions(root: str) -> dict:
        """F2, the usage and lifecycle contract: the sharing questions grouped by the public object a user holds
        (a Pool, a Connection, a Server), not by internal class. Per object: (a) ``usage:<object>``: is one used from
        several threads, tasks of one event loop, both, or neither; (b) ``lifecycle:<object>`` (when it has a close,
        stop, shutdown or cancel method): is that called from another thread or task while it is in use, or by two
        callers at once. ``covers`` lists the sharing questions (Q<n>) each answers: an answer of threads/both
        answers them yes, none/loop answers them no, for the static confirmations. ``residual``: sharing questions
        no public object reaches, still asked per class. Answer with ``answer_question`` (or ``usage:`` in
        .deixon/answers.yaml)."""
        from ..deploy.usage import usage_questions as _usage
        inputs, lang = _inputs_for(root)
        fams = None
        try:
            facts = inputs.facts if inputs is not None else static_concurrency_facts(build_index(root))
            if lang == "python" and _has_usage_answers(root):
                # raw-facts carve-out: derived_report needs accesses() (still engine-only),
                # so answered trees stay native until accesses converges.
                facts = static_concurrency_facts(build_index(root))
            if lang == "go":   # Go families from the extractor's facts
                from ..deploy.go_usage import go_families
                fams = go_families(root, facts=facts)
            elif lang == "java":    # public objects from the extractor's facts
                from ..deploy.java_usage import java_families
                fams = java_families(root, facts=facts)
            elif lang == "node":    # Node families from the extractor's facts
                from ..deploy.node_usage import node_families
                fams = node_families(root, facts=facts)
            out = _usage(facts, fams)
        except Refusal as exc:
            return _refusal(exc)
        qa = QuestionAnswers(root).all()
        for o in out["objects"]:
            for q in o["questions"]:
                if q["subject"] in qa:
                    q["answered"] = {"answer": qa[q["subject"]]["answer"], "by": answered_by(qa[q["subject"]])}
        sc = (getattr(facts, "deployment", None) or {}).get("scope")
        if sc:
            # the deployment's scope (deploy/effects.py): unused classes are no objects; their questions are gone
            out["scope"] = {"entries": [{k: e[k] for k in ("entry", "status", "by")} for e in sc["entries"]],
                            "questions_removed": sc.get("questions_removed", []), "unmatched": sc.get("unmatched", [])}
        lt = (getattr(facts, "deployment", None) or {}).get("loop_threads")
        if lt:
            out["loop_threads"] = lt                  # who runs each answered object's loop, and its effect
        if any(k.startswith(("usage:", "lifecycle:")) for k in qa):
            from ..deploy.usage import derived_report
            rep = derived_report(facts, qa, fams)
            # which classes the answers settle, and which an answered object reaches only through the library's own
            # threads or an attribute (no derived answer: the user's threads are not the library's)
            out["derived"] = {owner: {k: r[k] for k in ("shared", "lifecycle", "threads", "via_methods",
                                                          "derived_from") if k in r}
                              for owner, r in sorted(rep["records"].items())}
            out["not_derived"] = rep["not_derived"]
        return out

    @server.tool()
    @_needs_run()
    def temporal_questions(root: str) -> dict:
        """F4 and F5, the temporal questions (deployment questions, step 3). F4, progress and timeouts: the public
        operations that wait or end work (close, stop, join, result ..., or a ``timeout`` defaulting to None), each
        asked "must it return once called: yes, yes within N seconds, or no?" (``progress:<op>``). F5, the failure
        model: which failures the code must survive (``failure:<kind>``: worker_kill, conn_drop, partition,
        peer_restart, process_restart, hostile_peer yes/no; sigterm drain / kill / no), each with a best guess from
        the code. Answer with ``answer_question`` (or ``progress:`` / ``failure:`` in .deixon/answers.yaml); a
        per-slice skeleton then puts the operations callers expect to return under weak fairness, with a candidate
        liveness property, and gives each failure answered yes a placeholder action."""
        try:
            java = _java_inputs(root)       # a Java tree's methods, not a Python index of it
            out = _temporal_questions(root, java.index if java is not None else build_index(root))
        except Refusal as exc:
            return _refusal(exc)
        af = None
        try:
            load_answers_file(root)
        except AnswersFileError as exc:
            af = str(exc)
        if af:
            out["answers_file_refused"] = af
        return out

    @server.tool()
    @_needs_run()
    def nfr_questions(root: str, service: str = "system", profile: str = "default",
                      language: str = "python") -> dict:
        """Greenfield spec-shaping assumptions owed to the person (requirements mode, NFR pass). Creates the
        all-unknown greenfield proposal when missing (no code to infer from) and lists every owed dimension with
        its question and what it shapes in the specs. Ask each through ``ask_deployment_question``,
        defaults-first: state your guess with its basis and impact, then record the person's answer or correction.
        Only values that shape specs are recorded; raw metrics (users, req/s, nines, ms) are asked in user units
        but never stored."""
        from ..deploy.model import DeploymentModel, NFR_WHY, QUESTIONS
        from ..refine.nfr import is_deferred
        if language not in ("python", "java"):
            return {"refused": "Refusal", "reason": f"language must be 'python' or 'java', got {language!r}"}
        st = DeploymentStore(root)
        if not st.path(service, profile).exists():
            st.save_proposal(DeploymentModel.greenfield(service, profile, language))
        try:
            m = st.load(service, profile)
        except Refusal as exc:
            return _refusal(exc)
        if m.kind != "greenfield":
            return {"refused": "Refusal",
                    "reason": f"{service}/{profile} is a {m.kind} model, not a greenfield one"}
        owed = [{"dimension": d, "question": QUESTIONS[d], "shapes": NFR_WHY.get(d, "")}
                for d in m.unknown()]
        done = [{"dimension": d, "value": m.values[d].value, "source": m.values[d].source,
                 "deferred": is_deferred(m.values[d].value)}
                for d in m.dimensions() if d not in m.unknown()]
        return {"service": service, "profile": profile, "language": m.language, "confirmed": m.confirmed,
                "label": m.label(), "owed": owed, "answered": done,
                "how": "defaults-first: for each owed dimension state your guess, its basis and what it shapes, "
                       "then ask_deployment_question; the person's answer (approval or correction) is recorded."}

    @server.tool()
    @_needs_run()
    def data_model_check(root: str) -> dict:
        """Layer 2: generate the Alloy data model from the schema (facts cite their sources) and check what
        the code assumes: dangling references, unenforced cardinalities, schema/code contradictions."""
        from ..datamodel.model import check_data_model
        try:
            return asdict(check_data_model(build_index(root)))
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def first_look_status(root: str) -> dict:
        """Where the run stands in the first-look's ordered steps: step 0 standing (the static-only
        rule, verified per report), steps 1-4 reached or owed, and the next call. Each ordering tool
        records its step when it runs; this tool only reads."""
        from ..survey.firstlook import status
        return status(root)

    @server.tool()
    @_needs_run()
    def first_look_report(root: str, service: str | None = None, profile: str | None = None) -> dict:
        """The first look within the policy budget: bugs, model-level findings, structural
        weaknesses, coverage map. Checker time covers this call's checks only; unchanged specs are
        not re-run (verdict ``cached``, free). ``service`` defaults to the root name; ``profile``
        as for the other tools. Control checks list under ``depth.controls``; a deadlock needs an
        explaining finding on the same spec; ``beyond_budget`` entries are owed to the next sweep,
        not gaps."""
        from ..survey.report import first_look
        try:
            return first_look(root, service, profile=profile)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def next_sweep_modules(root: str) -> dict:
        """Which modules the periodic budgeted sweep should examine next, and why. ``owed_proposals`` lists
        the owed due items beside them: owed skips from earlier runs plus lapsed settlements, oldest first,
        five per track, the page turning once per run that recorded a choice. A lapse is computed on the index
        ``propose_slices`` hashed on (the language's own), so unchanged code never reads as lapsed."""
        from ..survey.refutations import owed_due, saved_lapsed
        from ..survey.report import next_sweep
        try:
            due = next_sweep(root, index=build_index(root))
            # a lapse compares against the hash propose_slices recorded, so it reads the same index propose
            # reads: the language's own (Java/Go/Node/Lean extractor, Python's emitter), never the Python index
            _, lapse_index = _proposal_index(root)
            return {"due": due, "owed_proposals": owed_due(root, saved_lapsed(root, lapse_index))}
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run("root")
    def check_extern_seam(root: str, c_dirs: list[str] | None = None) -> dict:
        """The Lean<->C `@[extern]` seam: every extern declaration paired with its C function, arity and
        basic type families checked. Returns the buckets (ok, mismatch, unpaired either side, duplicate
        and unparseable C, needs-human) with ``passed`` and the gate ``failures`` (mismatch, unpaired
        Lean, duplicate C). ``c_dirs`` defaults to the tree's ``c/``. Refused off a Lean tree, or when
        no C dir exists."""
        from ..review.lean_seam import SeamRefused, check, gate
        inputs, lang = _inputs_for(root)
        if lang != "lean" or inputs is None:
            return _refusal(Refusal(f"not a Lean tree: {root}"))
        from ..index.lean import extract
        doc = extract(root)
        dirs = [Path(root) / d for d in (c_dirs or ["c"])]
        live = [d for d in dirs if d.is_dir()]
        if not live:
            return _refusal(Refusal(f"no C sources: none of {', '.join(c_dirs or ['c'])} exists under {root}"))
        try:
            report = check(doc, live)
        except SeamRefused as exc:
            return _refusal(exc)
        failures = gate(report)
        return {"passed": not failures, "failures": failures, "report": report}

    @server.tool()
    @_needs_run("base_root")
    def review_diff(base_root: str, head_root: str, service: str, profile: str | None = None,
                    store: str | None = None, intent_path: str | None = None,
                    delta_spec: str | None = None) -> dict:
        """Review a change between two trees: spec diff in plain words, re-checks under the profile, the
        implications of each property broken or restored (its claim, the counterexample as steps and a plain-words
        scenario, the code it runs through, a NOT EXECUTED test outline), the
        interface-stability stop rule, client re-checks, drift, unmodelled change, deployment changes.
        ``golden`` is what the approved golden store claims about this change, and it is the first block to read:
        its ``state`` (absent, slices-only, current, behind, unrelated, unverified), the sha256 ``digest`` of the
        store bytes and the ``ref`` it was approved at, ``claim`` ("none" when the review makes no golden claim), and
        every ``items`` entry with its tier. ``store`` names the store file; absent, the repository's registered
        pointer is read. No store at all is said first and refuses nothing; a store that does not parse, or holds
        neither slices nor properties, is refused; a store holding slices but no curated property says nothing in this
        review can refuse the change; and a curated property that held at approval and confirms a defect at head, the
        base being clean, refuses the review. The review never writes the store.
        ``findings`` is the tool's findings for this change, rendered by the finding contract's renderer:
        the seven blocks (introduced, in-touched, outside, unknown, suppressed, gone) with every count, each
        row's relation and address, and the six equations that must close — refused when the stored round
        carries no handed-in count (E2's denominator) or when an equation does not balance, because a count
        printed without its denominator is a claim exceeding its evidence. The round it renders is
        recorded with its handed-in count when no round record holds it yet, because that number is the next
        round's E2 denominator. With no stored sighting the block says so, and an empty block is not a claim
        that the change is clean.
        ``intent_path`` (slice d) names the change's intent record; when given, the review carries a
        ``provenance`` block: the requirement <-> property map (every item to its property binding and verdict, or
        labelled unformalizable with the person's yes), every finding mapped to the intent item that requests it or
        labelled ``unrequested change``, and the recorded gaps/questions/answers from the refinement loop. An
        unreadable or invalid intent record refuses the review; absent, the block is ``None`` and nothing is mapped.
        ``delta_spec`` (slice c) names the delta requirement model spec (a TLA+ module, its cfg beside it) that
        justifies a feature's new behaviour; with it, the behaviour comparison becomes the three-way
        ``head ⊆ base ∪ delta`` check and an unjustified new behaviour is reported as a side-effect candidate.
        The review is recorded under the base root; workflow_done refuses while no passing
        report covers it (check_review_report). A body-only edit to an existing hand-written spec
        element whose ``@code`` references are unchanged is classified as a spec-only change rather
        than refused; refused when the head specs change generated elements, re-target ``@code``
        symbols or add/remove elements the code diff does not justify."""
        from ..review.diff import review
        from ..review.report import record_review, review_id
        try:
            out = review(base_root, head_root, service=service, profile=profile, store=store,
                         intent=intent_path, delta_spec=delta_spec)
            out["findings"] = _contract_review_block(base_root, head_root)
        except Refusal as exc:
            return _refusal(exc)
        out["review_id"] = record_review(base_root, out)["id"]
        return out

    @server.tool()
    @_needs_run("base_root")
    def check_review_report(base_root: str, head_root: str, service: str, report: dict,
                            profile: str | None = None, store: str | None = None) -> dict:
        """Gate the review's plain-words report: re-runs the review from the roots and checks that every
        property it breaks or restores has exactly one sentence citing its scenario, quoting its claim
        (or saying no claim was written), that every out-of-clone client is named with a sentence, and that every
        golden item is named with a sentence quoting the approved claim where there is one.
        A passing report is recorded against the review. ``store`` names the golden store the recorded review was
        made with: the re-run judges with the same bytes, or the record and the re-run disagree.
        Refused when the review itself is refused, or when the golden store changed under the recorded review."""
        from ..review.report import check_review_report
        try:
            return check_review_report(base_root, head_root, service, report, profile=profile, store=store)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run("repo")
    def review_commits(repo: str, base_ref: str, head_ref: str, service: str, profile: str | None = None,
                       subdir: str = "", store: str | None = None,
                       intent_path: str | None = None,
                       delta_spec: str | None = None) -> dict:
        """review_diff for two commits of a git repository (exported with git archive, no worktree). ``store``
        names the golden store; absent, the repository's registered pointer is read. The golden's ancestry is read in
        the repository, whose history places the approval — an export carries none. ``intent_path`` names the
        change's intent record for the ``provenance`` block (slice d). ``delta_spec`` names the delta requirement
        model spec for the three-way review (slice c)."""
        from ..review.diff import review_git
        try:
            return review_git(repo, base_ref, head_ref, service=service, profile=profile, subdir=subdir,
                              store=store, intent=intent_path, delta_spec=delta_spec)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run("repo")
    def diff_check_slice(repo: str, base_ref: str, spec: str, base_spec: str,
                         service: str, profile: str | None = None) -> dict:
        """Check a drifted slice on both sides and compare verdicts. ``spec`` is the completed
        head spec in the working tree; ``base_spec`` the same slice authored for base code (copy
        the head spec and adapt the drifted parts); each side's cfg sits next to its spec. The
        base side runs on an export of ``base_ref``. Reports ``head``, ``base``, and ``direction``
        (breaks/restores/same/pre-existing/unknown). Refuses unless each side's cfg names
        properties beyond TypeOK; each side is checked against its own tree only."""
        from ..review.bothsides import diff_check_slice as _both
        try:
            return _both(repo, base_ref, spec, base_spec, service, profile)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run("root")
    def drift_queue(root: str) -> dict:
        """Skeleton drift a headless run queued, still awaiting graduation: id, track, ref and time
        per slice, sorted by id. A slice with a screening record drops out (graduated); re-drift
        after that surfaces in the review's skeleton entries, not here. Graduate each with the
        both-sides flow (model-slice skill). Read-only and headless-safe."""
        from ..review.drift_queue import pending
        return {"pending": pending(root)}

    @server.tool()
    @_needs_run()
    def composition_check(root: str, spec: str, cfg: str, client: str | None = None) -> dict:
        """Check a composition spec: published interfaces only, and the properties no single module owns."""
        from ..compose.composition import check_composition
        try:
            spec, cfg = _paths(root, None, None, spec, cfg)
            v, _ = check_composition(spec, cfg, root=root,
                                     client=tuple(client.split("+")) if client else None)
        except Refusal as exc:
            return _refusal(exc)
        return _verdict(v)

    @server.tool()
    def assumption_check(assumed: str, published: str, constants: dict) -> dict:
        """Does a provider's published interface imply the client's assumed one? If not, the client relied
        on something the provider never promised. Both are ``.tla`` files, resolved like every other spec
        path: a name that is not one is refused by name, never handed to the checker as text."""
        from ..compose.composition import check_assumption
        from ..render import render_trace
        try:
            assumed, _ = _paths(None, None, None, assumed, None)
            published, _ = _paths(None, None, None, published, None)
            ok, run = check_assumption(assumed, published, {k: str(v) for k, v in constants.items()})
        except Refusal as exc:
            return _refusal(exc)
        return {"implied": ok, "counterexample": [] if ok else render_trace(run)}

    @server.tool()
    @_needs_run()
    def done_check(model: str, requirements: str, root: str) -> dict:
        """Is the requirements refinement done? Lists every reason it is not. ``requirement-removed``: a
        requirement a gate saw in this document is gone; ask the exact ``ask_user`` call it gives, unchanged.
        ``assumed`` lists context requirements, stated by the person, not checked against the code."""
        try:
            model, _ = _paths(root, None, None, model, None, ".als")
            report = analyse_alloy(model, requirements, root=root)
        except Refusal as exc:                       # a model Alloy refuses to parse is a refusal, not a crash
            return _refusal(exc)
        from ..refine.requirements import load_requirements
        _reqs = load_requirements(requirements)
        assumed = {rid for rid, r in _reqs.items.items() if r.context}
        ok, reasons = done(report, len(QuestionLog(root).open()), assumed)
        from ..refine.ledger import check as removals
        from ..refine.nfr import done_reasons
        from ..refine.readings import done_reasons as readers_owed
        from ..integrations.lean import lean_anchor_reasons, lean_anchors_summary
        reasons = reasons + done_reasons(root) + readers_owed(root, requirements) + \
            removals(root, requirements, _reqs) + lean_anchor_reasons(root, _reqs)
        out = {"done": ok and not reasons, "reasons": reasons}
        if (lean_summary := lean_anchors_summary(root, _reqs)):
            out["lean_anchors"] = lean_summary
        from ..refine.requirements import assumed as _assumed
        if (listed := _assumed(_reqs)):       # shown, never a reason to block
            out["assumed"] = listed
        from ..refine.readings import proof
        if (fresh := proof(root, requirements)):          # whether the readings are proven fresh
            out["fresh_readings"] = fresh
        return out

    @server.tool()
    @_needs_run()
    def refine_intent(root: str, intent_path: str, model: str | None = None,
                      requirements: str | None = None) -> dict:
        """Classify what a code change's intent (a bug description / feature request) is missing, and report the
        change-intent stop rule. ``intent_path`` is the intent record (prose + items). ``model`` and
        ``requirements`` — the delta requirements Alloy model and document, given together — add the checker
        classifications (gap, contradiction, vacuous) and the already-true probe; without them only unformalizable
        items are read, and completion is not claimed because the checker classifications never ran. An unanswered
        gap or contradiction blocks completion and is never turned into an assumed spec; an unformalizable item
        needs the person's yes (``accept_intent_item``). No property is synthesized. The run is recorded, keyed on
        the intent's current content, for ``gate_change`` to read; an edit re-opens the gate until re-refined."""
        from ..refine.intent import classify_intent, completion_reasons, load_intent, record_refine_run
        if (model is None) != (requirements is None):
            return {"refused": "IntentRefineRefused",
                    "reason": "model and requirements go together: pass both or neither"}
        try:
            rec = load_intent(intent_path)
            mp = rp = None
            if model is not None:
                mp = _paths(root, None, None, model, None, ".als")[0]
                rp = resolve_spec_path(requirements, ".md", root=root, extra=[state_dir(root)])
            findings = classify_intent(intent_path, mp, rp)
        except Refusal as exc:
            return _refusal(exc)
        reasons = completion_reasons(root, findings, rec, model_given=model is not None)
        record_refine_run(root, rec, done=not reasons)
        return {"findings": [asdict(f) for f in findings], "done": not reasons, "reasons": reasons}

    @server.tool()
    @_needs_run()
    def pin_feature(root: str, feature: str, model: str, requirements: str) -> dict:
        """Pin a done greenfield feature's (model, requirements) pair as its regression golden. Refused unless
        the pair passes the Alloy done-gate now (open questions are global, so they are not counted here).
        Re-pinning supersedes. Run ``check_pins`` before starting each new feature. Both files are resolved
        like every other spec path, so one that is not a file is refused by name."""
        from ..refine.compose import pin_feature as pin
        try:
            model, _ = _paths(root, None, None, model, None, ".als")
            requirements = resolve_spec_path(requirements, ".md", root=root, extra=[state_dir(root)])
            return pin(root, feature, model, requirements)
        except Refusal as exc:
            return _refusal(exc)

    @server.tool()
    @_needs_run()
    def check_pins(root: str) -> dict:
        """Re-run every pinned feature's done-gate: a later feature that breaks an earlier one fails here with
        the offending feature. Pins whose files changed but still pass are reported under ``moved`` (re-pin to
        bless the new bytes)."""
        from ..refine.compose import check_pins as check
        try:
            return check(root)
        except Refusal as exc:
            return _refusal(exc)

    return server


def main() -> None:
    # the code under study's ``SyntaxWarning: invalid escape sequence`` is about that code, not this server
    import warnings
    warnings.filterwarnings("ignore", category=SyntaxWarning)
    from .stdio import serve
    from .. import memguard
    memguard.start()                        # refuse above DX_MEM_LIMIT_MB instead of growing
    # the pool's two process-level pieces (§2.4, §2.5), installed beside the memory ceiling and before the
    # first tool body runs: a reap so what a dead owner left goes before this process opens anything, and the
    # one sampler thread that walks every live run dir. Main is where a refusal must stop the server (a lock
    # dir that cannot be taken refuses here, not at the first call), so the reap is not wrapped.
    rundir.reap()
    rundir.start_sampler()
    # the loop exits on EOF (mcp/stdio.py): the launcher's death is this process's exit. ``run("stdio")``
    # notices the EOF and can still never return — a reply half written to a pipe nobody reads parks the
    # transport's writer thread, and its teardown waits for it — which is how a server outlives its client.
    serve(build_server())
