"""An integer tool parameter refuses values of another JSON type instead of coercing them.

``tests/test_adversarial.py`` proves the engine's own refusals and a schema rejection for two
fields over a spawned server. This file covers the integer-typed parameters of the public MCP tools:
the argument schema advertises ``integer``, and the accessor that reads a call must refuse a float,
a boolean and a numeric string rather than coerce them into an int. The oracle is the documented
contract: ``lazy_check`` declares ``budget: int``, ``hunt_symptoms`` declares ``top: int``, and
every other integer-typed parameter below has the same contract in its signature and JSON schema.

The refused values are the classes pydantic's lax mode otherwise turns into an int: ``1e9`` (a
float), ``True`` (a bool, which Python treats as an int subclass), ``"3"`` (a numeric string),
``3.0`` (an integral float, which lax mode coerces while strict validation refuses it as a float
rather than an int), ``2.5`` and ``{}``. The documented int is still read, ``None`` is accepted
where the parameter is optional, and the one slot whose schema admits a string as well
(``set_scan_policy``'s ``screen_slices``) still reads a string as a string while refusing every
other wrong type on its integer branch. The JSON schema callers read still advertises ``integer``
(``StrictInt`` and ``int`` render the same schema).

``MUTATIONS`` at the bottom is the executable break-verification (fleet rule 12): one row reverts
``lazy_check``'s ``budget`` annotation to a lax ``int``, so the probe fails at the assertion that
``1e9`` (and the other malformed values) is refused. ``test_every_row_bites`` drives it over a
*copy* of the module, never the working tree.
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

#: The integer-typed parameters whose schema admits no string branch.
INT_PARAMS = (
    ("lazy_check", "budget", {"base_root": "{root}", "head_root": "{root}"}, True),
    ("hunt_symptoms", "top", {"root": "{root}", "store": "{root}/store.json"}, True),
    ("mine_history", "max_commits", {"root": "{root}"}, False),
    ("mine_history", "top_idioms", {"root": "{root}"}, True),
    ("golden_approve", "temporal_limit", {"repo": "{root}", "pkg": "p", "store": "{root}/golden.json"}, False),
    ("golden_approve", "structural_limit", {"repo": "{root}", "pkg": "p", "store": "{root}/golden.json"}, False),
    ("run_fresh_readers", "readers", {"root": "{root}", "model": "{root}/m.als",
                                      "requirements": "{root}/r.md"}, True),
    ("read_thread_source", "page", {"root": "{root}", "path": "thread.md"}, False),
    ("propose_slices", "limit", {"root": "{root}"}, False),
    ("set_scan_policy", "depth_max", {"root": "{root}"}, False),
    ("module_check", "apalache_length", {"root": "{root}", "bundle": "{root}", "module": "M", "cfg": "C"}, False),
    ("option_checklist", "limit", {"root": "{root}"}, True),
)

#: The one integer-typed slot whose schema also admits a string: ``set_scan_policy``'s
#: ``screen_slices`` is ``StrictInt | str | None`` and reads a string as a string by design.
#: The integer branch is still strict, so every non-string malformed value is refused.
INT_OR_STR_PARAMS = (
    ("set_scan_policy", "screen_slices", {"root": "{root}"}, False),
)

#: The malformed values a strict integer parameter must refuse.
REFUSED = (1e9, True, "3", 3.0, 2.5, {})

#: The malformed values the integer-branch-of-an-int-or-str parameter must refuse.
REFUSED_STR_BRANCH = tuple(value for value in REFUSED if value != "3")


def _tools(module):
    """The tool registry the (possibly mutated) server module builds, with no prerequisite checkers."""
    return module.build_server(prerequisite_problems=[])._tool_manager._tools


def _args(base: dict, root: str, **extra) -> dict:
    return {k: (v.replace("{root}", root) if isinstance(v, str) else v) for k, v in base.items()} | extra


def probe_a_float_a_bool_and_a_numeric_string_are_refused(module, roots) -> None:
    """``lazy_check(budget)`` must refuse 1e9, True, "3", 3.0, 2.5 and {}, and still read the
    documented int.

    The probe asserts at the refusal itself: a lax annotation accepts 1e9, True, "3" or 3.0 and
    the absence of ``ValidationError`` is the AssertionError this row measures.
    """
    validate = _tools(module)["lazy_check"].fn_metadata.validate_arguments
    root = str(roots["tree"])
    base = {"base_root": root, "head_root": root}
    assert validate({**base, "budget": 3})["budget"] == 3
    assert validate(base)["budget"] == 3
    for value in REFUSED:
        try:
            validate({**base, "budget": value})
        except ValidationError as exc:
            text = str(exc)
            assert "budget" in text and "integer" in text, f"refused for another reason: {text}"
        else:
            raise AssertionError(f"lazy_check.budget accepted {value!r} instead of refusing it")


def probe_every_integer_parameter_is_strict(module, roots) -> None:
    """Every integer-only parameter refuses the malformed classes and still reads an int."""
    tools = _tools(module)
    root = str(roots["tree"])
    for tool, field, base, required in INT_PARAMS:
        validate = tools[tool].fn_metadata.validate_arguments
        args = _args(base, root)
        assert validate({**args, field: 3})[field] == 3, f"{tool}.{field} refused the documented int"
        if not required:
            assert validate({**args, field: None})[field] is None, f"{tool}.{field} refused its documented None"
        for value in REFUSED:
            try:
                validate({**args, field: value})
            except ValidationError as exc:
                text = str(exc)
                assert field in text and "integer" in text, f"{tool}.{field} refused for another reason: {text}"
                continue
            raise AssertionError(f"{tool}.{field} accepted {value!r} instead of refusing it")


def probe_the_integer_branch_that_also_admits_a_string_is_strict(module, roots) -> None:
    """``screen_slices`` is int | str | None: a string is read as a string, every non-string
    malformed value is refused, and the documented int is still read."""
    tools = _tools(module)
    root = str(roots["tree"])
    for tool, field, base, _required in INT_OR_STR_PARAMS:
        validate = tools[tool].fn_metadata.validate_arguments
        args = _args(base, root)
        assert validate({**args, field: 3})[field] == 3, f"{tool}.{field} refused the documented int"
        assert validate({**args, field: "3"})[field] == "3", f"{tool}.{field} refused the documented string"
        assert validate({**args, field: None})[field] is None, f"{tool}.{field} refused its documented None"
        for value in REFUSED_STR_BRANCH:
            try:
                validate({**args, field: value})
            except ValidationError as exc:
                text = str(exc)
                assert field in text and "integer" in text, f"{tool}.{field} refused for another reason: {text}"
                continue
            raise AssertionError(f"{tool}.{field} accepted {value!r} instead of refusing it")


def test_a_float_a_bool_and_a_numeric_string_are_refused_for_an_int_parameter(tmp_path):
    """The named test: an int parameter refuses 1e9, True, "3", 3.0, 2.5 and {} rather than
    coercing them."""
    probe_a_float_a_bool_and_a_numeric_string_are_refused(
        importlib.import_module(MODULE_NAME), fixtures(tmp_path))


def test_every_integer_parameter_is_strict(tmp_path):
    """All integer-only tool parameters enforce the integer type, not pydantic's lax coercion."""
    probe_every_integer_parameter_is_strict(
        importlib.import_module(MODULE_NAME), fixtures(tmp_path))


