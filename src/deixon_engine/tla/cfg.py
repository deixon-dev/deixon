"""Read a TLC configuration file.

Two comments are read, and both are kept and written back by ``render``, so a cfg rebound to a
profile keeps them:

- ``\\* @control <reason>`` marks a control or isolation cfg that switches actions off on purpose,
  or that is expected to violate (lints/tla.py: TLA-DEAD-ACTION warns instead of refusing, and
  TLA-ORPHAN accepts obligations other cfgs beside it declare; the first-look report lists a
  violation as a control's expected one). Kept in ``control``.
- ``\\* @spec <Module>`` names the module the cfg is for, whatever the cfg is called. Kept in
  ``spec``.

**Which module a cfg belongs to** (``cfg_owner``, used by the lints and the first-look report):
the module its ``@spec`` names; else the module ``M`` with the longest name such that the cfg is
``M.cfg`` or ``M_<anything>.cfg`` (or ``M.<anything>.cfg``): the character after the module name
must be ``_``, ``.`` or the end, never a bare prefix, so ``TsCloseControl.cfg`` is
``TsCloseControl``'s and never ``TsClose``'s.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_KEYWORDS = ("SPECIFICATION", "INIT", "NEXT", "INVARIANT", "INVARIANTS", "PROPERTY", "PROPERTIES",
             "CONSTANT", "CONSTANTS", "CONSTRAINT", "CONSTRAINTS", "ACTION_CONSTRAINT",
             "ACTION_CONSTRAINTS", "CHECK_DEADLOCK", "SYMMETRY", "VIEW", "ALIAS", "POSTCONDITION")


@dataclass
class TlcConfig:
    specification: str | None = None
    init: str | None = None
    next: str | None = None
    invariants: list[str] = field(default_factory=list)
    properties: list[str] = field(default_factory=list)
    constants: dict[str, str] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    action_constraints: list[str] = field(default_factory=list)
    check_deadlock: bool | None = None
    symmetry: str | None = None
    control: str | None = None    # the reason after a "\\* @control" marker comment; "" when none was given
    spec: str | None = None       # the module a "\\* @spec <Module>" marker comment names

    def declared(self) -> list[str]:
        return self.invariants + self.properties

    def render(self) -> str:
        out = [f"\\* @control {self.control}".rstrip()] if self.control is not None else []
        if self.spec:
            out.append(f"\\* @spec {self.spec}")
        if self.specification:
            out.append(f"SPECIFICATION {self.specification}")
        if self.init:
            out.append(f"INIT {self.init}")
        if self.next:
            out.append(f"NEXT {self.next}")
        for k, v in self.constants.items():
            out.append(f"CONSTANT {k} = {v}")
        if self.symmetry:
            out.append(f"SYMMETRY {self.symmetry}")
        for n in self.invariants:
            out.append(f"INVARIANT {n}")
        for n in self.properties:
            out.append(f"PROPERTY {n}")
        for n in self.constraints:
            out.append(f"CONSTRAINT {n}")
        for n in self.action_constraints:
            out.append(f"ACTION_CONSTRAINT {n}")
        if self.check_deadlock is not None:
            out.append(f"CHECK_DEADLOCK {'TRUE' if self.check_deadlock else 'FALSE'}")
        return "\n".join(out) + "\n"


def _strip(text: str) -> str:
    text = re.sub(r"\(\*.*?\*\)", " ", text, flags=re.S)
    return re.sub(r"\\\*.*", "", text)


_CANON = {"INVARIANTS": "INVARIANT", "PROPERTIES": "PROPERTY", "CONSTANTS": "CONSTANT",
          "CONSTRAINTS": "CONSTRAINT", "ACTION_CONSTRAINTS": "ACTION_CONSTRAINT"}


_CONTROL = re.compile(r"\\\*\s*@control\b[ \t]*(.*)$", re.M)
_SPEC = re.compile(r"\\\*\s*@spec[ \t]+([A-Za-z_]\w*)", re.M)


def read_cfg(text: str) -> TlcConfig:
    cfg = TlcConfig()
    m = _CONTROL.search(text)
    if m:
        cfg.control = m.group(1).strip()
    m = _SPEC.search(text)
    if m:
        cfg.spec = m.group(1)
    tokens = re.findall(r"<-|=|\{[^}]*\}|<<[^>]*>>|[^\s=]+", _strip(text))
    i, key = 0, None
    while i < len(tokens):
        t = tokens[i]
        if t in _KEYWORDS:
            key = _CANON.get(t, t)
            i += 1
            continue
        if key == "CONSTANT":
            if i + 2 < len(tokens) and tokens[i + 1] in ("=", "<-"):
                cfg.constants[t] = tokens[i + 2]
                i += 3
                continue
        elif key == "SPECIFICATION":
            cfg.specification = t
        elif key == "INIT":
            cfg.init = t
        elif key == "NEXT":
            cfg.next = t
        elif key == "INVARIANT":
            cfg.invariants.append(t)
        elif key == "PROPERTY":
            cfg.properties.append(t)
        elif key == "CONSTRAINT":
            cfg.constraints.append(t)
        elif key == "ACTION_CONSTRAINT":
            cfg.action_constraints.append(t)
        elif key == "CHECK_DEADLOCK":
            cfg.check_deadlock = t.upper() == "TRUE"
        elif key == "SYMMETRY":
            cfg.symmetry = t
        i += 1
    return cfg


def load_cfg(path: str | Path) -> TlcConfig:
    return read_cfg(Path(path).read_text())


def cfg_owner(cfg_name: str, modules, spec: str | None = None) -> str | None:
    """The module (of ``modules``, by name) a cfg called ``cfg_name`` belongs to: the one its
    ``@spec`` marker names (``spec``), else the longest module name ``M`` such that the cfg's stem is
    ``M`` or starts with ``M_`` or ``M.``. None when no module qualifies (or ``@spec`` names one that
    is not there)."""
    names = set(modules)
    if spec:
        return spec if spec in names else None
    stem = cfg_name[:-4] if cfg_name.endswith(".cfg") else cfg_name
    hits = [m for m in names if stem == m or (stem.startswith(m) and stem[len(m)] in "_.")]
    return max(hits, key=len, default=None)


def cfg_spec_marker(path: str | Path) -> str | None:
    """The module a cfg's ``\\* @spec <Module>`` marker names, or None (also when it cannot be read)."""
    try:
        m = _SPEC.search(Path(path).read_text())
    except (OSError, UnicodeDecodeError):
        return None
    return m.group(1) if m else None
