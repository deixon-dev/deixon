"""A deployment change triggers the pins review's existing profile-change
re-check: a replica-count change re-checks the lost-update property and the
deployment section reports the change with both outcomes."""

import shutil
from pathlib import Path

from deixon_engine.compose.interfaces import bind_client, publish_interface
from deixon_engine.index.python import build_index
from deixon_engine.review.diff import review

FIX = Path(__file__).resolve().parent / "fixtures"
IFACE = ".deixon/interfaces/shop.inventory/Inventory_Iface.tla"
INV = "shop/inventory/.deixon/Inventory.tla"


def _trees(tmp_path):
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE,
                      module_spec=base / INV)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    # HPA bounds dominate Deployment replicas in inference; strip the HPA so the
    # replica count is the instances signal, then differ it across the change.
    for root, replicas in ((base, "1"),):
        p = root / "deploy/prod/shop.yaml"
        p.write_text(p.read_text().split("---")[0].replace("replicas: 3",
                                                           f"replicas: {replicas}"))
    head = tmp_path / "head"
    shutil.copytree(base, head)
    p = head / "deploy/prod/shop.yaml"
    p.write_text(p.read_text().replace("replicas: 1", "replicas: 3"))
    return base, head


def test_replica_change_rechecks_and_reports(tmp_path):
    base, head = _trees(tmp_path)
    r = review(base, head, service="shop", profile="prod")
    prod = r["deployment"]["prod"]
    assert prod["changes"] == ["instances: 1 -> 3"]
    inv = prod["rechecks"]["shop/inventory/.deixon/Inventory.tla"]
    assert inv["base"]["outcome"] and inv["head"]["outcome"]
    assert "lost update" in (inv["head"].get("violated") or "").lower() or \
        inv["head"]["outcome"] == "violated"
