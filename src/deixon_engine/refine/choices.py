"""The person's confirmation of the model's own choices (requirements mode, skill step 3b).

An ``@input`` says what comes from outside; an ``@choice name: words`` says what the
model settled that no requirement states (a type, range, bound or default). The tags
are declared, so the gate can see them; the mechanism mirrors ``inputs-confirm``:

- one ``choices-unconfirmed`` question per choice name, whose text carries the claim
  (the words), so its id changes with the claim and a changed claim is asked again;
- ``done`` holds until the person confirms each choice; any other answer goes back
  to the agent to remodel.

The same tags and questions serve both sides: TLA+ definitions and Alloy paragraphs.
"""

from __future__ import annotations

from pathlib import Path

from .analysis import RefineFinding, _sentences
from .questions import FORM_LIMIT, QuestionLog, question_id

KIND = "choices-unconfirmed"
CHOICE_YES, CHOICE_NO = "Yes, keep it", "No — change it (say how)"
CHOICES = [CHOICE_YES, CHOICE_NO]


def tla_choices(mod) -> list[tuple[str, str, str, list[str]]]:
    """(name, words, definition, its @req ids) per ``@choice`` tag, in definition order."""
    out = []
    for name, d in mod.definitions.items():
        for n, w in d.tags.choice:
            out.append((n, w, name, list(d.tags.req)))
    return out


def alloy_choices(model) -> list[tuple[str, str, str, list[str]]]:
    """(name, words, paragraph, its @req ids) per ``@choice`` tag, in file order."""
    out = []
    for p in model.paragraphs:
        for n, w in p.tags.choice:
            out.append((n, w, f"{p.kind} {p.name or '@' + str(p.line)}", list(p.tags.req)))
    return out


def choice_question(name: str, words: str, element: str) -> tuple[str, list[str]]:
    """The question that puts one choice's claim to the person. The text carries the claim,
    so its id changes with the words and a reworded claim is asked again; past the form
    limit (a long element label) it shortens to the name, still carrying what is asked."""
    from .questions import question_form
    text = f"{element} settles {name} as \"{words}\", which no requirement states. Keep it?"
    if len(question_form(text, "", None, CHOICES)) > FORM_LIMIT:
        text = f"{element} settles {name}, which no requirement states. Keep it as modelled?"
    return text, [CHOICE_YES, CHOICE_NO]


def grouped(entries: list[tuple[str, str, str, list[str]]]) -> list[tuple[str, str, str, list[str]]]:
    """(name, words, elements, their @req ids) per ``@choice`` name: one choice named on several
    elements is one question (the lint refuses one name saying different things)."""
    out: dict[str, tuple[str, list[str], list[str]]] = {}
    for n, w, element, ids in entries:
        words, elements, seen = out.setdefault(n, (w, [], []))
        elements.append(element)
        seen.extend(i for i in ids if i not in seen)
    return [(n, w, " and ".join(elements), ids) for n, (w, elements, ids) in out.items()]


def confirm_findings(entries: list[tuple[str, str, str, list[str]]], reqs, root: str | Path | None,
                     ) -> list[RefineFinding]:
    """``choices-unconfirmed``, one finding per choice the person has not confirmed: ask them
    (the exact call), or, after any answer but the confirming one, remodel to match what they
    said. Without ``root`` no answer can be read, so every choice is asked."""
    found = []
    for name, words, element, ids in grouped(entries):
        if not words:
            continue                                  # the lint refuses it; there is nothing to ask
        text, choices = choice_question(name, words, element)
        q = (QuestionLog(root).questions() if root is not None else {}).get(question_id(KIND, text))
        tagged = f"choice {name}"
        if q is None or q.status != "answered":
            found.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                      f"the person has not confirmed the modelling choice {name} on {element}: "
                                      f"ask them with ask_user, kind {KIND!r}, question {text!r}, choices "
                                      f"{choices!r}, requirement_ids {ids!r}", [], tagged))
        elif q.answer != CHOICE_YES:
            found.append(RefineFinding(KIND, ids, _sentences(reqs, ids),
                                      f"the person answered {q.answer!r} ({q.id}): remodel {element} to match "
                                      f"what they said about {name} (a changed claim is asked again)", [], tagged))
    return found
