"""The extractor's JVM heap and the machine-wide heavy slots."""

from __future__ import annotations

import threading
import time

import deixon_engine.checker.process as process
import deixon_engine.index.java as J
from deixon_engine.index import java_cache


def test_heap_parsing(monkeypatch):
    monkeypatch.delenv("DX_JAVA_HEAP_MB", raising=False)
    assert J.heap_mb() == 4096
    monkeypatch.setenv("DX_JAVA_HEAP_MB", "1024")
    assert J.heap_mb() == 1024
    monkeypatch.setenv("DX_JAVA_HEAP_MB", "0")
    assert J.heap_mb() == 0
    for bad in ("", "  ", "four", "-5"):
        monkeypatch.setenv("DX_JAVA_HEAP_MB", bad)
        assert J.heap_mb() == 4096, bad


def test_the_extractor_command_carries_the_heap(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(process, "run", lambda cmd, **kw: seen.append(cmd) or process.ProcessResult(
        0, '{"dxfacts_raw": 1, "language": "java", "files": [], "classes": [], "functions": [], "starts": [], '
        '"imports": []}', "", False, 0.0))
    monkeypatch.setattr(java_cache, "read", lambda *a: None)
    monkeypatch.setattr(java_cache, "write", lambda *a: None)
    root = tmp_path / "t"
    root.mkdir()
    jar = tmp_path / "x.jar"
    jar.write_bytes(b"x")
    monkeypatch.delenv("DX_JAVA_HEAP_MB", raising=False)
    J._raw(root, jar, 10, "/bin/java", "k")
    assert seen[-1][1] == "-Xmx4096m" and seen[-1][2] == "-jar"
    monkeypatch.setenv("DX_JAVA_HEAP_MB", "1024")
    J._raw(root, jar, 10, "/bin/java", "k")
    assert seen[-1][1] == "-Xmx1024m"
    monkeypatch.setenv("DX_JAVA_HEAP_MB", "0")
    J._raw(root, jar, 10, "/bin/java", "k")
    assert seen[-1][1] == "-jar"
    monkeypatch.setenv("DX_JAVA_HEAP_MB", "four")
    J._raw(root, jar, 10, "/bin/java", "k")
    assert seen[-1][1] == "-Xmx4096m"


def test_heavy_slot_parsing(monkeypatch):
    monkeypatch.delenv("DX_HEAVY_SLOTS", raising=False)
    assert java_cache.heavy_slots() == 2
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    assert java_cache.heavy_slots() == 1
    monkeypatch.setenv("DX_HEAVY_SLOTS", "0")
    assert java_cache.heavy_slots() == 0
    for bad in ("", "  ", "two", "-3"):
        monkeypatch.setenv("DX_HEAVY_SLOTS", bad)
        assert java_cache.heavy_slots() == 2, bad


def test_one_slot_serializes_two_threads(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    inside, peak = 0, 0
    lock = threading.Lock()

    def hold():
        nonlocal inside, peak
        with java_cache.heavy_slot():
            with lock:
                inside += 1
                peak = max(peak, inside)
            time.sleep(0.2)
            with lock:
                inside -= 1
    ts = [threading.Thread(target=hold) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(timeout=10) for t in ts]
    assert peak == 1 and (tmp_path / "deixon-heavy" / "slot-0.lock").is_file()


def test_two_slots_run_together_and_zero_disables(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "2")
    entered = threading.Barrier(2)

    def hold():
        with java_cache.heavy_slot():
            entered.wait(timeout=10)
    ts = [threading.Thread(target=hold) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(timeout=10) for t in ts]
    assert not [t for t in ts if t.is_alive()]
    monkeypatch.setenv("DX_HEAVY_SLOTS", "0")
    with java_cache.heavy_slot():
        pass
    assert not (tmp_path / "deixon-heavy" / "slot-2.lock").exists()


def test_an_unwritable_temp_dir_proceeds(monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: "/nonexistent-mb1-tmp")
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    with java_cache.heavy_slot():
        pass
