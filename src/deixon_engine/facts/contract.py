"""dxfacts, version 1: the output layer.

A document is ``{"dxfacts": 1, "language": ..., "index": ..., "facts": ..., "patterns": ..., "census_risk": ...}``.
Values are written by a tagged codec so that loading gives back equal objects:

- a contract dataclass is ``{"__t": "<class name>", <field>: <value>, ...}`` (every field, the ``compare=False``
  caches excepted), so the candidate subclasses (``LoopCandidate``, ``ProcessCandidate``) survive;
- a tuple is ``{"__tuple": [...]}``, a set or frozenset ``{"__set": [...]}`` / ``{"__frozenset": [...]}`` (sorted
  by their JSON text, for stable bytes), a ``Path`` ``{"__path": "..."}``;
- a dict whose keys are not all strings is ``{"__dict": [[key, value], ...]}``.

Only the classes in ``_CLASSES`` load; anything else is refused, so a document cannot build arbitrary objects.
Attributes set on a ``ConcurrencyFacts`` outside its fields are not part of the contract, except two, kept under
``extras``: ``_question_subjects`` (the sharing questions' subjects) and ``_derived``, what ``propose_slices`` would
otherwise read from the engine behind the facts (``derive``). On a ``CodeIndex``, one: ``_members``, a Java index's field
symbols (``facts/raw._members``; Python's ``members`` parses the source instead), kept under ``index_extras``
when present (without it a decoded Java index resolves no field ``@code`` tag).
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from pathlib import Path, PurePath

from ..index.django import DjangoField, DjangoModel
from ..index.concurrency import (Access, Candidate, ConcurrencyFacts, Context, LoopCandidate, ProcessCandidate,
                                 Question, Window)
from ..index.patterns import Pattern
from ..index.python import CodeIndex, Module, Site, Symbol
from ..index.sqla import SqlaColumn, SqlaModel

VERSION = 1
LANGUAGES = ("python", "java", "go", "node", "lean")
_CLASSES = {c.__name__: c for c in (Access, Candidate, ConcurrencyFacts, Context, LoopCandidate, ProcessCandidate,
                                    Question, Window, Pattern, CodeIndex, Module, Site, Symbol,
                                    DjangoModel, DjangoField,
                                    SqlaColumn, SqlaModel)}      # django_models, sqla_models
_EXTRAS = ("_question_subjects", "_derived")
_INDEX_EXTRAS = ("_members",)


class ContractError(ValueError):
    pass


@dataclass
class Inputs:
    """What ``propose_slices`` takes: ``propose_slices(inputs.index, facts=inputs.facts, patterns=lambda ix:
    inputs.patterns, census_risk=inputs.census_risk)``."""
    language: str
    index: CodeIndex
    facts: ConcurrencyFacts
    patterns: list = field(default_factory=list)
    census_risk: list = field(default_factory=list)


def _enc(v):
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        name = type(v).__name__
        if _CLASSES.get(name) is not type(v):
            raise ContractError(f"not a contract type: {type(v).__qualname__}")
        d = {"__t": name}
        for f in dataclasses.fields(v):
            if f.compare or not f.name.startswith("_"):
                d[f.name] = _enc(getattr(v, f.name))
        return d
    if isinstance(v, PurePath):
        return {"__path": str(v)}
    if isinstance(v, tuple):
        return {"__tuple": [_enc(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        items = sorted((_enc(x) for x in v), key=lambda x: json.dumps(x, sort_keys=True))
        return {"__frozenset" if isinstance(v, frozenset) else "__set": items}
    if isinstance(v, dict):
        if all(isinstance(k, str) for k in v):
            return {k: _enc(x) for k, x in v.items()}
        return {"__dict": [[_enc(k), _enc(x)] for k, x in v.items()]}
    if isinstance(v, list):
        return [_enc(x) for x in v]
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    raise ContractError(f"value of type {type(v).__qualname__} is not in the contract")


def _dec(v):
    if isinstance(v, list):
        return [_dec(x) for x in v]
    if not isinstance(v, dict):
        return v
    if "__t" in v:
        cls = _CLASSES.get(v["__t"])
        if cls is None:
            raise ContractError(f"unknown type {v['__t']!r}")
        names = {f.name for f in dataclasses.fields(cls)}
        extra = set(v) - names - {"__t"}
        if extra:
            raise ContractError(f"{v['__t']}: unknown fields {sorted(extra)}")
        kw = {k: _dec(x) for k, x in v.items() if k != "__t"}
        init = {f.name for f in dataclasses.fields(cls) if f.init}
        obj = cls(**{k: x for k, x in kw.items() if k in init})
        for k, x in kw.items():
            if k not in init:
                object.__setattr__(obj, k, x)
        return obj
    if "__path" in v:
        return Path(v["__path"])
    if "__tuple" in v:
        return tuple(_dec(x) for x in v["__tuple"])
    if "__set" in v:
        return {_dec(x) for x in v["__set"]}
    if "__frozenset" in v:
        return frozenset(_dec(x) for x in v["__frozenset"])
    if "__dict" in v:
        return {_dec(k): _dec(x) for k, x in v["__dict"]}
    return {k: _dec(x) for k, x in v.items()}


def dump(inputs: Inputs) -> dict:
    if inputs.language not in LANGUAGES:
        raise ContractError(f"language {inputs.language!r} is not one of {LANGUAGES}")
    extras = {k: _enc(getattr(inputs.facts, k)) for k in _EXTRAS if hasattr(inputs.facts, k)}
    d = {"dxfacts": VERSION, "language": inputs.language, "index": _enc(inputs.index),
         "facts": _enc(inputs.facts), "extras": extras, "patterns": _enc(list(inputs.patterns)),
         "census_risk": _enc(list(inputs.census_risk))}
    index_extras = {k: _enc(inputs.index.__dict__[k]) for k in _INDEX_EXTRAS if k in inputs.index.__dict__}
    if index_extras:
        d["index_extras"] = index_extras
    return d


def load(d: dict) -> Inputs:
    if d.get("dxfacts") != VERSION:
        raise ContractError(f"dxfacts version {d.get('dxfacts')!r}: this engine reads version {VERSION}")
    if d.get("language") not in LANGUAGES:
        raise ContractError(f"language {d.get('language')!r} is not one of {LANGUAGES}")
    index, facts = _dec(d["index"]), _dec(d["facts"])
    if not isinstance(index, CodeIndex) or not isinstance(facts, ConcurrencyFacts):
        raise ContractError("index or facts of the wrong type")
    for k, x in (d.get("extras") or {}).items():
        if k not in _EXTRAS:
            raise ContractError(f"unknown extra {k!r}")
        setattr(facts, k, _dec(x))
    for k, x in (d.get("index_extras") or {}).items():
        if k not in _INDEX_EXTRAS:
            raise ContractError(f"unknown index extra {k!r}")
        index.__dict__[k] = _dec(x)
    return Inputs(d["language"], index, facts, _dec(d.get("patterns", [])), _dec(d.get("census_risk", [])))


def dumps(inputs: Inputs) -> str:
    return json.dumps(dump(inputs), sort_keys=True, separators=(",", ":"))


def loads(text: str) -> Inputs:
    return load(json.loads(text))


def from_python(index: CodeIndex, facts: ConcurrencyFacts | None = None) -> Inputs:
    """The Python engine's inputs for ``index``, computed as ``propose_slices`` computes them by default: the facts,
    the bug patterns over the facts' own analysis and the census risk over the facts."""
    from ..index.concurrency import concurrency_facts
    from ..index.patterns import bug_patterns
    from ..survey.census import census
    facts = facts if facts is not None else concurrency_facts(index)
    pats = list(bug_patterns(index, facts._engine))
    risk = census(index, facts=facts).risk
    facts._derived = derive(facts._engine)
    return Inputs("python", index, facts, pats, risk)


