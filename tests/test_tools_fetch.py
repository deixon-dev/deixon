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


def test_sources_try_the_mirror_first(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert fetch.sources({"url": "u", "mirror": "m"}) == ["m", "u"]
    assert fetch.sources({"url": "u"}) == ["u"]
    monkeypatch.setenv("GH_TOKEN", "t")
    assert fetch.sources({"url": "u", "mirror": "m", "mirror_api": "a"}) == ["a", "m", "u"]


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


# ----------------------------------------------------------------- mirror auth (private repo)


def test_mirror_request_carries_a_token_but_upstream_never_does(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "t")
    assert fetch._request("https://example.com/m", True).get_header("Authorization") == "Bearer t"
    assert fetch._request("https://example.com/u", False).get_header("Authorization") is None
    api = fetch._request("https://api.github.com/repos/o/r/releases/assets/1", True)
    assert api.get_header("Authorization") == "Bearer t"
    assert api.get_header("Accept") == "application/octet-stream"
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setenv("GITHUB_TOKEN", "g")
    assert fetch._request("https://example.com/m", True).get_header("Authorization") == "Bearer g"
    monkeypatch.delenv("GITHUB_TOKEN")
    assert fetch._request("https://example.com/m", True).get_header("Authorization") is None


def test_resolve_auths_the_mirror_only(monkeypatch, tmp_path):
    calls = []

    def fake_download(url, dest, sha, *, auth=False):
        calls.append((url, auth))
        raise BackendUnavailable("stop")
    monkeypatch.setattr(fetch, "download", fake_download)
    m, u = _two_sources(monkeypatch, tmp_path, b"x", b"y")
    with pytest.raises(BackendUnavailable):
        fetch.resolve_jar("a.jar")
    assert calls == [(m.as_uri(), True), (u.as_uri(), False)]


def test_mirror_404_without_a_token_names_gh_token(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    def boom(req, timeout=300):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(BackendUnavailable, match="GH_TOKEN"):
        fetch.download("https://example.com/m", tmp_path / "a.jar", "0" * 64, auth=True)
    with pytest.raises(BackendUnavailable) as exc:
        fetch.download("https://example.com/u", tmp_path / "a.jar", "0" * 64, auth=False)
    assert "GH_TOKEN" not in str(exc.value)
