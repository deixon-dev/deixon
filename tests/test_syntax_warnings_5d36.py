"""Compiling the code under study prints no warnings into the CLI's output.

A project's non-raw ``"\\."`` strings made ``propose_slices`` print 157 ``SyntaxWarning: invalid escape sequence``
lines to stderr (its files and their old versions from history); agents that read ``2>&1`` got
unparseable JSON. The fixture is a git repository whose current and earlier versions both hold such a string.
"""
import os
import subprocess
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


def test_headless_results_arrive_clean_despite_syntax_warnings(tmp_path):
    from deixon_engine.mcp.headless import call_tool
    from deixon_engine.refine.begin import note_stateless
    _repo(tmp_path)
    note_stateless(str(tmp_path), "warning tests run outside a run")
    for tool in ("propose_slices", "census_report"):
        out = call_tool(tool, {"root": str(tmp_path)})
        assert isinstance(out, dict) and "refused" not in out, tool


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
