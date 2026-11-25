"""Run TLC and SANY, and parse what they report.

Output formats were captured from TLC 2026.05.26 (2026-10-04), re-verified on TLC v1.8.0 (2026-11-10; fetched verified, see tools/jars.yaml):
exit 0 = no error, 11 = deadlock, 12 = invariant violated, 13 = temporal property
violated; anything else is an error in the spec or its configuration.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import BackendUnavailable, SpecError
from .process import ProcessResult, jar, java, run

DEFAULT_TIMEOUT = 300

# Every TLC run is deterministic: the same spec and cfg give the same verdict AND the same
# counterexample, so a confirmation id or a recorded trace is reproducible. Unless told otherwise TLC picks its
# fingerprint polynomial (``-fp``) at random on every run. Single-worker breadth-first search makes a safety trace
# independent of it, but the liveness checker searches a behaviour graph keyed by fingerprint, so the lasso it
# reports changed from run to run (one liveness spec gave 6 different traces in 6 runs; with ``-fp 0``,
# one trace). ``-seed`` drives only TLC's random choices (simulation, RandomElement); it is fixed so
# nothing random is left. ``-workers 1``: several workers race for the BFS queue, which reorders states and
# can change the trace found. Each run also gets a fresh ``-metadir``. Measured cost: none (TLC already ran
# single-worker; the polynomial index does not change the work done).
DETERMINISM = ("-workers", "1", "-fp", "0", "-seed", "0")


@dataclass(frozen=True)
class TraceState:
    index: int
    action: str  # "<Initial predicate>" -> "Init"; "Stuttering"; or the action name
    values: dict[str, str]
    args: tuple[str, ...] = ()  # actual parameters of a parameterised action, e.g. ("A",)


@dataclass(frozen=True)
class TLCRun:
    outcome: str  # clean | invariant | property | deadlock | timeout | error
    violated: str | None
    exit_code: int | None
    distinct_states: int | None
    states_generated: int | None
    depth: int | None
    trace: tuple[TraceState, ...]
    back_to_state: int | None
    coverage: dict[str, tuple[int, int]]  # action -> (distinct, total)
    implied_temporal_checked: bool
    message: str
    raw: ProcessResult = field(repr=False, compare=False)

    @property
    def complete(self) -> bool:
        """True when TLC explored the whole state space (coverage is then meaningful)."""
        return self.outcome == "clean"


_STATES = re.compile(r"^([\d,]+) states generated, ([\d,]+) distinct states found", re.M)
_DEPTH = re.compile(r"^The depth of the complete state graph search is (\d+)\.", re.M)
_COVERAGE = re.compile(r"^<(\w+) line \d+, col \d+ to line \d+, col \d+ of module \w+>: (\d+):(\d+)\s*$", re.M)
_STATE_HEAD = re.compile(r"^State (\d+): (.*)$")
# a step through an instantiated module is labelled <C!CRead("a") line ...>: the action is CRead
_ACTION = re.compile(r"^<(?:\w+!)*(\w+)(?:\((.*?)\))?(?: line .*)?>$")
_VALUE = re.compile(r"^/\\ (\w+) = (.*)$")
_BACK_TO = re.compile(r"^Back to state (\d+)", re.M)


def _int(text: str) -> int:
    return int(text.replace(",", ""))


def _parse_trace(lines: list[str]) -> tuple[tuple[TraceState, ...], int | None]:
    states: list[TraceState] = []
    cur: dict | None = None
    back_to = None
    for line in lines:
        head = _STATE_HEAD.match(line)
        if head:
            if cur:
                states.append(TraceState(cur["i"], cur["a"], cur["v"], cur["args"]))
            label = head.group(2).strip()
            args: tuple[str, ...] = ()
            if label == "<Initial predicate>":
                action = "Init"
            elif label.startswith("Stuttering"):
                action = "Stuttering"
            else:
                m = _ACTION.match(label)
                action = m.group(1) if m else label
                if m and m.group(2):
                    args = tuple(a.strip().strip('"') for a in m.group(2).split(","))
            cur = {"i": int(head.group(1)), "a": action, "v": {}, "args": args}
            continue
        m = _BACK_TO.match(line)
        if m:
            back_to = int(m.group(1))
            continue
        val = _VALUE.match(line)
        if val and cur is not None:
            cur["v"][val.group(1)] = val.group(2)
        elif cur is not None and cur["v"] and line.startswith("   ") and not line.startswith("/\\"):
            last = list(cur["v"])[-1]
            cur["v"][last] += " " + line.strip()
    if cur:
        states.append(TraceState(cur["i"], cur["a"], cur["v"], cur["args"]))
    return tuple(states), back_to


_SANY_LOC = re.compile(r"^line (\d+), col (\d+) to line \d+, col \d+ of module (\w+)$")


def sany_errors(out: str) -> list[str]:
    """SANY's errors as "Module line L, col C: message", plus a parse error's "Encountered ..." line.

    SANY prints, after "*** Errors: n" (or "***Parse Error***"), a location line, a blank
    line and the message; warnings use the same layout after "*** Warnings: n" and are skipped.
    """
    lines = [l.strip() for l in out.splitlines()]
    errs: list[str] = []
    in_errors, i = False, 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("*** Errors") or line.startswith("***Parse Error***"):
            in_errors = True
        elif line.startswith("*** Warnings"):
            in_errors = False
        elif in_errors and line.startswith("Encountered"):
            errs.append(line)
        elif in_errors and (loc := _SANY_LOC.match(line)):
            j = i + 1
            while j < len(lines) and not lines[j]:
                j += 1
            msg = []
            while j < len(lines) and lines[j] and not _SANY_LOC.match(lines[j]):
                msg.append(lines[j])
                j += 1
            errs.append(f"{loc.group(3)} line {loc.group(1)}, col {loc.group(2)}: {' '.join(msg)}")
            i = j
            continue
        elif in_errors and line.startswith("Could not find module"):
            errs.append(line)
        i += 1
    return list(dict.fromkeys(errs))


_CAUSE_SKIP = ("Finished", "Progress(", "TLC2 ", "Running ", "Parsing ", "Semantic ", "Linting ", "Starting ",
              "Computing ", "Warning:", "The depth", "***")
_FRAME = re.compile(r"^\d+\.\s+Line\b")
_JAVA_FRAME = re.compile(r"^\s*at\s+\S")


def _error_context(lines: list[str]) -> str:
    """Cause and location for a TLC error message as ``" | ..."`` suffix parts ("" when TLC
    gave nothing more): the detail lines after the first ``Error:`` line (TLC's nested cause, e.g. the
    comparison that failed evaluation), ``Line .. in <module>`` stack frames after a stack-trace header, and
    the failing state's label when TLC printed a trace. Each part is bounded."""
    parts = []
    first = next((i for i, l in enumerate(lines) if l.startswith("Error:")), None)
    if first is not None:
        detail = []
        for l in lines[first + 1:]:
            if l.startswith("Error:") or _STATE_HEAD.match(l):
                break
            t = l.strip()
            if not t or t.startswith(_CAUSE_SKIP) or "states generated" in t or _JAVA_FRAME.match(t):
                continue
            detail.append(t)
            if len(detail) >= 4:
                break
        if detail:
            parts.append(" ".join(detail)[:500])
    frames: list[str] = []
    in_trace = False
    for l in lines:
        if "stack trace" in l.lower():
            in_trace = True
            continue
        if in_trace:
            if _FRAME.match(l) or _JAVA_FRAME.match(l):
                frames.append(l.strip())
                if len(frames) >= 4:
                    break
            elif l.strip():
                break
    if frames:
        parts.append("at " + "; ".join(frames)[:500])
    heads = [l for l in lines if _STATE_HEAD.match(l)]
    if heads:
        m = _STATE_HEAD.match(heads[-1])
        assert m is not None
        parts.append(f"failing state: {m.group(1)}: {m.group(2)}"[:300])
    return "".join(f" | {p}" for p in parts)


