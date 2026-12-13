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
detached, with no terminal (``</dev/null``), and exits 0 at once, so a commit never waits for the
guard and never fails because of it. ``DEIXON_GUARD=0`` turns it off for one commit.

``run`` guards ``<commit>^1..<commit>`` advisory-only (no gate) and writes the report to
``<git dir>/deixon-guard/<sha12>.txt``, and to ``latest.txt`` when that commit is still ``HEAD``. Runs
queue on a lock. Whatever happens (a first commit, no store, a guard error), ``run`` writes a
report saying so and returns normally. It never re-approves: making a change the new golden is
the person's step (deixon_engine/skills/change-guard.md). The one exception to the name: a run the
budget stopped while it was still queued writes ``<sha12>.queued.txt`` and leaves ``latest.txt``
alone, because its "no verdict" must never replace the verdict a complete report holds for that
commit, nor stand in ``latest.txt`` as that commit's report.

One run carries a wall-clock budget (``--budget``, default 1800 s), armed here with
``signal.setitimer``: ``SIGALRM`` interleaves between bytecodes, so it reaches the pure-Python index
and survey work that a socket or subprocess timeout cannot. It is armed *before* the run queues for
the lock, so the wait is inside the budget as well: three hooks can queue, and the one at the back
waits the two in front of it at 0% CPU, which is time the run spent and its own clock must count. A
run that passes its budget is ended, its children are ended with it, and it still writes its report
-- saying which phase it was cut in and what had finished, ``waiting for the guard lock`` and
``finished: nothing`` when it never got the lock at all -- and exits 0, because the guard's value is
the verdict and a report that says it was stopped is worth more than silence. The default is 1800 s,
not 900: a cold run of this repository has been measured at about 19 minutes, so 900 s would truncate
an honest run.

What that costs, at those two numbers: this repository's cold run is about 1140 s and the shipped
budget is 1800 s, so a queue of three cold runs no longer ends with three verdicts. The first holds
the lock for ~1140 s; the second reaches the lock with ~660 s of its budget left and is cut short of
its own ~1140 s; the third waits behind ~2280 s of the two ahead -- longer than its whole budget --
so it is stopped in the queue and ends with no verdict at all, where before this change it waited
the queue out at 0% CPU and had its verdict at about 3420 s, late. Each is the price of the clock
counting the queue; a run that does not wait for the lock is unaffected.

``run`` also makes itself its own process group, so a deadline outside it (a wrapper's
``timeout``) can end the review server with it: ``kill -- -PGID``, never just the wrapper.

The report also names the slice proposals the commit touches
(``review/touched.py``, in every track, unscreened first), when ``<pkg>`` changed; a flag is not a finding.
``DEIXON_TOUCHED=0`` turns that section off (it proposes slices on the whole package: ~85 s on this repository).
That figure is a warm estimate; a cold run has been measured with this section taking over ten minutes on the
same repository. The two numbers disagree and why is its own measurement, unmeasured here and not chased by the
wall-clock budget above -- which only ends such a run, and reports that it ended. The section reads the parent's
proposals from a cache under ``deixon-guard/proposals/`` when an earlier run left them, and each run caches its
own commit's proposals as well, for the next one.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from ..errors import Refusal
from .pointer import PointerRefused, register_store

MARKER = "# deixon advisory guard"   # a substring of older hooks' marker too, so they stay recognised

REVIEW_TIMEOUT = 600
REVIEW_SHOWN = 10

# One run's wall-clock budget. 1800 s, not 900: a cold run of this repository has been measured at
# 19 minutes (guard 408 s, touched proposals 733 s, review 487 s of it overlapped), so 900 s would
# truncate a run that was doing honest work.
DEFAULT_BUDGET = 1800
CHILD_GRACE = 1.0                    # seconds a child gets to leave on TERM before it is killed


class HookRefused(Refusal):
    """The hook installer would replace or remove a post-commit hook it did not write."""


class OverBudget(BaseException):
    """The run passed its wall-clock budget: the deadline ended it in the phase it names.

    A ``BaseException`` on purpose. Every section and guard step here catches ``Exception`` to stay
    advisory, and a budget one of them could swallow would not bound anything.
    """

    def __init__(self, deadline: "Deadline"):
        super().__init__(deadline.stopped)
        self.deadline = deadline


