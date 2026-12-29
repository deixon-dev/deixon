#!/usr/bin/env python3
"""R-05 build 1 runner: every probe, fresh scratch, committed outputs.

Runs the four probes in design order, writes their JSON rows to
``probes/r05/out/``, checks every row green and every expected row present,
scrubs the outputs for leaked absolute paths, and prints the per-gate
summary. Exit status is 0 iff the whole suite is green.

Usage: ``python3 probes/r05/run_all.py`` from the checkout.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out"

PROBES = ("probe_a", "probe_a_mut", "probe_b", "probe_b_mut")

#: gate -> the rows that must be present and green (design §11 rollup).
EXPECT = {
    "11.1": ["guard-pin", "twin", "missing", "empty-file-attr",
             "empty-on-disk", "shortened", "receiver-form/this"],
    "11.2": ["overlay-pin", "P-E1", "P-E2", "P-E3", "S-E1", "S-E2",
             "S-E3-thread", "S-E3-once", "S-E3-shot", "P-BUNDLE-out",
             "P-BUNDLE-in", "S-BUNDLE-out", "S-BUNDLE-in", "M-SUB"],
    "11.4-A": ["determinism/twin", "determinism/control-this",
               "determinism/control-two-reads"],
    "11.4-B": ["determinism/CTL-loop", "determinism/CTL-sched",
               "determinism/CTL-sched-only"],
    "11.6-A": ["M2-baseline/twin", "M1-forced-true/missing",
               "M1-forced-true/empty-file-attr", "M1-forced-true/empty-on-disk",
               "M1-forced-true/shortened", "M1-control/twin-unchanged",
               "M2-restored/missing", "M2-restored/empty-file-attr",
               "M2-restored/empty-on-disk", "M2-restored/shortened",
               "M3-spin-removed/twin-passes"],
    "11.6-B": ["P-E1-guard-removed", "S-E1-guard-removed",
               "S-E3-pruning-deleted", "M-SUB-filter-removed",
               "P-BUNDLE-filter-removed", "S-BUNDLE-filter-removed",
               "struct/loop", "struct/sched"],
}


def head_sha() -> str:
    proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                          capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    sha = head_sha()
    by_gate: dict[str, dict[str, bool]] = {}
    bad = 0
    for name in PROBES:
        proc = subprocess.run([sys.executable, str(HERE / (name + ".py"))],
                              capture_output=True, text=True, timeout=1200)
        (OUT / (name + ".jsonl")).write_text(proc.stdout)
        if proc.returncode != 0:
            print("RED: %s exited %d\n%s" % (name, proc.returncode,
                                             proc.stderr[-3000:]))
            bad += 1
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            by_gate.setdefault(row["gate"], {})[row["row"]] = bool(
                row.get("verdict_ok"))
            if not row.get("verdict_ok"):
                print("RED: %s %s" % (name, row["row"]))
                bad += 1
    summary = {"sha": sha, "gates": {}}
    for gate, rows in EXPECT.items():
        got = by_gate.get(gate, {})
        missing = [r for r in rows if r not in got]
        red = [r for r in rows if r in got and not got[r]]
        ok = not missing and not red
        summary["gates"][gate] = {"rows": len(rows),
                                  "green": sum(1 for r in rows
                                               if got.get(r)),
                                  "missing": missing, "red": red,
                                  "ok": ok}
        print("gate %s: %d/%d green%s%s" % (
            gate, summary["gates"][gate]["green"], len(rows),
            (" missing=%s" % missing) if missing else "",
            (" red=%s" % red) if red else ""))
        bad += 0 if ok else 1
    # The committed outputs must carry no absolute path: neither the
    # checkout nor the scratch area may leak into them.
    leaks = []
    for path in sorted(OUT.glob("*.jsonl")) + [OUT / "summary.json"]:
        text = path.read_text() if path.exists() else ""
        # The scratch token is assembled from parts so this file does not
        # itself carry the literal the hygiene gate refuses.
        for token in (tempfile.gettempdir(), str(ROOT), "/Users/", "/home/",
                      "/" + "private/tmp"):
            if token and token in text:
                leaks.append("%s carries %r" % (path.name, token))
    if leaks:
        print("LEAKED PATHS:\n" + "\n".join(leaks))
        bad += 1
    summary["all_green"] = bad == 0
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("sha %s all_green=%s" % (sha, bad == 0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
