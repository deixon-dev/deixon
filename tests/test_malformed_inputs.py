"""Malformed inputs whose only acceptable answer is a typed refusal, never a traceback or a silent pass.

Two batches drive every malformed class through the engine's readers. The first batch — NUL bytes in a
TLA+ spec or cfg, a headerless (whitespace-only) spec, and a duplicate requirement id — refuses at the
readers below. Three further classes remain after it:

1. **Crafted ``.deixon`` tree shapes.** A ``.deixon`` that is a file or a dangling symlink, a state file that
   is a directory, JSON that is malformed, oversized or not the record its reader expects, and a question-log
   entry of the wrong type all used to read as "no state" (or crash as a bare ``OSError``/``KeyError``) — and a
   gate downstream reads that absence as an answer. Each is refused by name over the public readers
   (``note_stateless``, ``begin_run``'s first reads, ``open_questions``), with its accepted-direction control.
2. **A huge file through the backend.** The checker subprocess is bounded by ``checker/process.run``'s timeout,
   but the pure-Python readers and lints that run before it are not; a 200k-conjunct spec would grind the caller
   in the lint phase before any timeout applied. ``check_tla``/``check_alloy`` now refuse a spec or cfg over a
   size bound before any reader runs.
3. **Duplicate ids at spec/cfg level.** A TLA+ operator/property/invariant defined twice, a property or
   invariant declared twice in a cfg, a duplicate ``@req`` tag on one element, and an Alloy sig/assert/pred/fun
   declared twice all used to read by last-wins. Each is refused, mirroring ``DuplicateRequirement``.

``MUTATIONS`` at the bottom is the executable break-verification (fleet rule 12): one row per new refusal,
each a textual patch that deletes the check and re-instates the silent pass, measured against a probe that must
pass on the shipped source and fail under the patch. A row whose probe refuses nothing on the shipped source,
or whose probe still refuses under the patch, fails the replay.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from deixon_engine.errors import LintRejected, Refusal, SpecError, StateTreeRefused
from deixon_engine.gates import MAX_SPEC_BYTES
from deixon_engine.refine.begin import _refuse_non_file, _state_json, note_stateless, read_entry, stateless
from deixon_engine.refine.questions import QuestionLog, QuestionRefused
from deixon_engine.refine.requirements import DuplicateRequirement, read_requirements
from deixon_engine.tla.cfg import load_cfg, read_cfg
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


def _state(path: Path, name: str, text: str) -> Path:
    (path / ".deixon").mkdir(parents=True, exist_ok=True)
    return _write(path / ".deixon" / name, text)


# -------------------------------------------------------------------------------- first batch: NUL bytes, headerless specs, duplicate requirement ids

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


# -------------------------------------------------------------------------------- gap 1: .deixon tree shapes

def test_note_stateless_refuses_a_deixon_tree_that_is_a_file(tmp_path):
    """A ``.deixon`` that is a file refuses by name over the protocol, never a transport error."""
    import asyncio
    from deixon_engine.mcp import server as srv

    root = tmp_path / "tree"
    root.mkdir()
    (root / ".deixon").write_text("not a directory\n")
    server = srv.build_server(prerequisite_problems=[])
    result = asyncio.run(server.call_tool("note_stateless", {"root": str(root), "reason": "driven"}))
    assert not result.is_error, f"a malformed .deixon escaped as a transport error: {result}"
    assert result.content and "refused" in result.content[0].text, result.content


def test_a_dangling_deixon_symlink_is_refused(tmp_path):
    """A dangling ``.deixon`` symlink refuses by name; a symlink to a real directory is the portable control."""
    root = tmp_path / "dangling"
    root.mkdir()
    (root / ".deixon").symlink_to(root / "nowhere")
    with pytest.raises(StateTreeRefused, match="not a directory"):
        stateless(root)
    with pytest.raises(StateTreeRefused, match="not a directory"):
        note_stateless(root, "driven")

    shared = tmp_path / "shared"
    shared.mkdir()
    real = tmp_path / "real"
    real.mkdir()
    (real / ".deixon").symlink_to(shared, target_is_directory=True)
    note_stateless(real, "the symlink to a directory is the portable way to share state")
    assert stateless(real)["reason"] == "the symlink to a directory is the portable way to share state"


def test_a_stateless_file_that_is_a_directory_is_refused(tmp_path):
    """``.deixon/stateless.json`` that is a directory refuses on read and on write, never read as no bypass."""
    root = tmp_path / "dir"
    (root / ".deixon" / "stateless.json").mkdir(parents=True)
    with pytest.raises(StateTreeRefused):
        stateless(root)
    with pytest.raises(StateTreeRefused):
        note_stateless(root, "driven")


def test_a_malformed_stateless_record_is_refused(tmp_path):
    root = tmp_path / "mal"
    _state(root, "stateless.json", "{not json")
    with pytest.raises(StateTreeRefused, match="not JSON"):
        stateless(root)


def test_a_wrong_type_stateless_record_is_refused(tmp_path):
    root = tmp_path / "wrong"
    _state(root, "stateless.json", "[1, 2]")
    with pytest.raises(StateTreeRefused, match="not a stateless record"):
        stateless(root)


def test_an_oversized_stateless_record_is_refused(tmp_path):
    root = tmp_path / "oversized"
    _state(root, "stateless.json", json.dumps({"reason": "x" * 6000}))
    with pytest.raises(StateTreeRefused, match="over its"):
        stateless(root)


def test_a_well_formed_stateless_record_is_read(tmp_path):
    """The accepted-direction control for the readers above: a well-formed bypass returns its record."""
    root = tmp_path / "ok"
    root.mkdir()
    note_stateless(root, "one-shot calls in a test")
    assert stateless(root)["reason"] == "one-shot calls in a test"


def test_a_question_log_entry_of_the_wrong_type_is_refused(tmp_path):
    root = tmp_path / "wrong-entry"
    _state(root, "questions.jsonl", "[1, 2]\n")
    with pytest.raises(QuestionRefused, match="not a question record"):
        QuestionLog(root).questions()


def test_a_question_log_that_is_a_directory_is_refused(tmp_path):
    root = tmp_path / "dir-entry"
    (root / ".deixon" / "questions.jsonl").mkdir(parents=True)
    with pytest.raises(QuestionRefused, match="not a file"):
        QuestionLog(root).questions()


def test_a_well_formed_question_log_is_read(tmp_path):
    """The control for the question-log readers: a real asked record opens as a question."""
    root = tmp_path / "ok-q"
    log = QuestionLog(root)
    q = log.ask("custom", "what does this do?", [], None, "", [])
    assert q.id in QuestionLog(root).questions()


# -------------------------------------------------------------------------------- gap 2: huge file through the backend

def test_a_huge_spec_is_refused_by_the_size_bound(tmp_path):
    """A 200k-conjunct spec (~2 MB) refuses before any reader or checker, by name and numbers."""
    p = _write(tmp_path / "Spec.tla", "---- MODULE Spec ----\nA == " + " /\\ ".join(
        f"x{i}" for i in range(200_000)) + "\n====\n")
    c = _write(tmp_path / "Spec.cfg", CFG)
    with pytest.raises(SpecError, match="over the .*-byte bound"):
        from deixon_engine.gates import check_tla
        check_tla(p, c, profile="none", neighbours={})


def test_a_small_spec_is_not_refused_by_the_size_bound(tmp_path):
    """The control: the bound refuses only oversized files; a normal spec passes the size gate."""
    p = _write(tmp_path / "Spec.tla", SPEC)
    c = _write(tmp_path / "Spec.cfg", CFG)
    from deixon_engine.gates import _refuse_oversized
    _refuse_oversized(p, c)  # no raise


# -------------------------------------------------------------------------------- gap 3: duplicate ids

DUP_TLA = "---- MODULE M ----\nTypeOK == TRUE\nTypeOK == FALSE\n====\n"
DUP_TLA_CFG = "INVARIANT TypeOK\n"


def test_a_duplicate_tla_definition_is_refused(tmp_path):
    """A property/invariant/operator defined twice refuses through check_tla's lints, never last-wins."""
    from deixon_engine.gates import check_tla
    m = _write(tmp_path / "M.tla", DUP_TLA)
    c = _write(tmp_path / "M.cfg", DUP_TLA_CFG)
    with pytest.raises(LintRejected) as e:
        check_tla(m, c, profile="none", neighbours={})
    assert "TLA-DUPLICATE-DEF" in {f.code for f in e.value.findings}


