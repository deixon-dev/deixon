"""The pattern track on Java. Python's lock-order cycle (``index/patterns.py``) read from the Java facts, and the
Java-only detectors below.

- **lock-order-cycle** (deadlock freedom). An edge A -> B when lock B is taken while A is held, A's range known (a
  ``synchronized`` block or method, or a ``lock()`` the extractor paired with its ``unlock()``): B taken in the same
  function inside A's range, or by a project call made inside it, anywhere in that call's region. A ``tryLock``
  makes no edge (a thread that fails gives up rather than waits); a self-edge is not one. Each simple cycle of two
  to ``MAX_CYCLE`` locks is one finding.
- **split-critical-section** (lost update). In one function, a
  read of field F while lock L is held inside one acquisition of L, and a later write of F while L is held inside a
  later, separate acquisition (it starts after the first ends). The check and the act are each locked, but not
  together. Construction accesses are left out; value dependence is not required (an over-approximation).
- **partial-update-on-throw** (lost update). In one function,
  inside one acquisition of lock L with a known span: a write at line a, a throw point T (a ``throw``, or a project
  call to a function that can throw: it declares ``throws``, throws, or calls one that can, to a fixpoint) with
  a < T <= b, and a later write at line b, both holding L. A throw at T releases L with the update half done. A
  ``try`` covering T whose handler writes the first field (restored), or that catches and ends before b (absorbed),
  clears it. Control flow and library calls are not read (an over-approximation, and a blind spot).
- **dynamic-lock-order** (deadlock freedom). In one function, a
  lock taken inside another's span, on two different objects of one declared type that the caller chooses
  (``synchronized`` on ``this``, a local or a parameter, or ``lock()`` on a lock field reached through one), not
  both ``this``. Two calls with the objects swapped deadlock. Not when the function also nests them the other way
  round (an identity-ordered fix) or a guard before the outer lock names both.
- **argument-reread** (lost update). In one file, two or more
  calls (distinct function or line) of one snapshot reader (``SNAPSHOT``: a JDK reader whose result another thread
  may change between calls, e.g. ``Throwable.getStackTrace``) with no arguments, on a parameter of one name. The code
  measures the argument's state once and reads it again, and another thread holding the argument can change it in
  between (renderers that print a throwable's stack trace twice, for instance).
  The state named is the argument's (``java.lang.Throwable.stackTrace``),
  not the method's locals. One parameter name across functions is taken as one argument (an over-approximation).
- **stale-install** (lost update). In one
  function, a ``peek()``/``element()`` on a concurrent-queue type followed by an ``Atomic*.compareAndSet``,
  with a queue ``remove()`` in the same file (the completion half) and no done-state recheck
  (``isDone``/``isComplete``/``isCancelled``/``isCompleted``) after the CAS. A concurrent completion can
  remove the peeked value between the peek and the install, so a stale already-done value is installed and
  re-sent. No dataflow: the peeked value need not be the CAS argument. Located at the CAS;
  the state is the CAS receiver when it is a field.
- **arithmetic-retry** (lost update). In one
  function, a ``Math.min``/``Math.max`` call and a write to a retry-deadline field (a name ending in
  ``availableAt``/``retryAt``/``nextRetry``/``nextAttempt``/``backoffUntil``/``rescheduleAt``/``visibleAt``,
  underscores ignored; ``unavailable*`` excluded): a computed retry time. Skipped when the function
  also calls a random API (jittered: workers do not march in lockstep) and for constructor writes.
  No dataflow: the capped value need not reach the field. Located at the write; the state is the field.
- **wait-cycle** (deadlock freedom). Two wait edges that
  close a loop. A guarded edge: an untimed ``wait()`` inside a ``while`` loop (the test names the guard field),
  with the guard's write and a ``notify``/``notifyAll`` in the same class; a ``wait`` with no guard+notify triple
  makes no edge. A join edge: an untimed blocking call (``join``/``get``/``await``/``take``/..., by receiver type
  or by name on an unresolved receiver), or a no-arg lifecycle call (``close``/``stop``/``shutdown``) into an
  external library — never the JDK or project internals — taken to block inside it (a stated assumption).
  Timed waits make no edge; an early exit for
  non-owners (``!= currentThread``) makes the wait owner-only and no edge. The pair closes when (i) one caller P
  (nearest first: fewest hops to the join and the completion; constructors never qualify) reaches the join
  through an earlier call than the completion in one method body — merged overloads share a function, and an
  order spanning two overloads never executes (if the join blocks, the completion never runs), and (ii) a
  separate public entry E with no in-repo callers, from another top-level module, whose class extends a
  library type (a lib plugin point the library dispatches to), reaches the waiter and is not reached from P
  (the awaited party's entry, a stated assumption the screen judges: nearest qualifying entry first).
  Same-thread and same-module sequencing fail (ii) and make no pattern: only
  cross-module cycles are covered (the instance class).
  Guard writes in constructors are initialization, not completion. A call fanning past ``MAX_DISPATCH`` targets
  outside any loop is megamorphic dispatch, not a path; loop-enclosed fan-out (stopping every service) is real.
  Guarded edges pair with assumption joins (external lifecycle blocks, the instance class) and with typed
  joins (``future.get()``, ``latch.await()``), which need party-order linkage (E reaches both the waiter and the
  party's completing action on the same object, in that order). P is excluded when its join is exception
  cleanup. Cycles mixing locks and waits are not built (none was ever found); pure lock cycles are
  untouched. A typed join
  pairs only with a family-matched completing call on the same known object (a field receiver, or ``this``
  within one class; locals, parameters and unknown receivers make no pair; ``Thread.join`` has no completing
  call and makes no edge), and E must reach the waiter before the completing action (party order: the parked
  thread never runs the completion, so the join never releases). The join side is normal-flow only: a
  blocking call inside its holder's own ``catch`` handler makes no edge, and P-side reachability into the
  join never crosses a ``catch`` (exception cleanup is not the running path) — ``finally`` calls stay, they
  run on normal flow. The completion named must be in normal-flow reach of y for the same reason (a completion
  y never runs normally either mislabels y's operative completion or hangs with or without the join); E's
  waiter side keeps full reach (a park happens on whichever flow reaches it).
  Normal reach is dispatch-clean transitively
  (a witness path crossing megamorphic fan-out outside loops is dispatch, not a path); the named
  completion is the one y reaches in fewest dispatch-clean normal hops (the operative completion); and a
  pair dies when P's join-hop already reaches a completer of the guard (done-before-block: done is set
  before any block, so no hang is possible — evaluated on the best witness).

  Deliberate divergence from ``index/patterns.py``: both tracks emit the shared ``Pattern`` type and
  share every downstream consumer, but the detectors differ on purpose. Python reports one shortest lock-order cycle
  per strongly connected component; this module enumerates simple cycles of two to ``MAX_CYCLE`` locks per least
  lock, capped at ``MAX_PER_START`` per start (a large tree's busiest start can have well over a hundred
  thousand). The evidence texts, the
  ``locks`` / ``pairs`` fields (Java-only; Python leaves them empty) and the per-kind detectors are calibrated per
  language. Unifying them changes measured output, so it needs a fresh calibration of what each detector
  finds, not a refactor.
"""
from __future__ import annotations

