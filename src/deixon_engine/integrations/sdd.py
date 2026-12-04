"""Spec-driven-development sources as requirements input (file conventions only).

Spec Kit, Kiro, and OpenSpec all keep markdown specs in the repo. No
dependency, no network: when their marker directories exist, the agent
may ingest them as the requirements source instead of starting from
prose. This module finds and reads them; numbering and questioning stay
in the normal greenfield flow.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..errors import Refusal

#: marker directory -> kind. ``specs/`` is generic, so it needs a known
#: planning filename beneath it (below); the others need any markdown.
MARKERS = {
    "openspec": "openspec",
    ".kiro/specs": "kiro",
    "specs": "spec-kit",
}

_PLANNING_NAMES = {"spec.md", "plan.md", "tasks.md", "requirements.md", "design.md", "proposal.md"}

#: Total bytes read per source; files past the cap are listed as omitted.
READ_CAP = 200_000


@dataclass
class SddSource:
    kind: str
    root: str
    files: list[str] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    text: str = ""
    proposals: list[str] = field(default_factory=list)  # openspec change files, never numbered
    renumbered: dict[str, dict[str, str]] = field(default_factory=dict)  # new FR id -> file+old id
    roles: dict[str, str] = field(default_factory=dict)  # truth file -> what/how (spec-kit, kiro)
    constraints: list[str] = field(default_factory=list)  # constitution/steering files (NFR/C slot)
    open_questions: list[dict] = field(default_factory=list)  # NEEDS CLARIFICATION markers
    scenarios: list[dict] = field(default_factory=list)  # GWT/EARS/Scenario blocks, each with its form
    nfr: list[dict] = field(default_factory=list)  # SC-### lines for the NFR pass

    def asdict(self) -> dict:
        return asdict(self)


def _marker_dirs(root: Path) -> list[tuple[Path, str]]:
    """Marker directories holding specs: any markdown, and for generic ``specs/`` a known
    planning filename beneath it."""
    out = []
    for marker, kind in MARKERS.items():
        base = root / marker
        if not base.is_dir():
            continue
        mds = [p for p in base.rglob("*.md") if p.is_file() and not p.name.startswith(".")]
        if not mds:
            continue
        if kind == "spec-kit" and not any(p.name.lower() in _PLANNING_NAMES for p in mds):
            continue
        out.append((base, kind))
    return out


def find_sdd_sources(root: str | Path) -> list[SddSource]:
    """SDD sources under ``root``: one per marker directory holding specs."""
    root = Path(root)
    return [read_sdd_source(base, kind, root) for base, kind in _marker_dirs(root)]


def read_kind(root: str | Path, kind: str, *, proposals: bool = False) -> SddSource:
    """The first source of ``kind`` under ``root``, read. Refuses unknown kinds and absent specs.
    ``proposals=True`` also reads openspec change files, labelled proposal, never numbered."""
    if kind not in MARKERS.values():
        raise Refusal(f"unknown SDD kind {kind!r}; known: {', '.join(sorted(set(MARKERS.values())))}")
    for base, k in _marker_dirs(Path(root)):
        if k == kind:
            return read_sdd_source(base, kind, root, proposals=proposals, note_drift_to=root)
    raise Refusal(f"no {kind} specs under {root}")


# FR ids in requirement position (mirrors ``refine.requirements._REQ``'s FR acceptance).
_FR_LINE = re.compile(r"^(\s*(?:[-*]\s+)?(?:\*\*)?)(FR-?\d+)((?:\*\*)?\s*[.:)]?\s+\S.*)$")


def _fr_num(rid: str) -> int:
    """The number behind an FR id spelling (dash or not, leading zeros ignored)."""
    return int(rid[2:].lstrip("-") or 0)


def _renumber_fr(chunks: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], dict[str, dict[str, str]]]:
    """Unique FR ids across truth chunks, in read order: first spelling wins, later duplicates take
    fresh ``FR-%03d`` above the max seen. Sameness is by spelling, exactly the parser's duplicate
    definition. Every FR id maps to its file and original spelling, so no requirement dies silently.
    Unique inputs pass through byte-identical."""
    seen: set[str] = set()
    mapping: dict[str, dict[str, str]] = {}
    out = []
    for rel, body in chunks:
        lines = []
        for line in body.splitlines(keepends=True):
            eol = "\n" if line.endswith("\n") else ""
            m = _FR_LINE.match(line.rstrip("\n"))
            if not m:
                lines.append(line)
                continue
            old = m.group(2)
            if old not in seen:
                new = old
            else:
                n = max(_fr_num(s) for s in seen) + 1
                while f"FR-{n:03d}" in seen:
                    n += 1
                new = f"FR-{n:03d}"
            seen.add(new)
            mapping[new] = {"file": rel, "old": old}
            lines.append(f"{m.group(1)}{new}{m.group(3)}{eol}" if new != old else line)
        out.append((rel, "".join(lines)))
    return out, mapping


def _file_role(kind: str, name: str) -> str | None:
    """``what``/``how`` for a truth file by basename (spec-kit + kiro only; everything not the
    what-file is how and never numbers), or None where the kind has no sorting (openspec)."""
    if kind == "spec-kit":
        return "what" if name.lower() == "spec.md" else "how"
    if kind == "kiro":
        return "what" if name.lower() == "requirements.md" else "how"
    return None


def _constraint_files(kind: str, path: Path) -> list[Path]:
    """System-constraint files beside the marker dir: spec-kit constitution, kiro steering."""
    if kind == "spec-kit":
        p = path.parent / ".specify" / "memory" / "constitution.md"
        return [p] if p.is_file() else []
    if kind == "kiro":
        d = path.parent / "steering"
        return sorted(q for q in d.glob("*.md") if q.is_file()) if d.is_dir() else []
    return []


# Each format's own signals, in the shape the tasking names them. Keywords stay strict
# (uppercase EARS, capitalized Given/When/Then, a Scenario: heading) so prose never parses
# as a signal; And/But continue a block in any case.
_NEEDS_CLARIFICATION = re.compile(r"\[NEEDS CLARIFICATION(?::\s*([^\]]*))?\]")
_GHERKIN_START = re.compile(r"^\s*(?:Given|When|Then)\b")
_GHERKIN_LINE = re.compile(r"^\s*(?:Given|When|Then|And|But)\b", re.IGNORECASE)
_EARS_LINE = re.compile(r"^\s*(?:[-*]\s+)?WHEN\b(.+?)\bTHEN\b(.+)$")
_SCENARIO_HEADING = re.compile(r"^#{1,6}\s+Scenario:\s*(.*)$", re.IGNORECASE)
_HEADING = re.compile(r"^#{1,6}\s+\S")
_SC_LINE = re.compile(r"^\s*(?:[-*]\s+)?(SC-?\d+)\s*[:.]\s*(.+)$")


def _extract_signals(rel: str, body: str) -> tuple[list[dict], list[dict], list[dict]]:
    """Open questions, scenarios and NFR lines in one truth file: ``[NEEDS CLARIFICATION]``
    markers, Given/When/Then blocks, EARS ``WHEN/THEN`` lines, OpenSpec ``Scenario:`` sections
    and ``SC-###`` lines. Anything unparsed stays plain text for numbering."""
    questions, scenarios, nfr = [], [], []
    lines = body.splitlines()
    for at, line in enumerate(lines):
        m = _NEEDS_CLARIFICATION.search(line)
        if m:
            questions.append({"file": rel, "text": (m.group(1) or "").strip() or line.strip()})
        if _SC_LINE.match(line):
            nfr.append({"file": rel, "text": line.strip()})
        elif _EARS_LINE.match(line):
            scenarios.append((at, {"file": rel, "form": "ears", "text": line.strip()}))
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        m = _SCENARIO_HEADING.match(line)
        if m:
            buf = [m.group(1).strip()] if m.group(1).strip() else []
            j = i + 1
            while j < n and not _HEADING.match(lines[j]):
                buf.append(lines[j].strip())
                j += 1
            scenarios.append((i, {"file": rel, "form": "openspec",
                                  "text": "\n".join(t for t in buf if t)}))
            i = j
            continue
        if _GHERKIN_LINE.match(line) and not _EARS_LINE.match(line):
            buf = [line.strip()]
            j = i + 1
            while j < n and _GHERKIN_LINE.match(lines[j]) and not _EARS_LINE.match(lines[j]):
                buf.append(lines[j].strip())
                j += 1
            if len(buf) >= 2 and any(_GHERKIN_START.match(b) for b in buf):
                scenarios.append((i, {"file": rel, "form": "given-when-then",
                                      "text": "\n".join(buf)}))
            i = j
            continue
        i += 1
    scenarios.sort(key=lambda s: s[0])
    return questions, [s for _, s in scenarios], nfr


