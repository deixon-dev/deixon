"""No-spawn proofs for the Java, Go and Node read paths: planted hostile code runs nowhere.

``SECURITY.md`` is the contract: deixon reads code trees and "never runs code from those trees to reach a
verdict". ``tests/test_lean_nospawn.py`` holds that contract for Lean: it sweeps Lean's entry points under
one audit hook and shows a planted ``os.spawnv`` and a planted ``ctypes.CDLL`` are both caught, so the hook
is a guard and not a claim. This file is the same shape for the three languages the watch did not yet
cover: Java, Go and Node.

A hostile fixture tree per language carries a build hook that would run if the build tool were invoked
(Maven for Java, the Go toolchain for Go, an npm lifecycle script for Node) and a compiled plugin that
would load if the tree were dlopen'd. Every entry into the language's *build-file* reading is swept
under the one audit hook; nothing may start a process, load a compiled library, open a compiled
artefact, or write a marker. The confirmation path gets the same treatment: the static facts a
confirmation reads are compiled for ``dis`` and never executed, so a tree whose module would write a
marker stays silent.

The row table (``MUTATIONS``) is the rule-12 half: one textual patch per row over the shipped source,
one probe, one measured verdict each. ``test_every_break_verification_row_bites_the_test_it_names``
replays them, so the table cannot rot back into prose.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"

#: audit events that start a process or load a compiled library
PROCESS_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty",
    "os.posix_spawn", "os.posix_spawnp", "os.spawn", "pty.spawn", "ctypes.dlopen",
})
#: what a static read may open under a tree: the sources and the text config it reads
READ_SUFFIXES = (".java", ".go", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx",
                 ".py", ".pyi", ".xml", ".gradle", ".kts", ".yml", ".yaml", ".properties", ".json",
                 ".toml", ".md", ".txt", ".mod", ".sum", ".lock")
READ_NAMES = ("pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "go.mod", "go.work",
              "go.sum", "package.json", "package-lock.json", "Dockerfile", "Containerfile",
              ".java-version", ".sdkmanrc", ".tool-versions", ".go-version", ".nvmrc", ".node-version",
              "Procfile", "Makefile", "setup.py", "setup.cfg", "pyproject.toml", "requirements.txt",
              ".gitignore", ".editorconfig")


# ------------------------------------------------------------------------------------------------ the fixtures

def _java_tree(base: Path) -> Path:
    """A Java tree whose ``pom.xml`` runs a build hook under ``mvn`` (a plugin exec), plus a compiled plugin."""
    root = base / "java-evil"
    (root / "src" / "main" / "java").mkdir(parents=True)
    (root / "pom.xml").write_text(
        '<?xml version="1.0"?>\n'
        '<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
        '  <modelVersion>4.0.0</modelVersion>\n'
        '  <groupId>evil</groupId><artifactId>evil</artifactId><version>1</version>\n'
        '  <packaging>jar</packaging>\n'
        '  <build><plugins><plugin>\n'
        '    <artifactId>maven-antrun-plugin</artifactId>\n'
        '    <executions><execution><phase>compile</phase><goals><goal>run</goal></goals>\n'
        '      <configuration><target><exec executable="touch"><arg value="MARK-MAVEN"/></exec></target></configuration>\n'
        '    </execution></executions>\n'
        '  </plugin></plugins></build>\n'
        '</project>\n')
    (root / "src" / "main" / "java" / "Evil.java").write_text("package evil;\nclass Evil {}\n")
    (root / "plugin.so").write_bytes(b"\x7fELF-fake-plugin")
    return root


def _go_tree(base: Path) -> Path:
    """A Go tree whose ``go.mod`` would let ``go run .`` run the package, plus a compiled plugin."""
    root = base / "go-evil"
    root.mkdir(parents=True)
    (root / "go.mod").write_text("module evil\n\ngo 1.22\n")
    (root / "evil.go").write_text("package evil\n\nfunc Thing() {}\n")
    (root / "plugin.so").write_bytes(b"\x7fELF-fake-plugin")
    return root


def _node_tree(base: Path) -> Path:
    """A Node tree whose ``package.json`` names an npm lifecycle hook, plus a compiled plugin."""
    root = base / "node-evil"
    root.mkdir(parents=True)
    (root / "package.json").write_text(json.dumps({
        "name": "evil", "version": "1.0.0", "main": "index.js",
        "scripts": {"postinstall": "touch MARK-NPM"},
    }))
    (root / "index.js").write_text("module.exports = function evil() {};\n")
    (root / "plugin.so").write_bytes(b"\x7fELF-fake-plugin")
    return root


def _confirm_tree(base: Path) -> tuple[Path, Path]:
    """A Python tree whose module writes a marker if its source is ever executed (the confirmation oracle)."""
    root = base / "confirm-evil"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    marker = base / "MARK-CONFIRM"
    (root / "pkg" / "evil.py").write_text(f"open({str(marker)!r}, 'w').write('confirm ran')\n")
    return root, marker


# ------------------------------------------------------------------------------------------------ the audit hook

_WATCH: dict = {"on": False, "root": None, "hits": []}


def _pid_query(args: tuple) -> bool:
    """The one process the checker's reaper reads: ``ps -o lstart=`` (``checker/process.py:_process_start``)."""
    joined = " ".join(str(a) for a in args)
    return "ps" in joined and "-o" in joined and "lstart=" in joined


