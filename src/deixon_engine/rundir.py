"""A run: one engine tool call's scratch, bound to the call and never to the process.

A run dir is the unit a person sees a verdict for and the unit a refusal is about; a server process is
only the host, and one process can have several calls in flight. So the ``RunDir`` lives in a
``ContextVar``, and closing it resets that variable with the token ``open()`` got, which is why a second
call opening while the first is live cannot overwrite the first's binding or restore it early.

Four things this module owns (design ``0.7.0-bounded-temp-and-run-dirs.md`` §2.2–§2.4):

- :func:`tempdir` — ``tempfile.gettempdir`` is replaced by it once, at import, and returns the bound
  run's dir or the ambient dir captured before the patch. ``tempfile.tempdir`` is never assigned, so
  ``mkdtemp``, ``TemporaryDirectory`` and ``NamedTemporaryFile`` resolve per call and the 32 call sites
  that use them need no change. A thread does not inherit a context, so inside one the answer is the
  ambient dir (§2.2's stated boundary).
- :func:`child_env` — the run env for a child the engine spawns itself: a *copy* of ``os.environ`` with
  the run's keys overlaid, never a bare dict, so ``PATH`` survives. ``GOTMPDIR`` is in it because Go
  reads that before ``TMPDIR``, and ``java_scratch`` adds ``JAVA_TOOL_OPTIONS`` for a launcher that
  execs its own JVM instead of our ``java``.
- :func:`open` / :meth:`RunDir.close` — create the dir, write ``run.json`` and the index entry, and on
  close delete (done) or move into ``kept/`` (failure), decided from the run's own record and the
  refusal's text, never from the refusal's prose being trusted (§2.3).
- the pool slot and the admission inequality — the free-space decision and the reservation's
  publication are one critical section under ``locks/admit.lock``, so a second admission cannot decide
  against a ledger the first has not written yet (§2.4). The lock is taken per attempt and fails closed.

Phase B adds the lifecycle around the run, and each piece is one section below:

- :func:`reap` — the ruling of 2026-12-10 in two acts for a dead owner: **kill early** (the recorded
  group, at the next start, whatever the deadline says) and **delete by whether a refusal names the
  directory** (a crash files no refusal, so its temp goes at that same start; a crossing's directory
  waits for its deadline). The ledger entry waits for the deadline in both cases. Plus the unmarked-dir
  age rule and the direction the page gives for the two records: a dir with no entry is the dir's rule.
  Under ``locks/reap.lock``, and its every ``rmtree``/unlink tolerates losing the race (A-9).
- :func:`prune` — ``kept/`` under one precedence, stated so it cannot be read two ways: **newest-dir
  prohibition > 7-day rule > the cap**. A dir over its charge is kept and recorded as ``over_charge``
  rather than dropped, which is the one *reported* non-convergence this design allows (C-5, B-2). Under
  ``locks/prune.lock``.
- :class:`Sampler` — one thread per process, walking each live run dir every ``tick``: measure, rewrite
  ``used`` in the index (before any kill, because that write is what a second admission reads), then
  test a declared ceiling, then bytes, then entries, and kill the *recorded* group on a crossing. A
  crossing with no live checker group is refused as ``engine_writer`` and stops admissions.
- :func:`ceiling` — the pre-launch fit: the largest artefact a step may write, refused with
  ``CeilingDoesNotFit`` before the checker exists, so a dump that cannot fit fails with its own name
  instead of mid-write as a disk failure.
- :func:`launched` — the record's second half: ``launched``, the checker's ``pgid`` and that leader's
  ``pgid_start``, so reap kills the group it recorded and never a guessed one.

Phase C wires the module into the engine, and each call site says which half it is:

- ``mcp/server.py`` — ``_needs_run`` opens the run after the begun-run gate and closes it on the way out
  (done, failed, or classified by ``_refusal``, which passes the exception's text as the ``reason`` before
  it adds ``run_dir`` to the body); ``main()`` reaps and starts the one sampler. A run the sampler answered
  (it killed the writer at a bound) is *failed* whatever the call thought it was doing: ``close`` reports the
  crossing in its own result and the decorator returns it instead of the verdict (§2.4's "kill the writer,
  keep the answer").
- ``checker/process.py:run`` / ``repro.py`` / ``index/go.py`` — ``child_env()`` on the three children that
  run product code or resolve a temp of their own (``GOTMPDIR`` for ``go build``), and ``launched()`` at the
  checker's ``Popen``; ``_remove_stale_temp`` sweeps ``ambient_temp()``, never the run binding.
- ``checker/graph.py:state_graph`` — the declared ceiling, registered before TLC starts.

Three static lints hold the census: the prefix list against the 34 runtime ``tempfile`` sites, the spawn
sites against 25 AST-visible calls over 23 sites plus the one string-literal spawn declared by name, and
the thread list against every ``threading.Thread`` in ``src/``.
"""

from __future__ import annotations

import builtins
import contextlib
import errno
import fcntl
import json
import os
import re
import tempfile
import threading
import time
from contextvars import ContextVar, Token
import fnmatch
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from .errors import Refusal
from .home import deixon_home, locks_root, pool_root, runs_root

MiB = 1024 * 1024
DEADLINE_S = 4500
_POLL_S = 0.5


class PoolConfigRefused(Refusal):
    """The pool's numbers do not add up, so the cap it claims is not the cap it holds."""


class PoolBusy(Refusal):
    """Every pool slot is held by a live run: the machine's concurrency, not the volume, is full."""


class VolumeTooFull(Refusal):
    """The volume cannot absorb what the admitted pool may still write, plus the host's reserve."""


class PoolUnavailable(Refusal):
    """A pool slot or the admission lock could not be taken for a reason other than contention."""


class PoolNotOwned(Refusal):
    """The pool directory is not deixon's: it is non-empty and carries no ``.pool`` marker."""


class RunIdCollision(Refusal):
    """``mkdir`` refused the run id three times: uniqueness is enforced, not argued by probability."""


class DiskQuota(Refusal):
    """A writer crossed the run's byte quota. The answer names the run, the unit, the bytes and the limit."""

    def __init__(self, message: str, *, run_dir: str | None = None, measured: int = 0, limit: int = 0,
                 engine_writer: bool = False, largest: list[tuple[int, str]] | None = None,
                 stopped: str | None = None) -> None:
        self.run_dir = run_dir
        self.measured = measured
        self.limit = limit
        self.engine_writer = engine_writer
        self.largest = list(largest or ())
        self.stopped = stopped
        super().__init__(message)


class GraphTooLarge(Refusal):
    """A single artefact crossed a ceiling the step itself declared: its own cap, never the aggregate quota."""

    def __init__(self, message: str, *, run_dir: str | None = None, ceiling: str | None = None,
                 measured: int = 0, limit: int = 0, largest: list[tuple[int, str]] | None = None,
                 engine_writer: bool = False) -> None:
        self.run_dir = run_dir
        self.ceiling = ceiling
        self.measured = measured
        self.limit = limit
        self.largest = list(largest or ())
        self.engine_writer = engine_writer
        super().__init__(message)


class TooManyEntries(Refusal):
    """A run dir crossed its entry budget: entries are the unit the recorded failure was made of."""

    def __init__(self, message: str, *, run_dir: str | None = None, measured: int = 0, limit: int = 0,
                 engine_writer: bool = False, largest: list[tuple[int, str]] | None = None) -> None:
        self.run_dir = run_dir
        self.measured = measured
        self.limit = limit
        self.engine_writer = engine_writer
        self.largest = list(largest or ())
        super().__init__(message)