def _openspec_role(parts: tuple[str, ...]) -> str:
    """Truth, proposal or dropped for an openspec-relative path: ``specs/`` is truth and numbers;
    ``changes/<id>/`` reads only in proposal mode, labelled proposal, never numbered;
    ``changes/archive/`` never reads. Anything else keeps the old behavior (truth)."""
    if len(parts) >= 2 and parts[0] == "changes" and parts[1] == "archive":
        return "dropped"
    if parts[0] == "changes":
        return "proposal"
    return "truth"


def read_sdd_source(path: str | Path, kind: str, root: str | Path | None = None, *,
                    proposals: bool = False, note_drift_to: str | Path | None = None) -> SddSource:
    """Read one SDD source directory into labeled text for the agent.

    Number the ``files`` (truth) only. Openspec ``changes/`` files read solely with
    ``proposals=True``, land in ``proposals`` marked ``(proposal)`` in the text, and are never
    numbered; ``changes/archive/`` never reads. Other kinds read everything, as before.
    Duplicate FR ids across files are renumbered in read order with the source map recorded
    in ``renumbered``, so no requirement dies silently.
    Spec-kit and kiro truth files sort into ``roles`` (what numbers, how never does) and their
    constitution/steering files read as ``constraints`` (system context for the NFR/C slot).
    Signals extract from the numbered files into ``open_questions`` (``[NEEDS CLARIFICATION]``
    markers), ``scenarios`` (Given/When/Then, EARS ``WHEN/THEN`` and OpenSpec ``Scenario:`` blocks,
    each with its form) and ``nfr`` (``SC-###`` lines for the NFR pass).
    With ``note_drift_to`` (the tree root), every file actually read is hash-recorded for
    drift; discovery never passes it, so session-start detection cannot reset the baseline.
    """
    from .record import note_sdd_sources, sha_text
    path = Path(path)
    if not path.is_dir():
        raise Refusal(f"no SDD source at {path}")
    tree = Path(note_drift_to) if note_drift_to is not None else None
    src = SddSource(kind=kind, root=str(path if root is None else path.relative_to(root)))
    items, used, hashes = [], 0, {}
    for p in sorted(path.rglob("*.md")):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = str(p.relative_to(path))
        role = _openspec_role(p.relative_to(path).parts) if kind == "openspec" else "truth"
        if role == "dropped" or (role == "proposal" and not proposals):
            continue
        try:
            body = p.read_text(errors="replace")
        except OSError as exc:
            raise Refusal(f"cannot read SDD file {rel}: {exc}")
        if used + len(body) > READ_CAP:
            src.omitted.append(rel)
            continue
        used += len(body)
        items.append((rel, body, role))
        if tree is not None:
            hashes[str(p.relative_to(tree))] = sha_text(body)
    for rel, _, role in items:
        if role == "proposal":
            continue
        r = _file_role(kind, Path(rel).name)
        if r is not None:
            src.roles[rel] = r
    renumberable = [(rel, body) for rel, body, role in items
                    if role != "proposal" and src.roles.get(rel) != "how"]
    fixed_list, src.renumbered = _renumber_fr(renumberable)
    for rel, fixed_body in fixed_list:
        q, s, r = _extract_signals(rel, fixed_body)
        src.open_questions.extend(q)
        src.scenarios.extend(s)
        src.nfr.extend(r)
    fixed = dict(fixed_list)
    chunks = []
    for rel, body, role in items:
        if role == "proposal":
            src.proposals.append(rel)
            chunks.append(f"# {rel} (proposal)\n\n{body}")
        else:
            src.files.append(rel)
            chunks.append(f"# {rel}\n\n{fixed.get(rel, body)}")
    base = Path(root) if root is not None else path.parent
    for q in _constraint_files(kind, path):
        rel = str(q.relative_to(base))
        try:
            body = q.read_text(errors="replace")
        except OSError as exc:
            raise Refusal(f"cannot read SDD file {rel}: {exc}")
        if used + len(body) > READ_CAP:
            src.omitted.append(rel)
            continue
        used += len(body)
        src.constraints.append(rel)
        chunks.append(f"# {rel} (constraint)\n\n{body}")
        if tree is not None:
            hashes[str(q.relative_to(tree))] = sha_text(body)
    src.text = "\n\n".join(chunks)
    if tree is not None:
        note_sdd_sources(tree, hashes)
    return src
