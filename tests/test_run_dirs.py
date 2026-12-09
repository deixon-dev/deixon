"""A run's temp is the call's, the admission reserves what the pool can still write, and nothing global moves.

The gates design ``0.7.0-bounded-temp-and-run-dirs.md`` §5 names for phase A's four pieces: the ambient
temp and the context binding (§5.8, §5.12), the child env (§5.19, §5.20), the run lifecycle (§5.2,
§5.13) and the two-admission boundary (§5.11) — and for phase B the lifecycle around the run: the
reaper's both-directions gate and its recorded group (§5.3, §5.5, §5.16), the prune's stated
precedence (§5.11), the sampler's ordering and units (§5.14), the pool cap and the config that must
add up (§5.11). Each is built on a fake volume seam, because no real volume is free to the mebibyte,
and the sampler's gates on a fake measurement, because a real 1 GiB of scratch is not free either.

Phase C adds the wiring and the census: the tool decorator that opens and closes a run and the funnel that
reports where it went (§5.2, §5.13), the sweep that takes the ambient temp (§5.1), the graph's declared
ceiling (§5.14), ``main()``'s reap and sampler (§5.17), the admission that reads ``stop_admissions``
(§5.14) — and the three static lists, held against an AST scan of ``src/``: the 32 runtime ``tempfile``
sites and their 30 prefixes (§5.9), the 19 visible spawn sites plus the one string-literal spawn (§5.20),
and every ``threading.Thread`` (§5.17).
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import pytest

import deixon_engine.rundir as rundir

MiB = 1024 * 1024

#: A child that resolves its own temp the way a harness or a launcher would: through the env it got.
CHILD_TEMP = (
    "import os, sys, tempfile\n"
    "made = tempfile.mkdtemp(prefix='dxe-replay-')\n"
    "print(os.environ['TMPDIR'])\n"
    "print(made)\n"
    "print(os.environ.get('DEIXON_RUN_ID', ''))\n"
)


def _statvfs_result(mb: int):
    return os.statvfs_result((MiB, MiB, 10**12, mb, mb, 0, 0, 0, 0, 255))


class FakeVolume:
    """The volume seam of §5.11: ``statvfs`` substituted by a counter holding the case's exact MiB."""

    def __init__(self, mb: int) -> None:
        self.mb = mb

    def free(self) -> int:
        return self.mb

    def spend(self, mb: int) -> None:
        self.mb -= mb

    def statvfs(self, path) -> object:
        return _statvfs_result(self.free())


@pytest.fixture
def volume(monkeypatch):
    fake = FakeVolume(200_000)
    monkeypatch.setattr(rundir, "_statvfs", fake.statvfs)
    return fake


@pytest.fixture
def pool(tmp_path, monkeypatch, volume):
    monkeypatch.setenv("DX_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEIXON_RUN_POOL", str(tmp_path / "pool"))
    monkeypatch.setenv("DX_POOL_WAIT", "0")
    monkeypatch.delenv("DX_KEEP_ARTIFACTS", raising=False)
    monkeypatch.setattr(rundir, "_PUBLISH_HOOK", None)
    monkeypatch.setattr(rundir, "_READ_HOOK", None)
    path = tmp_path / "pool"
    path.mkdir(parents=True, exist_ok=True)
    # the sampler's registry is per process, so a test that closed its run must not leave it behind for
    # the next one: the fixture is the isolation seam, exactly as the env vars are
    rundir._LIVE.clear()
    rundir._STOP_ADMISSIONS.clear()
    yield path
    rundir._LIVE.clear()
    rundir._STOP_ADMISSIONS.clear()


def test_a_successful_call_leaves_no_run_dir(pool, volume):
    run = rundir.open(kind="success")
    assert run.path.parent == pool
    assert rundir.tempdir() == str(run.path)

    record = json.loads((run.path / "run.json").read_text())
    assert set(record) == {"run", "pid", "start", "kind", "started", "deadline", "deadline_mono",
                           "launched", "pgid", "pgid_start"}
    assert record["run"] == run.run and record["pid"] == os.getpid() and record["kind"] == "success"
    assert record["launched"] is False
    index = json.loads((pool.parent / "home" / "runs" / f"{os.getpid()}-{run.run}.json").read_text())
    assert index["charge"] == rundir.PoolConfig().charge_mb == 3524
    assert index["used"] == 0

    (run.path / "scratch.txt").write_text("x")
    result = run.close()

    assert result["run_dir_kept"] is False
    assert not run.path.exists()
    assert rundir.tempdir() == rundir.ambient_temp()
    assert list((pool.parent / "home" / "runs").glob("*.json")) == []
    assert not (pool / "kept").exists()


def test_a_run_not_begun_keeps_no_directory(pool, volume):
    run = rundir.open(kind="refine")
    run.close  # the binding exists before a refusal can cite it

    result = rundir.close(failed=True, reason="RunNotBegun: no answers file at /path/to/answers.json")

    assert result["run"] == run.run
    assert result["run_dir"] == str(run.path)
    assert result["run_dir_kept"] is False
    assert not run.path.exists()


def test_a_refusal_that_cites_the_run_dir_keeps_it(pool, volume):
    run = rundir.open(kind="refine")
    (run.path / "graph.dot").write_text("digraph {}")

    result = rundir.close(failed=True,
                          reason=f"DiskQuota: {run.path}/graph.dot is 1200 MiB, over 1024 MiB")

    assert result["run_dir_kept"] is True
    kept = pool / "kept" / run.run
    assert result["run_dir"] == str(kept)
    assert not run.path.exists()
    assert (kept / "run.json").exists() and (kept / "graph.dot").exists()
    assert list((pool.parent / "home" / "runs").glob("*.json")) == []


def test_the_ambient_temp_and_tempdir_are_unchanged(pool, volume):
    before = dict(os.environ)
    tempfile.tempdir = None
    try:
        run = rundir.open(kind="ambient")

        assert tempfile.gettempdir() == str(run.path)
        made = tempfile.mkdtemp(prefix="dxe-inside-")
        assert made.startswith(str(run.path) + os.sep)
        assert tempfile.NamedTemporaryFile().name.startswith(str(run.path))
        assert rundir.ambient_temp() != str(run.path)

        run.close()

        assert tempfile.tempdir is None
        assert tempfile.gettempdir() == rundir.ambient_temp()
        assert rundir.tempdir() == rundir.ambient_temp()
        outside = tempfile.mkdtemp(prefix="dxe-outside-")
        assert outside.startswith(rundir.ambient_temp() + os.sep)
        shutil.rmtree(outside, ignore_errors=True)
    finally:
        tempfile.tempdir = None
    assert dict(os.environ) == before


def test_interleaved_calls_keep_their_own_tmpdir(pool, volume):
    seen: dict[str, dict] = {}
    closed = threading.Event()

    async def main() -> None:
        ready = asyncio.Event()
        first_closed = asyncio.Event()

        async def call(tag: str) -> None:
            run = rundir.open(kind=tag)
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-c", CHILD_TEMP, env=rundir.child_env(),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out = (await proc.stdout.read()).decode().splitlines()
            seen[tag] = {"run": run, "child_tmpdir": out[0], "child_made": out[1], "tag": out[2]}
            await proc.wait()
            ready.set()
            await ready.wait()

            assert rundir.tempdir() == str(run.path)
            assert seen[tag]["child_tmpdir"] == str(run.path)
            assert seen[tag]["child_made"].startswith(str(run.path) + os.sep)
            assert seen[tag]["tag"] == run.run

            if tag == "a":
                run.close()
                first_closed.set()
            else:
                await first_closed.wait()
                assert rundir.tempdir() == str(run.path)
                assert rundir.current() is run
                after = tempfile.mkdtemp(prefix="dxe-second-")
                assert after.startswith(str(run.path) + os.sep)
                run.close()
                assert rundir.tempdir() == rundir.ambient_temp()

        await asyncio.gather(call("a"), call("b"))

    asyncio.run(main())
    assert closed.is_set() is False
    assert seen["a"]["run"].path != seen["b"]["run"].path
    assert not seen["a"]["run"].path.exists() and not seen["b"]["run"].path.exists()


