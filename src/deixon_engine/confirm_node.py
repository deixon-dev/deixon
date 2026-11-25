"""Static confirmation of a TLC counterexample on Node code.

The shared query-driven confirmation (``confirm_java.confirm_through_queries``), answered for Node by
``queries.NodeQueries``: same checks, Node's tag, the Node memory model. ``@at``
locations resolve fragments everywhere and ``within`` through ``index/node_ranges`` (comment-skipping for
JS/TS is not built, so a fragment repeated in a comment still needs ``occurrence``).

Kind: the whole-call re-check with Node-built inputs — ``fn_of`` from step points,
``related`` from callers both ways, loop tasks from contexts (any worker context makes a
thread), loop bounds from each task function's awaits. One loop's tasks that the re-check
calls race or undetermined are relabelled ``ordering`` (a single thread
needs no OS preemption). No plain-order refinement in v0 (a one-caller-reachable loop
failure stays ``ordering``); parked tasks are not counted as threads.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from .confirm import Confirmation, _entered_labels, _guard_labels, _whole_calls_kind, schedule_of
from .confirm_java import confirm_through_queries
from .queries import NMM, CodeQueries

_NODE_LOOP = "node-loop"

# Context-id prefixes that run on an OS thread of their own (Worker starts; a library's own
# thread). Anything else (caller, or no context at all) runs on the loop. A thread with no
# known function is a thread (fail safe: never call an unknown thread a loop task).
_THREAD_CTX = ("thread:", "pool:", "callback:")


def _fn_of(q: CodeQueries, mod, points: dict) -> dict[str, str]:
    out = {}
    for n, d in mod.definitions.items():
        codes = [c for c in (d.tags.code if d.tags else []) if q.is_function(c)]
        if codes:
            out[n] = q.name(codes[0])
            continue
        loc = points.get(n.lower()) if points else None
        if loc is None:
            continue
        f = q.function_at(loc.file, loc.line) if hasattr(q, "function_at") else None
        if f is not None:
            out[n] = f
    return out


def _is_loop_task(q: CodeQueries, fn_of: dict[str, str], steps, thread: str) -> bool:
    fns = {fn_of[a] for a in {st.action for st in steps if st.thread == thread} if a in fn_of}
    if not fns:
        return False
    for f in fns:
        for c in q.contexts(f):
            if c.split(":")[0] + ":" in _THREAD_CTX:
                return False
    return True


def _node_loop_bounds(q: CodeQueries, mod, fn_of: dict[str, str], pc_var: str, loop_threads: set[str],
                      steps) -> dict[str, str]:
    """v0: every label entered+left by an action whose function has awaits, for loop tasks only.
    Over-approximates suspension points (Python maps spans precisely); loop-task verdicts lean
    ordering/deterministic and never invent a race."""
    if not loop_threads:
        return {}
    out = {}
    awaits = getattr(q, "awaits", None)
    for n, d in mod.definitions.items():
        f = fn_of.get(n)
        if f is None or not callable(awaits) or not awaits(f):
            continue
        if not any(st.thread in loop_threads and st.action == n for st in steps):
            continue
        labels = (_entered_labels(d.body or "", pc_var) or set()) | _guard_labels(mod, pc_var, n)
        for lab in sorted(labels):
            out.setdefault(lab, f"{f} has awaits: a loop task may suspend inside its call here")
    return out


def _node_kind(q: CodeQueries, run, spec: Path, cfg: Path, mod, pc_var: str) -> tuple[str | None, str, list]:
    """The kind of a confirmed Node counterexample, decided in the model like Python's."""
    steps = schedule_of(run, mod, pc_var=pc_var)
    threads = sorted({st.thread for st in steps})
    root = getattr(q, "root", None)
    points = {}
    if root is not None:
        from .trace.points import PointError, step_points
        try:
            points = step_points(root, spec, mod)
        except PointError:
            points = {}
    fn_of = _fn_of(q, mod, points)
    callers = getattr(q, "callers", None)
    nm = getattr(q, "name", lambda f: f)

    def related(a: str, b: str) -> bool:
        if a == b:
            return True
        if not callable(callers):
            return False
        qa, qb = nm(a), nm(b)
        return any(s.function == qa for s in callers(b)) or any(s.function == qb for s in callers(a))

    loop_tasks = {t for t in threads if _is_loop_task(q, fn_of, steps, t)}
    one_loop = bool(threads) and loop_tasks == set(threads)
    bounds = _node_loop_bounds(q, mod, fn_of, pc_var, loop_tasks, steps)
    index = SimpleNamespace(root=Path(root)) if root is not None else SimpleNamespace(root=Path(spec).parent)
    ck = _whole_calls_kind(spec, cfg, run, mod, pc_var, threads, fn_of, related, index,
                           step_actions={st.action for st in steps}, loop_bounds=bounds)
    kind, reason, order = ck["kind"], ck["reason"], ck.get("order") or []
    if one_loop and kind in ("race", "undetermined"):
        kind, order = "ordering", []
        inner = ck["reason"] if ck["reason"].startswith(ck["kind"]) else f"{ck['kind']}: {ck['reason']}"
        reason = (f"tasks of one Node event loop interleave only at their awaits ({len(bounds)} suspendable "
                  f"labels): the failure needs no thread switch the runtime chooses, only the loop's order of "
                  f"ready tasks (the whole-call re-check, where a task suspending inside its call counts as a "
                  f"switch: {inner})")
    return kind, reason, order


def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,
                           pc_var: str = "pc") -> Confirmation:
    """The Node entry: the shared query-driven confirmation with Node's tag, memory model and kind note."""
    out = confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="node", memmodel=NMM,
                                  kind_note="not decided for Node: the whole-call re-check is Python's")
    if out.verdict == "confirmed":
        from .tla.text import load_module
        mod = load_module(spec)
        out.kind, out.kind_reason, out.kind_order = _node_kind(q, run, Path(spec), Path(cfg), mod, pc_var)
    return out
