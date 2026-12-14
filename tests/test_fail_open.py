"""The fail-open fault class: a store or a spec the engine reads must never skip a malformed entry silently.

A reader that drops a line it cannot parse turns "this state is unreadable" into "this state says
nothing", and every gate downstream then reads the absence as an answer. The class is one shape --
*the answer to a malformed entry is the silence that follows it* -- and it is per-site: each reader
here has its own malformed fixture, its own call, and an assertion on the engine's own named refusal
(or on the store's own refusal type), never on "it did not raise".

Thirteen malformed entries are named, one case each, each driving the function the tool itself calls
(``tla/cfg.py:read_cfg`` is driven by two of them: the directive walk and the ``CHECK_DEADLOCK`` value):

* ``guard/jit.py:read_registry_store``      -- the golden store's ``LATEST`` pointer (refuses today).
* ``guard/jit.py:property_claims``          -- the cfg's own claim parser: the plural ``PROPERTIES``
                                              keyword is not among the three it knows, so a property the
                                              checker checks is one the review asks no claim for. It is
                                              also line-based, so a multi-line block yields no claim at
                                              all and a trailing comment yields junk names (the case's
                                              reason says so: adding the one word closes neither).
* ``deploy/answers.py:QuestionAnswers._load`` -- ``.deixon/answers.json`` (refuses today).
* ``deploy/answers.py:load_answers_file``   -- ``.deixon/answers.yaml`` (refuses today).
* ``review/bothsides.py:diff_check_slice``  -- a side's cfg naming no property to compare (refuses today).
* ``guard/jit.py:snapshot_file_history``    -- the same ``LATEST`` pointer, read a second way: silently
                                              reset to zero and overwritten.
* ``security/admission.py:_confirmations``  -- ``.deixon/confirmations.jsonl``: the line is dropped.
* ``security/admission.py:for_module``      -- a slice's security manifest that is not JSON: skipped, so
                                              the slice reads as having no admission at all.
* ``skeleton/regen.py:pending_revisits``    -- ``revisits.json`` beside a spec: unreadable reads as none,
                                              and a check that refuses while entries stand stands on nothing.
* ``tla/cfg.py:read_cfg`` (118-119)         -- a ``PROPERTY``/``INVARIANT`` directive with no name on its
                                              line leaves the keyword pending, so the walk absorbs the
                                              next line: an unknown directive reads as a declared name,
                                              and the claim list and the checker both take names the
                                              author never wrote.
* ``tla/cfg.py:read_cfg`` (125)             -- a cfg directive value nothing can read is silently
                                              coerced (``CHECK_DEADLOCK MAYBE`` reads as FALSE).
* ``elicitations.py:asked``                 -- ``.deixon/asked.jsonl``: the line is dropped.
* ``findings/store.py:DispositionLog.lines``-- a ruling line that is not JSON raises a bare
                                              ``JSONDecodeError``, not the store's own ``Refused``.

The four readers that refuse today pass; the other nine cases are ``xfail(strict=True)`` naming the
site. Eight of the nine are a reader that skips the entry it cannot read; the ninth, the finding store's
disposition log, is loud but untyped -- a bare ``JSONDecodeError`` where the store's own ``Refused`` is
owed -- so the count of silent skips is eight, not nine. The day a fix lands, its marker becomes an
XPASS, which is a failure: the marker must go and the case becomes the shipped assertion. A neighbour's
row may be anchored on the lines the fix rewrites, in which case that row is re-anchored with it, or its
row test fails with "matches 0 times"; ``test_no_row_rewrites_another_rows_anchor`` measures that no row's
patch rewrites another row's anchor today.

Anti-vacuity, one control per case: the same reader, given a well-formed entry, returns it, and the control
drives the function its case drives -- ``case_both_sides_read`` calls ``diff_check_slice``, not the
``_properties`` predicate behind the refusal -- so a reader that refused everything fails its own control.

Rule 12, executable: ``MUTATIONS`` holds one row per case. The first, ``silent-skip-reinstated``, puts
a skip back where the shipped code refuses, and must redden the case that covers it. The rest remove the
skip their case complains about -- the refusal at the site that drops the line, or the directive form its
reader does not know -- and each reddens its case the other way: the case passes under the patch,
so its strict ``xfail`` turns into an XPASS, and ``strict=True`` reports that as a failure. ``_measure``
runs both directions on the case function itself, checks the patch lands exactly once, and checks the
marker on the named test, so a row and its case cannot drift. A row is a *fix the owning module would
accept*, not just a patch that moves the case: it keeps the valid forms the corpus ships (an indented
multi-line block) and the states that are not defects (a first approval's missing pointer), which their
controls measure.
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
    """An approval history holding ``count`` snapshots, with ``LATEST`` written as ``latest`` bytes.

    ``latest=None`` is a store nothing has approved yet: the directory stands, the pointer is not there."""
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
    """``review/bothsides.py:95``: a cfg whose text names no property to compare is refused, not compared.

    The cfg here is well formed and declares only ``TypeOK``: nothing in it is unreadable, and the check
    still has nothing to compare, which is what it must say. (No directive it cannot parse is involved, so
    a cfg the parser grows stricter about cannot redden this case by refusing the file instead.)"""
    root, spec, base = _both_sides_tree(workspace / "both-sides", "INVARIANT TypeOK\n")
    with pytest.raises(Refusal, match="names no properties to compare"):
        mod.diff_check_slice(root, "HEAD", spec, base, "api")


def case_both_sides_read(mod, workspace: Path) -> None:
    """The control: the same cfg with its property named gets past the gate the refusal above is about.

    The reader is ``diff_check_slice`` itself, not the predicate behind it: a function that refused every
    cfg as naming no property would hand back the same message for both cfgs and fail here. The named cfg
    is refused later, by the bundle lookup this bare fixture cannot satisfy -- which is the point: the
    property gate let it through."""
    root, spec, base = _both_sides_tree(workspace / "both-sides", "INVARIANT TypeOK\nPROPERTY Mutex\n")
    with pytest.raises(Refusal) as refused:
        mod.diff_check_slice(root, "HEAD", spec, base, "api")
    assert "names no properties" not in str(refused.value), (
        f"a cfg naming its property was refused by the property gate: {refused.value}")


def _claims_pair(root: Path, cfg_text: str) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    spec = root / "Slice.tla"
    spec.write_text("---- MODULE Slice ----\n\\* every operation keeps the invariant\nTypeOK == TRUE\n"
                    "\\* the two operations are never in the region at once\nMutex == TRUE\n====\n")
    cfg = spec.with_suffix(".cfg")
    cfg.write_text(cfg_text)
    return spec, cfg


def case_claims_nameless_directive_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:118-119``: a ``PROPERTY``/``INVARIANT`` with no name on its line leaves the keyword
    pending, so the walk absorbs the next line. ``PROPERTY`` alone followed by ``FROBNICATE X`` reads as
    two declared properties the author never wrote, and the checker and the review's claim list both take
    them: the malformed entry is not skipped, it is *invented*.

    The refusal belongs in the cfg's own token walk, where the absorption happens, and the fixture is the
    absorbing form on purpose. A line-based fix cannot tell this from the valid multi-line block --
    ``PROPERTY`` and then an indented name, the form ``tests/fixtures/graph_sym/Scheduler.cfg`` uses and
    ``case_claims_multiline_block_read`` pins -- so a refusal keyed on "the directive's line is empty"
    would refuse a cfg the corpus ships."""
    cfg = workspace / "claims" / "Slice.cfg"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("INVARIANT TypeOK\nPROPERTY\nFROBNICATE X\n")
    with pytest.raises(Refusal, match="PROPERTY"):
        mod.read_cfg(cfg.read_text())


