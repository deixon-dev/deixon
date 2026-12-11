"""The stdio serve loop ends on EOF, and only on EOF.

Two claims, one test each, over real subprocesses (``python -m deixon_engine.mcp``):

* ``test_stdio_exits_when_stdin_reaches_eof`` — the launcher's death, as a process: an ``initialize``
  exchange happened, the 100 KB reply to ``tools/list`` sits in a stdout pipe nobody reads any more, and
  closing the server's stdin must end it with code 0 inside ``EXIT_WITHIN_S``. Without the EOF exit the
  process outlives its client indefinitely: the transport's reply writer is parked in ``write(2)`` and the
  loop's teardown waits for that thread (with the launcher gone, the pipe never empties and nothing can
  join it), so the loop notices the EOF and still never returns.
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
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")

#: How long an EOF takes to become this process's exit. The EOF grace is 0.5 s; the rest is spawn and teardown.
EXIT_WITHIN_S = 8.0
#: Silence a live session must survive: longer than the EOF grace, so a timer armed at startup (rather than
#: at the EOF) shows up here as a dead server.
IDLE_S = 3.0
#: The server writes this reply in one go: 64 KiB is a pipe's buffer, so its writer parks mid-reply.
BIG_REPLY_MS = "tools/list"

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


# -- the two probes: (holds, what was seen) -----------------------------------------------------------

def orphan_exit(src: Path = SRC) -> tuple[bool, str]:
    """The launcher died mid-reply: stdin closed, a 100 KB reply parked, the process must leave 0."""
    read_end, write_end = os.pipe()
    child = _spawn(write_end, src)
    os.close(write_end)
    try:
        _send(child, INITIALIZE)
        _send(child, INITIALIZED)
        _send(child, BIG_REPLY)                    # its reply (100 KB > 64 KiB) cannot be written whole
        time.sleep(1.5)                            # ... so the writer is parked in write(2) by now
        _close(child)
        exited, code, took = _wait(child, EXIT_WITHIN_S)
        seen = f"code={code} after {took:.1f}s" if exited else f"still alive {EXIT_WITHIN_S:g}s after EOF"
        return exited and code == 0, seen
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


# -- the tests -----------------------------------------------------------------------------------------

def test_stdio_exits_when_stdin_reaches_eof():
    ok, seen = orphan_exit()
    assert ok, f"the server outlived its stdin's EOF: {seen}"


def test_stdio_live_session_keeps_serving():
    ok, seen = live_session_keeps_serving()
    assert ok, f"a live session was ended early: {seen}"


# -- break-verification: every row applied to a symlinked copy of src, and probed ------------------------

PROBES = {"orphan": orphan_exit, "live": live_session_keeps_serving}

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


def test_every_mutation_bites(tmp_path):
    missed = [f"{name}: {seen}" for name, (bit, seen) in measure(MUTATIONS, tmp_path).items() if not bit]
    assert not missed, f"{len(missed)} of {len(MUTATIONS)} rows do not bite:\n" + "\n".join(missed)


def test_the_rows_name_the_tests_they_break():
    names = {row["test"] for row in MUTATIONS.values()}
    assert names == {"test_stdio_exits_when_stdin_reaches_eof", "test_stdio_live_session_keeps_serving"}
    assert all(name in globals() for name in names)
