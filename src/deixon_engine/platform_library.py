"""Verify the platform-module library.

Every entry in ``platform/LIBRARY.json`` pairs a module with its stronger sibling — the
same operators, a stronger guarantee — and a probe spec under ``platform/probes/`` that
instantiates the module. Verification, per entry:

1. the probe passes the static lints (with the platform directory on the search path);
2. **the module admits the failure it models**: TLC reports the probe's invariant
   violated under the module, with a counterexample;
3. **the sibling excludes it**: with only the ``INSTANCE`` line changed to the sibling, the
   same invariant holds over more than one state.

Step 3 is the probe's falsification run in reverse: swapping one platform module for its
weaker sibling is the mutant that breaks the invariant, so the invariant is shown able to
fail. A module without a trust statement in its header is refused.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .checker.tlc import run_tlc
from .errors import Refusal
from .layout import platform_dir
from .lints.tla import lint_static
from .tla.cfg import load_cfg
from .tla.text import load_module


@dataclass(frozen=True)
class Entry:
    module: str
    stronger: str
    failure: str
    probe: str
    invariant: str


@dataclass
class EntryResult:
    entry: Entry
    lint_findings: list[str]
    weak_outcome: str
    weak_violated: str | None
    weak_trace_length: int
    strong_outcome: str
    strong_states: int | None
    ok: bool


def entries() -> list[Entry]:
    data = json.loads((platform_dir() / "LIBRARY.json").read_text())
    return [Entry(**e) for e in data["entries"]]


def trust_statement(module: str) -> str:
    text = (platform_dir() / f"{module}.tla").read_text()
    m = re.search(r"Trust statement:(.*?)(?:\n\\\* Stronger sibling|\nEXTENDS)", text, re.S)
    if not m:
        raise Refusal(f"platform module {module} has no trust statement; it may not enter the library")
    return " ".join(line.strip().lstrip("\\*").strip() for line in m.group(1).splitlines()).strip()


def verify_entry(e: Entry, *, timeout: float = 120) -> EntryResult:
    trust_statement(e.module)
    trust_statement(e.stronger)
    probes = platform_dir() / "probes"
    lib = [platform_dir()]
    mod, cfg = load_module(probes / f"{e.probe}.tla"), load_cfg(probes / f"{e.probe}.cfg")
    if f"INSTANCE {e.module}" not in mod.text:
        raise Refusal(f"probe {e.probe} does not instantiate {e.module}")
    findings = [str(f) for f in lint_static(mod, cfg, library=lib)]
    with tempfile.TemporaryDirectory(prefix="dxe-plat-") as d:
        d = Path(d)
        shutil.copyfile(probes / f"{e.probe}.cfg", d / f"{e.probe}.cfg")
        (d / f"{e.probe}.tla").write_text(mod.text)
        weak = run_tlc(d / f"{e.probe}.tla", d / f"{e.probe}.cfg", library=lib, timeout=timeout)
        (d / f"{e.probe}.tla").write_text(re.sub(rf"\bINSTANCE\s+{e.module}\b", f"INSTANCE {e.stronger}", mod.text))
        strong = run_tlc(d / f"{e.probe}.tla", d / f"{e.probe}.cfg", library=lib, timeout=timeout)
    ok = (not findings and weak.outcome == "invariant" and weak.violated == e.invariant and len(weak.trace) > 1
          and strong.outcome == "clean" and (strong.distinct_states or 0) > 1)
    return EntryResult(e, findings, weak.outcome, weak.violated, len(weak.trace), strong.outcome,
                       strong.distinct_states, ok)


def verify_library(*, timeout: float = 120) -> list[EntryResult]:
    return [verify_entry(e, timeout=timeout) for e in entries()]