class CeilingDoesNotFit(Refusal):
    """A declared ceiling cannot fit in what is left of the run: refused *before* the launch, not mid-write."""

    def __init__(self, message: str, *, ceiling_mb: int = 0, remaining_mb: int = 0) -> None:
        self.ceiling_mb = ceiling_mb
        self.remaining_mb = remaining_mb
        self.run_dir: str | None = None
        self.run_dir_kept = False
        super().__init__(message)


#: The publication seam (design §5.11). ``None`` in production; a test sets it to hold one admission
#: between its decision and the index write, which is the only way the two-admission race is forced
#: rather than hoped for. It receives the index record and the demand that admitted it.
_PUBLISH_HOOK: Callable[[dict, "Demand"], None] | None = None
#: The ledger-read seam: ``None`` in production, set by a test to record what each admission saw.
_READ_HOOK: Callable[[list[dict]], None] | None = None


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or str(default)).strip())
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float((os.environ.get(name) or str(default)).strip())
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class PoolConfig:
    """The seven knobs of §2.4, and the two numbers derived from them.

    ``charge`` is the most one run dir can ever hold: the quota plus one tick's overshoot, because the
    sampler kills the writer within a tick of crossing ``run_mb``. That is why the unit of admission is
    the charge and not the quota, and why ``kept_mb`` must be at least one charge.
    """

    slots: int = 6
    run_mb: int = 1024
    run_tmp_entries: int = 200_000
    tick_s: int = 5
    rate_mbps: int = 500
    kept_mb: int = 4096
    host_reserve_mb: int = 10240
    pool_gb: int = 10
    wait_s: float = 60.0

    @classmethod
    def from_env(cls) -> "PoolConfig":
        return cls(
            slots=_env_int("DX_POOL_SLOTS", 6),
            run_mb=_env_int("DX_RUN_TMP_MB", 1024),
            run_tmp_entries=_env_int("DX_RUN_TMP_ENTRIES", 200_000),
            tick_s=_env_int("DX_RUN_TMP_TICK", 5),
            rate_mbps=_env_int("DX_TMP_RATE_MBPS", 500),
            kept_mb=_env_int("DX_KEPT_MB", 4096),
            host_reserve_mb=_env_int("DX_HOST_RESERVE_MB", 10240),
            pool_gb=_env_int("DX_TMP_POOL_GB", 10),
            wait_s=_env_float("DX_POOL_WAIT", 60.0),
        )

    @property
    def charge_mb(self) -> int:
        return self.run_mb + self.tick_s * self.rate_mbps

    def check(self) -> None:
        for name, value in (
            ("DX_POOL_SLOTS", self.slots),
            ("DX_RUN_TMP_MB", self.run_mb),
            ("DX_RUN_TMP_ENTRIES", self.run_tmp_entries),
            ("DX_RUN_TMP_TICK", self.tick_s),
            ("DX_TMP_RATE_MBPS", self.rate_mbps),
            ("DX_KEPT_MB", self.kept_mb),
            ("DX_HOST_RESERVE_MB", self.host_reserve_mb),
            ("DX_TMP_POOL_GB", self.pool_gb),
        ):
            if value <= 0:
                raise PoolConfigRefused(f"{name} must be positive, not {value}")
        cap = self.slots * self.run_mb + self.kept_mb
        if cap > self.pool_gb * 1024:
            raise PoolConfigRefused(
                f"the pool cap is not the cap it claims: slots {self.slots} x run_mb {self.run_mb} + "
                f"kept_mb {self.kept_mb} = {cap} MiB > DX_TMP_POOL_GB {self.pool_gb} = "
                f"{self.pool_gb * 1024} MiB"
            )
        if self.kept_mb < self.charge_mb:
            raise PoolConfigRefused(
                f"DX_KEPT_MB {self.kept_mb} is below one run's charge {self.charge_mb} MiB "
                f"(run_mb {self.run_mb} + tick {self.tick_s} x rate {self.rate_mbps}), so one kept dir "
                f"could exceed the cap alone and no prune could bring kept/ back under it"
            )


@dataclass(frozen=True)
class Demand:
    """What one admission asks the volume for: what the admitted pool may *still* write (§2.4)."""

    live_mb: int
    charge_mb: int
    kept_mb: int
    host_reserve_mb: int

    @property
    def total_mb(self) -> int:
        return self.live_mb + self.charge_mb + self.kept_mb + self.host_reserve_mb


# --- the context binding ------------------------------------------------------------------------

_CURRENT: ContextVar["RunDir | None"] = ContextVar("deixon_run", default=None)

_AMBIENT_TEMP = tempfile.gettempdir()


def ambient_temp() -> str:
    """The OS temp as it was before the patch: what a thread and an unbound call still resolve."""
    return _AMBIENT_TEMP


def tempdir() -> str:
    """The bound run's dir, else the ambient dir. Installed as ``tempfile.gettempdir`` (§2.2)."""
    run = _CURRENT.get()
    return str(run.path) if run is not None else _AMBIENT_TEMP


def current() -> "RunDir | None":
    """The run bound to this context, if any."""
    return _CURRENT.get()


def _install_tempdir_shim() -> None:
    if tempfile.gettempdir is not tempdir:
        tempfile.gettempdir = tempdir


