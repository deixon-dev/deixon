"""Apalache, the symbolic second backend for TLA+ (bounded, SMT-backed).

TLC stays the default everywhere. Apalache engages when TLC demonstrably
cannot reach (timeout) on an annotated spec, or when explicitly asked:
same verdict shapes (``TLCRun``-compatible traces), symbolic reach on
data-heavy slices, bounded lengths disclosed per verdict. A missing
binary or SMT solver is ``BackendUnavailable``, never a verdict
(GOVERNANCE.md Rule 5); a spec Snowcat rejects is the caller's problem
to report, never silently judged.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import BackendUnavailable, SpecError
from ..tla.cfg import TlcConfig
from ..tla.text import TlaModule, primed_variables
from ..tools.fetch import resolve_apalache
from .process import run
from .tlc import TraceState

DEFAULT_LENGTH = 10
CINIT_NAME = "CInitAuto"

__all__ = ["DEFAULT_LENGTH", "CINIT_NAME", "ApalacheRun", "z3", "has_apalache_annotations",
           "cinit_from_cfg", "stage_for_apalache", "init_next_of", "run_apalache", "itf_to_trace",
           "render_itf_value"]


@dataclass(frozen=True)
class ApalacheRun:
    outcome: str  # clean | violated | error | timeout
    violated: str | None
    exit_code: int | None
    trace: tuple[TraceState, ...]
    message: str
    length: int
    raw: object = field(repr=False, compare=False)


def z3() -> str:
    """The SMT solver Apalache shells out to (soft prerequisite: probed at
    use, never globally — a backend used by one path must not gate the
    rest). ``DEIXON_Z3`` must still sit on ``PATH``: the child process
    inherits the environment as-is."""
    override = os.environ.get("DEIXON_Z3")
    if override:
        path = Path(override)
        if not (path.is_file() and os.access(path, os.X_OK)):
            raise BackendUnavailable(f"DEIXON_Z3={override} is not an executable file")
        if str(path.parent) not in os.environ.get("PATH", "").split(os.pathsep):
            raise BackendUnavailable(f"DEIXON_Z3={override} is not on PATH, "
                                     f"where the Apalache child process looks for z3")
        return override
    found = shutil.which("z3")
    if found is None:
        raise BackendUnavailable("Apalache needs the z3 SMT solver on PATH (or $DEIXON_Z3)")
    return found


def has_apalache_annotations(text: str) -> bool:
    """Cheap tripwire: Snowcat annotations present. Snowcat itself judges."""
    return "@type:" in text


def cinit_from_cfg(conf: TlcConfig, *, name: str = CINIT_NAME) -> str | None:
    """A ``--cinit`` operator assigning the bound constants (Apalache only
    accepts assignments, never constraining predicates). None when the cfg
    declares no constants. The bound cfg is authoritative: a hand-written
    ``CInit`` in the spec never overrides a rebound profile."""
    if not conf.constants:
        return None
    conjuncts = " /\\ ".join(f"{k} = {v}" for k, v in conf.constants.items())
    return f"{name} == {conjuncts}"


def stage_for_apalache(dpath: Path, mod: TlaModule, conf: TlcConfig, library: list | None) -> str | None:
    """Make a staged spec dir Apalache-ready in place (temp dirs only):
    copy neighbour ``*.tla`` beside the spec the way TLC's ``-DTLA-Library``
    does, and append the generated ``CInitAuto`` before the module
    terminator. Returns the cinit operator name, or None when the cfg
    declares no constants. Refuses when the module already defines the
    generated name, or has no terminator to place it before."""
    for entry in library or []:
        d = Path(str(entry))
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.tla")):
            target = dpath / f.name
            if not target.exists():
                shutil.copyfile(f, target)
    cinit = cinit_from_cfg(conf)
    if cinit is None:
        return None
    if CINIT_NAME in mod.definitions:
        raise SpecError(f"{mod.name} already defines {CINIT_NAME}; rename it — "
                        f"the pipeline generates that operator from the bound cfg")
    lines = mod.text.splitlines(keepends=True)
    idx = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].lstrip().startswith("===")), None)
    if idx is None:
        raise SpecError(f"{mod.name} has no module terminator to place the generated {CINIT_NAME} before")
    target = dpath / (mod.path.name if mod.path else f"{mod.name}.tla")
    target.write_text("".join(lines[:idx]) + "\n" + cinit + "\n" + "".join(lines[idx:]))
    return CINIT_NAME


def init_next_of(mod: TlaModule, conf: TlcConfig) -> tuple[str, str] | None:
    """The (Init, Next) operators Apalache needs: the cfg's INIT/NEXT lines
    when present, else parsed from the SPECIFICATION definition's canonical
    ``Init /\\ [][Next]_vars`` shape. None when neither yields names (the
    spec is then not eligible for the Apalache path). Fairness conjuncts
    are ignored: bounded invariant checks don't model fairness, and for
    safety properties an unfair finite prefix violating an invariant
    violates regardless."""
    if conf.init and conf.next:
        return conf.init, conf.next
    spec = mod.definitions.get(conf.specification or "Spec")
    if spec is None:
        return None
    m = re.match(r"\s*(\w+)\s*/\\\s*\[\]\[(\w+)\]", spec.body)
    return (m.group(1), m.group(2)) if m else None


def render_itf_value(value) -> str:
    """An ITF JSON value as a TLA literal in TLC's print shapes: sequences
    for 1..n domains, ``[k |-> v]`` otherwise, ``TRUE``/``FALSE``."""
    if isinstance(value, dict) and set(value) == {"#bigint"}:
        return value["#bigint"]
    if isinstance(value, dict) and set(value) == {"#map"}:
        pairs = [(render_itf_value(k), render_itf_value(v)) for k, v in value["#map"]]
        keys = [k for k, _ in pairs]
        if keys == [str(i) for i in range(1, len(keys) + 1)]:
            return "<<" + ", ".join(v for _, v in pairs) + ">>"
        return "[" + ", ".join(f"{k} |-> {v}" for k, v in pairs) + "]"
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    raise SpecError(f"cannot render ITF value of unknown shape: {str(value)[:120]!r}")


def _parse_pc(raw: str) -> dict[str, str]:
    """Thread -> label, mirroring confirmation's reader (sequence or map)."""
    raw = raw.strip()
    if raw.startswith("<<") and raw.endswith(">>") and len(raw) > 4:
        items = re.findall(r"\"?(\w+)\"?", raw[2:-2])
        return {str(i): v for i, v in enumerate(items, 1)}
    return dict(re.findall(r"\"?(\w+)\"?\s*(?:\|->|:>)\s*\"?(\w+)\"?", raw))


