"""The public objects of a Node tree (what a user holds: an exported class, a factory's product).

``node_families`` mirrors ``deploy/go_usage.go_families``' shape (``classes``, ``modules``,
``close_methods``, ``exported``, ``file``, ``entries``, ``user_reach``, ``accessors``), so
``usage_questions`` and ``derived_report`` run unchanged on Node. Entries are exported methods plus
exported factory functions that construct the class (a creator's own call never counts as use: one call
per object). Close methods match ``close/destroy/shutdown/stop/terminate/disconnect`` (case-insensitive).
No prototype-chain reasoning (unrecorded, noted gap): ``extends`` bases do not widen a family.
"""

from __future__ import annotations

import re
from pathlib import Path

_CLOSE = re.compile(r"close|destroy|shutdown|stop|terminate|disconnect", re.I)


def _walk(r, entries: list[str]) -> set[str]:
    seen, todo = set(), list(entries)
    while todo:
        q = todo.pop()
        if q in seen or q not in r.fns:
            continue
        seen.add(q)
        for c in r.fns[q]["calls"]:
            todo.extend(g for g in r.call_targets(c) if g not in seen)
    return seen


def _user_reach(r, entries: tuple, creators: frozenset) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in entries:
        if m in creators:
            continue                              # one call per object: never one object used from two threads
        for q in sorted(_walk(r, [m])):
            out.setdefault(q, m)
    return out


def node_families(root: str | Path, raw: dict | None = None, facts=None) -> dict[str, dict]:
    """Each exported class -> its family (``go_families``' shape). Test/example sources never appear: the
    extractor prunes them, so no test-like filter is needed here."""
    from ..facts.raw import _Raw
    from ..index.node import extract
    from .effects import unused
    from .usage import _scope
    root = Path(root)
    r = _Raw(raw if raw is not None else extract(root), root)
    sc = _scope(facts) if facts is not None else {}
    accessors: dict[str, set[str]] = {}
    for q, f in r.fns.items():
        for a in f["accesses"]:
            if not a.get("construction"):
                accessors.setdefault(a["state"], set()).add(q)
    by_class: dict[str, list[str]] = {}
    for q, f in r.fns.items():
        by_class.setdefault(f.get("class") or "", []).append(q)
    creators: dict[str, set[str]] = {}
    for q, f in r.fns.items():
        if f.get("class") or not f.get("public"):
            continue
        for t in {g for c in f["calls"] for g in r.call_targets(c)}:
            if t.endswith(".constructor") and t.rsplit(".", 1)[0] in r.classes:
                creators.setdefault(t.rsplit(".", 1)[0], set()).add(q)
    out = {}
    for cls in sorted(r.classes):
        c = r.classes[cls]
        if not c.get("public"):
            continue
        if sc and unused(cls, sc):
            continue                              # the deployment never uses it
        entries = sorted(q for q in by_class.get(cls, []) if r.fns[q].get("public")
                         and r.fns[q].get("kind") == "method")
        entries += sorted(creators.get(cls, ()))
        if not entries:
            continue
        reach = _walk(r, entries)
        classes = {cls} | {r.fns[q]["class"] for q in reach if r.fns[q].get("class")}
        modules = {(r.fns[q].get("module") or "(default)") for q in reach}
        if sc:
            classes = {k for k in classes if not unused(k, sc)}
            modules = {m for m in modules if not unused(m, sc)}
        close = sorted({q for q in entries if _CLOSE.search(q.rsplit(".", 1)[-1])})
        out[cls] = {"classes": classes, "modules": modules, "close_methods": close, "exported": True,
                    "file": c["file"], "entries": entries,
                    "user_reach": (lambda es=tuple(entries), cs=frozenset(creators.get(cls, ())):
                                   _user_reach(r, es, cs)),
                    "accessors": (lambda st: sorted(accessors.get(st, ())))}
    return out
