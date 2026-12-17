"""A checker process cannot outlive the process that started it.

Constructed fixtures only: a tiny ``Sleeper`` class, a Python sleeper and a shell command. A test
that needs the JVM launcher skips when the JDK is incomplete; the tool cannot guard a JVM without a
compiler, and these tests do not pretend otherwise.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import types
import zipfile
from pathlib import Path

import pytest

import deixon_engine.checker.process as process

SLEEPER = """
public final class Sleeper {
    public static void main(String[] a) throws Exception {
        System.out.println("awake");
        Thread.sleep(Long.parseLong(a[0]));
    }
}
"""

#: A JVM that starts a child (inheritIO, so it holds the JVM's stdout/stderr) and then sleeps. The
#: child is the shape a launcher's own halt does not reach: only a group kill stops it.
SPAWNER = """
public final class Spawner {
    public static void main(String[] a) throws Exception {
        new ProcessBuilder(a[0], "-c", "import time; time.sleep(300)", a[1]).inheritIO().start();
        System.out.println("spawned");
        System.out.flush();
        Thread.sleep(300000);
    }
}
"""

#: A child process that runs ``run()`` on a long JVM. Its parent (this test) can then be killed
#: outright, which is the failure the research describes.
SLEEPER_CHILD = (
    "import os, sys\n"
    "from deixon_engine.checker import process\n"
    "process.run([process.java(), '-Ddxe.tag=' + os.environ['DXE_TEST_TAG'],\n"
    "             '-cp', sys.argv[1], 'Sleeper', '300000'], timeout=3600)\n"
)

SRC = Path(__file__).resolve().parents[1] / "src"
HAVE_JDK = shutil.which("java") is not None and shutil.which("javac") is not None
POSIX = os.name != "nt"
needs_jdk = pytest.mark.skipif(not (HAVE_JDK and POSIX), reason="needs a JDK and POSIX process groups")
needs_posix = pytest.mark.skipif(not POSIX, reason="needs POSIX process groups")


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(tmp_path / "registry"))
    monkeypatch.setattr(process, "_REAPED", False)


@pytest.fixture(scope="module")
def sleeper(tmp_path_factory):
    if not HAVE_JDK:
        pytest.skip("needs a JDK")
    out = tmp_path_factory.mktemp("sleeper")
    source = out / "Sleeper.java"
    source.write_text(SLEEPER)
    subprocess.run(["javac", "-d", str(out), str(source)], check=True,
                   capture_output=True, timeout=120)
    return out


@pytest.fixture(scope="module")
def spawner(tmp_path_factory):
    if not HAVE_JDK:
        pytest.skip("needs a JDK")
    out = tmp_path_factory.mktemp("spawner")
    source = out / "Spawner.java"
    source.write_text(SPAWNER)
    subprocess.run(["javac", "-d", str(out), str(source)], check=True,
                   capture_output=True, timeout=120)
    return out


def _env(tag: str | None = None) -> dict:
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    if tag is not None:
        env["DXE_TEST_TAG"] = tag
    return env


def _tagged(tag: str) -> list[str]:
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=15)
    return [line for line in out.stdout.splitlines() if tag in line]


def _await(predicate, timeout=15.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def _assert_no_tag(tag: str, timeout=15.0) -> None:
    assert _await(lambda: not _tagged(tag), timeout), f"leaked processes: {_tagged(tag)}"


# --- layer 1: a JVM watches its parent -----------------------------------------------------------


@needs_jdk
def test_a_launched_jvm_dies_when_its_parent_is_killed(sleeper):
    tag = f"dxe-jvm-{os.getpid()}-{int(time.time() * 1000)}"
    child = subprocess.Popen([sys.executable, "-c", SLEEPER_CHILD, str(sleeper)], env=_env(tag))
    try:
        assert _await(lambda: _tagged(tag), 30), "the JVM never started"
        os.kill(child.pid, signal.SIGKILL)     # the parent dies with no cleanup at all
        child.wait()
        _assert_no_tag(tag)
    finally:
        if child.poll() is None:
            child.kill()


@needs_jdk
def test_an_interrupt_leaves_no_jvm_behind(sleeper):
    tag = f"dxe-int-{os.getpid()}-{int(time.time() * 1000)}"
    child = subprocess.Popen([sys.executable, "-c", SLEEPER_CHILD, str(sleeper)], env=_env(tag))
    try:
        assert _await(lambda: _tagged(tag), 30), "the JVM never started"
        os.kill(child.pid, signal.SIGINT)      # KeyboardInterrupt inside _run's wait
        child.wait()
        _assert_no_tag(tag)
    finally:
        if child.poll() is None:
            child.kill()


@needs_jdk
def test_the_in_child_deadline_stops_a_jvm(sleeper):
    tag = f"dxe-deadline-{os.getpid()}-{int(time.time() * 1000)}"
    start = time.monotonic()
    result = process.run(
        [process.java(), f"-Ddxe.tag={tag}", "-cp", str(sleeper), "Sleeper", "300000"],
        timeout=2)
    assert result.timed_out and result.exit_code is None
    assert process._DEADLINE_MARKER in result.stderr, "the deadline was enforced outside the JVM"
    assert time.monotonic() - start < 2 + process._GRACE
    _assert_no_tag(tag)


@needs_jdk
def test_a_jvm_that_spawns_a_child_cannot_leave_it_behind(spawner):
    """A halt stops the JVM, not the process it started: the run must report the timeout and kill it."""
    tag = f"dxe-grandchild-{os.getpid()}-{int(time.time() * 1000)}"
    result = process.run([process.java(), "-cp", str(spawner), "Spawner", sys.executable, tag], timeout=3)
    assert result.timed_out, result
    assert result.exit_code is None
    assert "spawned" in result.stdout, result.stdout
    assert process._DEADLINE_MARKER in result.stderr, result.stderr
    _assert_no_tag(tag)


# --- layer 1 for a native command: the supervisor ------------------------------------------------


@needs_posix
def test_a_native_command_dies_when_its_parent_is_killed():
    tag = f"dxe-native-{os.getpid()}-{int(time.time() * 1000)}"
    code = ("import sys\n"
            "from deixon_engine.checker import process\n"
            "process.run([sys.executable, '-c', 'import time; time.sleep(300)', sys.argv[1]], timeout=3600)\n")
    child = subprocess.Popen([sys.executable, "-c", code, tag], env=_env())
    try:
        # One match is this test's own launcher, whose argv holds the tag; wait until the
        # supervisor exists too, or the kill lands before anything the parent watch must stop.
        assert _await(lambda: len(_tagged(tag)) >= 2, 30), "the supervisor never started"
        os.kill(child.pid, signal.SIGKILL)
        child.wait()
        _assert_no_tag(tag)
    finally:
        if child.poll() is None:
            child.kill()


# --- layer 2: every exit path --------------------------------------------------------------------


@needs_posix
def test_a_timeout_still_reports_the_old_contract():
    start = time.monotonic()
    result = process.run(["/bin/sh", "-c", "sleep 30 & sleep 30"], timeout=1)
    assert result.timed_out and result.exit_code is None
    assert process._DEADLINE_MARKER in result.stderr
    assert time.monotonic() - start < 10


@needs_posix
def test_a_descendant_holding_the_pipe_does_not_erase_the_output():
    """The direct child exits at once; its backgrounded child holds the pipe past the deadline."""
    result = process.run(["/bin/sh", "-c", "sleep 30 & echo hi"], timeout=1)
    assert result.timed_out and result.exit_code is None, result
    assert result.stdout == "hi\n", repr(result.stdout)


@needs_posix
def test_an_undecodable_byte_fails_loudly():
    with pytest.raises(UnicodeDecodeError):
        process.run(["/bin/sh", "-c", r"printf '\351'"], timeout=10)


@needs_posix
def test_a_signal_killed_native_command_keeps_its_signal_code():
    result = process.run(["/bin/sh", "-c", "kill -9 $$"], timeout=10)
    assert result.exit_code == -signal.SIGKILL and not result.timed_out, result


@needs_posix
def test_the_first_launch_runs_the_reaper(monkeypatch):
    calls = []
    monkeypatch.setattr(process, "_REAPED", False)
    monkeypatch.setattr(process, "reap_orphaned_checkers", lambda: calls.append(1) or [])
    process.run(["/bin/sh", "-c", "true"], timeout=10)
    assert calls


@needs_jdk
def test_an_unwrapped_launch_is_still_recorded(monkeypatch, sleeper):
    """Without javac there is no launcher and no in-child deadline; the reaper must still see the run."""
    java = process.java()
    seen = []
    monkeypatch.setattr(process, "_launcher_classpath", lambda: None)
    monkeypatch.setattr(process, "_register", lambda pid, timeout: seen.append(pid) or None)
    result = process.run([java, "-cp", str(sleeper), "Sleeper", "0"], timeout=30)
    assert result.exit_code == 0
    assert seen, "an unwrapped launch was not recorded for the reaper"


@needs_jdk
def test_an_interrupt_kills_the_group_while_the_parent_stays_alive(sleeper):
    """Layer 2 alone: the parent survives the interrupt, so only the every-exit kill can stop it.

    This test proves its own SIGINT disposition, because it does not own the process it
    runs in. A pytest worker is not started by a terminal: it inherits whatever SIGINT
    disposition its launcher held, and Python installs ``default_int_handler`` only when
    SIGINT arrives ignored-or-default at interpreter start. A launcher that ignores SIGINT
    (``nohup``, a supershell running with SIGINT ignored, a CI wrapper) therefore leaves
    the worker ignoring it, the interrupt thread's SIGINT never raises, and ``process.run``
    sleeps to its own deadline instead (241s, only to report DID NOT RAISE). The same
    failure arrives if an earlier test in the worker blocks SIGINT in the main thread or
    installs a handler and does not restore it. So: save the handler and the main-thread
    mask, install the default handler and unblock SIGINT for the duration, and restore
    both on the way out, whatever happens. The assertion is unchanged: a SIGINT must
    still raise KeyboardInterrupt in this (main) thread and leave no tagged process.
    """
    import threading

    tag = f"dxe-layer2-{os.getpid()}-{int(time.time() * 1000)}"

    previous_handler = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    if signal.SIGINT in previous_mask:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})

    def interrupt_when_up():
        if _await(lambda: _tagged(tag), 120):
            os.kill(os.getpid(), signal.SIGINT)

    watcher = threading.Thread(target=interrupt_when_up, daemon=True)
    watcher.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            process.run([process.java(), f"-Ddxe.tag={tag}", "-cp", str(sleeper), "Sleeper", "300000"],
                        timeout=240)
    finally:
        # restore the disposition this process arrived with, blocked mask included
        if signal.SIGINT in previous_mask:
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
        signal.signal(signal.SIGINT, previous_handler)
        watcher.join(timeout=5)
    _assert_no_tag(tag)


@needs_posix
def test_exit_124_without_our_marker_is_not_a_timeout():
    result = process.run(["/bin/sh", "-c", "exit 124"], timeout=10)
    assert result.exit_code == 124 and not result.timed_out


# --- layer 3: the reaper -------------------------------------------------------------------------


@needs_posix
def _start_tagger(tag: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", tag],
                            start_new_session=True)


def _record(registry: Path, pid: int, start: str | None, deadline: float,
            deadline_mono: float | None = None) -> None:
    if deadline_mono is None:
        deadline_mono = time.monotonic() + (deadline - time.time())
    registry.mkdir(parents=True, exist_ok=True)
    (registry / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "start": start, "deadline": deadline, "deadline_mono": deadline_mono}))


@needs_posix
def test_the_reaper_kills_a_group_past_its_deadline(tmp_path, monkeypatch):
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    proc = _start_tagger("dxe-reap-kill")
    try:
        _record(registry, proc.pid, process._process_start(proc.pid), time.time() - 1)
        assert process.reap_orphaned_checkers() == [proc.pid]
        assert proc.wait(timeout=10) == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@needs_posix
def test_the_reaper_never_touches_a_reused_pid(tmp_path, monkeypatch):
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    proc = _start_tagger("dxe-reap-reuse")
    try:
        _record(registry, proc.pid, "a different process", time.time() - 1)
        assert process.reap_orphaned_checkers() == []
        time.sleep(0.3)
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


@needs_posix
def test_the_reaper_leaves_a_group_before_its_deadline(tmp_path, monkeypatch):
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    proc = _start_tagger("dxe-reap-live")
    try:
        _record(registry, proc.pid, process._process_start(proc.pid), time.time() + 3600)
        assert process.reap_orphaned_checkers() == []
        time.sleep(0.3)
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


@needs_posix
def test_a_long_checker_run_is_stopped_at_its_budget_on_the_reaper_path(tmp_path, monkeypatch):
    """C13.1's long run: a long checker recorded with a budget is left alone before its deadline and
    killed once the injected clock reaches it at exactly its budget -- no real waiting, the process gone."""
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    clock = {"wall": 1_700_000_000.0, "mono": 100.0}
    monkeypatch.setattr(process, "time", types.SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    tag = f"dxe-reap-long-{os.getpid()}-{int(time.time() * 1000)}"
    proc = _start_tagger(tag)
    try:
        budget = 30.0
        entry = process._register(proc.pid, budget)
        assert entry is not None
        recorded = json.loads(entry.read_text())
        assert recorded["deadline"] == clock["wall"] + budget
        assert recorded["deadline_mono"] == clock["mono"] + budget

        clock["wall"] += budget - 0.001
        clock["mono"] += budget - 0.001
        assert process.reap_orphaned_checkers() == [], "the reaper killed a long run inside its budget"
        assert proc.poll() is None

        clock["wall"] += 0.001                  # exactly at its budget on both clocks
        clock["mono"] += 0.001
        assert process.reap_orphaned_checkers() == [proc.pid], \
            "the long run was not stopped at its budget"
        assert proc.wait(timeout=10) == -signal.SIGKILL
        assert not _await(lambda: _tagged(tag), 5), f"the long run left a process behind: {_tagged(tag)}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@needs_posix
def test_the_reaper_needs_both_clocks(tmp_path, monkeypatch):
    """A suspend or a clock step moves the wall clock; the monotonic deadline must not agree."""
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    proc = _start_tagger("dxe-reap-both")
    try:
        _record(registry, proc.pid, process._process_start(proc.pid),
                time.time() - 1, time.monotonic() + 3600)
        assert process.reap_orphaned_checkers() == []
        time.sleep(0.3)
        assert proc.poll() is None
        _record(registry, proc.pid, process._process_start(proc.pid),
                time.time() - 1, time.monotonic() - 1)
        assert process.reap_orphaned_checkers() == [proc.pid]
        assert proc.wait(timeout=10) == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@needs_posix
def test_the_reaper_kills_a_suspended_child_once_both_clocks_pass(tmp_path, monkeypatch):
    """A fake clock step and a SIGSTOP/SIGCONT: a suspended child still has a deadline.

    The wall clock alone cannot expire a live checker, and a suspended child is not exempt from the deadline:
    both clocks move past its recorded deadline while it is stopped, and the reaper must kill its group."""
    registry = tmp_path / "registry"
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(registry))
    proc = _start_tagger("dxe-reap-suspended")
    try:
        os.kill(proc.pid, signal.SIGSTOP)
        _wpid, status = os.waitpid(proc.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status), "the child did not stop"
        clock = {"wall": 1000.0, "mono": 100.0}
        monkeypatch.setattr(process, "time", types.SimpleNamespace(
            time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
        _record(registry, proc.pid, process._process_start(proc.pid), 2000.0, 1100.0)
        assert process.reap_orphaned_checkers() == []
        clock["wall"] = 3000.0        # an injected clock step: wall deadline past, monotonic not
        assert process.reap_orphaned_checkers() == []
        assert proc.poll() is None
        clock["mono"] = 1200.0        # the monotonic deadline passes too, while the child is still suspended
        assert process.reap_orphaned_checkers() == [proc.pid]
        assert proc.wait(timeout=10) == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGCONT)
            proc.kill()
            proc.wait()


@needs_posix
def test_the_reaper_removes_a_stale_temp_folder(tmp_path, monkeypatch):
    # the sweep's base is the *ambient* temp and never ``tempfile.gettempdir()``, which follows the run
    # binding (§2.7): pointing the ambient temp at the case's folder is what makes this the sweep's folder
    monkeypatch.setattr(process.rundir, "ambient_temp", lambda: str(tmp_path))
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(tmp_path / "registry"))
    assert process.tempfile.gettempdir() != str(tmp_path) or process.rundir.current() is None
    stale = tmp_path / "dxe-als-stale"
    fresh = tmp_path / "dxe-als-fresh"
    stale.mkdir()
    fresh.mkdir()
    old = time.time() - (process.MAX_TIMEOUT + 1000)
    os.utime(stale, (old, old))
    process.reap_orphaned_checkers()
    assert not stale.exists() and fresh.exists()


# --- command rewriting ---------------------------------------------------------------------------


@needs_posix
def test_a_probe_is_not_wrapped():
    argv, watched = process._wrap(["java", "-version"], 30)
    assert not watched and argv[1] == "-version"


@needs_jdk
def test_a_class_launch_puts_the_launcher_first_on_the_classpath():
    argv, watched = process._wrap(["java", "-Xmx64m", "-cp", "/app", "Main", "one"], 30)
    assert watched
    assert argv[argv.index(process._LAUNCHER) + 1] == "30000"
    assert argv[argv.index(process._LAUNCHER) + 2] == "Main"
    classpath = argv[argv.index("-cp") + 1]
    assert classpath.endswith(f"{os.pathsep}/app") and "-Xmx64m" in argv


@needs_jdk
def test_a_launch_with_no_classpath_keeps_the_working_directory(tmp_path):
    source = tmp_path / "Main.java"
    source.write_text('public final class Main { public static void main(String[] a) { '
                      'System.out.println("ran"); } }\n')
    subprocess.run(["javac", "-d", str(tmp_path), str(source)], check=True,
                   capture_output=True, timeout=120)
    result = process.run([process.java(), "Main"], cwd=tmp_path, timeout=30)
    assert result.exit_code == 0 and result.stdout.strip() == "ran", (
        result.exit_code, result.stdout, result.stderr)


@needs_posix
def test_a_native_command_is_wrapped_in_the_supervisor():
    argv, watched = process._wrap(["/bin/echo", "hi"], 30)
    assert watched and argv[1:3] == ["-c", process._SUPERVISOR] and argv[-1] == "hi"


def test_a_jar_launch_is_normalised_to_its_manifest_main(tmp_path):
    jar = tmp_path / "app.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\nMain-Class: u.Main\r\n\r\n")
    assert process._java_target(["-jar", str(jar), "arg"]) == ([], str(jar), "u.Main", ["arg"])


def test_a_wrapped_manifest_line_is_joined(tmp_path):
    jar = tmp_path / "app.jar"
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF",
                         "Manifest-Version: 1.0\nMain-Class: com.example.v\n ery.LongName\n\n")
    assert process._jar_main_class(jar) == "com.example.very.LongName"


def test_a_non_zip_has_no_main_class(tmp_path):
    assert process._jar_main_class(Path(__file__)) is None


@needs_posix
def test_a_missing_binary_is_not_wrapped_and_still_refuses():
    argv, watched = process._wrap(["dxe-no-such-binary"], 30)
    assert not watched and argv == ["dxe-no-such-binary"]
    with pytest.raises(process.BackendUnavailable):
        process.run(["dxe-no-such-binary"], timeout=10)


@needs_jdk
def test_two_checkers_at_once_run_concurrently_and_both_give_their_verdicts(monkeypatch):
    """A TLC run and an Alloy run started together overlap, and each returns its own verdict.

    Both checkers register their child while the other is still running. A lock serialising the launch
    path lets the first register only after the second finished, so its rendezvous times out."""
    import threading
    from deixon_engine.checker import alloy, tlc

    clean = ROOT / "tests" / "fixtures" / "clean"
    process.java()
    process._launcher_classpath()
    alloy._helper_classpath()
    process._reap_once()

    together = threading.Barrier(2, timeout=10)
    serialised = []
    real_register = process._register

    def register(pid, timeout):
        try:
            together.wait()
        except threading.BrokenBarrierError:
            serialised.append(pid)
        return real_register(pid, timeout)

    monkeypatch.setattr(process, "_register", register)
    out = {}
    errors = []

    def run_tlc():
        try:
            out["tlc"] = tlc.run_tlc(clean / "Reservation.tla", clean / "Reservation.cfg", timeout=120)
        except BaseException as exc:
            errors.append(exc)

    def run_alloy():
        try:
            out["alloy"] = alloy.run_alloy(clean / "shipping.als", timeout=120)
        except BaseException as exc:
            errors.append(exc)

    workers = [threading.Thread(target=run_tlc), threading.Thread(target=run_alloy)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=180)
        assert not worker.is_alive(), "a checker did not finish"
    assert errors == [], errors
    assert serialised == [], f"the checkers were serialised instead of running together: {serialised}"
    assert out["tlc"].outcome == "clean", out["tlc"]
    assert not out["alloy"].timed_out, out["alloy"]
    assert out["alloy"].by_label("UnpaidNeverShips").sat is False, out["alloy"].commands


# -- rule 12: the checker-lifecycle rows and their replay ---------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

#: Rule 12's replay: (file under the engine package, exact old text, replacement, named test that must fail).
#: One row adds a stopped-state check to the reaper, so a suspended child is skipped past its deadline; the
#: other wraps every launch in a lock, so two concurrent checkers run one after the other. Each named test
#: fails under its mutation and passes unpatched.
MUTATIONS = {
    "deadline-ignores-a-suspended-child": (
        "checker/process.py",
        "        if start is None or _process_start(pid) != start:\n"
        "            _unregister(path)\n"
        "            continue\n"
        "        _kill_group(pid)\n"
        "        _unregister(path)\n"
        "        killed.append(pid)\n",
        "        if start is None or _process_start(pid) != start:\n"
        "            _unregister(path)\n"
        "            continue\n"
        "        state = subprocess.run([\"ps\", \"-o\", \"stat=\", \"-p\", str(pid)],\n"
        "                               capture_output=True, text=True).stdout\n"
        "        if state.strip().startswith(\"T\"):\n"
        "            continue   # mutation: the deadline ignores a suspended child\n"
        "        _kill_group(pid)\n"
        "        _unregister(path)\n"
        "        killed.append(pid)\n",
        "test_the_reaper_kills_a_suspended_child_once_both_clocks_pass",
    ),
    "two-checkers-serialised-silently": (
        "checker/process.py",
        "def _run(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None,\n"
        "         wrap: bool = True, foreign_jvm: bool = False) -> ProcessResult:\n"
        "    _reap_once()\n",
        "_CHECKER_LAUNCH_LOCK = threading.RLock()  # mutation: two checkers at once are serialised silently\n"
        "\n"
        "\n"
        "def _run(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None,\n"
        "         wrap: bool = True, foreign_jvm: bool = False) -> ProcessResult:\n"
        "    with _CHECKER_LAUNCH_LOCK:\n"
        "        return _run_unlocked(cmd, timeout=timeout, cwd=cwd, wrap=wrap, foreign_jvm=foreign_jvm)\n"
        "\n"
        "\n"
        "def _run_unlocked(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None,\n"
        "                  wrap: bool = True, foreign_jvm: bool = False) -> ProcessResult:\n"
        "    _reap_once()\n",
        "test_two_checkers_at_once_run_concurrently_and_both_give_their_verdicts",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"deadline-ignores-a-suspended-child", "two-checkers-serialised-silently"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Each row fails its named test; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    for control_name in sorted({row[3] for row in MUTATIONS.values()}):
        healthy = _pytest(control_name, control)
        print(f"\n[mutation] control -> {control_name}: {_summary(healthy.stdout)}")
        assert healthy.returncode == 0, (
            f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
            f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived
