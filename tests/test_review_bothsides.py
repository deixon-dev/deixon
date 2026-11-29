"""Both-sides differential checks for drifted slices (real TLC on both sides).

The tripwire flags a previously unmodeled slice; the agent completes the spec for head code
and authors the same slice for base code (copy + adapt the drifted parts). ``diff_check_slice``
checks each side against its own tree and compares: breaks/restores/same/pre-existing, or
unknown when a side cannot be checked. Each side is checked against its own tree only; a base
verdict is meaningless unless its spec was authored for base code, so property text is never
transplanted or mapped across sides.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.review.bothsides import diff_check_slice

BASE_LEDGER = '''\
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
'''

HEAD_LEDGER = '''\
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
'''

POM = ('<project><modelVersion>4.0.0</modelVersion><groupId>scenario</groupId>'
       '<artifactId>t2</artifactId><version>0</version></project>\n')

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostWithdrawal\n"

RACY_SPEC = """---- MODULE LedgerWithdraw ----
\\* @origin agent
\\* The narrowed lock splits the check from the act: two threads can both pass the check.
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    \\* what each thread read
    seen,
    \\* @origin agent
    \\* @ghost
    \\* the withdrawals that returned true
    paid,
    pc

\\* @origin agent
Threads == {1, 2}

vars == <<balance, seen, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ seen \\in [Threads -> 0..100] /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {"read", "write", "done"}]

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