def derive(an) -> dict:
    """What ``propose_slices`` reads from an analysis (``facts._engine``) beyond the reported facts, precomputed:
    the contexts reaching each function (``closures``), the thread-safety intent table
    (``patterns.thread_safety_intent``), each project class's MRO and sorted subclasses (``intent_of`` and the
    structural intent), the thread-safety claim of each function's docstring (``claims_thread_safety``), and per
    function its hand-offs and blocking calls (direct and transitive), and every context by id (thread, loop and
    process contexts), which ``ConcurrencyFacts.handoffs``, ``blocking_calls`` and ``context`` read when the facts
    have no engine. The intent is None when the engine fails to compute
    it. The keys every language shares follow: ``structural`` (moved here from its
    use site), ``containers`` (no Python producer) and ``preconditions``
    (Java-only; see ``docstring_claims``); ``usage``, the unscoped family tables
    (``deploy.usage.family_tables``), which the family readers fall back to when the facts have no engine;
    and ``canon``, the must-alias map for ``canonical()``."""
    import ast

    from ..deploy.usage import family_tables
    from ..index.patterns import claims_thread_safety, thread_safety_intent
    from ..index.structure import python_structural
    e = an.e
    fc: dict[str, list] = {}
    for cid, val in an.closures.items():
        for q in (val[0] if isinstance(val, tuple) else val):
            fc.setdefault(q, set()).add(cid)
    try:
        intent = thread_safety_intent(an)
    except Exception:
        intent = None
    claims = {}
    for q, fn in e.fns.items():
        if not isinstance(fn.node, ast.Lambda):
            c = claims_thread_safety(ast.get_docstring(fn.node) or "")
            if c:
                claims[q] = c
    tables = {"handoffs": {}, "blocking": {}, "blocking_transitive": {}}
    for q in sorted(e.fns):
        for k, v in (("handoffs", an.handoffs_of(q)), ("blocking", an.blocking_of(q, False)),
                     ("blocking_transitive", an.blocking_of(q, True))):
            if v:
                tables[k][q] = v
    ctxs = dict(an.ctx_by_id)
    ctxs.update({k: v for k, v in an._pctx_by_id().items() if k not in ctxs})
    return {"function_contexts": {q: sorted(v) for q, v in sorted(fc.items())}, "intent": intent, **tables,
            "contexts": [ctxs[k] for k in sorted(ctxs)],
            "mro": {c: list(e.mro(c)) for c in sorted(e.classes)},
            "subclasses": {c: sorted(e.subclasses(c)) for c in sorted(e.classes)},
            "docstring_claims": dict(sorted(claims.items())),
            # The key set every language shares. Structural candidates live here so every
            # language reads them from _derived; containers has no Python
            # producer (container families are Java-only); preconditions
            # stay Java-only (Python's equivalent is docstring_claims).
            # usage: the unscoped family tables (public_families, user_reach,
            # library_loops per public object), so engine-less facts answer the family questions.
            # canon: the must-alias map, so canonical() answers without an engine.
            "structural": python_structural(an.index),
            "containers": [],
            "preconditions": {},
            "usage": family_tables(an),
            "canon": dict(sorted(e.canon.items()))}
