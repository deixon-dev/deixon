"""Audited assumptions: an ``@assume`` tag's assumed callee, checked in the tree.

An ``@assume`` tag on a spec action states behaviour the action assumes of a callee, in a
TLA+ interface module (``Init /\\ [][Next]_v`` beside the spec), anchored to the callee's
source line. ``lint_assume_tags`` refuses an anchor that does not resolve, or that resolves
outside the named callee. Here the assumption is checked against the callee's own model:
the in-tree callee's module spec (the one citing it with ``@code``, in the callee's bundle
spec directory) plays the published side of ``composition.check_assumption``, and the
``@assume`` spec plays the assumed side. This reuses that wrapper; it is not a new checker.

Bounds and honesty: the verdict is only the wrapper's bounded check (TLC under the caller's
constants), never a proof. A callee no in-tree spec models, or that the index does not
resolve, stays person-declared: reported ``unchecked``, never as checked. A callee whose
model exists but is not interface-shaped (no specification of the wrapper's form, or state
the assumption does not name) is reported ``unchecked`` with the reason, not silently
dropped.
"""

from __future__ import annotations

from pathlib import Path

from ..errors import LintRejected, SpecError
from ..index.python import CodeIndex
from ..lints.findings import Finding
from ..survey.coverage import module_specs, spec_code_refs
from ..tla.text import load_module
from .composition import check_assumption


def iter_assumptions(spec: str | Path):
    """(definition name, Assume) for every ``@assume`` tag in a spec module."""
    mod = load_module(spec)
    for name, d in sorted(mod.definitions.items()):
        for a in d.tags.assume:
            yield name, a


def assumed_callees(root: str | Path, index: CodeIndex) -> list[dict]:
    """Every ``@assume`` under the tree's bundle spec directories: definition, callee,
    interface module, anchor file. Sorted by spec, then definition, then callee. Used by
    the review flag; a spec that does not read is skipped (its own checks report that)."""
    root = Path(root)
    out = []
    seen: set[Path] = set()
    for b in index.bundles:
        for spec in module_specs(index, b):
            if spec in seen or spec.suffix != ".tla":
                continue
            seen.add(spec)
            try:
                rel = spec.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                rel = spec.name
            try:
                rows = list(iter_assumptions(spec))
            except OSError:
                continue
            for name, a in rows:
                out.append({"spec": rel, "definition": name, "callee": a.callee,
                            "interface": a.spec,
                            "anchor_file": a.at.file if a.at else ""})
    return sorted(out, key=lambda r: (r["spec"], r["definition"], r["callee"]))


def _callee_model(root: Path, index: CodeIndex, callee: str, *, exclude: set[Path] = frozenset()) -> Path | None:
    """The in-tree module spec modelling ``callee``: a spec in the callee's bundle spec
    directory that cites it with ``@code``, other than a path in ``exclude`` (the spec
    carrying the ``@assume`` tag, and the assumed interface itself). None when no in-tree
    spec models it."""
    sym = index.resolve(callee)
    if sym is None or sym.kind not in ("function", "method"):
        return None
    bundle = index.bundle_of(sym.module)
    for spec in module_specs(index, bundle):
        if spec.suffix != ".tla" or spec.resolve() in {p.resolve() for p in exclude}:
            continue
        for ref in spec_code_refs(spec):
            if index.resolve(ref) is not None and index.resolve(ref).name == sym.name:
                return spec
    return None


def check_in_tree_assumptions(spec: str | Path, *, root: str | Path, index: CodeIndex,
                              constants: dict[str, str] | None = None, timeout: float = 120) -> list[dict]:
    """Check each ``@assume`` in ``spec`` against its in-tree callee, within ``constants``.

    One row per tag: ``definition``, ``callee``, ``interface``, ``status`` and ``detail``.
    Status is ``holds`` (the callee's model implies the assumed interface, within the
    stated constants), ``violated`` (a step the callee's model allows that the assumption
    forbids), or ``unchecked`` (no in-tree callee model, a callee the index does not
    resolve, or a model the wrapper cannot compare -- always with the reason, never
    reported as checked). An unresolvable anchor is the lint's refusal and is not
    re-reported here.
    """
    spec, root = Path(spec), Path(root)
    rows: list[dict] = []
    for name, a in iter_assumptions(spec):
        row = {"definition": name, "callee": a.callee, "interface": a.spec,
               "anchor_file": a.at.file if a.at else ""}
        if a.error:
            row.update(status="unchecked", detail=f"the tag could not be read: {a.error}")
            rows.append(row)
            continue
        findings = []
        iface = spec.parent / f"{a.spec}.tla"
        if not iface.exists():
            row.update(status="unchecked",
                       detail=f"the assumed interface {a.spec}.tla is not beside the spec; "
                              "place it in the spec's directory")
            rows.append(row)
            continue
        model = _callee_model(root, index, a.callee, exclude={spec, iface})
        if model is None:
            sym = index.resolve(a.callee)
            why = (f"{a.callee} is not a function or method the index resolves" if sym is None
                   else f"no in-tree spec models {sym.name}")
            row.update(status="unchecked",
                       detail=f"{why}: the assumption stays person-declared and is not checked")
            rows.append(row)
            continue
        try:
            ok, run = check_assumption(iface, model, dict(constants or {}), timeout=timeout)
        except SpecError as exc:
            row.update(status="unchecked",
                       detail=f"the assumed interface and {model.name} cannot be compared: {exc}")
            rows.append(row)
            continue
        if ok:
            row.update(status="holds",
                       detail=f"the in-tree callee's model ({model.name}) implies {a.spec} "
                              "within the stated constants")
        else:
            row.update(status="violated",
                       detail=f"the in-tree callee's model ({model.name}) allows a step "
                              f"{a.spec} forbids (TLC: {run.outcome})")
        rows.append(row)
    return rows
