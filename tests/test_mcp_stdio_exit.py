"""The stdio serve loop ends on EOF, and only on EOF.

Two claims, one test each, over real subprocesses (``python -m deixon_engine.mcp``):

* ``test_stdio_exits_when_stdin_reaches_eof`` — the launcher's death, as a process: an ``initialize``
  exchange happened, the 100 KB reply to ``tools/list`` is parked in a stdout pipe nobody reads any more, and
  closing the server's stdin must end it with code 0 inside ``EXIT_WITHIN_S``. Without the EOF exit the
  process outlives its client indefinitely: the transport's reply writer is parked in ``write(2)`` and the
  loop's teardown waits for that thread (with the launcher gone, the pipe never empties and nothing can
  join it), so the loop notices the EOF and still never returns. The park is waited for and proved
  (``_park``), never assumed from a sleep: a loaded machine answers later, and a probe that slept instead
  measured a server which had not written its reply yet — an EOF that arrived before the park, and so a
  mutant that exited cleanly and a row that did not bite.
* ``test_stdio_live_session_keeps_serving`` — an open stdin with a valid session must not exit: not after
  the EOF grace, not after ``IDLE_S`` of silence, and it must still answer after the silence. This is the
  test a fix that exits on any idle timeout fails.

Break-verification (fleet rule 16) is executable here, not prose: ``MUTATIONS`` names each textual patch
and the probe it must break, and ``test_every_mutation_bites`` applies every row to a symlinked copy of
``src`` and measures it — a row whose probe still passes is a failed row, reported by name.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

try:                                    # POSIX: FIONREAD is where an unread pipe's occupancy comes from
    import fcntl
    import termios
except ImportError:                     # pragma: no cover - the servers run on POSIX (CI is Linux)
    fcntl = termios = None

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")

#: Watching an unread pipe's occupancy needs ``FIONREAD``: the park cannot be proved off POSIX, and a probe
#: that cannot prove it must not pass on a sleep, so the tests that drive the orphan probe skip there.
needs_unread_pipe = pytest.mark.skipif(fcntl is None, reason="an unread pipe's occupancy needs FIONREAD (POSIX)")

#: How long an EOF takes to become this process's exit. The EOF grace is 0.5 s; the rest is spawn and teardown.
EXIT_WITHIN_S = 8.0
#: Silence a live session must survive: longer than the EOF grace, so a timer armed at startup (rather than
#: at the EOF) shows up here as a dead server.
IDLE_S = 3.0
#: The server writes this reply in one go: 64 KiB is a pipe's buffer and the reply is 100 KB, so its writer
#: fills the pipe and parks in ``write(2)`` with 36 KB still to write.
BIG_REPLY_MS = "tools/list"
#: How long the reply may take to fill the pipe. A bound on a fixture that has gone inert, not a timing
#: assumption: the probe waits for the state itself, and a loaded machine only makes the wait longer.
PARK_WITHIN_S = 30.0
#: How long the pipe's occupancy must hold still to be its capacity rather than a pause mid-write.
STILL_S = 0.25
#: How long a parked writer may take to fill the byte a read frees: it is blocked, so this is a wakeup.
REFILL_WITHIN_S = 15.0

INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "stdio-exit-test", "version": "0"}}}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
BIG_REPLY = {"jsonrpc": "2.0", "id": 2, "method": BIG_REPLY_MS, "params": {}}


# -- the process the probes drive ---------------------------------------------------------------------

def _spawn(stdout, src: Path = SRC) -> subprocess.Popen:
    """``python -m deixon_engine.mcp`` on pipes: stdin ours to close, stdout wherever the probe wants it."""
    env = {**os.environ, "PYTHONPATH": str(src), "DX_MEM_LIMIT_MB": "0"}
    return subprocess.Popen([sys.executable, "-m", "deixon_engine.mcp"], stdin=subprocess.PIPE,
                            stdout=stdout, stderr=subprocess.PIPE, text=True, bufsize=1,
                            cwd=str(ROOT), env=env)


def _send(child: subprocess.Popen, message: dict) -> None:
    child.stdin.write(json.dumps(message) + "\n")
    child.stdin.flush()


def _reply(child: subprocess.Popen) -> dict:
    line = child.stdout.readline()
    assert line.strip(), "the server wrote nothing where a reply was due"
    return json.loads(line)


def _wait(child: subprocess.Popen, seconds: float) -> tuple[bool, int | None, float]:
    """(did it exit, its code, how long that took). Never raises; a timeout is a verdict, not a failure."""
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        code = child.poll()
        if code is not None:
            return True, code, time.monotonic() - start
        time.sleep(0.05)
    return False, None, time.monotonic() - start


def _close(child: subprocess.Popen) -> None:
    try:
        child.stdin.close()
    except OSError:
        pass


# -- the unread pipe: the park, waited for and proved --------------------------------------------------

def _buffered(fd: int) -> int:
    """Bytes unread in the pipe ``fd`` (``FIONREAD``): the count, without reading any of them."""
    return struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, b"\0\0\0\0"))[0]


def _line(fd: int) -> bytes:
    """One line from ``fd``, a byte at a time, so no part of a later reply is pulled out of the pipe."""
    got = bytearray()
    while (byte := os.read(fd, 1)):
        got += byte
        if byte == b"\n":
            break
    return bytes(got)


def _line_when_ready(fd: int, within: float = PARK_WITHIN_S) -> bytes:
    """One line from ``fd`` once it has one, waiting at most ``within``: a silent server must not hang."""
    deadline = time.monotonic() + within
    while time.monotonic() < deadline and not _buffered(fd):
        time.sleep(0.02)
    return _line(fd)


def _park(read_end: int, within: float = PARK_WITHIN_S,
          refill: float = REFILL_WITHIN_S) -> tuple[bool, str]:
    """Wait until the reply fills the pipe and its writer is parked in ``write(2)`` on it; say what was seen.

    The park *is* the fixture, so it is waited for rather than assumed. A sleep is a guess about how long a
    machine takes to answer, and it guesses wrong under load: the EOF then arrives before the reply is
    written, the loop shuts down with nothing parked, and a row that must bite passes. Here the pipe's
    occupancy (``FIONREAD``, which reads nothing) is watched until it holds still — the reply's one
    ``write`` has filled the pipe and cannot go further — and the block is then *proved*: one byte is read,
    and the writer must take exactly the space that freed, landing back on the same count. A writer still
    writing would have taken more, one that had finished would have taken none, and either is reported
    instead of measured. What is left of the reply after that byte is 36 KB, so the writer stays parked.
    """
    deadline = time.monotonic() + within
    held = 0
    while time.monotonic() < deadline:
        held, changed = 0, time.monotonic()
        while time.monotonic() < deadline:
            count = _buffered(read_end)
            if count != held:
                held, changed = count, time.monotonic()
            elif held and time.monotonic() - changed >= STILL_S:
                break
            time.sleep(0.02)
        if not held:
            continue
        os.read(read_end, 1)                    # the space a writer parked in write(2) is waiting for
        refilled = time.monotonic() + refill
        while time.monotonic() < refilled:
            count = _buffered(read_end)
            if count == held:
                return True, f"{held} bytes of the reply parked, its writer waiting on the pipe to drain"
            if count > held:
                break                           # the writer had room: the pipe was not full, so wait again
            time.sleep(0.02)
        else:
            return False, (f"the pipe held {held} bytes and its writer did not take the byte a read freed in "
                           f"{refill:g}s: the reply fits a pipe, so nothing is parked")
    return False, f"the reply never filled the pipe within {within:g}s ({held} bytes buffered)"


# -- the two probes: (holds, what was seen) -----------------------------------------------------------

def orphan_exit(src: Path = SRC) -> tuple[bool, str]:
    """The launcher died mid-reply: stdin closed, a 100 KB reply parked, the process must leave 0."""
    read_end, write_end = os.pipe()
    child = _spawn(write_end, src)
    os.close(write_end)
    try:
        _send(child, INITIALIZE)
        _send(child, INITIALIZED)
        greeting = _line_when_ready(read_end)       # the session is up: its one small reply is read in full
        assert greeting.strip(), "the server wrote nothing where the initialize reply was due"
        _send(child, BIG_REPLY)                     # its reply (100 KB > a 64 KiB pipe) cannot be written whole
        parked, note = _park(read_end)              # waited for and proved, so the EOF cannot beat the reply
        assert parked, f"the orphan fixture never parked a reply ({note}), so it cannot measure anything"
        _close(child)
        exited, code, took = _wait(child, EXIT_WITHIN_S)
        seen = f"code={code} after {took:.1f}s" if exited else f"still alive {EXIT_WITHIN_S:g}s after EOF"
        return exited and code == 0, f"{seen}; {note}"
    finally:
        if child.poll() is None:                    # a failed row must not leave the orphan it measured
            child.kill()
            child.wait()
        os.close(read_end)


def live_session_keeps_serving(src: Path = SRC) -> tuple[bool, str]:
    """An open stdin with a valid session: alive and answering after silence, then a clean exit on EOF."""
    child = _spawn(subprocess.PIPE, src)
    try:
        _send(child, INITIALIZE)
        _reply(child)
        _send(child, INITIALIZED)
        _send(child, BIG_REPLY)
        _reply(child)
        time.sleep(IDLE_S)                          # a live session, and no traffic at all
        if child.poll() is not None:
            return False, f"exited with code {child.poll()} after {IDLE_S:g}s of a live session"
        _send(child, BIG_REPLY)                     # the session still answers
        _reply(child)
        _close(child)
        exited, code, took = _wait(child, EXIT_WITHIN_S)
        seen = f"code={code} after {took:.1f}s" if exited else f"still alive {EXIT_WITHIN_S:g}s after EOF"
        return exited and code == 0, seen
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def grace_fallback(src: Path = SRC) -> tuple[bool, str]:
    """The grace test's probe against ``src``: garbage and negative env values fall back to the default, and
    zero is an explicit zero-second grace. A mutation that neuters the fallback lets a negative value through."""
    env = {**os.environ, "PYTHONPATH": str(src)}
    script = (
        "import os, sys\n"
        "from deixon_engine.mcp.stdio import _grace, EOF_GRACE_S\n"
        "bad = []\n"
        "for raw in ('garbage', '-3', '0'):\n"
        "    os.environ['DX_STDIO_EOF_GRACE_S'] = raw\n"
        "    want = 0.0 if raw == '0' else EOF_GRACE_S\n"
        "    got = _grace()\n"
        "    if got != want:\n"
        "        bad.append(f'{raw!r} -> {got!r}, want {want!r}')\n"
        "print('; '.join(bad) or 'ok')\n"
        "sys.exit(bool(bad))\n"
    )
    r = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def claim_stdin_fallback(src: Path = SRC) -> tuple[bool, str]:
    """The claim test's probe against ``src``: when there is no descriptor to claim, ``serve`` hands the
    transport to the SDK's ``run("stdio")`` and returns 0. Removing that fallback turns the OSError into a crash."""
    env = {**os.environ, "PYTHONPATH": str(src)}
    script = (
        "import sys\n"
        "from deixon_engine.mcp import stdio\n"
        "class Server:\n"
        "    def __init__(self):\n"
        "        self.calls = []\n"
        "    def run(self, transport):\n"
        "        self.calls.append(transport)\n"
        "server = Server()\n"
        "def no_dup(fd):\n"
        "    raise OSError('no fd 0')\n"
        "stdio.os.dup = no_dup\n"
        "code = stdio.serve(server)\n"
        "print(code, server.calls)\n"
        "sys.exit(0 if code == 0 and server.calls == ['stdio'] else 1)\n"
    )
    r = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


