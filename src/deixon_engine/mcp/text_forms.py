"""Every elicitation answered in a plain text field.

claude-code 2.1.220, the one client seen to show forms, handled only plain text fields: it stalled on a pick-one
(enum) field, and a form of nine lines lost its Accept line. ``elicit_text`` asks a schema's fields
through compact text forms and returns the filled schema, so a tool's recording logic stays as it was:

- a ``bool`` field is a choice of Yes or No; a ``Literal`` field a choice among its values; a number field a number;
  a ``comment`` or ``corrections`` field right after a choice is answered on the same form, after the choice; any
  other text field is a form of its own;
- one form per choice, number or standalone text field: the message (first form only), the field's own question,
  then ``Possible answers: 1) Yes; 2) No — type one, or its number; add anything after a comma.``;
- a choice is the whole answer, or the part before the first ``,`` ``;`` ``:`` `` - `` or `` — ``, naming one option
  by its text or number (``match_choice``); the rest is the comment. An answer naming none is ``unclear``: nothing
  is filled, and the tool records nothing.
- a question-shaped answer (a "?", help, what/why, don't-understand) pauses with ``discuss`` instead of
  filling or retrying: nothing is recorded, and the tool tells the agent to explain in chat and ask again.

Every form any tool sends goes through ``send_form``, which refuses a text over ``FORM_LIMIT`` characters
(the largest seen to render in 2.1.220) before the client sees it; ``elicit_text`` then returns ``too_long``.
"""

from __future__ import annotations

import re
import typing
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ..forge.questions import FORM_LIMIT, QuestionRefused, _one_line, check_form

AFTER = ("comment", "corrections")            # text fields answered after a choice, on the same form
_SPLIT = re.compile(r"\s*(?:,|;|:|\s-\s|\s—\s)\s*")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_EMPTY = {"", "none", "-", "n/a", "no comment"}
_BARE_NUMBER = re.compile(r"^\s*[#(]?\s*\d+\s*[.)]?\s*$")


class TextAnswer(BaseModel):
    answer: str = Field(description="Type your answer")


@dataclass
class TextResult:
    action: str                      # accept | decline | cancel | unclear | too_long | discuss
    data: BaseModel | None = None
    typed: dict = field(default_factory=dict)
    reason: str = ""


_HELP_WORDS = (r"\?|help\b|explain\b|what\b|why\b|how\s|i(\s+am|'m)?\s+(not\s+|confused)"
               r"|i\s+don'?t\s+(understand|know)|not\s+sure\b|confused\b|options\??|tell\s+me\s+more")
_HELP_ANCHORED = re.compile(rf"^\s*(?:{_HELP_WORDS})", re.I)
_HELP_ANYWHERE = re.compile(_HELP_WORDS, re.I)


def _asks_help(text: str, *, anchored: bool) -> bool:
    """Whether ``text`` asks for an explanation instead of answering: a question or help request
    where the field starts (free text, which anything would fill) or anywhere in it (a choice or
    number that filled nothing — an answer with a choice in it already accepted). A value that
    merely starts like a question ("How-staging") stays literal: only "how" plus a space counts.
    Theoretical gap, accepted: a literal answer starting with a help word ("what-db" as an
    environment name) pauses every time it is typed; no field takes such values today."""
    return bool((_HELP_ANCHORED if anchored else _HELP_ANYWHERE).search(text or ""))


@dataclass
class _Field:
    name: str
    kind: str                        # choice | number | text
    question: str
    choices: list = field(default_factory=list)      # [(label, value)]
    after: str | None = None         # the text field answered after this choice
    default: object = None
    empty_default: bool = False      # a pick-one with a default: 'none' or nothing typed gives it
    only_if: str | None = None       # asked only when this earlier choice is Yes, or "field=value";
                                 # otherwise its default
    words: bool = False              # a name or path, never an answer number: a bare number is asked again


