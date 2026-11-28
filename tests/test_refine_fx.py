"""Requirements mode for a new feature in an existing system.

The route (begin_run offers "New feature" with code), feature files under
.deixon/features/<name>/ (refused outside), context requirements (C ids under
## Context, carried as facts), and the done gates listing context as assumed — stated by
the person, never checked against the code, never a reason to block. Calibration runs the
four fixtures (feat-inside/context/clean/grounded).
"""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.refine import features as F
from deixon_engine.refine.analysis import analyse_alloy, done
from deixon_engine.refine.behaviour import requirements_done
from deixon_engine.refine.begin import entry_prompt, route_for
from deixon_engine.refine.compose import pin_feature
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.refine.requirements import assumed, load_requirements, read_requirements

ROOT = Path(__file__).parent.parent
FX = ROOT / "tests" / "fixtures" / "fx"
EL = {"action": "accept", "request_id": "t1", "client": "test"}

DOC = """# Counter feature

R1. Pressing Count always raises the total.
C9. A count id outside any context section.

## Context

C1. The counter shows 0 to 2.
C2. Counts survive a restart.
R8. A rule id under the context heading.
"""


def _begin_as(root, answer):
    (root / "pyproject.toml").write_text("[project]\n")
    _, _, choices, _ = entry_prompt(True)
    q = QuestionLog(root).ask("begin", "What are we doing?", [], None, "", list(choices))
    return QuestionLog(root).record_answer(q.id, answer, via="elicitation", elicitation=dict(EL))


# ---------------------------------------------------------------- route


def test_feature_offered_with_code_never_without(tmp_path):
    _, _, choices, goals = entry_prompt(True)
    assert dict(zip(choices, goals))["New feature"] == "feature"
    assert entry_prompt(False)[2] == ("Yes, start",)
    assert "feature" not in entry_prompt(False)[3]


def test_feature_routes_into_the_workflow_at_E2():
    route = route_for("feature")
    assert (route["skill"], route["entry"]) == ("workflow", "E2")
    assert route["flow"].startswith("greenfield-run.md")


# ---------------------------------------------------------------- home and pin


def test_home_resolves_inside_features(tmp_path):
    assert F.home(tmp_path, "counter").parts[-2:] == ("features", "counter")
    assert F.home(tmp_path, "a/b").parts[-3:] == ("features", "a", "b")


@pytest.mark.parametrize("name, match", [("", "non-empty"), ("  ", "non-empty"), ("/abs", "features"),
                                         ("../x", "features"), ("a/../../x", "features")])
def test_home_refuses_escape(tmp_path, name, match):
    with pytest.raises(Refusal, match=match):
        F.home(tmp_path, name)


def test_home_refuses_dotdot_even_when_it_resolves_inside(tmp_path):
    with pytest.raises(Refusal, match="features"):
        F.home(tmp_path, "a/../b")


def test_home_refuses_absolute_even_when_it_resolves_inside(tmp_path):
    with pytest.raises(Refusal, match="features"):
        F.home(tmp_path, str(F.home(tmp_path, "counter")))


def test_pin_on_a_feature_run_enforces_the_folder(tmp_path, fix):
    home = F.home(tmp_path, "counter")
    home.mkdir(parents=True)
    shutil.copy(fix / "refine" / "library.md", home / "library.md")
    shutil.copy(fix / "refine" / "library.als", home / "library.als")
    _begin_as(tmp_path, "New feature")
    assert pin_feature(tmp_path, "counter", home / "library.als", home / "library.md")["feature"] == "counter"
    (tmp_path / "stray.als").write_text((home / "library.als").read_text())
    (tmp_path / "stray.md").write_text((home / "library.md").read_text())
    with pytest.raises(Refusal, match="outside"):
        pin_feature(tmp_path, "counter", tmp_path / "stray.als", tmp_path / "stray.md")


def test_pin_without_a_feature_run_is_unchanged(tmp_path, fix):
    shutil.copy(fix / "refine" / "library.md", tmp_path / "library.md")
    shutil.copy(fix / "refine" / "library.als", tmp_path / "library.als")
    assert pin_feature(tmp_path, "loans", tmp_path / "library.als", tmp_path / "library.md")["feature"] == "loans"


# ---------------------------------------------------------------- context requirements


def test_context_needs_the_section_and_the_prefix():
    reqs = read_requirements(DOC)
    assert reqs.context_ids() == ["C1", "C2"]
    assert not reqs.items["C9"].context and not reqs.items["R8"].context
    assert [r for r in reqs.unsliced() if r.startswith("C")] == ["C9"]


