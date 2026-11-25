"""F2, the usage and lifecycle contract: sharing questions grouped by the public object a user holds.

Asked per class, the sharing question ("is one `X` used by several threads at once?") reaches internal classes, a
dozen or more distinct ids per project and sometimes over a hundred, though a user holds a few public objects (a Pool, a Connection, a Server) and every internal class is reached from
one of them. F2 asks per public object:

  (a) "Is one {object} used from several threads, tasks of one event loop, both, or neither?"
      (``usage:<object>``: none | loop | threads | both)
  (b) "Is close/stop/shutdown/cancel ever called from another thread or task while it is in use, or by two callers
      at once?" (``lifecycle:<object>``: yes/no; asked only when the object's family has such a method)
  (c) "Which thread runs the loop of {object}?" (``loop_thread:<object>``: library_thread | own_thread |
      caller_thread; asked only when the library starts a thread from the object's public methods whose entry calls
      one of them: ``_Analysis.library_loops``, e.g. an MQTT client's ``loop_start`` -> ``_thread_main`` -> ``loop_forever``)

**Public object**: a project class whose dotted name has no private part (no component starting with ``_``) and no
test/example/docs part, outside script files, with at least one public method (or ``__init__``). **Its family**: the
classes and modules of every function reachable from its public methods (the facts' own call closure), and the
classes its attributes hold, transitively.

A sharing question (``Q<n>``) is *covered* by an object when its owner (class or module) is in the object's family.
The objects asked are chosen greedily (most uncovered questions first; an object exported by its package's
``__init__`` wins a tie): each sharing question is covered by at most one asked object, and the questions no public
object reaches stay per-class (``residual``).

**Derived sharing answers** (``derived_sharing``): an owner answered through F2 gets a sharing record confirm reads
like a person's per-class answer: ``shared`` True when some answered object reaching it is used from several threads
("threads" or "both"); False when every object reaching it is answered and none is ("none" or "loop": tasks of one
loop are one thread, so the thread rules' question is no); unanswered otherwise. An answered object also
settles its *own* question by identity (``usage:O`` asks what ``Q(O)`` asks, which a direct per-class answer settles
as-is), so partial answers still settle the objects they are about; a transitive True wins over a self False. A
per-class answer the person gave wins over a derived one.

**The user's threads, not the library's**. "threads"
says the *user* calls the object's methods from several threads; it says nothing about the threads the library starts
itself. So ``shared`` True is derived only for an owner whose question's state some function reaches **on the
caller's thread** from the object's public methods: the facts' closure of a caller context with those methods as
entries (constructors aside: one call per object, never one object used from two threads; construction accesses
aside too), which never follows a thread, task or pool start nor a loop's drain (``user_reach``). An owner the family
holds only through an attribute, or reaches only through the library's own threads, gets no derived answer from
"threads" and is listed in ``derived_report``'s ``not_derived`` with which (``"library"``: reached from the object
only through threads, tasks or loops the library starts; ``"held"``: held by an attribute, no method the user calls
reaches its state). Each derived record says ``threads: "user"`` and the methods that reach the state.

**Scope** (``deploy/effects.py``): a class or module in unused scope is no public object, no family member and no
owner a derived answer reaches; the facts have already dropped its sharing questions.
"""

from __future__ import annotations

import re

_CLOSE = re.compile(r"^_?(a?close|stop|shutdown|cancel|terminate|kill|disconnect|quit|abort|dispose|destroy)"
                    r"(_\w+)?$")
_PRIVATE_PARTS = {"test", "tests", "testing", "example", "examples", "doc", "docs", "demo", "demos", "benchmarks",
                  "benchmark", "conftest", "setup"}
_PUBLIC_DUNDERS = {"__init__", "__enter__", "__exit__", "__aenter__", "__aexit__", "__call__", "__iter__",
                   "__next__", "__aiter__", "__anext__", "__getitem__", "__setitem__", "__await__"}
_SHARING_ID = re.compile(r"^Q\d+$")


