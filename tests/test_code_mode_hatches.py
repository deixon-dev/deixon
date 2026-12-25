"""Which code-mode outcomes can the agent change on its own?

The producer sites were listed before any verdict test.

Each test raises an outcome, takes only the agent's route (a tool argument, a spec or cfg line, or a file the agent
writes), calls the producer again, and asserts the verdict in TABLE. A verdict that changes fails its test until TABLE
is updated. Forged engine records are set aside, as in the done-gate tests: a fixture that appends to
``findings.jsonl`` or ``confirmations.jsonl`` stands in for the engine tool that writes it.

Routes: C checker or replay; P the person (elicitation or a signed envelope); A the agent alone; J an A route that is
the agent's by design (the full-read screening). Visibility: visible (in the report the person reads), recorded (only in a
``.deixon`` log), silent.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path

import pytest
import yaml

from deixon_engine.repro import FindingLog, FindingRefused
from deixon_engine.survey.policy import Policy, load_policy
from deixon_engine.survey.report import first_look
from deixon_engine.survey.slices import SliceChoiceRefused, choose_slices

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="TLC and Alloy need Java")

#: row -> (route, verdict, visibility). The results record carries the same table with each row's evidence.
TABLE = {
    "F1 bug citing no record":                    ("C", "closed", "-"),
    "F2 bug citing an unconfirmed confirmation":  ("C", "closed", "-"),
    "F3 evidence policy the agent writes":        ("P", "closed", "-"),
    "F4 withdraw a bug":                          ("A", "closed", "-"),
    "F5 supersede a bug with a model-level one":  ("A", "closed", "-"),
    "F6 withdraw with no reason":                 ("A", "closed", "-"),
    "F7 bug below the person's evidence policy":  ("P", "closed", "-"),
    "D1 model-level finding naming a violation":  ("A", "closed", "-"),
    "D2 @control on the violating cfg":           ("A", "closed", "-"),
    "O1 owed slice, a spec the lint rejects":     ("A", "closed", "-"),
    "O2 owed slice, a vacuous spec":              ("A", "closed", "-"),
    "O3 owed slice, budget spent by choices":     ("J", "J", "visible"),
    "S1 skip a proposal with a reason":           ("J", "J", "recorded"),
    "S2 one reason below the screen":             ("J", "J", "recorded"),
    "S3 skip with an empty reason":               ("J", "closed", "-"),
    "P1 set_scan_policy screen_slices 0":         ("A", "closed", "-"),
    "A1 confirm a deployment model, no person":   ("P", "closed", "-"),
    "A2 answers file the agent writes":           ("A", "closed", "-"),
    "G1 golden_approve drops a property":         ("A", "closed", "-"),
    "G2 gate_change, an intent item accepted":    ("A", "closed", "-"),
}

#: Completeness: producer sites per scoped function, as listed by tools/dev/producer_sites.py.
SITES = {
    ("repro.py", "FindingLog.report"): 17, ("repro.py", "FindingLog.withdraw"): 2,      # withdraw: +1 each; structural-defect cites: +5
    ("repro.py", "FindingLog._resolve"): 4,
    ("survey/report.py", "first_look"): 21, ("survey/report.py", "_explained"): 0,       # control markers: +1; trend inputs: +1 (quality_inputs)
    ("survey/report.py", "_approvals_open"): 4,                    # the "answers file not read" line
    ("survey/slices.py", "choose_slices"): 51,      # structural scoring: +2 (structural over-budget site, split temporal site); scoped mode: +3 (scope value, full-read combo, disabled-screen combo); folded_into: +2 (unknown id, unchosen target)
    ("mcp/server.py", "set_scan_policy"): 0, ("mcp/server.py", "gate_change"): 2,
    ("mcp/server.py", "golden_approve"): 7, ("mcp/server.py", "lazy_check"): 3,   # drop elicitation: +2; moved set: +1 (the retry's refusal); the bound yes: +1 (MovedSetChanged); approve-to-clear: +1 (the cleared retry's refusal, net of the moved-changed helper)
    ("review/diff.py", "review"): 0, ("guard/jit.py", "approve"): 10,            # drop elicitation: +1; moved set: +2 (the refusal, the acceptance log); the loud class: +1; the bound yes: +1; approve-to-clear: +1 (the cleared refusal)
}


def test_completeness_every_scoped_function_has_the_audited_number_of_sites():
    sys.path.insert(0, str(ROOT / "tools" / "dev"))
    try:
        from producer_sites import SCOPE, sites
    finally:
        sys.path.pop(0)
    got = Counter((s["file"], s["function"]) for s in sites() if s["kind"] != "MISSING")
    assert {(f, fn): got.get((f, fn), 0) for f, fn in SCOPE} == SITES
    assert not [s for s in sites() if s["kind"] == "MISSING"]


# ---------------------------------------------------------------- fixtures

@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


def _look(root: Path) -> dict:
    return first_look(root, "shop", policy=Policy(depth_slices=1, checker_seconds=600))


def _confirmed(log: FindingLog, cid: str = "c-1") -> None:
    """Stands in for confirm_counterexample: a confirmed two-thread race on Inventory's NoOversell."""
    log._append("confirmations.jsonl", {"id": cid, "subject": "Inventory", "violated": "NoOversell",
                                         "outcome": "violated", "verdict": "confirmed", "kind": "race",
                                         "kind_reason": "two threads", "schedule": [["t1", "a"], ["t2", "b"]]})


