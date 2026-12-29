#!/usr/bin/env python3
"""R-05 build 1a: the shadow trace (§11.1 — every A shape answers both ways).

For each of the four unreadable-source shapes the row quotes the shaped
verdict beside the readable twin's, with the shadowed/own-read triple and a
settrace quote of the deciding lines. A shape passes here where the twin
refuses, with ``shadowed=False`` deciding, iff the fail-open confirms.

Usage: ``python3 probes/r05/probe_a.py`` from the checkout. Prints JSON rows;
exit status is 0 iff every row's ``verdict_ok`` holds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from a_shapes import (GUARD_FIRST, REG_TEXT, THIS_REG_TEXT, direct, fresh_root,  # noqa: E402
                      lay_out, make_table, pin_guard, plain_source, short_source,
                      trace_shadow, twin_source, verdict)

SHAPES = (
    ("twin", twin_source(), {}),
    ("missing", None, {}),
    ("empty-file-attr", twin_source(), {"publish_file": ""}),
    ("empty-on-disk", "", {}),
    ("shortened", short_source(), {}),
)


def run_case(name: str, source: str | None, kw: dict) -> dict:
    root = fresh_root("a-" + name)
    lay_out(root, source)
    fns = make_table(**kw)
    got = verdict(root, fns)
    shadowed, own, after = direct(root, fns)
    hits, value = trace_shadow(root, fns)
    return {
        "row": name, "passed": got.passed, "evidence": got.evidence,
        "missing": got.missing, "shadowed": shadowed, "own_read": own,
        "after_accesses": after, "shadow_value": value,
        "guard_lines_hit": [n for n in (GUARD_FIRST, GUARD_FIRST + 1,
                                        GUARD_FIRST + 2) if n in hits],
        "all_lines_hit": hits,
    }


def main() -> int:
    pin = pin_guard()
    print(json.dumps({"gate": "11.1", "row": "guard-pin", "pin": pin,
                      "verdict_ok": pin["pinned"]}))
    if not pin["pinned"]:
        return 1
    rows = [run_case(name, source, kw) for name, source, kw in SHAPES]
    twin = rows[0]
    twin_ok = (twin["passed"] is False and twin["shadowed"] is True
               and twin["own_read"] == -1
               and (GUARD_FIRST + 2) not in twin["all_lines_hit"])
    twin.update({"gate": "11.1", "expect": False, "verdict_ok": twin_ok})
    print(json.dumps(twin))
    bad = 0 if twin_ok else 1
    for row in rows[1:]:
        confirmed = (
            row["passed"] is True                      # passes where the twin refuses
            and twin["passed"] is False
            and row["shadowed"] is False               # the default decides
            and row["shadow_value"] is False
            and row["guard_lines_hit"] == [GUARD_FIRST, GUARD_FIRST + 1,
                                           GUARD_FIRST + 2]
            and row["own_read"] == 1                   # the spin row excluded
            and row["after_accesses"] == []
            and twin["after_accesses"] != []           # the twin refused on the spin
        )
        row.update({"gate": "11.1", "twin_passed": twin["passed"],
                    "twin_after": twin["after_accesses"],
                    "finding": "confirmed" if confirmed else "NOT-CONFIRMED",
                    "verdict_ok": confirmed})
        print(json.dumps(row))
        bad += 0 if confirmed else 1
    # The this-written control belongs to §11.4 but is quoted here for §8.3:
    # a bare receiver reaches the default, a this-written one never does.
    root = fresh_root("a-control-this")
    lay_out(root, twin_source())
    fns = make_table(reg_text=THIS_REG_TEXT)
    hits, value = trace_shadow(root, fns, THIS_REG_TEXT)
    early_out = (GUARD_FIRST + 2) not in hits and value is False
    print(json.dumps({"gate": "11.1", "row": "receiver-form/this",
                      "shadow_value": value, "guard_return_hit":
                      (GUARD_FIRST + 2) in hits, "verdict_ok": early_out}))
    return bad + (0 if early_out else 1)


if __name__ == "__main__":
    sys.exit(main())
