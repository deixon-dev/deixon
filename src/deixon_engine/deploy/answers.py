"""The person's answers to typed questions, and the headless answers file (deployment questions, steps 1-2).

Headless clients cannot elicit, so every question needs a schema an answer can fill, and a file the person can
write before a run. This module holds two things.

**Typed answers** (``QuestionAnswers``), in ``.deixon/answers.json`` under ``"questions"`` (beside
``sharing.SharingAnswers``'s ``"sharing"``), keyed by the question's stable *subject*, never by a facts question
number (which moves as the code does):

    start_method:<function>              QP: "fork" | "spawn" | "forkserver"   (the function holding the start)
    process_target:<function>[#<expr>]   QP (target): a dotted project function
    process_lock:<state>                 QL: yes/no "one object in both processes, held around both accesses"
    loop:<class>                         loop thread: yes/no "callbacks and hand-offs only from the loop's thread"
    option:<name>                        F1: the value the person sets ("default" for the code default)
    usage:<public object>                F2 (a): "none" | "loop" | "threads" | "both"
    loop_thread:<public object>          "library_thread" | "own_thread" | "caller_thread": which thread runs
                                         the object's network/event loop (below, "Loop threads")
    lifecycle:<public object>            F2 (b): yes/no "close/stop/shutdown/cancel concurrent with use, or by two
                                         callers at once"
    progress:<op>                        F4: {"expects_return": yes/no, "within_s": N or None} "must it return?"
    failure:<kind>                       F5: yes/no (``sigterm``: drain | kill | no) "must the code survive it?"
                                         (kinds: ``deploy/temporal.py`` FAILURES)
    scope:<module or class>              "used" | "unused": does the deployment use this module or class at all?
                                         (``deploy/effects.py``: unused code leaves proposals, sharing questions,
                                         derived sharing and confirmations)

Each record carries its provenance: an MCP elicitation record (``action``, ``request_id``, ``client`` ...), or the
answers file's ``decided_by`` (below). ``record`` refuses anything else (``store._require_elicitation``).

**The headless answers file** ``.deixon/answers.yaml``: a person's answers written before a run, for clients that
cannot elicit (an agent never answers: the file is the person's, and every answer it gives is labelled with its
client). Schema (every section optional)::

    decided_by: {client: my-client, by: a.person, at: "2026-10-10"}   # REQUIRED: who answered; client is named in
                                                                      # every label an answer reaches
    deployment:
      profile: library              # the profile these answers are for (library, server, prod, ...)
      service: api                  # optional: only this service
      dimensions: {python_runtime: cpython-gil, library_usage: "several threads", threads: "8",
                   gil_specialisation: warmed}   # warmed | unwarmed (deploy/model.py)
      confirm: true                 # the person confirms the model once no dimension is unknown
    evidence: {modes: [static], bug_requires: statically confirmed}   # as policy.yaml's evidence, minus decided_by
    judge: {enabled: yes, provider: anthropic, model: claude-x, budget_tokens: 50000}
    # as policy.yaml's judge, minus decided_by; backends default to all three when absent
    sharing: {pkg.mod.Class: yes}   # per-class sharing answers (yes = several threads at once)
    usage:                          # F2, per public object a user holds
      pkg.Pool: {use: threads, close_concurrent: yes}     # use: none | loop | threads | both
      pkg.Client: loop                                    # shorthand: use only
      pkg.mqtt.Client: {use: threads, loop: own_thread}   # who runs the object's loop (below)
    start_method: {pkg.mod.start_workers: spawn}          # QP, keyed by the function holding the start
    process_target: {pkg.mod.launch: pkg.mod.worker}      # QP target, keyed by the starting function
    process_lock: {pkg.mod.counter: no}                   # QL, keyed by the candidate's state item
    loop: {pkg.ioloop.IOLoop: yes}                        # loop thread, keyed by the loop's class
    options: {NS_AUTOCLEAN: "5.0", enable_cleanup_closed: "True"}   # F1: options set to non-default values
    # options: {_unlisted: default, NS_AUTOCLEAN: "5.0"}   # every option NOT listed is at its code default
    progress:                       # F4, per operation (dotted name, or its tail: Pool.close)
      pkg.Pool.close: {expects_return: yes, within_s: 30}   # within_s optional, > 0, only with yes
      pkg.Pool.submit: yes                                  # shorthand: expects_return only
    failure:                        # F5: which failures the code must survive
      {worker_kill: yes, conn_drop: no, partition: yes, peer_restart: yes, process_restart: no,
       hostile_peer: no, sigterm: drain}                    # sigterm: drain | kill | no
    scope:                          # which parts of the package the deployment uses (dotted modules or classes)
      unused: [pkg.brokers.rabbitmq, pkg.transport.SSLTransport]   # never imported or constructed
      used: [pkg.brokers.redis]     # the most specific entry wins (a used submodule of an unused package)

**Loop threads** (``usage: {<object>: {..., loop: <who>}}``, subject ``loop_thread:<object>``): a library
whose object has a loop method the application may run itself (an MQTT client's ``loop_forever()``/``loop()``) or hand to
a thread the library starts (``loop_start()``, whose thread runs ``loop_forever()``). ``library_thread``: the
library's own thread runs it (what the code does by itself; nothing changes). ``own_thread``: the application runs
the loop on a thread of its own, never through the library's start; the library's loop thread is replaced in the
facts by one context for the application's loop thread (``app-thread:<loop method>``). ``caller_thread``: the loop
runs on the thread that makes the application's other calls; the library's loop thread is removed and its code runs
in the caller context. ``usage: none`` with no ``loop`` key, unless ``loop:<object>`` is answered no, reads as
``caller_thread`` (one thread uses the object, so the loop runs on it). ``index/concurrency.py``
(``_Analysis._apply_loop_threads``) acts on it; ``ConcurrencyFacts.deployment["loop_threads"]`` records it.

**Unlisted options**: ``options: {_unlisted: default}`` says every option the file does not list is at its
code default (an operator states only what they set; listing every default would leak the answer). The key
``_unlisted`` is no option (``UNLISTED``; its only value is ``default``), never becomes an ``option:`` subject, and is
read by ``unlisted_default``: an option guard the effects module can resolve to one code default is then evaluated as
answered "default" (``deploy/effects.py``), the checklist shows each unlisted option as "default (answered)", and
``answer_question('option:<name>')`` answers "default"; an option whose default is ambiguous stays unanswered.

Every answer read from it carries ``{"action": "accept", "via": "answers-file", "request_id": "answers.yaml",
"file": <path>, **decided_by}``. A file without ``decided_by.client`` is refused, never read as anyone's answer.

**Requirements questions**: ``questions: {<qid>: <answer>}`` answers ``ask_user`` questions headlessly,
keyed by the question id ``open_questions`` shows (``Q-<8 hex>``). An answer that does not name one of the
question's offered choices comes back with ``needs_follow_up``, exactly as a driver-envelope free answer.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import yaml

from ..errors import Refusal
from ..layout import state_path

ANSWERS_FILE = "answers.yaml"
UNLISTED = "_unlisted"          # options: {_unlisted: default}: every option not listed is at its code default
UNKNOWN = "unknown"          # the person does not know: worst case assumed, question closed
START_METHODS = ("fork", "spawn", "forkserver", UNKNOWN)
USAGES = ("none", "loop", "threads", "both", UNKNOWN)
LOOP_THREADS = ("library_thread", "own_thread", "caller_thread", UNKNOWN)     # who runs an object's loop
SCOPES = ("used", "unused")        # section keys too: scope answers take UNKNOWN separately
SUBJECT_KINDS = ("start_method", "process_target", "process_lock", "loop", "option", "usage", "lifecycle",
                 "progress", "failure", "scope", "loop_thread", "reentrant")
_SECTIONS = {"decided_by", "deployment", "evidence", "sharing", "usage", "start_method", "process_target",
             "process_lock", "loop", "options", "progress", "failure", "scope", "scenarios", "questions",
             "judge", "reentrant"}
_DIGEST = re.compile(r"[0-9a-f]{12}")
_DOTTED = re.compile(r"[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)*")
_DEPLOY_KEYS = {"profile", "service", "dimensions", "confirm"}
_YES = {"yes", "y", "true", "1", "on"}
_NO = {"no", "n", "false", "0", "off"}


class AnswersFileError(Refusal):
    """``.deixon/answers.yaml`` is malformed: nothing in it is read as an answer."""


def yes_no(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return True if s in _YES else False if s in _NO else None


def yes_no_unknown(v) -> bool | str | None:
    """`yes_no`, plus "unknown". `yes_no` stays pure bool: only the call sites
    updated for unknown answers use this one, so no truthiness trap opens elsewhere."""
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s == UNKNOWN:
        return UNKNOWN
    return True if s in _YES else False if s in _NO else None


def reentrant_choices() -> tuple[str, ...]:
    """The three reentrant-contract answers (refuse / serialize / independent-resources), from the
    catalogue's single source of truth (``catalogue/reentrant.py``), so a choice cannot drift."""
    from ..catalogue.reentrant import CHOICES
    return tuple(CHOICES)


