"""GOVERNANCE Rule 11, as tests: engine tools are served over MCP only.

Rule 11 says a person reaches the engine through the local MCP server and nowhere else, so
the shipped package grows no shell entry point outside a small allowlist, and the skills and
the user manual never teach one. Two text scans failed CI on regression; a text scan only
sees the spellings it was written for, so each of these used to slip past it in the same
tree, and each is now caught:

1. ``from argparse import ArgumentParser``, ``import argparse as ap``, a bare ``ArgumentParser(``
   -- anything reached through an alias: :func:`_command_line_imports`, which reads imports
   from the AST instead of looking for the ``argparse.`` prefix.
2. Another framework (click, typer, fire, docopt, getopt, optparse, plac, cleo): the same
   function, because the framework is imported under its own name.
3. ``sys.argv`` read directly: :func:`_reads_argv`.
4. An entry point installed by the packaging (``[project.scripts]``, ``[project.gui-scripts]``,
   a ``console_scripts`` entry-point group, ``setup.cfg`` ``[options.entry_points]``,
   ``setup()``'s ``entry_points=``/``scripts=``, ``[tool.setuptools] script-files``):
   :func:`_scan_packaging`, which no source scan can see because it is not in the source.
5. A new ``-m deixon_engine.<module>`` taught in a skill or the manual: :func:`_scan_taught`,
   which resolves every taught invocation to the module it would run and refuses one that is
   not the server or an allowlisted entry -- so the set a person can be taught to run is
   exactly the set the source scan allows.
6. A package entry that needs no guard: ``src/deixon_engine/<pkg>/__main__.py``. ``python -m``
   runs that file with no ``__main__`` guard, no parser and no command line to read, so a scan
   of bodies never sees it and a scan of names does (:func:`_scan_entry_points`).
7. Work at import: a module whose bottom calls ``main()``. ``python -m`` and a plain import both
   run it, with no guard to find (:func:`_runs_at_import`, deliberately narrow: it names the
   main-like callables, so a process-wide side effect such as ``_install_tempdir_shim()`` is
   not refused).
8. A prompt instead of a parser: ``input()`` is an interactive entry point (:func:`_prompts_for_input`).
9. The server's own entry growing a command line: ``mcp/__main__.py`` is Rule 11's one way in, so
   it is exempt from needing a guard and from being called a package entry -- which would leave a
   parser or an ``argv`` read inside it unseen. It may start the server and nothing else
   (:func:`_scan_server_entry`).

A file a scan cannot read or parse is a finding, never a pass. :func:`_unreadable` and
:func:`_unparsable` are the one wording for it, and every scan that reads a manifest says it: the
engine modules and ``pyproject.toml`` did already, and so now do the server's own entry, both the
``setup.cfg`` and the ``setup.py`` branch, every file the taught scan reads, and a directory the
taught scan's walk cannot enter. A scan that cannot see a manifest has not cleared it, and saying
so is the whole difference between a gap and a pass.

Each of those has a planted fixture under ``tests/fixtures/mcp_only/`` that the scan must catch,
and ``legit/`` there is the negative: the four allowlisted modules, the server's own
``mcp/__main__.py``, an allowed ``-m`` invocation, a command line inside a string, and a module
whose top-level call is not an entry point. ``MUTATIONS`` drives one break per scan over those
same fixtures, so the table of what each scan catches is executable rather than prose.

``BLIND`` does the same for the fail-closed findings: one invisible manifest per site (a
permission-denied one, one that is not text at all, and a malformed one), and ``BLIND_MUTATIONS``
drops the line that reports each, site by site. Those trees are built at test time rather than
committed, because git carries no file mode: a committed permission-denied manifest would arrive
readable and the test would prove nothing. ``legit/``'s empty result is the one a vanished tree
also produces, so ``LEGIT_MEMBERS`` pins the files that make it a negative, the way
``TAUGHT_EXEMPT`` is pinned by a presence test: a negative tree that has lost them fails the pin
rather than passing quietly.

The two text scans this file started with are kept unchanged, and the post-parse scans subsume
them: a literal ``__main__`` guard or ``argparse.ArgumentParser(`` is also a guard in the AST and
also an ``argparse`` import. They stay because they cost nothing, and because they name the two
spellings a reader will search for. No mutation targets them: a break that cannot fail proves
nothing, and these two are the one part of the gate that is now redundant on purpose.

What this file still cannot see, and where each belongs instead:

* A shell script, a ``Makefile`` target, or an npm/bin script that runs the engine: no file in
  this repository is scanned for being executable, and none should be -- the wheel's own
  console scripts are the installed surface (scan 4), and a developer's script under ``tools/``
  is not shipped.
* An MCP tool that shells out to the engine, or a module that reads ``os.environ`` to choose a
  behaviour: that is a tool surface question, checked by the MCP tool inventory and its tests.
* A console script installed by a *different* package that imports ``deixon_engine``: outside
  this tree; the client-side answer is the interface/admission checks.
* An entry-point group that is not ``console_scripts``/``gui_scripts`` (a plugin registration):
  it installs no command, so Rule 11 does not reach it, and what the wheel ships is
  ``tests/test_packaging.py``'s subject.
* A name built at runtime (``getattr(sys, "argv")``, ``__import__("argparse")``): the AST sees a
  call, not the name it resolves to. Deliberate obfuscation is a review question, not a scan.
"""

from __future__ import annotations

import ast
import configparser
import functools
import os
import re
import shutil
import tomllib
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mcp_only"
ENGINE_DIR = Path("src") / "deixon_engine"

