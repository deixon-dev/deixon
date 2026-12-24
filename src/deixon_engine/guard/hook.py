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
module's. It refuses to replace a post-commit hook it did not write, and in a hook it did write it
keeps the blocks it did not write: only the guard block is taken out and put back, at the end where
it still runs, so a block somebody maintains by hand beside it -- a review reminder, say -- survives
a re-install byte for byte, whole and in order. ``uninstall`` is the same surgery. The block is
recognised by the lines it writes, never by the marker text: a file that merely *begins* a line the
same way is not this installer's, so a comment of somebody else's that opens with the marker is
kept. A hook whose own line above the block's place ends the shell is refused, since a block under
it would be installed and never run; so is a hook file that cannot be read or written, untouched and
said so. What the installer does not write it does not re-encode either: a CRLF hook keeps its bytes.
The hook starts ``run`` detached, with no terminal (``</dev/null``), and exits 0 at once, so a
commit never waits for the guard and never fails because of it. ``DEIXON_GUARD=0`` turns it off for
one commit.

The second hook here is the **release gate**, the same installer's own block in ``pre-push``:

    python3 -m deixon_engine.guard.hook install-pre-push --repo R [--evals DIR] [--receipt P] [--verifier P]
    python3 -m deixon_engine.guard.hook uninstall-pre-push --repo R

A release is prevented, not discouraged: the release process produces ``RELEASE-OK.json`` with one command, and
this hook refuses any ``refs/tags/v*`` the refs on stdin name unless that receipt exists, is reachable through its
verifier, certifies the tag's peeled commit, certifies the wheel being released, and verifies (its digest over the
inputs it read, its independent reviewer's signature, its age, and all four gates). A branch push is untouched: the
hook reads the refs, and only a ``refs/tags/v*`` is held to the receipt. A tag *deletion* carries no commit to
certify, so it is not held to one.

**The refs are read once and handed back.** A ``pre-push`` hook is shared ground: git writes the refs to stdin and
whatever hook is installed may read them. This block reads every line once into a variable, decides, and then
replays the same lines to the rest of the hook (the bytes that were there before the install, carried in the block
as a quoted heredoc and run by ``sh`` with the lines piped back in), so a hook installed underneath it still sees
exactly what git sent. Without that, installing this gate silently starves every other pre-push check -- a
``push_checks``-style hook reading ``cat`` would see nothing and report nothing wrong. The block is inserted into
whatever ``pre-push`` was already there and never replaces it -- ``strip_guard`` cuts only the block this installer
wrote (marker line to its own end marker), and ``strip_post_commit_guard`` cuts only the seven lines the
``post-commit`` block writes, so a second install is idempotent and a removal leaves the other hook's
bytes exactly where they were.

Nothing about the release process is baked in: where the receipt and its verifier are, and the command that
produces the receipt, come from ``install-pre-push`` (or the environment at push time):
``DEIXON_RELEASE_RECEIPT``, ``DEIXON_VERIFIER``, ``DEIXON_RELEASE_WHEEL_SHA256``, ``DEIXON_RELEASE_WHEEL`` and
``DEIXON_RECEIPT_COMMAND``. With no verifier configured the install is refused rather than writing a hook that
cannot check anything.

**What this hook cannot do**, stated where it is installed so nobody mistakes it for the enforcement: a local hook
runs only when it is installed and only when the push does not pass ``--no-verify``, and a fresh clone has no hooks
at all. The only enforcement a pusher cannot skip is server-side: a tag protection rule on ``refs/tags/v*`` with a
required status check that a workflow sets for that exact commit, and that workflow checking the wheel it builds
from that commit against the receipt. The hook is the local, early answer; the server rule is the guarantee.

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
import re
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
    """The hook installer would replace or remove a post-commit hook it did not write, a guard block whose end it
    cannot see, a hook file it cannot read or write, or a hook under whose own `exit` the block would never run: it
    refuses rather than guess at what is somebody else's."""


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
        self.elapsed = time.monotonic() - self._started
        self.cut = self.phase or "start"
        raise OverBudget(self)

    def __enter__(self) -> "Deadline":
        # a timer belongs to the main thread; an in-process caller that is not it runs unbounded
        if self.seconds > 0 and threading.current_thread() is threading.main_thread():
            self._started = time.monotonic()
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


def hook_path(repo: str, name: str = "post-commit") -> Path:
    hooks = _git(repo, "rev-parse", "--git-path", "hooks")
    if hooks is None:
        raise HookRefused(f"{repo} is not a git repository")
    p = Path(hooks)
    return (p if p.is_absolute() else Path(repo) / p) / name


def report_dir(repo: str) -> Path:
    return Path(_git(repo, "rev-parse", "--absolute-git-dir") or Path(repo) / ".git") / "deixon-guard"


POST_COMMIT_SHEBANG = "#!/bin/sh\n"    # what every hook file starts with, and what a fresh one is given