def _with_subs(body: str) -> dict[str, str]:
    """``WITH v <- w`` renames on an INSTANCE definition body, name to name.

    Parsing mirrors ``lints.tla.instances`` (top-level commas); only
    plain-identifier replacements are kept (``Txns <- 1..Threads`` is not a
    renaming), as ``instance_text`` does when applying them."""
    m = re.match(r"INSTANCE\s+(\w+)(?:\s+WITH\s+(.*))?$", body, re.S)
    if not m:
        return {}
    out = {}
    for part in re.split(r",(?![^(\[{<]*[)\]}>])", m.group(2) or ""):
        s = re.match(r"\s*(\w+)\s*<-\s*(.*)$", part, re.S)
        if s and re.fullmatch(r"\w+", s.group(2).strip()):
            out[s.group(1)] = s.group(2).strip()
    return out


def _frames(mod: TlaModule, libdirs: list[Path]) -> dict[str, set[str]]:
    """Each action's primed frame, expanded through ``P!Op`` instance calls
    (an action delegating writes to a platform/interface operator does not
    textually prime them). Neighbour modules resolve from ``libdirs``, each
    against its own INSTANCE declarations; unresolvable calls contribute
    nothing rather than guessing. ``WITH`` renames apply at each level,
    innermost first, so frames name the client's variables."""
    from ..tla.text import load_module
    frames = {n: set(primed_variables(d.body)) for n, d in mod.definitions.items()}
    top_insts: dict[str, str] = {}
    top_subs: dict[str, dict[str, str]] = {}
    for alias, d in mod.definitions.items():
        m = re.match(r"INSTANCE\s+(\w+)", d.body)
        if m:
            top_insts[alias] = m.group(1)
            top_subs[alias] = _with_subs(d.body)
    loaded: dict[str, tuple[dict[str, set[str]], dict[str, str],
                             dict[str, dict[str, str]], dict[str, list]]] = {}

    def _load(module: str):
        if module not in loaded:
            path = next((d / f"{module}.tla" for d in libdirs if (d / f"{module}.tla").is_file()), None)
            if path is None:
                return None
            try:
                nb = load_module(path)
            except (OSError, UnicodeDecodeError):
                return None
            subs = {}
            insts = {}
            for alias, d in nb.definitions.items():
                m = re.match(r"INSTANCE\s+(\w+)", d.body)
                if m:
                    insts[alias] = m.group(1)
                    subs[alias] = _with_subs(d.body)
            loaded[module] = (
                {n: set(primed_variables(d.body)) for n, d in nb.definitions.items()},
                insts,
                subs,
                {n: re.findall(r"(\w+)!(\w+)\s*\(", d.body) for n, d in nb.definitions.items()})
        return loaded[module]

    def _apply(var: str, layers: tuple[dict[str, str], ...]) -> str:
        for subs in layers:
            var = subs.get(var, var)
        return var

    def _op_frame(module: str, op: str, seen: set, layers: tuple[dict[str, str], ...]) -> set[str]:
        key = (module, op, tuple(tuple(sorted(s.items())) for s in layers))
        if key in seen:
            return set()
        seen.add(key)
        got = _load(module)
        if got is None:
            return set()
        frameset, insts, subs, calls = got
        out = {_apply(v, layers) for v in frameset.get(op, ())}
        for prefix, op2 in calls.get(op, []):
            if prefix in insts:
                out |= _op_frame(insts[prefix], op2, seen, (subs[prefix],) + layers)
        return out

    for name, defn in mod.definitions.items():
        for prefix, op in re.findall(r"(\w+)!(\w+)\s*\(", defn.body):
            if prefix in top_insts:
                frames[name] |= _op_frame(top_insts[prefix], op, set(), (top_subs[prefix],))
    return frames


