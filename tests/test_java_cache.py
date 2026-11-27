"""A Java tree's raw facts and inputs are kept in its state folder,
keyed by its sources, the jar, the JDK, its place and the engine; any change is a miss, and the cache never raises."""

from __future__ import annotations

import gzip
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import deixon_engine.checker.process as process
import deixon_engine.index.java as J
from deixon_engine.facts.contract import dumps
from deixon_engine.index import java_cache
from deixon_engine.index.java import JAR, JavaError, extract, java_inputs

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    monkeypatch.setenv("DX_JAVA_CACHE", "1")


POOL = """package u;

public class Pool {
    private int n;

    public synchronized void put(int v) {
        n += v;
    }

    public void clear() {
        n = 0;
    }
}
"""


def _tree(root: Path) -> Path:
    (root / "src/main/java/u").mkdir(parents=True)
    (root / "pom.xml").write_text("<project><modelVersion>4.0.0</modelVersion><artifactId>u</artifactId></project>\n")
    (root / "src/main/java/u/Pool.java").write_text(POOL)
    return root


@pytest.fixture
def runs(monkeypatch):
    """Every extractor launch, counted (the JDK's ``-version`` probe is not one)."""
    seen, real = [], process.run

    def counted(cmd, **kw):
        if "-jar" in cmd:
            seen.append(cmd)
        return real(cmd, **kw)
    monkeypatch.setattr(process, "run", counted)
    return seen


@pytest.fixture
def builds(monkeypatch):
    """Every ``inputs_from_raw`` build, counted."""
    seen, real = [], J.inputs_from_raw

    def counted(raw, root):
        seen.append(root)
        return real(raw, root)
    monkeypatch.setattr(J, "inputs_from_raw", counted)
    return seen


def _entry(root: Path, name: str) -> Path:
    return root / ".deixon" / "cache" / name


def _without_timing(payload):
    """Parsed dump minus every `seconds`: each build times its own work, so byte equality flaked."""

    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k != "seconds"}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v

    return strip(json.loads(payload))