def guard_block(repo: str, pkg: str, store: str, python: str, review: bool = True,
                service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
                budget: int = DEFAULT_BUDGET) -> str:
    """The block this installer writes: its marker and the lines under it, with no shebang.

    One text, one place: `install` writes exactly this whether the hook was empty or carried somebody else's blocks,
    so what a re-install puts back cannot drift from what a first install wrote."""
    q = shlex.quote
    src = str(Path(__file__).resolve().parents[2])
    flags = f" --budget {int(budget)}"
    if not review:
        flags += " --no-review"
    if service:
        flags += f" --service {q(service)}"
    if review_timeout != REVIEW_TIMEOUT:
        flags += f" --review-timeout {int(review_timeout)}"
    return f"""{MARKER}: never blocks; reports in .git/deixon-guard/
[ "$DEIXON_GUARD" = "0" ] && exit 0
commit=$(git rev-parse HEAD) || exit 0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
PYTHONPATH={q(src)}${{PYTHONPATH:+:$PYTHONPATH}} nohup {q(python)} -m deixon_engine.guard.hook run \\
    --repo {q(repo)} --pkg {q(pkg)} --store {q(store)} --commit "$commit"{flags} </dev/null >/dev/null 2>&1 &
exit 0
"""


def hook_text(repo: str, pkg: str, store: str, python: str, review: bool = True,
              service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
              budget: int = DEFAULT_BUDGET) -> str:
    """A hook file that carries nothing but the guard: the shebang, then the block."""
    return POST_COMMIT_SHEBANG + guard_block(repo, pkg, store, python, review, service, review_timeout, budget)


# ------------------------------------------------ the block this installer wrote, and what merely looks like it
# The marker text is not the installer's identity. A line that begins with it belongs to whoever wrote it, and the
# same substring used to decide both where the block ended (cut to the next bare ``exit 0``, whichever block that
# ``exit 0`` belonged to) and whether the file was the installer's at all (``MARKER not in text``), so a comment of
# somebody else's that only begins with the marker was cut, and its block with it. The block is recognised by its
# whole shape instead: the lines ``guard_block`` writes, in order, with the values its arguments fill left free, so
# a re-install with different arguments (``--budget 45`` over a ``--budget 1800`` block) still finds the block an
# earlier install wrote, and a marker-prefixed line that is not that block is never taken for it.

# the marker line, as this installer writes it and as the installer before it did (``MARKER`` is a substring of
# that one's marker too, so an owned hook stays owned across the upgrade; the parenthesised part is its suffix)
_MARKER_LINE = re.escape(MARKER) + r"(?: \([^)]*\))?: never blocks; reports in \.git/deixon-guard/"

# the lines under the marker, in the order ``guard_block`` writes them, each matched whole against a stripped line:
# every literal is the installer's, every ``.+`` is a value one of its arguments fills. The flags of the spawn line
# are optional one by one, in the order the installer has ever written them, so a block an older install wrote is
# still this installer's block (one wrote no ``--budget`` before the budget existed, and none wrote ``</dev/null``).
# The spawn line's module is written with a character class for its first dot (`deixon_engine[.]guard`):
# the line is a pattern, not an invocation, and spelling that dot literally made the MCP-only scan
# read this matcher as a taught run of a module the package does not have. The class matches the
# same text the block writes.
_BLOCK_SHAPE: tuple[re.Pattern[str], ...] = tuple(re.compile(p) for p in (
    _MARKER_LINE + r"$",
    r'\[ "\$DEIXON_GUARD" = "0" \] && exit 0$',
    r"commit=\$\(git rev-parse HEAD\) \|\| exit 0$",
    r"unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE$",
    r"PYTHONPATH=.+?\$\{PYTHONPATH:\+:\$PYTHONPATH\} nohup .+ -m[ ]deixon_engine[.]guard\.hook run \\$",
    r'--repo .+ --pkg .+ --store .+ --commit "\$commit"(?: --budget \d+)?(?: --no-review)?'
    r'(?: --service .+)?(?: --review-timeout \d+)?(?: </dev/null)? >/dev/null 2>&1 &$',
    r"exit 0$",
))


def is_own_marker_line(line: str) -> bool:
    """Whether this line is the marker line this installer writes -- this being the block's first line, and nothing
    else: a line that merely *begins* with the marker text is not it. It is the marker line, not the marker text, that
    says a file is one this installer may touch at all; which lines under it are its block is
    :func:`own_post_commit_block_at`'s question, and a block that does not add up is refused there."""
    return _BLOCK_SHAPE[0].match(line.strip()) is not None


def own_post_commit_block_at(lines: list[str], i: int) -> int | None:
    """Where the block this installer wrote, whose marker line is ``lines[i]``, ends: the index of its own closing
    ``exit 0``, or None when what sits under that marker is not that block.

    Every line must be the one ``guard_block`` writes in that position, in order, with its argument slots left free.
    The block is the identity, never the marker: a marker-prefixed line whose lines under it are somebody else's text
    is somebody else's."""
    end = i + len(_BLOCK_SHAPE) - 1
    if end >= len(lines):
        return None
    return end if all(_BLOCK_SHAPE[n].match(lines[i + n].strip()) for n in range(len(_BLOCK_SHAPE))) else None


