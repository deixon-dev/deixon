"""F2's public objects on a Java tree (``deploy/usage.py``).

``deploy/usage.public_families`` reads the Python engine (``facts._engine``), which a Java tree's facts do not carry,
so every Java sharing question stayed per class (``residual``). This builds the same families from the extractor's
raw facts, in ``public_families``' shape, so ``usage_questions`` and ``derived_report`` run unchanged on Java:

- **A public object:** a ``public`` project class or interface, not anonymous or local, not test-like (a test,
  example, demo, benchmark or sample path segment, or a ``...Test`` name: such modules often sit under
  ``src/main``), with at least one public method or constructor (its own or a project base's).
- **Its family:** the classes and packages of every function reachable from its public methods (calls through
  virtual dispatch; an interface's methods reach their implementations), and the project classes its fields hold
  (a field's type or type arguments), transitively.
- **Close methods:** public methods named as F2's ``_CLOSE`` (close, stop, shutdown, cancel ...).
- **Exported:** a top-level public class (a nested one is reached through it); it wins greedy ties as Python's
  package exports do.
- **The user's reach** (``user_reach``): per public method (constructors aside), the functions reached on the caller's
  own thread: the same walk, which does not follow a start's targets (a thread, a pool task) nor a callback a
  library runs on its own thread.
- **Accessors** (``accessors``): the functions that access a state item, construction aside, from the raw facts (a
  Java tree's facts have no Python engine to ask). An owner reached only off the caller's thread is reported
  ``held``: the raw facts do not name the library's contexts there.
"""
from __future__ import annotations

from pathlib import Path

from .usage import _CLOSE, _not_test


_TEST_WORDS = ("test", "example", "demo", "benchmark", "sample")


def _test_like(cls: str, file: str) -> bool:
    """A test, example, demo, benchmark or sample class: a path segment naming one (``app-examples``,
    ``core-spi-test``), or a test-style class name (``...Test``, ``...Tests``, ``...IT``, ``...TestCase``)."""
    if any(w in seg.lower() for seg in file.split("/")[:-1] for w in _TEST_WORDS):
        return True
    short = cls.rsplit(".", 1)[-1]
    return short.endswith(("Test", "Tests", "IT", "TestCase"))


def _walk(r, entries: list[str], starts: frozenset) -> set[str]:
    """Functions reachable from ``entries`` through project calls (virtual dispatch), not into ``starts``."""
    seen = set(q for q in r.dispatch(entries) if q in r.fns) | {q for q in entries if q in r.fns}
    work = sorted(seen)
    while work:
        q = work.pop()
        for c in r.fns[q]["calls"]:
            for g in r.call_targets(c):
                if g in seen or g not in r.fns or g in starts:
                    continue
                if c["status"] == "arg" and r.is_callback_entry(g):
                    continue
                seen.add(g)
                work.append(g)
    return seen


def _field_classes(r, cls: str) -> set[str]:
    out = set()
    for f in (r.classes.get(cls) or {}).get("fields", []):
        for t in [f.get("type") or ""] + list(f.get("type_args") or []):
            t = t.split("<", 1)[0].strip()
            if t in r.classes:
                out.add(t)
    return out


def java_families(root: str | Path, raw: dict | None = None, facts=None) -> dict[str, dict]:
    """Each public object -> {"classes", "modules", "close_methods", "exported", "file", "entries", "user_reach"}:
    ``deploy/usage.public_families``' shape, plus ``user_reach`` (a function computing ``usage.user_reach``'s map)."""
    from ..queries import JavaQueries
    from .effects import unused
    from .usage import _scope
    r = JavaQueries(root, raw).r
    sc = _scope(facts) if facts is not None else {}
    starts = frozenset(g for s in r.raw.get("starts", []) for g in r.dispatch(s["targets"]))
    chain_cache: dict[str, list[str]] = {}

    def chain(cls: str) -> list[str]:
        if cls not in chain_cache:
            out, todo = [], [cls]
            while todo:
                k = todo.pop(0)
                if k in r.classes and k not in out:
                    out.append(k)
                    todo.extend(r.classes[k]["bases"])
            chain_cache[cls] = out
        return chain_cache[cls]
    accessors: dict[str, set[str]] = {}
    for q, f in r.fns.items():
        for a in f["accesses"]:
            if not a.get("construction"):
                accessors.setdefault(a["state"], set()).add(q)
    by_class: dict[str, list[str]] = {}
    for q, f in r.fns.items():
        by_class.setdefault(f["class"], []).append(q)
    out = {}
    for cls in sorted(r.classes):
        c = r.classes[cls]
        if not c.get("public") or not _not_test(cls) or "$" in cls or _test_like(cls, c["file"]):
            continue
        if sc and unused(cls, sc):
            continue
        entries = sorted({q for k in chain(cls) for q in by_class.get(k, [])
                          if r.fns[q]["public"] and r.fns[q]["kind"] in ("method", "constructor")
                          and (k == cls or r.fns[q]["kind"] == "method")})
        if not entries:
            continue
        reach = _walk(r, entries, frozenset())
        classes = {cls} | {r.fns[q]["class"] for q in reach if r.fns[q].get("class")}
        todo = list(classes)
        while todo:
            for t in _field_classes(r, todo.pop()):
                if t not in classes:
                    classes.add(t)
                    todo.append(t)
        modules = {r.fns[q]["module"] for q in reach if r.fns[q].get("module")}
        if sc:
            classes = {k for k in classes if not unused(k, sc)}
            modules = {m for m in modules if not unused(m, sc)}
        close = sorted({q for q in entries if r.fns[q]["kind"] == "method" and _CLOSE.match(q.rsplit(".", 1)[-1])})
        outer = cls.rsplit(".", 1)[0]
        out[cls] = {"classes": classes, "modules": modules, "close_methods": close, "exported": outer not in r.classes,
                    "file": c["file"], "entries": entries,
                    "user_reach": (lambda es=tuple(entries): _user_reach(r, es, starts)),
                    "accessors": (lambda st: sorted(accessors.get(st, ())))}
    return out


def _user_reach(r, entries: tuple, starts: frozenset) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in entries:
        if r.fns[m]["kind"] == "constructor":
            continue                              # one call per object: never one object used from two threads
        for q in sorted(_walk(r, [m], starts)):
            out.setdefault(q, m)
    return out
