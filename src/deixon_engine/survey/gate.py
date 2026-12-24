"""Merge gate: a change is PASS/BLOCK plus the guardrail set to discharge.

Resolves a unified diff against a frozen baseline snapshot, fires
change-shape bundles, and grounds the intent record's items. BLOCKS
iff: no intent record, invalid intent, any item ``blocked``, or any ``grounded``
claim that fails. Anything else PASSes with guardrails attached: affected
slices, fired bundles + properties + evidence, and per-item grounding. The gate
never verifies properties itself; discharge is the author's/agent's job via the
confirm flow.

Reached through the ``gate_change`` and ``gate_hook`` MCP tools (``hook_text``
emits the pre-push hook script). ``block`` mode is dormant: no caller until
a hosted merge point exists.

"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..errors import Refusal
from ..index.tree import tree_index
from ..review.provenance import provenance
from .bundles import BundleError, match_bundles
from .diffmap import map_diff_to_slices
from .intent import ground_items, item_verdict, status_error, validate_intent
from .overlay import with_overlay
from .store import SpecStore


class GateError(Refusal):
    pass


def gate(*, store: SpecStore, baseline: str, root: str | Path, diff: str,
         intent_path: str | Path | None = None, overlay: str | Path | None = None) -> dict:
    """Gate a change. Raises GateError on unusable inputs (missing baseline, bad
    intent JSON); returns a report whose verdict is PASS or BLOCK otherwise."""
    try:
        record = store.load(baseline)
    except FileNotFoundError:
        raise GateError(f"unknown baseline {baseline} in {store.dir}")
    index = tree_index(root)          # a Java tree's own index
    snapshot = record.get("snapshot", {})
    from .slices import scored_of
    proposals = scored_of(snapshot) + snapshot.get("pattern_proposals", [])
    mapping = map_diff_to_slices(diff, proposals, index)
    bundles = match_bundles(diff, index, with_overlay(overlay))
    reasons: list[str] = []
    items: dict[str, dict] = {}
    provenance_block: dict | None = None
    if intent_path is None:
        reasons.append("no intent record: file one or run the symptoms hunt first")
    else:
        try:
            intent = json.loads(Path(intent_path).read_text())
        except (OSError, json.JSONDecodeError) as e:
            raise GateError(f"cannot read intent {intent_path}: {e}")
        for err in validate_intent(intent):
            reasons.append(f"invalid intent: {err}")
        if not reasons:
            slice_patterns = {p["id"]: p.get("meta_patterns", []) for p in proposals}
            bundle_props = {b["id"]: [pr["id"] for pr in b["properties"] if pr["met"] is not False]
                            for b in bundles}
            grounds = ground_items(intent["items"], slice_patterns, bundle_props)
            for it in intent["items"]:
                g = grounds[it["id"]]
                v = item_verdict(it)
                items[it["id"]] = {"status": it["status"], **g,
                                   "verdict": v["verdict"], "checked": v["checked"],
                                   "property": it.get("property"),
                                   "property_reason": v["reason"]}
                if it["status"] == "blocked":
                    reasons.append(f"item '{it['id']}' is blocked: {it.get('reason', '')}")
                elif (err := status_error(it, g)) is not None:
                    reasons.append(err)
                if v["verdict"] == "BLOCK":
                    reasons.append(f"item '{it['id']}': {v['reason']}")
            provenance_block = provenance(
                intent["items"],
                proposals=[{"id": a["id"], "how": a.get("tier", "affected")} for a in mapping["affected"]],
                implications=(),
                grounds=grounds,
                root=root)
    return {"verdict": "BLOCK" if reasons else "PASS", "reasons": reasons,
            "baseline": baseline, "provenance": provenance_block,
            "guardrails": {"affected": mapping["affected"],
             "unmapped_functions": mapping["unmapped_functions"],
             "unmapped_files": mapping["unmapped_files"], "bundles": bundles, "items": items}}


HOOK_TEMPLATE = """#!/bin/sh
# deixon merge gate (warn mode): gates what the baseline hasn't seen.
# Install: copy to .git/hooks/pre-push and chmod +x. Requires deixon-engine
# importable by python3 (pip install deixon-engine).
STORE="{store}"
FP="{fp}"
ROOT="{root}"
INTENT="{intent}"
BASE="{base}"
OVERLAY="{overlay}"
GSTORE="{gstore}"
GPKG="{gpkg}"
[ -z "$BASE" ] && echo "deixon gate: baseline $FP records no git commit; re-freeze with git available" >&2 && exit 0
while read lref lsha rref rsha; do
  [ "$lsha" = "0000000000000000000000000000000000000000" ] && continue
  diff=$(mktemp)
  git diff "$BASE..$lsha" > "$diff"
  python3 -m deixon_engine.survey.gate --mode=warn --store "$STORE" --baseline "$FP" --root "$ROOT" --diff "$diff" --intent "$INTENT" ${{OVERLAY:+--overlay "$OVERLAY"}}
  rm -f "$diff"
{rc1}done
exit 0
"""


def hook_text(*, store: SpecStore, baseline: str, root: str, intent: str,
              base_commit: str | None = None, overlay: str | None = None,
              golden_store: str | None = None, golden_pkg: str | None = None,
              service: str | None = None, profile: str | None = None) -> str:
    """Pre-push hook script with project args baked in. Raises GateError when no base
    commit is given and the baseline records none. The workflow block runs the drift check
    on the active specs-R and the golden check (both warn-only; each skips quietly
    when it has nothing to check)."""
    from ..workflow.hook import hook_extra
    base = base_commit
    if base is None:
        try:
            base = store.load(baseline).get("meta", {}).get("git_commit")
        except FileNotFoundError:
            raise GateError(f"unknown baseline {baseline} in {store.dir}")
    if not base:
        raise GateError(f"baseline {baseline} records no git commit: pass --base-commit explicitly")
    return HOOK_TEMPLATE.format(store=store.dir, fp=baseline, root=root, intent=intent, base=base,
                                overlay=overlay or "", gstore=golden_store or "",
                                gpkg=golden_pkg or "",
                                rc1=hook_extra(golden_store=golden_store, golden_pkg=golden_pkg,
                                               service=service, profile=profile))


def main(argv: list[str] | None = None) -> int:
    """Hook plumbing: the installed pre-push hook calls this per pushed ref. The verdict comes
    through the headless MCP client (``gate_change``); modes and exit codes stay here."""
    ap = argparse.ArgumentParser(description="Gate a change against a baseline snapshot (pre-push hook plumbing).")
    ap.add_argument("--store", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--diff", required=True)
    ap.add_argument("--intent")
    ap.add_argument("--mode", choices=("block", "warn"), default="block")
    ap.add_argument("--overlay")
    args = ap.parse_args(argv)
    if not Path(args.root).is_dir():
        print(f"deixon gate: not a directory: {args.root}", file=sys.stderr)
        return 2
    from ..mcp.headless import HeadlessError, call_tool
    from ..refine.begin import clear_stateless, note_stateless, run_state, stateless
    # one-shot use, as the other hooks: a bypass written here is removed again
    mine = stateless(args.root) is None and run_state(args.root) is None
    if mine:
        note_stateless(args.root, "pre-push hook one-shot gate")
    try:
        try:
            report = call_tool("gate_change", {"store": args.store, "baseline": args.baseline,
                                               "root": args.root, "diff_path": args.diff,
                                               "intent_path": args.intent, "overlay": args.overlay},
                               timeout=600)
        except HeadlessError as e:
            print(f"deixon gate: {e}", file=sys.stderr)
            return 2
        if "refused" in report:
            if args.mode == "warn" and report.get("refused") == "IntentUnrefined":
                print(f"deixon gate: WARN: {report.get('reason', report)}", file=sys.stderr)
                return 0
            print(f"deixon gate: refused: {report.get('reason', report)}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
        if args.mode == "warn":
            print(f"deixon gate: {report['verdict']}", file=sys.stderr)
            for r in report.get("reasons", []):
                print(f"deixon gate: {r}", file=sys.stderr)
            return 0
        return 1 if report["verdict"] == "BLOCK" else 0
    finally:
        if mine:
            clear_stateless(args.root)


if __name__ == "__main__":
    sys.exit(main())
