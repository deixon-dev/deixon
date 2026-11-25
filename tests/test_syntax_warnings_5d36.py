"""Compiling the code under study prints no warnings into the CLI's output.

A project's non-raw ``"\\."`` strings made ``propose_slices`` print 157 ``SyntaxWarning: invalid escape sequence``
lines to stderr (its files and their old versions from history); agents that read ``2>&1`` got
unparseable JSON. The fixture is a git repository whose current and earlier versions both hold such a string.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import deixon_engine

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(deixon_engine.__file__).resolve().parents[1]       # the engine under test (pytest's pythonpath)

CODE = '''import re
import threading

PATTERN = "a\\.b"


class Cache:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = {{}}

    def put(self, k, v):
        if re.match("x\\.y", k):
            self.items[k] = v{extra}

    def drop(self, k):
        self.items.pop(k, None)
'''


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


def _repo(root: Path) -> None:
    (root / "cache").mkdir()
    (root / "cache" / "__init__.py").write_text("")
    _git(root, "init", "-q")
    for extra in ("", "\n        return v"):
        (root / "cache" / "store.py").write_text(CODE.format(extra=extra))
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "fix: race in put" if extra else "first")


def test_the_fixture_does_raise_syntax_warnings():
    import warnings
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        compile(CODE.format(extra=""), "store.py", "exec")
    assert any(issubclass(x.category, SyntaxWarning) for x in w)


def test_cli_output_with_stderr_merged_is_json(tmp_path):
    _repo(tmp_path)
    for tool in ("propose_slices", "census_report"):
        r = subprocess.run([sys.executable, "-m", "deixon_engine.mcp.cli", tool, json.dumps({"root": str(tmp_path)})],
                           cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300,
                           env={**os.environ, "PYTHONPATH": os.pathsep.join([str(SRC), str(ROOT / "shims" / "python")])})
        assert "SyntaxWarning" not in r.stdout, (tool, r.stdout[:2000])
        assert r.returncode == 0, (tool, r.stdout[-2000:])
        assert isinstance(json.loads(r.stdout), dict), tool


def test_the_index_parses_quietly_without_the_cli(tmp_path):
    import warnings
    from deixon_engine.index.python import build_index
    (tmp_path / "store.py").write_text(CODE.format(extra=""))
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        idx = build_index(tmp_path)
        idx.members()
        idx.source_ast("store.py")
    assert "store.Cache.put" in idx.symbols
    assert not [x for x in w if issubclass(x.category, SyntaxWarning)]