def case_claims_cover_every_declaration(mod, workspace: Path) -> None:
    """``guard/jit.py:340``: the plural keyword is valid cfg syntax the claim parser does not know, so a
    property declared ``PROPERTIES Mutex`` is checked and never asked for a claim.

    The assertion is the two readers of one file agreeing: every property the checker's parser declares is
    one the review's parser names. A silent skip breaks that equality and nothing else can.

    One word is not the whole gap: ``property_claims`` splits lines, so a multi-line block (the keyword,
    then the names on the lines below -- ``tests/fixtures/graph_sym/Scheduler.cfg``) yields no claim at all,
    and a name followed by a ``\\*`` comment yields the comment's words as names. Here the names sit on the
    keyword's own line, so this case is about the keyword only; the equality it asserts is still the right
    oracle for the whole gap, and a fix that rebuilds the names on ``read_cfg(...).declared()`` closes the
    three together."""
    spec, cfg = _claims_pair(workspace / "claims", "INVARIANT TypeOK\nPROPERTIES Mutex\n")
    declared = {n for n in tla_cfg.read_cfg(cfg.read_text()).declared() if n != "TypeOK"}
    assert declared <= {c["name"] for c in mod.property_claims(spec, cfg)}, "a declaration no claim was asked for"


def case_claims_read(mod, workspace: Path) -> None:
    """The control: both singular directives are read with the English claim above each definition."""
    spec, cfg = _claims_pair(workspace / "claims", "INVARIANT TypeOK\nPROPERTY Mutex\n")
    claims = {c["name"]: c["claim"] for c in mod.property_claims(spec, cfg)}
    assert claims["Mutex"] == "the two operations are never in the region at once"
    assert claims["TypeOK"] == "every operation keeps the invariant"


