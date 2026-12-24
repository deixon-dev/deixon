"""Bot teams: the driver bot's signed envelope answers what the person would answer.

A dev bot can write any file the driver writes, so driver inputs arrive in a
signed envelope (``driver.json``) the engine verifies against a configured
public key — never as tool parameters from the agent. These tests pin: key
round-trips, envelope verification and refusal (bad signature, key mismatch,
no key, malformed sections), the union with the answers file (per-key
provenance, conflicts refuse), the record paths (deployment, typed,
evidence, scenarios, refine questions), the decision resolvers (golden,
issue review, filing), and the driver CLI.
"""

import asyncio
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from answers_helper import person_froze  # the person's file, frozen when placed

from deixon_engine.deploy.answers import QuestionAnswers, answers_path, unlisted_default
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import ApprovalRefused, DeploymentStore, apply_answers_file, file_profile
from deixon_engine.driver import DriverRefused
from deixon_engine.driver.decisions import resolve_filing, resolve_golden, resolve_issue_approve
from deixon_engine.driver.envelope import (canonical, driver_provenance, envelope_info, envelope_path,
                                              load_envelope, union_answers, union_subjects, validate_payload)
from deixon_engine.driver.keys import keygen, sign_bytes, verify_bytes, write_keypair
from deixon_engine.errors import Refusal
from deixon_engine.refine.questions import QuestionLog, question_id
from deixon_engine.refine.scenarios import Scenario, ScenarioLog
from deixon_engine.mcp.server import build_server


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _root(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    note_stateless(str(proj), "driver tests run outside a run")
    return proj


def _keys(monkeypatch, kid="testkey", root=None):
    """A driver key. Pinned in the environment (pinned driver mode) by default; with ``root``, at
    ``.deixon/driver.pub`` instead (tamper-evidence mode: the store-level and union behaviour)."""
    priv, pub = keygen()
    if root is None:
        monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"{kid}:{pub}")
    else:
        monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
        f = envelope_path(root).parent / "driver.pub"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"key_id": kid, "public_key": pub}))
    return priv, pub, kid


def _write_envelope(root, payload, priv, kid):
    payload = validate_payload(payload)
    env = {"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": kid}
    p = envelope_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(env))
    return p


def _answers(root, text):
    p = answers_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    person_froze(root)
    return p


ANSWERS = 'decided_by: {client: client-d, by: maintainer}\nloop: {Worker: "yes"}\n'


# ---------------------------------------------------------------- keys


def test_keygen_sign_verify_roundtrip_and_tamper_fails():
    priv, pub = keygen()
    assert len(priv) == 64 and len(pub) == 64 and priv != pub
    sig = sign_bytes(priv, b"payload-bytes")
    assert verify_bytes(pub, b"payload-bytes", sig)
    assert not verify_bytes(pub, b"payload-bytes!", sig)
    assert not verify_bytes(keygen()[1], b"payload-bytes", sig)
    assert not verify_bytes(pub, b"payload-bytes", "00" * 64)
    assert not verify_bytes("zz", b"payload-bytes", sig)
    with pytest.raises(ValueError):
        sign_bytes("zz", b"payload-bytes")


def test_write_keypair_locks_down_the_private_key(tmp_path):
    out = write_keypair(tmp_path / "keys", "driver-1")
    key_file = Path(out["private"])
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert json.loads(key_file.read_text())["key_id"] == "driver-1"
    assert json.loads(Path(out["public"]).read_text())["key_id"] == "driver-1"


# ---------------------------------------------------------------- envelope loading


def test_no_envelope_means_no_driver(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _keys(monkeypatch, root=root)
    assert load_envelope(root) is None
    assert driver_provenance(root) is None
    assert envelope_info(root) == {"present": False, "pinned": False, "unbacked": [],
                                   "decisions": {"since": None, "by_channel": {}, "by_store": {}, "total": 0}}


def test_valid_envelope_verifies_and_reports_coverage(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"},
                           "answers": {"loop": {"Worker": "yes"}},
                           "free": {"Q-1": "two threads"}}, priv, kid)
    env = load_envelope(root)
    assert env["payload"]["driver"] == {"id": "req-bot"}
    assert env["key_id"] == kid
    info = envelope_info(root)
    assert info["present"] and info["valid"] and info["key_id"] == kid
    assert info["covers"] == {"answers": 1, "free": 1}
    prov = driver_provenance(root)
    assert prov["via"] == "driver-envelope" and prov["client"] == "driver:req-bot"
    assert prov["key_id"] == kid and prov["at"] > 0