class Deadline:
    """One run's wall-clock box, armed in the main thread with ``signal.setitimer``.

    ``SIGALRM`` interleaves between bytecodes, so it interrupts the pure-Python index and survey work
    that a socket or subprocess timeout cannot: this is the box for a run that is *busy*, not blocked.
    Each phase the run enters is recorded, so a cut can name the phase it cut and what finished
    before it, and the report written afterwards still says what the guard found.
    """

    def __init__(self, seconds: float):
        self.seconds = float(seconds or 0)
        self.phase: str | None = None
        self.finished: list[str] = []
        self.cut: str | None = None
        self.elapsed = 0.0
        self.armed = False
        self._started = 0.0
        self._previous = None

    def at(self, phase: str) -> None:
        """The phase the run is entering now."""
        self.phase = phase

    def done(self, phase: str) -> None:
        """The phase that finished, in order: the report lists these when the deadline cut the run."""
        self.finished.append(phase)
        self.phase = None

    def _fire(self, signum, frame):
        signal.setitimer(signal.ITIMER_REAL, 0)         # one cut, not a storm of them
        self.elapsed = time.time() - self._started
        self.cut = self.phase or "start"
        raise OverBudget(self)

    def __enter__(self) -> "Deadline":
        # a timer belongs to the main thread; an in-process caller that is not it runs unbounded
        if self.seconds > 0 and threading.current_thread() is threading.main_thread():
            self._started = time.time()
            self._previous = signal.signal(signal.SIGALRM, self._fire)
            self.armed = True
            signal.setitimer(signal.ITIMER_REAL, self.seconds)      # the box: one run, one deadline
        return self

    def __exit__(self, *exc) -> bool:
        if self.armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self._previous)
            self.armed = False
        return False

    @property
    def stopped(self) -> str:
        """The report's line for a run the deadline ended: the budget, the phase, and what finished."""
        return (f"budget:  stopped after {self.elapsed:.2f}s in phase {self.cut!r} "
                f"(the run's budget is {self.seconds:g}s); "
                f"finished: {', '.join(self.finished) or 'nothing'}")


def own_group() -> None:
    """Make this process its own process group, before it starts a child.

    The installed hook starts ``run`` detached, and this is what lets a deadline end the review server
    with it -- ``kill -- -PGID`` -- instead of leaving it behind, without ever reaching the group of
    whatever started the run.
    """
    with contextlib.suppress(OSError):
        os.setpgrp()


def _ps(args: list[str]) -> list[list[str]]:
    """One ``ps`` read, as whitespace-split rows: the only way Python lists this machine's processes, and
    what :func:`end_children` needs to find the run's own children. No ``ps`` finds nothing rather than
    failing, because the report matters more than the cleanup."""
    try:
        r = subprocess.run(["ps", *args], capture_output=True, text=True)
    except OSError:
        return []
    return [line.split() for line in r.stdout.splitlines() if line.split()]


def _process_table() -> list[tuple[int, int]]:
    """(pid, ppid) for every process this machine runs."""
    rows = _ps(["-A", "-o", "pid=", "-o", "ppid="])
    return [(int(f[0]), int(f[1])) for f in rows if len(f) == 2 and f[0].isdigit() and f[1].isdigit()]


def descendants(pid: int) -> list[int]:
    """Every process below ``pid``, however deep: the review server and whatever it started."""
    table, found, frontier = _process_table(), [], [pid]
    while frontier:
        below = [child for child, parent in table if parent in frontier]
        found += below
        frontier = below
    return found


def _running(pids: list[int]) -> list[int]:
    """Those of ``pids`` still running. A zombie has exited and is not one: only its waiter is left."""
    if not pids:
        return []
    live = []
    for fields in _ps(["-o", "pid=", "-o", "stat=", "-p", ",".join(str(p) for p in pids)]):
        if len(fields) >= 2 and fields[0].isdigit() and not fields[1].startswith("Z"):
            live.append(int(fields[0]))
    return live


def end_children(grace: float = CHILD_GRACE) -> list[int]:
    """End every process this run started, so a deadline leaves nothing behind running.

    These are the run's own process group (``own_group``), so an outer ``kill -- -PGID`` reaches the same
    set. TERM first and KILL after a short grace, as a group kill should; nothing outside this run's
    descendants is ever signalled.
    """
    pids = descendants(os.getpid())
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGTERM)
    end = time.time() + grace
    while time.time() < end and _running(pids):
        time.sleep(0.02)
    for pid in _running(pids):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)
    return pids