def case_claims_multiline_block_read(mod, workspace: Path) -> None:
    """The control for the nameless case: the keyword with its names on the lines below is read, not refused.

    This is the form ``tests/fixtures/graph_sym/Scheduler.cfg`` ships: the directive's own line is empty and
    the names are indented under it. A cfg walk that refuses "a keyword with no name on its line" without
    looking at the next line refuses this file, so the nameless case names the absorbing form instead. The
    names are the checker's parser's, which is the reader this case drives."""
    cfg = workspace / "claims" / "Slice.cfg"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("INVARIANTS\n  MaxThreePerMember\n  PaidOnceBooked\n")
    assert mod.read_cfg(cfg.read_text()).declared() == ["MaxThreePerMember", "PaidOnceBooked"]


def case_history_pointer_refused(mod, workspace: Path) -> None:
    """``guard/jit.py:669``: the same pointer read for the history is reset to zero and overwritten.

    The pointer here holds bytes no reader can read as a number. A missing pointer is a different thing --
    a store nothing has approved yet, which ``case_history_first_approval_read`` pins -- so the fix this case
    asks for refuses the non-number and leaves the absent file alone."""
    store = _history(workspace / "history", count=2, latest="not a number\n")
    hdir = store.parent / "golden.json.history"
    with pytest.raises(RegistryFormatRefused, match="LATEST"):
        mod.snapshot_file_history(store, {"properties": []})
    assert (hdir / "LATEST").read_text() == "not a number\n", "the malformed pointer was overwritten"


def case_history_pointer_read(mod, workspace: Path) -> None:
    """The control: a numeric pointer advances by one and keeps its own number."""
    store = _history(workspace / "history", count=2, latest="2\n")
    assert mod.snapshot_file_history(store, {"properties": []}) == 3
    assert (store.parent / "golden.json.history" / "LATEST").read_text().strip() == "3"


def case_history_first_approval_read(mod, workspace: Path) -> None:
    """The control: the store's first approval, with no ``LATEST`` yet, is snapshot 1 and writes the pointer.

    This is the approval a refusal on a *missing* pointer would break: the file is absent, nothing is
    malformed, and the read that cannot find it must continue from zero."""
    store = _history(workspace / "history", count=0, latest=None)
    assert mod.snapshot_file_history(store, {"properties": []}) == 1
    assert (store.parent / "golden.json.history" / "LATEST").read_text().strip() == "1"