def test_key_order_in_the_file_does_not_break_the_signature(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    p = _write_envelope(root, {"driver": {"id": "req-bot"}, "free": {"b": "2", "a": "1"}}, priv, kid)
    env = json.loads(p.read_text())
    env["payload"] = {"free": {"a": "1", "b": "2"}, "driver": {"id": "req-bot"}}
    p.write_text(json.dumps(env))
    assert load_envelope(root)["payload"]["driver"] == {"id": "req-bot"}


def test_tampered_envelope_refuses_and_info_says_so(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    p = _write_envelope(root, {"driver": {"id": "req-bot"}, "free": {"Q-1": "no"}}, priv, kid)
    env = json.loads(p.read_text())
    env["payload"]["free"]["Q-1"] = "yes"
    p.write_text(json.dumps(env))
    with pytest.raises(DriverRefused, match="does not verify"):
        load_envelope(root)
    info = envelope_info(root)
    assert info["present"] and not info["valid"] and "does not verify" in info["error"]


def test_wrong_key_and_missing_key_refuse(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"}}, priv, kid)
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"other:{keygen()[1]}")
    with pytest.raises(DriverRefused, match="does not match"):
        load_envelope(root)
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY")
    with pytest.raises(DriverRefused, match="no public key is configured"):
        load_envelope(root)


def test_load_pubkey_refuses_bad_configurations(tmp_path, monkeypatch):
    from deixon_engine.driver.envelope import load_pubkey
    root = _root(tmp_path)
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", "tooshort")
    with pytest.raises(DriverRefused, match="64 hex chars"):
        load_pubkey(root)
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY")
    assert load_pubkey(root) is None
    pubf = envelope_path(root).parent / "driver.pub"
    pubf.parent.mkdir(parents=True, exist_ok=True)
    pubf.write_text("{nope")
    with pytest.raises(DriverRefused, match="must be"):
        load_pubkey(root)
    pubf.write_text(json.dumps({"key_id": "k", "public_key": "short"}))
    with pytest.raises(DriverRefused, match="64 hex chars"):
        load_pubkey(root)


def test_pubkey_file_configures_the_key(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    priv, pub = keygen()
    root = _root(tmp_path)
    pubf = envelope_path(root).parent / "driver.pub"
    pubf.parent.mkdir(parents=True, exist_ok=True)
    pubf.write_text(json.dumps({"key_id": "filekey", "public_key": pub}))
    _write_envelope(root, {"driver": {"id": "req-bot"}}, priv, "filekey")
    assert load_envelope(root)["key_id"] == "filekey"


def test_malformed_envelopes_refuse(tmp_path, monkeypatch):
    _keys(monkeypatch)
    root = _root(tmp_path)
    p = envelope_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{nope")
    with pytest.raises(DriverRefused, match="must be"):
        load_envelope(root)
    p.write_text(json.dumps({"payload": {}, "signature": "00", "key_id": "x"}))
    with pytest.raises(DriverRefused):
        load_envelope(root)


@pytest.mark.parametrize("payload", [
    {"driver": {"id": "d"}, "nope": {}},
    {"driver": {}},
    {"driver": {"id": "d"}, "answers": {"nope": {}}},
    {"driver": {"id": "d"}, "answers": {"sharing": ["yes"]}},
    {"driver": {"id": "d"}, "answers": {"deployment": {"bogus": 1}}},
    {"driver": {"id": "d"}, "answers": {"deployment": {"dimensions": ["x"]}}},
    {"driver": {"id": "d"}, "free": {"Q-1": 5}},
    {"driver": {"id": "d"}, "scenarios": {"accepted": "Q-1"}},
    {"driver": {"id": "d"}, "golden": {"accept": [{"spec": "S"}]}},
    {"driver": {"id": "d"}, "issues": {"b1": "reject"}},
    {"driver": {"id": "d"}, "filing": {"b1": {"repo": "o/r"}}},
    ["not", "an", "object"],
])
def test_malformed_payloads_refuse(payload):
    with pytest.raises(DriverRefused):
        validate_payload(payload)


# ---------------------------------------------------------------- union with the answers file


def test_union_merges_subjects_with_per_key_provenance(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"},
                           "answers": {"loop": {"Worker": "yes"}, "usage": {"Counter": "both"}}}, priv, kid)
    merged, sources = union_subjects(root, None)
    assert merged == {"loop:Worker": True, "usage:Counter": "both"}
    assert sources["loop:Worker"]["client"] == "driver:req-bot"
    merged, sources = union_answers(root, None)
    assert merged["loop"] == {"Worker": "yes"}
    assert sources["loop:Worker"]["via"] == "driver-envelope"


def test_union_without_envelope_passes_the_file_through(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _keys(monkeypatch, root=root)
    _answers(root, ANSWERS)
    from deixon_engine.deploy.answers import load_answers_file
    af = load_answers_file(root)
    merged, sources = union_subjects(root, af)
    assert merged == {"loop:Worker": True} and sources == {}
    merged, sources = union_answers(root, af)
    assert sources == {} and merged["loop"] == {"Worker": "yes"}


def test_same_subject_answered_differently_refuses(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "req-bot"}, "answers": {"loop": {"Worker": "yes"}}}, priv, kid)
    _answers(root, ANSWERS.replace('"yes"', '"no"'))
    from deixon_engine.deploy.answers import load_answers_file
    af = load_answers_file(root)
    with pytest.raises(DriverRefused, match="disagree on loop:Worker"):
        union_subjects(root, af)
    with pytest.raises(DriverRefused, match="disagree on loop:Worker"):
        union_answers(root, af)


def test_ties_cite_the_driver_and_garbage_values_refuse(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"}, "answers": {"loop": {"Worker": "yes"}}}, priv, kid)
    _answers(root, ANSWERS)
    from deixon_engine.deploy.answers import load_answers_file
    _, sources = union_subjects(root, load_answers_file(root))
    assert sources["loop:Worker"]["client"] == "driver:req-bot"
    _write_envelope(root, {"driver": {"id": "req-bot"}, "answers": {"loop": {"Worker": "maybe"}}}, priv, kid)
    with pytest.raises(DriverRefused, match="loop:Worker"):
        union_subjects(root, None)


def test_deployment_union_names_profile_dims_and_confirm(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"},
                           "answers": {"deployment": {"profile": "default", "dimensions": {"threads": "8"},
                                                     "confirm": True}}}, priv, kid)
    merged, sources = union_answers(root, None)
    assert merged["deployment"]["dimensions"] == {"threads": "8"}
    assert sources["profile"]["via"] == "driver-envelope"
    assert sources["dimension:threads"]["client"] == "driver:req-bot"
    assert sources["confirm"]["key_id"] == kid


def test_deployment_conflicts_refuse(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    file = ('decided_by: {client: client-d}\n'
            'deployment: {profile: default, dimensions: {threads: "8"}}\n')
    _answers(root, file)
    from deixon_engine.deploy.answers import load_answers_file
    _write_envelope(root, {"driver": {"id": "d"},
                           "answers": {"deployment": {"profile": "other"}}}, priv, kid)
    with pytest.raises(DriverRefused, match="different deployment profiles"):
        union_answers(root, load_answers_file(root))
    _write_envelope(root, {"driver": {"id": "d"},
                           "answers": {"deployment": {"profile": "default",
                                                      "dimensions": {"threads": "1"}}}}, priv, kid)
    with pytest.raises(DriverRefused, match="deployment dimension threads"):
        union_answers(root, load_answers_file(root))


def test_evidence_and_sharing_union_and_conflicts(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "d"},
                           "answers": {"evidence": {"modes": ["static"]}, "sharing": {"C": "yes"}}}, priv, kid)
    _, sources = union_answers(root, None)
    assert sources["evidence"]["via"] == "driver-envelope"
    assert sources["sharing:C"]["client"] == "driver:d"
    _answers(root, 'decided_by: {client: c}\nevidence: {modes: [static]}\nsharing: {C: "no"}\n')
    from deixon_engine.deploy.answers import load_answers_file
    with pytest.raises(DriverRefused, match="sharing for C"):
        union_answers(root, load_answers_file(root))
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"sharing": {"C": "maybe"}}}, priv, kid)
    with pytest.raises(DriverRefused, match="sharing.C must be yes, no or unknown"):
        union_answers(root, None)
    _answers(root, 'decided_by: {client: c}\nevidence: {modes: [static]}\n')
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"evidence": {"modes": ["run"]}}}, priv, kid)
    with pytest.raises(DriverRefused, match="evidence policy"):
        union_answers(root, load_answers_file(root))


