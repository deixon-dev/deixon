import os
from pathlib import Path

import pytest

# the Java input cache writes into the analysed tree's state folder. It is off for the whole run, module-scoped
# fixtures included, so no committed fixture gains one; tests/test_java_cache.py turns it on per test.
os.environ["DX_JAVA_CACHE"] = "0"
# the same for the Go input cache; tests/test_go_cache.py turns it on per test.
os.environ["DX_GO_CACHE"] = "0"
# a test that amends a commit must never block on an editor reading the suite's inherited stdin. No editor is
# configured in this environment, so `git commit --amend` would start vi and hang the whole run
# (tests/test_review_branches.py is the one that does it). An editor the environment names is left as it is.
os.environ.setdefault("GIT_EDITOR", "true")

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _no_leaked_lean_export():
    """Restore ``DX_LEAN_EXTRACT`` after every test.

    The step-2 tests point it at a facts file in their own tmp dir. ``monkeypatch`` covers the ones
    that set it through the fixture, but a test that assigns ``os.environ`` directly (the ingestion
    suite does, to exercise the real read path) would otherwise leave a following test reading an
    export whose file is gone — which shows up as one file's failures inside another's.
    """
    prev = os.environ.get("DX_LEAN_EXTRACT")
    yield
    if prev is None:
        os.environ.pop("DX_LEAN_EXTRACT", None)
    else:
        os.environ["DX_LEAN_EXTRACT"] = prev


@pytest.fixture
def fix() -> Path:
    return FIX


#: What one admission reserves at the defaults ``rundir.PoolConfig`` ships: this run's charge
#: (``run_mb`` 1,024 + tick 5 s x rate 500 MiB/s = 3,524 MiB), the kept headroom 4,096, and the host
#: reserve 10,240. 17,860 MiB free on the pool's volume, before the tool's own subject runs.
ADMISSION_FLOOR_MB = 17_860

#: Every knob ``PoolConfig.from_env`` reads. A test about the admission's defaults pins them; one about
#: some other subject must not inherit a knob the host exported to reproduce a small volume.
POOL_KNOBS = ("DX_POOL_SLOTS", "DX_RUN_TMP_MB", "DX_RUN_TMP_ENTRIES", "DX_RUN_TMP_TICK", "DX_TMP_RATE_MBPS",
              "DX_KEPT_MB", "DX_HOST_RESERVE_MB", "DX_TMP_POOL_GB")


@pytest.fixture
def default_pool_knobs(monkeypatch):
    """The admission's own numbers, whatever this host exported: the demand is the product's default."""
    for knob in POOL_KNOBS:
        monkeypatch.delenv(knob, raising=False)


@pytest.fixture
def admitting_pool(tmp_path, monkeypatch, default_pool_knobs):
    """A run pool of this test's own, on a volume its admission reads as free.

    Every tool call opens a run before its body (``mcp/server._needs_run`` -> ``rundir.open``), and the
    admission reserves what the admitted pool may still write: ``ADMISSION_FLOOR_MB`` at the defaults.
    A host with less free than that — a GitHub runner has about 13 GB — refuses ``VolumeTooFull`` and
    the call never reaches what its test asserts. ``note_stateless`` does not cover this: it answers the
    begun-run gate (``require_run``), which runs *before* the pool is asked.

    So this settles the admission the way ``tests/test_run_dirs.py`` does for the same reason: the pool
    and the ledger live under this test's ``tmp_path``, and ``rundir._statvfs`` (the volume seam) answers
    free space. It settles only the admission; the demand stays the product's, and
    ``test_lean_text.test_volume_too_full_refuses_before_the_seam`` leaves the pool's knobs alone and puts
    the volume at the runner's own free space to prove the refusal still fires, still named ``VolumeTooFull``.
    """
    from deixon_engine import rundir
    pool = tmp_path / "pool"
    pool.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DX_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEIXON_RUN_POOL", str(pool))
    monkeypatch.setenv("DX_POOL_WAIT", "0")
    # os.statvfs_result: (f_bsize, f_frsize, f_blocks, f_bfree, f_bavail, ...) — f_bavail is the number read
    monkeypatch.setattr(
        rundir, "_statvfs",
        lambda path: os.statvfs_result((1 << 20, 1 << 20, 10**9, 200_000, 200_000, 0, 0, 0, 0, 255)))
    # the sampler's registry and its stop flags are process-wide: a test that closed its run must not
    # leave either behind for this one, exactly as test_run_dirs' `pool` fixture holds it
    rundir._LIVE.clear()
    rundir._STOP_ADMISSIONS.clear()
    yield pool
    rundir._LIVE.clear()
    rundir._STOP_ADMISSIONS.clear()


