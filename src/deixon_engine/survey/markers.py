"""Dud-family markers: precision rules for proposals that are rarely real bugs.

A post-pass over ranked slice proposals: attach ``markers`` (DEAD-SETTER, SETUP-ONLY,
OVER-MERGED, ROLE-CONFINED, BENIGN-RENDER, FOREIGN-SCOPE), ``screen_assist`` notes,
and a score demotion. The benign-read rule annotates only. Deliberately narrower than
the codebook families:

- DEAD-SETTER fires only on setter-shaped writers with no callers anywhere but tests.
- SETUP-ONLY has two sound tiers: ctor-confined writers (every non-test caller a
  constructor/initializer: the write precedes publication) and setup-called
  setters (setup-named writer, setup-named callers: the write runs synchronously
  in the setup flow). Plain-store configuration shapes stay unmarked (an
  ablation lifted true init-value bugs with no K regressing).
- ROLE-CONFINED fires by class name (contexts do not discriminate on Java:
  most dud proposals carry 6-7 of them).
- DEAD-SETTER/SETUP-ONLY stay silent when the call graph does not know the writer: unknown
  means unmarked, never demoted.
- BENIGN-RENDER fires only when every non-writer fn is toString (a mutating toString
  is a writer, so the rule self-guards); FOREIGN-SCOPE fires only when no state
  sits under the corpus-modal package (scope demotion, never falsification).
  Slot-contained writers get no rule: open-path writers are mid-life,
  not setup — no rule may demote them.
- SINGLE-EXECUTOR fires only when every access runs on one
  airtight-single executor thread (exact-singleton reaching, named
  executor field, visible single construction-init, no overwrite). ROLE-CONFINED's note (contexts
  non-discriminative) does not apply: this rule needs confinement, not
  role names, and callback/caller reaching vetoes.
- FINAL-FIELD fires only when every state is a final field with
  reference-only traffic (item/iter accesses veto: container elements
  still race, and alias-mediated element traffic is invisible).
- SERIAL-TASK fires only when every state is touched solely by
  one periodic task scheduled exactly once from `<init>` (same task
  never self-overlaps) plus construction, per-instance, no callers.
"""

from __future__ import annotations

import re
from collections import Counter

DEMOTION = {"DEAD-SETTER": 0.25, "SETUP-ONLY": 0.35, "ROLE-CONFINED": 0.5,
            "BENIGN-RENDER": 0.3, "FOREIGN-SCOPE": 0.5, "SAME-LOCK": 0.5,
            "SINGLE-EXECUTOR": 0.5, "FINAL-FIELD": 0.3, "SERIAL-TASK": 0.5}
# SHARED-LOCK (deadlock framings) annotates only, like OVER-MERGED: a common
# lock on this state does not preclude a cycle on other locks.
# OVER-MERGED annotates only (no demotion): a wrong-framed deadlock
# proposal may carry a live race window; rank burial
# loses the window, so the action is challenge-and-split at screen time.

_SETTER = re.compile(r"set[A-Z]\w*$")
_SETUP_NAME = re.compile(r"^(set[A-Z]\w*|build\w*|fill\w*|create\w*|new\w*|init|__init__|<init>|"
                         r"init[A-Z_]\w*|configure\w*|wire\w*|setup\w*|main)$")
# DEAD-SETTER exclusions: entry points the framework or the user calls (no in-repo caller expected).
_ENTRY = re.compile(r"(main|run|process|start|execute|call|handle\w*|on\w*)$")
_ROLE = re.compile(r"(\w*Builder|\w*BuilderImpl|\w*Main|\w*Iterator|\w*Parser|\w*Attributes|"
                   r"\w*ExtensionInfo|\w*Cert\w*|\w*Certificate\w*|\w*Challenge|\w*Supported|"
                   r"Host\w*|KnownHost\w*|\w*Value)$")
