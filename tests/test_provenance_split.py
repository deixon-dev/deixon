"""The provenance split: run records carry the engine's stable identity -- the release lock's own
``engine_git`` + ``wheel_sha256`` pair, resolved the way the lock resolves them -- while the
loaded-modules digest stays the cache key.

One engine under two import histories records one identity under two cache keys; the lookup never
reads the identity; an entry stored before the split still serves, naming the reader's own identity.
"""

import json
from importlib import metadata

import pytest

from deixon_engine.guard import jit

SHA = "ab" * 20
WHEEL = "9" * 64

HISTORY_A = ["guard/jit.py"]
HISTORY_B = ["guard/jit.py", "index/python.py"]


def _produced(**over):
    base = {"engine": None, "interpreter": jit._interpreter_key(), "language": "python",
            **jit._engine_identity()}
    base.update(over)
    return base


def _stored(directory, stem, produced):
    digest = jit._store(directory, stem, {"v": 1}, jit.CACHE_KEEP, produced)
    return digest, json.loads((directory / f"{stem}-{digest}.json").read_text())


# ----------------------------------------------------------------- one identity, two keys

def test_same_engine_two_histories_record_one_identity_under_two_cache_keys(tmp_path, monkeypatch):
    """Two import histories of one engine: identical recorded identity, distinct cache keys."""
    assert all((jit.ENGINE / rel).is_file() for rel in HISTORY_B), "the histories must name real engine files"
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(HISTORY_A))
    identity_a = jit._engine_identity()
    digest_a, record_a = _stored(tmp_path, "stem", _produced())
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(HISTORY_B))
    identity_b = jit._engine_identity()
    digest_b, record_b = _stored(tmp_path, "stem", _produced())
    assert identity_a == identity_b, "the identity moved with the import history"
    assert set(identity_a) == {"engine_git", "wheel_sha256"}
    assert record_a["engine_git"] == record_b["engine_git"]
    assert record_a["wheel_sha256"] == record_b["wheel_sha256"]
    assert "engine_git" in record_a and "wheel_sha256" in record_a, record_a
    assert digest_a != digest_b, "two import histories filed under one cache key"


def test_derivation_record_carries_the_identity_beside_the_digest():
    rec = jit.derivation_record({"input": "ab" * 16},
                                {"engine": "0" * 16, "engine_git": SHA, "wheel_sha256": WHEEL,
                                 "interpreter": "cpython-3.12", "language": "python"})
    assert rec["engine"] == "0" * 16
    assert rec["engine_git"] == SHA and rec["wheel_sha256"] == WHEEL
    assert sorted(rec) == ["engine", "engine_git", "input", "interpreter", "language", "wheel_sha256"]


def test_identity_stays_out_of_the_moved_set_comparison():
    assert "engine_git" not in jit.RECORD_FIELDS and "wheel_sha256" not in jit.RECORD_FIELDS


# ------------------------------------------------------- the cache key does not move

def test_cache_lookup_ignores_the_recorded_identity(tmp_path, monkeypatch):
    """Rewriting an entry's identity leaves the hit: the filename digest is the whole key."""
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(HISTORY_A))
    digest, _ = _stored(tmp_path, "stem", _produced(engine_git=SHA, wheel_sha256=WHEEL))
    path = tmp_path / f"stem-{digest}.json"
    data = json.loads(path.read_text())
    data["engine_git"], data["wheel_sha256"] = None, "0" * 64
    path.write_text(json.dumps(data))
    hit = jit._lookup(tmp_path, "stem")
    assert hit is not None and hit[0] == path, "the lookup read the identity"


def test_two_identities_one_history_share_one_cache_key(tmp_path, monkeypatch):
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(HISTORY_A))
    digest_a, _ = _stored(tmp_path, "a", _produced(engine_git=SHA, wheel_sha256=WHEEL))
    digest_b, _ = _stored(tmp_path, "b", _produced(engine_git=None, wheel_sha256=None))
    assert digest_a == digest_b, "the identity moved the cache key"


def test_producer_names_the_recorded_identity_not_the_readers(tmp_path, monkeypatch):
    monkeypatch.setattr(jit, "_loaded_engine_files", lambda: list(HISTORY_A))
    digest, record = _stored(tmp_path, "stem", _produced(engine_git=SHA, wheel_sha256=WHEEL))
    monkeypatch.setattr(jit, "_engine_identity",
                        lambda: {"engine_git": "1" * 40, "wheel_sha256": "2" * 64})
    produced = jit._producer(f"stem-{digest}.json", record)
    assert produced["engine"] == digest
    assert produced["engine_git"] == SHA and produced["wheel_sha256"] == WHEEL, produced