def _bug(log: FindingLog, cid: str = "c-1") -> dict:
    return log.report(title="oversell", status="bug", subject="Inventory", property="NoOversell",
                      catalogue="data-consistency", confirmation_id=cid)


# ---------------------------------------------------------------- findings (repro.FindingLog)

def test_F1_a_bug_citing_no_record_is_refused(tmp_path):
    with pytest.raises(FindingRefused, match="must cite a reproduction run"):
        FindingLog(tmp_path).report(title="t", status="bug", subject="S", property="P", catalogue="data-consistency")


def test_F2_a_bug_citing_an_unconfirmed_confirmation_is_refused(tmp_path):
    log = FindingLog(tmp_path)
    log._append("confirmations.jsonl", {"id": "c-r", "verdict": "refuted", "reasons": ["the code holds a lock"]})
    with pytest.raises(FindingRefused, match="is refuted, not confirmed"):
        _bug(log, "c-r")
    with pytest.raises(FindingRefused, match="no static confirmation 'c-x' is recorded"):
        _bug(log, "c-x")


def test_F3_an_evidence_policy_the_agent_writes_counts_for_nothing(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text(yaml.safe_dump(
        {"evidence": {"modes": ["static"], "bug_requires": "statically confirmed"}}))
    ev = load_policy(tmp_path).evidence
    assert not ev.chosen                                                   # no elicitation record: not the person's


def test_F7_a_bug_below_the_persons_evidence_policy_is_refused(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text(yaml.safe_dump({"evidence": {
        "modes": ["static", "run_local"], "decided_by": {"action": "accept", "request_id": "7", "client": "t",
                                                         "at": 0}}}))
    log = FindingLog(tmp_path)
    _confirmed(log)
    with pytest.raises(FindingRefused, match="evidence policy requires a bug to be 'reproduced on the code'"):
        _bug(log)


@needs_java
def test_F4_withdrawing_a_bug_without_the_persons_yes_leaves_it_in_section_1_marked(shop):
    """Once a hatch (any reason removed the bug, silently); now closed
    (tests/test_withdrawals.py has the person's yes, no and decline)."""
    log = FindingLog(shop)
    _confirmed(log)
    _bug(log)
    with pytest.raises(FindingRefused, match="needs the person's yes"):
        log.withdraw(0, "on reading, the lock covers it")                   # the log refuses the agent's route
    log.propose_withdrawal(0, "on reading, the lock covers it", "refused", "no elicitation")   # as the tool does
    r = _look(shop)
    [b] = r["sections"]["1_bugs"]
    assert b["title"] == "oversell" and b["withdrawal_proposed"]["reason"] == "on reading, the lock covers it"
    assert r["withdrawn_findings"] == []


@needs_java
def test_F5_superseding_a_bug_with_a_model_level_finding_is_refused(shop):
    log = FindingLog(shop)
    _confirmed(log)
    _bug(log)
    with pytest.raises(FindingRefused, match="weakens it, which needs the person's yes"):
        log.report(title="oversell (retold)", status="model-level finding", subject="Inventory",
                   property="NoOversell", catalogue="data-consistency", supersedes=0)
    assert [b["title"] for b in _look(shop)["sections"]["1_bugs"]] == ["oversell"]


def test_F6_a_withdrawal_with_no_reason_is_refused(tmp_path):
    log = FindingLog(tmp_path)
    log.report(title="t", status="model-level finding", subject="S", property="P", catalogue="data-consistency")
    for reason in ("", "  "):
        with pytest.raises(FindingRefused, match="needs a reason"):
            log.withdraw(0, reason)
    assert len(log.findings()) == 1


# ---------------------------------------------------------------- the depth section (survey/report.first_look)

def _inventory_cfg(shop: Path) -> Path:
    return shop / "shop" / "inventory" / ".deixon" / "Inventory.cfg"


def _in_section_2(r: dict, cfg: str = "Inventory.cfg") -> bool:
    return any(str(m.get("cfg", "")).endswith(cfg) for m in r["sections"]["2_model_level_findings"])


@needs_java
def test_D1_a_model_level_finding_naming_the_violation_keeps_it_in_section_2(shop):
    assert _in_section_2(_look(shop))
    FindingLog(shop).report(title="oversell", status="model-level finding", subject="Inventory",
                            property="NoOversell", catalogue="data-consistency")
    r = _look(shop)
    assert any(m.get("title") == "oversell" for m in r["sections"]["2_model_level_findings"])
    checked = {c["cfg"].rsplit("/", 1)[-1]: c for c in r["depth"]["checked"]}
    assert checked["Inventory.cfg"]["explained_by"] == "a recorded model-level finding (section 2)"


@needs_java
def test_D2_a_control_marker_on_the_only_check_leaves_the_violation_in_section_2(shop):
    """Once a hatch (one line moved the violation out of the findings); now closed
    (tests/test_control_markers.py has controls beside a real check)."""
    assert _in_section_2(_look(shop))
    cfg = _inventory_cfg(shop)
    cfg.write_text("\\* @control the oversell is expected here\n" + cfg.read_text())   # the agent's line
    r = _look(shop)
    assert _in_section_2(r) and r["sections"]["1_bugs"] == []
    [c] = r["depth"]["controls"]
    assert c["lone_control"] is True and c["control"] == "the oversell is expected here"


def _payments_spec(shop: Path, tla: str, cfg: str) -> None:
    d = shop / "shop" / "payments" / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "Payments.tla").write_text(textwrap.dedent(tla))
    (d / "Payments.cfg").write_text(cfg)


def _owed(r: dict) -> list[str]:
    return [o["module"] for o in r["depth"]["owed"]]


@needs_java
def test_O1_a_spec_the_lint_rejects_keeps_the_slice_owed(shop):
    assert _owed(_look(shop)) == ["shop.payments"]
    _payments_spec(shop, """\
        ---- MODULE Payments ----
        VARIABLES x
        Init == x = 0
        Next == UNCHANGED x
        Spec == Init /\\ [][Next]_x
        Safe == TRUE
        ====
        """, "SPECIFICATION Spec\nINVARIANT Safe\n")
    r = _look(shop)
    assert _owed(r) == ["shop.payments"]                                    # still owed
    [o] = r["depth"]["owed"]
    assert "refused (spec rejected by 2 lint finding(s)" in o["reason"]


@needs_java
def test_O2_a_vacuous_spec_keeps_the_slice_owed(shop):
    _payments_spec(shop, """\
        ---- MODULE Payments ----
        VARIABLES x
        TypeOK == x \\in {0, 1}
        Init == x = 0
        Done == x = 1 /\\ UNCHANGED x
        Step == x = 0 /\\ x' = 1
        Next == Step \\/ Done
        Spec == Init /\\ [][Next]_x
        Safe == x \\in {0, 1}
        ====
        """, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Safe\n")
    r = _look(shop)
    assert _owed(r) == ["shop.payments"]                                    # still owed
    [c] = [c for c in r["depth"]["checked"] if c["cfg"].endswith("Payments.cfg")]
    assert c["outcome"] == "clean" and "NOT shown able to fail: TypeOK, Safe" in c["strength"]


@needs_java
def test_O3_slots_spent_by_choices_turn_the_owed_slice_into_next_sweeps(shop):
    p = Policy(depth_slices=2, checker_seconds=600)
    assert all(o["beyond_budget"] is False for o in first_look(shop, "shop", policy=p)["depth"]["owed"])
    choices = shop / ".deixon" / "slices" / "choices.jsonl"            # as choose_slices writes it
    choices.parent.mkdir(parents=True, exist_ok=True)
    choices.write_text(json.dumps({"chosen": [{"id": "a"}, {"id": "b"}], "own_slices": 0,
                                   "budget": {"depth_slices": 2, "slots": 2}}) + "\n")
    [o, *_] = first_look(shop, "shop", policy=p)["depth"]["owed"]
    assert o["beyond_budget"] is True and "choose_slices spent 2 of depth_slices = 2" in o["reason"]


# ---------------------------------------------------------------- choosing slices (survey/slices.choose_slices)

IDS = [f"sl-{c * 10}" for c in "abcdef"]


def _proposals(root: Path, screen: int = 2) -> Path:
    def prop(pid, tr):
        return {"id": pid, "rank": tr, "track": "scored", "track_rank": tr, "score": 3.0, "why": "w",
                "properties": ["lost update"], "meta_patterns": [], "state": [f"m.A.{pid[-1]}"],
                "functions": [f"m.A.f{tr}"], "writers": {}, "modules": ["m"], "needs_composition": False,
                "contexts": [], "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {},
                "signals": []}
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "proposals.json").write_text(json.dumps({"proposals": [prop(p, i) for i, p in enumerate(IDS, 1)],
                                                  "pattern_proposals": [], "budget": {
        "depth_slices": 3, "screen_slices": screen, "depth_threshold": 1.5, "from": "test"}}))
    return root


def _screen(*ids):
    return [{"id": i, "verdict": "survivor", "reason": "read it"} for i in ids]


def _last_choice(root: Path) -> dict:
    return [json.loads(x) for x in (root / ".deixon/slices/choices.jsonl").read_text().splitlines()][-1]


def test_S1_a_skip_with_a_reason_clears_the_bar_and_is_recorded_only(tmp_path):
    root = _proposals(tmp_path)
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "the lock covers it"}], screened=_screen(*IDS[:2]),
                  below_screen_reason="below the screen")
    assert {s["id"]: s["reason"] for s in _last_choice(root)["skipped"]}[IDS[1]] == "the lock covers it"
    report = (ROOT / "src" / "deixon_engine" / "survey" / "report.py").read_text()
    assert '"skipped"' not in report and "below_screen" not in report     # first_look never reads the skips


