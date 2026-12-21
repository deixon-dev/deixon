"""The census of a Node tree (``facts/raw.py`` ``node_census``), from a constructed fixture.

The seeded tree is own code: one ``Ledger`` class whose ``add`` is a check-then-act (reads then
writes ``total``) and whose ``reset`` is a second writer, plus one worker-thread start. The empty
tree is the honest no-clean-bill: nothing counted, and the boundary says so in its denominator.
"""

from __future__ import annotations

import json
from pathlib import Path

from deixon_engine.facts.raw import NODE_NOT_DETECTED, node_census
from deixon_engine.index.node_extract import extract_tree

PACKAGE_JSON = '{"name": "seed", "version": "1.0.0"}\n'

LEDGER_JS = """\
const { Worker } = require("node:worker_threads");

class Ledger {
  constructor() { this.total = 0; }
  add(n) { this.total += n; }
  reset() { this.total = 0; }
}

function start() {
  const w = new Worker(__filename);
  w.postMessage({ cmd: "add", by: 1 });
  return w;
}

module.exports = { Ledger, start };
"""


def _seed(root: Path) -> Path:
    (root / "package.json").write_text(PACKAGE_JSON)
    (root / "ledger.js").write_text(LEDGER_JS)
    return root


def _census(root: Path) -> dict:
    return json.loads(node_census(extract_tree(root), root).to_json())


def test_a_seeded_node_tree_counts_its_universe(tmp_path):
    out = _census(_seed(tmp_path))
    assert out["boundary"]["denominator"] == "this tree holds 1 package(s), 1 JS/TS file(s), 1 bundle(s)"
    assert out["boundary"]["switch_note"].startswith("Node: no interpreter lock")
    assert out["boundary"]["history"] == "none: the Node census reads no history"
    assert out["counts"]["files"] == 1 and out["counts"]["modules"] == 1
    assert out["counts"]["workers"] == 1 and out["counts"]["check_then_act"] == 1
    assert out["multi_writer_attributes"] == {"ledger.Ledger.total": ["ledger.Ledger.add", "ledger.Ledger.reset"]}
    assert [(s["function"], s["target"]) for s in out["sites"]["worker"]] == [("ledger.start", "ledger.$init")]
    assert [(s["function"], s["target"]) for s in out["sites"]["check-then-act"]] == \
        [("ledger.Ledger.add", "ledger.Ledger.total")]


def test_an_empty_node_tree_reports_no_clean_bill(tmp_path):
    out = _census(tmp_path)
    assert out["boundary"]["denominator"] == "this tree holds 0 package(s), 0 JS/TS file(s), 0 bundle(s)"
    assert out["counts"]["files"] == 0 and out["counts"]["workers"] == 0
    assert out["counts"]["check_then_act"] == 0 and out["counts"]["lock_sites"] == 0
    assert all(v == [] for v in out["sites"].values())
    assert NODE_NOT_DETECTED.startswith("Node: no detector for SQL writes")
    assert "those counts are 0 by absence, not measured" in NODE_NOT_DETECTED