def write_tla(tmp_path: Path, name: str, module: str, cfg: str) -> tuple[Path, Path]:
    m, c = tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"
    m.write_text(module)
    c.write_text(cfg)
    return m, c


# every @req step on Next says for itself whether it
# uses anything from outside. The step-2 fixtures (tests/fixtures/refine_tagged) tag only their inputs; these are the steps
# they leave, named by hand (not computed by the engine under test).
INPUTS_LOCAL_STEPS = {
    "Pool": ["AcquireTake", "AcquireWait", "Release", "ReleaseInvalid", "Shutdown", "FinishShutdown", "Restart"],
    "Loans": ["Submit", "Resubmit"],
}


def add_local(text: str, steps) -> str:
    """``text`` with ``\\* @local: <step> works only on state held here`` above each named definition: a distinct
    why per step, as the lint wants."""
    import re
    for s in steps:
        text, n = re.subn(rf"^({re.escape(s)}\s*(?:\(|==))", rf"\\* @local: {s} works only on state held here\n\1",
                          text, count=1, flags=re.M)
        assert n == 1, s
    return text


def copy_with_local_steps(src_dir: Path, module: str, dest: Path) -> Path:
    """A copy of an outside-inputs fixture with every step it leaves untagged marked ``@local``."""
    (dest / f"{module}.tla").write_text(add_local((src_dir / f"{module}.tla").read_text(), INPUTS_LOCAL_STEPS[module]))
    for f in (f"{module}.cfg", "requirements.md"):
        (dest / f).write_text((src_dir / f).read_text())
    return dest


def lean_facts_doc(fixture: Path) -> dict:
    """A committed person-export-shaped facts file (option D test stand-in for elaborated facts)."""
    import json
    return json.loads((fixture / "facts.json").read_text())


def run_lean_exporter(root: Path) -> dict:
    """Run the shipped metaprogram over a built tree (tests only, needs the toolchain)."""
    import json
    import shutil
    import subprocess

    from deixon_engine.index.lean import _fixture_lock_path, _modules
    from deixon_engine.registry.folder import locked_file
    root = root.resolve()
    lean = shutil.which("lean")
    assert lean is not None, "needs the Lean toolchain"
    # `--print-prefix` must run in ``root``, exactly as the documented command does after its
    # `cd /path/to/your-package`: the toolchain is resolved from the tree's `lean-toolchain`, not
    # the host default. Resolving from the default (here v4.37.1) while the package is built at its
    # pinned toolchain (v4.36.0) puts the wrong `lib/lean` on LEAN_PATH and the exporter refuses
    # with "incompatible header".
    prefix = subprocess.run([lean, "--print-prefix"], capture_output=True, text=True,
                            timeout=120, cwd=root).stdout.strip().splitlines()
    assert prefix, "`lean --print-prefix` printed nothing"
    lib = str(Path(prefix[0]) / "lib" / "lean")
    build_lib = str(root / ".lake" / "build" / "lib" / "lean")
    tool = ROOT / "src" / "deixon_engine" / "tools" / "lean-extract" / "Main.lean"
    mods = _modules(root)
    assert mods, f"no Lean modules under {root}"
    with locked_file(_fixture_lock_path(root)):   # never export while a worker builds this root
        r = subprocess.run([lean, "--run", str(tool), str(root), "--target-lib", build_lib, *mods],
                           capture_output=True, text=True, timeout=1800, cwd=root,
                           env={**os.environ, "LEAN_PATH": os.pathsep.join([build_lib, lib])})
    assert r.returncode == 0, f"exporter failed ({r.returncode}): {r.stderr[-2000:]}"
    return json.loads(r.stdout)
