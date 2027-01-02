"""No prose the published tree carries cites a private path.

The leak scan (``tools/dev/leak_check.py``) refuses a private path anywhere in the tree, and a scan of
strings cannot tell a docstring that cites a private design from a workflow line that asserts the private
directory is **absent** (``.github/workflows/ci.yml``: ``test ! -e ...``). This gate is the narrower one: it
reads prose only -- a Python module's docstrings, through ``ast``, and a page under ``docs/`` -- so a code
line that names the path, a test that asserts the path is gone and the CI step that does the same are out of
scope **structurally**: the gate's file set never holds them, and there is no allow-list of lines to drift
out of step with the tree.

What it does not read, said plainly: a comment, a YAML value, a shell line, a ``tests/`` docstring,
anything under ``tools/`` or ``shims/``, and the markdown at the repository root -- the gate is the two
filesets named below and nothing else. The whole-tree scan remains the net for those; this gate is what
makes a docstring or a page under ``docs/`` a checked claim instead of a scan hit someone has to argue about.

The tokens are the path-shaped entries of the deny list the push's scan is handed by its caller, and this
repository holds no deny list. They are spelled from parts below, which keeps this file -- publishable, and
scanned at push time -- from adding a new literal occurrence of one to its prose: the assembly buys exactly
that, and no more. It does not make the tree publish no private layout: ``.github/workflows/ci.yml`` already
carries one of them literally, on the line that asserts the private directory is absent, and the scan passes
over that line because its caller's allow list accepts it. Both allow copies carry that entry now -- the tool
copy mirrors the evals original entry for entry (``tests/test_leak_check.py``) -- and the push's scan reads
the evals one.

Rule 12: ``FIXTURES`` builds the cases this gate is measured on and ``MUTATIONS`` replays each line its verdict
rests on -- the node list, the ast read, the file set, the tokens, the case flag and the match -- so the claims
below cannot rot into prose.
"""

from __future__ import annotations

import ast
import re
import types
from pathlib import Path
from typing import Callable, Iterable

import pytest

ROOT = Path(__file__).resolve().parents[1]

#: The deny list's path-shaped entries, in parts. A literal here would be refused by the same scan that
#: produced this gate, and would publish in a public tree the layout the list exists to keep private.
_PARTS = {
    "records": ("docs", "/project"),            # the private records tree
    "runs": ("evals", "/"),                     # the tree a run is recorded in
    "sibling-records": ("../project", "/"),     # the same records, reached from a folder beside it
    "checkouts": ("~/", "projects"),            # a home folder holding checkouts
    "archives": ("~/", "archives"),
    "workspaces": ("~/", "workspaces"),
    "session-state": (".claude", "/projects"),  # a session's own state
    "session-scratch": ("/tmp/", "claude-"),    # a session's scratch folder
}
PRIVATE: tuple[str, ...] = tuple("".join(parts) for parts in _PARTS.values())
#: The one the gate was built for: the design a blend module's docstring cited.
RECORDS = "".join(_PARTS["records"])

#: The files whose prose this gate reads. Nothing else is scanned: a workflow, a test and a shell script are
#: not prose a reader of the published tree sees as a claim about the design.
PROSE_GLOBS = ("src/**/*.py", "docs/**/*.md")
#: The nodes whose docstring is prose: the module, a class, and a function or method.
DOC_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


# --------------------------------------------------------------------------------------------------- the scan

def numbered_lines(text: str) -> list[tuple[int, str]]:
    """Every line of a file that is prose as a whole, with its number."""
    return list(enumerate(text.splitlines(), 1))


def docstrings(source: str, filename: str = "<module>") -> list[tuple[int, str]]:
    """The module docstring and every class and function docstring, each with the line it starts on.

    Read through ``ast`` and not by grepping the source: a string literal or a comment in a code line is not
    prose a reader of the published page sees, so the gate must not read one as a citation. A hit inside a
    multi-line docstring is reported at the line the docstring starts on.
    """
    found = []
    for node in ast.walk(ast.parse(source, filename=filename)):
        if isinstance(node, DOC_OWNERS):
            text = ast.get_docstring(node, clean=False)
            if text is not None:
                found.append((node.body[0].lineno, text))
    return found


