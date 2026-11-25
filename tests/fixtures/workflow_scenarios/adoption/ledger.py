"""Unbound ledger: new code no requirement covers (S3e).

transfer moves money between accounts without a lock; run_batch runs it in
worker threads. settle only reads.
"""

import threading

balances = {"a": 10, "b": 10}


def transfer(src, dst, amt):
    if balances.get(src, 0) >= amt:
        balances[src] -= amt
        balances[dst] = balances.get(dst, 0) + amt


def run_batch(pairs):
    threads = [threading.Thread(target=transfer, args=p) for p in pairs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def settle():
    return sum(balances.values())
