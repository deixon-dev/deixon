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

The fixtures are shared, not copied: ``budget_repo``, the guard and review stand-ins, ``spin``, ``alive``,
``lock_is_held`` and ``hold_the_lock`` live here and the test module imports them, so a probe and its test
cannot drift onto two different fixtures. The one deliberate difference is the *size* of the stand-ins.
The test's guard spins for 30 s, its review child sleeps for 600 s and its lock holder holds for 16 s --
what the real run looks like beside a 2 s budget. The probe's spin and child sleep for a few seconds, and
its holder for 6 s, because a row that never arms the timer has to make the probe **fail**, and a probe
that waited 600 s for its child would hang instead.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import itertools
import os
import signal
import subprocess
import sys
import threading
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


class FakeClock:
    """An injected clock: the tests advance monotonic time explicitly; nothing sleeps on the wall clock.

    ``advance`` moves monotonic time only, so code that reads wall time instead gets a still wall and its
    marker or budget arithmetic is visibly wrong. ``sleep`` is virtual too, so a cleanup loop advances the
    same clock instead of blocking the test process."""

    def __init__(self, wall: float = 1_700_000_000.0, mono: float = 100.0):
        self.wall = float(wall)
        self.mono = float(mono)
        self.timer: "FakeSignal | None" = None

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def strftime(self, *args, **kwargs) -> str:
        return "2026-01-01 00:00:00"

    def sleep(self, seconds: float) -> None:
        self.wall += float(seconds)
        self.mono += float(seconds)
        self._fire()

    def advance(self, seconds: float) -> None:
        self.mono += float(seconds)
        self._fire()

    def _fire(self) -> None:
        if self.timer is not None:
            self.timer.fire_if_due()


class FakeSignal:
    """A ``signal`` module stand-in: real handlers, timers recorded against a :class:`FakeClock`.

    ``signal.signal`` delegates so the deadline installs a real SIGALRM handler; ``setitimer`` records the
    deadline against the fake clock instead of arming a real timer. When the fake clock crosses it, the
    handler is invoked directly in the main thread, or delivered with ``os.kill`` from a driver thread
    (the queue test) so a blocked ``flock`` is interrupted exactly as the real clock interrupts it."""

    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.real = signal
        self.due: tuple[float, int] | None = None
        clock.timer = self

    def __getattr__(self, name):
        return getattr(self.real, name)

    def signal(self, signum, handler):
        return self.real.signal(signum, handler)

    def setitimer(self, which, seconds, interval=0.0):
        if which != self.real.ITIMER_REAL:
            return self.real.setitimer(which, seconds, interval)
        if seconds and seconds > 0:
            self.due = (self.clock.mono + float(seconds), self.real.SIGALRM)
        else:
            self.due = None
        return (0.0, 0.0)

    def fire_if_due(self) -> None:
        if self.due is None or self.clock.mono < self.due[0]:
            return
        _due, signum = self.due
        self.due = None
        if threading.current_thread() is threading.main_thread():
            handler = self.real.getsignal(signum)
            if callable(handler):
                handler(signum, None)
        else:
            os.kill(os.getpid(), signum)


class FakeFcntl:
    """A ``fcntl`` module stand-in that announces the lock attempt before delegating the real ``flock``."""

    def __init__(self, real, on_flock):
        self._real = real
        self._on_flock = on_flock

    def __getattr__(self, name):
        return getattr(self._real, name)

    def flock(self, fd, op):
        if op & self._real.LOCK_EX:
            self._on_flock()
        return self._real.flock(fd, op)


def fake_heavy_guard(clock: FakeClock, seconds: float):
    """A guard that burns the injected clock, not CPU: crossing the budget fires the deadline, and a source
    with no timer armed returns the ordinary body so the probe's budget-marker assertion fails."""
    def guard(*a, **k):
        clock.advance(seconds)
        return None, "no temporal or structural change in modelled slices", None
    return guard


def fake_quick_guard(clock: FakeClock, spins: float = 0.05):
    """A guard that finishes inside the fake budget: it advances the clock a little and returns its stats."""
    def guard(*a, **k):
        clock.advance(spins)
        return None, "no temporal or structural change in modelled slices", {"modules": 0}
    return guard


def fake_review_child(clock: FakeClock, spawned: list, seconds: float, advance: float):
    """A review that spawns a real long-lived child, then advances the injected clock. When the clock reaches
    the deadline the run is cut and its real child is reaped; no timer leaves the child for the finally."""
    def call_tool(tool, args, timeout=300, python=None):
        child = subprocess.Popen(["sleep", str(seconds)])
        spawned.append(child)
        clock.advance(advance)
        return {"modules": [], "breaks": [], "restores": [], "profile": None}
    return call_tool


