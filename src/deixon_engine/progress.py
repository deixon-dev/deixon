"""Progress estimates with refinement for long engine tools.

Each long tool call reports an upfront estimate from tree size, then periodic
updates with a refined ETA as stages complete -- on stderr (``{"progress":
{...}}`` JSON lines, terminals only so piped ``2>&1`` output still parses as
one JSON document; ``DX_PROGRESS=1`` forces them on) and as MCP progress
notifications (for agent clients). Same engine code drives both channels:

- the MCP server installs :class:`ProgressMiddleware`, which binds the request's
  session to a context variable the engine reads from any thread;
- a stderr-only sink (``Sink(stderr=True)``) is available to any caller that binds it;
- with no sink bound (plain library use) everything is silent.

Percent is plan progress (completed predicted seconds over the original total:
monotonic, never over 100); the ETA carries the news when the run is slower or
faster than predicted. Progress must never fail a tool: every send is guarded.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import json
import os
import sys
import time
from pathlib import Path

SCALE_MIN = 0.2
SCALE_MAX = 5.0
MIN_INTERVAL_S = 2.0
MIN_PREDICTED_S = 2.0
HEARTBEAT_S = 30.0

#: Upfront model: base seconds plus per-file and per-function rates. Calibrated
#: coarsely (a large Java tree: 468 files / 7518 functions / 491 s; another
#: ~160 s alone); the tracker rescales from measured rate after the first work
#: completes, so model error only affects the first estimate. Unknown tools get
#: a flat default rather than a size curve the data never supported.
_RATES = {
    "propose_slices": {"base": 5.0, "per_file": 0.02, "per_function": 0.06},
    "first_look_report": {"base": 30.0, "per_file": 0.05, "per_function": 0.0},
    "census_report": {"base": 2.0, "per_file": 0.01, "per_function": 0.0},
}
_DEFAULT_SECONDS = 30.0

_SKIP_DIRS = frozenset({
    "node_modules", "target", "build", "dist", "__pycache__", ".git", ".venv", ".tox",
})


def predict(tool: str, metrics: dict) -> float:
    """Upfront seconds for ``tool`` over a tree of ``metrics`` (files, functions)."""
    rate = _RATES.get(tool)
    if rate is None:
        return _DEFAULT_SECONDS
    seconds = rate["base"] + rate["per_file"] * metrics.get("files", 0) \
        + rate["per_function"] * metrics.get("functions", 0)
    return max(1.0, seconds)


def count_files(root: str | Path, suffixes: tuple[str, ...] | None = None) -> int:
    """Source files under ``root`` with one of ``suffixes`` (default: every engine language);
    dot dirs and build output skipped."""
    if suffixes is None:
        from .index.node import NODE_SOURCE_SUFFIXES
        suffixes = (".py", ".java", ".go", *NODE_SOURCE_SUFFIXES)
    n = 0
    for dirpath, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and d not in _SKIP_DIRS]
        n += sum(1 for f in files if f.endswith(suffixes))
    return n


def emit_stderr(payload: dict, stream=None) -> None:
    """One ``{"progress": ...}`` line to ``stream`` (stderr by default)."""
    print(json.dumps({"progress": payload}), file=stream or sys.stderr, flush=True)


def stderr_wants_progress(stream=None) -> bool:
    """Whether stderr progress lines are welcome: terminals, unless ``DX_PROGRESS`` says otherwise.

    Programmatic callers read 2>&1 and parse one JSON dict, so pipes stay clean by default;
    ``DX_PROGRESS=1`` forces lines on (scripts that want them, tests), ``=0`` forces silence."""
    override = os.environ.get("DX_PROGRESS")
    if override == "1":
        return True
    if override == "0":
        return False
    stream = stream if stream is not None else sys.stderr
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def post_to_loop(loop, coro_fn, *args, timeout: float = 5.0):
    """Run ``coro_fn(*args)`` on a live loop from a worker thread; silent no-op without one."""
    if loop is None:
        return None
    try:
        fut = asyncio.run_coroutine_threadsafe(coro_fn(*args), loop)
        fut.result(timeout=timeout)
    except Exception:
        pass
    return None


def _message(event: dict) -> str:
    return ("{tool}: {stage} ({pct:.0f}%, ETA {eta:.0f}s)".format(
        tool=event.get("tool", "?"), stage=event.get("stage", "?"),
        pct=event.get("pct", 0.0), eta=event.get("eta_s", 0.0)))[:200]


class Sink:
    """Where a tracker's events go: stderr lines and/or one MCP request's notifications."""

    def __init__(self, stderr: bool = False, ctx=None, loop=None):
        self.stderr = stderr
        self.ctx = ctx
        self.loop = loop

    def __call__(self, event: dict) -> None:
        if self.stderr and stderr_wants_progress():
            try:
                emit_stderr(event)
            except Exception:
                pass
        if self.ctx is not None:
            try:
                report = self.ctx.session.report_progress
            except AttributeError:
                return
            post_to_loop(self.loop, report, event.get("pct", 0.0), 100.0, _message(event))


current_sink: contextvars.ContextVar = contextvars.ContextVar("deixon_progress_sink", default=None)


class ProgressMiddleware:
    """Bind the request's session as the progress sink around each tool call (server-side)."""

    async def __call__(self, ctx, call_next):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        token = current_sink.set(Sink(stderr=True, ctx=ctx, loop=loop))
        try:
            return await call_next(ctx)
        finally:
            current_sink.reset(token)


