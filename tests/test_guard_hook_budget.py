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

The installed text carries the budget and starts the run with no terminal. ``tests/guard_budget_mutations.py``
replays the three ways this gate can be removed, so the claims here cannot rot into prose.
"""

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

from deixon_engine.guard import hook, jit
from deixon_engine.mcp import headless
from guard_budget_mutations import MUTATIONS, alive, budget_repo, heavy_guard, measure_all, quick_guard, \
    render, review_child
from test_guard_hook import BOX_CODE2, _commit_file, _race_repo, _sha, _spec_repo, _store

BUDGET = 2                       # seconds: the deadline every budget test arms
GUARD_SPIN = 30                  # what the heavy guard stand-in would burn without a deadline
CHILD_SLEEP = 600                # the review child's stand-in: far past any budget here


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


# ----------------------------------------------------------------------------------------- 3. the mutations

def test_every_mutation_that_removes_the_deadline_fails_the_orphan_test(tmp_path):
    """The executable break-verification list: the rows live in ``guard_budget_mutations.py`` and are measured
    here, over this module's own fixtures (which that module owns), so the table cannot become prose again."""
    repo = budget_repo(tmp_path)
    fixtures = {"repo": repo, "sha": _sha(repo), "budget": BUDGET, "spin": 3.0, "child_sleep": 3.0,
                "bound": 6.0}
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures)
    assert [v.row.name for v in verdicts] == ["budget-never-armed", "budget-arm-first",
                                             "over-budget-unhandled"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)
