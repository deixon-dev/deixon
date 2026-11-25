"""The person's answers to sharing questions: is one object used by several threads at once?

The static concurrency facts (``index/concurrency.py``) cannot tell whether two of the user's own
threads share one object; a race reached only from the "caller" context depends on it, and the
facts say so as a *sharing question*. A static confirmation (``confirm.py``) lists the question
as an assumption until a person answers it.

``.deixon/answers.json``::

    {"sharing": {"kazoo.recipe.lock.Lock": {"question": "Is one `kazoo.recipe.lock.Lock` object used by
                 several threads at once?", "shared": true, "comment": "...", "elicitation": {...}}}}

Written only through ``SharingAnswers.record``, which refuses anything that did not arrive by MCP
elicitation (the ``answer_sharing_question`` tool); the shell CLI refuses that tool, since a shell
cannot reach the person. Answers are keyed by the object's class (``about``), never by the facts'
question number, which changes as the code does.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .deploy.store import _require_elicitation
from .errors import Refusal
from .layout import state_path

PREFIX = "sharing:"


def sharing_id(owner: str) -> str:
    return PREFIX + owner


def sharing_text(owner: str, is_class: bool = True) -> str:
    if is_class:
        return f"Is one `{owner}` object used by several threads at once?"
    return f"Do several threads use module `{owner}` at once?"


class SharingAnswers:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.path = state_path(root, "answers.json")

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text())
        except json.JSONDecodeError as exc:
            raise Refusal(f"{self.path} is not JSON ({exc}); it is written only by answer_sharing_question") from exc
        return data if isinstance(data, dict) else {}

    def all(self) -> dict[str, dict]:
        """Every recorded answer that carries its elicitation record, by owner (pinned driver mode: only those a
        signed envelope backs)."""
        from .driver.backing import pinned, sharing_backed
        strict = pinned() is not None
        return {k: v for k, v in (self._load().get("sharing") or {}).items()
                if isinstance(v, dict) and (v.get("elicitation") or {}).get("action") == "accept"
                and (not strict or sharing_backed(self.root, k, v.get("shared"), v.get("elicitation")))}

    def get(self, owner: str) -> dict | None:
        return self.all().get(owner)

    def record(self, owner: str, question: str, shared: bool | str, comment: str = "", *, via: str,
               elicitation: dict | None) -> dict:
        from .deploy.answers import yes_no_unknown
        _require_elicitation(via, elicitation, f"an answer to the sharing question about {owner}")
        normalized = yes_no_unknown(shared)
        if normalized is None:
            raise Refusal(f"a sharing answer is yes, no or unknown, got {shared!r}")
        shared = normalized
        data = self._load()
        rec = {"question": question, "shared": shared, "comment": comment, "elicitation": dict(elicitation),
               "at": time.time()}
        data.setdefault("sharing", {})[owner] = rec
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=1, sort_keys=True))
        return rec


def resolve_question(facts, question_id: str) -> tuple[str, str]:
    """(owner, question text) for a facts question id (``Q3``) or ``sharing:<class or module>``."""
    q = next((q for q in facts.questions if q.id == question_id), None)
    if q is not None:
        return q.about, q.question
    if question_id.startswith("loop:"):      # the project loop's question (answered by answer_question)
        from .deploy.answers import loop_question
        return loop_question(facts, question_id)
    if question_id.startswith(PREFIX):
        owner = question_id[len(PREFIX):]
        if getattr(facts, "_owners", None):
            classes, modules = facts._owners          # every language names owners the same way
        else:
            eng = getattr(facts, "_engine", None)
            classes = eng.e.classes if eng is not None else {}
            modules = set(eng.e.dotted_rel) if eng is not None else set()
        if owner in classes:
            return owner, sharing_text(owner)
        if owner in modules:
            return owner, sharing_text(owner, is_class=False)
        raise Refusal(f"{owner!r} is neither a class nor a module of this code")
    raise Refusal(f"no sharing question {question_id!r}: use an id the concurrency facts or a confirmation "
                  f"listed (Q<n> or {PREFIX}<class>)")