def _public_name(dotted: str) -> bool:
    parts = dotted.split(".")
    return not any(p.startswith("_") or p.lower() in _PRIVATE_PARTS for p in parts)


def _not_test(dotted: str) -> bool:
    """No test, example, docs or benchmark part (private parts allowed: ``pkg._logger``)."""
    return not any(p.lower() in _PRIVATE_PARTS for p in dotted.split("."))


def _exported(e, cls: str) -> bool:
    """The class is re-exported by its package's ``__init__`` (or named in its ``__all__``)."""
    short = cls.rsplit(".", 1)[-1]
    for f in e.files.values():
        if f.is_pkg and cls.startswith(f.dotted + ".") and re.search(r"\b" + re.escape(short) + r"\b", f.source):
            return True
    return False


def _scope(facts) -> dict:
    from .effects import _scope_map
    return _scope_map(getattr(facts, "deployment", None) or {})


def family_tables(an) -> dict[str, dict]:
    """Per public object, the unscoped F2 family tables ``derive()`` precomputes for engine-less facts:
    ``classes``, ``modules``, ``close_methods``, ``exported``, ``file`` and ``entries`` (as ``public_families``
    computes them, the deployment scope aside -- the reader applies it), ``user_reach`` (as ``user_reach``
    computes it, sorted by function) and ``loops`` (``[[context id, [methods]]]``, as ``library_loops``
    computes it). ``library_loops`` failures propagate, as at its use site (it has no guard there either);
    the closure guards are ``public_families``' and ``user_reach``'s own."""
    from ..index.concurrency import Context
    e = an.e
    script = set(getattr(an, "script_files", []) or [])
    out = {}
    for cls in sorted(e.classes):
        c = e.classes[cls]
        if c.f.rel in script or not _not_test(cls) or cls.rsplit(".", 1)[-1].startswith("_"):
            continue
        if not _public_name(cls) and not _exported(e, cls):
            continue
        entries = sorted({q for k in e.mro(cls) if k in e.classes for name, q in e.classes[k].methods.items()
                          if q in e.fns and (not name.startswith("_") or name in _PUBLIC_DUNDERS)})
        if not entries:
            continue
        try:
            reach = set(an.closure(Context(f"usage:{cls}", "thread", "threads", entries, []))[0])
        except Exception:                         # noqa: BLE001 - as public_families: the family is left out
            continue
        classes = {cls} | {e.fns[q].cls for q in reach if q in e.fns and e.fns[q].cls}
        todo = list(classes)
        while todo:                               # what the family's objects hold is in the family too
            h = todo.pop()
            for (o, _a), ts in e.attr_types.items():
                if o == h:
                    for t in ts:
                        if t in e.classes and t not in classes:
                            classes.add(t)
                            todo.append(t)
        modules = {e.fns[q].f.dotted for q in reach if q in e.fns}
        close = sorted({q for k in e.mro(cls) if k in e.classes for name, q in e.classes[k].methods.items()
                        if _CLOSE.match(name) and not name.startswith("_")})
        ureach: dict[str, str] = {}
        for m in entries:
            if m.rsplit(".", 1)[-1] in ("__init__", "__new__"):
                continue                          # as user_reach: never one object used from two threads
            try:
                r = an.closure(Context(f"usage:{cls}", "caller", "threads", [m], []))[0]
            except Exception:                     # noqa: BLE001 - as user_reach: the entry reaches nothing
                continue
            for q in r:
                ureach.setdefault(q, m)
        loops = sorted([ctx.id, sorted(ls)] for ctx, ls in an.library_loops(cls))
        out[cls] = {"classes": sorted(classes), "modules": sorted(modules), "close_methods": close,
                    "exported": _exported(e, cls), "file": c.f.rel, "entries": entries,
                    "user_reach": {q: ureach[q] for q in sorted(ureach)}, "loops": loops}
    return out


def _usage_of(facts) -> dict:
    return (getattr(facts, "_derived", None) or {}).get("usage", {}) or {}