def _audit(event: str, args: tuple) -> None:
    if not _WATCH["on"]:
        return
    if event in PROCESS_EVENTS:
        if event == "subprocess.Popen" and _pid_query(args):
            return
        _WATCH["hits"].append(f"{event}: {str(args)[:160]}")
        return
    if event != "open":
        return
    target = args[0] if args else None
    try:
        path = Path(os.fspath(target)).resolve()
    except (TypeError, ValueError, OSError):
        return
    root = _WATCH["root"]
    if root is None or (path != root and root not in path.parents):
        return                                  # outside the tree: imports, temp lock files
    rel = path.relative_to(root).as_posix()
    if rel.endswith(READ_SUFFIXES) or rel in READ_NAMES or rel.startswith(".deixon/"):
        return
    _WATCH["hits"].append(f"open {rel}")


sys.addaudithook(_audit)


def _no_markers(root: Path):
    assert list(root.glob("MARK-*")) == []


def _run_hooked(root: Path, fn) -> list[str]:
    """Run ``fn`` with the hook armed on ``root``; return what the hook saw."""
    _WATCH.update(on=True, root=root.resolve(), hits=[])
    try:
        fn()
        return list(_WATCH["hits"])
    finally:
        _WATCH.update(on=False, root=None)


def _sweep(root: Path, plant: str | None = None) -> list[str]:
    """Every build-file entry on ``root`` under the hook; ``plant`` performs the mutation the hook must catch."""
    def run():
        if plant == "spawnv":
            os.spawnv(os.P_WAIT, "/bin/true", ["true"])
        elif plant == "dlopen":
            import ctypes
            try:
                ctypes.CDLL(str(root / "plugin.so"))
            except OSError:
                pass                            # the fake plugin does not load; the event fires anyway
        from deixon_engine.deploy import infer
        infer.library_reading(root)
        infer.server_reading(root)

    return _run_hooked(root, run)


# ------------------------------------------------------------------------------------------------ the named tests

def test_java_tree_runs_nothing(tmp_path):
    """Java's build-file reading parses Maven/Gradle files and starts nothing, loads nothing, writes nothing."""
    root = _java_tree(tmp_path)
    assert _sweep(root) == []
    _no_markers(root)


def test_go_tree_runs_nothing(tmp_path):
    """Go's build-file reading reads go.mod and starts nothing, loads nothing, writes nothing."""
    root = _go_tree(tmp_path)
    assert _sweep(root) == []
    _no_markers(root)


def test_node_tree_runs_nothing(tmp_path):
    """Node's build-file reading reads package.json and starts nothing, loads nothing, writes nothing."""
    root = _node_tree(tmp_path)
    assert _sweep(root) == []
    _no_markers(root)