import bisect
import re
from collections import deque

from ..index.patterns import Pattern

MAX_CYCLE = 4
#: cycles kept per starting lock, shortest first. Five times the largest count seen on the reference trees (4), so
#: they come out unchanged, while a large tree's busiest start (well over a hundred thousand cycles) stays bounded.
MAX_PER_START = 20
_SIMPLE = re.compile(r"^[a-z_$][\w$]*$")
#: the pattern kinds only Java emits (Python's are ``index.patterns.KINDS``); the catalogue's signal vocabulary reads both
JAVA_KINDS = ("split-critical-section", "partial-update-on-throw", "dynamic-lock-order", "argument-reread",
              "wait-cycle", "stale-install", "arithmetic-retry", "reentrant-protocol-mutates-shared-resource")
#: JDK readers whose result another thread may change between two calls -> the state they read
SNAPSHOT = {("java.lang.Throwable", "getStackTrace"): "stackTrace", ("java.lang.Throwable", "getSuppressed"): "suppressed",
            ("java.lang.Thread", "getStackTrace"): "stackTrace", ("java.lang.Thread", "getState"): "state",
            ("java.util.Vector", "size"): "elements", ("java.util.Vector", "isEmpty"): "elements",
            ("java.util.Vector", "toArray"): "elements", ("java.util.Hashtable", "size"): "elements",
            ("java.util.Hashtable", "isEmpty"): "elements"}
_CONCURRENT_READS = ("size", "isEmpty", "toArray", "peek")
# reentrant-protocol-mutates-shared-resource: a protocol/lifecycle method that writes shared field
# state with no active-flag read before the write. A hit is a place to look, not a bug.
_REENTRANT_METHODS = {"iterator", "next", "reset", "restart", "reopen", "close", "start", "stop"}
_REENTRANT_FLAGS = {"active", "running", "started", "open", "busy", "iterating", "live"}


def _reentrant_flag(state: str) -> bool:
    return (state or "").rsplit(".", 1)[-1] in _REENTRANT_FLAGS


def _edges(q) -> dict[tuple[str, str], list[tuple[str, int, str]]]:
    """(A, B) -> the sites taking B under A: (function, line, how)."""
    out: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
    taken_by: dict[str, set[str]] = {}

    def blocking(f: str, a: dict) -> bool:
        return "tryLock(" not in q._line(q.r.fns[f]["file"], a["line"])

    def taken(t: str) -> set[str]:
        if t not in taken_by:
            taken_by[t] = {a["lock"] for g in q.region(t) for a in q.r.fns[g]["acquires"] if blocking(g, a)}
        return taken_by[t]
    for f, g in q.r.fns.items():
        for a in g["acquires"]:
            end = a.get("end") or 0
            if not end:
                continue
            for b in g["acquires"]:
                if a["line"] < b["line"] <= end and b["lock"] != a["lock"] and blocking(f, b):
                    out.setdefault((a["lock"], b["lock"]), []).append((f, b["line"], f"takes {b['lock']}"))
            for c in g["calls"]:
                if a["line"] <= c["line"] <= end and c.get("status") == "proj":
                    for t in q.r.call_targets(c):
                        for lk in sorted(taken(t)):
                            if lk != a["lock"]:
                                out.setdefault((a["lock"], lk), []).append((f, c["line"], f"calls {t}, which takes {lk}"))
    return out


def _rev_status(edges, a: str, b: str) -> tuple[str | None, int | None]:
    """Reverse-edge demonstration for the pair A->B: the first
    DIRECT same-function site taking A under B (function, line), or
    (None, None). Transitive `calls ... which takes` sites never
    demonstrate: the call-cone over-approximation that fabricates forward
    cycles would fabricate their reverses too."""
    for (f, ln, how) in (edges or {}).get((b, a), []):
        if (how or "").startswith("takes "):
            return (f, ln)
    return (None, None)


def _cycles(edges, cap: int = MAX_PER_START) -> tuple[list[tuple[str, ...]], set[str]]:
    """Kept simple cycles up to ``MAX_CYCLE`` locks, per starting (least) lock: lengths 2, 3, 4 in order, then
    lexicographic, keeping the first ``cap`` and stopping after one more decides truncation. Returns the kept
    cycles sorted (as before, so an untruncated graph returns exactly the old list) and the truncated starts."""
    nxt: dict[str, set[str]] = {}
    for a, b in edges:
        nxt.setdefault(a, set()).add(b)
    kept: list[tuple[str, ...]] = []
    truncated: set[str] = set()
    for s in sorted(nxt):
        found: list[tuple[str, ...]] = []

        def walk(path: list[str], length: int) -> bool:
            """Cycles of exactly ``length`` locks from ``s`` in lexicographic order; True when ``cap`` is passed."""
            for n in sorted(nxt.get(path[-1], ())):
                if len(found) > cap:
                    return True
                if n == s:
                    if len(path) == length:
                        found.append(tuple(path))
                        if len(found) > cap:
                            return True
                elif n not in path and n > s and len(path) < length:
                    if walk(path + [n], length):
                        return True
            return len(found) > cap

        for size in range(2, MAX_CYCLE + 1):      # a cycle is found from its least lock only, so once
            if walk([s], size):
                break
        if len(found) > cap:
            truncated.add(s)
            found = found[:cap]
        kept.extend(found)
    return sorted(kept), truncated


