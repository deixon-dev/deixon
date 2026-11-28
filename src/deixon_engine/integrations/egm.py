"""Working with the Elephant-Goldfish Model (EGM) plugin, upstream and downstream.

EGM (https://github.com/google/elephant-goldfish-model, Apache-2.0, after Dave Rensin's essay "Elephants, Goldfish and
the New Golden Age of Software Engineering") is a plugin for coding agents: a long-context "Elephant" session drafts a
design doc, zero-context "Goldfish" subagents review it against rubrics, and the person approves before code is
written. It judges with readers; deixon judges with checkers. The two meet at files, with no dependency: nothing
here imports, calls or installs EGM.

- **Upstream:** EGM's design docs (``concepts_brief.md``, ``design_draft.md``, docs under its artifact directory) are
  prose a requirements run can start from. ``read_egm_source`` reads them and sorts each section into *what* (goals,
  journeys, requirements, success criteria: candidates for numbered requirements) and *how* (file plans,
  signatures, alternatives: left in the EGM doc). The source's hash is recorded, so a later change to it shows as
  drift in ``integration_status``.
- **Downstream:** ``export_for_egm`` writes one generated file into EGM's artifact directory that EGM's reviewers can
  read beside a design doc: each requirement id with what carries it and its scenarios, the open questions and the
  bounds, and where the sentences live. It copies no requirement sentence (one home, GOVERNANCE Rule 6): it names the
  requirements document and the scenarios file, which a Goldfish reviewer can open.

Both refuse unless the person chose that direction (``set_integration(name="egm", options=...)``): ask first.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import Refusal

#: Files only EGM writes. ``docs/designs/`` alone is too common to count, so it needs one of these or a peer skill.
MARKER_FILES = ("concepts_brief.md", "design_draft.md")
DEFAULT_ARTIFACT_DIR = "docs/designs"
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
_ARTIFACT_LINE = re.compile(r"EGM artifact directory:\s*`?([^\s`]+)`?", re.I)
EXPORT_NAME = "deixon-constraints.md"
READ_CAP = 200_000
OPTIONS = ("upstream", "downstream")

#: Section headings, by the words they use. EGM's draft covers problem, technical plan, alternatives and a
#: file-level implementation plan (Google Open Source blog, 2026-10-22); its readiness rubric checks file paths,
#: data structures and signatures. A heading matching neither list is ``unsure``: decide it with the person.
_HOW = ("implementation", "file boundary", "target scope", "technical plan", "technical design", "alternative",
        "architecture", "api", "schema", "data structure", "signature", "test plan", "testing", "rollout",
        "migration", "dependenc", "task", "code", "module", "file", "deploy", "detailed design")
_WHAT = ("problem", "goal", "non-goal", "requirement", "user journey", "cuj", "success", "scenario", "use case",
         "behavio", "constraint", "acceptance", "overview", "background", "context", "summary", "motivation",
         "concept", "objective", "outcome", "persona")


class EgmRefused(Refusal):
    """An EGM step the person has not chosen, or an EGM file that is not there."""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def artifact_dir(root: str | Path) -> str:
    """EGM's artifact directory: the one an instructions file names (``EGM artifact directory: .dev/docs``), else
    ``docs/designs``."""
    root = Path(root)
    for name in INSTRUCTION_FILES:
        p = root / name
        if p.is_file():
            m = _ARTIFACT_LINE.search(p.read_text(errors="replace"))
            if m:
                return m.group(1).strip("/")
    return DEFAULT_ARTIFACT_DIR


@dataclass
class EgmFound:
    artifact_dir: str
    docs: list[str] = field(default_factory=list)
    markers: list[str] = field(default_factory=list)
    peer: bool = False

    @property
    def present(self) -> bool:
        return bool(self.markers or self.peer)


def _is_peer(name: str) -> bool:
    n = name.casefold()
    return n.startswith(("egm-", "egm:", "/egm")) or ":egm-" in n


def find_egm(root: str | Path, peer_tools: list[str] | None = None) -> EgmFound:
    """EGM's traces in the repository, and whether its skills are in the agent's list (``egm-review``,
    ``egm:egm-draft``: the agent passes its visible tool and skill names)."""
    root = Path(root)
    adir = artifact_dir(root)
    found = EgmFound(adir, peer=any(_is_peer(t) for t in peer_tools or []))
    for base in {root, root / adir}:
        for name in MARKER_FILES:
            if (base / name).is_file():
                found.markers.append(str((base / name).relative_to(root)))
    if any(_ARTIFACT_LINE.search((root / n).read_text(errors="replace")) for n in INSTRUCTION_FILES
           if (root / n).is_file()):
        found.markers.append(f"instructions name the EGM artifact directory ({adir})")
    if list(root.glob("_agents/skills/*_elephant/SKILL.md")):
        found.markers.append("an EGM project context skill (_agents/skills/*_elephant)")
    d = root / adir
    docs = sorted(p for p in d.rglob("*.md") if p.is_file() and p.name != EXPORT_NAME) if d.is_dir() else []
    found.docs = [str(p.relative_to(root)) for p in docs] + [m for m in found.markers if m.endswith(".md")
                                                             and m not in {str(p.relative_to(root)) for p in docs}]
    found.markers = sorted(set(found.markers))
    return found


def _require(root, option: str) -> None:
    from .record import load_record
    rec = load_record(root)
    if not rec["choices"].get("egm") or not rec["options"].get("egm", {}).get(option):
        raise EgmRefused(f"the person has not chosen EGM {option}: ask them first (integration_status lists the "
                         f"offer), then record it with set_integration(name='egm', enabled=true, "
                         f"options={{'{option}': true}})")


def classify(heading: str) -> str:
    h = heading.casefold()
    how = any(w in h for w in _HOW)
    what = any(w in h for w in _WHAT)
    return "how" if how and not what else "what" if what and not how else "unsure"


def _sections(text: str) -> list[tuple[str, str]]:
    out, head, buf = [], "(preamble)", []
    for line in text.splitlines():
        if re.match(r"^#{1,4}\s+\S", line):
            if "".join(buf).strip():
                out.append((head, "\n".join(buf).strip()))
            head, buf = line.lstrip("#").strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        out.append((head, "\n".join(buf).strip()))
    return out


def read_egm_source(root: str | Path, path: str | None = None) -> dict:
    """Read EGM design docs as requirements input, each section labelled ``what``, ``how`` or ``unsure``. Number only
    the ``what``; leave the ``how`` in the EGM doc (it is the doc's, not a requirement). Records each file's hash for
    drift. Refused unless the person chose EGM upstream."""
    _require(root, "upstream")
    root = Path(root)
    files = [path] if path else find_egm(root).docs
    if not files:
        raise EgmRefused(f"no EGM design docs under {root} (looked for {', '.join(MARKER_FILES)} and "
                         f"{artifact_dir(root)}/*.md)")
    sections, read, omitted, used = [], {}, [], 0
    for rel in files:
        p = (root / rel).resolve()
        if not p.is_file() or root.resolve() not in p.parents:
            raise EgmRefused(f"no EGM doc at {rel} inside {root}")
        text = p.read_text(errors="replace")
        if used + len(text) > READ_CAP:
            omitted.append(rel)
            continue
        used += len(text)
        read[rel] = _sha(text)
        sections += [{"file": rel, "heading": h, "class": classify(h), "text": t} for h, t in _sections(text)]
    from .record import note_egm_sources
    note_egm_sources(root, read)
    return {"files": sorted(read), "omitted": omitted, "sections": sections,
            "attribution": "EGM design doc (Elephant-Goldfish Model); deixon numbers the 'what' sections only",
            "next": ("Number the 'what' sections into the requirements document; ask the person about each 'unsure' "
                     "heading; leave 'how' sections in the EGM doc. Put the line 'Source: EGM <file>' above the "
                     "requirements, and never copy a requirement sentence back into the EGM doc.")}


def drift(root: str | Path, recorded: dict[str, str]) -> list[dict]:
    """EGM docs that changed (or went) since a requirements run read them."""
    out = []
    for rel, h in sorted(recorded.items()):
        p = Path(root) / rel
        now = _sha(p.read_text(errors="replace")) if p.is_file() else None
        if now != h:
            out.append({"file": rel, "change": "removed" if now is None else "changed since it was read"})
    return out


def export_for_egm(root: str | Path, requirements: str | Path, model: str | Path | None = None,
                   scenarios: str | Path | None = None, out_dir: str | None = None) -> dict:
    """Write ``deixon-constraints.md`` into EGM's artifact directory, for EGM's reviewers to read beside a design:
    per requirement id, what carries it and which accepted scenarios show it; the open questions; the bounds; and
    where the sentences live. Copies no requirement sentence. Refused unless the person chose EGM downstream."""
    _require(root, "downstream")
    from ..alloy.text import load_model
    from ..refine.questions import QuestionLog
    from ..refine.requirements import load_requirements
    root = Path(root)
    reqs = load_requirements(requirements)
    if not reqs.items:
        raise EgmRefused(f"{requirements} has no numbered requirements to export")
    carried: dict[str, list[str]] = {}
    if model:
        for p in load_model(model).paragraphs:
            for r in p.tags.req:
                carried.setdefault(r, []).append(f"{p.kind} {p.name or '@' + str(p.line)}")
    shown: dict[str, int] = {}
    if scenarios and Path(scenarios).is_file():
        # export_acceptance_scenarios writes "Scenario: S1 Action", one line per scenario
        for m in re.finditer(r"^\s*Scenario:.*\(([^)]*)\)\s*$", Path(scenarios).read_text(), re.M):
            for rid in set(re.findall(r"\b(?:R|FR-?|NFR-?)\d+\b", m.group(1))):
                shown[rid] = shown.get(rid, 0) + 1
    open_q = QuestionLog(root).open()

    def rel(p) -> str:
        p = Path(p).resolve()
        return str(p.relative_to(root.resolve())) if root.resolve() in p.parents else str(p)

    dest = root / (out_dir or artifact_dir(root))
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / EXPORT_NAME
    lines = [
        "# Verified constraints from deixon",
        "",
        f"Generated by deixon `export_for_egm` on {time.strftime('%Y-%m-%d')} from `{rel(requirements)}` "
        f"(sha {_sha(Path(requirements).read_text())}). Do not edit: regenerate it.",
        "",
        "For EGM reviewers: the requirement sentences live only in "
        f"[{rel(requirements)}]({Path(rel(requirements)).as_posix()})"
        + (f" and the accepted acceptance scenarios in [{rel(scenarios)}]({Path(rel(scenarios)).as_posix()})"
           if scenarios else "")
        + ". Open them: this file names requirements by id and does not repeat them. A design should satisfy every "
          "requirement listed, and its Implementation Readiness review can check that each one has a place in the plan.",
        "",
        "These requirements were checked by real model checkers (Alloy, TLC) within the bounds below, and every "
        "question they raised was settled with the person unless it is listed as open. \"Checked\" never means "
        "\"verified without bounds\".",
        "",
        "## Requirements",
        "",
        "| id | carried by (spec element) | accepted scenarios |",
        "|---|---|---|",
    ]
    for rid in reqs.items:
        lines.append(f"| {rid} | {', '.join(carried.get(rid, [])) or '—'} | {shown.get(rid, 0)} |")
    lines += ["", "## Open questions", ""]
    lines += [f"- {q.id} ({q.kind}): {', '.join(q.requirement_ids) or 'no requirement'}" for q in open_q] or ["None."]
    lines += ["", "## Bounds", "",
              "Each check ran within the scope its spec states. A requirement with no carrying element above was not "
              "checked here.", "",
              "## Suggested review lens (for `/egm-review`)", "",
              "- Does the design give every requirement id above a place (a file, a function, a test)?",
              "- Does any part of the design allow something an accepted scenario rules out?",
              "- Is anything in the design a requirement that is not in the requirements document? Raise it with "
              "the person; deixon will check it once it is numbered.", "",
              "Attribution: the Elephant and Goldfish roles are EGM's "
              "(https://github.com/google/elephant-goldfish-model); this file is deixon's input to them.", ""]
    target.write_text("\n".join(lines))
    return {"written": rel(target), "requirements": len(reqs.items), "open_questions": len(open_q),
            "next": ("Tell the person where the file is. Ask before adding a link to it from their EGM design doc; "
                     "never edit the EGM doc otherwise.")}