#: modules allowed a ``__main__`` guard or an argument parser: the host-side driver key
#: tooling (the private key never enters the workspace), and hook plumbing git invokes (which
#: reaches the engine through headless MCP calls). Frozen on purpose: widening it is the one
#: move that turns this gate off, so it is a deliberate, reviewed edit.
ENTRY_ALLOWLIST = frozenset({
    "driver/__main__.py",
    "guard/hook.py",
    "workflow/hook.py",
    "survey/gate.py",
})

#: the server's own entry, ``python -m deixon_engine.mcp``: Rule 11's one way in.
SERVER_ENTRY = "mcp/__main__.py"

#: every module that may be run as a program, named relative to ``src/deixon_engine``.
RUNNABLE = ENTRY_ALLOWLIST | {SERVER_ENTRY}

#: every shell way into the engine, as a source path -- the allowlist and the server.
#: Used by the taught-invocation scan, so a documented command and an allowed module agree.
_RUNNABLE_MODULE = {rel[:-len("/__main__.py")].replace("/", ".")
                    for rel in RUNNABLE if rel.endswith("/__main__.py")}
_RUNNABLE_MODULE |= {rel[:-len(".py")].replace("/", ".") for rel in RUNNABLE if rel.endswith(".py")}

#: command-line parsers by import name: a shell entry point whichever one it is.
CLI_FRAMEWORKS = frozenset({
    "argparse", "argcomplete", "click", "cleo", "docopt", "fire", "getopt", "optparse",
    "plac", "rich_argparse", "typer",
})

#: callables that make a module-level call an entry point. Narrow on purpose (see scan 7).
_RUN_AT_IMPORT = frozenset({
    "console_main", "entry", "entrypoint", "main", "main_cli", "run_cli", "run_main",
    "_main", "cli", "cli_main",
})

_GUARD = re.compile(r"""^\s*if __name__ == ['"]__main__['"]\s*:""", re.MULTILINE)
_PARSER = re.compile(r"argparse\.ArgumentParser\(")

_DEAD = re.compile(r"mcp\.cli\b|mcp/cli\b|tty_prompt\b|cli-tty\b"
                   r"|-m deixon_engine\.survey\.(miner|hunt)\b"
                   r"|-m deixon_engine\.guard\.jit\b|jit\.py (approve|run|review)\b"
                   r"|refine\.frozen <root>|--print-hook\b")

#: a taught ``python -m deixon_engine.<module>``: the target, when the line names one.
_TAUGHT_MODULE = re.compile(r"-m\s+deixon_engine(?:\.(?P<mod>[A-Za-z_][\w.]*))?")

#: a taught run of a module file by path: ``python3 src/deixon_engine/x/y.py``.
_TAUGHT_PATH = re.compile(r"\bpython[0-9.]*\s+\S*?deixon_engine/(?P<mod>[\w/]+)\.py")

#: files the taught-invocation scan reads: prose, and the commands quoted in code and config.
_TAUGHT_SUFFIXES = frozenset({".bash", ".cfg", ".ini", ".md", ".markdown", ".py", ".rst", ".sh",
                              ".toml", ".txt", ".yaml", ".yml"})

#: paths the taught-invocation scan must not read, relative to the root. Pinned by a test: a
#: path added here is a place the gate does not look, so it is a reviewed edit and never code.
TAUGHT_EXEMPT = frozenset({
    "tests/test_mcp_only.py",   # this file: it lists the removed CLIs by name, by design
    "tests/fixtures",           # the planted fixtures: they teach a dead command on purpose
})

_SKIP_DIRS = frozenset({".git", ".hg", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
                        ".venv", "__pycache__", "build", "dist", "node_modules", "venv"})


def _read(path: Path) -> str | None:
    """The file's text, or ``None`` when it cannot be read as text."""
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return None


def _invisible(rel: str, why: str) -> str:
    """The finding for something a scan cannot see into: fail closed, never pass it silently."""
    return f"{rel}: {why}, so this scan cannot see it"


def _unreadable(rel: str) -> str:
    """The finding for a manifest that cannot be read as text at all."""
    return _invisible(rel, "cannot be read as text")


def _unparsable(rel: str, detail: str = "") -> str:
    """The finding for a manifest that cannot be parsed; ``detail`` carries the parser's words."""
    return _invisible(rel, f"cannot be parsed{detail}")


def _engine_modules(root: Path) -> list[Path]:
    src = Path(root) / ENGINE_DIR
    if not src.is_dir():
        return []
    return sorted(p for p in src.rglob("*.py") if p.is_file())


def _prefixed(rel: str, findings: list[str]) -> list[str]:
    return [f"{rel}: {finding}" for finding in findings]


def _terminal(func: ast.expr) -> str | None:
    """The name a call reaches: ``main`` for ``main()`` and for ``mod.main()``."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


# --------------------------------------------------------------------------------------
# scans 1-3 and 6-8: the shipped modules
# --------------------------------------------------------------------------------------

def _command_line_imports(tree: ast.Module) -> list[str]:
    """Scan 1 and 2: a parser or a CLI framework, by import, whatever name it is used under."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in CLI_FRAMEWORKS:
                    out.append(f"line {node.lineno}: imports {alias.name}: a command-line parser is a "
                               f"shell entry point, and the import is the finding whatever the call "
                               f"is spelled")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] in CLI_FRAMEWORKS:
                out.append(f"line {node.lineno}: imports from {node.module}: a command-line parser is a "
                           f"shell entry point, named or aliased")
    return out


