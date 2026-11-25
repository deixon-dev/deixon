"""Reproduction on real Java code, by the breakpoint scheduler."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from deixon_engine import repro_java as rj
from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.errors import BackendUnavailable


def _replay_available() -> tuple[bool, str]:
    """The JDI replay needs a JVM it can spawn and debug IPC (loopback) to drive it; a sandbox that
    blocks either skips these tests with the reason instead of failing them (gaps plan step 3)."""
    if os.environ.get("DX_FORCE_NO_REPLAY") == "1":
        return False, "forced off (DX_FORCE_NO_REPLAY=1)"
    if shutil.which("java") is None:
        return False, "needs java"
    try:
        subprocess.run(["java", "-version"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"cannot spawn java ({exc})"
    try:
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        c = socket.create_connection(srv.getsockname(), timeout=5)
        conn, _ = srv.accept()
        conn.sendall(b"x")
        ok = c.recv(1) == b"x"
        c.close()
        conn.close()
        srv.close()
    except OSError as exc:
        return False, f"loopback IPC blocked, likely sandboxed ({exc}); run unsandboxed"
    return (True, "") if ok else (False, "loopback IPC broken; run unsandboxed")


_OK, _WHY = _replay_available()
pytestmark = pytest.mark.skipif(not _OK, reason=_WHY)

FIX = Path(__file__).parent / "fixtures" / "java" / "replay" / "src"
COUNTER = "tests/fixtures/java/replay/src/rp/Counter.java"
LOCKED = "tests/fixtures/java/replay/src/rp/LockedCounter.java"
POINTS = {"read": (COUNTER, 8), "write": (COUNTER, 9)}
LOCKED_POINTS = {"read": (LOCKED, 8), "write": (LOCKED, 9)}
RACE = [("a", "read"), ("b", "read"), ("a", "write"), ("b", "write")]


def _run(steps: list[tuple[str, str]], threads: list[str]) -> TLCRun:
    """A counterexample: each step one thread's action, the thread its single argument."""
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    return TLCRun("invariant", "Inv", 12, 5, 5, len(trace) - 1, tuple(trace), None, {}, False, "", None)


@pytest.fixture(scope="module")
def classes(tmp_path_factory):
    return rj.compile_harness(sorted(FIX.rglob("*.java")), [], tmp_path_factory.mktemp("rp"))


def test_a_lost_update_reproduces_from_its_trace_and_every_serial_order_holds(classes):
    rep = rj.reproduce_java(_run(RACE, ["a", "b"]), harness="rp.LostUpdate", classpath=[classes], points=POINTS)
    assert rep.verdict == rj.REPRODUCED and rep.reproduced
    assert len(rep.runs) == 5 and all(r["outcome"] == "fails" and r["check"] == "lost update: x = 1, not 2"
                                      for r in rep.runs)
    assert [s["outcome"] for s in rep.serial_orders] == ["holds", "holds"]


def test_a_trace_the_monitor_forbids_is_not_reproducible(classes):
    # the model interleaves the two reads; the real code holds the monitor across them
    rep = rj.reproduce_java(_run(RACE, ["a", "b"]), harness="rp.LockedLostUpdate", classpath=[classes],
                            points=LOCKED_POINTS, timeout=2)
    assert rep.verdict == rj.NOT_REPRODUCIBLE and not rep.reproduced
    assert "blocked on a monitor in rp.LockedCounter.inc" in rep.message
    assert rep.serial_orders == []


def test_a_one_thread_failure_in_every_order_is_a_defect_not_a_race(classes):
    rep = rj.reproduce_java(_run([("a", "read"), ("a", "write")], ["a"]), harness="rp.AlwaysWrong",
                            classpath=[classes], points=POINTS, runs=2)
    assert rep.verdict == rj.DETERMINISTIC and not rep.reproduced
    assert rep.serial_orders == [{"order": ["a"], "outcome": "fails", "check": "x = 1, not 2"}]


def test_a_schedule_naming_a_step_the_thread_is_not_at_is_refused(classes):
    r = rj.replay([("a", "write")], harness="rp.LostUpdate", classpath=[classes], threads=["a", "b"],
                  points=POINTS, timeout=2)
    assert r["outcome"] == "schedule_error" and r["detail"] == "step 1 (a write): a is parked at read, not write"


def test_a_serial_order_of_the_lost_update_holds_and_the_check_reads_real_state(classes):
    assert rj.serial(["b", "a"], harness="rp.LostUpdate", classpath=[classes])["outcome"] == "holds"


def test_a_step_with_no_location_is_not_reproducible_before_any_run(classes):
    rep = rj.reproduce_java(_run(RACE, ["a", "b"]), harness="rp.LostUpdate", classpath=[classes],
                            points={"read": POINTS["read"]})
    assert rep.verdict == rj.NOT_REPRODUCIBLE and rep.runs == [] and "['write']" in rep.message


def test_the_serial_controls_are_every_permutation_then_rotations_and_the_reverse():
    assert len(rj.serial_orders(["a", "b", "c"])) == 6
    big = rj.serial_orders(list("abcde"))
    assert big[0] == list("abcde") and big[1] == list("bcdea") and big[-1] == list("edcba") and len(big) == 6


def test_a_missing_shim_jar_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(rj, "JAR", tmp_path / "absent.jar")
    with pytest.raises(BackendUnavailable):
        rj._jar()


def test_a_step_line_holding_a_lambda_parks_once(classes):
    # an early replay: stateTransition(HALF_OPEN, s -> new HalfOpenState(..)) parked again inside the lambda
    swap = "tests/fixtures/java/replay/src/rp/Swap.java"
    r = rj.replay([("a", "flip")], harness="rp.Flip", classpath=[classes], threads=["a"], points={"flip": (swap, 10)})
    assert r["outcome"] == "holds" and r["parks"] == ["a flip", "a <end>"]