# -- the tests -----------------------------------------------------------------------------------------

@needs_unread_pipe
def test_stdio_exits_when_stdin_reaches_eof():
    ok, seen = orphan_exit()
    assert ok, f"the server outlived its stdin's EOF: {seen}"


def test_stdio_live_session_keeps_serving():
    ok, seen = live_session_keeps_serving()
    assert ok, f"a live session was ended early: {seen}"


@pytest.mark.parametrize("raw", ["garbage", "-3", "0"])
def test_grace_falls_back_on_invalid_and_negative_values(monkeypatch, raw):
    """``_grace`` reads the env once: a value that is not a float, or one that is negative, is the default
    grace; zero is an explicit zero-second grace, not a fallback."""
    from deixon_engine.mcp.stdio import EOF_GRACE_S, _grace
    monkeypatch.setenv("DX_STDIO_EOF_GRACE_S", raw)
    want = 0.0 if raw == "0" else EOF_GRACE_S
    assert _grace() == want


def test_wiretext_close_detaches_the_descriptor():
    """``WireText.close`` detaches instead of closing the wrapped descriptor: a reader thread may still be
    blocked on it when the process leaves, and a closed-and-recycled fd number is what it would then read."""
    import threading

    from deixon_engine.mcp.stdio import WireText
    read_fd, write_fd = os.pipe()
    try:
        eof = threading.Event()
        raw = os.fdopen(read_fd, "rb", closefd=False)
        wire = WireText(raw, eof, encoding="utf-8", errors="replace")
        wire.close()
        os.fstat(read_fd)                    # still open: close() detached, it did not close the descriptor
        with pytest.raises(ValueError):
            wire.detach()                    # already detached
    finally:
        os.close(read_fd)
        os.close(write_fd)