def test_bad_envelope_refuses_everything_that_consults_it(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    p = _write_envelope(root, {"driver": {"id": "d"}, "answers": {"loop": {"W": "yes"}}}, priv, kid)
    env = json.loads(p.read_text())
    env["signature"] = "00" * 64
    p.write_text(json.dumps(env))
    with pytest.raises(DriverRefused):
        union_subjects(root, None)
    with pytest.raises(DriverRefused):
        QuestionAnswers(root).all()


# ---------------------------------------------------------------- typed answers and deployment stores


def test_typed_answers_cite_the_driver_and_elicited_wins(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "req-bot"}, "answers": {"loop": {"Worker": "yes"}}}, priv, kid)
    qa = QuestionAnswers(root)
    rec = qa.all()["loop:Worker"]
    assert rec["answer"] is True and rec["elicitation"]["client"] == "driver:req-bot"
    qa.record("loop:Worker", "q", False, "", via="elicitation",
              elicitation={"action": "accept", "request_id": "r1"})
    assert qa.all()["loop:Worker"]["answer"] is False


def test_deployment_record_confirm_and_profile_through_the_driver(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "req-bot"},
                           "answers": {"deployment": {"profile": "default",
                                                      "dimensions": {"threads": "8 threads"}}}}, priv, kid)
    m = apply_answers_file(DeploymentModel("svc", "default"), root)
    assert m.values["threads"].value == "8 threads"
    assert m.values["threads"].source == "answered by driver:req-bot (driver.json)"
    assert "answered by driver:req-bot" in m.label()
    fix = file_profile(root, "svc", "library")
    assert fix["profile"] == "default" and fix["client"] == "driver:req-bot"
    assert fix["label"].endswith("(driver.json)")
    store = DeploymentStore(root)
    prov = driver_provenance(root)
    store.record_answer("svc", "library", "library_usage", "one app", via="driver-envelope",
                        elicitation=prov)
    with pytest.raises(ApprovalRefused):
        store.record_answer("svc", "library", "library_usage", "x", via="agent-says",
                            elicitation={"action": "accept"})
    with pytest.raises(ApprovalRefused):
        store.confirm("svc", "library", shown="x", via="driver-envelope", elicitation={"action": "accept"})


