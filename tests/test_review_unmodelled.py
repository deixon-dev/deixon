"""The structured unmodelled report: every touched-but-uncited function gets an entry
with its covering proposal (if any) and the reason no spec covers it. Pure report:
it never refuses, and the legacy string list is unchanged beside it.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.review.diff import _fold_claims, _fold_failures, _unmodelled_detail, review

FIX = Path(__file__).resolve().parent / "fixtures" / "go" / "confirm"


def _entry(sym, status, post_date=False, pid="sl-0000000001"):
    props = [] if pid is None else [{"id": pid, "functions": [sym], "status": status}]
    base = {} if post_date else {sym: None}
    (out,) = _unmodelled_detail([(sym, "pkg.mod", "function")], base, props)
    return out


def test_reasons_cover_every_state():
    assert _entry("a.f", None, pid=None)["reason"] == "never-proposed"
    assert _entry("a.f", None, post_date=True, pid=None)["reason"] == "post-date"
    assert _entry("a.f", "unscreened")["reason"] == "proposed-unexamined"
    assert _entry("a.f", "screened: survivor")["reason"] == "below-cutoff-survivor"
    assert _entry("a.f", "screened: falsified")["reason"] == "screened-out"
    assert _entry("a.f", "skipped: not now")["reason"] == "skipped"
    assert _entry("a.f", "lazy-checked: existing")["reason"] == "lazy-examined"
    assert _entry("a.f", "drift-queued")["reason"] == "drift-queued"
    assert _entry("a.f", "chosen")["reason"] == "chosen-but-tag-free"


def test_entry_carries_symbol_proposal_and_post_date():
    out = _entry("a.f", "screened: survivor", post_date=True)
    assert (out["symbol"], out["module"], out["kind"]) == ("a.f", "pkg.mod", "function")
    assert out["proposal"] == "sl-0000000001" and out["proposal_status"] == "screened: survivor"
    assert out["post_date"] is True


def test_fold_in_failed_when_target_modelled_but_cites_nothing():
    hp = [{"id": "sl-w", "functions": ["w.run"]}, {"id": "sl-l", "functions": ["l.cycle"]}]
    assert _fold_failures({"sl-w": "sl-l"}, hp, {"l.cycle": ["s.tla"]}) == {"w.run"}
    assert _fold_failures({"sl-w": "sl-l"}, hp, {}) == set()
    assert _fold_failures({"sl-w": "sl-l"}, hp, {"w.run": ["s.tla"], "l.cycle": ["s.tla"]}) == set()
    assert _fold_failures({}, hp, {"l.cycle": ["s.tla"]}) == set()
    out = _unmodelled_detail([("w.run", "w", "function")], {}, [], frozenset({"w.run"}))
    assert out[0]["reason"] == "fold-in-failed"


def test_fold_claims_reads_newest_wins(tmp_path):
    import json

    d = tmp_path / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "choices.jsonl").write_text(
        json.dumps({"skipped": [{"id": "sl-w", "reason": "x", "folded_into": "sl-old"}]}) + "\n"
        + json.dumps({"skipped": [{"id": "sl-w", "reason": "y", "folded_into": "sl-new"},
                                 {"id": "sl-p", "reason": "z"}]}) + "\n"
        + "not json\n")
    assert _fold_claims(tmp_path) == {"sl-w": "sl-new"}
    assert _fold_claims(tmp_path / "empty") == {}


def test_review_reports_detail_beside_strings(tmp_path):
    if shutil.which("go") is None:
        pytest.skip("needs the Go toolchain")
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX, base)
    shutil.copytree(FIX, head)
    p = head / "counter.go"
    p.write_text(p.read_text().replace("func Bump() {\n\tTotal++\n}",
                                       "func Bump() {\n\tTotal += 2\n}"))
    out = review(base, head, service="confirm")
    assert len(out["unmodelled_detail"]) == len(out["unmodelled"])
    assert {e["symbol"] for e in out["unmodelled_detail"]} == {
        s.split(" (")[0] for s in out["unmodelled"]}
    assert all(e["reason"] for e in out["unmodelled_detail"])