def fake_ignoring_review_child(clock: FakeClock, spawned: list, seconds: float, advance: float):
    """A review that spawns a real child which ignores SIGTERM, then advances the injected clock. The child
    signals once the handler is installed, so the reaper's TERM always lands after the ignore, never before it."""
    def call_tool(tool, args, timeout=300, python=None):
        child = subprocess.Popen(
            [sys.executable, "-c",
             f"import signal, time, sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
             f"sys.stdout.write('r'); sys.stdout.flush(); time.sleep({seconds})"],
            stdout=subprocess.PIPE)
        child.stdout.read(1)                     # the handler is in: SIGTERM is ignored, not raced
        child.stdout.close()
        spawned.append(child)
        clock.advance(advance)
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


def descendants_of(pid: int) -> list[int]:
    """Every process below ``pid``, however deep: the run's children (``git archive`` during the guard, the
    review server during the review) and theirs."""
    rows = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="],
                          capture_output=True, text=True).stdout.splitlines()
    table: list[tuple[int, int]] = []
    for line in rows:
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            table.append((int(parts[0]), int(parts[1])))
    found, frontier = [], [pid]
    while frontier:
        below = [child for child, parent in table if parent in frontier and child not in found]
        found += below
        frontier = below
    return found


def heavy_repo(tmp_path: Path, n: int = 600) -> Path:
    """A repository whose package is large enough that the real index/survey guard deterministically outruns
    a short budget: ``build_index`` + ``propose_slices`` scale with the files and members the package holds,
    so the deadline cuts real work rather than waiting on the review's variable wall-clock time."""
    from test_guard_hook import ENV, _commit_file

    repo = tmp_path / "heavy"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    body = ["class Box:", "    def __init__(self):"]
    for i in range(n):
        body.append(f"        self.count{i} = 0")
    for i in range(n):
        body.append(f"    def bump{i}(self, v):\n        v = self.count{i}\n        self.count{i} = v + 1")
    (repo / "pkg" / "box.py").write_text("\n".join(body))
    for i in range(n):
        (repo / "pkg" / f"m{i}.py").write_text(f"def f{i}(x):\n    return x + {i}\n")
    (repo / "golden.json").write_text('{"properties": []}\n')
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={**ENV})
    _commit_file(repo, "pkg/box.py", (repo / "pkg" / "box.py").read_text() + "\ndef changed():\n    return 1\n")
    return repo


# The lock, in another process. A run holds ``deixon-guard/.lock`` for as long as its phases take, so
# a holder that holds it for ``seconds`` of its own work is what a second commit's run queues behind.

HOLDER = """
import sys, time
from deixon_engine.guard import hook, jit

repo, pkg, store, sha, seconds, body, done = sys.argv[1:8]

def stand_in(*a, **k):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:           # the holder's own work: it holds the lock while it burns this
        pass
    return None, body, {"modules": 0}

jit.run = stand_in
hook.run(repo, pkg, store, sha, review=False, budget_seconds=600)
open(done, "w").write("the holder finished its own run")
"""

# The holder is started through a launcher that exits at once, so the holder is a *sibling* of the run
# that queues behind it, not its child: ``hook.end_children`` ends the run's descendants, and the field's
# queue is three processes started by git, none of them below another.
LAUNCH = """
import subprocess, sys
subprocess.Popen([sys.executable, "-c", sys.argv[1], *sys.argv[2:]], stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
"""


def lock_is_held(path: Path) -> bool:
    """Whether another process holds ``path``: a non-blocking try that fails means the lock is someone
    else's, so a run that waited never took it, never broke it and never released it."""
    with open(path, "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
        return False


def hold_the_lock(lock: Path, repo: Path, sha: str, seconds: float, done: Path,
                  body: str = "the holder's own verdict", timeout: float = 60.0) -> None:
    """Take ``lock`` in another process, as an overlapping commit's run does, and hold it for ``seconds``
    of that run's own work; ``done`` is written when the holder finishes its run. Returns once the lock
    is actually held, so a caller's timing starts from a real queue."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (src, os.environ.get("PYTHONPATH", "")) if p)}
    subprocess.run([sys.executable, "-c", LAUNCH, HOLDER, str(repo), "pkg", "golden.json", sha,
                    str(seconds), body, str(done)], check=True, env=env, timeout=timeout)
    end = time.time() + timeout
    while time.time() < end:
        if lock_is_held(lock):
            return
        time.sleep(0.01)
    raise AssertionError(f"no holder took the lock within {timeout:g}s")


HOLDER_FIFO = """
import os, sys, time
from deixon_engine.guard import hook, jit

repo, pkg, store, sha, body, ready, release, finish, done = sys.argv[1:10]

def write_fifo(path, data):
    fd = os.open(path, os.O_WRONLY)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)

