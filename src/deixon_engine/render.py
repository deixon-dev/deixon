"""Turn a TLC trace or an Alloy instance into something a person can read.

Domain wording is the agent's job; this produces the faithful skeleton it starts from:
each step's action, the code symbols the action models (@code), and what changed.
"""

from __future__ import annotations

from .checker.tlc import TLCRun
from .tla.text import TlaModule


def render_trace(run: TLCRun, mod: TlaModule | None = None) -> list[str]:
    lines: list[str] = []
    prev: dict[str, str] = {}
    for s in run.trace:
        code = ""
        if mod and (d := mod.definition(s.action)) and d.tags.code:
            code = f" [code: {', '.join(d.tags.code)}]"
        if s.action == "Init":
            vals = ", ".join(f"{k} = {v}" for k, v in s.values.items())
            lines.append(f"{s.index}. start: {vals}")
        elif s.action == "Stuttering":
            lines.append(f"{s.index}. nothing happens from here on (stuttering)")
        else:
            changes = [f"{k}: {prev.get(k, '?')} -> {v}" for k, v in s.values.items() if prev.get(k) != v]
            name = f"{s.action}({', '.join(s.args)})" if s.args else s.action
            lines.append(f"{s.index}. {name}{code}: " + ("; ".join(changes) if changes else "no visible change"))
        prev = {**prev, **s.values}
    if run.back_to_state:
        lines.append(f"then back to step {run.back_to_state}: the behaviour repeats forever")
    return lines


def render_instance(instance: dict) -> list[str]:
    lines = []
    for sig, atoms in sorted(instance.get("sigs", {}).items()):
        name = sig.split("/")[-1]
        lines.append(f"{name}: {', '.join(a[0] for a in atoms) or '(none)'}")
    for fld, tuples in sorted(instance.get("fields", {}).items()):
        name = fld.split("/")[-1]
        if tuples:
            lines.append(f"{name}: " + "; ".join(" -> ".join(t) for t in tuples))
    return lines
