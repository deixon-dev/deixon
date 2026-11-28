"""A requirement the gates have seen is removed only with the person's yes.

The requirements document is the widest escape hatch: it is the agent's own file, so deleting a requirement cleared every reason that named it (``uncovered``, an
untagged requirement, a contradiction), and nothing remembered the text. This module closes it.

The mechanism:
- every time a done-gate (``done_check``, ``refine_done``) or ``analyse_behaviour`` with ``root`` reads a
  requirements document, each id it holds is recorded in ``.deixon/requirements-seen.json``, keyed by the
  document's path, with the sentence first seen (``seen``);
- an id recorded there but missing from the document now is a ``requirement-removed`` reason until the person
  answers the exact question it gives with ``Yes, remove it`` (``done_reasons``). Restoring the requirement also
  clears it; any other answer holds it and asks the agent to put the requirement back;
- the question's id is fixed by its text, which quotes the sentence, so a reworded question stays open.

Edits to a requirement's text are not checked: refining the text after an answer is the normal path (skill step
6). A document under a new path starts a new record.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..layout import state_path
from .questions import FORM_LIMIT, QuestionLog, question_form, question_id

KIND = "requirement-removed"
YES, NO = "Yes, remove it", "No, keep it"
CHOICES = [YES, NO]
_SENTENCE_MAX = 160


def _store(root: str | Path) -> Path:
    return state_path(root, "requirements-seen.json")


def _key(root: str | Path, requirements: str | Path) -> str:
    p = Path(requirements).resolve()
    try:
        return str(p.relative_to(Path(root).resolve()))
    except ValueError:
        return str(p)


def _load(root) -> dict:
    p = _store(root)
    return json.loads(p.read_text()) if p.exists() else {}


def seen(root: str | Path, requirements: str | Path, reqs) -> list[str]:
    """Record every id ``reqs`` holds that this document's record lacks; returns the ids added."""
    data = _load(root)
    doc = data.setdefault(_key(root, requirements), {})
    added = [rid for rid in sorted(reqs.ids) if rid not in doc]
    for rid in added:
        doc[rid] = reqs.items[rid].sentence
    if added:
        p = _store(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return added


def question(rid: str, sentence: str) -> str:
    """The one question for a removed requirement: its id and the sentence the gates saw, cut to fit the form."""
    s = " ".join(sentence.split())
    for cut in (_SENTENCE_MAX, 100, 60):
        short = s if len(s) <= cut else s[:cut - 1].rstrip() + "…"
        text = f"{rid} was in the requirements and has been taken out: \"{short}\". Should it go?"
        if len(question_form(text, "", None, CHOICES)) <= FORM_LIMIT:
            return text
    return f"{rid} was in the requirements and has been taken out. Should it go?"


def removed(root: str | Path, requirements: str | Path, reqs) -> dict[str, str]:
    """Ids this document's record holds that the document no longer has, with the sentence first seen."""
    doc = _load(root).get(_key(root, requirements), {})
    return {rid: s for rid, s in sorted(doc.items()) if rid not in reqs.ids}


def done_reasons(root: str | Path, requirements: str | Path, reqs) -> list[str]:
    """A reason per removed requirement the person has not agreed to remove."""
    out = []
    qs = QuestionLog(root).questions()
    for rid, sentence in removed(root, requirements, reqs).items():
        text = question(rid, sentence)
        q = qs.get(question_id(KIND, text))
        if q is None or q.status != "answered":
            out.append(f"{KIND}: {rid} was seen in {_key(root, requirements)} and is gone; ask the person with "
                       f"ask_user, kind {KIND!r}, question {text!r}, choices {CHOICES!r}, requirement_ids [{rid!r}]")
        elif q.answer != YES:
            out.append(f"{KIND}: the person answered {q.answer!r} ({q.id}) about {rid}: put it back in the "
                       "requirements, as it was or as they said")
    return out


def check(root: str | Path, requirements: str | Path, reqs) -> list[str]:
    """What a gate calls: record what is there now, then report what has gone."""
    seen(root, requirements, reqs)
    return done_reasons(root, requirements, reqs)