def test_distinct_tla_definitions_are_not_refused_as_duplicates(tmp_path):
    from deixon_engine.gates import check_tla
    m = _write(tmp_path / "M.tla", "---- MODULE M ----\nTypeOK == TRUE\nMutex == TRUE\n====\n")
    c = _write(tmp_path / "M.cfg", DUP_TLA_CFG)
    with pytest.raises(LintRejected) as e:
        check_tla(m, c, profile="none", neighbours={})
    assert "TLA-DUPLICATE-DEF" not in {f.code for f in e.value.findings}


def test_a_cfg_declaring_a_property_twice_is_refused():
    with pytest.raises(Refusal, match="listed more than once"):
        read_cfg("INVARIANT TypeOK\nINVARIANT TypeOK\n")


def test_a_cfg_declaring_each_property_once_is_read():
    conf = read_cfg("INVARIANT TypeOK\nPROPERTY Mutex\n")
    assert conf.invariants == ["TypeOK"] and conf.properties == ["Mutex"]


def test_a_duplicate_req_tag_is_refused(tmp_path):
    from deixon_engine.gates import check_tla
    m = _write(tmp_path / "M.tla", "---- MODULE M ----\n\\* @req R1 R1\nTypeOK == TRUE\n====\n")
    c = _write(tmp_path / "M.cfg", DUP_TLA_CFG)
    with pytest.raises(LintRejected) as e:
        check_tla(m, c, profile="none", neighbours={}, requirement_ids={"R1"})
    assert "TAG-REQ-DUPLICATE" in {f.code for f in e.value.findings}


