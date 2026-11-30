"""Renamed specs still pair across a review (by cfg properties / Alloy module line).

A file rename without pairing loses the differential (breaks/restores go
silent as no-base) and, worse, lets unjustified edits ride through the
edit gate as a brand-new spec. Pairing is unique-match-only and audited
in ``renamed``; ambiguous renames stay a deletion plus an addition.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine.review.diff import ReviewRefused, pair_renamed_specs, review

BASE_LEDGER = """\
package t2;

class Ledger {
    private final Object lock = new Object();
    int balance = 100;

    boolean withdraw(int amount) {
        synchronized (lock) {
            if (balance < amount) {
                return false;
            }
            balance = balance - amount;
            return true;
        }
    }
}
"""

HEAD_LEDGER = """\
package t2;

class Ledger {
    private final Object lock = new Object();
    int balance = 100;

    boolean withdraw(int amount) {
        int seen;
        synchronized (lock) {
            seen = balance;
        }
        if (seen < amount) {
            return false;
        }
        synchronized (lock) {
            balance = seen - amount;
        }
        return true;
    }
}
"""

POM = ('<project><modelVersion>4.0.0</modelVersion><groupId>scenario</groupId>'
       '<artifactId>t2</artifactId><version>0</version></project>\n')

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostWithdrawal\n"

SPEC = """---- MODULE {mod} ----
\\* @origin agent
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    paid,
    pc

\\* @origin agent
Threads == {{1, 2}}

vars == <<balance, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {{"run", "done"}}]

\\* @origin agent
Init == balance = 100 /\\ paid = 0 /\\ pc = [t \\in Threads |-> "run"]

\\* @origin agent
\\* @code t2.Ledger.withdraw
{body}

\\* @origin agent
Done == (\\A t \\in Threads : pc[t] = "done") /\\ UNCHANGED vars

\\* @origin agent
Next == (\\E t \\in Threads : Withdraw(t)) \\/ Done

\\* @origin agent
Spec == Init /\\ [][Next]_vars

\\* @origin agent
\\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
"""

ATOMIC_BODY = """Withdraw(t) == pc[t] = "run"
               /\\ (IF balance >= 60 THEN balance' = balance - 60 /\\ paid' = paid + 1
                   ELSE UNCHANGED <<balance, paid>>)
               /\\ pc' = [pc EXCEPT ![t] = "done"]"""

RACY_SPEC = """---- MODULE {mod} ----
\\* @origin agent
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    seen,
    \\* @origin agent
    \\* @ghost
    paid,
    pc

\\* @origin agent
Threads == {{1, 2}}

vars == <<balance, seen, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ seen \\in [Threads -> 0..100] /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {{"read", "write", "done"}}]

\\* @origin agent
Init == balance = 100 /\\ seen = [t \\in Threads |-> 0] /\\ paid = 0 /\\ pc = [t \\in Threads |-> "read"]

\\* @origin agent
\\* @code t2.Ledger.withdraw
Read(t) == pc[t] = "read" /\\ seen' = [seen EXCEPT ![t] = balance]
           /\\ pc' = [pc EXCEPT ![t] = IF balance < 60 THEN "done" ELSE "write"] /\\ UNCHANGED <<balance, paid>>

\\* @origin agent
\\* @code t2.Ledger.withdraw
Write(t) == pc[t] = "write" /\\ balance' = seen[t] - 60 /\\ paid' = paid + 1 /\\ pc' = [pc EXCEPT ![t] = "done"]
            /\\ UNCHANGED seen

\\* @origin agent
Done == (\\A t \\in Threads : pc[t] = "done") /\\ UNCHANGED vars

\\* @origin agent
Next == (\\E t \\in Threads : Read(t) \\/ Write(t)) \\/ Done

\\* @origin agent
Spec == Init /\\ [][Next]_vars

\\* @origin agent
\\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
"""