def read_fifo(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 4096)
    finally:
        os.close(fd)

def stand_in(*a, **k):
    write_fifo(ready, b"held")
    read_fifo(release)
    return None, body, {"modules": 0}

jit.run = stand_in
hook.run(repo, pkg, store, sha, review=False, budget_seconds=600)
open(done, "w").write("the holder finished its own run")
write_fifo(finish, b"done")
"""


class LockHolder:
    """A real sibling process holding ``deixon-guard/.lock`` until the test releases it through a FIFO: the
    lock is really held (no sleeping holder), and the handshake has no polling sleep."""

    def __init__(self, release: Path, finish: Path, done: Path):
        self.release_path = release
        self.finish_path = finish
        self.done = done
        self._lock = threading.Lock()
        self._released = False
        self._result: bytes | None = None

    def release(self) -> bytes | None:
        with self._lock:
            if self._released:
                return self._result
            self._released = True
            fd = os.open(self.release_path, os.O_WRONLY)
            try:
                os.write(fd, b"go")
            finally:
                os.close(fd)
            fd = os.open(self.finish_path, os.O_RDONLY)
            try:
                self._result = os.read(fd, 64)
            finally:
                os.close(fd)
            return self._result


def start_lock_holder(repo: Path, sha: str, lock: Path,
                      body: str = "the holder's own verdict") -> LockHolder:
    """Start the sibling holder, wait until it really owns ``lock``, and return its release handle."""
    base = Path(repo).parent / f"holder-{next(_SERIAL)}"
    base.mkdir(parents=True, exist_ok=True)
    ready, release, finish = base / "ready", base / "release", base / "finish"
    for path in (ready, release, finish):
        os.mkfifo(path)
    done = base / "done"
    lock.parent.mkdir(parents=True, exist_ok=True)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (src, os.environ.get("PYTHONPATH", "")) if p)}
    subprocess.run([sys.executable, "-c", LAUNCH, HOLDER_FIFO, str(repo), "pkg", "golden.json", sha,
                    body, str(ready), str(release), str(finish), str(done)],
                   check=True, env=env, timeout=60)
    fd = os.open(ready, os.O_RDONLY)
    try:
        token = os.read(fd, 64)
    finally:
        os.close(fd)
    assert token == b"held", f"the holder never took the lock: {token!r}"
    return LockHolder(release, finish, done)


def wait_for_file(path: Path, seconds: float) -> bool:
    """Whether ``path`` appeared within ``seconds``: the holder's own run finished, or it did not."""
    end = time.time() + seconds
    while time.time() < end:
        if path.exists():
            return True
        time.sleep(0.02)
    return path.exists()


# ------------------------------------------------------------------------------------- the rows and their probe

def probe_the_deadline_ends_the_run(module, fixtures: dict) -> None:
    """Test 1's assertions against whichever module is handed in, under an injected clock: a run the
    deadline ends reports the budget and the phase it cut, keeps what finished, and leaves no child of it
    running; the marker's elapsed is the injected clock's, not the wall's."""
    from deixon_engine.guard import jit
    from deixon_engine.mcp import headless

    repo, sha, budget = fixtures["repo"], fixtures["sha"], fixtures["budget"]
    clock = FakeClock()
    fake_signal = FakeSignal(clock)
    saved = (module.time, module.signal)
    module.time, module.signal = clock, fake_signal
    real = (jit.run, headless.call_tool)
    spawned: list = []
    try:
        # (a) cut in the guard
        jit.run = fake_heavy_guard(clock, budget)
        headless.call_tool = fake_review_child(clock, spawned, fixtures.get("child_sleep", 60), 0)
        report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
        assert "budget:  stopped after" in report, "the report does not say the run was stopped"
        assert f"stopped after {budget:.2f}s" in report, "the deadline marker did not read the injected clock"
        assert f"(the run's budget is {budget}s)" in report, "the report does not name the budget"
        assert "in phase 'guard'" in report, "the report does not name the phase the deadline cut"
        assert "finished: nothing" in report, "the report claims work that did not finish"
        assert "the guard did not finish" in report, "the report reads as a verdict it never reached"
        assert "stats: -" in report, "no verdict was reached, so there is nothing to write but '-'"
        assert spawned == [], "the run started a child after the deadline had already ended it"

        # (b) cut in the review, with its server child running
        jit.run = fake_quick_guard(clock, 0.05)
        headless.call_tool = fake_review_child(clock, spawned, fixtures.get("child_sleep", 60), budget - 0.05)
        os.environ["DEIXON_TOUCHED"] = "0"          # a fixed shape for the phases before the review
        try:
            report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
        finally:
            del os.environ["DEIXON_TOUCHED"]
        assert f"stopped after {budget:.2f}s" in report, "the review cut did not read the injected clock"
        assert "in phase 'E3 review'" in report, "the report does not name the phase the deadline cut"
        assert "finished: guard, touched proposals" in report, "what finished is not in the report"
        assert 'stats: {"modules": 0}' in report, "the verdict that did finish was lost"
        assert len(spawned) == 1, f"the review child was not started: {spawned}"
    finally:
        module.time, module.signal = saved
        jit.run, headless.call_tool = real
        for child in spawned:
            with contextlib.suppress(Exception):
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
    child = spawned[0]
    assert child.wait(timeout=10) in (-15, -9), f"the deadline did not kill the child: {child.returncode}"
    assert not alive(child.pid), "the review child is still running after the run returned"


