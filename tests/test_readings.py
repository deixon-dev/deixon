"""Fresh readers (after the Elephant-Goldfish Model's Goldfish): briefs, the Alloy-judged comparison of
independent readings, advisory restatements and story reads, and the default-on done-gate with its per-round
waiver (hand-carried readings never count without an engine-run backend)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine import judge as jd
from deixon_engine.alloy.text import read_model
from deixon_engine.refine import readings as rd
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.refine.readings import ReadingRefused
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.integrations.record import set_choice

REQ = "R1. Every expense has one owner.\nR2. The approver of an expense is not its owner.\n"
MODEL = """sig Employee {}
sig Expense { owner: Employee, approver: set Employee }
-- @req R2
fact NoSelf { all e: Expense | e.approver != e.owner }
run {} for 3
"""
NO_OVERLAP = "all e: Expense | no e.approver & e.owner"


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "req.md").write_text(REQ)
    (tmp_path / "m.als").write_text(MODEL)
    return tmp_path


def _reading(root, name, nonce, r2=NO_OVERLAP, extra="", r1="all e: Expense | one e.owner"):
    p = root / name
    p.write_text(f"-- @reading {nonce}\n{extra}-- @req R1\nfact O {{ {r1} }}\n-- @req R2\nfact A {{ {r2} }}\n")
    return p


def _formalize(root):
    return rd.brief(root, "formalize", root / "req.md", root / "m.als")


# --- vocabulary -------------------------------------------------------------------------------------------------

def test_vocabulary_relaxes_multiplicities_and_keeps_them_as_formulas():
    m = read_model("""abstract sig Person {}