def test_malformed_answers_file_does_not_silence_envelope_deployment(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    p = answers_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("[unclosed")
    _write_envelope(root, {"driver": {"id": "req-bot"},
                           "answers": {"deployment": {"profile": "default",
                                                      "dimensions": {"threads": "8 threads"}}}}, priv, kid)
    m = apply_answers_file(DeploymentModel("svc", "default"), root)
    assert m.values["threads"].value == "8 threads"
    assert m.values["threads"].source == "answered by driver:req-bot (driver.json)"
    fix = file_profile(root, "svc", "library")
    assert fix["profile"] == "default" and fix["client"] == "driver:req-bot"


def test_evidence_policy_chosen_headless_through_the_driver(tmp_path, monkeypatch):
    from deixon_engine.mcp.server import headless_answer
    from deixon_engine.survey.policy import load_policy
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"evidence": {"modes": ["static"]}}},
                    priv, kid)
    out = headless_answer("choose_evidence_policy", {"root": str(root)}, elicitable=False)
    assert out["status"] == "chosen" and out["answered_by"] == "driver:d"
    decided = load_policy(root).evidence.decided_by
    assert decided["client"] == "driver:d" and decided["via"] == "driver-envelope"
    assert decided["key_id"] == kid and decided["request_id"].startswith("driver-envelope:")


