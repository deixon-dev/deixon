"""Fix-history miner: fix history -> co-occurrence, idiom candidates, calibration inputs.

``mine`` scans a repo's fix-like commits (``FIX_MESSAGE``, the same heuristic the
H factor uses) and reports: bundle×fix co-occurrence (how often fixes touched
code firing each core bundle), trigger-idiom candidates (call shapes frequent
in fix diffs, for human review), calibration inputs (the per-function fix
census plus a fresh proposal set), and a frozen baseline snapshot (via hunt).
``survey`` runs repos in reference-then-yours order. ``compare_reports`` renders
re-run deltas for the required human review.

Outputs are CANDIDATES, never adoptions: nothing here writes overlays, edits
the engine, or changes weights. Miner triggers are recall-oriented TEXT idioms
over fix diffs (no per-commit indexing); precision comes from human review and
the checked core at gate time. ``asyncio.create_task`` is excluded from the
new-thread set exactly like the core bundle, and counted separately as context.

``root`` is the Python tree to index; it may be a subdirectory of the git work
tree (git history is read from the enclosing repo). Point it at the package
(e.g. ``pkg/``), not at a repo root whose ``src/`` is firmware.

    python -m deixon_engine.survey.miner --root DIR --store DIR --out FILE
    python -m deixon_engine.survey.miner --compare OLD.json NEW.json
"""

from __future__ import annotations

import argparse
import json
import keyword
import re
import sys
from collections import Counter
from pathlib import Path

from ..index.python import build_index
from .bundles import added_lines, load_bundles
from .hunt import hunt
from .slices import FIX_MESSAGE, RACE_MESSAGE, _git, function_history
from .store import SpecStore

MINER_FORMAT = 1

# Miner-only text sets (recall-oriented; the core bundle's own idioms cover callbacks).
MINE_WORKER = [r"\bThread\s*\(", r"\bProcess\s*\(", r"PoolExecutor\s*\("]
MINE_LOCK = [r"\bLock\s*\(", r"\bRLock\s*\(", r"\bSemaphore\s*\(", r"\bCondition\s*\(",
             r"\bwith\b[^\n]*\block\b"]
MINE_ASYNC_TASK = [r"\bcreate_task\s*\("]