def _reads_argv(tree: ast.Module) -> list[str]:
    """Scan 3: the command line read directly, with no parser to find."""
    return [f"line {node.lineno}: reads sys.argv: a shell entry point that needs no parser"
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "argv"]


def _main_guards(tree: ast.Module) -> list[str]:
    """A module-level ``__name__`` guard, in any spelling: ``==`` either way round, ``in`` a set."""
    return [f"line {node.lineno}: a module-level ``__name__`` guard, whatever its spelling"
            for node in tree.body
            if isinstance(node, ast.If)
            and any(isinstance(n, ast.Constant) and n.value == "__main__" for n in ast.walk(node.test))]


def _runs_at_import(tree: ast.Module) -> list[str]:
    """Scan 7: a main-like call at module level runs under ``python -m`` and on import alike."""
    out = []
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            name = _terminal(node.value.func)
            if name in _RUN_AT_IMPORT:
                out.append(f"line {node.lineno}: calls {name}() at module level, so ``python -m`` runs "
                           f"it with no guard to find")
    return out


def _prompts_for_input(tree: ast.Module) -> list[str]:
    """Scan 8: a terminal prompt is an interactive entry point."""
    return [f"line {node.lineno}: prompts with input(): an interactive shell entry point"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _terminal(node.func) == "input"]


def _module_offences(rel: str, tree: ast.Module) -> list[str]:
    """Every shell-entry finding in one module outside the allowlist."""
    out: list[str] = []
    out += _prefixed(rel, _command_line_imports(tree))
    out += _prefixed(rel, _reads_argv(tree))
    out += _prefixed(rel, _main_guards(tree))
    out += _prefixed(rel, _runs_at_import(tree))
    out += _prefixed(rel, _prompts_for_input(tree))
    return out


def _scan_server_entry(root: Path) -> list[str]:
    """The server's entry may start the server and nothing else.

    ``mcp/__main__.py`` is Rule 11's one way in, so it is exempt from the questions above -- it
    needs no guard (``python -m`` runs it) and its top-level ``main()`` is the point. What it may
    not do is grow a second surface: a parser, a framework or a read of the command line here
    turns the one sanctioned entry into a shell CLI as well, and no other scan looks at it.

    An entry that cannot be read or parsed is a finding of its own: exempt from the questions
    above is not exempt from being seen, and a file this scan cannot see is one it has not
    cleared. (Its absence is pinned elsewhere: ``test_only_the_two_named_package_entries_exist``
    names it, so a vanished server entry is a failure rather than a clean scan.)
    """
    path = Path(root) / ENGINE_DIR / SERVER_ENTRY
    if not path.is_file():
        return []
    text = _read(path)
    if text is None:
        return [_unreadable(SERVER_ENTRY)]
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [_unparsable(SERVER_ENTRY)]
    out = _prefixed(SERVER_ENTRY, _command_line_imports(tree) + _reads_argv(tree)
                    + _prompts_for_input(tree))
    if _PARSER.search(text):
        out.append(f"{SERVER_ENTRY}: a literal ``argparse.ArgumentParser(``: the server's entry "
                   f"has grown a parser")
    return out


@functools.lru_cache(maxsize=None)
def _scan_entry_points(root: Path) -> list[str]:
    """Every shipped module's body, and the one rule only a file's name can carry."""
    out: list[str] = []
    out += _scan_server_entry(root)
    src = Path(root) / ENGINE_DIR
    for path in _engine_modules(root):
        rel = path.relative_to(src).as_posix()
        if rel in RUNNABLE:
            continue
        if path.name == "__main__.py":
            out.append(f"{rel}: a package ``__main__``: ``python -m`` runs it with no guard, no "
                       f"parser and no command line to read")
        text = _read(path)
        if text is None:
            out.append(_unreadable(rel))
            continue
        # The original text scans, kept unchanged: a second, independent way to see the two
        # commonest forms, which needs no parsing at all and so still speaks on a file the AST
        # below cannot read. Everything they catch, the scans below catch too.
        if _GUARD.search(text) or _PARSER.search(text):
            out.append(f"{rel}: a literal ``__main__`` guard or ``argparse.ArgumentParser(``")
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            out.append(_unparsable(f"{rel}:{exc.lineno}", f" ({exc.msg})"))
            continue
        out += _module_offences(rel, tree)
    return out


# --------------------------------------------------------------------------------------
# scan 4: the packaging's own entry points, which no source file holds
# --------------------------------------------------------------------------------------

_SETUP_ENTRY_KWARGS = frozenset({"entry_points", "scripts"})
_SHELL_GROUPS = frozenset({"console_scripts", "gui_scripts"})


