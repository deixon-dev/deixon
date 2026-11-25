"""Progress estimates with refinement for long engine tools.

Each long tool call reports an upfront estimate from tree size, then periodic
updates with a refined ETA as stages complete -- on stderr (JSON lines, shell
callers) and as MCP progress notifications (agent clients). Same engine code
drives both channels; with no sink active everything is silent.
"""

from __future__ import annotations

import io
import json

import pytest

import deixon_engine.progress as P


def test_predict_scales_with_tree_size_and_has_a_floor():
    small = P.predict("propose_slices", {"files": 10, "functions": 0})
    big = P.predict("propose_slices", {"files": 500, "functions": 7500})
    assert 0 < small < big
    assert P.predict("propose_slices", {"files": 0, "functions": 0}) > 0


def test_predict_unknown_tool_falls_back_to_a_default():
    assert P.predict("no_such_tool", {"files": 100}) == P.predict("no_such_tool", {"files": 200}) > 0


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _tracker(stages=(("a", 10.0), ("b", 30.0))):
    clock, out = Clock(), []
    tr = P.Tracker("tool", [(n, p) for n, p in stages], sink=out.append, clock=clock,
                   min_interval_s=1000.0)
    return tr, clock, out


def test_tracker_reports_monotonic_plan_percent():
    tr, clock, out = _tracker()
    tr.begin()
    assert out[-1]["pct"] == 0.0
    clock.t = 5.0
    tr.complete_stage("a")
    assert out[-1]["pct"] == 25.0
    assert out[-1]["stage"] == "b"
    clock.t = 50.0
    tr.complete()
    assert out[-1]["pct"] == 100.0


def test_eta_refines_by_measured_rate():
    tr, clock, out = _tracker()
    tr.begin()
    assert out[-1]["eta_s"] == 40.0
    clock.t = 20.0                        # stage a took 2x its prediction
    tr.complete_stage("a")
    assert out[-1]["eta_s"] == 20.0 + 30.0 * 2.0


def test_eta_scale_is_clamped_against_tiny_samples():
    tr, clock, out = _tracker(stages=(("a", 0.001), ("b", 30.0)))
    tr.begin()
    clock.t = 10.0                        # 10000x over on a 1ms stage
    tr.complete_stage("a")
    assert out[-1]["eta_s"] == 10.0 + 30.0 * P.SCALE_MAX


def test_throttle_suppresses_rapid_fraction_updates():
    tr, clock, out = _tracker()
    tr.begin()
    n = len(out)
    clock.t = 1.0
    tr.fraction("a", 1, 100)
    tr.fraction("a", 2, 100)
    assert len(out) == n                   # throttled: same stage, too soon
    clock.t = 2000.0
    tr.fraction("a", 3, 100)
    assert len(out) == n + 1               # interval passed: emitted


def test_stage_changes_and_completion_always_emit():
    tr, clock, out = _tracker()
    tr.begin()
    n = len(out)
    tr.complete_stage("a")                 # same timestamp: still emitted
    assert len(out) == n + 1
    tr.complete()
    assert len(out) == n + 2 and out[-1]["pct"] == 100.0


def test_complete_after_a_full_completion_is_silent():
    tr, clock, out = _tracker(stages=(("a", 10.0),))
    tr.begin()
    tr.complete_stage("a")
    assert out[-1]["pct"] == 100.0
    n = len(out)
    tr.complete()
    assert len(out) == n


def test_restage_updates_remaining_predictions():
    tr, clock, out = _tracker()
    tr.begin()
    clock.t = 10.0
    tr.complete_stage("a")                 # on pace: scale 1.0
    assert out[-1]["eta_s"] == 40.0
    tr.restage({"b": 60.0})                # better information: b costs 60, not 30
    assert out[-1]["eta_s"] == 10.0 + 60.0


def test_stderr_line_shape():
    err, events = io.StringIO(), []
    P.emit_stderr({"tool": "t", "stage": "s"}, stream=err)
    doc = json.loads(err.getvalue())
    assert doc["progress"]["tool"] == "t"
    assert set(doc) == {"progress"}


def test_no_sink_is_silent(capsys):
    tr = P.Tracker("tool", [("a", 1.0)], sink=None)
    tr.begin()
    tr.complete_stage("a")
    tr.complete()
    assert capsys.readouterr().err == ""


def test_middleware_sets_and_resets_the_sink():
    import asyncio

    from deixon_engine.progress import ProgressMiddleware, current_sink

    seen = []

    class Ctx:
        pass

    async def call_next(ctx):
        seen.append(current_sink.get())
        return {"ok": True}

    async def go():
        assert current_sink.get() is None
        out = await ProgressMiddleware()(Ctx(), call_next)
        assert current_sink.get() is None
        return out

    assert asyncio.run(go()) == {"ok": True}
    assert seen[0] is not None and seen[0].ctx is not None


def test_mcp_notifications_reach_the_request_from_a_worker_thread():
    import asyncio

    anyio = pytest.importorskip("anyio")

    calls = []

    class Session:
        async def report_progress(self, progress, total=None, message=None):
            calls.append((progress, total, message))

    class Ctx:
        session = Session()

    def tool_fn():
        with P.track("tiny", [("s", 100.0)], min_predicted_s=0.0):
            pass
        return {"ok": True}

    async def call_next(ctx):
        return await anyio.to_thread.run_sync(tool_fn)

    async def go():
        assert await P.ProgressMiddleware()(Ctx(), call_next) == {"ok": True}

    asyncio.run(go())
    assert calls and calls[0][1] == 100.0 and calls[-1][0] == 100.0
    assert "tiny" in (calls[-1][2] or "")