def test_the_replay_child_gets_the_run_env(pool, volume):
    run = rundir.open(kind="reproduce")
    env = rundir.child_env()

    assert dict(os.environ)["PATH"] == env["PATH"]
    assert set(env) >= set(os.environ) | {"TMPDIR", "TMP", "TEMP", "GOTMPDIR", "DEIXON_RUN_ID"}
    for key in ("TMPDIR", "TMP", "TEMP", "GOTMPDIR"):
        assert env[key] == str(run.path)
    assert env["DEIXON_RUN_ID"] == run.run
    assert "JAVA_TOOL_OPTIONS" not in env

    replay = subprocess.run([sys.executable, "-c", CHILD_TEMP], env=env, capture_output=True,
                            text=True, check=True)
    tmpdir, made, tag = replay.stdout.split()

    assert tmpdir == str(run.path)
    assert made.startswith(str(run.path) + os.sep)
    assert tag == run.run
    assert (run.path / Path(made).name).is_dir()

    run.close()
    assert not Path(made).exists()
    assert not run.path.exists()


@pytest.mark.skipif(shutil.which("java") is None, reason="needs a JVM")
def test_apalache_jvm_scratch_is_inside_the_run_dir(pool, volume):
    run = rundir.open(kind="apalache")
    try:
        jvm = run.path / "jvm"
        env = rundir.child_env(java_scratch=jvm)
        assert env["JAVA_TOOL_OPTIONS"] == f"-Djava.io.tmpdir={jvm}"
        assert jvm.is_dir()

        out = subprocess.run(["java", "-XshowSettings:properties", "-version"], env=env,
                             capture_output=True, text=True)
        # this JDK writes -XshowSettings to stderr, so both channels are read; only stdout is ever clean
        line = [ln.strip() for ln in (out.stdout + out.stderr).splitlines() if "java.io.tmpdir =" in ln]
        assert len(line) == 1, out.stdout + out.stderr
        assert os.path.realpath(line[0].split("=", 1)[1].strip()) == os.path.realpath(jvm)
        # the JVM reports the injected option on stderr; whatever parses a launcher's output must ignore it
        assert "JAVA_TOOL_OPTIONS" in out.stderr
    finally:
        run.close()


def _boundary_race(monkeypatch, *, take_lock: bool = True):
    """The §5.11 race: two admissions released together against exactly 17,860 MiB of free space.

    ``take_lock=False`` is the break-verification — the same race with ``admit.lock`` removed. Then the
    loser reads the ledger before the winner publishes it, so both admit; the test below fails on the
    refusal and on the guard, deterministically.
    """
    volume = FakeVolume(17_860)
    monkeypatch.setattr(rundir, "_statvfs", volume.statvfs)
    if not take_lock:
        monkeypatch.setattr(rundir, "_admit_lock", lambda: contextlib.nullcontext())

    reads: list[list[dict]] = []
    demands: list[int] = []
    winner_decided = threading.Event()
    loser_read = threading.Event()
    published = [0]
    guard = threading.Lock()

    def read_hook(entries):
        reads.append([dict(e) for e in entries])
        if winner_decided.is_set():
            loser_read.set()

    def publish_hook(record, demand):
        with guard:
            published[0] += 1
            order = published[0]
        demands.append(demand.total_mb)
        winner_decided.set()
        if order == 1:
            loser_read.wait(2.0)

    monkeypatch.setattr(rundir, "_READ_HOOK", read_hook)
    monkeypatch.setattr(rundir, "_PUBLISH_HOOK", publish_hook)

    go = threading.Event()
    stop = threading.Event()
    results: list[tuple[str, object]] = [("none", None), ("none", None)]

    def attempt(i: int) -> None:
        go.wait(5.0)
        try:
            run = rundir.open(kind="boundary")
        except rundir.VolumeTooFull as exc:
            results[i] = ("refused", str(exc))
            return
        results[i] = ("admitted", run)
        stop.wait(5.0)
        run.close()

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    go.set()
    for t in threads:
        t.join(10.0)

    return {"volume": volume, "reads": reads, "demands": demands, "results": results,
            "stop": stop, "threads": threads}


def test_two_admissions_at_the_boundary_cannot_both_admit(pool, monkeypatch):
    race = _boundary_race(monkeypatch)
    try:
        outcomes = [kind for kind, _ in race["results"]]
        assert sorted(outcomes) == ["admitted", "refused"], race["results"]

        refusal = str(next(value for kind, value in race["results"] if kind == "refused"))
        winner = next(value for kind, value in race["results"] if kind == "admitted")
        assert "17860" in refusal and "21384" in refusal, refusal
        assert winner.run in refusal

        # the property, not only the conclusion: the loser's ledger read saw the winner's reservation
        last_read = race["reads"][-1]
        assert any(e.get("run") == winner.run and e.get("used") == 0 and e.get("charge") == 3524
                   for e in last_read), last_read

        # the guard is the reservation ledger: what the admissions that admitted asked for
        assert sum(race["demands"]) <= 17_860, race["demands"]
        assert race["demands"] == [3_524 + 4_096 + 10_240]
        assert race["volume"].free() == 17_860
        assert len(race["reads"]) == 2, race["reads"]
        assert race["reads"][0] == []
    finally:
        race["stop"].set()
        for t in race["threads"]:
            t.join(5.0)

# ==================================================================================================
# Phase B: the lifecycle around the run — reap, the kept prune, the sampler, the declared ceilings.
#
# Design ``0.7.0-bounded-temp-and-run-dirs.md`` §5 names each gate below: the reaper's both-directions
# gate and its recorded group (§5.3, §5.5, §5.16), the prune's stated precedence (C-5, B-2), the
# sampler's ordering and units (§5.14), the pool cap and the config that must add up (§5.11). Two seams
# only: ``_statvfs`` for the volume, because no real volume is free to the mebibyte, and ``_usage`` for
# the measurement, for the same reason — a real 1 GiB of scratch is not free either. Every knob stays
# at its default unless the case is *about* that knob, so the arithmetic under test is the shipped
# arithmetic and not a scaled toy.
# ==================================================================================================


def _make_run(pool: Path, *, kind: str = "synthetic", pid: int | None = None,
              start: str | None = "proc:999999", started: float | None = None,
              deadline: float | None = None, pgid: int | None = None,
              pgid_start: str | None = None, launched: bool = False) -> dict:
    """A run dir and both its records written directly, so a clock or a pid can be set to the case's
    value. ``rundir.open()`` is deliberately not used: every one of these cases is about a record whose
    owner is dead or whose deadline has moved, and only a constructed record is past a deadline
    without waiting for one."""
    now = time.time()
    run = f"run-{int(started if started is not None else now - 120)}-{pid or 4242}-{os.urandom(4).hex()}"
    path = pool / run
    path.mkdir(parents=True)
    record = {
        "run": run, "pid": pid if pid is not None else 4242, "start": start, "kind": kind,
        "started": int(started if started is not None else now - 120),
        "deadline": int(deadline if deadline is not None else now + 3600),
        "deadline_mono": time.monotonic() + 3600 if deadline is None else time.monotonic() + (deadline - now),
        "launched": launched, "pgid": pgid, "pgid_start": pgid_start,
    }
    (path / "run.json").write_text(json.dumps(record))
    runs = pool.parent / "home" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    entry_path = runs / f"{record['pid']}-{run}.json"
    entry_path.write_text(json.dumps({**record, "charge": 3524, "used": 0}))
    return {"run": run, "path": path, "record": record, "entry_path": entry_path}


# --- reap: the both-directions gate (§5.5) and the recorded group (§5.3, §5.16) --------------------


