"""The break-verification rows for the post-commit guard's wall-clock budget, executable: one textual patch
over ``deixon_engine.guard.hook``, one probe, one measured verdict each.

A claim that "mutating X fails test Y" carries the test name, the failing ``assert`` and the
``N failed, M passed`` summary, **and** a test that replays the mutation, so the table cannot rot back into
prose. ``tests/test_guard_hook_budget.py`` drives these rows over its own fixtures.

How a row is measured (``measure``):

* the row's ``old`` text must occur **exactly once** in the module -- a patch that no longer matches is a
  failed row, not a skip, because the row's claim is about this build;
* the module's own source is imported fresh under a unique name and the probe is run against it: it must
  **pass**, so a probe that fails on a healthy build cannot stand in for a mutation;
* the patched source is imported the same way and the probe must raise -- an ``AssertionError`` from the
  probe, or the module's own ``OverBudget`` where the row leaves that exception unhandled. Either is a bite.

The fixtures are shared, not copied: ``budget_repo``, the guard and review stand-ins, ``spin`` and ``alive``
live here and the test module imports them, so a probe and its test cannot drift onto two different fixtures.
The one deliberate difference is the *size* of the stand-ins. The test's guard spins for 30 s and its review
child sleeps for 600 s -- what the real run looks like beside a 2 s budget. The probe's spin and child sleep
for a few seconds, because a row that never arms the timer has to make the probe **fail**, and a probe that
waited 600 s for its child would hang instead.
"""

from __future__ import annotations

import contextlib
import importlib.util
import itertools
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MODULE = "deixon_engine.guard.hook"
_SERIAL = itertools.count()


# ------------------------------------------------------------------------------------- the shared fixtures

def spin(seconds: float) -> None:
    """The runaway work, as a stand-in: a tight Python loop, no I/O, ~100% of one core."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for _ in range(20_000):
            pass


def heavy_guard(seconds: float):
    """Stands in for the guard: burns CPU until the deadline ends it, then returns a plain report."""
    def guard(*a, **k):
        spin(seconds)
        return None, "no temporal or structural change in modelled slices", None
    return guard


def quick_guard(spins: float = 0.05):
    """Stands in for a guard that finishes: a little work, then a body and its stats."""
    def guard(*a, **k):
        spin(spins)
        return None, "no temporal or structural change in modelled slices", {"modules": 0}
    return guard


def review_child(spawned: list, seconds: float):
    """Stands in for the review's server child: a real subprocess the run blocks on, as it blocks on the
    server's answer. ``spawned`` collects it, so a caller can say what became of it."""
    def call_tool(tool, args, timeout=300, python=None):
        child = subprocess.Popen(["sleep", str(seconds)])
        spawned.append(child)
        child.wait()
        return {"modules": [], "breaks": [], "restores": [], "profile": None}
    return call_tool


def budget_repo(tmp_path: Path) -> Path:
    """A repository whose second commit is the run's subject: a package, and a store on disk, so ``run``
    reaches the guard instead of stopping at "no golden store"."""
    from test_guard_hook import ENV, _commit_file

    repo = tmp_path / "budget"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "box.py").write_text("def step(n):\n    return n + 1\n")
    (repo / "golden.json").write_text('{"properties": []}\n')
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={**ENV})
    _commit_file(repo, "pkg/box.py", "def step(n):\n    return n + 2\n")
    return repo


def alive(pid: int) -> bool:
    """Whether ``pid`` is a process still running. A zombie has exited: only its waiter is left."""
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return r.stdout.strip() != "" and not r.stdout.strip().startswith("Z")


# ------------------------------------------------------------------------------------- the rows and their probe