_CALL_SHAPE = re.compile(r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)\s*\(")


def _mine_triggers() -> dict[str, list[re.Pattern]]:
    callback = []
    for b in load_bundles():
        if b.id == "new-callback":
            callback = list(b.line_idioms)
    return {"new-thread": [re.compile(rx) for rx in MINE_WORKER],
            "new-lock": [re.compile(rx) for rx in MINE_LOCK],
            "new-callback": callback,
            "async-task": [re.compile(rx) for rx in MINE_ASYNC_TASK]}


def iter_fix_diffs(root: str | Path, max_commits: int | None = None) -> tuple[list[dict], int, str]:
    """(fix commits [{sha, subject, race, diff}], commits scanned, status)."""
    root = Path(root)
    if (_git(root, "rev-parse", "--is-inside-work-tree") or "").strip() != "true":
        return [], 0, "no history: not a git work tree"
    out = _git(root, "log", "--no-merges", "--no-renames", "--relative", "-p", "-U0", "--no-color",
               "--no-ext-diff", "--format=%x1e%H%x1f%B%x1f", "--", "*.py", timeout=900)
    if out is None:
        return [], 0, "no history: git log failed"
    fixes, scanned = [], 0
    for rec in out.split("\x1e"):
        if not rec.strip():
            continue
        parts = rec.split("\x1f", 2)
        if len(parts) < 3:
            continue
        sha, msg, diff = parts[0].strip(), parts[1], parts[2]
        scanned += 1
        if max_commits is not None and scanned > max_commits:
            break
        if not FIX_MESSAGE.search(msg):
            continue
        subject = msg.strip().splitlines()[0] if msg.strip() else ""
        fixes.append({"sha": sha, "subject": subject[:160],
                      "race": bool(RACE_MESSAGE.search(msg)), "diff": diff})
    shallow = (_git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true"
    note = " (shallow clone: truncated)" if shallow else ""
    return fixes, scanned, f"history from {scanned} non-merge commits{note}"


def _shapes(diff: str) -> set[str]:
    return {m.group(1) for _, _, text in added_lines(diff)
            for m in _CALL_SHAPE.finditer(text[:500])
            if m.group(1) not in keyword.kwlist}


def mine(root: str | Path, store: SpecStore | None = None, *, top_idioms: int = 25,
         max_commits: int | None = None) -> dict:
    """Mine one repo. Aggregates only (no diffs kept); baseline frozen via hunt when asked."""
    root = Path(root)
    fixes, scanned, status = iter_fix_diffs(root, max_commits)
    triggers = _mine_triggers()
    co: dict[str, dict] = {k: {"fix_commits": 0, "shas": []} for k in triggers}
    shape_commits: Counter = Counter()
    shape_example: dict[str, dict] = {}
    for f in fixes:
        lines = [t for _, _, t in added_lines(f["diff"])]
        for name, rxs in triggers.items():
            if any(rx.search(t[:500]) for t in lines for rx in rxs):
                co[name]["fix_commits"] += 1
                co[name]["shas"].append(f["sha"][:12])
        for s in _shapes(f["diff"]):
            shape_commits[s] += 1
            shape_example.setdefault(s, {"sha": f["sha"][:12]})
    ranked = shape_commits.most_common(top_idioms)
    idioms = [{"shape": s, "fix_commits": n, "example_sha": shape_example[s]["sha"]} for s, n in ranked]
    index = build_index(root)
    history = function_history(index, root)
    baseline = None
    if store is not None:
        baseline = hunt(root, store)
    return {"miner": MINER_FORMAT, "repo": str(root), "status": status, "scanned": scanned,
            "fix_commits": len(fixes),
            "fix_subjects": [{"sha": f["sha"][:12], "race": f["race"], "subject": f["subject"]}
                             for f in fixes],
            "cooccurrence": co, "idiom_candidates": idioms,
            "calibration": {"history_status": history.status,
                            "functions_with_fixes": len(history.fixes),
                            "fixes": dict(sorted(history.fixes.items())),
                            "race_fixes_fn": dict(sorted(history.race_fixes_fn.items()))},
            "baseline": baseline}


def survey(repos: list[tuple[str, str]], store_dir: str | Path | None = None, **kw) -> dict:
    """Mine repos in the given (reference-then-yours) order; one store subdir per repo."""
    reports, order = {}, []
    for name, path in repos:
        order.append(name)
        store = SpecStore(Path(store_dir) / name) if store_dir else None
        reports[name] = mine(path, store, **kw)
    return {"order": order, "reports": reports}


def compare_reports(old: dict, new: dict, limit: int = 20) -> dict:
    """Human-reviewable delta between two mine reports of one repo."""
    def ranks(rep):
        return {c["shape"]: (i, c["fix_commits"]) for i, c in enumerate(rep.get("idiom_candidates", []))}
    ro, rn = ranks(old), ranks(new)
    moved = [{"shape": s, "old_rank": ro[s][0], "new_rank": rn[s][0],
              "old_commits": ro[s][1], "new_commits": rn[s][1]}
             for s in ro if s in rn and ro[s] != rn[s]][:limit]
    co = {}
    for k in old.get("cooccurrence", {}):
        a = old["cooccurrence"][k]["fix_commits"]
        b = new.get("cooccurrence", {}).get(k, {}).get("fix_commits", 0)
        if a != b:
            co[k] = {"old": a, "new": b}
    fo = old.get("calibration", {}).get("fixes", {})
    fn = new.get("calibration", {}).get("fixes", {})
    changed = [{"function": f, "old": fo.get(f, 0), "new": fn.get(f, 0)}
               for f in set(fo) | set(fn) if fo.get(f, 0) != fn.get(f, 0)]
    changed.sort(key=lambda d: abs(d["new"] - d["old"]), reverse=True)
    ob = (old.get("baseline") or {}).get("fingerprint")
    nb = (new.get("baseline") or {}).get("fingerprint")
    return {"baseline_changed": ob != nb, "old_baseline": ob, "new_baseline": nb,
            "fix_commit_delta": new.get("fix_commits", 0) - old.get("fix_commits", 0),
            "cooccurrence": co, "idioms_new": sorted(set(rn) - set(ro))[:limit],
            "idioms_dropped": sorted(set(ro) - set(rn))[:limit], "idioms_moved": moved,
            "census_changes": changed[:limit]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Mine fix history into candidates + calibration inputs.")
    ap.add_argument("--root")
    ap.add_argument("--store")
    ap.add_argument("--out")
    ap.add_argument("--repos", nargs="*", default=[])
    ap.add_argument("--max-commits", type=int, default=None)
    ap.add_argument("--top-idioms", type=int, default=25)
    ap.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"))
    args = ap.parse_args(argv)
    if args.compare:
        try:
            old = json.loads(Path(args.compare[0]).read_text())
            new = json.loads(Path(args.compare[1]).read_text())
        except (OSError, json.JSONDecodeError) as e:
            print(f"deixon miner: cannot read compare inputs: {e}", file=sys.stderr)
            return 2
        print(json.dumps(compare_reports(old, new), indent=2, sort_keys=True))
        return 0
    if args.repos:
        pairs = []
        for r in args.repos:
            if "=" not in r:
                print(f"deixon miner: --repos entries are NAME=PATH, got {r!r}", file=sys.stderr)
                return 2
            pairs.append(tuple(r.split("=", 1)))
        report = survey(pairs, args.store, top_idioms=args.top_idioms, max_commits=args.max_commits)
    elif args.root:
        store = SpecStore(args.store) if args.store else None
        report = mine(args.root, store, top_idioms=args.top_idioms, max_commits=args.max_commits)
    else:
        print("deixon miner: --root, --repos, or --compare required", file=sys.stderr)
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    if not args.compare and not args.repos and report["status"].startswith("no history"):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
