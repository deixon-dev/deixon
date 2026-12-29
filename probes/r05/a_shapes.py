"""Item A fixtures for the R-05 build-1 shadow trace (committed branch artifact).

Constructed ``from_inputs`` tables plus tiny publisher sources. No extractor
runs here; the engine is imported from this checkout (``ROOT/src``) and every
case runs in a fresh scratch directory, so a clean re-run reproduces every
row. Nothing in this module names a path outside the scratch area.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from deixon_engine.security import facts as facts_mod  # noqa: E402
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE  # noqa: E402

PUBLISHER_FILE = "fx/Svc.java"
ACTORS = {"entry": "fx.Svc.entry", "publisher": "fx.Svc.publish",
          "writer": "fx.Svc.assign", "sink": "fx.Svc.sink"}
REGISTRATION = 12
RECEIVER = "future"
REG_TEXT = "future.addListener(f -> { assign(); })"
THIS_REG_TEXT = "this.future.addListener(f -> { assign(); })"

#: The suspect default on this tree (design §1.1, re-anchored from :941-942).
GUARD_FIRST = 1201
GUARD_TEXT = (
    '    lines = _lines(root, publisher_fn.get("file") or "")\n'
    "    if not lines or not 0 < registration <= len(lines):\n"
    "        return False\n"
)


def pin_guard() -> dict:
    """The default's source text as this tree holds it; a moved default fails
    the pin instead of silently tracing another line."""
    src = (ROOT / "src" / "deixon_engine" / "security" / "facts.py").read_text()
    lines = src.splitlines(keepends=True)
    got = "".join(lines[GUARD_FIRST - 1:GUARD_FIRST + 2])
    return {"first": GUARD_FIRST, "pinned": got == GUARD_TEXT, "text": got}


def make_table(*, reg_text: str = REG_TEXT, publish_file: str = PUBLISHER_FILE,
               reads: int = 1) -> dict:
    """One publisher with a registration at line 12, one receiver, ``reads``
    same-line read rows of it (the first is the registration's own unless a
    same-name local shadows it)."""
    accesses = [{"line": 11, "rw": "write", "state": "fx.Svc.kex"}]
    accesses += [{"line": 12, "rw": "read", "state": "fx.Svc.future"}
                 for _ in range(reads)]
    return {
        "fx.Svc.entry": {
            "file": PUBLISHER_FILE, "line": 2, "accesses": [],
            "calls": [{"line": 3, "targets": ["fx.Svc.sink"], "text": "sink()"}],
        },
        "fx.Svc.sink": {
            "file": PUBLISHER_FILE, "line": 38, "calls": [],
            "accesses": [{"rw": "read", "state": "fx.Svc.kex", "line": 44},
                         {"rw": "read", "state": "fx.Svc.ready", "line": 45}],
        },
        "fx.Svc.publish": {
            "file": publish_file, "line": 10,
            "calls": [{"line": 12, "text": reg_text, "status": "ext"},
                      {"line": 12, "text": "lambda", "status": "arg",
                       "targets": ["fx.Svc.publish$lambda@12:31"]}],
            "accesses": accesses,
        },
        "fx.Svc.publish$lambda@12:31": {
            "file": PUBLISHER_FILE, "line": 12, "accesses": [],
            "calls": [{"line": 12, "text": "assign()", "status": "proj",
                       "targets": ["fx.Svc.assign"]}],
        },
        "fx.Svc.assign": {
            "file": PUBLISHER_FILE, "line": 20, "calls": [],
            "accesses": [{"line": 21, "rw": "write", "state": "fx.Svc.ready"}],
        },
    }


def twin_source() -> str:
    """Sixty lines with a same-name local at line 11: the readable twin."""
    out = ["// padding line %d\n" % n for n in range(1, 61)]
    out[10] = "Object future = new Object();\n"
    return "".join(out)


def plain_source() -> str:
    """Sixty lines with no declaration: the no-local control."""
    return "".join("// padding line %d\n" % n for n in range(1, 61))


def short_source() -> str:
    """Six lines: the registration at line 12 falls outside the file."""
    return "".join("// padding line %d\n" % n for n in range(1, 7))


def fresh_root(tag: str) -> Path:
    """A new scratch checkout holding one case; the name is recorded, never
    the absolute path."""
    root = Path(tempfile.mkdtemp(prefix="r05-")) / tag
    (root / "fx").mkdir(parents=True, exist_ok=True)
    return root


def lay_out(root: Path, source: str | None) -> None:
    target = root / PUBLISHER_FILE
    if target.exists():
        target.unlink()
    if source is not None:
        target.write_text(source)


def verdict(root: Path, functions: dict):
    inputs = SimpleNamespace(facts=SimpleNamespace(functions=functions,
                                                   handoffs=lambda name: []))
    return {o.id: o for o in facts_mod.from_inputs(
        inputs, ACTORS, root=root, sink_line=45,
        profile=PROFILE_PEER_KEX_RACE)}["async-transport"]


def direct(root: Path, functions: dict, reg_text: str = REG_TEXT) -> tuple:
    """The shadowed/own-read/after triple by direct call, beside the verdict."""
    pub = functions["fx.Svc.publish"]
    shadowed = facts_mod._shadowed_receiver(Path(root), pub, RECEIVER,
                                             REGISTRATION, reg_text)
    own = facts_mod._registration_read(pub["accesses"], REGISTRATION, RECEIVER,
                                       shadowed=shadowed)
    after = [a for i, a in enumerate(pub["accesses"])
             if i != own and facts_mod._after_the_registration(a, REGISTRATION)]
    return shadowed, own, after


def trace_shadow(root: Path, functions: dict,
                 reg_text: str = REG_TEXT) -> tuple[list[int], bool]:
    """Line hits inside ``_shadowed_receiver`` for one case, plus its value."""
    code = facts_mod._shadowed_receiver.__code__
    hits: list[int] = []
    box: dict = {}

    def tracer(frame, event, _arg):
        if frame.f_code is code:
            if event == "line":
                hits.append(frame.f_lineno)
            elif event == "return":
                box["value"] = _arg
        return tracer

    sys.settrace(tracer)
    try:
        facts_mod._shadowed_receiver(Path(root), functions["fx.Svc.publish"],
                                     RECEIVER, REGISTRATION, reg_text)
    finally:
        sys.settrace(None)
    return hits, box["value"]
