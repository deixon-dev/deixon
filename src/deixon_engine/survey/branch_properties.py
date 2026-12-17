"""Branch-condition properties as Alloy verdicts: cover, overlap and unreachability.

``branches.py`` reads branch conditions to confirm traces; this module turns the same readings into
an Alloy model where each selected guard is a region condition over one input atom, a ``run`` asks
for a witness in a region, and ``check``\\ s ask whether the regions cover the input space, are
pairwise disjoint, or whether one guard implies another. The result is a set of property verdicts
through ``gates.check_alloy`` (read unchanged) with the existing Alloy lints: there is no region
report and no region count, and nothing here claims whole-function cover or region completeness.

The model is an abstraction, and it says so. Each guard that enters it is a decidable shape
``branches.condition_shape`` reads (a Boolean test, an integer comparison the spec names, or a
top-level conjunction of those); every other guard in the selected functions is listed under
``not_modelled`` and is not in the model, so a cover verdict is over the modelled guards only.
Integer literals are bounded to the Alloy bitwidth the commands state, and a guard whose literal
would wrap is refused rather than modelled wrongly. Conditions with calls do not enter: call,
callee and loop-entry tests stay where ``branches.py`` already reads them for confirmation.

Verdicts reach this module only through ``check_alloy``: a region with no witness is an
unsatisfiable ``run`` whose core ``alloy.core.unsat_core`` names (the unreachable case), and a
cover or disjoint claim with no ``run`` witness never reaches ``check_alloy`` at all, because the
model builder refuses it (``owns_witness``). The only stored-shaped output is the model text the
caller writes where it writes its other Alloy models.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from ..alloy.core import unsat_core
from ..alloy.names import RESERVED
from ..alloy.text import read_model
from ..branches import _field, _in_domain, _mapped_owner, conjunction_shapes, condition_shape
from ..errors import Refusal

_INT_OPS = {"<": "lt", "<=": "lte", ">": "gt", ">=": "gte"}
_BOOLVAL = ("BTrue", "BFalse")


class BranchPropertyRefused(Refusal):
    """A branch-property model was refused: the request cannot be modelled honestly."""


def _alloy_name(name: str, taken: set[str]) -> str:
    out = re.sub(r"\W+", "_", name).strip("_") or "x"
    if not out[0].isalpha() and out[0] != "_":
        out = "x_" + out
    base, n = out, 0
    while out in RESERVED or out in taken:
        n += 1
        out = f"{base}_{n}" if n > 1 else f"{base}_"
    taken.add(out)
    return out


def guard_shapes(q, mod, function: str, *, pc_var: str = "pc") -> tuple[list, list]:
    """(modelled, not_modelled) for one function: each modelled entry is
    ``{"where": "file:line", "text": ..., "parts": [(field, shape), ...]}`` for one distinct guard
    test, read with ``branches``' shapes; each not-modelled entry names a guard the shapes abstain
    on (a call, a disjunction, an unmapped read, a literal the spec never names)."""
    owner = _mapped_owner(mod, pc_var)
    sym = None
    index = getattr(getattr(q, "code", None), "index", None)
    if index is not None:
        sym = index.symbols.get(function)
    if sym is None:
        r = getattr(q, "r", None)
        row = (getattr(r, "fns", {}) or {}).get(function) if r is not None else None
        span = (row.get("start", 1), row.get("end", 1)) if row else (1, 1)
        file = row.get("file", "") if row else ""
    else:
        span, file = (sym.start, sym.end), sym.file
    modelled: dict[str, dict] = {}
    not_modelled: list[dict] = []
    seen_nm: set[tuple[str, str]] = set()
    for line in range(span[0], span[1] + 1):
        try:
            guards = q.guards(function, line)
        except NotImplementedError:
            continue
        for g in guards:
            if g.kind in ("select", "select-default", "for"):
                continue
            key = (g.text, g.line)
            reads = [r for r in g.reads if not any(o.startswith(r + ".") for o in g.reads)]
            fields = []
            ok = not g.calls
            for r in reads:
                fld = _field(r)
                vs = owner.get(fld, [])
                if len(vs) != 1:
                    ok = False
                    break
                spellings = {r, fld, f"this.{fld}", f"self.{fld}"}
                var = vs[0]
                fields.append((fld, spellings, lambda c, v=var: _in_domain(mod.code, v, c)))
            shapes = None
            if ok and fields:
                if len(fields) == 1:
                    fld, spellings, in_dom = fields[0]
                    one = condition_shape(g.text, spellings, in_dom)
                    if one is not None:
                        shapes = [(fld, one)]
                    else:
                        shapes = conjunction_shapes(g.text, fields)
                else:
                    shapes = conjunction_shapes(g.text, fields)
            if shapes is None:
                if key not in seen_nm:
                    seen_nm.add(key)
                    why = ("the test calls code" if g.calls else
                           "the test is not a decidable shape over mapped fields" if reads else
                           "the test reads no mapped field")
                    not_modelled.append({"where": f"{file}:{g.line}", "text": g.text, "why": why})
                continue
            if g.text not in modelled:
                modelled[g.text] = {"where": f"{file}:{g.line}", "text": g.text, "parts": shapes,
                                    "function": function}
    return list(modelled.values()), not_modelled


def _formula(parts: list, field_sig: dict, *, negated: bool = False) -> str:
    atoms = []
    for fld, shape in parts:
        f = f"i.f_{field_sig[fld]}"
        if shape[0] == "bool":
            atoms.append(f"{f} = BTrue" if shape[1] else f"{f} = BFalse")
        else:
            op, c = shape[1], shape[2]
            if op == "==":
                atoms.append(f"{f} = {c}")
            elif op == "!=":
                atoms.append(f"{f} != {c}")
            else:
                atoms.append(f"{_INT_OPS[op]}[{f}, {c}]")
    body = " and ".join(atoms)
    return f"not ({body})" if negated else body


def _bitwidth(literals: list[int]) -> int:
    width = 4
    while literals and max(abs(c) for c in literals) > 2 ** (width - 1) - 1:
        width += 1
    return width


def build_model(guards: list, *, claims: tuple[str, ...] = ("cover", "disjoint"), implies: tuple = (),
                module: str = "branch_conditions") -> str:
    """The Alloy model text for ``guards`` (from ``guard_shapes``): one region condition and one
    witness ``run`` per guard, plus the requested ``check``\\ s. Refuses when no guard is modelled,
    when a claim is asked with fewer guards than it needs, when an integer literal exceeds the
    stated bitwidth, or when a field name cannot be made an Alloy name. Every fact cites its
    guard's function with ``@code`` so the code-mode lints apply."""
    if not guards:
        raise BranchPropertyRefused("no modelled branch condition: every guard in the selected "
                                    "functions abstained (see not_modelled); a branch-property model "
                                    "over no guard would claim a cover it never stated")
    known = {"cover", "disjoint", "unreachable"}
    bad = [c for c in claims if c not in known]
    if bad:
        raise BranchPropertyRefused(f"unknown branch claim(s) {bad}: use cover, disjoint, reachable")
    if "cover" in claims and len(guards) < 1:
        raise BranchPropertyRefused("a cover claim needs at least one modelled guard")
    fields: list[tuple[str, str]] = []
    field_sig: dict[str, str] = {}
    taken: set[str] = set()
    for g in guards:
        for fld, _ in g["parts"]:
            if fld not in field_sig:
                sig = _alloy_name(fld, taken | {"Input"} | set(_BOOLVAL))
                field_sig[fld] = sig
                fields.append((fld, sig))
    literals = [shape[2] for g in guards for _, shape in g["parts"] if shape[0] == "cmp"]
    width = _bitwidth(literals)
    limit = 2 ** (width - 1) - 1
    over = [c for c in literals if abs(c) > limit]
    if over:
        raise BranchPropertyRefused(f"integer literal(s) {over} exceed the Int range at bitwidth "
                                    f"{width} (max {limit}); they would wrap, so the guard is not modelled")
    for pair in implies:
        for idx in pair:
            if not (0 <= idx < len(guards)):
                raise BranchPropertyRefused(f"an implies pair names guard {idx}, but only "
                                            f"{len(guards)} guard(s) are modelled")
    lines = [f"module {_alloy_name(module, set())}", "",
             "sig BoolVal {}", "one sig BTrue, BFalse extends BoolVal {}", "sig Input {"]
    decls = []
    for fld, sig in fields:
        kind = ("one BoolVal" if any(s[0] == "bool" for g in guards for f2, s in g["parts"] if f2 == fld)
                else "one Int")
        decls.append(f"  f_{sig}: {kind}")
    decls += [f"  in_G{n}: one BoolVal" for n in range(len(guards))]
    lines += [d + "," if i < len(decls) - 1 else d for i, d in enumerate(decls)]
    lines.append("}")
    lines.append("")
    for n, g in enumerate(guards):
        lines.append(f"-- @code {g.get('function', g['where'].rsplit(':', 1)[0])}")
        lines.append(f"fact Region{n} {{ all i: Input | (i.in_G{n} = BTrue) iff ({_formula(g['parts'], field_sig)}) }}")
    nbool = 2 + 2 * len(guards) + 2 * len(fields)
    scope = f"for 1 Input, {nbool} BoolVal, {width} Int"
    if "cover" in claims:
        lines += ["", "-- A cover claim over the modelled guards only: every input is in some region above.",
                  "assert RegionsCover { all i: Input | " +
                  " or ".join(f"i.in_G{n} = BTrue" for n in range(len(guards))) + " }"]
    if "disjoint" in claims and len(guards) > 1:
        lines.append("assert RegionsDisjoint { no i: Input | " +
                     " or ".join(
                         f"(i.in_G{a} = BTrue and i.in_G{b} = BTrue)"
                         for a in range(len(guards)) for b in range(a + 1, len(guards))) + " }")
    for a, b in implies:
        lines.append(f"assert Guard{a}ImpliesGuard{b} {{ all i: Input | i.in_G{a} = BTrue implies i.in_G{b} = BTrue }}")
    lines.append("")
    for n in range(len(guards)):
        lines.append(f"run WitnessG{n} {{ some i: Input | i.in_G{n} = BTrue }} {scope}")
    if "cover" in claims:
        lines.append(f"check RegionsCover {scope}")
    if "disjoint" in claims and len(guards) > 1:
        lines.append(f"check RegionsDisjoint {scope}")
    for a, b in implies:
        lines.append(f"check Guard{a}ImpliesGuard{b} {scope}")
    return "\n".join(lines) + "\n"


