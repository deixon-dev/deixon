"""A model the change leaves incomplete.

A spec (TLA+ or Alloy) in the repository cites functions with ``@code``. The state it is about is what those functions
write (outside construction). A function the change touched that the spec does not cite, and that writes that state
or calls a function that does, is a path the model does not have: the review says the model is incomplete for this
change. Its re-check staying clean says nothing about that path. A flag is not a finding: the agent adds the path to
the model as an operation and checks it again.
"""
from __future__ import annotations


def writes(fn: dict) -> set[str]:
    return {a["state"] for a in fn.get("accesses", ()) if a["rw"] == "write" and a.get("via") != "construction"}


def stale_models(cited: dict[str, set[str]], functions: dict, touched) -> list[dict]:
    """``cited``: spec (path relative to the root) -> the function names its ``@code`` tags resolve to;
    ``functions``: the head tree's facts rows. One entry per (spec, touched function)."""
    out = []
    for spec, names in sorted(cited.items()):
        state = set()
        for c in names:
            state |= writes(functions.get(c) or {})
        if not state:
            continue
        writers = {q for q, fn in functions.items() if writes(fn) & state}
        for t in sorted(set(touched) - set(names)):
            fn = functions.get(t)
            if fn is None:
                continue
            w = sorted(writes(fn) & state)
            calls = sorted({x for c in fn.get("calls", ()) for x in c.get("targets", ()) if x in writers and x != t})
            if not (w or calls):
                continue
            how = "; ".join(([f"writes {', '.join(w)}"] if w else []) + ([f"calls {', '.join(calls)}"] if calls else []))
            out.append({"model": spec, "function": t, "writes": w, "calls": calls,
                        "note": f"{spec} is incomplete for this change: {t} {how}, and the model does not name it"})
    return out
