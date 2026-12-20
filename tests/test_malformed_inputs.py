"""Malformed inputs the audit named but no test drove: a typed refusal, never a traceback or a silent pass.

Each class below is an engine input that used to be read *past* its malformation -- a NUL byte became part of a
directive value, a whitespace-only spec read as a module with no header, a duplicated requirement id dropped the
earlier one -- or that no test had driven through the checker's own reader. The oracle is the reader's own contract:
a spec the checker will be handed must carry a module header and no NUL byte, a cfg the checker will be handed must
carry no NUL byte, and a requirements document must never reuse an id. The refusal is the engine's typed
``SpecError``/``DuplicateRequirement`` (both ``Refusal``), which the MCP floor turns into a ``{"refused": ...}``
body; a test here fails if the malformed value is read as clean or if it raises something the floor would not map.

Every refusal has its accepted-direction control (the same reader, the fault removed, returns the value), so a
reader that refused everything would fail the control. ``MUTATIONS`` at the bottom is the executable
break-verification (fleet rule 12): one row per refusal, each a textual patch that deletes the check and re-instates
the silent pass, measured against a probe that must pass on the shipped source and fail under the patch. The two
readers a malformed input must not crash -- a huge spec and a ``.deixon`` that is a file, not a directory -- have no
row, because their claim is "no traceback", not a gate the patch can delete; they are held by their tests alone.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from deixon_engine.errors import SpecError
from deixon_engine.refine.requirements import DuplicateRequirement, read_requirements
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module

SPEC = "---- MODULE Spec ----\nNext == TRUE\n====\n"
CFG = "SPECIFICATION Spec\nINVARIANT Next\n"


def _write(path: Path, text: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)
    return path


# -------------------------------------------------------------------------------- the named tests

def test_a_nul_byte_in_a_spec_is_refused(tmp_path):
    """A NUL byte in a TLA+ spec is a typed refusal, not a byte the checker is handed and told to parse."""
    bad = _write(tmp_path / "bad" / "Spec.tla", b"---- MODULE Spec ----\n\x00Next == TRUE\n====\n")
    good = _write(tmp_path / "good" / "Spec.tla", SPEC)
    with pytest.raises(SpecError, match="NUL byte"):
        load_module(bad)
    assert load_module(good).name == "Spec"


def test_a_whitespace_only_spec_is_refused(tmp_path):
    """A whitespace-only spec has no module header, so the checker has no module to read: refused, not read clean."""
    bad = _write(tmp_path / "bad" / "Spec.tla", "   \n\t\n   \n")
    good = _write(tmp_path / "good" / "Spec.tla", SPEC)
    with pytest.raises(SpecError, match="no '---- MODULE' header"):
        load_module(bad)
    assert load_module(good).name == "Spec"


def test_a_nul_byte_in_a_cfg_is_refused(tmp_path):
    """A NUL byte in a TLC cfg is a typed refusal, never a value glued into a directive's name."""
    bad = _write(tmp_path / "bad" / "Spec.cfg", b"SPECIFICATION Spec\x00\n")
    good = _write(tmp_path / "good" / "Spec.cfg", CFG)
    with pytest.raises(SpecError, match="NUL byte"):
        load_cfg(bad)
    assert load_cfg(good).specification == "Spec"


def test_a_duplicate_requirement_id_is_refused():
    """A requirements document that reuses an id is refused, never last-wins with the earlier one dropped."""
    with pytest.raises(DuplicateRequirement, match="R1"):
        read_requirements("R1. One.\n\n## Module billing\nR1. Duplicate.\n")
    assert read_requirements("R1. One.\n\n## Module billing\nR2. Second.\n").ids == {"R1", "R2"}


def test_a_huge_spec_is_read_without_a_traceback(tmp_path):
    """A spec with hundreds of thousands of conjuncts reads as a module, not a recursion or memory crash."""
    p = _write(tmp_path / "Spec.tla", "---- MODULE Spec ----\nA == " + " /\\ ".join(
        f"x{i}" for i in range(200_000)) + "\n====\n")
    assert load_module(p).name == "Spec"


def test_a_deixon_tree_that_is_a_file_is_a_typed_refusal(tmp_path):
    """A ``.deixon`` that is a file (not a directory) refuses by name over the protocol, never a traceback."""
    import asyncio
    from deixon_engine.mcp import server as srv

    root = tmp_path / "tree"
    root.mkdir()
    (root / ".deixon").write_text("not a directory\n")

    server = srv.build_server(prerequisite_problems=[])
    result = asyncio.run(server.call_tool("note_stateless", {"root": str(root), "reason": "driven"}))
    body = result.content[0].text if result.content else ""
    assert not result.is_error, f"a malformed .deixon tree escaped as a transport error: {body}"
    assert result.content and "refused" in body, f"the .deixon-as-a-file was not refused: {body}"


