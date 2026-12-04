"""The ``unknown-input`` question.

The agent tags a step that depends on an outside outcome (``@input name: words``); analyse_behaviour asks what
happens when it is unavailable, with a fixed question whose id the tag determines; the done gate holds until the
answer is modelled (Stop or Wait: a firing ``@unknown name`` step; Go ahead: none). These tests pin:
- the tags parse and the lint refuses misplaced or unreadable ones;
- mechanism 1: the tagged pool and loans fixtures yield exactly one question per input,
  and nothing else but the pool's one clock question (its R4 is timed); untagged, both specs analyse and
  export exactly as before (control), the clock question excepted on both sides;
- mechanism 2: each answer class against each spec shape;
- mechanism 3: answers count from elicitation and from the driver envelope; pinned, a hand-written answer does not;
- the form fits the size limit and ``ask_user`` takes the kind.
"""

import json
import shutil
from dataclasses import asdict
from pathlib import Path

import pytest

from deixon_engine.refine import inputs as I
from deixon_engine.refine.behaviour import analyse_tla, requirements_done
from deixon_engine.refine.questions import QuestionLog, check_question_text
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.refine.scenarios import export_scenarios
from deixon_engine.lints.tla import lint_input_tags
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module, tla_tags

FIX = Path(__file__).parent / "fixtures" / "refine_tagged"
POOL = Path(__file__).parent.parent / "examples" / "pool"        # the shipped example (same files the blog shows)
LOANS = Path(__file__).parent / "fixtures" / "loans"
EL = {"action": "accept", "request_id": "t1", "client": "test"}

FETCH = r"""---- MODULE Fetch ----
VARIABLES state

Init == state = "idle"

\* @req R1
\* @input price: the price service
Fetch == /\ state = "idle"
         /\ state' = "done"
{branch}
\* @saturation
Done == /\ state \in {{"done", "failed"}}
        /\ UNCHANGED state

Next == Fetch \/ Done{disjunct}
Spec == Init /\ [][Next]_state

\* @req R1
TypeOK == state \in {{"idle", "done", "failed"}}
====
"""
BRANCH = r"""
\* @req R1
\* @unknown price
FetchFails == /\ state = {guard}
              /\ state' = "failed"
"""


def _fetch(tmp_path, branch=None):
    """The Fetch spec: no branch, a firing one (``"fires"``) or a dead one (``"dead"``)."""
    guard = {"fires": '"idle"', "dead": '"nowhere"'}.get(branch)
    text = FETCH.format(branch=BRANCH.format(guard=guard) if guard else "",
                        disjunct=" \\/ FetchFails" if guard else "")
    (tmp_path / "Fetch.tla").write_text(text)
    (tmp_path / "Fetch.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (tmp_path / "requirements.md").write_text("R1. The system fetches the price.\n")
    return tmp_path / "Fetch.tla", tmp_path / "Fetch.cfg", load_requirements(tmp_path / "requirements.md")


def _inputs_found(mod, cfg, reqs, root=None):
    r = analyse_tla(mod, cfg, reqs, guards=False, falsify=False, root=root)
    return r, [f for f in r.findings if f.kind == I.KIND]


def _answer(root, words, answer):
    log = QuestionLog(root)
    q = log.ask(I.KIND, I.question_text(words), ["R1"], choices=I.CHOICES)
    log.record_answer(q.id, answer, via="elicitation", elicitation=dict(EL))
    return q


# ---------------------------------------------------------------- tags and lint


def test_tags_parse_name_and_words_and_unknown():
    t = tla_tags("\\* @req R1\n\\* @input dbconnect:  opening a new   connection\n\\* @unknown dbconnect\n")
    assert t.input == [("dbconnect", "opening a new connection")] and t.unknown == ["dbconnect"] and not t.empty()
    assert tla_tags("\\* the old @input tag\n").input == []                    # only where the tag leads its line
    from deixon_engine.trace.tags import parse_tags
    assert parse_tags("see the old @input x: y here").input == []          # parse_tags itself checks the lead


@pytest.mark.parametrize("comment, code", [
    ("\\* @input price: the price service", "TAG-INPUT-NO-REQ"),
    ("\\* @req R1\n\\* @input 9x: the price service", "TAG-INPUT-NAME"),
    ("\\* @req R1\n\\* @input price", "TAG-INPUT-WORDS"),
    ("\\* @req R1\n\\* @input price: " + "x" * (I.DESCRIPTION_LIMIT + 1), "TAG-INPUT-WORDS"),
    ("\\* @req R1\n\\* @input price: state \\in Prices", "TAG-INPUT-WORDS"),
])
def test_lint_refuses_misplaced_or_unreadable_inputs(tmp_path, comment, code):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @req R1\n\\* @input price: the price service", comment)
    tla.write_text(text)
    assert code in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]