def child_env(java_scratch: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """A copy of ``os.environ`` with the run's temp keys overlaid, for one child (§2.2)."""
    env = dict(os.environ)
    run = _CURRENT.get()
    if run is not None:
        scratch = str(run.path)
        env.update(
            {"TMPDIR": scratch, "TMP": scratch, "TEMP": scratch, "GOTMPDIR": scratch, "DEIXON_RUN_ID": run.run}
        )
    if java_scratch is not None:
        jvm = Path(java_scratch)
        jvm.mkdir(parents=True, exist_ok=True)
        env["JAVA_TOOL_OPTIONS"] = f"-Djava.io.tmpdir={jvm}"
    return env


# --- files, volumes and the pool ------------------------------------------------------------------

_WORD = re.compile(r"[^\s'\"`,;()\[\]<>]+")


def _write_json(path: Path, body: dict) -> None:
    """Temp+rename with a unique sibling, never ``tempfile``: a bound run's dir would capture it, and two
    threads publishing at once must not share one temp name."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.{os.urandom(4).hex()}.tmp")
    try:
        with builtins.open(tmp, "w") as handle:
            json.dump(body, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)


def _statvfs(path: str | os.PathLike[str]):
    """The volume seam: a test substitutes this, because no real volume is free to the mebibyte."""
    return os.statvfs(path)


def free_mb(path: str | os.PathLike[str]) -> int:
    """Free space on ``path``'s filesystem, in MiB — the number the admission reads."""
    st = _statvfs(path)
    return int(st.f_bavail) * int(st.f_frsize) // MiB


def _index_path(run: str, pid: int | None = None) -> Path:
    """``<home>/runs/<pid>-<run>.json``, named by the *owner's* pid.

    Phase A could spell it with the current pid because only the owner wrote it; reap and the sampler
    read *other* owners' entries too, and a reaper in another process must unlink the file that is
    there rather than the one its own pid would name."""
    return runs_root() / f"{os.getpid() if pid is None else int(pid)}-{run}.json"


def _read_index() -> list[dict]:
    """The live-run ledger: one small file per live run, no walk of the pool (§2.5)."""
    entries: list[dict] = []
    try:
        paths = sorted(runs_root().glob("*.json"))
    except OSError:
        paths = []
    for path in paths:
        try:
            body = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(body, dict):
            entries.append(body)
    if _READ_HOOK is not None:
        _READ_HOOK([dict(e) for e in entries])
    return entries


def _unlink_index(run: str, pid: int | None = None) -> None:
    """``missing_ok`` on every unlink (A-9): two engines may both reach the same victim."""
    try:
        _index_path(run, pid).unlink()
    except OSError:
        pass


def _dir_mb(path: Path) -> int:
    """One directory's bytes in MiB. Delegates to :func:`_usage` so the two walks of the pool's dirs —
    this one for ``kept/`` and the sampler's for a live run — cannot drift apart in what they count."""
    return _usage(path).used_mb


def _kept_usage() -> tuple[int, int]:
    """``(kept_used_mb, biggest_dir_mb)`` — the walk of the few dirs the kept cap permits (§2.4)."""
    root = pool_root() / "kept"
    total = biggest = 0
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        return 0, 0
    for d in dirs:
        size = _dir_mb(d)
        total += size
        biggest = max(biggest, size)
    return total, biggest


def _demand(cfg: PoolConfig, entries: list[dict]) -> Demand:
    live = sum(max(0, int(e.get("charge", 0)) - int(e.get("used", 0))) for e in entries)
    kept_used, biggest = _kept_usage()
    kept_headroom = max(0, max(cfg.kept_mb, biggest) - kept_used)
    return Demand(live_mb=live, charge_mb=cfg.charge_mb, kept_mb=kept_headroom,
                  host_reserve_mb=cfg.host_reserve_mb)


def _ensure_pool() -> None:
    root = pool_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
        locks_root().mkdir(parents=True, exist_ok=True)
        runs_root().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PoolUnavailable(f"cannot create the run pool or its lock dir: {exc}") from exc
    marker = root / ".pool"
    if marker.exists():
        return
    try:
        # the marker's own in-flight sibling is not a stranger's file: ``_write_json`` writes
        # ``.pool.<pid>.<tid>.<hex>.tmp`` before the atomic rename, so a second thread opening a run at the
        # same moment would otherwise see a non-empty pool with no marker and refuse a pool that is ours
        others = [p.name for p in root.iterdir()
                  if p.name != ".pool" and not (p.name.startswith(".pool.") and p.name.endswith(".tmp"))]
    except OSError as exc:
        raise PoolUnavailable(f"cannot read the run pool {root}: {exc}") from exc
    if others:
        raise PoolNotOwned(
            f"{root} is not empty and carries no .pool marker ({', '.join(sorted(others)[:3])}): "
            f"another tool's temp dir is not ours to open runs in — set DEIXON_RUN_POOL elsewhere"
        )
    _write_json(marker, {"format": 1, "home": str(deixon_home())})


@dataclass
class Slot:
    """One of the ``slots`` flock'd files: the kernel drops it when its holder dies."""

    index: int
    handle: object | None

    def release(self) -> None:
        if self.handle is None:
            return
        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self.handle.close()
        except OSError:
            pass
        self.handle = None


def _take_slot(cfg: PoolConfig) -> Slot | None:
    """The first free slot, or ``None`` when all are held. Any non-contention ``OSError`` refuses."""
    root = locks_root()
    for i in range(cfg.slots):
        path = root / f"slot-{i}"
        try:
            handle = builtins.open(path, "a+")
        except OSError as exc:
            raise PoolUnavailable(f"cannot open the pool slot {path}: {exc}") from exc
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                continue
            raise PoolUnavailable(f"cannot take the pool slot {path}: {exc}") from exc
        return Slot(i, handle)
    return None


@contextlib.contextmanager
def _admit_lock() -> Iterator[None]:
    """``locks/admit.lock`` across read-decide-publish. The critical section takes no other lock, so a
    blocking take cannot deadlock; anything but a clean take is ``PoolUnavailable`` — a bound that
    fails open is not a bound."""
    path = locks_root() / "admit.lock"
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise PoolUnavailable(f"cannot open the admission lock {path}: {exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            raise PoolUnavailable(f"cannot take the admission lock {path}: {exc}") from exc
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _busy(cfg: PoolConfig) -> PoolBusy:
    live = sorted(str(e.get("run", "?")) for e in _read_index()) or ["none"]
    return PoolBusy(
        f"all {cfg.slots} pool slots are held by live runs ({', '.join(live)}); "
        f"one of them closing releases a slot, or raise DX_POOL_SLOTS"
    )


def _too_full(free: int, demand: Demand, entries: list[dict]) -> VolumeTooFull:
    live = ", ".join(
        f"{e.get('run', '?')} charge {e.get('charge', 0)} used {e.get('used', 0)}" for e in entries
    ) or "none"
    return VolumeTooFull(
        f"volume too full: free {free} MiB is below the {demand.total_mb} MiB the admitted pool may "
        f"still write (live headroom {demand.live_mb} + this run's charge {demand.charge_mb} + "
        f"kept headroom {demand.kept_mb} + host reserve {demand.host_reserve_mb}); live runs: {live}"
    )


# --- the run --------------------------------------------------------------------------------------


@dataclass
class RunDir:
    """One tool call's scratch: the binding, the record, and the slot it holds."""

    run: str
    path: Path
    kind: str
    record: dict
    charge_mb: int
    slot: Slot | None = None
    token: Token | None = None
    closed: bool = False
    result: dict = field(default_factory=dict)
    entry: dict = field(default_factory=dict)
    #: The sampler's answer when it killed this run's writer at a bound (§2.4). Adopted at ``close`` so
    #: the call reports the bound instead of a verdict from a checker that no longer exists.
    refusal: "Refusal | None" = None
    #: Set when an inner call (a gated tool called inside this run's call) refused with evidence here, or
    #: saw a crossing: the decision its own run's close would have made to keep, carried to this close.
    keep_pinned: bool = False

    def child_env(self, java_scratch: str | os.PathLike[str] | None = None) -> dict[str, str]:
        return child_env(java_scratch)

    def close(self, *, failed: bool = False, reason: str | None = None,
              keep: bool | None = None) -> dict:
        """Delete on success, keep on failure (§2.3); always release the slot and reset the token.

        A run the sampler killed at a bound is a *failure* whatever the caller thought it was doing: the
        writer that produced this call's outcome no longer exists, so the answer is the sampler's and the
        directory holds its evidence. "Kill the writer, keep the answer" (§2.4) is therefore two lines here
        — adopt the answer before the registry entry goes, and report it in the close's own result."""
        if self.closed:
            return self.result
        try:
            # B1, as the invariant it is: the sampler's publication of a crossing and this call's
            # keep/delete decision are **one decision under one lock**. ``closed`` is set inside that
            # section, so a tick that has measured a crossing either published it before this look (and
            # is adopted below) or finds ``closed`` and backs out. The other order — a close deciding a
            # success, deleting the directory, and *then* a tick publishing a refusal that names the
            # deleted path — is what a verdict from a killed checker with both answers absent is made of.
            with _LIVE_LOCK:
                if self.closed:
                    return self.result
                self.closed = True
                state = _LIVE.get(self.run)
                crossing = state.refusal if state is not None else None
                if crossing is not None:
                    self.refusal = crossing
                    failed = True
                    # the sampler's own words name this run's directory, so keep rule 2 sees them and the
                    # dir that holds the crossing's evidence is kept even when no checker was launched
                    # (the engine-side writer case) — a refusal must never cite a path it then deletes
                    reason = reason or str(crossing)
                kept = _keep_artifacts() if not failed else (self.record.get("launched") or _keep_artifacts()
                                                             or _cites_run(reason, self.run, self.path))
                if keep is not None:
                    kept = keep
                # an inner call already told its caller this directory is kept (``inner_refusal``,
                # ``crossing``): a refusal must never cite a path this close then deletes
                kept = kept or self.keep_pinned
            target = self.path
            if kept:
                target = pool_root() / "kept" / self.run
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(self.path, target)
            else:
                _rmtree(self.path)
            _unlink_index(self.run)
            self.result = {"run": self.run, "run_dir": str(target), "run_dir_kept": bool(kept)}
            if self.refusal is not None:
                self.result["refused"] = type(self.refusal).__name__
                self.result["reason"] = str(self.refusal)
            return self.result
        finally:
            with _LIVE_LOCK:
                _LIVE.pop(self.run, None)
                _STOP_ADMISSIONS.pop(self.run, None)
            if self.token is not None:
                _CURRENT.reset(self.token)
                self.token = None
            # a token restore puts back whatever was bound when this run opened, and in one context that
            # can be a run which has since closed (two runs opened, the outer closed first). A closed run is
            # never the current one: its dir is gone, and ``tempdir()`` answering it would hand a step a
            # deleted path. So a closed binding is cleared here, and a live one is left alone.
            stale = _CURRENT.get()
            if stale is not None and stale.closed:
                _CURRENT.set(None)
            if self.slot is not None:
                self.slot.release()
                self.slot = None


def _keep_artifacts() -> bool:
    return (os.environ.get("DX_KEEP_ARTIFACTS") or "").strip().lower() in ("1", "true", "yes", "on")


def _cites_run(reason: str | None, run: str, path: Path) -> bool:
    """Keep rule 2: the run id token first (it survives path aliasing), then realpath containment."""
    text = reason or ""
    if not text:
        return False
    if run in text:
        return True
    try:
        real = os.path.realpath(path)
    except OSError:
        return False
    for word in _WORD.findall(text):
        if not os.path.isabs(word):
            continue
        try:
            cited = os.path.realpath(word)
        except OSError:
            continue
        if cited == real or cited.startswith(real + os.sep):
            return True
    return False


def _publish(cfg: PoolConfig, kind: str, deadline_s: int, demand: Demand) -> RunDir:
    root = pool_root()
    started = int(time.time())
    deadline = started + deadline_s
    deadline_mono = time.monotonic() + deadline_s
    for _attempt in range(3):
        run = f"run-{started}-{os.getpid()}-{os.urandom(4).hex()}"
        path = root / run
        try:
            os.mkdir(path)
        except FileExistsError:
            continue
        break
    else:
        raise RunIdCollision(f"three run ids collided under {root}: {os.urandom(4).hex()}")
    record = {
        "run": run,
        "pid": os.getpid(),
        "start": _process_start(os.getpid()),
        "kind": kind,
        "started": started,
        "deadline": deadline,
        "deadline_mono": deadline_mono,
        "launched": False,
        "pgid": None,
        "pgid_start": None,
    }
    run_dir = RunDir(run=run, path=path, kind=kind, record=record, charge_mb=cfg.charge_mb)
    entry = {**record, "charge": cfg.charge_mb, "used": 0}
    try:
        _write_json(path / "run.json", record)
        if _PUBLISH_HOOK is not None:
            _PUBLISH_HOOK(dict(entry), demand)
        _write_json(_index_path(run), entry)
    except BaseException:
        _rmtree(path)
        _unlink_index(run)
        raise
    run_dir.entry = entry
    # the sampler's handle on this run: registered before the caller can write anything into the dir,
    # so the first tick sees the run and not an untracked directory (§2.4)
    with _LIVE_LOCK:
        _LIVE[run] = Live(run_dir=run_dir)
    return run_dir


def _admit(cfg: PoolConfig, kind: str, deadline_s: int) -> RunDir:
    with _admit_lock():
        # read inside the critical section, because the tick that sets it is on another thread (§2.4, A-5):
        # a crossing the engine itself caused must not be compounded by the next run this process starts
        stopped = stop_admissions()
        if stopped:
            runs = ", ".join(sorted(stopped))
            raise DiskQuota(
                f"DiskQuota: no run may open while {runs} is still open — its crossing was not attributable "
                f"to a live checker, so this process stopped admissions rather than compound it; close the "
                f"run to admit again",
                engine_writer=True, stopped=runs)
        free = free_mb(pool_root())
        entries = _read_index()
        demand = _demand(cfg, entries)
        if free < demand.total_mb:
            raise _too_full(free, demand, entries)
        return _publish(cfg, kind, deadline_s, demand)


def open(kind: str = "tool", *, deadline_s: int = DEADLINE_S,
         config: PoolConfig | None = None) -> RunDir:
    """Take a slot, admit against the volume, publish the reservation, and bind the run (§2.4)."""
    cfg = config or PoolConfig.from_env()
    cfg.check()
    _ensure_pool()
    # reap and the kept prune run at every run open, not only at a process start (§2.5): a run id is
    # the one place a dead owner's dir is noticed, and the loser of two engines' race must not raise.
    reap(config=cfg)
    with contextlib.suppress(Refusal):
        prune(config=cfg)
    deadline = time.monotonic() + cfg.wait_s
    last: Refusal | None = None
    while True:
        slot = _take_slot(cfg)
        if slot is None:
            last = _busy(cfg)
        else:
            try:
                run = _admit(cfg, kind, deadline_s)
            except VolumeTooFull as exc:
                last = exc
            else:
                run.slot = slot
                slot = None
                run.token = _CURRENT.set(run)
                return run
            finally:
                if slot is not None:
                    slot.release()
        if time.monotonic() >= deadline:
            raise last
        time.sleep(_POLL_S)


def close(*, failed: bool = False, reason: str | None = None, keep: bool | None = None) -> dict:
    """Close the run bound to this context; a no-op with no run bound."""
    run = _CURRENT.get()
    if run is None:
        return {}
    return run.close(failed=failed, reason=reason, keep=keep)


# --- the process seams: two things this module reads and does not own -------------------------------


def _kill_group(pgid: int) -> None:
    """The checker's group kill (``process.py:487``). Reached lazily: ``process`` imports this module
    at phase C, so a module-level import here would be the cycle — and a test patches this name."""
    from .checker.process import _kill_group as kill

    kill(pgid)


def _process_start(pid: int) -> str | None:
    """A token that changes when a pid is reused (``process.py:661``): the one reap compares against."""
    from .checker.process import _process_start as start

    return start(pid)


def _unmarked_grace_s() -> int:
    """``MAX_TIMEOUT + 900`` — the 75 minutes an unmarked ``run-*`` dir must age past (§2.5)."""
    from .checker.process import MAX_TIMEOUT

    return int(MAX_TIMEOUT) + 900


@dataclass(frozen=True)
class Usage:
    """One measurement of one run dir: the two units, and the largest entries by *relative* name.

    ``sizes`` is a mapping of relative path → MiB, largest first and capped at three, because the
    answer names the three largest entries and a declared ceiling is matched against one of them."""

    used_mb: int = 0
    entries: int = 0
    sizes: dict[str, int] = field(default_factory=dict)

    def size_of(self, name: str) -> int | None:
        """The biggest artefact a declared ceiling names: an exact relative path, a glob, or a basename."""
        best: int | None = None
        for rel, size in self.sizes.items():
            base = rel.rsplit(os.sep, 1)[-1]
            if rel == name or base == name or fnmatch.fnmatch(rel, name):
                best = size if best is None else max(best, size)
        return best


def _usage(path: Path) -> Usage:
    """The sampler's measurement seam: a test substitutes this, because a real 1 GiB of scratch is not
    free to the mebibyte — the same kind of seam as ``_statvfs`` and for the same reason."""
    total = 0
    entries = 0
    sized: dict[str, int] = {}
    for base, dirs, files in os.walk(path, onerror=lambda exc: None):
        entries += len(dirs) + len(files)
        for name in files:
            full = os.path.join(base, name)
            try:
                size = os.lstat(full).st_size
            except OSError:
                continue
            total += size
            sized[os.path.relpath(full, path)] = size // MiB
    ordered = sorted(sized.items(), key=lambda pair: -pair[1])[:3]
    return Usage(used_mb=total // MiB, entries=entries, sizes=dict(ordered))


# --- the runtime state a process holds: its live runs and the two stop flags ------------------------


@dataclass
class Live:
    """What the sampler knows about one run between ticks: its last measurement and its answer."""

    run_dir: "RunDir"
    used_mb: int = 0
    entries: int = 0
    rate_mbps: float = 0.0
    refusal: "Refusal | None" = None


#: The runs this process owns and the sampler walks. Keyed by run id, so a closed run cannot be
#: measured and a second run cannot overwrite the first's entry (§2.4).
_LIVE: dict[str, Live] = {}
_LIVE_LOCK = threading.Lock()
#: ``{run id: why}`` — set when a crossing cannot be attributed to a live checker group, and cleared
#: only when that run closes: the excursion must not be compounded by a new run (§2.4, A-5).
_STOP_ADMISSIONS: dict[str, str] = {}


def stop_admissions() -> dict[str, str]:
    """The runs whose crossing stopped this process' admissions, and why.

    Read under the same lock the sampler writes it with, because the admission that must consult this
    is on another thread than the tick that sets it."""
    with _LIVE_LOCK:
        return dict(_STOP_ADMISSIONS)


def live() -> list[dict]:
    """The runs the sampler is walking, with its last measurement of each."""
    with _LIVE_LOCK:
        return [{"run": key, "used_mb": value.used_mb, "entries": value.entries,
                 "rate_mbps": round(value.rate_mbps, 1)} for key, value in _LIVE.items()]


# --- the locks the lifecycle takes ----------------------------------------------------------------


@contextlib.contextmanager
def _file_lock(name: str) -> Iterator[None]:
    """One of ``locks/<name>``, held across one decision. Anything but a clean take refuses: a bound
    that fails open is not a bound (§2.4), and reap is a bound on directories."""
    path = locks_root() / name
    try:
        locks_root().mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise PoolUnavailable(f"cannot open the {name} lock {path}: {exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            raise PoolUnavailable(f"cannot take the {name} lock {path}: {exc}") from exc
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _reap_lock() -> "contextlib.AbstractContextManager[None]":
    return _file_lock("reap.lock")


def _prune_lock() -> "contextlib.AbstractContextManager[None]":
    return _file_lock("prune.lock")


# --- the record's second half: launched, its group, and the declared ceilings -----------------------


def _read_entry(run: str, pid: int | None = None) -> dict:
    try:
        body = json.loads(_index_path(run, pid).read_text())
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _publish_record(run: "RunDir") -> None:
    """Rewrite ``run.json`` **and** its index entry from the run's own record — one body, two files
    (§2.5). Both writes are temp+rename, so a reader sees a complete record or none at all."""
    _write_json(run.path / "run.json", run.record)
    pid = run.record.get("pid")
    entry = _read_entry(run.run, pid)
    entry.update(run.record)
    entry.setdefault("charge", run.charge_mb)
    entry.setdefault("used", 0)
    try:
        _write_json(_index_path(run.run, pid), entry)
    except OSError:
        pass
    run.entry = entry


def inner_refusal(reason: str | None) -> dict:
    """An inner call's refusal in the bound run (``mcp/server._needs_run``): the keep decision that call's own
    run would have made at its close — keep rule 1 (a checker launched) or 2 (the reason cites the run) or
    ``--keep-artifacts`` — pinned on the shared run for its close, and where the directory will be. Empty
    with no live run bound. A launch earlier in the caller's call counts too: the run is one record."""
    run = _CURRENT.get()
    if run is None or run.closed:
        return {}
    with _LIVE_LOCK:
        kept = bool(run.record.get("launched") or _keep_artifacts() or _cites_run(reason, run.run, run.path))
        if kept:
            run.keep_pinned = True
    return {"run_dir": str(pool_root() / "kept" / run.run if kept else run.path), "run_dir_kept": kept}


def crossing() -> dict | None:
    """The sampler's answer published on the bound run, as a refusal body, or None (§2.4).

    An inner call (``mcp/server._needs_run``) shares its caller's run, so the crossing a tick publishes
    while it runs is adopted only at the caller's close. The inner call reads it here at its own return, so
    the caller receives the bound, not the verdict of a checker the tick killed ("kill the writer, keep the
    answer"). The directory holding the crossing's evidence is pinned kept."""
    run = _CURRENT.get()
    if run is None:
        return None
    with _LIVE_LOCK:
        state = _LIVE.get(run.run)
        found = state.refusal if state is not None else None
        if found is None:
            found = run.refusal
        if found is None:
            return None
        run.keep_pinned = True
    return {"refused": type(found).__name__, "reason": str(found),
            "run_dir": str(pool_root() / "kept" / run.run), "run_dir_kept": True}


def launched(pgid: int, *, run: "RunDir | None" = None) -> dict:
    """Record that a checker was launched in this run, with the group reap is allowed to kill (§2.5).

    ``pgid`` is the checker's own group, because its ``Popen`` passes ``start_new_session=True``
    (``process.py:429``); ``pgid_start`` is that *group leader's* start token, so a reused pid is never
    killed. The whole record is rewritten atomically, so reap can only read a complete group record."""
    target = run or _CURRENT.get()
    if target is None:
        return {}
    target.record["launched"] = True
    target.record["pgid"] = int(pgid)
    target.record["pgid_start"] = _process_start(int(pgid))
    _publish_record(target)
    return dict(target.record)


def ceiling(name: str, size_bytes: int, *, run: "RunDir | None" = None,
            config: PoolConfig | None = None) -> dict:
    """Declare the largest single artefact this step may write, and refuse now if it cannot fit (§2.4).

    Checked *before* the launch and before the run's first write, so a dump that cannot fit fails with
    the sentence that names it rather than mid-write as a disk failure. A refusal here closes the run
    dir at once: no checker ran, so keep rule 1 is false, and the refusal names the ceiling and not the
    run dir, so rule 2 is false too — the person gets ``run_dir_kept: false``."""
    cfg = config or PoolConfig.from_env()
    target = run or _CURRENT.get()
    if target is None:
        raise CeilingDoesNotFit(
            f"CeilingDoesNotFit: a {size_bytes // MiB} MiB {name} was declared with no run bound, so "
            f"there is no budget to fit it in")
    used_mb = _usage(target.path).used_mb
    remaining = max(0, cfg.run_mb - used_mb)
    want = max(1, (int(size_bytes) + MiB - 1) // MiB)
    if want > remaining:
        result = target.close(failed=True, keep=False)
        refusal = CeilingDoesNotFit(
            f"CeilingDoesNotFit: a {want} MiB {name} will not fit in the {remaining} MiB left of this "
            f"run's {cfg.run_mb} MiB quota ({used_mb} MiB already written, run dir {result['run_dir']}); "
            f"declare a smaller ceiling or raise DX_RUN_TMP_MB",
            ceiling_mb=want, remaining_mb=remaining)
        refusal.run_dir = result.get("run_dir")
        refusal.run_dir_kept = bool(result.get("run_dir_kept"))
        raise refusal
    ceilings = target.record.setdefault("ceilings", {})
    ceilings[name] = int(size_bytes)
    _publish_record(target)
    return {"run": target.run, "ceiling": name, "bytes": int(size_bytes), "remaining_mb": remaining}


# --- reap: the supervisor is outside what it owns (§2.5) -------------------------------------------


def _owns_pool() -> bool:
    """The pool carries *our* ``.pool`` marker: another tool's temp dir is not ours to sweep."""
    try:
        body = json.loads((pool_root() / ".pool").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(body, dict) and body.get("format") == 1 and body.get("home") == str(deixon_home())


def _owner_verdict(entry: dict) -> str:
    """``"dead"``, ``"alive"`` or ``"unknown"`` for the recorded owner — three answers, not two.

    ``_owner_dead`` collapses "the pid is gone" and "the token could not be read" into one answer, which
    is the right direction once a deadline has passed (the evidence is kept either way). Deleting a
    directory *at once* has no such slack — a ``ps`` that failed must not cost a live run its scratch —
    so the early path asks for a positive ``dead`` and keeps the directory on ``unknown``."""
    pid = entry.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return "dead"
    start = entry.get("start")
    if start is None:
        return "dead"
    if not hasattr(os, "killpg"):
        # no process groups here (Windows): ``os.kill(pid, 0)`` *terminates* the process on that platform,
        # so the liveness probe is not available and the start token is the whole test — the two-answer
        # rule this module had, kept for the platform that cannot ask the cheaper question
        current = _process_start(pid)
        return "dead" if current is None or current != start else "alive"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "dead"
    except (PermissionError, OSError):
        return "unknown"
    current = _process_start(pid)
    if current is None:
        return "unknown"
    return "alive" if current == start else "dead"


def _owner_dead(entry: dict) -> bool:
    """The recorded owner is positively gone, or its pid now names a different process (a reused pid).

    ``"unknown"`` — the pid exists but its start token could not be read — is *not* dead: the deadline
    rule and the early delete both keep the record and the next start asks again, which is the fail-safe
    direction for evidence and for a live run's scratch alike."""
    return _owner_verdict(entry) == "dead"


def _both_clocks_past(entry: dict, now_wall: float, now_mono: float) -> bool:
    """*Both* clocks past the deadline — a clock step or a suspend must not expire a live run."""
    deadline = entry.get("deadline")
    deadline_mono = entry.get("deadline_mono")
    if not isinstance(deadline, (int, float)) or not isinstance(deadline_mono, (int, float)):
        return False
    return now_wall >= float(deadline) and now_mono >= float(deadline_mono)


#: How long reap waits for a group it has just killed to leave the process table, before deleting the
#: directory that group was writing into. A group kill is asynchronous, and a writer that is still alive
#: recreates entries as fast as ``rmtree`` removes them — so the delete depends on the kill having landed.
_GROUP_GONE_S = 2.0


def _await_group_gone(pgid: int, timeout: float = _GROUP_GONE_S) -> bool:
    """Wait, bounded, for a killed group to be gone. ``False`` when it outlives the wait or is not ours to
    signal: the caller deletes anyway, because an unlinked directory costs nothing even with a writer."""
    if not hasattr(os, "killpg"):
        return False
    end = time.monotonic() + timeout
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except (PermissionError, OSError):
            return False
        if time.monotonic() >= end:
            return False
        time.sleep(0.02)


def _reap_dirs(now_wall: float, now_mono: float, report: dict) -> None:
    """Every ``run-*`` dir, by the ruling of 2026-12-10: kill early, delete by whether a refusal names it.

    A dead owner is the whole condition for the two acts, and neither waits for the deadline:

    - **kill early** — the group the record names is killed at the next start, so no run of a dead owner
      keeps writing for the deadline's 75 minutes;
    - **delete by whether a refusal names it** — a crashed run files no refusal, so its dir goes at this
      same start (the scope's *"kill a run, its temp is gone"*); a run whose crossing recorded a refusal
      that cites this path is kept until its deadline, because its refusal names it. The ledger entry is
      the thing that waits for the deadline in both cases (:func:`_reap_index`), so the reservation still
      stands while an orphan may still write.

    A dir with no index entry is still reapable by *its own* ``run.json`` alone: the record in the dir
    decides. The owner test is the expensive one — on a platform without ``/proc`` it is a ``ps`` child —
    and it is asked of every dir that is not this process's own live run, which is the cost of deciding
    without a deadline rather than a style.
    """
    root = pool_root()
    try:
        dirs = sorted(d for d in root.iterdir() if d.is_dir() and d.name.startswith("run-"))
    except OSError:
        dirs = []
    marked = _owns_pool()
    grace = _unmarked_grace_s()
    for path in dirs:
        with _LIVE_LOCK:
            mine = path.name in _LIVE
        if mine:
            continue
        try:
            record = json.loads((path / "run.json").read_text())
        except (OSError, ValueError):
            record = None
        if not isinstance(record, dict):
            # an unmarked dir: the one place the "never a stranger's dir" discipline is narrowed, and
            # narrowed to a dir deixon created, marked and owns. Its age rule is the only judge.
            try:
                age = now_wall - path.stat().st_mtime
            except OSError:
                continue
            if marked and age > grace:
                _rmtree(path)
                report["unmarked_reaped"].append({"run": path.name, "age_s": int(age)})
            else:
                report["unmarked_kept"].append({"run": path.name, "age_s": int(age),
                                                "pool_marked": marked})
            continue
        run_id = record.get("run") if isinstance(record.get("run"), str) else path.name
        if _owner_verdict(record) != "dead":
            report["dirs_kept"].append(path.name)
            continue
        # kill early: the recorded group, and only while its leader's token still matches
        pgid = record.get("pgid")
        pgid_start = record.get("pgid_start")
        if isinstance(pgid, int) and pgid > 0 and pgid_start:
            leader = _process_start(pgid)
            if leader is None:
                pass                                  # already gone: nothing to kill and nothing to report
            elif leader == pgid_start:
                _kill_group(pgid)
                _await_group_gone(pgid)
                report["killed"].append({"run": run_id, "pgid": pgid})
            else:
                report["group_kill_skipped"].append({"run": run_id, "why": "reuse", "pgid": pgid})
        # delete by whether a refusal names it: only a refusal citing this directory earns the deadline
        if _cites_run(record.get("refusal"), run_id, path) and not _both_clocks_past(record, now_wall, now_mono):
            report["dirs_kept"].append(path.name)
            report["refusals_kept"].append(path.name)
            continue
        _rmtree(path)
        if path.exists():
            # a writer we could not stop recreated it between the kill and the walk: say so rather than
            # claim a delete that did not happen — the next start tries again, and the entry still stands
            report["dirs_kept"].append(path.name)
            continue
        report["dirs_reaped"].append(path.name)


def _reap_index(now_wall: float, now_mono: float, report: dict) -> None:
    """The ledger, by the dead owner *and* both clocks — the one record that waits for the deadline.

    The ruling keeps this rule in both cases: a crashed run's directory is deleted at the next start, and
    its entry stays until the deadline, because the entry is the reservation while an orphaned writer may
    still write (C-7). So an entry with no dir is no longer unlinked on sight, and when the two records
    disagree **the dir's ``run.json`` decides**: an entry whose dir exists is judged on the dir's record,
    so a reap that judged the entry alone could unlink a reservation the dir still claims."""
    try:
        paths = sorted(runs_root().glob("*.json"))
    except OSError:
        paths = []
    for path in paths:
        try:
            entry = json.loads(path.read_text())
        except (OSError, ValueError):
            report["entries_unreadable"].append(path.name)
            continue
        if not isinstance(entry, dict):
            report["entries_unreadable"].append(path.name)
            continue
        run = entry.get("run")
        if not isinstance(run, str):
            report["entries_unreadable"].append(path.name)
            continue
        pid = entry.get("pid") if isinstance(entry.get("pid"), int) else None
        directory = pool_root() / run
        owner = entry
        if directory.is_dir():
            try:
                read = json.loads((directory / "run.json").read_text())
            except (OSError, ValueError):
                read = entry
            if isinstance(read, dict):
                owner = read
        if _both_clocks_past(owner, now_wall, now_mono) and _owner_dead(owner):
            _unlink_index(run, pid)
            report["entries_unlinked"].append(
                {"run": run, "why": "dead and past both clocks" if directory.is_dir()
                 else "no dir, dead and past both clocks"})
            continue
        report["entries_kept"].append(run)


def reap(*, config: PoolConfig | None = None, now_wall: float | None = None,
          now_mono: float | None = None) -> dict:
    """Kill what a dead owner left, delete its dir unless a refusal names it, and prune the ledger.

    Runs under ``locks/reap.lock``: two engines starting at once may both reach the same victim, and
    the loser of that race must not raise — every ``rmtree`` is ``ignore_errors`` and every unlink is
    ``missing_ok`` (A-9). ``reap()`` never deletes a run dir this process is walking, never touches a
    dir whose owner is live, and — the ruling of 2026-12-10 — kills a dead owner's recorded group at
    once and deletes its directory at once unless a refusal names that directory, in which case the
    directory waits for its deadline. The ledger entry waits for the deadline in both cases."""
    wall = time.time() if now_wall is None else now_wall
    mono = time.monotonic() if now_mono is None else now_mono
    report: dict = {"dirs_reaped": [], "dirs_kept": [], "refusals_kept": [], "unmarked_reaped": [],
                    "unmarked_kept": [], "killed": [], "group_kill_skipped": [], "entries_unlinked": [],
                    "entries_kept": [], "entries_unreadable": []}
    if config is not None:
        config.check()
    try:
        pool_root().mkdir(parents=True, exist_ok=True)
        runs_root().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PoolUnavailable(f"cannot create the run pool or the index dir: {exc}") from exc
    with _reap_lock():
        _reap_dirs(wall, mono, report)
        _reap_index(wall, mono, report)
    return report


# --- the kept prune: newest-dir prohibition > 7-day rule > the cap (§2.5) ---------------------------

KEPT_MAX_AGE_S = 7 * 24 * 60 * 60


def _kept_dirs() -> list[dict]:
    """Every ``kept/`` dir with its ordering key: ``started`` from *its own* ``run.json``, not mtime."""
    root = pool_root() / "kept"
    found: list[dict] = []
    try:
        dirs = sorted(d for d in root.iterdir() if d.is_dir())
    except OSError:
        return found
    for path in dirs:
        try:
            record = json.loads((path / "run.json").read_text())
        except (OSError, ValueError):
            record = {}
        started = record.get("started")
        if not isinstance(started, (int, float)):
            try:
                started = path.stat().st_mtime
            except OSError:
                continue
        found.append({"path": path, "run": path.name, "started": float(started),
                      "size_mb": _dir_mb(path), "record": record})
    found.sort(key=lambda d: (d["started"], d["run"]))
    return found


def prune(*, config: PoolConfig | None = None, now: float | None = None) -> dict:
    """Bring ``kept/`` back under ``DX_KEPT_MB`` without ever dropping the newest dir (§2.5).

    The read order is the page's precedence, complete and not readable two ways: **newest-dir
    prohibition > the 7-day rule > the cap**. A machine idle for eight days keeps exactly one dir, not
    none; a ``kept/`` over its cap only because one dir is over-sized is the ``over_charge`` case —
    the dir is kept, its own record gains the measured size, and the log says ``over_charge`` as the
    reason, which is the one *reported* non-convergence this design allows."""
    cfg = config or PoolConfig.from_env()
    cfg.check()
    at = time.time() if now is None else now
    report: dict = {"dropped": [], "kept": [], "over_charge": [], "used_mb": 0, "cap_mb": cfg.kept_mb}
    root = pool_root() / "kept"
    with _prune_lock():
        if not root.is_dir():
            return report
        dirs = _kept_dirs()
        if not dirs:
            return report
        newest = dirs[-1]
        live = dirs[:-1]
        dropped: set[str] = set()

        def drop(entry: dict, reason: str) -> None:
            _rmtree(entry["path"])
            dropped.add(entry["run"])
            report["dropped"].append({"run": entry["run"], "reason": reason,
                                      "size_mb": entry["size_mb"]})

        # (2) the 7-day rule, outranked only by the prohibition: dropped even when the cap is not reached
        for entry in live:
            if at - entry["started"] > KEPT_MAX_AGE_S:
                drop(entry, "7 days")

        # (3) the cap, oldest-``started`` first
        used = newest["size_mb"] + sum(e["size_mb"] for e in live if e["run"] not in dropped)
        while used > cfg.kept_mb:
            remaining = [e for e in live if e["run"] not in dropped]
            if not remaining:
                break
            victim = remaining[0]
            drop(victim, "cap")
            used -= victim["size_mb"]

        # the one reported non-convergence: a dir over its charge is the evidence of an enforcement
        # hole, kept anyway and attributed in its own record — never a prune that breaks the prohibition
        for entry in [newest] + [e for e in live if e["run"] not in dropped]:
            if entry["size_mb"] > cfg.charge_mb or entry["size_mb"] > cfg.kept_mb:
                record = dict(entry["record"]) or {"run": entry["run"]}
                record["over_charge"] = {"measured_mb": entry["size_mb"], "charge_mb": cfg.charge_mb,
                                         "kept_mb": cfg.kept_mb, "at": int(at)}
                with contextlib.suppress(OSError):
                    _write_json(entry["path"] / "run.json", record)
                report["over_charge"].append({"run": entry["run"], "measured_mb": entry["size_mb"]})

        report["kept"] = [e["run"] for e in dirs if e["run"] not in dropped]
        report["used_mb"] = newest["size_mb"] + sum(
            e["size_mb"] for e in live if e["run"] not in dropped)
    return report


# --- the sampler: one thread per process, every tick (§2.4) -----------------------------------------


def _largest_text(sizes: dict[str, int]) -> str:
    if not sizes:
        return "none"
    return ", ".join(f"{size} MiB {name}" for name, size in list(sizes.items())[:3])


def _ceiling_crossed(run: "RunDir", usage: Usage) -> tuple[str, int, int] | None:
    """The first declared ceiling an artefact crosses: tested **before** the aggregate quota, so a named
    cap keeps its own name (§2.4). ``(name, measured_mb, limit_mb)``."""
    for name, limit in sorted((run.record.get("ceilings") or {}).items()):
        if not isinstance(limit, (int, float)) or limit <= 0:
            continue
        measured = usage.size_of(name)
        if measured is None:
            continue
        limit_mb = max(1, (int(limit) + MiB - 1) // MiB)
        if measured > limit_mb:
            return name, measured, limit_mb
    return None


def _crossing(run: "RunDir", cfg: PoolConfig, usage: Usage) -> tuple[type, dict] | None:
    """The first unit crossed, as ``(refusal class, its words' parts)`` — in the order the answer names
    it: a declared ceiling, then bytes, then entries. Construction is the sampler's, because whether the
    crossing is attributable to a live checker is what its text must say (§2.4's second half)."""
    hit = _ceiling_crossed(run, usage)
    if hit is not None:
        name, measured, limit = hit
        return GraphTooLarge, {
            "measured": measured, "limit": limit, "ceiling": name,
            "words": f"{name} is {measured} MiB, over the {limit} MiB ceiling this step declared before "
                     f"it started — the run's own quota is {cfg.run_mb} MiB and this is not the quota"}
    if usage.used_mb > cfg.run_mb:
        return DiskQuota, {
            "measured": usage.used_mb, "limit": cfg.run_mb,
            "words": f"holds {usage.used_mb} MiB, over the {cfg.run_mb} MiB quota of a run admitted at "
                     f"its charge of {run.charge_mb} MiB"}
    if usage.entries > cfg.run_tmp_entries:
        return TooManyEntries, {
            "measured": usage.entries, "limit": cfg.run_tmp_entries,
            "words": f"holds {usage.entries} entries, over the {cfg.run_tmp_entries} budget of one run "
                     f"dir — bytes cannot see this unit, and 538,383 near-empty dirs are what it was "
                     f"made of"}
    return None


def _answer(run: "RunDir", crossed: tuple[type, dict], usage: Usage, pgid: int | None) -> Refusal:
    """The refusal the person reads, built once the attribution is known: the group's pid when there was
    one to kill, ``engine_writer: true`` when the crossing is not a checker's and so was not killable."""
    kind, parts = crossed
    stopped = (f"; killed the checker group {pgid} it recorded" if pgid is not None else
               "; engine_writer: true — the crossing is not attributable to a live checker group, so "
               "nothing was killed and admissions are stopped for this process until it closes")
    words = (f"{kind.__name__}: {run.path} {parts['words']}{stopped}; largest entries: "
             f"{_largest_text(usage.sizes)}")
    kwargs = {"run_dir": str(run.path), "measured": parts["measured"], "limit": parts["limit"],
              "largest": [(size * MiB, rel) for rel, size in usage.sizes.items()]}
    if kind in (GraphTooLarge, DiskQuota, TooManyEntries):
        kwargs["engine_writer"] = pgid is None
    if kind is GraphTooLarge:
        kwargs["ceiling"] = parts["ceiling"]
    if kind is DiskQuota:
        kwargs["stopped"] = f"checker group {pgid}" if pgid is not None else "engine_writer"
    return kind(words, **kwargs)


def _writer_group(run: "RunDir") -> int | None:
    """The recorded group, and only while its leader's start token still matches — else ``None``: an
    engine-side writer is not attributable to a checker and there is nothing to kill (§2.4, A-5)."""
    record = run.record
    pgid = record.get("pgid")
    pgid_start = record.get("pgid_start")
    if not record.get("launched") or not isinstance(pgid, int) or not pgid_start:
        return None
    if _process_start(pgid) != pgid_start:
        return None
    return pgid


class Sampler:
    """The walk of every live run dir this process owns, once every ``tick`` (§2.4's mid-flight layer).

    Order inside one tick, and the order is the mechanism: measure → **rewrite ``used``** (that one
    write is what makes the admission's Σ_live readable from another process, so it happens *before*
    any kill) → test the ceilings, then bytes, then entries → then, if a crossing is found, re-check
    ``run.closed``, kill the writer's group if the crossing is attributable to a live checker (else name
    it an ``engine_writer`` and stop admissions), and publish — **all inside ``_LIVE_LOCK``**, which is
    the same lock ``RunDir.close`` decides under, so a close and this publication cannot cross (B1). The
    engine process does not exit: ``memguard`` exits, and here that would throw away the answer.
    """

    def __init__(self, config: PoolConfig | None = None) -> None:
        self.config = config or PoolConfig.from_env()
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None

    def tick(self) -> list[dict]:
        cfg = self.config
        report: list[dict] = []
        with _LIVE_LOCK:
            targets = list(_LIVE.values())
        for state in targets:
            run = state.run_dir
            if run.closed:
                continue
            measured = _usage(run.path)
            # the rate is the volume's, measured: what one tick added. It is what the charge's overshoot
            # term assumes, so a slow volume reads tight and a fast one reads wide (§2.4).
            if state.used_mb and measured.used_mb >= state.used_mb:
                state.rate_mbps = (measured.used_mb - state.used_mb) / max(cfg.tick_s, 1)
            state.used_mb, state.entries = measured.used_mb, measured.entries
            _rewrite_used(run, measured.used_mb)
            if state.refusal is not None:
                # already answered. Its writer is dead, so the measurement can no longer cross anything new;
                # re-testing would re-attribute a *checker's* crossing to ``engine_writer`` on the next tick
                # (the killed group's leader has no start token any more) and stop admissions as if the
                # engine itself had overrun — the answer belongs to the crossing that produced it.
                report.append({"run": run.run, "used_mb": measured.used_mb, "entries": measured.entries,
                               "rate_mbps": round(state.rate_mbps, 1), "crossed": None, "killed": None,
                               "answered": type(state.refusal).__name__})
                continue
            crossed = _crossing(run, cfg, measured)
            answer = {"run": run.run, "used_mb": measured.used_mb, "entries": measured.entries,
                      "rate_mbps": round(state.rate_mbps, 1), "crossed": None, "killed": None}
            if crossed is None:
                report.append(answer)
                continue
            # the attribution decides both halves: the group to kill, and whether the answer is a bug
            # report (``engine_writer``) rather than a checker's own crossing (§2.4, A-5)
            pgid = _writer_group(run)
            # **B1, as the invariant it is:** publishing the crossing and deciding the close are one
            # decision under one lock. The re-check of ``run.closed`` is *inside* the section, the kill is
            # too, and the refusal is written into the run's own record before the lock is given back — so
            # a close either adopts this answer (and keeps the directory it names) or has already decided,
            # and this tick backs out instead of answering a path the call has deleted. Without the lock,
            # a tick that has passed its ``closed`` check can publish after the close decided success: the
            # caller then gets the verdict of a checker this tick has killed, and both answers are absent.
            with _LIVE_LOCK:
                if run.closed:
                    # the call closed while this tick was measuring: its own result stands, and a refusal
                    # published now would name a directory that close has already deleted
                    continue
                if pgid is not None:
                    _kill_group(pgid)
                refusal = _answer(run, crossed, measured, pgid)
                state.refusal = refusal
                # the refusal, and what unit it crossed, go into the run's own record: reap deletes a
                # directory by whether a refusal names it (2026-12-10's ruling), and the kept copy of a
                # crossed run is then its own evidence
                run.record["crossed"] = crossed[0].__name__
                run.record["refusal"] = str(refusal)
                if pgid is None:
                    # the excursion must not be compounded by a new run until this one closes (§2.4)
                    _STOP_ADMISSIONS[run.run] = "engine_writer"
                with contextlib.suppress(OSError):
                    _publish_record(run)
            if pgid is not None:
                answer["killed"] = pgid
                # the bytes this answer reports are read *after* the kill (§2.4), so the number the
                # person reads is what is left rather than what the crossing measured
                settled = _usage(run.path)
                state.used_mb, state.entries = settled.used_mb, settled.entries
                _rewrite_used(run, settled.used_mb)
                answer["used_mb"], answer["entries"] = settled.used_mb, settled.entries
            answer["crossed"] = crossed[0].__name__
            answer["refusal"] = str(refusal)
            answer["engine_writer"] = bool(getattr(refusal, "engine_writer", False))
            report.append(answer)
        if report:
            # the pool is pruned at every run open and every sampler tick (§2.5). A prune refusal must
            # not cost the tick's measurement, which is the field the admission reads.
            with contextlib.suppress(Refusal):
                prune(config=self.config)
        return report

    def _loop(self) -> None:
        while not self.stopped.wait(self.config.tick_s):
            with contextlib.suppress(Exception):
                self.tick()

    def start(self) -> "Sampler":
        self.thread = threading.Thread(target=self._loop, name="deixon-run-sampler", daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.stopped.set()


_SAMPLER: Sampler | None = None
_SAMPLER_LOCK = threading.Lock()


def start_sampler(config: PoolConfig | None = None) -> Sampler:
    """The one sampler thread this process has (§2.2: two threads today, plus this one, all declared).

    Idempotent, because a second engine start in the same process must not walk the pool twice."""
    global _SAMPLER
    with _SAMPLER_LOCK:
        if _SAMPLER is None or _SAMPLER.thread is None or not _SAMPLER.thread.is_alive():
            _SAMPLER = Sampler(config).start()
        return _SAMPLER


def sampler() -> Sampler | None:
    """The sampler this process started, if any — what a test drives a tick through."""
    return _SAMPLER


def _rewrite_used(run: "RunDir", used_mb: int) -> None:
    """The ledger's one field that is not written once per event (§2.5). Before any kill, never after."""
    pid = run.record.get("pid")
    entry = _read_entry(run.run, pid)
    if not entry:
        return
    if entry.get("used") == used_mb:
        return
    entry["used"] = int(used_mb)
    try:
        _write_json(_index_path(run.run, pid), entry)
    except OSError:
        pass
    run.entry = entry


_install_tempdir_shim()
