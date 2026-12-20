"""The 15 adequacy-capability feature pins, and the done-gate that re-checks them.

Each capability under ``specs/greenfield/<capability>/`` carries a real (model, requirements)
pair — a concise Alloy model of that capability's stated requirements — pinned through
``pin_feature`` into ``.deixon/greenfield_pins.json``. The pins store paths relative to the
repository root, never machine paths, so the file is portable across checkouts. ``check_pins``
re-runs every pair's done-gate; a later change that breaks a capability's model or requirements
fails here with the offending pair.

The pins guard the feature model+requirements pair, not the engine code: they are regression
goldens for the capability's own spec, the same mechanism ``compose.pin_feature`` provides for
per-feature loops.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.refine.compose import check_pins

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / ".deixon" / "greenfield_pins.json"

CAPABILITIES = ["C1a", "C1b", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9",
                "C10", "C11", "C12", "C13", "C14"]

needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="needs Java and Alloy")


def _pins() -> dict:
    return json.loads(PINS.read_text())


def test_pins_file_lists_all_15_capabilities():
    assert sorted(_pins()) == sorted(CAPABILITIES)


def test_every_pin_names_its_model_and_requirements():
    for cap in CAPABILITIES:
        pin = _pins()[cap]
        assert {"model", "requirements", "model_sha", "requirements_sha"} <= set(pin)
        assert pin["model"] == f"specs/greenfield/{cap}/model.als"
        assert pin["requirements"] == f"specs/greenfield/{cap}/requirements.md"


def test_pins_store_relative_paths_and_the_files_exist():
    for cap in CAPABILITIES:
        pin = _pins()[cap]
        for key in ("model", "requirements"):
            rel = pin[key]
            assert not rel.startswith("/") and not rel.startswith("~"), \
                f"{cap} {key} is not a relative path: {rel}"
            assert ".." not in Path(rel).parts, f"{cap} {key} escapes the repository: {rel}"
            assert Path(rel).is_absolute() is False
            target = ROOT / rel
            assert target.is_file() and target.stat().st_size > 0, f"{cap} {key} missing: {rel}"


@needs_java
def test_check_pins_rechecks_all_15_clean(monkeypatch):
    # pins store repository-relative paths; check_pins resolves them from the working directory,
    # so run from the root exactly as ``pin_feature(root='.')`` wrote them.
    monkeypatch.chdir(ROOT)
    res = check_pins(ROOT)
    assert res["ok"] is True
    assert sorted(res["checked"]) == sorted(CAPABILITIES)
    assert res["broken"] == []
    assert res["moved"] == []
