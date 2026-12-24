"""The hand-off package (S2).

Fixtures: tests/fixtures/workflow_scenarios/faithful (a done-able specs-R). The done state is built
in-test the way a run builds it: the person's answers recorded in the question log and
the scenarios accepted in the scenario log.
"""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.refine.behaviour import BehaviourReport, requirements_done
from deixon_engine.refine.inputs import LIST_YES, LOCAL_YES, NONE_YES, confirm_question
from deixon_engine.refine.inputs import step_confirm_question
from deixon_engine.refine.questions import QuestionLog, question_id
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.refine.scenarios import ScenarioLog, export_scenarios
from deixon_engine.mcp import server as srv
from deixon_engine.tla.text import load_module
from deixon_engine.workflow.handoff import HandoffRefused, export_handoff

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios" / "faithful"

REQUIRED_SENTENCES = ["Build to the requirements", "Run the scenarios",
                      "Do not edit the requirements",
                      "report a sentence you cannot implement as a question",
                      "specs are not provided on purpose"]


@pytest.fixture()
def run(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    for f in ("requirements.md", "Vault.tla", "Vault.cfg", "vault.py"):
        shutil.copy(FIX / f, tmp_path / f)
    note_stateless(str(tmp_path), "handoff tests run outside a run")
    return tmp_path


def _settle(run):
    """Answer every inputs confirmation and accept every scenario, as the person would."""
    mod = load_module(run / "Vault.tla")
    log = QuestionLog(run)
    text, choices = confirm_question(mod)
    q = log.ask("inputs-confirm", text, ["R1", "R2", "R3", "R4"], choices=choices)
    log.record_answer(q.id, NONE_YES, via="elicitation", elicitation={"action": "accept"})
    from deixon_engine.refine.inputs import local
    from deixon_engine.tla.cfg import load_cfg
    for step, why in local(mod, load_cfg(run / "Vault.cfg")).items():
        t, ch = step_confirm_question(step, why)
        qq = log.ask("inputs-confirm", t, list(mod.definitions[step].tags.req), choices=ch)
        log.record_answer(qq.id, LOCAL_YES, via="elicitation", elicitation={"action": "accept"})
    slog = ScenarioLog(run)
    for s in export_scenarios(run / "Vault.tla", run / "Vault.cfg"):
        slog.accept(s, via="answers-file", elicitation={"action": "accept", "file": "answers.yaml"})
    return run


def _tools():
    return srv.build_server()._tool_manager._tools


def test_handoff_refused_while_scenarios_unaccepted(run):
    with pytest.raises(HandoffRefused, match="not done"):
        export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "out")
    assert not (run / "out").exists()


def test_handoff_refusal_reasons_are_refine_dones_reasons(run):
    tools = _tools()
    done = tools["refine_done"].fn(root=str(run), module="Vault.tla", cfg="Vault.cfg",
                                  requirements=str(run / "requirements.md"))
    assert done["reasons"], "the unsettled fixture must keep refine_done open"
    with pytest.raises(HandoffRefused) as exc:
        export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "out")
    for r in done["reasons"]:
        assert r in str(exc.value)


def test_handoff_and_refine_done_agree_on_readers_unproven(run, monkeypatch):
    from deixon_engine import judge as jd
    from deixon_engine.integrations.record import set_choice
    from deixon_engine.refine import readings as rd
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)
    monkeypatch.delenv(jd.KEY_ENV, raising=False)
    _settle(run)
    set_choice(run, "fresh-readers", True)
    tools = _tools()
    done = tools["refine_done"].fn(root=str(run), module="Vault.tla", cfg="Vault.cfg",
                                  requirements=str(run / "requirements.md"))
    (owed,) = [r for r in done["reasons"] if r.startswith("readers-unproven:")]
    with pytest.raises(HandoffRefused) as exc:
        export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "out")
    assert owed in str(exc.value)          # tla_reasons pins the same reason the tool reports
    log = QuestionLog(run)                 # ...and the waiver clears both
    q = log.ask(rd.WAIVER_KIND, rd.waiver_question(rd.doc_hash((run / "requirements.md").read_text())),
                ["R1", "R2", "R3", "R4"], choices=rd.WAIVER_CHOICES)
    log.record_answer(q.id, rd.WAIVER_YES, via="elicitation", elicitation={"action": "accept"})
    done = tools["refine_done"].fn(root=str(run), module="Vault.tla", cfg="Vault.cfg",
                                  requirements=str(run / "requirements.md"))
    assert done["reasons"] == [] and done["done"]
    export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                   out_dir=run / "pkg")


