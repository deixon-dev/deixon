"""The advisory CI job, as a local git post-commit hook.

The repository is local only, so the change guard runs where the commits are made:

    python3 -m deixon_engine.guard.hook install --repo R --pkg P --store S [--service S] [--no-review]
    python3 -m deixon_engine.guard.hook uninstall --repo R
    python3 -m deixon_engine.guard.hook run --repo R --pkg P --store S --commit SHA

The change review runs by default once installed, advisory-only like the
guard: ``review_commits`` over ``<commit>^1..<commit>`` in a subprocess with a
timeout (default 600 s), so a slow or hung review can neither wedge the lock
queue nor fail the commit. ``--no-review`` at install opts out;
``DEIXON_REVIEW=0`` skips it for one run. The full review JSON lands beside
the report as ``<sha12>-review.json``. The reviewed service defaults to the
repository directory's name (``--service`` overrides).

``install`` writes ``<hooks dir>/post-commit`` (``core.hooksPath`` honoured), marked as this
module's. It refuses to replace a post-commit hook it did not write. The hook starts ``run``
detached and exits 0 at once, so a commit never waits for the guard and never fails because of
it. ``DEIXON_GUARD=0`` turns it off for one commit.

``run`` guards ``<commit>^1..<commit>`` advisory-only (no gate) and writes the report to
``<git dir>/deixon-guard/<sha12>.txt``, and to ``latest.txt`` when that commit is still ``HEAD``. Runs
queue on a lock. Whatever happens (a first commit, no store, a guard error), ``run`` writes a
report saying so and returns normally. It never re-approves: making a change the new golden is
the person's step (deixon_engine/skills/change-guard.md).

The report also names the slice proposals the commit touches
(``review/touched.py``, in every track, unscreened first), when ``<pkg>`` changed; a flag is not a finding.
``DEIXON_TOUCHED=0`` turns that section off (it proposes slices on the whole package: ~85 s on this repository).
The section reads the parent's proposals from a cache under
``deixon-guard/proposals/`` when an earlier run left them, and each run caches its commit's proposals after writing
the report.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import shlex
import subprocess
import sys
import time
import traceback
from pathlib import Path

from ..errors import Refusal

MARKER = "# deixon advisory guard"   # a substring of older hooks' marker too, so they stay recognised

REVIEW_TIMEOUT = 600
REVIEW_SHOWN = 10


class HookRefused(Refusal):
    """The hook installer would replace or remove a post-commit hook it did not write."""


def _git(repo: str, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def hook_path(repo: str) -> Path:
    hooks = _git(repo, "rev-parse", "--git-path", "hooks")
    if hooks is None:
        raise HookRefused(f"{repo} is not a git repository")
    p = Path(hooks)
    return (p if p.is_absolute() else Path(repo) / p) / "post-commit"


def report_dir(repo: str) -> Path:
    return Path(_git(repo, "rev-parse", "--absolute-git-dir") or Path(repo) / ".git") / "deixon-guard"


def hook_text(repo: str, pkg: str, store: str, python: str, review: bool = True,
              service: str | None = None, review_timeout: int = REVIEW_TIMEOUT) -> str:
    q = shlex.quote
    src = str(Path(__file__).resolve().parents[2])
    flags = "" if review else " --no-review"
    if service:
        flags += f" --service {q(service)}"
    if review_timeout != REVIEW_TIMEOUT:
        flags += f" --review-timeout {int(review_timeout)}"
    return f"""#!/bin/sh
{MARKER}: never blocks; reports in .git/deixon-guard/
[ "$DEIXON_GUARD" = "0" ] && exit 0
commit=$(git rev-parse HEAD) || exit 0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
PYTHONPATH={q(src)}${{PYTHONPATH:+:$PYTHONPATH}} nohup {q(python)} -m deixon_engine.guard.hook run \\
    --repo {q(repo)} --pkg {q(pkg)} --store {q(store)} --commit "$commit"{flags} >/dev/null 2>&1 &
