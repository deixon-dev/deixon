"""The reentrant/lifecycle/pool contract question (A6/A7).

One question, three choices, each mapped to the spec obligation it becomes. The answer is
collected through the existing question mechanisms (``ask_user`` with ``choices`` in code mode;
the meta-pattern's ``questions`` in requirements mode) and is never defaulted: there is no
silent branch, so an unanswered contract stays an open question, not a guess.

The obligations are prose (the person does not read TLA+/Alloy): the spec author turns the
chosen obligation into the per-language property.
"""

from __future__ import annotations

from dataclasses import dataclass

QUESTION = (
    "When a second call arrives while the first is active on this resource, which contract must "
    "it keep: refuse, serialize, or create independent resources?"
)

CHOICES = ("refuse", "serialize", "independent-resources")

#: the obligation each answer becomes, in the person's words
OBLIGATION = {
    "refuse": "the re-entered method refuses while active: an active-to-reenter guard, so the "
              "second call raises or returns the existing cursor instead of resetting shared state.",
    "serialize": "the second call waits or queues until the first finishes: a lock or queue held "
                 "between the two calls, so the reset runs after the first lifetime ends.",
    "independent-resources": "each call gets its own resource: a fresh pool per lifetime with no "
                             "shared cursor, so a reentrant call cannot reset or duplicate another "
                             "lifetime's state.",
}


@dataclass(frozen=True)
class ReentrantContract:
    question: str
    choices: tuple[str, ...]
    obligation: dict[str, str]

    def for_answer(self, answer: str) -> str:
        """The obligation an answer selects; refused for an answer that is not one of the choices,
        so nothing is silently defaulted."""
        if answer not in self.obligation:
            raise ValueError(f"answer must be one of {self.choices}, got {answer!r}")
        return self.obligation[answer]


def reentrant_contract() -> ReentrantContract:
    return ReentrantContract(QUESTION, CHOICES, dict(OBLIGATION))


def reentrant_subject(state: str) -> str:
    """The typed-question subject that records the person's contract answer for one shared resource.

    ``answer_question(root, reentrant_subject(state))`` is the code-mode consumer: it asks the
    contract question, offers the three choices, and stores the answer keyed by the resource it
    guards (``deploy/answers.py``). The spec author turns the stored answer into the obligation
    (``for_answer``) and from it into the per-language property.
    """
    return f"reentrant:{state}"


def contract_question_for(state: str) -> dict:
    """The slice-proposal question a reentrant slice emits: the subject, the question, the three
    choices and the obligation each answer selects. The answer changes the modelled property."""
    return {"id": reentrant_subject(state), "kind": "reentrant-contract", "question": QUESTION,
            "choices": list(CHOICES), "obligations": dict(OBLIGATION)}