def test_claim_stdin_oserror_falls_back_to_server_run_stdio(monkeypatch):
    """With no descriptor to claim, ``serve`` leaves the transport to the SDK's ``run("stdio")`` and returns 0."""
    from deixon_engine.mcp import stdio

    class Server:
        def __init__(self):
            self.calls = []

        def run(self, transport):
            self.calls.append(transport)

    server = Server()

    def no_dup(fd):
        raise OSError("no fd 0")

    monkeypatch.setattr(stdio.os, "dup", no_dup)
    assert stdio.serve(server) == 0
    assert server.calls == ["stdio"]


@needs_unread_pipe
def test_the_park_is_not_taken_on_a_reply_that_fits():
    """A reply that fits the pipe is reported as no park: ``_park`` proves a blocked writer, it does not sleep.

    Without this, a ``_park`` that always said yes would put the orphan probe back on a bluff — measuring a
    server whose reply was never written — and nothing in the file would fail. The ``initialize`` reply is
    about 1 KB: it is written whole, so its writer has nothing to wait for.
    """
    read_end, write_end = os.pipe()
    child = _spawn(write_end)
    os.close(write_end)
    try:
        _send(child, INITIALIZE)                    # its reply fits, and nothing asks for a bigger one
        _send(child, INITIALIZED)
        parked, note = _park(read_end, within=10.0, refill=2.0)
        assert not parked, f"a reply that fits a pipe was reported as parked: {note}"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        os.close(read_end)


