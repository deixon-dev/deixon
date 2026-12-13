"""The instruction boundary of one review-root: which files carry instructions, which entry point they name,
and which files are production code.

The boundary is a **discovered rule, not co-location** (design ``0.7.0-agent-instruction-slices`` rev 3 §1):
the slice exists only when one root holds a readable instruction boundary that imposes obligations **and** a
named skill/tool whose invocation can change state or reach an external effect **and** production code
implementing that invocation or its guarded action. Removing the instruction half must remove the candidate
slice, so :func:`discover` reports ``qualifies`` with the half that is missing, and a tree without both halves
is refused rather than silently read as ordinary code.

Instruction sources, mechanically, and each one printed with its kind:

``agents``
    ``AGENTS.md``, ``CLAUDE.md``, ``GEMINI.md`` at the root or in any subdirectory (the names
    ``integrations/egm.py:INSTRUCTION_FILES`` already reads), and scoped descendants by directory.
``skill``
    ``SKILL.md``, with its frontmatter read as declared fields, never as a prose guarantee.
``mcp-config``
    ``.mcp.json``/``mcp.json``: the declared server and tool names. **No server is contacted**; a cached
    schema is named as cached.
``agent-config``
    ``agents.yaml``/``agents.json``/``agents.toml`` and ``*.agent.json``: declared tool names and fields.
``api-contract``
    a Markdown page under ``doc/`` or ``docs/`` (or ``README.md``) that carries at least one obligation
    sentence with a literal subject — the documented contract of a library that ships no agent file. Its
    rows are read exactly as an agent file's are: a quoted imperative with a literal subject. A page with no
    such sentence adds nothing and is not listed as an instruction file.

Entry points come from the tree's own manifest, never from a guess: ``package.json`` ``main``/``bin``/``exports``
for a Node tree, ``[project.scripts]``/``__all__`` for a Python one. A registry export
(``WebSocket.Server = WebSocketServer``) is resolved to the file that declares the exported name, which is what
makes the reachability tier a lookup instead of a judgement (design §4, ``R = 1.0`` for a manifest-declared
entry or the registered handler of the named tool).

Production files follow the documented production-file rule: test, fixture, example, benchmark, vendored and
generated directories are not production code, and a file the reader cannot parse is counted, never dropped
silently.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

#: Instruction file names read as agent instructions, in the precedence order the reader prints.
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")

SKILL_FILE = "SKILL.md"

CONFIG_FILES = (".mcp.json", "mcp.json", "agents.yaml", "agents.json", "agents.toml")

#: Where an API-contract Markdown page may live. It is an instruction source only when it carries an
#: obligation sentence; the page's kind is printed as ``api-contract`` so it is never mistaken for an agent file.
CONTRACT_DIRS = ("", "doc", "docs")

#: Directories that are not production code: tests, fixtures, examples, benchmarks, vendored and generated
#: output, and dependency caches. A path is excluded when any of its directories is one of these.
NON_PRODUCTION = frozenset({
    "test", "tests", "__tests__", "spec", "specs", "fixture", "fixtures", "testdata", "vendor", "third_party",
    "third-party", "example", "examples", "bench", "benchmark", "benchmarks", "node_modules", "coverage",
    "dist", "build", "__pycache__", ".git", ".github", "doc", "docs",
})

CODE_SUFFIXES = {
    "node": (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"),
    "python": (".py",),
    "java": (".java",),
    "go": (".go",),
}


def language_of(root: str | Path) -> str:
    """The tree's language by the engine's own dispatch (java > go > node > python), so the reader and the
    rest of the tool never disagree about which tree this is."""
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.node import is_node_tree
    root = Path(root)
    if is_java_tree(root):
        return "java"
    if is_go_tree(root):
        return "go"
    return "node" if is_node_tree(root) else "python"


@dataclass(frozen=True)
class InstructionFile:
    """One instruction source, with the kind that decides how its rows are read."""

    rel: str
    kind: str          # agents | skill | mcp-config | agent-config | api-contract
    text: str = field(repr=False)


@dataclass(frozen=True)
class Entry:
    """One declared entry point: the name a reader may call, the file that acts, and the tier its
    reachability earns by the design's fact rule."""

    name: str
    rel: str
    line: int
    kind: str          # manifest-main | manifest-bin | manifest-export | registry-export | script | mcp-tool
    tier: float
    symbol: str = ""   # the code identifier the entry resolves to, when the manifest names it indirectly