def test_lint_one_input_on_two_steps_needs_the_same_words(tmp_path):
    tla, cfg, _ = _fetch(tmp_path, "fires")
    same = tla.read_text().replace("\\* @unknown price\n", "\\* @unknown price\n\\* @input price: the price service\n")
    tla.write_text(same)
    assert lint_input_tags(load_module(tla), load_cfg(cfg)) == []
    tla.write_text(same.replace("\\* @unknown price\n\\* @input price: the price service",
                                "\\* @unknown price\n\\* @input price: another service"))
    assert [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))] == ["TAG-INPUT-DUPLICATE"]


def test_lint_unknown_must_name_an_input_and_sit_on_a_next_step_with_req(tmp_path):
    tla, cfg, _ = _fetch(tmp_path, "fires")
    text = tla.read_text()
    tla.write_text(text.replace("\\* @unknown price", "\\* @unknown nothing"))
    assert "TAG-UNKNOWN-NO-INPUT" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]
    tla.write_text(text.replace("Next == Fetch \\/ Done \\/ FetchFails", "Next == Fetch \\/ Done"))
    assert "TAG-UNKNOWN-PLACE" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]
    tla.write_text(text.replace("\\* @req R1\n\\* @unknown price", "\\* @unknown price"))
    assert "TAG-UNKNOWN-PLACE" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]
    tla.write_text(text)
    assert lint_input_tags(load_module(tla), load_cfg(cfg)) == []


# ---------------------------------------------------------------- mechanism 1: one question per input, and no other


@pytest.mark.parametrize("name, module, expected", [
    ("pool", "Pool", {"input dbconnect": ["AcquireCreate"], "input replace": ["Tick"]}),
    ("loans", "Loans", {"input role": ["Approve", "Reject"], "input issuance": ["Issue"]}),
])
def test_the_tagged_examples_ask_once_per_input_and_nothing_else(name, module, expected):
    d = FIX / name
    _, found = _inputs_found(d / f"{module}.tla", d / f"{module}.cfg", load_requirements(d / "requirements.md"))
    clock = [f for f in found if f.element == "inputs"]
    found = [f for f in found if f.element != "inputs"]
    assert sorted(f.element for f in found) == sorted(expected)
    # step 7: the pool requirements are timed (R4 "immediately"), so they draw the one clock question as well
    if name == "pool":
        assert len(clock) == 1 and clock[0].requirement_ids == ["R4"]
        assert I.CLOCK_QUESTION in clock[0].detail
    else:
        assert clock == []
    if name == "loans":                       # one input on two steps carries both steps' requirement ids
        assert next(f for f in found if f.element == "input role").requirement_ids == \
            ["R2", "R3", "R4", "R5", "R9", "R6"]
    for f in found:
        acts = expected[f.element]
        assert f.detail.startswith(" and ".join(acts) + (" depend on " if len(acts) > 1 else " depends on "))
        words = dict((n, w) for n, w, _, _ in I.inputs(load_module(d / f"{module}.tla")))[f.element[6:]]
        assert repr(I.question_text(words)) in f.detail and repr(I.CHOICES) in f.detail


@pytest.mark.parametrize("name, module, src", [("pool", "Pool", POOL), ("loans", "Loans", LOANS)])
def test_control_untagged_the_examples_analyse_and_export_exactly_as_before(name, module, src, tmp_path):
    from conftest import copy_with_local_steps
    d = copy_with_local_steps(FIX / name, module, tmp_path)            # step 5: the steps without an input say @local
    tagged, _ = _inputs_found(d / f"{module}.tla", d / f"{module}.cfg", load_requirements(d / "requirements.md"))
    plain, none = _inputs_found(src / f"{module}.tla", src / f"{module}.cfg", load_requirements(src / "requirements.md"))
    clocked = lambda fs: [asdict(f) for f in fs if f.kind == I.KIND and f.element == "inputs"]
    assert [f for f in none if f.element != "inputs"] == []
    # step 7: the clock question reads the requirements, not the tags, so both sides carry it identically
    assert clocked(plain.findings) == clocked(tagged.findings)
    assert (clocked(plain.findings) != []) == (name == "pool")
    # step 3: untagged, the one difference is the inputs-undeclared reason (tagged specs never give it)
    assert [f.kind for f in plain.findings].count(I.UNDECLARED) == 1
    assert I.UNDECLARED not in [f.kind for f in tagged.findings]
    # step 4: the tagged spec also asks the person to confirm its list (inputs-confirm); untagged, nothing to confirm
    assert I.CONFIRM not in [f.kind for f in plain.findings]
    assert [asdict(f) for f in plain.findings if f.kind != I.UNDECLARED and f.element != "inputs"] == \
        [asdict(f) for f in tagged.findings if f.kind not in (I.KIND, I.CONFIRM)]
    assert [asdict(s) for s in export_scenarios(src / f"{module}.tla", src / f"{module}.cfg")] == \
        [asdict(s) for s in export_scenarios(d / f"{module}.tla", d / f"{module}.cfg")]


