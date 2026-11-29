"""The drift queue: headless follow-up is mechanical (collect + record), graduation is an agent's.

A headless run cannot graduate a drifted slice, so it queues the tripwire's drifted entries;
``pending`` lists what still awaits graduation, and a screening record (chosen, skipped,
screened, lazy-checked) resolves a slice out of the queue. Touched proposals show queued
slices as ``drift-queued`` until any screening record overrides it.
"""

import json
from pathlib import Path

from deixon_engine.review.drift_queue import collect, pending, record
from deixon_engine.review.touched import touched_proposals


def _review(*shapes):
    props = []
    for i, shape in enumerate(shapes):
        e = {"id": f"sl-{i:012d}", "track": "scored"}
        if shape is not None:
            e["skeleton"] = {"shape": shape}
        props.append(e)
    return {"touched_proposals": {"proposals": props}}


def test_collect_takes_only_drifted_ids_sorted():
    out = collect(_review("identical", "drifted", None, "drifted", "new", "unavailable"))
    assert [d["id"] for d in out] == ["sl-000000000001", "sl-000000000003"]
    assert all(d["track"] == "scored" for d in out)


def test_collect_survives_a_missing_section():
    assert collect({}) == []
    assert collect({"touched_proposals": {}}) == []


def test_record_then_pending_roundtrip(tmp_path):
    r = record(tmp_path, [{"id": "sl-b", "track": "scored"}, {"id": "sl-a", "track": "pattern"}],
               ref="abc123")
    assert r["queued"] == ["sl-b", "sl-a"] and r["skipped"] == []
    assert Path(r["file"]).name == "drift.jsonl"
    p = pending(tmp_path)
    assert [d["id"] for d in p] == ["sl-a", "sl-b"]
    assert p[0]["track"] == "pattern" and p[0]["ref"] == "abc123" and p[0]["time"]


def test_record_never_duplicates(tmp_path):
    record(tmp_path, [{"id": "sl-a", "track": "scored"}])
    r = record(tmp_path, [{"id": "sl-a", "track": "scored"}, {"id": "sl-b", "track": "scored"}])
    assert r["queued"] == ["sl-b"] and r["skipped"] == ["sl-a"]
    assert len((tmp_path / ".deixon" / "slices" / "drift.jsonl").read_text().splitlines()) == 2


def test_malformed_lines_are_skipped(tmp_path):
    record(tmp_path, [{"id": "sl-a", "track": "scored"}])
    with (tmp_path / ".deixon" / "slices" / "drift.jsonl").open("a") as fh:
        fh.write("not json\n{}\n")
    assert [d["id"] for d in pending(tmp_path)] == ["sl-a"]


def test_a_screening_record_resolves_the_slice(tmp_path):
    record(tmp_path, [{"id": "sl-a", "track": "scored"}, {"id": "sl-b", "track": "scored"}])
    d = tmp_path / ".deixon" / "slices"
    (d / "choices.jsonl").write_text(json.dumps({"chosen": [{"id": "sl-a"}]}) + "\n")
    (d / "lazy.jsonl").write_text(json.dumps({"id": "sl-b", "class": "existing"}) + "\n")
    assert pending(tmp_path) == []


def _prop(pid):
    return {"id": pid, "track": "scored", "rank": 1, "track_rank": 1, "state": ["pkg.mod.x"],
            "functions": ["pkg.mod.fn"], "writers": {}, "meta_patterns": [], "properties": []}


def test_touched_proposals_show_drift_queued_until_resolved(tmp_path):
    record(tmp_path, [{"id": "sl-a", "track": "scored"}])
    out = touched_proposals(tmp_path, None, {"pkg.mod.fn"}, proposals=[_prop("sl-a")])
    assert out["proposals"][0]["status"] == "drift-queued"
    d = tmp_path / ".deixon" / "slices"
    (d / "choices.jsonl").write_text(json.dumps({"chosen": [{"id": "sl-a"}]}) + "\n")
    out = touched_proposals(tmp_path, None, {"pkg.mod.fn"}, proposals=[_prop("sl-a")])
    assert out["proposals"][0]["status"] == "chosen"


def test_tool_lists_pending(tmp_path):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    record(tmp_path, [{"id": "sl-a", "track": "scored"}])
    note_stateless(str(tmp_path), "drift queue tool test runs outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["drift_queue"].fn(root=str(tmp_path))
    assert [d["id"] for d in out["pending"]] == ["sl-a"]


def test_hook_line_queues_and_reports(tmp_path):
    from deixon_engine.guard.hook import drift_line
    line = drift_line(str(tmp_path), _review("drifted", "identical", "drifted"), "abc123")
    assert line == "  skeleton drift: 2 flagged (2 queued, 0 already queued)"
    assert [d["id"] for d in pending(tmp_path)] == ["sl-000000000000", "sl-000000000002"]
    line = drift_line(str(tmp_path), _review("drifted", "identical", "drifted"), "def456")
    assert line == "  skeleton drift: 2 flagged (0 queued, 2 already queued)"


def test_hook_line_is_silent_without_drift(tmp_path):
    from deixon_engine.guard.hook import drift_line
    assert drift_line(str(tmp_path), _review("identical", "new")) is None
    assert not (tmp_path / ".deixon").exists()