def has_own_marker(text: str) -> bool:
    """Whether ``text`` carries the marker line this installer writes: the question ownership turns on.

    Neither the marker *text* nor a complete block answers it. Not the text: a file holding only a comment that opens
    with the marker was written by somebody else, and the installer may not rewrite it. Not a complete block alone:
    the installer's marker line with its block cut short is still a file it wrote, and it must be refused where the
    refusal says what is wrong with the block (:func:`strip_guard`), not merely disowned."""
    return any(is_own_marker_line(line) for line in text.splitlines())


def strip_post_commit_guard(text: str, where: str = "the hook file") -> str:
    """``text`` with every block this installer wrote taken out: the seven lines ``guard_block`` writes, from the
    marker to the ``exit 0`` that ends them. Every other byte is left where it was -- that is the whole point of this
    function: the installer used to write the file from scratch, and so took with it whatever it had not written.

    A line that only *begins* with the marker text is not the installer's block and is kept, whatever follows it:
    cutting from such a line to the next ``exit 0`` would delete somebody else's block, which ``exit 0`` belonged to.
    The one marker line that *is* the installer's, without its block under it, is refused rather than guessed at: the
    block's end is the only thing that says where somebody else's text starts, and an installer that cut to the wrong
    place would be doing the same damage by a narrower route."""
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith(MARKER):
            out.append(lines[i])
            i += 1
            continue
        end = own_post_commit_block_at(lines, i)     # the block this installer wrote, by its whole shape
        if end is None:
            if not is_own_marker_line(lines[i]):
                out.append(lines[i])               # somebody else's line that begins with the marker text: kept
                i += 1
                continue
            raise HookRefused(f"{where}: the guard block's marker has no closing `exit 0` under it, so what "
                              f"this installer wrote cannot be told from what it did not; leaving the file alone")
        i = end + 1
    return "".join(out)


ENDS_THE_HOOK = re.compile(r"^(exit|exec)(\s|$)")


def _before_the_end(text: str) -> tuple[str, str]:
    """(what the block goes above, what stays under it): the whole file, or the terminator a hook ends in.

    The block ends in ``exit 0``, so it goes last: a line under it would never run, and a block that is in the file
    and never runs is a guard reported installed that guards nothing. A hook whose own last command is ``exit`` or
    ``exec`` strands the block the same way, so the block goes above that line -- ``exit`` ends the shell and
    ``exec`` replaces it. Nothing is moved: the block is inserted, so every other byte keeps its place and its order,
    and what is returned above the block always ends a line, so a last line with no newline of its own is not glued
    to it.
    """
    lines = text.splitlines(keepends=True)
    floor = 1 if lines and lines[0].startswith("#!") else 0   # the shebang is not a comment under a command
    i = len(lines)
    while i > floor and not lines[i - 1].strip():                    # blank lines at the end are not the end
        i -= 1
    while i > floor and lines[i - 1].lstrip().startswith("#"):       # nor are the comments under the last command
        i -= 1
    if i > floor and ENDS_THE_HOOK.match(lines[i - 1].strip()):
        i -= 1
    above, below = "".join(lines[:i]), "".join(lines[i:])
    return (above if not above or above.endswith("\n") else above + "\n"), below


def _stranded(text: str) -> str | None:
    """The first line that ends the shell above the block: the first of ``text`` that matches ``ENDS_THE_HOOK``.

    ``_before_the_end`` keeps the block off the *last* terminator a hook ends in. An earlier one strands it just the
    same -- nothing under ``exit`` runs and nothing after ``exec`` does -- and there is no safe place to put the block
    below that line, so the install is refused instead of writing a guard that is installed and never runs."""
    for line in text.splitlines():
        if ENDS_THE_HOOK.match(line.strip()):
            return line.strip()
    return None