def _parsed_cfg(text: str) -> configparser.ConfigParser | None:
    """``setup.cfg`` read into a parser, or ``None`` when it cannot be parsed."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except configparser.Error:
        return None
    return cp


def _parsed_setup(text: str) -> ast.Module | None:
    """``setup.py`` as an AST, or ``None`` when it cannot be parsed."""
    try:
        return ast.parse(text)
    except SyntaxError:
        return None


@functools.lru_cache(maxsize=None)
def _scan_packaging(root: Path) -> list[str]:
    """A console command installed with the wheel is a shell entry point no source scan sees.

    Each of the three manifests is read fail-closed: one that cannot be read, or cannot be
    parsed, is a finding rather than a skip, because a manifest this scan cannot see is one whose
    entry points it has not cleared.
    """
    root = Path(root)
    out: list[str] = []
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = _read(pyproject)
        try:
            data = tomllib.loads(text) if text is not None else None
        except tomllib.TOMLDecodeError:
            data = None
        if data is None:
            out.append(_unreadable("pyproject.toml") if text is None else _unparsable("pyproject.toml"))
        else:
            project = data.get("project") or {}
            for key in ("scripts", "gui-scripts"):
                if project.get(key):
                    out.append(f"pyproject.toml: [project.{key}] installs a console command with the wheel")
            for group in (project.get("entry-points") or {}):
                if group in _SHELL_GROUPS:
                    out.append(f"pyproject.toml: [project.entry-points.{group}] installs a console command")
            setuptools_tbl = (data.get("tool") or {}).get("setuptools") or {}
            for key in ("scripts", "script-files"):
                if setuptools_tbl.get(key):
                    out.append(f"pyproject.toml: [tool.setuptools] {key} installs a script with the wheel")
            poetry = (data.get("tool") or {}).get("poetry") or {}
            if poetry.get("scripts"):
                out.append("pyproject.toml: [tool.poetry.scripts] installs a console command")
    setup_cfg = root / "setup.cfg"
    if setup_cfg.is_file():
        text = _read(setup_cfg)
        cp = _parsed_cfg(text) if text is not None else None
        if cp is None:
            out.append(_unreadable("setup.cfg") if text is None else _unparsable("setup.cfg"))
        else:
            if cp.has_section("options") and cp.has_option("options", "scripts"):
                out.append("setup.cfg: [options] scripts installs a script with the wheel")
            if cp.has_section("options.entry_points"):
                for group in cp["options.entry_points"]:
                    if group in _SHELL_GROUPS:
                        out.append(f"setup.cfg: [options.entry_points] {group} installs a console command")
    setup_py = root / "setup.py"
    if setup_py.is_file():
        text = _read(setup_py)
        tree = _parsed_setup(text) if text is not None else None
        if tree is None:
            out.append(_unreadable("setup.py") if text is None else _unparsable("setup.py"))
        else:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and any(kw.arg in _SETUP_ENTRY_KWARGS
                                                      for kw in node.keywords):
                    out.append(f"setup.py:{node.lineno}: setup() takes entry_points=/scripts=, which "
                               f"installs a console command")
    # A build's own ``*.egg-info/entry_points.txt`` is not scanned: it can only repeat what the
    # packaging above asked for, so catching the source of it catches the record too.
    return out


# --------------------------------------------------------------------------------------
# scan 5: a new ``-m deixon_engine.<module>`` taught in a skill or the manual
# --------------------------------------------------------------------------------------

def _taught_offence(rel: str, line_no: int, taught: str) -> str:
    return (f"{rel}:{line_no}: teaches ``{taught}``, which is not the MCP server or an allowlisted "
            f"entry point")


def _runnable(mod: str) -> bool:
    return mod in _RUNNABLE_MODULE


def _text_files(root: Path, findings: list[str]):
    """Every file the taught-invocation scan reads, with its text, pruned so a walk stays cheap.

    ``findings`` collects what this scan cannot see: a file it cannot read as text, and a
    directory the walk cannot enter. Both are reported rather than skipped -- the invocations
    inside them would otherwise pass unseen, and ``os.walk`` swallows a listing error when it is
    given no handler. ``.`` names the scanned tree itself, so a root that does not exist is a
    finding and not a tree with nothing in it.
    """
    root = Path(root)

    def _unlistable(exc: OSError) -> None:
        failing = Path(exc.filename or str(root))
        rel = "." if failing == root else Path(os.path.relpath(failing, root)).as_posix()
        findings.append(_invisible(rel, "cannot be listed"))

    for base, dirs, names in os.walk(root, onerror=_unlistable):
        base_path = Path(base)
        dirs[:] = sorted(d for d in dirs
                         if d not in _SKIP_DIRS and not d.endswith(".egg-info"))
        for name in sorted(names):
            path = base_path / name
            if path.suffix.lower() not in _TAUGHT_SUFFIXES:
                continue
            rel = path.relative_to(root).as_posix()
            if any(rel == exempt or rel.startswith(exempt + "/") for exempt in TAUGHT_EXEMPT):
                continue
            text = _read(path)
            if text is None:
                findings.append(_unreadable(rel))
                continue
            yield rel, text


@functools.lru_cache(maxsize=None)
def _scan_taught(root: Path) -> list[str]:
    """The set a person can be taught to run must be the set the source scan allows.

    A file it cannot read is a finding like any other: the invocation it teaches would be one the
    gate never looked at, so the pass it would give is not a pass.
    """
    out: list[str] = []
    for rel, text in _text_files(root, out):
        for n, line in enumerate(text.splitlines(), 1):
            for match in _TAUGHT_MODULE.finditer(line):
                mod = match.group("mod")
                if mod is None or not _runnable(mod):
                    out.append(_taught_offence(rel, n, "-m deixon_engine" + (f".{mod}" if mod else "")))
            for match in _TAUGHT_PATH.finditer(line):
                if not _runnable(match.group("mod").replace("/", ".")):
                    out.append(_taught_offence(rel, n, f"deixon_engine/{match.group('mod')}.py"))
    return out


# --------------------------------------------------------------------------------------
# the gate
# --------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def scan_tree(root: Path) -> list[str]:
    """Every shell entry point Rule 11 refuses under ``root``, sorted. Empty is the pass."""
    root = Path(root)
    out: list[str] = []
    out += _scan_entry_points(root)
    out += _scan_packaging(root)
    out += _scan_taught(root)
    return sorted(out)


#: one planted fixture per evasion, and the finding each must produce: a path as the scan names
#: it (relative to the scanned tree) and the words of the finding. A missing fixture is a hole
#: -- it would mean no scan checks that evasion at all.
PLANTED = {
    "argparse_alias": ("alias_cli.py", "imports argparse"),
    "argparse_from_import": ("from_import_cli.py", "imports from argparse"),
    "other_frameworks": ("click_cli.py", "imports click"),
    "sys_argv": ("argv_tool.py", "reads sys.argv"),
    "packaging_project_scripts": ("pyproject.toml", "[project.scripts]"),
    "packaging_gui_scripts": ("pyproject.toml", "[project.gui-scripts]"),
    "packaging_entry_point_group": ("pyproject.toml", "project.entry-points.console_scripts"),
    "packaging_setuptools_scripts": ("pyproject.toml", "[tool.setuptools] script-files"),
    "packaging_setup_cfg": ("setup.cfg", "console_scripts"),
    "packaging_setup_py": ("setup.py", "entry_points="),
    "documented_module": ("src/deixon_engine/skills/example-skill.md",
                          "-m deixon_engine.survey.miner"),
    "documented_path": ("docs/user-manual/example.md", "deixon_engine/survey/miner.py"),
    "nested_main": ("newwork/__main__.py", "package ``__main__``"),
    "unguarded_main": ("tool.py", "calls main() at module level"),
    "interactive_prompt": ("prompt_cli.py", "prompts with input()"),
    "main_guard_reversed": ("reversed_guard.py", "__name__`` guard"),
    "server_grows_a_cli": ("mcp/__main__.py", "imports argparse"),
}

#: the negative: everything Rule 11 allows, in one tree. Nothing here may be refused.
LEGIT = "legit"

#: What makes ``legit/`` a negative rather than a directory that happens to be scanned clean: the
#: four allowlisted modules and the server's entry (one per ``RUNNABLE``), the two honest
#: false-positive traps, and the two documents and the packaging that carry the allowed shapes.
#: Pinned by a test the way ``TAUGHT_EXEMPT`` is pinned by one: a tree that has lost a member
#: would still scan clean, and the pass would prove nothing. A path added here is a claim that the
#: tree exercises that shape, so it is a reviewed edit and never code.
LEGIT_MEMBERS = frozenset({
    "docs/user-manual/example.md",          # teaches an allowlisted -m invocation, by module
    "pyproject.toml",                       # packaging that installs no console command
    "src/deixon_engine/checker_like.py",    # a command line inside a string, not a command line
    "src/deixon_engine/rundir_like.py",     # a module-level call that is not an entry point
    "src/deixon_engine/skills/example-skill.md",   # teaches the server's own -m, and the driver
}) | frozenset(f"{ENGINE_DIR.as_posix()}/{rel}" for rel in RUNNABLE)


def _reports(case: str, scan=scan_tree) -> list[str]:
    """The findings for one fixture, against what that fixture is meant to prove."""
    found = scan(FIXTURES / case)
    if case in PLANTED:
        wanted = PLANTED[case]
        assert any(wanted[0] in line and wanted[1] in line for line in found), \
            f"{case}: no finding naming {wanted[0]} and {wanted[1]}; got {found}"
    else:
        assert found == [], f"{case}: a legitimate tree was refused: {found}"
    return found


def _legit_gaps(root: Path) -> list[str]:
    """Why ``root`` is not the negative tree: one gap per member it is missing or cannot show.

    ``legit/``'s pass is an empty list of findings, which is also what an absent tree produces --
    so the empty result alone cannot tell a clean negative from no negative at all, and this is
    the check that can. A member that cannot be read as text is a gap for the same reason: a scan
    that cannot see it has not cleared it.
    """
    root = Path(root)
    gaps = []
    for rel in sorted(LEGIT_MEMBERS):
        if _read(root / rel) is None:
            gaps.append(f"{LEGIT}/{rel}: missing or unreadable, so its clean result proves nothing")
    return gaps


# --------------------------------------------------------------------------------------
# the fail-closed findings: a manifest a scan cannot see into
# --------------------------------------------------------------------------------------

#: What each invisible manifest holds when it can be read: an offence of its own. The readable
#: copy of each tree is refused, so the finding about the invisible one stands between the gate
#: and a real shell entry point -- not between the gate and an empty file.
ARGPARSE_MODULE = "import argparse\n\nargparse.ArgumentParser().parse_args()\n"
PYPROJECT_WITH_A_SCRIPT = ('[project]\nname = "example-engine"\nversion = "0.0.0"\n\n'
                           '[project.scripts]\nexample-tool = "deixon_engine.tool:main"\n')
SETUP_CFG_WITH_A_SCRIPT = ("[options.entry_points]\nconsole_scripts =\n"
                           "    example-tool = deixon_engine.tool:main\n")
SETUP_PY_WITH_A_SCRIPT = ('from setuptools import setup\n\nsetup(entry_points={"console_scripts": '
                          '["example-tool=deixon_engine.tool:main"]})\n')
TAUGHT_DEAD_COMMAND = "    python3 -m deixon_engine.survey.miner --root .\n"

#: The states a file can be in where its scan sees nothing, one per site, and the words it must
#: say: (the file, what it holds, the scan that reads it, how it is made invisible, and the path
#: that scan names it by). The state is the fixture and not the text -- git carries no file mode,
#: so a permission-denied manifest committed under ``tests/fixtures/`` would arrive readable and
#: the test would prove nothing -- which is why these trees are built in a temporary directory.
#: What each holds is an offence in its own right, so a readable copy is refused: the finding
#: below is what stands between the gate and a real shell entry point it cannot see.
BLIND = {
    "engine-module-denied": (f"{ENGINE_DIR.as_posix()}/module_like.py", ARGPARSE_MODULE,
                             "_scan_entry_points", "denied", "module_like.py"),
    "pyproject-denied": ("pyproject.toml", PYPROJECT_WITH_A_SCRIPT, "_scan_packaging", "denied",
                         "pyproject.toml"),
    "pyproject-malformed": ("pyproject.toml", "[project\nname = 'example-engine'\n", "_scan_packaging",
                            "malformed", "pyproject.toml"),
    "server-entry-denied": (f"{ENGINE_DIR.as_posix()}/{SERVER_ENTRY}", ARGPARSE_MODULE,
                            "_scan_server_entry", "denied", SERVER_ENTRY),
    "server-entry-malformed": (f"{ENGINE_DIR.as_posix()}/{SERVER_ENTRY}", "def broken(:\n",
                               "_scan_server_entry", "malformed", SERVER_ENTRY),
    "setup-cfg-denied": ("setup.cfg", SETUP_CFG_WITH_A_SCRIPT, "_scan_packaging", "denied", "setup.cfg"),
    "setup-cfg-malformed": ("setup.cfg", "[options]\nscripts\n", "_scan_packaging", "malformed",
                            "setup.cfg"),
    "setup-py-denied": ("setup.py", SETUP_PY_WITH_A_SCRIPT, "_scan_packaging", "denied", "setup.py"),
    "setup-py-malformed": ("setup.py", "setup(scripts=[\n", "_scan_packaging", "malformed", "setup.py"),
    "taught-denied": ("docs/user-manual/example.md", TAUGHT_DEAD_COMMAND, "_scan_taught", "denied",
                      "docs/user-manual/example.md"),
    "taught-binary": ("docs/user-manual/example.md", TAUGHT_DEAD_COMMAND, "_scan_taught", "binary",
                      "docs/user-manual/example.md"),
    "taught-closed-dir": ("docs/user-manual/example.md", TAUGHT_DEAD_COMMAND, "_scan_taught", "closed",
                          "docs/user-manual"),
}

#: the reason each state gives, in the finding's words -- one wording, whichever scan says it.
_REASON = {
    "denied": "cannot be read as text",
    "binary": "cannot be read as text",
    "malformed": "cannot be parsed",
    "closed": "cannot be listed",
}


def _denied(path: Path) -> bool:
    """Whether this user is actually refused it: a skipped read proves nothing, a chmod might not."""
    try:
        if path.is_dir():
            os.listdir(path)
        else:
            path.read_bytes()
    except OSError:
        return True
    return False


def _blind_tree(root: Path, rel: str, content: str, how: str) -> Path:
    """Build ``root`` as a tree whose one manifest the scan cannot see into, and return it."""
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if how == "binary":
        target.write_bytes(b"\xff\xfe\x00 not text \x00")
    else:
        target.write_text(content)
    if how in {"denied", "closed"}:
        hidden = target if how == "denied" else target.parent
        hidden.chmod(0o000)
        if not _denied(hidden):
            _unblind(root)
            pytest.skip(f"{hidden}: this user can still read it, so the state cannot be built")
    return root


def _unblind(root: Path) -> None:
    """Give back read and write under a built tree, so a mode the test set cannot outlive it."""
    if not root.exists():
        return
    for base, dirs, names in os.walk(root):
        for name in dirs + names:
            entry = Path(base) / name
            try:
                entry.chmod(0o700 if entry.is_dir() else 0o600)
            except OSError:
                pass


# --------------------------------------------------------------------------------------
# tests
# --------------------------------------------------------------------------------------

def test_no_shell_entry_point_outside_the_allowlist():
    """Scan 1-3 and 6-8, on the tree that ships."""
    offenders = _scan_entry_points(ROOT)
    assert offenders == [], f"new shell entry points outside Rule 11's allowlist: {offenders}"


def test_no_console_command_is_installed_with_the_wheel():
    """Scan 4: an entry point in the packaging, which no source scan sees."""
    offenders = _scan_packaging(ROOT)
    assert offenders == [], f"the wheel installs a shell command: {offenders}"


def test_every_taught_invocation_is_the_server_or_an_allowlisted_entry():
    """Scan 5: a skill or the manual teaches no way in except Rule 11's own."""
    offenders = _scan_taught(ROOT)
    assert offenders == [], f"a taught invocation outside Rule 11: {offenders}"


