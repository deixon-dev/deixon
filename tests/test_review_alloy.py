"""Review diffs and re-checks Alloy models as it does TLA+ specs.
Trees are built in each test from the Java walkthrough's ``Venue`` (``tools/dev/walkthrough/java/Venue.v{1,2}.java``)
and its Alloy models (``tools/dev/walkthrough/specs/VenueStruct.{bug,fixed}.als``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.review.diff import als_diff, review

W = Path(__file__).resolve().parents[1] / "tools" / "dev" / "walkthrough"
MODEL = ".deixon/VenueStruct.als"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, Alloy and the Java extractor jar")
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>tix</artifactId>" \
      "<version>0</version></project>\n"


def _tree(root: Path, venue: str, model: str | None) -> Path:
    src = root / "src/main/java/com/example/tix"
    src.mkdir(parents=True)
    (root / "pom.xml").write_text(POM)
    shutil.copy(W / "java" / venue, src / "Venue.java")
    if model is not None:
        (root / ".deixon").mkdir()
        text = model if "\n" in model else (W / "specs" / model).read_text()
        (root / MODEL).write_text(text)
    return root


def _module(res: dict) -> dict:
    return next(m for m in res["modules"] if MODEL in m["specs"])


def test_a_commit_that_changes_the_code_and_its_model_restores_the_assertion(tmp_path):
    base = _tree(tmp_path / "b", "Venue.v1.java", "VenueStruct.bug.als")
    head = _tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.fixed.als")
    res = review(base, head, service="tix")
    assert not any("VenueStruct.als" in d for d in res["drift"])
    m = _module(res)
    assert m["specs"][MODEL] == ["changed pred Op_moveSeat"]          # the comment above it is not Op_addSeat's
    assert m["checks"][MODEL]["outcome"] == "clean" and m["base_checks"][MODEL]["outcome"] == "violated"
    assert "NoDangling" in res["restores"]


def test_a_commit_that_changes_only_the_code_drifts_from_the_model(tmp_path):
    base = _tree(tmp_path / "b", "Venue.v1.java", "VenueStruct.bug.als")
    head = _tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.bug.als")
    res = review(base, head, service="tix")
    assert any("Venue.moveSeat changed, but .deixon/VenueStruct.als did not" in d for d in res["drift"])


def test_a_model_change_that_breaks_the_assertion_is_listed(tmp_path):
    base = _tree(tmp_path / "b", "Venue.v2.java", "VenueStruct.fixed.als")
    head = _tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.bug.als")
    res = review(base, head, service="tix")
    assert "NoDangling" in res["breaks"]


def test_a_model_the_lint_refuses_is_recorded_and_the_review_goes_on(tmp_path):
    bad = (W / "specs" / "VenueStruct.fixed.als").read_text().replace(
        "-- @code com.example.tix.Venue.addSeat com.example.tix.Venue.moveSeat\n", "")
    base = _tree(tmp_path / "b", "Venue.v1.java", "VenueStruct.bug.als")
    head = _tree(tmp_path / "h", "Venue.v2.java", bad)
    m = _module(review(base, head, service="tix"))
    assert "refused" in m["checks"][MODEL] and "ALS-FACT-UNSOURCED" in m["checks"][MODEL]["refused"]


def test_the_diff_names_blocks():
    a = "module M\nsig A {}\npred p[] { some A }\nassert X { some A }\n"
    b = "module M\nsig A {}\nsig B {}\npred p[] { no A }\n"
    assert als_diff(a, b) == ["changed pred p", "new sig B", "removed assert X"]
    assert als_diff(a, a) == [] and als_diff(None, a) == ["new model M"]
