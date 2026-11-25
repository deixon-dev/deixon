"""A memory ceiling per engine process."""

from __future__ import annotations

import json
import os

import deixon_engine.memguard as mg


def test_limit_parsing(monkeypatch):
    monkeypatch.delenv("DX_MEM_LIMIT_MB", raising=False)
    assert mg.limit_mb() == 4096
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "1024")
    assert mg.limit_mb() == 1024
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    assert mg.limit_mb() == 0
    for bad in ("", "  ", "four", "-5", "3.5"):
        monkeypatch.setenv("DX_MEM_LIMIT_MB", bad)
        assert mg.limit_mb() == 4096, bad


def test_peak_conversion_on_both_platforms(monkeypatch):
    import resource

    class _U:
        ru_maxrss = 8 * 1024 * 1024
    monkeypatch.setattr(resource, "getrusage", lambda who: _U())
    monkeypatch.setattr(mg.sys, "platform", "darwin")
    assert mg.peak_rss_mb() == 8.0
    monkeypatch.setattr(mg.sys, "platform", "linux")
    assert mg.peak_rss_mb() == 8192.0


def test_over_limit_at_the_boundary():
    assert mg.over_limit(limit=100, peak=100.0) is False
    assert mg.over_limit(limit=100, peak=100.01) is True
    assert mg.over_limit(limit=0, peak=10**9) is False


def test_the_watchdog_writes_json_and_exits_2(tmp_path, monkeypatch):
    out, err = tmp_path / "out.json", tmp_path / "err.log"
    out_fd, err_fd = os.open(out, os.O_WRONLY | os.O_CREAT), os.open(err, os.O_WRONLY | os.O_CREAT)
    try:
        monkeypatch.setattr(mg.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))
        try:
            mg._fire(out_fd, err_fd, 5000.0, 4096)
        except SystemExit as exc:
            assert exc.code == 2
        else:
            raise AssertionError("did not exit")
    finally:
        os.close(out_fd)
        os.close(err_fd)
    for p in (out, err):
        doc = json.loads(p.read_text().strip())
        assert doc["refused"] == "MemoryLimit" and "4096" in doc["reason"] and "5000" in doc["reason"]


def test_start_returns_none_when_disabled_and_never_raises(monkeypatch):
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    assert mg.start(out=None) is None
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    monkeypatch.setattr(mg.threading.Thread, "start", lambda self: (_ for _ in ()).throw(OSError("no threads")))
    assert mg.start(out=None) is None


def test_start_runs_a_daemon_watchdog(monkeypatch):
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 1.0)
    t = mg.start(out=None, interval=0.01)
    assert t is not None and t.daemon and t.name == "deixon-memguard" and t.is_alive()


# A watchdog thread alone may never get to stop a process that grows without bound, so long loops
# also check on the main thread. The refusal is a BaseException, so no broad `except Exception`
# in the analysis can swallow it the way _fire's os._exit cannot be swallowed.


def test_check_raises_when_over_and_stays_silent_otherwise(monkeypatch):
    import pytest

    monkeypatch.setenv("DX_MEM_LIMIT_MB", "100")
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 100.01)
    with pytest.raises(mg.MemoryLimitExceeded) as exc:
        mg.check()
    assert exc.value.peak == 100.01 and exc.value.limit == 100
    assert isinstance(exc.value, BaseException) and not isinstance(exc.value, Exception)
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 99.0)
    mg.check()
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 10 ** 9)
    mg.check()


def test_check_refusal_matches_the_watchdog_refusal_shape(monkeypatch):
    import pytest

    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 5000.0)
    with pytest.raises(mg.MemoryLimitExceeded) as exc:
        mg.check()
    doc = mg.refusal(exc.value.peak, exc.value.limit)
    assert doc["refused"] == "MemoryLimit" and "4096" in doc["reason"] and "5000" in doc["reason"]


def _chain_raw(n: int) -> dict:
    """``main`` calls ``f0``, each ``f<i>`` calls ``f<i+1>`` (2500 deep: past the 1024-check beat)."""
    from deixon_engine.facts import raw as R

    def fn(q, calls, public=False):
        return {"q": q, "kind": "method", "public": public, "file": "p/C.java", "calls": calls}

    def call(t):
        return {"status": "proj", "targets": [t], "args": [], "line": 1, "held": []}

    fns = [fn("p.C.main", [call("p.C.f0")], public=True)]
    fns += [fn(f"p.C.f{i}", [call(f"p.C.f{i + 1}")] if i + 1 < n else []) for i in range(n)]
    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns, "classes": [], "starts": []}


def test_the_closure_loops_consult_the_guard_and_a_refusal_escapes(monkeypatch):
    import pytest
    from pathlib import Path
    from deixon_engine.facts import raw as R

    r = R._Raw(_chain_raw(2500), Path("."))
    (caller,) = [c for c in r.contexts() if c.id == "caller"]
    assert caller.entries == ["p.C.main"]
    calls = []
    monkeypatch.setattr(mg, "check", lambda: calls.append(1))
    r.closure(caller)
    assert len(calls) >= 2
    calls.clear()
    r.owner_closure(caller)
    assert len(calls) >= 2

    def _raise():
        raise mg.MemoryLimitExceeded(5000.0, 100)

    monkeypatch.setattr(mg, "check", _raise)
    with pytest.raises(mg.MemoryLimitExceeded):
        r.closure(caller)
    with pytest.raises(mg.MemoryLimitExceeded):
        r.owner_closure(caller)