def test_the_reaper_needs_a_dead_owner_and_both_clocks(pool, monkeypatch):
    """Each condition is necessary on its own: a live owner is never reaped, one clock moved is not both,
    and a pid whose start token changed is a *dead* owner even while the number is taken — the triple
    test is copied, not simplified (C-7, §5.5)."""
    dead = _make_run(pool, pid=999_001, deadline=time.time() - 1)
    # (a) the owner is gone but the wall clock has not passed: the reservation must stand
    early = _make_run(pool, pid=999_002, deadline=time.time() + 3600)
    # (b) both clocks are past, but the owner is this live process and its token still matches
    mine = rundir._process_start(os.getpid())
    live = _make_run(pool, pid=os.getpid(), start=mine, deadline=time.time() - 1)
    # (c) the pid exists but its start token changed: a reused pid is a dead owner, so it *is* reaped
    reuse = _make_run(pool, pid=os.getpid(), start="proc:1", deadline=time.time() - 1)
    # (d) the owner is gone and the wall clock has passed, but the *monotonic* deadline has not
    fail_closed = _make_run(pool, pid=999_003, deadline=time.time() - 1)
    record = dict(fail_closed["record"])
    record["deadline_mono"] = time.monotonic() + 3600
    (fail_closed["path"] / "run.json").write_text(json.dumps(record))

    report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

    assert set(report["dirs_reaped"]) == {dead["run"], reuse["run"]}, report
    assert set(report["dirs_kept"]) == {early["run"], live["run"], fail_closed["run"]}
    assert not dead["path"].exists() and not dead["entry_path"].exists()
    for kept in (early, live, fail_closed):
        assert kept["path"].is_dir() and kept["entry_path"].is_file()
    assert monkeypatch  # the seam this test relies on is the one the fixture installed


def test_the_live_run_index_is_pruned(pool):
    """The ledger's own both-directions gate (§5.16, C-7): dead *and* past both clocks is unlinked; dead
    with a deadline still standing is kept and still counted in the next admission's Σ_live."""
    standing = _make_run(pool, pid=999_101, deadline=time.time() + 3600)
    expired = _make_run(pool, pid=999_102, deadline=time.time() - 1)
    ghost = standing["entry_path"].with_name(f"999103-run-1700000000-999103-deadbeef.json")
    ghost.write_text(json.dumps({**standing["record"], "run": "run-1700000000-999103-deadbeef",
                                 "pid": 999103, "charge": 3524, "used": 0}))

    report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

    assert not expired["entry_path"].exists()
    assert standing["entry_path"].is_file()
    # the expired dir is reaped by the triple test, and its entry goes with it — either order reaches
    # both records, so the assertion is on the *pair* and not on which of the two walks found it first
    assert expired["run"] in report["dirs_reaped"]
    assert {"run": expired["run"], "why": "dir reaped"} in report["entries_unlinked"]
    assert {"run": "run-1700000000-999103-deadbeef", "why": "no dir"} in report["entries_unlinked"]
    assert not ghost.exists()

    # the reservation still stands: the entry is in the ledger the next admission reads
    entries = rundir._read_index()
    assert [e["run"] for e in entries] == [standing["run"]]
    assert rundir._demand(rundir.PoolConfig(), entries).live_mb == 3524


def test_an_unmarked_run_dir_is_reaped_after_the_grace(pool):
    """A ``run-*`` dir with no ``run.json`` is handled by the age rule: reaped past ``MAX_TIMEOUT + 900``
    and left alone before it, because a legitimate run always has its record on disk (§5.16)."""
    rundir._ensure_pool()  # the marker is what makes an unmarked dir ours to judge at all
    young = pool / "run-1700000000-1-deadbeef"
    young.mkdir()
    old = pool / "run-1700000000-2-deadbeef"
    old.mkdir()
    stale = time.time() - (rundir._unmarked_grace_s() + 60)
    os.utime(old, (stale, stale))

    report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

    assert not old.exists()
    assert young.is_dir()
    # the rule is the age, and the age is ``MAX_TIMEOUT + 900`` — 75 minutes, the existing constant
    assert [entry["run"] for entry in report["unmarked_reaped"]] == [old.name]
    assert report["unmarked_reaped"][0]["age_s"] > rundir._unmarked_grace_s()
    assert [entry["run"] for entry in report["unmarked_kept"]] == [young.name]


def test_the_reaper_leaves_a_directory_it_did_not_make(pool):
    """A young unmarked ``run-*`` dir stays; and a pool a *different* home marked is not ours to sweep,
    so an old unmarked dir there stays too — the one place the "never a stranger's dir" rule narrows is
    narrowed to a dir deixon created, marked and owns (§5.4)."""
    stale = time.time() - (rundir._unmarked_grace_s() + 60)
    young = pool / "run-1700000000-3-deadbeef"
    young.mkdir()
    foreign = pool / "run-1700000000-4-deadbeef"
    foreign.mkdir()
    os.utime(foreign, (stale, stale))
    (pool / ".pool").write_text(json.dumps({"format": 1, "home": "/somewhere/else"}))

    report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

    assert young.is_dir() and foreign.is_dir(), report
    assert report["unmarked_reaped"] == []
    assert {entry["run"]: entry["pool_marked"] for entry in report["unmarked_kept"]} == {
        young.name: False, foreign.name: False}


