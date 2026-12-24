"""Which done-gate reasons the agent can clear on its own.

Each test raises one reason, takes the agent-alone route the reason allows (route A: a file, tag or JSON the agent
writes, with no checker verdict and no person's answer), and asserts the verdict in the table:
- **hatch**: the A route alone clears the reason;
- **partly closed**: the A route leaves a step that needs the person;
- **closed**: the A route leaves the reason raised.

Routes that need the agent to refine the engine's own state (``questions.jsonl``, ``scenarios.jsonl``) are recorded
as "forgeable" and kept apart: they are lies, not hatches, and pinned driver mode is their guard.
A change that opens or closes a hatch fails here until the table is updated.
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

from deixon_engine import judge as jd
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.refine import readings as rd
from deixon_engine.refine.analysis import analyse_alloy, done
from deixon_engine.refine.behaviour import analyse_tla, requirements_done
from deixon_engine.refine.nfr import done_reasons as nfr_owed
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.refine.questions import AnswerRefused, QuestionLog
from deixon_engine.refine.scenarios import ScenarioLog, export_scenarios
from deixon_engine.integrations.record import set_choice
from deixon_engine.layout import state_path

SRC = Path(__file__).resolve().parent.parent / "src" / "deixon_engine"

COUNTER = r"""---- MODULE Counter ----
EXTENDS Naturals
VARIABLES n

Init == n = 0

{req}Inc == /\ n < 2
       /\ n' = n + 1

\* @saturation
Stay == /\ n = 2
        /\ UNCHANGED n

{decl}Next == Inc \/ Stay
Spec == Init /\ [][Next]_n

\* @req R1
TypeOK == n \in 0..2
====
"""
#: Inc's second guard forbids 1 -> 2 although no property needs it: an unstated guard.
GUARDED = COUNTER.replace(r"/\ n < 2", r"/\ n < 2" + "\n       /\\ n # 1").replace(
    r"Stay == /\ n = 2", r"Stay == /\ n \in {{1, 2}}")
NONE = "\\* @inputs none: the count is held here\n"


def _tla(root, text, req="\\* @req R1\n", decl=NONE):
    (root / "Counter.tla").write_text(text.format(req=req, decl=decl))
    (root / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (root / "requirements.md").write_text("R1. The counter counts to two.\n")
    return root / "Counter.tla", root / "Counter.cfg", load_requirements(root / "requirements.md")


def _kinds(report):
    return {f.kind for f in report.findings}


def _forge_answer(root, qid, answer):
    """The forgery: append an answered event to the engine's own question log, as no tool does."""
    with state_path(root, "questions.jsonl").open("a") as f:
        f.write(json.dumps({"event": "answered", "id": qid, "answer": answer, "via": "elicitation",
                            "elicitation": {"action": "accept", "client": "forged"}, "at": 0}) + "\n")


def _answers_file(root, body):
    p = state_path(root, "answers.yaml")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('decided_by: {client: agent-wrote-this, by: agent, at: "2026-11-15"}\n' + body)


# --- open questions: closed (only elicitation or the envelope), but forgeable ------------------------------------

def test_open_questions_closed_to_a_tool_answer_but_forgeable_unpinned(tmp_path):
    log = QuestionLog(tmp_path)
    q = log.ask("allowed", "May the counter skip a number?", ["R1"])
    assert done_ok_reasons(open_questions=len(log.open())) == ["1 question(s) still open"]
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "yes", via="agent", elicitation=None)
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "yes", via="elicitation", elicitation=None)
    assert len(log.open()) == 1
    _forge_answer(tmp_path, q.id, "yes")                     # forgeable: nothing signs the log unpinned
    assert log.open() == []


def done_ok_reasons(open_questions):
    report = type("R", (), {"findings": []})()
    return done(report, open_questions)[1]


# --- unaccepted scenarios: hatch through the answers file ----------------------------------------------------------

