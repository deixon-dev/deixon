#!/usr/bin/env python3
"""R-05 build 1b, mutations (§11.3-B, §11.6-B — the defaults shown deciding).

Each §6.1-B row copies the engine to scratch, applies one text patch
(asserted unique — the build tree is never touched), and runs the row's
bundle on the copy in a subprocess. The P-E1 row is taken in its
FM-stop-trace form: guard removed → the bundle proceeds past :11810
(the outcome form is unreproducible: P-E2 returns the identical empty
pair, so both outcomes are recorded to show it). The structure rows
re-run the B controls with their loop/dispatch structure deleted.

Usage: ``python3 probes/r05/probe_b_mut.py`` from the checkout. Prints JSON
rows; exit status is 0 iff every row's ``verdict_ok`` holds.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import probe_b  # noqa: E402

PATCHES = {
    "bm-p-e1": ("        if not sites and not registry:\n"
                "            return {}, []\n",
                "        if False:  # R-05 probe: P-E1 guard removed\n"
                "            return {}, []\n"),
    "bm-s-e1": ("        if not setters:\n"
                "            return {}, []\n",
                "        if False:  # R-05 probe: S-E1 guard removed\n"
                "            return {}, []\n"),
    "bm-s-e3-once": ("            if _consumed:\n"
                     "                del units[_key]     # the dispatch nulls or deletes its slot: it fires once\n"
                     "                continue\n",
                     "            if False:  # R-05 probe: fires-once pruning deleted\n"
                     "                del units[_key]\n"
                     "                continue\n"),
    "bm-m-sub": ("        sched_cands = [c for c in sched_cands if (c.state, _lc_cls(c)) not in r48_states]\n",
                 "        sched_cands = list(sched_cands)  # R-05 probe: M-SUB filter removed\n"),
}

CONC = Path("index") / "concurrency.py"

#: The bundle-filter block, built from the verified PIN lines (never retyped):
#: both overlays carry it identically, so the following def line — read from
#: the file, never retyped — selects which copy a patch takes.
_BUNDLE_FILTER = "\n".join(probe_b.PIN[n] for n in (12288, 12289, 12290,
                                                    12291)) + "\n"


def _bundle_patch(next_def: str):
    old = _BUNDLE_FILTER + "\n" + next_def
    new = ("        pass  # R-05 probe: bundle filter removed\n"
           + probe_b.PIN[12291] + "\n\n" + next_def)
    assert old != new
    return old, new


def _shipped_def_line(n: int) -> str:
    return (ROOT / "src" / "deixon_engine" / CONC).read_text(
        ).splitlines()[n - 1]


PATCHES["bm-p-bundle"] = _bundle_patch(_shipped_def_line(12293))
PATCHES["bm-s-bundle"] = _bundle_patch(_shipped_def_line(12923))


def patched_tree(tag: str) -> Path:
    """A scratch copy of the engine with one patch applied (uniqueness
    asserted); the checkout is never written."""
    old, new = PATCHES[tag]
    mutdir = Path(tempfile.mkdtemp(prefix="r05-")) / ("mut-" + tag)
    shutil.copytree(ROOT / "src" / "deixon_engine",
                    mutdir / "src" / "deixon_engine",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (mutdir / "shims").symlink_to(ROOT / "shims")
    target = mutdir / "src" / "deixon_engine" / CONC
    text = target.read_text()
    assert text.count(old) == 1, (tag, text.count(old))
    target.write_text(text.replace(old, new))
    return mutdir


def on_tree(mutdir: Path, tag: str, bundle: str, arg: str | None) -> dict:
    env = dict(os.environ, R05_ENGINE_SRC=str(mutdir / "src"))
    cmd = [sys.executable, str(HERE / "b_mut_worker.py"), tag, bundle,
           arg if arg else "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                          env=env)
    assert proc.returncode == 0, (tag, proc.returncode,
                                  proc.stderr[-2000:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def emit(row: dict, bad: int) -> int:
    row.setdefault("gate", "11.6-B")
    print(json.dumps(row))
    sys.stdout.flush()
    return bad + (0 if row["verdict_ok"] else 1)


def main() -> int:
    bad = 0

    # P-E1, trace form: shipped exits at :11810, the guardless copy runs on.
    shipped = probe_b.run_bundle("plain", tag="mbm-p-e1-ship")
    mutdir = patched_tree("bm-p-e1")
    mutant = on_tree(mutdir, "bm-p-e1", "plain", None)
    assert mutant["copied_tree"] is True
    ok = (shipped["pl_hits"] == [11809, 11810]
          and 11810 not in mutant["pl_hits"]
          and 11823 in mutant["pl_hits"])
    bad = emit({"row": "P-E1-guard-removed",
                "shipped_pl_hits": shipped["pl_hits"],
                "shipped_outcome": [shipped["loops"], shipped["cands"]],
                "mutant_pl_hits": mutant["pl_hits"],
                "mutant_outcome": [mutant["loops"], mutant["cands"]],
                "mutant_snap": mutant["snap"],
                "outcomes_identical": ([shipped["loops"], shipped["cands"]]
                                       == [mutant["loops"], mutant["cands"]]),
                "signal": "proceeds past :11810",
                "verdict_ok": ok}, bad)

    # S-E1: guard removed → past :12359.
    shipped = probe_b.run_bundle("plain", tag="mbm-s-e1-ship")
    mutant = on_tree(patched_tree("bm-s-e1"), "bm-s-e1", "plain", None)
    ok = (shipped["sl_hits"] == [12358, 12359]
          and 12359 not in mutant["sl_hits"]
          and any(h > 12359 for h in mutant["sl_hits"]))
    bad = emit({"row": "S-E1-guard-removed",
                "shipped_sl_hits": shipped["sl_hits"],
                "mutant_sl_hits": mutant["sl_hits"],
                "mutant_outcome": [mutant["loops"], mutant["cands"]],
                "signal": "proceeds past :12359",
                "verdict_ok": ok}, bad)

    # S-E3: fires-once pruning deleted → the once-bundle keeps its unit.
    shipped = probe_b.run_bundle("once", tag="mbm-s-e3-ship")
    mutant = on_tree(patched_tree("bm-s-e3-once"), "bm-s-e3-once",
                     "once", None)
    ok = (shipped["snap"].get("units_after") == []
          and mutant["snap"].get("units_after") != []
          and all(p[0] != 12510
                  for p in mutant["snap"].get("pruned", [])))
    bad = emit({"row": "S-E3-pruning-deleted",
                "shipped_units_after": shipped["snap"].get("units_after"),
                "mutant_units_after": mutant["snap"].get("units_after"),
                "mutant_pruned": mutant["snap"].get("pruned"),
                "mutant_outcome": [mutant["loops"], mutant["cands"]],
                "signal": "keeps the unit",
                "verdict_ok": ok}, bad)

    # M-SUB: filter removed → the sched twin survives beside the loop twin.
    shipped = probe_b.run_bundle("hub2", tag="mbm-m-sub-ship")
    mutant = on_tree(patched_tree("bm-m-sub"), "bm-m-sub", "hub2", None)
    mut_cands = mutant["cands"]
    ok = (shipped["snap"].get("sched_after") == []
          and mutant["snap"].get("sched_after")
          == mutant["snap"].get("sched_before")
          and any(c[1].startswith("loop:") for c in mut_cands)
          and any(c[1].startswith("sched:") for c in mut_cands))
    bad = emit({"row": "M-SUB-filter-removed",
                "shipped_sched_after": shipped["snap"].get("sched_after"),
                "mutant_sched_after": mutant["snap"].get("sched_after"),
                "mutant_cands": mut_cands,
                "signal": "sched twin survives",
                "verdict_ok": ok}, bad)

    # Bundle filters removed → the out-of-bundle candidate survives. The patch
    # shortens the file, so mutant line numbers shift: the shipped run quotes
    # the drop by line, the mutant by outcome (the design's specified signal).
    for tag, bundle, arg, key in (("bm-p-bundle", "pkg2hub", "fxa", "p"),
                                  ("bm-s-bundle", "pkg2pump", "pxa", "s")):
        shipped = probe_b.run_bundle(bundle, bundle=arg,
                                     tag="mbm-%s-ship" % tag)
        mutant = on_tree(patched_tree(tag), tag, bundle, arg)
        before, after = key + "_before", key + "_after"
        dropped = shipped["snap"].get(before)
        ok = (dropped != [] and shipped["snap"].get(after) == []
              and shipped["cands"] == []
              and mutant["cands"] == dropped)
        bad = emit({"row": "%s-filter-removed" % tag[3:].upper(),
                    "shipped_before": dropped,
                    "shipped_after": shipped["snap"].get(after),
                    "shipped_cands": shipped["cands"],
                    "mutant_cands": mutant["cands"],
                    "signal": "out-of-bundle candidate survives",
                    "verdict_ok": ok}, bad)

    # Structure rows: the controls emit on the structure, not the harness.
    for name, bundle in (("struct/loop", "noloop"),
                         ("struct/sched", "nodisp-pump")):
        r = probe_b.run_bundle(bundle, tag="mbm-" + name.replace("/", "-"))
        ok = r["loops"] == [] and r["cands"] == []
        r.update({"row": name, "verdict_ok": ok,
                  "signal": "emits nothing without the structure"})
        bad = emit(r, bad)
    return bad


if __name__ == "__main__":
    sys.exit(main())
