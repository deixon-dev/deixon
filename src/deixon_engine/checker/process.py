"""Run a checker process with a hard timeout.

Ported rule from the archived runtime: no checker process may outlive its timeout. The
process runs in its own process group, and on timeout the whole group is killed, so a
JVM's child processes cannot survive it.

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
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ..errors import BackendUnavailable

TOOLS = Path(__file__).resolve().parent.parent / "tools"
MAX_TIMEOUT = 3600
VALIDATE_TIMEOUT = 30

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
    is passed on the command line."""
    if not 0 < timeout <= MAX_TIMEOUT:
        raise ValueError(f"timeout must be in (0, {MAX_TIMEOUT}] seconds, got {timeout}")
    if cmd and Path(cmd[0]).name == _java_name():
        jtmp = tempfile.mkdtemp(prefix="dxe-jvm-")
        try:
            return _run([cmd[0], f"-Djava.io.tmpdir={jtmp}", *cmd[1:]], timeout=timeout, cwd=cwd)
        finally:
            shutil.rmtree(jtmp, ignore_errors=True)
    return _run(cmd, timeout=timeout, cwd=cwd)


def _run(cmd: list[str], *, timeout: float, cwd: str | os.PathLike | None) -> ProcessResult:
    start = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
    except FileNotFoundError as exc:
        raise BackendUnavailable(f"cannot start {cmd[0]}: {exc}") from exc
    try:
        out, err = proc.communicate(timeout=timeout)
        return ProcessResult(proc.returncode, out, err, False, time.monotonic() - start)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = proc.communicate()
        return ProcessResult(None, out or "", err or "", True, time.monotonic() - start)
