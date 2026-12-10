#!/usr/bin/env python3
"""The site-count distribution `LOCATOR_PROBE_BUDGET` is set from (§2.3b, §9 item 4).

The design's budget of 24 is a **ceiling on unit size**, and §9 records it as unmeasured: "24 is
set by the first round's measured site distribution and no round has run".  This is that
measurement, run over a stated population with the contract's own encoder, so the number in
`src/deixon_engine/findings/probe-budget.yaml` is a reading of this command and not a hand count.

    python3 tools/measure_site_distribution.py                 # the table, and the derived value
    python3 tools/measure_site_distribution.py --at 18a66ed     # a git revision's file list, not the worktree
    python3 tools/measure_site_distribution.py --json           # the same, as JSON

Population: every function definition under the given roots, at this commit.  A site is §2.3b's
unit — one per statement and one per clause header — so `n` is "how many units could a confirmed
code-mode finding be minted on at budget n".
"""
from __future__ import annotations

import argparse
import ast
import bisect
import json
import math
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deixon_engine.findings import contract as C  # noqa: E402


def site_counts(paths: list[Path]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for path in paths:
        try:                                                  # a file this build cannot read is skipped, not guessed
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            tokens = C.tokenise(source)
        except (OSError, SyntaxError, UnicodeDecodeError, Exception):
            continue
        positions = sorted({a.pos for a in C.anchors(tokens, tree.body)})
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
                continue
            left = bisect.bisect_left(positions, (node.body[0].lineno, node.body[0].col_offset))
            right = bisect.bisect_right(positions, (node.end_lineno, node.end_col_offset))
            out.append((f"{path.relative_to(ROOT)}::{node.name}", right - left))
    return out


def summarise(counts: list[int]) -> dict:
    counts = sorted(counts)
    n = len(counts)

    def pct(p: float) -> int:
        return counts[min(n - 1, max(0, math.ceil(p * n) - 1))]

    return {"units": n, "min": counts[0], "median": statistics.median(counts),
            "mean": round(statistics.mean(counts), 2), "p75": pct(0.75), "p90": pct(0.90),
            "p95": pct(0.95), "p99": pct(0.99), "max": counts[-1],
            "over_24": sum(1 for c in counts if c > 24), "over_30": sum(1 for c in counts if c > 30),
            "over_40": sum(1 for c in counts if c > 40)}


def derived_value(summary: dict) -> int:
    """The rule the recording states, applied to the distribution: the p95 unit, rounded up to 6.

    A budget sets how many units the Python row can report on at all, so it is chosen where the
    tail starts rather than at the median; the rounding gives the recording a value a reader can
    recompute from the printed percentiles.
    """
    raw = summary["p95"]
    return int(math.ceil(raw / 6.0) * 6)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("roots", nargs="*", default=["src/deixon_engine", "tests"])
    ap.add_argument("--at", default=None, help="a git revision: measure the files that revision carries")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.at:
        listed = subprocess.run(["git", "ls-tree", "-r", "--name-only", args.at], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.split()
        paths = sorted(ROOT / p for p in listed
                       if p.endswith(".py") and any(p.startswith(root + "/") for root in args.roots))
    else:
        paths = sorted(p for root in args.roots for p in (ROOT / root).rglob("*.py"))
    pairs = site_counts(paths)
    summary = summarise([n for _, n in pairs])
    summary["files"] = len({p.split("::")[0] for p, _ in pairs})
    summary["derived"] = derived_value(summary)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        where = f"at {args.at}" if args.at else "at this worktree"
        print(f"population: every function definition under {', '.join(args.roots)} {where}")
        for k in ("files", "units", "min", "median", "mean", "p75", "p90", "p95", "p99", "max"):
            print(f"  {k:<8} {summary[k]}")
        for k in ("over_24", "over_30", "over_40"):
            print(f"  {k:<8} {summary[k]}  "
                  f"({100.0 * summary[k] / summary['units']:.1f}% of units yield no confirmable finding at that budget)")
    print(f"derived  {summary['derived']}  (ceil(p95/6)*6 — the rule the recording states)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