# -- break-verification: every row applied to a symlinked copy of src, and probed ------------------------

PROBES = {"orphan": orphan_exit, "live": live_session_keeps_serving,
          "grace-fallback": grace_fallback, "claim-fallback": claim_stdin_fallback}

#: name -> the patch, the file it patches, and the probe that must fail under it.
MUTATIONS = {
    "the-sdk-loop-alone": {
        # the shipped defect itself: ``run("stdio")`` serves, notices the EOF, and never returns
        "file": "deixon_engine/mcp/server.py",
        "old": "    serve(build_server())\n",
        "new": "    build_server().run(\"stdio\")     # mutated: the SDK's loop, with nothing behind it\n",
        "probe": "orphan",
        "test": "test_stdio_exits_when_stdin_reaches_eof",
    },
    "eof-is-not-acted-on": {
        "file": "deixon_engine/mcp/stdio.py",
        "old": "    os._exit(0)\n",
        "new": "    return           # mutated: the EOF no longer ends the process\n",
        "probe": "orphan",
        "test": "test_stdio_exits_when_stdin_reaches_eof",
    },
    "exit-on-idle-rather-than-on-eof": {
        "file": "deixon_engine/mcp/stdio.py",
        "old": "    eof.wait()\n",
        "new": "    eof.wait(grace)      # mutated: a live session is ended once the grace runs out\n",
        "probe": "live",
        "test": "test_stdio_live_session_keeps_serving",
    },
    "grace-fallback-neutered": {
        "file": "deixon_engine/mcp/stdio.py",
        "old": "    return value if value >= 0 else EOF_GRACE_S\n",
        "new": "    return value   # mutation: the grace fallback is neutered\n",
        "probe": "grace-fallback",
        "test": "test_grace_falls_back_on_invalid_and_negative_values",
    },
    "claim-fallback-removed": {
        "file": "deixon_engine/mcp/stdio.py",
        "old": "    except OSError:\n        server.run(\"stdio\")\n        return 0\n",
        "new": "    except OSError:\n        raise   # mutation: the claim fallback is removed\n",
        "probe": "claim-fallback",
        "test": "test_claim_stdin_oserror_falls_back_to_server_run_stdio",
    },
}


