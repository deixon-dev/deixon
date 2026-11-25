"""A control marker explains a failure only when a real check sits beside it.

Otherwise one ``\\* @control <reason>`` line on a spec's only cfg would move its violation out of section 2: a lone
control stays a finding. Mechanism:
1. a control on a spec's only check stays in section 2, labelled "marked as a control";
2. a control beside a real check on the same spec, or on the spec it is the control of, is explained as before.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look, real_check_beside

FIX = Path(__file__).resolve().parent / "fixtures"
needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


def _dir(shop: Path) -> Path:
    return shop / "shop" / "inventory" / ".deixon"


def _look(shop: Path) -> dict:
    return first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))


def _section_2(r: dict, cfg: str) -> list[dict]:
    return [m for m in r["sections"]["2_model_level_findings"] if str(m.get("cfg", "")).endswith(cfg)]


def _checked(r: dict) -> dict:
    return {c["cfg"].rsplit("/", 1)[-1]: c for c in r["depth"]["checked"]}


def _mark(cfg: Path, reason: str) -> None:
    cfg.write_text(f"\\* @control {reason}\n" + cfg.read_text())


@needs_java
def test_a_control_on_the_specs_only_check_stays_in_section_2(shop):
    _mark(_dir(shop) / "Inventory.cfg", "the oversell is expected here")
    r = _look(shop)
    [m] = _section_2(r, "Inventory.cfg")
    assert "marked as a control (the oversell is expected here)" in m["label"]
    [c] = r["depth"]["controls"]
    assert c["lone_control"] is True and "explained_by" not in _checked(r)["Inventory.cfg"]


@needs_java
def test_a_control_beside_a_real_check_on_the_same_spec_is_explained(shop):
    d = _dir(shop)
    (d / "Inventory_ctl.cfg").write_text("\\* @control the oversell, shown able to fail\n" + (d / "Inventory.cfg")
                                         .read_text())
    r = _look(shop)
    assert _section_2(r, "Inventory.cfg") and not _section_2(r, "Inventory_ctl.cfg")
    assert "expected violation" in _checked(r)["Inventory_ctl.cfg"]["explained_by"]


@needs_java
def test_a_control_spec_beside_its_real_spec_is_explained(shop):
    d = _dir(shop)
    shutil.copy(d / "Inventory.tla", d / "InventoryControl.tla")
    text = (d / "InventoryControl.tla").read_text().replace("MODULE Inventory", "MODULE InventoryControl", 1)
    (d / "InventoryControl.tla").write_text(text)
    (d / "InventoryControl.cfg").write_text("\\* @control the same model, expected to fail\n"
                                            + (d / "Inventory.cfg").read_text())
    r = _look(shop)
    assert not _section_2(r, "InventoryControl.cfg")
    assert "explained_by" in _checked(r)["InventoryControl.cfg"]


def test_real_check_beside_reads_the_spec_and_its_base(tmp_path):
    base, ctl = tmp_path / "S.tla", tmp_path / "SControl.tla"
    real, marked = tmp_path / "S.cfg", tmp_path / "SControl.cfg"
    real.write_text("SPECIFICATION Spec\n")
    marked.write_text("\\* @control expected\nSPECIFICATION Spec\n")
    assert real_check_beside(ctl, {base: [real], ctl: [marked]})
    assert not real_check_beside(ctl, {base: [], ctl: [marked]})
    assert not real_check_beside(base, {base: [marked]})
    assert real_check_beside(base, {base: [marked, real]})
