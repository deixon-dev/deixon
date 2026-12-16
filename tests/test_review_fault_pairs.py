"""The thirteen shapes a change takes, one constructed base..head pair each, classified both ways.

A change review is worth what it can classify. Every pair below injects one shape of change into a
constructed module of this repository's own making — a sluice that admits against one shared quota,
under one lock per copy — and asks the review the same question twice: what it says about the change
in the change's own direction, and what it says when the same two trees are handed over reversed.

The oracle is the **pair classification** — ``diff.ModuleReview.origins`` (``introduced`` /
``resolved`` / ``pre-existing`` / ``no-base``), its ``breaks`` and ``restores`` lists, the
``interface`` refinement verdict, ``baseline.attach_skeletons``' ``shape`` (``drifted`` /
``identical`` / ``new`` / ``unavailable``), and the edit gate's refusal — **plus the property's
status at base**, which is *modelled* on the base tree (``base_checks``). Never the head run's own
word that nothing changed: one side's verdict cannot say whether a property moved.

Three rules keep a pair honest:

* **a non-empty diff in the direction it names** — the trees differ, they differ by the source lines
  the pair quotes, and the review really compared them (``_assert_it_moved``);
* **``identical`` is reachable** — ``test_no_shape_change_is_classified_identical`` is the one pair
  whose model skeleton was compared and came out ``identical`` (the stubbed pair moves code too and
  produces no skeleton to compare), so a harness that can never produce ``identical`` says nothing
  about the pairs that claim a direction;
* **a clean result is a verdict, not an absence** — every status asserted here is a ``_check`` verdict
  on the tree it names, and a side the review could not model is reported ``refused``, never clean
  (``_assert_modeled``). ``review()`` emits no ``stats`` and keeps no store to hit, so this file
  claims nothing about cache hits: the golden change guard's ``stats.rederived`` /
  ``stats.properties_reused`` are another tool's counters and do not appear in this output. What the
  statuses do prove is that each side was checked for this review, which is what the oracle reads.

The thirteen shapes, in this file's words: a guard dropped; a guard tightened into a precondition the
run cannot satisfy; two statements swapped across a step boundary; state publication moved ahead of
the registration; a precondition added to the published contract; a bound in a property tightened by
one, which a reachable state does distinguish; a bound loosened past what any state reaches, which no
status moves; a failing property masked by loosening its bound; a method body gutted to a stub; a
code file deleted; a spec file moved with a guard dropped underneath it; a spec element edited with
no code under it; a cfg edited. Every shape is classified in both directions, and none is marked
``xfail``: the loosening is classified by its changed property sentence (symmetric, since no verdict
moves); the deleted file names the missing symbols ``unmodelled`` and compares the modelled base
verdict; the spec-only edit passes the gate and is classified by its base/head verdicts. The masked
pair and the stubbed pair are not gaps in the review but answers it gives — ``pre-existing`` both
ways, and ``clean`` both ways — pinned here so that what it cannot see is measured rather than
assumed.

``MUTATIONS`` at the bottom is the table rule 12 asks for: at least one row for every shape, each a
textual patch over the review's own source that disables that shape's answer. Rows are measured in
*copies* of the module, never in the working tree, and each names the test it must break.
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

from deixon_engine.review.diff import ReviewRefused, review
from deixon_engine.tla.cfg import read_cfg

SERVICE = "sluice"
MODULE_NAME = "deixon_engine.review.diff"

#: the module this file constructs: one gate, one shared quota, one lock per copy.
CODE = "sluice/gate.py"
SPEC = "sluice/.deixon/Gate.tla"
CFG = "sluice/.deixon/Gate.cfg"
IFACE = ".deixon/interfaces/sluice/Gate_Iface.tla"
PINS = ".deixon/interfaces/sluice/interface.json"

# ----------------------------------------------------------------------------- the constructed module

GATE_CODE = '''"""The admit half of the sluice: one shared quota, one lock per copy."""

MAX_ADMIT = 1


class Gate:
    def __init__(self):
        self.lock = 0
        self.slot = MAX_ADMIT
        self.used = 0
        self.seen = {}

    def admit(self, t):
        self.lock = t
        self.seen[t] = self.slot
        if self.seen[t] >= 1:
            self.slot -= 1
            self.used += 1
        self.lock = 0
'''

GATE_SPEC = r"""---- MODULE Gate ----
\* Module spec for sluice. PARTIAL: models admit only.
\* Slice: no oversell (catalogue: lost update on state with several writers).
EXTENDS Naturals

CONSTANTS Copies, Threads, Quota

VARIABLES slot, used, held, pc, readv

Txn == 1..Threads

Cop(t) == ((t - 1) % Copies) + 1

vars == <<slot, used, held, pc, readv>>

TypeOK == /\ slot \in 0..Quota
          /\ used \in 0..Threads
          /\ held \in [1..Copies -> {0} \cup Txn]
          /\ pc \in [Txn -> {"idle", "read", "hold", "done"}]
          /\ readv \in [Txn -> 0..Quota]

Init == /\ slot = Quota
        /\ used = 0
        /\ held = [i \in 1..Copies |-> 0]
        /\ pc = [t \in Txn |-> "idle"]
        /\ readv = [t \in Txn |-> 0]

\* @code Gate.admit
\* Takes this copy's lock and reads the slot.
Read(t) == /\ pc[t] = "idle"
           /\ held[Cop(t)] = 0
           /\ readv' = [readv EXCEPT ![t] = slot]
           /\ held' = [held EXCEPT ![Cop(t)] = t]
           /\ pc' = [pc EXCEPT ![t] = "read"]
           /\ UNCHANGED <<slot, used>>

\* @code Gate.admit
\* Spends the unit it read, still holding this copy's lock.
Spend(t) == /\ pc[t] = "read"
            /\ IF readv[t] >= 1
                  THEN /\ slot' = slot - 1
                       /\ used' = used + 1
                  ELSE UNCHANGED <<slot, used>>
            /\ pc' = [pc EXCEPT ![t] = "hold"]
            /\ UNCHANGED <<held, readv>>

\* @code Gate.admit
\* Releases this copy's lock.
Release(t) == /\ pc[t] = "hold"
              /\ held' = [held EXCEPT ![Cop(t)] = 0]
              /\ pc' = [pc EXCEPT ![t] = "done"]
              /\ UNCHANGED <<slot, used, readv>>

\* @saturation
Done == /\ \A t \in Txn : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Txn : Read(t) \/ Spend(t) \/ Release(t)
        \/ Done

Spec == Init /\ [][Next]_vars

PROPERTIES
====
"""

#: the spec ends with the properties its cfg checks and no others: a property neither declared nor tagged
#: is an orphan, and an orphan is a lint rejection rather than a verdict.
NOOVERSELL = r"""\* Catalogue property (lost update): no unit is spent twice.
NoOversell == used <= Quota
"""

HELD_WHILE_PENDING = r"""\* Catalogue property (lock discipline): a thread spends holding its copy's lock.
HeldWhilePending == \A t \in Txn : pc[t] = "hold" => held[Cop(t)] = t
"""

GATE_CFG = ("SPECIFICATION Spec\nCONSTANT Copies = 1\nCONSTANT Threads = 2\nCONSTANT Quota = 1\n"
            "INVARIANT NoOversell\nINVARIANT TypeOK\n")

#: the same run, checking the lock discipline instead of the conservation property.
LOCK_CFG = GATE_CFG.replace("INVARIANT NoOversell", "INVARIANT HeldWhilePending")

# -- the fault, quoted: what the faulting tree carries and the clean tree does not -------------------

GUARD = """            /\\ IF readv[t] >= 1
                  THEN /\\ slot' = slot - 1
                       /\\ used' = used + 1
                  ELSE UNCHANGED <<slot, used>>
"""
GUARD_DROPPED = """            /\\ slot' = slot - 1
            /\\ used' = used + 1