def prose_of(path: Path) -> list[tuple[int, str]]:
    """The prose one file publishes: a module's docstrings, or a page's every line."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        return docstrings(text, str(path))
    return numbered_lines(text)


def prose_files(root: Path) -> list[Path]:
    """Every file under ``root`` whose prose this gate reads."""
    return sorted({p for pattern in PROSE_GLOBS for p in root.glob(pattern) if p.is_file()})


def citations(prose: Iterable[tuple[int, str]], where: str) -> list[str]:
    """``where:line: token`` for every private path in one file's prose.

    Matched case-insensitively, the way the scan matches it: a token's capitals are not a private detail, and
    a spelling that only changes them is the same citation.
    """
    patterns = [(token, re.compile(re.escape(token), re.I)) for token in PRIVATE]
    found = []
    for line, text in prose:
        for token, pattern in patterns:
            if pattern.search(text):
                found.append(f"{where}:{line}: {token}")
    return found


def scan_files(paths: Iterable[Path], base: Path) -> list[str]:
    """``base``-relative ``path:line: token`` for every private path cited in these files' prose."""
    return [hit for path in paths for hit in citations(prose_of(path), path.relative_to(base).as_posix())]


def scan(root: Path) -> list[str]:
    """The whole gate over one tree."""
    return scan_files(prose_files(root), root)


def by_area(root: Path = ROOT) -> dict[str, list[Path]]:
    """The gate's file set, split by the tree it comes from, so a failure names the area it is in."""
    files = prose_files(root)
    return {area: [p for p in files if p.relative_to(root).parts[0] == area] for area in ("src", "docs")}


# ------------------------------------------------------------------------------------------------- the gate

def test_no_docstring_under_src_cites_a_private_path():
    """Every module's docstrings, read through ast: none cites a private path."""
    hits = scan_files(by_area()["src"], ROOT)
    assert hits == [], "\n".join(hits)


def test_no_page_under_docs_cites_a_private_path():
    """Every page under docs/, read as prose: none cites a private path."""
    hits = scan_files(by_area()["docs"], ROOT)
    assert hits == [], "\n".join(hits)


def test_the_gate_is_reading_the_tree_it_guards():
    """A gate over no files passes in silence: the file set must hold the tree, and the ast read must find
    docstrings in it -- including the blend module whose docstring started this."""
    files = by_area()
    assert len(files["src"]) > 20 and len(files["docs"]) > 5, {k: len(v) for k, v in files.items()}
    blend = ROOT / "src" / "deixon_engine" / "blend" / "join.py"
    assert blend in files["src"], "the blend module this gate exists for is not in the scan"
    assert any(text.strip() for _, text in prose_of(blend)), "no docstring was read from the blend module"


def test_the_ci_absence_assertion_is_out_of_scope():
    """The exemption is structural, not a list: the workflow that asserts the private directory is absent is
    not in the gate's file set, so no line of it can be read as a citation -- and the tool copy accepts no
    workflow line except the absence assertion itself, mirrored from the evals original."""
    workflow = ROOT / ".github" / "workflows" / "ci.yml"
    text = workflow.read_text(encoding="utf-8")
    assert any(token in text for token in PRIVATE), \
        "the workflow names no private path any more: the case this gate exists for is gone"
    assert workflow not in prose_files(ROOT)
    # The tool copy mirrors the evals original entry for entry (tests/test_leak_check.py), so it carries the
    # caller's pin of the absence-assertion line too. What it must never carry is a bare whole-file entry for
    # the workflow: that would hide any citation, and would be the allow-list-of-lines this file argues against.
    allow = (ROOT / "tools" / "dev" / "leak-allow.txt").read_text(encoding="utf-8").splitlines()
    assert not [line for line in allow if line.strip() == "deny .github/workflows/ci.yml"], \
        "a whole-file entry for the workflow would hide any citation: only the mirrored pin may name it"


# ----------------------------------------------------------------------------------------- the fixtures

