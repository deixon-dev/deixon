"""Every JVM the checkers start gets a private ``java.io.tmpdir``, removed when the process ends. TLC makes one ``tlc-<n>`` directory per run in the JVM's temp directory and never removes it:
538,383 had built up in the user's temp folder before this."""
import os
import signal
import subprocess
import sys
from pathlib import Path

from deixon_engine.checker import process
from deixon_engine.checker.tlc import run_tlc

CLEAN = Path(__file__).parent / "fixtures" / "clean"
ROOT = Path(__file__).resolve().parents[1]


def _watch_cleanup(monkeypatch):
    """Record each private temp dir's contents just before ``run`` removes it."""
    seen = []
    real = process.shutil.rmtree

    def rmtree(path, *a, **k):
        p = Path(path)
        if p.name.startswith("dxe-jvm-"):
            seen.append((p, sorted(x.name for x in p.iterdir()) if p.is_dir() else None))
        return real(path, *a, **k)

    monkeypatch.setattr(process.shutil, "rmtree", rmtree)
    return seen


def test_java_gets_a_private_tmpdir_that_is_removed(monkeypatch):
    seen = _watch_cleanup(monkeypatch)
    res = process.run([process.java(), "-XshowSettings:properties", "-version"], timeout=60)
    assert res.exit_code == 0
    d = seen[-1][0]                                    # the run itself (java() validates first)
    assert all(not x.exists() for x, _ in seen)
    assert f"java.io.tmpdir = {d}" in res.stderr       # the JVM saw the private directory
    assert not d.exists()


def test_tlc_leaves_nothing_in_the_shared_temp_dir(monkeypatch):
    seen = _watch_cleanup(monkeypatch)
    run_tlc(CLEAN / "Reservation.tla", CLEAN / "Reservation.cfg", timeout=120)
    d, names = seen[-1]
    assert all(not x.exists() for x, _ in seen)
    assert any(n.startswith("tlc-") for n in names)   # TLC's own temp dir went into the private one
    assert not d.exists()


def test_other_commands_are_untouched(monkeypatch):
    seen = _watch_cleanup(monkeypatch)
    res = process.run(["echo", "-Djava.io.tmpdir"], timeout=10)
    assert res.stdout.strip() == "-Djava.io.tmpdir" and not seen


def test_the_private_tmpdir_is_removed_on_timeout(monkeypatch):
    seen = _watch_cleanup(monkeypatch)
    sleeper = [process.java(), "-cp", str(process.jar("tla2tools.jar")), "tlc2.TLC", "-help"]
    monkeypatch.setattr(process.subprocess.Popen, "communicate",
                        _timeout_once(process.subprocess.Popen.communicate))
    res = process.run(sleeper, timeout=5)
    assert res.timed_out
    d = seen[-1][0]
    assert all(not x.exists() for x, _ in seen)
    assert not d.exists()


def _timeout_once(real):
    """Raise ``TimeoutExpired`` for the checker's first wait, leaving every other subprocess alone."""
    state = {"once": True}

    def communicate(self, *a, **k):
        if state["once"] and any("tlc2.TLC" in str(x) for x in self.args):
            state["once"] = False
            raise process.subprocess.TimeoutExpired(self.args, k.get("timeout"))
        return real(self, *a, **k)

    return communicate


def _alive(pid: int) -> bool:
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return r.stdout.strip() != "" and not r.stdout.strip().startswith("Z")


def test_a_timed_out_process_is_gone_when_the_watchdog_returns(tmp_path, monkeypatch):
    """The timeout kills the process group: after the run returns, the child is not alive."""
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(tmp_path / "registry"))
    pidfile = tmp_path / "pid"
    script = ("import os, time; open(%r, 'w').write(str(os.getpid())); time.sleep(300)" % str(pidfile))
    res = process._run([sys.executable, "-c", script], timeout=1, cwd=None, wrap=False)
    assert res.timed_out
    pid = int(pidfile.read_text())
    try:
        assert not _alive(pid), f"the timed-out process {pid} is still running after the watchdog returned"
    finally:
        if _alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "the-kill-removed-at-the-watchdog": (
        "checker/process.py",
        'def _kill_group(pid: int) -> None:\n    if not hasattr(os, "killpg"):\n        return\n',
        'def _kill_group(pid: int) -> None:\n    return   # mutation: the watchdog\'s kill is removed, so a timed-out process stays alive\n    if not hasattr(os, "killpg"):\n        return\n',
        "test_a_timed_out_process_is_gone_when_the_watchdog_returns",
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