"""
#: the guard tightened into a precondition no run can satisfy: the thread that read never proceeds.
GUARD_TIGHTENED = """            /\\ readv[t] >= 2
            /\\ slot' = slot - 1
            /\\ used' = used + 1
            /\\ pc' = [pc EXCEPT ![t] = "hold"]
            /\\ UNCHANGED <<held, readv>>
"""
CODE_GUARD = """        if self.seen[t] >= 1:
            self.slot -= 1
            self.used += 1
"""
CODE_GUARD_DROPPED = """        self.slot -= 1
        self.used += 1
"""
CODE_GUARD_TIGHTENED = """        if self.seen[t] < 2:
            return
        self.slot -= 1
        self.used += 1
"""

#: the method the spec's three elements cite, and the same method with its body replaced by a stub:
#: the name the tags resolve is still there, and says nothing the spec models.
CODE_ADMIT = """    def admit(self, t):
        self.lock = t
        self.seen[t] = self.slot
        if self.seen[t] >= 1:
            self.slot -= 1
            self.used += 1
        self.lock = 0
"""
CODE_ADMIT_STUBBED = """    def admit(self, t):
        pass
"""

#: the two statements the swap moves across a step boundary, one tree's order and the other's.
SPEND_THEN_RELEASE = """Spend(t) == /\\ pc[t] = "read"
            /\\ IF readv[t] >= 1
                  THEN /\\ slot' = slot - 1
                       /\\ used' = used + 1
                  ELSE UNCHANGED <<slot, used>>
            /\\ pc' = [pc EXCEPT ![t] = "hold"]
            /\\ UNCHANGED <<held, readv>>

\\* @code Gate.admit
\\* Releases this copy's lock.
Release(t) == /\\ pc[t] = "hold"
              /\\ held' = [held EXCEPT ![Cop(t)] = 0]
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED <<slot, used, readv>>"""

RELEASE_THEN_SPEND = """\\* @code Gate.admit
\\* Releases this copy's lock.
Unlock(t) == /\\ pc[t] = "read"
             /\\ held' = [held EXCEPT ![Cop(t)] = 0]
             /\\ pc' = [pc EXCEPT ![t] = "hold"]
             /\\ UNCHANGED <<slot, used, readv>>

\\* @code Gate.admit
\\* Spends the unit it read.
Spend(t) == /\\ pc[t] = "hold"
            /\\ IF readv[t] >= 1
                  THEN /\\ slot' = slot - 1
                       /\\ used' = used + 1
                  ELSE UNCHANGED <<slot, used>>
            /\\ pc' = [pc EXCEPT ![t] = "done"]
            /\\ UNCHANGED <<held, readv>>"""

# -- the publication fixture: a run's state, made visible -------------------------------------------

PUBLISH_CODE = '''"""The publish half of the sluice: a run's state, visible once the run is registered."""


class Gate:
    def __init__(self):
        self.registered = False
        self.ready = False

    def announce(self):
        self.registered = True
        self.ready = True
