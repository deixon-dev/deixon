"""Registry resolution and versioned interfaces."""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.compose.interfaces import (
    bind_client,
    library,
    neighbours_of,
    publish_interface,
    read_record,
)
from deixon_engine.errors import Refusal, RegistryFormatRefused, SpecError
from deixon_engine.index.python import build_index
from deixon_engine.layout import (
    REGISTRY_ENV,
    get_or_create_root_id,
    registry_for,
    resolve_ref,
    state_path,
    tree_state_path,
)
from deixon_engine.registry.folder import create_registry, pins_for_client
from deixon_engine.survey.policy import PolicyError, load_policy
from deixon_engine.tla.text import read_module

FIX = Path(__file__).resolve().parent / "fixtures"
IFACE = ".deixon/interfaces/shop.inventory/Inventory_Iface.tla"
INV = "shop/inventory/.deixon/Inventory.tla"
CLIENT = ("shop.notify", "shop.orders")
CLIENT_KEY = "shop.notify+shop.orders"


@pytest.fixture
def provider(tmp_path):
    base = tmp_path / "provider"
    shutil.copytree(FIX / "shop", base)
    return base


@pytest.fixture
def reg(tmp_path):
    return create_registry(tmp_path / "reg")


def _publish(base, registry=None):
    if registry is not None:
        (base / ".deixon").mkdir(exist_ok=True)
        (base / ".deixon" / "policy.yaml").write_text(f"registry: {registry.root}\n")
    return publish_interface(build_index(base), ("shop.inventory",), base / IFACE,
                             module_spec=base / INV)


