"""The stdio serve loop, and what ends it: EOF on stdin.

The loop itself is the SDK's — ``mcp.server.stdio.stdio_server`` pairs the streams, and the low-level
server runs the era routing, the context-carrying channels and the handlers over them. What the SDK does
not promise is that reading EOF gets the *process* out:

* its stdin reader sees EOF and closes the read side, and its reply writer may already be parked in
  ``write(2)`` — the peer that read our replies is gone and the pipe is full. That thread is awaited by
  the transport's task group, so the loop has noticed the EOF and still never returns: the process
  outlives its launcher, holding its run dirs, until somebody kills it; and
* fd 0 is the server's own to watch only until the transport claims it: the SDK reads a private
  duplicate and points fd 0 at the null device, so a watcher placed after it reads /dev/null for ever.

So this module owns the two ends of that: it claims stdin the way the SDK does (a private descriptor
serves the wire, fd 0 goes to the null device, children included), hands the transport a stdin of its own
that records the EOF, and supervises the exit. **EOF is the mechanism**: when it arrives the loop is given
``EOF_GRACE_S`` to return by itself — the ordinary path, exit code 0 with nothing forced — and after that
the process leaves with code 0 anyway, because a teardown that cannot join its parked writer would
otherwise never finish. Nothing here counts idleness: an open stdin with a valid session keeps serving
indefinitely (``tests/test_mcp_stdio_exit.py`` proves both halves).

A parent-death watch (kqueue/inotify) would be a platform extra: it is not this module's mechanism, and
the exit below must work where no such watch exists.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import threading

import anyio
from mcp.server.stdio import stdio_server

#: How long the loop is given to return by itself once stdin reached EOF, before the process leaves anyway.
#: A teardown waits on its reply writer's thread, which a full pipe parks indefinitely; a normal return takes
#: milliseconds. Read from the environment so a person can grant a slow in-flight call more time to finish.
EOF_GRACE_S = 0.5


def _grace() -> float:
    raw = os.environ.get("DX_STDIO_EOF_GRACE_S", "")
    try:
        value = float(raw)
    except ValueError:
        return EOF_GRACE_S
    return value if value >= 0 else EOF_GRACE_S


class WireText(io.TextIOWrapper):
    """UTF-8 text over the wire's private descriptor, where a read returning nothing is the EOF.

    ``close`` detaches instead of closing the descriptor: a reader thread can still be blocked on it when
    the process leaves, and a closed-and-recycled descriptor number is what it would then read.
    """

    def __init__(self, buffer, eof: threading.Event, **kwargs) -> None:
        super().__init__(buffer, **kwargs)
        self._eof = eof

    def readline(self, size: int = -1) -> str:
        line = super().readline(size)
        if not line:
            self._eof.set()
        return line

    def close(self) -> None:
        with contextlib.suppress(ValueError):
            self.detach()


def _devnull() -> int:
    return os.open(os.devnull, os.O_RDONLY)


def _claim_stdin() -> int:
    """Serve the wire from a private descriptor and point fd 0 at the null device: the SDK's own rule.

    Children read EOF instead of our protocol, and a stray read from this process cannot eat a frame.
    Returns the private descriptor, or raises OSError when there is no descriptor to claim (a caller that
    replaced fd 0 with an object of its own); ``serve`` then leaves the transport to the SDK.
    """
    private = os.dup(0)                     # PEP 446: not inheritable, so no child can hold the wire
    diversion = _devnull()
    try:
        os.dup2(diversion, 0)
    except OSError:
        os.close(private)
        raise
    finally:
        os.close(diversion)
    _rebind(0)
    return private


def _restore_stdin(private: int) -> None:
    with contextlib.suppress(OSError):
        os.dup2(private, 0)
        _rebind(0)


def _rebind(fd: int) -> None:
    """Windows keeps a separate CRT handle per standard descriptor, which dup2 does not move."""
    if sys.platform == "win32":                  # pragma: no cover - POSIX is where the servers run
        with contextlib.suppress(OSError, ImportError):
            from mcp.os.win32.utilities import rebind_std_handle_to_fd
            rebind_std_handle_to_fd(fd)


def _leave_after_eof(eof: threading.Event, done: threading.Event, grace: float) -> None:
    """EOF's one job: give the loop ``grace`` to return by itself, then leave the process with code 0.

    The forced half is not a second mechanism — an EOF that returns the loop needs nothing from here. It
    is what a reply half written to a pipe nobody reads makes necessary: the transport's writer thread is
    parked in ``write(2)``, its task group will not cancel while it awaits that thread, and no cleanup on
    this side can join it. Leaving is the only exit that is bounded, and code 0 is the exit EOF means: the
    peer closed the conversation, nothing failed. A run a call still held goes with the process — it is a
    run whose owner died, which the next start's reap closes by the pool's own rules.
    """
    eof.wait()
    if done.wait(grace):
        return                                    # the loop returned by itself: an ordinary exit
    with contextlib.suppress(Exception):
        sys.stderr.write(f"deixon: stdin reached EOF; the serve loop did not return in {grace:g}s (a reply "
                         "writer is parked on a pipe nobody reads): exiting 0\n")
        sys.stderr.flush()
    os._exit(0)


async def _serve(server, stdin) -> None:
    """The SDK's stdio body (``MCPServer.run_stdio_async``), with deixon's stdin handed to the transport.

    Only the read side is ours; the pairing, the streams that carry the sender's context, the era routing
    and the handlers are the SDK's, so the server behaves exactly as ``run("stdio")`` made it behave. The
    one private attribute is the low-level server ``run_stdio_async`` itself drives.
    """
    async with stdio_server(stdin=stdin) as (read_stream, write_stream):
        lowlevel = server._lowlevel_server
        await lowlevel.run(read_stream, write_stream, lowlevel.create_initialization_options())


def serve(server) -> int:
    """Serve ``server`` over this process's stdin and stdout until stdin reaches EOF; the exit code.

    Without a descriptor to claim (no real fd 0) the transport is the SDK's, exactly as ``run("stdio")``:
    nothing can watch an EOF there, and pretending otherwise would be the worse of the two.
    """
    eof, done = threading.Event(), threading.Event()
    try:
        private = _claim_stdin()
    except OSError:
        server.run("stdio")
        return 0
    grace = _grace()
    threading.Thread(target=_leave_after_eof, args=(eof, done, grace),
                     name="deixon-stdio-eof", daemon=True).start()
    try:
        stdin = anyio.wrap_file(WireText(os.fdopen(private, "rb", closefd=False), eof,
                                         encoding="utf-8", errors="replace"))
        anyio.run(_serve, server, stdin)
    finally:
        done.set()
        _restore_stdin(private)                 # fd 0 carries the wire again; the private descriptor is
    return 0                                    # never closed, because a reader thread may still be on it
