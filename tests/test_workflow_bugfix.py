"""The bug-fix gate (fails-before/holds-after).

Fixture: tests/fixtures/workflow_scenarios/bugfix (report + buggy/fixed + golden specs-I).
Runs through the MCP tool (module check + static confirmation composed).
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from mcp.client import Client

from deixon_engine.mcp.server import build_server

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios" / "bugfix"
ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()


def _call(tool, args):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _stage(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    for f in ("requirements.md", "report.md", "buggy.py", "fixed.py",
              "VaultIBuggy.tla", "VaultIBuggy.cfg",
              "VaultIFixed.tla", "VaultIFixed.cfg"):
        shutil.copy(FIX / f, tmp_path / f)
    note_stateless(str(tmp_path), "bugfix flow tests run outside a run")
    return tmp_path


def test_feature_property_holds_with_and_without_witness():
    from deixon_engine.workflow.bugfix import feature_property
    check = lambda: {"outcome": "clean"}
    witness = lambda: {"trace": ["s0", "s1"]}
    assert feature_property(check=check, witness=witness) == {"holds": True, "witness": {"trace": ["s0", "s1"]}}
    assert feature_property(check=check) == {"holds": True, "witness": None}
    assert feature_property(check=lambda: {"outcome": "violated"})["holds"] is False
    refused = feature_property(check=lambda: {"refused": "Refusal", "reason": "x"})
    assert refused["holds"] is None and refused["refused"] == "Refusal"


def test_feature_property_witness_shape_reads_pass_in_the_gate():
    from deixon_engine.workflow.bugfix import feature_property
    from deixon_engine.survey.intent import item_verdict
    out = feature_property(check=lambda: {"outcome": "clean"},
                           witness=lambda: {"trace": ["s0", "s1"]})
    item = {"id": "f1", "status": "grounded",
            "property": {"id": "Prop", "kind": "feature",
                         "head": {"holds": out["holds"], "witness": out["witness"]}}}
    verdict = item_verdict(item)
    assert verdict["verdict"] == "PASS", verdict


def test_property_fails_on_golden_and_confirms_before_the_fix(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "buggy",
                 "module": "VaultIBuggy.tla", "cfg": "VaultIBuggy.cfg"})
    assert out["fails"] is True
    assert out["counterexample"]
    assert out["confirmed"] == "confirmed"


def test_property_holds_after_the_fix(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "fixed",
                 "module": "VaultIFixed.tla", "cfg": "VaultIFixed.cfg"})
    assert out["fails"] is False


def test_property_fails_on_golden_feature_kind_runs_at_head(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "fixed",
                 "module": "VaultIFixed.tla", "cfg": "VaultIFixed.cfg", "kind": "feature"})
    assert out["holds"] is True
    assert out["witness"] is None


def test_property_fails_on_golden_refuses_an_invalid_kind(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "fixed",
                 "module": "VaultIFixed.tla", "cfg": "VaultIFixed.cfg", "kind": "bogus"})
    assert out["refused"] == "Refusal"
    assert "kind must be 'bugfix' or 'feature'" in out["reason"]


def test_unconfirmed_counterexample_is_reported_uncertain(tmp_path):
    run = _stage(tmp_path)
    p = run / "VaultIBuggy.tla"
    t = p.read_text()
    assert "\\* @code buggy.Vault.bal" in t
    p.write_text(t.replace("    \\* @code buggy.Vault.bal\n", ""))
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "buggy",
                 "module": "VaultIBuggy.tla", "cfg": "VaultIBuggy.cfg"})
    assert out["fails"] is True
    assert out["confirmed"] == "uncertain"


# ---------------------------------------------------------------- rule 12: the invalid-kind refusal bites

_MUTATIONS = {
    "invalid-kind-refusal-removed": (
        "deixon_engine/mcp/server.py",
        '        if kind != "bugfix":\n',
        '        if False:  # mutation: an invalid kind is run through the bugfix path, never refused\n',
        "test_property_fails_on_golden_refuses_an_invalid_kind",
    ),
    "witness-shape-flattened-to-a-bare-list": (
        "deixon_engine/workflow/bugfix.py",
        '    return {"holds": holds, "witness": {"trace": trace} if isinstance(trace, list) else None}\n',
        '    return {"holds": holds, "witness": trace if isinstance(trace, list) else None}  # mutation: bare list, not the mapping _witness_ok reads\n',
        "test_feature_property_witness_shape_reads_pass_in_the_gate",
    ),
}


def _mutant(dest: Path, patches: dict[str, tuple[str, str]]) -> Path:
    src = ROOT / "src"
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            if rel in patches:
                old, new = patches[rel]
                text = Path(full).read_text()
                assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times"
                out.write_text(text.replace(old, new, 1))
            else:
                out.symlink_to(full)
    return dest


def _pytest_mutant(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=",
         "-o", "pythonpath=", "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def test_invalid_kind_refusal_mutation_bites(tmp_path):
    rel, old, new, test_name = _MUTATIONS["invalid-kind-refusal-removed"]
    control = _pytest_mutant(test_name, _mutant(tmp_path / "control", {rel: (old, old)}))
    assert control.returncode == 0, (control.stdout + control.stderr)
    mutant = _pytest_mutant(test_name, _mutant(tmp_path / "mutant", {rel: (old, new)}))
    assert mutant.returncode != 0 and "failed" in (mutant.stdout + mutant.stderr), (
        mutant.stdout + mutant.stderr)


def test_witness_shape_mutation_bites(tmp_path):
    rel, old, new, test_name = _MUTATIONS["witness-shape-flattened-to-a-bare-list"]
    control = _pytest_mutant(test_name, _mutant(tmp_path / "control", {rel: (old, old)}))
    assert control.returncode == 0, (control.stdout + control.stderr)
    mutant = _pytest_mutant(test_name, _mutant(tmp_path / "mutant", {rel: (old, new)}))
    assert mutant.returncode != 0 and "failed" in (mutant.stdout + mutant.stderr), (
        mutant.stdout + mutant.stderr)
