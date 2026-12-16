"""Every determinism test runs its equality across fresh interpreters, never twice in one process.

A determinism test that calls the producer twice in one process proves almost nothing: set and dict
iteration order are stable inside one interpreter, so a hash-order leak stays invisible there. The
criterion is anti-vacuous: a determinism claim must spawn a fresh interpreter (and vary
``PYTHONHASHSEED``) or vary the seed.

This module is the guard over the determinism test modules, not a description of them. It discovers
``tests/test_*determinism*.py`` from the tree (so a new determinism test joins the rule by its name
alone) and holds two test modules named by the suite to the same rule by AST: each must have a test
that calls a helper spawning ``subprocess`` with ``sys.executable`` and an ``env`` carrying
``PYTHONHASHSEED``. ``SHAPE_FIXTURES`` are constructed modules for each instrument shape named by the
criterion -- the accepted two-process seed variation and four refused fakes (an in-process double
call, two paths of one process, a subprocess that is not a fresh Python interpreter, and a spawn
that does not vary the seed). ``test_canonical_proposals_are_byte_identical_across_processes_with_
different_seeds`` runs a constructed fixture through the shipped canonical form in fresh processes
and compares the canonical bytes.

The ``MUTATIONS`` table at the bottom is rule 12's executable break-verification. Each row patches
one anchor in the shipped tree (asserted to match exactly once), and the replay runs the named test
against a copy -- proving the guard fails when a determinism test calls twice in one process and
when an artefact order follows ``PYTHONHASHSEED``.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import deixon_engine

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
TESTS = ROOT / "tests"
SRC = Path(deixon_engine.__file__).absolute().parents[1]

#: The determinism test modules are discovered by this name, so a new one is under the rule by its name alone.
DETERMINISM_GLOB = "test_*determinism*.py"

#: Determinism tests whose modules are not named for determinism, named by the suite's own evidence list.
NAMED_DETERMINISM_TESTS = {
    "test_node_extract.py": ("test_extraction_is_identical_across_processes",),
    "test_skel3_tagged_forms.py": ("test_skel3_the_reported_untyped_write_does_not_depend_on_the_hash_seed",),
    "test_tlc_determinism_4d65.py": ("test_the_confirmation_id_and_trace_are_the_same_in_two_processes_with_two_seeds",),
}

_SUBPROCESS_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}


# --------------------------------------------------------------------------- the AST shape reader

def _import_aliases(tree: ast.AST) -> tuple[set[str], dict[str, str], set[str], dict[str, str]]:
    """(subprocess module aliases, from-subprocess function aliases, sys module aliases, sys executable aliases)."""
    sub_modules, sub_funcs = {"subprocess"}, {}
    sys_modules, sys_names = {"sys"}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    sub_modules.add(alias.asname or alias.name)
                elif alias.name == "sys":
                    sys_modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "sys"):
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module == "subprocess" and alias.name in _SUBPROCESS_FUNCS:
                    sub_funcs[local] = alias.name
                elif node.module == "sys" and alias.name == "executable":
                    sys_names[local] = "executable"
    return sub_modules, sub_funcs, sys_modules, sys_names


def _spawn_function(call: ast.Call, aliases) -> str | None:
    """The subprocess function name when this call is a subprocess call, else None."""
    sub_modules, sub_funcs, _, _ = aliases
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id in sub_modules and func.attr in _SUBPROCESS_FUNCS:
            return func.attr
    if isinstance(func, ast.Name) and func.id in sub_funcs:
        return sub_funcs[func.id]
    return None


def _uses_python_executable(node: ast.AST, aliases) -> bool:
    _, _, sys_modules, sys_names = aliases
    for sub in ast.walk(node):
        if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                and sub.value.id in sys_modules and sub.attr == "executable"):
            return True
        if isinstance(sub, ast.Name) and sub.id in sys_names:
            return True
    return False


def _fresh_python_spawn_calls(node: ast.AST, aliases) -> list[ast.Call]:
    """Subprocess calls in this node whose argv runs a fresh Python interpreter (``sys.executable``)."""
    found = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call) or _spawn_function(sub, aliases) is None:
            continue
        if sub.args and _uses_python_executable(sub.args[0], aliases):
            found.append(sub)
    return found


def _scope_statements(node: ast.AST):
    """Every node in this function's own body, without entering nested scopes."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        sub = stack.pop()
        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield sub
        stack.extend(ast.iter_child_nodes(sub))


