"""Verified jar fetching: resolution order, download, hash refusal."""

import hashlib

import pytest

from deixon_engine.errors import BackendUnavailable
from deixon_engine.tools import fetch
from deixon_engine.tools.fetch import manifest


@pytest.fixture
def payload(tmp_path):
    p = tmp_path / "up" / "a.jar"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"fake-jar-bytes")
    return p


def _manifest(monkeypatch, payload, sha=None):
    sha = sha or hashlib.sha256(payload.read_bytes()).hexdigest()
    monkeypatch.setattr(fetch, "manifest",
                        lambda: {"a.jar": {"url": payload.as_uri(), "sha256": sha}})
    return sha


def test_download_verifies_hash(payload, tmp_path):
    dest = tmp_path / "a.jar"
    fetch.download(payload.as_uri(), dest, hashlib.sha256(payload.read_bytes()).hexdigest())
    assert dest.read_bytes() == b"fake-jar-bytes"


def test_download_refuses_bad_hash(payload, tmp_path):
    with pytest.raises(BackendUnavailable):
        fetch.download(payload.as_uri(), tmp_path / "a.jar", "0" * 64)
    assert not (tmp_path / "a.jar").exists()


def test_resolve_prefers_env_dir(monkeypatch, payload, tmp_path):
    _manifest(monkeypatch, payload)
    env = tmp_path / "env"
    env.mkdir()
    (env / "a.jar").write_bytes(b"fake-jar-bytes")
    monkeypatch.setenv("DX_TOOLS_DIR", str(env))
    assert fetch.resolve_jar("a.jar") == env / "a.jar"


def test_resolve_downloads_to_cache(monkeypatch, payload, tmp_path):
    _manifest(monkeypatch, payload)
    cache = tmp_path / "cache"
    monkeypatch.delenv("DX_TOOLS_DIR", raising=False)
    monkeypatch.setattr(fetch, "cache_dir", lambda: cache)
    got = fetch.resolve_jar("a.jar")
    assert got == cache / "a.jar" and got.read_bytes() == b"fake-jar-bytes"


def test_resolve_replaces_corrupt_cache(monkeypatch, payload, tmp_path):
    _manifest(monkeypatch, payload)
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "a.jar").write_bytes(b"corrupt")
    monkeypatch.setattr(fetch, "cache_dir", lambda: cache)
    got = fetch.resolve_jar("a.jar")
    assert got.read_bytes() == b"fake-jar-bytes"


def test_resolve_no_fetch_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "manifest",
                        lambda: {"a.jar": {"url": "file:///none", "sha256": "0" * 64}})
    monkeypatch.setattr(fetch, "cache_dir", lambda: tmp_path / "empty")
    monkeypatch.setattr(fetch, "package_tools", lambda: tmp_path / "empty")
    assert fetch.resolve_jar("a.jar", fetch=False) is None


def test_manifest_unreadable_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "MANIFEST", tmp_path / "nope.yaml")
    with pytest.raises(BackendUnavailable):
        manifest()


def test_resolve_unpinned_missing_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "manifest", lambda: {})
    monkeypatch.setattr(fetch, "cache_dir", lambda: tmp_path / "empty")
    monkeypatch.setattr(fetch, "package_tools", lambda: tmp_path / "empty")
    with pytest.raises(BackendUnavailable):
        fetch.resolve_jar("nope.jar")


# ----------------------------------------------------------------------------- mirror, then upstream

def _two_sources(monkeypatch, tmp_path, mirror_bytes, upstream_bytes, want=b"fake-jar-bytes"):
    m = tmp_path / "mirror" / "a.jar"
    u = tmp_path / "upstream" / "a.jar"
    for path, data in ((m, mirror_bytes), (u, upstream_bytes)):
        if data is not None:
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
    monkeypatch.setattr(fetch, "manifest", lambda: {"a.jar": {
        "mirror": m.as_uri(), "url": u.as_uri(), "sha256": hashlib.sha256(want).hexdigest()}})
    monkeypatch.delenv("DX_TOOLS_DIR", raising=False)
    monkeypatch.setattr(fetch, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(fetch, "package_tools", lambda: tmp_path / "empty")
    return m, u


def test_sources_try_the_mirror_first():
    assert fetch.sources({"url": "u", "mirror": "m"}) == ["m", "u"]
    assert fetch.sources({"url": "u"}) == ["u"]


def test_resolve_uses_the_mirror_when_upstream_is_rebuilt(monkeypatch, tmp_path):
    _two_sources(monkeypatch, tmp_path, b"fake-jar-bytes", b"rebuilt-upstream-bytes")
    assert fetch.resolve_jar("a.jar").read_bytes() == b"fake-jar-bytes"


def test_resolve_falls_back_to_upstream_when_the_mirror_is_unreachable(monkeypatch, tmp_path):
    _two_sources(monkeypatch, tmp_path, None, b"fake-jar-bytes")
    assert fetch.resolve_jar("a.jar").read_bytes() == b"fake-jar-bytes"


def test_resolve_falls_back_when_the_mirror_serves_wrong_bytes(monkeypatch, tmp_path):
    _two_sources(monkeypatch, tmp_path, b"tampered", b"fake-jar-bytes")
    assert fetch.resolve_jar("a.jar").read_bytes() == b"fake-jar-bytes"


def test_resolve_refuses_when_no_source_gives_the_pinned_bytes(monkeypatch, tmp_path):
    m, u = _two_sources(monkeypatch, tmp_path, b"tampered", b"rebuilt-upstream-bytes")
    with pytest.raises(BackendUnavailable) as exc:
        fetch.resolve_jar("a.jar")
    assert m.as_uri() in str(exc.value) and u.as_uri() in str(exc.value)
    assert not (tmp_path / "cache" / "a.jar").exists()
