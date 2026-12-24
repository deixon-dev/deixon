"""F1b: first-look steps 0-4 live in run state, with `next` and a status tool.

The skills-policy rollout item 6 bench ("must measure"): the step-tracking completeness test
below — every ordered step has exactly one recording tool, and the status tool shows every
step. Step 0 is the standing static-only rule (verified per report by `check_report_draft`),
so it has no completion event: the store tracks steps 1-4, shown reached or owed, with step
0 standing.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.survey.firstlook import OPENS, STEPS, record, reached_next, status

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def tree(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "single"
    shutil.copytree(FIX / "slices" / "single", root)
    note_stateless(str(root), "first-look step tests run outside a run")
    return str(root)


def test_a_fresh_run_owes_every_ordered_step(tmp_path):
    out = status(str(tmp_path / "new"))
    assert out == {"standing": [0], "reached": [], "owed": [1, 2, 3, 4],
                   "next": "call propose_deployment_model (step 1)"}


def test_recorded_steps_are_reached_in_order_and_idempotent(tmp_path):
    root = str(tmp_path / "run")
    record(root, 2)
    record(root, 1)
    record(root, 2)
    out = status(root)
    assert out["reached"] == [1, 2] and out["owed"] == [3, 4]
    assert out["next"] == "call propose_slices (step 3)"
    assert out["standing"] == [0]


def test_a_corrupt_store_owes_everything(tmp_path):
    root = tmp_path / "run"
    state = root / ".deixon"
    state.mkdir(parents=True)
    (state / "firstlook.json").write_text("not json")
    assert status(str(root))["owed"] == [1, 2, 3, 4]


def test_a_finished_run_points_at_the_report(tmp_path):
    root = str(tmp_path / "run")
    for step in (1, 2, 3, 4):
        record(root, step)
    out = status(root)
    assert out["owed"] == [] and out["reached"] == [1, 2, 3, 4]
    assert out["next"] == "all four ordered steps reached; write the report (first_look_report)"


def test_every_ordered_step_has_exactly_one_recording_tool_and_opener():
    assert [n for n, _, _, _ in STEPS] == [1, 2, 3, 4]
    assert sorted(OPENS) == [1, 2, 3, 4]
    assert len({tool for _, _, tool, _ in STEPS}) == 4


def test_propose_deployment_model_marks_step_1_with_next(tree, tools):
    out = tools["propose_deployment_model"].fn(root=tree, service="single")
    assert out["next"] == ("answer its questions (blanket-first, else per-question), confirm the model, "
                            "then call census_report (step 2)")
    assert status(tree)["reached"] == [1]


def test_propose_deployment_model_marks_step_1_where_it_proposes(tmp_path, tools):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "orm"
    shutil.copytree(FIX / "django_orm", root)
    note_stateless(str(root), "first-look step tests run outside a run")
    out = tools["propose_deployment_model"].fn(root=str(root), service="orm")
    assert out["next"].endswith("then call census_report (step 2)")
    assert status(str(root))["reached"] == [1]


def test_census_report_marks_step_2_with_next(tree, tools):
    out = tools["census_report"].fn(root=tree)
    assert out["next"] == "call propose_slices (step 3)"
    assert status(tree)["reached"] == [2]


def test_coverage_marks_step_4_with_next(tree, tools):
    out = tools["coverage"].fn(root=tree)
    assert out["next"] == "include the map last in the report, unedited, then call first_look_report"
    assert status(tree)["reached"] == [4]


def test_choose_slices_marks_step_3_with_next(tree, tools):
    out = tools["propose_slices"].fn(root=tree, limit=2)
    ids = [p["id"] for p in out["scored_proposals"]]
    saved = json.loads((Path(tree) / ".deixon" / "slices" / "proposals.json").read_text())
    screen = [{"id": x["id"], "verdict": "survivor", "reason": "read it"}
              for x in saved["scored_proposals"] + saved.get("pattern_proposals", [])]
    third = [x["id"] for x in saved["scored_proposals"] if x["id"] not in ids][0]
    ok = tools["choose_slices"].fn(root=tree, chosen=[ids[1]],
                                   skipped=[{"id": ids[0], "reason": "dup"}, {"id": third, "reason": "x"}],
                                   screened=screen)
    assert ok["next"] == "model each chosen slice, then call coverage (step 4)"
    assert status(tree)["reached"] == [3]


def test_first_look_status_reads_the_store_without_writing(tree, tools):
    tools["census_report"].fn(root=tree)
    out = tools["first_look_status"].fn(root=tree)
    assert out == {"standing": [0], "reached": [2], "owed": [1, 3, 4],
                   "next": "call propose_deployment_model (step 1)"}


def test_the_skill_points_at_the_status_tool():
    text = (Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
            / "first-look.md").read_text(encoding="utf-8")
    order = text.split("## Order", 1)[1].split("## The report", 1)[0]
    assert "`first_look_status` shows reached and owed" in order
    assert "names the following step in `next`" in order
