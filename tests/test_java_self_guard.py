"""A field accessed through a stable receiver while that receiver's
own monitor is held also holds the monitor its class gives itself, so ``account.balance`` under ``synchronized
(account)`` and under ``synchronized (acct)`` share a lock, and ``to.balance`` under ``synchronized (from)`` does
not."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.index.java import JAR, extract, java_inputs

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

ACCOUNT = """package b;

public class Account {
    long balance;

    synchronized void add(long x) {
        balance += x;
    }
}
"""

BANK = """package b;

public class Bank {
    void deposit(Account account, long x) {
        synchronized (account) {
            account.balance += x;
        }
    }

    void withdraw(Account acct, long x) {
        synchronized (acct) {
            acct.balance -= x;
        }
    }

    void transfer(Account from, Account to, long x) {
        synchronized (from) {
            from.balance -= x;
            to.balance += x;
        }
    }

    void moved(Account a, Account other, long x) {
        synchronized (a) {
            a = other;
            a.balance += x;
        }
    }

    Account a;
    Account b;

    public void run() {
        new Thread(() -> deposit(a, 1)).start();
        new Thread(() -> withdraw(a, 1)).start();
        new Thread(() -> a.add(1)).start();
        new Thread(() -> transfer(b, a, 1)).start();
    }
}
"""


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("sg1") / "tree"
    (r / "src" / "main" / "java" / "b").mkdir(parents=True)
    (r / "src" / "main" / "java" / "b" / "Account.java").write_text(ACCOUNT)
    (r / "src" / "main" / "java" / "b" / "Bank.java").write_text(BANK)
    return r


@pytest.fixture(scope="module")
def fns(root):
    return {f["q"]: f for f in extract(root)["functions"]}


def _held(f, line):
    return [a["held"] for a in f["accesses"] if a["state"] == "b.Account.balance" and a["line"] == line
            and a["rw"] == "write"]


def test_a_write_under_its_own_receivers_monitor_holds_the_objects_monitor(fns):
    assert all("monitor:b.Account" in h for h in _held(fns["b.Bank.deposit"], 6))
    assert all("monitor:b.Account" in h for h in _held(fns["b.Bank.withdraw"], 12))
    assert _held(fns["b.Bank.deposit"], 6) and _held(fns["b.Bank.withdraw"], 12)
    assert all("monitor:b.Account" in h for h in _held(fns["b.Bank.transfer"], 18))      # from.balance
    to = _held(fns["b.Bank.transfer"], 19)                                                 # to.balance
    assert to and all("monitor:b.Account" not in h for h in to)


def test_a_reassigned_receiver_gains_nothing(fns):
    moved = _held(fns["b.Bank.moved"], 26)
    assert moved and all("monitor:b.Account" not in h for h in moved)


def _pairs(root):
    out = set()
    for c in java_inputs(root).facts.candidates:
        if c.state != "b.Account.balance":
            continue
        for pair in c.pairs:
            out.add(tuple(sorted({a.function.rsplit(".", 1)[-1] + ":" + str(a.line) for a in pair})))
    return out


def test_own_monitor_writes_do_not_pair_and_the_wrong_lock_still_does(root):
    pairs = _pairs(root)
    flat = {x for p in pairs for x in p}
    assert not {p for p in pairs if set(p) <= {"deposit:6", "withdraw:12", "add:7", "transfer:18"}}
    assert "transfer:19" in flat