one sig Admin extends Person {}
sig Employee extends Person {}
sig Tag {}
-- @req R3
sig Expense { owner: Employee, approver: lone Employee, tags: set Tag, by: Tag -> one Employee }
""")
    v = rd.vocabulary(m)
    assert "owner: set Employee" in v.text and "approver: set Employee" in v.text and "tags: set Tag" in v.text
    assert "by: Tag -> one Employee" in v.text                    # an arrow is kept as written...
    assert "Expense.by" in v.shared and "abstract Person" in v.shared   # ...and listed as shared, unchecked
    assert "one sig" not in v.text
    derived = {f: ks for ks, f in v.derived}
    assert derived["one Admin"] == ["declarations"]
    assert derived["all s__: Expense | one s__.owner"] == ["R3"]       # the default multiplicity is one
    assert derived["all s__: Expense | lone s__.approver"] == ["R3"]
    assert not any("tags" in f for f in derived)                       # set constrains nothing
    assert {"Expense", "owner", "Admin", "by"} <= v.names


def test_vocabulary_refuses_an_appended_sig_fact():
    with pytest.raises(ReadingRefused, match="appends a fact"):
        rd.vocabulary(read_model("sig A { f: set A } { no f & this }\n"))


# --- briefs -----------------------------------------------------------------------------------------------------

def test_formalize_brief_carries_nonce_vocabulary_and_no_canary(proj):
    b = _formalize(proj)
    assert f"-- @reading {b['nonce']}" in b["brief"]
    assert "owner: set Employee" in b["brief"] and "R2. The approver" in b["brief"]
    secret = b["canary"].split()[-1]
    assert secret not in b["brief"]                       # the canary never goes to the reader
    assert rd.CANARY_MARK in b["brief"]                   # but the reader is told to copy one if it sees it


def test_brief_refusals(proj):
    with pytest.raises(ReadingRefused, match="unknown reading kind"):
        rd.brief(proj, "vibes", proj / "req.md")
    with pytest.raises(ReadingRefused, match="needs the model"):
        rd.brief(proj, "formalize", proj / "req.md")
    (proj / "bare.als").write_text("sig A {}\nfact { some A }\n")
    with pytest.raises(ReadingRefused, match="carry no requirement"):
        rd.brief(proj, "formalize", proj / "req.md", proj / "bare.als")
    with pytest.raises(ReadingRefused, match="needs the drafted"):
        rd.brief(proj, "stories", proj / "req.md")
    with pytest.raises(ReadingRefused, match="distinct"):
        rd.brief(proj, "stories", proj / "req.md", items=[{"id": "q1", "text": "a"}, {"id": "q1", "text": "b"}])
    (proj / "empty.md").write_text("no numbered lines\n")
    with pytest.raises(ReadingRefused, match="no numbered requirements"):
        rd.brief(proj, "restate", proj / "empty.md")


def test_formalize_briefs_ask_for_clash_lines_and_unclear_tensions(proj):
    file = _formalize(proj)["brief"]
    assert "-- clash Rn Rm:" in file and "never scope one as the other's exception" in file
    asm = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)["brief"]
    assert "encode both literally" in asm and "naming the other requirement" in asm


def test_clash_lines_confirm_or_ask_through_compare(tmp_path):
    (tmp_path / "req.md").write_text("R6. Overdue loans get a handler.\nR7. Loans are never overdue.\n"
                                     "R8. Every loan has a member.\n")
    agent = ("sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\n"
             "-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies some l.member }\n"
             "-- @req R7\nfact NeverOverdue { no Overdue }\n"
             "-- @req R8\nfact Audit { all l: Loan | l in Loan implies some l.member }\n"
             "run Witness {} for 3\n")
    (tmp_path / "m.als").write_text(agent)
    b = rd.brief(tmp_path, "formalize", tmp_path / "req.md", tmp_path / "m.als")
    facts = ("-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies some l.member }\n"
             "-- @req R7\nfact NeverOverdue { no Overdue }\n"
             "-- @req R8\nfact Audit { all l: Loan | l in Loan implies some l.member }\n")
    (tmp_path / "r.als").write_text(
        f"-- @reading {b['nonce']}\n"
        "-- clash R6 R7: trigger killed by emptiness\n"
        "-- clash R6 R8: maybe related\n"
        "-- unclear R7: some tension here about emptiness\n"
        "-- clash R6 R9: bad id\n" + facts)
    out = rd.compare_readings(tmp_path, tmp_path / "m.als", tmp_path / "req.md", [tmp_path / "r.als"])
    kinds = [(f["kind"], f["requirement_ids"]) for f in out["findings"]]
    assert ("contradiction", ["R6", "R7"]) in kinds
    assert ("reading-differs", ["R6", "R8"]) in kinds and ("reading-differs", ["R7"]) in kinds
    assert [(c["ids"], c["verdict"]) for c in out["clashes"]] == [
        (["R6", "R7"], "confirmed"), (["R6", "R8"], "asked"), (["R7"], "asked"), ([], "ignored")]
    assert len(out["findings"]) == 3


def test_clash_lines_parse_and_plain_unclear_stays_silent():
    ids = {"R6", "R7", "R8"}
    cands, ignored = rd._clash_candidates(
        "-- clash R6 R7: capacity bound vs fill-until-full\n"
        "-- unclear R8: tension with R6 about bounds\n"
        "-- unclear R7: this rule is confusing\n"
        "-- unclear R8: no exception here\n"
        "-- clash R6 R9: bad id\n"
        "-- clash R6 R6: same twice\n", ids)
    assert [(c["ids"], c["why"]) for c in cands] == [
        (["R6", "R7"], "capacity bound vs fill-until-full"),
        (["R8", "R6"], "tension with R6 about bounds")]
    assert [g["line"] for g in ignored] == ["-- clash R6 R9: bad id", "-- clash R6 R6: same twice"]


# --- compare_readings: Alloy judges -----------------------------------------------------------------------------

def test_an_ambiguous_requirement_is_found_with_its_situation(proj):
    b1, b2 = _formalize(proj), _formalize(proj)
    out = rd.compare_readings(proj, proj / "m.als", proj / "req.md",
                              [_reading(proj, "r1.als", b1["nonce"]),
                               _reading(proj, "r2.als", b2["nonce"], r2="all e: Expense | e.owner not in e.approver")])
    assert not out["agree"]
    assert {f["element"] for f in out["findings"]} == {"R2: your model vs reader 1", "R2: your model vs reader 2"}
    f = out["findings"][0]
    assert f["kind"] == "reading-differs" and f["requirement_ids"] == ["R2"]
    assert f["detail"].startswith("your model allows")          # sets that differ, yet the owner approves
    assert f["scenario"] and out["by_requirement"] == {"R2": [x["element"] for x in out["findings"]]}
    assert "Alloy" in out["origin"] and "EGM" in out["origin"]


def test_equal_readings_agree(proj):
    b = _formalize(proj)
    same = "all e: Expense | e.approver != e.owner"
    out = rd.compare_readings(proj, proj / "m.als", proj / "req.md", [_reading(proj, "r.als", b["nonce"], r2=same)])
    assert out["agree"] and out["findings"] == []


def test_a_difference_the_other_requirements_mask_is_not_reported(proj):
    """R1 lives in the model's declaration (owner: Employee, group 'declarations') and in the reader's fact tagged
    R1. Alone, the groups differ; with everything else read both ways, they do not. The check fires when it
    matters: the same reader without R1's fact differs on the whole model."""
    b = _formalize(proj)
    same = "all e: Expense | e.approver != e.owner"
    out = rd.compare_readings(proj, proj / "m.als", proj / "req.md", [_reading(proj, "r.als", b["nonce"], r2=same)])
    assert out["agree"]
    b2 = _formalize(proj)
    weak = rd.compare_readings(proj, proj / "m.als", proj / "req.md",
                               [_reading(proj, "w.als", b2["nonce"], r2=same, r1="all e: Expense | lone e.owner")])
    assert not weak["agree"]
    f = weak["findings"][0]
    assert f["element"] == "declarations: your model vs reader 1" and f["requirement_ids"] == []
    assert f["detail"].startswith("reader 1 allows this situation under the model's untagged declarations")
    assert "tag the sig" in f["detail"]


