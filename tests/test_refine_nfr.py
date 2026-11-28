"""Greenfield NFR pass: spec-shaping store, encodings, owed list."""

import pytest

from deixon_engine.deploy.model import QUESTIONS, DeploymentModel
from deixon_engine.deploy.store import ApprovalRefused, DeploymentStore
from deixon_engine.errors import Refusal
from deixon_engine.refine.nfr import (
    append_nfr_bullets,
    deadline_pattern,
    deployment_nfr,
    done_reasons,
    failure_pattern,
    is_deferred,
    parse_flows,
    parse_step_bounds,
    render_nfr,
    scope_note,
    survival_facts,
    topology_facts,
)

ELIC = {"action": "accept", "request_id": "t1", "client": "test"}


def test_greenfield_proposal_starts_all_unknown():
    m = DeploymentModel.greenfield()
    assert m.kind == "greenfield"
    assert set(m.unknown()) == set(m.dimensions())
    for d in ("critical_flows", "step_bounds", "placement", "recovery"):
        assert d in m.dimensions()


def test_greenfield_questions_fit_one_form():
    for d in ("critical_flows", "step_bounds", "placement", "recovery"):
        assert len(f"system (default): {QUESTIONS[d]}") <= 280, d


def test_record_answer_and_confirm_on_greenfield(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    m = st.record_answer("system", "default", "placement", "2 locations; either may partition",
                         via="elicitation", elicitation=dict(ELIC))
    assert "placement" not in m.unknown()
    with pytest.raises(ApprovalRefused):
        st.confirm("system", "default", shown=m.text_for_confirmation(), via="elicitation",
                   elicitation=dict(ELIC))
    for d in m.unknown():
        st.record_answer("system", "default", d, "none", via="elicitation", elicitation=dict(ELIC))
    m = st.load_stored("system", "default")
    assert st.confirm("system", "default", shown=m.text_for_confirmation(), via="elicitation",
                      elicitation=dict(ELIC)).confirmed


def test_greenfield_answers_survive_reproposal(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    st.record_answer("system", "default", "recovery", "cart in memory, may be lost",
                     via="elicitation", elicitation=dict(ELIC))
    st.save_proposal(DeploymentModel.greenfield())
    assert st.load_stored("system", "default").values["recovery"].value == "cart in memory, may be lost"


def test_greenfield_answers_need_the_person_nothing_stored_without_one(tmp_path):
    from deixon_engine.deploy.store import ApprovalRefused
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    with pytest.raises(ApprovalRefused):
        st.record_answer("system", "default", "placement", "2 locations", via="agent", elicitation=None)
    assert st.load_stored("system", "default").unknown() == list(
        DeploymentModel.greenfield().dimensions())


def test_unknown_greenfield_dimension_refused(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    with pytest.raises(Refusal):
        st.record_answer("system", "default", "uptime_slo", "99.9", via="elicitation",
                         elicitation=dict(ELIC))


def test_parse_step_bounds_reads_entries_and_reports_unparsed():
    bounds, unparsed = parse_step_bounds("checkout: 6 steps, then fail; refund: 4 steps, then retry; soon")
    assert [(b.flow, b.steps, b.on_timeout) for b in bounds] == [("checkout", 6, "fail"), ("refund", 4, "retry")]
    assert unparsed == ["soon"]
    assert parse_step_bounds("")[1] == []


def test_parse_flows_orders_and_cleans():
    assert parse_flows("checkout,\n refund. , search") == ["checkout", "refund", "search"]


def test_patterns_name_their_inputs():
    assert "checkout" in deadline_pattern(parse_step_bounds("checkout: 6 steps, then fail")[0][0])
    assert "6" in deadline_pattern(parse_step_bounds("checkout: 6 steps, then fail")[0][0])
    assert "eu-west" in failure_pattern("eu-west partition")
    assert "2 locations" in topology_facts("2 locations")
    assert "cart" in survival_facts("cart may be lost")
    assert "checkout; refund" in scope_note(["checkout", "refund"])


def test_render_nfr_marks_owed_and_unparsed():
    out = render_nfr({"critical_flows": "checkout", "step_bounds": "checkout: 6 steps, then fail; vague",
                      "placement": "", "recovery": "orders on disk"})
    assert "checkout" in out["tla"] and "6" in out["tla"]
    assert "owed" in out["tla"] and "owed" in out["alloy"]
    assert out["unparsed_step_bounds"] == ["vague"]
    assert "disk" in out["alloy"]


def test_nfr_questions_tool_lists_owed_with_impact(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(tmp_path), "nfr tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["nfr_questions"].fn(root=str(tmp_path))
    assert out["service"] == "system" and not out["confirmed"]
    by_dim = {o["dimension"]: o for o in out["owed"]}
    assert set(by_dim) == set(DeploymentModel.greenfield().dimensions())
    assert "nfr:deadlines" in by_dim["step_bounds"]["shapes"]
    assert "deadlines" in out["how"] or "defaults-first" in out["how"]


def test_done_reasons_owed_unknowns_deferred_passes_no_model_passes(tmp_path):
    assert done_reasons(tmp_path) == []
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    assert any("placement" in r for r in done_reasons(tmp_path))
    st.record_answer("system", "default", "placement", "deferred: single box for now",
                     via="elicitation", elicitation=dict(ELIC))
    assert is_deferred("deferred: single box for now")
    assert not any("placement" in r for r in done_reasons(tmp_path))


def test_done_reasons_honours_the_headless_answers_file(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel.greenfield())
    assert len(done_reasons(tmp_path)) == len(DeploymentModel.greenfield().dimensions())
    dims = ", ".join(f"{d}: none" for d in DeploymentModel.greenfield().dimensions())
    (tmp_path / ".deixon" / "answers.yaml").write_text(
        'decided_by: {client: t, by: t, at: "2026-11-08"}\n'
        f"deployment:\n  profile: default\n  service: system\n  dimensions: {{{dims}}}\n")
    from deixon_engine.refine.frozen import freeze
    freeze(tmp_path)                    # the file counts as the one the run began with
    assert done_reasons(tmp_path) == []


def test_done_reasons_ignores_non_greenfield_models(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel("system", "default"))
    assert done_reasons(tmp_path) == []


def test_nfr_questions_refuses_non_greenfield_and_bad_language(tmp_path):
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel("svc", "prod"))
    assert "refused" in tools["nfr_questions"].fn(root=str(tmp_path), service="svc", profile="prod")
    assert "refused" in tools["nfr_questions"].fn(root=str(tmp_path), language="go")


# ------------------------------------------------- deployment answers as NFR

ELICITED = {"action": "accept", "via": "elicitation", "client": "test",
            "request_id": "test"}


def _model(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel("svc", "prod"))
    st.record_answer("svc", "prod", "instances", "3", via="elicitation",
                     elicitation=dict(ELICITED))
    st.record_answer("svc", "prod", "db_isolation", "read committed",
                     via="elicitation", elicitation=dict(ELICITED))
    st.record_answer("svc", "prod", "messaging", "deferred: no queue yet",
                     via="elicitation", elicitation=dict(ELICITED))
    return st.load("svc", "prod")


def test_confirmed_dimensions_become_nfr_bullets(tmp_path):
    out = deployment_nfr(_model(tmp_path))
    assert ("instances", "The service runs 3 replicas.") in out
    assert ("db_isolation", "The database runs at read committed isolation.") in out
    assert [d for d, _ in out] == ["instances", "db_isolation"]
    assert "messaging" not in [d for d, _ in out]


def test_appended_bullets_are_numbered_and_sectioned(tmp_path):
    req = tmp_path / "requirements.md"
    req.write_text("# Shop\n\nR1. Sell things.\n")
    ids = append_nfr_bullets(req, deployment_nfr(_model(tmp_path)))
    assert ids == ["NFR-0", "NFR-1"]
    text = req.read_text()
    assert "## NFR (system-wide)" in text
    assert "- NFR-0. [deployment:instances] The service runs 3 replicas." in text
    assert "R1. Sell things." in text
    ids2 = append_nfr_bullets(req, [("cache", "Caching is none.")])
    assert ids2 == ["NFR-2"]


def test_inferred_and_unknown_values_stay_out(tmp_path):
    st = DeploymentStore(tmp_path)
    st.save_proposal(DeploymentModel("svc", "prod"))
    assert deployment_nfr(st.load("svc", "prod")) == []