def cited(base: Path) -> Path:
    """Three modules, each citing the private records path in one kind of docstring: module, class, function.

    The class and function modules open with an innocent module docstring, so a hit in either can only come
    from the class or the function docstring being read.
    """
    root = base / "cited"
    pkg = root / "src" / "blend"
    pkg.mkdir(parents=True)
    (pkg / "module_doc.py").write_text(
        '"""Blend the instruction half of a tree with the code that acts on it.\n\n'
        f'The design is recorded at {RECORDS}/blend-slice.md.\n"""\n\n\n'
        "def join(anchor):\n    return anchor\n")
    (pkg / "class_doc.py").write_text(
        '"""Join one anchor to the code site it names, or refuse the row."""\n\n\n'
        "class Joiner:\n"
        f'    """Join an anchor by the rule at {RECORDS}/change-guard.md."""\n\n'
        "    def join(self, anchor):\n        return anchor\n")
    (pkg / "function_doc.py").write_text(
        '"""Refuse a row whose anchor names no site."""\n\n\n'
        "def refuse(reason):\n"
        f'    """Refuse as {RECORDS}/refusals.md sets out, rather than invent an absence."""\n'
        "    return reason\n")
    return root


def by_title(base: Path) -> Path:
    """The same design cited by its title and section instead of by a path: what a docstring should do."""
    root = base / "by-title"
    pkg = root / "src" / "blend"
    pkg.mkdir(parents=True)
    (pkg / "join.py").write_text(
        '"""Blend the instruction half of a tree with the code that acts on it.\n\n'
        'Why a constructor guard is the guard the method needs is settled by the change-guard design, in\n'
        'its section "a guard in the constructor covers the option every method reads": the option is\n'
        'checked once, where the object is built, and that check is the one the reading method sees.\n'
        'The design is cited by its title and its section, never by a path into it.\n"""\n\n\n'
        "def join(anchor):\n    return anchor\n")
    return root


def by_case(base: Path) -> Path:
    """The same design, cited with the token's capitals changed: one citation, not a new spelling to argue about.

    The push's scan compiles the deny tokens with ``re.IGNORECASE`` (``tools/dev/leak_check.py``: ``scan``), so a
    spelling that differs only in case is the citation it must refuse; this fixture is what makes that claim
    measurable instead of a flag nobody reads.
    """
    root = base / "by-case"
    pkg = root / "src" / "blend"
    pkg.mkdir(parents=True)
    (pkg / "join.py").write_text(
        '"""Blend the instruction half of a tree with the code that acts on it.\n\n'
        f'The design is recorded at {RECORDS.title()}/blend-slice.md.\n"""\n\n\n'
        "def join(anchor):\n    return anchor\n")
    return root


def coroutine(base: Path) -> Path:
    """A coroutine's docstring citing the design, under an innocent module docstring.

    ``ast.AsyncFunctionDef`` is not an ``ast.FunctionDef``: it is a node of its own, so the plain function fixture
    does not stand for it, and a walk that read only ``FunctionDef`` would pass every other fixture here while
    seeing nothing of this module.
    """
    root = base / "coroutine"
    pkg = root / "src" / "blend"
    pkg.mkdir(parents=True)
    (pkg / "join.py").write_text(
        '"""Blend the instruction half of a tree with the code that acts on it.\n"""\n\n\n'
        "async def join(anchor):\n"
        f'    """Join an anchor as {RECORDS}/blend-slice.md sets out, once the row is read."""\n'
        "    return anchor\n")
    return root


def code_line(base: Path) -> Path:
    """The token in code and never in prose: a constant and a call, in a module with no docstring.

    This is the false positive a string scan cannot avoid, and it is why the ast read is the gate: a module
    may name the path to say something *about* it -- that it is absent -- without citing a design.
    """
    root = base / "code-line"
    pkg = root / "src" / "guard"
    pkg.mkdir(parents=True)
    (pkg / "absent.py").write_text(
        "from pathlib import Path\n\n"
        f'RECORDS = "{RECORDS}"\n\n\n'
        "def absent(root: Path) -> bool:\n"
        "    # the records tree is not part of a checkout: assert its absence, do not cite a design\n"
        "    return not (root / RECORDS).exists()\n\n\n"
        "def coordination(root: Path) -> Path:\n"
        f'    return root / "{RECORDS}" / "coordination"\n')
    page = root / "docs"
    page.mkdir(parents=True)
    (page / "absence.md").write_text(
        "# Absence\n\nThe state a checkout must not carry is asserted where it is tested, not cited here.\n")
    return root


def absence_assertion(base: Path) -> Path:
    """An absence assertion outside prose: a CI step and a test that say the private directory is gone.

    It is out of scope because the gate never reads the file, not because a line of it is allow-listed.
    """
    root = base / "absence"
    workflow = root / ".github" / "workflows"
    workflow.mkdir(parents=True)
    (workflow / "ci.yml").write_text(
        "      - name: Coordination state stays out\n"
        "        run: |\n"
        f"          test ! -e {RECORDS}/coordination\n")
    tests = root / "tests"
    tests.mkdir(parents=True)
    (tests / "test_ci_workflow.py").write_text(
        "from pathlib import Path\n\n\n"
        "def test_coordination_stays_out():\n"
        '    """A step that asserts a directory is absent is not prose that cites it."""\n'
        '    text = (Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml").read_text()\n'
        f'    assert "test ! -e {RECORDS}/coordination" in text\n')
    page = root / "docs"
    page.mkdir(parents=True)
    (page / "state.md").write_text(
        "# State\n\nCoordination state is not published from a checkout; a workflow step asserts it is absent.\n")
    return root


FIXTURES: dict[str, Callable[[Path], Path]] = {
    "cited": cited,
    "by-title": by_title,
    "by-case": by_case,
    "coroutine": coroutine,
    "code-line": code_line,
    "absence": absence_assertion,
}


# ------------------------------------------------------------------------------------------------- the cases

def test_a_docstring_that_names_the_private_path_fails_the_gate(tmp_path):
    """The case the scan refused at push time: a blend module's docstring citing a private design.

    One hit per file, and the module, class and function docstrings are each read: a gate that read only the
    module docstring would miss the class and function modules, whose own module docstring is innocent.
    """
    hits = scan(FIXTURES["cited"](tmp_path))
    assert [hit.split(":")[0] for hit in hits] == [
        "src/blend/class_doc.py", "src/blend/function_doc.py", "src/blend/module_doc.py"], hits
    assert [hit.rpartition(": ")[2] for hit in hits] == [RECORDS] * 3, hits


def test_a_docstring_that_cites_the_design_by_title_passes(tmp_path):
    """The same design, cited as a reader can follow it: a title and a section, no path into it."""
    tree = FIXTURES["by-title"](tmp_path)
    assert prose_files(tree), "the fixture publishes no file the gate reads"
    assert scan(tree) == []


def test_a_citation_in_other_capitals_is_the_same_citation(tmp_path):
    """The match is case-insensitive, the way the push's scan compiles its deny tokens: a spelling that only
    changes capitals is refused, not waved through as a different name."""
    tree = FIXTURES["by-case"](tmp_path)
    assert RECORDS.title() != RECORDS, "the fixture no longer changes the token's capitals"
    assert citations(prose_of(tree / "src" / "blend" / "join.py"), "join.py"), \
        "the fixture's docstring stopped naming the token at all"
    assert [hit.split(":")[0] for hit in scan(tree)] == ["src/blend/join.py"], scan(tree)


def test_a_coroutine_docstring_is_read_like_a_function_docstring(tmp_path):
    """A coroutine's docstring is a node of its own in ``ast``, and the gate reads it: an async function that
    cites a private design fails the gate exactly as a plain function does."""
    tree = FIXTURES["coroutine"](tmp_path)
    module = tree / "src" / "blend" / "join.py"
    assert [text.strip() for _, text in docstrings(module.read_text())] and \
        any("async def" in line for line in module.read_text().splitlines()), \
        "the fixture is no longer a coroutine with docstrings"
    assert [hit.split(":")[0] for hit in scan(tree)] == ["src/blend/join.py"], scan(tree)


