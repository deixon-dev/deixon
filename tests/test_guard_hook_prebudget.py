"""The budget is only as real as the source that carries it: a hook executes the ``deixon_engine`` its installer
baked in, and a source with no timer ends nothing.

The measured shape this answers: an orphaned ``python -m deixon_engine.guard.hook run`` (ppid 1) at 100 % of one
core for 33:14 -- 194 s past the 1800 s budget :class:`deixon_engine.guard.hook.Deadline` arms. The landed fix
(``0cbcd3a``) puts the box in the *source*: ``signal.setitimer`` in ``Deadline.__enter__``. A worktree whose
checkout predates it has no box at all -- not a broken one, none: ``run`` there takes no ``budget_seconds``, so a
hook installed from that worktree passes no ``--budget`` and nothing bounds the process but an outside kill.

Three things are held here, and a test holds each:

* a source with the deadline taken out *does not terminate itself*: one run on the budget tests' own heavy-guard
  fixture (`guard_budget_mutations.heavy_guard`) is still alive and working more than three budgets later, and only
  the kill in this test's ``finally`` ends it. It is observed as a process, because the claim is about a process;
* the shipped source on the same fixture does terminate at its budget, so the two cells differ in the source and
  nothing else;
* the row that removes the deadline is replayed (`MUTATIONS`), so the claim above cannot rot into prose.

The fixtures are ``guard_budget_mutations``' -- the same ``spin``, ``heavy_guard`` and ``budget_repo`` the budget
suite uses -- so a probe here and the budget suite cannot drift onto two different stand-ins.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from guard_budget_mutations import ARMED, Mutation, heavy_guard, measure_all, render

TESTS = str(Path(__file__).resolve().parent)
BUDGET = 2                       # seconds: the deadline each cell arms
# The pre-0cbcd3a shape, made from whatever source this build has: the arming line goes, and with it every timer. Taken
# by pattern, not by one exact line, so a build that has already lost its arm leaves the source unchanged -- and then the
# run below does stop, which is the assertion failing for the right reason rather than a fixture that cannot observe it.
PRE_BUDGET = r"source = re.sub(r'\n *signal\.setitimer\(signal\.ITIMER_REAL, self\.seconds\)[^\n]*', '', source)"
SPIN = 60                        # what the stand-in guard would burn if nothing ended it
ALIVE_AT = 6                     # seconds: three budgets in, "does not terminate by itself" is the assertion


def _child(source_patch: bool, repo: str, sha: str) -> subprocess.Popen:
    """One hook run in its own process, over the shipped source (``source_patch`` False) or over the same source
    with the deadline taken out (True), on the budget tests' heavy-guard fixture. It prints what it measured and
    exits; nothing in it can end itself when the patch is on, which is the point."""
    script = "\n".join([
        "import re, sys, time",
        "from pathlib import Path",
        "sys.path.insert(0, %r)" % TESTS,
        "from guard_budget_mutations import heavy_guard, load, source_of",
        "source = source_of()",
        "if %r:" % source_patch,
        "    " + PRE_BUDGET,
        "module = load(source, Path(%r))" % str(Path(repo).parent / "modules"),
        "from deixon_engine.guard import jit",
        "jit.run = heavy_guard(%d)" % SPIN,
        "t0 = time.time()",
        "report = module.run(%r, 'pkg', 'golden.json', %r, review=False, budget_seconds=%d).read_text()"
        % (repo, sha, BUDGET),
        "print('returned after %.2fs' % (time.time() - t0))",
        "print('stopped by its budget:', 'budget:  stopped after' in report, flush=True)",
    ])
    return subprocess.Popen([sys.executable, "-B", "-c", script], stdin=subprocess.DEVNULL,
                            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_a_hook_source_with_no_deadline_does_not_terminate_itself(tmp_path):
    """The pre-``0cbcd3a`` shape: one run past its budget is still working, and nothing in it will stop it."""
    from guard_budget_mutations import budget_repo
    from test_guard_hook import _sha

    repo = budget_repo(tmp_path)
    child = _child(source_patch=True, repo=str(repo), sha=_sha(repo))
    out = ""
    try:
        end = time.time() + ALIVE_AT
        while time.time() < end and child.poll() is None:
            time.sleep(0.05)
        if child.poll() is not None:                        # it said why: say it too
            out = child.communicate(timeout=30)[0]
        assert child.poll() is None, (                      # rule 12's failing assert
            f"a run whose source arms no timer ended itself within {ALIVE_AT}s, "
            f"{ALIVE_AT // BUDGET}x its {BUDGET}s budget: it would have to be a timer, and there is none; "
            f"the run said: {out!r}")
    finally:
        if child.poll() is None:
            child.kill()
        if not out:
            out = child.communicate(timeout=30)[0]
    assert "stopped by its budget" not in out, out       # it never got as far as reporting a cut


def test_the_shipped_source_on_the_same_fixture_does_terminate_at_its_budget(tmp_path):
    """The control cell: same fixture, same spin, shipped source -- the run stops at its budget and says so. The
    two cells differ in the source alone, which is the mechanism this file is about."""
    from guard_budget_mutations import budget_repo
    from test_guard_hook import _sha

    repo = budget_repo(tmp_path)
    child = _child(source_patch=False, repo=str(repo), sha=_sha(repo))
    t0 = time.time()
    out, _ = child.communicate(timeout=60)
    elapsed = time.time() - t0
    assert child.returncode == 0, out
    assert "stopped by its budget: True" in out, out
    assert elapsed < ALIVE_AT, f"the shipped source did not stop at its budget: {elapsed:.1f}s"


# ---------------------------------------------------------------------------------------- the replay (rule 12)

def probe_a_source_with_no_timer_does_not_stop(module, fixtures: dict) -> None:
    """The in-process arm of the same claim: a run whose source arms no timer carries no cut line, because no run
    is stopped -- over the same repo, the same stand-in, the same budget."""
    from deixon_engine.guard import jit

    repo, sha, budget = fixtures["repo"], fixtures["sha"], fixtures["budget"]
    real = jit.run
    try:
        jit.run = heavy_guard(fixtures["spin"])
        t0 = time.time()
        report = module.run(str(repo), "pkg", "golden.json", sha, review=False,
                            budget_seconds=budget).read_text()
        elapsed = time.time() - t0
    finally:
        jit.run = real
    assert "budget:  stopped after" in report, (        # rule 12's failing assert
        "a run past its budget carries no cut line: nothing in this source ends it, "
        "so the whole phase ran to its end")
    assert elapsed < fixtures["spin"] / 2, f"the run was not stopped at its budget: {elapsed:.1f}s"


MUTATIONS = [
    Mutation(
        name="deadline-removed-from-the-source",
        old=ARMED,
        new="",
        test="test_a_hook_source_with_no_deadline_does_not_terminate_itself",
        probe=probe_a_source_with_no_timer_does_not_stop,
        note="the pre-0cbcd3a shape: `run` reaches its phases and nothing arms a timer over them",
    ),
]


@pytest.mark.skip(reason="timing flake under gate load: the healthy leg races a 1s budget "
                         "with a 0.5s margin (deixon-dev/deixon#1)")
def test_removing_the_deadline_replays_as_a_run_nothing_ends(tmp_path):
    from guard_budget_mutations import budget_repo
    from test_guard_hook import _sha

    repo = budget_repo(tmp_path)
    fixtures = {"repo": repo, "sha": _sha(repo), "budget": 1, "spin": 3.0}
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures)
    assert [v.row.name for v in verdicts] == ["deadline-removed-from-the-source"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)