def probe_the_reaper_kills_a_sigterm_ignoring_child(module, fixtures: dict) -> None:
    """The SIGTERM-ignoring child test's assertions against whichever module is handed in: a run cut in the
    E3 review spawns a child that ignores TERM, and the reaper must still leave it gone after the grace --
    which only its KILL half can do. The child's liveness is asserted inside the run before cleanup, so a
    reaper that drops the KILL leaves it behind and the probe fails instead of being masked by the cleanup."""
    from deixon_engine.guard import jit
    from deixon_engine.mcp import headless

    repo, sha, budget = fixtures["repo"], fixtures["sha"], fixtures["budget"]
    clock = FakeClock()
    fake_signal = FakeSignal(clock)
    saved = (module.time, module.signal)
    module.time, module.signal = clock, fake_signal
    real = (jit.run, headless.call_tool)
    spawned: list = []
    try:
        jit.run = fake_quick_guard(clock, 0.05)
        headless.call_tool = fake_ignoring_review_child(clock, spawned,
                                                        fixtures.get("child_sleep", 60), budget - 0.05)
        os.environ["DEIXON_TOUCHED"] = "0"
        try:
            report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
        finally:
            del os.environ["DEIXON_TOUCHED"]
        assert f"stopped after {budget:.2f}s" in report, report
        assert "in phase 'E3 review'" in report, report
        assert "finished: guard, touched proposals" in report, report
        assert len(spawned) == 1, f"the review child was not started: {spawned}"
        child = spawned[0]
        assert child.poll() is not None, "the SIGTERM-ignoring child outlived the grace: no KILL reached it"
        assert child.returncode == -signal.SIGKILL, f"the child left with {child.returncode}, not SIGKILL"
        assert not alive(child.pid), "the SIGTERM-ignoring child is still running after the run returned"
    finally:
        module.time, module.signal = saved
        jit.run, headless.call_tool = real
        for child in spawned:
            with contextlib.suppress(Exception):
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)


def probe_the_lock_wait_is_inside_the_budget(module, fixtures: dict) -> None:
    """Test 3's assertions against whichever module is handed in, under an injected clock: a run queued
    behind the guard lock is ended by its own budget -- it returns with the report naming the wait, runs
    none of its phases, and the holder it queued behind is untouched. The lock is really held by a sibling
    process; the clock is the injected one and advances while the run is blocked on the lock."""
    from deixon_engine.guard import jit
    from deixon_engine.mcp import headless

    repo, sha, budget = fixtures["repo"], fixtures["sha"], fixtures["budget"]
    lock = module.report_dir(str(repo)) / ".lock"
    holder = start_lock_holder(repo, sha, lock)
    clock = FakeClock()
    fake_signal = FakeSignal(clock)
    attempted = threading.Event()
    saved = (module.time, module.signal, module.fcntl)
    module.time, module.signal = clock, fake_signal
    module.fcntl = FakeFcntl(fcntl, attempted.set)
    real = (jit.run, headless.call_tool)
    spawned: list = []

    def driver():
        if not attempted.wait(timeout=30):
            return
        if fake_signal.due is None:          # the mutation moved the queue outside the deadline's box
            holder.release()
            return
        clock.advance(budget)

    worker = threading.Thread(target=driver, daemon=True)
    worker.start()
    try:
        jit.run = fake_quick_guard(clock, 0.05)
        headless.call_tool = fake_review_child(clock, spawned, fixtures.get("short_sleep", 1), 0)
        report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
        assert f"stopped after {budget:.2f}s" in report, "the queue cut did not read the injected clock"
        assert "in phase 'waiting for the guard lock'" in report, report
        assert "finished: nothing" in report, report
        assert "stats: -" in report, "no verdict was reached, so there is nothing to write but '-'"
        assert spawned == [], "the run started a child after the budget had already ended it"
        assert lock_is_held(lock), "the holder's lock was gone when the run returned: it was not queued"
    finally:
        worker.join(timeout=10)
        holder.release()                     # the holder's own run ends, however this probe did
        module.time, module.signal, module.fcntl = saved
        jit.run, headless.call_tool = real
        for child in spawned:
            with contextlib.suppress(Exception):
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
    assert holder.done.exists(), "the holder never finished its own run"


