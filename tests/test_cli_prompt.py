"""Elicitation tools prompt on a controlling terminal.

A shell with a human at it (/dev/tty opens) runs elicitation tools with a terminal-backed
context: same forms, same record paths, client cli-tty. Without a terminal (pipes, cron,
sandboxes, agent subprocesses) they refuse exactly as before; stdin is never read.
"""

import asyncio
import io
import json
import os
import sys
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.mcp import cli as _cli
from deixon_engine.mcp.text_forms import TextAnswer
from deixon_engine.mcp.tty_prompt import TTYContext, has_terminal

ROOT = Path(__file__).resolve().parents[1]


class _Tty(io.StringIO):
    """A full-duplex stand-in: prompts go to .shown, answers come from preset lines."""

    def __init__(self, *lines):
        super().__init__()
        self._lines = list(lines)
        self.shown = ""

    def write(self, s):
        self.shown += s
        return len(s)

    def readline(self, *a):
        return self._lines.pop(0) + "\n" if self._lines else ""

    def close(self):
        pass


@pytest.fixture
def sharing_root(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "cli-prompt tests run outside a run")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("")
    (tmp_path / "app" / "c.py").write_text("import threading\n\n\nclass Counter:\n    def __init__(self):\n"
                                           "        self.n = 0\n\n    def incr(self):\n        self.n += 1\n")
    return tmp_path


def test_no_terminal_means_no_prompt():
    assert has_terminal("/nonexistent-tty-hp1") is False


def test_the_context_offers_what_provenance_reads():
    ctx = TTYContext(tty=io.StringIO("yes\n"))
    assert ctx.session.can_send_request is True
    assert ctx.session.client_capabilities.elicitation is not None
    assert ctx.session.client_params.client_info.name == "cli-tty"
    assert ctx.request_id and len(ctx.request_id) == 32


def test_a_typed_line_is_accepted_verbatim():
    ctx = TTYContext(tty=_Tty("yes, only in tests"))
    out = asyncio.run(ctx.elicit("Share it?", TextAnswer))
    assert out.action == "accept" and out.data.answer == "yes, only in tests"


def test_eof_declines_like_an_mcp_decline():
    ctx = TTYContext(tty=_Tty())
    out = asyncio.run(ctx.elicit("Share it?", TextAnswer))
    assert out.action == "decline" and out.data is None


def test_multi_field_schemas_are_refused_not_guessed():
    from pydantic import BaseModel

    from deixon_engine.mcp.tty_prompt import _text_field

    class Two(BaseModel):
        a: str
        b: str

    with pytest.raises(Refusal, match="single-field"):
        _text_field(Two)
    ctx = TTYContext(tty=_Tty("x"))
    with pytest.raises(Refusal, match="single-field"):
        asyncio.run(ctx.elicit("Pick two?", Two))


def test_tools_that_ask_are_refused_without_a_terminal(sharing_root, monkeypatch):
    monkeypatch.setattr("deixon_engine.mcp.cli.has_terminal", lambda: False)
    code, out = _cli._call(["answer_sharing_question",
                            json.dumps({"root": str(sharing_root), "question_id": "sharing:app.c.Counter"})])
    assert code == 2 and "controlling terminal" in out["refused"] and out["recorded_as_open"]


def test_a_typed_answer_records_with_cli_provenance(sharing_root, monkeypatch):
    from types import SimpleNamespace

    from deixon_engine.sharing import SharingAnswers
    monkeypatch.setattr("deixon_engine.mcp.cli.has_terminal", lambda: True)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("deixon_engine.mcp.cli.TTYContext",
                        lambda: TTYContext(tty=_Tty("yes, only in tests")))
    code, out = _cli._call(["answer_sharing_question",
                            json.dumps({"root": str(sharing_root), "question_id": "sharing:app.c.Counter"})])
    assert code == 0 and out["status"] == "answered" and out["shared"] is True, out
    rec = SharingAnswers(sharing_root).get("app.c.Counter")
    assert rec["comment"] == "only in tests" and rec["elicitation"]["client"] == "cli-tty"


def _spawn_pty(argv, stdin=None):
    """Spawn argv under a pty (controlling terminal); stdin=slave unless overridden. Returns (pid, fd)."""
    import pty

    pid, fd = pty.fork()
    if pid == 0:
        if stdin is not None:
            os.dup2(stdin, 0)
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        os.execvpe(sys.executable, argv, env)
    return pid, fd


