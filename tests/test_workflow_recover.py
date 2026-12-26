"""E0 requirement recovery.

Fixture: tests/fixtures/workflow_scenarios/adoption (code + a prepared findings log).
"""

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.mcp import server as srv
from deixon_engine.workflow.carry import carry_gate
from deixon_engine.workflow.recover import (
    StubRefused,
    _decided,
    accept_recovered,
    drop_recovered,
    load_recovered,
    recover_requirements,
    stub_info,
)

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios" / "adoption"

YES = {"action": "accept", "request_id": "t", "client": "test"}


def _ctx(answer="yes", action="accept"):
    async def elicit(text, schema):
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                can_send_request=True,
                                client_params=SimpleNamespace(
                                    client_info=SimpleNamespace(name="scripted", version="0"))),
        request_id="scripted-1", elicit=elicit)


def _finding(**kw):
    row = {"status": "bug", "title": "race in vault.transfer", "subject": "vault.transfer",
           "property": "NoLostUpdate", "catalogue": "race-write-write", "confirmation": "c1"}
    row.update(kw)
    return row


def _e0_tree(run, findings, confs=()):
    state = run / ".deixon"
    state.mkdir(parents=True, exist_ok=True)
    (state / "findings.jsonl").write_text("".join(json.dumps(r) + "\n" for r in findings))
    (state / "confirmations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in confs))
    return run


def _stage(tmp_path):
    for f in ("vault.py", "ledger.py"):
        shutil.copy(FIX / f, tmp_path / f)
    state = tmp_path / ".deixon"
    state.mkdir(parents=True)
    shutil.copy(FIX / ".deixon" / "findings.jsonl", state / "findings.jsonl")
    return tmp_path


def test_confirmed_finding_becomes_an_r_numbered_stub(tmp_path):
    run = _stage(tmp_path)
    out = recover_requirements(run)
    assert out["recovered"] == 1 and len(out["stubs"]) == 1
    stub = out["stubs"][0]
    assert stub["id"] == "R1"
    assert "ledger.transfer" in stub["sentence"]
    assert stub["refs"] == ["ledger.transfer"]
    assert stub["source"]["finding"] == 0 and stub["source"]["status"] == "bug"
    assert stub["source"]["property"] == "NoLostUpdate"
    assert stub["source"]["state"] == ".deixon" and stub["source"]["file_index"] == 0
    assert len(stub["source"]["key"]) == 16
    assert stub["status"] == "undisposed"


def test_model_level_findings_are_not_recovered(tmp_path):
    run = _stage(tmp_path)
    out = recover_requirements(run)
    assert out["skipped"] == 1
    assert all("settle" not in s["sentence"] for s in out["stubs"])


def test_withdrawals_are_skipped_and_empty_is_quiet(tmp_path):
    run = _stage(tmp_path)
    with open(run / ".deixon" / "findings.jsonl", "a") as f:
        f.write(json.dumps({"record": "withdrawal", "withdraws": 0,
                            "reason": "test", "at": 1795190402.0}) + "\n")
    out = recover_requirements(run)
    assert out["recovered"] == 0 and out["stubs"] == []
    (run / ".deixon" / "findings.jsonl").write_text("")
    out = recover_requirements(run)
    assert out == {"stubs": [], "recovered": 0, "skipped": 0}


def test_recover_persists_stable_ids_and_dispositions(tmp_path):
    run = _e0_tree(tmp_path, [_finding()])
    out = recover_requirements(run)
    assert [s["id"] for s in out["stubs"]] == ["R1"]
    assert (run / ".deixon" / "workflow" / "recovered.json").is_file()
    accept_recovered(run, "R1", "transfers keep the books", YES)
    with open(run / ".deixon" / "findings.jsonl", "a") as f:
        f.write(json.dumps(_finding(title="race in vault.withdraw", property="NoOverdraft",
                                    confirmation="c2")) + "\n")
    out = recover_requirements(run)
    assert [s["id"] for s in out["stubs"]] == ["R1", "R2"]
    assert out["stubs"][0]["status"] == "accepted"
    assert out["stubs"][0]["wording"] == "transfers keep the books"
    assert out["stubs"][1]["status"] == "undisposed"


def test_withdrawn_stub_goes_stale(tmp_path):
    run = _e0_tree(tmp_path, [_finding()])
    recover_requirements(run)
    with open(run / ".deixon" / "findings.jsonl", "a") as f:
        f.write(json.dumps({"record": "withdrawal", "withdraws": 0, "reason": "dup"}) + "\n")
    out = recover_requirements(run)
    assert out == {"stubs": [], "recovered": 0, "skipped": 1}
    rec = json.loads((run / ".deixon" / "workflow" / "recovered.json").read_text())
    assert rec["stubs"] and next(iter(rec["stubs"].values()))["stale"] is True
    with pytest.raises(StubRefused, match="stale"):
        accept_recovered(run, "R1", "words", YES)


def test_dispose_refusals(tmp_path):
    run = _e0_tree(tmp_path, [_finding()])
    with pytest.raises(StubRefused, match="unknown stub"):
        accept_recovered(run, "R1", "words", YES)
    with pytest.raises(StubRefused, match="unknown stub"):
        stub_info(run, "R9")
    with pytest.raises(StubRefused, match="person's yes"):
        _decided({"action": "agent-says-so"})
    recover_requirements(run)
    with pytest.raises(StubRefused, match="person's yes"):
        accept_recovered(run, "R1", "words", {"action": "agent-says-so"})
    with pytest.raises(StubRefused, match="wording"):
        accept_recovered(run, "R1", "  ", YES)
    with pytest.raises(StubRefused, match="reason"):
        drop_recovered(run, "R1", "", YES)
    with pytest.raises(StubRefused, match="unknown stub"):
        drop_recovered(run, "R2", "why", YES)


def test_redispose_allowed_latest_yes_stands(tmp_path):
    run = _e0_tree(tmp_path, [_finding()])
    recover_requirements(run)
    assert accept_recovered(run, "r1", "no lost updates", YES)["status"] == "accepted"
    out = drop_recovered(run, "R1", "changed my mind", YES)
    assert out["status"] == "dropped" and "wording" not in out
    out = accept_recovered(run, "R1", "no lost updates, final", YES)
    assert out["status"] == "accepted" and "reason" not in out


def test_corrupt_record_refuses_loudly(tmp_path):
    run = _e0_tree(tmp_path, [_finding()])
    recover_requirements(run)
    (run / ".deixon" / "workflow" / "recovered.json").write_text("{nope")
    with pytest.raises(StubRefused, match="corrupt"):
        load_recovered(run)
    with pytest.raises(StubRefused, match="corrupt"):
        recover_requirements(run)


def _gate_tree(tmp_path, findings, confs):
    run = _e0_tree(tmp_path, findings, confs)
    pkg = run / "pkg"
    pkg.mkdir()
    return run, pkg


def _cover(run, index=0, status="bug"):
    """A covering draft pass quoting one finding in force."""
    from deixon_engine.review.prose import check_draft
    out = check_draft(run, "finding", "The finding stands as recorded.",
                      quotes=[{"finding": index, "status": status}])
    assert out == {"pass": True, "reasons": []}


def test_e0_gate_undisposed_then_guarded_then_not_guarded(tmp_path):
    run, pkg = _gate_tree(tmp_path, [_finding()],
                          [{"id": "c1", "spec": "/x/Slice.tla", "cfg": "/x/Slice.cfg"}])
    recover_requirements(run)
    with pytest.raises(ValueError, match="undisposed"):
        carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")])
    accept_recovered(run, "R1", "no lost updates", YES)
    _cover(run)
    assert carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")]) is None
    with pytest.raises(ValueError, match="not guarded"):
        carry_gate(pkg, run, [("Other.tla", "Other.cfg", "tla")])


def test_e0_gate_dropped_needs_no_guard_and_empty_passes(tmp_path):
    run, pkg = _gate_tree(tmp_path, [_finding()], [{"id": "c1"}])
    recover_requirements(run)
    drop_recovered(run, "R1", "won't fix this quarter", YES)
    _cover(run)
    assert carry_gate(pkg, run, []) is None
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert carry_gate(fresh / "pkg", fresh, []) is None


def test_e0_gate_refuses_while_a_finding_has_no_covering_pass(tmp_path):
    run, pkg = _gate_tree(tmp_path, [_finding()],
                          [{"id": "c1", "spec": "/x/Slice.tla", "cfg": "/x/Slice.cfg"}])
    recover_requirements(run)
    accept_recovered(run, "R1", "no lost updates", YES)
    with pytest.raises(ValueError, match="no covering draft pass.*race in vault.transfer"):
        carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")])
    _cover(run)
    assert carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")]) is None


def test_e0_gate_never_recovered_still_needs_a_covering_pass(tmp_path):
    """No recovered record and no confirmed finding: no stubs to bind, but a model-level finding
    in force is still a finding, and approve refuses until a draft pass covers it."""
    run, pkg = _gate_tree(tmp_path, [_finding(status="model-level finding", confirmation=None,
                                              title="drawer sticks shut")], [])
    assert not (run / ".deixon" / "workflow" / "recovered.json").exists()
    with pytest.raises(ValueError, match="no covering draft pass.*drawer sticks shut"):
        carry_gate(pkg, run, [])
    _cover(run, status="model-level finding")
    assert carry_gate(pkg, run, []) is None


def test_e0_gate_never_recovered_refuses(tmp_path):
    run, pkg = _gate_tree(tmp_path, [_finding()], [])
    with pytest.raises(ValueError, match="never recovered"):
        carry_gate(pkg, run, [])


def test_e0_gate_prelink_reproduction_and_tamper(tmp_path):
    run, pkg = _gate_tree(tmp_path, [_finding()], [{"id": "c1"}])
    recover_requirements(run)
    accept_recovered(run, "R1", "no lost updates", YES)
    with pytest.raises(ValueError, match="predates spec linkage"):
        carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")])
    run2, pkg2 = _gate_tree(tmp_path / "r2", [_finding(confirmation=None, reproduction="p1")], [])
    recover_requirements(run2)
    accept_recovered(run2, "R1", "no lost updates", YES)
    with pytest.raises(ValueError, match="linked to a reproduction"):
        carry_gate(pkg2, run2, [])
    (run / ".deixon" / "findings.jsonl").write_text(
        json.dumps(_finding(title="edited later")) + "\n")
    with pytest.raises(ValueError, match="changed under"):
        carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")])


def test_stub_tools_elicitation_only(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    run = _e0_tree(tmp_path, [_finding()])
    note_stateless(str(run), "recover tests run outside a run")
    recover_requirements(run)
    tools = srv.build_server()._tool_manager._tools
    out = asyncio.run(tools["accept_recovered"].fn(root=str(run), stub="R1",
                                                   wording="no lost updates", ctx=None))
    assert out["refused"] == "StubNeedsThePerson" and out["recorded_as_open"] is True
    out = asyncio.run(tools["accept_recovered"].fn(root=str(run), stub="R1",
                                                   wording="no lost updates", ctx=_ctx("yes")))
    assert out["status"] == "accepted" and out["stub"]["id"] == "R1"
    out = asyncio.run(tools["drop_recovered"].fn(root=str(run), stub="R9", reason="x", ctx=None))
    assert out["refused"] == "StubRefused"
    out = asyncio.run(tools["drop_recovered"].fn(root=str(run), stub="R1", reason="dup", ctx=_ctx("yes")))
    assert out["status"] == "dropped"


def _confirmation(root, cid="c1"):
    from deixon_engine.repro import FindingLog
    FindingLog(root)._append("confirmations.jsonl", {
        "id": cid, "subject": "ledger.transfer", "violated": "NoLostUpdate",
        "outcome": "violated", "verdict": "confirmed", "kind": "race",
        "kind_reason": "two threads", "schedule": [["t1", "a"], ["t2", "b"]],
        "spec": "/x/Slice.tla", "cfg": "/x/Slice.cfg"})


def test_t26_report_finding_row_guards_the_stub(tmp_path):
    """T26 (design §2.6): a finding reported through ``report_finding`` with a recorded
    confirmation gets a stub whose gate proof reads the product's ``confirmation`` key."""
    from deixon_engine.refine.begin import note_stateless
    run, pkg = _gate_tree(tmp_path, [], [])
    note_stateless(str(run), "E0 T26 runs outside a run")
    _confirmation(run)
    report = srv.build_server()._tool_manager._tools["report_finding"].fn
    rec = report(root=str(run), title="race in ledger.transfer", status="bug",
                 subject="ledger.transfer", property="NoLostUpdate",
                 catalogue="data-consistency", confirmation_id="c1")
    assert rec["evidence"] == "statically confirmed"
    recover_requirements(run)
    accept_recovered(run, "R1", "no lost updates", YES)
    _cover(run)
    assert carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")]) is None
    with pytest.raises(ValueError, match="not guarded"):
        carry_gate(pkg, run, [("Other.tla", "Other.cfg", "tla")])


def test_stub_proof_reads_a_hand_written_legacy_row(tmp_path):
    """Hand-written rows keep the ``_id`` keys; the fallback still proves them."""
    run, pkg = _gate_tree(tmp_path, [_finding(confirmation=None, confirmation_id="c1")],
                          [{"id": "c1", "spec": "/x/Slice.tla", "cfg": "/x/Slice.cfg"}])
    recover_requirements(run)
    accept_recovered(run, "R1", "no lost updates", YES)
    _cover(run)
    assert carry_gate(pkg, run, [("Slice.tla", "Slice.cfg", "tla")]) is None
    run2, pkg2 = _gate_tree(tmp_path / "legacy-repro",
                            [_finding(confirmation=None, reproduction_id="p1")], [])
    recover_requirements(run2)
    accept_recovered(run2, "R1", "no lost updates", YES)
    with pytest.raises(ValueError, match="linked to a reproduction"):
        carry_gate(pkg2, run2, [])