def _has_seed_constant(node: ast.AST) -> bool:
    return any(
        (isinstance(sub, ast.Constant) and isinstance(sub.value, str)
         and "PYTHONHASHSEED" in sub.value)
        or (isinstance(sub, ast.keyword) and sub.arg and "PYTHONHASHSEED" in sub.arg)
        for sub in ast.walk(node))


def _local_bindings(scope: ast.AST) -> dict[str, list[ast.AST]]:
    """The expressions a name is bound to in this function's own scope."""
    bindings: dict[str, list[ast.AST]] = {}
    for sub in _scope_statements(scope):
        if isinstance(sub, ast.Assign):
            for target in sub.targets:
                if isinstance(target, ast.Name):
                    bindings.setdefault(target.id, []).append(sub.value)
                elif (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name)
                      and _has_seed_constant(target.slice)):
                    bindings.setdefault(target.value.id, []).append(ast.Constant("PYTHONHASHSEED"))
        elif (isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name)
              and sub.value is not None):
            bindings.setdefault(sub.target.id, []).append(sub.value)
    return bindings


def _seed_in_expression(expr: ast.AST | None, scope: ast.AST, funcs: dict,
                        bindings: dict[str, list[ast.AST]], seen: set) -> bool:
    """Whether this expression builds an env that carries PYTHONHASHSEED, resolving local names/helpers."""
    if expr is None:
        return False
    if _has_seed_constant(expr):
        return True
    if isinstance(expr, ast.Name) and expr.id in bindings:
        key = ("var", id(scope), expr.id)
        if key not in seen and any(_seed_in_expression(value, scope, funcs, bindings, seen | {key})
                                   for value in bindings[expr.id]):
            return True
    if isinstance(expr, ast.Call):
        func = expr.func
        name = (func.id if isinstance(func, ast.Name)
                else func.attr if isinstance(func, ast.Attribute) else None)
        key = ("func", name)
        if name in funcs and key not in seen:
            callee = funcs[name]
            callee_bindings = _local_bindings(callee)
            returns = [sub for sub in _scope_statements(callee) if isinstance(sub, ast.Return)]
            if any(_seed_in_expression(sub.value, callee, funcs, callee_bindings, seen | {key})
                   for sub in returns):
                return True
    return any(isinstance(sub, ast.AST)
               and _seed_in_expression(sub, scope, funcs, bindings, seen)
               for sub in ast.iter_child_nodes(expr))


def _spawn_varies_seed(call: ast.Call, scope: ast.AST, funcs: dict) -> bool:
    """Whether this spawn passes an env carrying PYTHONHASHSEED (a mutation replay's env does not)."""
    bindings = _local_bindings(scope)
    return any(kw.arg == "env"
               and _seed_in_expression(kw.value, scope, funcs, bindings, set())
               for kw in call.keywords)