def answers_path(root: str | Path) -> Path:
    return state_path(root, ANSWERS_FILE)


def _accepted_entry(x) -> bool:
    """A valid ``scenarios.accepted`` entry: a bare 12-hex digest (accepted, but done holds with
    ``transcription-unquoted`` until the quote is filed), or ``{digest, quote}`` with the person's
    quoted words."""
    if isinstance(x, str):
        return _DIGEST.fullmatch(x.strip()) is not None
    return isinstance(x, dict) and isinstance(x.get("digest"), str) and \
        _DIGEST.fullmatch(x["digest"].strip()) is not None and \
        isinstance(x.get("quote"), str) and bool(x["quote"].strip())


def load_answers_file(root: str | Path, *, frozen: bool = True) -> dict | None:
    """The headless answers file, validated, or None when there is none. Refused (``AnswersFileError``) when it is
    malformed or names no client. None as well when it is not the file the run began with
    (``refine.frozen.why_not``); ``frozen=False`` reads it anyway, for the audited scenario acceptance only."""
    p = answers_path(root)
    if not p.is_file():
        return None
    from ..driver.backing import pinned
    if pinned() is not None:
        return None          # in pinned driver mode answers come only from the envelope (audit lists the file)
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError as exc:
        raise AnswersFileError(f"{p} is not YAML ({exc})") from exc
    if not isinstance(data, dict):
        raise AnswersFileError(f"{p}: expected a mapping")
    unknown = set(data) - _SECTIONS
    if unknown:
        raise AnswersFileError(f"{p}: unknown section(s) {sorted(unknown)} (known: {sorted(_SECTIONS)})")
    db = data.get("decided_by")
    if not isinstance(db, dict) or not str(db.get("client") or "").strip():
        raise AnswersFileError(f"{p}: decided_by.client is required (who answered: it is named in every label an "
                               f"answer reaches)")
    for sec in _SECTIONS - {"decided_by", "deployment", "evidence"}:
        if sec in data and not isinstance(data[sec], dict):
            raise AnswersFileError(f"{p}: {sec} must be a mapping")
    sc = data.get("scope")
    if sc is not None:
        if set(sc) - set(SCOPES):
            raise AnswersFileError(f"{p}: scope takes {list(SCOPES)} only, got {sorted(set(sc) - set(SCOPES))}")
        seen: dict[str, str] = {}
        for k in SCOPES:
            v = sc.get(k) or []
            if not isinstance(v, list) or not all(isinstance(x, str) and _DOTTED.fullmatch(x.strip()) for x in v):
                raise AnswersFileError(f"{p}: scope.{k} must be a list of dotted module or class names, got {v!r}")
            for x in v:
                if x.strip() in seen:
                    raise AnswersFileError(f"{p}: {x} is both {seen[x.strip()]} and {k} in scope")
                seen[x.strip()] = k
    dep = data.get("deployment")
    if dep is not None:
        if not isinstance(dep, dict) or set(dep) - _DEPLOY_KEYS:
            raise AnswersFileError(f"{p}: deployment must be a mapping of {sorted(_DEPLOY_KEYS)}")
        if not isinstance(dep.get("dimensions", {}), dict):
            raise AnswersFileError(f"{p}: deployment.dimensions must be a mapping")
    if UNLISTED in (data.get("options") or {}) and str(data["options"][UNLISTED]).strip().lower() != "default":
        raise AnswersFileError(f"{p}: options.{UNLISTED} takes only 'default' (every option not listed is at its "
                               f"code default), got {data['options'][UNLISTED]!r}")
    for k, v in (data.get("start_method") or {}).items():
        if str(v).strip().lower() not in START_METHODS:
            raise AnswersFileError(f"{p}: start_method.{k} must be one of {list(START_METHODS)}, got {v!r}")
    for sec in ("process_lock", "loop", "sharing"):
        for k, v in (data.get(sec) or {}).items():
            if yes_no_unknown(v) is None:
                raise AnswersFileError(f"{p}: {sec}.{k} must be yes, no or unknown, got {v!r}")
    for k, v in (data.get("usage") or {}).items():
        use, close = _usage_entry(v)
        if use is None:
            raise AnswersFileError(f"{p}: usage.{k} must be one of {list(USAGES)} or {{use: ..., close_concurrent: "
                                   f"yes/no}}, got {v!r}")
        if isinstance(v, dict) and "close_concurrent" in v and close is None:
            raise AnswersFileError(f"{p}: usage.{k}.close_concurrent must be yes, no or unknown")
        if isinstance(v, dict) and "loop" in v and _usage_loop(v) is None:
            raise AnswersFileError(f"{p}: usage.{k}.loop must be one of {list(LOOP_THREADS)}, got {v['loop']!r}")
    for k, v in (data.get("reentrant") or {}).items():
        if not re.fullmatch(r"[A-Za-z_][\w.]*", str(k)):
            raise AnswersFileError(f"{p}: reentrant.{k}: a resource is a dotted state name")
        if str(v).strip().lower() not in reentrant_choices():
            raise AnswersFileError(f"{p}: reentrant.{k} must be one of {list(reentrant_choices())}, got {v!r}")
    # F4 / F5 (step 3)
    from .temporal import FAILURES, failure_value, progress_value
    for k, v in (data.get("progress") or {}).items():
        if not re.fullmatch(r"[A-Za-z_][\w.]*", str(k)):
            raise AnswersFileError(f"{p}: progress.{k}: an operation is a dotted function name")
        if progress_value(v) is None:
            raise AnswersFileError(f"{p}: progress.{k} must be yes, no, unknown or "
                                   f"{{expects_return: yes/no/unknown, within_s: N}} (N > 0 seconds, only with yes), "
                                   f"got {v!r}")
    for k, v in (data.get("failure") or {}).items():
        if k not in FAILURES:
            raise AnswersFileError(f"{p}: failure.{k} is not a failure F5 knows ({', '.join(FAILURES)})")
        if failure_value(k, v) is None:
            raise AnswersFileError(f"{p}: failure.{k} must be " + ("drain, kill, no or unknown" if k == "sigterm" else
                                                                     "yes, no or unknown") + f", got {v!r}")
    sc = data.get("scenarios")
    if sc is not None:
        acc = sc.get("accepted", [])
        if not isinstance(acc, list) or not all(_accepted_entry(x) for x in acc):
            raise AnswersFileError(f"{p}: scenarios.accepted must be a list of 12-hex scenario digests or "
                                   f"{{digest, quote}} entries carrying the person's quoted words, got {acc!r}")
    for k, v in (data.get("questions") or {}).items():
        if v is not None and not isinstance(v, (str, int, float, bool)):
            raise AnswersFileError(f"{p}: questions.{k} must be text, got {type(v).__name__}")
    if frozen:            # after validation: a malformed file is still refused, frozen or not
        from ..refine.frozen import file_counts, first_read
        first_read(root)
        if not file_counts(root):
            return None      # not frozen at the run's start, or changed since: none of it is read
    data["_path"] = str(p)
    data["_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()      # which bytes gave the answer
    return data


def _usage_entry(v) -> tuple[str | None, bool | str | None]:
    if isinstance(v, dict):
        use = str(v.get("use", "")).strip().lower()
        close = yes_no_unknown(v["close_concurrent"]) if "close_concurrent" in v else None
    else:
        use, close = str(v).strip().lower(), None
    return (use if use in USAGES else None), close


def _usage_loop(v) -> str | None:
    """The ``loop:`` value of a usage entry (``LOOP_THREADS``), or None (absent or not one of them)."""
    if not isinstance(v, dict) or "loop" not in v:
        return None
    x = str(v["loop"]).strip().lower()
    return x if x in LOOP_THREADS else None


def provenance(af: dict) -> dict:
    """The record every answer read from the file carries: who decided, through which file."""
    db = dict(af["decided_by"])
    return {**db, "action": "accept", "via": "answers-file", "request_id": ANSWERS_FILE, "file": af["_path"],
            **({"sha256": af["_sha256"]} if af.get("_sha256") else {}),
            "client": str(db["client"]), "at": db.get("at") or time.time()}


def unlisted_default(root_or_file) -> dict | None:
    """The answers file's ``options: {_unlisted: default}`` as an answer record (``{"answer": "default",
    "elicitation": <provenance>, "unlisted": True}``), or None: no file, a refused file, or no such key. Takes a root
    or an already loaded file."""
    from ..driver.envelope import driver_provenance, load_envelope
    af = root_or_file if isinstance(root_or_file, dict) or root_or_file is None else None
    root = root_or_file if not isinstance(root_or_file, dict) else None
    if af is None and root_or_file is not None:
        try:
            af = load_answers_file(root_or_file)
        except (AnswersFileError, OSError):
            af = None                      # a refused file never blocks the envelope below
    if af and UNLISTED in (af.get("options") or {}):
        prov = provenance(af)
        return {"answer": "default", "question": "", "elicitation": prov, "at": prov["at"], "unlisted": True}
    if root is None:
        return None
    env = load_envelope(root)
    un = ((env["payload"].get("answers") or {}).get("options") or {}).get(UNLISTED) if env else None
    if un is None:
        return None
    if str(un).strip().lower() != "default":
        from ..driver import DriverRefused
        raise DriverRefused(f"envelope answers options.{UNLISTED} takes only 'default', got {un!r}")
    prov = driver_provenance(root)
    return {"answer": "default", "question": "", "elicitation": prov, "at": prov["at"], "unlisted": True}


def question_answer(root_or_file, qid: str) -> dict | None:
    """The answers file's ``questions: {<qid>: <answer>}`` entry for one requirements question, as an
    answer record (``{"answer": ..., "elicitation": <provenance>}``), or None: no file, a refused file, or no
    usable entry. Numbers coerce to text (a choice may be answered by its number); null and empty answers are
    ignored. Malformed content refuses the whole file at load time (``load_answers_file``)."""
    af = root_or_file if isinstance(root_or_file, dict) else None
    if af is None and root_or_file is not None:
        try:
            af = load_answers_file(root_or_file)
        except (AnswersFileError, OSError):
            return None
    if not af:
        return None
    qs = af.get("questions")
    if not isinstance(qs, dict):
        return None
    v = qs.get(qid)
    if v is None:
        return None
    if isinstance(v, bool):
        a = "yes" if v else "no"
    elif isinstance(v, (int, float)):
        a = str(v)
    elif isinstance(v, str):
        a = v.strip()
    else:
        return None
    if not a:
        return None
    return {"answer": a, "elicitation": provenance(af)}


def unlisted_by(rec: dict) -> str:
    """"answered by <client> (options._unlisted: default)": the label of an option answered only by ``_unlisted``."""
    return f"{answered_by(rec)} (options.{UNLISTED}: default)"


def client_of(record: dict | None) -> str | None:
    """The answers-file client (or driver) a record came from (None for an elicited answer)."""
    if isinstance(record, dict) and record.get("via") in ("answers-file", "driver-envelope"):
        return record.get("client")
    return None


def file_subjects(af: dict | None) -> dict[str, object]:
    """The typed answers the file gives, by subject (``SUBJECT_KINDS``)."""
    if not af:
        return {}
    out: dict[str, object] = {}
    for k, v in (af.get("start_method") or {}).items():
        out[f"start_method:{k}"] = str(v).strip().lower()
    for k, v in (af.get("process_target") or {}).items():
        out[f"process_target:{k}"] = str(v).strip()
    for k, v in (af.get("process_lock") or {}).items():
        out[f"process_lock:{k}"] = yes_no_unknown(v)
    for k, v in (af.get("loop") or {}).items():
        out[f"loop:{k}"] = yes_no_unknown(v)
    for k, v in (af.get("options") or {}).items():
        if k != UNLISTED:                          # no option: unlisted_default reads it
            out[f"option:{k}"] = str(v)
    for k, v in (af.get("usage") or {}).items():
        use, close = _usage_entry(v)
        out[f"usage:{k}"] = use
        if close is not None:
            out[f"lifecycle:{k}"] = close
        if _usage_loop(v) is not None:
            out[f"loop_thread:{k}"] = _usage_loop(v)
    from .temporal import failure_value, progress_value
    for k, v in (af.get("progress") or {}).items():
        out[f"progress:{k}"] = progress_value(v)
    for k, v in (af.get("failure") or {}).items():
        out[f"failure:{k}"] = failure_value(k, v)
    for k in SCOPES:
        for x in (af.get("scope") or {}).get(k) or []:
            out[f"scope:{x.strip()}"] = k
    for k, v in (af.get("reentrant") or {}).items():
        out[f"reentrant:{k}"] = str(v).strip().lower()
    return out


def subject_kind(subject: str) -> str:
    kind = subject.split(":", 1)[0]
    if kind not in SUBJECT_KINDS or ":" not in subject:
        raise Refusal(f"not a typed question subject: {subject!r} (kinds: {', '.join(SUBJECT_KINDS)})")
    obj = subject.split(":", 1)[1]
    if ":" in obj or any(c.isspace() for c in obj):
        raise Refusal(f"not a typed question subject: {subject!r} (two ids merged, or whitespace in it)")
    if kind == "failure":
        from .temporal import FAILURES
        if subject.split(":", 1)[1] not in FAILURES:
            raise Refusal(f"{subject!r}: not a failure F5 knows ({', '.join(FAILURES)})")
    return kind


def validate(subject: str, answer):
    """The answer in its stored form, or a refusal naming what the question accepts."""
    kind = subject_kind(subject)
    if kind == "start_method":
        a = str(answer).strip().lower()
        if a not in START_METHODS:
            raise Refusal(f"a start method is one of {list(START_METHODS)}, got {answer!r}")
        return a
    if kind == "process_target":
        a = str(answer).strip()
        if not re.fullmatch(r"[A-Za-z_][\w.]*", a):
            raise Refusal(f"a process target is a dotted function name, got {answer!r}")
        return a
    if kind in ("process_lock", "loop", "lifecycle"):
        a = yes_no_unknown(answer)
        if a is None:
            raise Refusal(f"this question is answered yes, no or unknown, got {answer!r}")
        return a
    if kind == "usage":
        a = str(answer).strip().lower()
        if a not in USAGES:
            raise Refusal(f"a usage answer is one of {list(USAGES)}, got {answer!r}")
        return a
    if kind == "progress":
        from .temporal import progress_value
        a = progress_value(answer)
        if a is None:
            raise Refusal(f"a progress answer is yes, no, unknown or {{expects_return: yes/no/unknown, within_s: N}} "
                          f"(N > 0 seconds, only with yes), got {answer!r}")
        return a
    if kind == "failure":
        from .temporal import failure_value
        f = subject.split(":", 1)[1]
        a = failure_value(f, answer)
        if a is None:
            raise Refusal(f"failure:{f} is answered " + ("drain, kill, no or unknown" if f == "sigterm" else
                                                            "yes, no or unknown") + f", got {answer!r}")
        return a
    if kind == "loop_thread":
        a = str(answer).strip().lower()
        if a not in LOOP_THREADS:
            raise Refusal(f"a loop-thread answer is one of {list(LOOP_THREADS)}, got {answer!r}")
        return a
    if kind == "scope":
        a = str(answer).strip().lower()
        if (a not in SCOPES and a != UNKNOWN) or not _DOTTED.fullmatch(subject.split(":", 1)[1]):
            raise Refusal(f"a scope answer is 'used', 'unused' or 'unknown' for a dotted module or class, got "
                          f"{answer!r} for {subject!r}")
        return a
    if kind == "reentrant":
        a = str(answer).strip().lower()
        if a not in reentrant_choices():
            raise Refusal(f"a reentrant answer is one of {list(reentrant_choices())}, got {answer!r}")
        return a
    return str(answer)                      # option: the value the person sets


class QuestionAnswers:
    """Typed answers (module docstring), stored by elicitation or read from the answers file. An elicited answer
    wins over the file's for the same subject."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.path = state_path(self.root, "answers.json")

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text())
        except json.JSONDecodeError as exc:
            raise Refusal(f"{self.path} is not JSON ({exc})") from exc
        return data if isinstance(data, dict) else {}

    def stored(self) -> dict[str, dict]:
        from ..driver.backing import pinned, subject_backed
        strict = pinned() is not None
        return {k: v for k, v in (self._load().get("questions") or {}).items()
                if isinstance(v, dict) and (v.get("elicitation") or {}).get("action") == "accept"
                and (not strict or subject_backed(self.root, k, v.get("answer"), v.get("elicitation")))}

    def all(self) -> dict[str, dict]:
        """Every answer by subject: elicited ones, then the answers file's and the driver envelope's
        (``driver/envelope.py``) for subjects not elicited."""
        from ..driver.envelope import union_subjects
        out = self.stored()
        try:
            af = load_answers_file(self.root)
        except AnswersFileError:
            af = None
        merged, sources = union_subjects(self.root, af)
        fprov = provenance(af) if af else None
        for subj, a in merged.items():
            if subj not in out and a is not None:
                prov = sources.get(subj, fprov)
                out[subj] = {"answer": a, "question": "", "elicitation": prov, "at": prov["at"]}
        return out

    def get(self, subject: str) -> dict | None:
        return self.all().get(subject)

    def record(self, subject: str, question: str, answer, comment: str = "", *, via: str,
               elicitation: dict | None) -> dict:
        from .store import _require_elicitation
        _require_elicitation(via, elicitation, f"an answer to {subject}")
        a = validate(subject, answer)
        data = self._load()
        rec = {"question": question, "answer": a, "comment": comment, "elicitation": dict(elicitation),
               "at": time.time()}
        data.setdefault("questions", {})[subject] = rec
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1, sort_keys=True))
        return rec


def answered_by(rec: dict | None) -> str:
    """"answered by <client>" (answers file) or "answered by a person (elicitation <id>)"."""
    if not rec:
        return ""
    el = rec.get("elicitation") or {}
    c = client_of(el)
    return f"answered by {c}" if c else f"answered by a person (elicitation {el.get('request_id')})"


def facts_answers(root) -> dict[str, dict]:
    """``QuestionAnswers(root).all()`` for the concurrency facts; {} when nothing is answered or the store is
    unreadable (the facts never fail on an answers file)."""
    if root is None:
        return {}
    try:
        return QuestionAnswers(root).all()
    except (Refusal, OSError, ValueError):
        return {}


def loop_question(facts, question_id: str) -> tuple[str, str]:
    """(subject ``loop:<class>``, question text) for a project event loop the facts detect, by its class or one of
    its aliases; refused for a class that is no detected loop."""
    # only the loops: ``project_loops`` also carries ``ambiguous_receivers`` (a list), on which an unknown id crashed
    loops = {k: v for k, v in (getattr(facts, "project_loops", None) or {}).items()
             if k.startswith("loop:") and isinstance(v, dict)}
    cid = question_id if question_id.startswith("loop:") else f"loop:{question_id}"
    if cid not in loops:
        cid = next((k for k, v in loops.items() if cid in (v.get("aliases") or ())), cid)
    if cid not in loops:
        raise Refusal(f"{question_id!r} is no project event loop the facts detect (detected: "
                      f"{', '.join(sorted(loops)) or 'none'})")
    short = cid[len("loop:"):]
    text = loops[cid].get("question") or f"Are {short}'s callbacks called only from the loop's thread?"
    return cid, f"{text} No if some other thread calls them."         # short enough for one form


QUESTION_TEXT = {
    "start_method": "Which multiprocessing start method does `{x}` run its processes under: fork, spawn, forkserver "
                    "or unknown?",
    "process_target": "Which function does the process started in `{x}` run? Give its dotted name.",
    "process_lock": "Is the lock held around the accesses of `{x}` one object in both processes, held around both "
                    "accesses? Answer yes, no or unknown.",
    "option": "Do you set option `{x}` to a non-default value? Give the value, or 'default'.",
    "usage": "Is one `{x}` used from several threads, from tasks of one event loop, both, or neither? Answer none, "
             "loop, threads, both or unknown.",
    "lifecycle": "Is close/stop/shutdown/cancel of a `{x}` ever called from another thread or task while it is in "
                 "use, or by two callers at once? Answer yes, no or unknown.",
    "loop_thread": "Which thread runs `{x}`'s loop? library_thread: via the library; own_thread: your own thread; "
                   "caller_thread: your calling thread.",
    "scope": "Does your deployment use `{x}` at all (import it, construct it, or start it)? Answer used, unused or "
             "unknown.",
    "progress": "Must `{x}` return once called (every job, waiter or request it serves eventually served)? Answer "
                "yes, yes within N seconds, no or unknown.",
}


def _question_text(kind: str, x: str) -> str:
    if kind == "failure":
        from .temporal import FAILURES
        # sigterm's answers are the form's numbered choices, explained by its schema
        return (f"Must the code survive this failure: {FAILURES[x][3]}?"
                + ("" if x == "sigterm" else " Answer yes, no or unknown."))
    if kind == "reentrant":
        from ..catalogue.reentrant import QUESTION
        return QUESTION
    return QUESTION_TEXT.get(kind, "{x}?").format(x=x)


def resolve_typed(facts, question_id: str) -> tuple[str, str, str]:
    """(subject, kind, question text) for a typed question: a facts id (``QP<n>``, ``QL<n>``), a project loop
    (``loop:<class>``), ``F2:<object>`` (usage), or a subject itself (``start_method:<fn>`` ...)."""
    subjects = getattr(facts, "_question_subjects", {}) if facts is not None else {}
    if question_id in subjects:
        kind, subject = subjects[question_id]
        q = next((q for q in facts.questions if q.id == question_id), None)
        return subject, kind, (q.question if q is not None else QUESTION_TEXT[kind].format(x=subject.split(":", 1)[1]))
    if question_id.startswith("loop:"):
        subject, text = loop_question(facts, question_id)
        return subject, "loop", text
    if question_id.startswith("F2:"):
        question_id = "usage:" + question_id[3:]
    if question_id.startswith("F4:"):
        question_id = "progress:" + question_id[3:]
    if question_id.startswith("F5:"):
        question_id = "failure:" + question_id[3:]
    kind = subject_kind(question_id)
    x = question_id.split(":", 1)[1]
    if not x:
        raise Refusal(f"{question_id!r} names nothing after the colon")
    return question_id, kind, _question_text(kind, x)