def test_a_req_tag_listed_once_is_not_refused(tmp_path):
    from deixon_engine.gates import check_tla
    m = _write(tmp_path / "M.tla", "---- MODULE M ----\n\\* @req R1\nTypeOK == TRUE\n====\n")
    c = _write(tmp_path / "M.cfg", DUP_TLA_CFG)
    with pytest.raises(LintRejected) as e:
        check_tla(m, c, profile="none", neighbours={}, requirement_ids={"R1"})
    assert "TAG-REQ-DUPLICATE" not in {f.code for f in e.value.findings}


def test_a_duplicate_alloy_name_is_refused(tmp_path):
    from deixon_engine.gates import check_alloy
    m = _write(tmp_path / "M.als", "sig A {}\nsig A {}\nrun {} for 3\n")
    with pytest.raises(LintRejected) as e:
        check_alloy(m, profile="none", neighbours={})
    assert "ALS-DUPLICATE-NAME" in {f.code for f in e.value.findings}


def test_distinct_alloy_names_are_not_refused_as_duplicates(tmp_path):
    from deixon_engine.alloy.text import read_model
    from deixon_engine.lints.alloy import lint_duplicate_names
    m = read_model("sig A {}\nsig B {}\n")
    assert not lint_duplicate_names(m)


# -------------------------------------------------------------------------------- rule 12: the rows

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Row:
    name: str
    module: str
    old: str
    new: str
    test: str
    probe: Callable
    note: str = ""


def _source(module: str) -> str:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin, f"{module} has no source file to patch"
    return Path(spec.origin).read_text(encoding="utf-8")


def _load(module: str, source: str, workspace: Path):
    """``source`` imported as ``module`` under a unique name inside its own package."""
    package, _dot, leaf = module.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[unique] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return mod