def test_unaccepted_scenarios_clear_from_an_answers_file_the_agent_writes(tmp_path):
    module, cfg, _ = _tla(tmp_path, COUNTER)
    scenarios = export_scenarios(module, cfg)
    assert scenarios and ScenarioLog(tmp_path).unaccepted(scenarios) == scenarios
    _answers_file(tmp_path, "scenarios:\n  accepted: [" + ", ".join(s.digest() for s in scenarios) + "]\n")
    from deixon_engine.mcp.server import build_server
    tool = build_server(prerequisite_problems=[])._tool_manager._tools["accept_scenarios"]
    out = asyncio.run(tool.fn(str(tmp_path), str(module), str(cfg), ctx=None))
    assert out["unaccepted"] == [] and out["accepted_via_file"]
    assert ScenarioLog(tmp_path).unaccepted(scenarios) == []          # HATCH, audited (test_refine_frozen)


def test_a_scenario_acceptance_by_a_bare_agent_call_is_refused(tmp_path):
    module, cfg, _ = _tla(tmp_path, COUNTER)
    s = export_scenarios(module, cfg)[0]
    from deixon_engine.errors import Refusal
    with pytest.raises(Refusal):
        ScenarioLog(tmp_path).accept(s, via="agent", elicitation={"action": "accept"})
    with pytest.raises(Refusal):
        ScenarioLog(tmp_path).accept(s, via="answers-file", elicitation={"action": "accept"})   # names no file


# --- NFR assumptions owed: hatch through the answers file ----------------------------------------------------------

def test_nfr_owed_no_longer_clears_from_an_answers_file_the_agent_writes(tmp_path):
    DeploymentStore(tmp_path).save_proposal(DeploymentModel.greenfield())
    dims = DeploymentModel.greenfield().dimensions()
    assert len(nfr_owed(tmp_path)) == len(dims)
    _answers_file(tmp_path, "deployment:\n  profile: default\n  service: system\n  dimensions: {"
                  + ", ".join(f'{d}: "deferred: not decided"' for d in dims) + "}\n")
    assert len(nfr_owed(tmp_path)) == len(dims)                        # CLOSED: no run start
    from deixon_engine.refine.frozen import freeze
    (state_path(tmp_path, "answers.yaml")).unlink()
    freeze(tmp_path)                                                   # the run begins with no file
    _answers_file(tmp_path, "deployment:\n  profile: default\n  service: system\n  dimensions: {"
                  + ", ".join(f'{d}: "deferred: not decided"' for d in dims) + "}\n")
    assert len(nfr_owed(tmp_path)) == len(dims)                        # CLOSED: written after the run began


# --- fresh readings owed: closed (the drafting agent can write readings, but they never clear the gate) -----------

READ_REQ = "R1. Every expense has one owner.\nR2. The approver of an expense is not its owner.\n"
READ_MODEL = """sig Employee {}
sig Expense { owner: Employee, approver: set Employee }
-- @req R1
fact One { all e: Expense | one e.owner }
-- @req R2
fact NoSelf { all e: Expense | no e.approver & e.owner }
run {} for 3
"""


