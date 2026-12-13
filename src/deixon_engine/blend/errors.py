"""The closed refusal vocabulary of the blend slice, and its refusal row.

A refusal is a structured, non-finding row (design ``0.7.0-agent-instruction-slices`` §6): it names the
reason from the closed list, the quote and ``file:line`` it was asked about, the subject it resolved (or
``none``), the scope it searched, the anchor or control that is missing, and the nearest admissible next
step. Nothing here is a finding, and no wording here says an instruction set and a codebase correspond or
fail to correspond: a blend has no such relation to test.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import Refusal

#: The closed list. A reason outside it is an engine bug, not a new refusal.
REFUSAL_CODES = frozenset({
    "unanchored-prose",
    "ambiguous-or-unresolved-subject",
    "no-code-path",
    "declaration-only",
    "no-both-halves-mismatch",
    "unparsed-or-out-of-scope",
    "census-control-failed",
    "census-undetermined",
    "security-admission-failed",
})


class BlendRefused(Refusal):
    """The tree offers no blend slice at all: no instruction half, or no entry point that acts."""


@dataclass(frozen=True)
class Refused:
    """One refusal row. Every field is printed, so a reader can check the refusal without trusting it."""

    reason: str
    about: str              # the quote or site the row is about
    subject: str | None     # the resolved subject, or None
    scope: str              # what was searched
    missing: str            # the anchor or control that is missing
    next_step: str          # the nearest admissible next step

    def __post_init__(self):
        if self.reason not in REFUSAL_CODES:
            raise ValueError(f"{self.reason!r} is not one of the design's refusal codes")

    def to_dict(self) -> dict:
        return {"refused": self.reason, "about": self.about, "subject": self.subject,
                "searched": self.scope, "missing": self.missing, "next_step": self.next_step}

    def __str__(self) -> str:
        subject = self.subject if self.subject is not None else "none"
        return (f"REFUSED {self.reason}; {self.about}; resolved subject {subject}; searched {self.scope}; "
                f"missing {self.missing}; next step {self.next_step}")