def _families_from_derived(facts) -> dict[str, dict]:
    """``public_families`` for engine-less facts: the unscoped tables ``derive()`` precomputed, with the
    deployment scope applied as the engine path applies it."""
    from .effects import unused
    sc = _scope(facts)
    out = {}
    for obj, t in sorted(_usage_of(facts).items()):
        if sc and unused(obj, sc):
            continue                              # the deployment never uses it
        classes = set(t.get("classes", ()))
        modules = set(t.get("modules", ()))
        if sc:
            classes = {k for k in classes if not unused(k, sc)}
            modules = {m for m in modules if not unused(m, sc)}
        out[obj] = {"classes": classes, "modules": modules, "close_methods": list(t.get("close_methods", ())),
                    "exported": t.get("exported", False), "file": t.get("file"),
                    "entries": list(t.get("entries", ()))}
    return out


def public_families(facts) -> dict[str, dict]:
    """Each public object (module docstring) -> {"classes", "modules", "close_methods", "exported", "file",
    "entries"}."""
    eng = getattr(facts, "_engine", None)
    if eng is None:                           # facts loaded from the dxfacts contract
        return _families_from_derived(facts)
    from ..index.concurrency import Context
    from .effects import unused
    sc = _scope(facts)
    e = eng.e
    script = set(getattr(facts, "script_files", []) or [])
    out = {}
    for cls in sorted(e.classes):
        c = e.classes[cls]
        if c.f.rel in script or not _not_test(cls) or cls.rsplit(".", 1)[-1].startswith("_"):
            continue
        if sc and unused(cls, sc):
            continue                              # the deployment never uses it
        if not _public_name(cls) and not _exported(e, cls):
            continue                              # a class in a private module counts when its package exports it
        entries = sorted({q for k in e.mro(cls) if k in e.classes for name, q in e.classes[k].methods.items()
                          if q in e.fns and (not name.startswith("_") or name in _PUBLIC_DUNDERS)})
        if not entries:
            continue
        try:
            reach = set(eng.closure(Context(f"usage:{cls}", "thread", "threads", entries, []))[0])
        except Exception:                         # noqa: BLE001 - a family the closure cannot build is left out
            continue
        classes = {cls} | {e.fns[q].cls for q in reach if q in e.fns and e.fns[q].cls}
        todo = list(classes)
        while todo:                               # what the family's objects hold is in the family too
            h = todo.pop()
            for (o, _a), ts in e.attr_types.items():
                if o == h:
                    for t in ts:
                        if t in e.classes and t not in classes:
                            classes.add(t)
                            todo.append(t)
        modules = {e.fns[q].f.dotted for q in reach if q in e.fns}
        if sc:
            classes = {k for k in classes if not unused(k, sc)}
            modules = {m for m in modules if not unused(m, sc)}
        close = sorted({q for k in e.mro(cls) if k in e.classes for name, q in e.classes[k].methods.items()
                        if _CLOSE.match(name) and not name.startswith("_")})
        out[cls] = {"classes": classes, "modules": modules, "close_methods": close, "exported": _exported(e, cls),
                    "file": c.f.rel, "entries": entries}
    return out


def user_reach(facts, fam: dict, obj: str) -> dict[str, str]:
    """Function -> the public method of ``obj`` it is reached from on the caller's own thread (module docstring,
    "The user's threads"): a caller-kind closure, which follows no thread, task or pool start and no loop drain.
    A Java family (``deploy/java_usage``) carries its own walk."""
    if callable(fam.get("user_reach")):
        return fam["user_reach"]()
    eng = getattr(facts, "_engine", None)
    if eng is None:                           # facts loaded from the dxfacts contract
        return dict(_usage_of(facts).get(obj, {}).get("user_reach") or {})
    from ..index.concurrency import Context
    out: dict[str, str] = {}
    for m in fam.get("entries") or ():
        if m.rsplit(".", 1)[-1] in ("__init__", "__new__"):
            continue                              # one call per object: never one object used from two threads
        try:
            reach = eng.closure(Context(f"usage:{obj}", "caller", "threads", [m], []))[0]
        except Exception:                         # noqa: BLE001 - an entry the closure cannot follow reaches nothing
            continue
        for q in reach:
            out.setdefault(q, m)
    return out


