"""Run Alloy commands through the bundled API helper and parse the results."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..alloy.names import refusal_message as reserved_name_refusal
from ..alloy.names import sites as reserved_name_sites
from ..errors import AlloyNameRefused, BackendUnavailable, SpecError
from .process import TOOLS, jar, java, javac, run

DEFAULT_TIMEOUT = 300
_HELPER = "AlloyRunner"


def _build_dir() -> Path:
    key = hashlib.sha256((TOOLS / f"{_HELPER}.java").read_bytes()
                         + jar("alloy.jar").read_bytes()[:4096]).hexdigest()[:16]
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "deixon_engine"
    return base / f"alloy-helper-{key}"


def _helper_classpath() -> str:
    alloy = jar("alloy.jar")
    out = _build_dir()
    if not (out / f"{_HELPER}.class").exists():
        compiler = javac()
        out.mkdir(parents=True, exist_ok=True)
        res = run([compiler, "-cp", str(alloy), "-d", str(out), str(TOOLS / f"{_HELPER}.java")], timeout=120)
        if res.exit_code != 0:
            raise BackendUnavailable(f"compiling {_HELPER} failed: {res.stderr.strip()[:800]}")
    return f"{alloy}{os.pathsep}{out}"


@dataclass(frozen=True)
class AlloyCommand:
    index: int
    label: str
    check: bool
    expects: int
    sat: bool | None
    bitwidth: int
    command: str
    instance: dict | None = None
    error: str | None = None

    @property
    def counterexample(self) -> bool:
        """For a check: SAT means a counterexample exists."""
        return self.check and bool(self.sat)


@dataclass(frozen=True)
class AlloyRun:
    commands: tuple[AlloyCommand, ...]
    timed_out: bool
    raw_stdout: str = field(repr=False, default="")

    def by_label(self, label: str) -> AlloyCommand:
        for c in self.commands:
            if c.label == label:
                return c
        raise KeyError(label)


def run_alloy(model: str | Path, *, timeout: float = DEFAULT_TIMEOUT) -> AlloyRun:
    """Execute every command in ``model``. A parse or type error raises SpecError; a name Alloy
    reserves (a keyword used as a field, signature or argument) raises AlloyNameRefused first,
    naming it, because Alloy's own message points at a brace and never at the name."""
    model = Path(model).resolve()
    try:
        text = model.read_text()
    except OSError:
        text = ""                    # an unreadable model is the run's own error to report, as before
    found = reserved_name_sites(text) if text else []
    if found:
        raise AlloyNameRefused(reserved_name_refusal(found, model.name))
    res = run([java(), "-cp", _helper_classpath(), _HELPER, str(model)], timeout=timeout, cwd=model.parent)
    parsed = [json.loads(l) for l in res.stdout.splitlines() if l.startswith("{")]
    if parsed and "error" in parsed[0] and "index" not in parsed[0]:
        raise SpecError(f"Alloy rejected {model.name}: {parsed[0]['error']}")
    if not res.timed_out and res.exit_code != 0:
        raise BackendUnavailable(f"Alloy helper exited {res.exit_code}: {res.stderr.strip()[:800]}")
    cmds = tuple(AlloyCommand(p["index"], p["label"], p["check"], p["expects"], p.get("sat"),
                              p["bitwidth"], p["command"], p.get("instance"), p.get("error")) for p in parsed)
    return AlloyRun(cmds, res.timed_out, res.stdout)


def command_errors(run: AlloyRun) -> list[tuple[str, str]]:
    """The commands Alloy could not analyse (label, message): they have no verdict, so a pass read from them
    would be false (higher-order quantification Alloy cannot skolemize is the usual cause)."""
    return [(c.label, c.error) for c in run.commands if c.error]


def command_error_message(errors: list[tuple[str, str]], name: str) -> str:
    """The refusal text for ``command_errors``, with the first-order rewrite when skolemization failed."""
    parts = "; ".join(f"{label}: {msg}" for label, msg in errors)
    fix = (" Write the quantifier first-order: quantify over atoms, not sets (`some w: W`), or split it into one "
           "predicate per case." if any("skolemiz" in msg for _, msg in errors) else "")
    return f"Alloy could not analyse {len(errors)} command(s) of {name}, so they have no verdict: {parts}.{fix}"


def run_alloy_text(text: str, *, timeout: float = DEFAULT_TIMEOUT, name: str = "model") -> AlloyRun:
    """Run a model given as text, in a private temporary directory."""
    with tempfile.TemporaryDirectory(prefix="dxe-als-") as d:
        p = Path(d) / f"{name}.als"
        p.write_text(text)
        return run_alloy(p, timeout=timeout)


def _name(label: str) -> str:
    return label[5:] if label.startswith("this/") else label


def render_instance(instance: dict | None) -> list[str]:
    """An Alloy instance as lines a person can read. With ``util/ordering``: the ordered atoms first
    (``order: State$0 < State$1``), then one line per atom of a sig with fields, in that order, each field
    ``name = {a->b, ...}``; then the other sigs' atoms on one line. The ``this/`` prefix is dropped, and the
    ordering module's own sigs and fields are left out."""
    if not instance:
        return []
    sigs = {_name(k): [t[0] for t in v] for k, v in instance.get("sigs", {}).items() if "/" not in _name(k)}
    fields: dict[str, dict[str, list[list[str]]]] = {}
    first, nxt = None, {}
    for k, ts in instance.get("fields", {}).items():
        sig, _, f = _name(k).rpartition(".")
        if "/" in sig:                                  # the ordering module's own: First and Next give the order
            if f == "First" and ts:
                first = ts[0][-1]
            elif f == "Next":
                nxt = {t[-2]: t[-1] for t in ts}
            continue
        fields.setdefault(sig, {})[f] = ts
    order = [first] if first else []
    while order and order[-1] in nxt and nxt[order[-1]] not in order:
        order.append(nxt[order[-1]])
    out = [f"order: {' < '.join(order)}"] if len(order) > 1 else []
    for sig in sorted(fields, key=lambda s: (not any(a in order for a in sigs.get(s, [])), s)):
        atoms = sigs.get(sig, [])
        atoms = sorted(atoms, key=lambda a: order.index(a) if a in order else len(order) + atoms.index(a))
        for a in atoms:
            parts = []
            for f, ts in fields[sig].items():
                vals = ["->".join(t[1:]) for t in ts if t[0] == a]
                parts.append(f"{f} = {{{', '.join(vals)}}}")
            out.append(f"{a}: {'; '.join(parts)}")
    rest = [f"{s} = {{{', '.join(sigs[s])}}}" for s in sorted(sigs) if s not in fields]
    if rest:
        out.append("; ".join(rest))
    return out
