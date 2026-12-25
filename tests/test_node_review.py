"""Lazy check, change review, goldens and the guard hook run end-to-end on Node trees."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "confirm"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def pair(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX, base)
    shutil.copytree(FIX, head)
    for r in (base, head):
        note_stateless(str(r), "node review tests run outside a run")
    return base, head


def test_lazy_check_flags_a_touched_node_slice(tools, pair):
    base, head = pair
    p = head / "counter.js"
    p.write_text(p.read_text().replace("total = t + 1;", "total = t + 2;"))
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and out["slices"]
    assert list((head / ".deixon" / "lazy").glob("*/")) != []


def _one_run_volume(monkeypatch):
    """The admitting pool's volume cut to exactly one run's demand: a second admission while it is open refuses."""
    from deixon_engine import rundir
    free = rundir._demand(rundir.PoolConfig.from_env(), []).total_mb
    monkeypatch.setattr(
        rundir, "_statvfs", lambda path: os.statvfs_result((1 << 20, 1 << 20, 10**9, free, free, 0, 0, 0, 0, 255)))


def test_lazy_check_writes_its_slice_on_a_volume_with_room_for_one_run(tools, pair, admitting_pool, monkeypatch):
    """The skeleton lazy_check builds is part of its call, so it is built in that call's run: on a volume with room
    for one run it is written, not refused VolumeTooFull by a second admission charged on top of the first."""
    from deixon_engine import rundir
    _one_run_volume(monkeypatch)
    base, head = pair
    p = head / "counter.js"
    p.write_text(p.read_text().replace("total = t + 1;", "total = t + 2;"))
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and out["slices"]
    assert [s.get("refused") for s in out["slices"]] == [None], out["slices"]
    assert list((head / ".deixon" / "lazy").glob("*/")) != []
    assert rundir.current() is None                     # the call's one run closed on the way out


def test_an_inner_tool_refusal_leaves_the_callers_run_open(tools, pair, admitting_pool, monkeypatch, tmp_path):
    """A gated tool called inside a bound run still passes its own gate, and its refusal is its body: the
    caller's run stays bound and open, for the caller's own close to decide, and the body says where it is."""
    from deixon_engine import rundir
    _one_run_volume(monkeypatch)
    unbegun = tmp_path / "unbegun"
    unbegun.mkdir()
    outer = rundir.open(kind="outer")
    try:
        out = tools["generate_skeleton"].fn(root=str(unbegun), bundle="x")
        assert out.get("refused") == "RunNotBegun", out
        assert out["run_dir"] == str(outer.path) and out["run_dir_kept"] is False, out   # where, and not kept
        assert rundir.current() is outer and outer.path.is_dir()
    finally:
        closed = rundir.close()
    assert closed and not closed["run_dir_kept"]
    assert rundir.current() is None


def _stateless_root(tmp_path, name):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / name
    root.mkdir()
    note_stateless(str(root), "inner-call tests run outside a run")
    return root


def test_an_inner_refusal_after_a_launch_keeps_the_shared_run(admitting_pool, monkeypatch, tmp_path):
    """Keep rule 1 survives the shared run: an inner call that launched a checker and then refused tells its
    caller where the evidence is kept, and the caller's ordinary close keeps it there instead of deleting it."""
    from deixon_engine import rundir
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import _needs_run, _refusal
    _one_run_volume(monkeypatch)
    root = _stateless_root(tmp_path, "tree")

    @_needs_run()
    def inner(root: str) -> dict:
        child = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        child.wait(20)
        rundir.launched(child.pid)
        return _refusal(Refusal("the constructed checker failed"))

    @_needs_run()
    def outer(root: str) -> dict:
        return {"inner": inner(root=root), "run": rundir.current().run}

    out = outer(root=str(root))
    kept = admitting_pool / "kept" / out["run"]
    assert out["inner"]["refused"] == "Refusal", out
    assert out["inner"]["run_dir"] == str(kept) and out["inner"]["run_dir_kept"] is True, out
    assert kept.is_dir(), f"the launched checker's evidence was deleted: {sorted(admitting_pool.rglob('*'))}"
    assert rundir.current() is None


def test_an_inner_refusal_without_a_launch_names_the_run_and_keeps_nothing(admitting_pool, monkeypatch, tmp_path):
    """The other polarity: no checker launched, a reason that cites no run -> nothing is pinned, the caller's
    ordinary close deletes the dir, and the body still says where the scratch was."""
    from deixon_engine import rundir
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import _needs_run, _refusal
    _one_run_volume(monkeypatch)
    root = _stateless_root(tmp_path, "tree")

    @_needs_run()
    def inner(root: str) -> dict:
        return _refusal(Refusal("a plain refusal"))

    @_needs_run()
    def outer(root: str) -> dict:
        run = rundir.current()
        return {"inner": inner(root=root), "path": str(run.path), "run": run.run}

    out = outer(root=str(root))
    assert out["inner"]["run_dir"] == out["path"] and out["inner"]["run_dir_kept"] is False, out
    assert not (admitting_pool / "kept" / out["run"]).exists()


