"""Static test outlines: a confirmed-but-unexecuted finding rendered as a test sketch (OUT).

A finding that cites a static confirmation (no reproduction) carries
``outline``: the counterexample's schedule, the setup it names, and the
assertions it implies, in the tree's own language (pytest / JUnit-shape /
``testing``). Every outline is marked NOT EXECUTED and can never go red:
the Python sketch skips, the Go sketch skips, the Java sketch throws. The
developer decides whether to run it; the tool only presents it.

One shared confirmation record in, three small renderers out: the sections
are built once (`_sections`) and rendered per language, so no per-language
emitter modules.
"""

from __future__ import annotations

import re
from typing import Any

NOT_EXECUTED = "NOT EXECUTED"

_SCOPE = ("Found by reasoning + model checking and confirmed against the code "
          "without running it; whether to run it is the developer's call.")


def _ident(text: str, first_upper: bool = False) -> str:
    """A safe identifier chunk from free text (test/class names)."""
    words = re.findall(r"[A-Za-z0-9]+", str(text or ""))
    if not words:
        return "Property" if first_upper else "property"
    if first_upper:
        out = "".join(w[:1].upper() + w[1:] for w in words)
        return out if not out[:1].isdigit() else "T" + out
    out = "_".join(w.lower() for w in words)
    if out[:1].isdigit():
        out = "p_" + out
    return out


def _loc(loc: dict | None) -> str:
    if not isinstance(loc, dict):
        return "location unknown"
    file, line, fn = loc.get("file"), loc.get("line"), loc.get("function")
    if not file:
        return "location unknown"
    at = f"{file}:{line}" if line is not None else str(file)
    return f"{at} ({fn})" if fn else at


def _sections(conf: dict) -> dict[str, Any]:
    """The outline's data, once, from the shared confirmation record."""
    sched = [p for p in (conf.get("schedule") or []) if len(p) >= 2]
    locs = conf.get("locations") or {}
    if not isinstance(locs, dict):
        locs = {}
    steps = []
    for t, s, *_ in sched:
        loc = locs.get(s)
        if loc is None and isinstance(s, str):
            loc = next((v for k, v in locs.items()
                        if isinstance(k, str) and k.lower() == s.lower()), None)
        steps.append({"thread": str(t), "step": str(s), "at": _loc(loc),
                      "function": (loc or {}).get("function") if isinstance(loc, dict) else None})
    setup: list[str] = []
    for st in steps:
        if st["function"] and st["function"] not in setup:
            setup.append(st["function"])
    asserts = []
    for v in conf.get("variables") or []:
        if not isinstance(v, dict) or v.get("kind") in ("program-counter", "ghost", "model-only"):
            continue
        tags = ", ".join(v.get("tags") or []) or v.get("reason") or "untagged"
        asserts.append(f"{v.get('name', '?')} ({v.get('kind', '?')}: {tags})")
    caveats = []
    for key in ("assumptions", "not_checked", "uncertain", "depends_on"):
        for x in conf.get(key) or []:
            caveats.append(f"{key}: {x}")
    return {"id": conf.get("id", "?"), "subject": str(conf.get("subject", "?")),
            "violated": str(conf.get("violated") or conf.get("property") or "property"),
            "kind": conf.get("kind"), "kind_reason": conf.get("kind_reason"),
            # a review's model counterexample is not a static confirmation; it says so in the header
            "source": str(conf.get("source") or "static confirmation"), "scope": str(conf.get("scope") or _SCOPE),
            "steps": steps, "setup": setup, "asserts": asserts, "caveats": caveats}


def outline_test(conf: dict, language: str) -> str:
    """Render ``conf`` (a Confirmation record) as a test outline in ``language``
    (``python`` | ``java`` | ``go`` | ``node`` | ``lean``; anything else renders Python). Never
    raises on a thin record: missing sections become TODOs."""
    if not isinstance(conf, dict):
        to_dict = getattr(conf, "to_dict", None)
        conf = to_dict() if callable(to_dict) else {}
    if not isinstance(conf, dict):
        conf = {}
    s = _sections(conf)
    if language == "java":
        return _java(s)
    if language == "go":
        return _go(s)
    if language == "node":
        return _node(s)
    if language == "lean":
        return _lean(s)
    return _python(s)


