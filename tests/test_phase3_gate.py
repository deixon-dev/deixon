"""Phase 3 gate (survey/gate.py, survey/hunt.py): gate PASS/BLOCK matrix, block/warn
exit codes, hook script generation, and hunt baseline freezing + reporting."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.gate import GateError, gate, hook_text
from deixon_engine.survey.hunt import git_commit, hunt
from deixon_engine.survey.store import SpecStore, tree_fingerprint

ROOT = Path(__file__).resolve().parent.parent

T_PY = """import threading

bus = None

def setup():
    bus.connect(handler)
    t = threading.Thread(target=handler)
    t.start()

def handler(event):
    print(event)
"""


def _tree(root: Path):
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "t.py").write_text(T_PY)
    return build_index(root)


def _mod(index) -> str:
    return next(s.name for s in index.symbols.values() if s.kind == "module" and s.file == "pkg/t.py")


def _baseline(store: SpecStore, root: Path, index) -> str:
    mod = _mod(index)
    snap = {"proposals": [{"id": "S1", "functions": [f"{mod}.setup"], "modules": [mod],
                           "meta_patterns": ["mutual-exclusion"]}],
            "pattern_proposals": []}
    return store.save_snapshot(root, snap)["fingerprint"]


DIFF = "--- a/pkg/t.py\n+++ b/pkg/t.py\n@@ -7,1 +7,1 @@\n"


def _intent_file(tmp_path: Path, items: list) -> Path:
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "add a worker thread", "items": items}))
    return p


def _grounded(pid: str) -> dict:
    return {"id": "I1", "text": "one holder at a time", "properties": [pid], "status": "grounded",
            "grounding": {"slices": ["S1"], "bundles": []}}


# ---------------------------------------------------------------- gate verdicts


def test_gate_passes_clean_change_with_guardrails(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF,
                  intent_path=_intent_file(tmp_path, [_grounded("mutual-exclusion")]))
    assert report["verdict"] == "PASS"
    assert report["reasons"] == []
    assert [(a["id"], a["tier"]) for a in report["guardrails"]["affected"]] == [("S1", "direct")]
    assert [b["id"] for b in report["guardrails"]["bundles"]] == ["new-thread"]
    assert report["guardrails"]["items"]["I1"]["supported"] == ["mutual-exclusion"]


def test_gate_blocks_without_intent_and_on_invalid_intent(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    assert gate(store=store, baseline=fp, root=tmp_path, diff=DIFF)["verdict"] == "BLOCK"
    bad = _intent_file(tmp_path, [{"id": "I1", "text": "t", "status": "maybe"}])
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF, intent_path=bad)
    assert report["verdict"] == "BLOCK"
    assert any("invalid intent" in r for r in report["reasons"])


def test_gate_blocks_blocked_item_and_failed_grounding(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    blocked = _intent_file(tmp_path, [{"id": "I1", "text": "t", "status": "blocked",
                                       "reason": "needs design"}])
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF, intent_path=blocked)
    assert report["verdict"] == "BLOCK"
    assert any("blocked" in r for r in report["reasons"])
    failed = _intent_file(tmp_path, [_grounded("consensus")])
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF, intent_path=failed)
    assert report["verdict"] == "BLOCK"
    assert any("no asserted property" in r for r in report["reasons"])


def test_gate_accepted_ungrounded_proceeds(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    accepted = _intent_file(tmp_path, [{"id": "I1", "text": "t", "properties": ["consensus"],
                                        "status": "accepted-ungrounded",
                                        "acceptance": {"by": "owner", "date": "2026-10-18",
                                                       "decided_by": {"action": "accept", "request_id": "r1",
                                                                      "client": "owner"}}}])
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF, intent_path=accepted)
    assert report["verdict"] == "PASS"                    # the person's record, as accept_intent_item writes it
    assert report["guardrails"]["items"]["I1"]["unsupported"] == ["consensus"]
    bare = _intent_file(tmp_path, [{"id": "I1", "text": "t", "properties": ["consensus"],
                                    "status": "accepted-ungrounded",
                                    "acceptance": {"by": "owner", "date": "2026-10-18"}}])
    report = gate(store=store, baseline=fp, root=tmp_path, diff=DIFF, intent_path=bare)
    assert report["verdict"] == "BLOCK" and "no record of the person's yes" in report["reasons"][0]


def test_gate_refuses_unknown_baseline_and_unreadable_intent(tmp_path):
    _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    with pytest.raises(GateError, match="unknown baseline"):
        gate(store=store, baseline="0" * 64, root=tmp_path, diff=DIFF,
             intent_path=_intent_file(tmp_path, []))
    fp = _baseline(store, tmp_path, build_index(tmp_path))
    with pytest.raises(GateError, match="cannot read intent"):
        gate(store=store, baseline=fp, root=tmp_path, diff=DIFF,
             intent_path=tmp_path / "missing.json")


# ---------------------------------------------------------------- hook script


def test_hook_text_bakes_args_and_needs_a_base(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    text = hook_text(store=store, baseline=fp, root=str(tmp_path), intent="intent.json",
                     base_commit="abc123")
    assert 'BASE="abc123"' in text
    assert f'FP="{fp}"' in text and "--mode=warn" in text and text.startswith("#!/bin/sh")
    with pytest.raises(GateError, match="no git commit"):
        hook_text(store=store, baseline=fp, root=str(tmp_path), intent="intent.json")


# ---------------------------------------------------------------- CLI exit codes


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
               PATH="/opt/homebrew/opt/openjdk/bin:" + os.environ.get("PATH", ""))
    return subprocess.run([sys.executable, "-m", "deixon_engine.survey.gate", *args],
                          capture_output=True, text=True, cwd=ROOT, env=env, timeout=300)


def _cli_setup(tmp_path: Path, items: list) -> list[str]:
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    diff = tmp_path / "change.diff"
    diff.write_text(DIFF)
    return ["--store", str(tmp_path / "store"), "--baseline", fp, "--root", str(tmp_path),
            "--diff", str(diff), "--intent", str(_intent_file(tmp_path, items))]


def test_cli_block_mode_exits_1_on_block_0_on_pass(tmp_path):
    blocked = _run_cli(*_cli_setup(tmp_path, [_grounded("consensus")]))
    assert blocked.returncode == 1
    assert json.loads(blocked.stdout)["verdict"] == "BLOCK"
    passed = _run_cli(*_cli_setup(tmp_path, [_grounded("mutual-exclusion")]))
    assert passed.returncode == 0
    assert json.loads(passed.stdout)["verdict"] == "PASS"


def test_cli_warn_mode_always_zero_with_verdict_on_stderr(tmp_path):
    warn = _run_cli(*_cli_setup(tmp_path, [_grounded("consensus")]), "--mode", "warn")
    assert warn.returncode == 0
    assert "BLOCK" in warn.stderr


def test_cli_print_hook_and_usage_errors(tmp_path):
    index = _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    fp = _baseline(store, tmp_path, index)
    hook = _run_cli("--store", str(tmp_path / "store"), "--baseline", fp, "--root", "R",
                    "--intent", "I", "--print-hook", "--base-commit", "abc123")
    assert hook.returncode == 0 and hook.stdout.startswith("#!/bin/sh")
    missing = _run_cli("--store", str(tmp_path / "store"), "--baseline", "0" * 64,
                       "--root", str(tmp_path), "--diff", str(tmp_path / "pkg" / "t.py"))
    assert missing.returncode == 2


# ---------------------------------------------------------------- hunt


def test_hunt_freezes_baseline_and_reports(tmp_path):
    _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    report = hunt(tmp_path, store, patterns=None, history=False)
    assert report["fingerprint"] == tree_fingerprint(tmp_path)
    assert store.has(report["fingerprint"])
    assert report["total"] >= 0 and report["git_commit"] is None
    assert isinstance(report["top"], list)


def test_hunt_records_git_commit_when_available(tmp_path):
    _tree(tmp_path)
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=str(tmp_path))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env, timeout=60)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t",
                    "add", "."], check=True, env=env, timeout=60)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "t"], check=True, env=env, timeout=60)
    assert git_commit(tmp_path) is not None
    report = hunt(tmp_path, SpecStore(tmp_path / "store"), patterns=None, history=False)
    assert report["git_commit"] == git_commit(tmp_path)