# NOTE: no Cli alternative: it substring-matches Client*, the commonest
# prefix in a client library, and would false-mark real client service classes.
# BuilderImpl (not bare Impl) for builder naming; Impl alone
# would swallow every implementation class (AgentImpl pinned silent in tests).
# No Entry alternative: it conflates immutable pairs with
# mutable shared slots and would demote a pool entry's real race window.
# (Cli precedent: a false-marking alternative goes entirely.)
# No Stream alternative: per-channel streams are shared
# across session/user threads, so it would demote real race windows.
_READONLY_FN = re.compile(r"(get[A-Z]\w*|is[A-Z]\w*|toString|size|available|length)$")


def _simple(dotted: str) -> str:
    return dotted.rpartition(".")[2] or dotted


def _owner(dotted: str) -> str:
    return dotted.rpartition(".")[0]


def _is_test(dotted: str) -> bool:
    return any(seg in ("test", "tests") or "Test" in seg or seg.startswith("test_")
               for seg in dotted.split("."))


def caller_map(functions: dict) -> dict[str, set[str]]:
    """Invert ``facts.functions`` calls into {target: callers}. Java and Python shapes."""
    out: dict[str, set[str]] = {}
    for q, d in (functions or {}).items():
        calls = (d or {}).get("calls", []) or []
        for c in calls:
            if not isinstance(c, dict):
                continue
            tgts = c.get("targets", None)
            if tgts is None:
                tgts = [c["target"]] if c.get("target") else []
            if isinstance(tgts, str):
                tgts = [tgts]
            for t in tgts or []:
                if isinstance(t, str) and t:
                    out.setdefault(t, set()).add(q)
    return out


def _external_callers(writer: str, callers: dict[str, set[str]]) -> list[str]:
    own = _owner(writer)
    return sorted(q for q in callers.get(writer, set()) if _owner(q) != own and not _is_test(q))


def _all_callers(writer: str, callers: dict[str, set[str]]) -> list[str]:
    """Every non-test caller, including the writer's own class (a ctor-called
    setter is setup-only, not dead)."""
    return sorted(q for q in callers.get(writer, set()) if not _is_test(q))


def _writers_of(p) -> list[str]:
    seen: list[str] = []
    for ws in (getattr(p, "writers", None) or {}).values():
        for w in ws or []:
            if w not in seen:
                seen.append(w)
    return seen


def _role_of(state: str) -> str | None:
    if state.startswith("monitor:") or state.count(".") < 2:
        return None
    cls = _simple(_owner(state))
    return cls if cls and _ROLE.search(cls) else None


def _common_lock(states: list[str], fns: list[str], known: dict) -> str | None:
    """A lock held on every access to every state by every fn; None unless
    verified. Unknown fns and fns with no recorded state access stay silent."""
    if not states or not fns:
        return None
    want = set(states)
    held: set[str] | None = None
    for f in fns:
        d = (known or {}).get(f)
        if not d:
            return None
        entry = set((d or {}).get("entry_locks", None) or [])
        acc = [a for a in ((d or {}).get("accesses", None) or []) if a.get("state") in want]
        if not acc:
            return None
        for a in acc:
            locks = set(a.get("locks_with_entry", None) or a.get("locks", None) or []) | entry
            held = locks if held is None else (held & locks)
            if not held:
                return None
    if not held:
        return None
    return sorted(held)[0]


def _top3(state: str) -> str | None:
    # Depth gate: the top-3 comparison is only a package
    # comparison on deep paths (org.example.<sub>.<Class>.<field>); on
    # shallow paths (svc.box.<Class>.<field>) it compares classes and demotes
    # same-project siblings. Unknown means unmarked, never demoted.
    if state.startswith("monitor:") or state.count(".") < 4:
        return None
    return ".".join(state.split(".")[:3])


def corpus_modal(states: list[str]) -> str | None:
    """Modal top-3 state-owner package (FOREIGN-SCOPE's project mapping). None when empty/tied."""
    tops = [_top3(s) for s in states]
    counts = Counter(t for t in tops if t)
    if not counts:
        return None
    best = counts.most_common(2)
    if len(best) > 1 and best[0][1] == best[1][1]:
        return None
    return best[0][0]


