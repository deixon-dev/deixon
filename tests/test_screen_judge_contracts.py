"""Screening judge contracts: briefs, validation, agreement, hand-back round trips.

Code-side only: these contracts define the calls; no caller is migrated (the
agent still screens through the skills until stage-3 measurement moves a step).
"""

from __future__ import annotations

import json

import pytest

from deixon_engine.judge import (
    JUDGE_ENV,
    KEY_ENV,
    READER_ENV,
    JudgeCall,
    JudgeRefused,
    _calibration_gate,
    _check_schema_shape,
    judge,
)
from deixon_engine.layout import state_path
from deixon_engine.survey.judge_contracts import (
    CONTRACT_PROPOSAL_CONTRACT,
    CONTRACT_PROPOSAL_SCHEMA,
    MARKER_TRIAGE_CONTRACT,
    MARKER_SCHEMA,
    SCREEN_CONTRACT,
    SCREEN_SCHEMA,
    SECOND_READ_CONTRACT,
    SECOND_READ_SCHEMA,
    contract_proposal_agrees,
    contract_proposal_brief,
    contract_proposal_call,
    marker_agrees,
    marker_call,
    marker_triage_brief,
    screen_agrees,
    screen_call,
    screening_brief,
    second_read_agrees,
    second_read_brief,
    second_read_call,
    validate_contract_proposal_output,
    validate_marker_output,
    validate_screen_output,
    validate_second_read_output,
)

PROPOSAL = {"id": "s-7", "why": "two threads append to one list",
            "state": ["shop.cart.items"], "functions": ["shop.cart.Cart.add"],
            "writers": ["shop.cart.Cart.add"], "contexts": ["request"],
            "track": "scored", "kind": "race",
            "rank": 3, "score": 41.5, "signals": ["two-writers"]}
EXCERPTS = {"shop/cart.py": "class Cart:\n    def add(self, item):\n        self.items.append(item)\n"}


def _hermetic_env(monkeypatch):
    monkeypatch.delenv(JUDGE_ENV, raising=False)
    monkeypatch.delenv(READER_ENV, raising=False)
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv("DEIXON_JUDGE_FRESH", raising=False)


def test_contracts_are_shaped_and_unknown_to_the_table():
    for schema in (SCREEN_SCHEMA, SECOND_READ_SCHEMA, MARKER_SCHEMA, CONTRACT_PROPOSAL_SCHEMA):
        _check_schema_shape(schema)
    assert len({SCREEN_CONTRACT, SECOND_READ_CONTRACT, MARKER_TRIAGE_CONTRACT, CONTRACT_PROPOSAL_CONTRACT}) == 4
    for version in (SCREEN_CONTRACT, SECOND_READ_CONTRACT, MARKER_TRIAGE_CONTRACT, CONTRACT_PROPOSAL_CONTRACT):
        skip, flag, _ = _calibration_gate(version, "any-model")
        assert skip is None and flag == "uncalibrated-judgment"


def test_briefs_carry_the_nonce_and_never_the_rank_score_or_signals():
    b = screening_brief(PROPOSAL, EXCERPTS)
    assert b["version"] == SCREEN_CONTRACT and b["nonce"] in b["brief"]
    for leak in ("rank:", "score:", "signals:", "41.5"):
        assert leak not in b["brief"]
    assert "s-7" in b["brief"] and "shop/cart.py" in b["brief"]
    r = second_read_brief(PROPOSAL, {"verdict": "falsified", "reason": "no second writer in cart.py"},
                          EXCERPTS)
    assert r["version"] == SECOND_READ_CONTRACT and "no second writer" in r["brief"]
    m = marker_triage_brief(PROPOSAL, "SETUP-ONLY", "writers run at setup", EXCERPTS)
    assert m["version"] == MARKER_TRIAGE_CONTRACT and "SETUP-ONLY" in m["brief"]
    cp = contract_proposal_brief({"function": "shop.cart.Cart.add", "kind": "docstring-claim", "quote": "Thread-safe."}, EXCERPTS)
    assert cp["version"] == CONTRACT_PROPOSAL_CONTRACT and cp["nonce"] in cp["brief"]
    assert "Thread-safe." in cp["brief"] and "worth proposing" in cp["brief"]


def test_screen_validation_accepts_good_verdicts():
    nonce = "n1"
    got = validate_screen_output({"nonce": nonce, "verdict": "survivor", "reason": "two writers share it",
                                  "plausibility": 3, "consequence": 2, "exposure": 3}, nonce)
    assert got == {"verdict": "survivor", "reason": "two writers share it",
                   "ratings": {"plausibility": 3, "consequence": 2, "exposure": 3}}
    got = validate_screen_output({"nonce": nonce, "verdict": "falsified",
                                  "reason": "only Cart.add writes items (cart.py:9)"}, nonce)
    assert got["ratings"] is None
    got = validate_second_read_output({"nonce": nonce, "verdict": "survivor",
                                       "reason": "a second writer hides in checkout.py",
                                       "plausibility": 2, "consequence": 3, "exposure": 1}, nonce)
    assert got["verdict"] == "survivor"
    got = validate_second_read_output({"nonce": nonce, "verdict": "falsified",
                                       "reason": "only Cart.add writes items (cart.py:9)"}, nonce)
    assert got["verdict"] == "falsified" and got["ratings"] is None


@pytest.mark.parametrize("wording", ["probably single-threaded", "library code handles it",
                                    "assumed safe", "likely fine", "presumably confined"])
