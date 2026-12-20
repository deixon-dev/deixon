"""The question log: every question asked of a person, and every answer.

Append-only JSON lines in ``.deixon/questions.jsonl``. Answers are recorded only when
they arrived by MCP elicitation — the answer reached the server from the user's
interface, not from the agent — or in a verified driver envelope (bot teams),
so ``record_answer`` refuses any other channel.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..errors import Refusal
from ..layout import require_state_dir, state_path, state_rel


class AnswerRefused(Refusal):
    """An answer did not arrive through elicitation, so it is not a person's answer."""


class QuestionRefused(Refusal):
    """A question would show the person spec syntax, or a form too long to show."""


# the characters of a form's text. claude-code 2.1.220 showed a 276-character form; it lost the Accept line,
# or showed no form at all, at 290 (9 lines), 580 and 650 characters.
FORM_LIMIT = 280
CHOICES_HINT = "type one, or its number, or write your own."
_SPEC_MARKS = ("|->", "/\\", "\\/", "\\in", "\\notin", "\\A", "\\E", "==", "<<", ">>", "=>",
               "EXCEPT", "UNCHANGED")
_SPEC_RES = (re.compile(r"\b[A-Z][A-Za-z0-9_]*\(\s*\""),       # an action applied to quoted arguments
             re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\$\d+\b"),        # an Alloy atom: Expense$0
             re.compile(r"^\s*(sig|fact|assert|pred|fun|run|check)\b", re.M))
_PROSE = 'write it as one or two plain sentences, for example "Mia submits a 6,000 expense; the director rejects it"'


def check_form(text: str, what: str = "form") -> None:
    """Refuse a form over ``FORM_LIMIT`` characters: every form is checked here before it is sent."""
    if len(text) > FORM_LIMIT:
        raise QuestionRefused(f"the {what} is {len(text)} characters; a form shows at most {FORM_LIMIT}")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def question_form(question: str, details: str = "", scenario: list[str] | None = None,
                  choices: list[str] | None = None) -> str:
    """The text of an ``ask_user`` form kept compact: the question first,
    then the details, the example situation and the possible answers, one line each and no blank lines.
    claude-code 2.1.220 dropped the form's Accept line, and hung, on a 9-line text."""
    lines = [_one_line(question)]
    if details and details.strip():
        lines.append(_one_line(details))
    if scenario:
        lines.append("Example situation: " + "; ".join(_one_line(x) for x in scenario if x.strip()))
    if choices:
        lines.append("Possible answers: " + "; ".join(f"{i}) {_one_line(c)}" for i, c in enumerate(choices, 1))
                     + " \u2014 " + CHOICES_HINT)
    return "\n".join(lines)


def spec_syntax(text: str) -> str | None:
    """The first TLA+ or Alloy mark in ``text`` that prose does not use, or None."""
    for mark in _SPEC_MARKS:
        if mark in text:
            return mark
    for r in _SPEC_RES:
        m = r.search(text)
        if m:
            return m.group(0).strip()
    return None


def check_question_text(question: str, details: str = "", scenario: list[str] | None = None,
                        choices: list[str] | None = None) -> None:
    """Refuse a question the person could not read : spec syntax in
    the question, details, example or choices; or a form over ``FORM_LIMIT`` characters in all. The reason
    says to write a short prose example, or to leave it out."""
    fields = [("question", question), ("details", details or "")]
    fields += [("scenario", line) for line in scenario or []]
    fields += [("choices", c) for c in choices or []]
    for name, text in fields:
        mark = spec_syntax(text)
        if mark:
            raise QuestionRefused(f"the {name} shows spec syntax ({mark!r} in {text.strip()[:80]!r}): the person "
                                  f"may not read TLA+ or Alloy. Put it in their words: {_PROSE}"
                                  + (", or leave the example out." if name == "scenario" else "."))
    try:
        check_form(question_form(question, details, scenario, choices))
    except QuestionRefused as exc:
        raise QuestionRefused(f"{exc}. Shorten the details or the example ({_PROSE}), or leave the example "
                              "out.") from None


@dataclass
class Question:
    id: str
    kind: str              # contradiction | allowed | never-applies | consequence | uncovered | vacuous | custom
    text: str              # the question, in domain words
    requirement_ids: list[str]
    scenario: list[str] = field(default_factory=list)  # rendered instance or trace
    status: str = "open"   # open | answered
    answer: str | None = None
    answered_via: str | None = None
    answered_at: float | None = None
    elicitation: dict | None = None
    details: str = ""      # background shown under the question
    choices: list[str] = field(default_factory=list)   # the possible answers offered in the form


