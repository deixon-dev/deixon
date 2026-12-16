"""Read a requirements document: numbered requirements, the only home of their sentences.

Accepted forms, one requirement per line (continuation lines are joined until a blank line
or the next requirement):

    R1. Employees submit expenses.
    - R2: Managers approve expenses.
    **R3** Approvals above $5,000 need two approvers.
    FR-004 Finance pays approved expenses.

A ``## Module <name>`` heading assigns the requirements under it to a module.
A ``## Feature <name>`` heading assigns the requirements under it to a greenfield feature slice; ``NFR-*``
requirements are always system-wide (they constrain every feature's specs) whatever heading they sit under.

Duplicate ids refuse loudly (``DuplicateRequirement``): last-wins silently dropped one requirement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import Refusal


class DuplicateRequirement(Refusal):
    """A requirements document reuses an id: rename one, the reader keeps none silently."""

_REQ = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?((?:R|FR-?|NFR-?|C)\d+)(?:\*\*)?\s*[.:)]?\s+(\S.*)$")
_MODULE = re.compile(r"^#{2,}\s*Module\s+(\S+)", re.I)
_FEATURE = re.compile(r"^#{2,}\s*Feature\s+(\S+)", re.I)
_CONTEXT = re.compile(r"^#{2,}\s*Context\b", re.I)


@dataclass(frozen=True)
class Requirement:
    id: str
    sentence: str
    module: str | None
    line: int
    feature: str | None = None
    context: bool = False
    grounded: tuple = ()          # raw `@grounded` targets in order (at most one allowed)
    lean: tuple = ()              # raw `@lean` anchors in order (zero or more allowed)

    @property
    def system_wide(self) -> bool:
        """NFR requirements constrain every feature's specs, whatever heading they sit under."""
        return self.id.startswith("NFR")


@dataclass
class Requirements:
    items: dict[str, Requirement] = field(default_factory=dict)
    duplicates: list[str] = field(default_factory=list)

    @property
    def ids(self) -> set[str]:
        return set(self.items)

    def sentences(self) -> dict[str, str]:
        return {k: v.sentence for k, v in self.items.items()}

    def features(self) -> list[str]:
        """Feature slices in first-seen order."""
        out = []
        for r in self.items.values():
            if r.feature and r.feature not in out:
                out.append(r.feature)
        return out

    def unsliced(self) -> list[str]:
        """Functional requirements in no feature slice (a slicing gap; NFRs are system-wide by design,
        and FX-a context requirements describe the existing system, not the feature)."""
        return [rid for rid, r in self.items.items() if not r.system_wide and not r.feature and not r.context]

    def context_ids(self) -> list[str]:
        """Context requirements (FX-a: existing behaviour the feature relies on), in document order."""
        return [rid for rid, r in self.items.items() if r.context]


ASSUMED_STATUS = "assumed: stated by the person, not checked against the code"


def assumed(reqs: Requirements) -> list[dict[str, str]]:
    """The done gates' context listing (FX-a): every context requirement with its sentence, shown in the
    report, never a reason to block."""
    sentences = reqs.sentences()
    return [{"id": rid, "sentence": sentences[rid], "status": ASSUMED_STATUS} for rid in reqs.context_ids()]


_GROUNDED = re.compile(r"(?<!\S)@grounded\s*(\S*)")
_LEAN = re.compile(r"(?<!\S)@lean\s+(\S+)|(?<!\S)@lean\s*$")


def _strip_grounded(sentence: str) -> tuple[str, tuple]:
    """Split trailing `@grounded <target>` markers off a sentence, in order."""
    found = tuple(_GROUNDED.findall(sentence))
    return _GROUNDED.sub("", sentence).strip(), found


def _strip_lean(sentence: str) -> tuple[str, tuple]:
    """Split trailing `@lean <anchor>` markers off a sentence, in order; anchor text stays verbatim."""
    found = tuple(m.group(1) if m.group(1) is not None else "" for m in _LEAN.finditer(sentence))
    return _LEAN.sub("", sentence).strip(), found


def read_requirements(text: str) -> Requirements:
    reqs = Requirements()
    module, feature, in_context, cur = None, None, False, None
    for n, line in enumerate(text.splitlines(), 1):
        if m := _MODULE.match(line):
            module, cur = m.group(1), None
            continue
        if m := _FEATURE.match(line):
            feature, in_context, cur = m.group(1), False, None
            continue
        if _CONTEXT.match(line):
            in_context, cur = True, None
            continue
        if m := _REQ.match(line):
            rid = m.group(1)
            if rid in reqs.items:
                reqs.duplicates.append(rid)
            # FX-a: context needs the section AND the C prefix; a misplaced id stays gated.
            sentence, grounded = _strip_grounded(m.group(2).strip())
            sentence, lean = _strip_lean(sentence)
            cur = Requirement(rid, sentence, module, n, feature,
                              in_context and rid.startswith("C"), grounded, lean)
            reqs.items[rid] = cur
            continue
        if cur and line.strip() and not line.lstrip().startswith("#"):
            sentence, grounded = _strip_grounded(f"{cur.sentence} {line.strip()}")
            sentence, lean = _strip_lean(sentence)
            cur = Requirement(cur.id, sentence, cur.module, cur.line, cur.feature,
                              cur.context, cur.grounded + grounded, cur.lean + lean)
            reqs.items[cur.id] = cur
        elif not line.strip():
            cur = None
    if reqs.duplicates:
        seen = sorted(set(reqs.duplicates))
        raise DuplicateRequirement(
            f"duplicate requirement id(s), rename one: {', '.join(seen)}")
    return reqs


def extract_feature(text: str, feature: str) -> str:
    """The per-feature requirements document: the feature's functional requirements plus every system-wide
    (NFR) requirement, in document order, so the existing per-feature loop runs on files unchanged."""
    reqs = read_requirements(text)
    if feature not in reqs.features():
        raise KeyError(f"no feature {feature!r} in the requirements document")
    want = {rid for rid, r in reqs.items.items() if r.system_wide or r.feature == feature}
    lines, keep = [], False
    for line in text.splitlines():
        if _FEATURE.match(line) or _MODULE.match(line):
            keep = False
            continue
        if m := _REQ.match(line):
            keep = m.group(1) in want
            if keep:
                lines.append(line)
            continue
        if keep and line.strip():
            lines.append(line)
        elif not line.strip():
            keep = False
    return "\n".join(lines) + "\n" if lines else ""


def load_requirements(path: str | Path) -> Requirements:
    return read_requirements(Path(path).read_text())