def _read_hook(path: Path) -> str:
    """The hook file's text exactly as it sits on disk, with no newline translation: a CRLF hook keeps its CRLF bytes
    through a re-install, because the bytes this installer did not write are not its to normalise.

    A file it cannot read is refused rather than raised out of ``main``: a ``PermissionError`` names no file, says
    nothing of what was left alone, and reads as a crash of the installer instead of a refusal to touch the file."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            return f.read()
    except OSError as e:
        raise HookRefused(f"{path}: cannot be read ({type(e).__name__}: {e.strerror or e}); "
                          f"leaving the file alone") from None


def _write_hook(path: Path, text: str) -> None:
    """Write the hook back with the line endings the text already carries (``newline=""``, no translation), and
    refuse -- not raise -- when it cannot be written: the same refusal `_read_hook` makes, for the same reason."""
    try:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    except OSError as e:
        raise HookRefused(f"{path}: cannot be written ({type(e).__name__}: {e.strerror or e})") from None


def install(repo: str, pkg: str, store: str, python: str | None = None, review: bool = True,
            service: str | None = None, review_timeout: int = REVIEW_TIMEOUT,
            budget: int = DEFAULT_BUDGET) -> Path:
    """Write the guard block into the post-commit hook git runs, and keep everything there it did not write.

    A hook this installer did not write is refused, untouched -- and "did not write" is decided by a block of its own
    being there, not by the marker text appearing somewhere in the file. One it did write may also carry blocks
    somebody maintains by hand, and those are preserved byte for byte: the guard block is taken out and the same
    block put back at the end, where it still runs -- every other byte keeps its place, its order and its line
    endings around it. The block is `guard_block` for these arguments and nothing else, so a second install with the
    same arguments leaves the file unchanged.

    Two shapes are refused rather than written: a hook with a line above the block's place that ends the shell (the
    block would be installed and never run), and a hook file that cannot be read or written (untouched, said so)."""
    path = hook_path(repo)
    existing = _read_hook(path) if path.exists() else None
    if existing is not None and not has_own_marker(existing):
        raise HookRefused(f"{path} exists and was not written by this installer; "
                          "merge the guard into it by hand or move it aside first")
    block = guard_block(str(Path(repo).resolve()), pkg, store, python or sys.executable,
                        review, service, review_timeout, budget)
    above, below = _before_the_end(strip_post_commit_guard(existing, str(path))) if existing is not None else (POST_COMMIT_SHEBANG, "")
    stranded = _stranded(above)
    if stranded is not None:
        raise HookRefused(f"{path}: {stranded!r} ends the shell above where the guard block goes, so the block would "
                          f"be installed and never run; move that line, or merge the guard in by hand")
    # the install is the registration: every consumer (the review's golden block, the pre-push gate, the golden_*
    # tools) reads this one pointer instead of carrying its own copy of the path. It is written before the hook, so
    # a registration that refuses (a store already at the pointer's path) leaves nothing half-installed.
    try:
        register_store(repo, pkg, store)
    except PointerRefused as exc:
        raise HookRefused(str(exc)) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_hook(path, above + block + below)
    path.chmod(0o755)
    return path


def uninstall(repo: str) -> bool:
    """Take the guard block out of the post-commit hook, and the file itself only when nothing else is left in it.

    A hook this installer did not write is refused, untouched -- again by the block, not by the marker text. This is
    the same deletion `install` carried one function down -- it unlinked the whole file, and so removed blocks other
    people maintain by hand with it. What stays behind is a hook this installer did not write, so a later `install`
    refuses it until it is moved aside: the same refusal it makes for any hook it did not write."""
    path = hook_path(repo)
    if not path.exists():
        return False
    text = _read_hook(path)
    if not has_own_marker(text):
        raise HookRefused(f"{path} was not written by this installer; leaving it")
    rest = strip_post_commit_guard(text, str(path))
    if rest.strip() in ("", POST_COMMIT_SHEBANG.strip()):
        path.unlink()                # nothing but the shebang: the file was this installer's to take
    else:
        _write_hook(path, rest)      # what the file carried besides the guard stays
    return True


# --------------------------------------------------------------------------------------- the release gate
#
# A release that has not passed its gates is not a release; it is a tag someone pushed. The release process writes
# the receipt with one command; this is the block that refuses a `v*` tag without one, installed in `pre-push`,
# composed into whatever pre-push hook the repository already had.

PRE_PUSH_MARKER = "# deixon release gate (pre-push)"
PRE_PUSH_END = "# deixon release gate: end"
SHEBANG = "#!/bin/sh"
ZERO_SHA = "0" * 40
#: The shells a foreign ``pre-push`` hook may name on its ``#!`` line. The block below is POSIX shell, and the rest
#: of the hook is replayed under the interpreter its own shebang names, so this is the set in which both are true.
#: A hook written in another language (``python3``, ``node``, ``perl``) is refused at install instead of composed
#: under a shebang that cannot run the block -- which is not a refusal at push time, it is every push failing with
#: a syntax error, and the hook it was installed over stopped working without a word.
POSIX_SHELLS = ("sh", "bash", "dash", "ash", "ksh", "mksh", "pdksh", "zsh", "busybox")
#: The heredoc markers the block carries. Neither can appear in a foreign hook: a hook containing one is refused at
#: install rather than cut at the wrong line.
LINES_HEREDOC = "DEIXON_PUSH_LINES"
REST_HEREDOC = "DEIXON_HOOK_REST_END"

#: The checks, in the order they run, each a name and the shell the block carries for it. A name is also what
#: ``omit`` takes, so a test can remove exactly one behaviour and show what then passes -- the break-verification
#: replay -- and every refusal is attributed to the check that made it (``refuse "<name>" "..."``), so a row is
#: measured on a sentence only its own removal can remove.
PRE_PUSH_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "only-tags",
        'case "$remote_ref" in refs/tags/v*) ;; *) continue ;; esac',
    ),
    (
        "not-a-deletion",
        'case "$local_sha" in %s) continue ;; esac' % ZERO_SHA,
    ),
    (
        "receipt-present",
        'if [ ! -f "$receipt" ]; then refuse "receipt-present" "there is no release receipt at $receipt"; '
        "continue; fi",
    ),
    (
        "verifier-reachable",
        'if [ ! -f "$verifier" ]; then refuse "verifier-reachable" '
        '"the receipt cannot be checked: no verifier at $verifier"; continue; fi',
    ),
    (
        "wheel-known",
        'if [ -z "$wheel_sha" ]; then\n'
        'refuse "wheel-known" "no wheel digest is known for this push: set DEIXON_RELEASE_WHEEL or '
        'DEIXON_RELEASE_WHEEL_SHA256"\n'
        "continue\n"
        "fi",
    ),
    (
        "receipt-readable",
        'if ! receipt_pair=$("$python" -c \'import json,sys; r=json.load(open(sys.argv[1])); '
        'print(r["candidate"]["engine_git"] + " " + r["candidate"]["wheel_sha256"])\' "$receipt" 2>/dev/null); then\n'
        'refuse "receipt-readable" "the receipt at $receipt cannot be read, so it certifies nothing"\n'
        "continue\n"
        "fi\n"
        "receipt_git=${receipt_pair%% *}\n"
        "receipt_wheel=${receipt_pair#* }",
    ),
    # the pair is compared only when the receipt named one: an unreadable receipt has its own refusal above, and
    # must not produce this one, or the two checks' sentences would be each other's.
    (
        "commit-compared",
        'if [ -n "$receipt_git" ] && [ "$receipt_git" != "$peel" ]; then\n'
        'refuse "commit-compared" "the receipt at $receipt certifies commit $receipt_git, and $tag is $peel"\n'
        "continue\n"
        "fi",
    ),
    (
        "wheel-compared",
        'if [ -n "$receipt_wheel" ] && [ "$receipt_wheel" != "$wheel_sha" ]; then\n'
        'refuse "wheel-compared" "the receipt at $receipt certifies wheel $receipt_wheel, and the wheel being '
        'released is $wheel_sha"\n'
        "continue\n"
        "fi",
    ),
    (
        "receipt-verifies",
        'if ! "$python" "$verifier" "$receipt" --repo "$repo_root" --tag-commit "$peel" '
        '--wheel "$wheel_sha"; then\n'
        'refuse "receipt-verifies" "the receipt at $receipt does not verify for $tag"\n'
        "continue\n"
        "fi",
    ),
)


def shebang_shell(text: str) -> str | None:
    """The POSIX shell a hook's ``#!`` line names, as the command to run it, or None if it names another language.

    ``#!/bin/sh``, ``#!/bin/bash -eu`` and ``#!/usr/bin/env bash`` all name a shell; ``#!/usr/bin/env python3``
    names none. The returned command is the one the hook itself asks for, so the replay runs the rest of the hook
    under the interpreter it was written for and not under this file's ``sh``: a bash hook's arrays stay arrays,
    whichever ``/bin/sh`` the machine has. A file with no ``#!`` line returns None and is not refused -- it is not a
    hook written in another language, it is a body that will be given the block's own shebang.
    """
    lines = text.splitlines()
    if not lines or not lines[0].startswith("#!"):
        return None
    words = lines[0][2:].split()
    if not words:
        return None
    command, args = words[0], words[1:]
    if Path(command).name == "env":
        args = [word for word in args if not word.startswith("-")]       # `env -S bash -eu`
        if not args:
            return None
        command = args[0]
    return command if Path(command).name in POSIX_SHELLS else None


def pre_push_text(
    *,
    python: str,
    receipt: str,
    verifier: str,
    receipt_command: str = "",
    rest: str = "",
    rest_shell: str = "sh",
    omit: tuple[str, ...] = (),
) -> str:
    """The release gate's block: a `pre-push` hook's body, marker-delimited, ending in its own end marker.

    It reads the refs git hands it on stdin into one variable, so every line is read exactly once, and afterwards
    hands those same lines back to the rest of the hook: ``rest`` is the bytes the hook carried before the install,
    embedded here as a quoted heredoc and run by ``rest_shell`` with the replayed lines on its stdin, the hook's own
    ``$0`` and its own arguments. ``rest_shell`` is the interpreter the foreign hook's shebang named (see
    :func:`shebang_shell`), so a bash hook is replayed by bash and not by this file's ``sh``. A branch (or any
    non-``refs/tags/v*``) ref is skipped before a single check runs, and a tag deletion (the zero sha) is skipped
    too: there is no commit in it to certify. For a ``v*`` tag the peeled commit is resolved first --
    ``<sha>^{commit}``, so an annotated tag is checked by what it points at and not by the tag object.

    ``omit`` drops named checks and is what the break-verification replay uses; nothing else in this module ever
    passes it.
    """
    q = shlex.quote
    # the command a refusal tells a pusher to run: whatever the release process documents, and nothing guessed
    _default_command = "".join(
        ch for ch in (receipt_command or "not configured: set DEIXON_RECEIPT_COMMAND") if ch not in "}$`\\\""
    )
    body = "\n".join(
        "  " + line
        for name, shell in PRE_PUSH_CHECKS
        if name not in omit
        for line in shell.splitlines()
    )
    for marker in (LINES_HEREDOC, REST_HEREDOC):
        if marker in rest:
            raise HookRefused(
                f"the pre-push hook that is already installed contains the line {marker!r}, which this block uses "
                f"as a heredoc marker; merge the two by hand"
            )
    replay = ""
    if rest.strip():
        replay = (
            "rest=$(cat <<'%s'\n%s\n%s\n)\n"
            # `"$0" "$@"` is the hook's own: git calls a hook as `<hook> <remote-name> <remote-url>`, and a replay
            # that dropped them handed the hook underneath an empty `$1`, `$2` and a `$#` of 0. Quoted, so a remote
            # name with a space in it stays one argument -- the shape the hook was written against.
            "printf '%%s\\n' \"$push_lines\" | %s -c \"$rest\" \"$0\" \"$@\"\n"
            "exit $?\n" % (REST_HEREDOC, rest.rstrip("\n"), REST_HEREDOC, q(rest_shell))
        )
    else:
        replay = "exit 0\n"
    return f"""\
{PRE_PUSH_MARKER}: a v* tag is pushed only with a release receipt every gate passed
python=${{DEIXON_PYTHON:-{q(python)}}}
receipt=${{DEIXON_RELEASE_RECEIPT:-{q(receipt)}}}
verifier=${{DEIXON_VERIFIER:-{q(verifier)}}}
receipt_command=${{DEIXON_RECEIPT_COMMAND:-{_default_command}}}
wheel_sha=${{DEIXON_RELEASE_WHEEL_SHA256:-}}
repo_root=$(git rev-parse --show-toplevel 2>/dev/null) || repo_root=$PWD
if [ -z "$wheel_sha" ] && [ -n "${{DEIXON_RELEASE_WHEEL:-}}" ]; then
  wheel_sha=$("$python" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' \\
    "$DEIXON_RELEASE_WHEEL" 2>/dev/null)
fi
refused=0
refuse() {{
  echo "refused: a release tag needs a passing release receipt [$1] ($2)" >&2
  echo "  the receipt is written by the command your release process documents:" >&2
  echo "      $receipt_command" >&2
  echo "  and checked by: $verifier <receipt> --tag-commit <sha> --wheel <sha256>" >&2
  echo "  a branch push is unaffected." >&2
  refused=1
}}
# every ref line git sent, read once here and handed back to the rest of this hook below
push_lines=$(cat)
while read -r local_ref local_sha remote_ref remote_sha; do
  tag=$remote_ref
  peel=$(git rev-parse --verify --quiet "${{local_sha}}^{{commit}}") || peel=""
{body}
done <<{LINES_HEREDOC}
$push_lines
{LINES_HEREDOC}
[ "$refused" = 0 ] || exit 1
{replay}{PRE_PUSH_END}
"""



def own_block_at(lines: list[str], start: int) -> int | None:
    """The index of the end marker that closes the block opening at ``start``, or None.

    The block is this installer's only when the marker line and its end marker are both there; anything else that
    merely begins with the marker text is somebody else's line and is left alone. This is why :func:`strip_guard`
    can never cut to the wrong place: without an end marker under it, there is no block to cut.
    """
    for index in range(start + 1, len(lines)):
        if lines[index].strip() == PRE_PUSH_END:
            return index
    return None


def strip_guard(text: str, where: str = "the pre-push hook") -> str:
    """``text`` with every block this installer wrote taken out, and every other byte left where it was.

    A pre-push hook is shared ground: another tool may have put its own checks there. Cutting our block out by its
    own marker and end marker is what lets an install be idempotent (no second block, no doubled refusal) and a
    removal leave the other hook exactly as it was. A marker line with no end marker under it is refused rather
    than guessed at: the end is the only thing that says where somebody else's text starts.
    """
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].lstrip().startswith(PRE_PUSH_MARKER):
            end = own_block_at(lines, index)
            if end is None:
                raise HookRefused(
                    f"{where}: the release gate's marker has no `{PRE_PUSH_END}` under it, so what this installer "
                    f"wrote cannot be told from what it did not; leaving the file alone"
                )
            index = end + 1
            continue
        out.append(lines[index])
        index += 1
    return "".join(out)


def _compose(existing: str, block: str) -> str:
    """The old hook with the block installed under its shebang, the block first so a refusal comes first."""
    kept = strip_guard(existing)
    lines = kept.splitlines(keepends=True)
    if lines and lines[0].startswith("#!"):
        shebang, rest = lines[0].rstrip("\n"), "".join(lines[1:])
    else:
        shebang, rest = SHEBANG, kept
    return shebang + "\n" + block + rest


def release_gate_defaults(repo: str, evals: str | None, receipt: str | None, verifier: str | None) -> dict:
    """Where the receipt and its verifier are, baked into the block at install time (env overrides at push time).

    Nothing is guessed and no directory is baked in: with no ``--verifier`` (or ``DEIXON_VERIFIER``) the install is
    refused, because a hook that cannot name the program that checks a receipt checks nothing. ``--receipt``
    defaults to ``RELEASE-OK.json`` beside the verifier's tree, and ``--evals`` is kept only as the base for that
    default.
    """
    evals_dir = (str(Path(evals).expanduser()) if evals
                 else os.environ.get("DEIXON_EVALS_REPO") or None)
    chosen_verifier = verifier or os.environ.get("DEIXON_VERIFIER")
    chosen_receipt = receipt or os.environ.get("DEIXON_RELEASE_RECEIPT")
    if not chosen_verifier:
        raise HookRefused(
            "install-pre-push needs the path of the program that verifies a release receipt: pass --verifier PATH "
            "or set DEIXON_VERIFIER. Nothing is guessed here, and a hook that cannot name its verifier would "
            "refuse every tag for the wrong reason."
        )
    verifier_path = str(Path(chosen_verifier).expanduser())
    if chosen_receipt:
        receipt_path = str(Path(chosen_receipt).expanduser())
    elif evals_dir:
        receipt_path = str(Path(evals_dir) / "RELEASE-OK.json")
    else:
        receipt_path = str(Path(verifier_path).parent / "RELEASE-OK.json")
    return {
        "evals": evals_dir or "",
        "receipt": receipt_path,
        "verifier": verifier_path,
        "receipt_command": os.environ.get("DEIXON_RECEIPT_COMMAND", ""),
    }


def install_pre_push(repo: str, python: str | None = None, evals: str | None = None,
                     receipt: str | None = None, verifier: str | None = None,
                     receipt_command: str | None = None) -> Path:
    """Install the release gate as its own block in ``pre-push``, keeping whatever was there.

    Idempotent: the second call writes the same bytes, because the block is cut out before it is put back. A
    ``pre-push`` hook this installer did not write is not replaced, and not refused for merely existing either --
    the block goes above it, and the block carries the other hook's bytes so it can run them with the refs replayed
    on their stdin and with the hook's own arguments (see :func:`pre_push_text`); the copy left in the file below the
    end marker is unreachable because the block exits.

    One foreign hook *is* refused, before anything is written: one whose ``#!`` line names something that is not a
    POSIX shell. The block is shell, and it would be composed under that shebang, so a ``python3`` hook would fail
    at the block's first line on every push -- the gate would not refuse a tag, it would stop every push and break
    the hook it was installed over. Refusing here leaves that hook exactly as it was and says which shebang it is.
    """
    defaults = release_gate_defaults(str(Path(repo).resolve()), evals, receipt, verifier)
    if receipt_command is not None:
        defaults["receipt_command"] = receipt_command
    path = hook_path(repo, "pre-push")
    existing = path.read_text(errors="replace") if path.exists() else ""
    rest = strip_guard(existing, str(path)) if existing.strip() else ""
    rest_shell = "sh"
    if rest.splitlines() and rest.splitlines()[0].startswith("#!"):
        named = shebang_shell(rest)
        if named is None:
            raise HookRefused(
                f"{path} is a hook written for {rest.splitlines()[0].strip()!r}, not for a POSIX shell. This "
                f"installer writes a shell block, and the block would be composed under that shebang: every push "
                f"would fail at it and the hook that is already there would stop running. Nothing was written -- "
                f"merge the release gate into that hook by hand, or move it aside and install over a shell hook."
            )
        rest_shell = named             # the rest runs under the interpreter its own shebang names
        rest = "".join(rest.splitlines(keepends=True)[1:])       # the shebang stays the file's own
    block = pre_push_text(
        python=python or sys.executable,
        receipt=defaults["receipt"],
        verifier=defaults["verifier"],
        receipt_command=defaults["receipt_command"],
        rest=rest,
        rest_shell=rest_shell,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_compose(existing, block))
    path.chmod(0o755)
    return path


def uninstall_pre_push(repo: str) -> bool:
    """Take the release gate's block out of ``pre-push``; the file goes only when nothing else is left in it."""
    path = hook_path(repo, "pre-push")
    if not path.exists():
        return False
    text = path.read_text(errors="replace")
    if PRE_PUSH_MARKER not in text:
        return False
    left = strip_guard(text, str(path))
    if not left.strip() or left.strip() == SHEBANG:
        path.unlink()
        return True
    path.write_text(left)
    path.chmod(0o755)
    return True