def _plan(schema: type[BaseModel]) -> list[_Field]:
    hints = typing.get_type_hints(schema)
    names = list(schema.model_fields)
    out: list[_Field] = []
    for i, name in enumerate(names):
        info, t = schema.model_fields[name], hints[name]
        q = info.description or ""           # no description, no line of its own under the message
        default = None if info.is_required() else info.default
        extra = info.json_schema_extra or {}
        only_if = extra.get("only_if")
        owner = next((f for f in reversed(out) if f.kind == "choice" and f.after is None), None)
        if name in AFTER and owner is not None:
            owner.after = name               # e.g. ProgressAnswer's comment, after its number, goes with its choice
            continue
        if t is bool:
            out.append(_Field(name, "choice", q, [("Yes", True), ("No", False)], default=default))
        elif typing.get_origin(t) is typing.Literal:
            out.append(_Field(name, "choice", q, [(str(v), v) for v in typing.get_args(t)], default=default,
                              empty_default=default is not None))
        elif t in (int, float):
            out.append(_Field(name, "number", q, default=default))
        else:
            out.append(_Field(name, "text", q, default=default))
        out[-1].only_if, out[-1].words = only_if, bool(extra.get("words"))
    return out


async def send_form(ctx, text: str, schema: type[BaseModel]):
    """The one place a form is sent: ``QuestionRefused`` when ``text`` is over ``FORM_LIMIT``, else the
    client's result."""
    check_form(text)
    return await ctx.elicit(text, schema)


def _form(message: str, f: _Field, first: bool, n: int, total: int) -> str:
    # the message keeps its own lines (a deployment model to confirm is a listing), without blank ones
    lines = [ln.rstrip() for ln in message.splitlines() if ln.strip()] if first else []
    if f.question or not lines:
        lines.append((f"({n} of {total}) " if total > 1 else "") + _one_line(f.question or f.name.replace("_", " ")))
    if f.kind == "choice":
        opts = "; ".join(f"{i}) {label}" for i, (label, _) in enumerate(f.choices, 1))
        lines.append(f"Possible answers: {opts} — type one, or its number"
                     + (f", or 'none' for {f.default}" if f.empty_default else "")
                     + ("; add anything after a comma." if f.after else "."))
    elif f.kind == "number":
        lines.append("Type a number" + (f", or leave it empty for {f.default:g}." if f.default is not None else "."))
    elif f.default is not None:
        lines.append("Type your answer, or 'none' to leave it empty.")
    return "\n".join(lines)


def parse_choice(typed: str, choices: list) -> tuple[object, str] | None:
    """(the chosen value, the rest as comment) for a typed answer, or None when it names no option."""
    from .server import match_choice
    labels = [label for label, _ in choices]
    value = dict(choices)
    hit = match_choice(typed, labels)
    if hit is not None:
        return value[hit], ""
    m = _SPLIT.search(typed)
    if m:
        hit = match_choice(typed[:m.start()], labels)
        if hit is not None:
            return value[hit], typed[m.end():].strip()
    return None


def _read(f: _Field, text: str) -> tuple[dict, str | None]:
    """(the values ``text`` fills, or why it fills none) for one field's answer."""
    if f.kind == "choice":
        got = (f.default, "") if f.empty_default and text.strip().casefold() in _EMPTY \
            else parse_choice(text, f.choices)
        if got is None:
            return {}, f"the answer {text!r} names none of: " + ", ".join(label for label, _ in f.choices)
        return {f.name: got[0], **({f.after: got[1]} if f.after else {})}, None
    if f.kind == "number":
        m = _NUM.search(text)
        if m:
            return {f.name: float(m.group(0))}, None
        if text.strip().casefold() in _EMPTY and f.default is not None:
            return {f.name: f.default}, None
        return {}, f"the answer {text!r} is not a number"
    if f.words and _BARE_NUMBER.match(text):    # an answer number where a name is asked for (a check of the answer)
        return {}, f"the answer {text!r} is a number, but this question takes your own words"
    return {f.name: "" if text.strip().casefold() in _EMPTY else text.strip()}, None


TRIES = 3          # an unclear answer is asked again, in the same call, up to twice


def _shown(text: str) -> str:
    shown = _one_line(text)
    return repr(shown[:20] + "..." if len(shown) > 20 else shown)