def lock_order_cycles(q) -> list[Pattern]:
    es = _edges(q)
    cycles, truncated = _cycles(es)
    last_kept = set()
    if truncated:                                # the last kept cycle per truncated start, in that start's order
        by_start: dict[str, list] = {}
        for cyc in cycles:
            by_start.setdefault(cyc[0], []).append(cyc)
        for s in truncated:
            own = sorted(by_start.get(s, []), key=lambda c: (len(c), c))
            if own:
                last_kept.add(own[-1])
    out = []
    for cyc in cycles:
        hops = [(cyc[i], cyc[(i + 1) % len(cyc)]) for i in range(len(cyc))]
        sites = [es[h][0] for h in hops]
        f, line, _ = sites[0]
        ev = "; ".join(f"{h[0]} then {h[1]} in {s[0]} (line {s[1]}: {s[2]})" for h, s in zip(hops, sites))
        text = f"locks taken in a cycle of {len(cyc)}: {ev}"
        if cyc in last_kept:
            text += f"; further cycles from {cyc[0]} omitted (kept the {MAX_PER_START} shortest)"
        pairs = tuple((h[0], h[1], *_rev_status(es, h[0], h[1])) for h in hops)
        out.append(Pattern("lock-order-cycle", f, q.r.fns[f]["file"], line, cyc[0], "deadlock freedom", text,
                           tuple(dict.fromkeys(s[0] for s in sites[1:] if s[0] != f)), tuple(cyc), pairs))
    return out


def split_sections(q) -> list[Pattern]:
    out = []
    for f, g in q.r.fns.items():
        sections = [(a["lock"], a["line"], a["end"]) for a in g["acquires"] if a.get("end")]
        if len(sections) < 2:
            continue

        def section(lock: str, line: int):
            inside = [s for s in sections if s[0] == lock and s[1] <= line <= s[2]]
            return min(inside, key=lambda s: s[2] - s[1]) if inside else None
        seen: set[tuple[str, str]] = set()
        for r in g["accesses"]:
            if r["rw"] != "read" or r.get("construction"):
                continue
            for lock in r["held"]:
                s1 = section(lock, r["line"])
                if s1 is None:
                    continue
                for w in g["accesses"]:
                    if w["rw"] != "write" or w["state"] != r["state"] or w.get("construction") or lock not in w["held"]:
                        continue
                    s2 = section(lock, w["line"])
                    if s2 is None or s2[1] <= s1[2] or (r["state"], lock) in seen:
                        continue
                    seen.add((r["state"], lock))
                    out.append(Pattern("split-critical-section", f, g["file"], w["line"], r["state"], "lost update",
                                       f"{r['state']} is read under {lock} at line {r['line']} (held lines "
                                       f"{s1[1]}-{s1[2]}) and written under {lock} again at line {w['line']} "
                                       f"(lines {s2[1]}-{s2[2]}): the lock is released between the check and the act"))
    return out


def partial_updates(q) -> list[Pattern]:
    """A write, a throw point, then another write, inside one acquisition of a lock (module docstring)."""
    fns = q.r.fns
    throwing = {f for f, g in fns.items() if g.get("throws") or g.get("throw_lines")}
    while True:                       # and every project function that calls one, to a fixpoint
        more = {f for f, g in fns.items() if f not in throwing
                and any(c["status"] == "proj" and set(c["targets"]) & throwing for c in g["calls"])}
        if not more:
            break
        throwing |= more
    out = []
    for f, g in fns.items():
        sections = [(a["lock"], a["line"], a["end"]) for a in g["acquires"] if a.get("end")]
        if not sections:
            continue
        points = [(t["line"], "throws") for t in g.get("throw_lines", [])]
        points += [(c["line"], f"calls {t}, which can throw") for c in g["calls"] if c["status"] == "proj"
                   for t in c["targets"] if t in throwing]
        writes = [a for a in g["accesses"] if a["rw"] == "write" and not a.get("construction")]
        seen: set[tuple] = set()
        for lock, s, e in sections:
            inside = sorted((w for w in writes if s <= w["line"] <= e and lock in w["held"]), key=lambda w: w["line"])
            for w1 in inside:
                for t, how in sorted(points):
                    if not w1["line"] < t <= e:
                        continue
                    later = [w2 for w2 in inside if w2["line"] >= t and w2["line"] > w1["line"]]
                    if not later or _handled(g, t, w1["state"], later[0]["line"], writes):
                        continue
                    k = (lock, s, w1["state"])
                    if k in seen:
                        continue
                    seen.add(k)
                    w2 = later[0]
                    out.append(Pattern("partial-update-on-throw", f, g["file"], t, w1["state"], "lost update",
                                       f"{w1['state']} is written under {lock} at line {w1['line']}, line {t} "
                                       f"{how}, and {w2['state']} is written at line {w2['line']}: a throw at line "
                                       f"{t} releases {lock} (lines {s}-{e}) with the update half done"))
    return out


def _handled(g: dict, t: int, state: str, b: int, writes: list) -> bool:
    """A ``try`` covering throw point ``t`` restores ``state`` in a handler, or catches and falls through to ``b``."""
    for tr in g.get("tries", []):
        spans = [(h["line"], h["end"]) for h in tr["catches"]] + (
            [tuple(tr["finally"])] if tr["finally"] else [])
        for hs, he in spans:
            if hs <= t <= he and any(w["state"] == state and hs <= w["line"] < t for w in writes):
                return True       # a throw in a handler, after the handler rewrote the field (restore, rethrow)
        if not tr["line"] <= t <= tr["end"]:
            continue
        if any(w["state"] == state and s <= w["line"] <= e for s, e in spans for w in writes):
            return True
        if tr["catches"] and tr["end"] < b:
            return True
    return False


def _caller_chosen(a: dict) -> bool:
    """A monitor on ``this`` or on a local or parameter (``synchronized (x)`` keys ``monitor:x``), or a lock field
    reached through a local or parameter (``x.lock.lock()``)."""
    return a["on"] == "this" or bool(a.get("local")) or (a["lock"] == "monitor:" + a["on"] and bool(_SIMPLE.match(a["on"])))


