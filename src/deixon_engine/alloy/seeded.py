"""The mechanical derivation that makes a ``@seeded-for`` check evidence (P1 r9 B2).

A ``-- @seeded-for R`` check stands in for the facts-removed control of ``R`` only when its
command is ``R``'s own formula **by construction**: the seeded assert's body is ``R``'s body with
exactly one change, the transform call ``T[h, h2]`` replaced by ``Seeded<F>T[h, h2]``, and that
predicate is

    ``some h1: History | T[h, h1] and Break<F>[h1, h2]``

``Break<F>`` is one family edit from the closed list below, written by the emitter in
``agent/contract_model.py`` and never by hand; ``F`` is a family the assert's conclusion uses.
The seed then carries the assert's hypothesis and conclusion verbatim, so a seed counterexample
is a witness that *this* assert can fail at this scope, through ``T``; a vacuous hypothesis gives
the seed no counterexample, which escalates instead of passing. Anything else -- a tag on a seed
whose formula is merely related by name -- is not evidence, and the facts-removed control runs.

The check is on the text, so a byte-identical reproduction of the engine's own emission is
accepted: it *is* the emission. What it refuses is any other text, which is why the tag can no
longer be a way to silence the control with an edit of the agent's choosing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .text import AlloyModel, normalise

#: The closed list of ``Break<F>`` family edits. A form off this list is never a seed
#: edit, whatever its body says.
BREAK_FORMS = ("drop_call", "drop_referenced_call", "swap_neighbours", "duplicate_counted_item",
               "clear_required_field")

#: The forms this slice emits, and therefore the only ones a tag can be honoured with. The
#: pairing model's conclusion is a pairing over the item set, so it sees the two drop edits; the
#: other three need a conclusion that reads order, a count or a required field, and are not
#: emitted here (a hand-written one is refused, which costs a finding and never a clean verdict).
EMITTED_BREAK_FORMS = ("drop_call", "drop_referenced_call")

#: The order conjunct a ``Break`` over an order-preserving transform carries (P1 r9 B1). It is
#: part of the emitted text, so the recogniser accepts a ``Break`` with and without it.
ORDER_AFTER_BREAK = "and Induced[h1, h2]"

_CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\[")
#: A field of a signature: ``Reasoning { call: one FunctionCall }`` -> ("Reasoning", "call",
#: "FunctionCall"). It names the family a result refers to, for ``drop_referenced_call``.
_FIELD = re.compile(r"\b([A-Za-z_]\w*)\s*:\s*(?:one|lone|set|some)\s+([A-Za-z_]\w*)")
_IDENT = re.compile(r"\b([A-Za-z_]\w*)\b")


def sig_names(model: AlloyModel) -> list[str]:
    """Every signature name the model declares, in file order."""
    return [n for p in model.of("sig") for n in p.name.split(",") if n]


def referrers(model: AlloyModel, family: str) -> list[tuple[str, str]]:
    """``(sig, field)`` pairs whose field holds ``family`` items: who refers to a family member."""
    return [(p.name.split(",")[0], m.group(1))
            for p in model.of("sig") for m in _FIELD.finditer(p.body) if m.group(2) == family]


def break_pred_name(form: str, family: str) -> str:
    """The name the emitter gives ``Break<F>`` for one form: ``BreakFunctionCallDropCall``."""
    if form not in BREAK_FORMS:
        raise ValueError(f"{form!r} is not on the closed list of family edits {BREAK_FORMS}")
    return "Break" + family + "".join(w.capitalize() for w in form.split("_"))


def break_body(form: str, family: str, *, src: str = "h1", dst: str = "h2",
               referrer: str = "", field: str = "call") -> str:
    """The edit text ``Break<F>`` carries for one emitted form; the only text a tag accepts."""
    if form not in EMITTED_BREAK_FORMS:
        raise ValueError(f"the pairing slice does not emit {form!r} (it emits {EMITTED_BREAK_FORMS}); "
                         f"{form!r} is on the closed list {BREAK_FORMS} and is not written by hand")
    if form == "drop_call":
        return f"some c: {src}.items & {family} |\n    {dst}.items = {src}.items - c"
    if not referrer:
        raise ValueError(f"{form!r} needs the family that refers to {family}")
    return f"some r: {src}.items & {referrer} |\n    {dst}.items = {src}.items - r.{field}"


def break_texts(form: str, family: str, model: AlloyModel) -> frozenset[str]:
    """Every text this engine emits for ``Break<F>`` on one form, normalised (with and without
    the order conjunct a ``Break`` over an order-preserving transform carries)."""
    pairs = [("", "call")] if form == "drop_call" else referrers(model, family)
    texts: set[str] = set()
    for referrer, field in pairs:
        edit = break_body(form, family, referrer=referrer, field=field)
        texts.add(normalise(edit))
        texts.add(normalise(edit + " " + ORDER_AFTER_BREAK))
    return frozenset(texts)


def break_of(model: AlloyModel, name: str) -> tuple[str, str] | None:
    """``(form, family)`` when ``name`` is an emitted ``Break<F>`` of this model, else ``None``."""
    pred = model.named("pred", name)
    if pred is None:
        return None
    body = normalise(pred.body)
    for form in EMITTED_BREAK_FORMS:
        for family in sig_names(model):
            if name != break_pred_name(form, family):
                continue
            if body in break_texts(form, family, model):
                return form, family
    return None


def seed_pred_name(transform: str) -> str:
    """The name the emitter gives the seeded transform: ``SeededTrim`` for ``trim``."""
    return "Seeded" + transform[:1].upper() + transform[1:]


def seed_body(transform: str, break_name: str, *, src: str = "h", dst: str = "h2",
              var: str = "h1", typ: str = "History") -> str:
    """``some h1: History | T[h, h1] and Break<F>[h1, h2]``, the body ``Seeded<F>T`` carries."""
    return f"some {var}: {typ} | {transform}[{src}, {var}] and {break_name}[{var}, {dst}]"


def derive_seeded_body(real_body: str, transform: str, seed: str) -> str:
    """The seeded assert's body: the assert's body with its one ``T[...]`` call renamed to ``seed``.

    The emitter builds the seeded command with this, and the lint reads it back with
    ``call_substitution``: one mechanical change, no room for a hand-written variation.
    """
    hits = list(re.finditer(rf"\b{re.escape(transform)}\s*\[", real_body))
    if len(hits) != 1:
        raise ValueError(f"the assert's body calls {transform} {len(hits)} time(s); a seeded command is "
                         "derived from exactly one transform call")
    m = hits[0]
    return real_body[:m.start()] + seed + real_body[m.start() + len(transform):]


def _sites(body: str) -> list[tuple[int, int, str]]:
    return [(m.start(1), m.end(1), m.group(1)) for m in _CALL.finditer(body)]


def _literals(body: str, sites: list[tuple[int, int, str]]) -> tuple[str, ...]:
    """The body split at every call name: identical tuples mean the calls are in the same places."""
    out, prev = [], 0
    for s, e, _ in sites:
        out.append(body[prev:s])
        prev = e
    out.append(body[prev:])
    return tuple(out)


def _args_after(body: str, name_end: int) -> list[str] | None:
    """The argument texts of the call whose name ends at ``name_end``, or ``None``."""
    i = name_end
    while i < len(body) and body[i].isspace():
        i += 1
    if i >= len(body) or body[i] != "[":
        return None
    depth, start = 0, i
    for k in range(i, len(body)):
        if body[k] == "[":
            depth += 1
        elif body[k] == "]":
            depth -= 1
            if depth == 0:
                return [a.strip() for a in _split_args(body[start + 1:k])]
    return None


def _split_args(text: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def call_substitution(real_body: str, seeded_body: str) -> tuple[str, str, list[str]] | None:
    """``(T, Q, args)`` when ``seeded_body`` is ``real_body`` with exactly one call name changed.

    The two bodies must agree everywhere else, character for character after normalisation:
    one call's name differs, its arguments and the whole rest of the formula are the same.
    """
    a, b = normalise(real_body), normalise(seeded_body)
    sa, sb = _sites(a), _sites(b)
    if not sa or len(sa) != len(sb) or _literals(a, sa) != _literals(b, sb):
        return None
    differing = [i for i, (x, y) in enumerate(zip(sa, sb)) if x[2] != y[2]]
    if len(differing) != 1:
        return None
    i = differing[0]
    args = _args_after(a, sa[i][1])
    if not args:
        return None
    return sa[i][2], sb[i][2], args


def conclusion_families(model: AlloyModel, real) -> set[str]:
    """The families the assert's conclusion uses: the sigs it names, and those the predicates it
    reaches name. The hypothesis's families are not its families (the conclusion must see the
    edit for the seed to witness it)."""
    body = normalise(real.body if real is not None else "")
    conclusion = body.rsplit("=>", 1)[-1] if "=>" in body else body
    callables = {p.name: p for p in model.of("pred") + model.of("fun") if p.name}
    texts, seen, todo = [conclusion], set(), list(_CALL.findall(conclusion))
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        para = callables.get(name)
        if para is None:
            continue
        texts.append(para.body)
        todo.extend(_CALL.findall(para.body))
    sigs = set(sig_names(model))
    return {w for t in texts for w in _IDENT.findall(t) if w in sigs}


@dataclass(frozen=True)
class SeedReading:
    """What one ``@seeded-for`` tag amounts to: ``honoured`` or the plain-words reason it is not."""

    real: str
    honoured: bool = False
    reason: str = ""
    transform: str = ""
    seed: str = ""
    calls_transform: bool = False
    break_form: str = ""
    break_family: str = ""


def seed_reading(model: AlloyModel, check, real_name: str) -> SeedReading:
    """Read one ``@seeded-for real_name`` tag on ``check`` against the derivation rule."""
    seeded = model.named("assert", check.target) if check.target else None
    real = model.named("assert", real_name)
    if seeded is None or real is None:
        return SeedReading(real_name, reason="the seeded check's own assert is not in this model file")
    sub = call_substitution(real.body, seeded.body)
    if sub is None:
        return SeedReading(real_name,
                           reason=f"{seeded.name} is not {real_name}'s formula with one call renamed: a seed "
                                  "must be the assert itself, transformed, not a formula of its own")
    transform, seed, args = sub
    preds = {p.name: p for p in model.of("pred")}
    if len(args) != 2:
        return SeedReading(real_name, transform=transform, seed=seed,
                           reason=f"{real_name} calls {transform} with {len(args)} argument(s); the seeded "
                                  "derivation reads a transform of two (input and result)")
    if transform not in preds:
        return SeedReading(real_name, transform=transform, seed=seed,
                           reason=f"{real_name} calls {transform}[...], which is not a predicate in this "
                                  "model file, so it has no body to derive a seed from")
    seed_pred = preds.get(seed)
    if seed_pred is None:
        return SeedReading(real_name, transform=transform, seed=seed,
                           reason=f"{seed}[...] is not a predicate in this model file")
    calls_transform = transform in _CALL.findall(seed_pred.body)
    shape = _seed_shape(seed_pred.body, transform, args)
    if shape is None:
        return SeedReading(real_name, transform=transform, seed=seed, calls_transform=calls_transform,
                           reason=(f"{seed}'s body is not `some h1: History | {transform}[{args[0]}, h1] and "
                                   f"Break[h1, {args[-1]}]`, so it is not the assert's own transform step"))
    break_name, _, _ = shape
    found = break_of(model, break_name)
    if found is None:
        return SeedReading(real_name, transform=transform, seed=seed, calls_transform=True,
                           reason=(f"{break_name} is not the engine's edit for a family in this model: the "
                                   f"edits are the closed list {', '.join(EMITTED_BREAK_FORMS)} "
                                   f"(of {', '.join(BREAK_FORMS)}), written by the emitter and never by hand"))
    form, family = found
    families = conclusion_families(model, real)
    if family not in families:
        return SeedReading(real_name, transform=transform, seed=seed, calls_transform=True,
                           reason=(f"{break_name} edits {family}, which {real_name}'s conclusion does not "
                                   f"use ({', '.join(sorted(families)) or 'no family'}); a seed on a family "
                                   "the conclusion never reads witnesses nothing about it"))
    return SeedReading(real_name, honoured=True, transform=transform, seed=seed, calls_transform=True,
                       break_form=form, break_family=family)


def _seed_shape(body: str, transform: str, args: list[str]) -> tuple[str, str, str] | None:
    """``(break_name, var, type)`` for ``some v: Type | T[a1, v] and Break[v, a2]``, else ``None``."""
    a1 = ", ".join(args[:-1])
    pattern = (rf"^some\s+(\w+)\s*:\s*([\w$]+)\s*\|\s*{re.escape(transform)}\s*\[\s*{re.escape(a1)}\s*,"
               rf"\s*(\w+)\s*\]\s*and\s+([\w$]+)\s*\[\s*(\w+)\s*,\s*{re.escape(args[-1])}\s*\]$")
    m = re.match(pattern, normalise(body))
    if m is None:
        return None
    var, typ, in_transform, break_name, in_break = m.groups()
    if not var == in_transform == in_break or var in args:
        return None
    return break_name, var, typ
