"""F2's public objects on a Go tree (``deploy/usage.py``, ``deploy/java_usage``'s shape).

``usage.public_families`` reads the Python engine, which a Go tree's facts do not carry, so this builds the same
families from the extractor's raw facts:

- **A public object:** an exported project struct (``public``, Capitalized), not test-like, with at least one
  exported method or ``NewX`` constructor.
- **Its family:** the structs and packages of every function reachable from its entries (no virtual dispatch: Go
  resolves calls; ``go`` targets are not followed for ``user_reach``), and the project structs its fields hold
  (exact type-name match after ``*``-strip; embedding and cross-package spellings are not followed).
- **Close methods:** exported methods named as F2's ``_CLOSE`` (shared with Java).
- **Exported:** always true (an exported struct is reached by name); ``user_reach`` skips ``New*`` constructors
  (one call per object, as Java skips constructors).
- **Accessors**: the functions that access a state item, construction aside, from the raw facts.
"""

from __future__ import annotations

from pathlib import Path

from .usage import _CLOSE, _not_test

_TEST_WORDS = ("test", "example", "demo", "benchmark", "sample")


def _test_like(cls: str, file: str) -> bool:
    """A test, example, demo, benchmark or sample struct (the extractor already leaves ``*_test.go``,
    ``testdata/`` and ``vendor/`` out; this catches the rest by path and ``...Test`` names)."""
    if any(w in seg.lower() for seg in file.split("/")[:-1] for w in _TEST_WORDS):
        return True
    return cls.rsplit(".", 1)[-1].endswith("Test")


def _walk(r, entries: list[str], starts: frozenset) -> set[str]:
    """Functions reachable from ``entries`` through project calls, not into ``starts`` (``go`` targets)."""
    seen = {q for q in entries if q in r.fns}
    work = sorted(seen)
    while work:
        q = work.pop()
        for c in r.fns[q]["calls"]:
            for g in r.call_targets(c):
                if g in seen or g not in r.fns or g in starts:
                    continue
                seen.add(g)
                work.append(g)
    return seen


def _field_structs(r, cls: str) -> set[str]:
    out = set()
    for f in (r.classes.get(cls) or {}).get("fields", []):
        t = (f.get("type") or "").lstrip("*").strip()
        if t in r.classes:
            out.add(t)
    return out


def _user_reach(r, entries: tuple, starts: frozenset) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in entries:
        if m.rsplit(".", 1)[-1].startswith("New"):
            continue                              # one call per object: never one object used from two threads
        for q in sorted(_walk(r, [m], starts)):
            out.setdefault(q, m)
    return out


def go_families(root: str | Path, raw: dict | None = None, facts=None) -> dict[str, dict]:
    """Each exported struct -> {"classes", "modules", "close_methods", "exported", "file", "entries",
    "user_reach", "accessors"}: ``deploy/usage.public_families``' shape, so ``usage_questions`` and
    ``derived_report`` run unchanged on Go."""
    from ..facts.raw import _Raw
    from ..index.go import extract
    from .effects import unused
    from .usage import _scope
    root = Path(root)
    r = _Raw(raw if raw is not None else extract(root), root)
    sc = _scope(facts) if facts is not None else {}
    starts = frozenset(g for s in r.raw.get("starts", []) for g in (s.get("targets") or []))
    accessors: dict[str, set[str]] = {}
    for q, f in r.fns.items():
        for a in f["accesses"]:
            if not a.get("construction"):
                accessors.setdefault(a["state"], set()).add(q)
    by_class: dict[str, list[str]] = {}
    for q, f in r.fns.items():
        by_class.setdefault(f.get("class") or "", []).append(q)
    ctors = {q for q, f in r.fns.items() if not f.get("class") and q.rsplit(".", 1)[-1].startswith("New")
             and f.get("public")}
    out = {}
    for cls in sorted(r.classes):
        c = r.classes[cls]
        short = cls.rsplit(".", 1)[-1]
        if not c.get("public") or not short[:1].isupper() or not _not_test(cls) or _test_like(cls, c["file"]):
            continue
        if sc and unused(cls, sc):
            continue                              # the deployment never uses it
        entries = sorted(q for q in by_class.get(cls, []) if r.fns[q].get("public")
                         and r.fns[q]["kind"] == "method")
        entries += sorted(q for q in ctors if q.rsplit(".", 1)[-1] == f"New{short}")
        if not entries:
            continue
        reach = _walk(r, entries, frozenset())
        classes = {cls} | {r.fns[q]["class"] for q in reach if r.fns[q].get("class")}
        todo = list(classes)
        while todo:
            for t in _field_structs(r, todo.pop()):
                if t not in classes:
                    classes.add(t)
                    todo.append(t)
        modules = {(r.fns[q]["module"] or "(default)") for q in reach}
        if sc:
            classes = {k for k in classes if not unused(k, sc)}
            modules = {m for m in modules if not unused(m, sc)}
        close = sorted({q for q in entries if _CLOSE.match(q.rsplit(".", 1)[-1].lower())})
        out[cls] = {"classes": classes, "modules": modules, "close_methods": close, "exported": True,
                    "file": c["file"], "entries": entries,
                    "user_reach": (lambda es=tuple(entries): _user_reach(r, es, starts)),
                    "accessors": (lambda st: sorted(accessors.get(st, ())))}
    return out