class Tracker:
    """Stage-based progress with a refined ETA. ``stages`` is [(name, predicted seconds)]."""

    def __init__(self, tool: str, stages: list, sink=None, clock=time.monotonic,
                 min_interval_s: float = MIN_INTERVAL_S):
        self.tool = tool
        self.stages = [(name, float(pred)) for name, pred in stages]
        self.sink = sink
        self.clock = clock
        self.min_interval_s = min_interval_s
        self.original_total = max(sum(p for _, p in self.stages), 1e-9)
        self.t0 = None
        self.stage_idx = 0
        self.frac = 0.0
        self._last_emit = 0.0
        self._last_pct = -1.0
        self._beat = None

    def _completed(self) -> float:
        done = sum(p for _, p in self.stages[:self.stage_idx])
        if self.stage_idx < len(self.stages):
            done += self.frac * self.stages[self.stage_idx][1]
        return done

    def _event(self) -> dict:
        elapsed = self.clock() - self.t0
        completed = self._completed()
        total = sum(p for _, p in self.stages)
        scale = elapsed / completed if completed > 0 else 1.0
        scale = min(max(scale, SCALE_MIN), SCALE_MAX)
        if self.stage_idx < len(self.stages):
            stage = self.stages[self.stage_idx][0]
        else:
            stage = self.stages[-1][0] if self.stages else ""
        return {"tool": self.tool, "stage": stage,
                "pct": round(100.0 * min(completed / self.original_total, 1.0), 1),
                "elapsed_s": round(elapsed, 1),
                "eta_s": round(elapsed + max(total - completed, 0.0) * scale, 1),
                "estimate_s": round(self.original_total, 1)}

    def _send(self, force: bool) -> None:
        sink = self.sink if self.sink is not None else current_sink.get()
        if sink is None:
            return
        now = self.clock()
        if not force and now - self._last_emit < self.min_interval_s:
            return
        self._last_emit = now
        event = self._event()
        self._last_pct = event["pct"]
        try:
            sink(event)
        except Exception:
            pass

    def begin(self) -> None:
        """Emit the upfront estimate (pct 0, ETA = predicted total)."""
        self.t0 = self.clock()
        self._send(force=True)

    def complete_stage(self, name: str) -> None:
        """Mark ``name`` done; the next stage becomes current. Always emitted. Unknown names
        (another path's vocabulary) are ignored without emitting."""
        names = [stage for stage, _ in self.stages]
        if name not in names:
            return
        self.stage_idx = max(self.stage_idx, names.index(name) + 1)
        self.frac = 0.0
        self._send(force=True)

    def fraction(self, stage: str, done: int, total: int) -> None:
        """Intra-stage progress (done/total of the current stage); throttled."""
        if self.stage_idx < len(self.stages) and self.stages[self.stage_idx][0] == stage and total > 0:
            self.frac = min(max(done / total, 0.0), 1.0)
            self._send(force=False)

    def restage(self, predictions: dict[str, float]) -> None:
        """Replace predicted seconds for not-yet-completed stages (better information). Always emitted."""
        for i, (stage, _) in enumerate(self.stages):
            if i >= self.stage_idx and stage in predictions:
                self.stages[i] = (stage, float(predictions[stage]))
        self._send(force=True)

    def elapsed(self) -> float | None:
        """Seconds since :meth:`begin`, or None when never begun (cost reporting reads this)."""
        if self.t0 is None:
            return None
        return self.clock() - self.t0

    def complete(self) -> None:
        """Emit the final event (pct 100), unless the last event already said 100."""
        self.stage_idx = len(self.stages)
        self.frac = 0.0
        if self._last_pct == 100.0:
            return
        self._send(force=True)

    def _poll(self) -> None:
        """One heartbeat check: emit when the throttle interval has passed (thread calls this)."""
        self._send(force=False)

    def start_heartbeat(self, every_s: float = HEARTBEAT_S) -> None:
        """Emit periodic updates from a daemon thread, so long opaque waits (a JVM, TLC, git)
        still push honest ETA updates. The thread only reads; emitting honors the throttle."""
        import threading

        if self._beat is not None:
            return
        stop = threading.Event()
        self._beat = stop

        def loop() -> None:
            while not stop.wait(every_s):
                try:
                    self._poll()
                except Exception:
                    pass

        worker = threading.Thread(target=loop, name="deixon-progress", daemon=True)
        worker.start()

    def close(self) -> None:
        """Stop the heartbeat thread, if running."""
        beat, self._beat = self._beat, None
        if beat is not None:
            beat.set()


