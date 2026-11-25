"""Reproduction harness for Inventory.tla's NoOversell (agent-written; run by deixon_engine.repro).

It builds the real system, names the interleaving points by a fragment of the code's own
source (the code under test is not edited), and checks the property on real state.
Thread t runs on copy ((t - 1) mod copies) + 1, as InstOf does in the spec.
"""

from dxshim.scheduler import locate

from shop import db
from shop.inventory import service

POINTS = {"read": (service, "SELECT qty FROM stock WHERE sku"),
          "write": (service, "if row is None or row[0] < qty")}

INITIAL = 1


def setup(copies):
    conn = db.connect()
    conn.execute("INSERT INTO stock (sku, qty) VALUES ('sku1', ?)", (INITIAL,))
    return {"conn": conn, "services": [service.InventoryService(conn) for _ in range(copies)]}


def workers(ctx, threads):
    copies = len(ctx["services"])

    def one(t):
        svc = ctx["services"][(int(t) - 1) % copies]
        return lambda: svc.reserve("sku1")
    return {t: one(t) for t in threads}


def points():
    return {locate(mod, frag): step for step, (mod, frag) in POINTS.items()}


def check(ctx, results):
    sold = sum(1 for r in results.values() if r)
    left = ctx["conn"].execute("SELECT qty FROM stock WHERE sku = 'sku1'").fetchone()[0]
    if left + sold != INITIAL:
        return f"{sold} reservations succeeded but stock fell by {INITIAL - left}: oversold"
    return None