def test_an_inner_call_answers_a_crossing_published_while_it_ran(admitting_pool, monkeypatch, tmp_path):
    """Kill the writer, keep the answer, for an inner call: a crossing the sampler publishes while the inner
    call runs is what its caller receives, never the verdict the killed checker left behind; the caller's own
    answer is the crossing too, and the directory the crossing names is kept."""
    from deixon_engine import rundir
    from deixon_engine.mcp.server import _needs_run
    _one_run_volume(monkeypatch)
    root = _stateless_root(tmp_path, "tree")

    @_needs_run()
    def inner(root: str) -> dict:
        run = rundir.current()
        with rundir._LIVE_LOCK:                          # what a sampler tick publishes on a crossing
            rundir._LIVE[run.run].refusal = rundir.DiskQuota(f"DiskQuota: run {run.run} over the 1 MiB quota")
        return {"verdict": "refuted"}

    seen = {}

    @_needs_run()
    def outer(root: str) -> dict:
        seen["inner"] = inner(root=root)
        seen["run"] = rundir.current().run
        return {"verdict": "classified from the inner verdict"}

    out = outer(root=str(root))
    assert seen["inner"].get("refused") == "DiskQuota", seen
    assert "verdict" not in seen["inner"]
    assert seen["inner"]["run_dir"] == str(admitting_pool / "kept" / seen["run"]) and seen["inner"]["run_dir_kept"]
    assert out.get("refused") == "DiskQuota" and out["run_dir_kept"] is True, out
    assert (admitting_pool / "kept" / seen["run"]).is_dir()


def test_an_async_inner_call_runs_in_the_callers_run(admitting_pool, monkeypatch, tmp_path):
    """The coroutine branch of _needs_run: an async gated tool awaited inside a bound run runs in that run (no
    second admission on a volume with room for one), and its refusal leaves the caller's run open."""
    from deixon_engine import rundir
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import _needs_run, _refusal
    _one_run_volume(monkeypatch)
    root = _stateless_root(tmp_path, "tree")

    @_needs_run()
    async def inner(root: str, refuse: bool = False) -> dict:
        if refuse:
            return _refusal(Refusal("an async refusal"))
        return {"run": rundir.current().run}

    async def caller():
        outer = rundir.open(kind="outer")
        try:
            ran = await inner(root=str(root))
            refused = await inner(root=str(root), refuse=True)
            assert rundir.current() is outer and not outer.closed
            return outer.run, ran, refused
        finally:
            rundir.close()

    run, ran, refused = asyncio.run(caller())
    assert ran == {"run": run}, ran
    assert refused["refused"] == "Refusal" and refused["run_dir_kept"] is False, refused
    assert rundir.current() is None


def test_lazy_check_is_quiet_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["lazy_check"].fn(base_root=str(base), head_root=str(head), budget=1)
    assert "refused" not in out and not out["slices"]


def test_review_diff_names_unmodelled_node_change(tools, pair):
    base, head = pair
    (head / "counter.js").write_text((base / "counter.js").read_text() + "\nfunction extra() {}\n")
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out
    assert "extra" in json.dumps(out)


def test_review_diff_is_clean_when_nothing_changed(tools, pair):
    base, head = pair
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out and not out["touched_proposals"]["proposals"]