def _read_until(fd, marker, timeout=20):
    import select
    import time

    data, end = b"", time.time() + timeout
    while marker not in data:
        if select.select([fd], [], [], max(0, end - time.time()))[0]:
            try:
                chunk = os.read(fd, 1024)
            except OSError:
                break
            if not chunk:
                break
            data += chunk
        elif time.time() >= end:
            break
    return data


def _reap(pid, fd):
    import time

    _read_until(fd, b"<eof-never>", timeout=10)          # drain: the child closes the slave on exit
    # EOF on the master comes when the child closes the terminal, which can be a moment before it exits
    # (seen on Linux CI): wait for the exit, bounded, before calling it a child that outlived EOF
    end = time.time() + 10
    done, status = os.waitpid(pid, os.WNOHANG)
    while done == 0 and time.time() < end:
        time.sleep(0.05)
        done, status = os.waitpid(pid, os.WNOHANG)
    if done == 0:
        os.kill(pid, 9)
        _, status = os.waitpid(pid, 0)
        raise AssertionError("child outlived EOF")
    os.close(fd)
    return os.waitstatus_to_exitcode(status)


def _cli_argv(sharing_root):
    return [sys.executable, "-m", "deixon_engine.mcp.cli", "answer_sharing_question",
            json.dumps({"root": str(sharing_root), "question_id": "sharing:app.c.Counter"})]


@pytest.mark.skipif(os.name != "posix", reason="needs a controlling terminal")
def test_a_real_terminal_prompts_end_to_end(sharing_root):
    """The full path: real CLI process under a pty, one typed yes, cli-tty provenance."""
    pid, fd = _spawn_pty(_cli_argv(sharing_root))
    try:
        out = _read_until(fd, b"> ")
        assert b"several threads at once" in out
        os.write(fd, b"yes\n")
        out += _read_until(fd, b"\"status\": \"answered\"")
        assert b"\"status\": \"answered\"" in out
    finally:
        code = _reap(pid, fd)
    assert code == 0, out.decode(errors="replace")[-500:]
    from deixon_engine.sharing import SharingAnswers
    rec = SharingAnswers(sharing_root).get("app.c.Counter")
    assert rec["shared"] is True and rec["elicitation"]["client"] == "cli-tty"


@pytest.mark.skipif(os.name != "posix", reason="needs a controlling terminal")
def test_piped_stdin_refuses_even_with_a_terminal(sharing_root):
    """Answers must be typed: /dev/null stdin refuses although /dev/tty opens."""
    devnull = os.open(os.devnull, os.O_RDONLY)
    pid, fd = _spawn_pty(_cli_argv(sharing_root), stdin=devnull)
    try:
        out = _read_until(fd, b"controlling terminal")
        assert b"controlling terminal" in out, out.decode(errors="replace")[-300:]
    finally:
        code = _reap(pid, fd)
        os.close(devnull)
    assert code == 2


@pytest.mark.skipif(os.name != "posix", reason="needs controlling terminals")
def test_the_answer_comes_from_the_terminal_never_stdin(sharing_root):
    """Two ptys: stdin is a live tty saying "no", the terminal says "yes".
    Reading stdin instead of the terminal records the wrong answer."""
    import pty

    yan_master, yan_slave = pty.openpty()
    pid, fd = pty.fork()
    if pid == 0:
        os.dup2(yan_slave, 0)                                      # stdin: a live tty
        os.close(yan_master)
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        os.execvpe(sys.executable, _cli_argv(sharing_root), env)
    os.close(yan_slave)
    try:
        out = _read_until(fd, b"> ")
        os.write(yan_master, b"no\n")                              # stdin decoy
        os.write(fd, b"yes\n")                                     # the terminal answer
        out += _read_until(fd, b"\"status\": \"answered\"")
        assert b"\"status\": \"answered\"" in out
    finally:
        code = _reap(pid, fd)
        os.close(yan_master)
    assert code == 0, out.decode(errors="replace")[-500:]
    from deixon_engine.sharing import SharingAnswers
    rec = SharingAnswers(sharing_root).get("app.c.Counter")
    assert rec["shared"] is True and rec["elicitation"]["client"] == "cli-tty"
