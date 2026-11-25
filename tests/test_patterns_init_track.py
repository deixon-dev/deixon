"""The init track: ``index/patterns.init_candidates`` and the ``init``
track of ``propose_slices``. Fixture: ``tests/fixtures/python/inittrack``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deixon_engine.index import patterns
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

ROOT = Path(__file__).parent / "fixtures" / "python" / "inittrack"
M = "lc.lifecycle"


@pytest.fixture(scope="module")
def index():
    return build_index(str(ROOT))


@pytest.fixture(scope="module")
def cands(index):
    return patterns.init_candidates(index)


def _by(cands, rule):
    return {(c["class"].rsplit(".", 1)[-1], tuple(c["fields"])) for c in cands if c["rule"] == rule}


def test_the_variant_entry_that_skips_a_field(cands):
    assert _by(cands, "R1") == {("Sync", ("est",))}
    c = next(c for c in cands if c["rule"] == "R1")
    assert c["functions"] == [f"{M}.Sync.connect", f"{M}.Sync.connect_file"]
    assert c["readers"] == [f"{M}.Sync.get_clock"]


def test_a_zero_default_divisor_not_a_non_zero_one(cands):
    assert _by(cands, "R2") == {("Sync", ("freq",)), ("Guards", ("rate",))}


def test_skips_guarded_formatting_and_set_first_divisions(cands):
    # size (if), band (and), var (set first) are not candidates;
    # rate's `%` is formatting, but speed's last division is open
    c = next(c for c in cands if c["rule"] == "R2" and c["fields"] == ["rate"])
    assert c["functions"] == ["lc.lifecycle.Guards.load", "lc.lifecycle.Guards.speed"]


def test_a_cache_compared_through_zip_not_a_compare_that_never_stores(cands):
    assert _by(cands, "R3") == {("Mux", ("values",))}


def test_the_fixed_order_and_the_signals(cands):
    assert [c["rule"] for c in cands] == ["R2", "R2", "R3", "R1"]
    assert [c["signal"] for c in cands] == ["init:zero-default-divisor", "init:zero-default-divisor",
                                            "init:change-suppressing-cache", "init:variant-entry-gap"]


def test_the_track_is_returned_whole_apart_from_the_ranked_list(index):
    d = propose_slices(index, root=str(ROOT), history_root=None, limit=1).to_dict()
    init = d["sequential_proposals"]
    assert [p["rank"] for p in init] == [1, 2, 3, 4] and all(p["track"] == "sequential" for p in init)
    assert init[0]["meta_patterns"] == ["sequential-invariant"]
    assert init[2]["meta_patterns"] == ["consistency-coherence"]
    assert d["tracks"]["sequential"] == {"shown": 4, "total": 4}
    assert not any(p.get("track") == "sequential" for p in d["scored_proposals"] + d["pattern_proposals"])


def test_no_race_or_pattern_proposal_moves(index, monkeypatch):
    def lists():
        d = propose_slices(index, root=str(ROOT), history_root=None, limit=None).to_dict()
        d["sources"].pop("seconds", None)
        d["sources"].pop("init", None)
        return json.dumps({k: d[k] for k in ("scored_proposals", "pattern_proposals", "sources", "total")}, sort_keys=True,
                          default=str)
    after = lists()
    monkeypatch.setattr(patterns, "init_candidates", lambda ix: [])
    assert lists() == after


def test_java_gets_no_init_track(index, monkeypatch):
    monkeypatch.setattr(index, "language", "java")
    assert patterns.init_candidates(index) == []


def test_without_the_patterns_module_the_run_continues(index, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "deixon_engine.index.patterns", None)
    res = propose_slices(index, root=str(ROOT), history_root=None)
    assert res.init == [] and res.sources["init"].startswith("sequential track unavailable")
