"""Go bug-pattern detectors over channel rows and sync calls.

Channel identity resolves an op's value to its channel: same-function
alloc match first, then parameter anchoring (a param's channel, traced
one call-site hop to the caller's value when it names exactly one
alloc), then field anchoring (a struct field's channel, field-level:
all instances share it). Anything else stays unresolved, never guessed
(same-function syntax alone resolves only a small share of channel ops).

Detectors (each names the catalogue property it threatens; a hit is a
place to look, not a bug):
- ``double-close``: two closes of one identity in one function (panics). A ``defer``red
  close counts: it runs too.
- ``send-on-closed``: a close that runs at its line, textually before a send of one
  identity in one function (conservative: may fire across exclusive branches;
  control flow would refine it). A ``defer``red close runs at the function's return,
  after every send in the body, so it is not one of these.
- ``waitgroup-add-after-go``: a ``go`` statement textually before an
  ``Add`` with no ``Wait`` between (the classic missed-wait race).
  Same-function Add/Done counts are NOT compared: Add-in-parent with
  Done-in-child is the normal fan-out, and counting would flood it.
- ``once-reentrant``: an ``Once.Do`` whose literal body calls ``Do``
  again (deadlocks).
"""

from __future__ import annotations

from ..index.patterns import Pattern

KINDS = ("double-close", "send-on-closed", "waitgroup-add-after-go", "once-reentrant",
         "reentrant-protocol-mutates-shared-resource")
_REENTRANT_METHODS = {"Next", "Reset", "Close", "Start", "Stop", "Restart", "Reopen"}
_REENTRANT_FLAGS = {"active", "running", "started", "open", "busy", "iterating", "live"}


def _reentrant_flag(state: str) -> bool:
    return (state or "").rsplit(".", 1)[-1] in _REENTRANT_FLAGS


def _root(value: str) -> str:
    return (value or "?").split(".")[0].split("[")[0].split("(")[0] or "?"


def _is_param(fn: dict, name: str) -> bool:
    return name in (fn.get("params") or [])


def _is_recv(fn: dict, name: str) -> bool:
    return bool(name) and name == (fn.get("recv") or "")


def channel_identity(raw: dict) -> dict[tuple[str, int, str], str | None]:
    """(function, line, kind) of each channel op -> its identity key, or None when unresolved.

    Keys: ``alloc:<function>:<name>:<line>`` (same-function alloc, unique),
    ``param:<function>:<name>`` (a parameter's channel; hopped one call site
    to the caller's value when that names exactly one alloc), and
    ``field:<recv>.<name>`` / ``field:<text>`` (struct-field channels,
    field-level). Package-level channel vars anchor as ``alloc`` when a
    same-name alloc exists, else by their qualified state.
    """
    fns = {f["q"]: f for f in raw.get("functions", [])}
    allocs: dict[tuple[str, str], list] = {}
    for a in raw.get("channels", {}).get("allocs", []):
        if a.get("name") not in (None, "", "?"):
            allocs.setdefault((a["function"], a["name"]), []).append(a)
    # project call sites per target: (caller q, argtexts)
    calls: dict[str, list] = {}
    for f in raw.get("functions", []):
        for c in f.get("calls", []):
            for t in c.get("targets", []) or []:
                calls.setdefault(t, []).append((f["q"], c.get("argtexts") or []))
    out = {}
    for o in raw.get("channels", {}).get("ops", []):
        root = _root(o.get("value", "?"))
        key = (o["function"], o.get("line", 0), o.get("kind", "?"))
        scopes = [o["function"]]
        if "$func@" in o["function"]:      # a literal captures its enclosing scope
            scopes.append(o["function"].split("$func@", 1)[0])
        own = [a for s in scopes for a in allocs.get((s, root), [])]
        if len(own) == 1:
            a = own[0]
            out[key] = f"alloc:{a['function']}:{a['name']}:{a['line']}"
        elif root and any(_is_param(fns.get(s, {}), root) for s in scopes):
            out[key] = _hop_param(fns, allocs, calls, o["function"], root)
        elif "." in (o.get("value") or ""):
            out[key] = f"field:{o['value']}"
        else:
            out[key] = None
    return out


def _hop_param(fns, allocs, calls, q: str, param: str) -> str:
    """A parameter's identity: the caller's value when every project call
    site passes the same root naming exactly one alloc there, else the
    anchored ``param:`` key (shared by all callers: sound for pairing ops
    within this function, never resolved across functions)."""
    fn = fns.get(q, {})
    try:
        idx = list(fn.get("params") or []).index(param)
    except ValueError:
        return f"param:{q}:{param}"
    sites = calls.get(q, [])
    if not sites:
        return f"param:{q}:{param}"
    roots = set()
    for caller, argtexts in sites:
        if idx < len(argtexts):
            roots.add(_root(argtexts[idx]))
    if len(roots) == 1:
        root = next(iter(roots))
        callers = {s for s, _ in sites}
        cands = [a for als in allocs.values() for a in als
                 if a["function"] in callers and a["name"] == root]
        if len(cands) == 1:
            a = cands[0]
            return f"alloc:{a['function']}:{a['name']}:{a['line']}"
    return f"param:{q}:{param}"


def _file_of(raw: dict, q: str) -> tuple[str, int]:
    fns = {f["q"]: f for f in raw.get("functions", [])}
    f = fns.get(q, {})
    return f.get("file", ""), f.get("start", 0)


