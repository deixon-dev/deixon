"""Golden store versions and safe writes."""

import errno
import fcntl
import json
import multiprocessing
import shutil
import subprocess
import textwrap
import threading
from pathlib import Path

import pytest


# Counter fixtures, copied from tests/test_golden_jit.py so this file never
# imports it: that import would put the worktree src ahead of the mutant
# scratch on sys.path and void the golden-store mutants.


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

from deixon_engine.errors import RegistryFormatRefused, RegistryLockRefused, VersionImmutable
from deixon_engine.guard.jit import (
    approve,
    read_registry_store,
    run,
    snapshot_registry,
    store_name,
)
from deixon_engine.layout import REGISTRY_ENV, resolve_ref
from deixon_engine.registry.folder import (
    create_registry,
    locked_file,
    open_registry,
    probe_lock,
)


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


def _commit(repo: Path, msg: str):
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", msg], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


def _curated_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "c.py").write_text(textwrap.dedent(FIXED))
    d = root / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / "Counter.tla").write_text(textwrap.dedent(SPEC.replace(
        "    NoLostUpdate ==",
        "    \\* No lost update: when both threads finish, every increment is counted.\n"
        "    NoLostUpdate ==")))
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t"],
                   check=True, capture_output=True)
    _commit(root, "fixed")
    return root


def test_store_name():
    assert store_name("pkg", Path("golden.json")) == "pkg__golden"
    assert store_name("src/deixon_engine", Path(".deixon/golden.json")) == \
        "src.deixon_engine__golden"
    assert store_name("a/b", Path("x")) != store_name("a", Path("x"))


def test_file_history_on_approve(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    approve(str(repo), "HEAD", "pkg", store)
    hdir = tmp_path / "golden.json.history"
    first = json.loads((hdir / "1.json").read_text())
    assert first["n"] == 1 and (hdir / "LATEST").read_text().strip() == "1"
    assert "n" not in json.loads(store.read_text())   # the tree file keeps today's bytes
    approve(str(repo), "HEAD", "pkg", store)
    assert json.loads((hdir / "1.json").read_text()) == first   # n+1 leaves n intact
    assert json.loads((hdir / "2.json").read_text())["n"] == 2
    assert (hdir / "LATEST").read_text().strip() == "2"


def test_registry_snapshot_on_approve(tmp_path):
    repo = _repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"],
                   check=True, capture_output=True)
    reg = create_registry(tmp_path / "reg")
    (repo / ".deixon").mkdir()
    (repo / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    (repo / ".deixon" / "answers.json").write_text('{"q": 1}\n')
    (repo / ".deixon" / "deployment").mkdir()
    (repo / ".deixon" / "deployment" / "s.json").write_text("{}\n")
    store = tmp_path / "golden.json"
    approve(str(repo), "HEAD", "pkg", store)
    name = "pkg__golden"
    snap = json.loads((reg.root / "golden" / name / "1.json").read_text())
    assert snap["n"] == 1 and snap["slices"]
    assert (reg.root / "golden" / name / "LATEST").read_text().strip() == "1"
    approvals = reg.read_jsonl(("approvals.jsonl",))
    assert len(approvals) == 1
    assert approvals[0]["store"] == name and approvals[0]["n"] == 1
    assert approvals[0]["decided_by"] == {"source": "git", "email": "t@t", "verified": False}
    assert approvals[0]["at"] and "signature" not in approvals[0]
    assert (reg.root / "decisions" / name / "1" / "answers.json").read_text() == '{"q": 1}\n'
    assert (reg.root / "decisions" / name / "1" / "deployment" / "s.json").is_file()
    assert store.is_file()   # the tree file is still written
    approve(str(repo), "HEAD", "pkg", store)
    assert json.loads((reg.root / "golden" / name / "1.json").read_text()) == snap
    assert (reg.root / "golden" / name / "LATEST").read_text().strip() == "2"


def _norm(text: str, *roots: Path) -> str:
    for r in roots:
        text = text.replace(str(r), "REPO")
    return text


def test_run_identical_file_vs_registry_backends(tmp_path):
    # Both backends are reviewed and approved before either runs. A store's recorded engine digest covers
    # the engine modules loaded so far in this process, so a run between the two approvals -- whose
    # violated-path confirmation lazily imports the falsify chain -- would give the second approval a
    # digest the first never saw, and the test would compare process history instead of backends. Each
    # backend still sees review -> approve -> run in order, and a module the registry path itself imported
    # would still land in the registry approval's digest and fail this test.
    repos = {}
    for tag in ("file", "reg"):
        repo = _curated_repo(tmp_path / tag)
        store = repo / "golden.json"
        if tag == "reg":
            reg = create_registry(tmp_path / "reg")
            (repo / ".deixon").mkdir()
            (repo / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
        from deixon_engine.guard.jit import review
        review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept", accept_decided_by={"action": "accept", "request_id": "t"})
        approve(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")])
        repos[tag] = (repo, store)
    outs = []
    for tag in ("file", "reg"):
        repo, store = repos[tag]
        if tag == "reg":
            store.write_text("garbage, not json\n")   # the registry run must not read this file
        (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
        _commit(repo, "regression")
        code, report, stats = run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
        assert code == 1 and stats["blocking"] == 1, report
        outs.append((code, _norm(report, repo), stats))
    assert outs[0] == outs[1]


def test_read_registry_store_missing_and_corrupt(tmp_path):
    reg = create_registry(tmp_path / "reg")
    assert read_registry_store(reg, "pkg", tmp_path / "golden.json") == {}
    (reg.root / "golden" / "pkg__golden").mkdir(parents=True)
    (reg.root / "golden" / "pkg__golden" / "LATEST").write_text("nope\n")
    with pytest.raises(RegistryFormatRefused):
        read_registry_store(reg, "pkg", tmp_path / "golden.json")
    (reg.root / "golden" / "pkg__golden" / "LATEST").write_text("7\n")
    with pytest.raises(RegistryFormatRefused):
        read_registry_store(reg, "pkg", tmp_path / "golden.json")


def test_snapshot_retry_exhaustion(tmp_path, monkeypatch):
    from deixon_engine.driver.keys import keygen
    _, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k1:{pub}")
    reg = create_registry(tmp_path / "reg")
    reg.put_immutable(("golden", "pkg__golden", "1.json"), b"{}")
    monkeypatch.setattr(reg, "next_sequence", lambda rel: 1)
    with pytest.raises(VersionImmutable):
        snapshot_registry(reg, str(tmp_path), "pkg", tmp_path / "golden.json",
                          {"version": 1}, "HEAD", [], tries=2)


def test_run_registry_flag_bypass(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    approve(str(repo), "HEAD", "pkg", store)

    def boom(root):
        raise AssertionError("registry must not be consulted")

    import deixon_engine.guard.jit as jitmod
    monkeypatch.setattr(jitmod, "registry_for", boom)
    code, report, stats = run(str(repo), "HEAD", "HEAD", "pkg", store, registry=False)
    assert code == 0 and "no temporal or structural change" in report
    with pytest.raises(AssertionError):
        run(str(repo), "HEAD", "HEAD", "pkg", store, registry=True)


def test_resolve_ref_golden(tmp_path):
    reg = create_registry(tmp_path / "reg")
    reg.put_immutable(("golden", "pkg__golden", "1.json"), b"{}")
    (tmp_path / "tree").mkdir()
    import os
    os.environ[REGISTRY_ENV] = str(reg.root)
    try:
        p = resolve_ref("reg:golden/pkg__golden@1", tmp_path / "tree")
        assert p == reg.root / "golden" / "pkg__golden" / "1.json"
        with pytest.raises(Exception):
            resolve_ref("reg:golden/pkg__golden@9", tmp_path / "tree")
    finally:
        del os.environ[REGISTRY_ENV]


def _append_worker(root: str, tag: str, count: int):
    from deixon_engine.registry.folder import open_registry
    reg = open_registry(root)
    for i in range(count):
        reg.append_jsonl(("pins.jsonl",), {"w": tag, "i": i})


def test_concurrent_appenders_threads_and_processes(tmp_path):
    reg = create_registry(tmp_path / "reg")
    threads = [threading.Thread(target=_append_worker, args=(str(reg.root), f"t{n}", 25))
               for n in range(2)]
    procs = [multiprocessing.get_context("spawn").Process(
        target=_append_worker, args=(str(reg.root), f"p{n}", 25)) for n in range(2)]
    for t in threads:
        t.start()
    for p in procs:
        p.start()
    for t in threads:
        t.join()
    for p in procs:
        p.join()
        assert p.exitcode == 0
    rows = reg.read_jsonl(("pins.jsonl",))
    assert len(rows) == 100
    assert {(r["w"], r["i"]) for r in rows} == {
        (w, i) for w in ("t0", "t1", "p0", "p1") for i in range(25)}


def test_concurrent_immutable_race(tmp_path):
    from deixon_engine.errors import VersionImmutable as VI
    reg = create_registry(tmp_path / "reg")
    for rnd in range(30):
        rel = ("race", f"{rnd}.json")
        barrier = threading.Barrier(2)
        outcomes = []

        def writer(data):
            barrier.wait()
            try:
                reg.put_immutable(rel, data)
                outcomes.append("wrote")
            except VI:
                outcomes.append("refused")

        ts = [threading.Thread(target=writer, args=(b"a" * 1000,)),
              threading.Thread(target=writer, args=(b"b" * 1000,))]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert sorted(outcomes) == ["refused", "wrote"], rnd
        assert reg.read_bytes(rel) in (b"a" * 1000, b"b" * 1000)


def test_advance_latest_concurrent(tmp_path):
    reg = create_registry(tmp_path / "reg")
    barrier = threading.Barrier(8)

    def worker(n):
        for v in range(n * 25 + 1, (n + 1) * 25 + 1):
            barrier.wait()   # disjoint ascending ranges at once: without the lock, max gets lost
            assert reg.advance_latest(("g", "LATEST"), v) >= v

    ts = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert (reg.root / "g" / "LATEST").read_text().strip() == "200"


def test_probe_refuses_broken_locks(tmp_path, monkeypatch):
    root = tmp_path / "reg"
    root.mkdir()
    (root / "REGISTRY.json").write_text('{"format": 1}\n')

    def boom(fd, op):
        raise OSError(errno.ENOTSUP, "locks unsupported")

    monkeypatch.setattr(fcntl, "flock", boom)
    with pytest.raises(RegistryLockRefused):
        probe_lock(root)
    with pytest.raises(RegistryLockRefused):
        open_registry(root)


def test_probe_passes_held_lock(tmp_path):
    reg = create_registry(tmp_path / "reg")
    with locked_file(reg.root / ".lock"):
        assert open_registry(reg.root).root == reg.root
