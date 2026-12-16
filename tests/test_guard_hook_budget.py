"""The post-commit guard, bounded: one run carries a wall-clock budget, and the budget is what ends a run
that is busy rather than blocked.

The measured shape this answers: a fast ``ast.walk``/set fixpoint in the index and survey work, at ~100% of
one core for minutes, in a process nothing bounded. A socket or subprocess timeout never reaches that work
(it is not waiting on anything), so the run arms ``signal.setitimer``: SIGALRM interleaves between bytecodes,
and the report says which phase it was cut in and what had finished.

Two things must hold at once, and a test holds each:

* a run the deadline ends returns at once, writes its report -- never a half-written verdict -- says which
  phase it cut and what finished, and leaves no child of it running: the review server goes with it;
* a run inside its budget is untouched: the whole verdict, and no deadline line at all.

And one more, for the queue: runs queue on ``deixon-guard/.lock``, and three hooks can queue at once. A
run that waits behind another one waits at 0% CPU -- time it spent, so the budget covers the wait too. A
run whose budget ends while it is still queued returns on its own clock, writes one report saying it
stopped in phase ``waiting for the guard lock`` with ``finished: nothing``, runs none of its phases, and
leaves the holder's lock (and the holder's run) untouched. That report is ``<sha12>.queued.txt`` and
``latest.txt`` is not repointed for it: a run that never read the commit must not put its "no verdict"
where a complete report's verdict for the same commit already stands, and its ``parent:`` line says the
parent was not read rather than printing the dash a root commit prints.

The installed text carries the budget and starts the run with no terminal. ``tests/guard_budget_mutations.py``
replays the ways this gate can be removed, so the claims here cannot rot into prose.
"""

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from deixon_engine.guard import hook, jit
from deixon_engine.mcp import headless
from guard_budget_mutations import MUTATIONS, alive, budget_repo, heavy_guard, hold_the_lock, lock_is_held, \
    measure_all, quick_guard, render, review_child, wait_for_file
from test_guard_hook import BOX_CODE2, _commit_file, _race_repo, _sha, _spec_repo, _store

BUDGET = 2                       # seconds: the deadline every budget test arms
GUARD_SPIN = 30                  # what the heavy guard stand-in would burn without a deadline
CHILD_SLEEP = 600                # the review child's stand-in: far past any budget here
LOCK_HOLD = 16                   # what the lock holder holds for: past the 15 s the field showed
LOCK_BOUND = BUDGET + 4          # what a queued run may take: its budget and a small grace


# --------------------------------------------------------------------------------------------- 1. the exit

def test_an_over_budget_run_exits_at_once_writes_its_report_and_reaps_its_child(tmp_path, monkeypatch):
    repo = budget_repo(tmp_path)
    sha = _sha(repo)
    spawned: list = []

    # (a) cut in the guard: the run returns, and its report names the budget and the phase it cut without
    #     presenting a verdict it never reached.
    monkeypatch.setattr(jit, "run", heavy_guard(GUARD_SPIN))
    monkeypatch.setattr(headless, "call_tool", review_child(spawned, CHILD_SLEEP))
    t0 = time.time()
    report = hook.run(str(repo), "pkg", "golden.json", sha, budget_seconds=BUDGET).read_text()
    elapsed = time.time() - t0
    assert elapsed < 6, f"the budget did not bound the run: it took {elapsed:.1f}s"
    assert "budget:  stopped after" in report, report                        # the budget is named
    assert f"(the run's budget is {BUDGET}s)" in report, report
    assert "in phase 'guard'" in report, report                             # the phase it cut
    assert "finished: nothing" in report, report
    assert "the guard did not finish" in report, report                     # not a half-written verdict
    assert "stats: -" in report, report
    assert "touched proposals:" in report and "E3 review:" in report, report  # the shape stays greppable
    assert spawned == [], "the run started its review child after the deadline had already ended it"

    # (b) cut in the review, with its server child running: the child is not left behind
    monkeypatch.setattr(jit, "run", quick_guard())
    monkeypatch.setenv("DEIXON_TOUCHED", "0")     # a fixed shape for the phases that come before the review
    t0 = time.time()
    report = hook.run(str(repo), "pkg", "golden.json", sha, budget_seconds=BUDGET).read_text()
    elapsed = time.time() - t0
    assert elapsed < 6, f"the budget did not bound the run: it took {elapsed:.1f}s"
    assert "in phase 'E3 review'" in report, report
    assert "finished: guard, touched proposals" in report, report
    assert 'stats: {"modules": 0}' in report, report      # the verdict that did finish is kept
    assert len(spawned) == 1, f"the review child was not started: {spawned}"
    child = spawned[0]
    assert child.wait(timeout=10) in (-15, -9), f"the deadline did not kill the child: {child.returncode}"
    assert not alive(child.pid), "the review child is still running after the run returned"

    # the installed text, on the same test: the budget is baked in, the run reads no terminal, and the hook
    # is still exactly one background spawn that exits 0
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert f"--budget {hook.DEFAULT_BUDGET}" in text, text
    assert "</dev/null" in text, text
    assert text.count(" &\n") == 1 and "nohup" in text, text
    assert text.rstrip().endswith("exit 0"), text


