"""Bot-team envelope rounds and decision provenance (F19).

(b) ``payload.driver.round`` is signed with the payload. Each round's first read is recorded in
``driver-rounds.jsonl``; an older round, the same round over another payload, a dropped round or another driver
is then refused, while the same envelope re-read (one run reads ``driver.json`` from many call sites) passes.
(a) ``decision_channels`` counts the run's stored decisions by channel, shown by ``workflow_done`` and
``envelope_info``.

Fixtures are constructed: a tmp root, a fresh key, payloads of our own.
"""

import importlib
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

from deixon_engine.driver import DriverRefused
from deixon_engine.driver.channels import decision_channels
from deixon_engine.driver.envelope import (canonical, check_round, consumed_rounds, envelope_info, envelope_path,
                                           load_envelope, rounds_path, validate_payload)
from deixon_engine.driver.keys import keygen, sign_bytes
from deixon_engine.layout import decisions_from, state_path


def _root(tmp_path, name="proj"):
    from deixon_engine.refine.begin import note_stateless
    proj = tmp_path / name
    (proj / "src").mkdir(parents=True)
    note_stateless(str(proj), "round tests run outside a run")
    return proj


def _key(root, monkeypatch, kid="roundkey"):
    """Tamper-evidence mode (key at driver.pub): the round check runs in both modes, and this one archives nothing."""
    priv, pub = keygen()
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    f = envelope_path(root).parent / "driver.pub"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"key_id": kid, "public_key": pub}))
    return priv, kid


def _sign(root, payload, priv, kid):
    payload = validate_payload(payload)
    p = envelope_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)),
                             "key_id": kid}))
    return payload


def _round(n, free="yes", driver="req-bot"):
    return {"driver": {"id": driver, "round": n}, "free": {"q-one": free}}


# ---------------------------------------------------------------- (b) rounds


def test_older_round_is_refused(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(2), priv, kid)
    assert load_envelope(root)["payload"]["driver"]["round"] == 2
    _sign(root, _round(1), priv, kid)                       # a correctly signed, older envelope: a replay
    with pytest.raises(DriverRefused, match="older than round 2"):
        load_envelope(root)


def test_same_round_with_another_payload_is_refused(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(2, free="yes"), priv, kid)
    load_envelope(root)
    _sign(root, _round(2, free="no"), priv, kid)            # two signed payloads claiming round 2
    with pytest.raises(DriverRefused, match="round 2 was already read here with another payload"):
        load_envelope(root)