@dataclass
class Boundary:
    root: Path
    language: str
    instruction_files: list[InstructionFile]
    entries: list[Entry]
    production_files: list[str]
    unparsed: list[str]
    skipped_code_files: int = 0

    @property
    def instruction_half(self) -> bool:
        return bool(self.instruction_files)

    @property
    def code_half(self) -> bool:
        return bool(self.entries)

    def qualifies(self) -> tuple[bool, str]:
        """Whether the tree holds both halves, and which one is missing when it does not."""
        if not self.instruction_half and not self.code_half:
            return False, "no instruction file and no entry point"
        if not self.instruction_half:
            return False, "no instruction file: this is an ordinary code tree, not a blend slice"
        if not self.code_half:
            return False, "no entry point the instructions can name: a declaration with no implementation"
        return True, ""

    def to_dict(self, withheld: set[str] | None = None) -> dict:
        withheld = withheld or set()
        return {
            "language": self.language,
            "instruction_files": [{"path": f.rel, "kind": f.kind} for f in self.instruction_files
                                  if f.rel not in withheld],
            "entries": [{"name": e.name, "path": e.rel, "line": e.line, "kind": e.kind, "tier": e.tier}
                        for e in self.entries],
            "production_files": len(self.production_files),
            "excluded_code_files": self.skipped_code_files,
            "unparsed": list(self.unparsed),
            "instruction_half": self.instruction_half,
            "code_half": self.code_half,
        }


def _walk(root: Path) -> list[Path]:
    out: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(part in NON_PRODUCTION or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if path.is_file():
            out.append(path)
    return out


def production_files(root: str | Path, language: str) -> tuple[list[str], list[str], int]:
    """Production code files of the tree, the files the reader cannot parse, and the excluded code count.

    A file outside :data:`NON_PRODUCTION` with the tree's suffix is production code. A file with the suffix but
    under an excluded directory (test, fixture, example, benchmark, vendored, doc) is **counted** and printed as
    excluded, never read: a test's writer is not the package's writer."""
    root = Path(root)
    suffixes = CODE_SUFFIXES.get(language, ())
    kept: list[str] = []
    skipped = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in NON_PRODUCTION or part.startswith(".") for part in rel_parts[:-1]):
            skipped += 1
            continue
        kept.append(path.relative_to(root).as_posix())
    return kept, [], skipped


def _md_under_contract_dirs(root: Path) -> list[Path]:
    out = []
    for name in CONTRACT_DIRS:
        base = root / name if name else root
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.md")):
            if path.name in INSTRUCTION_FILES or path.name == SKILL_FILE:
                continue
            out.append(path)
    return out


def _obligation_sentence(text: str) -> bool:
    """Whether the page carries an obligation sentence with a literal subject at all (the cheap test that
    decides whether an API-contract page is an instruction source). The strict reading happens in
    :mod:`deixon_engine.blend.anchors`; here a page with no modal word is simply not listed."""
    from .anchors import MODAL_WORDS
    lowered = text.lower()
    return any(re.search(rf"\b{w}\b", lowered) for w in MODAL_WORDS)


def instruction_files(root: str | Path) -> list[InstructionFile]:
    """Every instruction source of the tree, in a fixed order, each with its kind."""
    root = Path(root)
    found: list[InstructionFile] = []
    for path in _walk(root):
        rel = path.relative_to(root).as_posix()
        name = path.name
        if name in INSTRUCTION_FILES:
            found.append(InstructionFile(rel, "agents", path.read_text(errors="replace")))
        elif name == SKILL_FILE:
            found.append(InstructionFile(rel, "skill", path.read_text(errors="replace")))
        elif name in CONFIG_FILES:
            found.append(InstructionFile(rel, "mcp-config" if "mcp" in name else "agent-config",
                                         path.read_text(errors="replace")))
        elif name.endswith(".agent.json") or name.endswith(".agent.yaml") or name.endswith(".agent.toml"):
            found.append(InstructionFile(rel, "agent-config", path.read_text(errors="replace")))
    seen = {f.rel for f in found}
    for path in _md_under_contract_dirs(root):
        rel = path.relative_to(root).as_posix()
        if rel in seen:
            continue
        text = path.read_text(errors="replace")
        if _obligation_sentence(text):
            found.append(InstructionFile(rel, "api-contract", text))
    return found


_REQUIRE = re.compile(r"(?:const|let|var)\s+(\w+)\s*=\s*require\(\s*['\"]([^'\"]+)['\"]\s*\)")
_EXPORT_ASSIGN = re.compile(r"^\s*(\w+)\.(\w+)\s*=\s*(\w+)\s*;?\s*$", re.M)
_MODULE_EXPORTS = re.compile(r"module\.exports\s*=\s*(\w+)")


def _resolve_require(root: Path, base: str, spec: str) -> str:
    """The file a relative ``require`` names, resolved the way Node does for the suffixes this reader reads."""
    if not spec.startswith("."):
        return ""
    joined = (Path(base).parent / spec).as_posix()
    parts: list[str] = []
    for part in joined.split("/"):
        if part == "..":
            if parts:
                parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    rel = "/".join(parts)
    for candidate in (rel, f"{rel}.js", f"{rel}.mjs", f"{rel}.cjs", f"{rel}/index.js"):
        if (root / candidate).is_file():
            return candidate
    return rel


