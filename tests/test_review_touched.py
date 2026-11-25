"""The slice proposals a change touches, in every track. Fixture:
``tests/fixtures/python/touched/{base,head,other}`` (from ``tests/fixtures/slices/single``); ``head`` changes
``Box.bump``, a writer of ``Box.count``, and ``other`` changes ``Box.describe``, which no proposal involves."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.review.diff import review, touched_symbols
from deixon_engine.review.touched import touched_proposals

FIX = Path(__file__).parent / "fixtures" / "python" / "touched"


@pytest.fixture(scope="module")
def base():
    return build_index(str(FIX / "base"))


def _flags(base, tree: str):
    head = build_index(str(FIX / tree))
    return touched_proposals(FIX / tree, head, touched_symbols(base, head))["proposals"]


def test_a_change_to_a_writer_flags_its_race_proposal(base):
    flags = _flags(base, "head")
    assert [(f["state"], f["how"], f["status"], f["touched_by"]) for f in flags] == \
        [(["pkg.worker.Box.count"], "writes its state", "unscreened", ["pkg.worker.Box.bump"])]


def test_an_unrelated_change_flags_nothing(base):
    assert _flags(base, "other") == []


def test_a_screened_proposal_moves_after_the_unscreened(tmp_path):
    root = tmp_path / "head"
    shutil.copytree(FIX / "head", root)
    index = build_index(str(root))
    touched = ["pkg.worker.Box.bump", "pkg.worker.Box.drain", "pkg.worker.Box._work"]
    first = touched_proposals(root, index, touched)["proposals"]
    assert len(first) >= 2
    top = first[0]["id"]
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    with (d / "choices.jsonl").open("w") as fh:
        fh.write(json.dumps({"screen": [{"id": top, "verdict": "falsified"}], "chosen": [], "skipped": []}) + "\n")
        fh.write(json.dumps({"screen": [{"id": top, "verdict": "survivor"}], "chosen": [], "skipped": []}) + "\n")
    again = touched_proposals(root, index, touched)["proposals"]
    assert again[-1]["id"] == top and again[-1]["status"] == "screened: survivor"     # the newest record wins
    assert all(f["status"] == "unscreened" for f in again[:-1])


def test_review_returns_the_flags():
    r = review(FIX / "base", FIX / "head", service="svc")
    assert [f["state"] for f in r["touched_proposals"]["proposals"]] == [["pkg.worker.Box.count"]]


def test_breaking_the_joint_write_vanishes_the_structural_flag(tmp_path):
    from deixon_engine.review.touched import base_proposals, touched_proposals
    base, head = tmp_path / "base", tmp_path / "head"
    for root, put in ((base, "        self.a[k] = v\n        self.b[k] = v\n"),
                      (head, "        self.a[k] = v\n")):
        (root / "pkg").mkdir(parents=True)
        (root / "pkg" / "__init__.py").write_text("")
        (root / "pkg" / "m.py").write_text(
            "class Cache:\n    def __init__(self):\n        self.a = {}\n        self.b = {}\n"
            f"    def put(self, k, v):\n{put}"
            "    def reindex(self):\n        self.a = dict(self.a)\n")
    bi, hi = build_index(str(base)), build_index(str(head))
    out = touched_proposals(head, hi, touched_symbols(bi, hi),
                            base_proposals=base_proposals(base, bi))
    assert [(v["class"], v["base_score"] > 0) for v in out["vanished"]] == [("pkg.m.Cache", True)]
    assert "1 vanished with this change" in out["note"]
    assert all(p.get("track") != "structural" or (p.get("structure") or {}).get("class") != "pkg.m.Cache"
               for p in out["proposals"])
