"""Golden review step: a candidate property is presented (claim in English,
verdict, counterexample) and only an accept decision records its baseline."""

import subprocess
import sys
import textwrap
from pathlib import Path


from deixon_engine.guard import jit  # noqa: E402
from test_golden_jit import BUGGY, FIXED, SPEC, _commit  # noqa: E402

SPEC = SPEC.replace(
    "    NoLostUpdate ==",
    "    \\* No lost update: when both threads finish, every increment is counted.\n"
    "    NoLostUpdate ==")


def _repo(tmp_path: Path, code: str) -> Path:
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(code))
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    (d / "Counter.tla").write_text(textwrap.dedent(SPEC))
    (d / "Counter.cfg").write_text(
        "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True,
                   capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    _commit(repo, "code")
    return repo


def test_review_presents_claim_and_verdict_and_records_nothing_without_decision(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store,
                                [("Counter.tla", "Counter.cfg")])
    assert "PROPERTY REVIEW Counter.tla:Counter.cfg" in sheet
    assert "No lost update: when both threads finish" in sheet
    assert records[0]["verdict"] == "refuted", records  # lock makes the modelled race unreal
    assert "decision: (none recorded" in sheet
    assert not store.exists()


def test_review_reject_and_revise_record_nothing(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    for decision in ("reject", "revise"):
        sheet, _ = jit.review(str(repo), "HEAD", "pkg", store,
                              [("Counter.tla", "Counter.cfg")], decision)
        assert "nothing recorded" in sheet
        assert not store.exists()


def test_review_accept_needs_the_persons_record(tmp_path):
    import pytest
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    with pytest.raises(ValueError, match="person's yes"):
        jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept")
    with pytest.raises(ValueError, match="person's yes"):
        jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept",
                   accept_decided_by={"action": "decline", "request_id": "r"})
    assert not store.exists()
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")],
                          "accept",
                          accept_decided_by={"action": "accept", "request_id": "t", "client": "t"})
    assert "ACCEPTED" in sheet
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")],
                          "accept", accept_decided_by={"via": "driver"})
    assert "ACCEPTED" in sheet


def test_review_accept_needs_the_persons_record(tmp_path):
    import pytest
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    with pytest.raises(ValueError, match="person's yes"):
        jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept")
    with pytest.raises(ValueError, match="person's yes"):
        jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept",
                   accept_decided_by={"action": "decline", "request_id": "r"})
    assert not store.exists()
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")],
                          "accept",
                          accept_decided_by={"action": "accept", "request_id": "t", "client": "t"})
    assert "ACCEPTED" in sheet
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")],
                          "accept", accept_decided_by={"via": "driver"})
    assert "ACCEPTED" in sheet


def test_review_accept_records_baseline_and_then_gate_blocks_regression(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    yes = {"action": "accept", "request_id": "t", "client": "t"}
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store,
                                [("Counter.tla", "Counter.cfg")], "accept", accept_decided_by=yes)
    assert "ACCEPTED" in sheet
    import json
    data = json.loads(store.read_text())
    assert data["properties"][0]["verdict_at_approve"] == "refuted", data
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
    _commit(repo, "regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["blocking"] == 1 and code == 1, report


def test_review_accept_refused_without_english_claim(tmp_path):
    import pytest
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(FIXED))
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    from test_golden_jit import SPEC as RAW_SPEC
    (d / "Counter.tla").write_text(textwrap.dedent(RAW_SPEC))  # no claim comment
    (d / "Counter.cfg").write_text(
        "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True,
                   capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    _commit(repo, "code")
    store = repo / "golden.json"
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store,
                          [("Counter.tla", "Counter.cfg")])
    assert "no English claim comment" in sheet
    with pytest.raises(ValueError, match="English claim"):
        jit.review(str(repo), "HEAD", "pkg", store,
                   [("Counter.tla", "Counter.cfg")], "accept")
    assert not store.exists()


def test_review_on_violating_code_shows_counterexample(tmp_path):
    repo = _repo(tmp_path, BUGGY)
    store = repo / "golden.json"
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store,
                                [("Counter.tla", "Counter.cfg")])
    assert records[0]["verdict"] == "confirmed", records
    assert "counterexample: violated" in sheet, sheet
