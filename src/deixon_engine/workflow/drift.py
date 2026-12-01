"""Per-action drift checks over a bound specs-R (S3b+S3c).

For each bound action: the model's guard conjuncts against the code's guards at the
action's effect point (its last ``@at`` line; the branch-note logic in ``branches.py``,
promoted from a note to a candidate), the action's primed variables against
``CodeQueries.writes`` through each variable's binding, and atomicity (S3c): an action
whose binding spans two or more ``@at`` lines, or whose region reads before it writes,
is ``splittable`` when the runtime can switch between the read and the write and no
lock covers both. Unbound actions become ``not-implemented`` candidates.

An "unknown" answer stays a candidate marked uncertain, never dropped (a false positive is preferred
to a missed true one). Every candidate carries the assumptions its answer
rests on. Per-action checks are local: a race between two actions that are each atomic
is covered at S5 and by S3e, and the report says so.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from ..errors import Refusal
from .binding import check_binding, language_of

KINDS = ("guard-missing", "guard-differs", "write-missing", "write-extra", "splittable",
         "not-implemented")

#: Lock coverage is by lock id held at the two points. Two separate acquisitions of one
#: lock are not distinguished: the assumption is stated on every atomicity answer.
LOCK_ASSUMPTION = ("lock coverage is by lock id held at the read and write points; two "
                   "separate acquisitions of one lock are not distinguished")

#: Read-before-write shapes are same-function only: lines order nothing across functions.
#: Bindings that span functions locate their steps with two @at tags instead.
REGION_ASSUMPTION = ("read-before-write shapes are same-function only; cross-function "
                     "splits need two @at tags")


class DriftRefused(Refusal):
    """The drift check was refused: an input is missing or unusable."""


def queries_for(root: Path, language: str):
    """(query object, confirm-style code or None). Python builds the code index and the
    concurrency facts; the others read their extractor's raw layer. Refuses a text-read
    Lean tree: every drift path (splits, resolution, hooks, MCP) funnels through here,
    so all of them surface the refusal instead of checking against weak rows."""
    if language == "java":
        from ..queries import JavaQueries
        return JavaQueries(root), None
    if language == "go":
        from ..queries import GoQueries
        return GoQueries(root), None
    if language == "node":
        from ..queries import NodeQueries
        return NodeQueries(root), None
    if language == "lean":
        from ..index.lean_text import is_weak_raw
        from ..queries import LeanQueries
        q = LeanQueries(root)
        if is_weak_raw(q.r.raw):
            raise DriftRefused("these facts were read as text (weak grade): drift needs elaborated "
                               "facts — have the tree's owner export them (option D step 2) and re-run")
        return q, None
    from ..confirm import _Code
    from ..index.concurrency import concurrency_facts
    from ..index.python import build_index
    from ..queries import PythonQueries
    index = build_index(root)
    code = _Code(index, concurrency_facts(index))
    return PythonQueries(code), code


def runtime_for(root: Path, service: str | None, profile: str | None) -> tuple[object, str]:
    """(deployment model or None, python runtime). An explicit service/profile names a
    stored model; without them the runtime is unknown and Python is judged under GIL
    thread rules, stated as an assumption."""
    from ..deploy.model import python_runtime
    if service is None:
        return None, "unknown"
    from ..deploy.store import DeploymentStore
    model = DeploymentStore(str(root)).load(service, profile)
    return model, python_runtime(model)


def _effect_at(action: dict) -> dict | None:
    """The @at the guards and writes are read at: the last tag (the action's effect)."""
    return action["at"][-1] if action["at"] else None


def _function_of(q, action: dict, effect: dict | None) -> str | None:
    if effect is not None and effect.get("function"):
        return effect["function"]
    for ref in action["code"]:
        if q.is_function(ref):
            return ref
    return None


def _guard_candidates(q, mod, bound: list[dict], spec: str) -> tuple[list[dict], dict]:
    """Branch notes promoted to candidates, plus uncertain ones where the check
    cannot run (no @at line, or a constrained variable with no binding)."""
    from ..branches import _mapped_fields, _model_guard, branch_notes
    cands, detail = [], {}
    located, unlocated = [], []
    for a in bound:
        e = _effect_at(a)
        (located if e is not None and e.get("function") else unlocated).append(a)
    for a in unlocated:
        why = "no @at line" if not _effect_at(a) else "the @at line is in no function"
        cands.append({"kind": "guard-missing", "action": a["action"], "req": a["req"],
                      "location": {"spec": spec}, "blocking": True, "uncertain": True,
                      "reason": f"{why}: the code's guards cannot be compared",
                      "assumptions": []})
        detail[a["action"]] = {"result": "uncertain", "reason": why}
    answerable = []
    for a in located:
        e = _effect_at(a)
        try:
            q.guards(e["function"], e["line"])
        except NotImplementedError:
            cands.append({"kind": "guard-missing", "action": a["action"], "req": a["req"],
                          "location": {"file": e["file"], "line": e["line"]},
                          "blocking": True, "uncertain": True,
                          "reason": "the language answers no guards; unchecked",
                          "assumptions": []})
            detail[a["action"]] = {"result": "uncertain", "reason": "no guards answered"}
        else:
            answerable.append(a)
    by_step = {a["action"].lower(): a for a in answerable}
    steps = [SimpleNamespace(k=i, thread="drift", step=name, action=a["action"])
             for i, (name, a) in enumerate(by_step.items())]

    def _located(step: str):
        a = by_step[step]
        e = _effect_at(a)
        return e["file"], e["line"], e["function"]

    notes = branch_notes(q, mod, steps, _located)["notes"] if steps else []
    seen = set()
    for n in notes:
        a = next(x for x in located if x["action"] == n["action"])
        e = _effect_at(a)
        loc = {"file": e["file"], "line": e["line"]}
        if n["status"] == "model-only":
            cands.append({"kind": "guard-missing", "action": n["action"], "req": a["req"],
                          "variable": n["variable"], "fields": n["fields"],
                          "conjunct": n["conjunct"], "location": loc, "blocking": True,
                          "uncertain": False,
                          "reason": f"the model constrains {n['variable']} "
                                    f"({n['conjunct']} over {', '.join(n['fields'])}), which the "
                                    f"code never tests at {loc['file']}:{loc['line']}",
                          "assumptions": []})
        else:
            cands.append({"kind": "guard-differs", "action": n["action"], "req": a["req"],
                          "guard": n["guard"], "fields": n["fields"], "location": loc,
                          "blocking": False, "uncertain": False,
                          "reason": f"the code tests {', '.join(n['fields'])} "
                                    f"({n['guard']}), which no model conjunct constrains: the code "
                                    f"is stricter here (strengthening)",
                          "assumptions": []})
        seen.add(n["action"])
    fields_of = _mapped_fields(mod, "pc")
    ghosts = mod.ghosts()
    for a in answerable:
        for conj, vs in _model_guard(mod, a["action"], "pc"):
            for v in sorted(vs - set(fields_of) - ghosts):
                cands.append({"kind": "guard-missing", "action": a["action"], "req": a["req"],
                              "variable": v, "conjunct": conj,
                              "location": {"file": _effect_at(a)["file"],
                                           "line": _effect_at(a)["line"]},
                              "blocking": True, "uncertain": True,
                              "reason": f"variable {v} has no @code binding: the conjunct "
                                        f"({conj}) cannot be checked",
                              "assumptions": []})
                seen.add(a["action"])
    for a in answerable:
        kinds = sorted({c["kind"] + ("?" if c["uncertain"] else "") for c in cands
                        if c["action"] == a["action"]})
        detail[a["action"]] = {"result": "match" if not kinds else ",".join(kinds)}
    return cands, detail


def _write_candidates(q, mod, bound: list[dict], variables: dict, spec: str) -> tuple[list[dict], dict]:
    """The action's primed variables against the region's writes through each variable's
    binding; writes to bound state the action does not prime are extra. Ghost variables
    never bind, so they are skipped, never uncertain."""
    from ..tla.text import primed_variables
    cands, detail = [], {}
    ghosts = mod.ghosts()
    for a in bound:
        effect = _effect_at(a)
        fn = _function_of(q, a, effect)
        loc = {"file": effect["file"], "line": effect["line"]} if effect else {"spec": spec}
        primed = primed_variables(mod.definitions[a["action"]].body)
        if fn is None or not q.is_function(fn):
            cands.append({"kind": "write-missing", "action": a["action"], "req": a["req"],
                          "location": loc, "blocking": True, "uncertain": True,
                          "reason": "no function located: the model's writes are unverified",
                          "assumptions": []})
            detail[a["action"]] = {"result": "uncertain", "reason": "no function located"}
            continue
        found = []
        for var in sorted(primed - ghosts):
            refs = [r for r in variables.get(var, []) if not r.startswith("sql:")]
            if var not in variables:
                cands.append({"kind": "write-missing", "action": a["action"], "req": a["req"],
                              "variable": var, "location": loc, "blocking": True,
                              "uncertain": True,
                              "reason": f"variable {var} has no @code binding: its write "
                                        "cannot be checked",
                              "assumptions": []})
                found.append("write-missing?")
            elif any(r.startswith("sql:") for r in variables[var]) and not refs:
                cands.append({"kind": "write-missing", "action": a["action"], "req": a["req"],
                              "variable": var, "location": loc, "blocking": True,
                              "uncertain": True,
                              "reason": f"variable {var} binds database state "
                                        f"({', '.join(variables[var])}), which region writes do "
                                        "not track: unverified",
                              "assumptions": []})
                found.append("write-missing?")
            elif not any(q.writes(fn, r) for r in refs):
                cands.append({"kind": "write-missing", "action": a["action"], "req": a["req"],
                              "variable": var, "location": loc, "blocking": True,
                              "uncertain": False,
                              "reason": f"the model primes {var} but {fn} never writes "
                                        f"{' or '.join(refs)}",
                              "assumptions": []})
                found.append("write-missing")
        for var in sorted(set(variables) - primed):
            refs = [r for r in variables[var] if not r.startswith("sql:")]
            sites = [s for r in refs for s in q.writes(fn, r)]
            if sites:
                s = sorted(sites, key=lambda x: (x.file, x.line))[0]
                cands.append({"kind": "write-extra", "action": a["action"], "req": a["req"],
                              "variable": var, "location": {"file": s.file, "line": s.line},
                              "blocking": True, "uncertain": False,
                              "reason": f"{fn} writes {var} at {s.file}:{s.line}, which "
                                        f"{a['action']} does not prime",
                              "assumptions": []})
                found.append("write-extra")
        detail[a["action"]] = {"result": "match" if not found else ",".join(sorted(set(found)))}
    return cands, detail


def _read_write_pair(q, fn: str, refs: list[str]) -> tuple | None:
    """The earliest same-function (read site, write site) pair over the bound states: a
    read strictly before a write of one state in one function. Cross-function pairs are
    not ordered by lines (REGION_ASSUMPTION)."""
    best = None
    for ref in refs:
        by_fn: dict[str, dict[str, list]] = {}
        for s in q.reads(fn, ref):
            by_fn.setdefault(s.function, {}).setdefault("reads", []).append(s)
        for s in q.writes(fn, ref):
            by_fn.setdefault(s.function, {}).setdefault("writes", []).append(s)
        for rows in by_fn.values():
            for r in rows.get("reads", []):
                after = [w for w in rows.get("writes", []) if w.line > r.line]
                if after:
                    w = min(after, key=lambda x: x.line)
                    if best is None or (r.line, w.line) < (best[0].line, best[1].line):
                        best = (r, w)
    return best


def _atomicity_candidates(q, code, bound: list[dict], variables: dict, runtime: str,
                          spec: str, mod=None) -> tuple[list[dict], dict]:
    """S3c: a binding that spans two @at lines, or a region that reads before it writes,
    is splittable when the runtime can switch between the points and no lock covers both.
    Read-only actions never split: torn reads are the writer's atomicity to fix."""
    from ..tla.text import primed_variables
    cands, detail = [], {}
    gil_default = runtime == "unknown"
    for a in bound:
        if mod is not None and not primed_variables(mod.definitions[a["action"]].body):
            detail[a["action"]] = {"result": "read-only"}
            continue
        refs = [r for vs in variables.values() for r in vs if not r.startswith("sql:")]
        fn = _function_of(q, a, _effect_at(a))
        pair, basis, rfile, wfile = None, "", "", ""
        ats = a["at"]
        if len(ats) >= 2 and (ats[0]["file"], ats[0]["line"]) != (ats[-1]["file"], ats[-1]["line"]):
            r, w = ats[0], ats[-1]
            if r.get("function") and w.get("function"):
                pair = (r["function"], r["line"], w["function"], w["line"])
                rfile, wfile, basis = r["file"], w["file"], "two @at lines"
        searched_region = False
        if pair is None and fn is not None and q.is_function(fn):
            searched_region = True
            span = _read_write_pair(q, fn, refs)
            if span is not None:
                r, w = span
                pair = (r.function, r.line, w.function, w.line)
                rfile, wfile, basis = r.file, w.file, "region reads before it writes"
        if pair is None:
            if fn is None:
                cands.append({"kind": "splittable", "action": a["action"], "req": a["req"],
                              "location": {"spec": spec}, "blocking": True, "uncertain": True,
                              "reason": "no located steps and no function: atomicity unchecked",
                              "assumptions": []})
                detail[a["action"]] = {"result": "uncertain", "reason": "no located steps"}
            else:
                extra = [REGION_ASSUMPTION] if searched_region else []
                detail[a["action"]] = {"result": "no-split-shape", "assumptions": extra}
            continue
        rfn, rl, wfn, wl = pair
        held_r = set(q.held_at(rfn, rl)[0])
        held_w = set(q.held_at(wfn, wl)[0])
        common = held_r & held_w
        loc = {"file": wfile, "line": wl}
        scope_note = [REGION_ASSUMPTION] if basis == "region reads before it writes" else []
        if common:
            detail[a["action"]] = {"result": "covered", "locks": sorted(common),
                                   "assumptions": [LOCK_ASSUMPTION] + scope_note}
            continue
        maybe = (set(q.held_at(rfn, rl)[1]) | held_r) & (set(q.held_at(wfn, wl)[1]) | held_w)
        points = {"read": {"file": rfile, "line": rl, "function": rfn},
                  "write": {"file": wfile, "line": wl, "function": wfn}}
        if maybe - common:
            cands.append({"kind": "splittable", "action": a["action"], "req": a["req"],
                          "location": loc, "points": points, "blocking": True,
                          "uncertain": True,
                          "reason": f"a lock ({', '.join(sorted(maybe - common))}) may cover "
                                    f"both points: possibly atomic",
                          "assumptions": [LOCK_ASSUMPTION] + scope_note})
            detail[a["action"]] = {"result": "uncertain", "reason": "possibly covered"}
            continue
        if q.language in ("java", "go", "node", "lean"):
            sw, why = q.interleaving_point(f"{rfn}:{rl}", f"{wfn}:{wl}")
            sw = bool(sw)
        elif runtime == "cpython-free-threaded":
            sw, why = True, "free-threaded: any two statements may interleave"
        elif runtime == "cpython2-gil":
            sw, why = True, "Python 2 with the GIL switches threads between any two bytecodes"
        elif runtime == "pypy":
            sw, why = None, "PyPy's thread switch points are not modelled"
        else:
            from ..confirm import _switch
            sw, why = _switch(code, (rfn, rl), (wfn, wl), "threads")
        assume = [LOCK_ASSUMPTION] + scope_note
        if q.language == "python":
            assume.append(f"judged under {runtime if not gil_default else 'unknown runtime'}")
        if sw is True:
            cands.append({"kind": "splittable", "action": a["action"], "req": a["req"],
                          "location": loc, "points": points, "blocking": True,
                          "uncertain": False,
                          "reason": f"{basis}: the runtime can switch between {rfn}:{rl} "
                                    f"and {wfn}:{wl} ({why})",
                          "assumptions": assume})
            detail[a["action"]] = {"result": "splittable", "assumptions": assume}
        elif sw is None:
            cands.append({"kind": "splittable", "action": a["action"], "req": a["req"],
                          "location": loc, "points": points, "blocking": True,
                          "uncertain": True,
                          "reason": f"{basis}: the switch analysis is undecided ({why})",
                          "assumptions": assume})
            detail[a["action"]] = {"result": "uncertain", "reason": why}
        elif gil_default and q.language == "python":
            # confirm's "depends": no GIL switch point, but the runtime is unknown and
            # free-threaded Python would interleave. An unknown stays a candidate.
            cands.append({"kind": "splittable", "action": a["action"], "req": a["req"],
                          "location": loc, "points": points, "blocking": True,
                          "uncertain": True,
                          "reason": f"{basis}: no GIL switch point between {rfn}:{rl} and "
                                    f"{wfn}:{wl} ({why}), but the runtime is unknown: pass "
                                    "service/profile with a stored runtime to judge it",
                          "assumptions": assume})
            detail[a["action"]] = {"result": "uncertain", "reason": "runtime unknown"}
        else:
            detail[a["action"]] = {"result": "no-switch-point", "reason": why,
                                   "assumptions": assume}
    return cands, detail


def drift_check(root: str | Path, module: str | Path, cfg: str | Path,
                service: str | None = None, profile: str | None = None,
                alloy_model: str | Path | None = None) -> dict:
    """Check the code against a bound specs-R for drift (S3b+S3c). Returns the drift
    candidates (each with its kind, action, requirement ids, location, reason, blocking
    flag and stated assumptions), the per-action check record, and the unbound code that
    feeds S3e. Refuses on an unusable input; an unresolvable binding refuses through
    ``check_binding``. Checks are per action: cross-action interleavings are checked by
    the golden properties (S5) and by S3e for unbound code. ``alloy_model`` (or the
    hand-off record's when omitted) resolves Alloy @code and surfaces unbound Alloy
    elements as not-implemented candidates; whether the code's structure still
    satisfies the Alloy facts is not checked."""
    from ..tla.text import load_module
    from .active import load_active
    root = Path(root)
    for label, p in (("specs-R module", Path(module)), ("specs-R cfg", Path(cfg))):
        if not p.is_file():
            raise DriftRefused(f"{label} is not a file: {p}")
    if (service is None) != (profile is None):
        raise DriftRefused("pass both service and profile, or neither")
    am = alloy_model
    if am is None:
        rec = load_active(root)
        am = rec.get("alloy") if rec else None
    binding = check_binding(root, module, cfg, am)
    language = language_of(root)
    q, code = queries_for(root, language)
    _, runtime = runtime_for(root, service, profile)
    mod = load_module(module)
    spec = str(Path(module))
    bound = [a for a in binding["actions"]
             if a["action"] in set(binding["bound"])]
    cands, g_detail = _guard_candidates(q, mod, bound, spec)
    wc, w_detail = _write_candidates(q, mod, bound, binding["variables"], spec)
    cands += wc
    ac, a_detail = _atomicity_candidates(q, code, bound, binding["variables"], runtime, spec,
                                         mod)
    cands += ac
    checked = []
    for a in binding["actions"]:
        if a["action"] not in set(binding["bound"]):
            checked.append({"action": a["action"], "status": "unbound"})
            continue
        checked.append({"action": a["action"], "guards": g_detail[a["action"]],
                        "writes": w_detail[a["action"]], "atomicity": a_detail[a["action"]]})
    for u in binding["unbound_actions"]:
        line = mod.definitions[u["action"]].line
        cands.append({"kind": "not-implemented", "action": u["action"], "req": u["req"],
                      "location": {"spec": spec, "line": line}, "blocking": True,
                      "uncertain": False,
                      "reason": f"{u['action']} carries {', '.join(u['req'])} but no binding "
                                "says where the code implements it",
                      "assumptions": []})
    if binding["alloy"]:
        for u in binding["alloy"]["unbound_elements"]:
            cands.append({"kind": "not-implemented", "action": u["paragraph"], "req": u["req"],
                          "location": {"spec": str(am), "line": u["line"]}, "blocking": True,
                          "uncertain": False,
                          "reason": f"Alloy {u['kind']} {u['paragraph']} carries "
                                    f"{', '.join(u['req'])} but no @code says where the code "
                                    "implements it",
                          "assumptions": []})
    cands.sort(key=lambda c: (c["action"], c["kind"]))
    from .s3e import s3e_check
    return {"actions": binding["actions"], "candidates": cands, "checked": checked,
            "unbound_code": binding["unbound_code"], "variables": binding["variables"],
            "runtime": runtime, "language": language,
            "s3e": s3e_check(root, binding),
            "scope": ("checked per action; cross-action interleavings checked by the golden "
                      "properties (S5) and by S3e for unbound code")}
