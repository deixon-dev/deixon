"""The ``choices-unconfirmed`` question (step 3b).

The agent tags what the model settles that no requirement states (``@choice name: words``); the
done-gates hold until the person confirms each choice, with the exact ``ask_user`` call. These tests pin:
- the tag parses and the TLA and Alloy lints refuse malformed ones (the lint corpus);
- mechanism: an unconfirmed choice draws one ``choices-unconfirmed`` finding carrying the exact call,
  a recorded yes clears it, any other answer sends the model back, and a reworded question settles nothing;
- parity with ``inputs-confirm``: ``tla_reasons`` and the ``refine_done`` tool report the same reason,
  and the ``done_check`` tool reads answers from root;
- the form fits the size limit and ``ask_user`` takes the kind.
"""

from pathlib import Path

import pytest

from deixon_engine.refine import choices as C
from deixon_engine.refine.analysis import QUESTION_KINDS, analyse_alloy, done
from deixon_engine.refine.behaviour import analyse_tla, requirements_done
from deixon_engine.refine.done import tla_reasons
from deixon_engine.refine.questions import QuestionLog, check_question_text, question_id
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.alloy.text import read_model
from deixon_engine.lints import alloy as AL
from deixon_engine.lints.tla import lint_choice_tags, lint_static
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module, tla_tags

EL = {"action": "accept", "request_id": "t1", "client": "test"}

FETCH = r"""---- MODULE Fetch ----
VARIABLES state

Init == state = "idle"

\* @req R1
\* @choice retries: the desk retries twice
Fetch == /\ state = "idle"
         /\ state' = "done"

\* @saturation
Done == /\ state \in {"done"}
        /\ UNCHANGED state

Next == Fetch \/ Done
Spec == Init /\ [][Next]_state

\* @req R1
TypeOK == state \in {"idle", "done"}
====
"""

DESK = """module desk
-- @req R1
-- @choice retries: the desk retries twice
sig Desk {}
run Witness { some Desk } for 3
"""


