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
    """Layer 2 alone: the parent survives the interrupt, so only the every-exit kill can stop it."""
    import threading

    tag = f"dxe-layer2-{os.getpid()}-{int(time.time() * 1000)}"

    def interrupt_when_up():
        if _await(lambda: _tagged(tag), 30):
            os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=interrupt_when_up, daemon=True).start()
    with pytest.raises(KeyboardInterrupt):
        process.run([process.java(), f"-Ddxe.tag={tag}", "-cp", str(sleeper), "Sleeper", "300000"],
                    timeout=60)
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