def test_review_diff_rechecks_a_committed_node_spec(tools, pair):
    from deixon_engine.index.node import node_inputs
    base, head = pair
    ix = node_inputs(str(head)).index
    bundle = "+".join(ix.bundles[0])
    sk = tools["generate_skeleton"].fn(root=str(head), bundle=bundle, functions=["counter.bump"],
                                       module="BumpSlice")
    for root in (base, head):
        d = root / ".deixon"
        d.mkdir(exist_ok=True)
        (d / "BumpSlice.tla").write_text(sk["text"])
        (d / "BumpSlice.cfg").write_text("INIT Init\nNEXT Next\n")
    (head / "counter.js").write_text((head / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(head), service="confirm")
    assert "refused" not in out
    assert "BumpSlice.tla" in json.dumps(out["modules"])


def _git(repo: Path, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture()
def repo(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    note_stateless(str(repo), "node review tests run outside a run")
    shutil.copy(FIX / "package.json", repo / "pkg" / "package.json")
    shutil.copy(FIX / "counter.js", repo / "pkg" / "counter.js")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    return repo


def test_golden_approve_then_silent_run_on_node(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    data = asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))   # async: asks the person
    assert data["slices"], "expected slices in the store"
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD", head="HEAD")
    assert out["exit"] == 0 and "no temporal or structural change" in out["report"]
    assert out["stats"]["rederived"] is False


def test_golden_run_sees_a_node_change(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))         # async: asks the person
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    _git(repo, "commit", "-qam", "two")
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD~1")
    assert "shape unchanged, literal/identifier changed in function" in out["report"], out["report"]


def test_golden_run_reports_node_body_drift(tools, repo, tmp_path):
    store = str(tmp_path / "golden.json")
    asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=store))         # async: asks the person
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "const t = total;", "const t = total;\n  const u = t * 2;"))
    _git(repo, "commit", "-qam", "two")
    out = tools["golden_run"].fn(repo=str(repo), pkg="pkg", store=store, base="HEAD~1")
    assert "drifted" in out["report"]


def _wait_for(path, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        if path.exists():
            return path.read_text()
        time.sleep(0.2)
    return None


def test_guard_hook_reports_a_node_commit(tools, repo, tmp_path):
    from deixon_engine.guard import hook, jit
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    p = hook.install(str(repo), "pkg", "golden.json")
    assert hook.MARKER in p.read_text()
    env = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": os.environ.get("HOME", "/tmp")}
    (repo / "pkg" / "counter.js").write_text((repo / "pkg" / "counter.js").read_text().replace(
        "total = t + 1;", "total = t + 2;"))
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "two"], capture_output=True, text=True,
                   env=env, timeout=60)
    end = time.time() + 90
    found = []
    while time.time() < end and not found:
        d = repo / ".git" / "deixon-guard"
        found = list(d.glob("*")) if d.exists() else []
        if not found:
            time.sleep(0.5)
    assert found, "expected a guard report for the commit"


# ---------------------------------------------------------------- rule 12: mutation rows and replay

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

MUTATIONS = {
    "an-inner-call-takes-a-second-run": (
        "mcp/server.py",
        "            if rundir.current() is not None:                 # inside another tool's call: its run\n",
        "            if False:   # mutation: a gated tool called inside a call opens and admits a run of its own\n",
        "test_lazy_check_writes_its_slice_on_a_volume_with_room_for_one_run",
    ),
    "an-inner-refusal-closes-the-callers-run": (
        "mcp/server.py",
        "    if _INNER_CALL.get():\n",
        "    if False:   # mutation: an inner refusal closes the caller's run\n",
        "test_an_inner_tool_refusal_leaves_the_callers_run_open",
    ),
    "an-inner-refusal-forgets-its-launch": (
        "mcp/server.py",
        "        out.update(rundir.inner_refusal(str(exc)))\n",
        "        pass   # mutation: the caller's close is not told what the inner close would have kept\n",
        "test_an_inner_refusal_after_a_launch_keeps_the_shared_run",
    ),
    "the-close-ignores-a-pinned-keep": (
        "rundir.py",
        "                kept = kept or self.keep_pinned\n",
        "                pass   # mutation: a keep an inner call pinned is dropped at the caller's close\n",
        "test_an_inner_refusal_after_a_launch_keeps_the_shared_run",
    ),
    "an-inner-call-returns-a-killed-writers-verdict": (
        "mcp/server.py",
        "                return rundir.crossing() or out               # a killed writer's verdict is not the answer\n",
        "                return out   # mutation: the inner call does not read the crossing published on its run\n",
        "test_an_inner_call_answers_a_crossing_published_while_it_ran",
    ),
    "an-async-inner-call-takes-a-second-run": (
        "mcp/server.py",
        "                if rundir.current() is not None:             # inside another tool's call: its run\n",
        "                if False:   # mutation: an awaited gated tool opens and admits a run of its own\n",
        "test_an_async_inner_call_runs_in_the_callers_run",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"an-inner-call-takes-a-second-run", "an-inner-refusal-closes-the-callers-run",
                              "an-inner-refusal-forgets-its-launch", "the-close-ignores-a-pinned-keep",
                              "an-inner-call-returns-a-killed-writers-verdict",
                              "an-async-inner-call-takes-a-second-run"}
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file, which is a real patched copy."""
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
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    """One test of this file, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    names = " or ".join(sorted({row[3] for row in MUTATIONS.values()}))
    control = _pytest(names, _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {names}: {_summary(control.stdout)}")
    assert control.returncode == 0, f"the control fails without any mutation: {control.stdout[-3000:]}"
    assert survived == [], survived