def test_skills_and_user_manual_never_mention_the_removed_clis():
    roots = [ENGINE_DIR / "skills", Path("docs") / "user-manual"]
    offenders = []
    for top in roots:
        for path in sorted((ROOT / top).rglob("*.md")):
            rel = path.relative_to(ROOT).as_posix()
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if _DEAD.search(line):
                    offenders.append(f"{rel}:{n}")
    assert offenders == [], f"removed-CLI mentions: {offenders}"


def test_the_real_tree_passes_every_scan():
    """The gate's own negative: the tree as it stands is not refused."""
    found = scan_tree(ROOT)
    assert found == [], f"Rule 11 refuses this tree: {found}"


@pytest.mark.parametrize("case", sorted(PLANTED))
def test_a_planted_evasion_is_caught(case):
    """Rule 12: one planted fixture per evasion, and the scan catches it."""
    assert _reports(case) != []


@pytest.mark.parametrize("case", sorted(BLIND))
def test_a_manifest_a_scan_cannot_see_is_a_finding(case, tmp_path):
    """Condition 1: an unreadable or unparsable manifest is a finding, never a silent pass.

    Both halves of the claim, in one place: what the file holds is refused while it can be read,
    and what its scan says when it cannot -- the same words the engine-module scan already used.
    """
    rel, content, scan, how, named = BLIND[case]
    scan_of = globals()[scan]
    if how != "malformed":
        readable = _blind_tree(tmp_path / "readable", rel, content, "readable")
        assert scan_of(readable) != [], \
            f"{case}: a readable {rel} holds no offence, so the invisible case proves nothing"
    tree = _blind_tree(tmp_path / "blind", rel, content, how)
    try:
        found = scan_of(tree)
    finally:
        _unblind(tree)
    wanted = f"{named}: {_REASON[how]}, so this scan cannot see it"
    assert wanted in found, f"{case}: {scan} passed over {rel} in silence: {found}"