def test_the_same_envelope_re_read_is_accepted_and_recorded_once(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    payload = _sign(root, _round(3), priv, kid)
    for _ in range(12):                                     # more reads than load_envelope has call sites
        assert load_envelope(root)["payload"] == payload
    rows = consumed_rounds(root)
    assert [(r["round"], r["driver"]) for r in rows] == [(3, "req-bot")]


def test_a_newer_round_is_accepted_and_recorded(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(1), priv, kid)
    load_envelope(root)
    _sign(root, _round(4, free="no"), priv, kid)            # gaps are allowed: newer is what counts
    load_envelope(root)
    load_envelope(root)
    assert [r["round"] for r in consumed_rounds(root)] == [1, 4]


def test_no_round_is_accepted_while_none_is_recorded(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, {"driver": {"id": "req-bot"}, "free": {"q-one": "yes"}}, priv, kid)
    assert load_envelope(root) is not None
    assert load_envelope(root) is not None
    assert not rounds_path(root).exists()                   # nothing to bind against, nothing written


def test_no_round_after_a_round_is_recorded_is_refused(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(1), priv, kid)
    load_envelope(root)
    _sign(root, {"driver": {"id": "req-bot"}, "free": {"q-one": "no"}}, priv, kid)   # dropping the round
    with pytest.raises(DriverRefused, match="no payload.driver.round"):
        load_envelope(root)


def test_another_driver_is_refused_while_the_first_ones_rounds_stand(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(1), priv, kid)
    load_envelope(root)
    _sign(root, _round(9, driver="other-bot"), priv, kid)
    with pytest.raises(DriverRefused, match="from driver 'other-bot'"):
        load_envelope(root)


def test_a_malformed_rounds_file_is_refused(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(1), priv, kid)
    rounds_path(root).write_text("not json\n")
    with pytest.raises(DriverRefused, match="line 1 is not a"):
        load_envelope(root)


def test_check_round_and_consumed_rounds_refuse_directly(tmp_path):
    root = _root(tmp_path)
    check_round(root, validate_payload(_round(3)))
    check_round(root, validate_payload(_round(3)))            # the same payload: a re-read
    for payload, says in ((_round(2), "older than round 3"), (_round(3, free="no"), "another payload"),
                          ({"driver": {"id": "req-bot"}}, "no payload.driver.round"),
                          (_round(4, driver="x-bot"), "from driver 'x-bot'")):
        with pytest.raises(DriverRefused, match=says):
            check_round(root, validate_payload(payload))
    rounds_path(root).write_text('{"round": "3", "digest": "d", "driver": "req-bot"}\n')
    with pytest.raises(DriverRefused, match="line 1"):
        consumed_rounds(root)


@pytest.mark.parametrize("bad", ["2", 0, -1, 1.5, True, None])
def test_a_round_that_is_not_a_positive_integer_is_refused(bad):
    with pytest.raises(DriverRefused, match="driver.round must be an integer"):
        validate_payload({"driver": {"id": "req-bot", "round": bad}})


def test_a_positive_integer_round_validates():
    assert validate_payload({"driver": {"id": "req-bot", "round": 7}})["driver"]["round"] == 7


def test_the_round_is_bound_by_the_signature(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(1), priv, kid)
    env = json.loads(envelope_path(root).read_text())
    env["payload"]["driver"]["round"] = 5                   # raising the round by hand breaks the signature
    envelope_path(root).write_text(json.dumps(env))
    with pytest.raises(DriverRefused, match="signature does not verify"):
        load_envelope(root)
    assert not rounds_path(root).exists()


def test_a_review_checks_the_bases_rounds_without_recording(tmp_path, monkeypatch):
    base, head = _root(tmp_path, "base"), _root(tmp_path, "head")
    priv, kid = _key(base, monkeypatch)
    _sign(base, _round(2), priv, kid)
    with decisions_from(head, base):
        assert load_envelope(head)["payload"]["driver"]["round"] == 2
    assert not rounds_path(base).exists()                   # a review never writes into the base
    load_envelope(base)                                     # the base's own run records round 2
    _sign(base, _round(1), priv, kid)
    with decisions_from(head, base), pytest.raises(DriverRefused, match="older than round 2"):
        load_envelope(head)


def test_envelope_info_shows_the_round_and_a_refused_replay(tmp_path, monkeypatch):
    root = _root(tmp_path)
    priv, kid = _key(root, monkeypatch)
    _sign(root, _round(2), priv, kid)
    assert envelope_info(root)["round"] == 2
    _sign(root, _round(1), priv, kid)
    info = envelope_info(root)
    assert info["valid"] is False and "older than round 2" in info["error"]


# ---------------------------------------------------------------- (a) decision channels


def _answered(root, qid, via, at):
    p = state_path(root, "questions.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"event": "answered", "id": qid, "answer": "yes", "via": via,
                            "elicitation": {"action": "accept", "via": via, "at": at}, "at": at}) + "\n")


def test_decisions_are_counted_by_channel_since_the_run_start(tmp_path):
    root = _root(tmp_path)
    _answered(root, "q-old", "elicitation", 50.0)          # before the run: not this run's decision
    _answered(root, "q-a", "elicitation", 150.0)
    _answered(root, "q-b", "driver-envelope", 160.0)
    sp = state_path(root, "scenarios.jsonl")
    sp.write_text(json.dumps({"id": "s-1", "digest": "d1", "via": "answers-file", "at": 170.0}) + "\n")
    out = decision_channels(root, since=100.0)
    assert out["by_channel"] == {"answers-file": 1, "driver-envelope": 1, "elicitation": 1}
    assert out["by_store"] == {"questions.jsonl": {"driver-envelope": 1, "elicitation": 1},
                               "scenarios.jsonl": {"answers-file": 1}}
    assert out["total"] == 3
    assert decision_channels(root, since=0.0)["by_channel"]["elicitation"] == 2


def test_decision_channels_read_the_run_start_from_the_entry(tmp_path):
    from deixon_engine.refine.begin import record_entry
    root = _root(tmp_path)
    _answered(root, "q-old", "elicitation", 1.0)
    rec = record_entry(root, "build it", "E1", "workflow")
    _answered(root, "q-new", "driver-envelope", rec["at"] + 1)
    out = decision_channels(root)
    assert out["since"] == rec["at"] and out["by_channel"] == {"driver-envelope": 1}


def test_deployment_and_answers_json_decisions_are_counted(tmp_path):
    root = _root(tmp_path)
    m = state_path(root, "deployment") / "svc" / "prod.json"
    m.parent.mkdir(parents=True)
    m.write_text(json.dumps({"values": {"replicas": {"status": "answered", "value": "2",
                                                     "elicitation": {"via": "driver-envelope", "at": 10.0}}},
                             "confirmation": {"via": "driver-envelope", "at": 11.0, "shown": "x"}}))
    state_path(root, "answers.json").write_text(json.dumps(
        {"questions": {"loop:W": {"answer": "yes", "at": 12.0, "elicitation": {"via": "elicitation", "at": 12.0}}}}))
    out = decision_channels(root, since=5.0)
    assert out["by_store"] == {"answers.json": {"elicitation": 1}, "deployment": {"driver-envelope": 2}}