def owns_witness(commands) -> bool:
    """Whether every command the model ran includes a satisfiable witness ``run``. A cover or
    disjoint verdict with no witness is not a verdict: the caller refuses it (see
    ``branch_properties``)."""
    runs = [c for c in commands if not c.check]
    return bool(runs) and all(c.sat is True for c in runs)


def branch_properties(q, mod, function: str, *, claims: tuple[str, ...] = ("cover", "disjoint"),
                      implies: tuple = (), mode: str = "code", timeout: float = 300,
                      profile: str = "none", tmp_dir: str | Path | None = None) -> dict:
    """Property verdicts over ``function``'s branch guards, via one Alloy model checked by
    ``gates.check_alloy`` (read unchanged). Returns ``{"model": text, "guards": [...], "not_modelled":
    [...], "verdicts": {label: "holds"|"violated"|"unreachable (no witness)"}, "core": {...},
    "bounds": {...}}``: holds means the ``check`` found no counterexample within the stated scope,
    violated means it did, and unreachable means the guard's witness ``run`` is unsatisfiable with
    its fact core named. ``not_modelled`` lists every guard the abstraction abstained on; nothing
    here is a region count or a listing. Refuses (``BranchPropertyRefused``) when no guard is
    modelled, when a claim is unknown, or when the checked model has no satisfiable witness."""
    from ..gates import OverconstrainedModel, check_alloy
    guards, not_modelled = guard_shapes(q, mod, function)
    text = build_model(guards, claims=claims, implies=implies)
    m = read_model(text)
    if not m.of("run"):
        raise BranchPropertyRefused("the branch-property model has no witness run, so no cover or "
                                    "disjoint verdict may be reported from it")
    def _check(path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return check_alloy(path, profile=profile, neighbours={}, mode=mode, timeout=timeout)

    try:
        if tmp_dir is None:
            with tempfile.TemporaryDirectory(prefix="dxe-branch-") as d:
                verdict, commands = _check(Path(d) / "BranchConditions.als")
        else:
            verdict, commands = _check(Path(tmp_dir) / "BranchConditions.als")
    except OverconstrainedModel as exc:
        # An unsatisfiable witness is the unreachable verdict, not a refusal: check_alloy raises
        # it with the core attached, and the core is the answer (which facts contradict).
        verdicts = {label: "unreachable (no witness)" for label in exc.core}
        core = {label: [f.name for f in facts] for label, facts in exc.core.items()}
        return {"model": text, "guards": guards, "not_modelled": not_modelled,
                "verdicts": verdicts, "core": core, "bounds": {}, "outcome": "unreachable"}
    if not owns_witness(commands):
        raise BranchPropertyRefused("the checked branch-property model has no satisfiable witness "
                                    "run, so no cover or disjoint verdict may be reported from it")
    modelled = read_model(text)
    verdicts: dict[str, str] = {}
    core: dict[str, list[str]] = {}
    for c in commands:
        if c.check:
            verdicts[c.label] = "violated" if c.counterexample else "holds"
        elif c.sat is False:
            verdicts[c.label] = "unreachable (no witness)"
            core[c.label] = [f.name for f in unsat_core(modelled, c.label, timeout=timeout)]
    return {"model": text, "guards": guards, "not_modelled": not_modelled,
            "verdicts": verdicts, "core": core, "bounds": dict(verdict.bounds or {}),
            "outcome": verdict.outcome}
