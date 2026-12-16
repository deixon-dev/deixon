"""The blend's composition: how much of one review-root is instruction and how much is code.

The settled definition states a blend of agent instructions (0% to 100%) with code (0% to 100%),
with no correspondence between them to check. This module measures one deterministic static
composition for a review-root: the share of non-blank lines in the instruction sources the boundary
discovered against the non-blank lines of the tree's production code files. The measure is a reading
of the tree's own facts, printed with its counts, and never a judgement about which half determines
behaviour or whether a model obeys an instruction.

A root at either pole is refused with a construct-scope note rather than classified: the slice reads
interior blends, and a pole is outside what this slice reads, never a verdict about the tree's class.
``blend_percentage`` is the instruction share: 0 is code with no instruction
boundary, 100 is instruction with no production code entry point, and 10/50/90 are interior mixed
points the matrix samples.
"""

from __future__ import annotations

from pathlib import Path

from .boundary import Boundary, discover

#: The sampled composition points the matrix names: the two poles and three interior points.
SAMPLE_POINTS = (0, 10, 50, 90, 100)

#: What the percentage is measured over, printed with every result so a reader can recompute it.
BASIS = "non-blank lines: discovered instruction sources vs production code files"


def _nonblank(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def _code_lines(boundary: Boundary) -> int:
    total = 0
    for rel in boundary.production_files:
        try:
            text = (boundary.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        total += _nonblank(text)
    return total


def _instruction_lines(boundary: Boundary) -> int:
    return sum(_nonblank(source.text) for source in boundary.instruction_files)


def _rounded_share(instruction_lines: int, total: int) -> int:
    if total <= 0:
        return 0
    return (100 * instruction_lines + total // 2) // total


def _nearest_sample(percentage: int) -> int:
    return min(SAMPLE_POINTS, key=lambda point: (abs(point - percentage), point))


def composition_of(boundary: Boundary) -> dict:
    """The composition record of one discovered boundary: counts, measured percentage and pole verdict.

    Both poles are refused with a construct-scope note instead of a classification. An interior tree
    (both halves present) is ``MIXED`` and its instruction percentage is kept in 1..99 so the two pole
    labels always mean the two missing-half cases."""
    code_lines = _code_lines(boundary)
    instruction_lines = _instruction_lines(boundary)
    base = {
        "tree": str(boundary.root),
        "basis": BASIS,
        "instruction_lines": instruction_lines,
        "code_lines": code_lines,
        "instruction_files": [source.rel for source in boundary.instruction_files],
        "production_files": len(boundary.production_files),
        "sample_points": list(SAMPLE_POINTS),
    }
    if not boundary.instruction_half:
        base.update({
            "blend_percentage": 0,
            "code_percentage": 100 if code_lines else 0,
            "sample": 0,
            "verdict": "REFUSED",
            "refusal": "no-instruction-half",
            "scope_note": (
                "0% instruction share: no instruction boundary in the tree. That pole is outside this "
                "slice's construct scope; it is a scope note, never a verdict about the tree's class "
                "and never a finding."),
        })
        return base
    if not boundary.code_half:
        base.update({
            "blend_percentage": 100,
            "code_percentage": 0,
            "sample": 100,
            "verdict": "REFUSED",
            "refusal": "no-code-half",
            "scope_note": (
                "100% instruction share: no production entry point the instructions can act through. "
                "That pole is outside this slice's construct scope; it is a scope note, never a verdict "
                "about the tree's class and never a finding."),
        })
        return base
    total = instruction_lines + code_lines
    percentage = _rounded_share(instruction_lines, total)
    percentage = max(1, min(99, percentage)) if total else 50
    base.update({
        "blend_percentage": percentage,
        "code_percentage": 100 - percentage,
        "sample": _nearest_sample(percentage),
        "verdict": "MIXED",
        "refusal": None,
        "scope_note": (
            "interior blend: both instruction and code halves are present; the percentage is the "
            "instruction share of non-blank lines and names no correspondence between the two."),
    })
    return base


def measure_composition(root: str | Path) -> dict:
    """The composition record of one review-root; works at the poles as well as interior points."""
    return composition_of(discover(root))


def blend_percentage(root: str | Path) -> int:
    """The measured instruction share of ``root`` in 0..100 (0 code-only, 100 instruction-only)."""
    return measure_composition(root)["blend_percentage"]


def report_line(root: str | Path) -> str:
    """One plain-words composition line for a consumer outside the slice (the installed hook report): the
    measured share and verdict, and at a pole the refusal with its construct-scope note."""
    comp = measure_composition(root)
    if comp["verdict"] == "REFUSED":
        return (f"{comp['blend_percentage']}% instruction / {comp['code_percentage']}% code; "
                f"REFUSED {comp['refusal']}: {comp['scope_note']}")
    return (f"{comp['blend_percentage']}% instruction / {comp['code_percentage']}% code; MIXED "
            f"({comp['instruction_lines']} instruction lines, {comp['code_lines']} code lines)")