def test_judge_union_sources_and_conflicts(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"judge": {"enabled": True}}}, priv, kid)
    _, sources = union_answers(root, None)
    assert sources["judge"]["via"] == "driver-envelope"
    assert sources["judge"]["client"] == "driver:d"
    _answers(root, 'decided_by: {client: c}\njudge: {enabled: "yes"}\n')   # quoted yes == true
    from deixon_engine.deploy.answers import load_answers_file
    merged, _ = union_answers(root, load_answers_file(root))               # no conflict
    assert merged["judge"]["enabled"] is True                              # the envelope wins the merge
    _answers(root, 'decided_by: {client: c}\njudge: {enabled: no}\n')
    with pytest.raises(DriverRefused, match="judge choice"):
        union_answers(root, load_answers_file(root))


def test_judge_chosen_headless_through_the_driver(tmp_path, monkeypatch):
    from deixon_engine.mcp.server import headless_answer
    from deixon_engine.survey.policy import load_policy
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "d"},
                           "answers": {"judge": {"enabled": True, "backends": ["api"]}}}, priv, kid)
    out = headless_answer("choose_judge", {"root": str(root)}, elicitable=False)
    assert out["status"] == "chosen" and out["answered_by"] == "driver:d"
    j = load_policy(root).judge
    assert j.chosen and j.enabled and j.backends == ("api",)
    decided = j.decided_by
    assert decided["client"] == "driver:d" and decided["via"] == "driver-envelope"
    assert decided["key_id"] == kid and decided["request_id"].startswith("driver-envelope:")


def test_unlisted_default_through_the_driver(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"options": {"_unlisted": "default"}}},
                    priv, kid)
    un = unlisted_default(root)
    assert un["answer"] == "default" and un["elicitation"]["client"] == "driver:d"
    _write_envelope(root, {"driver": {"id": "d"}, "answers": {"options": {"_unlisted": "nope"}}}, priv, kid)
    with pytest.raises(DriverRefused, match="_unlisted"):
        unlisted_default(root)


# ---------------------------------------------------------------- refine questions and scenarios


def test_refine_answers_record_through_the_driver_only(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "d"}}, priv, kid)
    log = QuestionLog(root)
    q = log.ask("custom", "How many workers?", ["R1"])
    with pytest.raises(Refusal):
        log.record_answer(q.id, "three", via="agent-says", elicitation={"action": "accept"})
    q = log.record_answer(q.id, "three", via="driver-envelope", elicitation=driver_provenance(root))
    assert q.status == "answered" and q.answer == "three" and log.open() == []


