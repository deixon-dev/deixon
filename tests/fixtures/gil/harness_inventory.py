"""Reproduction harness for tests/fixtures/spike/InventoryRace.tla on tests/fixtures/spike/inventory.py.

The lost update needs a thread switched out between ``q = self.qty`` and ``self.qty = q - 1``,
where CPython with the GIL never switches: the reproduction succeeds under the scheduler, and its
GIL analysis must say so.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "spike"))

import inventory  # noqa: E402
from dxshim.scheduler import locate  # noqa: E402


def setup(copies):
    return {"inv": inventory.Inventory(1)}


def workers(ctx, threads):
    return {t: ctx["inv"].reserve for t in threads}


def points():
    return {locate(inventory, "# @step read"): "read", locate(inventory, "# @step write"): "write"}


def check(ctx, results):
    inv = ctx["inv"]
    return None if inv.reservations <= 1 else f"{inv.reservations} reservations of 1 unit"