def _unload(mod) -> None:
    sys.modules.pop(getattr(mod, "__name__", ""), None)


def _outcome(probe: Callable, mod, workspace: Path) -> BaseException | None:
    try:
        probe(mod, workspace)
    except BaseException as raised:  # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def _measure(row: Row, workspace: Path) -> tuple[bool, str]:
    source = _source(row.module)
    hits = source.count(row.old)
    if hits != 1:
        return False, f"the patch matches {row.module}'s source {hits} times, not once"

    healthy = importlib.import_module(row.module)
    got = _outcome(row.probe, healthy, workspace)
    if got is not None:
        return False, f"the probe does not refuse on the shipped source: {type(got).__name__}: {got}"

    mutant = _load(row.module, source.replace(row.old, row.new), workspace)
    try:
        patched = _outcome(row.probe, mutant, workspace)
    finally:
        _unload(mutant)
    if patched is None:
        return False, "the probe still refuses under the mutation, so the row is not a gate"
    return True, f"{type(patched).__name__} under the mutation"


# ---- gap 1 probes

def probe_stateless_malformed_refused(mod, workspace: Path) -> None:
    root = workspace / "mal"
    _state(root, "stateless.json", "{not json")
    with pytest.raises(StateTreeRefused, match="not JSON"):
        mod.stateless(root)


def probe_stateless_wrong_type_refused(mod, workspace: Path) -> None:
    root = workspace / "wrong"
    _state(root, "stateless.json", "[1, 2]")
    with pytest.raises(StateTreeRefused, match="not a stateless record"):
        mod.stateless(root)


def probe_state_dir_shape_refused(mod, workspace: Path) -> None:
    root = workspace / "tree"
    root.mkdir()
    (root / ".deixon").symlink_to(root / "nowhere")
    with pytest.raises(StateTreeRefused, match="not a directory"):
        mod.require_state_dir(root)


def probe_question_entry_refused(mod, workspace: Path) -> None:
    root = workspace / "wrong-entry"
    _state(root, "questions.jsonl", "[1, 2]\n")
    with pytest.raises(QuestionRefused, match="not a question record"):
        mod.QuestionLog(root).questions()


def probe_question_dir_refused(mod, workspace: Path) -> None:
    root = workspace / "dir-entry"
    (root / ".deixon" / "questions.jsonl").mkdir(parents=True)
    with pytest.raises(QuestionRefused, match="not a file"):
        mod.QuestionLog(root).questions()


# ---- gap 2 probe

def probe_oversized_refused(mod, workspace: Path) -> None:
    p = _write(workspace / "Spec.tla", "---- MODULE Spec ----\nA == " + " /\\ ".join(
        f"x{i}" for i in range(200_000)) + "\n====\n")
    c = _write(workspace / "Spec.cfg", CFG)
    with pytest.raises(SpecError, match="over the .*-byte bound"):
        mod._refuse_oversized(p, c)


# ---- gap 3 probes

def probe_dup_tla_def_refused(mod, workspace: Path) -> None:
    from deixon_engine.tla.text import read_module
    from deixon_engine.tla.cfg import read_cfg as _read_cfg
    m = read_module(DUP_TLA)
    assert mod.lint_duplicate_definitions(m, _read_cfg(DUP_TLA_CFG)), "no duplicate-definition finding"


def probe_dup_cfg_refused(mod, workspace: Path) -> None:
    with pytest.raises(Refusal, match="listed more than once"):
        mod.read_cfg("INVARIANT TypeOK\nINVARIANT TypeOK\n")


def probe_dup_req_tag_refused(mod, workspace: Path) -> None:
    from deixon_engine.tla.text import read_module
    from deixon_engine.tla.cfg import read_cfg as _read_cfg
    m = read_module("---- MODULE M ----\n\\* @req R1 R1\nTypeOK == TRUE\n====\n")
    codes = {f.code for f in mod.lint_static(m, _read_cfg(DUP_TLA_CFG), requirement_ids={"R1"})}
    assert "TAG-REQ-DUPLICATE" in codes, "no duplicate @req finding"