def _module_report(path: Path) -> dict:
    """What shape this module ships: its tests, the ones that reach a fresh interpreter, and its seed use."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    aliases = _import_aliases(tree)
    funcs = {node.name: node for node in ast.walk(tree)
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    spawners = {}
    for name, node in funcs.items():
        calls = [call for call in _fresh_python_spawn_calls(node, aliases)
                 if _spawn_varies_seed(call, node, funcs)]
        if calls:
            spawners[name] = calls
    reaches = set(spawners)
    changed = True
    while changed:
        changed = False
        for name, node in funcs.items():
            if name in reaches:
                continue
            if any(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                   and call.func.id in reaches for call in ast.walk(node)):
                reaches.add(name)
                changed = True
    tests = sorted(name for name in funcs if name.startswith("test_"))
    two_process_tests = sorted(name for name in tests if name in reaches)
    seed_varied = any(
        (isinstance(node, ast.Constant) and isinstance(node.value, str)
         and "PYTHONHASHSEED" in node.value)
        or (isinstance(node, ast.keyword) and node.arg and "PYTHONHASHSEED" in node.arg)
        for node in ast.walk(tree))
    env_passed = any(any(kw.arg == "env" for kw in call.keywords)
                     for calls in spawners.values() for call in calls)
    return {"tests": tests, "two_process_tests": two_process_tests,
            "seed_varied": seed_varied, "env_passed": env_passed}


def module_issues(path: Path) -> list[str]:
    """The reasons this determinism module is not a two-process guard; empty when it is."""
    report = _module_report(path)
    issues = []
    if not report["two_process_tests"]:
        issues.append(f"{path.name}: no test calls a helper that spawns a fresh Python interpreter "
                      f"(tests: {report['tests']})")
    if not (report["seed_varied"] and report["env_passed"]):
        issues.append(f"{path.name}: no PYTHONHASHSEED variation is passed in the subprocess env")
    return issues


def determinism_problems(tests_dir: Path) -> list[str]:
    """Every determinism module in ``tests_dir`` must be two-process, discovered rather than listed."""
    modules = sorted(tests_dir.glob(DETERMINISM_GLOB))
    problems = []
    if not modules:
        problems.append(f"{tests_dir}: no determinism test module matches {DETERMINISM_GLOB}")
    for path in modules:
        problems += module_issues(path)
    for filename, names in sorted(NAMED_DETERMINISM_TESTS.items()):
        path = tests_dir / filename
        if not path.is_file():
            problems.append(f"{filename}: named determinism module is missing")
            continue
        report = _module_report(path)
        for name in names:
            if name not in report["tests"]:
                problems.append(f"{filename}: named determinism test {name!r} is missing")
            elif name not in report["two_process_tests"]:
                problems.append(f"{filename}: {name} does not spawn a fresh Python interpreter")
        if not (report["seed_varied"] and report["env_passed"]):
            problems.append(f"{filename}: {', '.join(names)} does not vary PYTHONHASHSEED")
    return problems


# --------------------------------------------------------------------------- the guard itself

def test_every_determinism_module_is_two_process():
    problems = determinism_problems(TESTS)
    assert problems == [], "\n".join(problems)


def test_the_guard_discovers_the_shipped_determinism_modules():
    shipped = sorted(path.name for path in TESTS.iterdir()
                     if path.is_file() and path.suffix == ".py"
                     and path.name.startswith("test_") and "determinism" in path.name)
    assert shipped, "no determinism test modules in the tests directory"
    found = sorted(path.name for path in TESTS.glob(DETERMINISM_GLOB))
    assert found == shipped, (found, shipped)


# --------------------------------------------------------------------------- constructed shape fixtures

SHAPE_FIXTURES = {
    "two-process-seed-variation": """\
import os
import subprocess
import sys


def _run(seed):
    env = {**os.environ, "PYTHONHASHSEED": str(seed)}
    return subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, text=True, env=env).stdout


def test_the_same_bytes_under_every_seed():
    assert _run(0) == _run(1)
""",
    "in-process-double-call": """\
def producer():
    return {"b": 1, "a": 2}


def test_the_artefact_is_stable():
    first, second = producer(), producer()
    assert first == second
""",
    "two-paths-one-process": """\
def native():
    return {"a": 1}


def through_raw():
    return {"a": 1}


def test_the_two_paths_agree():
    assert native() == through_raw()
""",
    "subprocess-not-a-python-interpreter": """\
import os
import subprocess


def _run():
    env = {**os.environ, "PYTHONHASHSEED": "0"}
    return subprocess.run(["git", "--version"], capture_output=True, text=True, env=env).stdout