def _reaches_state(facts, q, reach: dict[str, str], fam: dict | None = None) -> list[str]:
    """The public methods (of ``reach``) whose calls access one of the question's state items. A Java family
    (``deploy/java_usage``) names the accessing functions itself: its facts carry no Python engine."""
    hits = []
    for st in q.states:
        fns = fam["accessors"](st) if fam is not None and callable(fam.get("accessors")) else \
            [a.function for a in facts.accesses(st) if a.via != "construction"]
        for f in fns:
            if f in reach and reach[f] not in hits:
                hits.append(reach[f])
    return sorted(hits)


def _covers(fam: dict, owner: str) -> bool:
    return owner in fam["classes"] or owner in fam["modules"]


def usage_questions(facts, families: dict | None = None) -> dict:
    """F2 (module docstring): {"objects": [{object, covers: [Q ids], owners, questions: [{subject, kind, text}]}],
    "residual": [Q ids no public object reaches], "sharing_questions": n before, "asked": n after}."""
    fams = public_families(facts) if families is None else families
    sq = [q for q in facts.questions if _SHARING_ID.match(q.id)]
    left = {q.id: q.about for q in sq}
    chosen = []
    while left:
        best, cov = None, []
        for obj in sorted(fams, key=lambda o: (not fams[o]["exported"], o)):
            c = sorted(i for i, own in left.items() if _covers(fams[obj], own))
            if len(c) > len(cov):
                best, cov = obj, c
        if best is None:
            break
        chosen.append((best, cov))
        for i in cov:
            left.pop(i)
    objects = []
    go = getattr(facts, "runtime", "") == "go"
    for obj, cov in chosen:
        if go:              # goroutines, no event loop; the answer words stay shared (none/threads)
            qs = [{"subject": f"usage:{obj}", "kind": "usage",
                   "text": f"Is one `{obj}` used from several goroutines at once, or from one goroutine only? "
                           f"Answer none, threads or unknown. It reaches the state of "
                           f"{len(cov)} sharing question(s) ({', '.join(cov)})."}]
        else:
            qs = [{"subject": f"usage:{obj}", "kind": "usage",
                   "text": f"Is one `{obj}` used from several threads, from tasks of one event loop, both, or neither? "
                           f"Answer none, loop, threads, both or unknown. It reaches the state of "
                           f"{len(cov)} sharing question(s) ({', '.join(cov)})."}]
        if fams[obj]["close_methods"]:
            names = ", ".join(q.rsplit(".", 1)[-1] for q in fams[obj]["close_methods"])
            who = "another goroutine" if go else "another thread or task"
            qs.append({"subject": f"lifecycle:{obj}", "kind": "lifecycle",
                       "text": f"Is {names} of a `{obj}` ever called from {who} while it is in use, "
                               f"or by two callers at once? Answer yes, no or unknown."})
        eng = getattr(facts, "_engine", None)
        if eng is not None and hasattr(eng, "library_loops"):
            loops = [(c.id, ls) for c, ls in eng.library_loops(obj)]
        else:                                 # facts loaded from the dxfacts contract
            loops = [(cid, list(ms)) for cid, ms in _usage_of(facts).get(obj, {}).get("loops") or ()]
        loops += [(cid, row.get("loop_methods") or []) for row in (getattr(facts, "deployment", None) or {}).get(
            "loop_threads") or () if row.get("object") == obj for cid in row.get("library_contexts") or ()]
        if loops:
            # the object's loop runs on a thread the library starts (e.g. ``loop_start``); the person may run it
            # themselves instead, on a thread of their own or on their calling thread (an answered object's library
            # thread is already replaced or removed in the facts: the record names it)
            ms = sorted({m.rsplit(".", 1)[-1] for _c, ls in loops for m in ls})
            qs.append({"subject": f"loop_thread:{obj}", "kind": "loop_thread",
                       "text": f"Which thread runs the loop of a `{obj}` ({', '.join(ms)})? Answer library_thread (you "
                               f"start it through the library: {', '.join(sorted({c for c, _ls in loops}))}), "
                               f"own_thread (a thread of your own runs it), caller_thread (the thread that makes "
                               f"your other calls runs it) or unknown."})
        objects.append({"object": obj, "covers": cov, "owners": sorted({dict((q.id, q.about) for q in sq)[i]
                                                                       for i in cov}),
                        "exported": fams[obj]["exported"], "questions": qs})
    return {"objects": objects, "residual": sorted(left, key=lambda i: int(i[1:])),
            "sharing_questions": len(sq), "asked": sum(len(o["questions"]) for o in objects) + len(left)}