# ---------------------------------------------------------------- mechanism 2: each answer against each spec shape


def test_unanswered_asks_with_the_exact_question_and_the_asked_id_is_the_tags(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    assert len(found) == 1 and "unavailable" in found[0].detail
    q = QuestionLog(tmp_path).ask(I.KIND, I.question_text("the price service"), ["R1"], choices=I.CHOICES)
    assert q.id == I.input_question_id("the price service")
    reworded = QuestionLog(tmp_path).ask(I.KIND, "What if the price service is down?", ["R1"], choices=I.CHOICES)
    QuestionLog(tmp_path).record_answer(reworded.id, I.STOP, via="elicitation", elicitation=dict(EL))
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    assert len(found) == 1 and "ask the person" in found[0].detail          # a reworded question settles nothing


@pytest.mark.parametrize("answer, branch, blocked", [
    (I.STOP, None, "no step models it"),
    (I.STOP, "fires", None),
    (I.STOP, "dead", "never fires"),
    (I.WAIT, None, "no step models it"),
    (I.WAIT, "fires", None),
    (I.PROCEED, None, None),
    (I.PROCEED, "fires", "remove the @unknown price step"),
    ("retry three times, then stop", None, "no step models it"),
    ("retry three times, then stop", "fires", None),
])
def test_each_answer_against_each_spec_shape(tmp_path, answer, branch, blocked):
    tla, cfg, reqs = _fetch(tmp_path, branch)
    _answer(tmp_path, "the price service", answer)
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    if blocked is None:
        assert found == []
    else:
        assert len(found) == 1 and blocked in found[0].detail


def test_a_branch_with_no_complete_run_cannot_be_shown_to_fire():
    from deixon_engine.refine.behaviour import fires

    class Run:
        def __init__(self, complete, coverage):
            self.complete, self.coverage = complete, coverage
    assert fires([Run(False, {"A": (1, 1)})], "A") is None
    assert fires([Run(True, {"A": (0, 0)})], "A") is False
    assert fires([Run(True, {"A": (0, 0)}), Run(True, {"A": (1, 2)})], "A") is True
    assert fires([Run(True, {})], "A") is None


def test_the_done_gate_counts_an_unknown_input_finding(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    r, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    ok, reasons = requirements_done(reqs, r, open_questions=0, unaccepted_scenarios=0)
    assert not ok and any(x.startswith("unknown-input: input price:") for x in reasons)


def test_the_branch_gets_its_own_acceptance_scenario(tmp_path):
    tla, cfg, _ = _fetch(tmp_path, "fires")
    assert "FetchFails" in [s.action for s in export_scenarios(tla, cfg)]


# ---------------------------------------------------------------- mechanism 3: where an answer may come from


def test_pinned_a_hand_written_answer_does_not_count_and_the_envelope_does(tmp_path, monkeypatch):
    from deixon_engine.driver.envelope import canonical, driver_provenance, envelope_path, validate_payload
    from deixon_engine.driver.keys import keygen, sign_bytes
    tla, cfg, reqs = _fetch(tmp_path, "fires")
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k:{pub}")
    log = QuestionLog(tmp_path)
    q = log.ask(I.KIND, I.question_text("the price service"), ["R1"], choices=I.CHOICES)
    with log.path.open("a") as f:                                           # a dev bot writes the answer itself
        f.write(json.dumps({"event": "answered", "id": q.id, "answer": I.STOP, "via": "elicitation",
                            "elicitation": dict(EL), "at": 1.0}) + "\n")
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    assert len(found) == 1 and "ask the person" in found[0].detail
    shutil.copy(log.path, tmp_path / "keep.jsonl")
    log.path.write_text((tmp_path / "keep.jsonl").read_text().splitlines()[0] + "\n")    # drop the forgery
    payload = validate_payload({"driver": {"id": "requirements-bot"}, "free": {q.id: I.STOP}})
    p = envelope_path(tmp_path)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": "k"}))
    log.record_answer(q.id, I.STOP, via="driver-envelope", elicitation=driver_provenance(tmp_path))
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    assert found == []


# ---------------------------------------------------------------- the form and the tool


def test_the_longest_question_fits_the_form():
    check_question_text(I.question_text("x" * I.DESCRIPTION_LIMIT), "", None, I.CHOICES)


def test_ask_user_takes_the_kind():
    from deixon_engine.refine.analysis import QUESTION_KINDS
    assert I.KIND in QUESTION_KINDS


def test_the_question_and_choices_read_as_planned():
    assert I.question_text("the price service") == "If the price service is unavailable or fails, what should happen?"
    assert I.CHOICES == ["Stop and tell the caller", "Wait until it is back", "Go ahead anyway",
                         "None — I need to discuss"]
    assert [I.answer_class(c) for c in I.CHOICES] == ["stop", "wait", "proceed", "other"]


def test_the_tools_read_answers_from_root(tmp_path):
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    tla, cfg, _ = _fetch(tmp_path, "fires")
    req = str(tmp_path / "requirements.md")
    _answer(tmp_path, "the price service", I.STOP)
    done = tools["refine_done"].fn(root=str(tmp_path), module=str(tla), cfg=str(cfg), requirements=req)
    assert not any(r.startswith("unknown-input") for r in done["reasons"]), done
    beh = tools["analyse_behaviour"].fn(module=str(tla), cfg=str(cfg), requirements=req, root=str(tmp_path))
    assert not [f for f in beh["findings"] if f["kind"] == I.KIND]
    asked = tools["analyse_behaviour"].fn(module=str(tla), cfg=str(cfg), requirements=req)
    assert [f["element"] for f in asked["findings"] if f["kind"] == I.KIND] == ["input price"]


# ---------------------------------------------------------------- actor steps: one confirmation, no per-step question


def test_lint_suggests_actor_for_initiation_words(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @input price: the price service",
                                   "\\* @input price: client requests statements")
    tla.write_text(text)
    assert "TAG-INPUT-ACTOR" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]


def test_lint_stays_silent_when_the_outcome_can_vary(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @input price: the price service",
                                   "\\* @input price: statements arrive corrupted half the time")
    tla.write_text(text)
    codes = [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]
    assert "TAG-INPUT-ACTOR" not in codes and codes == []


def test_lint_actor_needs_req_and_one_word(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    base = tla.read_text().replace("\\* @req R1\n\\* @input price: the price service", "\\* @actor client")
    tla.write_text(base)
    assert "TAG-ACTOR-NO-REQ" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]
    tla.write_text(base.replace("\\* @actor client", "\\* @req R1\n\\* @actor 9x"))
    assert "TAG-ACTOR-NAME" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]