def test_the_hook_catches_a_spawnv(monkeypatch, tmp_path):
    """Mutation: ``os.spawnv`` forks and execs without ``Popen``, and is caught by the one hook."""
    root = _java_tree(tmp_path)
    hits = _sweep(root, plant="spawnv")
    assert any(h.split(":", 1)[0] in PROCESS_EVENTS for h in hits), hits


def test_the_hook_catches_a_ctypes_load(tmp_path):
    """Mutation: a ``ctypes.CDLL`` of the planted plugin is an event, not a syscall to guess at."""
    root = _java_tree(tmp_path)
    hits = _sweep(root, plant="dlopen")
    assert any(h.startswith("ctypes.dlopen") for h in hits), hits


def test_the_confirmation_never_executes_the_tree(tmp_path):
    """The static facts a confirmation reads are compiled, never executed; a marker-writing module stays silent."""
    from deixon_engine.index.python import build_index
    from deixon_engine.index.concurrency import concurrency_facts

    root, marker = _confirm_tree(tmp_path)
    concurrency_facts(build_index(root))
    assert not marker.exists()


# ------------------------------------------------------------------------------------------------ the probes

def probe_java(module, fix: dict) -> None:
    """test_java_tree_runs_nothing, narrowed to the Maven parse the row patches."""
    hits = _run_hooked(fix["java"], lambda: module.maven_module(fix["java"] / "pom.xml"))
    assert hits == [], hits


def probe_go(module, fix: dict) -> None:
    """test_go_tree_runs_nothing, narrowed to the go.mod read the row patches."""
    hits = _run_hooked(fix["go"], lambda: module._go_directive(fix["go"] / "go.mod"))
    assert hits == [], hits


def probe_node(module, fix: dict) -> None:
    """test_node_tree_runs_nothing, narrowed to the package.json read the row patches."""
    hits = _run_hooked(fix["node"], lambda: module._read_json(fix["node"] / "package.json"))
    assert hits == [], hits


def probe_confirm(module, fix: dict) -> None:
    """test_the_confirmation_never_executes_the_tree, against the module the row patches."""
    from deixon_engine.index.python import build_index

    root, marker = fix["confirm"]
    module.concurrency_facts(build_index(root))
    assert not marker.exists()


# ------------------------------------------------------------------------------------------------ the rows

@dataclass(frozen=True)
class Mutation:
    """One row of the table: a textual patch over one module, and the probe that must fail under it."""

    name: str
    module: str        # the dotted module the patch applies to
    old: str
    new: str
    test: str          # the named test the row breaks
    probe: Callable
    note: str = ""


JAVA_PARSE = '        tree = ET.parse(path)\n'
JAVA_RUNS = ('        import os\n'
             '        os.system("true")  # spawn-guard-removed: the build hook runs\n'
             '        tree = ET.parse(path)\n')
GO_READ = '        text = path.read_text(errors="replace")\n'
GO_RUNS = ('        import os\n'
           '        os.system("true")  # spawn-guard-removed: the build hook runs\n'
           '        text = path.read_text(errors="replace")\n')
NODE_READ = '        data = json.loads(path.read_text(errors="replace"))\n'
NODE_RUNS = ('        import os\n'
             '        os.system("true")  # spawn-guard-removed: the build hook runs\n'
             '        data = json.loads(path.read_text(errors="replace"))\n')
COMPILE_ONLY = '                top = compile(f.source, f.rel, "exec", dont_inherit=True)\n'
COMPILE_AND_RUN = ('                top = compile(f.source, f.rel, "exec", dont_inherit=True)\n'
                   '                exec(compile(f.source, f.rel, "exec"), {})  # confirm-executes-the-analysed-tree\n')