def test_legacy_entry_without_identity_resolves_the_readers(monkeypatch):
    """An entry stored before the split has no identity keys: the reader resolves its own rather than
    refusing a valid entry, while a producer that recorded None stays None."""
    fresh = {"engine_git": "1" * 40, "wheel_sha256": "2" * 64}
    monkeypatch.setattr(jit, "_engine_identity", lambda: dict(fresh))
    legacy = {"engine_files": [], "interpreter": "cpython-3.12", "language": "python"}
    produced = jit._producer("stem-0123456789abcdef.json", legacy)
    assert produced["engine_git"] == fresh["engine_git"]
    assert produced["wheel_sha256"] == fresh["wheel_sha256"]
    unknown = dict(legacy, engine_git=None, wheel_sha256=None)
    produced = jit._producer("stem-0123456789abcdef.json", unknown)
    assert produced["engine_git"] is None and produced["wheel_sha256"] is None, produced


# ------------------------------------------------------------- resolving the pair

def test_engine_git_sha_is_the_full_commit_or_nothing(monkeypatch):
    monkeypatch.setattr(jit, "_git", lambda *a: SHA.upper() + "\n")
    assert jit._engine_git_sha() == SHA
    for out in (SHA[:7], "main", "", None):
        monkeypatch.setattr(jit, "_git", lambda *a, out=out: out)
        assert jit._engine_git_sha() is None, out


class _Dist:
    def __init__(self, text):
        self._text = text

    def read_text(self, _name):
        return self._text


def _direct_url(monkeypatch, payload):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    monkeypatch.setattr(metadata, "distribution", lambda _name: _Dist(text))


def test_wheel_sha256_is_the_wheel_archive_hash(monkeypatch):
    _direct_url(monkeypatch, {"url": "https://files.example/deixon_engine-0.8.0-py3-none-any.whl",
                              "archive_info": {"hashes": {"sha256": WHEEL}}})
    assert jit._wheel_sha256() == WHEEL


def test_wheel_sha256_reads_a_file_url_and_folds_case(monkeypatch):
    _direct_url(monkeypatch, {"url": "file:///tmp/deixon_engine-0.8.0-py3-none-any.whl?x=1",
                              "archive_info": {"hashes": {"sha256": WHEEL.upper()}}})
    assert jit._wheel_sha256() == WHEEL


def test_wheel_sha256_reads_the_legacy_single_hash(monkeypatch):
    _direct_url(monkeypatch, {"url": "https://files.example/deixon_engine-0.8.0-py3-none-any.whl",
                              "archive_info": {"hash": "sha256=" + WHEEL}})
    assert jit._wheel_sha256() == WHEEL


@pytest.mark.parametrize("payload", [
    {"url": "https://files.example/deixon-engine-0.8.0.tar.gz",     # an sdist names no wheel
     "archive_info": {"hashes": {"sha256": WHEEL}}},
    {"url": "file:///path/to/deixon", "dir_info": {"editable": True}},  # a checkout names no wheel
    {"url": "https://files.example/deixon_engine-0.8.0-py3-none-any.whl",
     "archive_info": {"hashes": {"sha256": WHEEL[:32]}}},               # not a digest
    {"url": "https://files.example/deixon_engine-0.8.0-py3-none-any.whl"},
    {"archive_info": {"hashes": {"sha256": WHEEL}}},                     # no url: no evidence of a wheel
    "not json",
    ["a list is not a direct_url"],
])
def test_wheel_sha256_absent_without_a_wheel(monkeypatch, payload):
    _direct_url(monkeypatch, payload)
    assert jit._wheel_sha256() is None, payload


@pytest.mark.parametrize("archive_info", [
    "oops",                          # truthy but not a dict: was AttributeError
    ["hashes"],
    {"hashes": "oops"},               # non-dict hashes: was AttributeError
    {"hashes": ["sha256"]},
    {"hashes": {"sha256": None}, "hash": 42},
])
def test_wheel_sha256_absent_on_a_corrupt_archive_shape(monkeypatch, archive_info):
    """A corrupt direct_url.json degrades to None, per the docstring, rather than raising."""
    _direct_url(monkeypatch, {"url": "https://files.example/deixon_engine-0.8.0-py3-none-any.whl",
                              "archive_info": archive_info})
    assert jit._wheel_sha256() is None, archive_info


def test_wheel_sha256_absent_without_metadata(monkeypatch):
    def missing(_name):
        raise metadata.PackageNotFoundError
    monkeypatch.setattr(metadata, "distribution", missing)
    assert jit._wheel_sha256() is None
    monkeypatch.setattr(metadata, "distribution", lambda _name: _Dist(None))
    assert jit._wheel_sha256() is None
