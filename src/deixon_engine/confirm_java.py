"""Static confirmation of a TLC counterexample on Java code.

The checks of ``confirm.py``, asked through ``queries.CodeQueries`` and answered for Java by ``JavaQueries``; the
result is ``confirm.Confirmation``, so the finding log and the MCP output keep their shape. Nothing is run.

**Steps and locations.** The schedule is ``confirm.schedule_of``'s. A step runs in the project functions its action's
``@code`` tags name; its *region* is those functions and every function they reach over resolved calls. A located step
(``@at``) is read between its location and the next (``_segments``); an unlocated one over its whole functions.
A step whose action names no
project function is an **environment step** (``deixon_engine/skills/model-slice.md``: another system acting, a failure): it is
named, not compared, and leaves the verdict uncertain.

**Per preemption** (thread A's step, then other threads' steps before A's next):

1. *contexts:* the two steps' functions are reached from some pair of different contexts: pass. Both only from the
   caller context: *depends* on two user threads (or processes) acting on one object, the sharing assumption. Both
   only from one other context: refuted when that context is provably one thread, else uncertain;
2. *locks:* a lock held on entry to both steps' functions, from every context reaching them, refutes (lock identity
   by name). A lock taken inside a region, and held or taken by the other step, is uncertain: the whole-function
   region cannot say where the pause is. Else pass;
3. *switch:* always a point under the Java memory model, recorded as an assumption.

**Effects** (every step): a ``@code`` field the step changes must be written in its region (a lock field: acquired
there); an ``@external`` variable needs one of its listed calls made there (through resolved targets, or by method
name on an unresolved receiver, an assumption); a ghost is not compared. No counterpart, with no unresolved call in
the region: a mismatch (the spec does not follow the code there). With one: uncertain.

**Verdict:** ``confirm.py``'s rule. Refuted beats mismatch, which beats uncertain, else confirmed; *depends* is listed
under ``depends_on``, and so is the sharing assumption a contexts pass rests on (the facts pair contexts by class,
not by instance). Value flow and path guards are checked within their bounds; what is not checked is
listed (``not_checked``).

**Deadlock**: ``_deadlock_checks``. Each thread not finished must be parked, at its final label's location, on a
line where it blocks: a lock entry (not a ``tryLock``) whose lock another parked thread holds there, a blocking call
with no timeout, or a project call reaching either. Otherwise uncertain.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .confirm import (TERMINAL_PCS, VERDICTS, Check, Confirmation, ConfirmRefused, Preemption, _excuse, _pcs,
                      _unclassifiable_line, schedule_of)
from .branches import (branch_checks, branch_notes, flow_checks, g1_checks, g1_select_checks, g1_window_checks,
                       g1b_checks,
                             g2_checks)
from .queries import JMM, CodeQueries
from .tla.cfg import load_cfg
from .tla.text import load_module

NOT_CHECKED = ["value flow (queries.flows) through calls more than three deep (a flow across a call is never "
               "answered no, only yes or unknown)",
               "effects of a step with no location (@at) are read over its whole @code functions, not between its "
               "location and the next (a located step's window is read)",
               "branch conditions checked only in part: one-field tests on a step's line refute; a step "
               "further inside a Java if is uncertain when its null/bool test fails throughout its window; guard-aware "
               "checks run on Node guards and Go select-arm tests, dynamic test expressions and option-configured "
               "state are never asserted; fetch-abort ordering is not checked (abort calls "
               "on chained receivers are invisible)"]


def _contexts_check(q: CodeQueries, fa: list[str], fb: list[str], sa: str, sb: str,
                    states: frozenset = frozenset()) -> Check:
    ca = set().union(*[q.contexts(f) for f in fa])
    cb = set().union(*[q.contexts(f) for f in fb])
    if not ca or not cb:
        return Check("contexts", "uncertain", f"{sa if not ca else sb}: its functions are reached from no execution "
                                              f"context the facts know")
    pair = next(((x, y) for x in sorted(ca) for y in sorted(cb) if x != y), None)
    if pair:
        return Check("contexts", "pass", f"{sa} can run in {pair[0]} while {sb} runs in {pair[1]}",
                     {"a": sorted(ca), "b": sorted(cb),
                      "depends": f"{sa} in {pair[0]} and {sb} in {pair[1]} act on one shared object: the facts pair "
                                 f"contexts by class, not by instance"})
    only = next(iter(ca))
    if only == "caller" and getattr(q, "language", "") == "node":
        awaits = getattr(q, "awaits", None)
        if callable(awaits) and any(awaits(f) for f in fa):
            return Check("contexts", "pass", f"{sa} and {sb} both run on the main loop: it re-enters one "
                                             f"through the other's awaits (the pairing windows name them)",
                         {"a": sorted(ca), "b": sorted(cb)})
        return Check("contexts", "uncertain", f"{sa} and {sb} run only on the main loop and {sa} has no "
                                              f"await: the loop runs it to completion with no suspension point, "
                                              f"so this pause holds only as task order, which the facts do not "
                                              f"show (promise chains and queue order are not modeled)",
                     {"a": sorted(ca), "b": sorted(cb)})
    if only == "caller":
        return Check("contexts", "depends", f"{sa} and {sb} are reached only from the user's own threads (caller "
                                            f"context): this needs two user threads, or processes, acting on one "
                                            f"object (the sharing assumption)", {"a": sorted(ca), "b": sorted(cb)})
    task = getattr(q, "periodic_task", lambda c: None)(only)
    if task and states and all(x.startswith(task + ".") for x in states):
        return Check("contexts", "refuted", f"{sa} and {sb} are runs of one task scheduled with fixed delay or rate (a "
                                            f"new {task.rsplit('.', 1)[-1]} at each start of {only}): the JDK never "
                                            f"runs one scheduled task's runs at once, and the state is that task's own")
    one = q.one_thread(only)
    if one:
        return Check("contexts", "refuted", f"{sa} and {sb} run only in {only}, which is one thread: it cannot "
                                            f"interrupt itself")
    again = _started_again(q, only)
    if again:
        return Check("contexts", "depends", f"{sa} and {sb} run only in {only}: {again}", {"context": only})
    return Check("contexts", "uncertain", f"{sa} and {sb} run only in {only}, which may or may not be one thread")


def _started_again(q: CodeQueries, context: str) -> str | None:
    """When two tasks of one pool context can run at once, the condition, else None. The context's starts must
    be none periodic (one scheduled task's runs never overlap, whatever the state) and one of them
    reached from the caller context, so the user's threads can submit again while a task runs. Every executor of a
    known size of 2 or more, or some of unknown size, which the condition then names."""
    starts = getattr(q, "pool_starts", lambda c: [])(context)
    if not starts or any(s.get("api") in getattr(q, "PERIODIC", ()) for s in starts):
        return None
    again = sorted({s["function"] for s in starts if "caller" in q.contexts(s["function"])})
    if not again:
        return None
    sizes = q.pool_size(context)
    if any(isinstance(n, int) and n < 2 for n in sizes):
        return None
    fn = ".".join(again[0].split("$", 1)[0].rsplit(".", 2)[-2:])     # Class.method
    known = [n for n in sizes if n is not None]
    size = ", ".join(sorted({f"{n} workers" if isinstance(n, int) else "many workers" for n in known}))
    text = f"two of its tasks run at once when {fn} is called again, from the user's threads, while one runs"
    if len(known) == len(sizes):
        return f"an executor of {size}: {text}"
    return f"{text}, and the executor has more than one worker (its size is not known to the facts)"


def _held(q: CodeQueries, fs: list[str]) -> frozenset:
    """Locks held on entry to every one of ``fs`` from every context reaching it."""
    sets = [q.entry_locks(f, c) for f in fs for c in q.contexts(f)]
    return frozenset.intersection(*sets) if sets else frozenset()


def _locks_check(q: CodeQueries, fa: list[str], fb: list[str], sa: str, sb: str) -> Check:
    ha, hb = _held(q, fa), _held(q, fb)
    both = ha & hb
    if both:
        return Check("locks", "refuted", f"{sa} and {sb} both hold {', '.join(sorted(both))} on entry: the "
                                         f"interrupting step would block (lock identity by name)")
    ra = set().union(*[q.region_locks(f) for f in fa])
    rb = set().union(*[q.region_locks(f) for f in fb])
    inside = (ra & (rb | hb)) | (ha & rb)
    if inside:
        return Check("locks", "uncertain", f"{', '.join(sorted(inside))} is taken inside a step's region and held or "
                                           f"taken by the other: the whole-function region cannot say whether the "
                                           f"pause is inside it")
    return Check("locks", "pass", f"no lock both {sa} and {sb} hold" +
                 (f" ({', '.join(sorted(ra))} is taken by {sa} only)" if ra else ""))


def _located_locks_check(q, pa, pb, sa: str, sb: str) -> Check:
    """The paused thread parked at ``pa`` and the interrupting step at ``pb`` ((file, line, function))."""
    ha, ma = q.held_at(pa[2], pa[1], before=True)         # parked before its line: not yet holding what it takes
    hb, mb = q.held_at(pb[2], pb[1])
    both = ha & hb
    if both:
        return Check("locks", "refuted", f"{sa}'s thread is parked at {pa[0]}:{pa[1]} holding "
                                         f"{', '.join(sorted(both))}, which {sb} holds at {pb[0]}:{pb[1]}: the "
                                         f"interrupting step would block (lock identity by name)")
    unsure = (ma & (hb | mb)) | (mb & ha)
    if unsure:
        return Check("locks", "uncertain", f"{', '.join(sorted(unsure))} is taken by lock() before the line and its "
                                           f"unlock() is not known: whether it is still held is not decided")
    return Check("locks", "pass", f"{sa}'s thread is parked at {pa[0]}:{pa[1]} and {sb} runs at {pb[0]}:{pb[1]}: "
                                  f"no lock held at both" + (f" ({', '.join(sorted(ha | hb))} held at one only)"
                                                             if ha | hb else ""))


def _segments(q, here, nloc) -> list[tuple[str, int, int]] | None:
    """The lines a located step runs, from its location up to the thread's next location (that line excluded):
    one segment when the next location is below it in the same function; else to the end of its function and, with
    a next location, from that function's start up to it. None for a step with no location (read whole)."""
    if here is None or not hasattr(q, "window"):
        return None
    f, line = here[2], here[1]
    if nloc is not None and nloc[2] == f and nloc[1] > line:
        return [(f, line, nloc[1])]
    segs = [(f, line, q.span(f)[1] + 1)]
    if nloc is not None:
        segs.append((nloc[2], q.span(nloc[2])[0], nloc[1]))
    return segs


def _ambiguous_lock(q: CodeQueries, refs) -> str | None:
    """The first ``@code`` lock reference the facts answer with more than one lock id: a holder two structs share
    (``mutex:guard`` when both ``mutex:Left.guard`` and ``mutex:Right.guard`` exist). The name then does not say
    which lock the step means, so neither a pass nor a mismatch is the honest answer."""
    candidates = getattr(q, "lock_candidates", None)
    if not callable(candidates):
        return None
    for ref in refs:
        found = candidates(ref)
        if len(found) > 1:
            return f"{ref} ({', '.join(sorted(found))})"
    return None


def _effect(q: CodeQueries, fns: list[str], v: str, kind: list[str], tags, label: str, segs=None) -> Check:
    if kind == ["ghost"]:
        return Check("effects", "pass", f"{label} writes {v}, a ghost: not compared to the code")
    if kind == ["unclassifiable"]:
        why = " ".join(w.strip() for w in (getattr(tags, "unclassifiable", None) or []) if w.strip())
        return Check("effects", "uncertain", f"{label} writes {v}, which the spec marks @unclassifiable "
                                             f"({why or 'no reason given'}): the author says no tag form reaches it, so "
                                             f"its writes are not compared to the code")
    if kind == ["python-state"] and segs is not None:
        win = q.window(segs)
        where = ", ".join(f"{f} lines {lo}-{hi - 1}" for f, lo, hi in segs)
        lid = getattr(q, "lock_id", lambda r: r)        # monitor:<field> names the field's lock
        for ref in tags.code:
            if q.is_lock(ref) and lid(ref) in win["locks"]:
                return Check("effects", "pass", f"{label} writes {v}: between its location and the next ({where}) "
                                                f"the code takes or releases {ref}")
            if win["writes"].get(ref):
                s = win["writes"][ref][0]
                return Check("effects", "pass", f"{label} writes {v}: between its location and the next ({where}) "
                                                f"{ref} is written at {s.function}:{s.line}")
        outside = [r for r in tags.code if (q.is_lock(r) and any(lid(r) in q.region_locks(f) for f in fns))
                   or any(q.writes(f, r) for f in fns)]
        if outside:
            if win["unresolved"]:
                u = win["unresolved"][0]
                return Check("effects", "uncertain", f"{label} writes {v}: {outside[0]} is written by its functions but "
                                                     f"not between its location and the next ({where}), which makes "
                                                     f"{len(win['unresolved'])} call(s) with no known target "
                                                     f"(first {u.function}:{u.line})")
            return Check("effects", "mismatch", f"abstraction mismatch: {label} writes {v}, and {outside[0]} is "
                                                f"written by its functions, but outside the step's window ({where})")
    if kind == ["python-state"]:
        refs = [r for r in tags.code]
        lid = getattr(q, "lock_id", lambda r: r)
        for ref in refs:
            if q.is_lock(ref):
                if any(lid(ref) in q.region_locks(f) for f in fns):
                    return Check("effects", "pass", f"{label} writes {v}: its region takes or releases {ref}")
                continue
            sites = [s for f in fns for s in q.writes(f, ref)]
            if sites:
                return Check("effects", "pass", f"{label} writes {v}: {ref} is written at "
                                                f"{sites[0].function}:{sites[0].line}", {"sites": len(sites)})
        what = f"{v} (@code {', '.join(refs)})"
    elif kind == ["external"]:
        calls = tags.external_calls()
        for c in calls:
            for f in fns:
                m = q.makes_call(f, c)
                if m.made:
                    return Check("effects", "pass", f"{label} writes {v}: its region calls {c} "
                                                    f"({m.how}, {m.sites[0].function}:{m.sites[0].line})",
                                 {"assumption": m.how} if m.how != "resolved" else {})
        what = f"{v} (@external {' '.join(calls)})"
    else:
        return Check("effects", "uncertain", f"{label} writes {v}, which is unclassified or classified twice: "
                                             f"classify it (deixon_engine/skills/model-slice.md, \"Classifying variables\")")
    unresolved = [s for f in fns for s in q.unresolved_calls(f)]
    if unresolved:
        return Check("effects", "uncertain", f"{label} writes {what}, and its region does not show it, but makes "
                                             f"{len(unresolved)} call(s) with no known target "
                                             f"(first {unresolved[0].function}:{unresolved[0].line})")
    if kind == ["external"] and getattr(q, "language", "") == "node":
        return Check("effects", "uncertain", f"{label} writes {what}, and its region cannot corroborate or deny "
                                             f"the attributed external: chained, apply-form and nested calls hide "
                                             f"from the facts, so absence here is not evidence of absence")
    amb = _ambiguous_lock(q, tags.code)
    if amb:
        return Check("effects", "uncertain", f"{label} writes {v}: {amb} names more than one lock the facts know, so "
                                             f"which lock the step takes cannot be decided from its name "
                                             f"(a mismatch would claim the code never does it)")
    return Check("effects", "mismatch", f"abstraction mismatch: {label} writes {what}, but the code of "
                                        f"{', '.join(fns)} (and what it calls) never does")


def _with_flow_notes(notes: dict, q, mod, steps, located, pc_var: str) -> dict:
    """A decided ``no`` flow, which moves no verdict, joins the branch notes."""
    extra: list = []
    flow_checks(q, mod, steps, located, pc_var=pc_var, notes=extra)
    notes.setdefault("notes", []).extend(extra)
    return notes


def _deadlock_checks(q, final: dict, located, assumptions: list) -> list[Check]:
    """Each thread not finished is parked at its final label's location, on a line where it blocks
    (``JavaQueries.blocking_at``). Waiting to enter a lock passes only when another parked thread holds that lock at
    its own location (``held_at(before=True)``: not a lock that thread is itself waiting to enter). TLC found no enabled action, so the model never
    enables a wake-up."""
    parked = {t: located(str(lab).lower()) for t, lab in sorted(final.items())
              if str(lab).lower() not in TERMINAL_PCS}
    blocks = {t: q.blocking_at(p[2], p[1]) if p is not None and hasattr(q, "blocking_at") else None
              for t, p in parked.items()}

    def holds(u) -> set:
        p = parked[u]
        if p is None:
            return set()
        sure, maybe = q.held_at(p[2], p[1], before=True)     # not the lock it is itself waiting to enter
        return set(sure) | set(maybe)
    out = []
    for t, p in parked.items():
        lab = final[t]
        if p is None:
            out.append(Check("deadlock", "uncertain", f"thread {t} ends at pc {lab!r}, which names no location in "
                                                      "the code; whether it blocks there cannot be checked"))
            continue
        file, line, f = p
        b = blocks[t]
        if b is None:
            out.append(Check("deadlock", "uncertain", f"thread {t} is parked at {file}:{line}, which makes no blocking "
                                                      "call (a lock entry, wait/await/join/take/get ...): the model's "
                                                      "deadlock may be an abstraction artefact"))
            continue
        if b["assumption"]:
            assumptions.append(b["assumption"])
        if b["lock"] is not None:
            holders = [u for u in parked if u != t and b["lock"] in holds(u)]
            if not holders:
                out.append(Check("deadlock", "uncertain", f"thread {t} is parked at {file}:{line} waiting for "
                                                          f"{b['lock']}, which no other parked thread holds at its "
                                                          "location"))
                continue
            out.append(Check("deadlock", "pass", f"thread {t} is parked at {file}:{line} and {b['what']}, which "
                                                 f"{', '.join(holders)} holds there: neither can go on"))
            continue
        out.append(Check("deadlock", "pass", f"thread {t} is parked at {file}:{line}, a blocking call ({b['what']}); "
                                             "TLC found no enabled action, so the model never enables its wake-up"))
    if not out:
        out.append(Check("deadlock", "uncertain", "every thread's final pc is terminal; nothing is blocked"))
    return out


def confirm_through_queries(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,
                            pc_var: str = "pc", lang: str, memmodel: str, kind_note: str) -> Confirmation:
    """The query-driven confirmation both the Java and Go entries share: every code question goes through ``q``;
    only the language tag, the memory-model assumption and the kind note vary."""
    if run.outcome not in ("invariant", "property", "deadlock") or not run.trace:
        raise ConfirmRefused(f"there is no counterexample to confirm (TLC outcome: {run.outcome})")
    spec, cfg = Path(spec), Path(cfg)
    mod, conf = load_module(spec), load_cfg(cfg)
    if run.outcome == "invariant" and run.violated not in conf.invariants:
        raise ConfirmRefused(f"TLC reported {run.violated!r}, which {cfg.name} does not declare as an invariant")
    steps = schedule_of(run, mod, pc_var=pc_var)
    if not steps:
        raise ConfirmRefused("the counterexample has no thread step to confirm")
    root = getattr(q, "root", None)
    points = {}
    if root is not None:
        from .trace.points import PointError, step_points
        try:
            points = step_points(root, spec, mod)
        except PointError as exc:
            raise ConfirmRefused(f"a step location does not resolve: {exc}") from exc
    final = _pcs(run.trace[-1].values, pc_var) if run.trace else {}

    def located(step: str):
        p = points.get(step)
        f = q.function_at(p.file, p.line) if p is not None and hasattr(q, "function_at") else None
        return (p.file, p.line, f) if f else None
    name = getattr(q, "name", lambda f: f)
    fns = {n: [name(c) for c in d.tags.code if q.is_function(c)] for n, d in mod.definitions.items()}
    kinds = mod.variable_kinds()
    # the state items the spec's variables model, for the periodic-task refutation of the contexts check
    code_states = frozenset(r for v in mod.variables if v not in mod.ghosts() and v in mod.declaration_tags
                            for r in mod.declaration_tags[v][1].code)
    decl = mod.declaration_tags
    label = lambda st: f"step {st.k} ({st.thread} {st.action})"    # noqa: E731
    uncertain, assumptions, depends = [], [memmodel, "lock identity by name: a lock is one object across the threads, "
                                                "as the model's shared state implies"], []
    env = sorted({st.action for st in steps if not fns.get(st.action)})
    for a in env:
        uncertain.append(f"environment step {a}: its action names no project function (another system acting, or a "
                         f"failure); it is not compared to the code")
    pres = []
    for i, st in enumerate(steps):
        if st.action in env:
            continue
        # an environment step is not the thread's own step: it neither ends the thread's pause nor is preempted
        nxt = next((s for s in steps[i + 1:] if s.thread == st.thread and s.action not in env), None)
        inter = [s for s in steps[i + 1:(nxt.k if nxt else len(steps))] if s.thread != st.thread or s.action in env]
        if not any(s.action not in env for s in inter):
            continue
        checks = []
        # where the paused thread is parked: its next step's location, else the action its final label names
        lab = str(final.get(st.thread, "")).lower()
        park = located(nxt.step) if nxt else (None if lab in TERMINAL_PCS else located(lab))
        if nxt is None and lab not in TERMINAL_PCS and park is None and points:
            uncertain.append(f"thread {st.thread}'s final pc label {lab!r} names no located action: where it is parked "
                             f"is unknown, so its locks were read over whole functions (name the label after the "
                             f"action it runs next)")
        for s in inter:
            if s.action in env:
                checks.append(Check("contexts", "pass", f"{label(s)} is an environment step: it runs outside the "
                                                        f"program's threads"))
                continue
            checks.append(_contexts_check(q, fns[st.action], fns[s.action], label(st), label(s), code_states))
            here = located(s.step)
            if nxt is None and lab in TERMINAL_PCS:
                checks.append(Check("locks", "pass", f"thread {st.thread} has stopped ({lab}): it holds no lock"))
            elif park is not None and here is not None:
                checks.append(_located_locks_check(q, park, here, label(st), label(s)))
            else:
                checks.append(_locks_check(q, fns[st.action], fns[s.action], label(st), label(s)))
        other = next(s for s in inter if s.action not in env)
        ok, why = q.interleaving_point(fns[st.action][0], fns[other.action][0])
        checks.append(Check("switch", "pass" if ok else "uncertain", why))
        pres.append(Preemption(st.thread, st.step, st.k, nxt.step if nxt else None, nxt.k if nxt else None,
                               [[s.thread, s.step] for s in inter], checks))
    effects = []
    whole = 0
    for i, st in enumerate(steps):
        if st.action in env:
            continue
        nxt = next((s for s in steps[i + 1:] if s.thread == st.thread and s.action not in env), None)
        if nxt is None:
            lab = str(final.get(st.thread, "")).lower()
            nloc = None if lab in TERMINAL_PCS else located(lab)
        else:
            nloc = located(nxt.step)
        segs = _segments(q, located(st.step), nloc)
        whole += segs is None and bool(st.changed)
        for v in st.changed:
            effects.append(_effect(q, fns[st.action], v, kinds.get(v, []), decl.get(v, (0, None))[1], label(st),
                                   segs))
    dead = _deadlock_checks(q, final, located, assumptions) if run.outcome == "deadlock" else []
    # guard-aware checks (Node guards + Go select arms only; no-op elsewhere)
    gc1 = g1_checks(q, mod, steps, located, run.trace, pc_var=pc_var) + \
        g1_select_checks(q, mod, steps, located, run.trace, pc_var=pc_var) + \
        g1b_checks(q, mod, steps, located, run.trace, pc_var=pc_var) + \
        g2_checks(q, mod, steps, located, run.trace, pc_var=pc_var, fns=fns) + \
        g1_window_checks(q, mod, steps, located, run.trace, pc_var=pc_var)
    branch = branch_checks(q, mod, steps, located, run.trace, pc_var=pc_var) + \
        flow_checks(q, mod, steps, located, pc_var=pc_var) + gc1
    checks = [c for p in pres for c in p.checks] + effects + dead + branch
    refuted = [c.reason for c in checks if c.status == "refuted"]
    mismatched = [c.reason for c in checks if c.status == "mismatch"]
    depends = [c.reason for c in checks if c.status == "depends"] + \
        [c.detail["depends"] for c in checks if c.status == "pass" and c.detail.get("depends")]
    assumptions += [c.detail["assumption"] for c in checks if c.detail.get("assumption")]
    if any(kinds.get(v) == ["ghost"] for v in mod.variables):
        assumptions.append("ghost variables not compared to the code")
    excused = _unclassifiable_line(mod, {v: (k[0] if len(k) == 1 else "conflict" if k else "unclassified")
                                         for v, k in kinds.items()})
    if excused:
        uncertain.append(excused)
    # after the append, as ``confirm.py`` does: the line is an uncertainty the verdict must rest on, and a variable
    # the author excused never yields ``confirmed`` (a step writing it is uncertain, one nothing writes is the
    # line's own reason).
    unsure = uncertain + [c.reason for c in checks if c.status == "uncertain"]
    if refuted:
        v = "refuted"
    elif mismatched:
        v, unsure = "mismatch", mismatched + unsure
    elif unsure:
        v = "uncertain"
    else:
        v = "confirmed"
    assert v in VERDICTS
    sched = [[st.thread, st.step] for st in steps]
    locs = {}
    for a in sorted({st.action for st in steps}):
        p = points.get(a.lower())
        locs[a] = {"functions": fns.get(a, []),
                   "source": (p.source if p else "@code (whole function)") if fns.get(a) else "environment",
                   **({"file": p.file, "line": p.line, "function": q.function_at(p.file, p.line)} if p else {})}
    variables = [{"name": n, "kind": (kinds.get(n) or ["program-counter" if n == pc_var else "unclassified"])[0],
                  "tags": list(decl[n][1].code) if n in decl else [],
                  **({"reason": _excuse(mod, n)} if kinds.get(n) == ["unclassifiable"] else {})}
                 for n in mod.variables]
    reasons = refuted if v == "refuted" else (unsure if v in ("uncertain", "mismatch") else [])
    texts = [hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in (spec, cfg)]
    cid = hashlib.sha256(json.dumps([subject or mod.name, run.violated or run.outcome, sched, lang, locs, texts, v,
                                     reasons], sort_keys=True, default=str).encode()).hexdigest()[:12]
    return Confirmation(
        id=cid, subject=subject or mod.name, violated=run.violated, outcome=run.outcome, runtime=lang, verdict=v,
        reasons=reasons, schedule=sched, locations=locs, preemptions=pres, effects=effects + branch, variables=variables,
        assumptions=sorted(dict.fromkeys(assumptions)), uncertain=unsure, depends_on=sorted(dict.fromkeys(depends)),
        by_runtime={lang: v}, not_checked=[n for n in NOT_CHECKED if whole or not n.startswith("effects")],
        evidence="statically confirmed" if v == "confirmed" else "model-level",
        kind=None, kind_reason=kind_note,
        branch_notes=_with_flow_notes(branch_notes(q, mod, steps, located, pc_var=pc_var), q, mod, steps, located,
                                      pc_var),
        spec=str(spec), cfg=str(cfg))


def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,
                           pc_var: str = "pc") -> Confirmation:
    """The Java entry: the shared query-driven confirmation with Java's tag, memory model and kind note."""
    return confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="java", memmodel=JMM,
                                   kind_note="not decided for Java: the whole-call re-check is Python's")