def probe_dup_alloy_name_refused(mod, workspace: Path) -> None:
    from deixon_engine.alloy.text import read_model
    m = read_model("sig A {}\nsig A {}\nrun {} for 3\n")
    codes = {f.code for f in mod.lint_static(m)}
    assert "ALS-DUPLICATE-NAME" in codes, "no duplicate-name finding"


# ---- first-batch probes

def probe_a_nul_spec_is_refused(mod, workspace: Path) -> None:
    p = _write(workspace / "bad" / "Spec.tla", b"---- MODULE Spec ----\n\x00Next == TRUE\n====\n")
    with pytest.raises(SpecError, match="NUL byte"):
        mod.load_module(p)


def probe_a_whitespace_spec_is_refused(mod, workspace: Path) -> None:
    p = _write(workspace / "bad" / "Spec.tla", "   \n\t\n   \n")
    with pytest.raises(SpecError, match="no '---- MODULE' header"):
        mod.load_module(p)


def probe_a_nul_cfg_is_refused(mod, workspace: Path) -> None:
    p = _write(workspace / "bad" / "Spec.cfg", b"SPECIFICATION Spec\x00\n")
    with pytest.raises(SpecError, match="NUL byte"):
        mod.load_cfg(p)


MUTATIONS: dict[str, Row] = {
    "stateless-malformed-read-as-no-state": Row(
        name="stateless-malformed-read-as-no-state",
        module="deixon_engine.refine.begin",
        old='''    try:
        return json.loads(text)
    except ValueError as exc:
        raise StateTreeRefused(f"{name} is not JSON ({exc}): {what}")
''',
        new='''    try:
        return json.loads(text)
    except ValueError:
        return None                                # the fail-open branch: malformed JSON reads as no state
''',
        test="test_a_malformed_stateless_record_is_refused",
        probe=probe_stateless_malformed_refused,
    ),
    "stateless-wrong-type-read-as-no-state": Row(
        name="stateless-wrong-type-read-as-no-state",
        module="deixon_engine.refine.begin",
        old='''    if not isinstance(rec, dict) or not rec.get("reason"):
        raise StateTreeRefused("stateless.json is not a stateless record (a JSON object with a reason); "
                               "repair or remove it, or record a real reason with note_stateless")
    return rec
''',
        new='''    return rec if isinstance(rec, dict) and rec.get("reason") else None    # the fail-open branch
''',
        test="test_a_wrong_type_stateless_record_is_refused",
        probe=probe_stateless_wrong_type_refused,
    ),
    "state-dir-shape-read-as-no-state": Row(
        name="state-dir-shape-read-as-no-state",
        module="deixon_engine.layout",
        old='''    sd = state_dir(base)
    if os.path.lexists(sd) and not sd.is_dir():
        raise StateTreeRefused(
            f"{sd.name} is not a directory here, so the engine cannot read or write the state "
            f"it records under it; repair or remove it")
    return sd
''',
        new='''    return state_dir(base)                     # the fail-open branch: a .deixon that is not a directory reads as none
''',
        test="test_a_dangling_deixon_symlink_is_refused",
        probe=probe_state_dir_shape_refused,
    ),
    "question-entry-wrong-type-skipped": Row(
        name="question-entry-wrong-type-skipped",
        module="deixon_engine.refine.questions",
        old='''            if not isinstance(e, dict) or e.get("event") not in ("asked", "answered"):
                raise QuestionRefused(
                    f"{state_rel(self.root, 'questions.jsonl')} holds an entry that is not a question record (a "
                    "JSON object with an 'event' of 'asked' or 'answered'); repair or remove it, and no question "
                    "is read half-logged")
''',
        new='''            if not isinstance(e, dict):
                continue                             # the fail-open branch: a wrong-type entry is skipped
''',
        test="test_a_question_log_entry_of_the_wrong_type_is_refused",
        probe=probe_question_entry_refused,
    ),
    "question-log-directory-skipped": Row(
        name="question-log-directory-skipped",
        module="deixon_engine.refine.questions",
        old='''        if not self.path.is_file():
            raise QuestionRefused(
                f"{state_rel(self.root, 'questions.jsonl')} is not a file, so the question log cannot be read; "
                "repair or remove it")
''',
        new='''        if not self.path.is_file():
            return []                                # the fail-open branch: a directory reads as no questions
''',
        test="test_a_question_log_that_is_a_directory_is_refused",
        probe=probe_question_dir_refused,
    ),
    "oversized-spec-read-past-the-bound": Row(
        name="oversized-spec-read-past-the-bound",
        module="deixon_engine.gates",
        old='''        if size > bound:
            raise SpecError(f"{what} {path.name} is {size} bytes, over the {bound}-byte bound for one check; "
                            "split the spec into smaller modules (or shrink the cfg) before checking it")
''',
        new='''        if size > bound:
            pass                                     # the fail-open branch: the huge spec reaches the readers
''',
        test="test_a_huge_spec_is_refused_by_the_size_bound",
        probe=probe_oversized_refused,
    ),
    "duplicate-tla-definition-last-wins": Row(
        name="duplicate-tla-definition-last-wins",
        module="deixon_engine.lints.tla",
        old='''    found = []
    for name, lines in mod.duplicate_definitions:
        where = f"lines {', '.join(str(l) for l in lines)}"
        found.append(Finding("TLA-DUPLICATE-DEF", f"{name} is defined more than once in {mod.name}; rename one — "
                             "a property, invariant or operator read twice by last-wins is a second source that "
                             "will drift", where))
    return found
''',
        new='''    return []                                   # the fail-open branch: the last definition wins silently
''',
        test="test_a_duplicate_tla_definition_is_refused",
        probe=probe_dup_tla_def_refused,
    ),
    "duplicate-cfg-declaration-last-wins": Row(
        name="duplicate-cfg-declaration-last-wins",
        module="deixon_engine.tla.cfg",
        old='''        elif key == "INVARIANT":
            if tok in cfg.invariants:
                raise Refusal(f"{where}line {line}: INVARIANT {tok} is listed more than once; declare it once "
                              "(a duplicate is a second copy that will drift)")
            cfg.invariants.append(tok)
''',
        new='''        elif key == "INVARIANT":
            cfg.invariants.append(tok)               # the fail-open branch: the duplicate is kept, silently
''',
        test="test_a_cfg_declaring_a_property_twice_is_refused",
        probe=probe_dup_cfg_refused,
    ),
    "duplicate-req-tag-last-wins": Row(
        name="duplicate-req-tag-last-wins",
        module="deixon_engine.lints.tla",
        old='''            if req in seen_req:
                found.append(Finding("TAG-REQ-DUPLICATE", f"{name} carries @req {req} more than once; one "
                                     "requirement id on one element, once", f"line {d.line}"))
            else:
                seen_req.append(req)
''',
        new='''            seen_req.append(req)                     # the fail-open branch: a duplicate @req is kept, silently
''',
        test="test_a_duplicate_req_tag_is_refused",
        probe=probe_dup_req_tag_refused,
    ),
    "duplicate-alloy-name-last-wins": Row(
        name="duplicate-alloy-name-last-wins",
        module="deixon_engine.lints.alloy",
        old='''    found = []
    by_name: dict[tuple[str, str], list[Paragraph]] = {}
    for p in model.paragraphs:
        if p.kind not in _NAMED_KINDS or not p.name:
            continue
        by_name.setdefault((p.kind, p.name), []).append(p)
    for (kind, name), paras in by_name.items():
        if len(paras) > 1:
            lines = ", ".join(str(p.line) for p in paras)
            found.append(Finding("ALS-DUPLICATE-NAME", f"{kind} {name} is declared more than once; rename one — "
                                 "a name read twice by last-wins is a second source that will drift", f"lines {lines}"))
    return found
''',
        new='''    return []                                   # the fail-open branch: the last name wins silently
''',
        test="test_a_duplicate_alloy_name_is_refused",
        probe=probe_dup_alloy_name_refused,
    ),
    "nul-spec-refusal-deleted": Row(
        name="nul-spec-refusal-deleted",
        module="deixon_engine.tla.text",
        old='''    if "\\x00" in text:
        raise SpecError(f"{path.name if path else 'the spec'}: a NUL byte in a TLA+ spec is refused, never "
                        "passed to the checker")
''',
        new="",
        test="test_a_nul_byte_in_a_spec_is_refused",
        probe=probe_a_nul_spec_is_refused,
        note="the NUL byte is read as part of the module text and the checker is handed what no parser reads",
    ),
    "whitespace-spec-refusal-deleted": Row(
        name="whitespace-spec-refusal-deleted",
        module="deixon_engine.tla.text",
        old='''    if not _MODULE.search(strip_comments(text)[0]):
        raise SpecError(f"{p.name}: no '---- MODULE' header, so the checker has no module to read")
''',
        new="",
        test="test_a_whitespace_only_spec_is_refused",
        probe=probe_a_whitespace_spec_is_refused,
        note="a whitespace-only spec reads as a module with the file's stem and no header",
    ),
    "nul-cfg-refusal-deleted": Row(
        name="nul-cfg-refusal-deleted",
        module="deixon_engine.tla.cfg",
        old='''    if "\\x00" in text:
        raise SpecError(f"{where.rstrip()}: a NUL byte in a TLC config is refused, never passed to the checker")
''',
        new="",
        test="test_a_nul_byte_in_a_cfg_is_refused",
        probe=probe_a_nul_cfg_is_refused,
        note="the NUL byte is glued into the directive value the checker is handed",
    ),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_every_mutation_row_bites(name, tmp_path):
    row = MUTATIONS[name]
    bit, detail = _measure(row, tmp_path)
    assert bit, f"{name} does not bite: {detail}"


def test_the_rows_name_a_real_test_each():
    for row in MUTATIONS.values():
        assert getattr(sys.modules[__name__], row.test, None) is not None, f"{row.name} names no test"
    assert next(iter(MUTATIONS)) == "stateless-malformed-read-as-no-state"


def test_state_json_refuses_malformed_and_oversize(tmp_path):
    _state(tmp_path, "stateless.json", "{not json\n")
    with pytest.raises(StateTreeRefused, match="stateless.json is not JSON"):
        _state_json(tmp_path, "stateless.json", max_bytes=4096, what="the stateless bypass")
    _write(tmp_path / ".deixon" / "stateless.json", '{"reason": "' + "x" * 5000 + '"}\n')
    with pytest.raises(StateTreeRefused, match="over its 4096-byte bound"):
        _state_json(tmp_path, "stateless.json", max_bytes=4096, what="the stateless bypass")
    good = _state(tmp_path, "stateless.json", '{"reason": "ok"}\n')
    assert _state_json(tmp_path, "stateless.json", max_bytes=4096, what="the stateless bypass") == {"reason": "ok"}


def test_refuse_non_file_refuses_directory_state(tmp_path):
    state = tmp_path / ".deixon" / "stateless.json"
    state.mkdir(parents=True)
    with pytest.raises(StateTreeRefused, match="stateless.json is not a file"):
        _refuse_non_file(state, "stateless.json")
    good = tmp_path / "good" / "stateless.json"
    good.parent.mkdir(parents=True)
    good.write_text("{}\n")
    assert _refuse_non_file(good, "stateless.json") is None


def test_read_entry_refuses_malformed_record(tmp_path):
    _state(tmp_path, "entry.json", '{"entry": ""}\n')
    with pytest.raises(StateTreeRefused, match="entry.json is not a run-entry record"):
        read_entry(tmp_path)
    _state(tmp_path, "entry.json", '{"entry": "E1"}\n')
    assert read_entry(tmp_path) == {"entry": "E1"}