def dynamic_lock_order(q) -> list[Pattern]:
    """Nested monitors on two objects of one type that the caller chooses (module docstring)."""
    out = []
    for f, g in q.r.fns.items():
        mons = [a for a in g["acquires"] if a.get("on") is not None and a.get("type")]
        if len(mons) < 2:
            continue
        rows = (q.r.raw.get("guards") or {}).get(g["file"], [])
        for a in mons:
            for b in mons:
                if not a["line"] < b["line"] <= (a.get("end") or 0) or a["on"] == b["on"] or a["type"] != b["type"]:
                    continue
                if not (_caller_chosen(a) and _caller_chosen(b)) or a["on"] == b["on"] == "this":
                    continue
                if any(c["on"] == b["on"] and d["on"] == a["on"] and c["line"] < d["line"] <= (c.get("end") or 0)
                       for c in mons for d in mons):
                    continue                  # nested both ways: the function orders them (an identity test)
                names = {x["on"] for x in (a, b) if x["on"] != "this"}
                if any(g["start"] <= r["line"] < a["line"]
                       and all(re.search(r"\b" + re.escape(n) + r"\b", r["text"]) for n in names) for r in rows):
                    continue                  # an ordering test names both objects
                out.append(Pattern("dynamic-lock-order", f, g["file"], b["line"], a["type"], "deadlock freedom",
                                   f"{f} locks {a['on']} (line {a['line']}) and then {b['on']} (line {b['line']}), "
                                   f"two {a['type']} objects its caller chooses: one call with (x, y) and another "
                                   f"with (y, x) at once each hold one monitor and wait for the other"))
    return out


def _snapshot_state(c: dict) -> str | None:
    t, m = c.get("rtype") or "", c.get("method") or ""
    if (t, m) in SNAPSHOT:
        return f"{t}.{SNAPSHOT[(t, m)]}"
    return f"{t}.elements" if t.startswith("java.util.concurrent.") and m in _CONCURRENT_READS else None


def argument_rereads(q) -> list[Pattern]:
    sites: dict[tuple[str, str, str, str], list[tuple[str, int]]] = {}
    for f, g in q.r.fns.items():
        for c in g["calls"]:
            r = c.get("recv")
            if (c.get("status") != "ext" or not isinstance(r, dict) or not r.get("values")
                    or not all(v.startswith("param:") for v in r["values"])):
                continue
            state = _snapshot_state(c)
            if state and (c.get("text") or "").endswith(c["method"] + "()"):
                sites.setdefault((g["file"], c["rtype"], c["method"], r["local"].rsplit("#", 1)[-1]), []).append(
                    (f, c["line"]))
    out = []
    for (file, t, m, name), ss in sites.items():
        ss = sorted(set(ss), key=lambda s: (s[1], s[0]))
        if len(ss) < 2:
            continue
        (f, line), rest = ss[0], ss[1:]
        where = ", ".join(f"{g} (line {ln})" for g, ln in ss)
        out.append(Pattern("argument-reread", f, file, line, _snapshot_state({"rtype": t, "method": m}), "lost update",
                           f"{name}.{m}() is read at {where}: the argument {name} comes from the caller, and another "
                           f"thread holding it can change what {m} returns between the reads",
                           tuple(dict.fromkeys(g for g, _ in rest if g != f))))
    return out


_SI_PEEK = {"peek", "element"}
_SI_DONE = {"isDone", "isComplete", "isCancelled", "isCompleted"}
_SI_CAS = {"compareAndSet", "weakCompareAndSet"}
_SI_QUEUE_RT = ("java.util.concurrent.", "java.util.Queue", "java.util.Deque")


def _si_queue(rtype: str) -> bool:
    return rtype.startswith(_SI_QUEUE_RT) or rtype.endswith("Queue") or rtype.endswith("Deque")


def stale_installs(q) -> list[Pattern]:
    """A queue peek installed by CAS with no done-state recheck (module docstring)."""
    out = []
    removes: dict[str, list[tuple[str, int]]] = {}
    for f, g in q.r.fns.items():
        for c in g.get("calls", []):
            if (c.get("status") == "ext" and (c.get("method") or "") == "remove"
                    and (_si_queue(c.get("rtype") or "")
                         or (c.get("rtype") or "") == "java.util.Collection")):
                removes.setdefault(g.get("file", ""), []).append((f, c["line"]))
    for f, g in q.r.fns.items():
        peeks = [c for c in g.get("calls", [])
                 if c.get("status") == "ext" and (c.get("method") or "") in _SI_PEEK
                 and _si_queue(c.get("rtype") or "")]
        cass = sorted((c for c in g.get("calls", [])
                       if (c.get("method") or "") in _SI_CAS and "Atomic" in (c.get("rtype") or "")),
                      key=lambda c: c["line"])
        dones = [c["line"] for c in g.get("calls", []) if (c.get("method") or "") in _SI_DONE]
        half = sorted(removes.get(g.get("file", ""), ""))
        if not half:
            continue                                    # no completion half: nothing removes concurrently
        for p in peeks:
            c = next((c for c in cass if c["line"] > p["line"]), None)
            if c is None or any(d > c["line"] for d in dones):
                continue                                # installed never, or guarded after the CAS
            key = _recv_key(q, f, c)
            state = key[1][0] if key is not None and key[0] == "field" else ""
            h_fn, h_ln = half[0]
            out.append(Pattern("stale-install", f, g["file"], c["line"], state, "lost update",
                               f"{(p.get('text') or '').strip()[:80]} (line {p['line']}) peeks the queue head "
                               f"without removing it, and {(c.get('text') or '').strip()[:80]} (line {c['line']}) "
                               f"CAS-installs it; {h_fn} removes from the queue (line {h_ln}), so a concurrent "
                               f"completion can stale the peek — and nothing rechecks a done state after the "
                               f"CAS (a stale already-done value would be installed and re-sent)",
                               tuple(dict.fromkeys([h_fn] if h_fn != f else []))))
    return out


_LIFECYCLE = {"close", "stop", "shutdown"}
_NONOWNER_OUT = re.compile(r"if\s*\([^;{}]*(!=|!.*equals)\s*Thread\.currentThread|"
                           r"Thread\.currentThread\s*\(\s*\)\s*(!=|!.*equals)")
MAX_WAIT_PAIRS = 20              #: pairs kept per guarded wait (the per-start cycle cap, applied to the mixed graph)


