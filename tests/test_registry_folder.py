"""The folder-backed registry (registry/folder.py)."""

import json
import threading
from pathlib import Path

import pytest

from deixon_engine.errors import (
    Refusal,
    RegistryFormatRefused,
    RegistryKindRefused,
    VersionImmutable,
)
from deixon_engine.registry.folder import (
    REGISTRY_FORMAT_VERSION,
    check_storable,
    create_registry,
    open_registry,
)


def test_create_and_open(tmp_path):
    reg = create_registry(tmp_path / "reg")
    meta = json.loads((tmp_path / "reg" / "REGISTRY.json").read_text())
    assert meta["format"] == REGISTRY_FORMAT_VERSION == 1
    assert meta["created_at"] and meta["engine"].startswith("deixon-engine/")
    same = open_registry(tmp_path / "reg")
    assert same.root == reg.root
    again = create_registry(tmp_path / "reg")   # idempotent
    assert json.loads((tmp_path / "reg" / "REGISTRY.json").read_text()) == meta


def test_open_missing_refused(tmp_path):
    with pytest.raises(RegistryFormatRefused):
        open_registry(tmp_path / "absent")


def test_newer_format_refused(tmp_path):
    root = tmp_path / "reg"
    root.mkdir()
    (root / "REGISTRY.json").write_text(json.dumps({"format": 999}) + "\n")
    with pytest.raises(RegistryFormatRefused) as exc:
        open_registry(root)
    assert "newer" in str(exc.value)
    assert isinstance(exc.value, Refusal)


def test_malformed_format_refused(tmp_path):
    root = tmp_path / "reg"
    root.mkdir()
    (root / "REGISTRY.json").write_text("not json\n")
    with pytest.raises(RegistryFormatRefused):
        open_registry(root)


def test_immutable_write(tmp_path):
    reg = create_registry(tmp_path / "reg")
    assert reg.put_immutable(("interfaces", "b", "v1", "i.json"), b'{"a":1}') is True
    assert reg.put_immutable(("interfaces", "b", "v1", "i.json"), b'{"a":1}') is False
    with pytest.raises(VersionImmutable) as exc:
        reg.put_immutable(("interfaces", "b", "v1", "i.json"), b'{"a":2}')
    assert "immutable once written" in str(exc.value)
    assert reg.read_bytes(("interfaces", "b", "v1", "i.json")) == b'{"a":1}'


def test_mutable_write(tmp_path):
    reg = create_registry(tmp_path / "reg")
    reg.put_mutable(("interfaces", "b", "LATEST"), b"v1")
    reg.put_mutable(("interfaces", "b", "LATEST"), b"v2")
    assert reg.read_bytes(("interfaces", "b", "LATEST")) == b"v2"


def test_append_jsonl_prefix_stable(tmp_path):
    reg = create_registry(tmp_path / "reg")
    reg.append_jsonl(("pins.jsonl",), {"a": 1})
    before = (tmp_path / "reg" / "pins.jsonl").read_bytes()
    reg.append_jsonl(("pins.jsonl",), {"a": 2})
    after = (tmp_path / "reg" / "pins.jsonl").read_bytes()
    assert after.startswith(before) and after != before   # an existing line never changes
    assert reg.read_jsonl(("pins.jsonl",)) == [{"a": 1}, {"a": 2}]
    assert reg.read_jsonl(("missing.jsonl",)) == []


def test_concurrent_appends_well_formed(tmp_path):
    reg = create_registry(tmp_path / "reg")
    errors = []

    def worker(n):
        try:
            for i in range(50):
                reg.append_jsonl(("pins.jsonl",), {"w": n, "i": i})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    rows = reg.read_jsonl(("pins.jsonl",))
    assert len(rows) == 100
    assert {(r["w"], r["i"]) for r in rows} == {(w, i) for w in (0, 1) for i in range(50)}


def test_cache_secret_refused():
    with pytest.raises(RegistryKindRefused):
        check_storable("cache")
    with pytest.raises(RegistryKindRefused):
        check_storable("secret")
    check_storable("contract")
    check_storable("repo")
    check_storable("decision")


def test_rel_escape_rejected(tmp_path):
    reg = create_registry(tmp_path / "reg")
    with pytest.raises(ValueError):
        reg.put_immutable(("..", "x"), b"no")
    with pytest.raises(ValueError):
        reg.put_immutable((), b"no")
    with pytest.raises(ValueError):
        reg.append_jsonl(("a/b",), {})
