"""Unsat cores by deletion, and the promotion gate (Alloy authoring rules 7 and 10).

The core is computed over facts, not solver clauses: remove one fact at a time and keep
it out whenever the witness stays unsatisfiable. What remains is a minimal set of facts
that cannot hold together — and facts carry the @req / @code tags that say which
requirement sentences or code produced them.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..checker.alloy import run_alloy_text
from ..errors import PromotionRefused
from .text import AlloyModel, Paragraph, read_model


@dataclass(frozen=True)
class CoreFact:
    name: str
    line: int
    body: str
    req: tuple[str, ...]
    code: tuple[str, ...]


def _witness_sat(text: str, label: str, timeout: float) -> bool:
    run = run_alloy_text(text, timeout=timeout)
    return bool(run.by_label(label).sat)


def unsat_core(model: AlloyModel, witness: str, *, timeout: float = 120) -> list[CoreFact]:
    """Minimal set of facts under which ``witness`` (a run label) is unsatisfiable.

    Returns [] when the witness is satisfiable. Declarations (sig multiplicities, field
    types) are always present; if the core is empty while the witness is unsatisfiable,
    the declarations alone contradict the witness.
    """
    if _witness_sat(model.text, witness, timeout):
        return []
    facts = [p for p in model.paragraphs if p.kind in ("fact", "sigfact")]
    removed: list[Paragraph] = []
    for f in facts:
        trial = removed + [f]
        text = model.without([(p.start, p.end) for p in trial])
        if not _witness_sat(text, witness, timeout):
            removed = trial          # still contradictory without f: f is not needed
    core = [f for f in facts if f not in removed]
    return [CoreFact(f.name or f"(fact at line {f.line})", f.line, f.body, tuple(f.tags.req), tuple(f.tags.code))
            for f in core]


def all_cores(model: AlloyModel, witness: str, *, timeout: float = 120, limit: int = 6) -> list[list[CoreFact]]:
    """Distinct minimal conflicting fact sets for ``witness``, not just the first.

    One unsat core hides any independent contradiction behind it. After finding a core, each
    of its facts is removed in turn and the witness re-checked: if it is still unsatisfiable,
    the core of what remains is another contradiction. Breadth-first over removal sets, up
    to ``limit`` cores.
    """
    first = unsat_core(model, witness, timeout=timeout)
    if not first:
        return []
    cores = [first]
    seen = {frozenset(f.name for f in first)}
    queue = [[f] for f in first]
    tried: set[frozenset] = set()
    while queue and len(cores) < limit:
        removal = queue.pop(0)
        key = frozenset((f.name, f.line) for f in removal)
        if key in tried or len(removal) > 3:
            continue
        tried.add(key)
        spans = [(p.start, p.end) for p in model.paragraphs
                 if p.kind in ("fact", "sigfact") and any(p.line == f.line for f in removal)]
        reduced = read_model(model.without(spans))
        core = unsat_core(reduced, witness, timeout=timeout)
        if not core:
            continue
        names = frozenset(f.name for f in core)
        if names not in seen:
            seen.add(names)
            cores.append(core)
        queue += [removal + [f] for f in core]
    return cores


def promote_to_fact(model: AlloyModel, pred_name: str, *, source: str | None,
                    timeout: float = 120) -> str:
    """Return the model text with ``pred_name`` promoted to a fact, or refuse.

    Refuses without an enforcing ``source`` (rule 1), and refuses when the predicate
    implies any assert under check (rule 10): the check would then pass because the
    answer was assumed.
    """
    pred = model.named("pred", pred_name)
    if pred is None:
        raise PromotionRefused(f"no predicate named {pred_name!r}")
    if not source or not source.strip():
        raise PromotionRefused(f"promoting {pred_name} needs an enforcing source (@code): a fact asserts that "
                               "the system always satisfies it")
    checked = {p.target for p in model.of("check") if p.target}
    for a in model.of("assert"):
        if a.name not in checked:
            continue
        probe = model.text + (f"\nassert __circularity_{a.name} {{ {pred_name} implies {{ {a.body} }} }}\n"
                              f"check __circularity_{a.name}\n")
        run = run_alloy_text(probe, timeout=timeout)
        if run.by_label(f"__circularity_{a.name}").sat is False:
            raise PromotionRefused(f"promoting {pred_name} would make check {a.name} circular: {pred_name} implies "
                                   f"{a.name}, so the check would pass by assumption (Alloy authoring rule 10)")
    fact = f"\n-- @code {source}\nfact {pred_name} {{ {pred.body} }}\n"
    return model.without([(pred.start, pred.end)]) + fact


def reread(text: str) -> AlloyModel:
    return read_model(text)