def case_confirmations_refused(mod, workspace: Path) -> None:
    """``security/admission.py:43``: a malformed line in ``confirmations.jsonl`` is dropped, and the
    confirmation it recorded silently stops existing for the gate that reads it."""
    root = workspace / "tree"
    _state_file(root, "confirmations.jsonl", text='{"id": "conf-a"}\n{ this is not json\n')
    with pytest.raises(Refusal, match="confirmations.jsonl"):
        mod._confirmations(root)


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
    """``security/admission.py:189``: a manifest that is not JSON is skipped, so the spec it pins is
    reported as having no security admission rather than as one that cannot be read."""
    root, spec, cfg = _manifest_tree(workspace / "manifest", "{ not json\n")
    with pytest.raises(Refusal, match="Slice.json"):
        mod.for_module(root, spec, cfg)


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
    """``skeleton/regen.py:137``: an unreadable ``revisits.json`` reads as no pending revisit, and a check
    that refuses while entries stand therefore proceeds."""
    spec = workspace / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\n====\n")
    (spec.parent / "revisits.json").write_text("{ not json\n")
    with pytest.raises(mod.RegenRefused, match="revisits.json"):
        mod.pending_revisits(spec)


def case_revisits_read(mod, workspace: Path) -> None:
    """The control: a well-formed store returns its entries."""
    spec = workspace / "spec" / "Slice.tla"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---- MODULE Slice ----\n====\n")
    (spec.parent / "revisits.json").write_text(json.dumps([{"element": "Open"}]))
    assert mod.pending_revisits(spec) == [{"element": "Open"}]


def case_cfg_switch_refused(mod, workspace: Path) -> None:
    """``tla/cfg.py:125``: a ``CHECK_DEADLOCK`` value nothing can read is silently coerced to FALSE, so a
    cfg asking for the check can run with it off and nothing in the answer says the directive was lost."""
    with pytest.raises(Refusal, match="CHECK_DEADLOCK"):
        mod.read_cfg("INVARIANT Mutex\nCHECK_DEADLOCK MAYBE\n")


def case_cfg_switch_read(mod, workspace: Path) -> None:
    """The control: the two values the directive takes are read."""
    assert mod.read_cfg("CHECK_DEADLOCK TRUE\n").check_deadlock is True
    assert mod.read_cfg("CHECK_DEADLOCK FALSE\n").check_deadlock is False


def case_asked_refused(mod, workspace: Path) -> None:
    """``elicitations.py:96``: a malformed line in ``asked.jsonl`` is dropped, so a question that was
    asked reads as never having been asked."""
    root = workspace / "tree"
    _state_file(root, "asked.jsonl", text='{"kind": "question", "about": {"subject": "a"}}\n{ not json\n')
    with pytest.raises(Refusal, match="asked.jsonl"):
        mod.asked(root)


def case_asked_read(mod, workspace: Path) -> None:
    """The control: a well-formed record is returned."""
    root = workspace / "tree"
    _state_file(root, "asked.jsonl", text='{"kind": "question", "about": {"subject": "a"}, "question": "q"}\n')
    assert [r["question"] for r in mod.asked(root)] == ["q"]


def case_disposition_refused(mod, workspace: Path) -> None:
    """``findings/store.py:319``: a ruling line that is not JSON raises ``json.JSONDecodeError`` -- not a
    ``Refusal``, and not the store's own ``Refused``, so no caller can tell the store refused from a crash."""
    path = workspace / "tree" / ".deixon" / "dispositions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"fingerprint": "f1", "disposition": "fixed", "who": "a.person", "round": "r2", '
                    '"reason": "fixed"}\n{ not json\n')
    with pytest.raises(mod.Refused, match="dispositions.jsonl"):
        mod.DispositionLog(path).lines()


