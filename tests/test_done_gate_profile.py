"""The done gate follows the answers file's profile correction.

A run once stalled because ``nfr_questions`` stores the greenfield proposal
under ``system/default`` while the driver's envelope answered under ``profile: library``. ``confirm_deployment_model``
followed the correction (``file_profile``), but ``refine.nfr.done_reasons`` read ``default`` bare, so every
assumption stayed owed and ``driver_envelope_info`` said nothing. These tests pin:
- the gate counts answers given under the corrected profile, from the answers file and from a pinned envelope;
- a person's elicited answer still wins (no correction, owed stays owed), and another service corrects nothing;
- ``driver_envelope_info`` names the models the deployment answers reach, and says so when they reach none.
"""

import json

from deixon_engine.deploy.answers import answers_path
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.driver.envelope import canonical, envelope_info, envelope_path, validate_payload
from deixon_engine.driver.keys import keygen, sign_bytes
from deixon_engine.refine.nfr import done_reasons

DIMS = DeploymentModel.greenfield().dimensions()
EL = {"action": "accept", "request_id": "t1", "client": "test"}


def _proposal(root):
    st = DeploymentStore(root)
    st.save_proposal(DeploymentModel.greenfield())               # system/default, as nfr_questions stores it
    return st


def _answers(root, profile="library", service="system"):
    p = answers_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    dims = ", ".join(f"{d}: none" for d in DIMS)
    p.write_text('decided_by: {client: t, by: t, at: "2026-11-12"}\n'
                 f"deployment:\n  profile: {profile}\n  service: {service}\n  dimensions: {{{dims}}}\n")
    from deixon_engine.refine.frozen import freeze
    freeze(root)                # the person's file, present when the run began (begin_run records it)


def _pinned_envelope(root, monkeypatch, profile="library", service="system"):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k:{pub}")
    payload = validate_payload({"driver": {"id": "requirements-bot"}, "answers": {"deployment": {
        "profile": profile, "service": service, "dimensions": {d: "none" for d in DIMS}}}})
    p = envelope_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": "k"}))


def test_answers_under_the_corrected_profile_settle_the_default_proposal(tmp_path):
    _proposal(tmp_path)
    assert len(done_reasons(tmp_path)) == len(DIMS)
    _answers(tmp_path, profile="library")
    assert done_reasons(tmp_path) == []


def test_a_pinned_envelope_under_another_profile_settles_it_and_info_says_where(tmp_path, monkeypatch):
    _proposal(tmp_path)
    _pinned_envelope(tmp_path, monkeypatch, profile="library")
    assert done_reasons(tmp_path) == []
    dep = envelope_info(tmp_path)["deployment"]
    assert dep["profile"] == "library" and dep["reaches"] == ["system/default"] and "note" not in dep


def test_control_a_persons_elicited_answer_keeps_the_proposal_its_own(tmp_path):
    st = _proposal(tmp_path)
    st.record_answer("system", "default", "placement", "one box", via="elicitation", elicitation=dict(EL))
    _answers(tmp_path, profile="library")
    owed = done_reasons(tmp_path)
    assert len(owed) == len(DIMS) - 1 and not any("placement" in r for r in owed)


def test_control_answers_for_another_service_correct_nothing(tmp_path):
    _proposal(tmp_path)
    _answers(tmp_path, profile="library", service="other")
    assert len(done_reasons(tmp_path)) == len(DIMS)


def test_control_same_profile_still_works(tmp_path):
    _proposal(tmp_path)
    _answers(tmp_path, profile="default")
    assert done_reasons(tmp_path) == []


def test_info_notes_deployment_answers_that_reach_no_stored_model(tmp_path, monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k:{pub}")
    st = _proposal(tmp_path)
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY")
    st.record_answer("system", "default", "placement", "one box", via="elicitation", elicitation=dict(EL))
    p = envelope_path(tmp_path).parent / "driver.pub"
    p.write_text(json.dumps({"key_id": "k", "public_key": pub}))
    payload = validate_payload({"driver": {"id": "requirements-bot"}, "answers": {"deployment": {
        "profile": "library", "service": "system", "dimensions": {"placement": "none"}}}})
    envelope_path(tmp_path).write_text(json.dumps(
        {"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": "k"}))
    dep = envelope_info(tmp_path)["deployment"]
    assert dep["stored"] == ["system/default"] and dep["reaches"] == []
    assert "no stored model takes them" in dep["note"]


def test_info_without_deployment_answers_has_no_deployment_block(tmp_path, monkeypatch):
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k:{pub}")
    payload = validate_payload({"driver": {"id": "requirements-bot"}, "scenarios": {"accepted": ["abc"]}})
    p = envelope_path(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": "k"}))
    assert "deployment" not in envelope_info(tmp_path)


def test_info_reaches_a_model_stored_under_the_named_profile(tmp_path, monkeypatch):
    _proposal(tmp_path)
    _pinned_envelope(tmp_path, monkeypatch, profile="default")
    dep = envelope_info(tmp_path)["deployment"]
    assert dep["reaches"] == ["system/default"] and "note" not in dep
