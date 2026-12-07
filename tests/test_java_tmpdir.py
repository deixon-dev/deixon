"""Every JVM the checkers start gets a private ``java.io.tmpdir``, removed when the process ends. TLC makes one ``tlc-<n>`` directory per run in the JVM's temp directory and never removes it:
538,383 had built up in the user's temp folder before this."""
from pathlib import Path

from deixon_engine.checker import process
from deixon_engine.checker.tlc import run_tlc

CLEAN = Path(__file__).parent / "fixtures" / "clean"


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