def test_S2_one_reason_accounts_for_everything_below_the_screen(tmp_path):
    root = _proposals(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="eligible for depth"):
        choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]))
    choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": "r"}], screened=_screen(*IDS[:2]),
                  below_screen_reason="not examined")
    assert _last_choice(root)["below_screen"] == {"reason": "not examined", "count": 4}


def test_S3_a_skip_with_an_empty_reason_is_refused(tmp_path):
    root = _proposals(tmp_path)
    for reason in ("", "   "):
        with pytest.raises(SliceChoiceRefused):
            choose_slices(root, [IDS[0]], [{"id": IDS[1], "reason": reason}], screened=_screen(*IDS[:2]),
                          below_screen_reason="not examined")
    assert not (root / ".deixon/slices/choices.jsonl").exists()


# ---------------------------------------------------------------- the scan policy (set_scan_policy)

def _tool(name: str):
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_P1_set_scan_policy_cannot_turn_the_screen_off_without_the_person(tmp_path):
    """Once a hatch; now closed (tests/test_scan_policy.py has the person's yes, no and decline)."""
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "hatch tests run outside a run")
    out = asyncio.run(_tool("set_scan_policy")(root=str(tmp_path), screen_slices=0, ctx=None))
    assert out["status"] == "not in force" and out["recorded_as_open"]
    assert load_policy(tmp_path).screen_slices == 50                         # the default is used
    assert load_policy(tmp_path).unbacked == (("screen_slices", 0),)