#: field-name stems holding a computed retry time (deadline arithmetic): a write to one is the
#: schedule half of a retry. Matched case-insensitively, underscores ignored, at the name's end
#: after stripping one time-unit suffix (``availableAtMs``).
_RETRY_DEADLINES = ("availableat", "retryat", "nextretry", "nextattempt", "backoffuntil",
                    "rescheduleat", "visibleat")
_TIME_UNITS = ("millis", "micros", "nanos", "seconds", "ms", "sec")


def _deadline_write(state: str) -> bool:
    stem = (state.rsplit(".", 1)[-1] or "").lower().replace("_", "")
    for u in _TIME_UNITS:
        if stem.endswith(u):
            stem = stem[: -len(u)]
            break
    return stem.endswith(_RETRY_DEADLINES) and "unavailable" not in stem


_JITTER_CALLS = {"nextInt", "nextDouble", "nextLong", "nextBoolean", "nextGaussian",
                "nextFloat", "random"}


def arithmetic_retries(q) -> list[Pattern]:
    """A capped delay computed and written to a retry-deadline field (module docstring)."""
    out = []
    for f, g in q.r.fns.items():
        calls = g.get("calls", [])
        if any((c.get("method") or "") in _JITTER_CALLS for c in calls):
            continue                                # jittered: workers do not march in lockstep
        caps = [c for c in calls
                if (c.get("method") or "") in ("min", "max")
                and (c.get("text") or "").lstrip().startswith("Math.")]
        if not caps:
            continue
        for a in g.get("accesses", []):
            if a.get("rw") != "write" or a.get("construction"):
                continue
            if not _deadline_write(a.get("state") or ""):
                continue
            c = caps[0]
            out.append(Pattern(
                "arithmetic-retry", f, g["file"], a["line"], a["state"], "lost update",
                f"`{(c.get('text') or '').strip()[:60]}` (line {c['line']}) caps a delay that is written "
                f"to `{a['state']}` (line {a['line']}): a computed retry time with no jitter in sight — "
                f"workers that fail together retry together (livelock's remedy), and an uncapped path "
                f"beside it would retry forever (termination's).",
                tuple()))
    return out


def _guarded_waits(q) -> list[dict]:
    """Each untimed ``wait()`` in a ``while`` loop with its guard triple (field, write, notify)."""
    out = []
    by_class: dict[str, list[str]] = {}
    for name, g in q.r.fns.items():
        by_class.setdefault(g.get("class", ""), []).append(name)
    for name, g in q.r.fns.items():
        for c in g.get("calls", []):
            if (c.get("status") != "ext" or (c.get("method") or "") != "wait"
                    or not (c.get("text") or "").rstrip().endswith("wait()")):
                continue                                        # timed waits make no edge
            loop = q.loop_at(name, c["line"])
            if loop is None or loop.kind != "while":
                continue
            test = loop.text or ""
            states = sorted({a["state"] for a in g.get("accesses", []) if a.get("rw") == "read"
                             and a["state"].rsplit(".", 1)[-1] in test})
            mates = by_class.get(g.get("class", ""), [])
            notifies = sorted({(h, d["line"]) for h in mates for d in q.r.fns[h].get("calls", [])
                               if (d.get("method") or "") in ("notify", "notifyAll")})
            writes = sorted({(h, a["line"]) for h in mates for a in q.r.fns[h].get("accesses", [])
                             if a.get("rw") == "write" and a["state"] in states
                             and not a.get("construction", False) and a.get("via") != "construction"})
            if not (states and notifies and writes):
                continue                                        # no guard+notify triple, no edge
            span = "\n".join(q._line(g["file"], ln) for ln in range(g.get("start", 1), c["line"]))
            if _NONOWNER_OUT.search(span):
                continue                                        # owner-only wait: non-owners exit early
            out.append({"waiter": name, "file": g["file"], "line": c["line"], "test": test,
                        "states": states, "notifies": notifies,
                        "completers": sorted({h for h, _ in writes})})
    return out


def _project_roots(q) -> set[str]:
    roots = set()
    for g in q.r.fns.values():
        cls = g.get("class") or ""
        parts = cls.split(".")
        if len(parts) > 2:
            roots.add(".".join(parts[:2]))
    return roots


def _is_external(type_name: str, roots: set[str]) -> bool:
    return bool(type_name) and not type_name.startswith("java.") and not any(
        type_name == r or type_name.startswith(r + ".") for r in roots)


def _lib_anchored(q, cls: str, roots: set[str], seen: frozenset = frozenset()) -> bool:
    """Whether ``cls`` extends or implements a library type, transitively (a lib plugin point)."""
    if cls in seen:
        return False
    for b in (q.r.classes.get(cls) or {}).get("bases", []):
        if _is_external(b, roots) or _lib_anchored(q, b, roots, seen | {cls}):
            return True
    return False


def _recv_package(recv) -> str:
    if isinstance(recv, dict):
        m = re.search(r"([a-z][\w]*(?:\.[\w$]+)+)", str(recv.get("root") or ""))
        return m.group(1) if m else ""
    return ""


def _join_waits(q) -> list[dict]:
    """Each untimed blocking call, plus no-arg lifecycle calls into external libraries (an assumption)."""
    from ..queries import _argc, _blocking_call
    roots = _project_roots(q)
    out = []
    for name, g in q.r.fns.items():
        spans = _catch_spans(g)
        for c in g.get("calls", []):
            if c.get("status") not in ("ext", "unresolved") or not c.get("method"):
                continue
            if any(s <= c["line"] <= e for s, e in spans):
                continue                                # cleanup-only join, not the running path
            hit = _blocking_call(c)
            if hit is not None:
                out.append({"waiter": name, "file": g["file"], "line": c["line"],
                            "text": c.get("text") or "", "assumption": bool(hit)})
                continue                                        # timed forms never match: no edge
            m = c.get("method") or ""
            n = _argc(c.get("text", ""), m)
            if m in _LIFECYCLE and n == 0 and _external_call(q, name, c, roots):
                out.append({"waiter": name, "file": g["file"], "line": c["line"],   # into an external
                            "text": c.get("text") or "", "assumption": True})       # library (proven below)
    return out