def test_registry_config_file_wins_over_env(tmp_path, monkeypatch, reg):
    other = create_registry(tmp_path / "other")
    tree = tmp_path / "tree"
    (tree / ".deixon").mkdir(parents=True)
    (tree / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    monkeypatch.setenv(REGISTRY_ENV, str(other.root))
    assert registry_for(tree).root == reg.root


def test_registry_config_env_fallback_and_none(tmp_path, monkeypatch, reg):
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.setenv(REGISTRY_ENV, str(reg.root))
    assert registry_for(tree).root == reg.root
    monkeypatch.delenv(REGISTRY_ENV)
    assert registry_for(tree) is None


def test_relative_policy_value_resolves_against_tree(tmp_path, reg):
    tree = tmp_path / "tree"
    (tree / ".deixon").mkdir(parents=True)
    (tree / ".deixon" / "policy.yaml").write_text("registry: ../reg\n")
    assert registry_for(tree).root == reg.root


def test_configured_but_missing_registry_refuses(tmp_path, monkeypatch):
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.setenv(REGISTRY_ENV, str(tmp_path / "nothere"))
    with pytest.raises(RegistryFormatRefused):
        registry_for(tree)


def test_registry_created_after_first_use_resolves(tmp_path, monkeypatch):
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.setenv(REGISTRY_ENV, str(tmp_path / "reg"))
    with pytest.raises(RegistryFormatRefused):
        registry_for(tree)
    create_registry(tmp_path / "reg")
    assert registry_for(tree).root == tmp_path / "reg"


def test_root_id_stable_and_unique(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert get_or_create_root_id(a) == get_or_create_root_id(a)
    assert get_or_create_root_id(a) != get_or_create_root_id(b)
    assert len(get_or_create_root_id(a)) == 32


def test_root_id_malformed_regenerates(tmp_path):
    a = tmp_path / "a"
    (a / ".deixon").mkdir(parents=True)
    (a / ".deixon" / "root_id").write_text("garbage\n")
    assert len(get_or_create_root_id(a)) == 32


def test_publish_writes_tree_and_registry(provider, reg):
    rec = _publish(provider, reg)
    name = "shop.inventory"
    tree_copy = provider / ".deixon" / "interfaces" / name / "Inventory_Iface.tla"
    assert tree_copy.is_file()
    vdir = reg.root / "interfaces" / name / rec.version
    assert (vdir / "Inventory_Iface.tla").read_text() == tree_copy.read_text()
    reg_rec = json.loads((vdir / "interface.json").read_text())
    assert reg_rec["version"] == rec.version and reg_rec["root_id"] == get_or_create_root_id(provider)
    tree_rec = json.loads((provider / ".deixon/interfaces/shop.inventory/interface.json").read_text())
    assert "root_id" not in tree_rec   # the tree schema is frozen
    assert (reg.root / "interfaces" / name / "LATEST").read_text() == rec.version
    assert read_record(provider, name).version == rec.version   # routed read
    _publish(provider, reg)   # same bytes again: no-op, no error


def test_bind_pins_to_registry(provider, reg, tmp_path):
    rec = _publish(provider, reg)
    client_tree = tmp_path / "client"
    (client_tree / ".deixon").mkdir(parents=True)
    (client_tree / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    bind_client(client_tree, "shop.inventory", CLIENT_KEY)
    pins = reg.read_jsonl(("pins.jsonl",))
    assert len(pins) == 1
    assert pins[0]["client"] == CLIENT_KEY and pins[0]["provider"] == "shop.inventory"
    assert pins[0]["version"] == rec.version
    assert pins[0]["client_root_id"] == get_or_create_root_id(client_tree)
    assert pins[0]["by"] is None   # the approval's decided_by
    tree_rec = json.loads((provider / ".deixon/interfaces/shop.inventory/interface.json").read_text())
    assert tree_rec["clients"] == {}   # pins live in the registry, not the tree record
    assert pins_for_client(reg, CLIENT_KEY) == {"shop.inventory": rec.version}


def test_library_prefers_pin_over_latest(provider, reg):
    v1 = _publish(provider, reg).version
    bind_client(provider, "shop.inventory", CLIENT_KEY)
    (provider / IFACE).write_text((provider / IFACE).read_text() + "\n\\* v2\n")
    v2 = _publish(provider, reg).version
    assert v2 != v1
    # publishing leaves LATEST alone (promotion moves it)
    assert (reg.root / "interfaces" / "shop.inventory" / "LATEST").read_text() == v1
    index = build_index(provider)
    lib = library(index, CLIENT)
    assert lib[0] == reg.root / "interfaces" / "shop.inventory" / v1
    lib2 = library(index, ("shop.inventory",))
    assert lib2[0] == reg.root / "interfaces" / "shop.inventory" / v1
    tree_dir = tree_state_path(provider, "interfaces", "shop.inventory")
    assert tree_dir in lib and lib.index(tree_dir) > 0   # tree copies stay as fallback


def test_neighbours_name_references(provider, reg):
    v1 = _publish(provider, reg).version
    bind_client(provider, "shop.inventory", CLIENT_KEY)
    (provider / IFACE).write_text((provider / IFACE).read_text() + "\n\\* v2\n")
    v2 = _publish(provider, reg).version
    index = build_index(provider)
    mod = read_module("---- MODULE C ----\nEXTENDS Naturals\nI == INSTANCE Inventory_Iface\n====\n")
    assert neighbours_of(index, mod, client=CLIENT) == {
        "shop.inventory": f"published (reg:interfaces/shop.inventory@{v1})"}
    # LATEST still v1 (publish leaves it; only promote moves it)
    assert neighbours_of(index, mod) == {
        "shop.inventory": f"published (reg:interfaces/shop.inventory@{v1})"}


def test_neighbours_refuse_an_interface_dir_with_two_specs(provider):
    _publish(provider, None)
    d = provider / ".deixon/interfaces/shop.inventory"
    (d / "Old_Iface.tla").write_text((d / "Inventory_Iface.tla").read_text())
    index = build_index(provider)
    mod = read_module("---- MODULE C ----\nEXTENDS Naturals\nI == INSTANCE Inventory_Iface\n====\n")
    with pytest.raises(SpecError, match="several specs") as exc:
        neighbours_of(index, mod)
    assert "Old_Iface.tla" in str(exc.value) and "Inventory_Iface.tla" in str(exc.value)


def test_resolve_ref(provider, reg):
    v1 = _publish(provider, reg).version
    p = resolve_ref(f"reg:interfaces/shop.inventory@{v1}", provider)
    assert p == reg.root / "interfaces" / "shop.inventory" / v1
    assert (p / "Inventory_Iface.tla").is_file()
    with pytest.raises(Refusal):
        resolve_ref("not-a-ref", provider)
    with pytest.raises(Refusal):
        resolve_ref("reg:interfaces/shop.inventory@deadbeefcafe", provider)
    with pytest.raises(Refusal):
        resolve_ref("reg:widgets/store@1", provider)
    with pytest.raises(Refusal):
        resolve_ref(f"reg:interfaces/shop.inventory@{v1}", provider.parent / "plain")


def test_tlc_uses_first_library_hit(tmp_path):
    main = tmp_path / "Main.tla"
    main.write_text("---- MODULE Main ----\nEXTENDS Lib, Naturals\nVARIABLE x\nInit == x = Start\n"
                    "Next == x' = Step(x)\nSpec == Init /\\ [][Next]_x\nProp == x = 1\n====\n")
    (tmp_path / "Main.cfg").write_text("SPECIFICATION Spec\nINVARIANT Prop\n")
    v1, v2 = tmp_path / "v1", tmp_path / "v2"
    v1.mkdir()
    v2.mkdir()
    (v1 / "Lib.tla").write_text("---- MODULE Lib ----\nStart == 1\nStep(x) == x\n====\n")
    (v2 / "Lib.tla").write_text("---- MODULE Lib ----\nStart == 1\nStep(x) == 2\n====\n")
    assert run_tlc(main, tmp_path / "Main.cfg", library=[v1, v2], timeout=120).outcome == "clean"
    assert run_tlc(main, tmp_path / "Main.cfg", library=[v2, v1], timeout=120).outcome == "invariant"


def test_routing_only_touches_interfaces(provider, reg, monkeypatch):
    monkeypatch.setenv(REGISTRY_ENV, str(reg.root))
    assert state_path(provider, "interfaces", "x").is_relative_to(reg.root)
    assert state_path(provider, "interfaces").is_relative_to(reg.root)
    assert not state_path(provider, "greenfield_pins.json").is_relative_to(reg.root)
    assert not state_path(provider, "policy.yaml").is_relative_to(reg.root)


def test_policy_loader_accepts_registry(tmp_path):
    tree = tmp_path / "tree"
    (tree / ".deixon").mkdir(parents=True)
    (tree / ".deixon" / "policy.yaml").write_text("registry: /tmp/reg\n")
    assert load_policy(tree).registry == "/tmp/reg"
    (tree / ".deixon" / "policy.yaml").write_text("registry: [1]\n")
    with pytest.raises(PolicyError):
        load_policy(tree)