def probe_a_queue_stopped_run_leaves_a_complete_report_alone(module, fixtures: dict) -> None:
    """The clobber test's assertions against whichever module is handed in, under an injected clock:
    behind the lock, with a complete report already on disk for the same commit (and that commit ``HEAD``,
    so ``latest.txt`` holds it too), a run the budget stops in the queue leaves the complete report
    byte-identical, writes its own cut report to ``<sha12>.queued.txt``, prints a ``parent:`` line that
    says the parent was not read, and leaves ``latest.txt`` alone."""
    from test_guard_hook import _commit_file, _sha

    base = fixtures["repo"].parent / f"clobber-{next(_SERIAL)}"
    repo = budget_repo(base)
    _commit_file(repo, "pkg/box.py", "def step(n):\n    return n + 3\n")
    sha = _sha(repo)
    held = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD^"], capture_output=True,
                          text=True, check=True).stdout.strip()
    out = module.report_dir(str(repo))
    out.mkdir(parents=True, exist_ok=True)
    complete = out / f"{sha[:12]}.txt"
    earlier = (f"commit:  {sha}\nparent:  {held}\npackage: pkg\n\n"
               f"no temporal or structural change in modelled slices\n\nstats: {{\"modules\": 0}}\n")
    complete.write_text(earlier)
    (out / "latest.txt").write_text(earlier)

    from deixon_engine.guard import jit
    from deixon_engine.mcp import headless

    budget = fixtures["budget"]
    holder = start_lock_holder(repo, held, out / ".lock")
    clock = FakeClock()
    fake_signal = FakeSignal(clock)
    attempted = threading.Event()
    saved = (module.time, module.signal, module.fcntl)
    module.time, module.signal = clock, fake_signal
    module.fcntl = FakeFcntl(fcntl, attempted.set)
    real = (jit.run, headless.call_tool)
    spawned: list = []

    def driver():
        if not attempted.wait(timeout=30):
            return
        if fake_signal.due is None:
            holder.release()
            return
        clock.advance(budget)

    worker = threading.Thread(target=driver, daemon=True)
    worker.start()
    try:
        jit.run = fake_quick_guard(clock, 0.05)
        headless.call_tool = fake_review_child(clock, spawned, fixtures.get("short_sleep", 1), 0)
        path = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget)
        assert complete.read_text() == earlier, (
            "a run stopped in the queue wrote its no-verdict report over the commit's complete report")
        assert path == out / f"{sha[:12]}.queued.txt", f"the cut report landed at {path}"
        cut = path.read_text()
        assert f"stopped after {budget:.2f}s" in cut, "the queue cut did not read the injected clock"
        assert "in phase 'waiting for the guard lock'" in cut, cut
        assert "parent:  not read (the run stopped waiting for the lock)" in cut, cut
        assert "parent:  -" not in cut, "the cut report prints a root commit's parent token"
        assert (out / "latest.txt").read_text() == earlier, "a queue-stopped run repointed latest.txt"
        assert spawned == [], "the run started a child after the budget had already ended it"
    finally:
        worker.join(timeout=10)
        holder.release()
        module.time, module.signal, module.fcntl = saved
        jit.run, headless.call_tool = real
        for child in spawned:
            with contextlib.suppress(Exception):
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
    assert holder.done.exists(), "the holder never finished its own run"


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
    module: str = MODULE


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


ARMED = "            signal.setitimer(signal.ITIMER_REAL, self.seconds)      # the box: one run, one deadline\n"
HANDLED = ("        except OverBudget:\n"
           "            end_children()                        # the review server goes with the run, not after it\n")