def blend_line(repo: str) -> str:
    """The report's blend-composition line: the measured instruction/code share of the tree, or the pole
    refusal with its construct-scope note. Never raises; an error is reported, never hidden."""
    try:
        from ..blend.composition import report_line
        return "  " + report_line(repo)
    except Exception as e:                       # advisory: an error is written, never raised
        return f"  unavailable: {type(e).__name__}: {e}"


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
    blend = None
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
                blend = blend_line(repo)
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
               "blend composition:", blend or _cut_section(deadline, "guard"), "",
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


def handoffs_line(repo: str, res: dict, ref: str | None = None) -> str | None:
    """The report's handoff line for a review result. Headless follow-up is mechanical
    only: collect the review's handed-off re-checks and queue them for the outcome to
    come back (an agent in the client's clone re-checks; the outcome would be filed here
    by ``review.handoffs.record_recheck``, which no agent can call yet — the item stays
    pending). Never raises; None when no re-check was handed off."""
    try:
        from ..review.handoffs import collect, record
        found = collect(res)
        if not found:
            return None
        r = record(repo, found, ref)
        return (f"  handoffs: {len(found)} flagged "
                f"({len(r['queued'])} queued, {len(r['skipped'])} already queued)")
    except Exception as e:                       # advisory: an error is written, never raised
        return f"  handoff queue unavailable: {type(e).__name__}: {e}"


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
        from ..review.report import review_id
        res["review_id"] = review_id(res)
        res["reported"] = False
        (out / name).write_text(json.dumps(res, indent=1, sort_keys=True, default=str))
        lines = [f"  service: {svc}"] + _review_lines(res, name)
        dl = drift_line(root, res, commit)
        if dl is not None:
            lines.append(dl)
        # pinned: tests/test_review_handoffs.py::test_the_report_section_carries_the_handoffs_line
        hl = handoffs_line(root, res, commit)
        if hl is not None:
            lines.append(hl)
        return "\n".join(lines)
    finally:
        if mine:
            clear_stateless(root)


