"""Call the MCP server's tools from a shell, for agents that have no MCP connection.

    python3 -m deixon_engine.mcp.cli <tool> '<json arguments>'
    python3 -m deixon_engine.mcp.cli --list
    python3 -m deixon_engine.mcp.cli <tool> --help

``--list`` names every tool with the first line of its description and, below it, its parameters; ``<tool> --help``
(or ``-h``) prints the tool's parameters (name, type, default) and its whole description. When the
prerequisites fail (no Java), ``--list`` still names every tool, marking the unavailable ones with the
reason, and the always-available tools still run.

The same functions the server exposes, with the same gates. Tools that ask the person
(elicitation) are refused here when no human can answer: their answers must never
come from an agent. The question such a tool would have asked is recorded as open
at the refusal (``server.record_refused_elicitation``), so ``open_questions`` lists it.
Two exceptions return an answer instead of refusing (``server.headless_answer``): the person's
headless answers file ``.deixon/answers.yaml`` answers the question (recorded, labelled
"answered by <client>"), or the answer is already stored (an evidence policy already chosen is
never asked again). A third path asks: with a controlling terminal (a human session),
the tool runs with a terminal-backed context (``tty_prompt.TTYContext``) that shows the same
form and reads one answer line, recorded with client ``cli-tty``. Pipes, cron, sandboxes and
agent subprocesses have no terminal and refuse exactly as before; stdin is never read.

Stdout carries the JSON result and nothing else. While a tool runs, anything printed - by the
engine, a harness or the code under test (its logging included, and writes to file descriptor 1
from C code or a child process) - goes to stderr, and the root logger's handler writes to stderr.
Warnings from compiling the code under study (``SyntaxWarning``) are not printed at all.
A tool that leaves threads behind which would block interpreter exit (the code's own deadlocked
threads) does not keep the process alive once the JSON is out.
"""

from __future__ import annotations

import contextlib
import inspect
import json
import logging
import os
import sys
import warnings

from ..errors import Refusal
from .server import ALWAYS_AVAILABLE_TOOLS, build_server
from .tty_prompt import TTYContext, has_terminal


#: tools that ask the person only in some cases and handle a missing client themselves
ASKS_ONLY_SOMETIMES = {"withdraw_finding", "set_scan_policy", "golden_approve", "accept_intent_item"}   # golden_approve asks only to drop; set_scan_policy only for weaker settings


@contextlib.contextmanager
def _stdout_to_stderr():
    """Send everything written to stdout - ``sys.stdout`` and file descriptor 1 - to stderr, and
    give the root logger a stderr handler when it has none."""
    sys.stdout.flush()
    try:
        fd, err = sys.stdout.fileno(), sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):   # a replaced stream (a test's capture) has no descriptor
        fd = err = None
    saved = os.dup(fd) if fd is not None else None
    if saved is not None:
        os.dup2(err, fd)
    root = logging.getLogger()
    handler = None
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
        root.addHandler(handler)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        sys.stderr.flush()
        if handler is not None:
            root.removeHandler(handler)
        if saved is not None:
            os.dup2(saved, fd)
            os.close(saved)


_HELP = ("-h", "--help")


def _params(fn) -> list[tuple[str, str, str | None]]:
    """(name, type, default or None when required) per parameter a caller passes (not the MCP context)."""
    out = []
    for p in inspect.signature(fn).parameters.values():
        if p.name == "ctx" or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        ann = p.annotation
        typ = "any" if ann is p.empty else ann if isinstance(ann, str) else getattr(ann, "__name__", None) or str(ann)
        typ = str(typ).replace("typing.", "")
        out.append((p.name, typ, None if p.default is p.empty else repr(p.default)))
    return out


def _signature_line(name: str, fn) -> str:
    return f"{name}(" + ", ".join(n if d is None else f"{n}={d}" for n, _, d in _params(fn)) + ")"


