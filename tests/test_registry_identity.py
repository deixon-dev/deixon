"""Approvals that name who decided."""

import json
import subprocess
from pathlib import Path

import pytest

from deixon_engine.driver.identity import (
    load_signing_key,
    resolve_decided_by,
    verify_approvals,
)
from deixon_engine.driver.keys import keygen
from deixon_engine.errors import Refusal
from deixon_engine.guard.jit import snapshot_registry
from deixon_engine.registry.folder import create_registry


def _git(repo: Path, *args, **kw):
    env = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", **kw.pop("env", {})}
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True, env={**env, **kw})


def test_resolve_driver_key_first(tmp_path, monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"kid-1:{pub}")
    d = resolve_decided_by(tmp_path)
    assert d == {"source": "driver-key", "key_id": "kid-1", "via": "env", "signed": False}


def test_resolve_git_fallback_unverified(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True, capture_output=True)
    _git(tmp_path, "config", "user.email", "t@t")
    assert resolve_decided_by(tmp_path) == {"source": "git", "email": "t@t", "verified": False}


def test_resolve_none_outside_repo(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    assert resolve_decided_by(tmp_path) is None


def test_resolve_none_repo_without_email(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / "empty-home").mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
    assert resolve_decided_by(repo) is None


def test_snapshot_refuses_without_identity(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / "empty-home").mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
    reg = create_registry(tmp_path / "reg")
    with pytest.raises(ValueError, match="who decided"):
        snapshot_registry(reg, str(repo), "pkg", tmp_path / "golden.json",
                          {"version": 1}, "HEAD", [])


def test_signed_approval_verifies_and_tamper_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    reg = create_registry(tmp_path / "reg")
    priv, pub = keygen()
    repo = tmp_path / "repo"
    repo.mkdir()
    store = tmp_path / "golden.json"
    snapshot_registry(reg, str(repo), "pkg", store, {"version": 1}, "HEAD", [],
                      signer={"key_id": "k1", "private_key": priv})
    line = reg.read_jsonl(("approvals.jsonl",))[0]
    assert line["decided_by"] == {"source": "driver-key", "key_id": "k1", "signed": True}
    assert line["signature"]
    assert verify_approvals(reg, "pkg__golden", {"k1": pub}) == [{"n": 1, "status": "verified"}]
    assert verify_approvals(reg, "pkg__golden", {}) == [{"n": 1, "status": "unknown-key"}]
    p = reg.root / "approvals.jsonl"
    p.write_text(p.read_text().replace('"n": 1', '"n": 2'))
    assert verify_approvals(reg, "pkg__golden", {"k1": pub}) == [{"n": 2, "status": "tampered"}]


def test_unsigned_approval_reports_unsigned(tmp_path, monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k1:{pub}")
    reg = create_registry(tmp_path / "reg")
    repo = tmp_path / "repo"
    repo.mkdir()
    snapshot_registry(reg, str(repo), "pkg", tmp_path / "golden.json",
                      {"version": 1}, "HEAD", [])
    assert verify_approvals(reg, "pkg__golden", {"k1": pub}) == [{"n": 1, "status": "unsigned"}]


def test_load_signing_key(tmp_path, monkeypatch):
    from deixon_engine.driver.keys import write_keypair
    monkeypatch.delenv("DEIXON_DRIVER_KEY", raising=False)
    with pytest.raises(Refusal):
        load_signing_key()
    monkeypatch.setenv("DEIXON_DRIVER_KEY", str(tmp_path / "missing.json"))
    with pytest.raises(Refusal):
        load_signing_key()
    kp = write_keypair(tmp_path / "keys", key_id="k9")
    monkeypatch.setenv("DEIXON_DRIVER_KEY", kp["private"])
    key = load_signing_key()
    assert key["key_id"] == "k9" and len(key["private_key"]) == 64


def test_pins_by_filled_with_git_identity(tmp_path):
    from deixon_engine.compose.interfaces import bind_client
    reg = create_registry(tmp_path / "reg")
    reg.put_immutable(("interfaces", "prov", "v1", "M.tla"), b"---- MODULE M ----\n====\n")
    rec = {"bundle": "prov", "module": "M", "version": "v1", "partial": False,
           "operations": [], "unmodelled": [], "clients": {}}
    reg.put_immutable(("interfaces", "prov", "v1", "interface.json"),
                      json.dumps(rec).encode())
    reg.put_mutable(("interfaces", "prov", "LATEST"), b"v1")
    client = tmp_path / "client"
    (client / ".deixon").mkdir(parents=True)
    (client / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    subprocess.run(["git", "-C", str(client), "init", "-q"], check=True, capture_output=True)
    _git(client, "config", "user.email", "t@t")
    bind_client(client, "prov", "c1")
    assert reg.read_jsonl(("pins.jsonl",))[0]["by"] == {
        "source": "git", "email": "t@t", "verified": False}


def test_copied_waivers_keep_decided_by(tmp_path, monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k1:{pub}")
    reg = create_registry(tmp_path / "reg")
    repo = tmp_path / "repo"
    (repo / ".deixon" / "workflow").mkdir(parents=True)
    (repo / ".deixon" / "workflow" / "waivers.jsonl").write_text(
        json.dumps({"subject": "recheck", "provider": "p", "version": "v",
                    "decided_by": {"action": "accept", "request_id": "r1"}}) + "\n")
    snapshot_registry(reg, str(repo), "pkg", tmp_path / "golden.json",
                      {"version": 1}, "HEAD", [])
    copied = reg.root / "decisions" / "pkg__golden" / "1" / "workflow" / "waivers.jsonl"
    assert json.loads(copied.read_text())["decided_by"] == {"action": "accept", "request_id": "r1"}