def build_thread_roles(facts, functions: dict) -> dict | None:
    """Per-run thread-role data for SINGLE-EXECUTOR, or None when the
    facts carry no context reachability (unknown means unmarked, never demoted)."""
    try:
        derived = getattr(facts, "_derived", None) or {}
        reaching = derived.get("function_contexts") or {}
        hands = derived.get("handoffs") or {}
        ctxs = list(getattr(facts, "contexts", None) or [])
    except (AttributeError, TypeError):
        return None
    if not reaching or not ctxs:
        return None
    workers = {}
    for c in ctxs:
        cid = getattr(c, "id", None)
        if cid:
            workers[cid] = getattr(c, "workers", None)
    starts: dict[str, list] = {}
    for _starter, hs in (hands.items() if isinstance(hands, dict) else []):
        for h in hs or []:
            if not isinstance(h, dict):
                continue
            for cid in h.get("contexts", None) or []:
                starts.setdefault(cid, []).append(h)
    writes: dict[str, list] = {}
    state_fns: dict[str, set[str]] = {}
    for q, d in (functions or {}).items():
        for a in ((d or {}).get("accesses", None) or []):
            if not isinstance(a, dict) or not a.get("state"):
                continue
            state_fns.setdefault(a["state"], set()).add(q)
            if a.get("rw") == "write":
                writes.setdefault(a["state"], []).append(a)
    single = set()
    for cid, hs in starts.items():
        if not cid.startswith("pool:") or workers.get(cid) != 1 or not hs:
            continue
        execs = [h.get("executor") for h in hs]
        if any(e is None for e in execs):
            continue
        ok = True
        for e in set(execs):
            ws = writes.get(e, [])
            # Visible single init, no overwrite: the init write must be seen
            # (field initializers surface as construction writes in <init>),
            # every write construction-via on one line. A ctor-body overwrite
            # is another line; an all-dropped record stays silent.
            if not ws or any(a.get("via") != "construction" for a in ws) \
                    or len({a.get("line") for a in ws}) != 1:
                ok = False
                break
        if ok:
            single.add(cid)
    return {"reaching": reaching, "single": single, "state_fns": state_fns}


def build_field_finality(functions: dict) -> dict[str, bool]:
    """FINAL-FIELD: state -> True iff it has a recorded access and every recorded
    access hits a final field by reference (attribute) or pre-freeze
    (construction). Item/iter traffic vetoes: elements of a final container
    still race, and alias-mediated element traffic is invisible."""
    votes: dict[str, list[bool]] = {}
    for _q, d in (functions or {}).items():
        for a in ((d or {}).get("accesses", None) or []):
            if not isinstance(a, dict) or not a.get("state"):
                continue
            votes.setdefault(a["state"], []).append(
                bool(a.get("final", False)) and a.get("via") in ("attribute", "construction"))
    return {s: bool(v) and all(v) for s, v in votes.items()}


_PERIODIC_APIS = ("scheduleWithFixedDelay", "scheduleAtFixedRate")


