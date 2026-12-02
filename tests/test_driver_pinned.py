"""Pinned driver mode: with the key pinned in the server's environment, a stored decision counts only
when an archived, signed envelope says the same thing.

The envelope guarded the tool path, but the stores are workspace files a dev bot can write: appending one line to
``scenarios.jsonl`` closed ``refine_done``, and hand-written records in the other stores
counted too. These tests write each kind of record by hand, as a dev bot would, and check that no gate counts it;
check that honest driver records still count, including those cited from an earlier envelope; that the archive cannot
be forged or edited; that ``answers.yaml`` is not read and nothing elicits; that relayed golden and issue decisions
are refused; and that the file-key mode keeps its weaker, tamper-evidence-only behaviour.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from deixon_engine.deploy.answers import QuestionAnswers, answers_path, load_answers_file
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.driver import DriverRefused
from deixon_engine.driver.backing import archive_dir, audit, pinned
from deixon_engine.driver.decisions import (require_golden_backed, resolve_filing, resolve_golden,
                                               resolve_issue_approve)
from deixon_engine.driver.envelope import (canonical, driver_provenance, envelope_info, envelope_path,
                                              load_envelope, validate_payload)
from deixon_engine.driver.keys import keygen, sign_bytes
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.refine.scenarios import Scenario, ScenarioLog
from deixon_engine.sharing import SharingAnswers
from deixon_engine.survey.policy import load_policy, write_evidence, write_judge

S1 = Scenario(id="S1", action="Bump", requirement_ids=["R1"], given={"count": "0"}, when=["bump"],
              then={"count": "1"})


@pytest.fixture
def key(monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"orch:{pub}")
    return priv, "orch"


@pytest.fixture
def root(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    r = tmp_path / "ws"
    r.mkdir()
    note_stateless(str(r), "driver tests run outside a run")
    return r


def _sign(root, payload, priv, kid="orch"):
    payload = validate_payload({"driver": {"id": "req-bot"}, **payload})
    p = envelope_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": kid}))
    load_envelope(root)                   # what every consulting tool does first: verify, and so archive
    return driver_provenance(root)


def _append(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


# ---------------------------------------------------------------- honest driver records count


def test_pinned_mode_is_the_environment_key_only(root, monkeypatch, key):
    assert pinned() is not None
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY")
    assert pinned() is None


def test_backed_records_count_and_the_audit_is_clean(root, key):
    priv, _ = key
    log = QuestionLog(root)
    q = log.ask("custom", "How many workers?", ["R1"], choices=["one", "three"])
    prov = _sign(root, {"free": {q.id: "2"}, "scenarios": {"accepted": [S1.digest()]},
                        "answers": {"loop": {"Worker": "yes"}, "sharing": {"Pool": "yes"},
                                    "evidence": {"modes": ["static"]},
                                    "judge": {"enabled": True, "backends": ["api", "hand-back"]}}}, priv)
    log.record_answer(q.id, "three", via="driver-envelope", elicitation=prov)        # choice 2, matched
    ScenarioLog(root).accept(S1, via="driver-envelope", elicitation=prov)
    QuestionAnswers(root).record("loop:Worker", "q", True, via="driver-envelope", elicitation=prov)
    SharingAnswers(root).record("Pool", "q", True, via="driver-envelope", elicitation=prov)
    write_evidence(root, {"modes": ["static"], "decided_by": prov})
    write_judge(root, {"enabled": True, "backends": ["api", "hand-back"], "decided_by": prov})
    assert log.open() == []
    assert ScenarioLog(root).unaccepted([S1]) == []
    assert QuestionAnswers(root).stored()["loop:Worker"]["answer"] is True
    assert SharingAnswers(root).get("Pool")["shared"] is True
    assert load_policy(root).evidence.chosen
    assert load_policy(root).judge.chosen
    assert audit(root) == []
    assert envelope_info(root)["pinned"] is True and envelope_info(root)["unbacked"] == []


def test_records_from_an_earlier_envelope_keep_counting(root, key):
    priv, _ = key
    prov = _sign(root, {"scenarios": {"accepted": [S1.digest()]}}, priv)
    ScenarioLog(root).accept(S1, via="driver-envelope", elicitation=prov)
    _sign(root, {"free": {"Q-x": "later"}}, priv)                 # next round: S1 no longer in the payload
    assert ScenarioLog(root).unaccepted([S1]) == []
    assert len(list(archive_dir(root).glob("*.json"))) == 2


def test_deployment_answers_and_confirmation_need_backing(root, key):
    priv, _ = key
    store = DeploymentStore(root)
    store.save_proposal(DeploymentModel.library("svc", root))
    prov = _sign(root, {"answers": {"deployment": {"profile": "library",
                                                   "dimensions": {"library_usage": "one app"}}}}, priv)
    store.record_answer("svc", "library", "library_usage", "one app", via="driver-envelope", elicitation=prov)
    assert store.load_stored("svc", "library").values["library_usage"].status == "answered"


# ---------------------------------------------------------------- F5 / F6: records written by hand


def test_F5_hand_written_scenario_acceptance_does_not_count(root, key):
    priv, _ = key
    prov = _sign(root, {}, priv)                                   # a real envelope that accepts nothing
    path = root / ".deixon" / "scenarios.jsonl"
    _append(path, {"id": "S1", "digest": S1.digest(), **prov})                         # cites the real envelope
    _append(path, {"id": "S1", "digest": S1.digest(), "action": "accept", "request_id": "r1"})  # "elicitation"
    assert ScenarioLog(root).unaccepted([S1]) == [S1]
    assert {(u["store"], u["what"]) for u in audit(root)} == {("scenarios.jsonl", "S1")}


def test_F6_hand_written_forge_answer_leaves_the_question_open(root, key):
    priv, _ = key
    log = QuestionLog(root)
    q = log.ask("custom", "How many workers?", ["R1"])
    prov = _sign(root, {"free": {q.id: "two"}}, priv)
    _append(log.path, {"event": "answered", "id": q.id, "answer": "three", "via": "driver-envelope",
                       "elicitation": prov, "at": 0})              # the driver said two
    assert [x.id for x in log.open()] == [q.id]
    with pytest.raises(Exception):
        log.record_answer(q.id, "three", via="elicitation", elicitation={"action": "accept"})  # still no "answered"
    assert audit(root)[0]["store"] == "questions.jsonl"


def test_F6_hand_written_typed_sharing_and_evidence_do_not_count(root, key):
    priv, _ = key
    prov = _sign(root, {"answers": {"loop": {"Worker": "no"}}}, priv)
    p = root / ".deixon" / "answers.json"
    p.write_text(json.dumps({
        "questions": {"loop:Worker": {"answer": True, "elicitation": prov, "at": 0},
                      "loop:Other": {"answer": True, "elicitation": {"action": "accept", "request_id": "r"}}},
        "sharing": {"Pool": {"shared": False, "elicitation": prov, "at": 0}}}))
    assert QuestionAnswers(root).stored() == {}
    assert QuestionAnswers(root).all()["loop:Worker"]["answer"] is False             # the driver's word
    assert SharingAnswers(root).all() == {}
    (root / ".deixon" / "policy.yaml").write_text(
        "evidence:\n  modes: [static, run_local]\n  decided_by: " + json.dumps(prov) + "\n"
        "judge:\n  enabled: true\n  decided_by: " + json.dumps(prov) + "\n")
    assert not load_policy(root).evidence.chosen
    assert not load_policy(root).judge.chosen
    whats = {u["what"] for u in audit(root)}
    assert {"loop:Worker", "loop:Other", "sharing:Pool", "evidence", "judge"} <= whats


def test_F6_hand_written_deployment_answer_and_confirmation_do_not_count(root, key):
    priv, _ = key
    store = DeploymentStore(root)
    store.save_proposal(DeploymentModel.library("svc", root))
    prov = _sign(root, {}, priv)
    p = store.path("svc", "library")
    raw = json.loads(p.read_text())
    raw["values"]["library_usage"] = {"value": "one app", "source": "answered by driver:req-bot (driver.json)",
                                      "status": "answered", "elicitation": prov}
    raw["confirmation"] = {"shown": "x", **prov}
    p.write_text(json.dumps(raw))
    m = store.load_stored("svc", "library")
    assert m.values["library_usage"].status == "unknown" and m.confirmation is None
    assert {u["what"] for u in audit(root)} == {"library_usage", "confirmation"}


# ---------------------------------------------------------------- the archive cannot be forged


def test_archive_entries_signed_by_another_key_or_edited_do_not_back(root, key):
    priv, _ = key
    rogue, _ = keygen()
    payload = validate_payload({"driver": {"id": "req-bot"}, "scenarios": {"accepted": [S1.digest()]}})
    from deixon_engine.driver.backing import payload_digest
    d = payload_digest(payload)
    archive_dir(root).mkdir(parents=True)
    (archive_dir(root) / f"{d}.json").write_text(json.dumps(
        {"payload": payload, "signature": sign_bytes(rogue, canonical(payload)), "key_id": "orch"}))
    _append(root / ".deixon" / "scenarios.jsonl",
            {"id": "S1", "digest": S1.digest(), "via": "driver-envelope", "action": "accept", "key_id": "orch",
             "envelope": d, "file": "x"})
    assert ScenarioLog(root).unaccepted([S1]) == [S1]


def test_an_archived_copy_must_be_the_envelope_its_name_says(root, key):
    priv, _ = key
    prov = _sign(root, {}, priv)                                   # the envelope the record cites: accepts nothing
    later = _sign(root, {"scenarios": {"accepted": [S1.digest()]}}, priv)
    (archive_dir(root) / f"{prov['envelope']}.json").write_text(
        (archive_dir(root) / f"{later['envelope']}.json").read_text())     # a genuine copy under the wrong name
    _append(root / ".deixon" / "scenarios.jsonl", {"id": "S1", "digest": S1.digest(), **prov})
    assert ScenarioLog(root).unaccepted([S1]) == [S1]


def test_editing_or_deleting_an_archived_envelope_stops_its_records_counting(root, key):
    priv, _ = key
    prov = _sign(root, {"scenarios": {"accepted": [S1.digest()]}}, priv)
    ScenarioLog(root).accept(S1, via="driver-envelope", elicitation=prov)
    f = archive_dir(root) / f"{prov['envelope']}.json"
    env = json.loads(f.read_text())
    env["payload"]["driver"]["id"] = "dev-bot"
    f.write_text(json.dumps(env))
    assert ScenarioLog(root).unaccepted([S1]) == [S1]
    f.unlink()
    assert ScenarioLog(root).unaccepted([S1]) == [S1]


# ---------------------------------------------------------------- answers.yaml, elicitation, decisions


def test_answers_yaml_is_not_read_and_is_listed(root, key):
    p = answers_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('decided_by: {client: dev-bot}\nloop: {Worker: "yes"}\n')
    assert load_answers_file(root) is None
    assert "loop:Worker" not in QuestionAnswers(root).all()
    assert any(u["store"] == "answers.yaml" for u in audit(root))


def test_pinned_judge_question_stays_open_and_hand_back_answers(root, key, monkeypatch):
    for var in ("DEIXON_JUDGE_COMMAND", "DEIXON_READER_COMMAND", "DEIXON_JUDGE_KEY"):
        monkeypatch.delenv(var, raising=False)
    from deixon_engine.elicitations import open_questions
    from deixon_engine.judge import JudgeCall, judge
    from deixon_engine.mcp.server import build_server
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["choose_judge"].fn
    out = asyncio.run(fn(str(root), None))
    assert out["status"] == "unchosen" and "pinned driver mode" in out["reason"]
    assert out["recorded_as_open"] is True
    assert any(q["kind"] == "judge-mode" for q in open_questions(root))
    out = judge(root, JudgeCall(call_id="c", prompt_version="v", prompt="p", schema={}, input={}))
    assert out["provenance"]["backend"] == "hand-back"


def test_nothing_elicits_in_pinned_mode(key):
    from deixon_engine.mcp.server import _elicitation_ready
    ctx = SimpleNamespace(session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                                  can_send_request=True))
    assert "pinned driver mode" in _elicitation_ready(ctx)


def test_elicitation_refusal_names_the_forbidding_protocol():
    from deixon_engine.mcp.server import _elicitation_ready
    ctx = SimpleNamespace(session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                                  can_send_request=False, protocol_version="2026-07-28"))
    reason = _elicitation_ready(ctx)
    assert reason.startswith("protocol 2026-07-28 does not allow the server to send requests"), reason


def test_elicitation_refusal_without_client_support_keeps_legacy_wording():
    from deixon_engine.mcp.server import _elicitation_ready
    ctx = SimpleNamespace(session=SimpleNamespace(client_capabilities=None, can_send_request=False))
    assert _elicitation_ready(ctx).startswith("this client does not support MCP elicitation")


def test_relayed_golden_and_issue_decisions_refuse_without_coverage(root, key, tmp_path):
    with pytest.raises(DriverRefused):
        resolve_golden(root, [("S.tla", "S.cfg", "tla")], "accept")
    bundle = root / ".deixon" / "issues" / "b1"
    bundle.mkdir(parents=True)
    with pytest.raises(DriverRefused):
        resolve_issue_approve(bundle, "approve")
    with pytest.raises(DriverRefused):
        resolve_filing(bundle, "o/r", "t", "", "file")


def test_driver_filing_needs_the_envelope_approval_too(root, key):
    priv, _ = key
    bundle = root / ".deixon" / "issues" / "b1"
    bundle.mkdir(parents=True)
    _sign(root, {"filing": {"b1": {"title": "t"}}}, priv)
    with pytest.raises(DriverRefused, match="does not approve"):
        resolve_filing(bundle, "o/r", "x", "", "driver")
    _sign(root, {"filing": {"b1": {"title": "t"}}, "issues": {"b1": "approve"}}, priv)
    assert resolve_filing(bundle, "o/r", "x", "", "driver")[3] == "file"


def test_golden_store_properties_need_an_envelope_acceptance(root, key):
    priv, _ = key
    store = root / "golden.json"
    store.write_text(json.dumps({"properties": [{"spec": "S.tla", "cfg": "S.cfg", "lang": "tla"}]}))
    with pytest.raises(DriverRefused, match="S.tla:S.cfg"):
        require_golden_backed(root, store)
    _sign(root, {"golden": {"accept": [{"spec": "S.tla", "cfg": "S.cfg"}]}}, priv)
    require_golden_backed(root, store)


# ---------------------------------------------------------------- the file-key mode stays tamper-evidence only


def test_file_key_mode_still_counts_hand_written_records(root, monkeypatch):
    """Documents the limit: without the pinned key, records are not re-checked (bot-teams guide)."""
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    _append(root / ".deixon" / "scenarios.jsonl",
            {"id": "S1", "digest": S1.digest(), "via": "driver-envelope", "action": "accept"})
    assert ScenarioLog(root).unaccepted([S1]) == []
    assert audit(root) == []


def _eliciting_ctx():
    async def boom(*a, **k):
        raise AssertionError("pinned mode must not elicit")
    return SimpleNamespace(session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                                   can_send_request=True, elicit=boom, send_request=boom),
                           request_id="r", elicit=boom)


def test_ask_user_and_begin_run_leave_questions_open_for_the_driver(root, key):
    """An eliciting client is not asked in pinned mode, and begin_run does not tell the agent to pick a goal."""
    import asyncio
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = asyncio.run(tools["ask_user"].fn(str(root), "custom", "How many workers?", ["R1"], ctx=_eliciting_ctx()))
    assert out["status"] == "open" and "pinned driver mode" in out["reason"]
    out = asyncio.run(tools["begin_run"].fn(str(root), fresh=True, ctx=_eliciting_ctx()))
    assert out["status"] == "open" and "do not pick a goal yourself" in out["reason"]
    assert "ask the question yourself" not in out["reason"]
