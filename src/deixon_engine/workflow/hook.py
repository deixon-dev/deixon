"""The check-in runner (E3): drift plus golden, warn-only.

The pre-push hook (``survey/gate.py``'s template) calls ``python3 -m
deixon_engine.workflow.hook`` per pushed ref. It runs ``drift_check`` on the active
specs-R when one is recorded (skipping quietly otherwise) and ``golden_run`` on the
golden copy when a store is configured. Warn mode: findings print and the
command always exits 0, never blocking the push. Blocking is the owner's switch, not
this module's decision.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

HOOK_EXTRA = """# E3: drift_check on the active specs-R (skipped quietly when none is active),
# then golden_run on the golden copy. Warn mode: findings print, the push proceeds.
  python3 -m deixon_engine.workflow.hook --root "$ROOT" --base "$BASE" --head "$lsha" \\
    --golden-store "$GSTORE" --golden-pkg "$GPKG"{svc}
"""


def hook_extra(*, golden_store: str | None = None, golden_pkg: str | None = None,
               service: str | None = None, profile: str | None = None) -> str:
    """The workflow block for the pre-push hook's per-ref loop (``survey/gate.py`` formats it
    in). Empty store or package means the golden half is skipped quietly at run time."""
    svc = ""
    if service and profile:
        svc = f" --service {shlex.quote(service)} --profile {shlex.quote(profile)}"
    return HOOK_EXTRA.format(gstore=golden_store or "", gpkg=golden_pkg or "", svc=svc)


def _drift_summary(out: dict) -> str:
    kinds: dict[str, int] = {}
    blocking = 0
    for c in out.get("candidates", []):
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
        blocking += bool(c.get("blocking"))
    by_kind = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "clean"
    return (f"deixon drift: {len(out.get('candidates', []))} candidate(s) "
            f"({blocking} blocking): {by_kind}")


def _run_drift(root: str, service: str | None, profile: str | None) -> None:
    from ..errors import Refusal
    from .active import load_active
    from .drift import drift_check
    active = load_active(root)
    if active is None:
        print("deixon drift: no active specs-R; skipped")
        return
    try:
        out = drift_check(root, active["module"], active["cfg"], service, profile)
    except Refusal as exc:
        print(f"deixon drift: check refused: {exc}")
        return
    except Exception as exc:  # noqa: BLE001 (warn mode: a hook bug must not block pushes)
        print(f"deixon drift: error: {type(exc).__name__}: {exc}")
        return
    print(_drift_summary(out))
    for c in out.get("candidates", []):
        flag = "blocking" if c.get("blocking") else "non-blocking"
        unc = ", uncertain" if c.get("uncertain") else ""
        print(f"  - {c['kind']} {c['action']} ({flag}{unc}): {c['reason']}")


def _run_golden(root: str, base: str | None, head: str | None, store: str, pkg: str) -> None:
    if not (store and pkg and base and head):
        print("deixon golden: not configured; skipped")
        return
    try:
        from ..driver.decisions import require_golden_backed
        from ..guard.jit import run as golden_run
        require_golden_backed(root, store)
        code, report, stats = golden_run(root, base, head, pkg, Path(store), gate=False)
    except Exception as exc:  # noqa: BLE001 (warn mode: findings print, the push proceeds)
        print(f"deixon golden: error: {type(exc).__name__}: {exc}")
        return
    print(f"deixon golden: exit={code}")
    print(json.dumps({"report": report, "stats": stats}, indent=1, sort_keys=True, default=str))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check-in runner: drift plus golden, warn-only.")
    ap.add_argument("--root", required=True)
    ap.add_argument("--base", default=None)
    ap.add_argument("--head", default=None)
    ap.add_argument("--golden-store", default="")
    ap.add_argument("--golden-pkg", default="")
    ap.add_argument("--service", default=None)
    ap.add_argument("--profile", default=None)
    args = ap.parse_args(argv)
    if not Path(args.root).is_dir():
        print(f"deixon: not a directory: {args.root}")
        return 0
    _run_drift(args.root, args.service, args.profile)
    _run_golden(args.root, args.base, args.head, args.golden_store, args.golden_pkg)
    return 0  # warn-only: findings print, the push proceeds


if __name__ == "__main__":
    sys.exit(main())