def case_disposition_read(mod, workspace: Path) -> None:
    """The control: well-formed ruling lines are returned, in order."""
    path = workspace / "tree" / ".deixon" / "dispositions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"fingerprint": "f1", "round": "r2"}\n{"fingerprint": "f2", "round": "r2"}\n')
    assert [r["fingerprint"] for r in mod.DispositionLog(path).lines()] == ["f1", "f2"]


# ------------------------------------------------------------------------------------------ the tests
#
# The four readers that refuse today pass. The other nine cases are strict xfails naming the site, the line
# and what it does instead of refusing: eight sites skip the entry, and the finding store's disposition log
# is the ninth -- loud, but with a bare JSONDecodeError where its own Refused is owed. An xfail that XPASSes
# fails the run, which is how a landed fix is noticed.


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


@pytest.mark.xfail(strict=True,
                   reason="src/deixon_engine/tla/cfg.py:118-119 leaves a PROPERTY/INVARIANT with no name on "
                          "its line pending, so the walk absorbs the line beneath it: 'PROPERTY' then "
                          "'FROBNICATE X' reads as two declared properties nobody wrote. A missing name is "
                          "not the whole gap, and neither is this site: guard/jit.py:property_claims splits "
                          "lines, so a multi-line block (tests/fixtures/graph_sym/Scheduler.cfg) yields no "
                          "claim at all and a name with a trailing \\* comment yields the comment's words as "
                          "names, so a fix here must keep the indented form valid and the claim list must be "
                          "rebuilt on read_cfg(...).declared() before the claims match the declarations")
def test_a_nameless_claim_directive_is_refused(tmp_path):
    case_claims_nameless_directive_refused(tla_cfg, tmp_path)


@pytest.mark.xfail(strict=True,
                   reason="src/deixon_engine/guard/jit.py:340 knows INVARIANT, INVARIANTS and PROPERTY; "
                          "PROPERTIES is the one of the four the tuple is missing (all four are keywords in "
                          "tla/cfg.py), so a property declared PROPERTIES is checked and never claimed. "
                          "Adding that one word does not close this case's gap: property_claims splits "
                          "lines, so a multi-line block -- the keyword then the names below it, the form "
                          "tests/fixtures/graph_sym/Scheduler.cfg uses -- yields no claim at all, and "
                          "'INVARIANT A \\* a note' yields '*', 'a' and 'note' as names")
def test_every_declared_property_is_asked_for_a_claim(tmp_path):
    case_claims_cover_every_declaration(jit, tmp_path)


def test_both_claim_directives_are_read_with_their_claim(tmp_path):
    case_claims_read(jit, tmp_path)


def test_a_multiline_block_of_names_is_read(tmp_path):
    case_claims_multiline_block_read(tla_cfg, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/guard/jit.py:669 resets a history pointer it "
                                       "cannot read as a number to zero and overwrites it instead of "
                                       "refusing it")
def test_the_history_pointer_is_refused_and_not_reset(tmp_path):
    case_history_pointer_refused(jit, tmp_path)


def test_a_well_formed_history_pointer_is_read(tmp_path):
    case_history_pointer_read(jit, tmp_path)


def test_the_first_approval_writes_the_history_pointer(tmp_path):
    case_history_first_approval_read(jit, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/security/admission.py:43 drops a malformed "
                                       "confirmations.jsonl line instead of refusing it")
def test_a_malformed_confirmation_line_is_refused(tmp_path):
    case_confirmations_refused(admission, tmp_path)


def test_a_well_formed_confirmation_line_is_read(tmp_path):
    case_confirmations_read(admission, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/security/admission.py:189 skips a manifest that "
                                       "is not JSON, so its slice reads as having no admission")
def test_a_malformed_manifest_beside_a_spec_is_refused(tmp_path):
    case_manifest_refused(admission, tmp_path)


def test_a_well_formed_manifest_is_found(tmp_path):
    case_manifest_read(admission, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/skeleton/regen.py:137 reads an unreadable "
                                       "revisits.json as no pending revisit instead of refusing it")
def test_a_malformed_revisit_store_is_refused(tmp_path):
    case_revisits_refused(regen, tmp_path)