def test_decision_channels_never_raise_on_a_bad_store(tmp_path):
    root = _root(tmp_path)
    state_path(root, "questions.jsonl").write_text("{not json\n")
    state_path(root, "answers.json").write_text("[")
    assert decision_channels(root, since=0.0)["total"] == 0


def test_envelope_info_and_workflow_done_show_the_counts(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import clear_stateless, record_entry
    from deixon_engine.workflow.resolution import workflow_done
    root = _root(tmp_path)
    clear_stateless(root)
    rec = record_entry(root, "check in a change", "E3", "review-diff")
    _answered(root, "q-a", "driver-envelope", rec["at"] + 1)
    monkeypatch.delenv("DEIXON_DRIVER_PUBKEY", raising=False)
    assert envelope_info(root)["decisions"]["by_channel"] == {"driver-envelope": 1}
    assert workflow_done(root)["decisions"]["by_channel"] == {"driver-envelope": 1}


# ---------------------------------------------------------------- mutation replay


def _probe_older(mod, tmp, mp):
    root = _root(tmp)
    priv, kid = _key(root, mp)
    _sign(root, _round(2), priv, kid)
    mod.load_envelope(root)
    _sign(root, _round(1), priv, kid)
    with pytest.raises(DriverRefused):
        mod.load_envelope(root)


def _probe_fork(mod, tmp, mp):
    root = _root(tmp)
    priv, kid = _key(root, mp)
    _sign(root, _round(2, free="yes"), priv, kid)
    mod.load_envelope(root)
    _sign(root, _round(2, free="no"), priv, kid)
    with pytest.raises(DriverRefused):
        mod.load_envelope(root)


def _probe_reread(mod, tmp, mp):
    root = _root(tmp)
    priv, kid = _key(root, mp)
    _sign(root, _round(2), priv, kid)
    for _ in range(3):
        try:
            mod.load_envelope(root)
        except DriverRefused as exc:
            raise AssertionError(f"a re-read of the same round was refused: {exc}")


def _probe_dropped(mod, tmp, mp):
    root = _root(tmp)
    priv, kid = _key(root, mp)
    _sign(root, _round(1), priv, kid)
    mod.load_envelope(root)
    _sign(root, {"driver": {"id": "req-bot"}}, priv, kid)
    with pytest.raises(DriverRefused):
        mod.load_envelope(root)


MUTATIONS = {
    "check-not-called": {
        "old": "    check_round(root, payload)\n",
        "new": "    pass   # mutation: the round is never checked\n",
        "probe": _probe_older,
    },
    "older-round-allowed": {
        "old": "        if rnd < top:\n",
        "new": "        if False:   # mutation: an older round passes\n",
        "probe": _probe_older,
    },
    "fork-allowed": {
        "old": '            if same[0]["digest"] != digest:\n',
        "new": "            if False:   # mutation: a second payload for one round passes\n",
        "probe": _probe_fork,
    },
    "re-read-refused": {
        "old": "        same = [r for r in rows if r[\"round\"] == rnd]\n",
        "new": "        same = []\n        if any(r[\"round\"] == rnd for r in rows):   # mutation: as designed literally\n"
               "            raise DriverRefused(\"not newer\")\n",
        "probe": _probe_reread,
    },
    "dropped-round-allowed": {
        "old": "        if rnd is None:\n            raise DriverRefused(\"the envelope has no payload.driver.round",
        "new": "        if rnd is None:\n            return\n            raise DriverRefused(\"the envelope has no payload.driver.round",
        "probe": _probe_dropped,
    },
}

_SERIAL = itertools.count()


def _mutant(old, new, workspace: Path):
    real = Path(importlib.import_module("deixon_engine.driver.envelope").__file__)
    source = real.read_text(encoding="utf-8")
    assert source.count(old) == 1, f"the row patches envelope.py {source.count(old)} times, not once"
    unique = f"deixon_engine.driver._mutant_envelope_{next(_SERIAL)}"
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(old, new, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    spec.loader.exec_module(module)
    return module


def test_every_mutation_row_bites(tmp_path, monkeypatch):
    assert set(MUTATIONS) == {"check-not-called", "older-round-allowed", "fork-allowed", "re-read-refused",
                              "dropped-round-allowed"}
    for name, row in sorted(MUTATIONS.items()):
        healthy = importlib.import_module("deixon_engine.driver.envelope")
        row["probe"](healthy, tmp_path / name / "healthy", monkeypatch)
        mutant = _mutant(row["old"], row["new"], tmp_path / name / "mod")
        try:
            with pytest.raises((AssertionError, pytest.fail.Exception)):
                row["probe"](mutant, tmp_path / name / "mutant", monkeypatch)
        finally:
            sys.modules.pop(mutant.__name__, None)
