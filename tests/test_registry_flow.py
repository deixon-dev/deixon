"""Dependants, re-check plans, promotion (two-repo flow)."""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.compose.composition import check_composition
from deixon_engine.compose.interfaces import (
    bind_client,
    check_refinement,
    dependants,
    library,
    promote,
    publish_interface,
    recheck_plan,
    stale_dependants,
)
from deixon_engine.errors import PromotionBlocked, Refusal
from deixon_engine.index.python import build_index
from deixon_engine.layout import get_or_create_root_id, pin_overrides, resolve_ref
from deixon_engine.registry.folder import create_registry
from deixon_engine.workflow.waivers import WaiverRefused, record_recheck_waiver

FIX = Path(__file__).resolve().parent / "fixtures" / "registry" / "two-repo"
UNFIX = 'PCharge(o) == /\\ o \\in checked\n              /\\ status[o] = "reserved"\n'
V2 = 'PCharge(o) == /\\ o \\in checked\n'


@pytest.fixture
def world(tmp_path):
    dest = tmp_path / "two-repo"
    shutil.copytree(FIX, dest)
    reg = create_registry(tmp_path / "reg")
    pay, orders = dest / "payments", dest / "orders"
    for tree in (pay, orders):
        (tree / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    return {"pay": pay, "orders": orders, "reg": reg}


def _publish(tree, bundle, iface, mod):
    return publish_interface(build_index(tree), (bundle,), tree / iface,
                             module_spec=tree / ".deixon" / mod)


def test_two_repo_promotion_flow(world):
    pay, orders, reg = world["pay"], world["orders"], world["reg"]
    v1 = _publish(pay, "payments", "Payments_Iface.tla", "PaymentsMod.tla").version
    _publish(orders, "orders", "Orders_Iface.tla", "OrdersMod.tla")
    bind_client(orders, "payments", "orders")
    assert dependants(pay, "payments") == [
        {"client": "orders", "client_root_id": get_or_create_root_id(orders),
         "version": v1, "at": dependants(pay, "payments")[0]["at"]}]
    v, _ = check_composition(orders / "system" / "ShopSystem.tla",
                             orders / "system" / "ShopSystem.cfg",
                             root=orders, falsify=False, client=("orders",))
    assert v.outcome == "clean", "v1 composition holds"
    assert v.neighbours["payments"] == f"published (reg:interfaces/payments@{v1})"

    iface = pay / "Payments_Iface.tla"
    text = iface.read_text()
    assert text.count(UNFIX) == 1
    iface.write_text(text.replace(UNFIX, V2))
    v2 = _publish(pay, "payments", "Payments_Iface.tla", "PaymentsMod.tla").version
    assert v2 != v1
    assert (reg.root / "interfaces" / "payments" / "LATEST").read_text() == v1
    stale = stale_dependants(pay, "payments", v2)
    assert [d["client"] for d in stale] == ["orders"]

    plan = recheck_plan(orders, "payments", v2)
    assert plan["module"] == "Payments_Iface"
    assert [(c["tool"], Path(c["module"]).name) for c in plan["checks"]] == [
        ("composition_check", "ShopSystem.tla")]

    r, _ = check_refinement(pay / ".deixon" / "PaymentsMod.tla",
                            pay / ".deixon" / "PaymentsMod.cfg",
                            resolve_ref(f"reg:interfaces/payments@{v2}", pay) / "Payments_Iface.tla",
                            profile="none", lib=[resolve_ref(f"reg:interfaces/payments@{v2}", pay)])
    assert r.outcome == "clean", "v2 holds for payments locally"

    trees = {get_or_create_root_id(orders): orders}
    with pytest.raises(PromotionBlocked) as exc:
        promote(pay, "payments", v2, trees)
    assert "orders: fail (1 checks)" in str(exc.value)   # the re-check ran and failed, not vacuous
    assert (reg.root / "interfaces" / "payments" / "LATEST").read_text() == v1

    record_recheck_waiver(orders, "payments", v2,
                          {"action": "accept", "request_id": "test-waiver"}, client="orders")
    out = promote(pay, "payments", v2, trees)
    assert out["previous"] == v1 and out["waived"] == ["orders"]
    assert (reg.root / "interfaces" / "payments" / "LATEST").read_text() == v2
    assert dependants(pay, "payments")[0]["version"] == v1   # pins move only by rebind
    again = promote(pay, "payments", v2, trees)   # idempotent: waiver persists
    assert again["previous"] == v2 and again["waived"] == ["orders"]


def test_promote_refusals(world):
    pay = world["pay"]
    _publish(pay, "payments", "Payments_Iface.tla", "PaymentsMod.tla")
    with pytest.raises(Refusal):
        promote(pay, "payments", "deadbeefcafe")
    plain = pay.parent / "plain"
    plain.mkdir()
    with pytest.raises(Refusal):
        promote(plain, "payments", "whatever")
    with pytest.raises(Refusal):
        recheck_plan(plain, "payments", "whatever")
    with pytest.raises(WaiverRefused):
        record_recheck_waiver(pay, "payments", "v", {"action": "declined"})


def test_dependants_without_registry(tmp_path):
    import shutil as _shutil
    dest = tmp_path / "solo"
    _shutil.copytree(FIX / "payments", dest)
    _publish(dest, "payments", "Payments_Iface.tla", "PaymentsMod.tla")
    bind_client(dest, "payments", "orders")
    assert dependants(dest, "payments") == [
        {"client": "orders", "client_root_id": None,
         "version": dependants(dest, "payments")[0]["version"], "at": None}]


def test_library_tolerates_out_of_clone_pin_key(world):
    index = build_index(world["pay"])
    assert isinstance(library(index, ("phantom",)), list)


def test_pin_override_beats_pin(world):
    pay = world["pay"]
    v1 = _publish(pay, "payments", "Payments_Iface.tla", "PaymentsMod.tla").version
    bind_client(pay, "payments", "orders")
    iface = pay / "Payments_Iface.tla"
    iface.write_text(iface.read_text().replace(UNFIX, V2))
    v2 = _publish(pay, "payments", "Payments_Iface.tla", "PaymentsMod.tla").version
    index = build_index(pay)
    lib = library(index, ("orders",))
    assert lib[0].name == v1
    with pin_overrides({"payments": v2}):
        assert library(index, ("orders",))[0].name == v2
    assert library(index, ("orders",))[0].name == v1