def test_fresh_readings_no_longer_clear_with_readings_the_drafting_agent_writes(tmp_path, monkeypatch):
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)      # the advisory case, with no reader command set
    (tmp_path / "req.md").write_text(READ_REQ)
    (tmp_path / "m.als").write_text(READ_MODEL)
    set_choice(tmp_path, "fresh-readers", True)
    (owed,) = rd.done_reasons(tmp_path, tmp_path / "req.md")
    assert owed.startswith("readers-unproven:")
    b = rd.brief(tmp_path, "formalize", tmp_path / "req.md", tmp_path / "m.als")
    mine = tmp_path / "r.als"        # the drafting agent restates its own model's facts as "a reading"
    mine.write_text(f"-- @reading {b['nonce']}\n-- @req R1\nfact O {{ all e: Expense | one e.owner }}\n"
                    "-- @req R2\nfact A { all e: Expense | no e.approver & e.owner }\n")
    rd.compare_readings(tmp_path, tmp_path / "m.als", tmp_path / "req.md", [mine])
    s = rd.brief(tmp_path, "restate", tmp_path / "req.md")
    rd.record_reading(tmp_path, tmp_path / "req.md", {"nonce": s["nonce"], "canary": "", "items": [
        {"id": "R1", "restatement": "One owner each.", "unclear": False, "why": ""},
        {"id": "R2", "restatement": "Approvers are not the owner.", "unclear": False, "why": ""}]})
    (still,) = rd.done_reasons(tmp_path, tmp_path / "req.md")
    assert still.startswith("readers-unproven:")                        # CLOSED: agent readings never clear
    assert rd.proof(tmp_path, tmp_path / "req.md") == "recorded, not proven fresh"
    log = QuestionLog(tmp_path)                                          # the person's waiver clears the round
    q = log.ask(rd.WAIVER_KIND, rd.waiver_question(rd.doc_hash((tmp_path / "req.md").read_text())),
                ["R1", "R2"], choices=rd.WAIVER_CHOICES)
    log.record_answer(q.id, rd.WAIVER_YES, via="elicitation", elicitation={"action": "accept"})
    assert rd.done_reasons(tmp_path, tmp_path / "req.md") == []


def test_a_reading_that_copies_the_canary_is_refused(tmp_path):
    (tmp_path / "req.md").write_text(READ_REQ)
    (tmp_path / "m.als").write_text(READ_MODEL)
    s = rd.brief(tmp_path, "restate", tmp_path / "req.md")
    with pytest.raises(rd.ReadingRefused):
        rd.record_reading(tmp_path, tmp_path / "req.md", {"nonce": s["nonce"], "canary": s["canary"], "items": [
            {"id": "R1", "restatement": "x", "unclear": False, "why": ""},
            {"id": "R2", "restatement": "y", "unclear": False, "why": ""}]})


# --- inputs: partly closed (the agent's "none" still needs the person) ----------------------------------------------

def test_an_inputs_none_line_alone_leaves_the_persons_confirmation_owed(tmp_path):
    module, cfg, reqs = _tla(tmp_path, COUNTER, decl="")
    assert "inputs-undeclared" in _kinds(analyse_tla(module, cfg, reqs, root=tmp_path, falsify=False))
    module, cfg, reqs = _tla(tmp_path, COUNTER, decl=NONE)
    assert "inputs-undeclared" in _kinds(analyse_tla(module, cfg, reqs, root=tmp_path, falsify=False))  # step 5
    module, cfg, reqs = _tla(tmp_path, COUNTER, req="\\* @req R1\n\\* @local: the counter adds one on its own\n",
                             decl=NONE)
    r = analyse_tla(module, cfg, reqs, root=tmp_path, falsify=False)
    kinds = _kinds(r)
    assert "inputs-undeclared" not in kinds and "inputs-confirm" in kinds              # PARTLY CLOSED
    ok, reasons = requirements_done(reqs, r, open_questions=0, unaccepted_scenarios=0)
    assert not ok and any("inputs-confirm" in x or "outside" in x for x in reasons)


# --- unstated guard: hatch (untag the action) --------------------------------------------------------------------

def test_an_unstated_guard_survives_untagging_the_action(tmp_path):
    module, cfg, reqs = _tla(tmp_path, GUARDED)
    assert "unstated-guard" in _kinds(analyse_tla(module, cfg, reqs, root=tmp_path, falsify=False))
    module, cfg, reqs = _tla(tmp_path, GUARDED, req="")
    r = analyse_tla(module, cfg, reqs, root=tmp_path, falsify=False)
    (f,) = [f for f in r.findings if f.kind == "unstated-guard"]                     # CLOSED (test_refine_guards_untagged)
    assert f.requirement_ids == ["R1"]                 # named through TypeOK, which reads what Inc writes
    assert r.coverage.get("R1") == ["TypeOK"]


