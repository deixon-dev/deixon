"""Wheel end-to-end: verify a pristine install the way a user meets it.

    python3 tools/dev/wheel_e2e.py --root DIR --service NAME --purpose SLUG [--keep] [--mem MB]

Builds a wheel from the working tree (always rebuilt: cheap and deterministic,
never a stale wheel), installs it into a FRESH venv under
``<runs-parent>/benchmarks/deixon/wheel-e2e/<timestamp>-<purpose>/``, and runs
breadth (propose_deployment_model, census_report, propose_slices, coverage)
through the installed wheel with no PYTHONPATH. Records provenance (commit,
dirty flag, wheel sha256) and per-tool outcomes in RUN.json and prints a
verdict: PASS means every tool exited 0 with no refusal or error.

The runs parent is never guessed: ``--runs-parent``, then
``$DEIXON_RUNS_PARENT``, then the recorded answer
(``~/.config/deixon/runs_parent``), else the user is asked once and the
answer recorded. Without a terminal, the script refuses instead of guessing.

On PASS the venv (the bulk) is removed and the logs stay; on FAIL everything
is kept for forensics. ``--keep`` keeps everything either way. A refusal
(TreeTooLarge, TimeBudget) is reported, not hidden: whether it is the correct
outcome for the root is the runner's judgment on the report.

Needs network the first time (pip downloads dependencies; later runs reuse
pip's cache). A dirty tree is allowed -- verifying uncommitted fixes is the
point -- and recorded as such.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUNS_PARENT_ENV = "DEIXON_RUNS_PARENT"
RUNS_PARENT_FILE = Path.home() / ".config" / "deixon" / "runs_parent"

TOOLS = ["propose_deployment_model", "census_report", "propose_slices", "coverage"]


def runs_root(explicit: str | None) -> Path:
    """Where run dirs go: ``<parent>/benchmarks/deixon/wheel-e2e/``. The parent is never
    guessed: ``--runs-parent``, then ``$DEIXON_RUNS_PARENT``, then the recorded answer
    (``~/.config/deixon/runs_parent``), else the user is asked once and the answer recorded.
    Without a terminal to ask on, refuse instead of guessing."""
    for cand in (explicit, os.environ.get(RUNS_PARENT_ENV)):
        if cand:
            return Path(cand).expanduser() / "benchmarks" / "deixon" / "wheel-e2e"
    try:
        saved = RUNS_PARENT_FILE.read_text().strip()
    except OSError:
        saved = ""
    if saved:
        return Path(saved).expanduser() / "benchmarks" / "deixon" / "wheel-e2e"
    if not sys.stdin.isatty():
        raise SystemExit(
            "no runs parent recorded: pass --runs-parent, set $DEIXON_RUNS_PARENT, or run "
            "interactively once to be asked (the answer is recorded for next time)")
    print("This clone never specified where end-to-end runs live.", flush=True)
    try:
        answer = input("Folder that holds benchmark runs (a 'benchmarks' dir is used under it): ").strip()
    except EOFError:
        raise SystemExit("no runs parent given; refusing to guess")
    if not answer:
        raise SystemExit("no runs parent given; refusing to guess")
    parent = Path(answer).expanduser()
    try:
        (parent / "benchmarks").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SystemExit(f"cannot use {parent}: {exc}")
    RUNS_PARENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RUNS_PARENT_FILE.write_text(str(parent) + "\n")
    print(f"recorded runs parent: {parent}", flush=True)
    return parent / "benchmarks" / "deixon" / "wheel-e2e"


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _headless(vpy, tool, payload, env):
    """One tool call through the installed wheel, over a spawned server (the only path)."""
    return _run([str(vpy), "-c",
                 "import json, sys; from deixon_engine.mcp.headless import call_tool; "
                 "json.dump(call_tool(sys.argv[1], json.loads(sys.argv[2])), sys.stdout)",
                 tool, json.dumps(payload)], env=env)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", required=True, help="tree to analyze")
    ap.add_argument("--service", required=True, help="service name for deploy/coverage")
    ap.add_argument("--purpose", required=True, help="slug for the run dir name")
    ap.add_argument("--keep", action="store_true", help="keep the venv even on PASS")
    ap.add_argument("--mem", default="4096", help="DX_MEM_LIMIT_MB for the run")
    ap.add_argument("--limit", default=None, help="propose_slices limit (default: null = all)")
    ap.add_argument("--runs-parent", default=None,
                    help="folder holding benchmark runs (else $DEIXON_RUNS_PARENT, else the recorded answer, else ask)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"no such root: {root}", file=sys.stderr)
        return 2
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rundir = runs_root(args.runs_parent) / f"{stamp}-{args.purpose}"
    rundir.mkdir(parents=True, exist_ok=False)
    print(f"run dir: {rundir}", flush=True)

    head = _run(["git", "rev-parse", "HEAD"], cwd=REPO).stdout.strip()
    # dirty inputs to the wheel only (tracked edits or new files under what setuptools ships);
    # unrelated scratch elsewhere in the tree does not taint provenance
    dirty = bool(_run(["git", "status", "--porcelain", "--", "src", "shims", "pyproject.toml"],
                      cwd=REPO).stdout.strip())

    dist = rundir / "dist"
    dist.mkdir()
    print("building wheel...", flush=True)
    r = _run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(dist)], cwd=REPO)
    if r.returncode != 0:
        print(f"wheel build failed:\n{r.stderr[-2000:]}", file=sys.stderr)
        return 2
    wheels = sorted(dist.glob("*.whl"))
    assert len(wheels) == 1, wheels
    wheel = wheels[0]
    sha = hashlib.sha256(wheel.read_bytes()).hexdigest()
    print(f"wheel: {wheel.name} sha256={sha[:12]}... (commit {head[:8]}{'_dirty' if dirty else ''})", flush=True)

    venv = rundir / "venv"
    print("creating venv...", flush=True)
    r = _run([sys.executable, "-m", "venv", str(venv)])
    if r.returncode != 0:
        print(f"venv failed:\n{r.stderr[-2000:]}", file=sys.stderr)
        return 2
    vpy = venv / "bin" / "python"
    print("installing wheel...", flush=True)
    r = _run([str(vpy), "-m", "pip", "install", str(wheel)])
    if r.returncode != 0:
        print(f"pip install failed:\n{r.stderr[-2000:]}", file=sys.stderr)
        return 2
    r = _run([str(vpy), "-c", "import deixon_engine, dxshim; print('import ok')"])
    if r.returncode != 0 or "import ok" not in r.stdout:
        print(f"installed wheel does not import:\n{r.stderr[-2000:]}", file=sys.stderr)
        return 2
    print("import ok (deixon_engine + dxshim)", flush=True)

    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["DX_MEM_LIMIT_MB"] = args.mem
    env["DX_HEAVY_SLOTS"] = env.get("DX_HEAVY_SLOTS", "2")
    print("--- note_stateless ...", flush=True)
    r = _headless(vpy, "note_stateless",
                  {"root": str(root), "reason": "wheel end-to-end run"}, env)
    if r.returncode != 0:
        print(f"stateless note failed:\n{r.stderr[-2000:]}", file=sys.stderr)
        return 2
    results = {}
    for tool in TOOLS:
        payload: dict = {"root": str(root)}
        if tool in ("propose_deployment_model", "coverage"):
            payload["service"] = args.service
        if tool == "propose_slices":
            payload["limit"] = None if args.limit is None else int(args.limit)
        print(f"--- {tool} ...", flush=True)
        t = time.time()
        r = _headless(vpy, tool, payload, env)
        secs = time.time() - t
        try:
            doc = json.loads(r.stdout) if r.stdout.strip() else {}
        except json.JSONDecodeError:
            doc = {}
        flag = doc.get("refused") or doc.get("error")
        results[tool] = {"rc": r.returncode, "seconds": round(secs, 1), "flag": flag}
        (rundir / f"{tool}.json").write_text(r.stdout)
        (rundir / f"{tool}.stderr").write_text(r.stderr or "")
        print(f"--- {tool}: rc={r.returncode} {secs:.0f}s" + (f" FLAG={flag!r}"[:120] if flag else ""), flush=True)

    verdict = "PASS" if all(v["rc"] == 0 and not v["flag"] for v in results.values()) else "FAIL"
    run = {"purpose": args.purpose, "started": stamp, "root": str(root), "commit": head, "dirty": dirty,
           "wheel": {"file": wheel.name, "sha256": sha}, "tools": results, "verdict": verdict}
    (rundir / "RUN.json").write_text(json.dumps(run, indent=1))
    if verdict == "PASS" and not args.keep:
        shutil.rmtree(venv, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)
        print("PASS: venv removed, logs kept", flush=True)
    else:
        print(f"{verdict}: everything kept under {rundir}", flush=True)
    print(f"RUN.json: {rundir / 'RUN.json'}", flush=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