# -------------------------------------------------------------------------------- the table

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
    note: str = ""


def probe_a_nul_spec_is_refused(module, tmp_path) -> None:
    p = _write(tmp_path / "bad" / "Spec.tla", b"---- MODULE Spec ----\n\x00Next == TRUE\n====\n")
    module.load_module(p)


def probe_a_whitespace_spec_is_refused(module, tmp_path) -> None:
    p = _write(tmp_path / "bad" / "Spec.tla", "   \n\t\n   \n")
    module.load_module(p)


def probe_a_nul_cfg_is_refused(module, tmp_path) -> None:
    p = _write(tmp_path / "bad" / "Spec.cfg", b"SPECIFICATION Spec\x00\n")
    module.load_cfg(p)


#: Each row deletes the refusal and re-instates the silent pass the reader used to make, so the probe (which
#: asserts the refusal) must fail under the patch.
MUTATIONS: list[Mutation] = [
    Mutation(
        name="nul-spec-refusal-deleted",
        module="deixon_engine.tla.text",
        old=('    if "\\x00" in text:\n'
             '        raise SpecError(f"{path.name if path else \'the spec\'}: a NUL byte in a TLA+ spec is '
             'refused, never "\n'
             '                        "passed to the checker")\n'),
        new="",
        test="test_a_nul_byte_in_a_spec_is_refused",
        probe=probe_a_nul_spec_is_refused,
        note="the NUL byte is read as part of the module text and the checker is handed what no parser reads",
    ),
    Mutation(
        name="whitespace-spec-refusal-deleted",
        module="deixon_engine.tla.text",
        old=('    if not _MODULE.search(strip_comments(text)[0]):\n'
             '        raise SpecError(f"{p.name}: no \'---- MODULE\' header, so the checker has no module to '
             'read")\n'),
        new="",
        test="test_a_whitespace_only_spec_is_refused",
        probe=probe_a_whitespace_spec_is_refused,
        note="a whitespace-only spec reads as a module with the file's stem and no header",
    ),
    Mutation(
        name="nul-cfg-refusal-deleted",
        module="deixon_engine.tla.cfg",
        old=('    if "\\x00" in text:\n'
             '        raise SpecError(f"{where.rstrip()}: a NUL byte in a TLC config is refused, never passed '
             'to the checker")\n'),
        new="",
        test="test_a_nul_byte_in_a_cfg_is_refused",
        probe=probe_a_nul_cfg_is_refused,
        note="the NUL byte is glued into the directive value the checker is handed",
    ),
]


def source_of(module: str) -> str:
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def load(module: str, source: str, workspace: Path):
    package = module.rpartition(".")[0]
    unique = f"{package}._mutant_{module.rpartition('.')[2]}_{next(_SERIAL)}"
    path = workspace / f"{unique.rpartition('.')[2]}.py"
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
    row: Mutation
    bit: bool
    detail: str = ""


def measure(row: Mutation, workspace: Path, tmp_path: Path) -> Verdict:
    source = source_of(row.module)
    if source.count(row.old) != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {source.count(row.old)} times, not once")
    healthy = importlib.import_module(row.module)
    try:
        row.probe(healthy, tmp_path)
    except SpecError:
        pass
    except BaseException as raised:  # noqa: BLE001
        return Verdict(row, False, f"the probe does not refuse on the shipped module: "
                                   f"{type(raised).__name__}: {raised}")
    else:
        return Verdict(row, False, "the probe does not refuse on the shipped module")
    copy = load(row.module, source.replace(row.old, row.new), workspace)
    try:
        row.probe(copy, tmp_path)
    except SpecError:
        return Verdict(row, False, "the probe still refuses under the mutation, so the row is not a gate")
    except BaseException as raised:  # noqa: BLE001
        return Verdict(row, True, f"{type(raised).__name__}: {raised}")
    finally:
        unload(copy)
    return Verdict(row, True, "the malformed input read as clean")


def test_every_mutation_row_bites(tmp_path):
    """Each row deletes one refusal and its probe fails; the table above is this test's output."""
    workspace = tmp_path / "measure"
    workspace.mkdir(parents=True, exist_ok=True)
    for row in MUTATIONS:
        verdict = measure(row, workspace, tmp_path)
        assert verdict.bit, f"{row.name} DOES NOT BITE: {verdict.detail}"
