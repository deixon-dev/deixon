"""Part B of P1: a provider-contract Alloy model over a history transform.

The order rule is the load-bearing precision fix (P1 r9 B1): a transform is classified
against a closed list of order-preserving forms, and only a transform on that list gets the
induced suborder. Anything else -- a merge, a sort, an unknown -- gets the free order, so
the model can find a reordering bug instead of holding vacuously.

The seeded check is derived, not written (P1 r9 B2): the seeded assert's body is the
real assert's body with its one ``trim[h, h2]`` call renamed to ``SeededTrim[h, h2]``, that
predicate is ``some h1: History | trim[h, h1] and Break<F>[h1, h2]``, and ``Break<F>`` is a
family edit from the closed list in ``alloy/seeded.py``. ``emit_pairing_model`` builds all
three from those two spellings, so the model and the lint cannot drift apart: the lint reads
the seed back with the same derivation.
"""

from __future__ import annotations

from ..alloy.seeded import (EMITTED_BREAK_FORMS, break_body, break_pred_name,
                            derive_seeded_body, seed_body, seed_pred_name)

#: The closed list of order-preserving forms (P1 r9 B1). A transform not on it, or one the
#: reader cannot resolve, gets the free order, so a misclassification onto the free side costs
#: findings and never a clean verdict. A misclassification onto the induced side is the other
#: direction and is not free: it grants an order assumption the transform may not keep. The
#: list is therefore kept to forms whose order preservation is plain, and only ``trim`` (a
#: filtering delete) is emitted today.
ORDER_PRESERVING_FORMS = ("slice", "filter", "delete_index", "delete_predicate", "append")

_FORM_LABEL = {
    "slice": "slicing",
    "filter": "filtering in input order",
    "delete_index": "deleting by index",
    "delete_predicate": "deleting by predicate",
    "append": "appending",
}


def classify_transform(op: str) -> str:
    """``"induced"`` for a closed-list order-preserving form, else ``"free"``."""
    return "induced" if op in ORDER_PRESERVING_FORMS else "free"


def form_label(op: str) -> str:
    """The plain-words form the assumption line names."""
    return _FORM_LABEL.get(op, op.replace("_", " ") or "unknown")


def order_clause(form: str, *, src: str = "h", dst: str = "h2") -> str:
    """The Alloy conjunct that fixes the output order, or the empty string for the free form."""
    if form == "induced":
        return f"and Induced[{src}, {dst}]"
    if form == "free":
        return ""
    raise ValueError(f"unknown order form {form!r} (expected 'induced' or 'free')")


def assumption_line(transform: str, form: str, file: str, line: int) -> str:
    """The sentence every clean verdict over an ``Induced`` transform carries (P1 r9 B1)."""
    return f"assumes {transform} keeps message order (classified as {form_label(form)}, {file}:{line})"


_TRANSFORM = "trim"
REAL_ASSERT = "TrimKeepsWellFormed"
#: The real assert's formula. The seeded command is this text with one call renamed.
REAL_BODY = "all h, h2: History | WellFormed[h] and trim[h, h2] => WellFormed[h2]"

_TEMPLATE = """module agent_pairing

abstract sig Role {{}}
one sig System, User, Assistant, Tool extends Role {{}}

abstract sig Item {{ role: one Role }}
sig FunctionCall extends Item {{}}
sig Reasoning extends Item {{ call: one FunctionCall }}
sig Text extends Item {{}}

sig History {{ items: set Item, nxt: Item -> lone Item }}

fact Structure {{
  all h: History {{
    h.nxt in h.items -> h.items
    no iden & h.nxt
    h.nxt.h.nxt in h.nxt
    all a, b: h.items | a != b implies (a->b in ^(h.nxt) or b->a in ^(h.nxt))
  }}
}}

pred Induced[h, h2: History] {{
  h2.nxt = {{ a, b: h2.items | a->b in ^(h.nxt)
             and no c: h2.items | a->c in ^(h.nxt) and c->b in ^(h.nxt) }}
}}

pred Pairing[h: History] {{
  (all c: h.items & FunctionCall | some r: h.items & Reasoning | r.call = c)
  and (all r: h.items & Reasoning | some c: h.items & FunctionCall | r.call = c)
}}

pred WellFormed[h: History] {{ Pairing[h] }}

pred {transform}[h, h2: History] {{
  some c: h.items & FunctionCall |
    h2.items = h.items - c - (h.items & Reasoning & call.c)
    {trim_order}
}}

assert {real_assert} {{ {real_body} }}
run WitnessWellFormed {{ some h: History | WellFormed[h] }} for {sig} but {items} Item
run WitnessBrokenPairing {{ some h: History | not Pairing[h] }} for {sig} but {items} Item
check {real_assert} for {sig} but {items} Item

pred {break_name}[h1, h2: History] {{
  {break_text}
}}

pred {seed_name}[h, h2: History] {{
  {seed_text}
}}

assert {seed_assert} {{ {seeded_body} }}
{tag}check {seed_assert} for {sig} but {items} Item
"""


def emit_pairing_model(transform: str = "trim", *, form: str = "induced",
                       seeded_for: str | None = REAL_ASSERT,
                       identity_seeded: bool = False,
                       scope: tuple[int, int] = (4, 6),
                       break_form: str = "drop_call",
                       break_family: str = "FunctionCall") -> str:
    """One part-B model file: the real assert, its witnesses and the derived seeded check.

    ``form`` decides the order rule for the real transform and the seeded edit; ``seeded_for``
    writes the ``@seeded-for`` tag (the one-file arrangement, P1 r9 B2); ``break_form`` and
    ``break_family`` choose the family edit the seed is derived through (``EMITTED_BREAK_FORMS``);
    ``identity_seeded`` reproduces the withdrawn identity knockout for the lint's fixture.
    """
    if form not in ("induced", "free"):
        raise ValueError(f"unknown order form {form!r}")
    if transform != _TRANSFORM:
        raise ValueError("this slice emits the trim transform only")
    if seeded_for is not None and seeded_for != REAL_ASSERT:
        raise ValueError(f"the tag names this model's own assert: {REAL_ASSERT}")
    if break_form not in EMITTED_BREAK_FORMS:
        raise ValueError(f"this slice emits the break forms {EMITTED_BREAK_FORMS}, not {break_form!r}")
    sig, items = scope
    trim_order = order_clause(form) or "-- free order: the output keeps no imposed order"
    order = order_clause(form, src="h1", dst="h2")
    break_text = (f"{break_body(break_form, break_family, referrer='Reasoning', field='call')}\n    {order}"
                  if order else
                  f"{break_body(break_form, break_family, referrer='Reasoning', field='call')}\n"
                  "    -- free order: the seeded edit reorders freely")
    break_name = break_pred_name(break_form, break_family)
    seed_name = seed_pred_name(transform)
    seed_text = (f"some h1: History | h1 = h and {break_name}[h1, h2]" if identity_seeded
                 else seed_body(transform, break_name))
    tag = f"-- @seeded-for {seeded_for}\n" if seeded_for else ""
    return _TEMPLATE.format(trim_order=trim_order, break_name=break_name, break_text=break_text,
                            seed_name=seed_name, seed_text=seed_text, tag=tag, sig=sig, items=items,
                            transform=transform, real_assert=REAL_ASSERT, real_body=REAL_BODY,
                            seed_assert="Seeded" + REAL_ASSERT,
                            seeded_body=derive_seeded_body(REAL_BODY, transform, seed_name))
