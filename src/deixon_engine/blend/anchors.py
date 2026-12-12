"""Anchor extraction: instruction prose read mechanically, never inferred (design §2).

An anchor is ``{obligation_id, exact_quote, file:line, subject(s), modality}``. Recognition is lexical and the
rule is never paraphrased into a stronger one:

* the **sentence** carrying the modal word is the quote, so the obligation's text is printed verbatim;
* **scope** is the nearest enclosing heading, decided by the heading levels, and a heading's scope ends at the
  next heading at the same or higher level;
* the **subject** is a literal identifier in backticks on the sentence itself; a sentence that opens with a
  pronoun (It/This/These/They) takes the paragraph's own declaration — the first backticked identifier of the
  bullet or term it belongs to, never an inferred antecedent — and a sentence with no literal subject at all
  is **unanchored**, refused with its file:line rather than guessed;
* an unrecognised modality (``should``, ``prefer``, ``aim to``) scores 0.0 and is a refused row naming the
  missed word: severity governs anchorability, never whether the target counts.

A pronoun, an “appropriate validation”, an inferred permission or an inferred idempotency is never a fact. The
rows distinguish what the text *declares* from what the code *does*; the code side is :mod:`blend.code`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .errors import Refused

#: The modality lexicon: ``(pattern, label, severity)``. Order matters — the first match wins and the strongest
#: wording is listed first, so ``must not`` never degrades into ``must``. ``only`` is anchored as a modality only
#: in its restricting form (``only if/when/after/before``, ``may/must/can only``): "the only writer" is a
#: description, not an obligation, and reading it as one would invent a rule the text does not state.
LEXICON: tuple[tuple[str, str, float], ...] = (
    (r"\bnever\b", "never", 1.0),
    (r"\brequires? permission\b", "requires permission", 1.0),
    (r"\bmust not\b", "must not", 1.0),
    (r"\bmust\b", "must", 0.8),
    (r"\balways\b", "always", 0.8),
    (r"(?:\bonly\s+(?:if|when|after|before)\b|\b(?:may|must|can)\s+only\b)", "only", 0.8),
    (r"\bbefore\b", "before", 0.6),
    (r"\bafter\b", "after", 0.6),
    (r"\bretry up to\b", "retry up to", 0.6),
    (r"\bon failure\b", "on failure", 0.6),
)

#: Words that are recognisably a modality but not one the lexicon anchors: a refused row, never an anchor.
UNRECOGNISED = ("should", "prefer", "aim to", "ideally", "recommended")

#: The words the cheap "does this page impose anything" test looks for (``boundary._obligation_sentence``).
MODAL_WORDS = tuple(label for _, label, _ in LEXICON) + UNRECOGNISED

CARDINALITY = ("exactly once", "at most once", "once per", "idempotent", "at least once", "each time")

#: Wording that puts the duty on the sentence's addressee rather than on the code. A page that says the *user* must
#: call something is read as addressing the reader, so the code half is refused instead of reported as an absence:
#: the library cannot enforce a user's duty, and calling that an absence would be a false finding.
ADDRESSED_TO_USER = ("by the user", "the user must", "users must", "you must", "the caller must", "callers must",
                     "must be called by")

_TICK = re.compile(r"`([^`]+)`")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*(?:\(\))?$")
_PRONOUN = re.compile(r"^(it|this|these|they|that|its)\b", re.I)
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_SPEAKER = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Anchor:
    """One obligation read off the instruction half, with the quote and where it came from."""

    id: str
    quote: str
    file: str
    line: int
    heading: str
    heading_level: int
    modality: str
    severity: float
    subjects: tuple[str, ...]
    subject_source: str = "sentence"    # sentence | paragraph-declaration
    declares_cardinality: bool = False
    addressed_to_user: bool = False

    @property
    def subject(self) -> str | None:
        return self.subjects[0] if self.subjects else None

    def to_dict(self) -> dict:
        return {"id": self.id, "quote": self.quote, "at": f"{self.file}:{self.line}", "heading": self.heading,
                "modality": self.modality, "severity": self.severity, "subjects": list(self.subjects),
                "subject_source": self.subject_source, "declares_cardinality": self.declares_cardinality,
                "addressed_to_user": self.addressed_to_user}


@dataclass
class AnchorSet:
    anchors: list[Anchor] = field(default_factory=list)
    refusals: list[Refused] = field(default_factory=list)

    def by_subject(self) -> dict[str, list[Anchor]]:
        out: dict[str, list[Anchor]] = {}
        for a in self.anchors:
            for s in a.subjects:
                out.setdefault(s, []).append(a)
        return out

    def to_dict(self) -> dict:
        return {"anchors": [a.to_dict() for a in self.anchors],
                "refused": [r.to_dict() for r in self.refusals]}


def modality_at(text: str) -> tuple[str, float, int] | None:
    """The strongest modality in ``text``: its label, the severity the lexicon gives it, and where it starts."""
    for pattern, label, severity in LEXICON:
        m = re.search(pattern, text, re.I)
        if m:
            return label, severity, m.start()
    return None


def modality_of(text: str) -> tuple[str, float] | None:
    """The strongest modality word in ``text``, with the severity the lexicon gives it."""
    hit = modality_at(text)
    return (hit[0], hit[1]) if hit else None


def subjects_of(unit: str, modal_at: int) -> tuple[tuple[str, ...], str]:
    """The obligation's governed subject(s), read off the sentence and never inferred.

    The subject is what the modal word governs: the literal identifiers between the start of the sentence and the
    modal word when they are a coordinated list (``One and only one of `a`, `b` or `c` must ...``), else the first
    literal identifier of the sentence. Identifiers after the modal word belong to the rule's own wording
    (``... or `Ledger` throws when it is constructed``) and are not subjects of the obligation."""
    head = unit[:modal_at]
    lead = _ticked(head)
    if len(lead) >= 2 and re.search(r",|\bor\b|\band\b", head):
        return tuple(dict.fromkeys(lead)), "sentence"
    if lead:
        return (lead[0],), "sentence"
    rest = _ticked(unit)
    return ((rest[0],), "sentence") if rest else ((), "sentence")


def _sentences(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """A prose run, one sentence per unit, each with the line its first word is on."""
    joined = " ".join(text.strip() for _, text in lines)
    char_line: list[int] = []
    for line_no, text in lines:
        char_line.extend([line_no] * (len(text.strip()) + 1))
    starts = [0] + [m.end() for m in _SPEAKER.finditer(joined)]
    units: list[tuple[int, str]] = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(joined)
        piece = joined[start:end].strip()
        if piece:
            units.append((char_line[min(start, len(char_line) - 1)], piece))
    return units


def _items(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Split a paragraph into quotable units.

    A bullet list and the prose beside it are different subjects: a line at column 0 that is not a bullet ends
    the list, so a prose sentence is never appended to the bullet above it and read under that bullet's subject.
    A bullet item is one unit (its continuations are indented); a prose run is one unit per sentence.
    """
    blocks: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    cur_is_bullet = False
    for line_no, text in lines:
        is_bullet = bool(_BULLET.match(text))
        indented = text[:1].isspace()
        if cur and (is_bullet or (not indented and cur_is_bullet)):
            blocks.append(cur)
            cur = []
        if not cur:
            cur_is_bullet = is_bullet
        cur.append((line_no, text))
    if cur:
        blocks.append(cur)
    units: list[tuple[int, str]] = []
    for block in blocks:
        if any(_BULLET.match(text) for _, text in block):
            items: list[tuple[int, str]] = []
            for line_no, text in block:
                if _BULLET.match(text) or not items:
                    items.append((line_no, text.strip()))
                else:
                    first, prev = items[-1]
                    items[-1] = (first, f"{prev} {text.strip()}")
            units.extend(items)
        else:
            units.extend(_sentences(block))
    return units