def build_serial_tasks(facts, functions: dict, callers: dict) -> dict[str, bool]:
    """SERIAL-TASK: state -> True iff every non-construction access runs in one
    private periodic task scheduled exactly once from `<init>` (same task
    never self-overlaps: interface contract for fixed-delay, STPE-doc for
    fixed-rate), the state is per-instance, and the task has no other
    callers and no caller reaching."""
    try:
        derived = getattr(facts, "_derived", None) or {}
        reaching = derived.get("function_contexts") or {}
        hands = derived.get("handoffs") or {}
    except (AttributeError, TypeError):
        return {}
    if not isinstance(hands, dict):
        return {}
    by_target: dict[str, list] = {}
    for starter, hs in hands.items():
        for h in hs or []:
            if not isinstance(h, dict) or h.get("api") not in _PERIODIC_APIS:
                continue
            for tgt in h.get("targets", None) or []:
                by_target.setdefault(tgt, []).append((starter, h))
    acc: dict[str, list] = {}
    for q, d in (functions or {}).items():
        for a in ((d or {}).get("accesses", None) or []):
            if isinstance(a, dict) and a.get("state"):
                acc.setdefault(a["state"], []).append((q, a))
    out = {}
    for s, uses in acc.items():
        if any(bool(a.get("static", True)) for _, a in uses):
            out[s] = False
            continue
        live = {q for q, a in uses if a.get("via") != "construction"}
        if len(live) != 1:
            out[s] = False
            continue
        (task,) = live
        if (callers or {}).get(task):
            out[s] = False
            continue
        if "caller" in (reaching.get(task) or []):
            out[s] = False
            continue
        ss = by_target.get(task, [])
        if len(ss) != 1 or not str(ss[0][0]).endswith("<init>"):
            out[s] = False
            continue
        out[s] = True
    return out


