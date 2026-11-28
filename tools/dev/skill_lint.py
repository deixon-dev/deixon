"""Every must-do sentence in deixon's skills says what checks it.

The rules below were fixed before the lint was first run: what an obligation is, what enforcement looks like, what a prompt looks like, and the five
categories. A marker covers only its own sentence.

Usage: python3 tools/dev/skill_lint.py <skills-dir-or-file> [...] [--all]
Prints one line per obligation in the two unmarked categories (all five with --all) and a count per category.
Advisory: it exits 0 whatever it finds.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

CATEGORIES = ("checked", "no-check", "refusal", "unmarked-prompted", "unmarked-unprompted")
UNMARKED = ("unmarked-prompted", "unmarked-unprompted")

VERBS = ("Ask", "Call", "Tag", "Add", "Write", "Record", "Run", "Show", "Pass", "Keep", "Put", "Report",
         "Confirm", "Pin", "Number", "Edit", "Draft", "Model", "Merge", "Re-run")
_MUSTY = re.compile(r"\b(?:MUST(?:\s+NOT)?|never|always|do\s+not|don't)\b", re.IGNORECASE)
_CHECKED = re.compile(r"\*\*checked\*\*")
_NO_CHECK = re.compile(r"\*\*(?:no|No) check\*\*")
_REFUSES = re.compile(r"\brefuse[sd]\b")
_PROMPT = re.compile(r"each finding|per finding|for each|\bwhen\b.*\breports\b|\bif\b.*\brefuses\b|"
                     r"`[a-z_]+(?:\([^`]*\))?`\s+(?:reports|gives)\b|the finding gives", re.IGNORECASE)
_LEAD = re.compile(r"^\s*\*\*(.+?)\*\*")
_ITEM = re.compile(r"^(\s*)(?:[-*]|\d+[a-z]?\.)\s+")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    category: str
    text: str

    def show(self) -> str:
        return f"{self.path}:{self.line}  {self.category:<20} {self.text[:100]}"


def _finding_kinds() -> frozenset[str]:
    try:
        from deixon_engine.refine.analysis import QUESTION_KINDS
        return frozenset(QUESTION_KINDS)
    except Exception:  # pragma: no cover - the engine is not importable
        return frozenset()


def _tool_names() -> frozenset[str]:
    try:
        from deixon_engine.mcp.server import build_server
        return frozenset(build_server(prerequisite_problems=[])._tool_manager._tools)
    except Exception:  # pragma: no cover
        return frozenset()


def blocks(text: str) -> list[tuple[int, str]]:
    """Paragraphs and list items, as (first line number, joined text); fenced blocks are skipped."""
    out: list[tuple[int, list[str]]] = []
    fenced = False
    current: list[str] | None = None
    start = 0
    item_indent = -1
    for no, raw in enumerate(text.splitlines(), 1):
        if _FENCE.match(raw):
            fenced = not fenced
            current = None
            continue
        if fenced:
            continue
        if not raw.strip() or raw.lstrip().startswith(("#", "|")):
            current = None
            continue
        item = _ITEM.match(raw)
        if item or current is None or (item_indent >= 0 and len(raw) - len(raw.lstrip()) <= item_indent
                                       and not item):
            current = [raw.strip()]
            start = no
            item_indent = len(item.group(1)) if item else -1
            out.append((start, current))
        else:
            current.append(raw.strip())
    return [(no, _ITEM.sub("", " ".join(lines), count=1)) for no, lines in out]


def _mask_code(s: str) -> str:
    return re.sub(r"`[^`]*`", lambda m: "`" + "x" * (len(m.group(0)) - 2) + "`", s)


def sentences(block: str) -> list[str]:
    """Split at '. ' or the end, never inside a code span."""
    masked = _mask_code(block)
    out, last = [], 0
    for m in re.finditer(r"\.(?:\*\*)?\s+(?=\S)", masked):
        out.append(block[last:m.end()].strip())
        last = m.end()
    tail = block[last:].strip()
    if tail:
        out.append(tail)
    return out


def _first_word(sentence: str) -> str:
    s = re.sub(r"^\*\*[^*]*\*\*[\s:.,—-]*", "", sentence).strip()  # an optional bold lead-in
    s = s.lstrip("*").strip()
    m = re.match(r"[A-Za-z][A-Za-z-]*", s)
    return m.group(0) if m else ""


#: An imperative may follow one leading clause ("While you write the spec, tag ...").
#: Added after a smoke case failed under the original first-word rule.
_LEADING_CLAUSE = re.compile(
    r"^(?:While|When|Whenever|If|After|Before|Once|For|Until|Unless|Where)\b[^.;:]*?,\s+(?:"
    + "|".join(v.lower() for v in VERBS) + r")\b")


def is_obligation(sentence: str) -> bool:
    if _MUSTY.search(_mask_code(sentence)):
        return True
    if _first_word(sentence) in VERBS:
        return True
    s = re.sub(r"^\*\*[^*]*\*\*[\s:.,—-]*", "", sentence).strip()
    return bool(_LEADING_CLAUSE.match(_mask_code(s)))


def _enforcement(sentence: str, tools: frozenset[str]) -> str | None:
    c, n = _CHECKED.search(sentence), _NO_CHECK.search(sentence)
    if c and (not n or c.start() < n.start()):
        return "checked"
    if n:
        return "no-check"
    if _REFUSES.search(sentence):
        for tok in re.findall(r"`([^`]+)`", sentence):
            name = tok.split("(")[0].strip()
            if name in tools or re.fullmatch(r"[a-z]+(?:-[a-z]+)+", name):
                return "refusal"
    return None


def _prompted(sentence: str, lead: str, kinds: frozenset[str]) -> bool:
    for s in (sentence, lead):
        if s and _PROMPT.search(s):
            return True
        if s and any(tok in kinds for tok in re.findall(r"`([^`]+)`", s)):
            return True
    return False


def lint_text(text: str, path: str = "<text>", *, tools: frozenset[str] | None = None,
              kinds: frozenset[str] | None = None) -> list[Hit]:
    tools = _tool_names() if tools is None else tools
    kinds = _finding_kinds() if kinds is None else kinds
    hits: list[Hit] = []
    lines = text.splitlines()
    for start, block in blocks(text):
        lead_m = _LEAD.match(block)
        lead = lead_m.group(1) if lead_m else ""
        for s in sentences(block):
            if not is_obligation(s):
                continue
            cat = _enforcement(s, tools)
            if cat is None:
                cat = "unmarked-prompted" if _prompted(s, lead, kinds) else "unmarked-unprompted"
            hits.append(Hit(path, _line_of(lines, start, s), cat, " ".join(s.split())))
    return hits


def _line_of(lines: list[str], start: int, sentence: str) -> int:
    words = sentence.split()
    for size in (3, 2, 1):  # the sentence's first words on one line, else across a line break
        probe = " ".join(words[:size])
        for no in range(start, len(lines) + 1):
            if probe and probe in " ".join(lines[no - 1].split()):
                return no
    return start


def lint_paths(paths: list[Path]) -> list[Hit]:
    tools, kinds = _tool_names(), _finding_kinds()
    files: list[Path] = []
    for p in paths:
        files += sorted(p.glob("*.md")) if p.is_dir() else [p]
    hits: list[Hit] = []
    for f in files:
        hits += lint_text(f.read_text(), str(f), tools=tools, kinds=kinds)
    return hits


def main(argv: list[str]) -> int:
    show_all = "--all" in argv
    paths = [Path(a) for a in argv if a != "--all"]
    if not paths:
        print(__doc__)
        return 2
    hits = lint_paths(paths)
    for h in hits:
        if show_all or h.category in UNMARKED:
            print(h.show())
    counts = {c: sum(h.category == c for h in hits) for c in CATEGORIES}
    print("counts:", counts)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