def _external_call(q, fn: str, c: dict, roots: set[str]) -> bool:
    """A lifecycle call provably aimed outside the project: typed-external receiver, a ``super`` call whose
    class has an external (or unrecorded) base, or a receiver rooted in an external package."""
    rtype = c.get("rtype") or ""
    if rtype:
        return _is_external(rtype, roots)
    text = (c.get("text") or "").lstrip()
    if text.startswith("super."):
        bases = (q.r.classes.get(q.r.fns[fn].get("class") or "") or {}).get("bases", [])
        return not bases or any(_is_external(b, roots) for b in bases)
    return _is_external(_recv_package(c.get("recv")), roots)


#: a typed join's completing calls, by join method. ``Thread.join`` is absent on purpose (a thread
#: ends by running out its body, not by a call: no party, no edge); future-``join`` completes like a ``get``.
_COMPLETE_FAM = {"await": {"signal", "signalAll", "countDown"},
                 "awaitUninterruptibly": {"signal", "signalAll"},
                 "take": {"put", "offer", "add"}, "put": {"take"},
                 "acquire": {"release"}, "acquireUninterruptibly": {"release"},
                 "get": {"complete", "completeAsync", "completeExceptionally", "run"},
                 "join": {"complete", "completeAsync", "completeExceptionally", "run"},
                 "wait": {"notify", "notifyAll"},
                 "exchange": {"exchange"}, "park": {"unpark"}}
_FUTURE_SIMPLE = {"Future", "FutureTask", "CompletableFuture", "ForkJoinTask", "ScheduledFuture",
                  "RunnableFuture"}


def _recv_key(q, fn: str, c: dict):
    """The same-object key of a call's receiver: a field path, or ``this`` of one class. Locals, parameters
    and unknown receivers (``?``) make no key: the shared instance cannot be shown."""
    recv = c.get("recv")
    if isinstance(recv, str):
        if recv == "self":
            return ("self", q.r.fns[fn].get("class") or "")
        return None
    if isinstance(recv, list) and recv and all(isinstance(x, str) and x and x != "?" for x in recv):
        if recv == ["self"]:
            return ("self", q.r.fns[fn].get("class") or "")
        return ("field", tuple(sorted(recv)))
    return None


def _typed_pairs(q) -> list[dict]:
    """Typed joins with a family-matched completing call on the same known object (module docstring)."""
    from ..queries import _blocking_call
    fns = q.r.fns
    completes: dict = {}
    for name, g in fns.items():
        for c in g.get("calls", []):
            if c.get("status") not in ("ext", "unresolved") or not c.get("method"):
                continue
            key = _recv_key(q, name, c)
            if key is not None:
                completes.setdefault(key, []).append((name, c["line"], c.get("method")))
    out = []
    for j in _join_waits(q):
        if j["assumption"]:
            continue                                        # the assumption track owns assumption joins
        g = fns[j["waiter"]]
        c = next((c for c in g.get("calls", []) if c["line"] == j["line"] and _blocking_call(c) == ""), None)
        if c is None:
            continue
        m = c.get("method") or ""
        if m == "join" and (c.get("rtype") or "").rsplit(".", 1)[-1].split("<", 1)[0] not in _FUTURE_SIMPLE:
            continue                                        # Thread.join: the party is the thread's end
        key = _recv_key(q, j["waiter"], c)
        if key is None:
            continue
        fam = _COMPLETE_FAM.get(m, set())
        parties = sorted({(a, ln) for a, ln, cm in completes.get(key, [])
                          if cm in fam and (a, ln) != (j["waiter"], j["line"])})
        if not parties:
            continue                                        # unresolved party: named nowhere, paired never
        out.append({"waiter": j["waiter"], "file": j["file"], "line": j["line"], "text": j["text"],
                    "obj": key, "parties": parties, "typed": True})
    return out


def _reach(q) -> dict[str, set[str]]:
    return {f: set(q.region(f)) | {f} for f in q.r.fns}


def _catch_spans(g: dict) -> list[tuple[int, int]]:
    """Every ``catch``-handler span of ``g`` (``finally`` is normal flow: it always runs)."""
    return [(h["line"], h["end"]) for tr in g.get("tries", []) for h in tr.get("catches", [])]


def _reach_normal(q) -> dict[str, set[str]]:
    """Like ``_reach`` but never crossing a ``catch`` handler: exception cleanup is not the running path.
    Dispatch-clean transitively — a witness path is real only if every hop survives
    ``_path_targets`` (megamorphic fan-out outside loops is dispatch, not a path)."""
    spans = {f: _catch_spans(g) for f, g in q.r.fns.items()}

    def region(f: str) -> set[str]:
        seen, work = {f}, [f]
        while work:
            h = work.pop()
            g = q.r.fns.get(h)
            if g is None:
                continue
            csp = spans[h]
            for c in g.get("calls", []):
                if any(s <= c["line"] <= e for s, e in csp):
                    continue                                # cleanup only: the handler runs on throw
                for t in _path_targets(q, h, c):
                    if t not in seen:
                        seen.add(t)
                        work.append(t)
        return seen

    return {f: region(f) for f in q.r.fns}


def _clean_normal_succ(q, spans: dict[str, list], h: str) -> list[str]:
    """Dispatch-clean normal-flow call targets of ``h`` (shared by the operative-completion and
    done-before-block checks)."""
    g = q.r.fns.get(h)
    if g is None:
        return []
    csp = spans[h]
    out = []
    for c in g.get("calls", []):
        if any(s <= c["line"] <= e for s, e in csp):
            continue
        out.extend(_path_targets(q, h, c))
    return out


def _hops_clean(q, spans: dict[str, list], srcs, dst: str):
    """Fewest dispatch-clean normal hops from any of ``srcs`` to ``dst`` (None if unreachable)."""
    if dst in srcs:
        return 0
    seen, work = set(srcs), deque(srcs)
    depth = 0
    while work:
        depth += 1
        for _ in range(len(work)):
            for t in _clean_normal_succ(q, spans, work.popleft()):
                if t == dst:
                    return depth
                if t not in seen:
                    seen.add(t)
                    work.append(t)
    return None


def _hop_targets(q, p: str, line: int) -> list[str]:
    """Dispatch-clean targets of ``p``'s calls at ``line``."""
    g = q.r.fns.get(p)
    if g is None:
        return []
    return [t for c in g.get("calls", []) if c["line"] == line for t in _path_targets(q, p, c)]


