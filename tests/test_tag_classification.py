"""Tag classification: ``@unclassifiable`` is a kind the author gives, and a Go mutex is named by its holder.

Two fixes, one file, each measured against the code it changes and each replayed as a reversion at the bottom
(``MUTATIONS``, fleet rule 12 in ``roles/README.md``).

**1. ``@unclassifiable: <why>`` was inert.** The tag parsed, the lint named it in a kind conflict, and then nothing
read it: a variable carrying it was "unclassified", so the confirmation answered with the CLASSIFY instruction instead
of the author's own words. Now ``Tags.empty()`` counts it (``trace/tags.py``), ``TlaModule.variable_kinds`` gives it
the kind ``unclassifiable`` when the reason is not blank (``tla/text.py``), the effects of a step that writes it are
**uncertain** — never a pass — and quote the author (``confirm.py``; ``confirm_java.py`` for the query path), the
report says which variables cannot be checked and why, and the lint refuses a blank reason
(``TAG-UNCLASSIFIABLE-EMPTY``).

**2. A Go mutex could not be cited.** The facts name a mutex by its holder (``mutex:Ledger.guard``, ``mutex:gate``),
but the lint knew only Java's ``monitor:`` form, so ``@code mutex:Ledger.guard`` was refused as stale and a holder
variable could not be classified at all. ``skeleton/tagged_forms.py`` now accepts ``mutex:<holder>`` in a Go tree, and
``GoQueries.lock_id`` maps a holder written without its package (``mutex:Pool.mu``) to the one lock id that ends in it,
so the lock naming the skill documents is the one the quirk-free code takes. An id written in full is that lock even
when another lock's holder ends in it (``mutex:gate`` is not ``mutex:other.gate``), and a holder two structs share
(``mutex:guard``) leaves a step **uncertain**, not a ``mismatch``: the name does not say which lock is meant.

**3. The excuse's report line never reached the query path's verdict.** ``confirm_java.py`` (Java and Go) took
``Confirmation.uncertain`` from the list *before* appending the ``@unclassifiable`` line, so an excused variable that no
step writes left the verdict ``confirmed`` with ``uncertain: []`` — the shape ``confirm.py`` refuses. It builds
``unsure`` after the append now, as the Python path does, and both shapes are tested here
(``test_a_go_excused_variable_a_step_writes_is_uncertain_on_the_query_path`` against
``test_a_go_excused_variable_no_step_writes_is_never_confirmed``).

The fixtures are read, never imported or run: ``tests/fixtures/tagmark`` (Python, one unsynchronised counter) and
``tests/fixtures/go/taghold`` (Go, a mutex in a struct field taken in two orders, and one in a package variable).
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

TAGMARK = Path(__file__).parent / "fixtures" / "tagmark"
TAGHOLD = Path(__file__).parent / "fixtures" / "go" / "taghold"

REASON = "no tag form reaches the tally the worker keeps"

# The tag under test on the declaration of ``total``; the two controls replace it.
EXCUSED = f"@unclassifiable: {REASON}"
GHOST = "@ghost"
UNTAGGED = "how many writes"                      # a comment that classifies nothing

PY_SPEC = r"""---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \* {total_tag}
    total,
    \* @ghost
    tmp,
    \* @ghost
    pc

Threads == {{"a", "b"}}

vars == <<total, tmp, pc>>

TypeOK == /\ total \in 0..2
          /\ tmp \in [Threads -> 0..2]
          /\ pc \in [Threads -> {{"read", "write", "done"}}]

Init == /\ total = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "read"]

\* @code tagmark.ledger.Ledger.add
\* @at tagmark/ledger.py: seen = self.total within Ledger.add
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = total]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ total' = total

\* @code tagmark.ledger.Ledger.add
\* @at tagmark/ledger.py: self.total = seen + 1 within Ledger.add
Write(t) == /\ pc[t] = "write"
            /\ total' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Read(t) \/ Write(t)
        \/ Done

Spec == Init /\ [][Next]_vars

NoLostUpdate == (\A t \in Threads : pc[t] = "done") => total = 2
====
"""

PY_CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n"

# ``tests/fixtures/go/taghold/ledger.go``: ``Ledger.Deposit`` takes guard then mirror, ``Ledger.Withdraw`` the other
# way round, so two goroutines deadlock. Each step is anchored with an ``@at`` fragment; ``{guard}`` and
# ``{mirror}`` are the two holder tags under test.
GO_SPEC = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code {guard}
    heldGuard,
    \* @origin agent
    \* @code {mirror}
    heldMirror,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<heldGuard, heldMirror, pc>>

\* @origin agent
Init == heldGuard = "free" /\ heldMirror = "free"
    /\ pc = [t \in {{"a", "b"}} |-> IF t = "a" THEN "takeGuard" ELSE "takeMirror"]

\* @origin agent
\* @code Ledger.Deposit
\* @at ledger.go: "l.guard.Lock()" occurrence 1
TakeGuardA == pc["a"] = "takeGuard" /\ heldGuard = "free" /\ heldGuard' = "a"
    /\ pc' = [pc EXCEPT !["a"] = "takeMirrorA"] /\ UNCHANGED heldMirror

\* @origin agent
\* @code Ledger.Deposit
\* @at ledger.go: "l.mirror.Lock()" occurrence 1
TakeMirrorA == pc["a"] = "takeMirrorA" /\ heldMirror = "free" /\ heldMirror' = "a"
    /\ pc' = [pc EXCEPT !["a"] = "relMirrorA"] /\ UNCHANGED heldGuard

\* @origin agent
\* @code Ledger.Deposit
\* @at ledger.go: "l.mirror.Unlock()" occurrence 1
RelMirrorA == pc["a"] = "relMirrorA" /\ heldMirror = "a" /\ heldMirror' = "free"
    /\ pc' = [pc EXCEPT !["a"] = "relGuardA"] /\ UNCHANGED heldGuard

\* @origin agent
\* @code Ledger.Deposit
\* @at ledger.go: "l.guard.Unlock()" occurrence 1
RelGuardA == pc["a"] = "relGuardA" /\ heldGuard = "a" /\ heldGuard' = "free"
    /\ pc' = [pc EXCEPT !["a"] = "done"] /\ UNCHANGED heldMirror

\* @origin agent
\* @code Ledger.Withdraw
\* @at ledger.go: "l.mirror.Lock()" occurrence 2
TakeMirrorB == pc["b"] = "takeMirror" /\ heldMirror = "free" /\ heldMirror' = "b"
    /\ pc' = [pc EXCEPT !["b"] = "takeGuardB"] /\ UNCHANGED heldGuard

\* @origin agent
\* @code Ledger.Withdraw
\* @at ledger.go: "l.guard.Lock()" occurrence 2
TakeGuardB == pc["b"] = "takeGuardB" /\ heldGuard = "free" /\ heldGuard' = "b"
    /\ pc' = [pc EXCEPT !["b"] = "relGuardB"] /\ UNCHANGED heldMirror

\* @origin agent
\* @code Ledger.Withdraw
\* @at ledger.go: "l.guard.Unlock()" occurrence 2
RelGuardB == pc["b"] = "relGuardB" /\ heldGuard = "b" /\ heldGuard' = "free"
    /\ pc' = [pc EXCEPT !["b"] = "relMirrorB"] /\ UNCHANGED heldMirror

\* @origin agent
\* @code Ledger.Withdraw
\* @at ledger.go: "l.mirror.Unlock()" occurrence 2
RelMirrorB == pc["b"] = "relMirrorB" /\ heldMirror = "b" /\ heldMirror' = "free"
    /\ pc' = [pc EXCEPT !["b"] = "done"] /\ UNCHANGED heldGuard

\* @origin agent
TypeOK == heldGuard \in {{"free", "a", "b"}} /\ heldMirror \in {{"free", "a", "b"}}
    /\ pc \in [{{"a", "b"}} -> {{"takeGuard", "takeMirrorA", "relMirrorA", "relGuardA",
                                "takeMirror", "takeGuardB", "relGuardB", "relMirrorB", "done"}}]

\* @origin agent
Next == TakeGuardA \/ TakeMirrorA \/ RelMirrorA \/ RelGuardA
     \/ TakeMirrorB \/ TakeGuardB \/ RelGuardB \/ RelMirrorB

\* No deadlock freedom check: TLC must report a deadlock.
====
"""