def probe_the_deadline_ends_the_run(module, fixtures: dict) -> None:
    """Test 1's assertions against whichever module is handed in: a run the deadline ends reports the budget
    and the phase it cut, keeps what finished, and leaves no child of it running."""
    from deixon_engine.guard import jit
    from deixon_engine.mcp import headless

    repo, sha, budget = fixtures["repo"], fixtures["sha"], fixtures["budget"]
    real = (jit.run, headless.call_tool)
    spawned: list = []
    try:
        # (a) cut in the guard
        jit.run, headless.call_tool = (heavy_guard(fixtures["spin"]),
                                       review_child(spawned, fixtures["child_sleep"]))
        t0 = time.time()
        report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
        elapsed = time.time() - t0
        assert "budget:  stopped after" in report, "the report does not say the run was stopped"
        assert f"(the run's budget is {budget}s)" in report, "the report does not name the budget"
        assert "in phase 'guard'" in report, "the report does not name the phase the deadline cut"
        assert "finished: nothing" in report, "the report claims work that did not finish"
        assert "the guard did not finish" in report, "the report reads as a verdict it never reached"
        assert "stats: -" in report, "no verdict was reached, so there is nothing to write but '-'"
        assert spawned == [], "the run started a child after the deadline had already ended it"
        assert elapsed < fixtures["bound"], f"the budget did not bound the run: it took {elapsed:.1f}s"

        # (b) cut in the review, with its server child running
        jit.run, headless.call_tool = (quick_guard(), review_child(spawned, fixtures["child_sleep"]))
        os.environ["DEIXON_TOUCHED"] = "0"          # a fixed shape for the phases before the review
        try:
            t0 = time.time()
            report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
            elapsed = time.time() - t0
        finally:
            del os.environ["DEIXON_TOUCHED"]
        assert elapsed < fixtures["bound"], f"the budget did not bound the run: it took {elapsed:.1f}s"
        assert "in phase 'E3 review'" in report, "the report does not name the phase the deadline cut"
        assert "finished: guard, touched proposals" in report, "what finished is not in the report"
        assert 'stats: {"modules": 0}' in report, "the verdict that did finish was lost"
        assert len(spawned) == 1, f"the review child was not started: {spawned}"
    finally:
        jit.run, headless.call_tool = real
        for child in spawned:
            with contextlib.suppress(Exception):
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)

    child = spawned[0]
    assert child.wait(timeout=10) in (-15, -9), f"the deadline did not kill the child: {child.returncode}"
    assert not alive(child.pid), "the review child is still running after the run returned"


@dataclass(frozen=True)
class Mutation:
    """One row of the table: a textual patch over the module, and the probe that must fail under it."""

    name: str
    old: str
    new: str
    test: str
    probe: Callable
    expect: tuple[str, ...] = ("AssertionError", "OverBudget")
    note: str = ""


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


ARMED = "            signal.setitimer(signal.ITIMER_REAL, self.seconds)      # the box: one run, one deadline\n"
HANDLED = ("        except OverBudget:\n"
           "            end_children()                        # the review server goes with the run, not after it\n")
ORPHAN_TEST = "test_an_over_budget_run_exits_at_once_writes_its_report_and_reaps_its_child"

MUTATIONS: list[Mutation] = [
    Mutation(
        name="budget-never-armed",
        old=ARMED,
        new="",
        test=ORPHAN_TEST,
        probe=probe_the_deadline_ends_the_run,
    ),
    Mutation(
        name="budget-arm-first",
        old=ARMED,
        new="            signal.setitimer(signal.ITIMER_REAL, 0)      # the box: one run, one deadline\n",
        test=ORPHAN_TEST,
        probe=probe_the_deadline_ends_the_run,
        note="a 0 s timer is no timer: the same row as never armed, by a way of writing it that looks armed",
    ),
    Mutation(
        name="over-budget-unhandled",
        old=HANDLED,
        new="        except OverBudget:\n            raise\n",
        test=ORPHAN_TEST,
        probe=probe_the_deadline_ends_the_run,
        note="the deadline still fires, but nothing turns it into a report: the run raises instead",
    ),
]


# ------------------------------------------------------------------------------------- measuring a row

def source_of() -> str:
    """The live source of the module the rows patch."""
    spec = importlib.util.find_spec(MODULE)
    return Path(spec.origin).read_text(encoding="utf-8")


def load(source: str, workspace: Path):
    """Import ``source`` as the module, under a unique name inside its own package, so its relative imports
    resolve exactly as the real module's do and nothing reloads the real one."""
    package, _dot, leaf = MODULE.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


def _call(probe, module, fixtures) -> BaseException | None:
    try:
        probe(module, fixtures)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, fixtures: dict) -> Verdict:
    """One row, both directions: the probe must pass on the shipped source and fail on the patched one."""
    source = source_of()
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches the module's source {matches} times, not once")

    healthy = load(source, workspace)
    try:
        raised = _call(row.probe, healthy, fixtures)
    finally:
        unload(healthy)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(raised).__name__}: {raised}")

    mutant = load(source.replace(row.old, row.new), workspace)
    try:
        raised = _call(row.probe, mutant, fixtures)
    finally:
        unload(mutant)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if type(raised).__name__ not in row.expect:
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not "
                                   f"claim ({'/'.join(row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, fixtures: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, fixtures) for row in rows]


def render(verdicts, only_unmeasured: bool = False) -> str:
    """The table, rendered from the rows: the prose and the gate cannot part company."""
    out = []
    for number, verdict in enumerate(verdicts, start=1):
        if only_unmeasured and verdict.bit:
            continue
        row = verdict.row
        out.append(f"{number}. {row.name} -- "
                   f"{'bites' if verdict.bit else 'DOES NOT BITE'}: {verdict.detail or 'no detail'}")
        out.append(f"    hook.py: {row.old.strip().splitlines()[0] if row.old.strip() else '(deleted)'}"
                   f" -> {row.new.strip().splitlines()[0] if row.new.strip() else '(deleted)'}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"
