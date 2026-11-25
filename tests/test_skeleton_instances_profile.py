"""The skeleton's ``Instances`` constant follows the deployment profile.

Agents deleted the generated ``Instances`` in about half of
skeletons: every such target ran under the ``library`` profile, which checks one copy of in-process state, and
model-slice.md tells the agent to keep it 1. So a library skeleton declares no ``Instances``. A profile that kills
pods always declares it: ``Pod_CrashRestart`` is instantiated with ``1..Instances``, and a slice with no in-process
state used to get that line without the constant, which SANY refuses.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_sany
from deixon_engine.deploy.infer import propose
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.index.python import build_index
from deixon_engine.layout import platform_dir
from deixon_engine.skeleton.tla import generate
from deixon_engine.tla.text import read_module

FIX = Path(__file__).resolve().parent / "fixtures"
RESERVE = ["shop.inventory.service.InventoryService.reserve"]      # takes the in-process lock
RESTOCK = ["shop.inventory.service.InventoryService.restock"]      # SQL only: no in-process state


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


@pytest.fixture
def index(shop):
    return build_index(shop)


@pytest.fixture
def models(shop, index):
    return propose(shop, "shop", index=index)


def _parses(tmp_path, text, name):
    path = tmp_path / f"{name}.tla"
    path.write_text(text)
    return run_sany(path, library=[platform_dir()]).ok


def test_a_library_skeleton_declares_no_instances_but_keeps_its_lock(index, tmp_path):
    lib = DeploymentModel("shop", "library", {}, kind="library")
    sk = generate(index, ("shop.inventory",), lib, functions=RESERVE, module="ReserveLib")
    mod = read_module(sk.text)
    assert "Instances" not in mod.constants
    assert "InventoryService_lock" in mod.variables          # the per-object lock is still modelled
    assert _parses(tmp_path, sk.text, "ReserveLib")


def test_control_a_service_profile_with_replicas_still_declares_instances(index, models):
    sk = generate(index, ("shop.inventory",), models["prod"], functions=RESERVE, module="ReserveProd")
    assert "Instances" in read_module(sk.text).constants


def test_control_no_deployment_model_still_declares_instances(index):
    sk = generate(index, ("shop.inventory",), functions=RESERVE, module="ReserveNoModel")
    assert "Instances" in read_module(sk.text).constants


def test_a_pod_killing_profile_declares_instances_even_without_in_process_state(index, models, tmp_path):
    assert "Pod_CrashRestart" in models["prod"].platform_modules()
    sk = generate(index, ("shop.inventory",), models["prod"], functions=RESTOCK, module="RestockProd")
    mod = read_module(sk.text)
    assert "INSTANCE Pod_CrashRestart WITH Instances <- 1..Instances" in sk.text
    assert "Instances" in mod.constants
    assert _parses(tmp_path, sk.text, "RestockProd")
