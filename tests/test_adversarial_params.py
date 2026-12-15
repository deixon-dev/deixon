"""A malformed value for a structured tool parameter, one case per structured type.

``tests/test_adversarial.py`` proves the engine's *hand-written* refusals and the schema's answer
over a spawned server for two fields. This file is the missing half the audit names under C10.1:
a public MCP tool with a **dict**, **list** or **int** parameter, fed a value of the wrong type,
must be refused by the tool's own argument schema — the accessor that reads the parameter — with
the field and the documented type named, and must never be coerced into the type the caller was
told to send.

The three parameters below are one of each structured kind, and the malformed value is one the
schema's own ``pydantic`` model refuses rather than coerces (a number where a dict is documented,
``True`` where a list is documented, ``{}`` where an int is documented). The oracle is the tool's
documented contract: ``report_finding`` documents ``unit`` as "({path, function} or {req})",
``collect_issue_bundle`` documents ``spec_paths`` as a list of paths, and ``lazy_check``'s
signature declares ``budget: StrictInt``. Each probe states that contract in words, then asserts the
accessor refuses a value outside it *and* still reads the documented value — a schema that
refused every value would pass the refusal half and fail the accepted half, so both directions are
measured.

``MUTATIONS`` at the bottom is the executable break-verification (fleet rule 12): one row per
structured type, each a textual patch that deletes the type declaration from the tool's signature
so the accessor stops refusing and the malformed value is coerced through, measured against a
probe that must pass on the shipped source and fail under the patch. ``test_every_row_bites``
drives them, over a *copy* of the module, never the working tree.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

MODULE_NAME = "deixon_engine.mcp.server"

#: The root the probes name: the argument schema they read never touches the tree, so one existing
#: directory is enough for all three.
ROOT = "probe-tree"


def _tools(module):
    """The tool registry the (possibly mutated) server module builds, with no prerequisite checkers."""
    return module.build_server(prerequisite_problems=[])._tool_manager._tools


# --------------------------------------------------------------------------------------- the probes

def probe_a_number_where_a_dict_unit_is_documented_is_refused(module, roots) -> None:
    """``report_finding`` documents ``unit`` as "({path, function} or {req})": a number is neither,
    and the accessor refuses it by name. The documented dict is the other direction."""
    validate = _tools(module)["report_finding"].fn_metadata.validate_arguments
    root = str(roots["tree"])
    validate({"root": root, "mode": "code", "unit": {"path": "shop.py", "function": "withdraw"},
              "basis": "read"})
    try:
        validate({"root": root, "mode": "code", "unit": 1e9, "basis": "read"})
    except ValidationError as exc:
        text = str(exc)
        assert "unit" in text and "dictionary" in text, f"refused for another reason: {text}"
        return
    raise AssertionError("a number was accepted where report_finding documents a dict unit")


def probe_true_where_a_list_of_paths_is_documented_is_refused(module, roots) -> None:
    """``collect_issue_bundle`` documents ``spec_paths`` as a list of spec paths: ``True`` is not a
    list, and the accessor refuses it by name. The documented list is the other direction."""
    validate = _tools(module)["collect_issue_bundle"].fn_metadata.validate_arguments
    root = str(roots["tree"])
    validate({"root": root, "tool": "tla_check", "error": "a failure", "spec_paths": ["Vault.tla"]})
    try:
        validate({"root": root, "tool": "tla_check", "error": "a failure", "spec_paths": True})
    except ValidationError as exc:
        text = str(exc)
        assert "spec_paths" in text and "list" in text, f"refused for another reason: {text}"
        return
    raise AssertionError("True was accepted where collect_issue_bundle documents a list of paths")


def probe_a_dict_where_an_int_budget_is_documented_is_refused(module, roots) -> None:
    """``lazy_check`` declares ``budget: StrictInt`` ("the first ``budget`` unscreened ones"): a dict
    is not a count of anything, and the accessor refuses it by name. The documented int is the other
    direction."""
    validate = _tools(module)["lazy_check"].fn_metadata.validate_arguments
    root = str(roots["tree"])
    validate({"base_root": root, "head_root": root, "budget": 3})
    try:
        validate({"base_root": root, "head_root": root, "budget": {}})
    except ValidationError as exc:
        text = str(exc)
        assert "budget" in text and "integer" in text, f"refused for another reason: {text}"
        return
    raise AssertionError("a dict was accepted where lazy_check documents an int budget")


# -------------------------------------------------------------------------------------- the named tests


def test_a_number_where_a_dict_unit_is_documented_is_refused(tmp_path):
    """``report_finding`` documents ``unit`` as "({path, function} or {req})": a number is not one,
    and the accessor refuses it by name — while the documented dict is still read."""
    probe_a_number_where_a_dict_unit_is_documented_is_refused(importlib.import_module(MODULE_NAME),
                                                              fixtures(tmp_path))


def test_true_where_a_list_of_paths_is_documented_is_refused(tmp_path):
    """``collect_issue_bundle`` documents ``spec_paths`` as a list of paths: ``True`` is not one,
    and the accessor refuses it by name — while the documented list is still read."""
    probe_true_where_a_list_of_paths_is_documented_is_refused(importlib.import_module(MODULE_NAME),
                                                              fixtures(tmp_path))


def test_a_dict_where_an_int_budget_is_documented_is_refused(tmp_path):
    """``lazy_check`` declares ``budget: StrictInt``: a dict is not a count of anything, and the
    accessor refuses it by name — while the documented int is still read."""
    probe_a_dict_where_an_int_budget_is_documented_is_refused(importlib.import_module(MODULE_NAME),
                                                              fixtures(tmp_path))


# -------------------------------------------------------------------------------------- the table

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Mutation:
    """One row: a textual patch over one module, and the probe that must fail under it."""

    name: str
    module: str        # the module under the patch, by dotted path
    old: str
    new: str
    test: str          # the named test the row breaks
    probe: Callable
    expect: tuple[str, ...] = ("AssertionError",)
    note: str = ""


#: ``report_finding``'s ``unit`` loses its ``dict`` type: the schema stops refusing and the number
#: the probe sends is read as a unit, so the refusal the probe asserts never happens.
DICT_UNIT = "unit: dict | None = None"

#: ``collect_issue_bundle``'s ``spec_paths`` loses its ``list[str]`` type: ``True`` is read as a list.
LIST_PATHS = "spec_paths: list[str] | None = None"

#: ``lazy_check``'s ``budget`` loses its strict int type: a dict is read as a count.
INT_BUDGET = "budget: StrictInt = 3"

MUTATIONS: list[Mutation] = [
    Mutation(
        name="dict-parameter-coerced",
        module=MODULE_NAME,
        old=DICT_UNIT,
        new="unit = None   # mutation: a number is read as a unit\n",
        test="test_a_number_where_a_dict_unit_is_documented_is_refused",
        probe=probe_a_number_where_a_dict_unit_is_documented_is_refused,
        note="the one place a caller is told unit is a dict stops saying so, and a number is read",
    ),
    Mutation(
        name="list-parameter-coerced",
        module=MODULE_NAME,
        old=LIST_PATHS,
        new="spec_paths = None   # mutation: True is read as a list of paths\n",
        test="test_true_where_a_list_of_paths_is_documented_is_refused",
        probe=probe_true_where_a_list_of_paths_is_documented_is_refused,
        note="the one place a caller is told spec_paths is a list stops saying so, and a bool is read",
    ),
    Mutation(
        name="int-parameter-coerced-to-a-name",
        module=MODULE_NAME,
        old=INT_BUDGET,
        new="budget = 3   # mutation: a dict is read as a budget\n",
        test="test_a_dict_where_an_int_budget_is_documented_is_refused",
        probe=probe_a_dict_where_an_int_budget_is_documented_is_refused,
        note="the one place a caller is told budget is an int stops saying so, and a dict is read as a count",
    ),
]


def fixtures(tmp_path: Path) -> dict:
    """One existing root for the probes: the schema they read does not touch the tree."""
    root = tmp_path / ROOT
    root.mkdir(parents=True, exist_ok=True)
    return {"tree": root}


# ----------------------------------------------------------------------------------- the replay driver

def source_of(module: str) -> str:
    """The live source of the module a row patches."""
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def load(module: str, source: str, workspace: Path):
    """Import ``source`` as a sibling of ``module`` under a unique name, from a copy in ``workspace``."""
    package = module.rpartition(".")[0]
    unique = f"{package}._mutant_{module.rpartition('.')[2]}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    copy = importlib.util.module_from_spec(spec)
    sys.modules[unique] = copy
    try:
        spec.loader.exec_module(copy)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return copy


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def _raised(probe, module, roots) -> BaseException | None:
    try:
        probe(module, roots)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, roots: dict) -> Verdict:
    """One row, both directions: the probe passes on the shipped source and fails on the patched copy."""
    source = source_of(row.module)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {matches} times, not once")
    healthy = importlib.import_module(row.module)
    raised = _raised(row.probe, healthy, roots)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the shipped module: "
                                   f"{type(raised).__name__}: {raised}")
    copy = load(row.module, source.replace(row.old, row.new), workspace)
    try:
        raised = _raised(row.probe, copy, roots)
    finally:
        unload(copy)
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
        out.append(f"{number}. {row.name} -- {'bites' if verdict.bit else 'DOES NOT BITE'}: "
                   f"{verdict.detail or 'no detail'}")
        out.append(f"    {row.module}: {row.old.strip().splitlines()[0]} -> "
                   f"{row.new.strip().splitlines()[0]}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"


def test_every_row_names_a_test_this_file_defines():
    """The table and the named tests cannot part company: each row names the test it breaks."""
    missing = sorted({row.test for row in MUTATIONS}
                     - {name for name, obj in globals().items() if callable(obj)})
    assert missing == [], f"a row names a test this file does not define: {missing}"


def test_every_row_bites(tmp_path):
    """Each row deletes one structured parameter's type declaration and its probe fails; the table
    above is this test's output."""
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures(tmp_path))
    assert [verdict.row.name for verdict in verdicts] == [
        "dict-parameter-coerced", "list-parameter-coerced", "int-parameter-coerced-to-a-name"]
    assert all(verdict.bit for verdict in verdicts), render(verdicts, only_unmeasured=True)
