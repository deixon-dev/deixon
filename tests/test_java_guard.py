"""Review, gate_change and the guard on Java changes."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from deixon_engine.guard import java_canonical as jc
from deixon_engine.guard import jit
from deixon_engine.guard.canonical import canon_id, statement_multiset

SRC = "app/src/main/java/fx/Account.java"
BASE = """package fx;

public class Account {
    private int balance;
    private final Object lock = new Object();

    public void deposit(int n) {
        synchronized (lock) {
            balance = balance + n;
        }
    }

    public int read() {
        synchronized (lock) {
            return balance;
        }
    }

    public void start() {
        new Thread(() -> deposit(1)).start();
        new Thread(() -> read()).start();
    }
}
"""
SPEC = """---- MODULE Account ----
EXTENDS Integers
VARIABLES
    \\* @code fx.Account.balance
    balance
Init == balance = 0
\\* @code fx.Account.deposit
Deposit == balance < 2 /\\ balance' = balance + 1
Done == balance = 2 /\\ UNCHANGED balance
Next == Deposit \\/ Done
TypeOK == balance \\in 0..2
Inv == balance <= 2
====
"""


def _commit(repo: Path, msg: str) -> None:
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", msg], check=True)


def _edit(repo: Path, old: str, new: str) -> None:
    p = repo / SRC
    text = p.read_text()
    assert text.count(old) == 1, old
    p.write_text(text.replace(old, new))


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """base, then an unlocked write from another thread (sem), then whitespace and comments only (ws)."""
    r = tmp_path_factory.mktemp("jrepo")
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(r), "config", k, v], check=True)
    (r / SRC).parent.mkdir(parents=True)
    (r / "app" / "pom.xml").write_text("<project/>\n")
    (r / SRC).write_text(BASE)
    (r / "app" / ".deixon").mkdir()
    (r / "app" / ".deixon" / "Account.tla").write_text(SPEC)
    (r / "app" / ".deixon" / "Account.cfg").write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT Inv\n")
    _commit(r, "base")
    _edit(r, "    public void start() {\n",
          "    public void reset() {\n        balance = 0;\n    }\n\n    public void start() {\n"
          "        new Thread(() -> reset()).start();\n")
    _commit(r, "sem")
    _edit(r, "    public void reset() {\n        balance = 0;\n",
          "    /** Clears the balance. */\n    public void reset()   {\n\n        balance   =   0;   // no lock\n")
    _edit(r, "        synchronized (lock) {\n            balance = balance + n;",
          "        synchronized (lock)\n        {\n            balance = balance + n;   /* under the lock */")
    _commit(r, "ws")
    return r


def _run(repo, base, head):
    return jit.run(str(repo), base, head, "app", cache=False)


def test_an_unlocked_write_from_another_thread_is_flagged(repo):
    code, report, stats = _run(repo, "HEAD~2", "HEAD~1")
    assert stats["rederived"] and stats["items"] >= 1 and code == 0
    assert "fx.Account.balance" in report


def test_a_whitespace_and_comment_only_commit_is_not_flagged(repo):
    code, report, stats = _run(repo, "HEAD~1", "HEAD")
    assert stats["rederived"] and stats["slices"] >= 1           # there is a slice, and it did not change
    assert stats["items"] == 0 and "no temporal or structural change" in report


def _body(text: str) -> jc.JavaBody:
    return jc.JavaBody("m", tuple(jc._method_body(jc.tokens(text))))


def test_a_renamed_local_or_method_keeps_the_canonical_id():
    a = _body("void put(int n) { int t = count + n; count = t; }")
    b = _body("void add(int k) { int sum = count + k; count = sum; }")
    assert canon_id(a, keep_attrs={"count"}) == canon_id(b, keep_attrs={"count"})
    c = _body("void put(int n) { int t = total + n; total = t; }")         # other state
    assert canon_id(a, keep_attrs={"count"}) != canon_id(c, keep_attrs={"total"})


def test_a_literal_change_keeps_the_shape_id_and_changes_the_strict_one():
    a, b = _body('void f() { x = 1; log("a"); }'), _body('void f() { x = 2; log("b"); }')
    assert canon_id(a, keep_attrs={"x"}) == canon_id(b, keep_attrs={"x"})
    assert canon_id(a, shape=False, keep_attrs={"x"}) != canon_id(b, shape=False, keep_attrs={"x"})
    assert canon_id(_body("void f() { x = true; }"), keep_attrs={"x"}) != \
        canon_id(_body("void f() { x = false; }"), keep_attrs={"x"})


def test_top_level_statements_split_at_blocks_and_semicolons():
    b = _body("void f() { if (a) { x = 1; } else { x = 2; } try { g(); } finally { h(); } y = new int[] {1, 2}; }")
    assert len(statement_multiset(b, {"x", "y"})) == 3


def test_review_diff_reports_the_touched_java_method_and_rechecks_the_spec(repo, tmp_path):
    from deixon_engine.review.diff import review
    for ref, d in (("HEAD~2", "base"), ("HEAD~1", "head")):
        jit._export(str(repo), ref, tmp_path / d)
    r = review(tmp_path / "base" / "app", tmp_path / "head" / "app", service="lib")
    assert "fx.Account.reset" in r["touched"]["symbols"]
    m = next(m for m in r["modules"] if ".deixon/Account.tla" in "".join(m["checks"]))
    assert all(v.get("outcome") == "clean" for v in m["checks"].values())
    assert all(v.get("outcome") == "clean" for v in m["base_checks"].values())


def test_gate_change_maps_a_java_diff_onto_the_slice_it_touches(repo, tmp_path):
    from deixon_engine.survey.gate import gate
    from deixon_engine.survey.store import SpecStore, tree_fingerprint
    head = tmp_path / "head"
    jit._export(str(repo), "HEAD~1", head)
    props, _, _ = jit._propose(head)
    store = SpecStore(tmp_path / "store")
    fp = store.save_snapshot(head, {"proposals": props, "pattern_proposals": []})["fingerprint"]
    assert fp == tree_fingerprint(head) and fp != tree_fingerprint(tmp_path / "store")   # the .java files count
    diff = subprocess.run(["git", "-C", str(repo), "diff", "-U0", "HEAD~2", "HEAD~1"], capture_output=True,
                          text=True, check=True).stdout
    g = gate(store=store, baseline=fp, root=head, diff=diff)["guardrails"]
    hit = next(a for a in g["affected"] if "fx.Account.reset" in a["functions"])
    assert hit["tier"] == "direct" and hit["modules"] == ["fx.Account"]
    assert not g["unmapped_files"]


RACE = r'''---- MODULE Race ----
EXTENDS Integers
T == {"d", "z"}
VARIABLES
    \* @code fx.Account.balance
    balance,
    pc
vars == <<balance, pc>>
Init == balance = 1 /\ pc = [t \in T |-> "start"]
\* @code fx.Account.deposit
Deposit(t) == t = "d" /\ pc[t] = "start" /\ balance' = balance + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @code fx.Account.reset
Reset(t) == t = "z" /\ pc[t] = "start" /\ balance' = 0 /\ pc' = [pc EXCEPT ![t] = "done"]
Done == (\A t \in T : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in T : Deposit(t) \/ Reset(t)) \/ Done
TypeOK == balance \in 0..3 /\ pc \in [T -> {"start", "done"}]
ResetLast == pc["z"] = "done" => balance = 0
====
'''


def test_a_curated_property_on_a_java_package_is_confirmed_by_the_java_checks(repo, tmp_path):
    head = tmp_path / "head"
    jit._export(str(repo), "HEAD~1", head)
    sv = head / "app" / ".deixon"
    (sv / "Race.tla").write_text(RACE)
    (sv / "Race.cfg").write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT ResetLast\n")
    # the Python confirmation, given this tree, cannot see the Java methods: it says uncertain
    assert jit.property_verdict(head, "app", "Race.tla", "Race.cfg") == "confirmed"
    assert jit.property_inputs([("app/src/main/java/fx/Account.java", "b1")], "app", "tla") != \
        jit.property_inputs([("app/src/main/java/fx/Account.java", "b2")], "app", "tla")