ATOMIC_SPEC = """---- MODULE LedgerWithdrawBase ----
\\* @origin agent
\\* Base code holds one lock around the whole withdrawal: the check and the act are atomic.
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    \\* the withdrawals that returned true
    paid,
    pc

\\* @origin agent
Threads == {1, 2}

vars == <<balance, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {"run", "done"}]

\\* @origin agent
Init == balance = 100 /\\ paid = 0 /\\ pc = [t \\in Threads |-> "run"]

\\* @origin agent
\\* @code t2.Ledger.withdraw
Withdraw(t) == pc[t] = "run"
               /\\ (IF balance >= 60 THEN balance' = balance - 60 /\\ paid' = paid + 1
                   ELSE UNCHANGED <<balance, paid>>)
               /\\ pc' = [pc EXCEPT ![t] = "done"]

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


@pytest.fixture()
def pair(tmp_path):
    """A git repo at the narrowed-lock change: committed atomic base, racy working tree."""
    repo = tmp_path / "repo"
    src = repo / "src" / "main" / "java" / "t2"
    src.mkdir(parents=True)
    (src / "Ledger.java").write_text(BASE_LEDGER)
    (repo / "pom.xml").write_text(POM)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "base"], check=True)
    (src / "Ledger.java").write_text(HEAD_LEDGER)
    dx = repo / ".deixon"
    dx.mkdir()
    head, base = dx / "LedgerWithdraw.tla", dx / "LedgerWithdrawBase.tla"
    head.write_text(RACY_SPEC)
    (dx / "LedgerWithdraw.cfg").write_text(CFG)
    base.write_text(ATOMIC_SPEC)
    (dx / "LedgerWithdrawBase.cfg").write_text(CFG)
    return repo, head, base


def _check(repo, spec, base_spec):
    return diff_check_slice(repo, "HEAD", spec, base_spec,
                            service="t2-lock-narrowed", profile="library")


def test_narrowed_lock_breaks(pair):
    repo, head, base = pair
    out = _check(repo, head, base)
    assert out["head"]["outcome"] == "violated"
    assert out["head"]["violated"] == "NoLostWithdrawal"
    assert out["base"]["outcome"] == "clean"
    assert out["direction"] == "breaks"


def test_atomic_head_against_racy_base_restores(pair):
    repo, head, base = pair
    out = _check(repo, base, head)
    assert out["head"]["outcome"] == "clean"
    assert out["base"]["outcome"] == "violated"
    assert out["direction"] == "restores"


def test_unchanged_spec_is_same(pair):
    repo, head, base = pair
    out = _check(repo, base, base)
    assert out["direction"] == "same"


def test_racy_both_sides_is_pre_existing(pair):
    repo, head, base = pair
    out = _check(repo, head, head)
    assert out["direction"] == "pre-existing"


def test_typeok_only_cfg_refuses_naming_the_side(pair):
    repo, head, base = pair
    thin = "SPECIFICATION Spec\nINVARIANT TypeOK\n"
    (repo / ".deixon" / "LedgerWithdraw.cfg").write_text(thin)
    with pytest.raises(Refusal, match="head cfg"):
        diff_check_slice(repo, "HEAD", head, base, service="t2-lock-narrowed", profile="library")
    (repo / ".deixon" / "LedgerWithdraw.cfg").write_text(CFG)
    (repo / ".deixon" / "LedgerWithdrawBase.cfg").write_text(thin)
    with pytest.raises(Refusal, match="base cfg"):
        diff_check_slice(repo, "HEAD", head, base, service="t2-lock-narrowed", profile="library")


def test_missing_spec_refuses(pair):
    repo, head, base = pair
    with pytest.raises(Refusal, match="must exist"):
        diff_check_slice(repo, "HEAD", head, repo / ".deixon" / "Missing.tla",
                         service="t2-lock-narrowed", profile="library")


def test_spec_outside_the_repo_refuses(pair, tmp_path):
    repo, head, base = pair
    elsewhere = tmp_path / "Elsewhere.tla"
    elsewhere.write_text(ATOMIC_SPEC)
    (tmp_path / "Elsewhere.cfg").write_text(CFG)
    with pytest.raises(Refusal, match="outside the repo"):
        diff_check_slice(repo, "HEAD", head, elsewhere,
                         service="t2-lock-narrowed", profile="library")


def test_spec_of_no_known_bundle_refuses(pair, tmp_path):
    from deixon_engine.index.tree import tree_index
    from deixon_engine.review.bothsides import _bundle_for
    repo, head, base = pair
    with pytest.raises(Refusal, match="not a module spec"):
        _bundle_for(tree_index(repo), tmp_path / "stray.tla")


def test_unresolvable_base_ref_refuses(pair, tmp_path):
    from deixon_engine.review.bothsides import _export
    repo, head, base = pair
    with pytest.raises(Refusal, match="git archive"):
        _export(repo, "no-such-ref", tmp_path / "dst")


def test_uncheckable_base_yields_unknown_not_a_verdict(pair):
    repo, head, base = pair
    broken = repo / ".deixon" / "Broken.tla"
    broken.write_text("---- MODULE Broken ----\nthis is not tla\n====\n")
    (repo / ".deixon" / "Broken.cfg").write_text(CFG)
    out = _check(repo, head, broken)
    assert "refused" in out["base"]
    assert out["head"]["outcome"] == "violated"
    assert out["direction"] == "unknown"


def test_tool_is_registered():
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    assert "diff_check_slice" in tools


def test_sides_need_no_shared_names(pair):
    """Verdicts are compared, not names: a renamed base property still differentiates."""
    repo, head, base = pair
    renamed = base.read_text().replace("NoLostWithdrawal", "NoLost")
    base.write_text(renamed)
    (repo / ".deixon" / "LedgerWithdrawBase.cfg").write_text(
        CFG.replace("NoLostWithdrawal", "NoLost"))
    out = _check(repo, head, base)
    assert out["base"]["outcome"] == "clean"
    assert out["direction"] == "breaks"


def test_new_specs_pass_the_edit_gate(pair):
    """Graduation adds specs the base lacks; the edit gate only polices edits to existing ones."""
    from deixon_engine.index.tree import tree_index
    from deixon_engine.review.diff import gate_spec_edits
    repo, head, base = pair
    index = tree_index(repo)
    assert gate_spec_edits(None, RACY_SPEC, set(), index, index.bundles[0]) == []