# --------------------------------------------------------------------------------------- 2. the ordinary run

def test_a_live_commit_still_gets_its_whole_verdict_and_no_deadline_line(tmp_path):
    repo = _spec_repo(tmp_path)
    _store(repo)
    _commit_file(repo, "pkg/box.py", BOX_CODE2)
    sha = _sha(repo)
    out = hook.report_dir(str(repo))
    report = hook.run(str(repo), "pkg", "golden.json", sha).read_text()    # the shipped default budget

    assert "no temporal or structural change in modelled slices" in report     # the guard's body
    assert "stats: {" in report                                                # and its stats
    assert "touched proposals:" in report and "proposal(s)" in report
    assert "E3 review:" in report and "service: shop" in report
    assert "1 module(s) re-checked" in report
    assert "budget" not in report, "a run inside its budget must carry no deadline line"
    assert (out / "latest.txt").read_text() == report
    assert (out / "latest.txt").read_text() == (out / f"{sha[:12]}.txt").read_text()


def test_the_budget_defaults_to_1800_and_reaches_both_commands(tmp_path):
    repo = _race_repo(tmp_path)
    assert hook.DEFAULT_BUDGET == 1800            # 900 s would truncate the measured cold run
    assert "--budget 1800" in hook.install(str(repo), "pkg", "golden.json").read_text()

    # `install` takes it, and a second install of the same text is the same bytes: still idempotent
    assert hook.main(["install", "--repo", str(repo), "--pkg", "pkg", "--store", "golden.json",
                      "--budget", "45"]) == 0
    hook_path = repo / ".git" / "hooks" / "post-commit"
    assert "--budget 45" in hook_path.read_text()
    assert hook.install(str(repo), "pkg", "golden.json", budget=45).read_text() == hook_path.read_text()

    # `run` takes its own, and says so
    helped = subprocess.run([sys.executable, "-m", "deixon_engine.guard.hook", "run", "--help"],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL,
                            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert helped.returncode == 0, helped.stderr
    assert "--budget" in helped.stdout and "1800" in helped.stdout, helped.stdout


def test_the_run_leads_its_own_process_group_so_a_group_kill_takes_its_child(tmp_path):
    """The whole point of the group: a deadline outside the run can end the review server with it.
    Verified by doing it -- the hook's own entry point makes the run a group leader, starts a child, and
    both go on ``kill -- -PGID``."""
    import signal

    repo = budget_repo(tmp_path)
    seen = tmp_path / "pids.txt"
    script = "\n".join([
        "import os, subprocess, sys, time",
        "from deixon_engine.guard import hook, jit",
        "def stand_in(*a, **k):",
        "    kid = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])",
        f"    open({str(seen)!r}, 'w').write(' '.join(str(p) for p in (os.getpid(), kid.pid, os.getpgrp())))",
        "    time.sleep(600)                      # the heavy guard, standing still until something ends it",
        "    return None, 'never', None",
        "jit.run = stand_in",
        f"sys.argv = ['hook', 'run', '--repo', {str(repo)!r}, '--pkg', 'pkg', '--store', 'golden.json',",
        f"            '--commit', {_sha(repo)!r}]",
        "hook.main()",
    ])
    leader = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.DEVNULL,
                              env={**os.environ,
                                   "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    pgid: int | None = None
    try:
        end = time.time() + 60
        while not seen.exists() and time.time() < end:
            time.sleep(0.05)
        pid, kid, pgid = (int(part) for part in seen.read_text().split())
        assert pid == leader.pid
        assert pgid == pid, "the run is not its own process group leader"
        assert kid not in (os.getpid(), pid) and alive(kid)
        os.killpg(pgid, signal.SIGTERM)                # never the wrapper alone
        pgid = None                                    # the group is gone: nothing left to clean up
        assert leader.wait(timeout=10) == -signal.SIGTERM, leader.returncode
        end = time.time() + 10
        while alive(kid) and time.time() < end:
            time.sleep(0.05)
        assert not alive(kid), "the group's kill did not reach the child"
    finally:
        if pgid is not None:                           # nothing of this test outlives it, however it ended
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pgid, signal.SIGKILL)
        if leader.poll() is None:
            leader.kill()
        leader.wait(timeout=10)


# --------------------------------------------------------------------------------- 3. the queue for the lock

def test_a_run_queued_behind_the_guard_lock_is_ended_by_its_own_budget(tmp_path, monkeypatch):
    """A run waits at 0% CPU while another process holds ``deixon-guard/.lock``, so that wait is the run's
    own time and its budget must end it. On a 2 s budget behind a 16 s holder the run comes back in about
    2 s, its one report says it stopped in phase 'waiting for the guard lock' with 'finished: nothing', it
    runs none of its phases -- and the holder, another process's run, is not disturbed: it still holds the
    lock when the waiter returns, and still writes its own verdict afterwards.

    The holder is a sibling, not the waiter's child: git starts each hook itself, and a run's cleanup ends
    its own descendants (``hook.end_children``), never another run."""
    repo = budget_repo(tmp_path)
    sha = _sha(repo)
    out = hook.report_dir(str(repo))
    report_path = out / f"{sha[:12]}.txt"
    done = tmp_path / "holder.done"
    hold_the_lock(out / ".lock", repo, sha, LOCK_HOLD, done)      # another process's run holds the lock
    spawned: list = []
    monkeypatch.setattr(jit, "run", heavy_guard(GUARD_SPIN))
    monkeypatch.setattr(headless, "call_tool", review_child(spawned, CHILD_SLEEP))

    t0, c0 = time.time(), time.process_time()
    report = hook.run(str(repo), "pkg", "golden.json", sha, budget_seconds=BUDGET).read_text()
    elapsed, cpu = time.time() - t0, time.process_time() - c0

    # (a) the wait is inside the clock: the run answers to its budget, not to the holder's hold
    assert elapsed < LOCK_BOUND, (
        f"the queue is outside the budget: the run returned after {elapsed:.1f}s on a {BUDGET}s budget, "
        f"behind a holder that holds for {LOCK_HOLD}s")
    assert cpu < 0.5, f"the waiter burned {cpu:.1f}s of CPU: it was not queued on a lock"

    # (b) it really was queued, and it was the clock that ended it: the holder still owns the lock
    assert lock_is_held(out / ".lock"), "the holder's lock was gone: the waiter took it or broke it"

    # (c) one report, naming the wait, claiming no finished phase and no verdict
    assert "budget:  stopped after" in report, report
    assert f"(the run's budget is {BUDGET}s)" in report, report
    assert "in phase 'waiting for the guard lock'" in report, report
    assert "finished: nothing" in report, report
    assert "so this commit has no verdict" in report, "a run that never got the lock claimed a verdict"
    assert "stats: -" in report, "no verdict was reached, so there is nothing to write but '-'"
    assert "touched proposals:" in report and "E3 review:" in report, "the shape stays greppable"
    assert spawned == [], "the run ran its phases after the budget had ended it"

    # (d) the holder is unaffected: its own run finishes, with its own verdict and no deadline line
    assert wait_for_file(done, LOCK_HOLD + 20), "the holder never finished its own run"
    held = report_path.read_text()
    assert "the holder's own verdict" in held, held
    assert "budget" not in held, "the holder's own run was cut: the waiter disturbed it"


def test_a_queue_stopped_run_never_overwrites_a_complete_report(tmp_path, monkeypatch):
    """The regression the queue bought: a run stopped waiting for the lock never read the commit, so its
    "no verdict" is not this commit's report. Behind another run's lock, with a complete report already
    on disk for that same commit (and that commit HEAD, so ``latest.txt`` holds it too), the stopped run
    leaves the complete report byte-identical, writes its own cut report to ``<sha12>.queued.txt``, and
    leaves ``latest.txt`` where it was -- and its ``parent:`` line says the parent was not read instead of
    printing the dash a root commit prints. A run that does get the lock keeps every one of those
    behaviours as it was: ``tests/test_guard_hook.py`` holds the ordinary run's name and ``latest.txt``."""
    repo = budget_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", "def step(n):\n    return n + 3\n")     # HEAD; its parent has a parent
    sha = _sha(repo)
    held = hook._git(str(repo), "rev-parse", "HEAD^")                       # the holder's own subject
    out = hook.report_dir(str(repo))
    out.mkdir(parents=True, exist_ok=True)
    complete = out / f"{sha[:12]}.txt"
    earlier = (f"commit:  {sha}\nparent:  {held}\npackage: pkg\n\n"
               f"no temporal or structural change in modelled slices\n\nstats: {{\"modules\": 0}}\n")
    complete.write_text(earlier)
    (out / "latest.txt").write_text(earlier)        # this commit is HEAD: the complete report is the latest one
    done = tmp_path / "holder.done"
    hold_the_lock(out / ".lock", repo, held, LOCK_HOLD, done)     # another process's run holds the lock
    spawned: list = []
    monkeypatch.setattr(jit, "run", heavy_guard(GUARD_SPIN))
    monkeypatch.setattr(headless, "call_tool", review_child(spawned, CHILD_SLEEP))

    t0 = time.time()
    path = hook.run(str(repo), "pkg", "golden.json", sha, budget_seconds=BUDGET)
    elapsed = time.time() - t0
    assert elapsed < LOCK_BOUND, f"the run was not queued: it took {elapsed:.1f}s"

    # (a) the complete report for this commit is untouched, byte for byte
    assert complete.read_text() == earlier, (
        "a run stopped in the queue wrote its no-verdict report over the commit's complete report")
    # (b) its own report has a name of its own, and says what stopped it
    assert path == out / f"{sha[:12]}.queued.txt", f"the cut report landed at {path}"
    cut = path.read_text()
    assert "in phase 'waiting for the guard lock'" in cut, cut
    assert "finished: nothing" in cut, cut
    assert "so this commit has no verdict" in cut, cut
    # (c) the parent line says it was not read, because '-' there is a root commit's token
    assert "parent:  not read (the run stopped waiting for the lock)" in cut, cut
    assert "parent:  -" not in cut, cut
    # (d) latest.txt still holds the complete report, not the stopped run's
    assert (out / "latest.txt").read_text() == earlier, "a queue-stopped run repointed latest.txt"

    assert spawned == [], "the run ran its phases after the budget had ended it"
    assert wait_for_file(done, LOCK_HOLD + 20), "the holder never finished its own run"


# ----------------------------------------------------------------------------------- 4. the injected clock

def test_the_deadline_marker_measures_elapsed_with_the_monotonic_clock(monkeypatch):
    """A fake clock advancing past the deadline names the budget marker from the monotonic clock, not wall."""
    class _FakeClock:
        def __init__(self):
            self.wall = 1_700_000_000.0
            self.mono = 100.0

        def time(self):
            return self.wall

        def monotonic(self):
            return self.mono

    fake = _FakeClock()
    monkeypatch.setattr(hook, "time", fake)
    deadline = hook.Deadline(BUDGET)
    deadline._started = fake.monotonic()
    advanced = BUDGET + 1.0
    fake.mono += advanced
    fake.wall -= 3600.0
    deadline.at("guard")
    with pytest.raises(hook.OverBudget) as cut:
        deadline._fire(signal.SIGALRM, None)
    assert cut.value.deadline is deadline
    marker = deadline.stopped
    assert f"stopped after {advanced:.2f}s" in marker, marker
    assert f"(the run's budget is {BUDGET}s)" in marker, marker
    assert "in phase 'guard'" in marker, marker


def test_the_deadline_measures_elapsed_from_a_monotonic_baseline(monkeypatch):
    """Entering a real Deadline starts its baseline on the monotonic clock: with wall time far from the
    monotonic clock, the elapsed it reports is the monotonic delta, never wall minus either baseline."""
    class _FakeClock:
        def __init__(self):
            self.wall = 1_700_000_000.0
            self.mono = 100.0

        def time(self):
            return self.wall

        def monotonic(self):
            return self.mono

    fake = _FakeClock()
    monkeypatch.setattr(hook, "time", fake)
    deadline = hook.Deadline(BUDGET)
    with deadline:
        advanced = BUDGET + 1.0
        fake.mono += advanced
        fake.wall += 3600.0
        deadline.at("guard")
        with pytest.raises(hook.OverBudget) as cut:
            deadline._fire(signal.SIGALRM, None)
    assert cut.value.deadline is deadline
    assert deadline.elapsed == pytest.approx(advanced)
    marker = deadline.stopped
    assert f"stopped after {advanced:.2f}s" in marker, (
        f"the deadline elapsed was not measured from its monotonic baseline: {marker}")
    assert f"(the run's budget is {BUDGET:g}s)" in marker, marker
    assert "in phase 'guard'" in marker, marker


# ----------------------------------------------------------------------------------------- 4. the mutations

def test_every_mutation_that_unbinds_the_run_from_its_budget_fails_its_test(tmp_path):
    """The executable break-verification list: the rows live in ``guard_budget_mutations.py`` and are measured
    here, over this module's own fixtures (which that module owns), so the table cannot become prose again.
    Three rows put work outside the deadline's reach -- the orphan test's -- one puts the queue for the lock
    there, breaking the queue test above, and two undo what the queue bought a stopped run: its own report
    name with ``latest.txt`` left alone, and a ``parent:`` line that says the parent was not read -- the
    clobber test's, each at its own assert."""
    repo = budget_repo(tmp_path)
    fixtures = {"repo": repo, "sha": _sha(repo), "budget": BUDGET, "spin": 3.0, "child_sleep": 3.0,
                "short_sleep": 0.3, "bound": 6.0, "lock_hold": 6.0, "lock_bound": 5.0,
                "root": tmp_path / "measure"}
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures)
    assert [v.row.name for v in verdicts] == ["budget-never-armed", "budget-arm-first",
                                             "over-budget-unhandled", "lock-wait-outside-the-budget",
                                             "queue-clobbers-a-complete-report",
                                             "queue-stopped-parent-reads-as-root",
                                             "reaper-reads-the-wall-clock-only",
                                             "clock-read-from-the-wall-clock",
                                             "clock-baseline-from-the-wall-clock"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)
