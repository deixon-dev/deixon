"""Reproduction on real Java code: a counterexample becomes a bug only when it fails on the real code.

The Java form of ``repro.reproduce``. A TLC trace is turned into a schedule (``dxshim.scheduler.schedule_from_trace``,
shared with Python) and followed on the real code by the breakpoint scheduler in ``tools/dx-java-replay.jar``
(``shims/java``, ``dev.deixon.replay.Controller``). Its interleaving points are JDI breakpoints at the spec's step
lines (``trace.points.step_points``: the ``@at`` tags), so the code under test runs unchanged.

The harness is a Java class implementing ``dev.deixon.replay.Harness`` (``setup``, ``workers``, ``check``); its
source is compiled here against the code's classpath.

**The verdict,** as ``repro.reproduce``'s:
- a schedule that cannot be followed (a thread at another step, ended, or not parking again within the timeout, a
  monitor wait among them) in any counterexample run: **not reproducible**, with the controller's reason;
- a counterexample run that does not end: **inconclusive**;
- some counterexample run whose check holds: **not reproduced**;
- every counterexample run fails: every serial order of the trace's threads runs (all permutations up to
  ``MAX_PERMUTED`` threads; beyond, each rotation and the reverse):
  - some serial order holds: **reproduced**, an interleaving race;
  - every serial order fails: with one thread a **deterministic** defect, not a race; with two or more, still
    **reproduced** (a race may fail in every serial order);
  - otherwise (an order that did not end, none holding): **control inconclusive**. A hang is never a failing control.

Each replay runs in its own JVM with a hard wall-clock limit.

Not yet: wiring ``reproduce_counterexample`` to Java, waits inside the schedule (a thread blocked in
``Object.wait`` or a ``Condition`` is refused, not accepted as ``dxshim`` does), threads the code starts, deadlocks.
"""

from __future__ import annotations

import itertools
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .checker import process
from .checker.tlc import TLCRun
from .repro import _pcs, _dxshim_path

JAR = Path(os.environ.get("DX_JAVA_REPLAY_JAR") or Path(__file__).resolve().parents[2] / "tools" / "dx-java-replay.jar")
MAX_PERMUTED = 4

REPRODUCED = "reproduced"
DETERMINISTIC = "deterministic"
NOT_REPRODUCED = "not_reproduced"
NOT_REPRODUCIBLE = "not_reproducible"
INCONCLUSIVE = "inconclusive"
CONTROL_INCONCLUSIVE = "control_inconclusive"


@dataclass
class JavaReproduction:
    verdict: str
    reproduced: bool
    schedule: list[tuple[str, str]]
    threads: list[str]
    runs: list[dict] = field(default_factory=list)            # the counterexample order's runs
    serial_orders: list[dict] = field(default_factory=list)   # {order, outcome: holds | fails | hang | error}
    message: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _jar() -> Path:
    if not JAR.is_file():
        raise process.BackendUnavailable(f"the Java replay shim {JAR} is missing: build shims/java (its pom.xml says how)")
    return JAR


def compile_harness(sources: list[str | Path], classpath: list[str | Path], out: str | Path) -> Path:
    """Compile harness sources against ``classpath`` and the shim into ``out`` (with line information)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cp = os.pathsep.join([str(_jar()), *map(str, classpath)])
    r = process.run([process.javac(), "-g", "-nowarn", "-d", str(out), "-cp", cp, *map(str, sources)], timeout=120)
    if r.exit_code != 0:
        raise RuntimeError(f"the harness does not compile:\n{r.stdout}{r.stderr}")
    return out


def _parse(text: str) -> dict:
    """The run's lines: ``DXTHROW``, ``DXRESULT`` (from the child), ``DXPARK`` and ``DXOUTCOME`` (from the controller)."""
    res: dict = {"check": None, "result": None, "outcome": None, "thrown": [], "parks": []}
    for line in text.splitlines():
        if line.startswith("DXPARK "):
            res["parks"].append(line[len("DXPARK "):])
        elif line.startswith("DXTHROW "):
            res["thrown"].append(line[len("DXTHROW "):])
        elif line.startswith("DXRESULT "):
            w = line[len("DXRESULT "):].split(" ", 1)
            res["result"] = w[0]
            res["check"] = w[1] if len(w) > 1 else None
        elif line.startswith("DXOUTCOME "):
            res["outcome"] = line[len("DXOUTCOME "):]
    return res


def replay(schedule: list[tuple[str, str]], *, harness: str, classpath: list[str | Path], threads: list[str],
           points: dict[str, tuple[str, int]], copies: int = 1, timeout: float = 5.0,
           hard_timeout: float | None = None) -> dict:
    """One run in the schedule's order. ``points``: step -> (source path, line).

    Returns ``{"outcome": "fails" | "holds" | "schedule_error" | "hang" | "error", "check", "detail", "thrown"}``."""
    cp = os.pathsep.join([str(_jar()), *map(str, classpath)])
    lines = [f"java_home {process.resolve_jdk()}", f"classpath {cp}", f"harness {harness}", f"copies {copies}",
             f"threads {','.join(threads)}", f"timeout {timeout}"]
    lines += [f"point {line} {step} {src}" for step, (src, line) in points.items()]
    lines += [f"step {t} {s}" for t, s in schedule]
    hard = hard_timeout or (40 + timeout * (len(schedule) + len(threads) + 6))
    tmp = Path(tempfile.mkdtemp(prefix="dxe-jreplay-"))
    try:
        cfg = tmp / "replay.cfg"
        cfg.write_text("\n".join(lines) + "\n")
        r = process.run([process.java(), "-cp", str(_jar()), "dev.deixon.replay.Controller", str(cfg)],
                        timeout=hard)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return _classify(r, hard)