def test_the_command_repeats():
    assert _run() == _run()
""",
    "spawn-without-a-varied-seed": """\
import subprocess
import sys


def _run():
    return subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, text=True).stdout


def test_the_output_repeats():
    assert _run() == _run()
""",
}


@pytest.mark.parametrize("slug", sorted(SHAPE_FIXTURES))
def test_constructed_instrument_shapes_are_classified(tmp_path, slug):
    path = tmp_path / f"test_{slug.replace('-', '_')}_determinism_fixture.py"
    path.write_text(SHAPE_FIXTURES[slug])
    issues = module_issues(path)
    if slug == "two-process-seed-variation":
        assert issues == [], f"{slug}: guard refused the valid two-process shape: {issues}"
    else:
        assert issues, f"{slug}: guard accepted a vacuous determinism shape"


# --------------------------------------------------------------------------- constructed two-process fixture

CANONICAL_FIXTURE = textwrap.dedent("""\
    class Ledger:
        def __init__(self):
            self.total = 0

        def add(self, n):
            current = self.total
            self.total = current + n

        def clear(self):
            self.total = 0

        def reset(self, n):
            value = self.total
            self.total = value - n
    """)

CANONICAL_RUN = textwrap.dedent("""\
    import ast, json, sys
    from pathlib import Path
    from deixon_engine.guard import canonical
    tree = ast.parse(Path(sys.argv[1]).read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    bodies = {f"pkg.ledger.Ledger.{n.name}": n for n in cls.body if isinstance(n, ast.FunctionDef)}
    names = sorted(bodies)
    props = [{"state": ["pkg.ledger.Ledger.total"], "functions": names,
              "writers": {"pkg.ledger.Ledger.total": names}, "track": "scored"}]
    out = canonical.canonical_proposals(props, bodies)
    rows = [{"state": list(k), "entry": v} for k, v in sorted(out.items())]
    print(json.dumps(rows, sort_keys=True))
    """)


def _python_env(seed: int) -> dict:
    return {**os.environ, "PYTHONHASHSEED": str(seed),
            "PYTHONPATH": os.pathsep.join([str(SRC), str(ROOT / "shims" / "python")])}


def _in_a_process(script: str, args: list[str], seed: int) -> str:
    env = _python_env(seed)
    run = subprocess.run([sys.executable, "-B", "-c", script, *args], capture_output=True, text=True,
                         env=env, timeout=300)
    assert run.returncode == 0, run.stderr[-2000:]
    return run.stdout


def test_canonical_proposals_are_byte_identical_across_processes_with_different_seeds(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    ledger = pkg / "ledger.py"
    ledger.write_text(CANONICAL_FIXTURE)
    outputs = [_in_a_process(CANONICAL_RUN, [str(ledger)], seed).strip() for seed in (0, 1, 2, 3)]
    assert outputs[0], "the constructed fixture produced no canonical output"
    for seed, got in zip((1, 2, 3), outputs[1:]):
        assert got == outputs[0], f"PYTHONHASHSEED={seed} gave different canonical bytes than seed 0"
    [row] = json.loads(outputs[0])
    assert row["entry"]["functions"], "the fixture produced a canonical entry with no functions"


# --------------------------------------------------------------------------- rule 12: mutation rows

#: Each row is (path relative to the repo root, exact old text, replacement, the test it must redden).
#: The two rows close the criterion's two halves: a determinism test reverted to an in-process double
#: call must redden the guard; an artefact order made to follow PYTHONHASHSEED must redden the
#: constructed two-process equality test.
MUTATIONS = {
    "determinism-test-calls-twice-in-one-process": (
        "tests/test_java_extractor_determinism.py",
        '''\
def _extract_in_a_process(seed: int) -> str:
    env = {**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": str(REPO / "src")}
    run = subprocess.run(
        [sys.executable, "-B", "-c", EXTRACT_IN_A_PROCESS, str(REPO / "src"), str(ROOT), str(JAR)],
        capture_output=True, text=True, env=env, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return run.stdout
''',
        '''\
def _extract_in_a_process(seed: int) -> str:
    return json.dumps(extract(ROOT, JAR), sort_keys=True)
''',
        "test_every_determinism_module_is_two_process",
    ),
    "artefact-order-depends-on-pythonhashseed": (
        "src/deixon_engine/guard/canonical.py",
        '                "functions": sorted(e["functions"]),\n',
        '                "functions": list(e["functions"]),\n',
        "test_canonical_proposals_are_byte_identical_across_processes_with_different_seeds",
    ),
}


def test_mutation_rows_anchor_the_shipped_source_exactly_once_and_name_real_tests():
    assert "determinism-test-calls-twice-in-one-process" in MUTATIONS
    assert "artefact-order-depends-on-pythonhashseed" in MUTATIONS
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _mirror_tests(dst: Path, patches: dict[str, tuple[str, str]], source: Path = TESTS) -> Path:
    """A tests tree with symlinks to the source's determinism modules and the patched file(s) as copies."""
    dst.mkdir(parents=True, exist_ok=True)
    names = {path.name for path in source.glob(DETERMINISM_GLOB)} | set(NAMED_DETERMINISM_TESTS)
    for name in sorted(names):
        src = source / name
        key = f"tests/{name}"
        if key in patches:
            old, new = patches[key]
            text = src.read_text(encoding="utf-8")
            assert text.count(old) == 1, f"stale mutation anchor in {key}: matches {text.count(old)} times"
            (dst / name).write_text(text.replace(old, new, 1))
        elif src.exists():
            (dst / name).symlink_to(src)
    return dst


def test_the_in_process_double_call_row_reddens_the_guard(tmp_path, monkeypatch):
    name = "determinism-test-calls-twice-in-one-process"
    rel, old, new, named = MUTATIONS[name]
    control = _mirror_tests(tmp_path / "control-tests", {})
    monkeypatch.setattr(sys.modules[__name__], "TESTS", control)
    assert globals()[named]() is None, "the guard failed its unpatched control"

    mirror = _mirror_tests(tmp_path / "mutant-tests", {rel: (old, new)})
    monkeypatch.setattr(sys.modules[__name__], "TESTS", mirror)
    with pytest.raises(AssertionError) as caught:
        globals()[named]()
    message = str(caught.value)
    assert "test_java_extractor_determinism.py" in message, message
    assert "fresh Python interpreter" in message, message


def _link_tree(src: Path, dst: Path, rel: str, patches: dict[str, tuple[str, str]]) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text(encoding="utf-8")
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link_tree(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)


def _mutant_src(tmp_path: Path, rel: str, old: str, new: str) -> Path:
    root = tmp_path / "mutant-src"
    inner = rel.split("src/deixon_engine/", 1)[1]
    _link_tree(ROOT / "src" / "deixon_engine", root / "deixon_engine", "", {inner: (old, new)})
    return root


def _summary(out: str) -> str:
    return next((line.strip() for line in reversed(out.splitlines())
                 if "passed" in line or "failed" in line), "")


def _pytest_named(test_name: str, src_root: Path) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTHONPATH"] = str(src_root)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(src_root) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not {src_root}"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def test_the_hash_seed_order_row_reddens_the_two_process_fixture(tmp_path):
    name = "artefact-order-depends-on-pythonhashseed"
    rel, old, new, named = MUTATIONS[name]
    control = _pytest_named(named, ROOT / "src")
    assert control.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(control.stdout)}\n"
        f"{control.stdout[-3000:]}")
    mutant = _mutant_src(tmp_path, rel, old, new)
    result = _pytest_named(named, mutant)
    out = result.stdout + result.stderr
    print(f"\n[mutation] {name} -> {named}: {_summary(out)}")
    assert result.returncode != 0 and "1 failed" in out, f"{name} survived: {_summary(out)}"
