"""A proposal an earlier screen falsified carries that
verdict into the next run, bound to the code it was read on, and nothing else changes.

These tests use the ``slices/single`` fixture and cover:
- the screen record stores each screened proposal's code hash;
- the next ``propose_slices`` annotates a falsified proposal on unchanged code;
- editing any involved function or writer lapses the annotation;
- a later survivor verdict unsettles it;
- a record from before code hashes is flagged as unknown;
- the annotation moves no rank, score, track rank or disposition.
"""

import json
import shutil
from pathlib import Path

from deixon_engine.index.python import build_index
from deixon_engine.survey.refutations import annotate, code_hash, screen_history
from deixon_engine.survey.slices import choose_slices, propose_slices, write_proposals

FIX = Path(__file__).resolve().parent / "fixtures" / "slices" / "single"
BOX = Path("svc") / "box.py"


def _tree(tmp_path):
    root = tmp_path / "single"
    shutil.copytree(FIX, root)
    return root


def _propose(root):
    res = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    write_proposals(root, res)
    return res


def _by_fn(res, fn):
    return next(p for p in res if fn in p.functions)


def _screen(root, falsify, survive):
    """Screen every saved proposal (the bar covers the top 50): ``falsify`` falsified, the rest survivors;
    choose every survivor (the fixture has three proposals, inside the default budget)."""
    saved = json.loads((root / ".deixon/slices/proposals.json").read_text())
    ids = [x["id"] for x in saved.get("scored_proposals") or saved.get("proposals") or []]
    screened = [{"id": i, "verdict": "falsified", "reason": "only one thread calls it"} if i in falsify else
                {"id": i, "verdict": "survivor", "reason": "two writers, no lock"} for i in ids]
    return choose_slices(root, [s["id"] for s in screened if s["verdict"] == "survivor"], [], screened=screened,
                         below_screen_reason="not read in this look")


def _edit(root, old, new):
    p = root / BOX
    t = p.read_text()
    assert old in t
    p.write_text(t.replace(old, new, 1))


def _settled_run(tmp_path):
    root = _tree(tmp_path)
    res = _propose(root)
    a, b = _by_fn(res, "svc.box.Box.bump"), _by_fn(res, "svc.box.Box.drain")
    _screen(root, falsify=[b.id], survive=[a.id])
    return root, a, b


def test_the_screen_record_keeps_each_screened_proposals_code_hash(tmp_path):
    root, a, b = _settled_run(tmp_path)
    rec = json.loads((root / ".deixon/slices/choices.jsonl").read_text().splitlines()[-1])
    assert rec["code_hashes"][a.id] == a.code_hash and rec["code_hashes"][b.id] == b.code_hash
    assert len(rec["code_hashes"]) == len(rec["screen"])
    assert screen_history(root)[b.id] == {"verdict": "falsified", "reason": "only one thread calls it",
                                          "at": rec["time"], "code_hash": b.code_hash}


def test_the_next_run_annotates_a_falsified_proposal_on_unchanged_code(tmp_path):
    root, a, b = _settled_run(tmp_path)
    res = _propose(root)
    nb = _by_fn(res, "svc.box.Box.drain")
    assert nb.settled["kind"] == "screen-falsified" and nb.settled["code_hash_matches"] is True
    assert nb.settled["reason"] == "only one thread calls it"
    assert not _by_fn(res, "svc.box.Box.bump").settled              # a survivor is not settled
    assert "1 proposal(s) an earlier screen falsified on unchanged code" in res.sources["settled"]
    d = res.to_dict(limit=None)
    shown = {p["id"]: p for p in d["scored_proposals"]}
    assert "settled" in shown[nb.id] and "settled" not in shown[a.id]


def test_changing_an_involved_function_lapses_the_annotation(tmp_path):
    root, a, b = _settled_run(tmp_path)
    _edit(root, "def drain(self", "def drain(self, *_unused")
    nb = _by_fn(_propose(root), "svc.box.Box.drain")
    assert nb.settled["lapsed"] is True and nb.settled["code_hash_matches"] is False
    assert nb.settled["was_code_hash"] == b.code_hash != nb.code_hash


def test_a_writer_is_part_of_the_code_hash(tmp_path):
    root = _tree(tmp_path)
    res = _propose(root)
    a, b = _by_fn(res, "svc.box.Box.bump"), _by_fn(res, "svc.box.Box.drain")
    assert "svc.box.Box._rebuild" in a.writers["svc.box.Box.count"] and "svc.box.Box._rebuild" not in a.functions
    _edit(root, "def _rebuild(self", "def _rebuild(self, *_unused")
    res2 = _propose(root)
    assert _by_fn(res2, "svc.box.Box.bump").code_hash != a.code_hash
    assert _by_fn(res2, "svc.box.Box.drain").code_hash == b.code_hash


def test_a_later_survivor_verdict_unsettles(tmp_path):
    root, a, b = _settled_run(tmp_path)
    _screen(root, falsify=[], survive=[b.id, a.id])
    assert not _by_fn(_propose(root), "svc.box.Box.drain").settled


def test_a_record_from_before_code_hashes_is_flagged_unknown(tmp_path):
    root, a, b = _settled_run(tmp_path)
    p = root / ".deixon/slices/choices.jsonl"
    rec = json.loads(p.read_text().splitlines()[-1])
    del rec["code_hashes"]
    p.write_text(json.dumps(rec) + "\n")
    nb = _by_fn(_propose(root), "svc.box.Box.drain")
    assert nb.settled["code_hash_matches"] is None and "lapsed" not in nb.settled


def test_annotation_changes_no_rank_score_or_disposition(tmp_path):
    root = _tree(tmp_path)
    before = _propose(root).to_dict(limit=None)
    _screen(root, falsify=[p["id"] for p in before["scored_proposals"][1:]],
            survive=[before["scored_proposals"][0]["id"]])
    after = _propose(root).to_dict(limit=None)

    def strip(d):
        return [{k: v for k, v in p.items() if k != "settled"} for p in d["scored_proposals"]]
    assert strip(before) == strip(after)
    assert sum(1 for p in after["scored_proposals"] if p.get("settled")) == len(before["scored_proposals"]) - 1


def test_no_history_means_no_annotation_and_a_stable_hash(tmp_path):
    root = _tree(tmp_path)
    res = _propose(root)
    assert all(not p.settled for p in res) and "settled" not in res.sources
    index = build_index(root)
    assert all(code_hash(index, p) == p.code_hash for p in res)
    assert annotate(None, index, list(res)) == {"settled": 0, "lapsed": 0, "unbound": 0}