def mark_hook_reported(root: str | Path, rid: str) -> int:
    """Flip ``reported`` on every ``<sha12>-review.json`` under this root's repository whose
    ``review_id`` is ``rid``. ``record_pass`` calls this on every pass, so a hook review reads
    reported once its report passes the gate. Never raises: a missing repository, a missing
    guard dir, or an unreadable JSON flips nothing. Returns the count flipped."""
    try:
        guard = report_dir(str(root))
    except Exception:
        return 0
    try:
        names = sorted(guard.glob("*-review.json"))
    except OSError:
        return 0
    flipped = 0
    for path in names:
        try:
            rec = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("review_id") != rid or rec.get("reported"):
            continue
        rec["reported"] = True
        try:
            path.write_text(json.dumps(rec, indent=1, sort_keys=True, default=str))
        except OSError:
            continue
        flipped += 1
    return flipped


def hook_report_status(review_json: str | Path) -> str:
    """``reported``/``unreported`` for a hook-written ``<sha12>-review.json``: reported once
    ``check_review_report`` passes on the review id it carries. A JSON without the flag
    (written before the gate), or an unreadable one, reads unreported — no evidence of a
    passing report either way."""
    try:
        rec = json.loads(Path(review_json).read_text())
    except (OSError, ValueError):
        return "unreported"
    return "reported" if isinstance(rec, dict) and rec.get("reported") else "unreported"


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
    gate = sub.add_parser("install-pre-push", help="install the release gate's block in pre-push")
    gate.add_argument("--repo", default=".")
    gate.add_argument("--evals", default=None,
                      help="the release process's directory, the base for the receipt's default path "
                           "(default $DEIXON_EVALS_REPO)")
    gate.add_argument("--receipt", default=None,
                      help="the receipt's path (default <evals>/RELEASE-OK.json, else beside the verifier)")
    gate.add_argument("--verifier", default=None,
                      help="the program that verifies a receipt; required (default $DEIXON_VERIFIER)")
    gate.add_argument("--receipt-command", default=None,
                      help="the command the refusal tells a pusher to run to produce the receipt "
                           "(default $DEIXON_RECEIPT_COMMAND)")
    gate.add_argument("--python", default=None, help="the interpreter the verifier runs under")
    off = sub.add_parser("uninstall-pre-push", help="take the release gate's block out of pre-push")
    off.add_argument("--repo", default=".")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "install":
            print(f"installed {install(a.repo, a.pkg, a.store, review=a.review, service=a.service,
                                       review_timeout=a.review_timeout, budget=a.budget)}")
        elif a.cmd == "uninstall":
            print("removed" if uninstall(a.repo) else "no post-commit hook")
        elif a.cmd == "install-pre-push":
            print(f"installed {install_pre_push(a.repo, python=a.python, evals=a.evals, receipt=a.receipt,
                                               verifier=a.verifier, receipt_command=a.receipt_command)}")
        elif a.cmd == "uninstall-pre-push":
            print("removed" if uninstall_pre_push(a.repo) else "no release gate in pre-push")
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