def serial(order: list[str], *, harness: str, classpath: list[str | Path], copies: int = 1,
           hard_timeout: float = 60.0) -> dict:
    """One run of the threads one after another in ``order``, with no debugger."""
    cp = os.pathsep.join([str(_jar()), *map(str, classpath)])
    r = process.run([process.java(), "-cp", cp, "dev.deixon.replay.Main", "serial", harness, str(copies),
                     ",".join(order)], timeout=hard_timeout)
    return _classify(r, hard_timeout, debugger=False)


def _classify(r, hard: float, debugger: bool = True) -> dict:
    res = _parse(r.stdout or "")
    detail = (r.stderr or "").strip()[-2000:]
    if r.timed_out:
        return {"outcome": "hang", "check": None, "detail": f"hang (timeout {hard:g}s)", "thrown": res["thrown"], "parks": res["parks"]}
    outcome = res["outcome"] or ""
    if debugger and outcome.startswith("schedule_error"):
        return {"outcome": "schedule_error", "check": None, "detail": outcome[len("schedule_error "):],
                "thrown": res["thrown"], "parks": res["parks"]}
    if res["result"] == "fail":
        return {"outcome": "fails", "check": res["check"], "detail": "", "thrown": res["thrown"], "parks": res["parks"]}
    if res["result"] == "hold" and (outcome == "ok" or not debugger):
        return {"outcome": "holds", "check": None, "detail": "", "thrown": res["thrown"], "parks": res["parks"]}
    return {"outcome": "error", "check": None, "detail": detail or outcome or f"exit {r.exit_code}",
            "thrown": res["thrown"], "parks": res["parks"]}


def serial_orders(threads: list[str]) -> list[list[str]]:
    """Every permutation up to ``MAX_PERMUTED`` threads; beyond, each rotation and the reverse."""
    if len(threads) <= MAX_PERMUTED:
        return [list(p) for p in itertools.permutations(threads)]
    rot = [threads[i:] + threads[:i] for i in range(len(threads))]
    return rot + [list(reversed(threads))]


def trace_threads(run: TLCRun, pc_var: str = "pc") -> list[str]:
    """The trace's threads: the keys of the first state's pc, in sorted order."""
    return sorted(_pcs(run.trace[0].values, pc_var))


def reproduce_java(run: TLCRun, *, harness: str, classpath: list[str | Path], points: dict[str, tuple[str, int]],
                   copies: int = 1, runs: int = 5, timeout: float = 5.0, pc_var: str = "pc",
                   step_of: dict[str, str] | None = None) -> JavaReproduction:
    """Replay a counterexample on the real code, ``runs`` times, then its serial controls (the module docstring)."""
    _dxshim_path()
    from dxshim.scheduler import schedule_from_trace
    sched = schedule_from_trace(run.trace, pc_var=pc_var, step_of=step_of)
    threads = trace_threads(run, pc_var)
    missing = sorted({s for _, s in sched} - set(points))
    rep = JavaReproduction(NOT_REPRODUCED, False, sched, threads)
    if missing:
        rep.verdict = NOT_REPRODUCIBLE
        rep.message = f"step(s) {missing} have no location in the code (an @at tag on the action)"
        return rep
    for _ in range(runs):
        r = replay(sched, harness=harness, classpath=classpath, threads=threads, points=points, copies=copies,
                   timeout=timeout)
        rep.runs.append(r)
        if r["outcome"] != "fails":
            break
    last = rep.runs[-1]
    if last["outcome"] == "schedule_error":
        rep.verdict, rep.message = NOT_REPRODUCIBLE, f"the schedule cannot be followed: {last['detail']}"
        return rep
    if last["outcome"] in ("hang", "error"):
        rep.verdict, rep.message = INCONCLUSIVE, f"a counterexample run did not complete: {last['detail']}"
        return rep
    if last["outcome"] == "holds":
        n = len(rep.runs)
        rep.message = f"the check held on run {n} of the counterexample order" + (
            f" (it failed on runs 1-{n - 1})" if n > 1 else "")
        return rep
    for order in serial_orders(threads):
        s = serial(order, harness=harness, classpath=classpath, copies=copies)
        rep.serial_orders.append({"order": order, "outcome": s["outcome"], "check": s["check"]})
    outs = [s["outcome"] for s in rep.serial_orders]
    if "holds" in outs:
        rep.verdict, rep.reproduced = REPRODUCED, True
        held = rep.serial_orders[outs.index("holds")]["order"]
        rep.message = (f"every counterexample run fails ({last['check']}); the serial order {held} holds: "
                       "the failure needs the interleaving")
    elif all(o == "fails" for o in outs):
        if len(threads) == 1:
            rep.verdict = DETERMINISTIC
            rep.message = f"one thread, and it fails on its own ({last['check']}): a defect, not a race"
        else:
            rep.verdict, rep.reproduced = REPRODUCED, True
            rep.message = f"every counterexample run and every serial order fails ({last['check']})"
    else:
        rep.verdict = CONTROL_INCONCLUSIVE
        rep.message = "no serial order holds, and some did not complete: the control decides nothing"
    return rep
