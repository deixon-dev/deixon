"""The shell CLI's stdout is the JSON result alone, and the CLI exits after it.

The code under test's logging WARNING lines reached stdout before the JSON, and a tool
whose code left its own threads deadlocked kept the CLI from exiting, losing the block-buffered JSON. A
synthetic tool stands in for the code: it logs, prints, writes to file descriptor 1, and leaves a non-daemon
thread and an executor worker blocked for good.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DRIVER = textwrap.dedent('''
    import logging, os, sys, threading
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    import deixon_engine.mcp.cli as cli
    import deixon_engine.mcp.server as server

    def noisy(x: int = 1) -> dict:
        logging.getLogger("pika.adapters").warning("Socket closed when connection was open")
        print("a print from the code under test")
        os.write(1, b"a raw write to descriptor 1\\n")
        logging.basicConfig(stream=sys.stdout)            # code that points logging at stdout
        logging.getLogger("late").error("after basicConfig")
        if {block}:
            lock = threading.Lock()
            lock.acquire()
            threading.Thread(target=lock.acquire, name="code-loop", daemon=False).start()
            ThreadPoolExecutor(1, thread_name_prefix="code-pool").submit(lock.acquire)
        return {{"x": x, "ok": True}}

    tool = SimpleNamespace(fn=noisy, description="noisy tool")
    server.build_server = lambda: SimpleNamespace(_tool_manager=SimpleNamespace(_tools={{"noisy": tool}}))
    sys.argv = ["cli", "noisy", '{{"x": 7}}']
    exec(compile(open(cli.__file__).read(), cli.__file__, "exec"), {{**vars(cli), "__name__": "__main__"}})
''')


def _drive(block: bool):
    return subprocess.run([sys.executable, "-c", DRIVER.format(block=block)], cwd=ROOT, capture_output=True,
                          text=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, timeout=60)


def test_stdout_is_only_the_json_and_the_code_output_goes_to_stderr():
    r = _drive(False)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"x": 7, "ok": True}
    for line in ("Socket closed when connection was open", "a print from the code under test",
                 "a raw write to descriptor 1", "after basicConfig"):
        assert line in r.stderr and line not in r.stdout


def test_the_cli_exits_after_the_json_when_the_code_leaves_blocked_threads():
    r = _drive(True)                       # without the fix the process never exits: the timeout fires
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"x": 7, "ok": True}
    assert "leaving without waiting for threads code-loop, code-pool_0" in r.stderr


def test_main_returns_the_json_to_a_captured_stdout(capsys, monkeypatch):
    from types import SimpleNamespace

    import deixon_engine.mcp.cli as cli

    def tool():
        print("noise")
        return {"ok": 1}
    monkeypatch.setattr(cli, "build_server", lambda: SimpleNamespace(
        _tool_manager=SimpleNamespace(_tools={"t": SimpleNamespace(fn=tool, description="t")})))
    assert cli.main(["t"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == {"ok": 1} and "noise" in out.err