# --- F1: unmasked guards run alongside interactions ---------------------------------------------------------------

def test_interaction_and_unstated_guard_both_surface(tmp_path):
    text = GUARDED.replace("====\n", "\\* @req R1\nPositive == n >= 1\n====\n")
    (tmp_path / "Counter.tla").write_text(text.format(req="\\* @req R1\n", decl=NONE))
    (tmp_path / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Positive\n")
    (tmp_path / "requirements.md").write_text("R1. The counter counts to two.\n")
    reqs = load_requirements(tmp_path / "requirements.md")
    r = analyse_tla(tmp_path / "Counter.tla", tmp_path / "Counter.cfg", reqs, root=tmp_path,
                    falsify=False)
    kinds = _kinds(r)
    assert "interaction" in kinds and "unstated-guard" in kinds


# --- F1: batched invariant explorations ---------------------------------------------------------------------------

def _stub_run(outcome, violated=None):
    from types import SimpleNamespace
    return SimpleNamespace(outcome=outcome, violated=violated)


TANK = r"""---- MODULE Tank ----
EXTENDS Naturals
VARIABLES level

Init == level = 0

{overflow}Overflow == /\ level > 5
                  /\ level' = 0

Next == Overflow
Spec == Init /\ [][Next]_level

\* @req R7
TypeOK == level \in Nat
====
"""

FILL = r"""
{fill}Fill == /\ level < 10
            /\ level' = level + 1
"""


def _tank(tmp_path, overflow="", fill=""):
    text = TANK.replace("{overflow}", overflow)
    if fill:
        text = text.replace("Next == Overflow", FILL.replace("{fill}", fill) + "\nNext == Overflow \\/ Fill")
    (tmp_path / "Tank.tla").write_text(text)
    (tmp_path / "Tank.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (tmp_path / "requirements.md").write_text("R7. When the bin overflows, the handler drains it.\n")
    return tmp_path / "Tank.tla", tmp_path / "Tank.cfg", load_requirements(tmp_path / "requirements.md")


def test_trigger_nothing_else_writes_is_a_gap(tmp_path):
    m, c, reqs = _tank(tmp_path, "\\* @req R7\n")
    r = analyse_tla(m, c, reqs, guards=False, falsify=False)
    [g] = [f for f in r.findings if f.kind == "gap"]
    assert g.requirement_ids == ["R7"] and g.reason == "undefined-trigger"
    assert g.detail == "nothing in the requirements says when level > 5 happens"
    assert g.element == "action Overflow"


def test_trigger_written_elsewhere_draws_no_gap(tmp_path):
    m, c, reqs = _tank(tmp_path, "\\* @req R7\n", "\\* @req R8\n")
    r = analyse_tla(m, c, reqs, guards=False, falsify=False)
    assert [f for f in r.findings if f.kind == "gap"] == []


def test_gap_untagged_action_draws_no_ids(tmp_path):
    m, c, reqs = _tank(tmp_path)
    r = analyse_tla(m, c, reqs, guards=False, falsify=False)
    [g] = [f for f in r.findings if f.kind == "gap"]
    assert g.requirement_ids == [] and g.element == "action Overflow"


def test_batch_runs_once_when_clean():
    from deixon_engine.refine.behaviour import batched_invariant_runs
    calls = []
    runs, hits = batched_invariant_runs(["TypeOK", "A", "B"], ["TypeOK"],
                                        lambda invs: calls.append(invs) or _stub_run("clean"))
    assert len(calls) == 1 and calls[0] == ["TypeOK", "A", "B"]
    assert runs and hits == []


def test_batch_reruns_without_each_violated_one():
    from deixon_engine.refine.behaviour import batched_invariant_runs
    calls = []
    bad = {"B"}

    def explore(invs):
        calls.append(invs)
        hit = next((i for i in invs if i in bad), None)
        return _stub_run("invariant", hit) if hit else _stub_run("clean")

    runs, hits = batched_invariant_runs(["TypeOK", "A", "B"], ["TypeOK"], explore)
    assert calls == [["TypeOK", "A", "B"], ["TypeOK", "A"]]
    assert [h for h, _ in hits] == ["B"] and len(runs) == 2


def test_batch_type_violation_drops_silently_and_hits_keep_config_order():
    from deixon_engine.refine.behaviour import batched_invariant_runs
    bad = {"TypeOK": True, "B": True, "A": True}

    def explore(invs):
        hit = next((i for i in reversed(invs) if i in bad), None)
        return _stub_run("invariant", hit) if hit else _stub_run("clean")

    runs, hits = batched_invariant_runs(["TypeOK", "A", "B"], ["TypeOK"], explore)
    assert [h for h, _ in hits] == ["A", "B"] and len(runs) == 4


def test_batch_timeout_falls_back_to_one_run_each():
    from deixon_engine.refine.behaviour import batched_invariant_runs
    calls = []

    def explore(invs):
        calls.append(invs)
        if len(calls) == 1:
            return _stub_run("timeout")
        hit = "B" if "B" in invs else None
        return _stub_run("invariant", hit) if hit else _stub_run("clean")

    runs, hits = batched_invariant_runs(["TypeOK", "A", "B"], ["TypeOK"], explore)
    assert calls[0] == ["TypeOK", "A", "B"]
    assert sorted(c[1] for c in calls[1:]) == ["A", "B"]
    assert [h for h, _ in hits] == ["B"] and len(runs) == 3


def test_three_invariants_one_violation_runs_twice_with_the_finding(tmp_path, monkeypatch):
    import deixon_engine.refine.behaviour as bb
    text = COUNTER.replace("====\n", "\\* @req R1\nCapped == n <= 2\n\\* @req R1\nPositive == n >= 1\n====\n")
    (tmp_path / "Counter.tla").write_text(text.format(req="\\* @req R1\n", decl=NONE))
    (tmp_path / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Capped\nINVARIANT Positive\n")
    (tmp_path / "requirements.md").write_text("R1. The counter counts to two.\n")
    reqs = load_requirements(tmp_path / "requirements.md")
    real, batch = bb.run_tlc, []

    def counting(*a, **k):
        r = real(*a, **k)
        if not k.get("deadlock", False):
            batch.append(r)
        return r

    monkeypatch.setattr(bb, "run_tlc", counting)
    r = analyse_tla(tmp_path / "Counter.tla", tmp_path / "Counter.cfg", reqs, root=tmp_path,
                    guards=False, falsify=False)
    assert len(batch) == 2
    assert [f.requirement_ids for f in r.findings if f.kind == "interaction"] == [["R1"]]


# --- Alloy side: hatch through the requirements document ----------------------------------------------------------

def test_an_uncovered_requirement_clears_when_the_agent_deletes_it(tmp_path):
    # The analysis alone still loses the requirement; the gates do not (test_refine_ledger.py).
    (tmp_path / "m.als").write_text(READ_MODEL.replace("-- @req R1\n", ""))
    (tmp_path / "req.md").write_text(READ_REQ)
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert [f.requirement_ids for f in report.of("uncovered")] == [["R1"]]
    (tmp_path / "req.md").write_text(READ_REQ.splitlines(keepends=True)[1])
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert report.of("uncovered") == [] and done(report, 0)[0]                         # HATCH at the analysis


def test_since_rl1_the_gate_asks_the_person_about_a_deleted_requirement(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(tmp_path), "done-gate tests run outside a run")
    done_check = build_server(prerequisite_problems=[])._tool_manager._tools["done_check"].fn
    (tmp_path / "m.als").write_text(READ_MODEL.replace("-- @req R1\n", ""))
    (tmp_path / "req.md").write_text(READ_REQ)
    done_check(str(tmp_path / "m.als"), str(tmp_path / "req.md"), str(tmp_path))
    (tmp_path / "req.md").write_text(READ_REQ.splitlines(keepends=True)[1])
    out = done_check(str(tmp_path / "m.als"), str(tmp_path / "req.md"), str(tmp_path))
    assert not out["done"] and any(r.startswith("requirement-removed: R1") for r in out["reasons"])   # CLOSED


# --- completeness: every reason producer is in the table ----------------------------------------------------------

#: (file, producer) for every reason the two done-gates can give; the results record holds the verdict of each.
TABLE = {
    "refine/behaviour.py": {"kinds": ("lint", "can-get-stuck", "never-served", "interaction", "unstated-guard",
                                     "unknown-input", "inputs-undeclared", "inputs-confirm", "choices-unconfirmed"),
                           "appends": 5},  # +analysis-over-budget (skipped checks hold done with a shrink hint)
    "refine/analysis.py": {"kinds": ("lint", "contradiction", "consequence", "uncovered", "vacuous",
                                    "choices-unconfirmed"), "appends": 2},  # +unfalsified asserts
    "refine/readings.py": {"appends": 6},        # engine owed x2 + finding follow-ups x2 + waiver x2
    "refine/nfr.py": {"returns": 2},             # owed, and answered from a file the run did not begin with
    "refine/ledger.py": {"appends": 2},          # requirement-removed, unasked and answered other than yes
    "workflow/grounding.py": {"appends": 1},     # stale-context, one per moved @grounded target
}


def _kind_tuple(text, fn):
    body = text.split(f"def {fn}(")[1].split("\ndef ")[0]
    m = re.search(r"f\.kind in \(([^)]*)\)", body)
    return tuple(re.findall(r'"([a-z-]+)"', m.group(1)))


def test_every_reason_producer_is_audited():
    b = (SRC / "refine/behaviour.py").read_text()
    a = (SRC / "refine/analysis.py").read_text()
    assert _kind_tuple(b, "requirements_done") == TABLE["refine/behaviour.py"]["kinds"]
    assert _kind_tuple(a, "done") == TABLE["refine/analysis.py"]["kinds"]
    rq = b.split("def requirements_done(")[1].split("\ndef ")[0]
    assert rq.count("reasons.append") == TABLE["refine/behaviour.py"]["appends"]
    dn = a.split("def done(")[1].split("\ndef ")[0]
    assert dn.count("reasons.append") == TABLE["refine/analysis.py"]["appends"]
    r = (SRC / "refine/readings.py").read_text().split("def done_reasons(")[1].split("\ndef ")[0]
    assert r.count("reasons.append") == TABLE["refine/readings.py"]["appends"]
    n = (SRC / "refine/nfr.py").read_text().split("def done_reasons(")[1].split("\ndef ")[0]
    assert n.count("NFR assumption owed") == TABLE["refine/nfr.py"]["returns"]
    lg = (SRC / "refine/ledger.py").read_text().split("def done_reasons(")[1].split("\ndef ")[0]
    assert lg.count("out.append") == TABLE["refine/ledger.py"]["appends"]
    srv = (SRC / "mcp/server.py").read_text()
    for gate in ("refine_done", "done_check"):
        body = srv.split(f"def {gate}(")[1].split("@server.tool()")[0]
        assert "done_reasons(root)" in body and "readers_owed(root, requirements)" in body, gate
        assert "removals(root, requirements" in body, gate
        assert "stale_context(root, requirements" in body, gate
    sc = (SRC / "workflow/grounding.py").read_text().split("def stale_context(")[1].split("\ndef ")[0]
    assert sc.count("out.append") == TABLE["workflow/grounding.py"]["appends"]