def test_scenario_acceptance_through_the_driver(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    _write_envelope(root, {"driver": {"id": "d"}}, priv, kid)
    log = ScenarioLog(root)
    s = Scenario(id="S1", action="Bump", requirement_ids=["R1"], given={"count": "0"}, when=["bump"],
                 then={"count": "1"})
    with pytest.raises(Refusal, match="names its file and key"):
        log.accept(s, via="driver-envelope", elicitation={"action": "accept", "file": "x"})
    rec = log.accept(s, via="driver-envelope", elicitation=driver_provenance(root))
    assert rec["digest"] == s.digest() and rec["key_id"] == kid
    assert log.unaccepted([s]) == []


def test_ask_user_answers_from_the_free_section(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    qid = question_id("custom", "How many workers?")
    _write_envelope(root, {"driver": {"id": "d"}, "free": {qid: "three, fixed"}}, priv, kid)
    out = asyncio.run(_tool("ask_user")(str(root), "custom", "How many workers?", ["R1"], ctx=None))
    assert out == {"id": qid, "status": "answered", "answer": "three, fixed", "via": "driver-envelope"}
    assert QuestionLog(root).open() == []


def test_ask_user_matches_choices_and_flags_follow_ups(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    qid = question_id("custom", "Pick one?")
    _write_envelope(root, {"driver": {"id": "d"}, "free": {qid: "2"}}, priv, kid)
    out = asyncio.run(_tool("ask_user")(str(root), "custom", "Pick one?", ["R1"],
                                        choices=["one", "two"], ctx=None))
    assert out["answer"] == "two" and "needs_follow_up" not in out
    qid2 = question_id("custom", "Pick another?")
    _write_envelope(root, {"driver": {"id": "d"}, "free": {qid2: "something else"}}, priv, kid)
    out = asyncio.run(_tool("ask_user")(str(root), "custom", "Pick another?", ["R1"],
                                        choices=["one", "two"], ctx=None))
    assert out["answer"] == "something else" and "needs_follow_up" in out


def test_ask_user_refuses_on_a_bad_envelope(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    p = _write_envelope(root, {"driver": {"id": "d"}}, priv, kid)
    env = json.loads(p.read_text())
    env["signature"] = "00" * 64
    p.write_text(json.dumps(env))
    out = asyncio.run(_tool("ask_user")(str(root), "custom", "Q?", ["R1"], ctx=None))
    assert out["refused"] == "DriverRefused"


def test_begin_run_routes_on_the_driver_answer_without_elicitation(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import entry_prompt, has_code
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    question, _, choices, goals = entry_prompt(has_code(root))
    qid = question_id("begin", question)
    _write_envelope(root, {"driver": {"id": "d"}, "free": {qid: choices[0]}}, priv, kid)
    out = asyncio.run(_tool("begin_run")(str(root), ctx=None))
    assert out["status"] == "started" and out["goal"] == goals[0]
    assert QuestionLog(root).open() == []


def test_driver_envelope_info_tool_never_refuses(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _keys(monkeypatch, root=root)
    assert _tool("driver_envelope_info")(str(root)) == {"present": False, "pinned": False, "unbacked": [],
                                                        "decisions": {"since": None, "by_channel": {}, "by_store": {}, "total": 0}}
    assert "driver_envelope_info" in build_server(prerequisite_problems=["x"])._tool_manager._tools


# ---------------------------------------------------------------- scenarios at the tool


def test_accept_scenarios_applies_driver_digests_without_elicitation(tmp_path, monkeypatch):
    import shutil
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.scenarios import export_scenarios
    from mcp.client import Client
    note_stateless(str(tmp_path), "driver tests run outside a run")
    priv, _, kid = _keys(monkeypatch)
    exp = Path(__file__).resolve().parent / "fixtures" / "loans"
    for f in ("Loans.tla", "Loans.cfg"):
        shutil.copy(exp / f, tmp_path)
    by_action = {s.action: s.digest() for s in export_scenarios(exp / "Loans.tla", exp / "Loans.cfg")}
    _write_envelope(tmp_path, {"driver": {"id": "d"},
                               "scenarios": {"accepted": [by_action["Approve"]]}}, priv, kid)

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await c.call_tool("accept_scenarios", {"root": str(tmp_path), "module": "Loans.tla",
                                                          "cfg": "Loans.cfg"})
    out = json.loads(asyncio.run(go()).content[0].text)
    assert out["accepted_via_driver"] == ["S1"] and out["accepted_via_file"] == []
    assert set(out["unaccepted"]) == {"S2", "S3", "S4", "S5"}
    recs = [json.loads(l) for l in (tmp_path / ".deixon" / "scenarios.jsonl").read_text().splitlines()]
    assert [(r["id"], r["via"], r["client"], r["key_id"]) for r in recs] == [("S1", "driver-envelope",
                                                                              "driver:d", kid)]


# ---------------------------------------------------------------- golden and issue decisions


def test_golden_decisions_come_from_the_envelope_or_not_at_all(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=root)
    presented = [("S1.tla", "S1.cfg", "tla"), ("M.als", "Check", "als")]
    assert resolve_golden(root, presented, "accept") == "accept"          # no envelope: relay path
    _write_envelope(root, {"driver": {"id": "d"}, "golden": {"accept": [
        {"spec": "S1.tla", "cfg": "S1.cfg"}, {"spec": "M.als", "cfg": "Check", "lang": "als"}]}},
                    priv, kid)
    with pytest.raises(DriverRefused, match="driver envelope"):
        resolve_golden(root, presented, "accept")
    assert resolve_golden(root, presented, "driver") == "accept"
    with pytest.raises(DriverRefused, match="does not accept"):
        resolve_golden(root, presented + [("S2.tla", "S2.cfg", "tla")], "driver")
    with pytest.raises(DriverRefused, match="empty review"):
        resolve_golden(root, [], "driver")


def test_golden_review_tool_consults_the_envelope_before_the_store(tmp_path, monkeypatch):
    priv, _, kid = _keys(monkeypatch)
    root = _root(tmp_path)
    out = asyncio.run(_tool("golden_review")(str(root), "pkg", "store", ["S1.tla:S1.cfg"], decision="driver"))
    assert out["refused"] == "DriverRefused" and "does not accept" in out["reason"]
    _write_envelope(root, {"driver": {"id": "d"},
                           "golden": {"accept": [{"spec": "S1.tla", "cfg": "S1.cfg"}]}}, priv, kid)
    out = asyncio.run(_tool("golden_review")(str(root), "pkg", "store", ["S1.tla:S1.cfg"], decision="accept"))
    assert out["refused"] == "DriverRefused" and "driver envelope" in out["reason"]


def _bundle(tmp_path):
    from deixon_engine.diagnostics.bundle import collect_bundle
    proj = _root(tmp_path)
    spec = proj / "src" / "C.tla"
    spec.write_text("---- MODULE C ----\n====\n")
    cfg = proj / "src" / "C.cfg"
    cfg.write_text("INIT Init\nNEXT Next\n")
    return Path(collect_bundle(proj, "check_tla", "boom", [str(spec), str(cfg)])["bundle"]), proj


def test_issue_approval_and_filing_come_from_the_envelope(tmp_path, monkeypatch):
    bundle, proj = _bundle(tmp_path)
    priv, _, kid = _keys(monkeypatch, root=proj)
    assert resolve_issue_approve(bundle, "approve") == "approve"          # no envelope: relay path
    _write_envelope(proj, {"driver": {"id": "d"}, "issues": {bundle.name: "approve"},
                            "filing": {bundle.name: {"repo": "o/r", "title": "driver title",
                                                     "body_extra": "driver body"}}}, priv, kid)
    with pytest.raises(DriverRefused, match="driver envelope"):
        resolve_issue_approve(bundle, "approve")
    assert resolve_issue_approve(bundle, "driver") == "approve"
    with pytest.raises(DriverRefused, match="no filing"):
        resolve_filing(bundle.parent / "other", "o/x", "t", "", "driver")
    repo, title, body, decision = resolve_filing(bundle, "o/x", "agent title", "agent body", "driver")
    assert (repo, title, body, decision) == ("o/r", "driver title", "driver body", "file")
    with pytest.raises(DriverRefused, match="driver envelope"):
        resolve_filing(bundle, "o/x", "t", "", "file")


def test_review_tool_applies_the_driver_approval_and_refuses_relays(tmp_path, monkeypatch):
    from deixon_engine.diagnostics.redact import redact_bundle
    priv, _, kid = _keys(monkeypatch)
    bundle, proj = _bundle(tmp_path)
    redact_bundle(bundle)
    _write_envelope(proj, {"driver": {"id": "d"}, "issues": {bundle.name: "approve"}}, priv, kid)
    out = _tool("review_issue_bundle")(str(bundle), decision="approve")
    assert out["refused"] == "DriverRefused"
    out = _tool("review_issue_bundle")(str(bundle), decision="driver")
    assert out["decision"] == "approve"


def test_file_tool_files_with_the_driver_text(tmp_path, monkeypatch):
    from deixon_engine.diagnostics import github as G
    from deixon_engine.diagnostics.bundle import load_manifest
    from deixon_engine.diagnostics.redact import redact_bundle
    from deixon_engine.diagnostics.verify import verify_repro
    priv, _, kid = _keys(monkeypatch)
    monkeypatch.setattr(G, "gh_available", lambda: False)
    bundle, proj = _bundle(tmp_path)
    redact_bundle(bundle)
    red_tla = str(next((bundle / "redacted").glob("*.tla")))
    red_cfg = str(next((bundle / "redacted").glob("*.cfg")))
    verify_repro(bundle, "lint_tla", str(bundle / "raw" / "C.tla"), red_tla,
                 str(bundle / "raw" / "C.cfg"), red_cfg)
    _write_envelope(proj, {"driver": {"id": "d"}, "issues": {bundle.name: "approve"},
                            "filing": {bundle.name: {"title": "driver title", "body_extra": "driver body"}}},
                    priv, kid)
    assert _tool("review_issue_bundle")(str(bundle), decision="driver")["decision"] == "approve"
    assert load_manifest(bundle)["approvals"][-1]["decision"] == "approve"
    out = asyncio.run(_tool("file_issue")(str(bundle), "agent title", "agent body", decision="file"))
    assert out["refused"] == "DriverRefused"
    out = asyncio.run(_tool("file_issue")(str(bundle), "agent title", "agent body", decision="driver"))
    assert out["filed"] is False and out["paste_ready"]["title"] == "driver title"
    assert "driver body" in out["paste_ready"]["body"]


# ---------------------------------------------------------------- driver CLI


def test_driver_cli_keygen_sign_verify_roundtrip(tmp_path):
    from deixon_engine.driver.__main__ import main
    keys = tmp_path / "keys"
    assert main(["keygen", "--out", str(keys), "--key-id", "k1"]) == 0
    payload = {"driver": {"id": "d"}, "free": {"Q-1": "yes"}}
    (tmp_path / "payload.json").write_text(json.dumps(payload))
    assert main(["sign", "--key", str(keys / "driver.key"), "--payload", str(tmp_path / "payload.json"),
                 "--out", str(tmp_path / "driver.json")]) == 0
    assert main(["verify", "--pub", str(keys / "driver.pub"),
                 "--envelope", str(tmp_path / "driver.json")]) == 0
    env = json.loads((tmp_path / "driver.json").read_text())
    env["payload"]["free"]["Q-1"] = "no"
    (tmp_path / "driver.json").write_text(json.dumps(env))
    assert main(["verify", "--pub", str(keys / "driver.pub"),
                 "--envelope", str(tmp_path / "driver.json")]) == 1


# ---------------------------------------------------------------- skill


def test_bot_team_skill_names_only_tools_and_parameters_the_server_has():
    import inspect
    import re
    text = " ".join((Path(__file__).resolve().parent.parent / "src" / "deixon_engine"
                     / "skills" / "bot-team.md").read_text().split())
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    for name, args in re.findall(r"`((?:open_questions|driver_envelope_info|golden_review|"
                                 r"review_issue_bundle|file_issue))\(([^)]*)\)`", text):
        assert name in tools, name
        params = set(inspect.signature(tools[name].fn).parameters)
        assert {a.strip() for a in args.split(",") if a.strip()} <= params, (name, args)
    assert "You MUST NOT decide for the driver" in text
    assert "MUST NOT enter the workspace" in text


# ------------------------------------------------------------------- mutation rows and replay

HERE = Path(__file__).resolve()
ROOT = Path(__file__).resolve().parents[1]


MUTATIONS = {
    "signature-verification-neutered": (
        "driver/keys.py",
        '    except InvalidSignature:\n        return False',
        '    except InvalidSignature:\n        return True  # mutation: a bad signature still verifies',
        "test_keygen_sign_verify_roundtrip_and_tamper_fails",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"signature-verification-neutered"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)

    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