def test_a_tagged_declaration_names_its_requirement(proj):
    (proj / "m.als").write_text(MODEL.replace("sig Expense", "-- @req R1\nsig Expense"))
    b = _formalize(proj)
    assert "R1, R2" in b["brief"]                                    # the tagged declaration now carries R1
    out = rd.compare_readings(proj, proj / "m.als", proj / "req.md",
                              [_reading(proj, "w.als", b["nonce"], r2="all e: Expense | e.approver != e.owner",
                                        r1="all e: Expense | lone e.owner")])
    assert [(f["element"], f["requirement_ids"]) for f in out["findings"]] == [("R1: your model vs reader 1", ["R1"])]
    assert out["findings"][0]["detail"].startswith("reader 1 allows this situation under R1")


def test_compare_refusals(proj):
    m, req = proj / "m.als", proj / "req.md"
    with pytest.raises(ReadingRefused, match="no readings"):
        rd.compare_readings(proj, m, req, [])
    (proj / "x.als").write_text("-- @req R2\nfact A { " + NO_OVERLAP + " }\n")
    with pytest.raises(ReadingRefused, match="no `-- @reading"):
        rd.compare_readings(proj, m, req, [proj / "x.als"])
    b = _formalize(proj)
    r = _reading(proj, "r.als", b["nonce"])
    with pytest.raises(ReadingRefused, match="two readings answer"):
        rd.compare_readings(proj, m, req, [r, r])
    with pytest.raises(ReadingRefused, match="copied the canary"):
        rd.compare_readings(proj, m, req, [_reading(proj, "leak.als", b["nonce"], extra=f"-- {b['canary']}\n")])
    with pytest.raises(ReadingRefused, match="does not have: R9"):
        rd.compare_readings(proj, m, req, [_reading(proj, "r9.als", b["nonce"], extra="-- @req R9\nfact Z { }\n")])
    (proj / "miss.als").write_text(f"-- @reading {b['nonce']}\n-- @req R1\nfact O {{ all e: Expense | one e.owner }}\n")
    with pytest.raises(ReadingRefused, match="carries no fact for R2"):
        rd.compare_readings(proj, m, req, [proj / "miss.als"])
    with pytest.raises(ReadingRefused, match="does not type-check"):
        rd.compare_readings(proj, m, req, [_reading(proj, "bad.als", b["nonce"], r2="all e: Expense | e.nosuch = e")])
    rs = rd.brief(proj, "restate", req)
    with pytest.raises(ReadingRefused, match="was a restate brief"):
        rd.compare_readings(proj, m, req, [_reading(proj, "rs.als", rs["nonce"])])
    req.write_text(REQ + "R3. Approvers are employees.\n")
    with pytest.raises(ReadingRefused, match="earlier version"):
        rd.compare_readings(proj, m, req, [r])


