"""The extractor types a call's receiver once, so a long chain of
calls the type solver cannot type costs linear time, not 2^n (long builder chains could run for hours). Small trees are
written here."""

from __future__ import annotations
import sys
import subprocess
import signal
import os

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

DEPTH = 40
ROOT = Path(__file__).resolve().parents[1]

FILES = {
    "Unknown.java": f"""package x;

import com.missing.Config;

public class Unknown {{
    public void build() {{
        Config.newBuilder(){".set(1)" * DEPTH}.done();
    }}
}}
""",
    "Builder.java": f"""package x;

import com.missing.Resources;

public class Builder {{
    int n;

    Builder add(Resources r) {{
        return this;
    }}

    void done() {{
        n = 1;
    }}

    public void build(Resources res) {{
        new Builder(){".add(res)" * DEPTH}.done();
    }}
}}
""",
}


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    root = tmp_path_factory.mktemp("xt1") / "tree"
    src = root / "src" / "main" / "java" / "x"
    src.mkdir(parents=True)
    for name, text in FILES.items():
        (src / name).write_text(text)
    return extract(root, timeout=120)


def _fn(raw, q):
    return next(f for f in raw["functions"] if f["q"] == q)


def test_a_long_chain_the_solver_cannot_type_extracts_in_time(raw):
    assert len(_fn(raw, "x.Unknown.build")["calls"]) >= DEPTH


def test_a_long_chain_of_declared_project_returns_still_resolves(raw):
    calls = _fn(raw, "x.Builder.build")["calls"]
    assert ("done", "proj", ("x.Builder.done",)) in [(c.get("method"), c["status"], tuple(c.get("targets") or ()))
                                                      for c in calls]


def _alive(pid: int) -> bool:
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return r.stdout.strip() != "" and not r.stdout.strip().startswith("Z")


def test_an_extractor_timeout_leaves_no_process_alive(tmp_path, monkeypatch):
    """The extractor's timeout kill ends the extractor, so nothing of it is left running."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    pidfile = tmp_path / "pid"
    fake = bindir / "java"
    fake.write_text(
        "#!/bin/sh\n"
        "for a in \"$@\"; do\n"
        "  if [ \"$a\" = \"-version\" ]; then\n"
        "    echo 'openjdk version \"17.0.2\"' >&2\n"
        "    exit 0\n"
        "  fi\n"
        "done\n"
        f"echo $$ > '{pidfile}'\n"
        "sleep 300\n")
    fake.chmod(0o755)
    monkeypatch.setenv("DEIXON_JAVA", str(fake))
    monkeypatch.setenv("DX_JAVA_CACHE", "0")
    monkeypatch.setenv("DEIXON_CHECKER_REGISTRY", str(tmp_path / "registry"))
    monkeypatch.delenv("JAVA_HOME", raising=False)
    tree = tmp_path / "tree"
    src = tree / "src" / "main" / "java" / "x"
    src.mkdir(parents=True)
    (src / "A.java").write_text("package x;\npublic class A { int n; void f() { n = 1; } }\n")
    try:
        extract(tree, timeout=1)
    except Exception as exc:   # the timeout raises JavaError on the None exit code
        assert exc.__class__.__name__ == "JavaError", exc
    else:
        raise AssertionError("the fake extractor did not time out")
    assert pidfile.exists(), "the fake java never started"
    pid = int(pidfile.read_text())
    try:
        assert not _alive(pid), f"the timed-out extractor {pid} is still running after the watchdog returned"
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
        "test_an_extractor_timeout_leaves_no_process_alive",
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