def parse_tlc(result: ProcessResult) -> TLCRun:
    out = result.stdout + "\n" + result.stderr
    lines = out.splitlines()
    m = _STATES.findall(out)
    generated, distinct = (_int(m[-1][0]), _int(m[-1][1])) if m else (None, None)
    d = _DEPTH.search(out)
    coverage = {name: (int(a), int(b)) for name, a, b in _COVERAGE.findall(out)}
    implied = "Implied-temporal checking" in out
    trace_start = next((i for i, l in enumerate(lines)
                        if l.startswith("Error: The behavior up to this point is:")
                        or l.startswith("Error: The following behavior constitutes a counter-example:")), None)
    trace, back_to = _parse_trace(lines[trace_start + 1:]) if trace_start is not None else ((), None)

    violated = None
    if result.timed_out:
        outcome, message = "timeout", "TLC was stopped by the timeout"
    elif result.exit_code == 0:
        outcome, message = "clean", "no error found"
    elif (inv := re.search(r"^Error: Invariant (\w+) is violated", out, re.M)):
        outcome, violated, message = "invariant", inv.group(1), inv.group(0)
    elif (prop := re.search(r"^Error: Temporal propert(?:y|ies) (\w+)? ?(?:was|were) violated", out, re.M)):
        outcome, violated, message = "property", prop.group(1), prop.group(0)
    elif (act := re.search(r"^Error: Action property (\w+) is violated", out, re.M)):
        # a named [][A]_v property
        outcome, violated, message = "property", act.group(1), act.group(0)
    elif (act := re.search(r"^Error: Action property (line \d+, col \d+ to line \d+, col \d+ of module (\w+)) "
                           r"is violated", out, re.M)):
        # the [][A]_v part of a PROPERTY reached through an instance (e.g. a refinement's interface spec):
        # TLC gives only its location
        outcome, violated, message = "property", f"action property of {act.group(2)}", act.group(0)
    elif re.search(r"^Error: Deadlock reached", out, re.M):
        outcome, message = "deadlock", "Deadlock reached"
    else:
        errs = [l for l in lines if l.startswith("Error") or "***" in l or "Exception" in l]
        if "Parsing or semantic analysis failed" in out:
            # the generic line says nothing; SANY's own errors say where and what
            errs = ["Parsing or semantic analysis failed"] + sany_errors(out)
            outcome, message = "error", " | ".join(errs[:6])
        elif errs:
            outcome = "error"
            message = " | ".join(errs[:6]) + _error_context(lines)
        else:
            outcome, message = "error", f"TLC exited {result.exit_code}"
    return TLCRun(outcome, violated, result.exit_code, distinct, generated,
                  int(d.group(1)) if d else None, trace, back_to, coverage, implied, message, result)


