"""Run a checker process with a hard timeout that holds even when its parent dies.

Ported rule from the archived runtime: no checker process may outlive its timeout. The
process runs in its own process group, and on timeout the whole group is killed, so a
JVM's child processes cannot survive it. Three layers enforce it:

1. **Inside the child.** A JVM is launched through ``tools/DxeLauncher.java``; a native checker
   through a small supervisor passed to ``python -c``. Each exits on its own deadline, or when its
   stdin reaches end of input. ``_run`` gives the child a stdin pipe (as a plain file descriptor, so
   ``communicate`` does not close it) that it never writes to, so the pipe closes when the parent dies
   by any means, SIGKILL included. That is the parent-death signal macOS does not have. The launcher
   needs ``javac`` to build: without one the command runs unwrapped, with no in-child deadline or
   parent watch, and only layers 2 and 3 apply (the launch is still recorded for the reaper).
2. **On every exit path.** ``_run`` waits with ``communicate``; on its own timeout it kills the group
   unconditionally, before draining, and it kills the group in a ``BaseException`` handler. A run
   reported as timed out always ends with a group kill, so nothing the wrapper started survives.
3. **At start-up.** Each launch is recorded (pid, process start time, wall and monotonic deadlines).
   The first launch in a process reaps recorded groups past *both* deadlines whose start time still
   matches, so a reused pid is never touched and a clock step or a suspend does not make a live
   checker look expired, and removes stale ``dxe-*`` temporary folders.

JDK resolution: ``java()`` used to return the first ``java`` on PATH with no
validation, so on a default macOS shell it handed back the Apple stub (which only asks
to install a runtime) and every checking tool went unavailable until the operator
hand-set PATH. It now searches portable install locations, validates each candidate by
executing ``<candidate> -version``, and derives ``javac`` from the same home, so a
clone or a deployed package finds a working JDK with no environment setup.

Each candidate's validation is remembered for the life of the process, keyed on the binary's resolved
path, size and modification time (workspace review 2026-10-27): before, every ``java()`` call started a
``-version`` JVM, so every check started two JVMs. A reinstalled or edited binary is validated afresh.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .. import rundir
from ..errors import BackendUnavailable

TOOLS = Path(__file__).resolve().parent.parent / "tools"
MAX_TIMEOUT = 3600
VALIDATE_TIMEOUT = 30

#: Exit codes the launcher and supervisor use; each also prints ``_DEADLINE_MARKER``.
DEADLINE_EXIT = 124
PARENT_GONE_EXIT = 125
_DEADLINE_MARKER = "[deixon] deadline reached"
#: Extra wait after the deadline before the parent kills the group itself (a stuck wrapper).
_GRACE = 5.0

_LAUNCHER = "DxeLauncher"
_LAUNCHER_SOURCE = TOOLS / f"{_LAUNCHER}.java"
_SIGKILL = getattr(signal, "SIGKILL", 9)
_UNSET = object()
_launcher_dir: object = _UNSET
_launcher_lock = threading.RLock()

#: Temporary-folder names deixon creates; the start-up sweep removes only these, never a stranger's dir.
#: One list, held equal to the call sites by ``test_every_temp_prefix_is_in_the_swept_list``: the 31
#: ``prefix=`` values the 34 runtime ``tempfile`` sites in ``src/`` pass, plus ``dxe-launcher-``, which
#: belongs to the one ``dir=`` site (``_build_launcher``, which writes in the checker registry) and is here
#: for a 0.6.0-era dir left in the ambient temp. A new prefix in ``src/`` fails that lint until it is added
#: here, so the sweep cannot quietly stop reaching what the engine creates (§2.7).
_TEMP_PREFIXES = (
    "dx-judge-", "dxe-als-", "dxe-apalache-", "dxe-assume-", "dxe-beh-", "dxe-bothsides-", "dxe-cache-",
    "dxe-ctl-", "dxe-gold-", "dxe-golden-", "dxe-graph-", "dxe-guard-", "dxe-impact-", "dxe-jreplay-",
    "dxe-jvm-", "dxe-kind-", "dxe-launcher-", "dxe-loop-", "dxe-mod-", "dxe-order-", "dxe-pause-", "dxe-plat-",
    "dxe-ref-", "dxe-replay-", "dxe-rev-", "dxe-review-", "dxe-step-", "dxe-tlc-", "dxe-touched-",
    "dxe-var-", "dxe-eqv-", "dxe-eqvcfg-", "golden-p5-", "golden-review-",
    "dxe-branch-", "contract-proposal-",
)

#: The supervisor a native checker runs under (``python -c <this>``). It is a string rather than a module
#: so the shipped package grows no shell entry point (GOVERNANCE Rule 11). It runs the command with
#: this process's stdout/stderr and ``/dev/null`` stdin, then guards it in the same process group:
#: a deadline, end of input on stdin (the caller's pipe closing when it dies), and SIGTERM/INT/HUP.
#: On any of them it prints a marker and SIGKILLs the whole group, so nothing the command spawned
#: outlives the caller. A JVM needs none of this: ``DxeLauncher`` does the same from inside.
_SUPERVISOR = r'''
import os, signal, subprocess, sys, threading, time

DEADLINE_EXIT = 124
PARENT_GONE_EXIT = 125
DEADLINE_MARKER = "[deixon] deadline reached"
PARENT_GONE_MARKER = "[deixon] parent gone"


def die(code, marker):
    try:
        sys.stderr.write(marker + "\n")
        sys.stderr.flush()
    except BaseException:
        pass
    try:
        os.killpg(os.getpgrp(), signal.SIGKILL)
    except BaseException:
        pass
    os._exit(code)


def watch_parent():
    try:
        while os.read(0, 4096):
            pass
    except BaseException:
        pass
    die(PARENT_GONE_EXIT, PARENT_GONE_MARKER)


def watch_clock(deadline):
    left = deadline - time.monotonic()
    if left > 0:
        time.sleep(left)
    die(DEADLINE_EXIT, DEADLINE_MARKER)


def main(argv):
    if len(argv) < 4 or argv[2] != "--":
        sys.stderr.write("usage: supervisor <deadline-ms> -- <command> [args...]\n")
        return 2
    deadline = time.monotonic() + int(argv[1]) / 1000.0
    command = argv[3:]
    threading.Thread(target=watch_parent, daemon=True).start()
    threading.Thread(target=watch_clock, args=(deadline,), daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: die(DEADLINE_EXIT, DEADLINE_MARKER))
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    except OSError as exc:
        sys.stderr.write("[deixon] cannot start %s: %s\n" % (command[0], exc))
        return 127
    code = child.wait()
    if code < 0:
        # Keep the signal's meaning: exit(-N) would reach the caller as 256-N.
        sig = -code
        if sig not in (signal.SIGKILL, signal.SIGSTOP):
            try:
                signal.signal(sig, signal.SIG_DFL)
            except (OSError, ValueError):
                pass
        try:
            os.kill(os.getpid(), sig)
        except BaseException:
            pass
        os._exit(128 + sig)
    return code


sys.exit(main(sys.argv))
'''

#: Explicit JDK overrides, in precedence order. Each may point at the home directory
#: or directly at the ``java`` binary.
JDK_ENV_VARS = ("DEIXON_JAVA", "JAVA_HOME")


def _install_roots() -> list[str]:
    """Glob patterns for well-known JDK install locations on this platform."""
    if sys.platform == "darwin":
        return [
            "/opt/homebrew/opt/openjdk",
            "/usr/local/opt/openjdk",
            "/Library/Java/JavaVirtualMachines/*/Contents/Home",
            "/System/Library/Java/JavaVirtualMachines/*/Contents/Home",
            "/opt/jdk*",
            "/opt/java*",
        ]
    if sys.platform == "win32":
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        program_files_x86 = os.environ.get("ProgramFiles(x86)", program_files)
        return [
            os.path.join(program_files, "Eclipse Adoptium", "*"),
            os.path.join(program_files, "Java", "*"),
            os.path.join(program_files_x86, "Eclipse Adoptium", "*"),
            os.path.join(program_files_x86, "Java", "*"),
        ]
    return [
        "/usr/lib/jvm/default-java",
        "/usr/lib/jvm/*",
        "/usr/java/*",
        "/opt/jdk*",
        "/opt/java*",
    ]


def _home_of(path: Path) -> Path | None:
    """``path`` (a JDK home or a java binary) normalised to a home directory, else None."""
    if path.is_dir() and (path / "bin" / _java_name()).is_file():
        return path
    if path.is_file() and path.name == _java_name() and path.parent.name == "bin":
        return path.parent.parent
    return None


def _java_name() -> str:
    return "java.exe" if sys.platform == "win32" else "java"


def _javac_name() -> str:
    return "javac.exe" if sys.platform == "win32" else "javac"


def _path_homes() -> list[Path]:
    """Every JDK home implied by a ``java`` on PATH (all matches, not just the first)."""
    homes = []
    seen: set[Path] = set()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidate = Path(directory) / _java_name()
        if candidate.is_file():
            home = _home_of(candidate)
            key = candidate.resolve() if home is None else home.resolve()
            if key not in seen:
                seen.add(key)
                homes.append(home if home is not None else candidate)
    return homes


def _candidate_binaries() -> list[Path]:
    """Candidate ``java`` binaries: explicit env vars, install locations, then PATH."""
    binaries: list[Path] = []
    seen: set[Path] = set()

    def add(binary: Path) -> None:
        try:
            key = binary.resolve()
        except OSError:
            return
        if key not in seen:
            seen.add(key)
            binaries.append(binary)

    for var in JDK_ENV_VARS:
        value = os.environ.get(var, "").strip()
        if not value:
            continue
        home = _home_of(Path(value))
        if home is not None:
            add(home / "bin" / _java_name())
    for pattern in _install_roots():
        try:
            roots = sorted(glob.glob(pattern), reverse=True)
        except OSError:
            continue
        for root in roots:
            binary = Path(root) / "bin" / _java_name()
            if binary.is_file():
                add(binary)
    for home in _path_homes():
        binary = home if home.is_file() else home / "bin" / _java_name()
        if binary.is_file():
            add(binary)
    return binaries


_VERSION = re.compile(r'version "(\d+)(?:\.(\d+))?')


def java_major(version_text: str) -> int | None:
    """Major version from ``java -version`` output ('1.8.0_x' -> 8, '17.0.2' -> 17)."""
    m = _VERSION.search(version_text)
    if not m:
        return None
    major = int(m.group(1))
    return int(m.group(2)) if major == 1 and m.group(2) else major


#: (resolved path, size, mtime_ns) -> whether that binary validated.
_VALIDATED: dict[tuple[str, int, int], bool] = {}


def _valid_java(binary: Path) -> bool:
    """True when ``binary`` executes and reports a parseable Java version.

    This is what rejects the macOS stub (it exits nonzero asking for an install)
    and any broken or non-executable ``java`` earlier on PATH. The answer is cached per
    binary identity (``_VALIDATED``), so a resolved JDK is executed once per process.
    """
    try:
        st = binary.resolve().stat()
    except OSError:
        return False
    key = (str(binary.resolve()), st.st_size, st.st_mtime_ns)
    if key not in _VALIDATED:
        _VALIDATED[key] = _execute_version(binary)
    return _VALIDATED[key]


def _execute_version(binary: Path) -> bool:
    try:
        res = run([str(binary), "-version"], timeout=VALIDATE_TIMEOUT)
    except (BackendUnavailable, OSError, ValueError):
        return False
    return res.exit_code == 0 and java_major(res.stderr + res.stdout) is not None


@dataclass(frozen=True)
class ProcessResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    seconds: float


def _tried_hint(binaries: list[Path]) -> str:
    if not binaries:
        return "no java binary found in $DEIXON_JAVA, $JAVA_HOME, well-known install locations, or PATH"
    shown = ", ".join(str(b) for b in binaries[:4])
    if len(binaries) > 4:
        shown += f", … ({len(binaries) - 4} more)"
    return f"no working java among: {shown}"


def _resolve_binary() -> Path:
    """First working ``java`` binary found (env, install locations, PATH).

    Every candidate is validated by execution, so stubs and broken installs are
    skipped rather than returned. Refuses with an actionable message (Rule 5).
    """
    binaries = _candidate_binaries()
    for binary in binaries:
        if _valid_java(binary):
            return binary
    raise BackendUnavailable(
        f"{_tried_hint(binaries)}; install a JDK 17+ (a JRE is not enough for Alloy) or point "
        "$DEIXON_JAVA/$JAVA_HOME at one — no verdict is possible without Java")


def resolve_jdk() -> Path:
    """Home directory of the working JDK (best effort: the binary's home when it has one)."""
    binary = _resolve_binary()
    home = _home_of(binary)
    return home if home is not None else binary.parent


def java() -> str:
    """Path of a validated java binary; refuses if none is installed (Rule 5)."""
    return str(_resolve_binary())


_GO_VERSION = re.compile(r"go version go(\d+)\.(\d+)")
#: Explicit Go toolchain override, else the first ``go`` on PATH.
GO_ENV_VARS = ("DEIXON_GO",)


def go_release(version_text: str) -> tuple[int, int] | None:
    """(major, minor) from ``go version`` output ('go version go1.26.4 ...' -> (1, 26))."""
    m = _GO_VERSION.search(version_text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def go() -> str:
    """Path of a validated ``go`` binary (``$DEIXON_GO``, else PATH); refuses if none executes.

    Unlike the JDK search there are no install-location guesses and no validation cache: ``go version``
    is milliseconds, and a Go toolchain is only needed for Go trees (soft probe, never global)."""
    cands: list[Path] = []
    for var in GO_ENV_VARS:
        v = os.environ.get(var)
        if v:
            cands.append(Path(v))
    found = shutil.which("go")
    if found:
        cands.append(Path(found))
    for binary in cands:
        try:
            res = run([str(binary), "version"], timeout=VALIDATE_TIMEOUT)
        except (BackendUnavailable, OSError, ValueError):
            continue
        if res.exit_code == 0 and go_release(res.stderr + res.stdout) is not None:
            return str(binary)
    raise BackendUnavailable("no working 'go' on PATH (or $DEIXON_GO); install Go 1.22+ to read Go trees")


def javac() -> str:
    """Path of the javac paired with the resolved java; refuses when the JDK has none."""
    binary = _resolve_binary()
    compiler = binary.parent / _javac_name()
    if not compiler.is_file():
        raise BackendUnavailable(
            f"javac is missing next to {binary}; install a JDK (a JRE has no compiler) — "
            "the Alloy helper cannot be compiled")
    return str(compiler)


def jar(name: str) -> Path:
    from ..tools.fetch import resolve_jar
    path = resolve_jar(name)
    if path is None:  # unpinned name with no file anywhere
        raise BackendUnavailable(f"{name} is missing from {TOOLS} and no upstream URL is pinned for it")
    return path


def run(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None = None) -> ProcessResult:
    """Run ``cmd``; kill its whole process group if it exceeds ``timeout`` seconds.

    A JVM gets a private ``java.io.tmpdir``, removed when the process ends (timeout included). TLC makes one
    ``tlc-<n>`` directory per run in the JVM's temp directory and never removes it; in the shared user temp
    folder 538,383 had built up (workspace review, 2026-10-27). macOS JVMs ignore ``TMPDIR``, so the property
    is passed on the command line.

    Every child here gets ``rundir.child_env()`` (§2.2): its ``TMPDIR``/``TMP``/``TEMP``/``GOTMPDIR`` and
    ``DEIXON_RUN_ID`` are the bound run's, so a checker's scratch lands inside the run dir the sampler walks.
    A launcher that is not our own ``java`` — Apalache's ``apalache-mc`` execs a JVM of its own — gets
    ``JAVA_TOOL_OPTIONS=-Djava.io.tmpdir=<run>/jvm`` as well, because the ``-D`` on the command line never
    reaches that JVM."""
    if not 0 < timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout must be in (0, {MAX_TIMEOUT}] seconds, got {timeout}")
    if cmd and Path(cmd[0]).name == _java_name():
        jtmp = tempfile.mkdtemp(prefix="dxe-jvm-")
        try:
            return _run([cmd[0], f"-Djava.io.tmpdir={jtmp}", *cmd[1:]], timeout=timeout, cwd=cwd)
        finally:
            shutil.rmtree(jtmp, ignore_errors=True)
    return _run(cmd, timeout=timeout, cwd=cwd, foreign_jvm=bool(cmd))


def _child_env(foreign_jvm: bool = False) -> dict[str, str]:
    """The run env for one checker child (``rundir.child_env``); the JVM property only when it is needed.

    A thread does not inherit a context, so this resolves the binding at spawn time, on the calling thread."""
    bound = rundir.current() if foreign_jvm else None
    return rundir.child_env(java_scratch=(bound.path / "jvm") if bound is not None else None)


def _run(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None,
         wrap: bool = True, foreign_jvm: bool = False) -> ProcessResult:
    _reap_once()
    argv, watch = _wrap(cmd, timeout) if wrap else (cmd, False)
    stdin_fd = write_fd = None
    if watch:
        stdin_fd, write_fd = os.pipe()
    entry = None
    proc: subprocess.Popen | None = None
    timed_out = False
    out = err = ""
    start = time.monotonic()
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=_child_env(foreign_jvm),
                                stdin=stdin_fd if watch else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
        # the record's second half (§2.5): this child leads its own group (``start_new_session``), so reap
        # kills the group it recorded and never a guessed one. A no-op with no run bound.
        rundir.launched(proc.pid)
        entry = _register(proc.pid, timeout) if wrap else None
        try:
            out, err = proc.communicate(timeout=timeout + _GRACE)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_group(proc.pid)
            out, err = _drain_after_timeout(proc)
    except FileNotFoundError as exc:
        raise BackendUnavailable(f"cannot start {cmd[0]}: {exc}") from exc
    except BaseException:
        if proc is not None:
            _kill_group(proc.pid)
        raise
    finally:
        for fd in (stdin_fd, write_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        _unregister(entry)
        if proc is not None and proc.returncode is None:
            _kill_group(proc.pid)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    code = proc.returncode if proc is not None else None
    out, err = out or "", err or ""
    if _DEADLINE_MARKER in err and code in (DEADLINE_EXIT, PARENT_GONE_EXIT, -_SIGKILL):
        timed_out = True
    if timed_out and proc is not None:
        _kill_group(proc.pid)      # a launcher halted only its own JVM; anything it spawned is still here
    return ProcessResult(None if timed_out else code, out, err, timed_out,
                         time.monotonic() - start)


def _drain_after_timeout(proc: subprocess.Popen) -> tuple[str, str]:
    """Collect what is left after the group kill, never blocking past one grace period."""
    try:
        return proc.communicate(timeout=_GRACE)
    except subprocess.TimeoutExpired as exc:
        _kill_group(proc.pid)
        return _as_text(exc.output), _as_text(exc.stderr)


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _kill_group(pid: int) -> None:
    if not hasattr(os, "killpg"):
        return
    try:
        os.killpg(pid, signal.SIGKILL)
        return
    except (ProcessLookupError, PermissionError):
        pass
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _wrap(cmd: list[str], timeout: float) -> tuple[list[str], bool]:
    """(argv, watched): wrap ``cmd`` and say whether its stdin is a parent-liveness pipe."""
    deadline_ms = int(timeout * 1000)
    if cmd and Path(cmd[0]).name == _java_name():
        if _java_target(cmd[1:]) is None:     # a probe (-version, -help): nothing to watch
            return cmd, False
        wrapped = _through_launcher(cmd, deadline_ms)
        return (wrapped, True) if wrapped is not None else (cmd, False)
    wrapped = _through_supervisor(cmd, deadline_ms)
    return (wrapped, True) if wrapped is not None else (cmd, False)


def _through_launcher(cmd: list[str], deadline_ms: int) -> list[str] | None:
    parsed = _java_target(cmd[1:])
    if parsed is None:
        return None
    launcher = _launcher_classpath()
    if launcher is None:
        return None
    options, classpath, main, args = parsed
    # A launch with no -cp uses java's default classpath, the working directory; keep it.
    path = f"{launcher}{os.pathsep}{'.' if classpath is None else classpath}"
    kept: list[str] = []
    i = 0
    while i < len(options):
        if options[i] in ("-cp", "-classpath", "--class-path"):
            i += 2
            continue
        kept.append(options[i])
        i += 1
    return [cmd[0], *kept, "-cp", path, _LAUNCHER, str(deadline_ms), main, *args]


def _through_supervisor(cmd: list[str], deadline_ms: int) -> list[str] | None:
    if os.name == "nt":          # no process groups to kill; the platform keeps the old path
        return None
    if not _command_exists(cmd[0]):
        return None
    return [sys.executable, "-c", _SUPERVISOR, str(deadline_ms), "--", *cmd]


def _command_exists(program: str) -> bool:
    if os.sep in program or (os.altsep and os.altsep in program):
        return os.path.exists(program)
    return shutil.which(program) is not None


#: java options that take the next token as their value.
_JAVA_VALUE_OPTIONS = frozenset({
    "-cp", "-classpath", "--class-path", "-p", "--module-path",
    "--add-modules", "--add-exports", "--add-opens", "--add-reads",
    "--patch-module", "--limit-modules",
})
#: java options that name no main class at all.
_JAVA_TERMINAL_OPTIONS = frozenset({
    "-version", "--version", "-help", "--help", "-?", "-X",
    "--list-modules", "--describe-module", "--show-version",
})


def _java_target(tokens: list[str]) -> tuple[list[str], str | None, str, list[str]] | None:
    """(jvm options, classpath, main class, app args) of a java launch, or None for a probe.

    The jar form is normalised: ``-jar x.jar`` becomes ``-cp x.jar`` with the manifest's Main-Class
    as the main class, which the launcher invokes reflectively."""
    options: list[str] = []
    classpath = None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "-jar":
            if i + 1 >= len(tokens):
                return None
            jar = tokens[i + 1]
            main = _jar_main_class(jar)
            return (options, jar, main, tokens[i + 2:]) if main else None
        if tok in _JAVA_VALUE_OPTIONS:
            if i + 1 >= len(tokens):
                return None
            if tok in ("-cp", "-classpath", "--class-path"):
                classpath = tokens[i + 1]
            options.extend(tokens[i:i + 2])
            i += 2
            continue
        if tok.startswith("-"):
            if tok in _JAVA_TERMINAL_OPTIONS:
                return None
            options.append(tok)
            i += 1
            continue
        return options, classpath, tok, tokens[i + 1:]
    return None


def _jar_main_class(path: str | os.PathLike) -> str | None:
    try:
        with zipfile.ZipFile(path) as archive:
            text = archive.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    headers: dict[str, str] = {}
    key = None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith(" ") and key:
            headers[key] += line[1:]
        elif ":" in line:
            key, _, value = line.partition(":")
            key = key.strip().lower()
            headers[key] = value.strip()
        else:
            key = None
    return headers.get("main-class") or None


def _launcher_classpath() -> str | None:
    """Directory holding the compiled launcher, or None when it cannot be built (no javac)."""
    global _launcher_dir
    with _launcher_lock:
        if _launcher_dir is _UNSET:
            _launcher_dir = _build_launcher()
        return _launcher_dir  # type: ignore[return-value]


def _build_launcher() -> str | None:
    if not _LAUNCHER_SOURCE.is_file():
        return None
    key = hashlib.sha256(_LAUNCHER_SOURCE.read_bytes()).hexdigest()[:16]
    out = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "deixon_engine" / f"launcher-{key}"
    if (out / f"{_LAUNCHER}.class").is_file():
        return str(out)
    try:
        compiler = javac()
    except BackendUnavailable:
        return None
    try:
        out.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="dxe-launcher-", dir=out.parent))
    except OSError:
        return None
    try:
        # Compile beside the cache and replace atomically: two processes may build at once, and a
        # half-written class file must never be visible.
        _run([compiler, "-d", str(work), str(_LAUNCHER_SOURCE)], timeout=120, cwd=out.parent, wrap=False)
        built = work / f"{_LAUNCHER}.class"
        if built.is_file():
            os.replace(built, out / f"{_LAUNCHER}.class")
    except (OSError, BackendUnavailable):
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return str(out) if (out / f"{_LAUNCHER}.class").is_file() else None


def _registry_dir() -> Path:
    override = os.environ.get("DEIXON_CHECKER_REGISTRY")
    if override:
        return Path(override)
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "deixon" / "checkers"


def _process_start(pid: int) -> str | None:
    """A token that changes when a pid is reused: the kernel start time where it is readable."""
    try:
        data = Path(f"/proc/{pid}/stat").read_bytes()
        tail = data[data.rfind(b")") + 1:].split()
        return "proc:" + tail[19].decode("ascii")
    except (OSError, IndexError):
        pass
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    token = out.stdout.strip()
    return "ps:" + token if out.returncode == 0 and token else None


def _register(pid: int, timeout: float) -> Path | None:
    at = time.monotonic()
    entry = {"pid": pid, "start": _process_start(pid),
             "deadline": time.time() + timeout, "deadline_mono": at + timeout}
    path = _registry_dir() / f"{pid}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(entry))
        tmp.replace(path)
    except OSError:
        return None
    return path


def _unregister(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


def reap_orphaned_checkers() -> list[int]:
    """Kill recorded groups past both deadlines whose start time still matches; remove stale temp dirs.

    A group is touched only when the wall clock *and* the monotonic clock have passed the recorded
    deadline and the pid still names the process that was recorded, so a reused pid is never killed and
    a clock step or a suspend does not make a live checker look expired. Returns the pids killed."""
    killed: list[int] = []
    now_wall = time.time()
    now_mono = time.monotonic()
    try:
        entries = list(_registry_dir().glob("*.json"))
    except OSError:
        entries = []
    for path in entries:
        try:
            entry = json.loads(path.read_text())
            pid = int(entry["pid"])
            start = entry["start"]
            deadline = float(entry["deadline"])
            deadline_mono = entry.get("deadline_mono")
        except (OSError, ValueError, KeyError, TypeError):
            _unregister(path)
            continue
        if now_wall < deadline:
            continue
        if isinstance(deadline_mono, (int, float)) and now_mono < float(deadline_mono):
            continue
        if start is None or _process_start(pid) != start:
            _unregister(path)
            continue
        _kill_group(pid)
        _unregister(path)
        killed.append(pid)
    _remove_stale_temp(now_wall)
    return killed


def _remove_stale_temp(now: float) -> None:
    """The sweep of the *ambient* temp, never the run's (§2.7).

    ``tempfile.gettempdir()`` is the bound run's dir once ``rundir`` has patched it, so a sweep that asked
    it would sweep the run dir and nothing else — the 0.6.0-era dirs outside the pool it exists for would
    never be reached again. ``rundir.ambient_temp()`` is the dir captured before the patch."""
    cutoff = now - (MAX_TIMEOUT + 900)
    base = Path(rundir.ambient_temp())
    for prefix in _TEMP_PREFIXES:
        try:
            candidates = list(base.glob(prefix + "*"))
        except OSError:
            continue
        for path in candidates:
            try:
                if path.is_dir() and path.stat().st_mtime < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue


_REAPED = False


def _reap_once() -> None:
    global _REAPED
    if _REAPED:
        return
    _REAPED = True
    try:
        reap_orphaned_checkers()
    except Exception:
        pass
