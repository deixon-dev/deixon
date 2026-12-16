"""The blend slice's record for one review-root: what it models, what it scores, and what it refuses.

``instruction_slices(root)`` is the slice's one entry point. It reads the instruction half
(:mod:`blend.boundary`, :mod:`blend.anchors`), the code half (:mod:`blend.code`), joins them
(:mod:`blend.join`), runs the enumerated-writer census with its control (:mod:`blend.census`), and — for the
candidates that are eligible — writes and runs the structural model (:mod:`blend.model`).

What the record is, in the settled wording: a **blend** slice. It finds a gap, a contradiction or a
temporal/structural defect attributable to either half or to their interaction, each stated against one quoted
obligation and one located code path. It never reports a correspondence between an instruction set and a
codebase — a blend has none to test — and never reports that a model obeys an instruction. A row that the code
half cannot be located for is a refusal, printed with its reason, not a finding.

The record is static: deixon reads the tree and never runs the user's code, tool or server. The one checker that
runs is Alloy, on the model this slice writes, and its verdict is capped at model-level.
"""

from __future__ import annotations

from pathlib import Path

from . import model as model_mod
from .anchors import read_anchors
from .boundary import discover
from .census import run_census
from .code import reader_for
from .composition import composition_of
from .errors import BlendRefused, Refused
from .join import join

#: The design's pattern families. Only the structural ones are read by this cut, and the record says so rather
#: than leaving a reader to assume the others ran and found nothing.
PATTERNS_READ = ("S3-guard-family (a declared precondition with no enforcing path, when its siblings have one)",
                 "S6-enumerated-writers (the absence claim, with its universe and its control)")
PATTERNS_NOT_IN_THIS_CUT = ("S1-release-before-return", "S2-exactly-once-dispatch", "S4-bounded-retry",
                            "S5-declared-effect-cardinality-model")
NOTES = (
    "static only: no user code, tool, server or model is run; the one checker is Alloy, on the model this slice "
    "writes",
    "the model is capped at model-level: it bounds the encoded path and says nothing about whether a guard is "
    "adequate or whether a model obeys an instruction",
    "no correspondence between the instruction set and the codebase is claimed or checked: a blend has none",
)


def instruction_slices(root: str | Path, *, control_root: str | Path | None = None,
                       code_only_spans: list[tuple[str, int]] | None = None, check_model: bool = True,
                       timeout: float = 300.0) -> dict:
    """The slice record of ``root``: boundary, anchors, rows, refusals, census and model verdict."""
    boundary = discover(root)
    ok, why = boundary.qualifies()
    if not ok:
        raise BlendRefused(f"{Path(root)}: {why}. A blend slice needs both halves: a readable instruction "
                           "boundary that imposes obligations and an entry point the tree's own manifest declares.")
    anchors = read_anchors(boundary.instruction_files)
    reader = reader_for(boundary)
    composition = composition_of(boundary)
    census = run_census(boundary, reader, control_root)
    rows, refusals = join(anchors.anchors, boundary, reader, code_only_spans=code_only_spans, census=census)
    refusals = list(anchors.refusals) + refusals
    if census.refusal is not None:
        refusals.append(census.refusal)
    findings = [r for r in rows if r.verdict == "ABSENT" and r.eligible]
    controls = [r for r in rows if r.verdict == "ENFORCED"]
    model_rec = None
    if check_model and findings:
        result = model_mod.check(rows, timeout=timeout)
        if result is not None:
            model_rec = result.to_dict()
            if result.text:
                model_rec["model"] = result.text
    notes = list(NOTES)
    if reader.capped:
        notes.append(f"the reader stopped at {len(reader.production_files)} production files: the rest were not "
                     "read, so an absence row covers only the files it lists")
    if reader.unparsed:
        notes.append(f"{len(reader.unparsed)} production file(s) could not be parsed and were counted, not read: "
                     f"{', '.join(reader.unparsed[:5])}")
    if code_only_spans is None:
        notes.append("N was scored against the code-only spans the caller supplied (none), so every row reads as "
                     "new; pass the code-only proposals' spans to make the comparison real")
    return {
        "slice": "instruction-code-blend",
        "tree": str(boundary.root),
        "patterns_read": list(PATTERNS_READ),
        "patterns_not_in_this_cut": list(PATTERNS_NOT_IN_THIS_CUT),
        "boundary": boundary.to_dict(),
        "anchors": [a.to_dict() for a in anchors.anchors],
        "rows": [r.to_dict() for r in rows],
        "findings": [r.id for r in findings],
        "controls": {"enforced_rows": len(controls), "rows": [r.id for r in controls],
                     "census": dict(census.control)},
        "refusals": [r.to_dict() for r in refusals],
        "composition": composition,
        "census": {**census.to_dict(), "composition": composition},
        "model": model_rec,
        "notes": notes,
    }


def summary(record: dict) -> str:
    """The record as a short plain-words page: the boundary, the rows, the refusals and the verdicts."""
    lines = [f"blend slice - tree: {record['tree']}",
             f"  language: {record['boundary']['language']} | instruction files: "
             f"{len(record['boundary']['instruction_files'])} | entries: {len(record['boundary']['entries'])} | "
             f"production files: {record['boundary']['production_files']}"]
    for f in record["boundary"]["instruction_files"]:
        lines.append(f"    {f['kind']:<12} {f['path']}")
    for e in record["boundary"]["entries"][:12]:
        lines.append(f"    entry {e['kind']:<15} {e['name']} -> {e['path']}:{e['line']} (R {e['tier']})")
    comp = record.get("composition") or {}
    lines.append(f"  composition: {comp.get('blend_percentage', 0)}% instruction / "
                 f"{comp.get('code_percentage', 0)}% code ({comp.get('instruction_lines', 0)} "
                 f"instruction lines, {comp.get('code_lines', 0)} code lines) | {comp.get('verdict', '-')}")
    lines.append(f"  anchors: {len(record['anchors'])}")
    for row in record["rows"]:
        a = row["anchor"]
        lines.append(f"  {row['row']} {row['verdict']:<8} priority {row['priority']:>3} | {a['at']} "
                     f"{a['modality']} | {row['entry']['name'] or '-'} -> "
                     f"{row['entry']['path'] or '-'}:{row['entry']['line'] or '-'}")
        lines.append(f"      quote: {a['quote']}")
        for reading in row["subjects"]:
            sites = ", ".join(f"{s['at']} {s['text']}" for s in reading["unguarded"])
            lines.append(f"      subject {reading['subject']}: {reading['verdict']}"
                         + (f" - unguarded: {sites}" if sites and reading["verdict"] == "ABSENT" else "")
                         + (f" - enforced by: {[s['at'] for s in reading['enforcing_actions']]}"
                            if reading.get("enforcing_actions") else ""))
        lines.append(f"      {row['why']}")
    for refusal in record["refusals"]:
        lines.append(f"  REFUSED {refusal['refused']}: {refusal['about']} | subject {refusal['subject']} | "
                     f"missing {refusal['missing']}")
    census = record["census"]
    lines.append(f"  census: {census['verdict']} | counts {census['counts']}")
    if record["model"]:
        m = record["model"]
        lines.append(f"  model: {m['verdict']} (witness {m['witness']}, control {m['control']}, {m['scope']})")
        for line in m["counterexample"][:12]:
            lines.append(f"      {line}")
    return "\n".join(lines)
