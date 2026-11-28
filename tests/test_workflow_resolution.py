"""The S4 resolution loop and done-gate.

Covers the fixed question builders (exact text pinned) and ``workflow_done``: re-run
freshness, harmless disposition by split record, the requirement-wrong route, the
drop route through the person's second yes, and the no-active refusal.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.refine import ledger
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.mcp import server as srv
from deixon_engine.workflow.active import record_active
from deixon_engine.workflow.questions import (drift_question, not_implemented_question,
                                                 unbound_question)
from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"
ELICITED = {"action": "accept"}


@pytest.fixture()
def run(tmp_path):
    return tmp_path


def _copy(name, run):
    src = FIX / name
    for f in ("requirements.md", "Vault.tla", "Vault.cfg", "vault.py"):
        shutil.copy(src / f, run / f)
    return run


def _activate(run, runtime="cpython-gil"):
    record_active(run, module=str(run / "Vault.tla"), cfg=str(run / "Vault.cfg"),
                  requirements=str(run / "requirements.md"))
    if runtime is not None:
        DeploymentStore(run).record_answer("vault", "none", "python_runtime", runtime,
                                           via="elicitation", elicitation=dict(ELICITED))


def _ask(run, built):
    log = QuestionLog(run)
    q = log.ask(built["kind"], built["question"], built["requirement_ids"],
                scenario=built["scenario"], details=built["details"], choices=built["choices"])
    return log, q


def _answer(run, qid, answer):
    QuestionLog(run).record_answer(qid, answer, via="elicitation", elicitation=dict(ELICITED))


def test_drift_builder_pins_exact_call(run):
    _copy("guard-drift", run)
    from deixon_engine.workflow.drift import drift_check
    cands = drift_check(run, run / "Vault.tla", run / "Vault.cfg")["candidates"]
    c = next(c for c in cands if c["kind"] == "guard-missing")
    q = drift_question(c, scenario="S1 Deposit")
    assert q["kind"] == "drift"
    assert q["choices"] == ["Fix the code", "The requirement is wrong",
                            "The code is stricter, and that is intended"]
    assert q["requirement_ids"] == ["R2"]
    assert q["question"] == ("Drift in Withdraw (guard-missing, R2): "
                             "how should this be resolved?")
    assert "bal > 0" in q["details"] and q["scenario"] == ["S1 Deposit"]


def test_not_implemented_builder_pins_exact_call():
    q = not_implemented_question("Withdraw", ["R2"], "Vault.tla", 20)
    assert q["kind"] == "not-implemented"
    assert q["choices"] == ["Implement it", "Drop the requirement"]
    assert q["question"] == ("Withdraw (R2) has no binding: implement it, or drop "
                             "the requirement?")
    assert "needs a second yes, the person's" in q["details"] and q["requirement_ids"] == ["R2"]


def test_unbound_builder_pins_exact_call():
    q = unbound_question("vault.Vault.audit", "vault.py", 30, summary="S3e: clean.")
    assert q["kind"] == "unbound-behaviour"
    assert q["choices"] == ["Specify it (add a requirement)",
                            "Accept it as outside the requirements"]
    assert q["question"] == ("vault.Vault.audit (vault.py:30) is outside every "
                             "requirement: specify it, or accept it as outside?")
    assert "S3e: clean." in q["details"] and q["requirement_ids"] == []


def test_done_clean_when_nothing_blocks(run):
    _copy("faithful", run)
    _activate(run)
    out = workflow_done(run, service="vault", profile="none")
    assert out["done"] is True
    assert out["blocking"] == [] and out["uncertain"] == [] and out["unanswered"] == []
    assert out["removed"] == []


def test_done_lists_blocking_drift(run):
    _copy("guard-drift", run)
    _activate(run)
    out = workflow_done(run, service="vault", profile="none")
    assert out["done"] is False
    assert [(c["kind"], c["action"]) for c in out["blocking"]] == [("guard-missing", "Withdraw")]


def test_rerun_after_fix_clears_drift(run):
    _copy("guard-drift", run)
    _activate(run)
    before = workflow_done(run, service="vault", profile="none")
    assert before["done"] is False
    (run / "vault.py").write_text((FIX / "faithful" / "vault.py").read_text())
    after = workflow_done(run, service="vault", profile="none")
    assert after["done"] is True and after["blocking"] == []


def test_unanswered_drift_holds_gate_and_answer_records(run):
    _copy("guard-drift", run)
    _activate(run)
    from deixon_engine.workflow.drift import drift_check
    cands = drift_check(run, run / "Vault.tla", run / "Vault.cfg")["candidates"]
    c = next(c for c in cands if c["kind"] == "guard-missing")
    log, q = _ask(run, drift_question(c))
    out = workflow_done(run, service="vault", profile="none")
    assert out["done"] is False
    assert [u["id"] for u in out["unanswered"]] == [q.id]
    _answer(run, q.id, "Fix the code")
    out = workflow_done(run, service="vault", profile="none")
    assert out["unanswered"] == []
    assert [(r["id"], r["answer"], r["answered_by"]) for r in out["resolved"]] == \
        [(q.id, "Fix the code", "elicitation")]


def test_answered_question_does_not_dispose_its_candidate(run):
    _copy("guard-drift", run)
    _activate(run)
    from deixon_engine.workflow.drift import drift_check
    cands = drift_check(run, run / "Vault.tla", run / "Vault.cfg")["candidates"]
    c = next(c for c in cands if c["kind"] == "guard-missing")
    log, q = _ask(run, drift_question(c))
    _answer(run, q.id, "Fix the code")
    out = workflow_done(run, service="vault", profile="none")
    assert out["done"] is False
    assert [(b["action"], b["kind"]) for b in out["blocking"]] == [(c["action"], c["kind"])]


def test_requirement_wrong_route_reruns_clean(run):
    _copy("requirement-wrong", run)
    _activate(run)
    before = workflow_done(run, service="vault", profile="none")
    assert before["done"] is True  # guard-differs is recorded, never blocking
    assert [c["kind"] for c in before["recorded"]] == ["guard-differs"]
    asked = drift_question(before["recorded"][0])
    _, q = _ask(run, asked)
    _answer(run, q.id, "The requirement is wrong")
    shutil.copy(FIX / "requirement-wrong" / "resolved-requirements.md", run / "requirements.md")
    shutil.copy(FIX / "requirement-wrong" / "resolved-Vault.tla", run / "Vault.tla")
    after = workflow_done(run, service="vault", profile="none")
    assert after["done"] is True and after["recorded"] == []
    assert [r["answer"] for r in after["resolved"]] == ["The requirement is wrong"]


def test_drop_route_needs_rl1_yes(run):
    _copy("not-implemented", run)
    _activate(run)
    first = workflow_done(run, service="vault", profile="none")
    assert [(c["kind"], c["action"]) for c in first["blocking"]] == [("not-implemented", "Withdraw")]
    log, q = _ask(run, not_implemented_question("Withdraw", ["R2"], "Vault.tla", 20))
    _answer(run, q.id, "Drop the requirement")
    req = (run / "requirements.md").read_text().splitlines(keepends=True)
    req = [ln for ln in req if not ln.startswith("R2.")]
    (run / "requirements.md").write_text("".join(req))
    out = workflow_done(run, service="vault", profile="none")
    assert out["done"] is False
    assert any("requirement-removed" in r for r in out["removed"])
    assert [(c["kind"], c["action"]) for c in out["blocking"]] == [("not-implemented", "Withdraw")]
    text = ledger.question("R2", "A withdrawal needs a positive balance and decreases it by one.")
    qq = log.ask("requirement-removed", text, ["R2"], choices=ledger.CHOICES)
    _answer(run, qq.id, ledger.YES)
    out = workflow_done(run, service="vault", profile="none")
    assert out["removed"] == []  # the removal is approved; the unbound action still blocks
    assert [(c["kind"], c["action"]) for c in out["blocking"]] == [("not-implemented", "Withdraw")]


def test_harmless_split_disposes_candidate(run):
    from deixon_engine.workflow.split import check_split, split_skeleton
    _copy("harmless-split", run)
    _activate(run)
    out = split_skeleton(run, run / "Vault.tla", run / "Vault.cfg", "Withdraw")
    r = check_split(run, run / "Vault.tla", run / "Vault.cfg", out["module"],
                    service="vault", profile="none")
    assert r["verdict"] == "holds"
    done = workflow_done(run, service="vault", profile="none")
    assert done["blocking"] == [] and done["done"] is True
    assert done["disposed_harmless"] == [{"action": "Withdraw", "kind": "splittable"}]


def test_stale_harmless_reblocks(run):
    from deixon_engine.workflow.split import check_split, split_skeleton
    _copy("harmless-split", run)
    _activate(run)
    out = split_skeleton(run, run / "Vault.tla", run / "Vault.cfg", "Withdraw")
    check_split(run, run / "Vault.tla", run / "Vault.cfg", out["module"],
                service="vault", profile="none")
    before = (run / "vault.py").read_text()
    assert before.count("            self.bal = n - 1\n") == 1
    (run / "vault.py").write_text(before.replace("            self.bal = n - 1\n",
                                                 "\n            self.bal = n - 1\n"))
    done = workflow_done(run, service="vault", profile="none")
    assert done["done"] is False
    assert [(c["kind"], c["action"]) for c in done["blocking"]] == [("splittable", "Withdraw")]
    assert done["disposed_harmless"] == []


def test_done_refuses_without_active(run):
    _copy("faithful", run)
    with pytest.raises(WorkflowRefused, match="no active specs-R"):
        workflow_done(run)


def test_done_tool_registers(run):
    from deixon_engine.refine.questions import QuestionLog
    _copy("faithful", run)
    _activate(run)
    QuestionLog(str(run)).ask("begin", "What are we doing?", [])   # a begun run, not a bypass
    tools = srv.build_server()._tool_manager._tools
    assert "workflow_done" in tools
    out = tools["workflow_done"].fn(root=str(run), service="vault", profile="none")
    assert out["done"] is True