def tool_help(name: str, tool) -> str:
    """A tool's parameters (name, type, required or its default) and its whole description."""
    fn = tool.fn
    lines = [_signature_line(name, fn), "", "parameters:"]
    params = _params(fn)
    width = max((len(n) for n, _, _ in params), default=0)
    lines += [f"  {n.ljust(width)}  {t}  " + ("(required)" if d is None else f"(default {d})") for n, t, d in params] \
        or ["  (none)"]
    if inspect.iscoroutinefunction(fn) or "ctx" in inspect.signature(fn).parameters:
        lines += ["", "asks the person: prompts on a controlling terminal (/dev/tty), else refused from this shell "
                     "(the question is recorded as open)"]
    doc = inspect.cleandoc(tool.description or fn.__doc__ or "")
    if doc:
        lines += ["", doc]
    lines += ["", f"call: python3 -m deixon_engine.mcp.cli {name} '<json object of the parameters>'"]
    return "\n".join(lines)


def _list(tools, full=None, problems=()) -> str:
    """``--list`` text: every tool with its description's first line and signature. When the prerequisites
    fail, every tool is still listed: the unavailable ones are marked, with the reason up front."""
    if full is None:
        full = tools
    lines = []
    if problems:
        lines.append(f"checking tools unavailable: {'; '.join(problems)} "
                     f"(always-available tools still run: {', '.join(sorted(ALWAYS_AVAILABLE_TOOLS))})")
    for name, t in sorted(full.items()):
        first = (t.description or "").strip().splitlines()[0] if (t.description or "").strip() else ""
        lines.append(f"{name}: {first}" + (" [unavailable]" if name not in tools else ""))
        lines.append(f"    {_signature_line(name, t.fn)}")
    return "\n".join(lines)


def _call(argv: list[str]) -> tuple[int, object]:
    """(exit code, the result to print as JSON); for ``--list`` and ``--help``, the text as a string."""
    tools = build_server()._tool_manager._tools
    if not argv or argv[0] in _HELP + ("--list",):
        problems = tools["prerequisites"].fn().get("problems") or []
        if not problems:
            return 0, _list(tools)
        return 0, _list(tools, build_server(prerequisite_problems=[])._tool_manager._tools, problems)
    name = argv[0]
    if name not in tools:
        full = build_server(prerequisite_problems=[])._tool_manager._tools
        if name in full:
            if any(a in _HELP for a in argv[1:]):
                return 0, tool_help(name, full[name])
            problems = tools["prerequisites"].fn().get("problems") or []
            return 2, {"error": f"{name} is unavailable: {'; '.join(problems)} "
                                f"(always-available tools still run: {', '.join(sorted(ALWAYS_AVAILABLE_TOOLS))})"}
        return 2, {"error": f"no tool named {name!r}; --list shows them"}
    if any(a in _HELP for a in argv[1:]):
        return 0, tool_help(name, tools[name])
    try:
        args = json.loads(argv[1]) if len(argv) > 1 else {}
    except json.JSONDecodeError as exc:
        return 2, {"error": f"the arguments must be one JSON object ({exc}); "
                            f"'{name} --help' lists the parameters"}
    if not isinstance(args, dict):
        return 2, {"error": f"the arguments must be one JSON object, got {type(args).__name__}; "
                            f"'{name} --help' lists the parameters"}
    fn = tools[name].fn
    if inspect.iscoroutinefunction(fn) or "ctx" in inspect.signature(fn).parameters:
        # the person's headless answers file (``.deixon/answers.yaml``) answers it, or it is already answered:
        # the recorded answer, labelled with who gave it, instead of a refusal
        from .server import headless_answer
        answered = headless_answer(name, args, elicitable=False)
        if answered is not None:
            return 0, answered
        # a controlling terminal means a human session: run the tool with a terminal-backed context
        # (same forms, same record paths, client cli-tty). Without one, refuse exactly as before.
        import asyncio
        # prompt only with a controlling terminal AND terminal stdin (piped stdin refuses: answers
        # must be typed, never piped). Both must hold; either missing refuses exactly as before.
        ctx = TTYContext() if has_terminal() and sys.stdin.isatty() else None
        if ctx is None and name not in ASKS_ONLY_SOMETIMES:
            reason = (f"{name} asks the person by MCP elicitation; it cannot run from a shell without "
                      f"a controlling terminal")
            # the question stays open (open_questions lists it), recorded at the refusal
            from .server import record_refused_elicitation
            recorded = record_refused_elicitation(name, args, reason)
            return 2, {"refused": reason, **({"recorded_as_open": recorded} if recorded else {})}
        # withdraw_finding asks only for a protected finding, and with no client it keeps that finding and
        # records the question itself; an unprotected one is withdrawn as before
        try:
            out = asyncio.run(fn(**args, ctx=ctx))
        except TypeError as exc:
            return 2, {"error": f"{name}: {exc}"}
        except Refusal as exc:
            return 2, {"refused": f"{type(exc).__name__}: {exc}"}
        return (2 if isinstance(out, dict) and out.get("refused") else 0), out
    try:
        inspect.signature(fn).bind(**args)
    except TypeError as exc:
        return 2, {"error": f"{name}: {exc}", "parameters": [
            {"name": n, "type": t, **({"default": d} if d is not None else {"required": True})}
            for n, t, d in _params(fn)]}
    from .. import progress
    token = progress.current_sink.set(progress.Sink(stderr=True))
    try:
        return 0, fn(**args)
    finally:
        progress.current_sink.reset(token)


