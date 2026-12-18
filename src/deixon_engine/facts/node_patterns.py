"""Node dispatcher propose-patterns over listener/destroy rows.

Three patterns for event-loop dispatcher shapes (E9); each names the catalogue property
it threatens explicitly, and a hit is a place to look, not a bug:

- ``listener-removed-unevenly``: one (file, receiver-text, event) group with two or more
  distinct registered handlers where at least one is removed somewhere and at least one
  is never removed — the leftover still fires after the sever path runs (double or late
  cleanup). ``removeAllListeners(event)`` clears its group; removals with no event or no
  handler name silence their group rather than guess.
- ``sibling-teardown-sharing``: one emitter-text with two or more event callbacks sharing
  one teardown callee (release/close/destroy/complete/finalize/abort as name components)
  — a sibling may finalize while another still uses the shared state. The sharing key is
  identity-inclusive (resolved target, else receiver+method text), so fan-out cleanup
  through distinct callees stays silent.
- ``destroy-then-redrive``: a ``.destroy(...)`` with no callback argument followed later
  in one function by a redrive call (resume/connect/dispatch/drain/retry/redrive) — the
  redriven work may proceed on a dying context. Unresolvable references read as data, so
  a callback passed as an unresolvable name still fires (documented approximation).

Recall ceilings worth one sentence each: registrations with unresolvable handlers never
join any group (resolve-or-silent); receivers match by raw text, so two bindings spelled
alike share a group and the evidence names lines for the screen; a method call on a
parameter or local receiver resolves "unresolved" and is counted, never rowed, so the
method-form redrives and teardowns above are missed on such receivers; and a non-literal
event name forms no event row at all (a variable; a template literal forms a row whose
event is unknown, which can never join a removal group).
"""

from __future__ import annotations

import fnmatch

from ..index.patterns import Pattern

KINDS = ("listener-removed-unevenly", "sibling-teardown-sharing", "destroy-then-redrive",
         "reentrant-protocol-mutates-shared-resource")

_REENTRANT_METHODS = {"next", "reset", "restart", "reopen", "start", "stop",
                      "symbol:iterator", "symbol:asyncIterator"}
_REENTRANT_FLAGS = {"active", "running", "started", "open", "busy", "iterating", "live"}


def _reentrant_flag(state: str) -> bool:
    return (state or "").rsplit(".", 1)[-1] in _REENTRANT_FLAGS

_TEARDOWN = ("release", "close", "destroy", "complete", "finalize", "abort")
_REDRIVE = ("resum*", "connect", "dispatch", "drain", "retry", "redrive")


def _words(name: str) -> list[str]:
    """Camel/snake/dot components of a name, lowercased (``releaseRequestStream`` →
    release, request, stream)."""
    out, cur = [], ""
    for ch in (name or "").replace("_", " ").replace(".", " "):
        if ch == " ":
            if cur:
                out.append(cur)
                cur = ""
        elif ch.isupper() and cur and not cur[-1].isupper():
            out.append(cur)
            cur = ch.lower()
        else:
            cur += ch.lower()
    if cur:
        out.append(cur)
    return out


def _matches(name: str, vocab: tuple) -> bool:
    return any(fnmatch.fnmatchcase(w, v) for w in _words(name) for v in vocab)


def _is_new(call: dict) -> bool:
    return (call.get("text") or "").lstrip().startswith("new ")


def uneven_removals(raw: dict) -> list[Pattern]:
    """One pattern per (file, receiver, event) group with a removed and a leftover handler."""
    regs: dict[tuple, set[str]] = {}
    for d in raw.get("deferred", []):
        if d.get("kind") != "event" or not d.get("event") or not d.get("callback"):
            continue
        regs.setdefault((d.get("file", ""), d.get("recv", ""), d["event"]), set()).add(d["callback"])
    removed: dict[tuple, set[str]] = {}
    cleared: set[tuple] = set()
    unattributed: set[tuple] = set()
    first_removal: dict[tuple, dict] = {}
    for r in raw.get("removals", []):
        key = (r.get("file", ""), r.get("recv", ""), r.get("event") or "")
        if not r.get("event"):
            if r.get("method") == "removeAllListeners":
                for gkey in regs:
                    if gkey[:2] == key[:2]:
                        cleared.add(gkey)
            continue
        if r.get("method") == "removeAllListeners":
            cleared.add(key)
            continue
        if not r.get("handler"):
            unattributed.add(key)
            continue
        removed.setdefault(key, set()).add(r["handler"])
        prev = first_removal.get(key)
        if prev is None or r.get("line", 0) < prev.get("line", 0):
            first_removal[key] = r
    out = []
    for key in sorted(regs):
        handlers = regs[key]
        if len(handlers) < 2 or key in cleared or key in unattributed:
            continue
        gone = removed.get(key, set())
        left = sorted(handlers - gone)
        if not gone or not left:
            continue
        row = first_removal[key]
        fn = row.get("scheduler", "")
        out.append(Pattern(
            "listener-removed-unevenly", fn, row.get("file", ""), row.get("line", 0), "",
            "exactly-once",
            f"`{key[1]}`'s `{key[2]}` handlers split: {', '.join(sorted(gone))} removed "
            f"(line {row.get('line', 0)}), {', '.join(left)} never removed — if still attached, "
            f"the leftover fires after this sever path runs (double or late cleanup)"))
    return out


def _callee_key(call: dict) -> tuple | None:
    """A teardown call's identity-inclusive key: resolved target, else receiver+method text."""
    targets = [t for t in call.get("targets", []) if t]
    if targets:
        return ("target", sorted(targets)[0])
    method, recv = call.get("method") or "", call.get("recv") or ""
    if not method or method.startswith("<arg:"):
        return None
    return ("text", recv, method)


