"""Human-runnable reproducer outlines (T5): a model counterexample rendered as a recipe a
person can run, never a claim deixon ran it.

deixon is static-only: a ``ReproducerOutline`` is the bridge from a model trace to human or CI
verification, not a reproduction. Every outline carries the fixed ``NOT_RUN`` line, ``not_run`` is
``True`` by construction, and nothing here can serialize a runtime claim. When no honest isolated
repro exists, the outline is ``entry: none`` with a reason — an entry point is never invented.

The outline is a function of one schedule-carrying record (a static confirmation's ``to_dict()``,
or a reproduction's record): its ``schedule`` is the exact interleaving, its ``locations`` name
each step's code site, and its ``variables``/``assumptions``/``minimal_bounds`` supply the
concrete inputs and preconditions that are derivable. Anything not derivable is left out or
labelled, never guessed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

from .outline import outline_test

NOT_RUN = "Not run by deixon; a human/CI must execute this to confirm runtime behaviour."

FIELDS = ("entry", "preconditions", "schedule", "inputs", "observable", "not_run",
          "test_skeleton", "test_skeleton_language", "entry_none_reason")

#: the outline languages ``outline_test`` renders; anything else (``cpython2-gil``, ``unknown``,
#: ``none``, a Java tree with no runtime) falls back to a Python skeleton, never a crash.
_OUTLINE_LANGUAGES = frozenset({"python", "java", "go", "node", "lean"})


@dataclass
class ReproducerOutline:
    """One outline: entry, preconditions, the exact schedule, inputs, the expected observable, and
    a NOT EXECUTED test skeleton. ``not_run`` is always ``True``: it is the reason the field exists."""

    entry: str
    preconditions: list[str] = field(default_factory=list)
    schedule: list[dict] = field(default_factory=list)
    inputs: dict = field(default_factory=dict)
    observable: str = ""
    not_run: bool = True
    test_skeleton: str | None = None
    test_skeleton_language: str | None = None
    entry_none_reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def render(self) -> str:
        return render_outline(self.to_dict())


def _outline_language(runtime: str | None) -> str | None:
    if runtime in _OUTLINE_LANGUAGES:
        return runtime
    return "python"       # unknown / cpython2-gil / none: a Python skeleton, never a fabricated language


def _location_of(step: str, locations: Mapping[str, Any]) -> str:
    loc = locations.get(step)
    if loc is None:
        loc = next((v for k, v in locations.items()
                    if isinstance(k, str) and k.lower() == str(step).lower()), None)
    if not isinstance(loc, dict):
        return "location unknown"
    file, line, fn = loc.get("file"), loc.get("line"), loc.get("function")
    if not file:
        return f"{fn}" if fn else "location unknown"
    at = f"{file}:{line}" if line is not None else str(file)
    return f"{at} ({fn})" if fn else at


def _no_schedule_reason(record: Mapping[str, Any]) -> str:
    if record.get("subject"):
        return f"no model counterexample schedule was recorded for {record['subject']!r}"
    return "no model counterexample schedule was recorded for this finding"


def build(record: Any, *, language: str | None = None, runtime: str | None = None) -> ReproducerOutline:
    """One outline from a schedule-carrying record (a ``Confirmation.to_dict()`` or a reproduction).

    The schedule is the record's exact interleaving; each step keeps its thread, action and code
    location when the record bound one. The entry is the set of functions the steps' locations name
    — when none is named, the outline is ``entry: none`` with the reason, never a guessed API.
    """
    conf = record
    if not isinstance(conf, dict):
        to_dict = getattr(conf, "to_dict", None)
        conf = to_dict() if callable(to_dict) else {}
    if not isinstance(conf, dict):
        conf = {}
    sched = [p for p in (conf.get("schedule") or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
    locations = conf.get("locations") if isinstance(conf.get("locations"), dict) else {}
    steps: list[dict] = []
    functions: list[str] = []
    for i, p in enumerate(sched, 1):
        thread, step = str(p[0]), str(p[1])
        loc = _location_of(step, locations)
        fn = next((v.get("function") for v in [locations.get(step)] if isinstance(v, dict)), None)
        if fn is None:
            fn = next((v.get("function") for k, v in locations.items()
                       if isinstance(k, str) and k.lower() == step.lower() and isinstance(v, dict)), None)
        if fn and fn not in functions:
            functions.append(fn)
        steps.append({"index": i, "thread": thread, "step": step, "location": loc})
    if not steps:
        return entry_none(_no_schedule_reason(conf))
    if not functions:
        return entry_none(
            "the recorded schedule names no code entry point (none of its steps was bound to a code "
            "location); run confirm_counterexample to bind the trace's steps to code")
    entry = ", ".join(functions)
    preconditions: list[str] = []
    for a in conf.get("assumptions") or []:
        if a and str(a) not in preconditions:
            preconditions.append(str(a))
    inputs: dict = {"threads": sorted({st["thread"] for st in steps})}
    if conf.get("copies") is not None:
        inputs["copies"] = conf["copies"]
    if conf.get("minimal_bounds"):
        inputs["bounds"] = dict(conf["minimal_bounds"])
    if conf.get("runs") is not None:
        inputs["runs"] = conf["runs"]
    violated = str(conf.get("violated") or conf.get("property") or "")
    failures = conf.get("failures") or []
    if violated and failures:
        observable = f"{violated} ({failures[0]})"
    elif failures:
        observable = str(failures[0])
    else:
        observable = violated
    observable = observable or "the model's property is violated by this schedule"
    lang = language or _outline_language(runtime if runtime is not None else conf.get("runtime"))
    skeleton = outline_test(conf, lang) if lang else None
    return ReproducerOutline(entry=entry, preconditions=preconditions, schedule=steps, inputs=inputs,
                             observable=observable, not_run=True, test_skeleton=skeleton,
                             test_skeleton_language=lang, entry_none_reason=None)


def entry_none(reason: str) -> ReproducerOutline:
    """The honest no-isolated-repro path: an outline with no entry, and the reason there is none."""
    return ReproducerOutline(entry="none", not_run=True,
                             entry_none_reason=str(reason).strip() or None)


def validate(outline: Any) -> list[str]:
    """One gate for an outline record. The two things a caller cannot weaken are the honest
    ``entry: none`` path (a reason is required, so "none" can never mean "forgot to look") and the
    static-only rule (``not_run`` is always true)."""
    d = outline.to_dict() if isinstance(outline, ReproducerOutline) else dict(outline or {})
    causes: list[str] = []
    if d.get("entry") == "none":
        if not str(d.get("entry_none_reason") or "").strip():
            causes.append("entry 'none' needs a reason (the honest no-isolated-repro path)")
    elif not str(d.get("entry") or "").strip():
        causes.append("entry is empty; a reproducer outline names its entry point or says 'none'")
    if d.get("not_run") is not True:
        causes.append("a reproducer outline is never a runtime claim: not_run must be true")
    return causes


def render_outline(d: Mapping[str, Any]) -> str:
    """The fixed plain-language block, in the plan's order: entry, preconditions, the exact
    interleaving, inputs, the expected observable, the NOT RUN marker, then the test skeleton."""
    d = dict(d or {})
    entry = str(d.get("entry") or "")
    lines = ["Reproducer outline"]
    if entry == "none":
        lines.append("  entry: none")
        lines.append(f"  reason: {d.get('entry_none_reason') or '(no reason recorded)'}")
    else:
        lines.append(f"  entry: {entry}")
    if d.get("preconditions"):
        lines.append("  preconditions:")
        lines.extend(f"    - {p}" for p in d["preconditions"])
    else:
        lines.append("  preconditions: (none recorded)")
    if d.get("schedule"):
        lines.append("  schedule (exact interleaving from the model trace):")
        for st in d["schedule"]:
            loc = st.get("location") or ""
            lines.append(f"    {st.get('index', '?')}. {st.get('thread', '?')}: {st.get('step', '?')}"
                         + (f"  @ {loc}" if loc else ""))
    if d.get("inputs"):
        lines.append("  inputs/configuration:")
        for k, v in d["inputs"].items():
            lines.append(f"    - {k}: {v}")
    lines.append(f"  expected observable: {d.get('observable') or '(not derivable from the recorded trace)'}")
    lines.append(f"  {NOT_RUN}")
    skeleton = d.get("test_skeleton")
    if skeleton:
        lines.append("  minimal test skeleton (NOT EXECUTED):")
        lines.extend(f"    {line}" for line in str(skeleton).splitlines())
    return "\n".join(lines) + "\n"