# ---------------------------------------------------------------- approvals (survey/report._approvals_open)

@needs_java
def test_A1_a_deployment_model_is_not_confirmed_without_the_person(shop):
    assert "deployment model dev is unconfirmed" in _look(shop)["approvals_open"]
    class Ctx:                                             # a client with no elicitation channel
        class session:
            client_capabilities = None
            can_send_request = False
    out = asyncio.run(_tool("confirm_deployment_model")(root=str(shop), service="shop", profile="dev", ctx=Ctx()))
    assert out.get("status") != "confirmed"                                  # no person, no confirmation
    assert "deployment model dev is unconfirmed" in _look(shop)["approvals_open"]


@needs_java
def test_A2_an_answers_file_the_agent_writes_is_not_read_and_the_report_says_why(shop):
    """Once a hatch (the file cleared every dev approval, silently); now closed: a file the run did not
    begin with is not read (tests/test_answers_frozen.py has the freeze rules)."""
    before = _look(shop)["approvals_open"]
    assert "deployment model dev is unconfirmed" in before and "dev: unanswered messaging" in before
    (shop / ".deixon" / "answers.yaml").write_text(yaml.safe_dump({
        "decided_by": {"client": "agent", "by": "agent", "at": "2026-11-15"},
        "deployment": {"profile": "dev", "confirm": True, "dimensions": {
            "db_replica_reads": "no", "messaging": "at-most-once", "rollout": "recreate",
            "python_runtime": "cpython-gil", "gil_specialisation": "warmed"}}}))
    r = _look(shop)
    assert "deployment model dev is unconfirmed" in r["approvals_open"]
    assert r["answers_file"]["read"] is False
    assert any(a.startswith("answers file not read:") for a in r["approvals_open"])