QUEUED_INSIDE = (
    "            with deadline, contextlib.ExitStack() as stores:   # the box covers the queue and every phase, index work included\n"
    "                deadline.at(\"waiting for the guard lock\")\n"
    "                fcntl.flock(lock, fcntl.LOCK_EX)  # overlapping commits queue here, inside the budget\n"
    "                locked = True\n"
    "                deadline.at(\"guard\")\n")
QUEUED_OUTSIDE = (
    "            fcntl.flock(lock, fcntl.LOCK_EX)      # overlapping commits queue here, outside the budget\n"
    "            locked = True\n"
    "            with deadline, contextlib.ExitStack() as stores:   # the box covers the phases, not the queue\n"
    "                deadline.at(\"guard\")\n")
ORPHAN_TEST = "test_an_over_budget_run_exits_at_once_writes_its_report_and_reaps_its_child"
QUEUE_TEST = "test_a_run_queued_behind_the_guard_lock_is_ended_by_its_own_budget"
CLOBBER_TEST = "test_a_queue_stopped_run_never_overwrites_a_complete_report"
REAL_RUN_TEST = "test_a_real_guard_over_a_real_commit_is_ended_by_its_budget_and_leaves_no_orphan_child"

#: The cut report's own name, and the ``latest.txt`` line that must not follow it -- the pair that keeps a
#: stopped run's "no verdict" off a complete report for the same commit. Reverted together, as they shipped.
QUEUED_REPORT_NAMED = (
    "        path = out / f\"{commit[:12]}.{'queued.txt' if queued else 'txt'}\"\n"
    "        path.write_text(text)\n"
    "        # a run for an older commit leaves latest alone; so does a queue-stopped one: it would put a\n"
    "        # \"no verdict\" where a complete report for this commit already stands\n"
    "        if not queued and _git(repo, \"rev-parse\", \"HEAD\") == commit:\n")
QUEUED_REPORT_CLOBBERS = (
    "        path = out / f\"{commit[:12]}.txt\"\n"
    "        path.write_text(text)\n"
    "        if _git(repo, \"rev-parse\", \"HEAD\") == commit:\n")
#: The parent line: a run the budget stopped in the queue never read the parent, unlike a root commit.
PARENT_SAID = "            f\"commit:  {commit}\", f\"parent:  {_parent_line(parent, queued)}\", f\"package: {pkg}\",\n"
PARENT_AS_ROOT = "            f\"commit:  {commit}\", f\"parent:  {parent or '-'}\", f\"package: {pkg}\",\n"

REAPER_BOTH_CLOCKS = (
    "        if now_wall < deadline:\n"
    "            continue\n"
    "        if isinstance(deadline_mono, (int, float)) and now_mono < float(deadline_mono):\n"
    "            continue\n")
REAPER_WALL_ONLY = (
    "        if now_wall < deadline:\n"
    "            continue\n"
    "        # mutation: the reaper reads the wall clock only\n")

#: The guard reaper's KILL escalation: after the grace, only children still running are killed. Neutering the
#: post-grace re-read leaves a child that ignored SIGTERM behind, so the SIGTERM-ignoring-child test fails.
REAPER_KILL_LOOP = "    for pid in _running(pids):\n"
REAPER_KILL_NEUTERED = (
    "    for pid in []:                       # mutation: the grace re-read is neutered, a TERM-ignoring child survives\n")


def probe_the_reaper_reads_both_clocks(module, fixtures: dict) -> None:
    """The reaper needs both clocks: wall past and monotonic future keeps a live checker alive; both past kills.
    The clocks are injected; the process is real and really killed."""
    import json
    import os
    import types

    root = Path(fixtures["root"]) / f"reaper-{next(_SERIAL)}"
    registry = root / "registry"
    registry.mkdir(parents=True, exist_ok=True)
    previous = os.environ.get("DEIXON_CHECKER_REGISTRY")
    os.environ["DEIXON_CHECKER_REGISTRY"] = str(registry)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", "dxe-reap-both"],
                            start_new_session=True)
    clock = {"wall": 1_700_000_000.0, "mono": 100.0}
    saved = module.time
    module.time = types.SimpleNamespace(time=lambda: clock["wall"], monotonic=lambda: clock["mono"])
    try:
        start = module._process_start(proc.pid)

        def record(deadline, deadline_mono):
            (registry / f"{proc.pid}.json").write_text(json.dumps(
                {"pid": proc.pid, "start": start, "deadline": deadline,
                 "deadline_mono": deadline_mono}))

        record(clock["wall"] - 1, clock["mono"] + 3600)
        killed = module.reap_orphaned_checkers()
        assert killed == [], f"the reaper killed a live checker on the wall clock alone: {killed}"
        assert proc.poll() is None, "the reaper killed a live checker before its monotonic deadline"
        record(clock["wall"] - 1, clock["mono"] - 1)
        killed = module.reap_orphaned_checkers()
        assert killed == [proc.pid], f"the reaper did not kill past both deadlines: {killed}"
        assert proc.wait(timeout=10) == -signal.SIGKILL
    finally:
        module.time = saved
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if previous is None:
            os.environ.pop("DEIXON_CHECKER_REGISTRY", None)
        else:
            os.environ["DEIXON_CHECKER_REGISTRY"] = previous