def test_thread_bridge_delivers_to_a_live_loop_and_swallows_without_one():
    import asyncio
    import threading

    from deixon_engine.progress import post_to_loop

    got = []

    async def target(x):
        got.append(x)

    loop = asyncio.new_event_loop()
    worker = threading.Thread(target=loop.run_forever)
    worker.start()
    try:
        assert post_to_loop(loop, target, 7) is None
        assert got == [7]
    finally:
        loop.call_soon_threadsafe(loop.stop)
        worker.join()
    assert post_to_loop(None, target, 8) is None   # no loop: silent no-op
    assert got == [7]


def test_count_files_skips_dotdirs_and_counts_suffixes(tmp_path):
    (tmp_path / "a.py").write_text("x")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "b.py").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.java").write_text("x")
    assert P.count_files(tmp_path, (".py",)) == 1
    assert P.count_files(tmp_path, (".py", ".java")) == 2


def test_track_context_manager_emits_begin_complete_and_resets_var():
    events = []
    with P.track("propose_slices", [("s", 1.0)], sink=events.append,
                 min_predicted_s=0.0) as tr:
        assert P.current_tracker.get() is tr
    assert P.current_tracker.get() is None
    assert [e["pct"] for e in events] == [0.0, 100.0]
    assert events[0]["estimate_s"] > 0


def test_track_silences_tiny_predictions():
    events = []
    with P.track("propose_slices", [("s", 0.001)], sink=events.append):
        P.complete_stage("s")
    assert events == []


def test_track_exception_skips_complete_but_resets_var():
    import pytest

    events = []
    with pytest.raises(ValueError):
        with P.track("propose_slices", [("s", 100.0)], sink=events.append,
                     min_predicted_s=0.0):
            raise ValueError("boom")
    assert P.current_tracker.get() is None
    assert [e["pct"] for e in events] == [0.0]


def test_module_helpers_noop_without_tracker():
    assert P.current_tracker.get() is None
    P.complete_stage("s")
    P.fraction("s", 1, 2)
    P.restage({"s": 3.0})


def test_heartbeat_poll_emits_on_elapsed():
    clock, out = Clock(), []
    tr = P.Tracker("tool", [("a", 100.0)], sink=out.append, clock=clock, min_interval_s=10.0)
    tr.begin()
    assert len(out) == 1
    clock.t = 5.0
    tr._poll()
    assert len(out) == 1
    clock.t = 11.0
    tr._poll()
    assert len(out) == 2 and out[-1]["elapsed_s"] == 11.0


def test_unknown_stage_names_are_ignored():
    # shared engine code reports both paths' vocabularies; only listed stages move the tracker
    clock, out = Clock(), []
    tr = P.Tracker("tool", [("a", 10.0)], sink=out.append, clock=clock, min_interval_s=0.0)
    tr.begin()
    tr.complete_stage("nope")
    tr.fraction("nope", 5, 10)
    assert len(out) == 1 and out[-1]["stage"] == "a" and out[-1]["pct"] == 0.0
    tr.complete_stage("a")
    assert out[-1]["pct"] == 100.0


def test_cli_binds_a_stderr_sink_around_tool_calls(monkeypatch, capsys):
    import types

    import deixon_engine.mcp.cli as cli

    def tiny():
        with P.track("tiny", [("s", 100.0)]):
            pass
        return {"ok": True}

    fake = types.SimpleNamespace(_tool_manager=types.SimpleNamespace(
        _tools={"tiny": types.SimpleNamespace(fn=tiny)}))
    monkeypatch.setattr(cli, "build_server", lambda **kw: fake)
    monkeypatch.setenv("DX_PROGRESS", "1")
    assert cli._call(["tiny", "{}"]) == (0, {"ok": True})
    assert '"progress"' in capsys.readouterr().err


def test_stderr_progress_goes_only_to_terminals_unless_forced(monkeypatch):
    # agents read 2>&1 and parse one JSON dict; progress must not break them
    import io

    class Tty(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.delenv("DX_PROGRESS", raising=False)
    assert P.stderr_wants_progress(io.StringIO()) is False
    assert P.stderr_wants_progress(Tty()) is True
    monkeypatch.setenv("DX_PROGRESS", "1")
    assert P.stderr_wants_progress(io.StringIO()) is True
    monkeypatch.setenv("DX_PROGRESS", "0")
    assert P.stderr_wants_progress(Tty()) is False


def test_sink_honors_the_terminal_gate(monkeypatch, capsys):
    monkeypatch.delenv("DX_PROGRESS", raising=False)
    P.Sink(stderr=True)({"tool": "t"})
    assert capsys.readouterr().err == ""      # captured stderr is not a tty
    monkeypatch.setenv("DX_PROGRESS", "1")
    P.Sink(stderr=True)({"tool": "t"})
    assert '"progress"' in capsys.readouterr().err


def test_build_server_registers_the_progress_middleware():
    from deixon_engine.mcp.server import build_server

    assert any(isinstance(m, P.ProgressMiddleware) for m in build_server().middleware)


def test_tracked_runs_the_function_under_a_tracker():
    import inspect

    events = []

    @P.tracked("tiny", lambda *a, **k: [("s", 100.0)], sink=events.append, min_predicted_s=0.0)
    def tiny(x, y=1):
        P.complete_stage("s")
        return x + y

    assert tiny(1) == 2
    assert [e["pct"] for e in events] == [0.0, 100.0]  # begin, stage; final dup suppressed
    assert P.current_tracker.get() is None
    assert list(inspect.signature(tiny).parameters) == ["x", "y"]  # help still sees through


def test_tracked_propagates_exceptions_and_resets():
    import pytest

    @P.tracked("tiny", lambda *a, **k: [("s", 100.0)], min_predicted_s=0.0)
    def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        boom()
    assert P.current_tracker.get() is None