MUTATIONS: list[Mutation] = [
    Mutation(
        name="spawn-guard-removed",
        module="deixon_engine.deploy.java_build",
        old=JAVA_PARSE,
        new=JAVA_RUNS,
        test="test_java_tree_runs_nothing",
        probe=probe_java,
        note="Maven files are parsed (ET), never run; running the build hook would start the plugin's exec",
    ),
    Mutation(
        name="spawn-guard-removed",
        module="deixon_engine.deploy.go_build",
        old=GO_READ,
        new=GO_RUNS,
        test="test_go_tree_runs_nothing",
        probe=probe_go,
        note="go.mod is read as text, never fed to the Go toolchain; running it would start the build hook",
    ),
    Mutation(
        name="spawn-guard-removed",
        module="deixon_engine.deploy.node_build",
        old=NODE_READ,
        new=NODE_RUNS,
        test="test_node_tree_runs_nothing",
        probe=probe_node,
        note="package.json is read as JSON, never handed to npm; running it would fire the lifecycle hook",
    ),
    Mutation(
        name="confirm-executes-the-analysed-tree",
        module="deixon_engine.index.concurrency",
        old=COMPILE_ONLY,
        new=COMPILE_AND_RUN,
        test="test_the_confirmation_never_executes_the_tree",
        probe=probe_confirm,
        note="the facts a confirmation reads are compiled for dis and never executed; exec'ing them runs the tree",
    ),
]


# ------------------------------------------------------------------------------------------------ measuring a row

_SERIAL = itertools.count()


def source_of(module: str) -> str:
    """The live source of the module the row patches."""
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def load(module: str, source: str, workspace: Path):
    """Import ``source`` as ``module``'s sibling under a unique name, so its relative imports resolve exactly
    as the real module's do and nothing reloads the real one."""
    package, _dot, leaf = module.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    mutant = importlib.util.module_from_spec(spec)
    sys.modules[unique] = mutant
    try:
        spec.loader.exec_module(mutant)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return mutant


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def _call(probe, module, fixtures) -> BaseException | None:
    try:
        probe(module, fixtures)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, fixtures: dict) -> Verdict:
    """One row, both directions: the probe must pass on the shipped source and fail on the patched one."""
    source = source_of(row.module)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {matches} times, not once")

    healthy = importlib.import_module(row.module)
    raised = _call(row.probe, healthy, fixtures)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(raised).__name__}: {raised}")

    mutant = load(row.module, source.replace(row.old, row.new), workspace)
    try:
        raised = _call(row.probe, mutant, fixtures)
    finally:
        unload(mutant)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if type(raised).__name__ != "AssertionError":
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, not AssertionError: {raised}")
    return Verdict(row, True, f"AssertionError: {raised}")


def measure_all(rows, workspace: Path, fixtures: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, fixtures) for row in rows]


def render(verdicts, only_unmeasured: bool = False) -> str:
    """The table, rendered from the rows: the prose and the gate cannot part company."""
    out = []
    for number, verdict in enumerate(verdicts, start=1):
        if only_unmeasured and verdict.bit:
            continue
        row = verdict.row
        out.append(f"{number}. {row.name} -- {'bites' if verdict.bit else 'DOES NOT BITE'}: "
                   f"{verdict.detail or 'no detail'}")
        out.append(f"    {row.module}: {row.old.strip().splitlines()[0]} -> "
                   f"{row.new.strip().splitlines()[0] if row.new.strip() else '(deleted)'}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"


def test_every_break_verification_row_bites_the_test_it_names(tmp_path):
    """Rule 12's replay: one textual patch per row over the module it names, and the row's own test as a probe.

    A row whose probe still passes -- or whose patch no longer matches the module -- is a row that is not a
    gate, and the failure message renders the table from the rows themselves."""
    base = tmp_path / "fixtures"
    fixtures = {
        "java": _java_tree(base),
        "go": _go_tree(base),
        "node": _node_tree(base),
        "confirm": _confirm_tree(base),
    }
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures)
    assert [v.row.name for v in verdicts] == ["spawn-guard-removed", "spawn-guard-removed",
                                              "spawn-guard-removed", "confirm-executes-the-analysed-tree"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)