#: a call resolving to more targets than this, outside any loop, is megamorphic dispatch, not a path
#: (CloseUtil.chain's straight-line ``close()`` fans to 17 implementations it never calls; ServiceLocator's
#: loop-enclosed ``s.stop()`` genuinely stops every service; the instance's hops resolve to 1)
MAX_DISPATCH = 8


def _path_targets(q, f: str, c: dict) -> list[str]:
    tg = q.r.call_targets(c)
    if len(tg) > MAX_DISPATCH and q.loop_at(f, c["line"]) is None:
        return []
    return [t for t in tg if t in q.r.fns]


def _callers(q) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f, g in q.r.fns.items():
        for c in g.get("calls", []):
            for t in _path_targets(q, f, c):
                out.setdefault(t, set()).add(f)
    return out


def _depths_to(callers: dict[str, set[str]], dst: str) -> dict[str, int]:
    """Shortest hops from every reacher to ``dst`` (BFS, sorted: deterministic)."""
    depth = {dst: 0}
    work: deque[str] = deque([dst])
    while work:
        node = work.popleft()
        for f in sorted(callers.get(node, ())):
            if f not in depth:
                depth[f] = depth[node] + 1
                work.append(f)
    return depth


def _obj_name(key) -> str:
    return "field " + key[1][0] if key[0] == "field" else f"this of {key[1] or '?'}"


#: the extractor merges overloads into one function, so P/E order must stay inside one
#: method body. A declaration line: optional annotations, modifiers, an optional return type, a name, a
#: parameter list with no braces, optional throws, an opening brace. Control keywords never match (the name
#: group excludes them); anonymous classes (``new X() {``) are deliberately not boundaries (the close is
#: unknown: keep the pair); multi-line ``) {`` without ``throws`` is not matched (try-with-resources).
_DECL = re.compile(
    r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*"
    r"(?:(?:public|protected|private|static|final|synchronized|transient|volatile|native|strictfp|default)\s+)*"
    r"(?:[\w$<>\[\]., ?&|]+\s+)?(\w[\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[\w$., ]+)?\{\s*(?://.*)?$")
_DECL_KW = {"if", "for", "while", "catch", "switch", "synchronized", "do", "else", "try", "new", "return",
            "assert", "throw", "case", "class", "interface", "enum", "record"}
_THROWS_CONT = re.compile(r"^\s*\)\s*throws\s+[\w$., ]+\{\s*(?://.*)?$")


def _is_decl(line: str) -> bool:
    s = line.strip()
    if s.startswith("new ") or s.startswith("new\t"):
        return False
    if _THROWS_CONT.match(line):
        return True
    m = _DECL.match(line)
    return bool(m) and m.group(1) not in _DECL_KW


def _same_body(q, file: str, x: int, y: int, cache: dict) -> bool:
    """No method-declaration line strictly between ``x`` and ``y`` (one body, one invocation)."""
    if file not in cache:
        q._line(file, 1)
        cache[file] = [i for i, ln in enumerate(q._sources.get(file, []), 1) if _is_decl(ln)]
    decls = cache[file]
    i = bisect.bisect_right(decls, x)
    return not (i < len(decls) and decls[i] < y)