def test_a_warm_call_runs_neither_the_extractor_nor_the_build(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    cold = java_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert _entry(root, java_cache.RAW).is_file() and _entry(root, java_cache.INPUTS).is_file()
    warm = java_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert _without_timing(dumps(warm)) == _without_timing(dumps(cold))
    assert extract(root) == extract(root) and len(runs) == 1


@pytest.mark.parametrize("rel", ["src/main/java/u/Pool.java", "src/main/java/u/test/Probe.java",
                                 "src/test/java/u/PoolTest.java"])
def test_a_changed_source_is_a_miss(tmp_path, runs, builds, rel):
    root = _tree(tmp_path / "t")
    java_inputs(root)
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(POOL.replace("n = 0", "n = 1") if p.exists() else f"package u;\nclass {p.stem} {{}}\n")
    java_inputs(root)
    assert len(runs) == 2 and len(builds) == 2


def test_another_jar_or_jdk_is_another_raw_key(tmp_path):
    root = _tree(tmp_path / "t")
    a, b = tmp_path / "a.jar", tmp_path / "b.jar"
    a.write_bytes(b"one")
    b.write_bytes(b"two")
    java = process.java()
    assert java_cache.raw_key(root, a, java) != java_cache.raw_key(root, b, java)
    assert java_cache.raw_key(root, a, java) == java_cache.raw_key(root, a, java)
    other = tmp_path / "java"
    shutil.copy2(java, other)
    other.write_bytes(other.read_bytes() + b"\0")
    assert java_cache.raw_key(root, a, java) != java_cache.raw_key(root, a, str(other))


def test_a_changed_engine_rebuilds_the_inputs_from_the_kept_raw_facts(tmp_path, monkeypatch, runs, builds):
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(java_cache, "_ENGINE", engine)
    root = _tree(tmp_path / "t")
    java_inputs(root)
    (engine / "a.py").write_text("x = 2\n")
    java_inputs(root)
    assert len(runs) == 1 and len(builds) == 2


def test_a_moved_tree_reuses_its_raw_facts_and_rebuilds_its_inputs(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    java_inputs(root)
    moved = tmp_path / "moved"
    shutil.copytree(root, moved)
    inp = java_inputs(moved)
    assert len(runs) == 1 and len(builds) == 2
    assert inp.facts.root == str(moved.resolve()) and inp.index.root == moved.resolve()


@pytest.mark.parametrize("damage", ["truncate", "garbage", "other key"])
def test_a_damaged_entry_is_a_miss_and_is_rewritten(tmp_path, runs, builds, damage):
    root = _tree(tmp_path / "t")
    first = _without_timing(dumps(java_inputs(root)))
    for name in (java_cache.RAW, java_cache.INPUTS):
        p = _entry(root, name)
        data = p.read_bytes()
        p.write_bytes({"truncate": data[: len(data) // 2], "garbage": b"not gzip",
                       "other key": gzip.compress(b'{"key":"x","value":{}}')}[damage])
    assert _without_timing(dumps(java_inputs(root))) == first
    assert len(runs) == 2 and len(builds) == 2
    assert _without_timing(dumps(java_inputs(root))) == first and len(runs) == 2 and len(builds) == 2  # rewritten, read


def test_the_cache_can_be_turned_off(tmp_path, monkeypatch, runs, builds):
    monkeypatch.setenv("DX_JAVA_CACHE", "0")
    root = _tree(tmp_path / "t")
    java_inputs(root)
    java_inputs(root)
    extract(root)
    assert len(runs) == 3 and len(builds) == 2
    assert not (root / ".deixon").exists()


def test_a_tree_that_cannot_be_written_is_read_uncached(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    state = root / ".deixon"
    state.mkdir()
    state.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        a, b = java_inputs(root), java_inputs(root)
    finally:
        state.chmod(stat.S_IRWXU)
    assert _without_timing(dumps(a)) == _without_timing(dumps(b)) and len(runs) == 2 and len(builds) == 2
    assert not (state / "cache").exists()


def test_a_failed_extraction_is_not_kept(tmp_path, monkeypatch):
    root = _tree(tmp_path / "t")
    monkeypatch.setattr(process, "run", lambda cmd, **kw: process.ProcessResult(3, "", "boom", False, 0.0))
    with pytest.raises(JavaError, match=r"failed \(3\): boom"):
        java_inputs(root)
    assert not _entry(root, java_cache.RAW).exists()


def test_a_missing_jar_still_says_so(tmp_path):
    root = _tree(tmp_path / "t")
    with pytest.raises(JavaError, match="not built"):
        extract(root, jar=tmp_path / "none.jar")


CHILD = """
import sys
import deixon_engine.checker.process as process
from deixon_engine.facts.contract import dumps
from deixon_engine.index.java import java_inputs
real = process.run
def counted(cmd, **kw):
    if "-jar" in cmd:
        with open(sys.argv[2], "a") as f:
            f.write("run\\n")
    return real(cmd, **kw)
process.run = counted
sys.stdout.write(dumps(java_inputs(sys.argv[1])))
"""


def test_two_processes_on_a_cold_tree_run_the_extractor_once(tmp_path):
    root = _tree(tmp_path / "t")
    log = tmp_path / "runs.log"
    env = {**os.environ, "PYTHONPATH": str(Path(J.__file__).resolve().parents[2])}
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, str(root), str(log)], stdout=subprocess.PIPE, env=env)
             for _ in range(2)]
    outs = [p.communicate(timeout=600)[0] for p in procs]
    assert [p.returncode for p in procs] == [0, 0]
    assert outs[0] and _without_timing(outs[0]) == _without_timing(outs[1])
    assert log.read_text().count("run") == 1


def test_warm_inputs_hold_every_attribute_of_the_built_ones(tmp_path):
    """The decoded inputs are the built ones attribute by attribute, side channels included: a Java index's field
    symbols (``_members``) resolve a spec's ``@code`` tags in confirm_counterexample's lint."""
    root = _tree(tmp_path / "t")
    cold = java_inputs(root)
    warm = java_inputs(root)
    for name in ("index", "facts"):
        a, b = vars(getattr(cold, name)), vars(getattr(warm, name))
        assert set(a) == set(b), name
        assert all(a[k] == b[k] for k in a if k != "_trees"), name
    assert "u.Pool.n" in warm.index.members() and warm.index.members() == cold.index.members()


def test_an_unknown_index_extra_is_refused(tmp_path):
    from deixon_engine.facts.contract import ContractError, dump, load
    d = dump(java_inputs(_tree(tmp_path / "t")))
    d["index_extras"] = {"_trees": {}}
    with pytest.raises(ContractError, match="unknown index extra"):
        load(d)