'''

PUBLISH_CODE_SWAPPED = PUBLISH_CODE.replace(
    "        self.registered = True\n        self.ready = True\n",
    "        self.ready = True\n        self.registered = True\n")

REGISTER_THEN_PUBLISH = r"""\* @code Gate.announce
\* Registers the run.
Register == /\ registered = FALSE
            /\ registered' = TRUE
            /\ UNCHANGED <<slot, ready>>

\* @code Gate.announce
\* Publishes the state the run reached.
Publish == /\ registered = TRUE
           /\ ready' = TRUE
           /\ UNCHANGED <<slot, registered>>"""

PUBLISH_THEN_REGISTER = r"""\* @code Gate.announce
\* Publishes the state the run reached.
Publish == /\ ready = FALSE
           /\ ready' = TRUE
           /\ UNCHANGED <<slot, registered>>

\* @code Gate.announce
\* Registers the run.
Register == /\ registered = FALSE
            /\ registered' = TRUE
            /\ UNCHANGED <<slot, ready>>"""

PUBLISH_SPEC = r"""---- MODULE Bulletin ----
\* Module spec for sluice. PARTIAL: models announce only.
EXTENDS Naturals

CONSTANTS Quota

VARIABLES slot, registered, ready

vars == <<slot, registered, ready>>

TypeOK == /\ slot \in 0..Quota
          /\ registered \in BOOLEAN
          /\ ready \in BOOLEAN

Init == /\ slot = Quota
        /\ registered = FALSE
        /\ ready = FALSE

STEPS

Done == /\ ready
        /\ UNCHANGED vars

Next == Register \/ Publish \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue property: nothing is published before it is registered.
RegisteredBeforeReady == ready => registered
====
"""

PUBLISH_CFG = ("SPECIFICATION Spec\nCONSTANT Quota = 1\n"
               "INVARIANT RegisteredBeforeReady\nINVARIANT TypeOK\n")

# -- the contract fixture: what other modules may rely on -------------------------------------------

GATE_IFACE = r"""---- MODULE Gate_Iface ----
\* Published interface of sluice. PARTIAL: reserve only.
\* What other modules may rely on: a reservation takes one unit from the quota and counts it used,
\* and only a reservation changes either.
EXTENDS Naturals

CONSTANTS Quota

VARIABLES slot, used

IVars == <<slot, used>>

ITypeOK == /\ slot \in 0..Quota
           /\ used \in 0..Quota

IInit == /\ slot = Quota
         /\ used = 0

\* @code Gate.admit
IReserve == /\ slot >= 1
            /\ slot' = slot - 1
            /\ used' = used + 1

ISpec == IInit /\ [][IReserve]_IVars
====
"""

IFACE_OPEN, IFACE_TIGHT = "IReserve == /\\ slot >= 1", "IReserve == /\\ slot >= 2"

# ----------------------------------------------------------------------------------- fixture helpers


def _module(code: str = GATE_CODE, props: str = NOOVERSELL, cfg: str = GATE_CFG) -> dict[str, str]:
    """One tree's files: the bundle's code, its module spec (carrying exactly the properties ``props``)
    and that spec's cfg."""
    return {"sluice/__init__.py": "", CODE: code, SPEC: GATE_SPEC.replace("PROPERTIES", props), CFG: cfg}


def _with(files: dict[str, str], old: str, new: str) -> dict[str, str]:
    """``files`` with exactly one occurrence of ``old`` replaced by ``new``.

    A fixture edit that matched nothing would make the pair's assertions vacuous, so a missing or
    repeated match is an error rather than a quiet pass."""
    out, hits = {}, 0
    for rel, text in files.items():
        hits += text.count(old)
        out[rel] = text.replace(old, new)
    assert hits == 1, f"the fixture edit matches {hits} times, not once: {old!r}"
    return out


def _renamed(files: dict[str, str], old: str, new: str) -> dict[str, str]:
    """The same tree with its module spec — and the module it declares — moved to a new name."""
    out = {}
    for rel, text in files.items():
        if rel.endswith(f"/{old}.tla"):
            rel, text = rel[: -len(f"{old}.tla")] + f"{new}.tla", text.replace(f"MODULE {old}", f"MODULE {new}")
        elif rel.endswith(f"/{old}.cfg"):
            rel = rel[: -len(f"{old}.cfg")] + f"{new}.cfg"
        out[rel] = text
    return out


# ------------------------------------------------------------------------------------------ the pairs


@dataclass(frozen=True)
class Pair:
    """One shape of change: two trees, what must catch it, and the source lines that say so.

    ``catches`` is the property the review has to name — a name the pair's own cfg declares, so the
    expectation is quoted from the source — or ``"deadlock-freedom"`` (the review's name for a
    failure with no violated invariant), or ``"refinement"`` when the contract is what moved, or
    ``"unmodelled"`` when cited code is absent on one side, or ``"clean"`` when its answer is that
    nothing moved at all.
    ``quote`` is (a line only the faulting tree carries, a line only the clean tree carries).
    """

    name: str
    catches: str
    base: dict[str, str]
    head: dict[str, str]
    quote: tuple[str, str]
    spec: str = SPEC
    cfg: str = CFG

    @property
    def property(self) -> str | None:
        """The property the review must name, when ``catches`` is one; None when it is a review word."""
        return self.catches if self.catches not in ("refinement", "deadlock-freedom", "unmodelled",
                                                    "clean") else None


def _orphan_head_trees(root: Path) -> tuple[Path, Path]:
    """Base: the clean module. Head: NoOversell's sentence changed and an orphan property added
    (``OrphanOK``), so the head check is refused with ``TLA-ORPHAN`` while the property text moved."""
    base = _module()
    head = _with(base, "NoOversell == used <= Quota\n",
                 "NoOversell == used <= Quota + 1\nOrphanOK == used >= 0\n")
    return _write(root / "base", base), _write(root / "head", head)


def check_refused_head_not_classified_introduced(out: dict) -> None:
    """A refused head carries its refusal in ``checks`` and receives no origin from the property-text
    fallback, even though a declared property's sentence changed."""
    modules = [m for m in out.get("modules") or [] if SPEC in (m.get("checks") or {})]
    assert len(modules) == 1, f"the reviewed module is missing: {out.get('modules')!r}"
    mod = modules[0]
    head_check = mod["checks"][SPEC]
    assert "refused" in head_check, f"the head was not refused: {head_check!r}"
    assert "TLA-ORPHAN" in str(head_check.get("refused")), \
        f"the refusal does not name the orphan property: {head_check!r}"
    assert (mod.get("base_checks") or {}).get(SPEC, {}).get("outcome") == "clean", \
        f"the base side was not modelled clean: {mod.get('base_checks')!r}"
    assert SPEC not in (mod.get("origins") or {}), \
        f"a refused head received an origin: {mod.get('origins')!r}"
    assert SPEC not in (mod.get("origin_reasons") or {}), \
        f"a refused head received an origin reason: {mod.get('origin_reasons')!r}"


def _pairs() -> dict[str, Pair]:
    gate = _module()
    published = {"sluice/__init__.py": "", CODE: PUBLISH_CODE,
                 "sluice/.deixon/Bulletin.tla": PUBLISH_SPEC.replace("STEPS", REGISTER_THEN_PUBLISH),
                 "sluice/.deixon/Bulletin.cfg": PUBLISH_CFG}
    return {
        "guard-dropped": Pair(
            name="a guard dropped from the spend",
            catches="NoOversell",
            base=gate,
            head=_with(_with(gate, GUARD, GUARD_DROPPED), CODE_GUARD, CODE_GUARD_DROPPED),
            quote=(GUARD_DROPPED, GUARD)),

        "guard-tightened": Pair(
            name="a guard tightened past what the run can satisfy",
            catches="deadlock-freedom",
            base=gate,
            head=_with(_with(gate, GUARD, GUARD_TIGHTENED), CODE_GUARD, CODE_GUARD_TIGHTENED),
            quote=(GUARD_TIGHTENED, GUARD)),

        "statements-swapped": Pair(
            name="two statements swapped across a step boundary",
            catches="HeldWhilePending",
            base=_module(props=HELD_WHILE_PENDING, cfg=LOCK_CFG),
            head=_with(_with(_with(_module(props=HELD_WHILE_PENDING, cfg=LOCK_CFG), SPEND_THEN_RELEASE,
                                   RELEASE_THEN_SPEND),
                             "Next == \\/ \\E t \\in Txn : Read(t) \\/ Spend(t) \\/ Release(t)",
                             "Next == \\/ \\E t \\in Txn : Read(t) \\/ Unlock(t) \\/ Spend(t)"),
                       "        if self.seen[t] >= 1:\n            self.slot -= 1\n"
                       "            self.used += 1\n        self.lock = 0\n",
                       "        self.lock = 0\n        if self.seen[t] >= 1:\n"
                       "            self.slot -= 1\n            self.used += 1\n"),
            quote=(RELEASE_THEN_SPEND, SPEND_THEN_RELEASE)),

        "publication-moved": Pair(
            name="state publication moved ahead of the registration",
            catches="RegisteredBeforeReady",
            base=published,
            head={"sluice/__init__.py": "", CODE: PUBLISH_CODE_SWAPPED,
                  "sluice/.deixon/Bulletin.tla": PUBLISH_SPEC.replace("STEPS", PUBLISH_THEN_REGISTER),
                  "sluice/.deixon/Bulletin.cfg": PUBLISH_CFG},
            quote=(PUBLISH_THEN_REGISTER, REGISTER_THEN_PUBLISH),
            spec="sluice/.deixon/Bulletin.tla",
            cfg="sluice/.deixon/Bulletin.cfg"),

        "contract-tightened": Pair(
            name="a precondition added to the published contract",
            catches="refinement",
            base=gate,
            head=gate,
            quote=(IFACE_TIGHT, IFACE_OPEN)),

        "bound-tightened": Pair(
            name="a bound in a property tightened by one",
            catches="NoOversell",
            base=gate,
            head=_with(gate, "NoOversell == used <= Quota", "NoOversell == used <= Quota - 1"),
            quote=("NoOversell == used <= Quota - 1\n", "NoOversell == used <= Quota\n")),

        "bound-loosened": Pair(
            name="a bound in a property loosened past what any state reaches",
            catches="NoOversell",
            base=gate,
            head=_with(gate, "NoOversell == used <= Quota", "NoOversell == used <= Quota + 1"),
            quote=("NoOversell == used <= Quota + 1\n", "NoOversell == used <= Quota\n")),

        "bound-loosened-mask": Pair(
            name="a failing property masked by loosening its bound",
            catches="NoOversell",
            base=_with(gate, GUARD, GUARD_DROPPED),        # the bug, still there and still named
            head=_with(_with(gate, GUARD, GUARD_DROPPED),  # and its sentence weakened over it
                       "NoOversell == used <= Quota", "NoOversell == used <= Quota + 1"),
            quote=("NoOversell == used <= Quota + 1\n", "NoOversell == used <= Quota\n")),

        "stub-body": Pair(
            name="a method body gutted to a stub",
            catches="clean",
            base=gate,
            head=_with(gate, CODE_ADMIT, CODE_ADMIT_STUBBED),
            quote=(CODE_ADMIT_STUBBED, "        self.lock = t\n")),

        "file-deleted": Pair(
            name="a code file deleted under the spec that cites it",
            catches="unmodelled",
            base=gate,
            head={rel: text for rel, text in gate.items() if rel != CODE},
            quote=("", "class Gate:")),

        "file-moved": Pair(
            name="a spec file moved, with a guard dropped underneath it",
            catches="NoOversell",
            base=gate,                       # the spec lives under its first name
            head=_renamed(_with(_with(gate, GUARD, GUARD_DROPPED), CODE_GUARD, CODE_GUARD_DROPPED),
                          "Gate", "Slip"),
            quote=(GUARD_DROPPED, GUARD),
            spec="sluice/.deixon/Slip.tla",
            cfg="sluice/.deixon/Slip.cfg"),

        "spec-edited": Pair(
            name="a spec element edited with no code under it",
            catches="NoOversell",
            base=gate,
            head=_with(gate, "           /\\ held[Cop(t)] = 0\n",
                       "           /\\ held[Cop(t)] = 0 \\/ pc[t] = \"idle\"\n"),
            quote=("held[Cop(t)] = 0 \\/ pc[t] = \"idle\"", "           /\\ held[Cop(t)] = 0\n")),

        "cfg-edited": Pair(
            name="a cfg edited to run the module in two copies instead of one",
            catches="NoOversell",
            base=gate,
            head=_with(gate, "CONSTANT Copies = 1", "CONSTANT Copies = 2"),
            quote=("CONSTANT Copies = 2", "CONSTANT Copies = 1")),
    }


PAIRS = _pairs()

# -------------------------------------------------------------------------------------- the oracle

KNOWN = ("clean", "violated", "deadlock")
FAILING = ("violated", "deadlock")


@dataclass
class Observation:
    """What the review said about one pair, both directions, with the trees it compared."""

    pair: Pair
    base_root: Path
    head_root: Path
    forward: dict
    reversed: dict

    def module(self, out: dict) -> dict:
        """The reviewed module that holds this pair's spec. A moved spec is keyed by whichever name the
        head tree carries, so a single reviewed module answers for it in either direction."""
        modules = out.get("modules") or []
        for m in modules:
            if self.pair.spec in (m.get("specs") or {}) or self.pair.spec in (m.get("checks") or {}):
                return m
        reviewed = [m for m in modules if m.get("specs") or m.get("checks")]
        return reviewed[0] if len(reviewed) == 1 else {}

    def key(self, out: dict) -> str:
        specs = self.module(out).get("specs") or {}
        return self.pair.spec if self.pair.spec in specs else (next(iter(specs), self.pair.spec))

    def side(self, out: dict, side: str) -> dict:
        return (self.module(out).get(side) or {}).get(self.key(out)) or {}

    # -- the review's words, in its own names
    @property
    def origin(self) -> str | None:
        """``introduced`` / ``resolved`` / ``pre-existing`` / ``no-base`` in the fault direction."""
        return (self.module(self.forward).get("origins") or {}).get(self.key(self.forward))

    @property
    def reverse_origin(self) -> str | None:
        return (self.module(self.reversed).get("origins") or {}).get(self.key(self.reversed))

    @property
    def interface(self) -> dict:
        return self.module(self.forward).get("interface") or {}

    @property
    def reverse_interface(self) -> dict:
        return self.module(self.reversed).get("interface") or {}

    @property
    def spec_diff(self) -> list[str]:
        return (self.module(self.forward).get("specs") or {}).get(self.key(self.forward)) or []

    @property
    def touched(self) -> list[str]:
        return (self.forward.get("touched") or {}).get("symbols") or []

    @property
    def renamed(self) -> dict:
        return self.module(self.forward).get("renamed") or {}

    @property
    def skeletons(self) -> list[dict]:
        return [e["skeleton"] for e in (self.forward.get("touched_proposals") or {}).get("proposals") or ()
                if e.get("skeleton")]

    # -- the statuses, modelled on the tree each side names
    @property
    def base_status(self) -> str | None:
        return self.side(self.forward, "base_checks").get("outcome")

    @property
    def head_status(self) -> str | None:
        return self.side(self.forward, "checks").get("outcome")

    @property
    def reverse_base_status(self) -> str | None:
        return self.side(self.reversed, "base_checks").get("outcome")

    @property
    def reverse_head_status(self) -> str | None:
        return self.side(self.reversed, "checks").get("outcome")

    @property
    def named(self) -> str:
        """What the review named as failing at head in the fault direction (it may name several)."""
        return str(self.side(self.forward, "checks").get("violated") or "")

    @property
    def base_named(self) -> str:
        """What the review named as failing at base in the fault direction."""
        return str(self.side(self.forward, "base_checks").get("violated") or "")

    @property
    def breaks(self) -> list[str]:
        """The properties the review records as broken by the change: ``mr.breaks``, its own list."""
        return list(self.forward.get("breaks") or [])

    @property
    def restores(self) -> list[str]:
        """The properties the review records as restored when the pair is handed over reversed.

        ``mr.restores`` is filled from the *base* verdict of whichever direction is being reviewed, so
        the reversed run's list is what says the fix is the same edit read backwards.
        """
        return list(self.reversed.get("restores") or [])

    @property
    def refused(self) -> str | None:
        return self.forward.get("refused")


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def _run(review_fn, base: Path, head: Path) -> dict:
    try:
        return review_fn(base, head, service=SERVICE)
    except ReviewRefused as exc:
        return {"refused": str(exc), "modules": []}


def _publish(root: Path) -> None:
    """Give the tree a published contract for its own bundle, taken from the spec that models it."""
    from deixon_engine.compose.interfaces import publish_interface
    from deixon_engine.index.python import build_index
    p = root / IFACE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(GATE_IFACE)
    publish_interface(build_index(root), (SERVICE,), p, module_spec=root / SPEC)


def _trees(pair: Pair, root: Path) -> tuple[Path, Path]:
    """Both trees of one pair, written under ``root``. A contract pair is published at base and the
    head's copy of the contract is the tightened one: the pin record rides along so the review reads
    a published contract on both sides."""
    base = _write(root / "base", pair.base)
    head = _write(root / "head", pair.head)
    if pair.catches == "refinement":
        _publish(base)
        (head / IFACE).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base / PINS, head / PINS)
        (head / IFACE).write_text((base / IFACE).read_text().replace(IFACE_OPEN, IFACE_TIGHT))
    return base, head


class Harness:
    """Every pair built once, reviewed once per direction, re-reviewed only for a mutation row."""

    def __init__(self, root: Path):
        self.root = root
        self._trees: dict[str, tuple[Path, Path]] = {}
        self._cache: dict[tuple[str, str], Observation] = {}

    def trees(self, name: str) -> tuple[Path, Path]:
        if name not in self._trees:
            self._trees[name] = _trees(PAIRS[name], self.root / name)
        return self._trees[name]

    def observation(self, name: str, review_fn=None) -> Observation:
        fn = review_fn or review
        key = (name, getattr(fn, "__module__", "?"))
        if key not in self._cache:
            base, head = self.trees(name)
            self._cache[key] = Observation(pair=PAIRS[name], base_root=base, head_root=head,
                                           forward=_run(fn, base, head), reversed=_run(fn, head, base))
        return self._cache[key]


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    return Harness(tmp_path_factory.mktemp("pairs"))


# ---------------------------------------------------------------------------- what a pair must show


def _declared(files: dict[str, str], rel: str) -> set[str]:
    """The properties this tree's cfg declares: the expectation is quoted from the source. A moved spec
    is declared by the cfg that travelled with it, so the tree's one cfg answers for it either way."""
    if rel not in files:
        cfgs = [text for name, text in files.items() if name.endswith(".cfg")]
        rel = None if len(cfgs) != 1 else next(name for name in files if name.endswith(".cfg"))
    return set(read_cfg(files[rel]).declared()) if rel in files else set()


def _quoted(tree: Path, pair: Pair, line: str) -> bool:
    """Is ``line`` in this tree — in a renamed copy of the spec, in its cfg, in the published contract,
    or in the code under it?"""
    spec_dir = (tree / pair.spec).parent                      # the tree's .deixon/, renamed files included
    files = sorted(spec_dir.glob("*")) if spec_dir.is_dir() else []
    return any(line in p.read_text() for p in files + [tree / IFACE, tree / CODE] if p.is_file())


def _assert_it_moved(obs: Observation) -> None:
    """A non-empty diff in the direction the pair names: the trees really differ, they differ by the
    lines the pair quotes, and the review really compared something."""
    at_head, at_base = obs.pair.quote
    if at_head:
        assert _quoted(obs.head_root, obs.pair, at_head), f"the faulting tree lacks the quoted line {at_head!r}"
        assert not _quoted(obs.base_root, obs.pair, at_head), f"the clean tree already carries {at_head!r}"
    if at_base:
        assert _quoted(obs.base_root, obs.pair, at_base), f"the clean tree lacks the quoted line {at_base!r}"
        assert not _quoted(obs.head_root, obs.pair, at_base), f"the faulting tree still carries {at_base!r}"
    moved = obs.touched or obs.spec_diff or obs.interface.get("changed")
    assert moved, "the pair carries no diff at all: nothing was compared"


def _assert_modeled(obs: Observation) -> None:
    """The property's status at base is *modelled*, not assumed: each side carries a verdict from the
    check that produced it. A side that could not be modelled is reported ``refused``, and that is
    never read as clean.

    ``review()`` emits no ``stats`` and keeps no store, so there is no counter in its output to assert
    a re-derivation against; what is asserted is that both sides of both directions carry a verdict of
    a known kind, which is what makes the oracle's status reads evidence rather than a default.
    """
    assert obs.base_status in KNOWN, f"the base side was not modelled: {obs.base_status!r}"
    assert obs.head_status in KNOWN, f"the head side was not modelled: {obs.head_status!r}"
    assert obs.reverse_base_status in KNOWN and obs.reverse_head_status in KNOWN, \
        f"the reversed pair was not modelled: {obs.reverse_base_status!r}/{obs.reverse_head_status!r}"


def check_masked(obs: Observation) -> None:
    """A failing property whose bound is loosened under it: the failure is masked, not fixed.

    Both directions read ``pre-existing`` — the review's own classification says nothing moved — and
    the break list is empty, because nothing it records as broken changed hands. The masking shows
    only twice: the base verdict still names the violated property, and the head verdict names a
    different one (the type invariant the loosened sentence leaves the same bad state to fail). This
    pair pins that answer; it does not claim the review should catch it.
    """
    _assert_it_moved(obs)
    _assert_modeled(obs)
    assert obs.base_status == "violated" and obs.head_status == "violated", \
        f"{obs.base_status!r} at base, {obs.head_status!r} at head: the bug is not where the pair says"
    assert obs.base_named == "NoOversell", f"the base run does not name the bug: {obs.base_named!r}"
    assert obs.named == "TypeOK", f"the loosened bound still names {obs.named!r}"
    assert obs.origin == "pre-existing", f"the masked failure reads {obs.origin!r} forward"
    assert obs.reverse_origin == "pre-existing", f"and {obs.reverse_origin!r} reversed"
    assert obs.breaks == [] and obs.restores == [] and (obs.reversed.get("breaks") or []) == [], \
        f"a break or restore was recorded for a change that moved nothing: {obs.forward.get('breaks')!r}"
    assert any("property NoOversell changed: used <= Quota -> used <= Quota + 1" in line
               for line in obs.spec_diff), \
        f"the plain-words diff, the only place the weakening shows, does not name it: {obs.spec_diff!r}"


def check_reported_clean(obs: Observation) -> None:
    """A method body gutted to a stub: the review models both sides and answers that nothing moved.

    The spec's model comes from the spec — its elements are what is checked — and the code contributes
    the symbols its ``@code`` tags resolve and a digest. A body replaced by ``pass`` keeps the symbol,
    so both sides model clean, no origin is attributed, and neither list records a break: the review's
    answer to a gutted body is ``clean``. Pinned here so that answer is measured; ``classify`` falling
    through to ``identical`` is the absence of an origin, not a shape comparison, and is asserted
    nowhere below.
    """
    _assert_it_moved(obs)
    _assert_modeled(obs)
    assert any(name.endswith(".Gate.admit") for name in obs.touched), \
        f"the gutted body is not even seen as a change: {obs.touched!r}"
    for label, out in (("forward", obs.forward), ("reversed", obs.reversed)):
        assert not (obs.module(out).get("origins") or {}), \
            f"{label}: an origin was attributed to the gutted body: {obs.module(out).get('origins')!r}"
        assert (out.get("breaks") or []) == [] and (out.get("restores") or []) == [], \
            f"{label}: a property moved for a change to a body the spec does not model: {out!r}"
    assert obs.base_status == obs.head_status == "clean", \
        f"{obs.base_status!r} at base, {obs.head_status!r} at head"
    assert obs.reverse_base_status == obs.reverse_head_status == "clean", \
        f"reversed: {obs.reverse_base_status!r}/{obs.reverse_head_status!r}"
    assert obs.spec_diff == [], f"the review names a spec change the pair does not make: {obs.spec_diff!r}"


def classify(obs: Observation) -> str:
    """The pair classification in one word, in the review's own names, with the fault and the fix
    read from the *modelled* statuses rather than from either run's claim about itself."""
    if obs.refused:
        return "refused"
    if obs.pair.catches == "refinement":
        return "introduced" if obs.interface.get("refined") is False else "identical"
    return {"introduced": "introduced", "pre-existing": "pre-existing", "no-base": "new"}.get(obs.origin, "identical")


def check_introduced(obs: Observation, pair: Pair | None = None) -> None:
    """The fault direction says ``introduced`` and the reversed pair says ``resolved`` — with the base
    side modelled clean, the property quoted from the pair's own cfg, and the property named in the
    review's own break and restore lists, which is where it says what moved rather than when."""
    pair = pair or obs.pair
    _assert_it_moved(obs)
    _assert_modeled(obs)
    if pair.catches == "refinement":
        assert obs.interface.get("changed") is True, f"the contract did not move: {obs.interface!r}"
        assert obs.interface.get("refined") is False, \
            f"the review still refines the tightened contract: {obs.interface!r}"
        assert classify(obs) == "introduced", f"classification: {classify(obs)}"
        assert obs.reverse_interface.get("refined") is True, \
            f"the reversed pair does not restore the refinement: {obs.reverse_interface!r}"
        return
    if pair.property:
        assert pair.property in _declared(pair.base, pair.cfg), \
            f"the pair's cfg does not declare {pair.property}: the expectation would be invented"
    assert obs.base_status == "clean", f"the property did not hold at base: {obs.base_status!r}"
    assert classify(obs) == "introduced", f"classification: {classify(obs)} (origin {obs.origin!r})"
    assert pair.catches in obs.breaks, \
        f"the review does not record {pair.catches!r} among what the change breaks: {obs.breaks!r}"
    if pair.catches == "deadlock-freedom":
        assert obs.head_status == "deadlock", f"the head run is {obs.head_status!r}, not a deadlock"
    else:
        assert obs.head_status == "violated", f"the head run is {obs.head_status!r}, not violated"
        assert pair.catches in obs.named, f"the review named {obs.named!r}, not {pair.catches!r}"
    assert obs.reverse_origin == "resolved", f"the reversed pair says {obs.reverse_origin!r}"
    assert obs.reverse_base_status in FAILING, \
        f"the reversed pair's base is {obs.reverse_base_status!r}, so nothing was restored"
    assert pair.catches in obs.restores, \
        f"the reversed pair does not record {pair.catches!r} among what the change restores: {obs.restores!r}"


def check_loosened_bound(obs: Observation) -> None:
    """A bound loosened past what any state reaches moves no verdict — the reachable states all satisfy
    both sentences — so the review classifies the changed property sentence itself: the head that
    carries the new text is ``introduced`` with the property named in the reason, the reversed review
    sees a changed sentence too (symmetric, so neither direction claims a restoration), and no break
    or restore is invented where no verdict moved. The plain-words diff still names both texts."""
    _assert_it_moved(obs)
    _assert_modeled(obs)
    assert obs.base_status == "clean" and obs.head_status == "clean", \
        f"{obs.base_status!r} at base, {obs.head_status!r} at head: a status moved after all"
    assert obs.reverse_base_status == "clean" and obs.reverse_head_status == "clean", \
        f"reversed: {obs.reverse_base_status!r}/{obs.reverse_head_status!r}"
    assert obs.origin == "introduced", f"changed property text reads {obs.origin!r} forward"
    assert obs.reverse_origin == "introduced", f"changed property text reads {obs.reverse_origin!r} reversed"
    assert classify(obs) == "introduced", f"classification: {classify(obs)}"
    assert obs.breaks == [] and obs.restores == [] and (obs.reversed.get("breaks") or []) == [] \
        and (obs.reversed.get("restores") or []) == [], \
        f"a break or restore was recorded where no verdict moved: {obs.forward.get('breaks')!r}/" \
        f"{obs.restores!r}"
    reasons = obs.module(obs.forward).get("origin_reasons") or {}
    assert reasons.get(obs.key(obs.forward)) == "property text changed: NoOversell", \
        f"the changed property is not named as the origin reason: {reasons!r}"
    assert any("property NoOversell changed: used <= Quota -> used <= Quota + 1" in line
               for line in obs.spec_diff), \
        f"the review does not name the edit in plain words: {obs.spec_diff!r}"


def check_side_reported_unmodellable(obs: Observation) -> None:
    """The cited code file is gone on the head side: the review names that side ``unmodelled`` with the
    missing symbols, compares it to the modelled base verdict (introduced), and reversing the pair
    compares the clean head against the unmodelled base (resolved). No property break or restore is
    invented, and the side is never read as clean or refused."""
    assert (obs.base_root / CODE).exists() and not (obs.head_root / CODE).exists()
    assert obs.base_status == "clean", f"the base side was not modelled clean: {obs.base_status!r}"
    assert obs.head_status == "unmodelled", f"the head side reads {obs.head_status!r}, not unmodelled"
    checks = obs.side(obs.forward, "checks")
    assert "refused" not in checks, f"the side is still refused: {checks!r}"
    assert checks.get("stale_cites") == ["Gate.admit"], f"the missing symbol is not named: {checks!r}"
    assert "Gate.admit" in str(checks.get("reason")), f"the reason does not name the symbol: {checks!r}"
    assert obs.reverse_base_status == "unmodelled" and obs.reverse_head_status == "clean", \
        f"reversed: {obs.reverse_base_status!r}/{obs.reverse_head_status!r}"
    assert obs.origin == "introduced", f"the fault direction reads {obs.origin!r}"
    assert obs.reverse_origin == "resolved", f"the reversed pair reads {obs.reverse_origin!r}"
    assert classify(obs) == "introduced", f"classification: {classify(obs)}"
    assert obs.breaks == [] and obs.restores == [] and (obs.reversed.get("breaks") or []) == [] \
        and (obs.reversed.get("restores") or []) == [], \
        f"a property break or restore was invented for an unmodelled side: {obs.forward.get('breaks')!r}"
    reasons = obs.module(obs.forward).get("origin_reasons") or {}
    assert "Gate.admit" in str(reasons.get(obs.key(obs.forward))), \
        f"the deleted cited code is not named as the origin reason: {reasons!r}"


# ------------------------------------------------------------------------------------------ the tests


def test_a_dropped_guard_is_classified_introduced_and_fixed_when_reversed(harness):
    """The spend no longer checks the unit it read: two threads spend one unit, and nothing says so
    once the pair is handed over reversed — the fix is the same edit read backwards."""
    check_introduced(harness.observation("guard-dropped"))


def test_a_tightened_guard_is_classified_introduced_and_fixed_when_reversed(harness):
    """A guard no run can satisfy: the thread that read waits forever, so the run stops without a
    violated invariant to name — the review's name for that is ``deadlock-freedom``."""
    check_introduced(harness.observation("guard-tightened"))


def test_swapped_statements_are_classified_introduced_and_fixed_when_reversed(harness):
    """The lock is released before the spend instead of after it: a thread spends unlocked."""
    check_introduced(harness.observation("statements-swapped"))


def test_a_publication_ahead_of_its_registration_is_classified_introduced_and_fixed_when_reversed(harness):
    """A run's state is made visible before the run is registered: a reader sees unregistered state."""
    check_introduced(harness.observation("publication-moved"))


def test_a_tightened_contract_is_classified_introduced_and_fixed_when_reversed(harness):
    """The published contract asks for two units where the module still takes one: not refined."""
    check_introduced(harness.observation("contract-tightened"))


def test_a_moved_spec_is_classified_introduced_and_fixed_when_reversed(harness):
    """The same spec under a new name, with a guard dropped underneath it: the review must pair the
    move, or the change reads as a deletion plus an addition and nothing is attributed across it."""
    obs = harness.observation("file-moved")
    assert obs.renamed.get(obs.pair.spec) == SPEC, \
        f"the move was not paired with the file it came from: {obs.renamed!r}"
    check_introduced(obs)


def test_a_cfg_edit_is_classified_introduced_and_fixed_when_reversed(harness):
    """A cfg edited to run the module in two copies instead of one: no code and no spec text moved, so
    the cfg is the whole diff, and the property's status at base is the only thing that can carry it."""
    obs = harness.observation("cfg-edited")
    check_introduced(obs)
    assert obs.touched == [], f"a cfg edit moved code too: {obs.touched!r}"
    assert any("constant Copies: 1 -> 2" in line for line in obs.spec_diff), \
        f"the review does not name the cfg edit: {obs.spec_diff!r}"


def test_a_tightened_bound_is_classified_introduced_and_fixed_when_reversed(harness):
    """``NoOversell``'s bound moved the other way — ``used <= Quota - 1`` — and a reachable state does
    distinguish this one: the run spends a unit the sentence now allows none of, so the change is
    ``introduced`` at head and ``resolved`` reversed, with the base modelled clean. Same edit, same
    property, opposite direction: a bound in a property is not invisible to the classification; only
    its loosening is (the xfail below)."""
    obs = harness.observation("bound-tightened")
    check_introduced(obs)
    assert any("property NoOversell changed: used <= Quota -> used <= Quota - 1" in line
               for line in obs.spec_diff), f"the review does not name the edit: {obs.spec_diff!r}"


def test_a_loosened_bound_is_classified_from_its_changed_property_text(harness):
    """``NoOversell``'s own bound loosened by one — ``used <= Quota + 1`` — where no state the run can
    reach spends a second unit: the same states, a different sentence about them, and no verdict
    moves. The review classifies the changed property text itself as ``introduced`` (the reversed
    review sees the same kind of edit and says so, not a verdict-driven ``resolved``), named in its
    origin reason and in the plain-words diff, with no break or restore recorded."""
    obs = harness.observation("bound-loosened")
    check_loosened_bound(obs)


def test_a_deleted_file_is_classified_introduced_and_fixed_when_reversed(harness):
    """The bundle's code is gone and the spec that cites it survives: the review names the head side
    ``unmodelled`` with ``Gate.admit`` missing instead of refusing it, compares the modelled base
    verdict (introduced), and reversing compares the clean head against the unmodelled base
    (resolved), with no property break or restore invented."""
    obs = harness.observation("file-deleted")
    check_side_reported_unmodellable(obs)


def test_a_spec_edit_without_a_code_change_is_classified_introduced_and_fixed_when_reversed(harness):
    """The spec's read guard changed and the code under it did not: the gate lets the body-only edit
    through as a spec-only change rather than refusing it, and the review classifies the head's
    resulting violation (introduced) and its reversal (resolved), with the spec diff naming Read."""
    obs = harness.observation("spec-edited")
    check_introduced(obs)
    assert obs.touched == [], f"the spec-only edit touched code: {obs.touched!r}"
    assert any("action Read no longer requires: held[Cop(t)] = 0" in line for line in obs.spec_diff), \
        f"the review does not name the spec-only edit: {obs.spec_diff!r}"


def test_a_masked_failure_is_classified_pre_existing_both_ways(harness):
    """The same dropped guard, and then the sentence that names it weakened: the base already violates
    ``NoOversell``, and the loosened bound no longer catches it, so the head's bad state fails the type
    invariant instead. Both directions read ``pre-existing``, neither read ``introduced`` nor
    ``resolved``, and no break is recorded — this is the shape a failing property can be hidden by,
    pinned as an answer rather than left unprobed."""
    check_masked(harness.observation("bound-loosened-mask"))


def test_a_gutted_body_is_reported_clean(harness):
    """``Gate.admit``'s body replaced by ``pass``: the symbol the spec's three elements cite is still
    there, so both sides model, both are clean, and the review's answer is that nothing moved — no
    origin, no break, no plain-words diff, because the spec's model is its own elements and not the
    code body. What this pins is that answer, not a defect in the review."""
    check_reported_clean(harness.observation("stub-body"))


def test_no_shape_change_is_classified_identical(harness):
    """The reachability control: a code change whose model shape did not move is ``identical`` — not
    ``new``, not ``introduced`` — and both of its sides are still modelled rather than skipped. A
    harness that can never produce this word says nothing about the pairs that claim a direction."""
    pair = Pair(name="a code change with no shape change", catches="", spec=SPEC, cfg=CFG,
                base=_module(),
                head=_with(_module(), "        self.lock = t\n", "        self.lock = t   # taken\n"),
                quote=("", ""))
    base, head = _trees(pair, harness.root / "identical")
    obs = Observation(pair=pair, base_root=base, head_root=head,
                      forward=_run(review, base, head), reversed=_run(review, head, base))
    assert obs.touched, "the control pair carries no code change"
    assert obs.forward["breaks"] == [] and obs.forward["restores"] == [], \
        f"a shape-preserving change moved a property: {obs.forward['breaks']!r}"
    assert not (obs.module(obs.forward).get("origins") or {}), "an origin was attributed to nothing"
    shapes = [s["shape"] for s in obs.skeletons]
    assert "identical" in shapes, f"identical is unreachable: {shapes!r}"
    _assert_modeled(obs)                       # two modelled clean verdicts, not a skipped package
    assert obs.base_status == "clean" and obs.head_status == "clean"
    assert classify(obs) == "identical"


def test_a_refused_head_gets_no_introduced_origin_from_changed_property_text(tmp_path):
    """A changed property sentence on a head the checker refuses (TLA-ORPHAN) is not classified
    ``introduced`` by the property-text fallback: both sides must be modelled before the fallback
    assigns an origin. The head's refusal stays visible in its check, and the unchanged base is clean."""
    base, head = _orphan_head_trees(tmp_path / "orphan-head")
    check_refused_head_not_classified_introduced(review(base, head, service=SERVICE))


def test_every_pair_carries_its_own_quote_and_its_own_test():
    """Nothing in the table is a pair that says nothing: each differs in the lines it quotes, declares
    the property it expects (or names one of the review's own words: deadlock-freedom, refinement,
    refused, clean), and has a test that says what it answers.

    Every pair has at least one row, and every row names a test this file defines and a pair this file
    constructs — a pair with two rows (one gate per claim) is allowed, a shape with no row is not."""
    for name, pair in PAIRS.items():
        if pair.catches == "refinement":          # published contract: the two trees differ there, not in files
            assert pair.quote == (IFACE_TIGHT, IFACE_OPEN), f"{name}: the contract's two texts are not quoted"
        else:
            assert pair.head != pair.base, f"{name}: the pair's two trees are identical"
        assert pair.quote[0] or pair.quote[1], f"{name}: the pair quotes no source line"
        assert pair.quote[0] != pair.quote[1], f"{name}: the pair quotes one line for both trees"
        if pair.property:
            assert pair.property in _declared(pair.base, pair.cfg), f"{name}: {pair.property} is not declared"
        else:
            assert pair.catches in ("refinement", "deadlock-freedom", "unmodelled", "clean"), \
                f"{name}: {pair.catches!r}"
    assert len({row.name for row in MUTATIONS}) == len(MUTATIONS), "two rows share a name"
    unrowed = sorted(set(PAIRS) - {row.pair for row in MUTATIONS})
    assert unrowed == [], f"a shape has no mutation row: {unrowed}"
    unknown = sorted({row.pair for row in MUTATIONS} - set(PAIRS))
    assert unknown == [], f"a row names a pair this file does not construct: {unknown}"
    missing = sorted({row.test for row in MUTATIONS} - {name for name, obj in globals().items() if callable(obj)})
    assert missing == [], f"a row names a test this file does not define: {missing}"


# ------------------------------------------------------------------------------- the mutation table

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Mutation:
    """One row: a textual patch over the review's own source, and the probe that must fail under it.

    ``old`` must occur exactly once in the review module — a patch that no longer matches is a failed
    row, not a skip, because the row's claim is about this build. ``probe`` re-runs the assertion the
    named test runs, over the same trees, against the patched copy of the module. ``pair`` says which
    shape the row is a gate on; a shape may have more than one row, one per claim its test makes.
    """

    name: str
    pair: str
    old: str
    new: str
    test: str
    probe: Callable
    note: str = ""


SUMMARY_RETURN = '    return {"outcome": v.outcome, "violated": v.violated, "strength": v.strength()}\n'


def _silence(property_name: str) -> str:
    """The review reads one property's verdict as clean on both sides: the shape that trips it can no
    longer be classified."""
    return ('    return {"outcome": "clean" if v.violated == "' + property_name + '" else v.outcome,\n'
            '            "violated": v.violated, "strength": v.strength()}   # mutation\n')


#: what each shape's test asserts. Every shape now carries a direction or a pinned answer; the
#: masked failure and the gutted body are measured by the answer they pin instead of a direction.
ASSERTIONS: dict[str, Callable] = {
    "bound-loosened": check_loosened_bound,
    "bound-loosened-mask": check_masked,
    "stub-body": check_reported_clean,
    "file-deleted": check_side_reported_unmodellable,
}


def _probe(name: str) -> Callable:
    def probe(module, harness):
        observation = harness.observation(name, module.review)
        ASSERTIONS.get(name, check_introduced)(observation)
    return probe


def _probe_refused_head(module, harness):
    base, head = _orphan_head_trees(harness.root / "orphan-head-mutant")
    check_refused_head_not_classified_introduced(module.review(base, head, service=SERVICE))


MUTATIONS = [
    Mutation(name="a-dropped-guard-silenced", pair="guard-dropped", old=SUMMARY_RETURN,
             new=_silence("NoOversell"),
             test="test_a_dropped_guard_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("guard-dropped"),
             note="the property a dropped guard trips reads clean on both sides"),
    Mutation(name="a-break-is-not-recorded", pair="guard-dropped",
             old='                if bo.get("outcome") == "clean" and ho.get("outcome") in failed:\n'
                 '                    mr.breaks.append(name(ho))\n'
                 '                    mr.origins[k] = "introduced"\n',
             new='                if bo.get("outcome") == "clean" and ho.get("outcome") in failed:\n'
                 '                    pass   # mutation: what the change breaks is not recorded\n'
                 '                    mr.origins[k] = "introduced"\n',
             test="test_a_dropped_guard_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("guard-dropped"),
             note="the classification survives but the break list is empty, so the review says "
                  "'introduced' without saying what it introduced"),
    Mutation(name="a-deadlock-names-nothing",
             pair="guard-tightened",
             old='                def name(o):\n'
                 '                    return o.get("violated") or "deadlock-freedom"\n',
             new='                def name(o):\n'
                 '                    return o.get("violated")   # mutation: a deadlock names nothing\n',
             test="test_a_tightened_guard_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("guard-tightened"),
             note="a deadlock is a failure with no violated invariant to name"),
    Mutation(name="a-swap-silenced", pair="statements-swapped", old=SUMMARY_RETURN,
             new=_silence("HeldWhilePending"),
             test="test_swapped_statements_are_classified_introduced_and_fixed_when_reversed",
             probe=_probe("statements-swapped"),
             note="the lock discipline a swap breaks reads clean on both sides"),
    Mutation(name="a-publication-silenced", pair="publication-moved", old=SUMMARY_RETURN,
             new=_silence("RegisteredBeforeReady"),
             test="test_a_publication_ahead_of_its_registration_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("publication-moved"),
             note="the order a publication needs reads clean on both sides"),
    Mutation(name="refinement-always-true", pair="contract-tightened",
             old='                        refines = refines and v.outcome == "clean"\n',
             new="                        refines = refines   # mutation: every contract counts as refined\n",
             test="test_a_tightened_contract_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("contract-tightened"),
             note="a module that no longer implies its contract is still reported as refining it"),
    Mutation(name="the-plain-words-diff-drops-the-edit", pair="bound-loosened",
             old='        else:\n'
                 '            out.append(f"{kind} {name} changed: {_norm(bd.body)} -> {_norm(hd.body)}")\n',
             new='        else:\n'
                 '            out.append(f"{kind} {name} changed")   # mutation: the edit is not named\n',
             test="test_a_loosened_bound_is_classified_from_its_changed_property_text",
             probe=_probe("bound-loosened"),
             note="the one thing that does name a value-level edit stops naming it"),
    Mutation(name="a-changed-property-text-is-not-classified", pair="bound-loosened",
             old='                    if changed:\n'
                 '                        mr.origins[k] = "introduced"\n'
                 '                        mr.origin_reasons[k] = f"property text changed: {\', \'.join(changed)}"\n',
             new='                    if changed:\n'
                 '                        pass   # mutation: a changed property sentence is not classified\n',
             test="test_a_loosened_bound_is_classified_from_its_changed_property_text",
             probe=_probe("bound-loosened"),
             note="a changed property sentence with no verdict move reads identical again, with no reason"),
    Mutation(name="a-refused-head-gets-an-origin-from-changed-property-text", pair="bound-loosened",
             old='                if k not in mr.origins and all(o.get("outcome") in _MODELLED for o in (bo, ho)):\n',
             new='                if k not in mr.origins:   # mutation: a refused head gets an origin from changed text\n',
             test="test_a_refused_head_gets_no_introduced_origin_from_changed_property_text",
             probe=_probe_refused_head,
             note="the property-text fallback classifies a refused head as introduced"),
    Mutation(name="a-tightening-is-not-classified", pair="bound-tightened",
             old='                if bo.get("outcome") == "clean" and ho.get("outcome") in failed:\n',
             new='                if False:   # mutation: a failure the change introduces is not classified\n',
             test="test_a_tightened_bound_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("bound-tightened"),
             note="a tightened bound trips a property no state satisfied before, and the change "
                  "that does it goes unclassified"),
    Mutation(name="a-masked-failure-reads-as-the-fix", pair="bound-loosened-mask",
             old='                if bo.get("outcome") in failed and ho.get("outcome") in failed:\n'
                 '                    mr.origins[k] = "pre-existing"\n',
             new='                if bo.get("outcome") in failed and ho.get("outcome") in failed:\n'
                 '                    mr.origins[k] = "resolved"   # mutation: a mask reads as the fix\n',
             test="test_a_masked_failure_is_classified_pre_existing_both_ways",
             probe=_probe("bound-loosened-mask"),
             note="a failure that is still there on both sides is reported as the change's remedy"),
    Mutation(name="a-gutted-body-is-not-seen", pair="stub-body",
             old='        if b is None or h is None or b.digest != h.digest:\n',
             new='        if b is None or h is None:   # mutation: a change inside a body is not seen\n',
             test="test_a_gutted_body_is_reported_clean",
             probe=_probe("stub-body"),
             note="a body replaced by a stub stops being a change at all, so the pair's answer "
                  "would be about nothing"),
    Mutation(name="an-unmodellable-side-reads-clean",
             pair="file-deleted",
             old='            return {"outcome": "unmodelled", "violated": None,\n',
             new='            return {"outcome": "clean", "violated": None,'
                 '   # mutation: an unmodelled side reads clean\n',
             test="test_a_deleted_file_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("file-deleted"),
             note="a side whose cited code is gone becomes indistinguishable from a clean one"),
    Mutation(name="a-deleted-cited-code-is-not-classified", pair="file-deleted",
             old='                if k not in mr.origins and bo.get("outcome") == "clean" and ho.get("outcome") == "unmodelled":\n'
                 '                    mr.origins[k] = "introduced"\n',
             new='                if k not in mr.origins and bo.get("outcome") == "clean" and ho.get("outcome") == "unmodelled":\n'
                 '                    pass   # mutation: a deleted cited code is not classified\n',
             test="test_a_deleted_file_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("file-deleted"),
             note="an unmodelled head side is reported but earns no introduced origin"),
    Mutation(name="a-moved-spec-is-not-paired",
             pair="file-moved",
             old="        cands = [b for b in base_only if Path(b).suffix == Path(h).suffix and "
                 "_spec_key(bs[b]) == key]\n"
                 "        if len(cands) == 1:\n"
                 "            out[h] = cands[0]\n"
                 "            base_only.remove(cands[0])\n",
             new="        cands = []   # mutation: a moved spec is a deletion plus an addition\n"
                 "        if len(cands) == 1:\n"
                 "            out[h] = cands[0]\n"
                 "            base_only.remove(cands[0])\n",
             test="test_a_moved_spec_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("file-moved"),
             note="a move loses its pairing, so nothing is attributed across it"),
    Mutation(name="a-spec-only-edit-is-refused-again", pair="spec-edited",
             old='        if bd is not None and hd is not None and brefs == hrefs:\n',
             new='        if bd is not None and hd is not None and False:'
                 '   # mutation: a body-only spec edit is refused again\n',
             test="test_a_spec_edit_without_a_code_change_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("spec-edited"),
             note="the gate stops letting a body-only spec edit through, so the review refuses the pair"),
    Mutation(name="a-cfg-is-not-part-of-its-spec", pair="cfg-edited",
             old='    return p.read_text(errors="replace"), '
                 '(cfg.read_text(errors="replace") if cfg.exists() else None)\n',
             new='    return p.read_text(errors="replace"), None   '
                 '# mutation: a spec\'s cfg is not part of it\n',
             test="test_a_cfg_edit_is_classified_introduced_and_fixed_when_reversed",
             probe=_probe("cfg-edited"),
             note="a cfg-only change becomes invisible to the review"),
]


def source_of() -> str:
    """The live source of the module the rows patch."""
    return Path(importlib.import_module(MODULE_NAME).__file__).read_text(encoding="utf-8")


def load(source: str, workspace: Path):
    """Import ``source`` beside the real module under a unique name, so its relative imports resolve
    exactly as the real module's do and nothing reloads the real one. The working tree is never
    written: the patched copy lives in the test's own workspace."""
    unique = f"deixon_engine.review._diff_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    finally:
        path.unlink(missing_ok=True)
    return module


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def measure(row: Mutation, workspace: Path, harness) -> Verdict:
    """One row, both directions: the probe passes on the shipped source and fails on the patched one."""
    source = source_of()
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {MODULE_NAME}.py's source {matches} times, not once")
    healthy = importlib.import_module(MODULE_NAME)
    try:
        row.probe(healthy, harness)
    except BaseException as raised:                     # noqa: BLE001 - the exception is the measurement
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(raised).__name__}: {raised}")
    mutant = load(source.replace(row.old, row.new), workspace)
    try:
        row.probe(mutant, harness)
    except BaseException as raised:                     # noqa: BLE001
        if isinstance(raised, AssertionError):
            return Verdict(row, True, f"AssertionError: {raised}")
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, not an assertion: {raised}")
    finally:
        sys.modules.pop(getattr(mutant, "__name__", ""), None)
    return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")


def test_every_mutation_row_bites(harness, tmp_path):
    """The table, executed: each row disables one shape's classification, and the probe that replays
    the named test over the same trees fails only under the patch."""
    verdicts = [measure(row, tmp_path, harness) for row in MUTATIONS]
    table = "\n".join(f"{v.row.name} -- {'bites' if v.bit else 'DOES NOT BITE'}: {v.detail}"
                      f"\n    {v.row.note}" for v in verdicts)
    assert all(v.bit for v in verdicts), table
    assert [v.row.name for v in verdicts] == [row.name for row in MUTATIONS]