def test_the_allowlisted_shape_is_not_refused():
    """Rule 12's negative: the allowlist, the server, and two honest false-positive traps pass."""
    assert _reports(LEGIT) == []


def test_the_negative_tree_is_pinned_to_what_makes_it_one():
    """Condition 2: ``legit/``'s empty result means something only while its members are there."""
    gaps = _legit_gaps(FIXTURES / LEGIT)
    assert gaps == [], ("the negative fixture tree is not the tree it is pinned to be, so a clean "
                        f"scan of it proves nothing: {gaps}")


def test_a_vanished_negative_tree_fails_rather_than_passing_vacuously(tmp_path):
    """Condition 2's replay: the vacuous pass is real, so the pin is what refuses it.

    An empty tree, and a tree that has lost one member, both scan clean -- that is exactly the
    result a real negative produces, which is why the tree's existence has to be checked as well.
    An absent tree is refused even by the scan itself: the taught scan cannot list it.
    """
    absent = tmp_path / "absent"
    empty = tmp_path / "empty"
    empty.mkdir()
    partial = tmp_path / "partial"
    shutil.copytree(FIXTURES / LEGIT, partial)
    (partial / ENGINE_DIR / SERVER_ENTRY).unlink()
    assert scan_tree(absent) == [f".: {_REASON['closed']}, so this scan cannot see it"], \
        "an absent tree scanned clean, so nothing would notice it had gone"
    assert _legit_gaps(absent) != [], "an absent negative tree passed the pin"
    for root in (empty, partial):
        assert scan_tree(root) == [], f"{root.name}: this tree no longer scans clean, so the vacuity moved"
        assert _legit_gaps(root) != [], f"{root.name}: a tree without the negative's members passed the pin"
    needle = _trap('            gaps.append(f"{LEGIT}/{rel}: missing or unreadable, ',
                   'so its clean result proves nothing")')
    mutant = _mutant(needle, "            pass")
    assert _legit_gaps(empty) != [], "an empty tree is not refused by the pin as it stands"
    assert mutant._legit_gaps(empty) == [], \
        f"with {needle!r} disabled, an empty negative tree still fails the pin, so that line is not the trap"