def test_a_well_formed_revisit_store_is_read(tmp_path):
    case_revisits_read(regen, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/tla/cfg.py:125 coerces an unreadable "
                                       "CHECK_DEADLOCK value to FALSE instead of refusing it")
def test_an_unreadable_deadlock_switch_is_refused(tmp_path):
    case_cfg_switch_refused(tla_cfg, tmp_path)


def test_both_deadlock_switch_values_are_read(tmp_path):
    case_cfg_switch_read(tla_cfg, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/elicitations.py:96 drops a malformed asked.jsonl "
                                       "line instead of refusing it")
def test_a_malformed_asked_line_is_refused(tmp_path):
    case_asked_refused(elicitations, tmp_path)


def test_a_well_formed_asked_line_is_read(tmp_path):
    case_asked_read(elicitations, tmp_path)


@pytest.mark.xfail(strict=True, reason="src/deixon_engine/findings/store.py:319 raises json.JSONDecodeError "
                                       "for a malformed ruling line, not the store's own Refused")
def test_a_malformed_disposition_line_is_the_stores_own_refusal(tmp_path):
    case_disposition_refused(findings_store, tmp_path)


def test_a_well_formed_disposition_line_is_read(tmp_path):
    case_disposition_read(findings_store, tmp_path)


# ------------------------------------------------------------------------------------- rule 12: the rows
#
# One row per case, each a textual patch over the module the case drives, replayed by ``_measure``: the patch
# must land exactly once, and the case must answer both ways -- passing on the shipped source and failing under
# the patch when the row reinstates a skip, or the reverse when the row is the refusal the case asks for. The
# second direction reddens a strict xfail by turning it green, which pytest reports as a failure.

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
        module="deixon_engine.tla.cfg",
        old=r'''    tokens = re.findall(r"<-|=|\{[^}]*\}|<<[^>]*>>|[^\s=]+", _strip(text))
    i, key = 0, None
    while i < len(tokens):
        t = tokens[i]
        if t in _KEYWORDS:
            key = _CANON.get(t, t)
            i += 1
            continue
''',
        new=r'''    body = _strip(text)
    found = list(re.finditer(r"<-|=|\{[^}]*\}|<<[^>]*>>|[^\s=]+", body))
    opens_line = {m.start() for m in re.finditer(r"(?m)^\S", body)}
    tokens = [m.group(0) for m in found]
    i, key = 0, None
    while i < len(tokens):
        t = tokens[i]
        if t in _KEYWORDS:
            key = _CANON.get(t, t)
            i += 1
            continue
        if found[i].start() in opens_line and key in ("INVARIANT", "PROPERTY"):
            from ..errors import Refusal
            raise Refusal(f"{key} names no property: {t!r} opens a line and is no cfg directive, so "
                          f"{key} would absorb it and {t!r} would read as a declared name")
''',
        case=case_claims_nameless_directive_refused,
        test="test_a_nameless_claim_directive_is_refused",
        direction="removes-skip",
        note="one indented line under the keyword stays valid: that is the multi-line block, not this; an "
             "unknown directive elsewhere in the walk is still dropped, which is another row's subject",
    ),
    "plural-claim-directive-read": Row(
        name="plural-claim-directive-read",
        module="deixon_engine.guard.jit",
        old='''        if parts and parts[0] in ("INVARIANT", "INVARIANTS", "PROPERTY"):
''',
        new='''        if parts and parts[0] in ("INVARIANT", "INVARIANTS", "PROPERTY", "PROPERTIES"):
''',
        case=case_claims_cover_every_declaration,
        test="test_every_declared_property_is_asked_for_a_claim",
        direction="removes-skip",
        note="adds the missing word only: the line-based parse still loses a multi-line block",
    ),
    "history-pointer-reset-refused": Row(
        name="history-pointer-reset-refused",
        module="deixon_engine.guard.jit",
        old='''        try:
            current = int(latest.read_text().strip())
        except (OSError, ValueError):
            current = 0
''',
        new='''        try:
            current = int(latest.read_text().strip())
        except FileNotFoundError:
            current = 0                              # a store nothing has approved yet: no pointer to read
        except ValueError as exc:
            raise RegistryFormatRefused(f"{latest} is not a number ({exc})")
''',
        case=case_history_pointer_refused,
        test="test_the_history_pointer_is_refused_and_not_reset",
        direction="removes-skip",
        note="a missing pointer is a first approval, not a malformed entry: only the non-number refuses",
    ),
    "confirmation-line-skip-refused": Row(
        name="confirmation-line-skip-refused",
        module="deixon_engine.security.admission",
        old='''            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
''',
        new='''            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                from ..errors import Refusal
                raise Refusal(f"{p} is not JSONL ({exc}): a confirmation that cannot be read is refused, "
                              "never dropped") from exc
''',
        case=case_confirmations_refused,
        test="test_a_malformed_confirmation_line_is_refused",
        direction="removes-skip",
    ),
    "manifest-skip-refused": Row(
        name="manifest-skip-refused",
        module="deixon_engine.security.admission",
        old='''        try:
            data = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
''',
        new='''        try:
            data = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            from ..errors import Refusal
            raise Refusal(f"{p} is not JSON ({exc}): a manifest that cannot be read is refused, never "
                          "skipped") from exc
''',
        case=case_manifest_refused,
        test="test_a_malformed_manifest_beside_a_spec_is_refused",
        direction="removes-skip",
    ),
    "revisits-skip-refused": Row(
        name="revisits-skip-refused",
        module="deixon_engine.skeleton.regen",
        old='''    try:
        recs = json.loads(_revisits_path(spec).read_text())
    except (OSError, ValueError):
        return []
''',
        new='''    try:
        recs = json.loads(_revisits_path(spec).read_text())
    except OSError:
        return []
    except ValueError as exc:
        raise RegenRefused(f"{_revisits_path(spec)} is not JSON ({exc}): entries may stand in it") from exc
''',
        case=case_revisits_refused,
        test="test_a_malformed_revisit_store_is_refused",
        direction="removes-skip",
    ),
    "deadlock-switch-coercion-refused": Row(
        name="deadlock-switch-coercion-refused",
        module="deixon_engine.tla.cfg",
        old='''        elif key == "CHECK_DEADLOCK":
            cfg.check_deadlock = t.upper() == "TRUE"
''',
        new='''        elif key == "CHECK_DEADLOCK":
            if t.upper() not in ("TRUE", "FALSE"):
                from ..errors import Refusal
                raise Refusal(f"CHECK_DEADLOCK takes TRUE or FALSE, not {t!r}")
            cfg.check_deadlock = t.upper() == "TRUE"
''',
        case=case_cfg_switch_refused,
        test="test_an_unreadable_deadlock_switch_is_refused",
        direction="removes-skip",
    ),
    "asked-line-skip-refused": Row(
        name="asked-line-skip-refused",
        module="deixon_engine.elicitations",
        old='''        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
''',
        new='''        try:
            r = json.loads(line)
        except json.JSONDecodeError as exc:
            from .errors import Refusal
            raise Refusal(f"{p} is not JSONL ({exc}): a question asked must not vanish from the record") from exc
''',
        case=case_asked_refused,
        test="test_a_malformed_asked_line_is_refused",
        direction="removes-skip",
    ),
    "disposition-line-untyped-refused": Row(
        name="disposition-line-untyped-refused",
        module="deixon_engine.findings.store",
        old='''        return [json.loads(ln) for ln in self.path.read_text().splitlines() if ln.strip()]
''',
        new='''        try:
            return [json.loads(ln) for ln in self.path.read_text().splitlines() if ln.strip()]
        except ValueError as exc:
            raise Refused(f"{self.path} is not JSONL ({exc})") from exc
''',
        case=case_disposition_refused,
        test="test_a_malformed_disposition_line_is_the_stores_own_refusal",
        direction="removes-skip",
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