def main(argv: list[str]) -> int:
    # compiling the code under study (its files, and their old versions read from history) raises
    # ``SyntaxWarning: invalid escape sequence`` for its non-raw strings: about that code, not this run, and a
    # reader of ``2>&1`` can lose the JSON under hundreds of them. Every parse site, not only
    # the index's (``index.python.quiet_compile``), is covered for a shell caller.
    warnings.filterwarnings("ignore", category=SyntaxWarning)
    from .. import memguard
    watch = memguard.start(out=sys.stdout)  # refuse above DX_MEM_LIMIT_MB instead of growing
    if watch is None and memguard.limit_mb() > 0:
        # a guard that never started must be said aloud, never silent (an unguarded process can grow to tens of GB)
        print("deixon cli: memory watchdog did not start; running unguarded", file=sys.stderr)
    out = sys.stdout
    with _stdout_to_stderr():
        try:
            code, result = _call(argv)
        except KeyboardInterrupt:
            # the person aborted a terminal prompt: nothing recorded, exit like SIGINT
            print("deixon cli: cancelled; nothing was recorded", file=sys.stderr)
            return 130
        except memguard.MemoryLimitExceeded as exc:
            code, result = 2, memguard.refusal(exc.peak, exc.limit, kind=getattr(exc, "kind", "MemoryLimit"),
                                               reason=getattr(exc, "reason", None))
        text = result if isinstance(result, str) else json.dumps(result, indent=1, default=str)
    try:
        print(text, file=out)
        out.flush()
    except BrokenPipeError:
        # the reader stopped early (``| head``): the tool ran and what it wrote stands, so this is not a
        # failure (otherwise generate_skeleton could exit 1 after writing its file). Later flushes go nowhere.
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, out.fileno())
            os.close(null)
        except (AttributeError, OSError, ValueError):
            pass
    return code


def _blocking_threads() -> list[str]:
    """Threads interpreter exit would wait for: non-daemon threads, and executor workers."""
    import threading
    cf = sys.modules.get("concurrent.futures.thread")
    pool = set(getattr(cf, "_threads_queues", {}).keys()) if cf is not None else set()
    return sorted(t.name for t in threading.enumerate()
                  if t is not threading.main_thread() and t.is_alive() and (not t.daemon or t in pool))


if __name__ == "__main__":
    code = main(sys.argv[1:])
    left = _blocking_threads()
    if left:
        # the JSON is out; threads the tool's code left blocked must not keep the process alive
        print(f"deixon cli: leaving without waiting for threads {', '.join(left)}", file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    sys.exit(code)
