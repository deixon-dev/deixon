"""A memory ceiling per engine process."""

from __future__ import annotations
import sys
import subprocess

import json
import os
from pathlib import Path

import deixon_engine.memguard as mg
ROOT = Path(__file__).resolve().parents[1]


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


def test_the_watchdog_ends_the_process_at_the_ceiling():
    """The watchdog's fire ends the process with code 2 and leaves nothing running after it."""
    import deixon_engine
    root = str(Path(deixon_engine.__file__).parent.parent)
    code = ("import sys\nfrom deixon_engine import memguard as mg\n"
            "mg._fire(None, 2, 5000.0, 4096)\nsys.stdout.write('still alive\\n')\n")
    env = {**os.environ, "PYTHONPATH": root + (os.pathsep + os.environ["PYTHONPATH"]
                                               if os.environ.get("PYTHONPATH") else "")}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 2, f"the watchdog did not end the process: exit {r.returncode}: {r.stderr[-200:]}"
    assert "still alive" not in r.stdout


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "the-kill-removed-at-the-watchdog": (
        "memguard.py",
        '    os._exit(2)\n',
        '    pass   # mutation: the watchdog writes the refusal and leaves the process running\n',
        "test_the_watchdog_ends_the_process_at_the_ceiling",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"the-kill-removed-at-the-watchdog"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