DEADLINE_ELAPSED_MONOTONIC = "        self.elapsed = time.monotonic() - self._started\n"
DEADLINE_ELAPSED_WALL = (
    "        self.elapsed = time.time() - self._started   # mutation: the marker reads the wall clock\n")
DEADLINE_STARTED_MONOTONIC = "            self._started = time.monotonic()\n"
DEADLINE_STARTED_WALL = (
    "            self._started = time.time()   # mutation: the baseline reads the wall clock\n")


class _FakeClock:
    """A clock whose wall time steps backwards while its monotonic time advances past the deadline."""

    def __init__(self):
        self.wall = 1_700_000_000.0
        self.mono = 100.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def strftime(self, *args):
        return "2026-01-01 00:00:00"


def probe_the_deadline_marker_uses_the_monotonic_clock(module, fixtures: dict) -> None:
    """A fake clock advancing past the deadline names the deadline marker with monotonic elapsed."""
    import signal

    fake = _FakeClock()
    real = module.time
    module.time = fake
    try:
        deadline = module.Deadline(fixtures["budget"])
        deadline._started = fake.monotonic()
        advanced = fixtures["budget"] + 1.0
        fake.mono += advanced
        fake.wall -= 3600.0
        deadline.at("guard")
        try:
            deadline._fire(signal.SIGALRM, None)
        except module.OverBudget:
            pass
        else:
            raise AssertionError("the deadline did not fire")
        marker = deadline.stopped
        assert f"stopped after {advanced:.2f}s" in marker, (
            f"the deadline marker read the wall clock: {marker}")
        assert f"(the run's budget is {fixtures['budget']:g}s)" in marker, marker
        assert "in phase 'guard'" in marker, marker
    finally:
        module.time = real


def probe_the_deadline_baseline_uses_the_monotonic_clock(module, fixtures: dict) -> None:
    """A real Deadline entered under a fake clock starts its baseline on the monotonic clock: with wall time
    far from the monotonic clock, the elapsed it reports is the monotonic delta."""
    import signal

    fake = _FakeClock()
    real = module.time
    module.time = fake
    try:
        deadline = module.Deadline(fixtures["budget"])
        with deadline:
            advanced = fixtures["budget"] + 1.0
            fake.mono += advanced
            fake.wall += 3600.0
            deadline.at("guard")
            try:
                deadline._fire(signal.SIGALRM, None)
            except module.OverBudget:
                pass
            else:
                raise AssertionError("the deadline did not fire")
        marker = deadline.stopped
        assert f"stopped after {advanced:.2f}s" in marker, (
            f"the deadline baseline did not come from the monotonic clock: {marker}")
        assert f"(the run's budget is {fixtures['budget']:g}s)" in marker, marker
        assert "in phase 'guard'" in marker, marker
    finally:
        module.time = real