def test_actor_steps_draw_one_confirmation_and_no_unknown_input(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    # @req and @actor on separate lines: the standard style, merged across comments
    text = tla.read_text().replace("\\* @input price: the price service", "\\* @actor client")
    tla.write_text(text)
    r = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    kinds = [f.kind for f in r.findings]
    assert I.KIND not in kinds and I.UNDECLARED not in kinds
    confirms = [f for f in r.findings if f.kind == I.CONFIRM]
    assert len(confirms) == 1 and "Fetch (client)" in confirms[0].detail
    assert confirms[0].requirement_ids == ["R1"]
    mod = load_module(tla)
    text, choices = I.actor_question(mod)
    q = QuestionLog(tmp_path).ask(I.CONFIRM, text, ["R1"], choices=choices)
    QuestionLog(tmp_path).record_answer(q.id, I.ACTOR_YES, via="elicitation", elicitation=dict(EL))
    r2 = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    assert I.CONFIRM not in [f.kind for f in r2.findings]


# ---------------------------------------------------------------- step 7: the clock question


TIMED = ("R1. The borrower returns the crate within 3 days.\n"
         "R2. The desk confirms promptly.\n")


def _timed(tmp_path, requirements=TIMED, tag="\\* @local: the steps use nothing outside"):
    """The Fetch spec with timed requirements and a step tag of our choosing."""
    tla, cfg, _ = _fetch(tmp_path)
    (tmp_path / "requirements.md").write_text(requirements)
    tla.write_text(tla.read_text().replace("\\* @input price: the price service", tag))
    return tla, cfg, load_requirements(tmp_path / "requirements.md")


def test_timed_requirements_ask_who_measures_the_times(tmp_path):
    tla, cfg, reqs = _timed(tmp_path)
    r = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    found = [f for f in r.findings if f.kind == I.KIND]
    assert len(found) == 1
    assert found[0].requirement_ids == ["R1", "R2"]
    assert "'what measures these times, and who must meet them?'" in found[0].detail
    assert "'R1', 'R2'" in found[0].detail
    assert found[0].element == "inputs"


def test_the_clock_question_goes_quiet_once_a_clock_is_tagged(tmp_path):
    tla, cfg, reqs = _timed(tmp_path, tag="\\* @input clock: the wall clock")
    _, found = _inputs_found(tla, cfg, reqs, root=tmp_path)
    assert [f.element for f in found] == ["input clock"]


def test_untimed_requirements_ask_no_clock_question(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    r = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    assert I.CLOCK_QUESTION not in " ".join(f.detail for f in r.findings)


def test_an_outside_party_in_a_timed_sentence_still_asks_about_the_clock(tmp_path):
    tla, cfg, reqs = _timed(tmp_path, "R1. The courier service answers instantly.\n", "\\* @actor courier")
    r = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    found = [f for f in r.findings if f.kind == I.KIND]
    assert len(found) == 1 and found[0].requirement_ids == ["R1"]


@pytest.mark.parametrize("sentence, timed", [
    ("R1. The hold lasts within 3 days of the request.\n", True),
    ("R1. The hold lasts within 30 minutes.\n", True),
    ("R1. The hold lasts within a day.\n", True),
    # bare "within" names no time (see the _TIMING comment): stays silent
    ("R1. The desk operates within the building.\n", False),
    ("R1. The hold stays within budget.\n", False),
    # bare "after" is sequencing, not timing (see the _TIMING comment): stays silent
    ("R1. The hold ends after the request.\n", False),
    ("R1. The hold lasts for 2 hours.\n", True),
    ("R1. The hold lasts for 1 day.\n", True),
    ("R1. The desk confirms promptly.\n", True),
    ("R1. The desk confirms instantly.\n", True),
    ("R1. The desk confirms immediately.\n", True),
    ("R1. The system fetches the price.\n", False),
    ("R1. The afternoon shift hands over the desk.\n", False),
])
def test_timed_requirements_scan_each_timing_word(tmp_path, sentence, timed):
    (tmp_path / "requirements.md").write_text(sentence)
    assert I.timed_requirements(load_requirements(tmp_path / "requirements.md")) == (["R1"] if timed else [])


def test_a_recorded_clock_answer_clears_the_question(tmp_path):
    tla, cfg, reqs = _timed(tmp_path)
    log = QuestionLog(tmp_path)
    q = log.ask(I.KIND, I.CLOCK_QUESTION, ["R1", "R2"])
    r = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    assert len([f for f in r.findings if f.kind == I.KIND]) == 1
    log.record_answer(q.id, "No clock measures these; best effort", via="elicitation", elicitation=dict(EL))
    r2 = analyse_tla(tla, cfg, reqs, guards=False, falsify=False, root=tmp_path)
    assert [f for f in r2.findings if f.kind == I.KIND] == []


def test_lint_stays_silent_when_a_choice_names_its_outcome(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @input price: the price service",
                                   "\\* @input pick: operator chooses retry count")
    tla.write_text(text)
    assert "TAG-INPUT-ACTOR" not in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]


def test_lint_still_flags_a_bare_choice(tmp_path):
    tla, cfg, _ = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @input price: the price service",
                                   "\\* @input pick: client chooses to retry")
    tla.write_text(text)
    assert "TAG-INPUT-ACTOR" in [f.code for f in lint_input_tags(load_module(tla), load_cfg(cfg))]


def test_summary_reports_an_actor_only_claim(tmp_path):
    tla, cfg, reqs = _fetch(tmp_path)
    text = tla.read_text().replace("\\* @input price: the price service", "\\* @actor courier")
    tla.write_text(text)
    mod = load_module(tla)
    assert I.summary(mod, tmp_path) == {
        "actors": [{"who": "courier", "steps": ["Fetch"], "requirement_ids": ["R1"]}], "confirmed": None}
    text, choices = I.actor_question(mod)
    q = QuestionLog(tmp_path).ask(I.CONFIRM, text, ["R1"], choices=choices)
    QuestionLog(tmp_path).record_answer(q.id, I.ACTOR_YES, via="elicitation", elicitation=dict(EL))
    assert I.summary(mod, tmp_path)["confirmed"] == {"id": q.id, "answer": I.ACTOR_YES}