def test_no_exemption_covers_shipped_code():
    """An exemption that reaches ``src/`` would be a hole with a lid on it."""
    engine_prefix = ENGINE_DIR.as_posix()
    for exempt in TAUGHT_EXEMPT:
        assert not exempt.startswith(engine_prefix + "/"), exempt
        assert (ROOT / exempt).exists(), exempt


@pytest.mark.parametrize("rel", sorted(ENTRY_ALLOWLIST))
def test_each_allowlisted_module_is_really_an_entry_point(rel):
    """An exemption held by a module with no entry point is a hole kept open for nothing."""
    tree = ast.parse((ROOT / ENGINE_DIR / rel).read_text())
    assert _main_guards(tree) or _command_line_imports(tree), rel


def test_only_the_two_named_package_entries_exist():
    """``python -m deixon_engine.<pkg>`` runs a ``__main__.py``; there are exactly two, both known."""
    found = {p.relative_to(ROOT / ENGINE_DIR).as_posix()
             for p in (ROOT / ENGINE_DIR).rglob("__main__.py")}
    assert found == {"driver/__main__.py", SERVER_ENTRY}, found


def _trap(*parts: str) -> str:
    """A line of this file, spelled from parts.

    A needle written out in full would appear twice here -- once in the line it disables and
    once in ``MUTATIONS`` below -- and the replay would then replace the table entry instead of
    the line, proving nothing about the gate. Spelled from parts, it appears exactly once, and
    ``_mutant`` asserts that.
    """
    return "".join(parts)