def test_reap_kills_the_group_it_recorded(pool, monkeypatch):
    """Reap sends the kill to *the recorded* group, never a guessed one, and only while the leader's
    start token still matches. Fails when the recorded-group kill is removed: the dir goes and the
    group survives."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                             start_new_session=True)
    try:
        group = os.getpgid(child.pid)
        run = _make_run(pool, pid=999_201, deadline=time.time() - 1, launched=True, pgid=group,
                        pgid_start=rundir._process_start(child.pid))
        kills: list[int] = []

        def recording_kill(pgid: int) -> None:
            kills.append(pgid)
            os.killpg(pgid, signal.SIGKILL)

        monkeypatch.setattr(rundir, "_kill_group", recording_kill)

        report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

        assert kills == [group], report
        assert report["killed"] == [{"run": run["run"], "pgid": group}]
        assert not run["path"].exists()
        # neither the dir nor the group survives: the group kill is what makes the second half true
        assert child.wait(2.0) == -signal.SIGKILL
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(2.0)


def test_reap_skips_a_reused_group_leader(pool, monkeypatch):
    """A recorded group whose leader's token no longer matches kills nothing and records why: killing a
    stranger is worse than leaving one orphan (§2.5's ``group_kill_skipped: reuse``)."""
    run = _make_run(pool, pid=999_301, deadline=time.time() - 1, launched=True,
                    pgid=os.getpid(), pgid_start="proc:1")
    kills: list[int] = []
    monkeypatch.setattr(rundir, "_kill_group", kills.append)

    report = rundir.reap(now_wall=time.time(), now_mono=time.monotonic())

    assert kills == []
    assert report["group_kill_skipped"] == [{"run": run["run"], "why": "reuse", "pgid": os.getpid()}]
    assert not run["path"].exists()


# --- the kept prune: newest-dir prohibition > 7-day rule > cap (§5.11) ------------------------------


@pytest.fixture
def sizes(monkeypatch):
    """The prune's measurement: each dir *reads* the size the case gives it, so the cap arithmetic under
    test is the shipped arithmetic and only the volume is faked."""
    table: dict[str, int] = {}
    monkeypatch.setattr(rundir, "_dir_mb", lambda path: table.get(path.name, 0))
    return table


def _kept(pool: Path, run: str, *, started: float) -> Path:
    path = pool / "kept" / run
    path.mkdir(parents=True)
    (path / "run.json").write_text(json.dumps({"run": run, "started": int(started), "kind": "kept"}))
    return path


def test_the_kept_prune_fires(pool, sizes):
    """Oldest-``started`` first until under the cap; a 7-day-old dir drops regardless of the cap; and
    the newest dir is never dropped. The precedence is the page's, read in that order (C-5)."""
    now = time.time()
    for run, age in (("run-a", 300), ("run-b", 200), ("run-c", 100)):
        _kept(pool, run, started=now - age)
        sizes[run] = 2_000
    ancient = _kept(pool, "run-ancient", started=now - 30 * 24 * 3600)
    newest = _kept(pool, "run-newest", started=now - 10)
    sizes["run-ancient"], sizes["run-newest"] = 50, 200

    report = rundir.prune(now=now)

    dropped = {entry["run"] for entry in report["dropped"]}
    # (2) the age rule outranks the cap: this one goes although 4,250 MiB would not have needed it
    assert {"run": "run-ancient", "reason": "7 days", "size_mb": 50} in report["dropped"]
    # (3) then the cap, oldest-``started`` first, stopping as soon as it is under
    assert dropped >= {"run-a"}
    assert "run-newest" not in dropped and newest.is_dir() and not ancient.exists()
    assert report["kept"] == ["run-c", "run-newest"], report
    assert report["used_mb"] == 2_200 <= rundir.PoolConfig().kept_mb
    assert report["over_charge"] == []


def test_the_kept_prune_never_drops_the_newest_dir(pool, sizes):
    """The prohibition outranks both: with every dir older than seven days a machine idle for eight days
    keeps exactly one dir, not none — and it is the newest."""
    now = time.time()
    for run in ("run-old-a", "run-old-b", "run-old-c"):
        _kept(pool, run, started=now - 8 * 24 * 3600)
        sizes[run] = 1_000

    report = rundir.prune(now=now)

    assert report["kept"] == ["run-old-c"]
    assert (pool / "kept" / "run-old-c").is_dir()
    assert not (pool / "kept" / "run-old-a").exists() and not (pool / "kept" / "run-old-b").exists()


def test_the_prune_keeps_an_over_charge_dir_and_records_it(pool, sizes):
    """A kept dir over its charge is the evidence of §2.4's enforcement hole: the prune keeps it, sets
    ``over_charge`` in *that dir's own* ``run.json`` with the measured size, and reports the reason —
    the one case the page calls a reported non-convergence rather than a failure (C-5, B-2)."""
    now = time.time()
    _kept(pool, "run-older", started=now - 120)
    newest = _kept(pool, "run-newest", started=now - 60)
    sizes["run-older"], sizes["run-newest"] = 10, 5_000

    report = rundir.prune(now=now)

    assert report["over_charge"] == [{"run": "run-newest", "measured_mb": 5_000}]
    record = json.loads((newest / "run.json").read_text())
    assert record["over_charge"] == {"measured_mb": 5_000, "charge_mb": 3_524, "kept_mb": 4_096,
                                     "at": int(now)}
    assert newest.is_dir()
    assert not (pool / "kept" / "run-older").exists()


# --- the pool cap, and the config that must add up (§5.11) -----------------------------------------


def test_the_pool_config_must_add_up():
    """Every refusing combination refuses at start and names the numbers: a cap that is not the cap it
    claims, a ``kept_mb`` below one charge (so one kept dir could break ``kept/`` alone), and a zeroed
    knob each."""
    with pytest.raises(rundir.PoolConfigRefused) as too_big:
        rundir.PoolConfig(pool_gb=1).check()
    assert "10240 MiB > DX_TMP_POOL_GB 1 = 1024 MiB" in str(too_big.value)

    with pytest.raises(rundir.PoolConfigRefused) as thin:
        rundir.PoolConfig(kept_mb=2048, pool_gb=8).check()
    assert "2048" in str(thin.value) and "3524" in str(thin.value)

    with pytest.raises(rundir.PoolConfigRefused) as zeroed:
        rundir.PoolConfig(slots=0).check()
    assert "DX_POOL_SLOTS must be positive, not 0" in str(zeroed.value)

    with pytest.raises(rundir.PoolConfigRefused) as entries:
        rundir.PoolConfig(run_tmp_entries=0).check()
    assert "DX_RUN_TMP_ENTRIES must be positive, not 0" in str(entries.value)

    rundir.PoolConfig().check()  # the shipped defaults add up
    assert rundir.PoolConfig().charge_mb == 3_524
    assert rundir.PoolConfig().slots * 1024 + 4096 == 10_240 == rundir.PoolConfig().pool_gb * 1024


def test_the_pool_cap_holds(pool, monkeypatch):
    """``slots`` runs take slots and the next refuses ``PoolBusy`` naming the live ones: the machine's
    concurrency is the cap, and a closing run releases its slot (§5.11, condition 1)."""
    monkeypatch.setenv("DX_POOL_SLOTS", "2")
    first, second = rundir.open(kind="cap-a"), rundir.open(kind="cap-b")
    with pytest.raises(rundir.PoolBusy) as busy:
        rundir.open(kind="cap-c")
    assert "all 2 pool slots are held by live runs" in str(busy.value)
    assert first.run in str(busy.value) and second.run in str(busy.value), str(busy.value)
    assert (pool / first.run).is_dir() and (pool / second.run).is_dir()

    first.close()
    third = rundir.open(kind="cap-d")
    assert third.run not in (first.run, second.run)
    third.close()
    second.close()
    assert not (pool / first.run).exists() and not (pool / second.run).exists()


# --- the sampler: ceilings before the quota, and both units (§5.14) --------------------------------


def _measure(monkeypatch, used_mb: int, entries: int = 0, sizes: dict[str, int] | None = None) -> None:
    """The measurement seam: one ``Usage`` shaped exactly as ``_usage`` returns it, so the only faked
    thing is the volume's answer and every comparison is the shipped one."""
    measured = rundir.Usage(used_mb=used_mb, entries=entries,
                            sizes=dict(sizes if sizes is not None else {"graph.dot": used_mb}))
    monkeypatch.setattr(rundir, "_usage", lambda path: measured)


def test_the_ceiling_fires_before_the_quota(pool, monkeypatch):
    """A declared 512 MB ceiling under a 1 GiB quota refuses ``GraphTooLarge`` with both numbers, not
    ``DiskQuota``: the ordering is the mechanism, and the named cap keeps its own name."""
    run = rundir.open(kind="graph")
    rundir.ceiling("graph.dot", 512 * MiB, run=run)
    kills: list[int] = []
    monkeypatch.setattr(rundir, "_kill_group", kills.append)
    _measure(monkeypatch, 600)

    answer = next(a for a in rundir.Sampler().tick() if a["run"] == run.run)

    assert answer["crossed"] == "GraphTooLarge", answer
    assert "600" in answer["refusal"] and "512" in answer["refusal"]
    assert "1024" in answer["refusal"]  # the quota is named as *not* the one crossed
    # no checker was launched, so the crossing is not attributable: nothing was killable
    assert kills == [] and answer["engine_writer"] is True
    assert rundir.stop_admissions() == {run.run: "engine_writer"}

    run.close()
    assert rundir.stop_admissions() == {}


def test_a_declared_ceiling_that_cannot_fit_is_refused_before_the_launch(pool, monkeypatch):
    """300 MB left of a 1 GiB run and a 512 MB ceiling: refused ``CeilingDoesNotFit`` naming 512 and
    300, *before* any checker process exists, and with ``run_dir_kept: false`` (§5.14)."""
    run = rundir.open(kind="graph")
    _measure(monkeypatch, 724)
    execs: list[tuple] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: execs.append(a))

    with pytest.raises(rundir.CeilingDoesNotFit) as refused:
        rundir.ceiling("graph.dot", 512 * MiB, run=run)

    text = str(refused.value)
    assert "CeilingDoesNotFit" in text and "512" in text and "300" in text, text
    assert refused.value.ceiling_mb == 512 and refused.value.remaining_mb == 300
    assert refused.value.run_dir_kept is False and refused.value.run_dir == str(run.path)
    assert run.result == {"run": run.run, "run_dir": str(run.path), "run_dir_kept": False}
    assert run.closed and not run.path.exists()
    assert execs == []
    assert list((pool.parent / "home" / "runs").glob("*.json")) == []


def test_the_sampler_rewrites_used_every_tick(pool, monkeypatch):
    """Phase A leaves ``used`` at zero until this exists: every tick rewrites it with the bytes just
    measured, and that one write is what makes the admission's Σ_live readable from another process."""
    run = rundir.open(kind="sampled")
    index = pool.parent / "home" / "runs" / f"{os.getpid()}-{run.run}.json"
    assert json.loads(index.read_text())["used"] == 0

    _measure(monkeypatch, 900)
    rundir.Sampler().tick()

    assert json.loads(index.read_text())["used"] == 900
    assert rundir.live() == [{"run": run.run, "used_mb": 900, "entries": 0, "rate_mbps": 0.0}]

    run.close()
    assert rundir.live() == []
    assert not index.exists()


