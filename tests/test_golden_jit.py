"""Golden JIT approval store, cache hits, advisory exit (deixon_engine.guard.jit)."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path


from deixon_engine.guard import jit  # noqa: E402

CODE = """\
    import threading


    class Counter:
        def __init__(self):
            self.val = 0
            self._t = threading.Thread(target=self.incr)
            self._u = threading.Thread(target=self.incr)

        def start(self):
            self._t.start()
            self._u.start()

        def incr(self):
            v = self.val
            self.val = v + 1

        def reset(self):
            self.val = 0
    """


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "c.py").write_text(textwrap.dedent(CODE))

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True,
                       capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    return tmp_path


def test_approve_then_unchanged_run_is_silent_with_full_cache(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    data = jit.approve(str(repo), "HEAD", "pkg", store)
    assert data["slices"], "expected slices in the store"
    code, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert code == 0
    assert "no temporal or structural change" in report
    # an unchanged package is not re-derived at all, so there is nothing to count
    assert stats["rederived"] is False and stats["cache_hits"] is None


SPEC = """\
    ---------------------------- MODULE Counter ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Counter.val
        val,
        \\* @code Counter.incr.v
        tmp,
        \\* per-thread program counter
        pc

    Threads == {"a", "b"}
    vars == <<val, tmp, pc>>

    TypeOK == /\\ val \\in 0..2
              /\\ tmp \\in [Threads -> 0..2]
              /\\ pc \\in [Threads -> {"read", "write", "done"}]

    Init == /\\ val = 0
            /\\ tmp = [t \\in Threads |-> 0]
            /\\ pc = [t \\in Threads |-> "read"]

    \\* @code Counter.incr
    \\* @at pkg/c.py: v = self.val within Counter.incr
    Read(t) == /\\ pc[t] = "read"
               /\\ tmp' = [tmp EXCEPT ![t] = val]
               /\\ pc' = [pc EXCEPT ![t] = "write"]
               /\\ UNCHANGED val

    \\* @code Counter.incr
    \\* @at pkg/c.py: self.val = v + 1 within Counter.incr
    Write(t) == /\\ pc[t] = "write"
                /\\ val' = tmp[t] + 1
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED tmp

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Read(t) \\/ Write(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => val = 2
    =========================================================================
    """

FIXED = """\
    import threading


    def note(v):
        return v


    class Counter:
        def __init__(self):
            self.val = 0
            self._lock = threading.Lock()
            self._t = threading.Thread(target=self._run)

        def start(self):
            self._t.start()

        def _run(self):
            self.incr()

        def incr(self):
            with self._lock:
                v = self.val
                note(v)
                self.val = v + 1
    """

BUGGY = FIXED.replace("            with self._lock:\n                v = self.val\n                note(v)\n                self.val = v + 1",
                      "            v = self.val\n            note(v)\n            self.val = v + 1")


def _commit(repo: Path, msg: str):
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", msg], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


def test_curated_property_blocks_a_regression_under_gate(tmp_path):
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(FIXED))
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    # approve takes only reviewed properties, and review accepts only
    # a property with an English claim comment
    (d / "Counter.tla").write_text(textwrap.dedent(SPEC.replace(
        "    NoLostUpdate ==",
        "    \\* No lost update: when both threads finish, every increment is counted.\n"
        "    NoLostUpdate ==")))
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")

    def git(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    _commit(repo, "fixed")
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept", accept_decided_by={"action": "accept", "request_id": "t"})
    data = jit.approve(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")])
    assert data["properties"][0]["verdict_at_approve"] != "confirmed", data["properties"]
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
    _commit(repo, "regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["blocking"] == 1, report
    assert "BLOCKING" in report and code == 1
    code2, _, _ = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=False)
    assert code2 == 0  # advisory exit still reports but does not fail


def test_changed_head_reports_and_gate_stays_advisory_without_properties(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(CODE).replace(
        "self.val = v + 1", "self.val = v + 2"))
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "two"], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    # literal-only change: the shape id stands, the strict id moves the slice
    # hash and the delta names the function; with no curated property nothing blocks.
    assert code == 0 and stats["blocking"] == 0
    assert "shape unchanged, literal/identifier changed in function" in report, report
    # the package changed, so slices are re-derived, and the moved hash is not a cache hit
    assert stats["rederived"] is True and stats["slices"] > 0 and stats["cache_hits"] == 0, stats


def test_changed_bytes_after_a_warm_cache_are_rederived_not_served_stale(tmp_path):
    """A warm cache whose bytes changed is re-derived: stats.rederived is true and no stale hit is served."""
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(CODE).replace(
        "self.val = v + 1", "self.val = v + 2"))
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "two"], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert code == 0, report
    assert stats["rederived"] is True, stats
    assert stats["cache_hits"] == 0, stats
    assert "literal/identifier changed in function c.Counter.incr" in report, report


def test_a_cache_hit_is_not_reported_as_rederived_and_a_clean_change_is_rederived(tmp_path, monkeypatch):
    """A cache hit is not re-derived; a clean changed run is re-derived and does not reuse its property."""
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(FIXED))
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    (d / "Counter.tla").write_text(textwrap.dedent(SPEC.replace(
        "    NoLostUpdate ==",
        "    \\* No lost update: when both threads finish, every increment is counted.\n"
        "    NoLostUpdate ==")))
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    for args in (("init", "-q"), ("add", "-A")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    _commit(repo, "fixed")
    store = repo / "golden.json"
    props = [("Counter.tla", "Counter.cfg")]
    monkeypatch.setattr(jit, "property_verdict", lambda *a, **k: "holds")
    jit.review(str(repo), "HEAD", "pkg", store, props, "accept",
               accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, props)
    # an unchanged run is a cache hit and must not claim it re-derived the slices
    code, _, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert code == 0, stats
    assert stats["rederived"] is False, stats
    assert stats["properties_reused"] == 1, stats
    # a harmless change still produces a clean result, but it is not a cache hit
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(FIXED) + "\n# a harmless comment\n")
    _commit(repo, "benign")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert code == 0, report
    assert stats["rederived"] is True, stats
    assert stats["properties_reused"] == 0, stats
    assert stats["properties_checked"] == 1, stats


ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

#: Rule 12's replay: (file under the engine package, exact old text, replacement, named test that must fail).
#: One row drops the content digest from the input name, so a stale derivation is served; the other reports a
#: cache hit as re-derived. Each named test fails under its mutation and passes unpatched.
MUTATIONS = {
    "stale-cache-served-as-rederived": (
        "guard/jit.py",
        '        h.update(path.encode() + b"\\0" + kind.encode() + b"\\0" + digest.encode() + b"\\0")\n',
        '        h.update(path.encode() + b"\\0" + kind.encode() + b"\\0")  '
        '# mutation: content is not part of the cache name\n',
        "test_changed_bytes_after_a_warm_cache_are_rederived_not_served_stale",
    ),
    "cache-hit-reported-as-rederived": (
        "guard/jit.py",
        '             "slices": None if same else len(cb), "rederived": not same,\n',
        '             "slices": None if same else len(cb), "rederived": True,  '
        '# mutation: a cache hit is reported as rederived\n',
        "test_a_cache_hit_is_not_reported_as_rederived_and_a_clean_change_is_rederived",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"stale-cache-served-as-rederived", "cache-hit-reported-as-rederived"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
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
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Each row fails its named test; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    for control_name in sorted({row[3] for row in MUTATIONS.values()}):
        healthy = _pytest(control_name, control)
        print(f"\n[mutation] control -> {control_name}: {_summary(healthy.stdout)}")
        assert healthy.returncode == 0, (
            f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
            f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived
