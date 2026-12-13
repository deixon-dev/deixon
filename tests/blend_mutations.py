"""The break-verification rows for the blend slice, executable: one textual patch over one blend module, one
probe, one measured verdict each.

A claim that "mutating X fails test Y" carries the test name, the failing ``assert`` and the
``N failed, M passed`` summary, **and** a test that replays the mutation, so the table cannot rot back into
prose (rule 12; ``tests/test_blend_slices.py`` drives these rows over the same fixtures the named tests use).

How a row is measured (``measure``):

* the row's ``old`` text must occur **exactly once** in its module -- a patch that no longer matches is a
  failed row, not a skip, because the row's claim is about this build;
* the module's own source is imported fresh under a unique name **inside** ``deixon_engine.blend``, so its
  relative imports resolve to the same classes the real module uses;
* the probe first runs against the shipped module and must pass, so a probe that fails on a healthy build
  cannot stand in for a mutation;
* the patched source is imported the same way and the probe must raise an ``AssertionError`` -- the row's own
  named test, expressed as a probe, so the red is the assertion and not an import-time accident.

One row is worth naming. The **option-read filter** had no observable test when it was first measured: the
whole file passed under its mutation, so the row did not bite. The gate it protects -- a helper's local is not
the anchored option -- is now held by ``test_a_name_coincidence_is_not_a_read_of_the_option``, whose fixture
makes the mutation visible as an absence invented from a name coincidence.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

PACKAGE = "deixon_engine.blend"
FIXTURES = Path(__file__).parent / "fixtures" / "blend"
_SERIAL = itertools.count()


# ------------------------------------------------------------------------------------------------ the fixtures

def option_tree(base: Path) -> Path:
    """The fixture the option-read row is measured on: the class stores its options and never reads ``root``
    off them, and a helper in the same file takes a local of that name. The local is not the option, so the
    row is refused for want of a code path -- and without the filter it becomes an absence invented from a
    name coincidence."""
    root = base / "option-tree"
    (root / "lib").mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text('{"name": "t", "main": "index.js"}\n')
    (root / "index.js").write_text("module.exports = require('./lib/ledger');\n")
    (root / "lib" / "ledger.js").write_text(
        "class Ledger {\n"
        "  constructor(options) {\n"
        "    this.options = options;\n"
        "  }\n"
        "}\n"
        "function verifyPath(root) {\n"
        "  return check(root);\n"
        "}\n"
        "module.exports = Ledger;\n")
    (root / "AGENTS.md").write_text(
        "### Ledger(options)\n\n- `root` must be provided, or `Ledger` throws when constructed.\n")
    return root


def fixtures(base: Path) -> dict:
    """Every root the rows read, built once by the test that drives them."""
    return {"guarded": FIXTURES / "guarded", "unguarded": FIXTURES / "unguarded",
            "option_tree": option_tree(base)}


# ------------------------------------------------------------------------------------ the rows and their probes

def probe_a_guard_in_the_constructor(module, roots: dict) -> None:
    """test_a_guard_in_the_constructor_covers_the_option_every_method_reads: the option checked where the
    object is built is checked for the method that reads it."""
    from deixon_engine.blend.boundary import discover
    from deixon_engine.blend.code import reader_for
    boundary = discover(roots["guarded"])
    reading = module.read_subject("root", reader_for(boundary), "lib/ledger.js")
    assert reading.verdict == "ENFORCED" and reading.consumes and not reading.unguarded, reading.to_dict()


def probe_only_an_option_read_is_the_option(module, roots: dict) -> None:
    """test_a_name_coincidence_is_not_a_read_of_the_option: a helper's local is printed as not-an-option-read,
    and with no option read at all the row has no code path instead of an invented absence."""
    from deixon_engine.blend.boundary import discover
    from deixon_engine.blend.code import reader_for
    boundary = discover(roots["option_tree"])
    reading = module.read_subject("root", reader_for(boundary), "lib/ledger.js")
    assert reading.verdict == "NO-PATH" and not reading.consumes, reading.to_dict()
    assert [f"{s.file}:{s.line}" for s in reading.not_in_scope] == ["lib/ledger.js:7"], reading.to_dict()


def probe_a_failed_control_refuses_the_census(module, roots: dict) -> None:
    """test_a_control_that_cannot_find_its_guard_refuses_the_whole_census: a control that finds no guard refuses
    the census instead of clearing it, and says which repair admits a row again."""
    from deixon_engine.blend.boundary import discover
    from deixon_engine.blend.code import reader_for
    boundary = discover(roots["unguarded"])
    census = module.run_census(boundary, reader_for(boundary), control_root=roots["unguarded"])
    assert census.verdict == "REFUSED census-control-failed", census.verdict
    assert census.refusal.reason == "census-control-failed", census.refusal.to_dict()
    assert "fix the census's guard reading" in census.refusal.next_step, census.refusal.next_step
    assert "before any S6 row is admissible" in census.refusal.next_step, census.refusal.next_step


def probe_must_not_never_degrades(module, roots: dict) -> None:
    """test_the_strongest_wording_wins_and_must_not_never_degrades_into_must: the stronger wording is listed
    first, so ``must not`` is never read as ``must``."""
    assert module.modality_of("The writer must not run twice") == ("must not", 1.0), \
        module.modality_of("The writer must not run twice")
    assert module.modality_of("it must run") == ("must", 0.8), module.modality_of("it must run")
    assert module.modality_at("Always before the send")[0] == "always", module.modality_at("Always before the send")


def probe_the_model_control_holds(module, roots: dict) -> None:
    """test_the_model_cites_the_anchor_and_the_code_and_its_control_holds: the model is looked at only beside
    its control, and the control is the ENFORCED subjects of the same run -- with no control subject the run
    reports NOT-RUN, and the finding is never presented without it."""
    from deixon_engine.blend import model as real_model
    from deixon_engine.blend.report import instruction_slices
    saved = real_model.check
    real_model.check = module.check
    try:
        record = instruction_slices(roots["unguarded"], control_root=roots["guarded"], check_model=True)
    finally:
        real_model.check = saved
    model = record["model"]
    assert model["verdict"] == "COUNTEREXAMPLE" and model["witness"] == "SAT", model["verdict"]
    assert model["control"]["verdict"] == "HOLDS", model["control"]


@dataclass(frozen=True)
class Mutation:
    """One row of the table: a textual patch over one blend module, and the probe that must fail under it."""

    name: str
    leaf: str          # the module under the patch, ``deixon_engine.blend.<leaf>``
    old: str
    new: str
    test: str          # the named test the row breaks
    probe: Callable
    expect: tuple[str, ...] = ("AssertionError",)
    note: str = ""


CONSTRUCTOR_GUARD = "        at_construction = any(g.func in constructors for g in guards)\n"
OPTION_FILTER = ("            reading.not_in_scope.append(site)     # the name appears, but not as this entry's "
                 "option\n            continue\n")
CONTROL_PASSED = '        passed = control_counts["enforced"] >= 1 and control_counts["absent"] == 0\n'
MUST_NOT = '    (r"\\bmust not\\b", "must not", 1.0),\n    (r"\\bmust\\b", "must", 0.8),\n'
CONTROL_SUBJECTS = ("        enforced_only = {s for row in rows for s in [r.subject for r in row.readings if "
                    'r.verdict == "ENFORCED"]}\n')

MUTATIONS: list[Mutation] = [
    Mutation(
        name="constructor-guard-not-on-the-path",
        leaf="join",
        old=CONSTRUCTOR_GUARD,
        new="        at_construction = False   # mutation: a guard in the constructor covers nothing\n",
        test="test_a_guard_in_the_constructor_covers_the_option_every_method_reads",
        probe=probe_a_guard_in_the_constructor,
        note="an option checked once, when the object is built, is checked for the method that reads it",
    ),
    Mutation(
        name="option-read-filter-dropped",
        leaf="join",
        old=OPTION_FILTER,
        new=("            reading.not_in_scope.append(site)     # mutation: no continue, so any name counts\n"),
        test="test_a_name_coincidence_is_not_a_read_of_the_option",
        probe=probe_only_an_option_read_is_the_option,
        note="a helper's local is then read as the anchored option: an absence invented from a name",
    ),
    Mutation(
        name="census-control-always-passes",
        leaf="census",
        old=CONTROL_PASSED,
        new="        passed = True   # mutation: the control cannot find its guard and passes anyway\n",
        test="test_a_control_that_cannot_find_its_guard_refuses_the_whole_census",
        probe=probe_a_failed_control_refuses_the_census,
        note="the census is trusted where no guard was ever found, which is the falsifier it exists to be",
    ),
    Mutation(
        name="modality-must-before-must-not",
        leaf="anchors",
        old=MUST_NOT,
        new='    (r"\\bmust\\b", "must", 0.8),\n    (r"\\bmust not\\b", "must not", 1.0),\n',
        test="test_the_strongest_wording_wins_and_must_not_never_degrades_into_must",
        probe=probe_must_not_never_degrades,
        note="the lexicon's order is the rule: ``must not`` degrades into ``must`` and loses its severity",
    ),
    Mutation(
        name="model-control-never-run",
        leaf="model",
        old=CONTROL_SUBJECTS,
        new="        enforced_only = set()   # mutation: no control subject, so the control never runs\n",
        test="test_the_model_cites_the_anchor_and_the_code_and_its_control_holds",
        probe=probe_the_model_control_holds,
        note="a counterexample is presented without the control that says the encoding is not what fails",
    ),
]


# ------------------------------------------------------------------------------------------ measuring a row

def source_of(leaf: str) -> str:
    """The live source of the module the row patches."""
    return Path(importlib.import_module(f"{PACKAGE}.{leaf}").__file__).read_text(encoding="utf-8")


def load(leaf: str, source: str, workspace: Path):
    """Import ``source`` as ``deixon_engine.blend.<leaf>``'s sibling under a unique name, so its relative
    imports resolve exactly as the real module's do and nothing reloads the real one."""
    unique = f"{PACKAGE}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def _call(probe, module, roots) -> BaseException | None:
    try:
        probe(module, roots)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, roots: dict) -> Verdict:
    """One row, both directions: the probe must pass on the shipped source and fail on the patched one."""
    source = source_of(row.leaf)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.leaf}.py's source {matches} times, not once")

    healthy = importlib.import_module(f"{PACKAGE}.{row.leaf}")
    raised = _call(row.probe, healthy, roots)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(raised).__name__}: {raised}")

    mutant = load(row.leaf, source.replace(row.old, row.new), workspace)
    try:
        raised = _call(row.probe, mutant, roots)
    finally:
        unload(mutant)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if type(raised).__name__ not in row.expect:
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not "
                                   f"claim ({'/'.join(row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, roots: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, roots) for row in rows]


def render(verdicts, only_unmeasured: bool = False) -> str:
    """The table, rendered from the rows: the prose and the gate cannot part company."""
    out = []
    for number, verdict in enumerate(verdicts, start=1):
        if only_unmeasured and verdict.bit:
            continue
        row = verdict.row
        out.append(f"{number}. {row.name} -- "
                   f"{'bites' if verdict.bit else 'DOES NOT BITE'}: {verdict.detail or 'no detail'}")
        out.append(f"    {row.leaf}.py: {row.old.strip().splitlines()[0] if row.old.strip() else '(deleted)'}"
                   f" -> {row.new.strip().splitlines()[0] if row.new.strip() else '(deleted)'}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"
