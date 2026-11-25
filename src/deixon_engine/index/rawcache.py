"""The parameterized raw-facts cache behind ``index.java_cache`` and ``index.go_cache``.

One tree, one entry per name under ``<state folder>/cache/``: the extractor's
output keyed by every source file under the root outside dot folders (path and
content), the extractor tool's bytes and the runtime binary's identity; and the
built inputs keyed by the raw key, the resolved root and the engine's sources.
Entries are ``{"key": ..., "value": ...}``, written atomically; a miss
overwrites. A second process waits on the tree lock; heavy calls share the
machine-wide slots. The cache never raises; ``<DX_*_CACHE>=0`` turns an arm off.

The per-language modules pass their exact constants, so Java's entry names,
key domains and env var are byte-identical to before the cache was shared.
"""

from __future__ import annotations

import fcntl
import functools
import gzip
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Spec:
    raw_name: str        # e.g. "java-raw.json.gz"
    inputs_name: str
    lock_name: str       # e.g. "java.lock"
    suffix: str | tuple  # sources covered by the raw key, e.g. ".java" (a tuple for multi-suffix trees)
    raw_domain: str      # e.g. "dx-java-raw 1"
    inputs_domain: str
    env_var: str         # e.g. "DX_JAVA_CACHE"
    tool_tag: str        # key section for the extractor binary, e.g. "jar"
    runtime_tag: str     # key section for the runtime binary, e.g. "java"
    prune: tuple = ()    # dir names skipped by the sources walk (e.g. "node_modules")


def enabled(spec: Spec) -> bool:
    return os.environ.get(spec.env_var, "1") != "0"


def _dir(root: Path) -> Path:
    from ..layout import state_path
    return state_path(root, "cache")


def _sources(root: Path, spec: Spec):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in spec.prune)
        for f in sorted(files):
            if f.endswith(spec.suffix):
                yield Path(dirpath, f)


def _digest(paths, base: Path, h) -> None:
    for p in paths:
        try:
            data = p.read_bytes()
        except OSError:
            data = b"\0unreadable"
        h.update(p.relative_to(base).as_posix().encode() + b"\0" + hashlib.sha256(data).digest())


def raw_key(spec: Spec, root: Path, tool: Path, runtime: str, extra: str = "") -> str:
    h = hashlib.sha256(f"{spec.raw_domain}\0".encode())
    _digest(_sources(root, spec), root, h)
    h.update(b"\0" + spec.tool_tag.encode() + b"\0" + hashlib.sha256(tool.read_bytes()).digest())
    st = os.stat(runtime)
    h.update(f"\0{spec.runtime_tag}\0{os.path.realpath(runtime)}\0{st.st_size}\0{st.st_mtime_ns}".encode())
    if extra:
        h.update(b"\0" + extra.encode())      # e.g. grammar versions (empty for Java/Go: keys identical)
    return h.hexdigest()


def inputs_key(spec: Spec, rkey: str, root: Path, engine: Path | None = None) -> str:
    engine = _ENGINE if engine is None else engine
    h = hashlib.sha256(f"{spec.inputs_domain}\0{rkey}\0{root.resolve()}\0".encode())
    _digest(sorted(engine.rglob("*.py")), engine, h)
    return h.hexdigest()


def read(spec: Spec, root: Path, name: str, key: str):
    """The value stored under ``name`` when its key is ``key``, else None."""
    if not enabled(spec):
        return None
    try:
        with gzip.open(_dir(root) / name, "rt", encoding="utf-8") as f:
            entry = json.load(f)
        return entry["value"] if entry.get("key") == key else None
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        return None


def write(spec: Spec, root: Path, name: str, key: str, value_json: str) -> None:
    """Store ``value_json`` (a JSON text) under ``name`` with ``key``; best effort."""
    if not enabled(spec):
        return
    tmp = None
    try:
        d = _dir(root)
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=d)
        with os.fdopen(fd, "wb") as out, gzip.GzipFile(fileobj=out, mode="wb", compresslevel=3, mtime=0) as f:
            f.write(b'{"key":' + json.dumps(key).encode() + b',"value":' + value_json.encode() + b"}")
        os.replace(tmp, d / name)
        tmp = None
    except OSError:
        pass
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


@contextmanager
def locked(spec: Spec, root: Path):
    """Hold the tree's build lock: a second process building the same tree waits, then reads the first one's entry.
    Not re-entrant within one process (``flock`` is per open file): take it once per build."""
    f = None
    if enabled(spec):
        try:
            d = _dir(root)
            d.mkdir(parents=True, exist_ok=True)
            f = open(d / spec.lock_name, "w")
            fcntl.flock(f, fcntl.LOCK_EX)
        except OSError:
            if f is not None:
                f.close()
            f = None
    try:
        yield
    finally:
        if f is not None:
            fcntl.flock(f, fcntl.LOCK_UN)
            f.close()