def _tree(root, ledger, specs):
    src = root / "src" / "main" / "java" / "t2"
    src.mkdir(parents=True)
    (src / "Ledger.java").write_text(ledger)
    (root / "pom.xml").write_text(POM)
    dx = root / ".deixon"
    dx.mkdir()
    for name, text in specs.items():
        (dx / name).write_text(text)
    return root


@pytest.fixture()
def pair(tmp_path):
    base = _tree(tmp_path / "base", BASE_LEDGER,
                 {"LedgerWithdraw.tla": SPEC.format(mod="LedgerWithdraw", body=ATOMIC_BODY),
                  "LedgerWithdraw.cfg": CFG})
    head = _tree(tmp_path / "head", HEAD_LEDGER,
                 {"PoolWithdraw.tla": RACY_SPEC.format(mod="PoolWithdraw"),
                  "PoolWithdraw.cfg": CFG})
    return base, head


def test_pair_by_cfg_properties(tmp_path):
    d = tmp_path
    (d / "A.tla").write_text("---- MODULE A ----\n====\n")
    (d / "A.cfg").write_text(CFG)
    (d / "B.tla").write_text("---- MODULE B ----\n====\n")
    (d / "B.cfg").write_text(CFG)
    assert pair_renamed_specs({"B.tla": d / "B.tla"}, {"A.tla": d / "A.tla"}) == {"B.tla": "A.tla"}


def test_ambiguous_properties_pair_nothing(tmp_path):
    d = tmp_path
    for n in ("A", "B", "C"):
        (d / f"{n}.tla").write_text(f"---- MODULE {n} ----\n====\n")
        (d / f"{n}.cfg").write_text(CFG)
    assert pair_renamed_specs({"C.tla": d / "C.tla"},
                              {"A.tla": d / "A.tla", "B.tla": d / "B.tla"}) == {}


def test_typeok_only_and_missing_cfg_pair_nothing(tmp_path):
    d = tmp_path
    (d / "A.tla").write_text("---- MODULE A ----\n====\n")
    (d / "A.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (d / "B.tla").write_text("---- MODULE B ----\n====\n")
    (d / "B.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (d / "C.tla").write_text("---- MODULE C ----\n====\n")
    assert pair_renamed_specs({"B.tla": d / "B.tla", "C.tla": d / "C.tla"},
                              {"A.tla": d / "A.tla"}) == {}


def test_alloy_pairs_by_module_line(tmp_path):
    d = tmp_path
    (d / "Old.als").write_text("module shop/Order\nsig Item {}\n")
    (d / "New.als").write_text("module shop/Order\nsig Item {}\n")
    assert pair_renamed_specs({"New.als": d / "New.als"}, {"Old.als": d / "Old.als"}) == {
        "New.als": "Old.als"}


def test_renamed_spec_gets_its_differential(pair):
    base, head = pair
    out = review(base, head, service="t2", profile="library")
    mods = {m["bundle"]: m for m in out["modules"]}
    mr = mods["t2"]
    assert mr["renamed"] == {".deixon/PoolWithdraw.tla": ".deixon/LedgerWithdraw.tla"}
    assert mr["checks"][".deixon/PoolWithdraw.tla"]["outcome"] == "violated"
    assert mr["base_checks"][".deixon/PoolWithdraw.tla"]["outcome"] == "clean"
    assert mr["breaks"] == ["NoLostWithdrawal"]
    assert mr["origins"][".deixon/PoolWithdraw.tla"] == "introduced"


def test_rename_cannot_smuggle_unjustified_edits(pair, tmp_path):
    base, head = pair
    bad = (head / ".deixon" / "PoolWithdraw.tla").read_text().replace(
        "* @code t2.Ledger.withdraw", "* @code t2.Vault.open")
    (head / ".deixon" / "PoolWithdraw.tla").write_text(bad)
    with pytest.raises(ReviewRefused, match="does not justify"):
        review(base, head, service="t2", profile="library")