class _NullTracker:
    """A tracker that stays silent (predictions below the noise floor). Same API, no events.
    It still times, so cost reporting works on fast calls."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.t0 = None

    def begin(self) -> None:
        self.t0 = self.clock()

    def complete_stage(self, name: str) -> None:
        pass

    def fraction(self, stage: str, done: int, total: int) -> None:
        pass

    def restage(self, predictions: dict[str, float]) -> None:
        pass

    def elapsed(self) -> float | None:
        """Seconds since :meth:`begin`, or None when never begun (cost reporting reads this)."""
        if self.t0 is None:
            return None
        return self.clock() - self.t0

    def complete(self) -> None:
        pass

    def close(self) -> None:
        pass


current_tracker: contextvars.ContextVar = contextvars.ContextVar("deixon_progress_tracker",
                                                                  default=None)


@contextlib.contextmanager
def track(tool: str, stages: list, sink=None, min_predicted_s: float = MIN_PREDICTED_S,
          clock=time.monotonic, min_interval_s: float = MIN_INTERVAL_S,
          heartbeat_s: float = HEARTBEAT_S):
    """Track one tool call through ``stages`` ([(name, predicted seconds)]), bound to a context
    variable the engine reports through. Below ``min_predicted_s`` total the tracker is null
    (fast calls stay silent). The heartbeat runs only inside the block; an exception skips the
    final event but still resets the variable and stops the thread."""
    total = sum(p for _, p in stages)
    tr = Tracker(tool, stages, sink=sink, clock=clock, min_interval_s=min_interval_s) \
        if total >= min_predicted_s else _NullTracker(clock=clock)
    token = current_tracker.set(tr)
    try:
        tr.begin()
        if not isinstance(tr, _NullTracker):
            tr.start_heartbeat(heartbeat_s)
        yield tr
        tr.complete()
    finally:
        try:
            tr.close()
        finally:
            current_tracker.reset(token)


def complete_stage(name: str) -> None:
    """Mark the current tracker's stage done; silent with no tracker."""
    tr = current_tracker.get()
    if tr is not None:
        tr.complete_stage(name)


def fraction(stage: str, done: int, total: int) -> None:
    """Intra-stage progress on the current tracker; silent with no tracker."""
    tr = current_tracker.get()
    if tr is not None:
        tr.fraction(stage, done, total)


def restage(predictions: dict[str, float]) -> None:
    """Replace remaining predictions on the current tracker; silent with no tracker."""
    tr = current_tracker.get()
    if tr is not None:
        tr.restage(predictions)


def tracked(tool: str, stages_fn, **track_kw):
    """Decorator: run the function under ``track`` with stages from ``stages_fn(*args, **kwargs)``.

    No signature change (``functools.wraps``: help and schema generation see through), no
    reindenting. Extra keywords (``sink=``, ...) go to :func:`track`."""

    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            with track(tool, stages_fn(*a, **k), **track_kw):
                return fn(*a, **k)

        return inner

    return deco


def _root_of(*a, **k) -> str:
    if "root" in k and k["root"] is not None:
        return k["root"]
    return a[0] if a else "."


def propose_slices_stages(*a, **k) -> list:
    """Even stage splits over the predicted total (v1 calibration; measured refinement corrects)."""
    from .index.go import is_go_tree
    from .index.java import is_java_tree
    from .index.node import is_node_tree

    root = _root_of(*a, **k)
    total = predict("propose_slices", {"files": count_files(root)})
    names = ("extract", "build", "candidates", "patterns", "history", "grouping") \
        if is_java_tree(root) or is_go_tree(root) or is_node_tree(root) \
        else ("index", "facts", "patterns", "history", "census", "grouping")
    return [(n, total / len(names)) for n in names]


def first_look_stages(*a, **k) -> list:
    """Even stage splits over the predicted total (v1 calibration; measured refinement corrects)."""
    root = _root_of(*a, **k)
    total = predict("first_look_report", {"files": count_files(root)})
    return [(n, total / 4) for n in ("inputs", "data-model", "depth", "assembly")]