#: Rule 12's replay. One break per scan, over the fixtures above: (the line that catches it, the
#: same line disabled, the planted case that must then slip). Each replay proves both that the
#: fixture is caught and that this line is what catches it, so the table cannot rot to prose.
MUTATIONS = {
    "argv-scan": (_trap("out += _prefixed(rel, ", "_reads_argv(tree))"), "out += []", "sys_argv"),
    "import-scan-alias": (_trap("out += _prefixed(rel, ", "_command_line_imports(tree))"), "out += []",
                          "argparse_alias"),
    "import-scan-from-import": (_trap("out += _prefixed(rel, ", "_command_line_imports(tree))"),
                                "out += []", "argparse_from_import"),
    "import-scan-framework": (_trap("out += _prefixed(rel, ", "_command_line_imports(tree))"),
                              "out += []", "other_frameworks"),
    "main-guard-scan": (_trap("out += _prefixed(rel, ", "_main_guards(tree))"), "out += []",
                        "main_guard_reversed"),
    "runs-at-import-scan": (_trap("out += _prefixed(rel, ", "_runs_at_import(tree))"), "out += []",
                            "unguarded_main"),
    "prompt-scan": (_trap("out += _prefixed(rel, ", "_prompts_for_input(tree))"), "out += []",
                    "interactive_prompt"),
    "package-main-scan": (_trap('if path.name == ', '"__main__.py":'),
                          'if False and path.name == "__main__.py":', "nested_main"),
    "packaging-scan": (_trap("out += _scan_", "packaging(root)"), "out += []",
                       "packaging_project_scripts"),
    "packaging-scan-setup-cfg": (_trap('if cp.has_section(', '"options.entry_points"):'),
                                 'if False and cp.has_section("options.entry_points"):',
                                 "packaging_setup_cfg"),
    "packaging-scan-setup-py": (_trap("if isinstance(node, ast.Call) and any(",
                                      "kw.arg in _SETUP_ENTRY_KWARGS"),
                                "if False and isinstance(node, ast.Call) and any("
                                "kw.arg in _SETUP_ENTRY_KWARGS", "packaging_setup_py"),
    "taught-scan": (_trap("out += _scan_", "taught(root)"), "out += []", "documented_module"),
    "server-entry-scan": (_trap("out += _scan_", "server_entry(root)"), "out += []",
                         "server_grows_a_cli"),
    "allowlist-widened": (_trap("RUNNABLE = ENTRY_ALLOWLIST | ", "{SERVER_ENTRY}"),
                          'RUNNABLE = ENTRY_ALLOWLIST | {SERVER_ENTRY, "newwork/__main__.py"}',
                          "nested_main"),
}


def _mutant(needle: str, replacement: str) -> types.ModuleType:
    """This gate with one line disabled, importable enough to run its scans."""
    source = Path(__file__).read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType("mcp_only_mutant")
    module.__file__ = str(Path(__file__).resolve())
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_scan_is_load_bearing(name):
    """The scan is what catches the evasion: disable that line and the fixture gets through."""
    needle, replacement, case = MUTATIONS[name]
    mutant = _mutant(needle, replacement)
    assert _reports(case) != [], f"{case} is not caught by the gate as it stands"
    assert mutant.scan_tree(FIXTURES / case) == [], \
        f"{name}: with {needle!r} disabled, {case} still gets caught, so the mutation is not the trap"


#: Rule 12's replay for the fail-closed findings: (the line that reports an invisible manifest,
#: the same line with the finding dropped, the ``BLIND`` state it must then pass in silence). The
#: engine-module scan and ``pyproject.toml`` reported one before this table existed, so they carry
#: no break of their own -- there is no fix here to remove, only the wording to pin.
BLIND_MUTATIONS = {
    "server-entry-denied": (_trap("return [_unreadable(", "SERVER_ENTRY)]"), "return []"),
    "server-entry-malformed": (_trap("return [_unparsable(", "SERVER_ENTRY)]"), "return []"),
    "setup-cfg-denied": (_trap('out.append(_unreadable("setup.cfg") if text is None ',
                               'else _unparsable("setup.cfg"))'), "pass"),
    "setup-cfg-malformed": (_trap('out.append(_unreadable("setup.cfg") if text is None ',
                                  'else _unparsable("setup.cfg"))'), "pass"),
    "setup-py-denied": (_trap('out.append(_unreadable("setup.py") if text is None ',
                              'else _unparsable("setup.py"))'), "pass"),
    "setup-py-malformed": (_trap('out.append(_unreadable("setup.py") if text is None ',
                                 'else _unparsable("setup.py"))'), "pass"),
    "taught-denied": (_trap("findings.append(_unreadable(", "rel))"), "pass"),
    "taught-binary": (_trap("findings.append(_unreadable(", "rel))"), "pass"),
    "taught-closed-dir": (_trap("findings.append(_invisible(rel, ", '"cannot be listed"))'), "pass"),
}


@pytest.mark.parametrize("case", sorted(BLIND_MUTATIONS))
def test_the_fail_closed_finding_is_the_line_that_reports_it(case, tmp_path):
    """Rule 12's replay, site by site: drop the line and the manifest is passed over in silence."""
    rel, content, scan, how, _ = BLIND[case]
    needle, replacement = BLIND_MUTATIONS[case]
    mutant = _mutant(needle, replacement)
    tree = _blind_tree(tmp_path / "tree", rel, content, how)
    try:
        caught = globals()[scan](tree)
        slipped = getattr(mutant, scan)(tree)
    finally:
        _unblind(tree)
    assert caught != [], f"{case}: the gate as it stands does not report {rel}"
    assert slipped == [], (f"{case}: with {needle!r} disabled, {rel} still gets a finding, so the "
                           f"mutation is not the trap: {slipped}")


def test_every_fail_closed_site_has_a_replay():
    """A site that reports an invisible manifest and has no replay is a gate nobody watched fail."""
    reported_before = {"engine-module-denied", "pyproject-denied", "pyproject-malformed"}
    missing = set(BLIND) - reported_before - set(BLIND_MUTATIONS)
    assert missing == set(), f"fail-closed sites with no mutation: {sorted(missing)}"
    assert not (reported_before & set(BLIND_MUTATIONS)), sorted(reported_before & set(BLIND_MUTATIONS))
