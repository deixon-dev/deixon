"""The Go extractor emits select guard rows (recv/send/default arms); ifs deferred."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.go import extract

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

FIX = Path(__file__).parent / "fixtures" / "go" / "select"


@pytest.fixture(scope="module")
def raw():
    return extract(FIX)


def _rows(raw):
    return raw.get("guards", {}).get("sel.go", [])


def test_recv_and_default_arms(raw):
    rows = {(r["kind"], r["comm"], r["line"], tuple(r["gov"]), r["group"]) for r in _rows(raw)}
    assert ("select", "recv", 19, (20, 20), 18) in rows
    assert ("select-default", "", 21, (22, 23), 18) in rows
    assert ("select", "send", 30, (31, 31), 29) in rows
    assert ("select-default", "", 32, (33, 33), 29) in rows


def test_reads_text_and_polarity(raw):
    by_line = {r["line"]: r for r in _rows(raw)}
    assert by_line[19]["reads"] == ["bp.stopper"]
    assert by_line[19]["text"] == "case <-bp.stopper:"
    assert by_line[19]["polarity"] is True
    assert by_line[30]["reads"] == ["bp.out"]
    assert by_line[21]["reads"] == [] and by_line[21]["text"] == "default:"


def test_plain_ifs_emit_nothing(raw):
    assert not any(r["line"] == 38 for r in _rows(raw))


def test_close_chanop_visible(raw):
    closes = [o for o in raw.get("channels", {}).get("ops", [])
              if o.get("kind") == "close" and o.get("line") == 22]
    assert len(closes) == 1 and closes[0]["value"] == "bp.stopper"