def _node(s: dict) -> str:
    sched = "\n".join(f'  [{st["thread"]!r}, {st["step"]!r}],  // {st["at"]}' for st in s["steps"])
    sched = sched or "  // TODO(schedule): no counterexample schedule recorded"
    setup = "\n".join(f"//   {fn}" for fn in s["setup"]) or "//   TODO(setup): no setup named"
    asserts = "\n".join(f"    // - {a}" for a in s["asserts"]) or "    // TODO(assert): no variables recorded"
    caveats = "\n".join(f"// {c}" for c in s["caveats"])
    caveats = f"\n{caveats}" if caveats else ""
    kind = f"\n// kind: {s['kind']} ({s['kind_reason']})" if s["kind"] else ""
    name = _ident(s["violated"])
    return f'''// {s["subject"]}: test outline for {s["violated"]} ({s["source"]} {s["id"]}).
//
// {_head(s)}
// To run it, fill the TODOs and run with `node --test`.
const {{ describe, it }} = require("node:test");

// The counterexample order: [thread, step] with each step's code location.
const SCHEDULE = [
{sched}
];

// Objects under test (construct these in setup):
{setup}
{kind}{caveats}

describe("{name} counterexample order", () => {{
  it("replays the schedule", {{ skip: "static outline, not executed" }}, () => {{
    // TODO(setup): instantiate the objects above; drive one thread per id in
    // SCHEDULE order (workers via worker_threads, loop tasks via timers/promises),
    // pausing each at its listed code location.
    // TODO(assert): {s["violated"]} must hold; in particular:
{asserts}
    // It fails while the bug exists and passes once it is fixed.
  }});
}});
'''


def _lean(s: dict) -> str:
    sched = "\n".join(f'  [{st["thread"]!r}, {st["step"]!r}],  -- {st["at"]}' for st in s["steps"])
    sched = sched or "  -- TODO(schedule): no counterexample schedule recorded"
    setup = "\n".join(f"--   {fn}" for fn in s["setup"]) or "--   TODO(setup): no setup named"
    asserts = "\n".join(f"    -- - {a}" for a in s["asserts"]) or "    -- TODO(assert): no variables recorded"
    caveats = "\n".join(f"-- {c}" for c in s["caveats"])
    caveats = f"\n{caveats}" if caveats else ""
    kind = f"\n-- kind: {s['kind']} ({s['kind_reason']})" if s["kind"] else ""
    name = _ident(s["violated"])
    return f'''-- {s["subject"]}: test outline for {s["violated"]} ({s["source"]} {s["id"]}).
--
-- {_head(s)}
-- To run it, fill the TODOs below in a `lake exe` driver.
-- NOT EXECUTED: static outline, never run by deixon.

-- The counterexample order: [thread, step] with each step's code location.
-- SCHEDULE =
{sched}

-- Definitions under test (run these in setup):
{setup}
{kind}{caveats}

-- {name} counterexample order: replay the schedule.
-- TODO(setup): run one Task per id in SCHEDULE order (IO.asTask),
-- pausing each at its listed code location (Task.get to join).
-- TODO(assert): {s["violated"]} must hold; in particular:
{asserts}
-- It fails while the bug exists and passes once it is fixed.
'''


def _head(s: dict) -> str:
    return f"{NOT_EXECUTED}. {s['scope']}"


def _python(s: dict) -> str:
    sched = "\n".join(f'    ({st["thread"]!r}, {st["step"]!r}),  # {st["at"]}' for st in s["steps"])
    sched = sched or "    # TODO(schedule): no counterexample schedule recorded"
    setup = "\n".join(f"#   {fn}" for fn in s["setup"]) or "#   TODO(setup): no setup named"
    asserts = "\n".join(f"    # - {a}" for a in s["asserts"]) or "    # TODO(assert): no variables recorded"
    caveats = "\n".join(f"# {c}" for c in s["caveats"])
    caveats = f"\n{caveats}" if caveats else ""
    kind = f"\n# kind: {s['kind']} ({s['kind_reason']})" if s["kind"] else ""
    name = _ident(s["violated"])
    return f'''"""{s["subject"]}: test outline for {s["violated"]} ({s["source"]} {s["id"]}).

{_head(s)}"""''' + f'''

import pytest

# The counterexample order: (thread, step) with each step's code location.
SCHEDULE = [
{sched}
]

# Objects under test (construct these in setup):
{setup}
{kind}{caveats}


def test_{name}_counterexample_order():
    pytest.skip("static outline, not executed")
    # TODO(setup): instantiate the objects above; drive one thread per id in
    # SCHEDULE order, pausing each thread at its listed code location.
    # TODO(assert): {s["violated"]} must hold; in particular:
{asserts}
    # It fails while the bug exists and passes once it is fixed.
'''