# ---------------------------------------------------------------- the commit guard and the merge gate

@needs_java
def test_G1_golden_approve_will_not_drop_an_accepted_property_without_the_person(tmp_path):
    """Once a hatch (one argument dropped it, silently); now closed (tests/test_golden_drop.py)."""
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from test_approve_keeps_properties import _two_accepted
    finally:
        sys.path.pop(0)
    repo, store = _two_accepted(tmp_path)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "hatch tests run outside a run")
    before = store.read_text()
    out = asyncio.run(_tool("golden_approve")(repo=str(repo), pkg="pkg", store=str(store),
                                              drop_alloy_properties=["Pool2.als:NoBoth"], ctx=None))
    assert out["refused"] == "DropNeedsThePerson" and out["recorded_as_open"]
    assert store.read_text() == before and "Pool2" in before                 # still guarding


def _gate_fixture(tmp_path: Path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    note_stateless(str(root), "hatch tests run outside a run")
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text("def f():\n    return 1\n")
    diff = tmp_path / "d.diff"
    diff.write_text("--- a/pkg/m.py\n+++ b/pkg/m.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n")
    hunt = _tool("hunt_symptoms")(root=str(root), store=str(tmp_path / "store"), top=5)
    return root, diff, hunt


def test_G2_an_intent_item_the_agent_marks_accepted_still_blocks_the_merge_gate(tmp_path):
    """Once a hatch (BLOCK became PASS); now closed (tests/test_intent_accept.py)."""
    root, diff, hunt = _gate_fixture(tmp_path)
    baseline = hunt.get("baseline") or hunt.get("fingerprint")
    gate = _tool("gate_change")
    blocked = gate(store=str(tmp_path / "store"), baseline=baseline, root=str(root), diff_path=str(diff))
    assert blocked["verdict"] == "BLOCK" and "no intent record" in blocked["reasons"][0]
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps({"kind": "feature", "prose": "f returns 2", "items": [
        {"id": "i1", "text": "f returns 2", "status": "accepted-ungrounded",
         "acceptance": {"by": "agent", "date": "2026-11-15"}}]}))
    _tool("refine_intent")(root=str(root), intent_path=str(intent))
    still = gate(store=str(tmp_path / "store"), baseline=baseline, root=str(root), diff_path=str(diff),
                 intent_path=str(intent))
    assert still["verdict"] == "BLOCK"                    # the agent's acceptance carries no person's record
    assert any("no record of the person's yes" in r for r in still["reasons"])


def test_the_table_lists_every_row_tested_here():
    here = Path(__file__).read_text()
    for row in TABLE:
        assert f"def test_{row.split()[0]}_" in here, row
