"""Skeleton baselines for touched proposals, regenerated on demand (no storage).

The tripwire enriches touched-proposal entries with a skeleton comparison: drifted (shape
changed, with a capped diff), identical (code moved, shape stable), new (no base proposal),
or unavailable (never fatal). Silence means identical on a pre-existing proposal.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.review.baseline import DIFF_CAP, attach_skeletons
from deixon_engine.review.touched import base_proposals, head_proposals

FIX = Path(__file__).resolve().parent / "fixtures" / "shop"


def _props(root):
    index = build_index(root)
    return index, head_proposals(root, index)


def _entry(pid, origin="touched"):
    return {"id": pid, "origin": origin}


def test_identical_shape_stays_silent_on_pre_existing(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index, props = _props(root)
    p = next(x for x in props if x.get("functions"))
    entries = [_entry(p["id"], "pre-existing")]
    attach_skeletons(entries, props, list(props), index, index, None, None)
    assert "skeleton" not in entries[0]


def test_digest_only_drift_is_visible_but_quiet(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index, props = _props(root)
    p = next(x for x in props if x.get("functions"))
    entries = [_entry(p["id"], "touched")]
    attach_skeletons(entries, props, list(props), index, index, None, None)
    assert entries[0]["skeleton"] == {"shape": "identical"}


def test_shape_drift_carries_a_capped_diff(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index, props = _props(root)
    p = next(x for x in props if len(x.get("functions") or ()) > 1)
    thin = dict(p, functions=p["functions"][:1])
    entries = [_entry(p["id"], "touched")]
    attach_skeletons(entries, [p], [thin], index, index, None, None)
    sk = entries[0]["skeleton"]
    assert sk["shape"] == "drifted" and sk["diff"]
    assert len(sk["diff"]) <= DIFF_CAP + 1
    assert any(ln.startswith(("+", "-")) and not ln.startswith(("+++", "---")) for ln in sk["diff"])


def test_new_proposal_has_no_base_to_compare(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index, props = _props(root)
    p = next(x for x in props if x.get("functions"))
    entries = [_entry(p["id"], "introduced")]
    attach_skeletons(entries, [p], [], index, index, None, None)
    assert entries[0]["skeleton"] == {"shape": "new"}


def test_ungeneratable_skeleton_is_reported_never_fatal(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index = build_index(root)
    bad = {"id": "sl-deadbeef00", "track": "scored", "functions": ["no.such.Symbol"], "state": []}
    entries = [_entry(bad["id"], "touched")]
    attach_skeletons(entries, [bad], [], index, index, None, None)
    assert entries[0]["skeleton"]["shape"] == "unavailable"
    assert "no.such.Symbol" in entries[0]["skeleton"]["reason"]


def test_structural_proposals_are_skipped(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX, root)
    index, props = _props(root)
    structural = [x for x in props if x.get("track") == "structural"]
    if not structural:
        pytest.skip("fixture proposes no structural slices")
    entries = [_entry(structural[0]["id"], "touched")]
    attach_skeletons(entries, props, [], index, index, None, None)
    assert "skeleton" not in entries[0]


def test_review_marks_digest_only_drift_on_a_touched_slice(tmp_path):
    from deixon_engine.review.diff import review
    base = tmp_path / "base"
    shutil.copytree(FIX, base)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    p = head / "shop" / "notify" / "sender.py"
    old = "def queue_notice(order_id, what):\n    _outbox.put((order_id, what))\n"
    assert p.read_text().count(old) == 1
    p.write_text(p.read_text().replace(old, old + "    _outbox.task_done()\n"))
    out = review(base, head, service="shop", profile="prod")
    entries = [e for e in out["touched_proposals"]["proposals"] if e["id"] == "sl-07793655b5"]
    assert len(entries) == 1
    assert entries[0]["skeleton"] == {"shape": "identical"}