def test_handoff_package_contents(run):
    _settle(run)
    out = export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                         out_dir=run / "pkg")
    d = Path(out["dir"])
    assert (d / "requirements.md").read_bytes() == (run / "requirements.md").read_bytes()
    assert (d / "HANDOFF.md").read_text().count("requirements.md") >= 2
    for sentence in REQUIRED_SENTENCES:
        assert sentence in (d / "HANDOFF.md").read_text()
    assert list(d.rglob("*.tla")) == [] and list(d.rglob("*.als")) == []
    assert out["scenarios"] == ["S1", "S2"]  # Deposit, Withdraw; stuttering Query is skipped
    active = json.loads((run / ".deixon" / "workflow" / "active.json").read_text())
    assert active["module"].endswith("Vault.tla") and active["cfg"].endswith("Vault.cfg")


def test_handoff_scenarios_match_export_acceptance_scenarios_byte_for_byte(run):
    _settle(run)
    export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                   out_dir=run / "pkg")
    tools = _tools()
    tools["export_acceptance_scenarios"].fn(module=str(run / "Vault.tla"),
                                            cfg=str(run / "Vault.cfg"), out_dir=str(run / "ref"))
    assert (run / "pkg" / "scenarios.feature").read_bytes() == \
        (run / "ref" / "scenarios.feature").read_bytes()
    assert (run / "pkg" / "scenarios.json").read_bytes() == (run / "ref" / "scenarios.json").read_bytes()


def test_handoff_defaults_under_deixon_handoff(run):
    _settle(run)
    out = export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg")
    assert Path(out["dir"]) == run / ".deixon" / "handoff" / "Vault"
    assert (run / ".deixon" / "handoff" / "Vault" / "HANDOFF.md").is_file()


def test_handoff_missing_input_names_the_file(run):
    with pytest.raises(HandoffRefused, match="requirements is not a file"):
        export_handoff(run, run / "nope.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "out")


def test_need_names_the_missing_file(run):
    from deixon_engine.workflow.handoff import _need
    with pytest.raises(HandoffRefused, match="requirements is not a file"):
        _need(run / "nope.md", "requirements")


def test_handoff_tool_registers_and_refuses(run):
    tools = _tools()
    assert "export_handoff" in tools
    out = tools["export_handoff"].fn(root=str(run), requirements="requirements.md",
                                     module="Vault.tla", cfg="Vault.cfg", out_dir=str(run / "pkg"))
    assert out["refused"] == "HandoffRefused" and "not done" in out["reason"]


def test_requirements_done_credits_alloy_falsified(run):
    reqs = load_requirements(run / "requirements.md")
    bare = BehaviourReport(findings=[], coverage={})
    _, reasons = requirements_done(reqs, bare, open_questions=0, unaccepted_scenarios=0)
    assert any(r.startswith("R1:") for r in reasons)
    _, reasons = requirements_done(reqs, bare, open_questions=0, unaccepted_scenarios=0,
                                   alloy_falsifiable={"R1", "R2", "R3", "R4"})
    assert not any(r.startswith("R1:") or r.startswith("R2:") for r in reasons)


TINY_ALS = """module t
sig A {}
fact F { some A }
-- @req R9
assert G { some A }
check G for 3
"""


def test_alloy_model_credits_its_requirements_at_refine_done(run):
    tools = _tools()
    (run / "t.als").write_text(TINY_ALS)
    with open(run / "requirements.md", "a") as f:
        f.write("R9. Every order ships exactly once.\n")
    kw = dict(root=str(run), module="Vault.tla", cfg="Vault.cfg",
              requirements=str(run / "requirements.md"))
    without = tools["refine_done"].fn(**kw)
    assert any(r.startswith("R9:") for r in without["reasons"])
    with_ = tools["refine_done"].fn(alloy_model=str(run / "t.als"), **kw)
    assert not any(r.startswith("R9:") for r in with_["reasons"])


def test_handoff_and_refine_done_agree_with_alloy(run):
    tools = _tools()
    als = str(Path(__file__).parent / "fixtures" / "clean" / "shipping.als")
    done = tools["refine_done"].fn(root=str(run), module="Vault.tla", cfg="Vault.cfg",
                                  requirements=str(run / "requirements.md"), alloy_model=als)
    assert done["reasons"], "the unsettled fixture must keep refine_done open"
    with pytest.raises(HandoffRefused) as exc:
        export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "out", alloy_model=als)
    for r in done["reasons"]:
        assert r in str(exc.value)


def test_handoff_records_alloy_and_refuses_bad_path(run):
    _settle(run)
    out = export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                         out_dir=run / "pkg")
    active = json.loads((run / ".deixon" / "workflow" / "active.json").read_text())
    assert "alloy" not in active
    als = str(Path(__file__).parent / "fixtures" / "clean" / "shipping.als")
    export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                   out_dir=run / "pkg2", alloy_model=als)
    active = json.loads((run / ".deixon" / "workflow" / "active.json").read_text())
    assert active["alloy"].endswith("shipping.als")
    assert list((run / "pkg2").rglob("*.als")) == []
    with pytest.raises(HandoffRefused, match="not a file"):
        export_handoff(run, run / "requirements.md", run / "Vault.tla", run / "Vault.cfg",
                       out_dir=run / "pkg3", alloy_model=str(run / "nope.als"))