def mark(p, functions: dict, callers: dict[str, set[str]],
         modal: str | None = None, thread_roles: dict | None = None,
         field_final: dict | None = None, serial_task: dict | None = None,
         fns: list | None = None) -> tuple[list[str], list[str]]:
    """(markers, screen_assist) for one proposal. Pure: no mutation. ``fns`` is the function list the rules read;
    ``None`` reads ``p.functions``."""
    markers: list[str] = []
    assists: list[str] = []
    writers = _writers_of(p)
    fns = list(fns if fns is not None else (getattr(p, "functions", None) or []))
    props = list(getattr(p, "properties", None) or [])
    states = list(getattr(p, "state", None) or [])
    known = functions or {}

    # DEAD-SETTER: every writer a dead setter (known to the call graph, no callers anywhere
    # but tests, own class included).
    if writers and all(_SETTER.search(_simple(w)) and not _ENTRY.search(_simple(w)) for w in writers):
        if all(w in known and not _all_callers(w, callers) for w in writers):
            markers.append("DEAD-SETTER")
            assists.append("falsify unless a caller is shown: the only writers are setters with "
                           f"no in-code callers ({', '.join(_simple(w) for w in writers)}).")

    # SETUP-ONLY (two sound tiers). Ctor-confined: every non-test caller is a
    # constructor/initializer, so the write precedes publication (modulo this-escape).
    # Setup-called setter: the writer is setup-named and every non-test caller is
    # setup-named; setters do not spawn threads, so the write runs synchronously in
    # the setup flow. Safe for config races: racy config writes have mid-life callers (start/worker
    # paths) or plain-verb writers. Residual: a setup flow that starts threads and then
    # configures shared state through setup-named calls would mis-mark (no such case seen).
    if writers and "DEAD-SETTER" not in markers:
        ext = {w: _all_callers(w, callers) for w in writers if w in known}
        if ext and all(ext.values()):
            if all(all(_simple(q) in ("<init>", "__init__", "init") for q in qs)
                   for qs in ext.values()):
                markers.append("SETUP-ONLY")
            elif (all(_SETUP_NAME.search(_simple(w)) for w in ext)
                  and all(all(_SETUP_NAME.search(_simple(q)) for q in qs)
                          for qs in ext.values())):
                markers.append("SETUP-ONLY")
            if "SETUP-ONLY" in markers:
                cites = "; ".join(f"{_simple(w)} <- {', '.join(_simple(q) for q in qs[:3])}"
                                  for w, qs in sorted(ext.items()))
                assists.append("falsify unless a mid-life writer is shown: all writers run at "
                               f"setup ({cites}).")

    # OVER-MERGED: deadlock claims merging 5+ functions are challenged to
    # cite a concrete 2-edge cycle, else split: the slice may carry a race window
    # under a wrong frame. Annotates only, never demotes.
    if any("deadlock" in str(x).lower() for x in props):
        assists.append("challenge: cite the lock-order cycle as two edges (A->B and B->A) with "
                       "code lines, or split: reframe the covered window as a race proposal; "
                       "do not falsify the slice on the deadlock claim alone.")
        if len(fns) >= 5:
            markers.append("OVER-MERGED")
            assists.append(f"{len(fns)} merged functions with no demonstrated reverse edge.")

    # ROLE-CONFINED: role-confined classes, by name. The no-noncaller-contexts clause is
    # dropped: contexts are non-discriminative on Java (most dud proposals carry 6-7).
    roles = sorted({r for s in (getattr(p, "state", None) or []) if (r := _role_of(s))})
    if roles:
        markers.append("ROLE-CONFINED")
        assists.append(f"falsify unless one instance is shared across threads: {', '.join(roles)} "
                       "is a single-thread-role class (builder / CLI / iterator / parse result / "
                       "stream).")

    # benign read (annotation only): read-only framing.
    if fns and all(_READONLY_FN.search(_simple(f)) for f in fns):
        assists.append("read-only framing: verify the writer exists and races; a final field "
                       "or a missing writer falsifies the window.")

    # BENIGN-RENDER: every non-writer fn is toString: torn reads render garbled output,
    # never corrupt state (no write, no control, no publication flows from the
    # value). Self-guarding: a mutating toString is a writer, so the rule stays
    # silent. Residual: a toString dereferencing torn structure can throw (no
    # such case seen; an exception is not corruption).
    if writers:
        readers = [f for f in fns if f not in writers]
        if readers and all(_simple(f) == "toString" for f in readers):
            markers.append("BENIGN-RENDER")
            assists.append("falsify unless the renderer feeds control: the only readers are "
                           "toString, whose torn reads garble output without corrupting state.")

    # cycle pairs (annotation only): per-pair
    # reverse-edge demonstration for lock-order-cycle claims. A deadlock
    # needs the reverse order to exist in code; pairs without one are
    # listed so the screen judges each cycle, not the blob.
    pairs = list(getattr(p, "cycle_pairs", None) or [])
    if pairs and any("deadlock" in str(x).lower() for x in props):
        shown = [(a, b, f, ln) for (a, b, f, ln) in pairs]
        demo = [(a, b, f, ln) for (a, b, f, ln) in shown if f]
        und = [f"{_simple(a)}->{_simple(b)}" for (a, b, f, ln) in shown if not f]
        sites = "; ".join(f"{_simple(a)}->{_simple(b)} reversed at {_simple(f)}:{ln}"
                          for (a, b, f, ln) in demo[:5])
        assists.append(f"cycle evidence: {len(demo)} of {len(shown)} pairs show the reverse edge"
                       + (f" ({sites})" if sites else "")
                       + (f"; undemonstrated: {', '.join(und[:8])}" +
                          ("…" if len(und) > 8 else "") if und else "")
                       + ".")

    # SAME-LOCK: every framed fn holds one lock on every access to the state.
    # Race framings demote (serialized accesses cannot race); deadlock
    # framings annotate (the cycle may run on other locks).
    if not any("deadlock" in str(x).lower() for x in props):
        lk = _common_lock(states, fns, known)
        if lk is not None:
            markers.append("SAME-LOCK")
            assists.append(f"falsify unless an access escapes the lock: every framed function "
                           f"holds {_simple(lk)} on this state.")
    else:
        lk = _common_lock(states, fns, known)
        if lk is not None:
            markers.append("SHARED-LOCK")
            assists.append(f"challenge: every framed function holds {_simple(lk)} on this state — "
                           f"cite the interleaving that escapes it, or drop the pair.")

    # SINGLE-EXECUTOR: every access of every state runs only on one
    # single-thread executor's thread (same context for all). One thread is
    # a total order, so no race exists regardless of locks. Exact-singleton
    # reaching (caller/callback/other-pool fns all break it); the executor
    # set is pre-vetted airtight-single (workers==1, named field, visible
    # single construction-init, no overwrite). States with no recorded
    # access stay silent (unknown unmarked).
    roles = thread_roles or {}
    if states and roles.get("single"):
        reaching = roles.get("reaching") or {}
        state_fns = roles.get("state_fns") or {}
        per = [set(state_fns.get(s) or ()) for s in states]
        if per and all(per):
            fns_all = set().union(*per)
            shapes = {tuple(sorted(set(reaching.get(q, None) or ()))) for q in fns_all}
            one = shapes.pop() if len(shapes) == 1 else ()
            if len(one) == 1 and one[0] in roles["single"]:
                markers.append("SINGLE-EXECUTOR")
                assists.append("single-threaded executor: every access runs only on "
                               f"{_simple(one[0])}'s thread — falsify by citing another execution.")

    # FINAL-FIELD: every state a final field with reference-only
    # traffic. JMM freeze: written once before publication, never mutated
    # — no race window regardless of readers (reflection/this-escape out
    # of scope, as ctor-confined SETUP-ONLY). Item/iter traffic vetoes; deadlock
    # framings stay silent (finality says nothing about lock order, and
    # deadlock claims are never demoted on race-absence).
    deadlock = any("deadlock" in str(x).lower() for x in props)
    if states and field_final and not deadlock and all(field_final.get(s, False) for s in states):
        markers.append("FINAL-FIELD")
        assists.append("falsify by citing a reassignment or element write: every access is a "
                       "reference read of a final field (freeze-ordered, no race).")

    # SERIAL-TASK: every state touched only by one scheduled-once
    # periodic task (same task never self-overlaps) plus construction.
    # Serial execution is a total order: no race window regardless of
    # locks (user-supplied executors covered by the interface contract
    # for fixed-delay; fixed-rate by the ScheduledThreadPoolExecutor docs).
    if states and serial_task and not deadlock and all(serial_task.get(s, False) for s in states):
        markers.append("SERIAL-TASK")
        assists.append("falsify by citing another execution: every access runs in one periodic "
                       "task scheduled once — same-task executions never overlap.")

    # FOREIGN-SCOPE: every state sits outside the corpus-modal package: dependency code
    # under review as if it were project code. Scope demotion only (x0.5): the
    # window may be real but is unactionable in this project's first look.
    # Silent without a modal, and silent when no state packages (monitor-only).
    if modal:
        tops = [_top3(s) for s in states]
        if tops and all(t is not None and t != modal for t in tops):
            markers.append("FOREIGN-SCOPE")
            assists.append(f"scope: state sits under {tops[0]}, outside the project "
                           f"({modal}); screen only if reviewing dependencies.")
    return markers, assists