def _git(repo: str, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def _git_bytes(repo: str, *args: str) -> bytes | None:
    """One git read as the bytes git holds, with no text round-trip: no newline translation, nothing stripped.

    A store's digest is taken over exactly the bytes it is made of, so the copy staged from the parent's commit has to
    be the blob itself -- ``sha256`` of this equals ``sha256(git show <ref>:<store>)`` -- and not a text read, which
    loses the trailing newline approval writes and turns a CRLF checkout's endings into LF: the digest would then name
    a file the commit never held."""
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def _store_text(data: bytes | None) -> str | None:
    """A git read of a store as text, for the store's own JSON rules (``store_changes``). The bytes are staged as they
    are; only this reading of them is text."""
    return None if data is None else data.decode("utf-8", "replace")


def hook_path(repo: str) -> Path:
    hooks = _git(repo, "rev-parse", "--git-path", "hooks")
    if hooks is None:
        raise HookRefused(f"{repo} is not a git repository")
    p = Path(hooks)
    return (p if p.is_absolute() else Path(repo) / p) / "post-commit"


def report_dir(repo: str) -> Path:
    return Path(_git(repo, "rev-parse", "--absolute-git-dir") or Path(repo) / ".git") / "deixon-guard"


def hook_text(repo: str, pkg: str, store: str, python: str, review: bool = True,
              service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
              budget: int = DEFAULT_BUDGET) -> str:
    q = shlex.quote
    src = str(Path(__file__).resolve().parents[2])
    flags = f" --budget {int(budget)}"
    if not review:
        flags += " --no-review"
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
    --repo {q(repo)} --pkg {q(pkg)} --store {q(store)} --commit "$commit"{flags} </dev/null >/dev/null 2>&1 &
exit 0
"""


def install(repo: str, pkg: str, store: str, python: str | None = None, review: bool = True,
            service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
            budget: int = DEFAULT_BUDGET) -> Path:
    path = hook_path(repo)
    if path.exists() and MARKER not in path.read_text(errors="replace"):
        raise HookRefused(f"{path} exists and was not written by this installer; "
                          "merge the guard into it by hand or move it aside first")
    # the install is the registration: every consumer (the review's golden block, the pre-push gate, the golden_*
    # tools) reads this one pointer instead of carrying its own copy of the path. It is written before the hook, so
    # a registration that refuses (a store already at the pointer's path) leaves nothing half-installed.
    try:
        register_store(repo, pkg, store)
    except PointerRefused as exc:
        raise HookRefused(str(exc)) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hook_text(str(Path(repo).resolve()), pkg, store, python or sys.executable,
                              review, service, review_timeout, budget))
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
        service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
        budget_seconds: float = DEFAULT_BUDGET) -> Path:
    """One run for one commit, inside its wall-clock budget. A run the budget ends still writes its
    report -- the deadline's line names the phase it cut and what finished -- and returns normally.

    The budget covers the wait for the lock as well as the work. The deadline is armed *before*
    ``flock``, so a run that queues behind another one is ended by its own clock instead of waiting out
    the holder's hold: time spent queued is the run's time, whether or not it has a core to burn. A run
    the budget ends while it is still queued writes one report saying it stopped in phase ``waiting for
    the guard lock`` with ``finished: nothing``, runs none of its phases, and never touches the lock the
    holder still owns. That report is ``<sha12>.queued.txt``, not the commit's own ``<sha12>.txt``, and
    ``latest.txt`` is left as it was: a run that never looked at the commit has no verdict to put where a
    complete report's verdict for the same commit already sits. Its ``parent:`` line says the parent was
    not read, not ``-``, which is what a root commit prints."""
    out = report_dir(repo)
    out.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    parent = stats = body = flags = examined = seconds = t1 = t2 = again = None
    t0 = None
    locked = False                                # whether this run ever got the lock, so it looked at the commit
    deadline = Deadline(budget_seconds)
    with open(out / ".lock", "w") as lock:
        try:
            # the exit stack keeps the parent's staged store alive across both halves: the guard judges it, and the
            # review must judge those same bytes, so it is closed only when the run is done with them
            with deadline, contextlib.ExitStack() as stores:   # the box covers the queue and every phase, index work included
                deadline.at("waiting for the guard lock")
                fcntl.flock(lock, fcntl.LOCK_EX)  # overlapping commits queue here, inside the budget
                locked = True
                deadline.at("guard")
                t0 = time.time()
                parent = _git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^1")
                store_path = Path(store) if Path(store).is_absolute() else Path(repo) / store
                judged = None                        # the store bytes the guard judges; the review judges the same
                if parent is None:
                    body = f"{commit[:12]} has no parent: nothing to compare."
                elif not store_path.exists():
                    body = (f"no golden store at {store_path}. Approve one with the golden_approve tool "
                            f"(your agent runs it): repo={repo} pkg={pkg} store={store}")
                else:
                    try:
                        from .jit import run as guard
                        # the parent's committed store, kept open for the review half (:E3 review below)
                        judged, notes = stores.enter_context(parent_store(repo, store_path, parent, commit))
                        # registry=False: judge the commit's tree file, never the registry's LATEST
                        _, body, stats = guard(repo, parent, commit, pkg, judged, gate=False, registry=False)
                        if notes:
                            body = "\n".join(notes) + "\n\n" + body
                    except Exception:                    # advisory: an error is reported, never raised
                        body = "the guard failed:\n" + traceback.format_exc(limit=8)
                seconds = time.time() - t0
                deadline.done("guard")
                t1 = time.time()
                deadline.at("touched proposals")
                flags = (touched_section(repo, pkg, parent, commit) if parent is not None
                         else "no parent: nothing touched")
                deadline.done("touched proposals")
                t2 = time.time()
                deadline.at("E3 review")
                # the guard's bytes, not the working copy's: a commit that changes the tracked store would otherwise
                # have the two halves of this one report answer the same question differently (the store the guard
                # judged says BLOCKING, the working copy's says "nothing here can refuse this change")
                examined = (review_section(repo, parent, commit, out, service, review_timeout, store=judged)
                            if review else "  off (installed with --no-review)")
                deadline.done("E3 review")
                deadline.at("proposals cache")
                own = fill_cache(repo, pkg, commit)  # after the report's sections, for the next commit
                if own is not None and parent is not None and "(from the parent's proposals, cached)" in flags:
                    # a commit can create proposals it touches, which the parent's cannot hold: recheck with its own
                    deadline.at("touched recheck")
                    second = touched_section(repo, pkg, parent, commit, own=own)
                    if second != flags:
                        again = second
                    deadline.done("touched recheck")
        except OverBudget:
            end_children()                        # the review server goes with the run, not after it
        if again is not None:
            flags += "\n  updated with the commit's own proposals:\n" + again
        queued = not locked                       # stopped in the queue: it never read the commit, so no verdict
        text = "\n".join([
            f"commit:  {commit}", f"parent:  {_parent_line(parent, queued)}", f"package: {pkg}",
            f"started: {started}", f"seconds: {_seconds(seconds)}", ""]
            + ([deadline.stopped, ""] if deadline.cut else [])
            + [_body(body, deadline), "",
               "stats: " + (json.dumps(stats, sort_keys=True) if stats is not None else "-"), "",
               "touched proposals:", flags or _cut_section(deadline, "touched proposals"),
               f"touched seconds: {_seconds(None if t1 is None else time.time() - t1)}", "",
               "E3 review:", examined or _cut_section(deadline, "E3 review"),
               f"review seconds: {_seconds(None if t2 is None else time.time() - t2)}", ""])
        path = out / f"{commit[:12]}.{'queued.txt' if queued else 'txt'}"
        path.write_text(text)
        # a run for an older commit leaves latest alone; so does a queue-stopped one: it would put a
        # "no verdict" where a complete report for this commit already stands
        if not queued and _git(repo, "rev-parse", "HEAD") == commit:
            (out / "latest.txt").write_text(text)
    return path


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _parent_line(parent: str | None, queued: bool) -> str:
    """The report's ``parent:`` value. ``-`` means the commit has no parent (a root commit); a run the
    budget stopped in the queue never read the parent at all, and says so, because the same token there
    would read as a first commit."""
    if parent is not None:
        return parent
    return "not read (the run stopped waiting for the lock)" if queued else "-"


def _body(body: str | None, deadline: Deadline) -> str:
    """The guard's report, or -- for a run the budget ended before the guard finished -- a line that says
    so instead of anything that could be read as a verdict."""
    if body is not None:
        return body
    return (f"the guard did not finish: the deadline ended the run in phase {deadline.cut!r}, "
            f"so this commit has no verdict.")


def _cut_section(deadline: Deadline, phase: str) -> str:
    """A section the deadline cut before it produced anything: never a half-written one."""
    return (f"  stopped: the run's {deadline.seconds:g}s budget ended it in phase {deadline.cut!r} "
            f"before this section finished")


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

    The copy staged here is the parent's blob byte for byte: it comes from git as bytes, with no text round-trip, so
    the digest the review records over it equals ``sha256(git show <parent>:<store>)`` and a person re-checking the
    review later hashes the same bytes it was made with. A store git does not track is read from the working copy (as
    before), and the note says so."""
    import tempfile
    try:
        rel = store_path.resolve().relative_to(Path(repo).resolve()).as_posix()
    except ValueError:
        rel = None
    old = _git_bytes(repo, "show", f"{parent}:{rel}") if rel else None
    new = _git_bytes(repo, "show", f"{commit}:{rel}") if rel else None
    if old is None:
        note = ("golden store new in this commit: judged against it as committed" if new is not None else
                "golden store not tracked by git: read from the working copy (the parent's cannot be read)")
        yield store_path, [note]
        return
    with tempfile.TemporaryDirectory(prefix="dxe-golden-") as tmp:
        p = Path(tmp) / store_path.name
        p.write_bytes(old)                        # the blob's own bytes: what the digest names
        yield p, store_changes(_store_text(old), _store_text(new))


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
    from ..review.golden import render as render_golden
    lines += [f"  {ln}" for ln in render_golden(res.get("golden") or {})]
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


def stage_store(repo: str, out: Path, store: str | Path | None = None) -> Path | None:
    """A byte-identical copy of the golden store the guard judged, under ``<git dir>/deixon-guard/golden.json``.

    Two reasons, both binding: a review reads only the repository it reviews, and a recorded review can be re-checked
    later with the exact bytes it was made with — the review's ``golden.digest`` is the sha256 of these bytes, and on
    the hook's path the bytes handed in are the parent's committed blob as git holds it (``parent_store``), so
    ``sha256(git show <parent>:<store>)`` is that same digest. Nothing verifies or reads the digest back today: it
    names the bytes for a person, and no tool takes it as an input. None when there is no store to stage. The bytes
    staged are the ones handed in, never a lookup of its own: staging the registered pointer where the guard judged the
    parent's committed store is how the two halves of one report came to disagree (``review_section``).
    """
    src = Path(store) if store else None
    try:
        if src is None or not src.is_file():
            return None
        dest = Path(out) / "golden.json"
        dest.write_bytes(src.read_bytes())
        return dest
    except OSError:
        return None


def review_section(repo: str, parent: str | None, commit: str, out: Path,
                   service: str | None = None, timeout: int = REVIEW_TIMEOUT,
                   store: str | Path | None = None) -> str:
    """E3: the report's change-review section for ``parent..commit``. Never raises:
    the review runs ``review_commits`` in a subprocess with a timeout, and the full
    JSON lands beside the report. ``DEIXON_REVIEW=0`` skips it for one run. ``store`` is the golden store
    the guard half judged — the parent's committed bytes, never the working copy's — and the review gets a
    byte-identical staged copy of *that*, so the two halves of this one report cannot answer the same
    question differently. ``None`` means the guard half judged no store, and the review is told exactly that
    (``review.golden.NO_STORE``): it reads no registered pointer and makes no golden claim. ``None`` is never
    handed to the review itself, where it would mean "resolve the pointer" and let the review half claim a
    baseline the guard half never saw."""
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
        from ..review.golden import NO_STORE
        args = {"repo": root, "base_ref": parent, "head_ref": commit, "service": svc}
        staged = stage_store(root, out, store)
        # never left open: the review judges the guard half's own bytes, or is told outright that no store was judged.
        # A review resolving the pointer for itself is the second claim this one report must not carry.
        args["store"] = str(staged) if staged is not None else NO_STORE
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
            p.add_argument("--budget", type=int, default=DEFAULT_BUDGET, metavar="SECONDS",
                           help="wall-clock budget for one run (default %(default)s)")
        if name == "run":
            p.add_argument("--commit", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "install":
            print(f"installed {install(a.repo, a.pkg, a.store, review=a.review, service=a.service,
                                       review_timeout=a.review_timeout, budget=a.budget)}")
        elif a.cmd == "uninstall":
            print("removed" if uninstall(a.repo) else "no post-commit hook")
        else:
            if argv is None:
                # this is the hook's own process, not a library call inside somebody else's, so it may take
                # a process group of its own: an outer deadline's kill then takes the review server with it
                own_group()
            print(run(a.repo, a.pkg, a.store, a.commit, a.review, a.service, a.review_timeout, a.budget))
    except HookRefused as e:
        print(f"refused: {e}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
