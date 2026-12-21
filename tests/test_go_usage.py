"""``deploy/go_usage``: the Go public-object families F2 reads from the extractor's raw facts.

The fixture is a small constructed Go tree: an exported ``Ledger`` struct with public methods and a
``NewLedger`` constructor, a ``Helper`` struct reached only through a field, and two decoys (a
lowercase struct and a ``...Test`` struct) that must never become families.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.go_usage import go_families
from deixon_engine.index.go import extract

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

GO_MOD = "module seed\n\ngo 1.21\n"

LEDGER_GO = """\
package seed

type Ledger struct {
    total int
    child *Helper
}

func NewLedger() *Ledger { return &Ledger{} }

func (l *Ledger) Add(n int) { l.total += n; l.help() }
func (l *Ledger) Reset() { l.total = 0 }
func (l *Ledger) Close() error { return nil }
func (l *Ledger) help() { l.total += 1 }

type Helper struct { value int }
func (h *Helper) bump() { h.value += 1 }

type hidden struct { x int }

type LedgerTest struct { y int }
"""


def _families(tmp_path: Path) -> dict:
    (tmp_path / "go.mod").write_text(GO_MOD)
    (tmp_path / "ledger.go").write_text(LEDGER_GO)
    return go_families(tmp_path, extract(tmp_path))


def test_an_exported_struct_with_entries_gets_its_family(tmp_path):
    fams = _families(tmp_path)
    assert list(fams) == ["Ledger"]
    fam = fams["Ledger"]
    assert fam["classes"] == {"Helper", "Ledger"}          # the field-held Helper joins transitively
    assert fam["modules"] == {"(default)"}
    assert fam["close_methods"] == ["Ledger.Close"]
    assert fam["exported"] is True
    assert fam["file"] == "ledger.go"
    assert fam["entries"] == ["Ledger.Add", "Ledger.Close", "Ledger.Reset", "NewLedger"]


def test_user_reach_and_accessors_come_from_the_raw_facts(tmp_path):
    fam = _families(tmp_path)["Ledger"]
    assert fam["user_reach"]() == {
        "Ledger.Add": "Ledger.Add", "Ledger.Close": "Ledger.Close",
        "Ledger.Reset": "Ledger.Reset", "Ledger.help": "Ledger.Add"}
    assert fam["accessors"]("Ledger.total") == ["Ledger.Add", "Ledger.Reset", "Ledger.help"]


def test_unexported_test_like_and_entryless_structs_are_no_families(tmp_path):
    fams = _families(tmp_path)
    assert "hidden" not in fams          # lowercase: not exported
    assert "LedgerTest" not in fams      # ``...Test`` is test-like
    assert "Helper" not in fams          # exported but no public method and no NewX constructor