exit 0
"""


def install(repo: str, pkg: str, store: str, python: str | None = None, review: bool = True,
            service: str | None = None, review_timeout: int = REVIEW_TIMEOUT) -> Path:
    path = hook_path(repo)
    if path.exists() and MARKER not in path.read_text(errors="replace"):
        raise HookRefused(f"{path} exists and was not written by this installer; "
                          "merge the guard into it by hand or move it aside first")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hook_text(str(Path(repo).resolve()), pkg, store, python or sys.executable,
                              review, service, review_timeout))
    path.chmod(0o755)
    return path


def uninstall(repo: str) -> bool:
    path = hook_path(repo)
    if not path.exists():
        return False
    if MARKER not in path.read_text(errors="replace"):
        raise HookRefused(f"{path} was not written by this installer; leaving it")
    path.unlink()
    return True


def run(repo: str, pkg: str, store: str, commit: str, review: bool = True,
        service: str | None = None, review_timeout: int = REVIEW_TIMEOUT) -> Path:
    out = report_dir(repo)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # overlapping commits queue here
        started, t0 = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
        parent = _git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^1")
        store_path = Path(store) if Path(store).is_absolute() else Path(repo) / store
        stats = None
        if parent is None:
            body = f"{commit[:12]} has no parent: nothing to compare."
        elif not store_path.exists():
            body = (f"no golden store at {store_path}. Approve one with the golden_approve tool "
                    f"(your agent runs it): repo={repo} pkg={pkg} store={store}")
        else:
            try:
                from .jit import run as guard
                with parent_store(repo, store_path, parent, commit) as (judged, notes):   # the parent's store
                    # registry=False: judge the commit's tree file, never the registry's LATEST
                    _, body, stats = guard(repo, parent, commit, pkg, judged, gate=False, registry=False)
                if notes:
                    body = "\n".join(notes) + "\n\n" + body
            except Exception:                        # advisory: an error is reported, never raised
                body = "the guard failed:\n" + traceback.format_exc(limit=8)
        seconds = time.time() - t0
        t1 = time.time()
        flags = touched_section(repo, pkg, parent, commit) if parent is not None else "no parent: nothing touched"
        t2 = time.time()
        examined = (review_section(repo, parent, commit, out, service, review_timeout) if review
                    else "  off (installed with --no-review)")
        text = "\n".join([
            f"commit:  {commit}", f"parent:  {parent or '-'}", f"package: {pkg}",
            f"started: {started}", f"seconds: {seconds:.2f}", "", body, "",
            "stats: " + (json.dumps(stats, sort_keys=True) if stats is not None else "-"), "",
            "touched proposals:", flags, f"touched seconds: {time.time() - t1:.2f}", "",
            "E3 review:", examined, f"review seconds: {time.time() - t2:.2f}", ""])
        (out / f"{commit[:12]}.txt").write_text(text)
        if _git(repo, "rev-parse", "HEAD") == commit:   # a run for an older commit leaves latest alone
            (out / "latest.txt").write_text(text)
        own = fill_cache(repo, pkg, commit)            # after the report, for the next commit
        if own is not None and parent is not None and "(from the parent's proposals, cached)" in flags:
            # a commit can create proposals it touches, which the parent's cannot hold: recheck with its own
            again = touched_section(repo, pkg, parent, commit, own=own)
            if again != flags:
                text = text.replace("touched proposals:\n" + flags,
                                    "touched proposals:\n" + flags + "\n  updated with the commit's own proposals:\n"
                                    + again)
                (out / f"{commit[:12]}.txt").write_text(text)
                if _git(repo, "rev-parse", "HEAD") == commit:
                    (out / "latest.txt").write_text(text)
    return out / f"{commit[:12]}.txt"


def _props(text: str | None) -> dict:
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    return {(p.get("spec"), p.get("cfg"), p.get("lang", "tla")): p for p in data.get("properties") or []}


def store_changes(old_text: str | None, new_text: str | None) -> list[str]:
    """What a commit does to the golden store. A property dropped is BLOCKING (the person may drop one, in a
    commit of its own, where this line shows it); one added is FYI; a lowered per-domain limit is WARN."""
    old, new = _props(old_text), _props(new_text)
    out = [f"  BLOCKING golden property dropped in this commit: {s}:{c} ({lang}) -- the commit is judged against "
           f"the store its parent accepted" for (s, c, lang) in sorted(set(old) - set(new))]
    out += [f"  FYI golden property added in this commit: {s}:{c} ({lang}); it guards from the next commit"
            for (s, c, lang) in sorted(set(new) - set(old))]
    try:
        lo = (json.loads(old_text) if old_text else {}).get("limits") or {}
        ln = (json.loads(new_text) if new_text else {}).get("limits") or {}
    except ValueError:
        lo, ln = {}, {}
    out += [f"  WARN golden limit {k} lowered in this commit: {lo[k]} -> {ln.get(k)}"
            for k in sorted(lo) if ln.get(k) is not None and ln[k] < lo[k]]
    return (["golden store changed in this commit:"] + out) if out else []


@contextlib.contextmanager
def parent_store(repo: str, store_path: Path, parent: str, commit: str):
    """The store to judge ``commit`` against -- the one its parent committed -- and the notes for the report.
    A store git does not track is read from the working copy (as before), and the note says so."""
    import tempfile
    try:
        rel = store_path.resolve().relative_to(Path(repo).resolve()).as_posix()
    except ValueError:
        rel = None
    old = _git(repo, "show", f"{parent}:{rel}") if rel else None
    new = _git(repo, "show", f"{commit}:{rel}") if rel else None
    if old is None:
        note = ("golden store new in this commit: judged against it as committed" if new is not None else
                "golden store not tracked by git: read from the working copy (the parent's cannot be read)")
        yield store_path, [note]
        return
    with tempfile.TemporaryDirectory(prefix="dxe-golden-") as tmp:
        p = Path(tmp) / store_path.name
        p.write_text(old)
        yield p, store_changes(old, new)


TOUCHED_SHOWN = 10
CACHE_KEEP = 32
_KEEP = ("id", "track", "rank", "track_rank", "state", "properties", "functions", "writers", "container_callers",
         "readers", "meta_patterns")


def _cache_dir(repo: str) -> Path:
    return report_dir(repo) / "proposals"


def _cache_get(repo: str, tree: str | None) -> list | None:
    """The cached proposals of a package tree, or None."""
    f = _cache_dir(repo) / f"{tree}.json" if tree else None
    try:
        return json.loads(f.read_text()) if f is not None and f.exists() else None
    except ValueError:
        return None


def _cache_put(repo: str, tree: str | None, props: list) -> None:
    if not tree:
        return
    d = _cache_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tree}.json").write_text(json.dumps([{k: p.get(k) for k in _KEEP} for p in props]))
    for old in sorted(d.glob("*.json"), key=lambda x: x.stat().st_mtime)[:-CACHE_KEEP]:
        old.unlink()


def _export(repo: str, ref: str, paths: list[str], dst: Path) -> Path:
    """``paths`` (those present at ``ref``) at their own paths under ``dst``."""
    from ..gitexport import extract_tree
    dst.mkdir(parents=True, exist_ok=True)
    if paths:
        arc = subprocess.run(["git", "-C", repo, "archive", ref, "--", *paths], capture_output=True, check=True)
        extract_tree(arc.stdout, dst)
    return dst


def _sparse_paths(repo: str, ref: str, pkg: str, changed: list[str]) -> list[str]:
    """The changed files present at ``ref``, plus every ``__init__.py`` under ``pkg`` (so modules keep their names)."""
    present = set((_git(repo, "ls-tree", "-r", "--name-only", ref, "--", pkg.rstrip("/")) or "").splitlines())
    return sorted({p for p in changed if p in present} | {p for p in present if p.endswith("__init__.py")})


def _lines(res: dict, extra: str = "") -> str:
    lines = [f"  {res['note']}{extra}"]
    for f in res["proposals"][:TOUCHED_SHOWN]:
        lines.append(f"  - {f['id']} {f['track']} rank {f['track_rank']}, {f['how']}, {f['status']}: "
                     f"{', '.join(f['state']) or '-'} (touched: {', '.join(f['touched_by']) or '-'})")
    if len(res["proposals"]) > TOUCHED_SHOWN:
        lines.append(f"  ... and {len(res['proposals']) - TOUCHED_SHOWN} more")
    return "\n".join(lines)


def touched_section(repo: str, pkg: str, parent: str, commit: str, own: list | None = None) -> str:
    """The report's "touched proposals" section for ``parent..commit`` under ``pkg``. Never raises. The touched
    symbols come from a sparse export of the changed files, and the proposals from the parent's tree, cached by an
    earlier run, when there is one; else from the commit's own tree, which are then cached. ``own``: the commit's
    own proposals, already computed (the report's recheck after ``fill_cache``)."""
    import os
    import tempfile
    if os.environ.get("DEIXON_TOUCHED") == "0":
        return "  off (DEIXON_TOUCHED=0)"
    try:
        from .jit import _pkg_tree
        from ..index.tree import tree_index
        from ..review.diff import touched_symbols
        from ..review.touched import head_proposals, touched_proposals
        tp, tc = _pkg_tree(repo, parent, pkg), _pkg_tree(repo, commit, pkg)
        if tp == tc:
            return f"  no change under {pkg}"
        changed = (_git(repo, "diff", "--name-only", parent, commit, "--", pkg.rstrip("/")) or "").splitlines()
        with tempfile.TemporaryDirectory(prefix="dxe-touched-") as tmp:
            base = tree_index(_export(repo, parent, _sparse_paths(repo, parent, pkg, changed), Path(tmp) / "base"))
            head_root = _export(repo, commit, _sparse_paths(repo, commit, pkg, changed), Path(tmp) / "head")
            head = tree_index(head_root)
            touched = touched_symbols(base, head)
            if own is not None:                  # against the parent's cached proposals, the new ones too
                return _lines(touched_proposals(head_root, head, touched, proposals=own,
                                                base_proposals=_cache_get(repo, tp)))
            cached = _cache_get(repo, tp)
            if cached is not None:
                return _lines(touched_proposals(head_root, head, touched, proposals=cached),
                              " (from the parent's proposals, cached)")
            full = _export(repo, commit, [pkg.rstrip("/")], Path(tmp) / "full")
            props = head_proposals(full, tree_index(full))
            _cache_put(repo, tc, props)
            return _lines(touched_proposals(full, tree_index(full), touched, proposals=props))
    except Exception as e:                       # advisory: an error is written, never raised
        return f"  touched proposals unavailable: {type(e).__name__}: {e}"


def fill_cache(repo: str, pkg: str, commit: str) -> list | None:
    """After the report, the commit's own proposals, cached for the next commit (nothing when already cached);
    returns them when it computed them. Never raises."""
    import os
    import tempfile
    if os.environ.get("DEIXON_TOUCHED") == "0":
        return
    try:
        from .jit import _pkg_tree
        from ..index.tree import tree_index
        from ..review.touched import head_proposals
        tc = _pkg_tree(repo, commit, pkg)
        if tc is None or _cache_get(repo, tc) is not None:
            return None
        with tempfile.TemporaryDirectory(prefix="dxe-cache-") as tmp:
            full = _export(repo, commit, [pkg.rstrip("/")], Path(tmp) / "full")
            props = head_proposals(full, tree_index(full))
        _cache_put(repo, tc, props)
        return props
    except Exception:                            # advisory: the next commit falls back to the uncached path
        return None


def _review_lines(res: dict, name: str) -> list[str]:
    mods = res.get("modules") or []
    breaks = res.get("breaks") or []
    restores = res.get("restores") or []
    lines = [f"  {len(mods)} module(s) re-checked under profile {res.get('profile', 'none')}, "
             f"{len(breaks)} broken, {len(restores)} restored (advisory: nothing gated)"]
    for label, items in (("broken", breaks), ("restored", restores)):
        for p in items[:REVIEW_SHOWN]:
            lines.append(f"  - {label}: {p}")
        if len(items) > REVIEW_SHOWN:
            lines.append(f"  ... and {len(items) - REVIEW_SHOWN} more {label}")
    refused = []
    for m in mods:
        checks, base = m.get("checks") or {}, m.get("base_checks") or {}
        for spec, v in checks.items():
            if isinstance(v, dict) and "refused" in v:
                first = str(v["refused"]).splitlines()[0][:120]
                tag = "also refused at base" if "refused" in (base.get(spec) or {}) else "NEW"
                refused.append(f"  - unchecked {spec} ({tag}): {first}")
    lines += refused[:REVIEW_SHOWN]
    if len(refused) > REVIEW_SHOWN:
        lines.append(f"  ... and {len(refused) - REVIEW_SHOWN} more unchecked")
    for key in ("unmodelled", "drift"):
        items = res.get(key) or []
        if items:
            lines.append(f"  {key}: {len(items)} flagged")
    origins = (res.get("origins") or {}).get("summary")
    if origins:
        lines.append(f"  origins: {origins}")
    lines.append(f"  full: {name}")
    return lines


def drift_line(repo: str, res: dict, ref: str | None = None) -> str | None:
    """The report's skeleton-drift line for a review result. Headless follow-up is mechanical
    only: collect the tripwire's drifted entries and queue them for graduation (an agent drains
    the queue in a later session). Never raises; None when nothing drifted."""
    try:
        from ..review.drift_queue import collect, record
        found = collect(res)
        if not found:
            return None
        r = record(repo, found, ref)
        return (f"  skeleton drift: {len(found)} flagged "
                f"({len(r['queued'])} queued, {len(r['skipped'])} already queued)")
    except Exception as e:                       # advisory: an error is written, never raised
        return f"  skeleton drift queue unavailable: {type(e).__name__}: {e}"


def review_section(repo: str, parent: str | None, commit: str, out: Path,
                   service: str | None = None, timeout: int = REVIEW_TIMEOUT) -> str:
    """E3: the report's change-review section for ``parent..commit``. Never raises:
    the review runs ``review_commits`` in a subprocess with a timeout, and the full
    JSON lands beside the report. ``DEIXON_REVIEW=0`` skips it for one run."""
    import os
    if os.environ.get("DEIXON_REVIEW") == "0":
        return "  off (DEIXON_REVIEW=0)"
    if parent is None:
        return "  no parent: nothing to review"
    svc = service or Path(repo).resolve().name
    name = f"{commit[:12]}-review.json"
    from ..refine.begin import clear_stateless, note_stateless, run_state, stateless
    root = str(Path(repo).resolve())
    # the hook's subprocess call is one-shot use; a bypass it writes is removed again, so it
    # never stands as a bypass for later agent sessions here (which would also break workflow_done)
    mine = stateless(root) is None and run_state(root) is None
    if mine:
        note_stateless(root, "post-commit hook one-shot review")
    try:
        from ..mcp.headless import HeadlessError, HeadlessTimeout, call_tool
        args = {"repo": root, "base_ref": parent, "head_ref": commit, "service": svc}
        try:
            res = call_tool("review_commits", args, timeout=max(1, int(timeout or REVIEW_TIMEOUT)))
        except HeadlessTimeout:
            return f"  review exceeded {timeout}s and was stopped (service {svc})"
        except HeadlessError as e:
            return f"  review unavailable: {e}"
        if "refused" in res:
            return f"  review refused: {res.get('reason', res)}"
        (out / name).write_text(json.dumps(res, indent=1, sort_keys=True, default=str))
        lines = [f"  service: {svc}"] + _review_lines(res, name)
        dl = drift_line(root, res, commit)
        if dl is not None:
            lines.append(dl)
        return "\n".join(lines)
    finally:
        if mine:
            clear_stateless(root)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m deixon_engine.guard.hook")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("install", "uninstall", "run"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default=".")
        if name != "uninstall":
            p.add_argument("--pkg", required=True)
            p.add_argument("--store", required=True)
            p.add_argument("--service", default=None)
            p.add_argument("--review-timeout", type=int, default=REVIEW_TIMEOUT)
            p.add_argument("--review", action=argparse.BooleanOptionalAction, default=True)
        if name == "run":
            p.add_argument("--commit", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "install":
            print(f"installed {install(a.repo, a.pkg, a.store, review=a.review, service=a.service,
                                       review_timeout=a.review_timeout)}")
        elif a.cmd == "uninstall":
            print("removed" if uninstall(a.repo) else "no post-commit hook")
        else:
            print(run(a.repo, a.pkg, a.store, a.commit, a.review, a.service, a.review_timeout))
    except HookRefused as e:
        print(f"refused: {e}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
