#!/usr/bin/env python3
"""R-05 build 1b: the overlay traces (§11.2 — every B site answers).

One constructed bundle per §1.2 site, each row quoting its deciding line
from a line trace plus the locals that show the drop: the early exits with
their empty cause, the prunings with the deleted unit, the bundle filters
with before/after lists, M-SUB with the subsumed sched twin. §11.4-B
re-traces the three B controls twice, byte-identical.

``R05_ENGINE_SRC`` may point the engine import at a copied tree (the §6.1
mutation probe uses this); otherwise the engine comes from this checkout.

Usage: ``python3 probes/r05/probe_b.py`` from the checkout. Prints JSON
rows; exit status is 0 iff every row's ``verdict_ok`` holds.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

ENGINE_SRC = os.environ.get("R05_ENGINE_SRC", str(ROOT / "src"))
sys.path.insert(0, ENGINE_SRC)

from b_bundles import BUNDLES, write_bundle  # noqa: E402
from deixon_engine.index import concurrency as conc  # noqa: E402
from deixon_engine.index.concurrency import concurrency_facts  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402

assert Path(conc.__file__).resolve().as_posix().startswith(
    Path(ENGINE_SRC).resolve().as_posix()), conc.__file__

RUN_CODE = conc._Analysis.run.__code__
PL_CODE = conc._Analysis._project_loops.__code__
SL_CODE = conc._Analysis._sched_loops.__code__
CODES = {RUN_CODE, PL_CODE, SL_CODE}

#: Deciding lines (design §1.2, verified on this tree) with their pinned
#: source text: a moved overlay fails the pin instead of tracing blind.
PIN = {
    8824: "        r48_states = {(c.state, _lc_cls(c)) for c in facts.loop_candidates}",
    8825: "        sched_cands = [c for c in sched_cands if (c.state, _lc_cls(c)) not in r48_states]",
    8826: "        facts.loop_candidates = list(facts.loop_candidates) + sched_cands",
    11809: "        if not sites and not registry:",
    11810: "            return {}, []",
    11823: "        if not drains and not registry:",
    11824: "            return {}, []",
    11919: "        if not filled and not registry:",
    11920: "            return {}, []",
    12227: "                cands.append(LoopCandidate(",
    12288: "        if bundle is not None:",
    12289: "            mods = set(bundle)",
    12290: "            cands = [c for c in cands if e.index.module_of_file(self._file_of(c.state)) in mods]",
    12291: "        return out_loops, cands",
    12358: "        if not setters:",
    12359: "            return {}, []",
    12452: "        if not units:",
    12453: "            return {}, []",
    12492: '            if set(_u["disps"]) & treach:',
    12493: "                del units[_key]     # the dispatch runs on a Thread subclass's thread",
    12509: "            if _consumed:",
    12510: "                del units[_key]     # the dispatch nulls or deletes its slot: it fires once",
    12513: '            if not any(lo <= ln <= hi for d in _u["disps"] for lo, hi in _iter_ranges(fns[d])',
    12515: "                del units[_key]     # one-shot take: no dispatch call iterates the slot",
    12516: "        if not units:",
    12517: "            return {}, []",
    12884: "                cands.append(LoopCandidate(",
    12918: "        if bundle is not None:",
    12919: "            mods = set(bundle)",
    12920: "            cands = [c for c in cands if e.index.module_of_file(self._file_of(c.state)) in mods]",
    12921: "        return out_loops, cands",
}
WANT = set(PIN)


def pin_overlay() -> dict:
    src = (Path(ENGINE_SRC) / "deixon_engine" / "index"
           / "concurrency.py").read_text().splitlines()
    wrong = {n: src[n - 1] for n in PIN if src[n - 1] != PIN[n]}
    return {"pinned": not wrong, "wrong": wrong}


def cand_key(c):
    return [c.state, c.project_loop or ""]


def unit_key(u):
    return "%s|%s" % tuple(u)


class Tracer:
    """Line hits plus the locals that show each drop, per deciding line."""

    def __init__(self):
        self.hits = set()
        self.snap = {}
        self.pl_emit = []
        self.sl_emit = []

    def __call__(self, frame, event, _arg):
        if event == "line" and frame.f_code in CODES:
            ln = frame.f_lineno
            if ln in WANT:
                self.hits.add(ln)
                loc = frame.f_locals
                try:
                    self.note(ln, loc)
                except KeyError:
                    pass
        return self

    def note(self, ln, loc):
        if ln == 11809:
            self.snap["sites"] = len(loc["sites"])
            self.snap["registry"] = sorted(loc["registry"])
        elif ln == 11823:
            self.snap["sites"] = len(loc["sites"])
            self.snap["drains"] = sorted(loc["drains"])
        elif ln == 11919:
            self.snap["drains"] = sorted(loc["drains"])
            self.snap["filled"] = sorted(loc["filled"])
        elif ln == 12227:
            self.pl_emit.append([loc["st"], loc["cid"]])
        elif ln == 12289:
            self.snap["p_before"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 12288 and loc.get("bundle") is None:
            self.snap["p_before"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 12291:
            self.snap["p_after"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 12358:
            self.snap["setters"] = sorted(loc["setters"])
        elif ln == 12452:
            self.snap["setters"] = sorted(loc["setters"])
            self.snap["units"] = sorted(map(unit_key, loc["units"]))
        elif ln in (12493, 12510, 12515):
            self.snap.setdefault("pruned", []).append(
                [ln, unit_key(loc["_key"])])
        elif ln == 12516:
            self.snap["units_after"] = sorted(map(unit_key, loc["units"]))
        elif ln == 12884:
            self.sl_emit.append([loc["st"], loc["cid"]])
        elif ln == 12919:
            self.snap["s_before"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 12918 and loc.get("bundle") is None:
            self.snap["s_before"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 12921:
            self.snap["s_after"] = sorted(map(cand_key, loc["cands"]))
        elif ln == 8825:
            self.snap["covered"] = sorted(map(unit_key, loc["r48_states"]))
            self.snap["sched_before"] = sorted(map(cand_key,
                                                  loc["sched_cands"]))
        elif ln == 8826:
            self.snap["sched_after"] = sorted(map(cand_key,
                                                 loc["sched_cands"]))


def run_bundle(bundle_key: str, bundle=None, tag="b") -> dict:
    root = Path(tempfile.mkdtemp(prefix="r05-")) / tag
    write_bundle(root, BUNDLES[bundle_key])
    tr = Tracer()
    sys.settrace(tr)
    try:
        facts = concurrency_facts(build_index(str(root)), bundle=bundle)
    finally:
        sys.settrace(None)
    return {
        "bundle_arg": bundle,
        "loops": sorted(facts.project_loops),
        "cands": sorted(map(cand_key, facts.loop_candidates)),
        "pl_hits": sorted(h for h in tr.hits if 11809 <= h <= 12291),
        "sl_hits": sorted(h for h in tr.hits if 12358 <= h <= 12921),
        "merge_hits": sorted(h for h in tr.hits if h < 10000),
        "pl_emit_n": len(tr.pl_emit),
        "pl_emit": sorted([list(e) for e in {tuple(x) for x in tr.pl_emit}]),
        "sl_emit_n": len(tr.sl_emit),
        "sl_emit": sorted([list(e) for e in {tuple(x) for x in tr.sl_emit}]),
        "snap": tr.snap,
    }


def check(row: dict, name: str, good: bool, **extra) -> dict:
    row.update({"gate": "11.2", "row": name, "verdict_ok": bool(good)},
               **extra)
    print(json.dumps(row))
    sys.stdout.flush()
    return row


def main() -> int:
    pin = pin_overlay()
    print(json.dumps({"gate": "11.2", "row": "overlay-pin", "pinned": pin["pinned"],
                      "wrong": pin["wrong"],
                      "verdict_ok": pin["pinned"]}))
    if not pin["pinned"]:
        return 1
    bad = 0

    r = run_bundle("plain", tag="b-p-e1")
    ok = (r["pl_hits"] == [11809, 11810] and r["snap"].get("sites") == 0
          and r["snap"].get("registry") == [] and r["loops"] == []
          and r["cands"] == [])
    check(r, "P-E1", ok, deciding=[11809, 11810])
    bad += 0 if ok else 1

    r = run_bundle("backlog", tag="b-p-e2")
    ok = (11823 in r["pl_hits"] and 11824 in r["pl_hits"]
          and 11810 not in r["pl_hits"] and r["snap"].get("sites", 0) >= 1
          and r["snap"].get("drains") == [])
    check(r, "P-E2", ok, deciding=[11823, 11824])
    bad += 0 if ok else 1

    r = run_bundle("nofill", tag="b-p-e3")
    ok = (11919 in r["pl_hits"] and 11920 in r["pl_hits"]
          and 11824 not in r["pl_hits"]
          and r["snap"].get("drains") != [] and r["snap"].get("filled") == [])
    check(r, "P-E3", ok, deciding=[11919, 11920])
    bad += 0 if ok else 1

    r = run_bundle("plain", tag="b-s-e1")
    ok = (r["sl_hits"] == [12358, 12359]
          and r["snap"].get("setters") == [])
    check(r, "S-E1", ok, deciding=[12358, 12359])
    bad += 0 if ok else 1

    r = run_bundle("nodisp", tag="b-s-e2")
    ok = (12452 in r["sl_hits"] and 12453 in r["sl_hits"]
          and 12359 not in r["sl_hits"]
          and r["snap"].get("setters") != []
          and r["snap"].get("units") == [])
    check(r, "S-E2", ok, deciding=[12452, 12453])
    bad += 0 if ok else 1

    for name, bundle, prune in (("S-E3-thread", "thread", 12493),
                                ("S-E3-once", "once", 12510),
                                ("S-E3-shot", "shot", 12515)):
        r = run_bundle(bundle, tag="b-" + name.lower())
        pruned = r["snap"].get("pruned", [])
        ok = (prune in r["sl_hits"] and 12516 in r["sl_hits"]
              and 12517 in r["sl_hits"]
              and [p for p in pruned if p[0] == prune] != []
              and r["snap"].get("units_after") == [] and r["cands"] == [])
        check(r, name, ok, deciding=[prune, 12516, 12517])
        bad += 0 if ok else 1

    r = run_bundle("pkg2hub", bundle="fxa", tag="b-pbo")
    ok = (12288 in r["pl_hits"] and 12289 in r["pl_hits"]
          and 12290 in r["pl_hits"] and 12291 in r["pl_hits"]
          and r["snap"].get("p_before") != []
          and r["snap"].get("p_after") == [])
    check(r, "P-BUNDLE-out", ok, deciding=[12288, 12289, 12290, 12291])
    bad += 0 if ok else 1

    r = run_bundle("pkg2hub", bundle="fxb", tag="b-pbi")
    ok = (r["snap"].get("p_before") != []
          and r["snap"].get("p_after") == r["snap"].get("p_before"))
    check(r, "P-BUNDLE-in", ok, deciding=[12288, 12289, 12290, 12291])
    bad += 0 if ok else 1

    r = run_bundle("pkg2pump", bundle="pxa", tag="b-sbo")
    ok = (12918 in r["sl_hits"] and 12919 in r["sl_hits"]
          and 12920 in r["sl_hits"] and 12921 in r["sl_hits"]
          and r["snap"].get("s_before") != []
          and r["snap"].get("s_after") == [])
    check(r, "S-BUNDLE-out", ok, deciding=[12918, 12919, 12920, 12921])
    bad += 0 if ok else 1

    r = run_bundle("pkg2pump", bundle="pxb", tag="b-sbi")
    ok = (r["snap"].get("s_before") != []
          and r["snap"].get("s_after") == r["snap"].get("s_before"))
    check(r, "S-BUNDLE-in", ok, deciding=[12918, 12919, 12920, 12921])
    bad += 0 if ok else 1

    r = run_bundle("hub2", tag="b-msub")
    sched_twin = [c for c in r["snap"].get("sched_before", [])
                  if c[1].startswith("sched:")]
    ok = (r["merge_hits"] == [8824, 8825, 8826] and sched_twin != []
          and r["snap"].get("sched_after") == []
          and [c for c in r["cands"] if c[1].startswith("loop:")] != [])
    check(r, "M-SUB", ok, deciding=[8824, 8825, 8826])
    bad += 0 if ok else 1

    # §11.4-B: the three controls, twice each, byte-identical.
    controls = (
        ("CTL-loop", "hub2", None, "loop:"),
        ("CTL-sched", "pump", None, "sched:"),
        ("CTL-sched-only", "hubm", None, "sched:"),
    )
    for name, bundle, arg, want in controls:
        blobs = []
        for rep in (1, 2):
            r = run_bundle(bundle, bundle=arg,
                           tag="b-%s-%d" % (name.lower(), rep))
            blobs.append(json.dumps([r["loops"], r["cands"]]))
        seen = json.loads(blobs[0])[1]
        ok = (blobs[0] == blobs[1]
              and any(c[1].startswith(want) for c in seen))
        print(json.dumps({"gate": "11.4-B", "row": "determinism/" + name,
                          "byte_identical": blobs[0] == blobs[1],
                          "blob": blobs[0], "verdict_ok": ok}))
        sys.stdout.flush()
        bad += 0 if ok else 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