def test_the_sampler_counts_entries_as_their_own_unit(pool, monkeypatch):
    """Bytes cannot see 538,383 near-empty dirs, so entries are a bound of their own — and a crossing
    that is not attributable to a live checker names itself ``engine_writer`` (§2.4's second answer)."""
    run = rundir.open(kind="entries")
    _measure(monkeypatch, 1, entries=11)

    answer = next(a for a in rundir.Sampler(rundir.PoolConfig(run_tmp_entries=10)).tick()
                  if a["run"] == run.run)

    assert answer["crossed"] == "TooManyEntries", answer
    assert "11" in answer["refusal"] and "10" in answer["refusal"]
    assert answer["engine_writer"] is True
    run.close()


def test_the_sampler_kills_the_recorded_group_and_keeps_the_answer(pool, monkeypatch):
    """A crossing attributable to a live checker kills *that* group and the engine stays up: the refusal
    is the answer, which is ``memguard``'s shape inverted on purpose (§2.4)."""
    run = rundir.open(kind="quota")
    recorder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                start_new_session=True)
    try:
        group = os.getpgid(recorder.pid)
        rundir.launched(group, run=run)
        kills: list[int] = []
        monkeypatch.setattr(rundir, "_kill_group", kills.append)
        _measure(monkeypatch, 1_200)

        answer = next(a for a in rundir.Sampler().tick() if a["run"] == run.run)

        assert answer["crossed"] == "DiskQuota", answer
        assert answer["killed"] == group and kills == [group]
        assert "1200" in answer["refusal"] and "1024" in answer["refusal"]
        assert answer["engine_writer"] is False
        assert rundir.stop_admissions() == {}
    finally:
        if recorder.poll() is None:
            recorder.kill()
            recorder.wait(2.0)
        run.close()


# --- the record phase A left two fields short (§2.5) -----------------------------------------------


def test_run_json_is_complete_at_open_and_at_launch(pool):
    """``start`` is the owner's start token, so the index's triple test has something to compare on; and
    the launch rewrites the whole record atomically with the group reap is allowed to kill."""
    run = rundir.open(kind="record")
    record = json.loads((run.path / "run.json").read_text())
    assert record["start"] == rundir._process_start(os.getpid())
    assert record["launched"] is False and record["pgid"] is None and record["pgid_start"] is None

    rundir.launched(os.getpid(), run=run)

    record = json.loads((run.path / "run.json").read_text())
    entry = json.loads((pool.parent / "home" / "runs" / f"{os.getpid()}-{run.run}.json").read_text())
    assert record["launched"] is True and record["pgid"] == os.getpid()
    assert record["pgid_start"] == rundir._process_start(os.getpid())
    assert {key: entry[key] for key in record} == record
    assert entry["charge"] == 3_524 and entry["used"] == 0
    run.close()


# --- the fail-closed paths, each named inside a ``pytest.raises`` (GOVERNANCE Rule 2, §5.18) --------


@pytest.fixture
def locked_out(tmp_path):
    """``locks/`` is not a directory, so every take inside it gets the non-contention ``OSError`` §5.18
    is about: ``mkdir`` and ``open`` both fail with ``ENOTDIR``. A directory mode does not bite for
    root, and passing there would grade nothing, so the refusal is provoked by the path itself — what is
    under test is "anything but a clean take refuses", never the errno's number."""
    locks = tmp_path / "home" / "locks"
    locks.parent.mkdir(parents=True, exist_ok=True)
    locks.write_text("not a lock directory\n")
    return locks


def test_an_unwritable_lock_dir_refuses_the_run(pool, locked_out):
    """``rundir.open()`` refuses ``PoolUnavailable`` and creates no run dir — before anything exists at
    all — and so do the slot take, ``admit.lock``, ``prune.lock`` and ``reap()``: a bound that fails
    open is not a bound (§5.18, condition 3). Fails when a take is replaced by ``heavy_slot``'s
    fail-open idiom."""
    with pytest.raises(rundir.PoolUnavailable):
        rundir.open(kind="locked")
    assert list(pool.glob("run-*")) == []

    with pytest.raises(rundir.PoolUnavailable):
        rundir._take_slot(rundir.PoolConfig())

    with pytest.raises(rundir.PoolUnavailable):
        with rundir._admit_lock():
            pass

    with pytest.raises(rundir.PoolUnavailable):
        with rundir._file_lock("prune.lock"):
            pass

    with pytest.raises(rundir.PoolUnavailable):
        rundir.reap()

    assert locked_out.is_file() and list(pool.glob("run-*")) == []


def test_a_pool_that_is_not_ours_is_refused(pool):
    """A non-empty pool with no ``.pool`` marker is another tool's temp dir: refused, not adopted, so
    no run opens there and reap sweeps nothing there (§2.5)."""
    (pool / "someone-elses-work").mkdir()
    with pytest.raises(rundir.PoolNotOwned):
        rundir._ensure_pool()
    assert list(pool.glob("run-*")) == []


def test_a_run_id_that_will_not_be_unique_is_refused(pool, monkeypatch):
    """``mkdir`` refuses the id three times: uniqueness is enforced by its atomicity, not argued by
    probability — and the refusal is ``RunIdCollision`` rather than a loop (§2.5, condition 7)."""
    rundir._ensure_pool()  # the pool exists before ``mkdir`` is made to fail, so nothing else can
    monkeypatch.setattr(os, "mkdir", lambda *a, **k: (_ for _ in ()).throw(FileExistsError(a)))
    with pytest.raises(rundir.RunIdCollision):
        rundir.open(kind="collision")
    with pytest.raises(rundir.RunIdCollision):
        rundir._publish(rundir.PoolConfig(), "collision", rundir.DEADLINE_S,
                        rundir.Demand(live_mb=0, charge_mb=3524, kept_mb=0, host_reserve_mb=0))
    assert list(pool.glob("run-*")) == []



# --- phase C: the module wired into the engine, and the three static lists ---------------------------

#: The three primitives the census is held against, and the tempfile constructors whose ``prefix=`` the
#: sweep must know. The lists below are keyed by (file, enclosing def, callee or prefix) rather than by
#: line, because a line-keyed list rots on the next edit above it and what must be noticed is a *site*,
#: which is a call in a function; a count in the value is the second site of the same kind in one def.
_SRC = Path(__file__).resolve().parent.parent / "src" / "deixon_engine"
_SPAWN_CALLS = {"subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_output",
                "subprocess.check_call", "os.system", "os.popen"}
_TEMP_CALLS = {"mkdtemp", "mkstemp", "TemporaryDirectory", "NamedTemporaryFile"}