def test_assumed_lists_sentences_never_blocks():
    reqs = read_requirements(DOC)
    assert assumed(reqs) == [
        {"id": "C1", "sentence": "The counter shows 0 to 2.",
         "status": "assumed: stated by the person, not checked against the code"},
        {"id": "C2", "sentence": "Counts survive a restart.",
         "status": "assumed: stated by the person, not checked against the code"}]
    assert assumed(read_requirements("R1. Plain rule.\n")) == []


def test_context_never_blocks_the_tla_done_gate():
    reqs = read_requirements(DOC)
    report = SimpleNamespace(findings=[], falsifiable=set())
    ok, reasons = requirements_done(reqs, report, open_questions=0, unaccepted_scenarios=0)
    assert not ok
    assert "C9: no @req tag on a property shown able to fail" in reasons
    assert "C1" not in " ".join(reasons) and "C2" not in " ".join(reasons)


# ---------------------------------------------------------------- skips


def test_uncarried_context_is_never_uncovered(tmp_path):
    (tmp_path / "requirements.md").write_text("R1. Plain rule.\n\n## Context\n\nC1. Stated background.\n")
    (tmp_path / "model.als").write_text(
        "module m\nsig A {}\n-- @req R1\nfact F { some A }\nrun W { some A } for 3\n")
    from deixon_engine.refine.analysis import analyse_alloy
    r = analyse_alloy(tmp_path / "model.als", tmp_path / "requirements.md")
    assert [f for f in r.findings if f.kind == "uncovered" and "C1" in f.requirement_ids] == []


def test_vacuous_context_is_never_vacuous_but_a_rule_is(tmp_path):
    (tmp_path / "requirements.md").write_text(
        "R1. Every label names a box.\n\n## Context\n\nC1. Boxes are labelled somewhere.\n")
    (tmp_path / "model.als").write_text(
        "module m\nsig Box {}\nsig Label { box: one Box }\n"
        "-- @req R1\nfact R { all l: Label | some l.box }\n"
        "-- @req C1\nfact C { all l: Label | some l.box }\n"
        "run W { some Label } for 3\n")
    from deixon_engine.refine.analysis import analyse_alloy
    r = analyse_alloy(tmp_path / "model.als", tmp_path / "requirements.md")
    vac = [f for f in r.findings if f.kind == "vacuous"]
    assert [i for f in vac for i in f.requirement_ids] == ["R1"]


# ---------------------------------------------------------------- calibration


def _analyse(name):
    d = FX / name
    return analyse_alloy(d / "model.als", d / "requirements.md")


def test_feat_inside_found():
    r = _analyse("feat-inside")
    kinds = [f.kind for f in r.findings]
    assert "contradiction" in kinds
    ids = sorted({i for f in r.findings if f.kind == "contradiction" for i in f.requirement_ids})
    assert ids == ["R1", "R2"]


def test_feat_context_found_and_listed_as_assumed():
    d = FX / "feat-context"
    r = analyse_alloy(d / "model.als", d / "requirements.md")
    cons = [f for f in r.findings if f.kind == "contradiction"]
    assert cons and sorted({i for f in cons for i in f.requirement_ids}) == ["C1", "R1"]
    assert [f for f in r.findings if f.kind == "uncovered" and "C1" in f.requirement_ids] == []
    reqs = load_requirements(d / "requirements.md")
    assert [a["id"] for a in assumed(reqs)] == ["C1"]


def test_feat_clean_is_silent():
    r = _analyse("feat-clean")
    ok, reasons = done(r, 0)
    assert (ok, reasons) == (True, [])


def test_feat_grounded_is_missed_by_fx_a_but_the_break_is_real():
    d = FX / "feat-grounded"
    r = analyse_alloy(d / "model.als", d / "requirements.md")
    ok, reasons = done(r, 0)
    assert (ok, reasons) == (True, [])                       # the miss: stated context is consistent
    from deixon_engine.checker.tlc import run_tlc
    run = run_tlc(d / "FeatureCheck.tla", d / "FeatureCheck.cfg")
    assert (run.outcome, run.violated) == ("property", "Rising")  # ...but R1 is false of the interface
    assert [s.action for s in run.trace] == ["Init", "Inc", "Inc", "Inc"]  # the third Inc is the 2 -> 0 wrap
    golden = json.loads((d / "golden.json").read_text())
    assert [p["id"] for p in golden["properties"]] == ["Cap"]
