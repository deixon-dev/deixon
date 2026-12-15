"""A cached derivation or verdict records the engine files it depends on (the engine modules loaded when it
was stored, plus the engine's data files), and is reused while those files are unchanged. A change to engine code
the derivation never loaded no longer throws the cache away; a change to code it loaded, or to a data file, does."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from deixon_engine.guard import jit
from test_golden_jit import FIXED
from test_golden_jit_review import _repo
from test_verdict_cache import _approved, _spy

LOADED = ["guard/jit.py", "index/python.py"]


def _altered(monkeypatch, rel, to=b"# edited\n"):
    real = jit._engine_bytes
    monkeypatch.setattr(jit, "_engine_bytes", lambda r: (to if r == rel else real(r)))


def _derived_with(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(LOADED))
    want = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "a")
    return repo, want


def test_a_change_to_engine_code_the_derivation_did_not_load_keeps_the_entry(tmp_path, monkeypatch):
    repo, want = _derived_with(tmp_path, monkeypatch)
    calls = _spy(monkeypatch, "_propose")
    with monkeypatch.context() as m:
        _altered(m, "prereqs.py")
        assert jit._derive(str(repo), "HEAD", "pkg", tmp_path / "b") == want and calls == []


def test_a_change_to_loaded_code_a_data_file_or_a_missing_file_derives_again(tmp_path, monkeypatch):
    repo, want = _derived_with(tmp_path, monkeypatch)
    data = jit._data_files()
    assert any(f.startswith("platform/") for f in data) and not any(f.startswith("tools/") for f in data)
    calls = _spy(monkeypatch, "_propose")
    for rel, to in (("index/python.py", b"# edited\n"), (data[0], b"edited"), ("guard/jit.py", None)):
        with monkeypatch.context() as m:
            _altered(m, rel, to)
            n = len(calls)
            got = jit._derive(str(repo), "HEAD", "pkg", tmp_path / f"d{n}")
            assert got[:2] == want[:2], rel                    # the same slices, derived again
            assert got[2] == jit._engine_digest(LOADED) != want[2], rel   # ...by the engine that changed
            assert len(calls) == n + 1, rel
    assert jit._derive(str(repo), "HEAD", "pkg", tmp_path / "back") == want and len(calls) == 3   # hit again


def test_an_entry_written_before_r180_is_never_reused(tmp_path, monkeypatch):
    """An entry whose filename is not the digest of the engine files it records is never served. It must be
    built under the name the cache actually looks for -- the input's digest and the interpreter -- or the glob
    misses it and the test proves nothing."""
    repo = _repo(tmp_path, FIXED)
    name = jit._input_name(str(repo), "HEAD", "pkg")
    stem = jit._cache_stem(name, jit._interpreter_key())
    cache = Path(jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip()) / "deixon-guard" / "cache"
    cache.mkdir(parents=True)
    decoy = cache / f"{stem}-0123456789abcdef.json"
    decoy.write_text(json.dumps({"proposals": ["old"], "canonical": []}))
    assert list(cache.glob(f"{stem}-*.json")) == [decoy], (
        "the decoy is not under the name the cache looks for, so the test would pass by missing it")
    calls = _spy(monkeypatch, "_propose")
    props, _, _ = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "a")
    assert len(calls) == 1 and props != ["old"]                           # derived, not the old entry


def test_a_verdict_follows_the_engine_files_its_check_ran(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: ["confirm.py", "checker/tlc.py"])
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)                                 # checks and stores
    calls = _spy(monkeypatch, "property_verdict")
    for rel, cached in (("mcp/server.py", 1), ("confirm.py", 0), ("checker/tlc.py", 0)):
        with monkeypatch.context() as m:
            _altered(m, rel)
            _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
            assert st["properties_cached"] == cached, rel
    assert len(calls) == 2


def _source(path):
    """``index/__pycache__/python.cpython-314.pyc`` -> ``index/python.py``: a compiled module counts as its source."""
    if "__pycache__/" not in path:
        return path
    folder, _, name = path.rpartition("__pycache__/")
    return folder + name.split(".")[0] + ".py"


PROBE = textwrap.dedent('''
    import json, sys, tempfile, threading
    from pathlib import Path
    from deixon_engine.guard import jit
    eng = str(jit.ENGINE) + "/"
    ran, opened = set(), set()

    def audit(event, args):
        if event == "open" and isinstance(args[0], str) and args[0].startswith(eng):
            opened.add(args[0][len(eng):])
    sys.addaudithook(audit)

    def trace(frame, event, arg):
        f = frame.f_code.co_filename
        if f.startswith(eng):
            ran.add(f[len(eng):])
        return None
    sys.settrace(trace)
    threading.settrace(trace)
    with tempfile.TemporaryDirectory() as d:
        jit._canonical_at(sys.argv[1], "HEAD", "pkg", Path(d))
    sys.settrace(None)
    print(json.dumps({"ran": sorted(ran), "opened": sorted(opened), "loaded": jit._loaded_engine_files(),
                      "data": list(jit._data_files())}))
''')


def test_every_engine_file_a_derivation_runs_or_opens_is_in_its_key(tmp_path):
    repo = _repo(tmp_path, FIXED)
    src = Path(jit.ENGINE).parent
    r = subprocess.run([sys.executable, "-c", PROBE, str(repo)], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(src)}, cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.splitlines()[-1])
    loaded, data = set(out["loaded"]), set(out["data"])
    assert out["ran"] and set(out["ran"]) <= loaded, set(out["ran"]) - loaded
    stray = [f for f in out["opened"] if f not in loaded and f not in data and _source(f) not in loaded]
    assert stray == [], stray
    assert {"guard/jit.py", "index/python.py"} <= loaded
    assert not {"prereqs.py", "mcp/server.py", "refine/questions.py"} & loaded
