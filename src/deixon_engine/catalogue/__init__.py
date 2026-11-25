"""The property catalogue (``meta_patterns.yaml``): one vocabulary of meta-patterns shared by
code mode (specs from code) and requirements mode (specs from requirements). See that file's header.

``load()`` validates it: every field present and typed, each code signal one the tools really
emit (so a renamed detector or a typo fails loudly instead of silently matching nothing), each
overlap and alias consistent. ``for_signal(signal)`` and ``for_alias(name)`` look entries up.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from ..errors import Refusal

PATH = Path(__file__).resolve().parent / "meta_patterns.yaml"
DOMAINS = ("temporal", "structural")
KINDS = ("safety", "liveness")
FORMALISMS = ("tla", "alloy")
RACE_PROPERTIES = ("lost update", "orphaned reference", "mutual exclusion")
CENSUS_SITES = ("retry", "lock", "timeout", "worker", "consumer", "check-then-act", "in-process-state",
                "lock-guards-write", "multi-writer", "state-machine")
CONTEXTS = ("thread", "callback", "async-task", "greenlet", "caller")
DATAMODEL = ("schema-code contradiction", "dangling reference", "cardinality assumption",
             "delete refused by a reference")


class CatalogueError(Refusal):
    pass


@dataclass(frozen=True)
class MetaPattern:
    id: str
    number: int
    domain: str
    kind: str
    formalism: str
    summary: str
    template: str
    assumptions: tuple[str, ...]
    questions: tuple[str, ...]
    code_signals: tuple[str, ...]
    aliases: tuple[str, ...]
    overlaps: tuple[str, ...]
    remedies: tuple[str, ...]


def signal_vocabulary() -> set[str]:
    from ..facts.java_patterns import JAVA_KINDS
    from ..index.patterns import INIT_SIGNALS
    from ..index.patterns import KINDS as PATTERN_KINDS
    return ({f"pattern:{k}" for k in PATTERN_KINDS + JAVA_KINDS} | {f"race:{p}" for p in RACE_PROPERTIES}
            | {f"census:{s}" for s in CENSUS_SITES} | {f"context:{c}" for c in CONTEXTS}
            | {f"datamodel:{d}" for d in DATAMODEL} | set(INIT_SIGNALS.values()))


def parse(data, where: str = str(PATH)) -> tuple[MetaPattern, ...]:
    if not isinstance(data, dict) or not isinstance(data.get("meta_patterns"), list):
        raise CatalogueError(f"{where}: expected a mapping with a meta_patterns list")
    vocab, out, seen_ids, seen_numbers = signal_vocabulary(), [], set(), set()
    fields = set(MetaPattern.__dataclass_fields__)
    for i, e in enumerate(data["meta_patterns"]):
        at = f"{where}: entry {i} ({e.get('id', '?') if isinstance(e, dict) else '?'})"
        if not isinstance(e, dict) or set(e) != fields:
            got = set(e) if isinstance(e, dict) else set()
            raise CatalogueError(f"{at}: fields must be exactly {sorted(fields)}; missing {sorted(fields - got)}, "
                                 f"unknown {sorted(got - fields)}")
        if e["id"] in seen_ids or e["number"] in seen_numbers:
            raise CatalogueError(f"{at}: duplicate id or number")
        seen_ids.add(e["id"])
        seen_numbers.add(e["number"])
        for f, allowed in (("domain", DOMAINS), ("kind", KINDS), ("formalism", FORMALISMS)):
            if e[f] not in allowed:
                raise CatalogueError(f"{at}: {f} must be one of {list(allowed)}, got {e[f]!r}")
        for f in ("summary", "template"):
            if not isinstance(e[f], str) or not e[f].strip():
                raise CatalogueError(f"{at}: {f} must be non-empty text")
        for f in ("assumptions", "questions", "code_signals", "aliases", "overlaps", "remedies"):
            if not isinstance(e[f], list) or not all(isinstance(x, str) and x.strip() for x in e[f]):
                raise CatalogueError(f"{at}: {f} must be a list of non-empty strings")
        if not e["questions"]:
            raise CatalogueError(f"{at}: at least one question for the person")
        bad = [s for s in e["code_signals"] if s not in vocab]
        if bad:
            raise CatalogueError(f"{at}: unknown code signal(s) {bad}; the tools emit {sorted(vocab)}")
        out.append(MetaPattern(e["id"], e["number"], e["domain"], e["kind"], e["formalism"], e["summary"],
                               e["template"], *(tuple(e[f]) for f in ("assumptions", "questions", "code_signals",
                                                                       "aliases", "overlaps", "remedies"))))
    ids = {m.id for m in out}
    for m in out:
        unknown = [o for o in m.overlaps if o not in ids]
        if unknown or m.id in m.overlaps:
            raise CatalogueError(f"{where}: {m.id} overlaps unknown or itself: {unknown or [m.id]}")
    return tuple(out)


@lru_cache(maxsize=1)
def load() -> tuple[MetaPattern, ...]:
    return parse(yaml.safe_load(PATH.read_text()))


def by_id(mid: str) -> MetaPattern:
    m = next((x for x in load() if x.id == mid), None)
    if m is None:
        raise CatalogueError(f"no meta-pattern {mid!r}; known: {[x.id for x in load()]}")
    return m


def for_signal(signal: str) -> list[str]:
    """Meta-pattern ids a code signal points to (``pattern:<kind>``, ``race:<property>``, ...)."""
    return [m.id for m in load() if signal in m.code_signals]


def for_alias(name: str) -> list[str]:
    """Meta-pattern ids an earlier catalogue name maps to (``lost update`` -> data-consistency)."""
    return [m.id for m in load() if name in m.aliases]


EXAMPLES = Path(__file__).resolve().parent / "examples"


def example_dir(mid: str) -> Path:
    """The checked instance of a meta-pattern's template: a good model (the property holds and is
    shown able to fail) and a bad model with one marked FLAW (it is violated)."""
    by_id(mid)
    d = EXAMPLES / mid
    if not d.is_dir():
        raise CatalogueError(f"meta-pattern {mid!r} has no checked example at {d}")
    return d