def probe_a_real_run_is_ended_by_its_budget_and_reaps_its_child(module, fixtures: dict) -> None:
    """The functional test's assertions against whichever module is handed in, on the real wall clock: a real
    guard over a real commit, cut by a short budget in the index/survey work, writes the budget-stopped report
    naming the phase and leaves no child running. No injected clock and no stand-in guard: the real
    ``signal.setitimer`` cuts the real guard, and every child the run spawned is gone when it returns."""
    from test_guard_hook import _sha

    base = fixtures["root"] / f"real-{next(_SERIAL)}"
    repo = heavy_repo(base)
    sha = _sha(repo)
    budget = fixtures["real_budget"]
    found: list[int] = []
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            for pid in descendants_of(os.getpid()):
                if pid not in found:
                    found.append(pid)
            time.sleep(0.01)

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        report = module.run(str(repo), "pkg", "golden.json", sha, budget_seconds=budget).read_text()
    finally:
        stop.set()
        watcher.join()
        for pid in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)

    assert "budget:  stopped after" in report, f"the report does not say the run was stopped:\n{report}"
    assert "in phase 'guard'" in report, f"the report does not name the phase the deadline cut:\n{report}"
    assert "finished: nothing" in report, f"the report claims work that did not finish:\n{report}"
    for pid in found:
        assert not alive(pid), "a child of the run outlived it"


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
    Mutation(
        name="real-run-over-budget-unhandled",
        old=HANDLED,
        new="        except OverBudget:\n            raise\n",
        test=REAL_RUN_TEST,
        probe=probe_a_real_run_is_ended_by_its_budget_and_reaps_its_child,
        note="in a real run over a real commit on the real clock, nothing turns the deadline into a report: "
             "the run raises, so the functional test sees no budget-stopped report",
    ),
    Mutation(
        name="lock-wait-outside-the-budget",
        old=QUEUED_INSIDE,
        new=QUEUED_OUTSIDE,
        test=QUEUE_TEST,
        probe=probe_the_lock_wait_is_inside_the_budget,
        note="the queue for the lock taken before the deadline is armed: the clock starts once the run holds "
             "the lock, so a run that waits 16 s behind another on a 2 s budget reports 2 s",
    ),
    Mutation(
        name="queue-clobbers-a-complete-report",
        old=QUEUED_REPORT_NAMED,
        new=QUEUED_REPORT_CLOBBERS,
        test=CLOBBER_TEST,
        probe=probe_a_queue_stopped_run_leaves_a_complete_report_alone,
        note="the cut report written under the commit's own name, and latest.txt repointed for HEAD: a run "
             "that never got the lock replaces a complete report's verdict with its own no-verdict",
    ),
    Mutation(
        name="queue-stopped-parent-reads-as-root",
        old=PARENT_SAID,
        new=PARENT_AS_ROOT,
        test=CLOBBER_TEST,
        probe=probe_a_queue_stopped_run_leaves_a_complete_report_alone,
        note="the parent line falls back to the dash a root commit prints, so a run stopped in the queue "
             "reads as \"this commit has no parent\"",
    ),
    Mutation(
        name="reaper-reads-the-wall-clock-only",
        old=REAPER_BOTH_CLOCKS,
        new=REAPER_WALL_ONLY,
        test="test_the_reaper_needs_both_clocks",
        probe=probe_the_reaper_reads_both_clocks,
        module="deixon_engine.checker.process",
        note="the monotonic deadline dropped: a wall-clock step or a suspend makes the reaper kill a live "
             "checker",
    ),
    Mutation(
        name="reaper-grace-read-neutered",
        old=REAPER_KILL_LOOP,
        new=REAPER_KILL_NEUTERED,
        test="test_a_child_that_ignores_sigterm_is_killed_after_the_grace",
        probe=probe_the_reaper_kills_a_sigterm_ignoring_child,
        note="the post-grace re-read that feeds the KILL is neutered: a child that ignored SIGTERM survives "
             "the deadline, so the run leaves its review child behind",
    ),
    Mutation(
        name="clock-read-from-the-wall-clock",
        old=DEADLINE_ELAPSED_MONOTONIC,
        new=DEADLINE_ELAPSED_WALL,
        test="test_the_deadline_marker_measures_elapsed_with_the_monotonic_clock",
        probe=probe_the_deadline_marker_uses_the_monotonic_clock,
        note="the elapsed the marker prints is taken from the wall clock instead of the monotonic clock: a clock "
             "step makes the budget marker lie",
    ),
    Mutation(
        name="clock-baseline-from-the-wall-clock",
        old=DEADLINE_STARTED_MONOTONIC,
        new=DEADLINE_STARTED_WALL,
        test="test_the_deadline_measures_elapsed_from_a_monotonic_baseline",
        probe=probe_the_deadline_baseline_uses_the_monotonic_clock,
        note="the deadline's start baseline is taken from the wall clock instead of the monotonic clock: entering "
             "a real deadline and firing it reports elapsed from wall-minus-monotonic",
    ),
]


# ------------------------------------------------------------------------------------- measuring a row

def source_of(module: str = MODULE) -> str:
    """The live source of the module the rows patch."""
    spec = importlib.util.find_spec(module)
    return Path(spec.origin).read_text(encoding="utf-8")


def load(source: str, workspace: Path, module: str = MODULE):
    """Import ``source`` as the module, under a unique name inside its own package, so its relative imports
    resolve exactly as the real module's do and nothing reloads the real one."""
    package, _dot, leaf = module.rpartition(".")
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
    source = source_of(row.module)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {matches} times, not once")

    healthy = load(source, workspace, row.module)
    try:
        raised = _call(row.probe, healthy, fixtures)
    finally:
        unload(healthy)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(raised).__name__}: {raised}")

    mutant = load(source.replace(row.old, row.new), workspace, row.module)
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