def test_a_code_line_that_names_the_path_is_not_prose(tmp_path):
    """A constant and a call, with a comment beside them: named in code, cited in no docstring. The file has
    no docstring at all, so an ast read sees nothing and a grep sees two of its lines."""
    tree = FIXTURES["code-line"](tmp_path)
    module = tree / "src" / "guard" / "absent.py"
    assert module.read_text().count(RECORDS) == 2, "the fixture no longer names the path in code"
    assert docstrings(module.read_text()) == []
    assert len(prose_files(tree)) == 2, "the fixture must hold a page too, or the scan proves nothing"
    assert scan(tree) == []


def test_an_absence_assertion_outside_prose_is_out_of_scope(tmp_path):
    """The CI step and the test that assert the private directory is absent: read by nothing here, and no
    allow entry needed for either."""
    tree = FIXTURES["absence"](tmp_path)
    assert scan(tree) == []
    assert len(prose_files(tree)) == 1, "the fixture must hold a page, or the scan proves nothing"


# ---------------------------------------------------------------------------------------- the replay (Rule 12)

def _trap(*parts: str) -> str:
    """A line of this file, spelled from parts.

    A needle written out in full would appear twice -- once in the line it disables and once in ``MUTATIONS``
    -- and the replay would then replace the table entry instead of the line, proving nothing about the gate.
    """
    return "".join(parts)


#: Rule 12's replay: the line that decides a case, the same line with the gate's work dropped, the fixture it
#: decides, and whether the gate as it stands reads that fixture as clean (``True``) or as a citation
#: (``False``). Each row shows both halves: the fixture's verdict under the shipped gate, and the same verdict
#: flipped once that one line is gone. A row naming a token list or a match reads every case differently, so it
#: breaks more than the test it names; the named case is the one the row was built for, and it is the one the
#: break-verification names.
MUTATIONS = {
    "ast-read-replaced-by-grep": (
        _trap("    if path.suffix == ", '".py":'),
        "    if False:      # mutation: every file is grepped line by line, .py included",
        "code-line",
        True,
    ),
    "file-set-widened-to-the-workflows": (
        _trap('PROSE_GLOBS = ("src/**/*.py", ', '"docs/**/*.md")'),
        'PROSE_GLOBS = ("src/**/*.py", "docs/**/*.md", ".github/**/*.yml")',
        "absence",
        True,
    ),
    "no-token-matched": (
        _trap("PRIVATE: tuple[str, ...] = tuple(", '"".join(parts) for parts in _PARTS.values())'),
        "PRIVATE = ()",
        "cited",
        False,
    ),
    "matched-case-sensitively": (
        _trap("re.compile(re.escape(token), ", "re.I)"),
        "re.compile(re.escape(token))",
        "by-case",
        False,
    ),
    "coroutine-node-not-read": (
        _trap("DOC_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ", "ast.AsyncFunctionDef)"),
        "DOC_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef)",
        "coroutine",
        False,
    ),
    "every-prose-line-reported": (
        _trap("            if pattern.search(", "text):"),
        "            if True:      # mutation: reported whether or not it names the path",
        "by-title",
        True,
    ),
}


def _mutant(needle: str, replacement: str) -> types.ModuleType:
    """This gate with one line disabled, importable enough to run its scans."""
    source = Path(__file__).read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType("no_private_paths_mutant")
    module.__file__ = str(Path(__file__).resolve())
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_flips_the_verdict_it_names(name, tmp_path):
    """The line is load-bearing: the shipped gate reads the fixture one way, and with that line gone it reads
    it the other way."""
    needle, replacement, case, clean_as_it_stands = MUTATIONS[name]
    tree = FIXTURES[case](tmp_path)
    assert (scan(tree) == []) is clean_as_it_stands, \
        f"{case} as the gate stands: {scan(tree)}"
    mutant = _mutant(needle, replacement)
    assert (mutant.scan(tree) == []) is not clean_as_it_stands, \
        f"{name}: with {needle!r} disabled, {case} is still read as it was, so the mutation is not the trap"


def test_every_fixture_has_a_replay():
    """A fixture no mutation touches is a case nobody watched fail."""
    replayed = {row[2] for row in MUTATIONS.values()}
    assert replayed == set(FIXTURES), f"fixtures with no replay: {sorted(set(FIXTURES) - replayed)}"
