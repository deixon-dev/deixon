"""Phase 4 overlay (survey/overlay.py + gate --overlay): checked extensions fire
alongside core, collisions/weights/invalid bundles refuse loudly, the hook
bakes the overlay path."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.bundles import BundleError, load_bundles, match_bundles
from deixon_engine.survey.gate import gate, hook_text
from deixon_engine.survey.overlay import load_overlay, with_overlay
from deixon_engine.survey.store import SpecStore

ROOT = Path(__file__).resolve().parent.parent

F_PY = """import threading

FEATURE_FLAG_ENABLED = False

def setup():
    t = threading.Thread(target=run)
    t.start()

def run():
    print("run")
"""

OVERLAY = """\
overlay: {name: test-team}
bundles:
  - id: new-flag
    summary: Diff adds a feature flag.
    triggers:
      line_idioms: ['FEATURE_FLAG_\\w+\\s*=']
    properties: [data-consistency]
"""

DIFF = ("--- a/pkg/f.py\n+++ b/pkg/f.py\n@@ -6,1 +6,1 @@\n@@ -3,1 +3,1 @@\n"
        "+FEATURE_FLAG_DARK = True\n")


def _tree(root: Path):
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "f.py").write_text(F_PY)
    return build_index(root)


def _overlay_file(tmp_path: Path, body: str = OVERLAY) -> Path:
    p = tmp_path / "overlay.yaml"
    p.write_text(textwrap.dedent(body))
    return p


def _mod(index) -> str:
    return next(s.name for s in index.symbols.values() if s.kind == "module" and s.file == "pkg/f.py")


# ---------------------------------------------------------------- loading


def test_overlay_loads_and_fires_alongside_core(tmp_path):
    index = _tree(tmp_path)
    extra = load_overlay(_overlay_file(tmp_path))
    assert [b.id for b in extra] == ["new-flag"]
    assert [b.id for b in with_overlay(None)] == [b.id for b in load_bundles()]
    matches = match_bundles(DIFF, index, with_overlay(_overlay_file(tmp_path)))
    assert [m["id"] for m in matches] == ["new-thread", "new-flag"]
    assert matches[1]["evidence"][0]["line"] == 3
    assert [p["id"] for p in matches[1]["properties"]] == ["data-consistency"]


def test_overlay_collision_and_weights_refuse_loudly(tmp_path):
    with pytest.raises(BundleError, match="collides with a core bundle"):
        load_overlay(_overlay_file(tmp_path, """\
            bundles:
              - {id: new-thread, summary: s, triggers: {}, properties: [deadlock]}
            """))
    with pytest.raises(BundleError, match="not yet supported"):
        load_overlay(_overlay_file(tmp_path, OVERLAY + "weights: {w: 1}\n"))
    with pytest.raises(BundleError, match="unknown catalogue id"):
        load_overlay(_overlay_file(tmp_path, """\
            bundles:
              - {id: new-x, summary: s, triggers: {}, properties: [nope]}
            """))
    assert [b.id for b in load_overlay(_overlay_file(tmp_path, OVERLAY + "weights:\n"))] == ["new-flag"]


# ---------------------------------------------------------------- gate + hook


def _gate_args(tmp_path: Path, overlay: Path | None) -> dict:
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    mod = _mod(index)
    snap = {"proposals": [{"id": "S1", "functions": [f"{mod}.setup"], "modules": [mod],
                           "meta_patterns": ["mutual-exclusion"]}],
            "pattern_proposals": []}
    fp = store.save_snapshot(tmp_path, snap)["fingerprint"]
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps({"kind": "feature", "prose": "add worker + flag", "items": [
        {"id": "I1", "text": "one holder", "properties": ["mutual-exclusion"],
         "status": "grounded", "grounding": {"slices": ["S1"], "bundles": []}}]}))
    return {"store": store, "baseline": fp, "root": tmp_path, "diff": DIFF,
            "intent_path": intent, "overlay": overlay}


def test_gate_overlay_surfaces_overlay_bundles(tmp_path):
    overlay = _overlay_file(tmp_path)
    report = gate(**_gate_args(tmp_path, overlay))
    assert report["verdict"] == "PASS"
    assert [b["id"] for b in report["guardrails"]["bundles"]] == ["new-thread", "new-flag"]
    plain = gate(**_gate_args(tmp_path, None))
    assert [b["id"] for b in plain["guardrails"]["bundles"]] == ["new-thread"]


def test_cli_overlay_and_hook_bake_overlay(tmp_path):
    overlay = _overlay_file(tmp_path)
    args = _gate_args(tmp_path, overlay)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
               PATH="/opt/homebrew/opt/openjdk/bin:" + os.environ.get("PATH", ""))
    diff = tmp_path / "change.diff"
    diff.write_text(DIFF)
    cli = [sys.executable, "-m", "deixon_engine.survey.gate", "--store", str(tmp_path / "store"),
           "--baseline", args["baseline"], "--root", str(tmp_path), "--diff", str(diff),
           "--intent", str(args["intent_path"]), "--overlay", str(overlay)]
    r = subprocess.run(cli, capture_output=True, text=True, cwd=ROOT, env=env, timeout=300)
    assert r.returncode == 0
    assert [b["id"] for b in json.loads(r.stdout)["guardrails"]["bundles"]] == ["new-thread", "new-flag"]
    text = hook_text(store=args["store"], baseline=args["baseline"], root=str(tmp_path),
                     intent=str(args["intent_path"]), base_commit="abc", overlay=str(overlay))
    assert f'OVERLAY="{overlay}"' in text and '--overlay "$OVERLAY"' in text