def apply_markers(out: list, facts, fns_of: list | None = None) -> None:
    """Attach markers/assists and demote scores in place (before the rank pass reads scores). ``fns_of``, when given,
    holds one function list per proposal of ``out``, in order, and each proposal is marked with its own list instead
    of ``p.functions``: ``propose_slices`` passes each group's functions from before the container-caller climb,
    because the marker rules are about the functions that access the state, and a container caller reaches it only
    through the container's methods. A list of another length is refused."""
    functions = getattr(facts, "functions", None) or {}
    callers = caller_map(functions)
    modal = corpus_modal([s for p in out for s in (getattr(p, "state", None) or [])])
    roles = build_thread_roles(facts, functions)
    finality = build_field_finality(functions)
    serial = build_serial_tasks(facts, functions, callers)
    if fns_of is not None and len(fns_of) != len(out):
        raise ValueError(f"apply_markers: {len(fns_of)} function lists for {len(out)} proposals")
    for i, p in enumerate(out):
        markers, assists = mark(p, functions, callers, modal=modal, thread_roles=roles,
                                field_final=finality, serial_task=serial,
                                fns=None if fns_of is None else fns_of[i])
        p.markers = markers
        p.screen_assist = assists
        factors = [DEMOTION[m] for m in markers if m in DEMOTION]
        if factors:
            factor = min(factors)
            p.score = round(p.score * factor, 3)
            p.demotion = f"x{factor} ({', '.join(markers)})"
        else:
            p.demotion = ""
