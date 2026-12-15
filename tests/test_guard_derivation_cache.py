"""The package-changed guard run is cut without changing a byte of its result. Source segments
split each file once; a derivation computes concurrency facts once; a revision already derived by the
same engine is reused from the cache."""

import ast
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

from deixon_engine.guard import jit
from deixon_engine.index.python import source_segment
from test_golden_jit import FIXED, _commit
from test_golden_jit_review import _repo

ENGINE = Path(jit.__file__).resolve().parents[1]


def _change(repo, rel, text, msg="change"):
    (repo / rel).write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, msg)


def _spy(monkeypatch, obj, name):
    calls, real = [], getattr(obj, name)

    def spy(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(obj, name, spy)
    return calls


@pytest.mark.parametrize("source", [
    "x = 1\ny = (1,\n     2)\n",
    "x = 1\r\ny = [1,\r\n     2]\r\n",                     # CRLF
    "x = 1\ry = {1:\r 2}\r",                                # lone CR
    "s = 'héllo wörld'; t = ('ünï',\n     'cödé')\n",       # non-ASCII: columns are byte offsets
    "x = 1\n\fy = (2,\n 3)\n",                              # form feed is not a line break
    "def f(a,\n      b):\n    return '''multi\nline'''\n",
])
def test_source_segment_is_exactly_ast_get_source_segment(source):
    for node in ast.walk(ast.parse(source)):
        assert source_segment(source, node) == ast.get_source_segment(source, node), ast.dump(node)


def test_source_segment_matches_ast_across_the_engine():
    # ast's reference re-splits the file per call (the cost this removes), so a big file is sampled
    files = sorted(ENGINE.rglob("*.py"))
    assert len(files) > 50
    checked = 0
    for f in files:
        src = f.read_text()
        nodes = list(ast.walk(ast.parse(src)))
        step = 1 if src.count("\n") < 600 else 50
        for node in nodes[::step]:
            assert source_segment(src, node) == ast.get_source_segment(src, node), (f, ast.dump(node)[:80])
            checked += 1
    assert checked > 50_000


def test_one_derivation_computes_concurrency_facts_once(tmp_path, monkeypatch):
    import deixon_engine.index.concurrency as C
    import deixon_engine.survey.census as K
    repo = _repo(tmp_path, FIXED)
    real = C.concurrency_facts
    calls = []

    def counted(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(C, "concurrency_facts", counted)
    monkeypatch.setattr(K, "concurrency_facts", counted)
    jit._propose(repo / "pkg")
    assert len(calls) == 1


def test_a_revision_already_derived_is_reused_and_gives_the_same_result(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)             # derives HEAD and caches it
    _change(repo, "pkg/c.py", textwrap.dedent(FIXED) + "\n# a comment\n")
    calls = _spy(monkeypatch, jit, "_propose")
    first = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1                                   # the base came from approve's derivation
    again = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1                                   # both revisions cached now
    fresh = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, cache=False)
    assert first == again == fresh


def test_a_different_engine_never_reuses_a_cached_derivation(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    jit._derive(str(repo), "HEAD", "pkg", tmp_path / "a")
    calls = _spy(monkeypatch, jit, "_propose")
    jit._derive(str(repo), "HEAD", "pkg", tmp_path / "b")
    assert calls == []                                       # same engine: hit
    monkeypatch.setattr(jit, "_engine_digest", lambda files, shims=None: "another-engine")
    jit._derive(str(repo), "HEAD", "pkg", tmp_path / "c")
    assert len(calls) == 1                                   # another engine: derived again


def test_a_damaged_cache_entry_is_derived_again(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    want = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "a")
    [entry] = (Path(jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip())
               / "deixon-guard" / "cache").glob("*.json")
    entry.write_text("{not json")
    calls = _spy(monkeypatch, jit, "_propose")
    assert jit._derive(str(repo), "HEAD", "pkg", tmp_path / "b") == want and len(calls) == 1
    json.loads(entry.read_text())                            # and the entry is whole again


def test_the_cache_keeps_only_the_most_recent_derivations(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    monkeypatch.setattr(jit, "CACHE_KEEP", 2)
    for i in range(3):
        _change(repo, "pkg/c.py", textwrap.dedent(FIXED) + f"\n# {i}\n")
        jit._derive(str(repo), "HEAD", "pkg", tmp_path / f"t{i}")
    cache = Path(jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip()) / "deixon-guard" / "cache"
    assert len(list(cache.glob("*.json"))) == 2 and not list(cache.glob("*.part"))