def test_side_refuses_declarations_and_name_clashes(proj):
    v = rd.vocabulary(read_model(MODEL))
    with pytest.raises(ReadingRefused, match="declares signatures"):
        rd._side(read_model("sig Other {}\n"), "reader 1", "dxR1_", v, False)
    with pytest.raises(ReadingRefused, match="like a sig or field"):
        rd._side(read_model("pred owner[e: Expense] { some e }\n"), "reader 1", "dxR1_", v, False)


def test_check_alone_refuses_a_reading_that_does_not_type_check():
    v = rd.vocabulary(read_model(MODEL))
    side = rd._Side("reader 1", [], {"R2": ["all e: Expense | e.ghost = e"]})
    with pytest.raises(ReadingRefused, match="does not type-check"):
        rd._check_alone(v, side, "dxR1_", "reader 1", 60)


def test_brief_lookup_and_currency_refuse(proj):
    with pytest.raises(ReadingRefused, match="no brief with nonce"):
        rd._brief(proj, "0123456789ab", "formalize")
    b = rd.brief(proj, "restate", proj / "req.md")
    rec = rd._brief(proj, b["nonce"], "restate")
    (proj / "req.md").write_text(REQ + "R3. More.\n")
    with pytest.raises(ReadingRefused, match="earlier version"):
        rd._current(rec, proj / "req.md")


# --- restate and stories ----------------------------------------------------------------------------------------

def _restatement(nonce, unclear_r2=True, **over):
    items = [{"id": "R1", "restatement": "Each expense has exactly one owner.", "unclear": False, "why": ""},
             {"id": "R2", "restatement": "Whoever approves is not the owner.", "unclear": unclear_r2,
              "why": "'the approver' - one person or the set of approvers?"}]
    return {"nonce": nonce, "canary": "", "items": items, **over}


def test_restatement_returns_what_to_ask(proj):
    b = rd.brief(proj, "restate", proj / "req.md")
    out = rd.record_reading(proj, proj / "req.md", json.dumps(_restatement(b["nonce"])))
    assert [u["id"] for u in out["unclear"]] == ["R2"] and out["ask_kind"] == "unclear"
    assert "advisory" in out["origin"] and "EGM" in out["origin"]


def test_story_reading(proj):
    b = rd.brief(proj, "stories", proj / "req.md",
                 items=[{"id": "Q-1", "text": "Dana submits an expense and approves it herself. Is this allowed?"}])
    out = rd.record_reading(proj, proj / "req.md", {"nonce": b["nonce"], "canary": "", "items": [
        {"id": "Q-1", "says": "asks whether an owner may approve their own expense", "requirements": ["R2"],
         "unclear": True, "why": "does not say whether Dana is one of several approvers"}]})
    assert out["ask_kind"] == "story-unclear" and out["unclear"][0]["requirements"] == ["R2"]


def test_record_reading_refusals(proj):
    req = proj / "req.md"
    with pytest.raises(ReadingRefused, match="not JSON"):
        rd.record_reading(proj, req, "{nope")
    with pytest.raises(ReadingRefused, match="a reading is"):
        rd.record_reading(proj, req, {"nonce": "x"})
    with pytest.raises(ReadingRefused, match="no brief with nonce"):
        rd.record_reading(proj, req, _restatement("0123456789ab"))
    f = _formalize(proj)
    with pytest.raises(ReadingRefused, match="pass it to compare_readings"):
        rd.record_reading(proj, req, _restatement(f["nonce"]))
    b = rd.brief(proj, "restate", req)
    with pytest.raises(ReadingRefused, match="copied the canary"):
        rd.record_reading(proj, req, _restatement(b["nonce"], canary=b["canary"]))
    short = _restatement(b["nonce"])
    short["items"] = short["items"][:1]
    with pytest.raises(ReadingRefused, match=r"missing \['R2'\]"):
        rd.record_reading(proj, req, short)
    blank = _restatement(b["nonce"])
    blank["items"][0]["restatement"] = " "
    with pytest.raises(ReadingRefused, match="empty restatement for R1"):
        rd.record_reading(proj, req, blank)
    req.write_text(REQ + "R3. More.\n")
    with pytest.raises(ReadingRefused, match="earlier version"):
        rd.record_reading(proj, req, _restatement(b["nonce"]))