def _library(library) -> list[str]:
    """JVM flag that lets TLC and SANY find INSTANCEd modules (interfaces, platform modules) elsewhere."""
    dirs = [str(Path(d).resolve()) for d in (library or [])]
    return [f"-DTLA-Library={':'.join(dirs)}"] if dirs else []


def run_tlc(module: str | Path, cfg: str | Path, *, timeout: float = DEFAULT_TIMEOUT,
            deadlock: bool = True, library: list[str | Path] | None = None) -> TLCRun:
    """Model-check ``module`` with ``cfg``. A failure to start TLC is BackendUnavailable.

    ``library`` lists directories searched for modules the spec EXTENDS or INSTANCEs.
    """
    module, cfg = Path(module).resolve(), Path(cfg).resolve()
    with tempfile.TemporaryDirectory(prefix="dxe-tlc-") as meta:
        cmd = [java(), "-XX:+UseParallelGC", *_library(library), "-cp", str(jar("tla2tools.jar")), "tlc2.TLC",
               *DETERMINISM, "-noGenerateSpecTE", "-coverage", "1", "-metadir", meta,
               "-config", str(cfg)]
        if not deadlock:
            cmd.append("-deadlock")
        cmd.append(module.stem)
        result = run(cmd, timeout=timeout, cwd=module.parent)
    if not result.timed_out and result.exit_code not in (0, 11, 12, 13) and \
            ("Error: Could not find or load main class" in result.stderr or "Unable to access jarfile" in result.stderr):
        raise BackendUnavailable(result.stderr.strip()[:500])
    return parse_tlc(result)


@dataclass(frozen=True)
class SanyResult:
    ok: bool
    errors: tuple[str, ...]


def run_sany(module: str | Path, *, timeout: float = 60, library: list[str | Path] | None = None) -> SanyResult:
    """Parse and semantically check a module. SANY exits 0 even on errors; read the text."""
    module = Path(module).resolve()
    result = run([java(), *_library(library), "-cp", str(jar("tla2tools.jar")), "tla2sany.SANY", module.name],
                 timeout=timeout, cwd=module.parent)
    if result.timed_out:
        raise SpecError(f"SANY timed out on {module}")
    out = result.stdout + result.stderr
    markers = ("***Parse Error***", "*** Errors", "Semantic error", "Lexical error",
               "Encountered", "Fatal errors", "Could not find module")
    bad = [l.strip() for l in out.splitlines()
           if any(k in l for k in markers) and "SANY2 Version" not in l]
    return SanyResult(not bad, tuple(dict.fromkeys(bad + sany_errors(out))) if bad else ())
