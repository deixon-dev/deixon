"""Ask the person from a shell with a controlling terminal.

``cli.py`` refuses elicitation tools because a shell cannot reach the person —
but a shell *with a human at it* can. When the headless lookup finds nothing
and ``/dev/tty`` opens, the tool runs with :class:`TTYContext`, which implements
exactly the elicitation surface tools use (``ctx.elicit`` plus the session and
request fields provenance reads), so tools run unchanged: the same forms, the
same parsing, the same record paths, provenanced as client ``cli-tty``. Without
a controlling terminal (pipes, cron, sandboxes, agent subprocesses) tools refuse
exactly as before. Stdin is deliberately never read: it can be piped by anyone.
``Ctrl-D`` declines (as an MCP decline); ``Ctrl-C`` aborts the process with
nothing recorded.
"""

from __future__ import annotations

import io
import uuid
from types import SimpleNamespace

from ..errors import Refusal

TTY_CLIENT = "cli-tty"
TTY_PATH = "/dev/tty"


def _open_tty(path: str):
    """A text stream on a controlling terminal (binary + wrapper: macOS refuses
    text-mode ``r+`` on TTYs with "not seekable")."""
    return io.TextIOWrapper(open(path, "r+b", buffering=0), encoding="utf-8",
                            errors="replace", write_through=True)


def has_terminal(path: str = TTY_PATH) -> bool:
    """A human session exists iff a controlling terminal opens for read/write."""
    try:
        _open_tty(path).close()
    except OSError:
        return False
    return True


def _text_field(schema: type) -> str:
    """The one text field of a single-field form schema."""
    fields = getattr(schema, "model_fields", {})
    names = [n for n, f in fields.items() if f.annotation is str]
    if len(names) != 1:
        raise Refusal(f"the TTY asks single-field text forms only, "
                      f"got {getattr(schema, '__name__', schema)}")
    return names[0]


class TTYSession:
    """The session surface provenance and readiness read, pinned to this terminal."""

    can_send_request = True

    def __init__(self) -> None:
        self.client_capabilities = SimpleNamespace(elicitation={})
        self.client_params = SimpleNamespace(client_info=SimpleNamespace(name=TTY_CLIENT, version=None))


class TTYContext:
    """An MCP Context's elicitation surface, backed by a controlling terminal."""

    def __init__(self, tty=None, path: str = TTY_PATH) -> None:
        self.session = TTYSession()
        self.request_id = uuid.uuid4().hex
        self._tty = tty
        self._path = path

    async def elicit(self, message: str, schema: type):
        """Render one form, read one answer line. EOF declines; Ctrl-C aborts the process."""
        field = _text_field(schema)
        own = self._tty is None
        tty = _open_tty(self._path) if own else self._tty
        try:
            tty.write(message.rstrip() + "\n[Type your answer on one line; Ctrl-D to decline]\n> ")
            tty.flush()
            line = tty.readline()
        finally:
            if own:
                tty.close()
        if line == "":
            return SimpleNamespace(action="decline", data=None)
        return SimpleNamespace(action="accept", data=schema(**{field: line.rstrip("\n")}))
