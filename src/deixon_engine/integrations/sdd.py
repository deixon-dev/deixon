"""Spec-driven-development sources as requirements input (file conventions only).

Spec Kit, Kiro, and OpenSpec all keep markdown specs in the repo. No
dependency, no network: when their marker directories exist, the agent
may ingest them as the requirements source instead of starting from
prose. This module finds and reads them; numbering and questioning stay
in the normal greenfield flow.
"""

from __future__ import annotations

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

    def asdict(self) -> dict:
        return asdict(self)


def find_sdd_sources(root: str | Path) -> list[SddSource]:
    """SDD sources under ``root``: one per marker directory holding specs."""
    root = Path(root)
    out = []
    for marker, kind in MARKERS.items():
        base = root / marker
        if not base.is_dir():
            continue
        mds = sorted(p for p in base.rglob("*.md") if p.is_file() and not p.name.startswith("."))
        if not mds:
            continue
        if kind == "spec-kit" and not any(p.name.lower() in _PLANNING_NAMES for p in mds):
            continue
        out.append(read_sdd_source(base, kind, root))
    return out


def read_kind(root: str | Path, kind: str) -> SddSource:
    """The first source of ``kind`` under ``root``, read. Refuses unknown kinds and absent specs."""
    if kind not in MARKERS.values():
        raise Refusal(f"unknown SDD kind {kind!r}; known: {', '.join(sorted(set(MARKERS.values())))}")
    for src in find_sdd_sources(root):
        if src.kind == kind:
            return src
    raise Refusal(f"no {kind} specs under {root}")


def read_sdd_source(path: str | Path, kind: str, root: str | Path | None = None) -> SddSource:
    """Read one SDD source directory into labeled text for the agent."""
    path = Path(path)
    if not path.is_dir():
        raise Refusal(f"no SDD source at {path}")
    src = SddSource(kind=kind, root=str(path if root is None else path.relative_to(root)))
    chunks, used = [], 0
    for p in sorted(path.rglob("*.md")):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = str(p.relative_to(path))
        try:
            body = p.read_text(errors="replace")
        except OSError as exc:
            raise Refusal(f"cannot read SDD file {rel}: {exc}")
        if used + len(body) > READ_CAP:
            src.omitted.append(rel)
            continue
        used += len(body)
        src.files.append(rel)
        chunks.append(f"# {rel}\n\n{body}")
    src.text = "\n\n".join(chunks)
    return src