def _note(f: _Field, text: str) -> str:
    """Why an answer that fills nothing was not taken, as the person reads it."""
    if f.words and _BARE_NUMBER.match(text):
        return f"{_shown(text)} is a number; this one takes your own words."
    return f"{_shown(text)} is not one of the answers."


def _again(form: str, bare: str, lead: str, note: str, attempt: int) -> str:
    """The same form again, headed by which try this is and why the last answer was not taken (the owner's check:
    a retry must say so). When that does not fit: the form without its opening message (``bare``), then the form
    with its opening message (``lead``) shortened to fit, so the note always shows."""
    note = f"Try {attempt} of {TRIES}: {note}"
    for candidate in (f"{note}\n{form}", f"{note}\n{bare}" if bare else ""):
        if candidate and len(candidate) <= FORM_LIMIT:
            return candidate
    rest = form[len(lead):].lstrip("\n") if lead and form.startswith(lead) else form
    room = FORM_LIMIT - len(note) - len(rest) - 2
    if lead and room > 20:
        return f"{note}\n{_one_line(lead)[:room - 1].rstrip()}\u2026\n{rest}"
    return f"{note}\n{rest}"[:FORM_LIMIT]


def _only_if_met(only_if: str, values: dict) -> bool:
    """Whether an ``only_if`` gate passes: ``field`` (legacy: the earlier value is truthy) or ``field=value``
    (equality, for Literal gates such as ``expects_return=yes``)."""
    if "=" in only_if:
        field, want = only_if.split("=", 1)
        return str(values.get(field)) == want
    return bool(values.get(only_if))


async def elicit_text(ctx, message: str, schema: type[BaseModel], checks: dict | None = None) -> TextResult:
    """Ask ``schema`` through plain text forms (module docstring) and return it filled, or why not. An answer
    that fills nothing is asked again with a note, up to ``TRIES`` times in all, before ``unclear`` is returned;
    earlier answers are kept in ``typed`` under ``<field>:earlier``. ``checks`` maps a field to a function of the
    typed text that returns None, or the note to ask again with (for example: a log path that does not exist)."""
    checks = checks or {}
    plan = _plan(schema)
    values: dict = {}
    typed: dict = {}
    asked, skipped = 0, 0
    for f in plan:
        if f.only_if and not _only_if_met(f.only_if, values):
            values[f.name] = f.default                 # ruled out by an earlier answer: not asked
            skipped += 1
            continue
        asked += 1
        form = _form(message, f, asked == 1, asked, len(plan) - skipped)
        bare = _form(message, f, False, asked, len(plan) - skipped) if asked == 1 and f.question else ""
        lead = "\n".join(ln.rstrip() for ln in message.splitlines() if ln.strip()) if asked == 1 else ""
        shown = form
        for attempt in range(1, TRIES + 1):
            try:
                result = await send_form(ctx, shown, TextAnswer)
            except QuestionRefused as exc:
                return TextResult("too_long", typed=typed, reason=f"{exc}; nothing was asked")
            if result.action != "accept":
                return TextResult(result.action, typed=typed, reason=f"the person chose to {result.action}")
            text = result.data.answer
            if f.name in typed:
                typed.setdefault(f"{f.name}:earlier", []).append(typed[f.name])
            typed[f.name] = text
            if f.kind == "text" and _asks_help(text, anchored=True):
                return TextResult("discuss", typed=typed,
                                  reason="the person asked for an explanation first: explain it in chat, then ask again")
            filled, why = _read(f, text)
            note = _note(f, text) if why else None
            if why is None and f.name in checks and (note := checks[f.name](text)):
                why = f"the answer {text!r}: {note}"
            if why is None:
                values.update(filled)
                break
            if f.kind != "text" and _asks_help(text, anchored=False):
                return TextResult("discuss", typed=typed,
                                  reason="the person asked for an explanation first: explain it in chat, then ask again")
            if attempt == TRIES:
                return TextResult("unclear", typed=typed, reason=f"{why}, after {TRIES} tries; ask again later")
            shown = _again(form, bare, lead, note, attempt + 1)
    return TextResult("accept", schema(**values), typed)