def heavy_slots() -> int:
    """Machine-wide heavy slots: ``DX_HEAVY_SLOTS``, default 2. ``0`` disables; garbage falls back."""
    try:
        v = int((os.environ.get("DX_HEAVY_SLOTS") or "2").strip())
    except (ValueError, AttributeError):
        return 2
    return 2 if v < 0 else v


@contextmanager
def heavy_slot():
    """Hold one of N machine-wide heavy slots (``heavy_slots``): files ``slot-<i>.lock`` under
    ``<tmp>/deixon-heavy``, ``fcntl`` exclusive. Scans non-blocking in order, sleeps 0.05 s when all are held.
    Never raises: an unwritable temp dir proceeds without limiting. Take inside ``locked`` (tree lock outer)."""
    n = heavy_slots()
    if n <= 0:
        yield
        return
    try:
        d = Path(tempfile.gettempdir()) / "deixon-heavy"
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        yield
        return
    f = None
    try:
        while f is None:
            for i in range(n):
                try:
                    cand = open(d / f"slot-{i}.lock", "w")
                except OSError:
                    continue
                try:
                    fcntl.flock(cand, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    cand.close()
                    continue
                f = cand
                break
            if f is None:
                time.sleep(0.05)
        yield
    finally:
        if f is not None:
            try:
                fcntl.flock(f, fcntl.LOCK_UN)
            except OSError:
                pass
            f.close()


def heavy(fn):
    """Hold one machine-wide heavy slot for the whole call: the in-process Python hogs
    (``index.python.build_index``, ``index.concurrency.concurrency_facts``) share the slots the extractor
    paths take, so concurrent heavy calls in one server process cannot stack RSS past the per-process
    ceiling and kill the server. Never nest: takes are not re-entrant (a nested take self-deadlocks),
    so this wraps only functions that take no slot inside."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with heavy_slot():
            return fn(*args, **kwargs)
    return wrapper


def cached_raw(spec: Spec, root: Path, *, tool: Path, runtime: str, argv: list[str], timeout: float,
                err: type[Exception], missing_msg: str, failed_msg: str) -> dict:
    """The extractor's raw facts for ``root``: the cached entry while sources, tool and runtime are unchanged,
    else from running ``argv`` (``checker.process.run``). Raises ``err`` when the tool is missing or fails."""
    import json as _json

    from ..checker.process import run as _run

    with locked(spec, root):
        with heavy_slot():
            if not tool.exists():
                raise err(missing_msg)
            key = raw_key(spec, root, tool, runtime)
            raw = read(spec, root, spec.raw_name, key)
            if raw is not None:
                return raw
            r = _run(argv, timeout=timeout)
            if r.exit_code != 0:
                raise err(f"{failed_msg} ({r.exit_code}): {(r.stderr or '')[-2000:]}")
            raw = _json.loads(r.stdout)
            write(spec, root, spec.raw_name, key, r.stdout.strip())
            return raw


def cached_raw_fn(spec: Spec, root: Path, *, tool: Path, runtime: str, produce, timeout: float,
                  extra: str = "") -> dict:
    """``cached_raw`` for in-process producers (no subprocess): the cached entry while sources, tool,
    runtime and ``extra`` are unchanged, else ``produce()``. ``timeout`` is advisory (honoured only as
    documentation: in-process calls cannot be killed); failures propagate from ``produce``."""
    import json as _json

    with locked(spec, root):
        with heavy_slot():
            key = raw_key(spec, root, tool, runtime, extra)
            raw = read(spec, root, spec.raw_name, key)
            if raw is not None:
                return raw
            raw = produce()
            write(spec, root, spec.raw_name, key, _json.dumps(raw, sort_keys=True))
            return raw


def cached_inputs(spec: Spec, root: Path, *, rkey: str, raw_fn, build=None, engine: Path | None = None):
    """The inputs for ``root``: the cached entry while raw key, root and engine are unchanged, else built from
    ``raw_fn()`` (called only on a miss, so a warm inputs entry never runs the extractor). ``build`` defaults
    to ``facts.raw.inputs_from_raw``; the drivers pass their module's own import so tests keep counting builds.

    The lock is taken in two episodes: ``raw_fn`` locks on its own, and ``locked``/``heavy_slot`` are not
    re-entrant (a nested take self-deadlocks), so the fetch runs between them, never inside."""
    from ..facts.contract import dumps, load
    from .. import progress as _progress

    if build is None:
        from ..facts.raw import inputs_from_raw as build

    with locked(spec, root):
        with heavy_slot():
            key = inputs_key(spec, rkey, root, engine)
            doc = read(spec, root, spec.inputs_name, key)
            if doc is not None:
                try:
                    return load(doc)
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass                                            # an entry this engine cannot read is a miss
    raw = raw_fn()
    with locked(spec, root):
        with heavy_slot():
            _progress.complete_stage("extract")
            inputs = build(raw, root)
            if enabled(spec):
                write(spec, root, spec.inputs_name, key, dumps(inputs))
            return inputs