def _attribute(mod: TlaModule, thread: str, changed: set[str], pc_var: str,
               frames: dict[str, set[str]] | None = None) -> str:
    """The one action whose primed frame covers the step's writes. Refuses
    on ambiguity or no match instead of guessing; a wrong attribution
    would still fail closed downstream (``@code``/``@at`` resolution)."""
    frames = frames if frames is not None else {n: set(primed_variables(d.body))
                                                for n, d in mod.definitions.items()}
    cands = sorted(n for n, primed in frames.items()
                   if changed <= (primed | {pc_var})
                   and n not in ("Init", "Spec", "Next", CINIT_NAME)
                   and not n.startswith("CInit"))
    if len(cands) != 1:
        detail = f"matches {cands}" if cands else "matches no action frame"
        raise SpecError(f"apalache step for thread {thread} {detail}; "
                        f"changed vars: {sorted(changed)}")
    return cands[0]


def itf_to_trace(path: str | Path, mod: TlaModule, *, pc_var: str = "pc",
                 libdirs: list | None = None) -> tuple[TraceState, ...]:
    """An Apalache ITF counterexample as ``TraceState``s: values rendered,
    thread by pc-delta (exactly one must move), action by frame match.
    Refuses specs without the pc variable outright: confirmation would
    refuse them right after (no per-thread attribution possible), so the
    Apalache path fails fast with the reason instead of guessing."""
    if pc_var not in mod.variables:
        raise SpecError(f"apalache trace attribution needs a per-thread {pc_var!r} variable; "
                        f"{mod.name} has none")
    dirs = [Path(str(d)) for d in (libdirs if libdirs is not None
                                   else ([mod.path.parent] if mod.path else []))]
    frames = _frames(mod, dirs)
    states = json.loads(Path(path).read_text())["states"]
    rendered = [{v: render_itf_value(s[v]) for v in mod.variables if v in s} for s in states]
    out = [TraceState(index=0, action="Init", values=rendered[0], args=())]
    ghosts = mod.ghosts()
    for i in range(1, len(rendered)):
        before, after = _parse_pc(rendered[i - 1].get(pc_var, "")), _parse_pc(rendered[i].get(pc_var, ""))
        moved = [t for t in after if after[t] != before.get(t)]
        if len(moved) != 1:
            raise SpecError(f"apalache step {i} changed the pc of {moved or 'no'} "
                            f"thread(s); it cannot be attributed to one thread of {pc_var!r}")
        thread = moved[0]
        changed = {v for v in rendered[i] if v != pc_var and v not in ghosts
                   and rendered[i][v] != rendered[i - 1].get(v)}
        action = _attribute(mod, thread, changed, pc_var, frames)
        out.append(TraceState(index=i, action=action, values=rendered[i], args=(thread,)))
    return tuple(out)