def shared_teardowns(raw: dict) -> list[Pattern]:
    """One pattern per emitter group whose callbacks share one teardown callee."""
    fns = {f["q"]: f for f in raw.get("functions", [])}
    by_recv: dict[tuple, set[str]] = {}
    for d in raw.get("deferred", []):
        if d.get("kind") != "event" or not d.get("callback"):
            continue
        by_recv.setdefault((d.get("file", ""), d.get("recv", "")), set()).add(d["callback"])
    out = []
    for key in sorted(by_recv):
        cbs = sorted(by_recv[key])
        if len(cbs) < 2:
            continue
        uses: dict[tuple, set[str]] = {}
        for cb in cbs:
            fn = fns.get(cb)
            if not fn:
                continue
            for c in fn.get("calls", []):
                if _is_new(c) or not _matches(c.get("method") or "", _TEARDOWN):
                    continue
                k = _callee_key(c)
                if k is not None:
                    uses.setdefault(k, set()).add(cb)
        for k in sorted(uses, key=str):
            sharers = sorted(uses[k])
            if len(sharers) < 2:
                continue
            first = sharers[0]
            line = next((d.get("line", 0) for d in raw.get("deferred", [])
                         if d.get("kind") == "event" and d.get("callback") == first
                         and (d.get("file", ""), d.get("recv", "")) == key), 0)
            who = ", ".join(s.rsplit(".", 1)[-1] for s in sharers)
            callee = k[1].rsplit(".", 1)[-1] if k[0] == "target" else f"{k[1]}.{k[2]}"
            out.append(Pattern(
                "sibling-teardown-sharing", first, key[0], line, "",
                "lost update",
                f"{len(sharers)} `{key[1]}` event callbacks ({who}) share teardown callee "
                f"`{callee}`: a sibling may finalize while another still uses the shared state "
                f"(may be idempotent — check the teardown body)",
                functions=tuple(sharers[1:])))
    return out


def destroy_redrives(raw: dict) -> list[Pattern]:
    """One pattern per function that redrives after a callback-less destroy."""
    fns = {f["q"]: f for f in raw.get("functions", [])}
    by_fn: dict[str, list[dict]] = {}
    for r in raw.get("destroys", []):
        if not r.get("has_callback"):
            by_fn.setdefault(r.get("scheduler", ""), []).append(r)
    out = []
    for q in sorted(by_fn):
        fn = fns.get(q)
        if not fn:
            continue
        first_destroy = min(r.get("line", 0) for r in by_fn[q])
        redrive = None
        for c in sorted(fn.get("calls", []), key=lambda c: c.get("line", 0)):
            if c.get("line", 0) <= first_destroy or _is_new(c):
                continue
            if (c.get("method") or "").startswith("<arg:"):
                continue                            # registrations, not redrives
            if _matches(c.get("method") or "", _REDRIVE):
                redrive = c
                break
        if redrive is None:
            continue
        out.append(Pattern(
            "destroy-then-redrive", q, fn.get("file", ""), redrive.get("line", 0), "",
            "lost update",
            f"`{q.rsplit('.', 1)[-1]}` destroys with no callback argument (line {first_destroy}) "
            f"then redrives (`{redrive.get('method')}`, line {redrive.get('line', 0)}): the redriven "
            f"work may proceed on a dying context unless the destroy completes synchronously"))
    return out


def reentrant_protocols(raw: dict) -> list[Pattern]:
    """A protocol/lifecycle method (``next``/``reset``/``restart``/``reopen``/``start``/``stop``, and the
    well-known ``[Symbol.iterator]``/``[Symbol.asyncIterator]`` methods) that writes shared field state with no
    active-flag read before the write: a second call while an instance is active re-enters and resets or
    duplicates the resource. A hit is a place to look, not a bug.

    Guard-heuristic ceiling (disclosed): the extractor records accesses, not branch shape, so *any* read of an
    active-flag-named state before the first write is treated as guarded — a method that reads the flag only to
    log it and then resets shared state is not flagged (a missed-bug ceiling, never a false confirmed). The
    Python adapter requires ``if <flag>: raise/return``; Node cannot, and says so here."""
    out = []
    for f in raw.get("functions", []):
        name = f["q"].rsplit(".", 1)[-1]
        if name not in _REENTRANT_METHODS:
            continue
        writes = [a for a in f.get("accesses", []) if a.get("rw") == "write" and not a.get("construction")]
        if not writes:
            continue
        first = min(a["line"] for a in writes)
        reads = [a for a in f.get("accesses", []) if a.get("rw") == "read"
                 and _reentrant_flag(a.get("state") or "") and a.get("line", 0) < first]
        if reads:
            continue                                    # guarded: reads an active flag before the write
        w = writes[0]
        out.append(Pattern("reentrant-protocol-mutates-shared-resource", f["q"], f.get("file", ""), w["line"],
                           w.get("state") or "", "exactly-once",
                           f"`{f['q']}` is a reentrant protocol method that resets shared state "
                           f"(`{w['state']}` at line {w['line']}) with no active-flag read before it: a "
                           f"second call while an instance is active re-enters and resets or duplicates "
                           f"the resource."))
    return out


def node_patterns(raw: dict, root=None, built=None) -> list[Pattern]:
    """Every Node dispatcher bug pattern of the tree (``raw``: the extractor's document)."""
    return sorted(uneven_removals(raw) + shared_teardowns(raw) + destroy_redrives(raw)
                  + reentrant_protocols(raw),
                  key=lambda p: (p.file, p.line, p.kind, p.function, p.state, p.evidence))
