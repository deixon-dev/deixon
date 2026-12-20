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

from ..errors import Refusal, SpecError

_KEYWORDS = ("SPECIFICATION", "INIT", "NEXT", "INVARIANT", "INVARIANTS", "PROPERTY", "PROPERTIES",
             "CONSTANT", "CONSTANTS", "CONSTRAINT", "CONSTRAINTS", "ACTION_CONSTRAINT",
             "ACTION_CONSTRAINTS", "CHECK_DEADLOCK", "SYMMETRY", "VIEW", "ALIAS", "POSTCONDITION")

#: The directives that take exactly one value, after which a directive is expected again: anything
#: else where the next token stands is a directive the parser does not know.
_ONE_VALUE = ("SPECIFICATION", "INIT", "NEXT", "SYMMETRY", "VIEW", "ALIAS", "POSTCONDITION")

#: The directives that name properties. Their block may continue on the lines below the keyword,
#: so a token after one is a name -- unless it opens a line that carries another token too (see
#: ``read_cfg``).
_CLAIMS = ("INVARIANT", "PROPERTY")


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
    # A block comment is replaced by spaces of the same width, its own line breaks kept: the line a
    # refusal names is the line the author wrote, and a comment between two tokens does not glue them
    # into one name (``INVARIANT A(* why *)B`` names the two properties it names).
    text = re.sub(r"\(\*.*?\*\)", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    return re.sub(r"\\\*.*", "", text)


_CANON = {"INVARIANTS": "INVARIANT", "PROPERTIES": "PROPERTY", "CONSTANTS": "CONSTANT",
          "CONSTRAINTS": "CONSTRAINT", "ACTION_CONSTRAINTS": "ACTION_CONSTRAINT"}


_CONTROL = re.compile(r"\\\*\s*@control\b[ \t]*(.*)$", re.M)
_SPEC = re.compile(r"\\\*\s*@spec[ \t]+([A-Za-z_]\w*)", re.M)
_TOKEN = re.compile(r"<-|=|\{[^}]*\}|<<[^>]*>>|[^\s=]+")


def _tokens(text: str) -> list[tuple[str, int, int]]:
    """The cfg's tokens as ``(token, line, column)``, comments removed and 1-based lines.

    Reading positions is what lets a refusal name the line the author wrote and tell a directive
    from a name that continues a block on the next line."""
    stripped = _strip(text)
    out: list[tuple[str, int, int]] = []
    line, seen = 1, 0
    for m in _TOKEN.finditer(stripped):
        line += stripped.count("\n", seen, m.start())
        seen = m.start()
        out.append((m.group(0), line, m.start() - (stripped.rfind("\n", 0, m.start()) + 1)))
    return out


def _refuse_no_value(key: str, line: int, where: str) -> Refusal:
    """The refusal for a directive that names nothing: the value the checker will read is missing."""
    if key == "CHECK_DEADLOCK":
        return Refusal(f"{where}line {line}: CHECK_DEADLOCK takes TRUE or FALSE, and this one gives no value")
    return Refusal(f"{where}line {line}: {key} names no property: the name after it is missing, so a "
                   f"property the checker reads would never be asked for a claim")


def read_cfg(text: str, *, name: str | None = None) -> TlcConfig:
    """The cfg's directives, read as a token stream (line breaks and indentation do not end a block).

    A directive with nothing to read is refused rather than half-read: a ``PROPERTY``/``INVARIANT``
    that names no property (the checker would check it and no review could ask for its claim), a
    ``CHECK_DEADLOCK`` that gives no value or a value other than ``TRUE``/``FALSE`` (it used to read
    as false, so a cfg asking for the check could run with it off), and any token where a directive
    must stand that is not one (it used to be dropped).

    A refusal names the line and the token; when the caller knows the file (``load_cfg`` passes its
    name here) it names that too, as a **relative** name -- ``M.cfg line 3: ...`` -- so the message
    reads the same anywhere and never quotes a machine path. ``read_cfg`` alone is handed text and
    cannot name a file, so it says ``cfg line 3: ...``. ``CHECK_DEADLOCK``'s value is read exactly as
    TLC reads it: ``TRUE`` or ``FALSE`` in capitals, and nothing else."""
    cfg = TlcConfig()
    where = f"{name} " if name else "cfg "
    if "\x00" in text:
        raise SpecError(f"{where.rstrip()}: a NUL byte in a TLC config is refused, never passed to the checker")
    m = _CONTROL.search(text)
    if m:
        cfg.control = m.group(1).strip()
    m = _SPEC.search(text)
    if m:
        cfg.spec = m.group(1)
    tokens = _tokens(text)
    i, key, key_line, values = 0, None, 0, 0
    while i < len(tokens):
        tok, line, col = tokens[i]
        if tok in _KEYWORDS:
            if (key in _CLAIMS or key == "CHECK_DEADLOCK") and not values:
                raise _refuse_no_value(key, key_line, where)
            key, key_line, values = _CANON.get(tok, tok), line, 0
            i += 1
            continue
        if key is None:
            raise Refusal(f"{where}line {line}: '{tok}' is not a TLC directive: a directive the parser "
                          "does not know is refused, never dropped")
        if key == "CONSTANT":
            if i + 2 < len(tokens) and tokens[i + 1][0] in ("=", "<-"):
                cfg.constants[tok] = tokens[i + 2][0]
                i += 3
                continue
            i += 1
            continue
        if key in _CLAIMS and col == 0 and i + 1 < len(tokens) and tokens[i + 1][1] == line:
            # An unindented line of several tokens right after a claim directive reads as a
            # directive and its value, and it is not one: a name continues a block on an indented
            # line, so this is refused instead of being absorbed into the property list.
            raise Refusal(f"{where}line {line}: '{tok}' opens an unindented line of several tokens after "
                          f"{key} (line {key_line}) and is not a TLC directive: indent the names of a "
                          "multi-line block")
        if key == "SPECIFICATION":
            cfg.specification = tok
        elif key == "INIT":
            cfg.init = tok
        elif key == "NEXT":
            cfg.next = tok
        elif key == "INVARIANT":
            if tok in cfg.invariants:
                raise Refusal(f"{where}line {line}: INVARIANT {tok} is listed more than once; declare it once "
                              "(a duplicate is a second copy that will drift)")
            cfg.invariants.append(tok)
        elif key == "PROPERTY":
            if tok in cfg.properties:
                raise Refusal(f"{where}line {line}: PROPERTY {tok} is listed more than once; declare it once "
                              "(a duplicate is a second copy that will drift)")
            cfg.properties.append(tok)
        elif key == "CONSTRAINT":
            cfg.constraints.append(tok)
        elif key == "ACTION_CONSTRAINT":
            cfg.action_constraints.append(tok)
        elif key == "CHECK_DEADLOCK":
            if tok not in ("TRUE", "FALSE"):
                raise Refusal(f"{where}line {line}: CHECK_DEADLOCK takes TRUE or FALSE, not {tok!r}: TLC's "
                              "config parser reads the value in capitals")
            cfg.check_deadlock = tok == "TRUE"
        elif key == "SYMMETRY":
            cfg.symmetry = tok
        values += 1
        if key in _ONE_VALUE or key == "CHECK_DEADLOCK":
            key = None                     # its one value is read: a directive must stand next
        i += 1
    if (key in _CLAIMS or key == "CHECK_DEADLOCK") and not values:
        raise _refuse_no_value(key, key_line, where)
    return cfg


def load_cfg(path: str | Path) -> TlcConfig:
    """The cfg at ``path``, its refusals naming the file (relative, never a machine path).

    ``read_cfg`` is handed text, so a refusal from it would say ``cfg line 3`` and leave the reader
    to guess which cfg: the file's own name is added here, at the one place that holds the path."""
    p = Path(path)
    return read_cfg(p.read_text(), name=p.name)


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
