"""The fail-open fault class: a store or a spec the engine reads must never skip a malformed entry silently.

A reader that drops a line it cannot parse turns "this state is unreadable" into "this state says
nothing", and every gate downstream then reads the absence as an answer. The class is one shape --
*the answer to a malformed entry is the silence that follows it* -- and it is per-site: each reader
here has its own malformed fixture, its own call, and an assertion on the engine's own named refusal
(or on the store's own refusal type), never on "it did not raise".

Fourteen cases are named first, one per reader site, each driving the function the tool itself calls;
the description after each name is the skip that reader used to make, and the refusal that replaced it
is in that module:

* ``guard/jit.py:read_registry_store``      -- the golden store's ``LATEST`` pointer.
* ``guard/jit.py:property_claims``          -- the cfg's own claim parser: a ``PROPERTY``/``INVARIANT``
                                               directive with no name, and the plural keyword, were dropped,
                                               so the list the review asks claims for was not the set the
                                               checker will check.
* ``deploy/answers.py:QuestionAnswers._load`` -- ``.deixon/answers.json``.
* ``deploy/answers.py:load_answers_file``   -- ``.deixon/answers.yaml``.
* ``review/bothsides.py:diff_check_slice``  -- a side's cfg naming no property to compare.
* ``guard/jit.py:snapshot_file_history``    -- the same ``LATEST`` pointer, read a second way: silently
                                               reset to zero and overwritten.
* ``security/admission.py:_confirmations``  -- ``.deixon/confirmations.jsonl``: the line was dropped.
* ``security/admission.py:for_module``      -- a slice's security manifest that is not JSON: skipped, so
                                               the slice read as having no admission at all.
* ``skeleton/regen.py:pending_revisits``    -- ``revisits.json`` beside a spec: unreadable read as none,
                                               and a check that refuses while entries stand stood on nothing.
* ``tla/cfg.py:read_cfg``                   -- a directive value nothing can read was silently
                                               coerced (``CHECK_DEADLOCK MAYBE`` read as FALSE).
* ``tla/cfg.py:read_cfg`` (its token walk)  -- a directive naming nothing was dropped, and a directive
                                               the parser did not know was dropped where a directive must
                                               stand or absorbed as a value of the one above it.
* ``elicitations.py:asked``                 -- ``.deixon/asked.jsonl``: the line was dropped.
* ``findings/store.py:DispositionLog.lines``-- a ruling line that is not JSON raised a bare
                                               ``JSONDecodeError``, not the store's own ``Refused``.

Five cases joined them afterwards, each a way the same silence was reached:

* ``tla/cfg.py:load_cfg``                   -- the token reader's refusal named a line and no file, so a
                                               tree full of cfgs left the reader to guess which one.
* ``lints/tla.py:_dir_cfgs`` and
  ``survey/report.py:pair_cfgs``            -- the folder walks read every ``*.cfg`` beside a spec, so a
                                               file that is not a TLC cfg at all made the walk raise: the
                                               whole module's lints and its cfg pairing were lost to a
                                               file nobody asked to have checked.
* ``security/admission.py:for_module``
  (its order)                               -- the walk returned at the first manifest that pinned the
                                               spec, so a malformed one sorted after it was never read.
* ``security/admission.py:for_module``
  (its ``OSError`` branch)                  -- a manifest that could not be read (not one that is not
                                               JSON) was the branch nothing drove.
* ``skeleton/regen.py:pending_revisits``
  (its ``OSError`` branch)                  -- a store that could not be read was the branch nothing drove.

Every one of the nineteen refuses (or, for a scanner, skips) today. Each landed as its own refusal in the
module that owns the site, and its case was a ``xfail(strict=True)`` naming that site until the refusal
arrived: the day it did, the marker became an XPASS -- a failure -- and the case took its place. None of
them was a test that could not be written.

Anti-vacuity, one control per family: the same reader, given a well-formed entry, returns it. A test
that refused everything would fail every control.

Two of the nineteen are skips rather than refusals, and the difference is the point: a cfg the user
**names** is refused (``load_cfg`` says which file and line, ``case_cfg_named_file_refused``), while a
cfg a **directory walk** finds that is not a TLC cfg is skipped, because the walk reads whatever sits in
the folder and the person who put the file there did not ask for it to be checked.

Rule 12, executable: ``MUTATIONS`` holds one row per case, and every row *reinstates a skip* -- the
patch puts back the branch the shipped code no longer has (the line is dropped, the pointer is reset,
the directive is coerced or absorbed), so the case must fail under the patch and pass on the source as
shipped. A row's strict marker would make that failure invisible, so ``_measure`` requires the named
test to carry none, runs both directions on the case function itself, and checks the patch lands
exactly once. The two scanner rows are the mirror image and say so: the shipped walk **skips** a file
that is not a cfg of the tree, and the patch re-instates the throw that lost the module's whole lint
(or its whole cfg pairing) to it -- the case asserts the walk answered, so it reddens.

**A row is a gate on its case, not on the line.** Its ``old`` text is anchored on the code that
refuses today, so a change to that code re-anchors the row in the same commit; and two rows in one
module never share an anchor, so a sweep that applies one row to the tree on disk still matches every
other row's anchor.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from deixon_engine import elicitations
from deixon_engine.deploy import answers as answers_mod
from deixon_engine.errors import Refusal, RegistryFormatRefused
from deixon_engine.findings import store as findings_store
from deixon_engine.guard import jit
from deixon_engine.registry.folder import Registry
from deixon_engine.review import bothsides
from deixon_engine.security import admission
from deixon_engine.skeleton import regen
from deixon_engine.tla import cfg as tla_cfg

ROW_NAME = "silent-skip-reinstated"


# ------------------------------------------------------------------------------------------------ fixtures


def _golden_store(root: Path, n: int | None, latest: str | None) -> Path:
    """A registry with one approved golden snapshot for ``api``: ``<n>.json`` when ``n`` is given, and
    ``LATEST`` holding exactly ``latest`` (so a caller can write bytes no reader may accept)."""
    d = root / "golden" / jit.store_name("api", Path("golden.json"))
    d.mkdir(parents=True, exist_ok=True)
    if n is not None:
        (d / f"{n}.json").write_text(json.dumps({"properties": [{"id": "Slice_tla"}], "n": n}))
    if latest is not None:
        (d / "LATEST").write_text(latest)
    return root


def _history(root: Path, count: int, latest: str | None) -> Path:
    """An approval history holding ``count`` snapshots, with ``LATEST`` written as ``latest`` bytes
    (no pointer at all when ``latest`` is ``None``: a history's first approval)."""
    root.mkdir(parents=True, exist_ok=True)
    store = root / "golden.json"
    store.write_text("{}\n")
    hdir = root / "golden.json.history"
    hdir.mkdir(exist_ok=True)
    for n in range(1, count + 1):
        (hdir / f"{n}.json").write_text(json.dumps({"n": n}))
    if latest is not None:
        (hdir / "LATEST").write_text(latest)
    return store


def _no_machine_path(message: str, *roots: Path) -> None:
    """The rule every refusal here keeps: it names the file relative to the tree, never a machine path."""
    for root in roots:
        assert str(root) not in message, f"a refusal quotes a machine path: {message}"


def _state_file(root: Path, *parts: str, text: str) -> Path:
    p = root.joinpath(".deixon", *parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


# ------------------------------------------------------------------------------------------- the cases
#
# Each case takes the module it exercises -- the shipped one, or a patched copy of it from ``_load`` -- and
# raises when the engine's answer is not the named refusal. They are assertions, not tests, so a row can run
# the same body against a mutant.


def case_golden_pointer_refused(mod, workspace: Path) -> None:
    """``guard/jit.py:730``: ``LATEST`` that is not a number must be a named refusal, not "no store"."""
    root = _golden_store(workspace / "registry", n=None, latest="not a number\n")
    with pytest.raises(RegistryFormatRefused, match="LATEST is not a number"):
        mod.read_registry_store(Registry(root), "api", Path("golden.json"))


def case_golden_pointer_read(mod, workspace: Path) -> None:
    """The control: a numeric ``LATEST`` naming a snapshot is read, so the reader is not refusing all."""
    root = _golden_store(workspace / "registry", n=2, latest="2\n")
    assert mod.read_registry_store(Registry(root), "api", Path("golden.json"))["n"] == 2


def case_answers_store_refused(mod, workspace: Path) -> None:
    """``deploy/answers.py:456``: ``.deixon/answers.json`` that is not JSON is refused."""
    root = workspace / "answers-store"
    _state_file(root, "answers.json", text='{"questions": {not json')
    with pytest.raises(Refusal, match="is not JSON"):
        mod.QuestionAnswers(root).stored()


def case_answers_store_read(mod, workspace: Path) -> None:
    """The control: a well-formed stored answer reaches the reader."""
    root = workspace / "answers-store"
    _state_file(root, "answers.json", text=json.dumps({"questions": {"usage:Widget": {
        "question": "how is it used", "answer": "none", "comment": "",
        "elicitation": {"action": "accept", "request_id": "req-a", "client": "client-a"}, "at": 0}}}))
    assert mod.QuestionAnswers(root).stored()["usage:Widget"]["answer"] == "none"


def case_answers_file_refused(mod, workspace: Path) -> None:
    """``deploy/answers.py:161``: ``.deixon/answers.yaml`` that is not YAML is refused, never ignored."""
    root = workspace / "answers-file"
    _state_file(root, "answers.yaml", text="decided_by: [unclosed\n")
    with pytest.raises(mod.AnswersFileError, match="is not YAML"):
        mod.load_answers_file(root)


def case_answers_file_read(mod, workspace: Path) -> None:
    """The control: a well-formed answers file is read (``frozen=False`` reads a file no run began with)."""
    root = workspace / "answers-file"
    _state_file(root, "answers.yaml", text="decided_by: {client: client-a}\ndeployment:\n  profile: prod\n")
    data = mod.load_answers_file(root, frozen=False)
    assert data["decided_by"]["client"] == "client-a"


def _both_sides_tree(root: Path, cfg_text: str) -> tuple[Path, Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    spec = root / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\nMutex == TRUE\n====\n")
    spec.with_suffix(".cfg").write_text(cfg_text)
    base = root / "spec" / "SliceBase.tla"
    base.write_text("---- MODULE SliceBase ----\nMutex == TRUE\n====\n")
    base.with_suffix(".cfg").write_text(cfg_text)
    return root, spec, base


def case_both_sides_refused(mod, workspace: Path) -> None:
    """``review/bothsides.py:diff_check_slice``: a cfg whose text names no property to compare is refused,
    not compared.

    The cfg declares ``TypeOK`` and nothing else: TypeOK alone proves no behavior change, and the
    refusal is about the text, not about a directive the reader could not read."""
    root, spec, base = _both_sides_tree(workspace / "both-sides", "INVARIANT TypeOK\n")
    with pytest.raises(Refusal, match="names no properties to compare"):
        mod.diff_check_slice(root, "HEAD", spec, base, "api")


def case_both_sides_read(mod, workspace: Path) -> None:
    """The control: the same cfg with its property named is read, so the refusal above is about the text."""
    root, spec, base = _both_sides_tree(workspace / "both-sides", "INVARIANT TypeOK\nPROPERTY Mutex\n")
    assert mod._properties(spec.with_suffix(".cfg")) == ["Mutex"]


def _claims_pair(root: Path, cfg_text: str) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    spec = root / "Slice.tla"
    spec.write_text("---- MODULE Slice ----\n\\* every operation keeps the invariant\nTypeOK == TRUE\n"
                    "\\* the two operations are never in the region at once\nMutex == TRUE\n====\n")
    cfg = spec.with_suffix(".cfg")
    cfg.write_text(cfg_text)
    return spec, cfg


def case_claims_nameless_directive_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:read_cfg``: a ``PROPERTY``/``INVARIANT`` directive with no name is refused, so a
    declaration the checker will read is never one the review cannot ask a claim for.

    The cfg is three lines, and the refusal names the third."""
    spec, cfg = _claims_pair(workspace / "claims", "INVARIANT TypeOK\nPROPERTY Mutex\nPROPERTY\n")
    with pytest.raises(Refusal, match=r"cfg line 3: PROPERTY names no property"):
        mod.property_claims(spec, cfg)


def case_claims_cover_every_declaration(mod, workspace: Path) -> None:
    """``guard/jit.py:property_claims``: the plural keyword is valid cfg syntax a line-based claim
    parser did not know, so a property declared ``PROPERTIES Mutex`` was checked and never asked for a
    claim.

    The assertion is the two readers of one file agreeing: every property the checker's parser declares is
    one the review's parser names. A silent skip breaks that equality and nothing else can."""
    spec, cfg = _claims_pair(workspace / "claims", "INVARIANT TypeOK\nPROPERTIES Mutex\n")
    declared = {n for n in tla_cfg.read_cfg(cfg.read_text()).declared() if n != "TypeOK"}
    assert declared <= {c["name"] for c in mod.property_claims(spec, cfg)}, "a declaration no claim was asked for"


def case_claims_multiline_read(mod, workspace: Path) -> None:
    """The control for the parser both readers share: a multi-line block and a trailing comment are
    names, so the refusal above is about a directive that names nothing, not about line shape.

    An unindented continuation line carrying one name is read too: only a line of several tokens where a
    directive must stand is the directive-shaped thing the parser refuses."""
    spec, cfg = _claims_pair(workspace / "claims",
                             "INVARIANT\n  TypeOK\nINVARIANTS\n  Mutex   \\* a trailing comment\n")
    assert {"TypeOK", "Mutex"} <= {c["name"] for c in mod.property_claims(spec, cfg)}
    flat, flat_cfg = _claims_pair(workspace / "claims-flat", "INVARIANT TypeOK\nPROPERTY\nMutex\n")
    assert [c["name"] for c in mod.property_claims(flat, flat_cfg)] == ["TypeOK", "Mutex"]


def case_claims_read(mod, workspace: Path) -> None:
    """The control: both singular directives are read with the English claim above each definition."""
    spec, cfg = _claims_pair(workspace / "claims", "INVARIANT TypeOK\nPROPERTY Mutex\n")
    claims = {c["name"]: c["claim"] for c in mod.property_claims(spec, cfg)}
    assert claims["Mutex"] == "the two operations are never in the region at once"
    assert claims["TypeOK"] == "every operation keeps the invariant"


def case_history_pointer_refused(mod, workspace: Path) -> None:
    """``guard/jit.py:snapshot_file_history``: the same pointer read for the history was reset to zero
    and overwritten, so nothing downstream could tell a history whose pointer is unreadable from one
    that has none."""
    store = _history(workspace / "history", count=2, latest="not a number\n")
    hdir = store.parent / "golden.json.history"
    with pytest.raises(RegistryFormatRefused, match=r"golden\.json\.history/LATEST is not a number") as refused:
        mod.snapshot_file_history(store, {"properties": []})
    _no_machine_path(str(refused.value), store.parent)
    assert (hdir / "LATEST").read_text() == "not a number\n", "the malformed pointer was overwritten"
    assert not (hdir / "3.json").exists(), "an approval was appended over a pointer nothing can read"
    with pytest.raises(RegistryFormatRefused, match=r"golden\.json\.history/LATEST is not a number"):
        mod._history_pointer(hdir)


def case_history_pointer_read(mod, workspace: Path) -> None:
    """The control: a numeric pointer advances by one and keeps its own number, and a history with no
    pointer at all -- a first approval -- starts at one. Only the *missing* file reads as zero."""
    store = _history(workspace / "history", count=2, latest="2\n")
    assert mod.snapshot_file_history(store, {"properties": []}) == 3
    assert (store.parent / "golden.json.history" / "LATEST").read_text().strip() == "3"
    first = _history(workspace / "history-first", count=2, latest=None)
    assert mod._history_pointer(first.parent / "golden.json.history") == 0
    assert mod.snapshot_file_history(first, {"properties": []}) == 3
    assert (first.parent / "golden.json.history" / "LATEST").read_text().strip() == "3"


def case_confirmations_refused(mod, workspace: Path) -> None:
    """``security/admission.py:_confirmations``: a malformed line in ``confirmations.jsonl`` was dropped,
    and the confirmation it recorded silently stopped existing for the gate that reads it.

    The tree's other reader of the same file, ``repro.FindingLog``, must refuse it too: two readers of
    one log that disagree are how a dropped line becomes an answer."""
    from deixon_engine.repro import FindingLog

    root = workspace / "tree"
    _state_file(root, "confirmations.jsonl", text='{"id": "conf-a"}\n{ this is not json\n')
    with pytest.raises(Refusal, match=r"\.deixon/confirmations\.jsonl line 2 is not JSON") as refused:
        mod._confirmations(root)
    _no_machine_path(str(refused.value), root)
    with pytest.raises(Refusal, match=r"confirmations\.jsonl line 2 is not JSON") as also:
        FindingLog(root)._read("confirmations.jsonl")
    _no_machine_path(str(also.value), root)


def case_confirmations_read(mod, workspace: Path) -> None:
    """The control: a well-formed line is returned."""
    root = workspace / "tree"
    _state_file(root, "confirmations.jsonl", text='{"id": "conf-a"}\n{"id": "conf-b"}\n')
    assert [r["id"] for r in mod._confirmations(root)] == ["conf-a", "conf-b"]


def _manifest_tree(root: Path, body: str) -> tuple[Path, Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "security").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "security" / "Slice.json").write_text(body)
    spec = root / "Slice.tla"
    spec.write_text("---- MODULE Slice ----\nMutex == TRUE\n====\n")
    spec.with_suffix(".cfg").write_text("INVARIANT Mutex\n")
    return root, spec, spec.with_suffix(".cfg")


def case_manifest_refused(mod, workspace: Path) -> None:
    """``security/admission.py:for_module``: a manifest that is not JSON was skipped, so the spec it pins
    was reported as having no security admission rather than as one that cannot be read.

    It is refused whatever spec is asked about: the module it pins is in bytes nothing can read, so the
    one spec it pins cannot be told from the others."""
    root, spec, cfg = _manifest_tree(workspace / "manifest", "{ not json\n")
    with pytest.raises(Refusal, match=r"\.deixon/security/Slice\.json is not JSON") as refused:
        mod.for_module(root, spec, cfg)
    _no_machine_path(str(refused.value), root)
    other = root / "Other.tla"
    other.write_text("---- MODULE Other ----\nMutex == TRUE\n====\n")
    with pytest.raises(Refusal, match=r"\.deixon/security/Slice\.json is not JSON"):
        mod.for_module(root, other, other.with_suffix(".cfg"))


def case_manifest_read(mod, workspace: Path) -> None:
    """The control: a well-formed manifest naming this spec's module is found and run."""
    root, spec, cfg = _manifest_tree(workspace / "manifest", json.dumps({"model": {"module": "Slice"}}))
    real = mod.run
    mod.run = lambda *a, **k: {"reached": "run"}          # the gates are not this case's subject
    try:
        assert mod.for_module(root, spec, cfg) == {"reached": "run"}
    finally:
        mod.run = real


def case_revisits_refused(mod, workspace: Path) -> None:
    """``skeleton/regen.py:pending_revisits``: an unreadable ``revisits.json`` read as no pending revisit,
    so a check that refuses while entries stand proceeded."""
    spec = workspace / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\n====\n")
    (spec.parent / "revisits.json").write_text("{ not json\n")
    with pytest.raises(mod.RegenRefused, match=r"revisits\.json is not JSON \(line 1\)") as refused:
        mod.pending_revisits(spec)
    _no_machine_path(str(refused.value), spec.parent)


def case_revisits_read(mod, workspace: Path) -> None:
    """The control: a well-formed store returns its entries, and no store at all is no entry (never a
    refusal: the refusal above is about a file that is there)."""
    spec = workspace / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\n====\n")
    assert mod.pending_revisits(spec) == []
    (spec.parent / "revisits.json").write_text(json.dumps([{"element": "Open"}]))
    assert mod.pending_revisits(spec) == [{"element": "Open"}]


def case_cfg_switch_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:read_cfg``: a ``CHECK_DEADLOCK`` value nothing can read was silently coerced to
    FALSE, so a cfg asking for the check could run with it off. A directive that gives no value at all
    was dropped the same way.

    The value is read as TLC reads it, in capitals: a lowercase ``true`` is accepted by nothing (TLC's
    own config parser rejects it) and used to read as TRUE here, so the cfg would have asked for a check
    the checker never ran."""
    with pytest.raises(Refusal, match=r"cfg line 2: CHECK_DEADLOCK takes TRUE or FALSE, not 'MAYBE'"):
        mod.read_cfg("INVARIANT Mutex\nCHECK_DEADLOCK MAYBE\n")
    with pytest.raises(Refusal, match=r"cfg line 1: CHECK_DEADLOCK takes TRUE or FALSE, and this one "
                                      r"gives no value"):
        mod.read_cfg("CHECK_DEADLOCK\nINVARIANT Mutex\n")
    with pytest.raises(Refusal, match=r"cfg line 1: CHECK_DEADLOCK takes TRUE or FALSE, not 'true'"):
        mod.read_cfg("CHECK_DEADLOCK true\n")


def case_cfg_switch_read(mod, workspace: Path) -> None:
    """The control: the two values the directive takes are read."""
    assert mod.read_cfg("CHECK_DEADLOCK TRUE\n").check_deadlock is True
    assert mod.read_cfg("CHECK_DEADLOCK FALSE\n").check_deadlock is False


def case_cfg_unknown_directive_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:read_cfg``: a token where a directive must stand, and one the parser does not know at
    the head of an unindented line, were dropped -- and a directive under a ``PROPERTY`` was absorbed as
    a property name, so the typo became two properties and the directive vanished.

    Two more of the token reader's answers are measured here, because the refusals above depend on them:
    a block comment keeps the line it was written on (a refusal names the line the author wrote), and a
    comment between two names separates them instead of gluing them into one (``A(* why *)B`` names
    ``A`` and ``B``, as it did before the reader counted lines)."""
    with pytest.raises(Refusal, match=r"cfg line 1: 'FROBNICATE' is not a TLC directive"):
        mod.read_cfg("FROBNICATE X\nINVARIANT Mutex\n")
    with pytest.raises(Refusal, match=r"cfg line 3: 'FROBNICATE'"):
        mod.read_cfg("INVARIANT TypeOK\nPROPERTY\nFROBNICATE X\n")
    # a block comment above the line keeps the count: the refusal names line 3, not line 1
    with pytest.raises(Refusal, match=r"cfg line 3: 'FROBNICATE'"):
        mod.read_cfg("(* a comment\n   over two lines *)\nFROBNICATE X\n")
    # and it does not glue the names either side of it into one
    assert mod.read_cfg("INVARIANT A(* why *)B\n").invariants == ["A", "B"]


def case_asked_refused(mod, workspace: Path) -> None:
    """``elicitations.py:asked``: a malformed line in ``asked.jsonl`` was dropped, so a question that was
    asked read as never having been asked."""
    root = workspace / "tree"
    _state_file(root, "asked.jsonl", text='{"kind": "question", "about": {"subject": "a"}}\n{ not json\n')
    with pytest.raises(Refusal, match=r"\.deixon/asked\.jsonl line 2 is not JSON") as refused:
        mod.asked(root)
    _no_machine_path(str(refused.value), root)


def case_asked_read(mod, workspace: Path) -> None:
    """The control: a well-formed record is returned."""
    root = workspace / "tree"
    _state_file(root, "asked.jsonl", text='{"kind": "question", "about": {"subject": "a"}, "question": "q"}\n')
    assert [r["question"] for r in mod.asked(root)] == ["q"]


def case_disposition_refused(mod, workspace: Path) -> None:
    """``findings/store.py:DispositionLog.lines``: a ruling line that is not JSON raised
    ``json.JSONDecodeError`` -- not a ``Refusal``, and not the store's own ``Refused``, so no caller
    could tell the store refused from a crash."""
    path = workspace / "tree" / ".deixon" / "dispositions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"fingerprint": "f1", "disposition": "fixed", "who": "a.person", "round": "r2", '
                    '"reason": "fixed"}\n{ not json\n')
    with pytest.raises(mod.Refused, match=r"dispositions\.jsonl line 2 is not JSON") as refused:
        mod.DispositionLog(path).lines()
    _no_machine_path(str(refused.value), workspace)


def case_disposition_read(mod, workspace: Path) -> None:
    """The control: well-formed ruling lines are returned, in order."""
    path = workspace / "tree" / ".deixon" / "dispositions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"fingerprint": "f1", "round": "r2"}\n{"fingerprint": "f2", "round": "r2"}\n')
    assert [r["fingerprint"] for r in mod.DispositionLog(path).lines()] == ["f1", "f2"]


# -- a cfg refusal names its file (F2), and the folder walks skip a cfg that is not one (F1) ----------


def _cfg_file(folder: Path, text: str, name: str = "M.cfg") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    cfg = folder / name
    cfg.write_text(text)
    return cfg


def case_cfg_named_file_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:load_cfg``: the token reader is handed text and can only say ``cfg line 3``, so the
    path-loading call site puts the file's own name in front of it -- relative, never a machine path.

    A cfg the user names refuses; the file and the line are both in the message."""
    cfg = _cfg_file(workspace / "named-cfg", "INVARIANT TypeOK\nPROPERTY Mutex\nPROPERTY\n")
    with pytest.raises(Refusal, match=r"M\.cfg line 3: PROPERTY names no property") as refused:
        mod.load_cfg(cfg)
    _no_machine_path(str(refused.value), cfg.parent)


def _spec_beside_a_stray_cfg(folder: Path) -> tuple[Path, Path, Path]:
    """A spec, its own cfg, and a ``*.cfg`` beside them that is not a TLC cfg at all: another tool's
    packaging file, which a folder walk reads because it ends in ``.cfg``."""
    folder.mkdir(parents=True, exist_ok=True)
    spec = folder / "M.tla"
    spec.write_text("---- MODULE M ----\nVARIABLE x\nInit == x = 0\nNext == x' = x\nMutex == TRUE\n====\n")
    cfg = folder / "M.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT Mutex\n")
    stray = folder / "other.cfg"
    stray.write_text("[metadata]\nname = example-engine\n")
    return spec, cfg, stray


def case_lint_scanner_skips_a_stray_cfg(mod, workspace: Path) -> None:
    """``lints/tla.py:_dir_cfgs``: the walk over a spec's folder tried to read every ``*.cfg`` in it, so
    one file that is not a TLC cfg refused the whole module's lints.

    The walk skips it, the cfg the spec owns is still read, and the stray cfg is refused when it is
    **named** -- the skip takes nothing away that anyone asked for."""
    spec, cfg, stray = _spec_beside_a_stray_cfg(workspace / "stray-cfg")
    from deixon_engine.tla.cfg import load_cfg
    from deixon_engine.tla.text import load_module
    module = load_module(spec)
    assert set(mod.sibling_cfgs(module)) == {"M.cfg"}, "the cfg beside the spec is not read any more"
    conf = load_cfg(cfg)
    assert mod.lint_static(module, conf) is not None            # the walk answered instead of raising
    with pytest.raises(Refusal, match=r"other\.cfg line 1: '\[metadata\]' is not a TLC directive") as refused:
        load_cfg(stray)
    _no_machine_path(str(refused.value), spec.parent)


def case_survey_scanner_skips_a_stray_cfg(mod, workspace: Path) -> None:
    """``survey/report.py:pair_cfgs``: the first-look's cfg pairing walked the same folder and raised, so
    a spec's own cfg was neither paired nor reported.

    It skips the stray file and pairs the real one; the stray is neither run nor reported unpaired, which
    is what "not a cfg of this tree" means."""
    spec, _cfg, stray = _spec_beside_a_stray_cfg(workspace / "stray-pair")
    paired, unpaired = mod.pair_cfgs([spec])
    assert [p.name for p in paired[spec]] == ["M.cfg"]
    assert unpaired == [], f"a file that is not a TLC cfg is reported as an unpaired cfg: {unpaired}"
    assert mod._cfg_names(stray) == set()


# -- a manifest is read before one of them is allowed to pin the spec (F3), and its OSError (condition 5)


def _two_manifest_tree(root: Path, first: str, second: str) -> tuple[Path, Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "security").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "security" / "A.json").write_text(first)
    (root / ".deixon" / "security" / "B.json").write_text(second)
    spec = root / "Slice.tla"
    spec.write_text("---- MODULE Slice ----\nMutex == TRUE\n====\n")
    spec.with_suffix(".cfg").write_text("INVARIANT Mutex\n")
    return root, spec, spec.with_suffix(".cfg")


def case_manifest_seen_before_one_pins(mod, workspace: Path) -> None:
    """``security/admission.py:for_module``: the walk returned at the first manifest that pinned the spec,
    so a malformed manifest sorted after it was never read -- and the spec it pinned was admitted on the
    manifests before it.

    Every manifest is read first, so the malformed one refuses whatever is asked about."""
    root, spec, cfg = _two_manifest_tree(workspace / "manifest-order",
                                         json.dumps({"model": {"module": "Slice"}}), "{ not json\n")
    real = mod.run
    mod.run = lambda *a, **k: {"reached": "run"}       # the gates are not this case's subject
    try:
        with pytest.raises(Refusal, match=r"\.deixon/security/B\.json is not JSON") as refused:
            mod.for_module(root, spec, cfg)
    finally:
        mod.run = real
    _no_machine_path(str(refused.value), root)


def case_manifest_unreadable_refused(mod, workspace: Path) -> None:
    """``security/admission.py:for_module``: its ``OSError`` branch -- a manifest that is **there** and
    cannot be read is refused, not skipped, exactly as one that is not JSON is.

    The read is made to fail for the one file, so this stays a test of the branch rather than of a
    permission bit the running user might not have."""
    root, spec, cfg = _manifest_tree(workspace / "manifest-unreadable",
                                     json.dumps({"model": {"module": "Slice"}}))
    target = root / ".deixon" / "security" / "Slice.json"
    real = Path.read_text

    def unreadable(self, *a, **k):
        if self == target:
            raise OSError(13, "Permission denied")
        return real(self, *a, **k)

    Path.read_text = unreadable
    try:
        with pytest.raises(Refusal, match=r"\.deixon/security/Slice\.json cannot be read \(Permission "
                                          r"denied\)") as refused:
            mod.for_module(root, spec, cfg)
    finally:
        Path.read_text = real
    _no_machine_path(str(refused.value), root)


def case_revisits_unreadable_refused(mod, workspace: Path) -> None:
    """``skeleton/regen.py:pending_revisits``: its ``OSError`` branch -- a store that is **there** and
    cannot be read is refused with the file named, never read as "no pending revisit".

    A directory where the store belongs is unreadable for every user, so the case does not depend on a
    permission bit."""
    spec = workspace / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\n====\n")
    (spec.parent / "revisits.json").mkdir()
    with pytest.raises(mod.RegenRefused, match=r"revisits\.json cannot be read") as refused:
        mod.pending_revisits(spec)
    _no_machine_path(str(refused.value), spec.parent)
    assert "repair it, or remove it" in str(refused.value), "the refusal does not say how to get out"


def case_approve_pointer_refused_before_write(mod, workspace: Path) -> None:
    """``guard/jit.py:approve``: the history's pointer is read before this approval writes anything.

    A ``LATEST`` nothing can read used to be found by ``snapshot_file_history`` at the end, after the
    store had been rewritten with the approval's own limits: the refusal left the tree changed, and
    nothing in the message said which file to repair or remove."""
    store = workspace / "approve" / "golden.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text("{}\n")
    hdir = store.parent / (store.name + ".history")
    hdir.mkdir()
    (hdir / "LATEST").write_text("garbage\n")
    with pytest.raises(mod.RegistryFormatRefused, match="LATEST is not a number") as refused:
        mod.approve(str(store.parent / "repo"), "HEAD", "pkg", store)
    assert store.read_text() == "{}\n", "the store was rewritten before the pointer it is appended to was read"
    assert "repair" in str(refused.value) or "remove" in str(refused.value), \
        "the refusal does not say the file is to be repaired or removed"


#: The environment the run a refusal closes reads its pool from, and the one knob that decides whether the
#: closed directory is kept: a failed call that cites no run dir keeps its scratch only when asked to.
_RUN_ENV = ("DX_HOME", "DEIXON_RUN_POOL", "DX_POOL_WAIT", "DX_KEEP_ARTIFACTS")


def _in_a_pool_of_its_own(workspace: Path):
    """``(pool, restore)`` for a call whose run is this case's own: the pool and the ledger under ``workspace``.

    ``restore`` puts the environment and the volume seam back, so a case that raises still leaves the
    process as it found it -- the row runs one of these against a patched copy of the module, twice.

    The same isolation ``conftest.admitting_pool`` gives the tool tests, spelled out here because a case is
    called by a row as a plain function (``case(mod, workspace)``), with no fixture to ask. A case needs it:
    every tool call is admitted against free space, and a host with less than the admission floor would
    refuse ``VolumeTooFull`` before the call reached what this case asserts."""
    import os

    from deixon_engine import rundir

    pool = workspace / "pool"
    pool.mkdir(parents=True, exist_ok=True)
    # os.statvfs_result is (f_bsize, f_frsize, f_blocks, f_bfree, f_bavail, ...): f_bavail is what is read
    saved = {"statvfs": rundir._statvfs, "env": {k: os.environ.get(k) for k in _RUN_ENV}}

    def restore() -> None:
        rundir._statvfs = saved["statvfs"]
        for knob, was in saved["env"].items():
            if was is None:
                os.environ.pop(knob, None)
            else:
                os.environ[knob] = was

    os.environ.update({"DX_HOME": str(workspace / "home"), "DEIXON_RUN_POOL": str(pool),
                       "DX_POOL_WAIT": "0", "DX_KEEP_ARTIFACTS": "1"})
    rundir._statvfs = lambda path: os.statvfs_result(
        (1 << 20, 1 << 20, 10**9, 200_000, 200_000, 0, 0, 0, 0, 255))
    return pool, restore


def case_approve_refusal_names_the_run(mod, workspace: Path) -> None:
    """``mcp/server.py:golden_approve``: a refusal it raises names the run dir it closed, and keeps it.

    The catch in the handler (``except Refusal: return _refusal(exc)``) is the only thing that puts those
    two keys in the body. It is not dead, and the floor does not answer the same body first: the floor
    (``that_refuses``) wraps the tool *outside* ``_needs_run``, and ``_needs_run`` closes the run and
    resets the binding on the way out of a raise -- so a ``_refusal(exc)`` reached at the floor finds no
    run bound, answers ``{refused, reason}``, and drops the ``run_dir``/``run_dir_kept`` that name the
    scratch a person is asked to repair or remove. A fixture whose ``LATEST`` is not a number is the
    shortest refusal that reaches the catch with a run open."""
    import asyncio

    from deixon_engine.refine.begin import note_stateless

    repo = workspace / "approve-run" / "proj"
    (repo / "pkg").mkdir(parents=True, exist_ok=True)
    (repo / "pkg" / "__init__.py").write_text("")
    note_stateless(str(repo), "the refusal's run dir is measured outside a run")
    store = repo.parent / "golden.json"
    store.write_text("{}\n")
    (repo.parent / "golden.json.history").mkdir(exist_ok=True)
    (repo.parent / "golden.json.history" / "LATEST").write_text("garbage\n")
    pool, restore = _in_a_pool_of_its_own(workspace / "approve-run")
    try:
        fn = mod.build_server(prerequisite_problems=[])._tool_manager._tools["golden_approve"].fn
        out = asyncio.run(fn(repo=str(repo), pkg="pkg", store=str(store), ctx=None))
    finally:
        restore()
    assert out.get("refused") == "RegistryFormatRefused", out
    assert "run_dir" in out, f"the refusal does not name the run dir its run closed: {out}"
    assert out.get("run_dir_kept") is True, f"the run dir a failed call closed was not kept: {out}"
    kept = Path(out["run_dir"])
    assert kept.is_dir(), f"the body names a run dir that is not there: {out}"
    assert str(pool) in str(kept), f"the body names a dir outside this test's pool: {out}"


# ------------------------------------------------------------------------------------------ the tests
#
# Every case is a plain test: each refusal has landed in the module that owns the site, so a case that
# did not pass would mean the refusal was lost. The rows below are what says so: each puts the skip back
# and must redden its case.


def test_the_golden_pointer_is_refused_and_not_read_as_no_store(tmp_path):
    case_golden_pointer_refused(jit, tmp_path)


def test_a_well_formed_golden_pointer_is_read(tmp_path):
    case_golden_pointer_read(jit, tmp_path)


def test_the_answers_store_is_refused_and_not_read_as_no_answers(tmp_path):
    case_answers_store_refused(answers_mod, tmp_path)


def test_a_well_formed_answers_store_is_read(tmp_path):
    case_answers_store_read(answers_mod, tmp_path)


def test_the_answers_file_is_refused_and_not_ignored(tmp_path):
    case_answers_file_refused(answers_mod, tmp_path)


def test_a_well_formed_answers_file_is_read(tmp_path):
    case_answers_file_read(answers_mod, tmp_path)


def test_a_cfg_naming_no_property_is_refused_by_the_both_sides_check(tmp_path):
    case_both_sides_refused(bothsides, tmp_path)


def test_a_well_formed_both_sides_cfg_names_its_property(tmp_path):
    case_both_sides_read(bothsides, tmp_path)


def test_a_nameless_claim_directive_is_refused(tmp_path):
    case_claims_nameless_directive_refused(jit, tmp_path)


def test_every_declared_property_is_asked_for_a_claim(tmp_path):
    case_claims_cover_every_declaration(jit, tmp_path)


def test_both_claim_directives_are_read_with_their_claim(tmp_path):
    case_claims_read(jit, tmp_path)


def test_a_multi_line_claim_block_is_read(tmp_path):
    case_claims_multiline_read(jit, tmp_path)


def test_the_history_pointer_is_refused_and_not_reset(tmp_path):
    case_history_pointer_refused(jit, tmp_path)


def test_a_well_formed_history_pointer_is_read(tmp_path):
    case_history_pointer_read(jit, tmp_path)


def test_a_malformed_confirmation_line_is_refused(tmp_path):
    case_confirmations_refused(admission, tmp_path)


def test_a_well_formed_confirmation_line_is_read(tmp_path):
    case_confirmations_read(admission, tmp_path)


def test_a_malformed_manifest_beside_a_spec_is_refused(tmp_path):
    case_manifest_refused(admission, tmp_path)


def test_a_well_formed_manifest_is_found(tmp_path):
    case_manifest_read(admission, tmp_path)


def test_a_malformed_revisit_store_is_refused(tmp_path):
    case_revisits_refused(regen, tmp_path)


def test_a_well_formed_revisit_store_is_read(tmp_path):
    case_revisits_read(regen, tmp_path)


def test_an_unreadable_deadlock_switch_is_refused(tmp_path):
    case_cfg_switch_refused(tla_cfg, tmp_path)


def test_both_deadlock_switch_values_are_read(tmp_path):
    case_cfg_switch_read(tla_cfg, tmp_path)


def test_a_directive_the_parser_does_not_know_is_refused(tmp_path):
    case_cfg_unknown_directive_refused(tla_cfg, tmp_path)


def test_a_malformed_asked_line_is_refused(tmp_path):
    case_asked_refused(elicitations, tmp_path)


def test_a_well_formed_asked_line_is_read(tmp_path):
    case_asked_read(elicitations, tmp_path)


def test_a_malformed_disposition_line_is_the_stores_own_refusal(tmp_path):
    case_disposition_refused(findings_store, tmp_path)


def test_a_well_formed_disposition_line_is_read(tmp_path):
    case_disposition_read(findings_store, tmp_path)


def test_a_cfg_refusal_names_the_file_and_the_line(tmp_path):
    case_cfg_named_file_refused(tla_cfg, tmp_path)


def test_the_lints_skip_a_stray_cfg_beside_a_spec(tmp_path):
    from deixon_engine.lints import tla as lints
    case_lint_scanner_skips_a_stray_cfg(lints, tmp_path)


def test_the_first_look_pairs_a_stray_cfg_with_nothing(tmp_path):
    from deixon_engine.survey import report as survey
    case_survey_scanner_skips_a_stray_cfg(survey, tmp_path)


def test_a_manifest_sorted_after_the_one_that_pins_still_refuses(tmp_path):
    case_manifest_seen_before_one_pins(admission, tmp_path)


def test_a_manifest_that_cannot_be_read_is_refused(tmp_path):
    case_manifest_unreadable_refused(admission, tmp_path)


def test_a_revisit_store_that_cannot_be_read_is_refused(tmp_path):
    case_revisits_unreadable_refused(regen, tmp_path)


def test_an_approval_reads_the_pointer_before_it_writes(tmp_path):
    case_approve_pointer_refused_before_write(jit, tmp_path)


def test_golden_approve_answers_a_corrupt_pointer_with_a_body(tmp_path):
    """``mcp/server.py:golden_approve``: a pointer nothing can read leaves the tool as a refusal body.

    It used to leave as an exception (the boundary caught ``ValueError`` only), so a caller was handed a
    traceback where every other refusal in this class is a named body; and the body is what says the file
    is to be repaired or removed."""
    import asyncio

    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless

    repo = tmp_path / "proj"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    note_stateless(str(repo), "the fail-open tests run outside a run")
    store = tmp_path / "golden.json"
    store.write_text("{}\n")
    (tmp_path / "golden.json.history").mkdir()
    (tmp_path / "golden.json.history" / "LATEST").write_text("garbage\n")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["golden_approve"].fn
    out = asyncio.run(fn(repo=str(repo), pkg="pkg", store=str(store), ctx=None))
    assert out["refused"] == "RegistryFormatRefused", out
    assert "repair" in out["reason"] or "remove" in out["reason"], out["reason"]
    _no_machine_path(out["reason"], tmp_path)
    assert store.read_text() == "{}\n", "the store was rewritten before the body was returned"


def test_golden_approve_refusal_names_and_keeps_the_run_it_closed(tmp_path):
    """``mcp/server.py:golden_approve``'s ``except Refusal`` is load-bearing, not dead code.

    Its body is the same ``{refused, reason}`` the tool's floor would answer -- but only in the two keys the
    floor also has. The floor sits *outside* ``_needs_run``: by the time an exception reaches it, ``_needs_run``
    has closed the run (``_failed``) and ``close`` has reset the context binding, so the floor's ``_refusal``
    finds no run to close and answers the reason alone. ``run_dir`` and ``run_dir_kept`` are lost, and they are
    the person's route to the scratch a refusal about an unreadable store or pointer tells them to repair.
    This case is that pin: it fails on ``run_dir`` the moment the catch goes, with the row below replaying
    the deletion."""
    from deixon_engine.mcp import server

    case_approve_refusal_names_the_run(server, tmp_path)


# ------------------------------------------------------------------------------------- rule 12: the rows
#
# One row per case, each a textual patch over the module the case drives, replayed by ``_measure``: the
# patch must land exactly once, the case must pass on the shipped source, and it must fail under the patch
# -- every row here reinstates a skip the shipped code no longer has. ``_measure`` also refuses a row whose
# test still carries a strict marker, because the XPASS would hide that failure.

_HERE = sys.modules[__name__]


@dataclass(frozen=True)
class Row:
    """One replay row: the patch, the module it lands in, the case it reddens, and which way it bites."""

    name: str
    module: str
    old: str
    new: str
    case: Callable
    test: str
    direction: str          # "reinstates-skip" (the shipped code refuses) | "removes-skip" (it skips)
    note: str = ""


MUTATIONS: dict[str, Row] = {
    # The row the class is named for: the shipped reader refuses a pointer it cannot read, and this patch
    # puts the skip back, so the case that asserts the refusal must fail.
    ROW_NAME: Row(
        name=ROW_NAME,
        module="deixon_engine.guard.jit",
        old='''    try:
        n = int(latest.read_text().strip())
    except ValueError:
        raise RegistryFormatRefused(f"golden/{name}/LATEST is not a number")
''',
        new='''    try:
        n = int(latest.read_text().strip())
    except ValueError:
        return {}                                    # the fail-open branch: a pointer nobody can read is no store
''',
        case=case_golden_pointer_refused,
        test="test_the_golden_pointer_is_refused_and_not_read_as_no_store",
        direction="reinstates-skip",
    ),
    "answers-store-skip-reinstated": Row(
        name="answers-store-skip-reinstated",
        module="deixon_engine.deploy.answers",
        old='''        except json.JSONDecodeError as exc:
            raise Refusal(f"{self.path} is not JSON ({exc})") from exc
''',
        new='''        except json.JSONDecodeError:
            return {}                                # the fail-open branch: an unreadable store reads as empty
''',
        case=case_answers_store_refused,
        test="test_the_answers_store_is_refused_and_not_read_as_no_answers",
        direction="reinstates-skip",
    ),
    "answers-file-skip-reinstated": Row(
        name="answers-file-skip-reinstated",
        module="deixon_engine.deploy.answers",
        old='''    except yaml.YAMLError as exc:
        raise AnswersFileError(f"{p} is not YAML ({exc})") from exc
''',
        new='''    except yaml.YAMLError:
        return None                                  # the fail-open branch: an unreadable file is no file
''',
        case=case_answers_file_refused,
        test="test_the_answers_file_is_refused_and_not_ignored",
        direction="reinstates-skip",
    ),
    "empty-cfg-skip-reinstated": Row(
        name="empty-cfg-skip-reinstated",
        module="deixon_engine.review.bothsides",
        old='''        if not _properties(cp):
            raise Refusal(f"{side} cfg {cp} names no properties to compare "
                          f"(TypeOK alone proves no behavior change)")
''',
        new='''        if not _properties(cp):
            continue                                 # the fail-open branch: a cfg naming nothing is not compared
''',
        case=case_both_sides_refused,
        test="test_a_cfg_naming_no_property_is_refused_by_the_both_sides_check",
        direction="reinstates-skip",
    ),
    "nameless-claim-directive-refused": Row(
        name="nameless-claim-directive-refused",
        module="deixon_engine.guard.jit",
        old='''    names = list(dict.fromkeys(_claim_names(cfg_text)))
''',
        new='''    try:
        names = list(dict.fromkeys(_claim_names(cfg_text)))
    except Refusal:
        names = []                                   # the fail-open branch: an unreadable claim is no claim
''',
        case=case_claims_nameless_directive_refused,
        test="test_a_nameless_claim_directive_is_refused",
        direction="reinstates-skip",
        note="anchored on the call, not on the parser: the plural row rewrites the parser's body",
    ),
    "plural-claim-directive-read": Row(
        name="plural-claim-directive-read",
        module="deixon_engine.guard.jit",
        old='''    from ..tla.cfg import read_cfg
    return read_cfg(cfg_text).declared()
''',
        new=r'''    declared: list[str] = []
    for line in cfg_text.splitlines():
        parts = line.replace("\\", " ").split()
        if parts and parts[0] in ("INVARIANT", "INVARIANTS", "PROPERTY"):
            declared.extend(p for p in parts[1:] if p not in declared)
    return declared
''',
        case=case_claims_cover_every_declaration,
        test="test_every_declared_property_is_asked_for_a_claim",
        direction="reinstates-skip",
        note="the line-based reader it replaced, which knew neither PROPERTIES nor a multi-line block",
    ),
    "history-pointer-reset-refused": Row(
        name="history-pointer-reset-refused",
        module="deixon_engine.guard.jit",
        old='''    try:
        return int(latest.read_text().strip())
    except FileNotFoundError:
        return 0
    except ValueError:
        raise RegistryFormatRefused(f"{hdir.name}/LATEST is not a number: repair it, or remove it and the "
                                    "history it points at, before this approval is appended -- an approval "
                                    "written over a pointer it cannot read loses the record it named") from None
''',
        new='''    try:
        return int(latest.read_text().strip())
    except (OSError, ValueError):
        return 0                                     # the fail-open branch: an unreadable pointer is zero
''',
        case=case_history_pointer_refused,
        test="test_the_history_pointer_is_refused_and_not_reset",
        direction="reinstates-skip",
        note="the reset that also swallowed a missing file, which must stay 0",
    ),
    "confirmation-line-skip-refused": Row(
        name="confirmation-line-skip-refused",
        module="deixon_engine.security.admission",
        old='''        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(Path(root), p)} line {n} is not JSON ({exc}): a confirmation that "
                          "cannot be read is refused, never dropped") from exc
''',
        new='''        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue                                 # the fail-open branch: the line is dropped
''',
        case=case_confirmations_refused,
        test="test_a_malformed_confirmation_line_is_refused",
        direction="reinstates-skip",
    ),
    "manifest-skip-refused": Row(
        name="manifest-skip-refused",
        module="deixon_engine.security.admission",
        old='''        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(root, p)} is not JSON ({exc}): a security manifest that cannot be "
                          "read is refused, never skipped -- it may pin this module") from exc
''',
        new='''        except json.JSONDecodeError:
            continue                                 # the fail-open branch: the manifest is skipped
''',
        case=case_manifest_refused,
        test="test_a_malformed_manifest_beside_a_spec_is_refused",
        direction="reinstates-skip",
    ),
    "revisits-skip-refused": Row(
        name="revisits-skip-refused",
        module="deixon_engine.skeleton.regen",
        old='''    try:
        recs = json.loads(text)
    except ValueError as exc:
        raise RegenRefused(f"{path.name} is not JSON (line {getattr(exc, 'lineno', '?')}): entries may "
                           "stand in it, so it is refused rather than read as none -- repair it, or remove "
                           "it if no element is really pending") from exc
''',
        new='''    try:
        recs = json.loads(text)
    except ValueError:
        return []                                    # the fail-open branch: an unreadable store reads as none
''',
        case=case_revisits_refused,
        test="test_a_malformed_revisit_store_is_refused",
        direction="reinstates-skip",
        note="the missing-file branch is kept: no store beside a spec is still no pending revisit",
    ),
    "revisits-oserror-skip-refused": Row(
        name="revisits-oserror-skip-refused",
        module="deixon_engine.skeleton.regen",
        old='''    except OSError as exc:
        raise RegenRefused(f"{path.name} cannot be read ({exc.strerror or type(exc).__name__}): repair it, or "
                           "remove it, before a regen or a check writes beside this spec") from exc
''',
        new='''    except OSError:
        return []                                    # the fail-open branch: an unreadable store is no store
''',
        case=case_revisits_unreadable_refused,
        test="test_a_revisit_store_that_cannot_be_read_is_refused",
        direction="reinstates-skip",
        note="anchored on the OSError branch: the row above anchors on the not-JSON one",
    ),
    "deadlock-switch-coercion-refused": Row(
        name="deadlock-switch-coercion-refused",
        module="deixon_engine.tla.cfg",
        old='''        elif key == "CHECK_DEADLOCK":
            if tok not in ("TRUE", "FALSE"):
                raise Refusal(f"{where}line {line}: CHECK_DEADLOCK takes TRUE or FALSE, not {tok!r}: TLC's "
                              "config parser reads the value in capitals")
            cfg.check_deadlock = tok == "TRUE"
''',
        new='''        elif key == "CHECK_DEADLOCK":
            cfg.check_deadlock = tok.upper() == "TRUE"      # the fail-open branch: coerced to a bool
''',
        case=case_cfg_switch_refused,
        test="test_an_unreadable_deadlock_switch_is_refused",
        direction="reinstates-skip",
    ),
    "unknown-directive-refused": Row(
        name="unknown-directive-refused",
        module="deixon_engine.tla.cfg",
        old='''        if key is None:
            raise Refusal(f"{where}line {line}: '{tok}' is not a TLC directive: a directive the parser "
                          "does not know is refused, never dropped")
''',
        new='''        if key is None:
            i += 1                                   # the fail-open branch: the directive is dropped
            continue
''',
        case=case_cfg_unknown_directive_refused,
        test="test_a_directive_the_parser_does_not_know_is_refused",
        direction="reinstates-skip",
        note="anchored on the walk's directive position: the deadlock row anchors on its value read",
    ),
    "cfg-file-named-refused": Row(
        name="cfg-file-named-refused",
        module="deixon_engine.tla.cfg",
        old='''    p = Path(path)
    return read_cfg(p.read_text(), name=p.name)
''',
        new='''    p = Path(path)
    return read_cfg(p.read_text())            # the fail-open branch: the refusal names no file
''',
        case=case_cfg_named_file_refused,
        test="test_a_cfg_refusal_names_the_file_and_the_line",
        direction="reinstates-skip",
        note="the reader that could not say which cfg it refused, in a tree of a hundred of them",
    ),
    "lint-scanner-stray-cfg-refused": Row(
        name="lint-scanner-stray-cfg-refused",
        module="deixon_engine.lints.tla",
        old='''        try:
            out[p] = load_cfg(p)
        except (OSError, ValueError, UnicodeDecodeError, Refusal):
            continue
''',
        new='''        try:
            out[p] = load_cfg(p)
        except (OSError, ValueError, UnicodeDecodeError):
            continue                                 # the fail-open branch: the refusal escapes the walk
''',
        case=case_lint_scanner_skips_a_stray_cfg,
        test="test_the_lints_skip_a_stray_cfg_beside_a_spec",
        direction="reinstates-skip",
        note="this row re-instates the throw a scan used to make, not a skip: a file that is not a cfg of "
             "the tree took the module's whole lint with it",
    ),
    "survey-scanner-stray-cfg-refused": Row(
        name="survey-scanner-stray-cfg-refused",
        module="deixon_engine.survey.report",
        old='''        for cfg in sorted(d.glob("*.cfg")):
            try:
                conf = load_cfg(cfg)
            except (OSError, UnicodeDecodeError, Refusal):
                continue
''',
        new='''        for cfg in sorted(d.glob("*.cfg")):
            try:
                conf = load_cfg(cfg)
            except (OSError, UnicodeDecodeError):
                continue                             # the fail-open branch: the refusal escapes the walk
''',
        case=case_survey_scanner_skips_a_stray_cfg,
        test="test_the_first_look_pairs_a_stray_cfg_with_nothing",
        direction="reinstates-skip",
        note="the first-look's pairing, whose walk reads every cfg in a spec's folder",
    ),
    "manifest-order-read-refused": Row(
        name="manifest-order-read-refused",
        module="deixon_engine.security.admission",
        old='''        manifests.append((p, data))
    for p, data in manifests:
''',
        new='''        manifests.append((p, data))
        if (data.get("model") or {}).get("module") == stem:
            return run(root, p.stem, spec=spec, cfg=cfg, actor="confirm_counterexample")
    for p, data in manifests:
''',
        case=case_manifest_seen_before_one_pins,
        test="test_a_manifest_sorted_after_the_one_that_pins_still_refuses",
        direction="reinstates-skip",
        note="the early return: the first manifest that pins returns, so a malformed one later is unread",
    ),
    "manifest-oserror-skip-refused": Row(
        name="manifest-oserror-skip-refused",
        module="deixon_engine.security.admission",
        old='''        except OSError as exc:
            raise Refusal(f"{_named(root, p)} cannot be read ({exc.strerror or type(exc).__name__}): a "
                          "security manifest that cannot be read is refused, never skipped -- it may "
                          "pin this module") from exc
''',
        new='''        except OSError:
            continue                                 # the fail-open branch: an unreadable manifest is skipped
''',
        case=case_manifest_unreadable_refused,
        test="test_a_manifest_that_cannot_be_read_is_refused",
        direction="reinstates-skip",
        note="anchored on the OSError branch: the manifest row above anchors on the not-JSON one",
    ),
    "approve-pointer-read-first": Row(
        name="approve-pointer-read-first",
        module="deixon_engine.guard.jit",
        old='''    _history_pointer(store.parent / (store.name + ".history"))
    reg = registry_for(repo)
''',
        new='''    reg = registry_for(repo)
''',
        case=case_approve_pointer_refused_before_write,
        test="test_an_approval_reads_the_pointer_before_it_writes",
        direction="reinstates-skip",
        note="the pointer read put back where it was found: at the end, after the store had been rewritten",
    ),
    "asked-line-skip-refused": Row(
        name="asked-line-skip-refused",
        module="deixon_engine.elicitations",
        old='''        try:
            r = json.loads(line)
        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(root, p)} line {n} is not JSON ({exc}): a question asked must not "
                          "vanish from the record") from exc
''',
        new='''        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue                                 # the fail-open branch: the line is dropped
''',
        case=case_asked_refused,
        test="test_a_malformed_asked_line_is_refused",
        direction="reinstates-skip",
    ),
    "disposition-line-untyped-refused": Row(
        name="disposition-line-untyped-refused",
        module="deixon_engine.findings.store",
        old='''            try:
                out.append(json.loads(ln))
            except ValueError as exc:
                raise Refused(f"{self.path.name} line {n} is not JSON ({exc}): a ruling that cannot "
                              "be read is refused, never dropped") from exc
''',
        new='''            out.append(json.loads(ln))           # the fail-open branch: a bare JSONDecodeError reaches the caller
''',
        case=case_disposition_refused,
        test="test_a_malformed_disposition_line_is_the_stores_own_refusal",
        direction="reinstates-skip",
    ),
    "approve-catch-deleted": Row(
        name="approve-catch-deleted",
        module="deixon_engine.mcp.server",
        old='''        except Refusal as exc:
            # Here, not for the floor: ``_refusal`` closes the call's run, and the run dir it names belongs
            # in this body. The tool's floor (``that_refuses``) sits *outside* ``_needs_run``, which has
            # already closed the run and reset the binding by the time an exception reaches it -- so the
            # floor's ``_refusal`` finds no run to close and answers the reason alone, dropping the
            # ``run_dir``/``run_dir_kept`` a store or a pointer nothing can read must still name.
            return _refusal(exc)
''',
        new="",                                   # the deletion: the floor answers it, without the run
        case=case_approve_refusal_names_the_run,
        test="test_golden_approve_refusal_names_and_keeps_the_run_it_closed",
        direction="reinstates-skip",
        note="the deleted catch: the floor still answers a body, so only the run dir's absence shows it",
    ),
}


#: The loader's own counter, so two copies of one module never collide in ``sys.modules``.
_SERIAL = itertools.count()


def _source(module: str) -> str:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin, f"{module} has no source file to patch"
    return Path(spec.origin).read_text(encoding="utf-8")


def _load(module: str, source: str, workspace: Path):
    """``source`` imported as ``module``, under a unique name inside its own package.

    A relative import in the copy resolves exactly as the real module's do, and nothing reloads the real
    module -- so a case run against the copy exercises the patched lines and nothing else."""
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


def _outcome(case: Callable, mod, workspace: Path) -> BaseException | None:
    try:
        case(mod, workspace)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def _strict_xfail(test_name: str) -> bool:
    fn = getattr(_HERE, test_name, None)
    assert fn is not None, f"the row names {test_name!r}, which this module does not define"
    return any(m.name == "xfail" and m.kwargs.get("strict") is True for m in getattr(fn, "pytestmark", []))


def _measure(row: Row, workspace: Path) -> tuple[bool, str]:
    source = _source(row.module)
    hits = source.count(row.old)
    if hits != 1:
        return False, f"the patch matches {row.module}'s source {hits} times, not once"

    healthy = _load(row.module, source, workspace)
    try:
        got = _outcome(row.case, healthy, workspace)
    finally:
        _unload(healthy)

    if row.direction == "reinstates-skip":
        if got is not None:
            return False, f"the case does not pass on the shipped source: {type(got).__name__}: {got}"
        if _strict_xfail(row.test):
            return False, (f"{row.test} is marked xfail, so this row -- which reinstates a skip the shipped "
                           f"code does not have -- cannot redden it")
    else:
        if got is None:
            return False, (f"the case passes on the shipped source, so {row.test} has no strict xfail for this "
                           f"row to turn green")
        if not _strict_xfail(row.test):
            return False, (f"{row.test} is not marked xfail(strict=True), so this row -- which removes a skip "
                           f"the case complains about -- would not be reported as the case's own failure")

    mutant = _load(row.module, source.replace(row.old, row.new), workspace)
    try:
        patched = _outcome(row.case, mutant, workspace)
    finally:
        _unload(mutant)

    if row.direction == "reinstates-skip":
        if patched is None:
            return False, "the case still passes under the patch, so the row is not a gate"
        return True, f"{type(patched).__name__} under the patch"
    if patched is not None:
        return False, f"the case still fails under the patch: {type(patched).__name__}: {patched}"
    return True, "the case passes under the patch (its strict xfail would XPASS)"


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_each_row_replays_and_reddens_the_case_it_names(name, tmp_path):
    row = MUTATIONS[name]
    bit, detail = _measure(row, tmp_path)
    assert bit, f"{name} does not bite: {detail}"


def test_the_reinstating_row_is_the_first_one_and_every_row_names_a_real_case():
    assert next(iter(MUTATIONS)) == ROW_NAME, "the class's own row must be first: it reinstates the skip"
    cases = {id(row.case) for row in MUTATIONS.values()}
    assert len(cases) == len(MUTATIONS), "two rows share a case, so one of them cannot be measured apart"
    # One row per malformed-entry case, and no case without one: the module's case bodies are the rowed ones
    # plus the controls, whose names all end in ``_read``. A case added without its row fails here.
    rowed = {row.case.__name__ for row in MUTATIONS.values()}
    bodies = {n for n in dir(_HERE) if n.startswith("case_") and not n.endswith("_read")}
    assert bodies == rowed, f"cases without a row: {sorted(bodies - rowed)}; rows without a case: {sorted(rowed - bodies)}"
    for name, row in MUTATIONS.items():
        assert name == row.name
        assert getattr(_HERE, row.test, None) is not None, f"{name} names no test this module defines"
        assert row.direction in ("reinstates-skip", "removes-skip"), name
    assert sum(row.direction == "reinstates-skip" for row in MUTATIONS.values()) >= 1, \
        "a row must put a skip back where the shipped code refuses"


def test_no_row_rewrites_another_rows_anchor():
    """A row's ``old`` text must survive every other row's patch, so no two rows are anchored together.

    Two rows that anchor on overlapping text in one module are coupled: landing the wider fix rewrites the
    narrower row's anchor, and the narrower row's test then fails with "the patch matches ... 0 times" beside
    the expected XPASS -- the right alarm, read as the wrong one. Rows in different modules cannot collide,
    and rows in one module are measured here on the shipped source."""
    sources = {m: _source(m) for m in {row.module for row in MUTATIONS.values()}}
    for a, b in itertools.combinations(MUTATIONS.values(), 2):
        if a.module != b.module:
            continue
        assert a.old not in b.old and b.old not in a.old, (
            f"{a.name} and {b.name} anchor on overlapping text in {a.module}: one cannot be patched without "
            f"rewriting the other's anchor")
        for one, other in ((a, b), (b, a)):
            # ``_measure`` reports a row that matches zero times itself; what is measured here is the other
            # row's patch taking a match away, which is what made landing one fix look like two failures.
            after = sources[one.module].replace(other.old, other.new)
            assert after.count(one.old) == sources[one.module].count(one.old), (
                f"{other.name} rewrites {one.name}'s anchor in {one.module}: landing that fix leaves the row "
                f"matching {after.count(one.old)} times where it matches {sources[one.module].count(one.old)} "
                f"today, so its test fails with 'matches ... times, not once' beside the neighbour's XPASS")


def test_a_question_the_log_cannot_read_is_refused(tmp_path):
    """A malformed line in the question log is refused by name, not skipped: a question that cannot be read is one the
    engine cannot answer, and a silent skip would make it vanish from the record."""
    from deixon_engine.refine.questions import QuestionLog, QuestionRefused
    root = tmp_path / "t"; (root / ".deixon").mkdir(parents=True)
    (root / ".deixon" / "questions.jsonl").write_text('{"q": 1}\nnot json\n')
    with pytest.raises(QuestionRefused, match=r"questions\.jsonl line 2"):
        QuestionLog(root)._events()