# --- the gate ---------------------------------------------------------------------------------------------------

def test_gate_is_off_unless_the_person_chose_fresh_readers(proj):
    assert rd.done_reasons(proj, proj / "req.md") == []


def _no_backend(monkeypatch):
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)
    monkeypatch.delenv(jd.KEY_ENV, raising=False)


def _waive(root, answer):
    """Answer the round's waiver question the way the person would (mirrors the ledger tests' ``_answer``)."""
    req = root / "req.md"
    log = QuestionLog(root)
    q = log.ask(rd.WAIVER_KIND, rd.waiver_question(rd.doc_hash(req.read_text())),
                sorted(load_requirements(req).ids), choices=rd.WAIVER_CHOICES)
    log.record_answer(q.id, answer, via="elicitation", elicitation={"action": "accept"})


def test_gate_holds_until_the_person_waives_the_round_without_a_backend(proj, monkeypatch):
    _no_backend(monkeypatch)
    set_choice(proj, "fresh-readers", True)
    (owed,) = rd.done_reasons(proj, proj / "req.md")
    assert owed.startswith("readers-unproven:") and "ask_user" in owed and "kind 'readers-unproven'" in owed
    b = _formalize(proj)
    rd.compare_readings(proj, proj / "m.als", proj / "req.md", [_reading(proj, "r.als", b["nonce"])])
    s = rd.brief(proj, "restate", proj / "req.md")
    rd.record_reading(proj, proj / "req.md", _restatement(s["nonce"]))
    log = QuestionLog(proj)
    log.ask("reading-differs", "May someone approve an expense they own, if others approve it too?", ["R2"])
    log.ask("unclear", "Does 'the approver' mean one person or every approver?", ["R2"])
    (still,) = rd.done_reasons(proj, proj / "req.md")     # readings ran and findings asked: advisory, still owed
    assert still.startswith("readers-unproven:") and "1 comparison(s), 1 restatement(s)" in still
    _waive(proj, rd.WAIVER_YES)
    assert rd.done_reasons(proj, proj / "req.md") == []
    (proj / "req.md").write_text(REQ.replace("is not its owner", "is never one of its owners"))
    (again,) = rd.done_reasons(proj, proj / "req.md")     # an edited document asks again
    assert again.startswith("readers-unproven:")


def test_waiver_no_holds_with_engine_backend_guidance(proj, monkeypatch):
    _no_backend(monkeypatch)
    set_choice(proj, "fresh-readers", True)
    _waive(proj, rd.WAIVER_NO)
    (held,) = rd.done_reasons(proj, proj / "req.md")
    assert held.startswith("readers-unproven:") and repr(rd.WAIVER_NO) in held
    assert "run_fresh_readers" in held and "a new document version asks again" in held


def test_the_waiver_kind_is_a_question_kind_with_a_form_that_fits():
    from deixon_engine.refine.analysis import QUESTION_KINDS, origin_of
    from deixon_engine.refine.questions import check_question_text
    assert rd.WAIVER_KIND in QUESTION_KINDS and origin_of(rd.WAIVER_KIND) == "agent"
    check_question_text(rd.waiver_question("a1b2c3d4e5f60718"), choices=rd.WAIVER_CHOICES)


def test_gate_defaults_on_past_five_requirements_and_a_recorded_choice_wins(proj, monkeypatch):
    _no_backend(monkeypatch)
    (proj / "req.md").write_text("".join(f"R{i}. Requirement {i} holds.\n" for i in range(1, 8)))
    (owed,) = rd.done_reasons(proj, proj / "req.md")         # no choice recorded: on by default
    assert owed.startswith("readers-unproven:")
    set_choice(proj, "fresh-readers", False)
    assert rd.done_reasons(proj, proj / "req.md") == []      # the recorded no wins
    set_choice(proj, "fresh-readers", True)
    (owed,) = rd.done_reasons(proj, proj / "req.md")
    assert owed.startswith("readers-unproven:")