def double_closes(raw: dict) -> list[Pattern]:
    ident = channel_identity(raw)
    by_key: dict[str, list] = {}
    for o in raw.get("channels", {}).get("ops", []):
        if o.get("kind") != "close":
            continue
        key = ident.get((o["function"], o.get("line", 0), "close"))
        if key:
            by_key.setdefault(f"{o['function']}\0{key}", []).append(o)
    out = []
    for func_key, ops in sorted(by_key.items()):
        if len(ops) < 2:
            continue
        ops = sorted(ops, key=lambda o: o["line"])
        file, _ = _file_of(raw, ops[0]["function"])
        lines = ", ".join(f"line {o['line']}" for o in ops)
        out.append(Pattern("double-close", ops[0]["function"], file, ops[1]["line"],
                           ops[0]["value"], "panic freedom",
                           f"close called {len(ops)} times on one channel ({lines}): the second close panics"))
    return out


def sends_on_closed(raw: dict) -> list[Pattern]:
    """A close that runs at its own line before a send of one identity in one function.

    A ``defer``red close runs at the function's return, after every send written in the body, so it is not a
    close *before* anything in that body and is left out of the "closes" list (the extractor marks it). A
    deferred close is still a close for ``double-close``: both it and an immediate one run."""
    ident = channel_identity(raw)
    by_key: dict[str, list] = {}
    for o in raw.get("channels", {}).get("ops", []):
        if o.get("kind") not in ("close", "send"):
            continue
        key = ident.get((o["function"], o.get("line", 0), o.get("kind")))
        if key:
            by_key.setdefault(f"{o['function']}\0{key}", []).append(o)
    out = []
    for func_key, ops in sorted(by_key.items()):
        closes = sorted(o["line"] for o in ops if o["kind"] == "close" and not o.get("defer"))
        sends = sorted(o["line"] for o in ops if o["kind"] == "send")
        if not closes or not any(s > closes[0] for s in sends):
            continue
        file, _ = _file_of(raw, ops[0]["function"])
        out.append(Pattern("send-on-closed", ops[0]["function"], file, min(s for s in sends if s > closes[0]),
                           ops[0]["value"], "panic freedom",
                           f"send after close (line {closes[0]}) on one channel in one function: it panics unless "
                           "the two are on exclusive branches (no control flow in v0: check the branches)"))
    return out


def _is_waitgroup_call(c: dict) -> bool:
    return (c.get("rtype") or "").split(".")[-1] == "WaitGroup" or \
        (c.get("method") in ("Add", "Done", "Wait") and not c.get("rtype"))


def waitgroup_add_after_go(raw: dict, root=None) -> list[Pattern]:
    fns = {f["q"]: f for f in raw.get("functions", [])}
    starts: dict[str, list[int]] = {}
    for s in raw.get("starts", []):
        if s.get("kind") == "thread":
            starts.setdefault(s.get("function", ""), []).append(s.get("line", 0))
    out = []
    for q, f in sorted(fns.items()):
        adds = sorted(c["line"] for c in f.get("calls", [])
                      if c.get("method") == "Add" and _is_waitgroup_call(c))
        waits = sorted(c["line"] for c in f.get("calls", [])
                       if c.get("method") == "Wait" and _is_waitgroup_call(c))
        for g in sorted(starts.get(q, [])):
            late = [a for a in adds if a > g and not any(g < w < a for w in waits)]
            if late:
                out.append(Pattern("waitgroup-add-after-go", q, f.get("file", ""), late[0], "",
                                   "eventual progress",
                                   f"go statement (line {g}) before Add (line {late[0]}) with no Wait between: "
                                   "Wait may return before the counter rises"))
                break
    return out


def once_reentrant(raw: dict) -> list[Pattern]:
    fns = {f["q"]: f for f in raw.get("functions", [])}
    out = []
    for q, f in sorted(fns.items()):
        if "$func@" in q or f.get("kind") == "lambda":
            continue
        for c in f.get("calls", []):
            if c.get("method") != "Do" or (c.get("rtype") or "").split(".")[-1] != "Once":
                continue
            for lq, lf in fns.items():
                if lq.startswith(q + "$func@") and lf.get("start") == c.get("line") and any(
                        d.get("method") == "Do" and (d.get("rtype") or "").split(".")[-1] == "Once"
                        for d in lf.get("calls", [])):
                    out.append(Pattern("once-reentrant", q, f.get("file", ""), c.get("line", 0), "",
                                       "deadlock freedom",
                                       "Once.Do whose literal calls Once.Do again: the inner call blocks forever"))
                    break
    return out


def reentrant_protocols(raw: dict) -> list[Pattern]:
    """A protocol/lifecycle method (``Next``/``Reset``/``Close``/``Start``/``Stop``/...) that writes
    shared struct-field state with no active-flag read before the write: a second call while an
    instance is active re-enters and resets or duplicates the resource. A hit is a place to look, not
    a bug.

    Guard-heuristic ceiling (disclosed): the extractor records accesses, not branch shape, so *any* read of an
    active-flag-named state before the first write is treated as guarded — a method that reads the flag only to
    log it and then resets shared state is not flagged (a missed-bug ceiling, never a false confirmed). The
    Python adapter requires ``if <flag>: raise/return``; Go cannot, and says so here."""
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


def go_patterns(raw: dict, root=None, built=None) -> list[Pattern]:
    """Every Go bug pattern of the tree (``raw``: the extractor's document)."""
    return sorted(double_closes(raw) + sends_on_closed(raw) + waitgroup_add_after_go(raw)
                  + once_reentrant(raw) + reentrant_protocols(raw),
                  key=lambda p: (p.file, p.line, p.kind, p.function, p.state, p.evidence))