def _overlay(tmp_path: Path, rows: dict) -> Path:
    """A ``src`` tree of symlinks, with each row's file rewritten: the real package, one edited module."""
    dst = tmp_path / "src"
    for path in sorted(SRC.rglob("*")):
        rel = path.relative_to(SRC)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    for name, row in rows.items():
        path = dst / row["file"]
        text = (SRC / row["file"]).read_text(encoding="utf-8")
        assert text.count(row["old"]) == 1, f"{name}: the row patches text that is not there exactly once"
        path.unlink()                               # the symlink, so the patched copy stays in the overlay
        path.write_text(text.replace(row["old"], row["new"]), encoding="utf-8")
    return dst


def measure(rows: dict, tmp_path: Path) -> dict[str, tuple[bool, str]]:
    """``{name: (bit, detail)}``: a row bites when its probe *passes* on the shipped src and *fails* here.

    Every probe is run once on the shipped src (a probe that fails there cannot measure anything: its fixture
    has gone inert), then once per row on that row's overlay."""
    healthy: dict[str, str] = {}
    for probe in {row["probe"] for row in rows.values()}:
        holds, seen = PROBES[probe]()
        assert holds, f"the {probe} probe fails on the shipped src ({seen}), so it cannot measure anything"
        healthy[probe] = seen
    verdicts = {}
    for name, row in rows.items():
        holds, seen = PROBES[row["probe"]](_overlay(tmp_path / name, {name: row}))
        verdicts[name] = (not holds, f"{row['test']} {'passed' if holds else 'failed'} ({seen}; "
                                    f"shipped src: {healthy[row['probe']]})")
    return verdicts


@needs_unread_pipe
def test_every_mutation_bites(tmp_path):
    missed = [f"{name}: {seen}" for name, (bit, seen) in measure(MUTATIONS, tmp_path).items() if not bit]
    assert not missed, f"{len(missed)} of {len(MUTATIONS)} rows do not bite:\n" + "\n".join(missed)


def test_the_rows_name_the_tests_they_break():
    names = {row["test"] for row in MUTATIONS.values()}
    assert names == {"test_stdio_exits_when_stdin_reaches_eof", "test_stdio_live_session_keeps_serving",
                     "test_grace_falls_back_on_invalid_and_negative_values",
                     "test_claim_stdin_oserror_falls_back_to_server_run_stdio"}
    assert all(name in globals() for name in names)