def wait_cycles(q) -> list[Pattern]:
    """Two wait edges that close a loop (module docstring, ``wait-cycle``)."""
    edges = sorted(_guarded_waits(q), key=lambda e: (e["file"], e["line"]))
    if not edges:
        return []                                     # no waiter, no cycle: skip the pairing work
    reach = _reach(q)
    reach_n = _reach_normal(q)          # the join side never crosses a catch handler
    fns = q.r.fns
    cspans = {f: _catch_spans(g) for f, g in fns.items()}  # the completion checks share these edges
    hops_memo: dict[tuple, object] = {}
    callers = _callers(q)
    roots = _project_roots(q)
    public = {f for f, g in fns.items() if g.get("public")}
    first_hop: dict[str, list[tuple[int, set[str], set[str]]]] = {}
    for p, g in fns.items():
        hops = []
        for c in g.get("calls", []):
            tg = _path_targets(q, p, c)
            if tg:
                hops.append((c["line"], set().union(*(reach_n[t] for t in tg)),
                             set().union(*(reach[t] for t in tg))))
        first_hop[p] = hops
    out, truncated = [], set()
    assume = sorted((j for j in _join_waits(q) if j["assumption"]),
                    key=lambda e: (e["file"], e["line"]))
    typed = sorted(_typed_pairs(q), key=lambda e: (e["file"], e["line"], e["text"]))
    bodies: dict[str, list[int]] = {}         # per-file method-declaration lines, lazily
    for edge in edges:
        w1 = edge["waiter"]
        entry_depth = _depths_to(callers, w1)
        d_c1 = {c1: _depths_to(callers, c1) for c1 in edge["completers"]}
        pairs = []
        for track in (assume, typed):                    # assumption first: its order is unchanged
            for join in track:
                w2 = join["waiter"]
                if w2 == w1:
                    continue
                d_w2 = _depths_to(callers, w2)
                cands = []
                for p, hops in first_hop.items():
                    if p.rsplit(".", 1)[-1] in ("<init>", "<clinit>"):
                        continue                            # construction order is not a runtime cycle
                    hits = [(x, y, c1) for x, rn1, _ in hops for y, rn2, _ in hops
                            for c1 in edge["completers"]
                            if x < y and w2 in rn1 and c1 in rn2
                            and _same_body(q, fns[p]["file"], x, y, bodies)]
                    for x, y, c1 in hits:
                        if p in d_w2 and p in d_c1[c1]:
                            key = (p, y, c1)   # the operative completion is the one y reaches first
                            if key not in hops_memo:
                                hops_memo[key] = _hops_clean(q, cspans, _hop_targets(q, p, y), c1)
                            hy = hops_memo[key]
                            cands.append((d_w2[p] + d_c1[c1][p],
                                          max(d_w2[p], d_c1[c1][p]),
                                          hy if hy is not None else 10 ** 9,
                                          y - x, p, x, y, c1))
                if not cands:
                    continue
                best = min(cands)             # nearest common path, then tightest order
                _, _, _, _, p, x, y, c1 = best
                done_first = [t for t in _hop_targets(q, p, x)
                              if t in edge["completers"]]   # done-before-block at distance 0…
                if not done_first:
                    rx = set()                # …or upstream of the block: no hang possible
                    work = list(_hop_targets(q, p, x))
                    while work:
                        h = work.pop()
                        if h in rx:
                            continue
                        rx.add(h)
                        work.extend(t for t in _clean_normal_succ(q, cspans, h) if t not in rx)
                    done_first = [c for c in edge["completers"] if c in rx]
                if done_first:
                    continue                                # P completes the guard before blocking on it
                mod = fns[p]["file"].split("/")[0]
                base = [e for e in public
                        if e in entry_depth and e not in reach[p]
                        and not callers.get(e)
                        and _lib_anchored(q, fns[e].get("class") or "", roots)
                        and fns[e]["file"].split("/")[0] != mod]
                if join.get("typed"):
                    order = {}
                    for e in base:            # party order: E parks in W before it can run A
                        spans = _catch_spans(fns[e])
                        seq = [(x, y, a) for x, _, rx in first_hop[e] for y, ry, _ in first_hop[e]
                               for a, _ in join["parties"]
                               if x < y and w1 in rx and a in ry
                               and not any(s <= x <= t for s, t in spans)
                               and not any(s <= y <= t for s, t in spans)
                               and _same_body(q, fns[e]["file"], x, y, bodies)]
                        if seq:
                            order[e] = min(seq, key=lambda s: (s[1] - s[0], s[0]))
                    entries = sorted((entry_depth[e], e) for e in order)
                    if not entries:
                        continue                # no party-ordered entry: the party may still run
                    e = entries[0][1]
                    pairs.append((join, p, x, y, c1, e, order[e]))
                else:
                    entries = sorted((entry_depth[e], e) for e in base)
                    if not entries:
                        continue                                # no separate entry: same-thread sequencing
                    pairs.append((join, p, x, y, c1, entries[0][1], None))
        if len(pairs) > MAX_WAIT_PAIRS:
            truncated.add((edge["file"], edge["line"]))
            pairs = pairs[:MAX_WAIT_PAIRS]
        for join, p, x, y, c1, e, ord_e in pairs:
            w2 = join["waiter"]
            others = [c for c in edge["completers"] if c != c1]
            done_by = c1 + (f" (also {', '.join(others)})" if others else "")
            n_fn, n_ln = edge["notifies"][0]
            if join.get("typed"):
                ex, ey, a_fn = ord_e
                ev = (f"{w1} waits for {done_by} (guard `{edge['test'][:120]}`, notify in {n_fn} "
                      f"line {n_ln}) while {w2} waits in `{join['text'][:100]}` on {_obj_name(join['obj'])} "
                      f"(line {join['line']}); {p} reaches the join through line {x} before {c1} at line "
                      f"{y}, so a block starves the completion; {e} reaches the waiter at line {ex} before "
                      f"{a_fn} at line {ey} (party order on {_obj_name(join['obj'])}: parked in the waiter, "
                      f"the party never runs the completion — the screen judges the shared instance)")
                fns_here = tuple(dict.fromkeys([c1, *others, w2, p, e, a_fn]))
            else:
                ev = (f"{w1} waits for {done_by} (guard `{edge['test'][:120]}`, notify in {n_fn} "
                      f"line {n_ln}) while {w2} waits inside `{join['text'][:100]}` (line {join['line']}"
                      f"{'; a library call taken to block' if join['assumption'] else ''}); {p} reaches the "
                      f"join through line {x} before {c1} at line {y}, so a block starves the completion; "
                      f"{e} reaches the waiter and is not reached from {p} (the awaited party's entry: the "
                      f"screen judges whether the party dispatches here)")
                fns_here = tuple(dict.fromkeys([c1, *others, w2, p, e]))
            if (edge["file"], edge["line"]) in truncated:
                ev += f"; further pairs from {w1} omitted (kept {MAX_WAIT_PAIRS})"
            out.append(Pattern("wait-cycle", w1, edge["file"], edge["line"], edge["states"][0],
                               "deadlock freedom", ev, fns_here))
    return out


def reentrant_protocols(q) -> list[Pattern]:
    """A protocol/lifecycle method that writes shared field state with no active-flag read before the
    write: a second call while an instance is active re-enters and resets or duplicates the resource.
    A bare lifecycle method that writes nothing, and a method that reads an active flag before its
    first write, do not match. A hit is a place to look, not a bug.

    Guard-heuristic ceiling (disclosed): the extractor records accesses, not branch shape, so *any* read of an
    active-flag-named state before the first write is treated as guarded — a method that reads the flag only to
    log it and then resets shared state is not flagged (a missed-bug ceiling, never a false confirmed). The
    Python adapter requires ``if <flag>: raise/return``; Java cannot, and says so here."""
    out = []
    for f, g in q.r.fns.items():
        name = f.rsplit(".", 1)[-1]
        if name not in _REENTRANT_METHODS:
            continue
        writes = [a for a in g.get("accesses", []) if a.get("rw") == "write" and not a.get("construction")]
        if not writes:
            continue
        first = min(a["line"] for a in writes)
        reads = [a for a in g.get("accesses", []) if a.get("rw") == "read"
                 and _reentrant_flag(a.get("state") or "") and a.get("line", 0) < first]
        if reads:
            continue                                    # guarded: reads an active flag before the write
        w = writes[0]
        out.append(Pattern("reentrant-protocol-mutates-shared-resource", f, g["file"], w["line"],
                           w.get("state") or "", "exactly-once",
                           f"`{f}` is a reentrant protocol method that resets shared state "
                           f"(`{w['state']}` at line {w['line']}) with no active-flag read before it: a "
                           f"second call while an instance is active re-enters and resets or duplicates "
                           f"the resource."))
    return out


def java_patterns(raw: dict, root, built=None) -> list[Pattern]:
    """Every Java bug pattern of the tree (``raw``: the extractor's document; ``built``: its ``_Raw`` and ``_Build``
    when the caller has them)."""
    from ..queries import JavaQueries
    q = JavaQueries(root, raw, built)
    return sorted(lock_order_cycles(q) + split_sections(q) + partial_updates(q) + dynamic_lock_order(q)
                  + argument_rereads(q) + wait_cycles(q) + stale_installs(q) + arithmetic_retries(q)
                  + reentrant_protocols(q),
                  key=lambda p: (p.file, p.line, p.kind, p.function, p.state, p.evidence))