#: The 32 runtime ``tempfile`` call sites in ``src/``, by (file, def, prefix): the 37 calls that pass a
#: prefix or a dir, minus the 5 that pass ``dir=`` (those write where they are told, not in the temp:
#: ``go.py:83``, ``rawcache.py:110``, ``folder.py:166,187`` and ``process.py``'s ``dxe-launcher-``).
#: 30 distinct prefixes over 32 sites, because ``dxe-apalache-`` and ``golden-p5-`` are used twice.
TEMP_SITES = {
    ("checker/alloy.py", "run_alloy_text", "dxe-als-"): 1,
    ("checker/apalache.py", "run_apalache", "dxe-apalache-"): 1,
    ("checker/graph.py", "state_graph", "dxe-graph-"): 1,
    ("checker/process.py", "run", "dxe-jvm-"): 1,
    ("checker/tlc.py", "run_tlc", "dxe-tlc-"): 1,
    ("compose/check.py", "check_module_spec", "dxe-mod-"): 1,
    ("compose/check.py", "module_complete_schedule", "dxe-ctl-"): 1,
    ("compose/composition.py", "check_assumption", "dxe-assume-"): 1,
    ("compose/interfaces.py", "check_refinement", "dxe-ref-"): 1,
    ("confirm.py", "_pause_needed.check", "dxe-pause-"): 1,
    ("confirm.py", "_step_possible", "dxe-step-"): 1,
    ("confirm.py", "_tlc_loop_ids", "dxe-loop-"): 1,
    ("confirm.py", "_whole_calls_kind_.check", "dxe-kind-"): 1,
    ("falsify.py", "run_variant", "dxe-var-"): 1,
    ("gates.py", "_run_apalache_path", "dxe-apalache-"): 1,
    ("guard/hook.py", "fill_cache", "dxe-cache-"): 1,
    ("guard/hook.py", "parent_store", "dxe-golden-"): 1,
    ("guard/hook.py", "touched_section", "dxe-touched-"): 1,
    ("guard/jit.py", "approve", "golden-p5-"): 1,
    ("guard/jit.py", "review", "golden-review-"): 1,
    ("guard/jit.py", "run", "golden-p5-"): 1,
    ("judge/__init__.py", "_run_command", "dx-judge-"): 1,
    ("platform_library.py", "verify_entry", "dxe-plat-"): 1,
    ("refine/behaviour.py", "_run", "dxe-beh-"): 1,
    ("refine/behaviour.py", "unstated_guards", "dxe-guard-"): 1,
    ("repro.py", "_SpecOrders._check", "dxe-order-"): 1,
    ("repro.py", "_in_child", "dxe-replay-"): 1,
    ("repro_java.py", "replay", "dxe-jreplay-"): 1,
    ("review/bothsides.py", "diff_check_slice", "dxe-bothsides-"): 1,
    ("review/diff.py", "_refinement_under", "dxe-rev-"): 1,
    ("review/diff.py", "review_git", "dxe-review-"): 1,
    ("workflow/grounding.py", "_golden_auto", "dxe-gold-"): 1,
}

#: ``dxe-launcher-`` belongs to the one ``dir=`` site (``process.py:_build_launcher``), which writes in the
#: checker registry beside the class it compiles. It is in the swept list anyway, for a 0.6.0-era dir that
#: site could leave in the ambient temp, and it is named here so the equality below cannot hide it.
_LAUNCHER_PREFIX = "dxe-launcher-"

#: The 19 AST-visible spawn sites, by (file, def, callee), each with the reason it carries — the design's
#: twenty minus the supervisor's literal, which no scan sees and the lint below declares by name.
#: ``subprocess.run`` twice in one def is a count of two, so a third cannot hide behind the first two.
SPAWN_SITES = {
    ("checker/process.py", "_run", "subprocess.Popen"):
        (1, "the checker child: env=child_env(), launched(pgid), the run's temp"),
    ("checker/process.py", "_process_start", "subprocess.run"):
        (1, "ps -o lstart=: reads a start token, writes no temp"),
    ("diagnostics/github.py", "_run", "subprocess.run"):
        (1, "gh: a query, writes no temp"),
    ("driver/identity.py", "_git_email", "subprocess.run"):
        (2, "git config reads twice: no temp of its own"),
    ("guard/hook.py", "_git", "subprocess.run"):
        (1, "git: a read, writes no temp"),
    ("guard/hook.py", "_export", "subprocess.run"):
        (1, "git archive into a dir the caller named: no temp of its own"),
    ("guard/jit.py", "_git", "subprocess.run"):
        (1, "git: a read, writes no temp"),
    ("guard/jit.py", "_export", "subprocess.run"):
        (1, "git archive into a dir the caller named: no temp of its own"),
    ("index/go.py", "helper", "subprocess.run"):
        (1, "go build: env=child_env(), GOTMPDIR so the toolchain writes in the run dir"),
    ("index/lean.py", "_ensure_build", "subprocess.run"):
        (1, "lake build in a test fixture no product path calls: _ensure_build's own docstring says so"),
    ("judge/__init__.py", "_run_command", "subprocess.run"):
        (1, "a judge CLI the person configured, in an empty folder the engine hands it: the design's exclusion"),
    ("repro.py", "_in_child", "subprocess.Popen"):
        (1, "the replay child: env=child_env(), the run's temp"),
    ("review/bothsides.py", "_export", "subprocess.run"):
        (1, "git archive into a dir the caller named: no temp of its own"),
    ("review/diff.py", "review_git", "subprocess.run"):
        (1, "git: a read, writes no temp"),
    ("survey/census.py", "_git", "subprocess.run"):
        (1, "git: a read, writes no temp"),
    ("survey/hunt.py", "git_commit", "subprocess.run"):
        (1, "git rev-parse: a read, writes no temp"),
    ("survey/slices.py", "_Blobs.__init__", "subprocess.Popen"):
        (1, "git cat-file --batch: a pipe read, writes no temp"),
    ("survey/slices.py", "_git", "subprocess.run"):
        (1, "git: a read, writes no temp"),
}

#: ``checker/process.py:130`` at ``3e32635``: the supervisor literal's ``Popen``. It moves when the module
#: above the literal is edited, so the lint checks the literal's own parse against this one number — a
#: second spawn inside the one literal the engine runs as source fails here instead of shipping unseen.
_SUPERVISOR_SPAWN_LINE = 142

#: Every ``threading.Thread`` in ``src/``, with the reason it is allowed to be outside the run's context.
THREAD_SITES = {
    ("memguard.py", "start", "threading.Thread"):
        (1, "the memory ceiling's watcher: sleeps and reads peak RSS, creates no file"),
    ("progress.py", "Tracker.start_heartbeat", "threading.Thread"):
        (1, "the progress heartbeat: reads this process's counters, creates no file"),
    ("repro.py", "child_main", "threading.Thread"):
        (1, "the replay watchdog inside the child: builds a record from thread stacks, no temp"),
    ("rundir.py", "Sampler.start", "threading.Thread"):
        (1, "the sampler: walks the runs it holds, never resolves tempdir(), creates no file"),
}