def test_five_requirements_stay_opt_in_six_default_on(proj):
    five = "".join(f"R{i}. Requirement {i} holds.\n" for i in range(1, 6))
    (proj / "req.md").write_text(five)
    assert rd.enabled(proj, proj / "req.md") is False
    assert rd.done_reasons(proj, proj / "req.md") == []
    (proj / "req.md").write_text(five + "R6. Requirement 6 holds.\n")
    assert rd.enabled(proj, proj / "req.md") is True


def test_skill_and_guide_name_the_coded_default_threshold():
    skill = (ROOT / "src" / "deixon_engine" / "skills" / "refine-requirements.md").read_text()
    guide = (ROOT / "docs" / "user-manual" / "egm-and-fresh-readers.md").read_text()
    assert f"past {rd.DEFAULT_ON_OVER} requirements" in skill
    assert f"over {rd.DEFAULT_ON_OVER} requirements" in guide


def test_only_the_requirement_that_differs_in_context_is_reported(tmp_path):
    """R2's two readings differ alone (a set of approvers may hold the owner and someone else), but with R3 (at
    most one approver) read both ways they agree; R1 differs anyway, so the whole models differ. Only R1 is
    reported: without the context, R2 would be too."""
    (tmp_path / "req.md").write_text(REQ + "R3. An expense has at most one approver.\n")
    (tmp_path / "m.als").write_text("""sig Employee {}
sig Expense { owner: set Employee, approver: set Employee }
-- @req R1
fact O { all e: Expense | one e.owner }
-- @req R2
fact NoSelf { all e: Expense | e.approver != e.owner }
-- @req R3
fact L { all e: Expense | lone e.approver }
""")
    b = _formalize(tmp_path)
    r = _reading(tmp_path, "r.als", b["nonce"], r1="all e: Expense | lone e.owner",
                 extra="-- @req R3\nfact L { all e: Expense | lone e.approver }\n")
    out = rd.compare_readings(tmp_path, tmp_path / "m.als", tmp_path / "req.md", [r])
    assert [f["requirement_ids"] for f in out["findings"]] == [["R1"]]


# ------------------------------------------------------------------- mutation rows and replay

HERE = Path(__file__).resolve()
ROOT = Path(__file__).resolve().parents[1]


MUTATIONS = {
    "brief-canary-inserted-into-the-brief": (
        "refine/readings.py",
        '    return {"kind": kind, "nonce": nonce, "brief": body, "canary": f"{CANARY_MARK} {canary}",',
        '    return {"kind": kind, "nonce": nonce, "brief": body + f"\\n{CANARY_MARK} {canary}\\n", "canary": f"{CANARY_MARK} {canary}",',
        "test_formalize_brief_carries_nonce_vocabulary_and_no_canary",
    ),
    "appended-sig-fact-refusal-neutered": (
        "refine/readings.py",
        '    if model.of("sigfact"):',
        '    if model.of("sigfact") and False:   # mutation: an appended sig fact is no longer refused',
        "test_vocabulary_refuses_an_appended_sig_fact",
    ),
    "waiver-answer-never-matches": (
        "refine/readings.py",
        "    q = qs.get(question_id(WAIVER_KIND, text))",
        '    q = qs.get(question_id(WAIVER_KIND, text + " "))   # mutation: the waiver never matches',
        "test_gate_holds_until_the_person_waives_the_round_without_a_backend",
    ),
    "default-on-threshold-off-by-one": (
        "refine/readings.py",
        "    return len(ids) > DEFAULT_ON_OVER",
        "    return len(ids) >= DEFAULT_ON_OVER   # mutation: the default bites one requirement early",
        "test_five_requirements_stay_opt_in_six_default_on",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"brief-canary-inserted-into-the-brief", "appended-sig-fact-refusal-neutered",
                              "waiver-answer-never-matches", "default-on-threshold-off-by-one"}
    assert len(MUTATIONS) == 4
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