def _node_entries(root: Path) -> list[Entry]:
    """The Node manifest's entries, then the registry exports resolved to the file that declares them."""
    pkg_path = root / "package.json"
    if not pkg_path.is_file():
        return []
    try:
        pkg = json.loads(pkg_path.read_text())
    except (OSError, ValueError):
        return []
    entries: list[Entry] = []
    main = pkg.get("main")
    if isinstance(main, str) and (root / main).is_file():
        entries.append(Entry(name=str(pkg.get("name") or "main"), rel=main.lstrip("./"), line=1,
                             kind="manifest-main", tier=1.0))
    exports = pkg.get("exports")
    browsed: list[str] = []

    def _collect(value) -> None:
        if isinstance(value, str):
            browsed.append(value)
        elif isinstance(value, dict):
            for sub in value.values():
                _collect(sub)

    _collect(exports)
    for rel in browsed:
        rel = rel.lstrip("./")
        if rel.endswith(".js") or rel.endswith(".mjs") or rel.endswith(".cjs"):
            if (root / rel).is_file() and not any(e.rel == rel for e in entries):
                entries.append(Entry(name=rel, rel=rel, line=1, kind="manifest-export", tier=1.0))
    bin_ = pkg.get("bin")
    named_bins: dict[str, str] = {}
    if isinstance(bin_, str):
        named_bins[str(pkg.get("name") or "bin")] = bin_
    elif isinstance(bin_, dict):
        named_bins = {k: v for k, v in bin_.items() if isinstance(v, str)}
    for name, rel in named_bins.items():
        rel = rel.lstrip("./")
        if (root / rel).is_file():
            entries.append(Entry(name=name, rel=rel, line=1, kind="manifest-bin", tier=1.0))
    for main_entry in [e for e in entries if e.kind == "manifest-main"]:
        text = (root / main_entry.rel).read_text(errors="replace")
        imports = {m.group(1): _resolve_require(root, main_entry.rel, m.group(2))
                   for m in _REQUIRE.finditer(text)}
        for m in _EXPORT_ASSIGN.finditer(text):
            if m.group(1) == "module":          # ``module.exports = X`` is the module itself, not a member
                continue
            target = m.group(3)
            rel = imports.get(target, "")
            entries.append(Entry(name=m.group(2), rel=rel, line=text[:m.start()].count("\n") + 1,
                                 kind="registry-export", tier=1.0, symbol=target))
        for m in _MODULE_EXPORTS.finditer(text):
            symbol = m.group(1)
            if symbol == "require":            # ``module.exports = require('x')`` names no symbol of its own
                continue
            entries.append(Entry(name=str(pkg.get("name") or "module"), rel=imports.get(symbol, main_entry.rel),
                                 line=text[:m.start()].count("\n") + 1, kind="registry-export", tier=1.0,
                                 symbol=symbol))
    return entries


_SCRIPT_LINE = re.compile(r"^\s*([A-Za-z_][\w.-]*)\s*=\s*['\"]([\w.]+):([\w.]+)['\"]", re.M)
_RERUN_LINE = re.compile(r"^\s*([A-Za-z_][\w.-]*)\s*=\s*['\"]([\w.]+)['\"]", re.M)
_ALL_LINE = re.compile(r"^__all__\s*=\s*[\(\[]([^\])]*)[\)\]]", re.M | re.S)


def _python_entries(root: Path) -> list[Entry]:
    """The Python manifest's entries: ``[project.scripts]`` from ``pyproject.toml`` and the package's own
    ``__all__`` in its top-level ``__init__.py``."""
    entries: list[Entry] = []
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(errors="replace")
        section = ""
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped.strip("[]")
                continue
            if section not in ("project.scripts", "tool.poetry.scripts"):
                continue
            m = _SCRIPT_LINE.match(line) or _RERUN_LINE.match(line)
            if not m:
                continue
            module = m.group(2) if m.lastindex and m.lastindex >= 3 else m.group(2)
            entries.append(Entry(name=m.group(1), rel=module.replace(".", "/") + ".py", line=1, kind="script",
                                 tier=1.0))
    for init in sorted(root.glob("*/__init__.py")) + [root / "__init__.py"]:
        if not init.is_file():
            continue
        text = init.read_text(errors="replace")
        m = _ALL_LINE.search(text)
        if not m:
            continue
        for name in re.findall(r"['\"]([A-Za-z_]\w*)['\"]", m.group(1)):
            entries.append(Entry(name=name, rel=init.relative_to(root).as_posix(), line=1,
                                 kind="registry-export", tier=1.0))
    return entries


def discover(root: str | Path) -> Boundary:
    """The tree's boundary: instruction sources, declared entries and production files."""
    root = Path(root).resolve()
    language = language_of(root)
    files, unparsed, skipped = production_files(root, language)
    entries = _node_entries(root) if language == "node" else _python_entries(root) if language == "python" else []
    return Boundary(root=root, language=language, instruction_files=instruction_files(root), entries=entries,
                    production_files=files, unparsed=unparsed, skipped_code_files=skipped)