def question_id(kind: str, text: str) -> str:
    return "Q-" + hashlib.sha256(f"{kind}\n{text}".encode()).hexdigest()[:8]


class QuestionLog:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.path = state_path(root, "questions.jsonl")

    def _events(self) -> list[dict]:
        require_state_dir(self.root)
        if not self.path.exists():
            return []
        if not self.path.is_file():
            raise QuestionRefused(
                f"{state_rel(self.root, 'questions.jsonl')} is not a file, so the question log cannot be read; "
                "repair or remove it")
        out = []
        for n, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise QuestionRefused(
                    f"{state_rel(self.root, 'questions.jsonl')} line {n} is not JSON ({exc.msg}): the log is "
                    "append-only and written only by ask_user/answer_question, so a line that is not a record "
                    "is a hand edit or a truncated write — fix or remove that line, and no question is read "
                    "half-logged") from exc
        return out

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(event, sort_keys=True) + "\n")

    def questions(self) -> dict[str, Question]:
        """Every question; in pinned driver mode an answer counts only when a signed envelope backs it."""
        from ..driver.backing import pinned, question_backed
        strict = pinned() is not None
        qs: dict[str, Question] = {}
        for e in self._events():
            if not isinstance(e, dict) or e.get("event") not in ("asked", "answered"):
                raise QuestionRefused(
                    f"{state_rel(self.root, 'questions.jsonl')} holds an entry that is not a question record (a "
                    "JSON object with an 'event' of 'asked' or 'answered'); repair or remove it, and no question "
                    "is read half-logged")
            if e["event"] == "asked":
                q = e.get("question")
                if not isinstance(q, dict) or not q.get("id"):
                    raise QuestionRefused(
                        f"{state_rel(self.root, 'questions.jsonl')} holds an 'asked' record whose question is not "
                        "the record ask_user wrote (a JSON object with an id); repair or remove it, and no "
                        "question is read half-logged")
                try:
                    qs[q["id"]] = Question(**q)
                except TypeError as exc:
                    raise QuestionRefused(
                        f"{state_rel(self.root, 'questions.jsonl')} holds an 'asked' record ask_user did not "
                        f"write ({exc}); repair or remove it, and no question is read half-logged") from exc
            elif e["event"] == "answered" and e["id"] in qs and strict and not question_backed(
                    self.root, e["id"], e["answer"], qs[e["id"]].choices, e.get("elicitation")):
                continue
            elif e["event"] == "answered" and e["id"] in qs:
                q = qs[e["id"]]
                q.status, q.answer, q.answered_via = "answered", e["answer"], e["via"]
                q.answered_at, q.elicitation = e["at"], e.get("elicitation")
        return qs

    def open(self) -> list[Question]:
        return [q for q in self.questions().values() if q.status == "open"]

    def ask(self, kind: str, text: str, requirement_ids: list[str], scenario: list[str] | None = None,
            details: str = "", choices: list[str] | None = None) -> Question:
        """Record a question; asking the same question again returns the existing one."""
        qid = question_id(kind, text)
        existing = self.questions().get(qid)
        if existing:
            return existing
        q = Question(qid, kind, text, list(requirement_ids), list(scenario or []), details=details or "",
                     choices=list(choices or []))
        self._append({"event": "asked", "at": time.time(), "question": asdict(q)})
        return q

    def record_answer(self, qid: str, answer: str, *, via: str, elicitation: dict | None) -> Question:
        """Record a person's answer. Refused unless it came through elicitation, the person's headless answers
        file (same provenance shape as the envelope's), or a verified driver envelope (in pinned driver
        mode, only the envelope)."""
        from ..driver.backing import pinned
        if pinned() is not None and via != "driver-envelope":
            raise AnswerRefused("pinned driver mode takes answers only from the signed driver envelope")
        if via in ("driver-envelope", "answers-file") and elicitation and \
                elicitation.get("action") == "accept" and elicitation.get("via") == via and \
                elicitation.get("client") and elicitation.get("file"):
            pass
        elif via != "elicitation" or not elicitation:
            raise AnswerRefused("answers are recorded only when they arrive by MCP elicitation, so the person — "
                                "not the agent — gave them")
        q = self.questions().get(qid)
        if q is None:
            raise AnswerRefused(f"no question {qid}")
        if q.status == "answered":
            raise AnswerRefused(f"{qid} was already answered")
        self._append({"event": "answered", "id": qid, "answer": answer, "via": via,
                      "elicitation": elicitation, "at": time.time()})
        return self.questions()[qid]