def _find_itf(out_dir: Path) -> Path | None:
    cands = sorted(out_dir.rglob("violation*.itf.json"))
    for c in cands:
        if c.name == "violation1.itf.json":
            return c
    return cands[0] if cands else None


def run_apalache(module: str | Path, mod: TlaModule, *, init: str, next: str, inv: str,
                 cinit: str | None, length: int = DEFAULT_LENGTH, timeout: float = 300) -> ApalacheRun:
    """Check one invariant with Apalache (bounded to ``length`` steps).

    Raises BackendUnavailable when the binary or z3 is missing. A spec
    Snowcat rejects, or any other tool failure, is outcome ``"error"``
    with the tool's message — the caller decides what that means.
    """
    binary, _solver = resolve_apalache(), z3()
    module = Path(module)
    with tempfile.TemporaryDirectory(prefix="dxe-apalache-") as d:
        out = Path(d) / "out"
        out.mkdir()
        cmd = [str(binary), "check", f"--init={init}", f"--next={next}", f"--inv={inv}",
               f"--length={length}", f"--out-dir={out}", str(module)]
        if cinit is not None:
            cmd.insert(-1, f"--cinit={cinit}")
        result = run(cmd, timeout=timeout, cwd=module.parent)
        text = result.stdout + "\n" + result.stderr
        if result.timed_out:
            return ApalacheRun("timeout", None, result.exit_code, (), "Apalache was stopped by the timeout",
                               length, result)
        if "has found an error" in text or "The outcome is: Error" in text:
            itf = _find_itf(out)
            if itf is None:
                return ApalacheRun("error", None, result.exit_code, (),
                                   "apalache reported a violation but wrote no ITF trace", length, result)
            try:
                trace = itf_to_trace(itf, mod, libdirs=[module.parent])
            except SpecError as exc:
                return ApalacheRun("error", None, result.exit_code, (),
                                   f"apalache trace unreadable: {exc}", length, result)
            return ApalacheRun("violated", inv, result.exit_code, trace,
                               f"{inv} violated within {length} steps", length, result)
        if "The outcome is: NoError" in text:
            return ApalacheRun("clean", None, result.exit_code, (),
                               f"no error to depth {length}", length, result)
        errors = [l for l in text.splitlines() if " E@" in l or l.startswith("Error")]
        return ApalacheRun("error", None, result.exit_code, (),
                           " | ".join(errors[:4]) or f"apalache exited {result.exit_code}", length, result)
