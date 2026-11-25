"""Unbound code through code mode (S3e).

Fixtures: tests/fixtures/workflow_scenarios/unbound (ledger.transfer race + settle helper),
tests/fixtures/workflow_scenarios/faithful (bound-only control: no S3e section).
"""

import shutil
from pathlib import Path

from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.workflow.binding import check_binding
from deixon_engine.workflow.drift import drift_check
from deixon_engine.workflow.s3e import s3e_check

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"
ELICITED = {"action": "accept", "via": "elicitation", "client": "test",
            "request_id": "test"}


def _stage(tmp_path, name):
    src = FIX / name
    for f in ("requirements.md", "Vault.tla", "Vault.cfg", "vault.py", "ledger.py"):
        if (src / f).exists():
            shutil.copy(src / f, tmp_path / f)
    DeploymentStore(tmp_path).record_answer("vault", "none", "python_runtime",
                                             "cpython-gil", via="elicitation",
                                             elicitation=dict(ELICITED))
    return tmp_path


def _drift(run):
    return drift_check(run, run / "Vault.tla", run / "Vault.cfg",
                       service="vault", profile="none")


def test_unbound_race_yields_proposal_finding_and_questions(tmp_path):
    run = _stage(tmp_path, "unbound")
    binding = check_binding(run, run / "Vault.tla", run / "Vault.cfg")
    fns = sorted(u["function"] for u in binding["unbound_code"])
    assert "ledger.transfer" in fns and "ledger.settle" in fns
    out = s3e_check(run, binding)
    assert out is not None
    assert any("ledger.transfer" in (p.get("touched_by") or []) or
               "ledger.transfer" in (p.get("functions") or [])
               for p in out["proposals"]), out["proposals"]
    found = [f for f in out["findings"] if f["subject"] == "ledger.transfer"]
    assert len(found) == 1
    assert found[0]["status"] == "model-level finding"
    assert found[0]["catalogue"]
    asked = {q["about"] for q in out["questions"]}
    assert "ledger.transfer" in asked and "ledger.settle" in asked
    assert all(q["kind"] == "unbound-behaviour" for q in out["questions"])
    assert all(q["choices"] == ["Specify it (add a requirement)",
                                "Accept it as outside the requirements"]
               for q in out["questions"])


def test_bound_only_code_yields_no_s3e(tmp_path):
    run = _stage(tmp_path, "faithful")
    binding = check_binding(run, run / "Vault.tla", run / "Vault.cfg")
    # the binding check still lists the constructor as unbound; S3e rides class machinery
    # with its class, so no S3e work follows.
    assert [u["function"] for u in binding["unbound_code"]] == ["vault.Vault.__init__"]
    assert s3e_check(run, binding) is None
    assert _drift(run)["s3e"] is None


def test_drift_report_carries_the_s3e_section(tmp_path):
    run = _stage(tmp_path, "unbound")
    out = _drift(run)
    assert out["candidates"] == []
    assert out["s3e"] is not None
    assert out["s3e"]["budget"]["unbound_functions"] >= 2