def _ticked(text: str) -> list[str]:
    out = []
    for raw in _TICK.findall(text):
        token = raw.strip()
        if _IDENT.match(token):
            out.append(token[:-2] if token.endswith("()") else token)
    return out


def _paragraphs(text: str):
    """Yield ``(first_line, lines, heading_text, heading_level)`` for each paragraph of a Markdown text."""
    heading, level = "", 0
    para: list[tuple[int, str]] = []

    def flush():
        nonlocal para
        if para:
            yield_lines = para
            para = []
            return [(para_start, yield_lines, heading, level)]
        return []

    para_start = 0
    out = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        m = _HEADING.match(raw)
        if m:
            out.extend(flush())
            heading, level = m.group(2), len(m.group(1))
            continue
        if not raw.strip():
            out.extend(flush())
            continue
        if not para:
            para_start = line_no
        para.append((line_no, raw))
    out.extend(flush())
    return out


def read_anchors(instruction_files) -> AnchorSet:
    """Every anchor the instruction half states, and every sentence it states that cannot be anchored."""
    found = AnchorSet()
    counter = 0
    for source in instruction_files:
        text = source.text
        if source.kind == "skill":
            text = _frontmatter_as_paragraph(text)
        if source.kind in ("mcp-config", "agent-config"):
            text = _config_as_paragraph(text)
        for first_line, lines, heading, level in _paragraphs(text):
            declaration = next((t for _, line in lines for t in _ticked(line)), "")
            for unit_line, unit in _items(lines):
                hit = modality_at(unit)
                missed = next((w for w in UNRECOGNISED if re.search(rf"\b{re.escape(w)}\b", unit, re.I)), None)
                if hit is None:
                    if missed:
                        found.refusals.append(Refused(
                            "unanchored-prose", f"{source.rel}:{unit_line} “{unit}”", None,
                            "instruction sentences of this file",
                            f"an anchored modality: “{missed}” is not one the lexicon anchors",
                            "quote a must/never/only/before sentence for the same behaviour, or record a "
                            "requirements question"))
                    continue
                word, severity, at = hit
                subjects, source_kind = subjects_of(unit, at)
                if not subjects and _PRONOUN.match(unit) and declaration:
                    subjects, source_kind = (declaration,), "paragraph-declaration"
                if not subjects:
                    found.refusals.append(Refused(
                        "unanchored-prose", f"{source.rel}:{unit_line} “{unit}”", None,
                        "instruction sentences of this file",
                        "a literal subject (a tool, function, path, route, state field or skill name) in the "
                        "sentence",
                        "name the tool/function/path the obligation is about, then re-read the sentence"))
                    continue
                counter += 1
                found.anchors.append(Anchor(
                    id=f"{source.kind[:3].upper()}{counter}", quote=unit, file=source.rel, line=unit_line,
                    heading=heading, heading_level=level, modality=word, severity=severity,
                    subjects=tuple(dict.fromkeys(subjects)), subject_source=source_kind,
                    declares_cardinality=any(c in unit.lower() for c in CARDINALITY),
                    addressed_to_user=any(p in unit.lower() for p in ADDRESSED_TO_USER)))
    return found


def _frontmatter_as_paragraph(text: str) -> str:
    """A ``SKILL.md``'s frontmatter, kept as a paragraph the same reader reads: declared fields are rows, and a
    declared ``exactly once`` is a cardinality the code half must then match or the row is declaration-only."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    end = next((i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
    if end is None:
        return text
    body = "\n".join(lines[1:end])
    rest = "\n".join(lines[end + 1:])
    declared = "\n".join(f"- `{m.group(1)}` {m.group(2)}" for m in
                         re.finditer(r"^\s*([A-Za-z_][\w-]*)\s*:\s*(.+)$", body, re.M))
    return f"# SKILL.md frontmatter\n\n{declared}\n\n{rest}" if declared else rest


def _config_as_paragraph(text: str) -> str:
    """An MCP/agent config, read as declared tool names and fields, never as a runtime guarantee."""
    names = re.findall(r'"(?:name|tool)"\s*:\s*"([^"]+)"', text)
    return "# agent config\n\n" + "\n".join(f"- `{n}` is declared by the config" for n in names)