GO_CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\n"

# A Go one-actor run whose only shared state is a variable the author excuses. ``{one}`` is the step's clause about
# ``logged``: a write (``GO_WRITES``) or none (``GO_KEEPS``). The query path's verdict must be ``uncertain`` either
# way — a step that writes an excused variable is uncertain, and one nothing writes is the report line's own reason.
GO_EXCUSED_SPEC = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @ghost
    pc,
    \* @origin agent
    \* @unclassifiable: {reason}
    logged

vars == <<pc, logged>>

\* @origin agent
Init == logged = "none" /\ pc = "one"

\* @origin agent
\* @code Ledger.Deposit
One == pc = "one"
    /\ {one}
    /\ pc' = "two"

\* @origin agent
\* @code Ledger.Withdraw
Two == pc = "two"
    /\ pc' = "done"
    /\ UNCHANGED logged

\* @origin agent
Next == One \/ Two

\* A reachability invariant, so TLC reports the counterexample these steps are read from.
Reached == pc = "one"
====
"""

GO_EXCUSED_CFG = "INIT Init\nNEXT Next\nINVARIANT Reached\n"
GO_WRITES = "logged' = \"seen\""          # ``One`` writes the excused variable
GO_KEEPS = "UNCHANGED logged"             # no step does
REASON_GO = "no tag form reaches the tally the handler logs"


# ----------------------------------------------------------------------------------------- the fixtures, once

@pytest.fixture(scope="module")
def tagmark(tmp_path_factory) -> dict:
    """``tests/fixtures/tagmark`` copied out (the check writes its specs beside the package), with its index, its
    facts, and one TLC run per tag variant, so a probe re-confirms without re-checking the model."""
    from deixon_engine.compose.check import check_module_spec
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index

    root = tmp_path_factory.mktemp("tagmark") / "tagmark"
    shutil.copytree(TAGMARK, root)
    (root / "tagmark" / ".deixon").mkdir()
    index = build_index(root)
    return {"root": root, "index": index, "facts": concurrency_facts(index), "runs": {}, "specs": {}}


def confirm_tagged(fx: dict, total_tag: str, name: str | None = None, confirm_fn=None):
    """The confirmation of the lost update on ``total``, declared with ``total_tag`` above it."""
    from deixon_engine.compose.check import check_module_spec
    from deixon_engine.confirm import confirm_counterexample

    name = name or "Tag" + str(abs(hash(total_tag)) % 10_000)
    d = fx["root"] / "tagmark" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    if name not in fx["runs"]:
        spec.write_text(PY_SPEC.format(name=name, total_tag=total_tag))
        cfg.write_text(PY_CFG)
        _, run, _ = check_module_spec(fx["index"], ("tagmark",), spec, cfg, None, falsify=False)
        assert run.outcome == "invariant" and run.violated == "NoLostUpdate", run.message
        fx["runs"][name] = run
    return (confirm_fn or confirm_counterexample)(fx["index"], fx["runs"][name], spec, cfg,
                                                  runtime="cpython-free-threaded", facts=fx["facts"])


def variable(c, name: str) -> dict:
    return next(v for v in c.variables if v["name"] == name)


def effects(c, name: str) -> list:
    return [e for e in c.effects if e.detail.get("variable") == name]


# --------------------------------------------------------------------- fix 1: the excuse, and its two controls

def test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason(tagmark):
    """The author's words are the verdict's words: the tag is no longer inert, and the variable is still never
    compared to the code (uncertain, never a pass)."""
    c = confirm_tagged(tagmark, EXCUSED, "Excused")
    assert c.verdict == "uncertain", c.reasons
    assert [e.status for e in effects(c, "total")] == ["uncertain", "uncertain"]
    for e in effects(c, "total"):
        assert REASON in e.reason and "no tag form reaches" in e.reason, e.reason
    assert any(u.startswith(f"unclassifiable variable(s) total ({REASON})") for u in c.uncertain), c.uncertain
    # the CLASSIFY instruction belongs to an unclassified variable, which this is not
    assert not any("Classifying variables" in u or "classify it on its VARIABLES" in u for u in c.uncertain)
    for e in effects(c, "total"):
        assert "Classifying variables" not in e.reason
    v = variable(c, "total")
    assert v["kind"] == "unclassifiable" and v["reason"] == REASON, v
    assert "not compared to the code" in v["note"] and "never a pass" in v["note"], v


def test_a_ghost_confirms_as_the_control(tagmark):
    """The control that says the verdict above is about the tag, not about the fixture: the same spec whose
    variable is a ghost confirms."""
    c = confirm_tagged(tagmark, GHOST, "Ghost")
    assert c.verdict == "confirmed", c.reasons
    assert variable(c, "total")["kind"] == "ghost" and not effects(c, "total")
    assert "ghost variables not compared to the code: tmp, total" in c.assumptions


def test_a_ghost_the_code_keeps_is_named_and_never_a_silent_pass(tagmark):
    """**A ``@ghost`` is not a way to make a variable unobservable.** An agent with no form for "the code does not
    write it" answers the classification question with a ghost, and a ghost is dropped from every step's
    ``changed``/``mentions``: a variable that stands for real state then passes with no word anywhere, where
    ``@unclassifiable: <why>`` leaves the verdict ``uncertain``. The confirmation names it, with the item the code
    keeps under that name and the tag to use instead -- and decides nothing (the verdict is still the tag's)."""
    c = confirm_tagged(tagmark, GHOST, "GhostHeld")
    line = next((a for a in c.assumptions if a.startswith("@ghost variable(s) total (")), "")
    assert line, c.assumptions
    assert "tagmark.ledger.Ledger.total" in line                     # the item the code keeps under that name
    assert ", and step(s) 0, 1, 2, 3 write it" in line              # this spec's steps do write it
    assert "@code" in line and "@unclassifiable" in line, line
    assert "passes unchecked" in line and "never @ghost" in line, line
    assert "tmp (" not in line, line        # the spec's own bookkeeping: the code keeps nothing under that name
    assert c.verdict == "confirmed", c.reasons      # a warning in the report, never a verdict


def test_the_classification_offer_names_all_four_kinds(tagmark):
    """The other half of the same defect: a variable with no tag at all was offered three forms, and the fourth
    (``@unclassifiable: <why>``, the honest answer when no tag form reaches the state) was not among them."""
    c = confirm_tagged(tagmark, UNTAGGED, "UntaggedForms")
    line = next(u for u in c.uncertain if u.startswith("unclassified variable(s) total"))
    for form in ("@code", "@external", "@ghost", "@unclassifiable"):
        assert form in line, (form, line)
    assert "never @ghost" in line and "bookkeeping the spec itself keeps" in line, line


def test_an_untagged_variable_keeps_the_classify_instruction(tagmark):
    """The other control: no tag at all still gets the CLASSIFY instruction, so the excuse is not a way to silence
    the question."""
    c = confirm_tagged(tagmark, UNTAGGED, "Untagged")
    assert c.verdict == "uncertain"
    line = next(u for u in c.uncertain if u.startswith("unclassified variable(s) total"))
    assert "Classifying variables" in line and "@code" in line and "@ghost" in line, line
    assert all("carries no @code, @external or @ghost tag" in e.reason for e in effects(c, "total"))
    assert variable(c, "total")["kind"] == "unclassified"


def test_the_outline_names_the_reason_and_not_untagged(tagmark):
    """``outline.py`` reads the same record: an excused variable's line carries the author's reason, because
    ``untagged`` there would say the author had said nothing."""
    from deixon_engine.outline import outline_test

    c = confirm_tagged(tagmark, EXCUSED, "Excused")
    text = outline_test(c.to_dict(), "python")
    assert f"total (unclassifiable: {REASON})" in text, text
    assert "total (unclassifiable: untagged)" not in text


def test_a_blank_reason_classifies_nothing():
    """``@unclassifiable`` with no words is not an excuse: the variable stays unclassified, and the lint says
    so (``TAG-UNCLASSIFIABLE-EMPTY``)."""
    from deixon_engine.lints.tla import lint_variable_kinds
    from deixon_engine.tla.cfg import TlcConfig
    from deixon_engine.tla.text import read_module

    for blank in ("@unclassifiable:", "@unclassifiable"):
        mod = read_module(f"---- MODULE M ----\nVARIABLES\n    \\* {blank}\n    total\nInit == TRUE\n====\n")
        assert mod.variable_kinds()["total"] == [], blank
        assert [f.code for f in lint_variable_kinds(mod, TlcConfig())] == ["TAG-UNCLASSIFIABLE-EMPTY"], blank
    mod = read_module(f"---- MODULE M ----\nVARIABLES\n    \\* {EXCUSED}\n    total\nInit == TRUE\n====\n")
    assert mod.variable_kinds()["total"] == ["unclassifiable"]
    assert lint_variable_kinds(mod, TlcConfig()) == []


def test_the_lint_counts_unclassifiable_in_a_kind_conflict():
    """A variable cannot be both classified and excused: the conflict names ``@unclassifiable`` as a kind."""
    from deixon_engine.lints.tla import lint_variable_kinds
    from deixon_engine.tla.cfg import TlcConfig
    from deixon_engine.tla.text import read_module

    mod = read_module("---- MODULE M ----\nVARIABLES\n    \\* @code tagmark.ledger.Ledger.total\n"
                      f"    \\* {EXCUSED}\n    total\nInit == TRUE\n====\n")
    (finding,) = lint_variable_kinds(mod, TlcConfig())
    assert finding.code == "TAG-KIND-CONFLICT" and "@unclassifiable" in finding.message, finding


# ------------------------------------------------------------------------------------ fix 2: the Go mutex naming

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def taghold(tmp_path_factory):
    """``tests/fixtures/go/taghold``'s index and queries, one TLC run per spec's tag variant, and a workspace for
    the spec files (never the fixture itself: the tests write no file into the tree)."""
    from deixon_engine.index.go import go_inputs
    from deixon_engine.queries import GoQueries

    return {"root": TAGHOLD, "index": go_inputs(TAGHOLD).index, "queries": GoQueries(TAGHOLD), "runs": {},
            "specs": tmp_path_factory.mktemp("taghold-specs")}


def query_confirm(confirm_fn, q, run, spec, cfg):
    """One confirmation through the query path: the shipped Go entry, or (``confirm_fn`` given) the very function a
    break-verification row loaded, so a row's reversion is what answers. Both take the same four arguments."""
    if confirm_fn is None:
        from deixon_engine.confirm_go import confirm_counterexample
        return confirm_counterexample(q, run, spec, cfg)
    from deixon_engine.queries import GMM
    return confirm_fn(q, run, spec, cfg, lang="go", memmodel=GMM,
                      kind_note="not decided for Go: the whole-call re-check is Python's")


def confirm_taghold(fx: dict, guard: str, mirror: str, name: str, queries=None, confirm_fn=None):
    """The deadlock confirmation over ``taghold``, with the two holder tags as given."""
    from deixon_engine.checker.tlc import run_tlc

    spec, cfg = fx["specs"] / f"{name}.tla", fx["specs"] / f"{name}.cfg"
    if name not in fx["runs"]:
        spec.write_text(GO_SPEC.format(name=name, guard=guard, mirror=mirror))
        cfg.write_text(GO_CFG)
        run = run_tlc(spec, cfg)
        assert run.outcome == "deadlock", run.message
        fx["runs"][name] = run
    return query_confirm(confirm_fn, queries or fx["queries"], fx["runs"][name], spec, cfg)


def confirm_excused(fx: dict, one: str, name: str, confirm_fn=None):
    """The query path's confirmation of ``GO_EXCUSED_SPEC``, with ``one`` the step's clause about the excused
    variable."""
    from deixon_engine.checker.tlc import run_tlc

    spec, cfg = fx["specs"] / f"{name}.tla", fx["specs"] / f"{name}.cfg"
    if name not in fx["runs"]:
        spec.write_text(GO_EXCUSED_SPEC.format(name=name, one=one, reason=REASON_GO))
        cfg.write_text(GO_EXCUSED_CFG)
        run = run_tlc(spec, cfg)
        assert run.outcome == "invariant" and run.violated == "Reached", run.message
        fx["runs"][name] = run
    return query_confirm(confirm_fn, fx["queries"], fx["runs"][name], spec, cfg)


def why(c, name: str) -> list:
    """The effect checks about ``name``, whatever their status (the query path records no ``variable`` detail)."""
    return [e for e in c.effects if f"writes {name}" in e.reason]


@needs_go
def test_a_go_excused_variable_a_step_writes_is_uncertain_on_the_query_path(taghold):
    """The query path answers the excuse as the Python path does: the step that writes it is uncertain, in the
    author's words, and ``variables`` says why — never a pass, never a mismatch."""
    c = confirm_excused(taghold, GO_WRITES, "ExcusedWritten")
    assert c.verdict == "uncertain", c.reasons
    mine = why(c, "logged")
    assert [e.status for e in mine] == ["uncertain"], [(e.status, e.reason) for e in mine]
    assert all(REASON_GO in e.reason for e in mine), [e.reason for e in mine]
    line = next(u for u in c.uncertain if u.startswith(f"unclassifiable variable(s) logged ({REASON_GO})"))
    assert "not compared to the code" in line and "verdict stays uncertain" in line, line
    v = variable(c, "logged")
    assert v["kind"] == "unclassifiable" and v["reason"] == REASON_GO, v


@needs_go
def test_a_go_excused_variable_no_step_writes_is_never_confirmed(taghold):
    """The shape the Python path refuses: an ``@unclassifiable`` variable no step writes still makes the verdict
    uncertain — the report's own line is the reason — and it is never ``confirmed``."""
    c = confirm_excused(taghold, GO_KEEPS, "ExcusedIdle")
    assert not why(c, "logged"), c.effects
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    assert c.evidence != "statically confirmed", c.evidence
    line = next(u for u in c.uncertain if u.startswith(f"unclassifiable variable(s) logged ({REASON_GO})"))
    assert line in c.reasons, (line, c.reasons)


@needs_go
@pytest.mark.parametrize("guard, mirror", [("mutex:Ledger.guard", "mutex:Ledger.mirror"),   # as the facts name them
                                           ("mutex:guard", "mutex:mirror")])                # the holder alone
def test_a_go_mutex_holder_confirms_the_deadlock(taghold, guard, mirror):
    """A holder variable cites the mutex, not the field it guards, and the taking step's ``@at`` window shows the
    code's ``Lock``: the ABBA deadlock over two struct fields confirms statically."""
    c = confirm_taghold(taghold, guard, mirror, "TagHold" + guard.split(":")[1].replace(".", ""))
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed", c.reasons or c.uncertain
    assert variable(c, "heldGuard")["tags"] == [guard]
    for e in effects(c, "heldGuard"):
        assert e.status == "pass" and "the code takes or releases" in e.reason, e.reason


@needs_go
def test_the_state_form_of_a_mutex_field_still_mismatches(taghold):
    """``@code Ledger.guard`` — the field itself as Python state — is not the holder: the code never writes the mutex,
    so the step is an abstraction mismatch. The new form is not a licence to tag locks as state."""
    c = confirm_taghold(taghold, "Ledger.guard", "mutex:Ledger.mirror", "TagHoldState")
    assert c.verdict == "mismatch", c.reasons
    (e,) = [x for x in c.effects if x.status == "mismatch"]
    assert "abstraction mismatch" in e.reason and "@code Ledger.guard" in e.reason, e.reason


@needs_go
def test_the_lint_accepts_a_go_mutex_holder_and_refuses_an_absent_one(taghold):
    """The lint's own question (``names_code``, which ``compose/check.py`` builds ``code_symbols`` from): the facts'
    lock naming resolves, a holder that is not in the tree does not."""
    from deixon_engine.lints.tla import lint_static
    from deixon_engine.skeleton.tagged_forms import names_code
    from deixon_engine.survey.coverage import spec_code_refs
    from deixon_engine.tla.cfg import TlcConfig
    from deixon_engine.tla.text import read_module

    def codes(ref: str) -> list[str]:
        text = ("---- MODULE Lint ----\nEXTENDS Integers\n\nVARIABLES\n"
                f"    \\* @code {ref}\n    held,\n    \\* @ghost\n    pc\n\n"
                "vars == <<held, pc>>\nInit == held = \"free\" /\\ pc = \"idle\"\nNext == UNCHANGED vars\n====\n")
        path = taghold["root"] / "Lint.tla"
        path.write_text(text)
        try:
            refs = spec_code_refs(path)
            resolved = {r for r in refs if names_code(taghold["index"], r)}
            found = lint_static(read_module(text), TlcConfig(), code_symbols=resolved)
            return [f.message for f in found if f.code == "TAG-CODE-UNKNOWN"]
        finally:
            path.unlink(missing_ok=True)

    for held in ("mutex:Ledger.guard", "mutex:guard", "mutex:gate"):
        assert codes(held) == [], held
    (refused,) = codes("mutex:Ledger.absent")
    assert "mutex:Ledger.absent" in refused and "does not contain" in refused


@needs_go
def test_a_holder_maps_to_the_one_facts_lock(taghold):
    """``GoQueries.lock_id``: the facts keep the package a lock lives in, so a holder written without it names the
    one lock that ends in it — and nothing when two locks could be meant. An id written in full is that lock, even
    when another lock's holder also ends in it."""
    q = taghold["queries"]
    assert sorted(q._locks) == ["mutex:Ledger.guard", "mutex:Ledger.mirror", "mutex:gate"]
    assert q.lock_id("mutex:Ledger.guard") == "mutex:Ledger.guard"          # already the facts' id
    assert q.lock_id("mutex:guard") == "mutex:Ledger.guard"                  # the field alone
    assert q.lock_id("mutex:gate") == "mutex:gate"                           # a package variable
    assert q.is_lock("mutex:guard") and not q.is_lock("mutex:Ledger.absent")
    assert q.lock_id("mutex:Ledger.absent") == "mutex:Ledger.absent"         # unknown: unchanged
    assert q.lock_id("Guard") == "Guard"                                     # not a mutex ref at all
    # two structs with the same field name: the holder alone is ambiguous, so it is left as written
    ambiguous = type(q)(taghold["root"])
    ambiguous._locks = {"mutex:Left.guard", "mutex:Right.guard", "mutex:gate"}
    assert ambiguous.lock_id("mutex:guard") == "mutex:guard" and not ambiguous.is_lock("mutex:guard")
    assert ambiguous.lock_id("mutex:Left.guard") == "mutex:Left.guard"
    # the exact id first: a lock whose holder merely ends in a package variable's name is not that variable
    trailing = type(q)(taghold["root"])
    trailing._locks = {"mutex:gate", "mutex:other.gate", "mutex:Ledger.mirror"}
    assert trailing.lock_candidates("mutex:gate") == {"mutex:gate"}, trailing.lock_candidates("mutex:gate")
    assert trailing.lock_id("mutex:gate") == "mutex:gate", trailing.lock_id("mutex:gate")
    assert trailing.lock_id("mutex:other.gate") == "mutex:other.gate"


@needs_go
def test_an_ambiguous_holder_is_uncertain_not_a_mismatch(taghold):
    """The charter's answer for a holder two structs share: the name does not say which lock the step takes, so the
    step is ``uncertain`` — a ``mismatch`` would claim the code never takes it. An absent holder still mismatches."""
    q = taghold["queries"]
    ambiguous = type(q)(taghold["root"])
    ambiguous._locks = {"mutex:Left.guard", "mutex:Right.guard", "mutex:Ledger.mirror"}
    c = confirm_taghold(taghold, "mutex:guard", "mutex:mirror", "AmbiguousHolder", queries=ambiguous)
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    (e,) = why(c, "heldGuard")
    assert e.status == "uncertain" and "more than one lock" in e.reason, e.reason
    assert "mutex:Left.guard" in e.reason and "mutex:Right.guard" in e.reason, e.reason
    assert not [x for x in c.effects if x.status == "mismatch"], c.reasons
    # absence is unchanged: a holder no lock answers to is still the mismatch it was
    absent = type(q)(taghold["root"])
    absent._locks = {"mutex:Ledger.mirror"}
    c = confirm_taghold(taghold, "mutex:guard", "mutex:mirror", "AbsentHolder", queries=absent)
    assert c.verdict == "mismatch", (c.verdict, c.reasons)


def test_the_skill_documents_the_go_mutex_row():
    """The form is documented where the other tag forms are, and says which state the holder variable models."""
    skill = (Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills" / "model-slice.md").read_text()
    section = skill.split("## Classifying variables", 1)[1].split("\n## ", 1)[0]
    assert "@code mutex:Struct.field" in section and "@code mutex:pkg.Var" in section, section
    assert "cites the mutex, not the field" in section


# --------------------------------------------------------------------- the break-verification replay (rule 12)

#: The modules a row may revert, by the short name rows use.
MODULES = {
    "tags": "deixon_engine.trace.tags",
    "text": "deixon_engine.tla.text",
    "confirm": "deixon_engine.confirm",
    "lints": "deixon_engine.lints.tla",
    "forms": "deixon_engine.skeleton.tagged_forms",
    "queries": "deixon_engine.queries",
    "confirm_java": "deixon_engine.confirm_java",
    "outline": "deixon_engine.outline",
}

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Mutation:
    """One row: the fix's exact source text, the text its reversion puts back, and the probe that must fail.

    ``patches`` maps short names to ``(shipped text, reverted text)``; ``None`` loads a module unpatched, which a row
    needs when the module under test binds a name from the one before it (``text`` binds ``tags``'s ``Tags``).
    """

    name: str
    patches: dict            # short name -> (shipped text found exactly once in the source, or None)
    test: str                # the named test the reversion breaks
    probe: Callable          # (mods, fixtures) -> None; its assertion failing is the measurement
    needs: tuple[str, ...] = ("tagmark",)
    expect: tuple[type, ...] = (AssertionError,)
    note: str = ""


def source_of(short: str) -> str:
    return Path(importlib.util.find_spec(MODULES[short]).origin).read_text(encoding="utf-8")


def load_chain(patches: dict, workspace: Path) -> dict[str, object]:
    """Import the named modules' (patched) source fresh, in the given order, each under a unique name inside its own
    package, and with the mutant installed under the real name while the later ones import — so a later module binds
    the earlier mutant's names exactly as it binds the real ones. ``sys.modules`` is restored afterwards."""
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, object] = {}
    saved: dict[str, object] = {}
    try:
        for short, patch in patches.items():
            source, name = source_of(short), MODULES[short]
            if patch is not None:
                shipped, reverted = patch
                source = source.replace(shipped, reverted)
            package, _dot, leaf = name.rpartition(".")
            unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
            path = folder / f"{unique.rpartition('.')[2]}.py"
            path.write_text(source, encoding="utf-8")
            spec = importlib.util.spec_from_file_location(unique, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[unique] = module
            saved.setdefault(name, sys.modules.get(name))
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            finally:
                path.unlink(missing_ok=True)
            loaded[short] = module
    finally:
        for name, original in saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
    return loaded


def forget(loaded: dict) -> None:
    """Drop the mutants from ``sys.modules``, so no later row can reach one."""
    for module in loaded.values():
        sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    row: Mutation
    bit: bool
    detail: str = ""


def _call(probe, mods, fixtures) -> BaseException | None:
    try:
        probe(mods, fixtures)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def world(loaded: dict) -> dict:
    """The probed modules: each row's mutant, and the live module for every other short name."""
    return {short: loaded.get(short) or importlib.import_module(name) for short, name in MODULES.items()}


def measure(row: Mutation, workspace: Path, fixtures: dict) -> Verdict:
    """One row, both directions: the probe passes on the shipped source and fails under the reversion."""
    for short, patch in row.patches.items():
        if patch is None:
            continue
        found = source_of(short).count(patch[0])
        if found != 1:
            return Verdict(row, False, f"the reversion's text occurs {found} times in {short}.py's source, not once")
    healthy = load_chain({short: None for short in row.patches}, workspace)
    try:
        raised = _call(row.probe, world(healthy), fixtures)
    finally:
        forget(healthy)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the shipped build: "
                                   f"{type(raised).__name__}: {raised}")
    mutant = load_chain(row.patches, workspace)
    try:
        raised = _call(row.probe, world(mutant), fixtures)
    finally:
        forget(mutant)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the reversion, so the row is not a gate")
    if not isinstance(raised, row.expect):
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not claim "
                                   f"({'/'.join(item.__name__ for item in row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, fixtures: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, fixtures) for row in rows]


def render(verdicts, only=False) -> str:
    out = []
    for verdict in verdicts:
        if only and verdict.bit:
            continue
        out.append(f"{verdict.row.name} -- {'bites' if verdict.bit else 'DOES NOT BITE'}: "
                   f"{verdict.detail or 'no detail'}")
        out.append(f"    breaks {verdict.row.test}")
    return "\n".join(out) or "every row bit"


#: The probes: each repeats one named test's assertion, so a row and its test cannot drift apart.
def probe_the_excuse_is_read(mods, fixtures):
    """test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason: the declaration reads the excuse."""
    mod = mods["text"].read_module(PY_SPEC.format(name="Excused", total_tag=EXCUSED))
    assert mod.variable_kinds()["total"] == ["unclassifiable"], mod.variable_kinds()
    assert mod.declaration_tags["total"][1].unclassifiable == [REASON]


def probe_a_blank_reason_classifies_nothing(mods, fixtures):
    """test_a_blank_reason_classifies_nothing."""
    mod = mods["text"].read_module("---- MODULE M ----\nVARIABLES\n    \\* @unclassifiable:\n    total\n"
                                   "Init == TRUE\n====\n")
    assert mod.variable_kinds()["total"] == [], mod.variable_kinds()


def probe_the_effects_are_uncertain_with_the_reason(mods, fixtures):
    """test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason: the effect is uncertain, in the
    author's words."""
    c = confirm_tagged(fixtures["tagmark"], EXCUSED, "Excused",
                       confirm_fn=mods["confirm"].confirm_counterexample)
    mine = [e for e in c.effects if e.detail.get("variable") == "total"]
    assert [e.status for e in mine] == ["uncertain", "uncertain"], [(e.status, e.reason) for e in mine]
    assert all(REASON in e.reason for e in mine), [e.reason for e in mine]


def probe_the_summary_line_names_the_variable(mods, fixtures):
    """test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason: the report line naming every excused
    variable."""
    c = confirm_tagged(fixtures["tagmark"], EXCUSED, "Excused",
                       confirm_fn=mods["confirm"].confirm_counterexample)
    assert any(u.startswith(f"unclassifiable variable(s) total ({REASON})") for u in c.uncertain), c.uncertain


def probe_the_variable_entry_carries_the_reason(mods, fixtures):
    """test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason: ``variables`` says why."""
    c = confirm_tagged(fixtures["tagmark"], EXCUSED, "Excused",
                       confirm_fn=mods["confirm"].confirm_counterexample)
    v = variable(c, "total")
    assert v["kind"] == "unclassifiable" and v["reason"] == REASON, v


def probe_the_outline_names_the_reason(mods, fixtures):
    """test_the_outline_names_the_reason_and_not_untagged."""
    c = confirm_tagged(fixtures["tagmark"], EXCUSED, "Excused")
    text = mods["outline"].outline_test(c.to_dict(), "python")
    assert f"total (unclassifiable: {REASON})" in text, text


def probe_the_lint_refuses_a_blank_reason(mods, fixtures):
    """test_a_blank_reason_classifies_nothing: the lint's own finding."""
    from deixon_engine.tla.cfg import TlcConfig
    from deixon_engine.tla.text import read_module

    mod = read_module("---- MODULE M ----\nVARIABLES\n    \\* @unclassifiable:\n    total\nInit == TRUE\n====\n")
    assert [f.code for f in mods["lints"].lint_variable_kinds(mod, TlcConfig())] == ["TAG-UNCLASSIFIABLE-EMPTY"]


def probe_the_lint_accepts_a_mutex_holder(mods, fixtures):
    """test_the_lint_accepts_a_go_mutex_holder_and_refuses_an_absent_one."""
    index = fixtures["taghold"]["index"]
    assert mods["forms"].names_code(index, "mutex:Ledger.guard")
    assert mods["forms"].names_code(index, "mutex:guard")
    assert not mods["forms"].names_code(index, "mutex:Ledger.absent")


def probe_a_holder_maps_to_the_facts_lock(mods, fixtures):
    """test_a_holder_maps_to_the_one_facts_lock."""
    q = mods["queries"].GoQueries(TAGHOLD)
    assert q.lock_id("mutex:guard") == "mutex:Ledger.guard", q.lock_id("mutex:guard")
    assert q.is_lock("mutex:guard")


def probe_the_short_holder_confirms(mods, fixtures):
    """test_a_go_mutex_holder_confirms_the_deadlock, the ``mutex:guard`` variant."""
    q = mods["queries"].GoQueries(TAGHOLD)
    c = confirm_taghold(fixtures["taghold"], "mutex:guard", "mutex:mirror", "ShortHolder", queries=q)
    assert c.verdict == "confirmed", c.reasons or c.uncertain


def probe_an_excused_variable_no_step_writes_is_uncertain(mods, fixtures):
    """test_a_go_excused_variable_no_step_writes_is_never_confirmed, through the query path's own function."""
    c = confirm_excused(fixtures["taghold"], GO_KEEPS, "ExcusedIdle",
                        confirm_fn=mods["confirm_java"].confirm_through_queries)
    assert c.verdict == "uncertain", (c.verdict, c.evidence)


def probe_an_exact_id_is_not_a_trailing_name(mods, fixtures):
    """test_a_holder_maps_to_the_one_facts_lock: a full id answers for itself."""
    q = mods["queries"].GoQueries(TAGHOLD)
    q._locks = {"mutex:gate", "mutex:other.gate", "mutex:Ledger.mirror"}
    assert q.lock_id("mutex:gate") == "mutex:gate", q.lock_id("mutex:gate")


def probe_an_ambiguous_holder_is_uncertain(mods, fixtures):
    """test_an_ambiguous_holder_is_uncertain_not_a_mismatch."""
    q = mods["queries"].GoQueries(TAGHOLD)
    q._locks = {"mutex:Left.guard", "mutex:Right.guard", "mutex:Ledger.mirror"}
    c = confirm_taghold(fixtures["taghold"], "mutex:guard", "mutex:mirror", "AmbiguousHolder", queries=q,
                        confirm_fn=mods["confirm_java"].confirm_through_queries)
    assert c.verdict == "uncertain", (c.verdict, c.reasons)


def probe_a_ghost_the_code_keeps_is_named(mods, fixtures):
    """test_a_ghost_the_code_keeps_is_named_and_never_a_silent_pass: the report names the ghost and the item."""
    c = confirm_tagged(fixtures["tagmark"], GHOST, "GhostHeld",
                       confirm_fn=mods["confirm"].confirm_counterexample)
    line = next((a for a in c.assumptions if a.startswith("@ghost variable(s) total (")), "")
    assert "tagmark.ledger.Ledger.total" in line and "never @ghost" in line, c.assumptions


def probe_the_offer_names_all_four_kinds(mods, fixtures):
    """test_the_classification_offer_names_all_four_kinds: the unclassified variable's offer carries the fourth."""
    c = confirm_tagged(fixtures["tagmark"], UNTAGGED, "UntaggedForms",
                       confirm_fn=mods["confirm"].confirm_counterexample)
    line = next((u for u in c.uncertain if u.startswith("unclassified variable(s) total")), "")
    assert "@unclassifiable" in line, (line, c.uncertain)


#: ``confirm.py``'s offer, as the fix writes it: the three forms plus the excused kind and the ghost rule.
CLASSIFY_FOUR = ('            "state a property; @unclassifiable: <why> if no tag form reaches its state. A variable the code does "\n'
                 '            "not write is @unclassifiable: <why>, whose verdict is uncertain, and never @ghost: @ghost is for "\n'
                 '            "bookkeeping the spec itself keeps")\n')
#: what it said before: three forms, so the answer for a variable no form reaches was not among them.
CLASSIFY_THREE = '            "state a property")\n'
#: the `@ghost` warning's call site in the report.
GHOST_HELD_CALL = ("        held = _ghost_held_by_the_code(code, mod, ghosts_, steps)\n"
                   "        if held:\n"
                   "            assumptions.append(held)\n")


TAGS_EMPTY = ("                    or self.inputs or self.local or self.carried_from or self.seeded_for or self.unclassifiable\n"
              "                    or self.choice)\n")
#: the declaration path also reads the excuse beside ``Tags.empty`` (``tla/text.py``): the reversion
#: must take both, or the excuse still reaches ``variable_kinds`` through the second check.
DECL_UNCLASSIFIABLE = "                if not tags.empty() or tags.origin or tags.ghost or tags.ghost_bare or tags.unclassifiable \\\n"
KINDS_ROW = '                                      ("ghost", v in ghosts), ("unclassifiable", excused)) if on]\n'
BLANK_EXCUSE = "            excused = any(why.strip() for why in t.unclassifiable)     # a blank excuse classifies nothing\n"
EFFECTS_TUPLE = '            if k in ("unclassified", "conflict", "unclassifiable"):\n'
SUMMARY_LINE = "    excused = _unclassifiable_line(mod, kind_of)\n    if excused:\n        uncertain.append(excused)\n"
ENTRY_REASON = '            entry["reason"] = _excuse(mod, v)\n'
OUTLINE_REASON = '        tags = ", ".join(v.get("tags") or []) or v.get("reason") or "untagged"\n'
LINT_EMPTY = ('        if any(not why.strip() for why in tags.unclassifiable):\n'
              '            found.append(Finding("TAG-UNCLASSIFIABLE-EMPTY", f"variable {v}\'s @unclassifiable gives no reason; say why "\n'
              '                                 "no tag form reaches its state, or classify it", where))\n')
MUTEX_ARM = ('    if ref.startswith(MUTEX):\n'
             '        if getattr(index, "language", "python") != "go":\n'
             '            return False\n'
             '        sym = index.resolve(ref[len(MUTEX):])\n'
             '        return sym is not None and sym.kind in ("attribute", "global")\n')
LOCK_ID_MAP = "        return hits.pop() if len(hits) == 1 else ref\n"
#: ``lock_candidates``' exact-id branch: a full id answers for itself before any suffix is looked for.
EXACT_ID = ("        if ref in self._locks:\n"
            "            return {ref}\n")
#: Go's ``is_lock`` reads exactly as Java's does, so the patch carries the Go docstring's first line to find one site.
IS_LOCK = ('    def is_lock(self, state: str) -> bool:\n'
           '        return self.lock_id(state) in self._locks\n\n'
           '    def lock_candidates(self, ref: str) -> set[str]:\n'
           '        """Every facts lock id a ``@code`` reference could name. None for a reference that is not a mutex, one for an\n')
#: The query path's verdict order: ``unsure`` is built after the ``@unclassifiable`` line is appended (confirm.py's).
QUERY_ORDER = ('    if excused:\n'
               '        uncertain.append(excused)\n'
               '    # after the append, as ``confirm.py`` does: the line is an uncertainty the verdict must rest on, and a variable\n'
               '    # the author excused never yields ``confirmed`` (a step writing it is uncertain, one nothing writes is the\n'
               '    # line\'s own reason).\n'
               '    unsure = uncertain + [c.reason for c in checks if c.status == "uncertain"]\n')
#: The ambiguous holder: the facts answer with more than one lock id, so the name decides nothing.
AMBIGUOUS = ('    amb = _ambiguous_lock(q, tags.code)\n'
             '    if amb:\n'
             '        return Check("effects", "uncertain", f"{label} writes {v}: {amb} names more than one lock the facts know, so "\n'
             '                                             f"which lock the step takes cannot be decided from its name "\n'
             '                                             f"(a mismatch would claim the code never does it)")\n')

MUTATIONS: list[Mutation] = [
    Mutation(
        name="tags-empty-does-not-count-the-excuse",
        patches={"tags": (TAGS_EMPTY,
                          "                    or self.inputs or self.local or self.carried_from or self.seeded_for\n"
                          "                    or self.choice)\n"),
                 "text": (DECL_UNCLASSIFIABLE,
                          "                if not tags.empty() or tags.origin or tags.ghost or tags.ghost_bare \\\n")},
        test="test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason",
        probe=probe_the_excuse_is_read,
        note="the declaration's tags are then dropped, so the excuse never reaches variable_kinds",
    ),
    Mutation(
        name="variable-kinds-drops-the-kind",
        patches={"text": (KINDS_ROW,
                          '                                      ("ghost", v in ghosts)) if on]\n')},
        test="test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason",
        probe=probe_the_excuse_is_read,
        note="the variable reads as unclassified, so the report answers with CLASSIFY instead of the author",
    ),
    Mutation(
        name="a-blank-excuse-classifies",
        patches={"text": (BLANK_EXCUSE,
                          "            excused = bool(t.unclassifiable)   # mutation: any reason, even no words\n")},
        test="test_a_blank_reason_classifies_nothing",
        probe=probe_a_blank_reason_classifies_nothing,
        note="`@unclassifiable` with no reason would then excuse a variable the author did not excuse",
    ),
    Mutation(
        name="effects-treat-the-excuse-as-unclassified",
        patches={"confirm": (EFFECTS_TUPLE, '            if k in ("unclassified", "conflict"):\n')},
        test="test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason",
        probe=probe_the_effects_are_uncertain_with_the_reason,
        expect=(AssertionError, KeyError),
        note="the effect falls through the excuse to the state mapping, which no excused variable has: the reversion "
             "raises KeyError ('total') from `m = maps[v]` instead of the CLASSIFY refusal, so this row claims both",
    ),
    Mutation(
        name="the-summary-line-is-dropped",
        patches={"confirm": (SUMMARY_LINE, "    excused = None   # mutation: the report names no excused variable\n")},
        test="test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason",
        probe=probe_the_summary_line_names_the_variable,
        note="the verdict is uncertain for the right reason, but the report never says which variable is excused",
    ),
    Mutation(
        name="the-variable-entry-drops-the-reason",
        patches={"confirm": (ENTRY_REASON, '            entry["reason"] = ""   # mutation: no words for the reader\n')},
        test="test_an_unclassifiable_variable_is_uncertain_with_the_authors_reason",
        probe=probe_the_variable_entry_carries_the_reason,
        note="`variables` says the kind and nothing about why, which is the reader's only copy of the reason",
    ),
    Mutation(
        name="the-outline-says-untagged",
        patches={"outline": (OUTLINE_REASON,
                             '        tags = ", ".join(v.get("tags") or []) or "untagged"\n')},
        test="test_the_outline_names_the_reason_and_not_untagged",
        probe=probe_the_outline_names_the_reason,
        note="a test outline then says the author said nothing about a variable the author excused",
    ),
    Mutation(
        name="the-lint-accepts-a-blank-reason",
        patches={"lints": (LINT_EMPTY, "")},
        test="test_a_blank_reason_classifies_nothing",
        probe=probe_the_lint_refuses_a_blank_reason,
        note="the one place that would tell the author their excuse is empty",
    ),
    Mutation(
        name="mutex-is-not-a-tag-form",
        patches={"forms": (MUTEX_ARM, "")},
        test="test_the_lint_accepts_a_go_mutex_holder_and_refuses_an_absent_one",
        probe=probe_the_lint_accepts_a_mutex_holder,
        needs=("tagmark", "taghold"),
        note="`@code mutex:Ledger.guard` is refused as stale, so a holder variable cannot be classified at all",
    ),
    Mutation(
        name="the-holder-is-left-as-written",
        patches={"queries": (LOCK_ID_MAP, "        return ref   # mutation: only an exact lock id is a lock\n")},
        test="test_a_holder_maps_to_the_one_facts_lock",
        probe=probe_a_holder_maps_to_the_facts_lock,
        needs=("tagmark", "taghold"),
        note="a struct field cited without its package (`mutex:Pool.mu`) never reaches the facts' `mutex:lib.Pool.mu`",
    ),
    Mutation(
        name="a-lock-is-only-its-exact-id",
        patches={"queries": (IS_LOCK, '    def is_lock(self, state: str) -> bool:\n'
                                     '        return state in self._locks   # mutation: no holder mapping\n\n'
                                     '    def lock_candidates(self, ref: str) -> set[str]:\n'
                                     '        """Every facts lock id a ``@code`` reference could name. None for a reference that is not a mutex, one for an\n')},
        test="test_a_go_mutex_holder_confirms_the_deadlock",
        probe=probe_the_short_holder_confirms,
        needs=("tagmark", "taghold"),
        note="the documented holder naming is then dead code: the step mismatches instead of confirming",
    ),
    Mutation(
        name="a-lock-is-named-by-its-trailing-name",
        patches={"queries": (EXACT_ID, "")},
        test="test_a_holder_maps_to_the_one_facts_lock",
        probe=probe_an_exact_id_is_not_a_trailing_name,
        needs=("tagmark", "taghold"),
        note="`mutex:gate` then answers with `mutex:other.gate`, a lock of another holder that merely ends in its name",
    ),
    Mutation(
        name="the-query-path-takes-unsure-before-the-excuse",
        patches={"confirm_java": (QUERY_ORDER,
                                  '    unsure = uncertain + [c.reason for c in checks if c.status == "uncertain"]\n'
                                  '    if excused:\n        uncertain.append(excused)\n')},
        test="test_a_go_excused_variable_no_step_writes_is_never_confirmed",
        probe=probe_an_excused_variable_no_step_writes_is_uncertain,
        needs=("tagmark", "taghold"),
        note="the report line is appended after `unsure` was taken, so an excused variable no step writes yields "
             "`confirmed` with `uncertain: []` — the shape the Python path refuses",
    ),
    Mutation(
        name="an-ambiguous-holder-is-a-mismatch",
        patches={"confirm_java": (AMBIGUOUS, "")},
        test="test_an_ambiguous_holder_is_uncertain_not_a_mismatch",
        probe=probe_an_ambiguous_holder_is_uncertain,
        needs=("tagmark", "taghold"),
        note="a holder two structs share then reads as the code never taking the lock, which the facts do not show",
    ),
    Mutation(
        name="a-ghost-the-code-keeps-is-silent",
        patches={"confirm": (GHOST_HELD_CALL, "")},
        test="test_a_ghost_the_code_keeps_is_named_and_never_a_silent_pass",
        probe=probe_a_ghost_the_code_keeps_is_named,
        note="the ghost is dropped from every step's changed/mentions and the report says nothing about the item "
             "the code keeps under its name, so a step that changes real state passes unchecked with no word",
    ),
    Mutation(
        name="the-offer-names-three-kinds",
        patches={"confirm": (CLASSIFY_FOUR, CLASSIFY_THREE)},
        test="test_the_classification_offer_names_all_four_kinds",
        probe=probe_the_offer_names_all_four_kinds,
        note="an unclassified variable is offered three forms again, so the honest answer for a variable no tag "
             "form reaches (the excused kind) is not among the forms it is handed",
    ),
]


def test_every_break_verification_row_bites_the_test_it_names(tmp_path, request, tagmark):
    """Rule 12's replay: every row reverts one fix in the module it names, and the row's own test — as a probe over
    the same fixtures — must fail. A row whose probe still passes, or whose reversion no longer matches the source,
    is a row that is not a gate; the message renders the rows that did not bite."""
    supplied = {"tagmark": tagmark}
    if shutil.which("go") is not None:
        supplied["taghold"] = request.getfixturevalue("taghold")
    rows = [row for row in MUTATIONS if set(row.needs) <= set(supplied)]
    assert [row.name for row in rows] == [row.name for row in MUTATIONS if set(row.needs) <= set(supplied)]
    verdicts = measure_all(rows, tmp_path / "measure", supplied)
    assert [v.row.name for v in verdicts] == [row.name for row in rows]
    assert all(v.bit for v in verdicts), render(verdicts, only=True)

