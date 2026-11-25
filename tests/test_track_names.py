"""The tracks are scored, pattern and sequential, and a file
saved under the old names (race, init; ``proposals``, ``init_proposals``) still reads."""
import json

from deixon_engine.review.touched import touched_proposals
from deixon_engine.survey.diffmap import _proposal_dicts
from deixon_engine.survey.slices import (PATTERN, SCORED, SEQUENTIAL, Proposals, _tracked, scored_of,
                                            sequential_of, track_name)


def test_the_names_and_the_old_ones_mapped():
    assert (SCORED, PATTERN, SEQUENTIAL) == ("scored", "pattern", "sequential")
    assert [track_name(t) for t in ("race", "init", "pattern", "scored", "sequential", None, "")] == \
        ["scored", "sequential", "pattern", "scored", "sequential", "scored", "scored"]


def test_a_new_output_has_the_new_keys_only():
    d = Proposals([]).to_dict()
    assert {"scored_proposals", "pattern_proposals", "sequential_proposals", "structural_proposals"} <= set(d)
    assert not {"proposals", "init_proposals"} & set(d)
    assert set(d["tracks"]) == {"scored", "pattern", "sequential", "structural", "rule"}


def test_an_old_file_reads_through_the_helpers():
    old = {"proposals": [{"id": "a", "rank": 1, "track": "race"}],
           "pattern_proposals": [{"id": "b", "rank": 2, "track": "pattern"}],
           "init_proposals": [{"id": "c", "rank": 1, "track": "init"}]}
    assert [p["id"] for p in scored_of(old)] == ["a"]
    assert [p["id"] for p in sequential_of(old)] == ["c"]
    assert [(x["id"], x["track"]) for x in _tracked(json.loads(json.dumps(old)))] == [("a", "scored"), ("b", "pattern")]
    assert [p["id"] for p in _proposal_dicts(old)] == ["a", "b"]


def test_a_new_key_wins_over_an_old_one():
    both = {"scored_proposals": [{"id": "new"}], "proposals": [{"id": "old"}]}
    assert [p["id"] for p in scored_of(both)] == ["new"]


def test_an_old_cached_proposal_is_flagged_under_its_new_track(tmp_path):
    cached = [{"id": "a", "rank": 1, "track": "race", "functions": ["m.f"]},
              {"id": "c", "rank": 1, "track": "init", "functions": ["m.g"]}]
    res = touched_proposals(tmp_path, None, ["m.f", "m.g"], proposals=cached)
    assert sorted((p["id"], p["track"]) for p in res["proposals"]) == [("a", "scored"), ("c", "sequential")]