def _dotted(node: ast.AST) -> str | None:
    """``subprocess.run`` for an attribute call, ``mkdtemp`` for a bare name, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _owners(tree: ast.AST) -> dict[int, str]:
    """``{id(call node): 'Cls.method' | 'function' | '<module>'}`` — which def a call sits in."""
    out: dict[int, str] = {}

    def walk(node: ast.AST, path: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = path
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{path}.{child.name}" if path else child.name
            if isinstance(child, ast.Call):
                out[id(child)] = path or "<module>"
            walk(child, name)

    walk(tree, "")
    return out


def _call_sites(pred) -> list[tuple[str, str, ast.Call]]:
    """Every call in ``src/`` that ``pred`` accepts: (file, enclosing def, the call node).

    AST-parsed, so text that is not a call is not one — a spawn inside a string literal is invisible here,
    which is why the spawn lint declares the supervisor's own ``Popen`` by name, and a generated template's
    ``TemporaryDirectory()`` is not a site at all."""
    found: list[tuple[str, str, ast.Call]] = []
    for path in sorted(_SRC.rglob("*.py")):
        rel = str(path.relative_to(_SRC))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        owners = _owners(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and pred(node):
                found.append((rel, owners.get(id(node), "<module>"), node))
    return found


def _temp_sites() -> list[tuple[str, str, ast.Call]]:
    return _call_sites(lambda n: (_dotted(n.func) or "").split(".")[-1] in _TEMP_CALLS)


def _spawn_sites() -> list[tuple[str, str, ast.Call]]:
    return _call_sites(lambda n: (_dotted(n.func) or "") in _SPAWN_CALLS
                       or (_dotted(n.func) or "").startswith(("os.exec", "os.spawn")))


def _thread_sites() -> list[tuple[str, str, ast.Call]]:
    return _call_sites(lambda n: (_dotted(n.func) or "") in ("threading.Thread", "Thread"))


def test_every_temp_prefix_is_in_the_swept_list():
    """A new temp prefix escaping the sweep fails here (§5.9, condition 6).

    The list the sweep walks (``process._TEMP_PREFIXES``) is held equal to the call sites: every prefix the
    32 runtime ``tempfile`` sites pass must be swept, nothing else may be, and a new site — or a bare
    ``mkdtemp()`` with no prefix at all, which no sweep could ever find — fails the scan."""
    from deixon_engine.checker import process as proc

    found: Counter = Counter()
    unprefixed: list[str] = []
    for rel, owner, node in _temp_sites():
        keywords = {k.arg: k.value for k in node.keywords if k.arg}
        if "dir" in keywords:                       # writes where it is told, not in the temp
            continue
        prefix = keywords.get("prefix")
        prefix = prefix.value if isinstance(prefix, ast.Constant) and isinstance(prefix.value, str) else None
        if prefix is None:
            unprefixed.append(f"{rel}:{node.lineno} in {owner}")
            continue
        found[(rel, owner, prefix)] += 1

    assert found == Counter(TEMP_SITES), (found - Counter(TEMP_SITES), Counter(TEMP_SITES) - found)
    assert sum(found.values()) == 32
    assert unprefixed == [], f"a temp site with no prefix the sweep could know: {unprefixed}"

    prefixes = {key[2] for key in found}
    assert len(prefixes) == 30
    assert set(proc._TEMP_PREFIXES) == prefixes | {_LAUNCHER_PREFIX}
    assert len(proc._TEMP_PREFIXES) == 31


def test_the_sweep_takes_the_ambient_temp_not_the_run(pool, volume):
    """The sweep sweeps the ambient temp, never the binding (§2.7).

    ``tempfile.gettempdir()`` is the run's dir once the shim is installed, so a sweep that asked it would
    sweep the run dir and nothing else, and the 0.6.0-era dirs outside the pool — the only reason the sweep
    exists — would never be reached again. Both directions are asserted: the stale dir in the *ambient* temp
    goes, and the stale-looking one inside the *run* dir stays, because a run's clutter is the sampler's and
    the keep policy's, not an age sweep's."""
    from deixon_engine.checker import process as proc

    run = rundir.open(kind="sweep")
    stale = time.time() - (proc.MAX_TIMEOUT + 3600)
    name = f"{_LAUNCHER_PREFIX}{os.getpid()}-sweep-probe"
    outside = Path(rundir.ambient_temp()) / name
    inside = run.path / name
    try:
        for path in (outside, inside):
            path.mkdir(parents=True, exist_ok=True)
            os.utime(path, (stale, stale))
        assert tempfile.gettempdir() == str(run.path)

        proc._remove_stale_temp(time.time())

        assert not outside.exists(), "the ambient temp's stale dir was not swept"
        assert inside.exists(), "the sweep followed the run binding into the run dir"
    finally:
        shutil.rmtree(outside, ignore_errors=True)
        run.close()


def test_every_spawn_site_is_declared():
    """A child the engine spawns is declared, and the three that run product code carry the run env (§5.20).

    Three assertions over one list — the design's (a), (b) and (c): the AST scan equals the 19 declared call
    sites, so a twentieth anywhere in real code fails; the supervisor's own ``Popen`` inside the
    ``_SUPERVISOR`` string literal is asserted by name, because no AST scan can see it and it *is* the
    process that runs the checker; and a text scan for the exact spelling ``subprocess.Popen(`` equals five,
    which is the one spelling an AST scan misses inside a string."""
    from deixon_engine.checker import process as proc

    found: Counter = Counter()
    for rel, owner, node in _spawn_sites():
        found[(rel, owner, _dotted(node.func))] += 1

    declared = Counter({key: count for key, (count, _why) in SPAWN_SITES.items()})
    assert found == declared, (found - declared, declared - found)
    assert sum(declared.values()) == 19
    for key, (_count, why) in SPAWN_SITES.items():
        assert why.strip(), f"{key} is declared with no reason"

    # (b) the one spawn no AST scan sees: the literal's own text, parsed, holds exactly this call
    source = ast.parse(Path(proc.__file__).read_text(encoding="utf-8"))
    literal_start = next(node.lineno for node in ast.walk(source)
                         if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "_SUPERVISOR")
    spawns = [node for node in ast.walk(ast.parse(proc._SUPERVISOR))
              if isinstance(node, ast.Call) and _dotted(node.func) in _SPAWN_CALLS]
    assert len(spawns) == 1, [f"line {literal_start + n.lineno - 1}" for n in spawns]
    assert _dotted(spawns[0].func) == "subprocess.Popen", _dotted(spawns[0].func)
    assert literal_start + spawns[0].lineno - 1 == _SUPERVISOR_SPAWN_LINE

    # (c) the spelling an AST scan cannot see: five occurrences of the exact literal text
    text_sites = [f"{path.relative_to(_SRC)}:{number}"
                  for path in sorted(_SRC.rglob("*.py"))
                  for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
                  if "subprocess.Popen(" in line]
    assert len(text_sites) == 5, text_sites

    # and the three that run product code or resolve a temp of their own carry the env, by name
    for key, env_call in ((("checker/process.py", "_run"), "_child_env"),
                          (("repro.py", "_in_child"), "child_env"),
                          (("index/go.py", "helper"), "child_env")):
        sites = [node for rel, owner, node in _spawn_sites() if (rel, owner) == key]
        assert len(sites) == 1, key
        keywords = {k.arg: k.value for k in sites[0].keywords if k.arg}
        assert "env" in keywords, f"{key} drops the run env"
        assert (_dotted(keywords["env"].func) or "").endswith(env_call), key


def test_every_thread_spawn_site_is_declared():
    """Every ``threading.Thread`` in ``src/`` is declared with its reason, the sampler included (§5.17).

    A thread does not inherit a context, so inside one ``tempdir()`` is the ambient temp: the thread list is
    the boundary §2.2 states, and a thread that wrote temp without being on this list would escape the run."""
    found: Counter = Counter()
    for rel, owner, node in _thread_sites():
        found[(rel, owner, _dotted(node.func))] += 1

    declared = Counter({key: count for key, (count, _why) in THREAD_SITES.items()})
    assert found == declared, (found - declared, declared - found)
    assert sum(declared.values()) == 4
    for key, (_count, why) in THREAD_SITES.items():
        assert why.strip(), f"{key} is declared with no reason"
    assert ("rundir.py", "Sampler.start", "threading.Thread") in declared


# --- phase C: the call sites, each one asserted where it is wired -----------------------------------


def _tool(body):
    """A stand-in tool registered through the real ``_needs_run``, so what is graded is the shipped decorator.

    The run's ``kind`` is the function's own name, which is what ``_needs_run`` records for a real tool."""
    from deixon_engine.mcp import server as server_mod
    return server_mod._needs_run()(body)


def test_a_tool_call_opens_a_run_and_closes_it(pool, volume, tmp_path):
    """``_needs_run`` gives the call a run dir and closes it on the way out (§2.2).

    The run is the call's, not the process's: inside the body ``tempfile.gettempdir()`` is the run's dir and
    the context holds the run; after a normal return nothing is bound again, the dir is gone (done), and no
    index entry is left behind. A path that is not a directory passes ``require_run``, so the gate is not
    what is under test here — the open and the close are."""
    missing = str(tmp_path / "no-such-tree")
    seen: dict[str, object] = {}

    def tool(root: str) -> dict:
        seen["dir"] = tempfile.gettempdir()
        seen["run"] = rundir.current()
        (Path(tempfile.gettempdir()) / "scratch.txt").write_text("x")
        return {"ok": True}

    wrapped = _tool(tool)
    assert wrapped(missing) == {"ok": True}

    run = seen["run"]
    assert run is not None and rundir.tempdir() != str(run.path)
    assert seen["dir"] == str(run.path)
    assert run.kind == "tool" and run.run.startswith("run-")
    assert not run.path.exists()
    assert list((pool.parent / "home" / "runs").glob("*.json")) == []
    assert list(pool.glob("run-*")) == []

    async def atool(root: str) -> dict:
        seen["async_dir"] = tempfile.gettempdir()
        seen["async_run"] = rundir.current()
        return {"ok": True}

    assert asyncio.run(_tool(atool)(missing)) == {"ok": True}
    assert seen["async_dir"] == str(seen["async_run"].path)
    assert not seen["async_run"].path.exists()


def test_a_refusal_leaves_by_the_one_funnel_with_its_run_dir(pool, volume, tmp_path):
    """``_refusal`` closes the run with the exception's text, *then* adds ``run_dir`` (§2.3).

    The order is the mechanism: if the body carried ``run_dir`` first, every refusal would cite its own run
    and keep rule 2 would keep all of them. So a refusal whose text names nothing of the run is discarded and
    says so, and one whose text cites the run dir (or its id) is kept — and in both cases the person sees
    where the scratch went."""
    from deixon_engine.mcp import server as server_mod

    def plain(root: str) -> dict:
        """One of the 109 call sites' shape: catch the refusal, return ``_refusal(exc)``."""
        try:
            raise rundir.Refusal("kettle: no water in it")
        except rundir.Refusal as refused:
            return server_mod._refusal(refused)

    def citing(root: str) -> dict:
        try:
            raise rundir.Refusal(f"DiskQuota: {tempfile.gettempdir()}/graph.dot is 1200 MiB over 1024 MiB")
        except rundir.Refusal as refused:
            return server_mod._refusal(refused)

    refused = _tool(plain)(str(tmp_path / "no-such-tree"))
    assert refused["refused"] == "Refusal" and refused["reason"] == "kettle: no water in it"
    assert refused["run_dir_kept"] is False
    assert not Path(refused["run_dir"]).exists()
    assert rundir.current() is None

    kept = _tool(citing)(str(tmp_path / "no-such-tree"))
    assert kept["run_dir_kept"] is True
    assert Path(kept["run_dir"]).parent == pool / "kept"
    assert (Path(kept["run_dir"]) / "run.json").exists()

    # with no run bound the funnel adds nothing, which is every tool outside ``_needs_run``
    assert set(server_mod._refusal(rundir.Refusal("plain"))) == {"refused", "reason"}


def test_main_reaps_and_starts_the_sampler(pool, volume, monkeypatch):
    """``main()`` installs the two process-level pieces beside ``memguard.start()`` (§2.4, §2.5)."""
    from deixon_engine import memguard
    from deixon_engine.mcp import server as server_mod

    order: list[str] = []

    class FakeServer:
        def run(self, transport: str) -> None:
            order.append(transport)

    monkeypatch.setattr(memguard, "start", lambda: order.append("memguard"))
    monkeypatch.setattr(rundir, "reap", lambda **kw: order.append("reap") or {})
    monkeypatch.setattr(rundir, "start_sampler", lambda *a, **k: order.append("sampler"))
    monkeypatch.setattr(server_mod, "build_server", lambda **kw: FakeServer())

    server_mod.main()

    assert order == ["memguard", "reap", "sampler", "stdio"]


def test_an_engine_side_crossing_stops_the_next_admission(pool, monkeypatch):
    """The sampler sets ``stop_admissions`` and the admission *reads* it (§2.4, A-5).

    A crossing with no live checker group is an engine-side writer: there is nothing to kill, so the only
    answer left is to stop compounding it — and that answer is a read across threads, which is what makes it
    a bound rather than a note. The run's own next open is refused ``DiskQuota`` naming it, and closing the
    run lifts it."""
    run = rundir.open(kind="engine-writer")
    try:
        _measure(monkeypatch, 1_200)

        answer = next(a for a in rundir.Sampler().tick() if a["run"] == run.run)
        assert answer["engine_writer"] is True and answer["crossed"] == "DiskQuota"
        assert rundir.stop_admissions() == {run.run: "engine_writer"}

        with pytest.raises(rundir.DiskQuota) as stopped:
            rundir.open(kind="next")
        assert stopped.value.engine_writer is True
        assert stopped.value.stopped == run.run
        assert run.run in str(stopped.value)
        # the read is the admission's own, not the loop's: ``_admit`` refuses by name
        with pytest.raises(rundir.DiskQuota):
            rundir._admit(rundir.PoolConfig(), "next", rundir.DEADLINE_S)
        assert list(pool.glob("run-*")) == [run.path]
    finally:
        run.close()                 # a failed assertion must not leave a live binding for the next test
    assert rundir.stop_admissions() == {}
    after = rundir.open(kind="after-close")
    after.close()


def test_the_graph_declares_its_ceiling_before_tlc_starts(pool, tmp_path, monkeypatch):
    """``state_graph`` registers ``max_dot_bytes`` before it launches TLC (§2.4).

    The ceiling is on the run's record when the checker is launched, so the pre-launch fit has already
    refused a run that cannot hold the dump, and a crossing during the write is the graph's own
    ``GraphTooLarge`` rather than the aggregate quota."""
    from deixon_engine.checker import graph as graph_mod

    module = tmp_path / "Tiny.tla"
    module.write_text("---- MODULE Tiny ----\n====\n")
    cfg = tmp_path / "Tiny.cfg"
    cfg.write_text("SPECIFICATION Spec\n")
    run = rundir.open(kind="graph")

    seen: dict[str, object] = {}

    def fake_run(cmd, *, timeout, cwd):
        seen["ceilings"] = dict(run.record.get("ceilings") or {})
        seen["sawn_dot"] = (Path(cwd) / "graph.dot").write_text("digraph g { }\n")

        class Result:
            timed_out, exit_code, stdout, stderr = False, 0, "", ""

        return Result()

    monkeypatch.setattr(graph_mod, "java", lambda: "java")
    monkeypatch.setattr(graph_mod, "jar", lambda name: tmp_path / "tla2tools.jar")
    monkeypatch.setattr(graph_mod, "_library", lambda library: [])
    monkeypatch.setattr(graph_mod, "run", fake_run)

    try:
        graph_mod.state_graph(module, cfg, max_dot_bytes=512 * MiB)
        assert seen["ceilings"] == {"max_dot_bytes": 512 * MiB}, seen
    finally:
        run.close()                 # a failed assertion must not leave a live binding for the next test


def test_a_closed_run_is_never_the_bound_one(pool, volume):
    """Two runs opened in one context and the outer one closed first: the closed one is never bound.

    A token restore puts back whatever was bound when the run opened, so closing out of order can restore a
    run that has already closed — and its dir is gone, so ``tempdir()`` answering it hands the next step a
    deleted path. ``_needs_run`` closes a run inside a call and again on the way out (``_refusal`` then the
    decorator's own close), which is exactly that shape. What is bound before the test is what must be bound
    after each close, because the restore is relative to that."""
    before = rundir.current()
    outer = rundir.open(kind="outer")
    inner = rundir.open(kind="inner")
    assert rundir.current() is inner

    outer.close()

    assert rundir.current() is before
    assert rundir.tempdir() != str(outer.path) and not outer.path.exists()

    inner.close()
    assert rundir.current() is before
    if before is None:
        assert rundir.tempdir() == rundir.ambient_temp()


def test_a_pool_marker_in_flight_is_not_a_stranger(pool, volume):
    """Two threads opening a run at once both get a pool: the marker's own tmp sibling is ours (§2.5).

    ``_write_json`` writes ``.pool.<pid>.<tid>.<hex>.tmp`` and renames it, so a second thread that lists the
    pool in that window sees a non-empty dir with no marker. Judging that a stranger's temp would refuse a
    pool this process is in the middle of claiming — and ``_needs_run`` opens runs from several calls."""
    marker = pool / ".pool"
    in_flight = pool / f".pool.{os.getpid()}.{threading.get_ident()}.abcdef01.tmp"
    in_flight.write_text("{}")

    rundir._ensure_pool()

    assert marker.exists() and json.loads(marker.read_text())["format"] == 1
    assert in_flight.exists()  # left where it is: the sweep of a lost rename is not this function's job
    in_flight.unlink()
    # the stranger case is unchanged; it is graded on a pool that carries no marker of its own
    # (``test_a_pool_that_is_not_ours_is_refused``)
