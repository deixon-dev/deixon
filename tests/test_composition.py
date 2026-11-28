"""Composition specs, assumed interfaces, per-module requirements, the shared census."""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.compose.composition import (check_assumption, check_composition, lint_composition,
                                                  lint_module_requirements)
from deixon_engine.compose.interfaces import check_refinement, publish_interface, read_record
from deixon_engine.errors import LintRejected, SpecError
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import census
from deixon_engine.survey.coverage import coverage_map
from deixon_engine.tla.text import load_module, read_module

FIX = Path(__file__).resolve().parent / "fixtures"
COMP = FIX / "composition"


@pytest.fixture
def comp(tmp_path) -> Path:
    dest = tmp_path / "composition"
    shutil.copytree(COMP, dest)
    return dest


def _ifaces(root):
    return [root / ".deixon/interfaces/orders", root / ".deixon/interfaces/payments"]


def test_each_module_refines_its_interface_yet_the_composition_is_wrong(comp):
    for mod, iface in (("orders/OrdersMod", "orders/Orders_Iface"), ("payments/PaymentsMod", "payments/Payments_Iface")):
        v, _ = check_refinement(comp / f"{mod}.tla", comp / f"{mod}.cfg",
                                comp / ".deixon/interfaces" / f"{iface}.tla", profile="none", lib=_ifaces(comp))
        assert v.outcome == "clean", mod
    v, run = check_composition(comp / "system/ShopSystem.tla", comp / "system/ShopSystem.cfg", root=comp,
                               falsify=False)
    assert v.outcome == "violated" and v.violated == "CancelledNeverCharged"
    assert [(s.action, s.args) for s in run.trace[1:]] == [("Check", ("o1",)), ("Cancel", ("o1",)), ("Charge", ("o1",))]
    assert v.neighbours == {"orders": "published", "payments": "published"}


def test_the_fixed_payments_interface_makes_the_composition_hold(comp):
    p = comp / ".deixon/interfaces/payments/Payments_Iface.tla"
    p.write_text(p.read_text().replace("PCharge(o) == /\\ o \\in checked\n",
                                       "PCharge(o) == /\\ o \\in checked\n              /\\ status[o] = \"reserved\"\n"))
    v, _ = check_composition(comp / "system/ShopSystem.tla", comp / "system/ShopSystem.cfg", root=comp, falsify=False)
    assert v.outcome == "clean" and v.distinct_states > 1
    # Payments' module spec charges without re-checking, yet refines even the fixed interface: on its
    # own it never sees a cancellation. Refinement is local; state other modules write is the
    # composition spec's to check — which is why the defect shows only there.
    r, _ = check_refinement(comp / "payments/PaymentsMod.tla", comp / "payments/PaymentsMod.cfg", p,
                            profile="none", lib=_ifaces(comp))
    assert r.outcome == "clean"


def test_a_composition_composes_interfaces_only(comp):
    spec = comp / "system/ShopSystem.tla"
    text = spec.read_text()
    spec.write_text(text.replace("O == INSTANCE Orders_Iface", "O == INSTANCE OrdersMod"))
    shutil.copy(comp / "orders/OrdersMod.tla", comp / "system/OrdersMod.tla")
    with pytest.raises(LintRejected) as exc:
        check_composition(spec, comp / "system/ShopSystem.cfg", root=comp, falsify=False)
    assert any(f.code == "COMPOSITION-NOT-INTERFACE" for f in exc.value.findings)
    direct = read_module(text.replace("Cancel(o) == /\\ O!OCancel(o)",
                                      "Cancel(o) == /\\ status' = [status EXCEPT ![o] = \"cancelled\"]\n"
                                      "             /\\ UNCHANGED cancelled"))
    assert any(f.code == "CLIENT-WRITES-NEIGHBOUR" for f in lint_composition(direct, comp))


def test_an_assumption_the_published_interface_does_not_imply_is_reported(comp):
    published = comp / ".deixon/interfaces/billing/Billing_Iface.tla"
    ok, run = check_assumption(comp / "assumed/Billing_Iface.tla", published, {"OrderIds": '{"o1"}'})
    assert not ok and run.outcome == "property"
    assert [s.action for s in run.trace[1:]] == ["BInvoice", "BInvoice"]       # the second invoice
    published.write_text(published.read_text().replace("invoices[o] < 2", "invoices[o] < 1"))
    ok, _ = check_assumption(comp / "assumed/Billing_Iface.tla", published, {"OrderIds": '{"o1"}'})
    assert ok
    other = comp / "assumed/Other.tla"
    other.write_text("---- MODULE Other ----\nVARIABLES nothing_like_it\nS == TRUE /\\ [][TRUE]_nothing_like_it\n====\n")
    with pytest.raises(SpecError):
        check_assumption(other, published, {"OrderIds": '{"o1"}'})


def test_module_specs_carry_only_their_own_requirements(comp):
    reqs = load_requirements(comp / "requirements.md")
    assert reqs.items["R1"].module == "orders" and reqs.items["R5"].module is None
    assert lint_module_requirements(load_module(comp / "system/ShopSystem.tla"), reqs, module=None) == []
    tagged = read_module("---- MODULE OrdersMod ----\n\\* @req R3\nX == 1\n\\* @req R1\nY == 2\n====\n")
    codes = [f.code for f in lint_module_requirements(tagged, reqs, module="orders")]
    assert codes == ["REQ-OTHER-MODULE"]
    comp_tagged = read_module("---- MODULE Sys ----\n\\* @req R1\nX == 1\n====\n")
    assert [f.code for f in lint_module_requirements(comp_tagged, reqs, module=None)] == ["REQ-OWNED-BY-MODULE"]


def test_shared_census_numbers_are_labelled_and_absent_modules_listed(tmp_path):
    shop = tmp_path / "shop"
    shutil.copytree(FIX / "shop", shop)
    shared = {"date": "2026-10-01", "modules": 9,
              "module_names": ["shop", "shop.admin", "shop.inventory", "shop.notify", "shop.orders", "shop.payments",
                               "shop.reports", "shop.billing", "shop.web"],
              "multi_writer": {"orders.status": ["shop.orders", "shop.payments", "shop.reports"]}}
    (shop / ".deixon").mkdir(exist_ok=True)
    ix = build_index(shop)
    c = census(ix, [], shared)
    view = c.shared["multi_writer"]["orders.status"]
    assert view["local"] == ["shop.orders", "shop.payments"] and view["outside this clone"] == ["shop.reports"]
    assert c.shared["modules (shared)"] == 9 and c.shared["modules (local)"] == 6
    absent = [r.bundle for r in coverage_map(ix, c) if r.state == "not in this clone"]
    assert absent == ["shop.billing", "shop.reports", "shop.web"]


def test_interfaces_record_their_owner(tmp_path):
    shop = tmp_path / "shop"
    shutil.copytree(FIX / "shop", shop)
    iface = shop / ".deixon/interfaces/shop.inventory/Inventory_Iface.tla"
    rec = publish_interface(build_index(shop), ("shop.inventory",), iface,
                            module_spec=shop / "shop/inventory/.deixon/Inventory.tla", owner="team-stock")
    assert rec.owner == "team-stock" and read_record(shop, "shop.inventory").owner == "team-stock"