def test_screen_validation_refuses_hedged_falsified_reasons(wording):
    with pytest.raises(JudgeRefused, match="unchecked assumption"):
        validate_screen_output({"nonce": "n", "verdict": "falsified", "reason": wording}, "n")


def test_second_read_validation_refuses_malformed_answers():
    with pytest.raises(JudgeRefused):
        validate_second_read_output({"nonce": "n", "verdict": "maybe", "reason": "r"}, "n")
    with pytest.raises(JudgeRefused, match="unchecked assumption"):
        validate_second_read_output({"nonce": "n", "verdict": "falsified", "reason": "probably fine"}, "n")


def test_second_read_survivor_without_ratings_is_refused_like_choose_slices():
    with pytest.raises(JudgeRefused, match="the ratings of second read are"):
        validate_second_read_output({"nonce": "n", "verdict": "survivor",
                                     "reason": "a second writer hides in checkout.py"}, "n")
    with pytest.raises(JudgeRefused, match="the ratings of second read are"):
        validate_second_read_output({"nonce": "n", "verdict": "survivor",
                                     "reason": "a second writer hides in checkout.py",
                                     "plausibility": 2, "consequence": 3}, "n")


@pytest.mark.parametrize("output", [{"nonce": "x", "verdict": "survivor", "reason": "r"},
                                    {"nonce": "n", "verdict": "maybe", "reason": "r"},
                                    {"nonce": "n", "verdict": "survivor", "reason": "  "},
                                    {"nonce": "n", "verdict": "survivor", "reason": "r",
                                     "plausibility": 0, "consequence": 2, "exposure": 2},
                                    {"nonce": "n", "verdict": "survivor", "reason": "r",
                                     "plausibility": 2, "consequence": 2},
                                    {"nonce": "n", "verdict": "survivor", "reason": "r",
                                     "plausibility": True, "consequence": 2, "exposure": 2},
                                    {"nonce": "n", "verdict": "survivor", "reason": "r",
                                     "plausibility": "3", "consequence": 2, "exposure": 2},
                                    "not-a-mapping"])
def test_screen_validation_refuses_malformed_answers(output):
    with pytest.raises(JudgeRefused):
        validate_screen_output(output, "n")


def test_marker_validation_and_agreement():
    good = {"nonce": "n", "marker": "SETUP-ONLY", "holds": True,
            "reason": "both writers run in build() (site.py:4, site.py:9)"}
    assert validate_marker_output(good, "n", "SETUP-ONLY")["holds"] is True
    with pytest.raises(JudgeRefused):
        validate_marker_output({**good, "marker": "OTHER"}, "n", "SETUP-ONLY")
    with pytest.raises(JudgeRefused):
        validate_marker_output({**good, "holds": "yes"}, "n", "SETUP-ONLY")
    with pytest.raises(JudgeRefused, match="unchecked assumption"):
        validate_marker_output({**good, "reason": "probably setup-only"}, "n", "SETUP-ONLY")
    assert marker_agrees(good, {**good, "reason": "different words, same cites"})
    assert not marker_agrees(good, {**good, "holds": False})
    assert not marker_agrees(good, {**good, "nonce": "other"})


def test_screen_agreement_ignores_prose_compares_verdict_and_ratings():
    a = {"nonce": "n", "verdict": "survivor", "reason": "two writers",
         "plausibility": 3, "consequence": 2, "exposure": 1}
    assert screen_agrees(a, {**a, "reason": "totally different words"})
    assert second_read_agrees(a, {**a, "reason": "other words"})
    assert not screen_agrees(a, {**a, "verdict": "falsified"})
    assert not screen_agrees(a, {**a, "plausibility": 2})
    assert not screen_agrees(a, {k: v for k, v in a.items() if k != "plausibility"})
    assert not screen_agrees(a, {**a, "reason": "  "})


def test_hand_back_round_trip_records_and_replays(tmp_path, monkeypatch):
    _hermetic_env(monkeypatch)
    call = screen_call("sc-1", screening_brief(PROPOSAL, EXCERPTS), PROPOSAL, EXCERPTS)
    assert call.prompt_version == SCREEN_CONTRACT and call.compare is screen_agrees
    out = judge(tmp_path, call)
    assert out["status"] == "ok" and out["provenance"]["backend"] == "hand-back"
    again = judge(tmp_path, call)
    assert again["output"] == out["output"]
    recs = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert recs and all(r["prompt_version"] == SCREEN_CONTRACT for r in recs)
    mcall = marker_call("mc-1", marker_triage_brief(PROPOSAL, "SETUP-ONLY", "setup writers", EXCERPTS),
                        PROPOSAL, "SETUP-ONLY", "setup writers", EXCERPTS)
    assert mcall.prompt_version == MARKER_TRIAGE_CONTRACT
    assert judge(tmp_path, mcall)["status"] == "ok"


def test_oversize_input_refuses_without_calling_a_backend(tmp_path, monkeypatch):
    _hermetic_env(monkeypatch)
    big = {"big.py": "x = 1\n" * 20000}
    call = screen_call("sc-big", screening_brief(PROPOSAL, big), PROPOSAL, big)
    with pytest.raises(JudgeRefused, match="over the .*byte bound"):
        judge(tmp_path, call)


def test_call_inputs_carry_no_rank_score_or_signals():
    call = screen_call("sc-1", screening_brief(PROPOSAL, EXCERPTS), PROPOSAL, EXCERPTS)
    blob = json.dumps(call.input)
    for leak in ('"rank"', '"score"', '"signals"', "41.5"):
        assert leak not in blob
    assert isinstance(call, JudgeCall) and call.agree == 1 and call.max_runs == 1