def _fetch(tmp_path):
    """The Fetch spec with one declared choice, and its requirements."""
    (tmp_path / "Fetch.tla").write_text(FETCH)
    (tmp_path / "Fetch.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (tmp_path / "requirements.md").write_text("R1. The system fetches the price.\n")
    return tmp_path / "Fetch.tla", tmp_path / "Fetch.cfg", load_requirements(tmp_path / "requirements.md")


def _desk(tmp_path):
    """The Desk model with one declared choice, and its requirements."""
    (tmp_path / "desk.als").write_text(DESK)
    (tmp_path / "requirements.md").write_text("R1. The desk holds crates.\n")
    return tmp_path / "desk.als", tmp_path / "requirements.md"


def _choices_found_tla(mod, cfg, reqs, root=None):
    r = analyse_tla(mod, cfg, reqs, guards=False, falsify=False, root=root)
    return r, [f for f in r.findings if f.kind == C.KIND]


def _answer(root, text, answer, ids):
    log = QuestionLog(root)
    q = log.ask(C.KIND, text, ids, choices=C.CHOICES)
    log.record_answer(q.id, answer, via="elicitation", elicitation=dict(EL))
    return q


# ---------------------------------------------------------------- tags and lint


def test_tags_parse_name_and_words():
    t = tla_tags("\\* @req R1\n\\* @choice retries:  the desk retries   twice\n")
    assert t.choice == [("retries", "the desk retries twice")] and not t.empty()
    assert tla_tags("\\* the old @choice tag\n").choice == []                # only where the tag leads its line
    from deixon_engine.trace.tags import parse_tags
    assert parse_tags("see the old @choice x: y here").choice == []
    assert read_model(DESK).paragraphs[0].tags.choice == [("retries", "the desk retries twice")]


@pytest.mark.parametrize("comment, code", [
    ("\\* @choice retries: the desk retries twice", "TAG-CHOICE-NO-REQ"),
    ("\\* @req R1\n\\* @choice 9x: the desk retries twice", "TAG-CHOICE-NAME"),
    ("\\* @req R1\n\\* @choice retries", "TAG-CHOICE-WORDS"),
    ("\\* @req R1\n\\* @choice retries: " + "x" * 61, "TAG-CHOICE-WORDS"),
    ("\\* @req R1\n\\* @choice retries: state \\in Retries", "TAG-CHOICE-WORDS"),
])
def test_tla_lint_refuses_malformed_choice_tags(tmp_path, comment, code):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @req R1\n\\* @choice retries: the desk retries twice", comment)
    tla.write_text(text)
    assert code in [f.code for f in lint_choice_tags(load_module(tla), load_cfg(cfg))]


def test_tla_lint_one_choice_on_two_steps_needs_the_same_words(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    same = tla.read_text().replace("\\* @saturation\n", "\\* @choice retries: the desk retries twice\n\\* @saturation\n")
    assert "\\* @choice retries: the desk retries twice\n\\* @saturation" in same
    tla.write_text(same)
    assert "TAG-CHOICE-DUPLICATE" not in [f.code for f in lint_choice_tags(load_module(tla), load_cfg(cfg))]
    tla.write_text(same.replace("\\* @choice retries: the desk retries twice\n\\* @saturation",
                                "\\* @choice retries: the desk retries three times\n\\* @saturation"))
    assert "TAG-CHOICE-DUPLICATE" in [f.code for f in lint_choice_tags(load_module(tla), load_cfg(cfg))]


def test_tla_lint_clean_choice_passes_static(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    codes = [f.code for f in lint_static(load_module(tla), load_cfg(cfg), requirement_ids={"R1"})]
    assert not [c for c in codes if c.startswith("TAG-CHOICE")]


@pytest.mark.parametrize("comment, code", [
    ("-- @choice retries: the desk retries twice", "TAG-CHOICE-NO-REQ"),
    ("-- @req R1\n-- @choice 9x: the desk retries twice", "TAG-CHOICE-NAME"),
    ("-- @req R1\n-- @choice retries", "TAG-CHOICE-WORDS"),
    ("-- @req R1\n-- @choice retries: " + "x" * 61, "TAG-CHOICE-WORDS"),
    ("-- @req R1\n-- @choice retries: the desk picks Expense$0", "TAG-CHOICE-WORDS"),
])
def test_alloy_lint_refuses_malformed_choice_tags(comment, code):
    text = DESK.replace("-- @req R1\n-- @choice retries: the desk retries twice", comment)
    assert code in [f.code for f in AL.lint_choice_tags(read_model(text))]


def test_alloy_lint_one_choice_on_two_paragraphs_needs_the_same_words():
    same = DESK + "-- @req R1\n-- @choice retries: the desk retries twice\nfact Again { some Desk }\n"
    assert "TAG-CHOICE-DUPLICATE" not in [f.code for f in AL.lint_choice_tags(read_model(same))]
    diff = same.replace("-- @choice retries: the desk retries twice\nfact Again",
                        "-- @choice retries: the desk retries three times\nfact Again")
    assert "TAG-CHOICE-DUPLICATE" in [f.code for f in AL.lint_choice_tags(read_model(diff))]


def test_alloy_lint_clean_choice_passes_static():
    codes = [f.code for f in AL.lint_static(read_model(DESK), mode="deixon", requirement_ids={"R1"})]
    assert not [c for c in codes if c.startswith("TAG-CHOICE")]


# ---------------------------------------------------------------- mechanism: one question per choice


def test_unanswered_choice_asks_with_the_exact_call_and_the_asked_id_is_the_tags(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    _, found = _choices_found_tla(tla, cfg, reqs, root=tmp_path)
    assert len(found) == 1
    f = found[0]
    assert f.element == "choice retries" and f.requirement_ids == ["R1"]
    text, choices = C.choice_question("retries", "the desk retries twice", "Fetch")
    assert f"ask_user, kind {C.KIND!r}, question {text!r}, choices {choices!r}" in f.detail
    assert "'R1'" in f.detail
    q = QuestionLog(tmp_path).ask(C.KIND, text, ["R1"], choices=choices)
    assert q.id == question_id(C.KIND, text)
    reworded = QuestionLog(tmp_path).ask(C.KIND, "Should the desk retry twice?", ["R1"], choices=choices)
    QuestionLog(tmp_path).record_answer(reworded.id, C.CHOICE_YES, via="elicitation", elicitation=dict(EL))
    _, found = _choices_found_tla(tla, cfg, reqs, root=tmp_path)
    assert len(found) == 1 and "ask them with ask_user" in found[0].detail  # a reworded question settles nothing


@pytest.mark.parametrize("answer, clears", [(C.CHOICE_YES, True), (C.CHOICE_NO, False)])
def test_a_recorded_answer_clears_or_remodels(tmp_path, answer, clears):
    root = tmp_path / ("yes" if clears else "no")
    root.mkdir()
    tla, cfg, reqs = _fetch(root)
    text, _ = C.choice_question("retries", "the desk retries twice", "Fetch")
    _answer(root, text, answer, ["R1"])
    _, found = _choices_found_tla(tla, cfg, reqs, root=root)
    if clears:
        assert found == []
    else:
        assert len(found) == 1 and "remodel Fetch" in found[0].detail


def test_an_empty_choice_draws_no_question_only_the_lint(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    tla.write_text(tla.read_text().replace("@choice retries: the desk retries twice", "@choice retries"))
    _, found = _choices_found_tla(tla, cfg, reqs, root=tmp_path)
    assert found == []
    assert "TAG-CHOICE-WORDS" in [f.code for f in lint_choice_tags(load_module(tla), load_cfg(cfg))]


def test_the_tla_done_gate_counts_a_choices_unconfirmed_finding(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    r, _ = _choices_found_tla(tla, cfg, reqs, root=tmp_path)
    ok, reasons = requirements_done(reqs, r, open_questions=0, unaccepted_scenarios=0)
    assert not ok and any(x.startswith("choices-unconfirmed: choice retries:") for x in reasons)


# ---------------------------------------------------------------- parity: tla_reasons, refine_done, done_check


def test_tla_reasons_and_refine_done_report_the_same_choices_reason(tmp_path):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    note_stateless(str(tmp_path), "choices parity test runs outside a run")
    tla, cfg, _ = _fetch(tmp_path)
    req = str(tmp_path / "requirements.md")
    reasons = tla_reasons(str(tmp_path), str(tla), str(cfg), req)
    chosen = [r for r in reasons if r.startswith("choices-unconfirmed:")]
    assert len(chosen) == 1
    out = tools["refine_done"].fn(root=str(tmp_path), module=str(tla), cfg=str(cfg), requirements=req)
    assert chosen[0] in out["reasons"]
    text, _ = C.choice_question("retries", "the desk retries twice", "Fetch")
    _answer(tmp_path, text, C.CHOICE_YES, ["R1"])
    out2 = tools["refine_done"].fn(root=str(tmp_path), module=str(tla), cfg=str(cfg), requirements=req)
    assert not [r for r in out2["reasons"] if r.startswith("choices-unconfirmed:")]
    assert not [r for r in tla_reasons(str(tmp_path), str(tla), str(cfg), req)
                if r.startswith("choices-unconfirmed:")]


def test_the_alloy_done_gate_counts_a_choices_unconfirmed_finding(tmp_path):
    model, reqs = _desk(tmp_path)
    report = analyse_alloy(model, reqs, root=tmp_path)
    found = [f for f in report.findings if f.kind == C.KIND]
    assert len(found) == 1 and found[0].element == "choice retries"
    ok, reasons = done(report, 0)
    assert not ok and any(x.startswith("choices-unconfirmed: choice retries:") for x in reasons)


def test_done_check_reads_answers_from_root(tmp_path):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    note_stateless(str(tmp_path), "choices tool test runs outside a run")
    model, reqs = _desk(tmp_path)
    out = tools["done_check"].fn(model=str(model), requirements=str(reqs), root=str(tmp_path))
    chosen = [r for r in out["reasons"] if r.startswith("choices-unconfirmed:")]
    assert len(chosen) == 1 and "ask_user" in chosen[0]
    text, _ = C.choice_question("retries", "the desk retries twice", "sig Desk")
    _answer(tmp_path, text, C.CHOICE_YES, ["R1"])
    out2 = tools["done_check"].fn(model=str(model), requirements=str(reqs), root=str(tmp_path))
    assert not [r for r in out2["reasons"] if r.startswith("choices-unconfirmed:")]


# ---------------------------------------------------------------- the form and the tool


def test_the_longest_question_fits_the_form():
    from deixon_engine.refine.inputs import DESCRIPTION_LIMIT
    check_question_text(C.choice_question("retries", "x" * DESCRIPTION_LIMIT, "Fetch")[0], "", None, C.CHOICES)


def test_ask_user_takes_the_kind():
    assert C.KIND in QUESTION_KINDS


def test_the_question_and_choices_read_as_planned():
    text, choices = C.choice_question("retries", "the desk retries twice", "Fetch")
    assert text == 'Fetch settles retries as "the desk retries twice", which no requirement states. Keep it?'
    assert choices == ["Yes, keep it", "No — change it (say how)"]
    assert C.CHOICES == choices