def _java(s: dict) -> str:
    rows = [f'        "{st["thread"]}: {st["step"]}"' for st in s["steps"]]
    ats = [st["at"] for st in s["steps"]]
    sched = "\n".join(r + ("," if i < len(rows) - 1 else "") + f"  // {a}"
                      for i, (r, a) in enumerate(zip(rows, ats)))
    sched = sched or '        // TODO(schedule): no counterexample schedule recorded'
    setup = "\n".join(f"    //   {fn}" for fn in s["setup"]) or "    //   TODO(setup): no setup named"
    asserts = "\n".join(f"        // - {a}" for a in s["asserts"]) or "        // TODO(assert): no variables recorded"
    caveats = "\n".join(f"// {c}" for c in s["caveats"])
    caveats = f"\n{caveats}" if caveats else ""
    kind = f"\n// kind: {s['kind']} ({s['kind_reason']})" if s["kind"] else ""
    cls = _ident(s["subject"], first_upper=True) + "Outline"
    return f'''// {s["subject"]}: test outline for {s["violated"]} ({s["source"]} {s["id"]}).
//
// {_head(s)}
// To run it, wrap outline() in a JUnit @Test (left out: this file compiles
// with javac alone) and fill the TODOs.
import java.util.List;

public final class {cls} {{
    // The counterexample order: "thread: step" with each step's code location.
    static final List<String> SCHEDULE = List.of(
{sched}
    );

    // Objects under test (construct these in setup):
{setup}
{kind}{caveats}

    private {cls}() {{}}

    public static void outline() {{
        // TODO(setup): instantiate the objects above; drive one thread per id
        // in SCHEDULE order, pausing each thread at its listed code location.
        // TODO(assert): {s["violated"]} must hold; in particular:
{asserts}
        // It fails while the bug exists and passes once it is fixed.
        throw new UnsupportedOperationException("static outline, not executed");
    }}
}}
'''


def _go(s: dict) -> str:
    codes = [f'\t{{Thread: "{st["thread"]}", Step: "{st["step"]}"}},' for st in s["steps"]]
    width = max([len(c) for c in codes] or [0])
    sched = "\n".join(c.ljust(width) + f" // {st['at']}" for c, st in zip(codes, s["steps"]))
    sched = sched or "\t// TODO(schedule): no counterexample schedule recorded"
    setup = "\n".join(f"//   {fn}" for fn in s["setup"]) or "//   TODO(setup): no setup named"
    asserts = "\n".join(f"\t// - {a}" for a in s["asserts"]) or "\t// TODO(assert): no variables recorded"
    mid = ["// Objects under test (construct these in setup):\n" + setup]
    if s["kind"]:
        mid.append(f"// kind: {s['kind']} ({s['kind_reason']})")
    mid += [f"// {c}" for c in s["caveats"]]
    middle = "\n".join(mid)
    name = _ident(s["subject"] + " " + s["violated"], first_upper=True)
    return f'''// {s["subject"]}: test outline for {s["violated"]} ({s["source"]} {s["id"]}).
//
// {_head(s)}
package outline

import "testing"

type outlineStep struct {{
\tThread string
\tStep   string
}}

// The counterexample order with each step's code location.
var schedule = []outlineStep{{
{sched}
}}

{middle}

func Test{name}(t *testing.T) {{
\tt.Skip("static outline, not executed")
\t// TODO(setup): instantiate the objects above; drive one goroutine per id
\t// in schedule order with a WaitGroup, pausing each at its listed location.
\t// TODO(assert): {s["violated"]} must hold; in particular:
{asserts}
\t// It fails while the bug exists and passes once it is fixed.
}}
'''