def test_the_integer_branch_that_also_admits_a_string_is_strict(tmp_path):
    """The int | str | None slot refuses every non-string wrong type and reads strings by design."""
    probe_the_integer_branch_that_also_admits_a_string_is_strict(
        importlib.import_module(MODULE_NAME), fixtures(tmp_path))


def test_the_json_schema_still_advertises_integer():
    """The strict annotation does not change the schema callers read: integer, or integer | null."""
    tools = _tools(importlib.import_module(MODULE_NAME))
    for tool, field, _base, required in INT_PARAMS:
        prop = tools[tool].parameters["properties"][field]
        if required:
            assert prop.get("type") == "integer", f"{tool}.{field}: {prop}"
        else:
            assert {x.get("type") for x in prop.get("anyOf", [])} == {"integer", "null"}, \
                f"{tool}.{field}: {prop}"
    for tool, field, _base, _required in INT_OR_STR_PARAMS:
        prop = tools[tool].parameters["properties"][field]
        assert {x.get("type") for x in prop.get("anyOf", [])} == {"integer", "string", "null"}, \
            f"{tool}.{field}: {prop}"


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


#: ``lazy_check``'s budget loses its strict annotation: a float, bool or numeric string is read as
#: an int again, so the probe's assertion that the value is refused fails.
STRICT_BUDGET = "def lazy_check(base_root: str, head_root: str, budget: StrictInt = 3, proposal: str | None = None) -> dict:"
LAX_BUDGET = "def lazy_check(base_root: str, head_root: str, budget: int = 3, proposal: str | None = None) -> dict:"

MUTATIONS: list[Mutation] = [
    Mutation(
        name="int-parameter-coerced",
        module=MODULE_NAME,
        old=STRICT_BUDGET,
        new=LAX_BUDGET,
        test="test_a_float_a_bool_and_a_numeric_string_are_refused_for_an_int_parameter",
        probe=probe_a_float_a_bool_and_a_numeric_string_are_refused,
        note="lax pydantic reads 1e9, True and \"3\" as ints instead of refusing them",
    ),
]


def fixtures(tmp_path: Path) -> dict:
    """One existing root for the probes: the schema they read does not touch the tree."""
    root = tmp_path / "probe-tree"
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
    """The row restores lax int validation and its probe fails; the table above is this test's output."""
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures(tmp_path))
    assert [verdict.row.name for verdict in verdicts] == ["int-parameter-coerced"]
    assert all(verdict.bit for verdict in verdicts), render(verdicts, only_unmeasured=True)