def derived_sharing(facts, answers: dict, families: dict | None = None) -> dict[str, dict]:
    """{owner: sharing record} for owners of the facts' sharing questions that F2 answers (module docstring).
    ``answers``: ``QuestionAnswers.all()``."""
    return derived_report(facts, answers, families)["records"]


def derived_report(facts, answers: dict, families: dict | None = None) -> dict:
    """``derived_sharing``'s records, and ``not_derived``: owners an answered "threads"/"both" object reaches only
    through the library's own threads or an attribute (module docstring, "The user's threads")."""
    from .answers import UNKNOWN
    usage = {k[len("usage:"):]: v for k, v in answers.items() if k.startswith("usage:")}
    life = {k[len("lifecycle:"):]: v for k, v in answers.items() if k.startswith("lifecycle:")}
    if not usage and not life:
        return {"records": {}, "not_derived": []}
    fams = public_families(facts) if families is None else families
    out, not_derived, reaches = {}, [], {}
    for q in facts.questions:
        if not _SHARING_ID.match(q.id):
            continue
        reaching = [o for o, f in fams.items() if _covers(f, q.about)]
        lanswered = [(o, life[o]) for o in reaching if o in life]
        if lanswered:
            # F2 (b): close/stop/... concurrent with use (or by two callers): yes when one answered object says so,
            # unknown when one is unsure and none says yes (never no from ignorance), no when every object
            # reaching the owner is answered no; for confirm's close-vs-use pairs
            yes = [x for x in lanswered if x[1].get("answer") is True]
            unsure = [x for x in lanswered if x[1].get("answer") == UNKNOWN]
            if yes or unsure or len(lanswered) == len(reaching):
                o, r = (yes or unsure or lanswered)[0]
                out.setdefault(q.about, {"question": q.question, "elicitation": dict(r.get("elicitation") or {}),
                                         "derived_from": []})
                out[q.about]["lifecycle"] = True if yes else (UNKNOWN if unsure else False)
                out[q.about]["derived_from"].append(f"lifecycle:{o}")
        answered = [(o, usage[o]) for o in reaching if o in usage]
        if not answered:
            continue
        threaded = [(o, r) for o, r in answered if r.get("answer") in ("threads", "both")]
        unsure = [(o, r) for o, r in answered if r.get("answer") == UNKNOWN]
        via: dict[str, list[str]] = {}
        for o, _r in threaded + unsure:
            if o not in reaches:
                reaches[o] = user_reach(facts, fams[o], o)
            hit = _reaches_state(facts, q, reaches[o], fams[o])
            if hit:
                via[o] = hit
        users = [(o, r) for o, r in threaded if o in via]
        unsure_users = [(o, r) for o, r in unsure if o in via]
        if (threaded or unsure) and not users and not unsure_users:
            for o, _r in threaded + unsure:
                lib = sorted({c for st in q.states for a in facts.accesses(st)
                              if a.function not in reaches[o] for c in [a.context] if c and c != "caller"})
                not_derived.append({"owner": q.about, "question": q.id, "object": o, "threads": "library" if lib else
                                    "held", "contexts": lib,
                                    "why": (f"`{q.about}`'s state is reached from `{o}` only on threads, tasks or loops "
                                            f"the library starts ({', '.join(lib)}), not by the methods the user calls "
                                            f"from several threads (usage:{o})") if lib else
                                           (f"`{q.about}` is held by `{o}`, but no method the user calls reaches its "
                                            f"state on the caller's thread (usage:{o})")})
        if users:
            shared, why = True, users
        elif unsure_users:
            shared, why = UNKNOWN, unsure_users
        elif len(answered) == len(reaching) and not threaded and not unsure:
            shared, why = False, answered
        else:
            continue
        o, r = why[0]
        rec = out.setdefault(q.about, {"question": q.question, "derived_from": []})
        if shared == UNKNOWN:
            rec.update(shared=UNKNOWN,
                       comment=f"assumed shared (person unsure: usage:{o}); `{q.about}` is reached from it",
                       elicitation=dict(r.get("elicitation") or {}),
                       threads="user", via_methods=via[o])
        else:
            rec.update(shared=shared, comment=f"F2: one `{o}` is used from {r.get('answer')} (usage:{o}); `{q.about}` is "
                                              f"reached from it", elicitation=dict(r.get("elicitation") or {}))
        if shared is True:
            rec.update(threads="user", via_methods=via[o],
                       comment=f"F2: one `{o}` is used from {r.get('answer')} (usage:{o}); the user's calls of "
                               f"{', '.join(m.rsplit('.', 1)[-1] for m in via[o])} reach `{q.about}`'s state on the "
                               f"caller's thread")
        rec["derived_from"] = [f"usage:{x}" for x, _ in why] + rec["derived_from"]
    # self-identity: usage:O asks the same question as Q(O) ("is one
    # O used from several threads?"), which a direct per-class answer settles
    # as-is. So an answered O settles its own question even when the
    # transitive rule above wants every reaching object answered (which can
    # want dozens of answers for a few given, and derive nothing). A
    # transitive True still wins over a self False: another threaded object
    # reaches the state (the reverse conflict is impossible: transitive False
    # needs all-none, which a self threads/both contradicts).
    by_owner = {}
    for q in facts.questions:
        if _SHARING_ID.match(q.id):
            by_owner.setdefault(q.about, q)
    for o, r in usage.items():
        q = by_owner.get(o)
        if q is None:
            continue
        if r.get("answer") == UNKNOWN:
            # usage:O unknown settles Q(O) as assumed shared; a transitive record already there wins
            rec = out.setdefault(o, {"question": q.question, "derived_from": []})
            if "shared" not in rec:
                rec.update(shared=UNKNOWN, comment=f"assumed shared (person unsure: usage:{o})",
                           elicitation=dict(r.get("elicitation") or {}))
                rec["derived_from"].append(f"usage:{o}")
            continue
        if r.get("answer") not in ("none", "loop", "threads", "both"):
            continue
        shared = r.get("answer") in ("threads", "both")
        rec = out.get(o)
        if rec is None:
            out[o] = {"question": q.question, "shared": shared,
                      "comment": f"F2: one `{o}` is used from {r.get('answer')} (usage:{o})",
                      "elicitation": dict(r.get("elicitation") or {}), "derived_from": [f"usage:{o}"]}
        elif "shared" not in rec or rec.get("shared") is shared:
            rec.update(shared=shared,
                       comment=f"F2: one `{o}` is used from {r.get('answer')} (usage:{o})",
                       elicitation=dict(r.get("elicitation") or {}))
            if f"usage:{o}" not in rec["derived_from"]:
                rec["derived_from"].append(f"usage:{o}")
        not_derived = [n for n in not_derived
                       if not (n.get("owner") == o and n.get("object") == o and o in out
                               and out[o].get("shared") is True)]
    return {"records": out, "not_derived": not_derived}
