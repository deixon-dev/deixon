"""Fresh readers the engine runs itself, and a label for readings it did not run.

The drafting agent could hand over its own model as a "fresh" reading and clear the gate. Now:
1. with the person's reader command set, run_fresh_readers runs each reader in an empty folder with only its brief,
   and the gate counts only those readings: agent-supplied readings no longer clear it;
2. with none set, agent-supplied readings are advisory, labelled "recorded, not proven fresh", and the gate
   clears only on the person's per-round waiver;
3. refusals: no command, a command that fails, a command that is missing;
4. the gates report which it is (``fresh_readings``).
"""

import json
import sys

import pytest

from deixon_engine import judge as jd
from deixon_engine.refine import readings as rd
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.integrations.record import set_choice


@pytest.fixture(autouse=True)
def _no_ambient_judge_env(monkeypatch):
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)
    monkeypatch.delenv(jd.KEY_ENV, raising=False)

REQ = "R1. Every expense has one owner.\nR2. The approver of an expense is not its owner.\n"
MODEL = """sig Employee {}
sig Expense { owner: Employee, approver: set Employee }
-- @req R1
fact One { all e: Expense | one e.owner }
-- @req R2
fact NoSelf { all e: Expense | no e.approver & e.owner }
run {} for 3
"""

#: The person's reader: answers whichever brief it is given, and logs what its folder held.
READER = r'''
import json, os, re, sys
brief = sys.argv[-1]
with open(os.environ["FAKE_READER_LOG"], "a") as f:
    f.write(json.dumps({"cwd_files": os.listdir("."), "brief": brief}) + "\n")
nonce = re.search(r"@reading ([0-9a-f]{12})|\"nonce\": \"([0-9a-f]{12})\"", brief)
n = nonce.group(1) or nonce.group(2)
if '"facts"' in brief:
    print(json.dumps({"nonce": n, "canary": "", "facts": [
        {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
        {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
         "unclear": ""}]}))
elif "write Alloy facts" in brief:
    print("Here is the file:\n```alloy\n-- @reading " + n + "\n-- @req R1\nfact O { all e: Expense | one e.owner }\n"
          "-- @req R2\nfact A { all e: Expense | no e.approver & e.owner }\n```")
else:
    ids = re.findall(r"^([A-Za-z][A-Za-z0-9]*)\.", brief, re.M)
    say = {"R1": "One owner each.", "R2": "Approvers are not the owner."}
    print(json.dumps({"nonce": n, "canary": "", "items": [
        {"id": i, "restatement": say.get(i, f"{i} says."), "unclear": False, "why": ""}
        for i in ids]}))
'''


@pytest.fixture
def proj(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    (tmp_path / "req.md").write_text(REQ)
    (tmp_path / "m.als").write_text(MODEL)
    set_choice(tmp_path, "fresh-readers", True)
    note_stateless(str(tmp_path), "readings tests run outside a run")
    return tmp_path


@pytest.fixture
def reader(tmp_path, monkeypatch):
    script = tmp_path / "reader.py"
    script.write_text(READER)
    log = tmp_path / "reader.log"
    monkeypatch.setenv("FAKE_READER_LOG", str(log))
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} {script}")
    return log


def _agent_readings(root):
    """The gap this closes: the drafting agent restates its own model and calls it a reading."""
    b = rd.brief(root, "formalize", root / "req.md", root / "m.als")
    mine = root / "mine.als"
    mine.write_text(f"-- @reading {b['nonce']}\n-- @req R1\nfact O {{ all e: Expense | one e.owner }}\n"
                    "-- @req R2\nfact A { all e: Expense | no e.approver & e.owner }\n")
    c = rd.compare_readings(root, root / "m.als", root / "req.md", [mine])
    s = rd.brief(root, "restate", root / "req.md")
    r = rd.record_reading(root, root / "req.md", {"nonce": s["nonce"], "canary": "", "items": [
        {"id": "R1", "restatement": "x", "unclear": False, "why": ""},
        {"id": "R2", "restatement": "y", "unclear": False, "why": ""}]})
    return c, r


def test_engine_run_readers_clear_the_gate_and_are_proven_fresh(proj, reader):
    assert any("run_fresh_readers" in r for r in rd.done_reasons(proj, proj / "req.md"))
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    assert out["proven_fresh"] and out["compared"]["agree"] and out["compared"]["proven_fresh"]
    assert rd.done_reasons(proj, proj / "req.md") == []
    assert rd.proof(proj, proj / "req.md") == "proven fresh: run by the engine"


def test_each_reader_runs_in_an_empty_folder_and_never_sees_the_canary(proj, reader):
    rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    runs = [json.loads(line) for line in reader.read_text().splitlines()]
    assert len(runs) == 4 and all(r["cwd_files"] == [] for r in runs)   # restate agrees 2-of-3
    canaries = [json.loads(l)["canary"] for l in (proj / ".deixon" / "readings" / "briefs.jsonl")
                .read_text().splitlines()] if (proj / ".deixon").exists() else []
    if not canaries:
        canaries = [json.loads(l)["canary"] for l in rd._store(proj, "briefs.jsonl").read_text().splitlines()]
    assert canaries and not any(c in r["brief"] for c in canaries for r in runs)


def test_with_a_reader_command_set_agent_readings_do_not_count(proj, reader):
    c, r = _agent_readings(proj)
    assert c["proven_fresh"] is False and r["proven_fresh"] is False
    owed = rd.done_reasons(proj, proj / "req.md")                                     # the self-reading gap, closed
    assert len(owed) == 2 and all("run_fresh_readers" in x for x in owed)


def test_without_a_reader_command_agent_readings_are_advisory_until_waived(proj, monkeypatch):
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    c, r = _agent_readings(proj)
    assert "not proven fresh" in c["origin"] and "not proven fresh" in r["origin"]
    (owed,) = rd.done_reasons(proj, proj / "req.md")                 # advisory: the waiver still holds
    assert owed.startswith("readers-unproven:")
    assert rd.proof(proj, proj / "req.md") == "recorded, not proven fresh"
    log = QuestionLog(proj)
    q = log.ask(rd.WAIVER_KIND, rd.waiver_question(rd.doc_hash((proj / "req.md").read_text())),
                ["R1", "R2"], choices=rd.WAIVER_CHOICES)
    log.record_answer(q.id, rd.WAIVER_YES, via="elicitation", elicitation={"action": "accept"})
    assert rd.done_reasons(proj, proj / "req.md") == []


def test_refusals(proj, monkeypatch, tmp_path):
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    with pytest.raises(rd.ReadingRefused, match="no engine-run backend"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(jd.READER_ENV, "/no/such/reader-binary -p")
    with pytest.raises(rd.ReadingRefused, match="not found"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} -c 'import sys; sys.exit(3)'")
    with pytest.raises(rd.ReadingRefused, match="exited 3"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} -c 'print(1)'")
    with pytest.raises(rd.ReadingRefused):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=0)


def test_the_gates_report_whether_readings_are_proven_fresh(proj, monkeypatch):
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    from deixon_engine.mcp.server import build_server
    done_check = build_server(prerequisite_problems=[])._tool_manager._tools["done_check"].fn
    _agent_readings(proj)
    out = done_check(str(proj / "m.als"), str(proj / "req.md"), str(proj))
    assert out["fresh_readings"] == "recorded, not proven fresh"


def test_judge_command_takes_precedence_over_the_reader_alias(proj, monkeypatch, tmp_path):
    script = tmp_path / "reader.py"
    script.write_text(READER)
    log = tmp_path / "reader.log"
    monkeypatch.setenv("FAKE_READER_LOG", str(log))
    monkeypatch.setenv(jd.READER_ENV, "/no/such/reader-binary -p")
    monkeypatch.setenv(jd.JUDGE_ENV, f"{sys.executable} {script}")
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    assert out["proven_fresh"]                                       # the general setting ran, not the alias
    monkeypatch.setenv(jd.JUDGE_ENV, "/no/such/judge-binary -p")
    with pytest.raises(rd.ReadingRefused, match="not found"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")  # and its failure is not retried elsewhere


def _api_choice(root):
    (root / ".deixon").mkdir(exist_ok=True)
    (root / ".deixon" / "policy.yaml").write_text(
        "judge:\n  enabled: true\n  backends: [api]\n  provider: anthropic\n  model: claude-x\n"
        "  decided_by: {action: accept, request_id: '7', client: test}\n")


def _calibrated_formalize(monkeypatch):
    """A calibration table for the readings machinery tests: they drive formalize through the api
    backend as an unmeasured model, pinned calibrated here so the tests do not depend on the shipped
    table's state."""
    cal = {"model": "anthropic/claude-x", "measured": "2026-11-27",
           "bar": "test double: readings machinery, not calibration"}
    table = {"version": 1, "judgments": {
        "readings-formalize-v4": {"calibrated": [dict(cal)], "refuted": []},
        "readings-formalize-v4-carried-only": {"calibrated": [dict(cal)], "refuted": []}}}
    monkeypatch.setattr(jd, "_calibration_table", lambda: table)


def _formalize_answer(prompt):
    import re
    n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
    return {"content": json.dumps({"nonce": n, "canary": "", "facts": [
        {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
        {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
         "unclear": ""}]}),
            "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}


def _restate_answer(prompt):
    import re
    n = re.search(r'"nonce": "([0-9a-f]{12})"', prompt).group(1)
    return {"content": json.dumps({"nonce": n, "canary": "", "items": [
        {"id": "R1", "restatement": "One owner each.", "unclear": False, "why": ""},
        {"id": "R2", "restatement": "Approvers differ.", "unclear": False, "why": ""}]}),
        "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}


def test_api_backend_readers_are_proven_fresh(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch, script=[_formalize_answer, _formalize_answer, _restate_answer,
                                       _restate_answer])
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    assert out["proven_fresh"] and out["compared"]["agree"]
    assert rd.done_reasons(proj, proj / "req.md") == []
    assert rd.proof(proj, proj / "req.md") == "proven fresh: run by the engine"
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    assert recs and all(r["temperature"] is None and r["seed"] is None for r in recs)


def test_an_explicit_no_keeps_agent_readings_advisory(proj, monkeypatch):
    (proj / ".deixon").mkdir(exist_ok=True)
    (proj / ".deixon" / "policy.yaml").write_text(
        "judge:\n  enabled: false\n  decided_by: {action: accept, request_id: '7', client: test}\n")
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} -c 'print(1)'")
    with pytest.raises(rd.ReadingRefused, match="hand-back only"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    c, r = _agent_readings(proj)                       # the choice stands: agent readings stay advisory
    assert c["proven_fresh"] is False and r["proven_fresh"] is False
    (owed,) = rd.done_reasons(proj, proj / "req.md")
    assert owed.startswith("readers-unproven:")


def test_a_key_alone_does_not_run_readers(proj, monkeypatch, tmp_path):
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    with pytest.raises(rd.ReadingRefused, match="no engine-run backend"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")


def test_with_api_chosen_agent_readings_do_not_count(proj, monkeypatch, tmp_path):
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    _agent_readings(proj)
    owed = rd.done_reasons(proj, proj / "req.md")
    assert len(owed) == 2 and all("run_fresh_readers" in x for x in owed)


def _restate_variant(*unclear):
    def answer(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})"', prompt).group(1)
        items = [{"id": f"R{i}", "restatement": f"R{i} says.", "unclear": f"R{i}" in unclear, "why": ""}
                 for i in (1, 2)]
        return {"content": json.dumps({"nonce": n, "canary": "", "items": items}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}
    return answer


def test_restate_split_refuses_with_per_run_flags(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm
    _stub_litellm(monkeypatch, script=[_formalize_answer, _formalize_answer, _restate_variant("R2"),
                                       _restate_variant(), _restate_variant("R1", "R2")])
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    with pytest.raises(rd.ReadingRefused, match="judges split") as ei:
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    assert "R2" in str(ei.value) and "judge.jsonl" in str(ei.value)
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    restate = [r for r in recs if r["prompt_version"] == "readings-restate-v2"]
    assert len(restate) == 1 and restate[0]["consensus"]["verdict"] == "split"


def test_vacuous_restatements_fail_the_reader_instead_of_agreeing(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm

    def vacuous(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        items = [{"id": f"R{i}", "restatement": "", "unclear": False, "why": ""} for i in (1, 2)]
        return {"content": json.dumps({"nonce": n, "canary": "", "items": items}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}

    _stub_litellm(monkeypatch, script=[_formalize_answer, _formalize_answer, vacuous, vacuous, vacuous])
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    with pytest.raises(rd.ReadingRefused, match="restate reader failed"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")


@pytest.mark.parametrize("a, b, agrees", [
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "says x"}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": " OTHER PROSE "}]}, True),
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "a"},
                                            {"id": "R2", "unclear": True, "restatement": "b"}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R2", "unclear": True, "restatement": "b"},
                                            {"id": "R1", "unclear": False, "restatement": "a"}]}, True),
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "x"}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": True, "restatement": "x"}]}, False),
    ({"nonce": "n", "canary": "", "items": []},
     {"nonce": "o", "canary": "", "items": []}, False),
    ({"nonce": "n", "canary": "", "items": []},
     {"nonce": "n", "canary": "x", "items": []}, False),
    # vacuous answers never agree, even identically empty ones
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": ""}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": ""}]}, False),
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "x"}]}, False),
    ({"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "   "}]},
     {"nonce": "n", "canary": "", "items": [{"id": "R1", "unclear": False, "restatement": "x"}]}, False),
])
def test_restate_agreement_ignores_prose_and_order(a, b, agrees):
    assert rd._restate_agrees(a, b) is agrees and rd._restate_agrees(b, a) is agrees


def test_formalize_brief_demands_one_fenced_block_and_shows_an_example(proj):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als")
    assert "inside one ```alloy fenced block" in b["brief"]
    assert "fact Owned { all b: Book | one b.owner }" in b["brief"]


def test_formalize_reader_records_version_4_carried_only_by_default(proj, reader):
    rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    formalize = [r for r in recs if r["prompt_version"].startswith("readings-formalize-")]
    assert len(formalize) == 2 and all(r["prompt_version"] == "readings-formalize-v4-carried-only"
                                       for r in formalize)


def test_explicit_full_variant_records_v4(proj, reader):
    rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", formalize_variant="full")
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    formalize = [r for r in recs if r["prompt_version"] == "readings-formalize-v4"]
    assert len(formalize) == 2


# ------------------------------------------------- v3: the engine assembles the file

def _json_answer(nonce, facts):
    return {"nonce": nonce, "canary": "", "facts": facts}


REQ3 = REQ + "R3. Every expense is filed within a week.\n"   # uncarried: the model tags R1, R2 only


def _proj3(root):
    from deixon_engine.refine.begin import note_stateless
    (root / "req.md").write_text(REQ3)
    (root / "m.als").write_text(MODEL)
    set_choice(root, "fresh-readers", True)
    note_stateless(str(root), "readings tests run outside a run")
    return root


def test_assembled_brief_asks_for_json_with_a_worked_example(proj):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    assert "Answer with JSON only" in b["brief"]
    assert '"facts"' in b["brief"] and '"name": "Owned"' in b["brief"]
    assert b["brief"].count(b["nonce"]) >= 2           # shape and example carry the real nonce
    assert "```alloy" not in b["brief"]


def test_assembled_is_refused_for_other_kinds(proj):
    with pytest.raises(rd.ReadingRefused, match="assembled"):
        rd.brief(proj, "restate", proj / "req.md", assembled=True)


def test_brief_records_its_protocol(proj):
    rd.brief(proj, "formalize", proj / "req.md", proj / "m.als")
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    recs = [json.loads(ln) for ln in rd._store(proj, "briefs.jsonl").read_text().splitlines()]
    by_nonce = {r["nonce"]: r for r in recs}
    assert by_nonce[b["nonce"]]["protocol"] == "assembled"
    file_nonce = [n for n in by_nonce if n != b["nonce"]][0]
    assert by_nonce[file_nonce]["protocol"] == "file"


def test_assembled_brief_stamps_the_formalize_contract(proj):
    assert rd.FORMALIZE_CONTRACT == "readings-formalize-v4"
    assert rd.FORMALIZE_CONTRACTS == {"full": "readings-formalize-v4",
                                      "carried-only": "readings-formalize-v4-carried-only"}
    rd.brief(proj, "formalize", proj / "req.md", proj / "m.als")
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    recs = [json.loads(ln) for ln in rd._store(proj, "briefs.jsonl").read_text().splitlines()]
    by_nonce = {r["nonce"]: r for r in recs}
    assert by_nonce[b["nonce"]]["contract"] == "readings-formalize-v4"
    file_nonce = [n for n in by_nonce if n != b["nonce"]][0]
    assert "contract" not in by_nonce[file_nonce]


def test_assemble_refuses_a_stale_contract_and_a_file_brief(proj, monkeypatch):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    f = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als")
    answer = _json_answer(b["nonce"], [{"name": "F", "body": "x", "req": ["R1", "R2"], "unclear": ""}])
    monkeypatch.setattr(rd, "FORMALIZE_CONTRACTS", {"full": "readings-formalize-v9"})
    with pytest.raises(rd.ReadingRefused, match="new brief"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"], answer)
    monkeypatch.setattr(rd, "FORMALIZE_CONTRACTS",
                        {"full": "readings-formalize-v4",
                         "carried-only": "readings-formalize-v4-carried-only"})
    with pytest.raises(rd.ReadingRefused, match="Alloy file"):
        rd.assemble_formalize(proj, proj / "req.md", f["nonce"], answer)


def test_assemble_v4_renders_the_golden_file(proj):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    out = rd.assemble_formalize(proj, proj / "req.md", b["nonce"], _json_answer(b["nonce"], [
        {"name": "Owned", "body": "all b: Book | one b.owner", "req": ["R1"], "unclear": ""},
        {"name": "NoSelf", "body": "all e: Expense | no e.approver & e.owner", "req": ["R1", "R2"],
         "unclear": "approver could include past owners"}]))
    assert out["als"] == (f"-- @reading {b['nonce']}\n"
                          "-- @req R1\n"
                          "fact Owned {\nall b: Book | one b.owner\n}\n"
                          "-- unclear R1,R2: approver could include past owners\n"
                          "-- @req R1 R2\n"
                          "fact NoSelf {\nall e: Expense | no e.approver & e.owner\n}\n")
    assert out["stripped"] == [] and out["dropped"] == []


def _strip_events(root, nonce):
    return [json.loads(ln) for ln in rd._store(root, "results.jsonl").read_text().splitlines()
            if json.loads(ln).get("event") == "formalize-strip"
            and json.loads(ln).get("nonce") == nonce] if rd._store(root, "results.jsonl").exists() else []


def test_assemble_strips_in_doc_extras_with_a_recorded_warning(tmp_path):
    root = _proj3(tmp_path)
    b = rd.brief(root, "formalize", root / "req.md", root / "m.als", assembled=True)
    out = rd.assemble_formalize(root, root / "req.md", b["nonce"], _json_answer(b["nonce"], [
        {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1", "R3"], "unclear": ""},
        {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
         "unclear": ""}]))
    assert "-- @req R1\n" in out["als"] and "R3" not in out["als"]
    assert out["stripped"] == ["R3"] and out["dropped"] == []
    (event,) = _strip_events(root, b["nonce"])
    assert event["stripped"] == ["R3"] and event["engine_run"] is True


def test_assemble_refuses_garbage_and_reports_drops(tmp_path):
    root = _proj3(tmp_path)
    b = rd.brief(root, "formalize", root / "req.md", root / "m.als", assembled=True)
    with pytest.raises(rd.ReadingRefused, match="R9"):
        rd.assemble_formalize(root, root / "req.md", b["nonce"], _json_answer(b["nonce"], [
            {"name": "F", "body": "x", "req": ["R1", "R2", "R9"], "unclear": ""}]))
    out = rd.assemble_formalize(root, root / "req.md", b["nonce"], _json_answer(b["nonce"], [
        {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
        {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
         "unclear": ""},
        {"name": "Extra", "body": "some e: Expense", "req": ["R3"], "unclear": ""}]))
    assert "fact Extra" not in out["als"]
    assert out["stripped"] == ["R3"] and out["dropped"] == ["Extra"]
    with pytest.raises(rd.ReadingRefused, match="no facts"):
        rd.assemble_formalize(root, root / "req.md", b["nonce"], _json_answer(b["nonce"], [
            {"name": "Only", "body": "some e: Expense", "req": ["R3"], "unclear": ""}]))


def test_assemble_refuses_unknown_missing_mismatched_and_empty(proj):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    with pytest.raises(rd.ReadingRefused, match="R9"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"], _json_answer(b["nonce"], [
            {"name": "F", "body": "all e: Expense | one e.owner", "req": ["R1", "R9"], "unclear": ""}]))
    with pytest.raises(rd.ReadingRefused, match="R2"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"], _json_answer(b["nonce"], [
            {"name": "F", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""}]))
    with pytest.raises(rd.ReadingRefused, match="0123456789ab"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"], _json_answer("0123456789ab", [
            {"name": "F", "body": "x", "req": ["R1", "R2"], "unclear": ""}]))
    with pytest.raises(rd.ReadingRefused, match="empty"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"], _json_answer(b["nonce"], [
            {"name": "", "body": "x", "req": ["R1", "R2"], "unclear": ""}]))


def test_assemble_refuses_a_leaked_canary(proj):
    b = rd.brief(proj, "formalize", proj / "req.md", proj / "m.als", assembled=True)
    recs = [json.loads(ln) for ln in rd._store(proj, "briefs.jsonl").read_text().splitlines()]
    canary = [r for r in recs if r["nonce"] == b["nonce"]][0]["canary"]
    with pytest.raises(rd.ReadingRefused, match="canary"):
        rd.assemble_formalize(proj, proj / "req.md", b["nonce"],
                              {"nonce": b["nonce"], "canary": canary, "facts": [
                                  {"name": "F", "body": "x", "req": ["R1", "R2"], "unclear": ""}]})


def test_upgraded_formalize_agrees_on_structure_despite_prose(proj, monkeypatch, tmp_path):
    """An unproven model on a verified tier answers with upgraded consensus: two runs that differ in
    names and bodies but agree on coverage and flags count as agreement (Alloy arbitrates meaning)."""
    from test_judge import _stub_litellm

    def formalize(facts):
        def answer(prompt):
            import re
            n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
            return {"content": json.dumps({"nonce": n, "canary": "", "facts": facts}),
                    "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}
        return answer

    def restate(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return {"content": json.dumps({"nonce": n, "canary": "", "items": [
            {"id": "R1", "restatement": "x.", "unclear": False, "why": ""},
            {"id": "R2", "restatement": "y.", "unclear": False, "why": ""}]}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}

    run1 = [{"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
            {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
             "unclear": ""}]
    run2 = [{"name": "Own", "body": "all x: Expense | one x.owner", "req": ["R1"], "unclear": ""},
            {"name": "NoSelf", "body": "all x: Expense | no (x.approver & x.owner)", "req": ["R2"],
             "unclear": ""}]
    _stub_litellm(monkeypatch, script=[formalize(run1), formalize(run2), restate, restate])
    monkeypatch.setattr(jd, "_calibration_table", lambda: {"version": 1, "judgments": {
        "readings-formalize-v4": {"tier": "verified", "calibrated": [], "refuted": []}}})
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=1,
                               formalize_variant="full")
    assert out["proven_fresh"] and out["compared"]["agree"]
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    formalize = [r for r in recs if r["prompt_version"] == "readings-formalize-v4"]
    assert len(formalize) == 1
    assert formalize[0]["consensus"] == {"agree": 2, "runs": 2, "verdict": "agreed"}
    assert formalize[0]["provenance"]["consensus-upgraded"] is True


def test_formalize_split_refuses_naming_the_split(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm

    def formalize(reqs):
        def answer(prompt):
            import re
            n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
            return {"content": json.dumps({"nonce": n, "canary": "", "facts": [
                {"name": "F", "body": "all e: Expense | one e.owner", "req": reqs,
                 "unclear": ""}]}),
                    "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}
        return answer

    _stub_litellm(monkeypatch, script=[formalize(["R1"]), formalize(["R2"]),
                                         formalize(["R1", "R2"])])
    monkeypatch.setattr(jd, "_calibration_table", lambda: {"version": 1, "judgments": {
        "readings-formalize-v4": {"tier": "verified", "calibrated": [], "refuted": []}}})
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    with pytest.raises(rd.ReadingRefused, match="formalize judges split") as ei:
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=1,
                             formalize_variant="full")
    assert "R1" in str(ei.value) and "judge.jsonl" in str(ei.value)


@pytest.mark.parametrize("a, b, agrees", [
    ({"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": ""}]},
     {"nonce": "n", "canary": "", "facts": [{"name": "Other", "body": "yyy", "req": ["R1"], "unclear": ""}]}, True),
    ({"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": ""}]},
     {"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R2"], "unclear": ""}]}, False),
    ({"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": ""}]},
     {"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": "why"}]}, False),
    ({"nonce": "n", "canary": "", "facts": []},
     {"nonce": "o", "canary": "", "facts": []}, False),
    # a hallucinated canary is noise, not disagreement: leak detection lives in validation
    ({"nonce": "n", "canary": "", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": ""}]},
     {"nonce": "n", "canary": "7f3a", "facts": [{"name": "O", "body": "x", "req": ["R1"], "unclear": ""}]}, True),
])
def test_formalize_agreement_compares_coverage_and_flags(a, b, agrees):
    assert rd._formalize_agrees(a, b) is agrees and rd._formalize_agrees(b, a) is agrees


def test_carried_only_brief_redacts_unlisted_requirements(tmp_path):
    root = _proj3(tmp_path)
    b = rd.brief(root, "formalize", root / "req.md", root / "m.als", assembled=True,
                 variant="carried-only")
    assert "R1. Every expense has one owner." in b["brief"]
    assert "R3. Every expense is filed within a week." not in b["brief"]
    assert "R3" not in b["brief"].split("Requirements:")[1].split("Scope:")[0]
    assert "out of scope" in b["brief"]
    recs = [json.loads(ln) for ln in rd._store(root, "briefs.jsonl").read_text().splitlines()]
    assert recs[-1]["contract"] == "readings-formalize-v4-carried-only"


def test_unknown_and_misplaced_variants_refuse(tmp_path):
    root = _proj3(tmp_path)
    with pytest.raises(rd.ReadingRefused, match="unknown variant"):
        rd.brief(root, "formalize", root / "req.md", root / "m.als", assembled=True, variant="nope")
    with pytest.raises(rd.ReadingRefused, match="assembled-formalize only"):
        rd.brief(root, "formalize", root / "req.md", root / "m.als", variant="carried-only")
    with pytest.raises(rd.ReadingRefused, match="assembled-formalize only"):
        rd.brief(root, "restate", root / "req.md", variant="carried-only")


def test_run_fresh_readers_variant_records_and_assembles(tmp_path, monkeypatch):
    root = _proj3(tmp_path)
    script = tmp_path / "reader.py"
    script.write_text(READER)
    log = tmp_path / "reader.log"
    monkeypatch.setenv("FAKE_READER_LOG", str(log))
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} {script}")
    out = rd.run_fresh_readers(root, root / "m.als", root / "req.md",
                               formalize_variant="carried-only")
    assert out["proven_fresh"] and out["compared"]["agree"]
    recs = [json.loads(ln) for ln in (root / ".deixon" / "judge.jsonl").read_text().splitlines()]
    formalize = [r for r in recs if r["prompt_version"].startswith("readings-formalize-")]
    assert len(formalize) == 2 and all(r["prompt_version"] == "readings-formalize-v4-carried-only"
                                       for r in formalize)


def test_tool_passes_the_formalize_variant(tmp_path, monkeypatch):
    from deixon_engine.mcp.server import build_server
    root = _proj3(tmp_path)
    script = tmp_path / "reader.py"
    script.write_text(READER)
    monkeypatch.setenv("FAKE_READER_LOG", str(tmp_path / "reader.log"))
    monkeypatch.setenv(jd.READER_ENV, f"{sys.executable} {script}")
    run = build_server(prerequisite_problems=[])._tool_manager._tools["run_fresh_readers"].fn
    out = run(str(root), str(root / "m.als"), str(root / "req.md"), formalize_variant="carried-only")
    assert out["proven_fresh"]
    recs = [json.loads(ln) for ln in (root / ".deixon" / "judge.jsonl").read_text().splitlines()]
    assert any(r["prompt_version"] == "readings-formalize-v4-carried-only" for r in recs)


def test_runner_surfaces_strip_warnings(tmp_path, monkeypatch):
    from test_judge import _stub_litellm
    root = _proj3(tmp_path)

    def formalize(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return {"content": json.dumps({"nonce": n, "canary": "", "facts": [
            {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1", "R3"],
             "unclear": ""},
            {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
             "unclear": ""}]}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}

    def restate(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return {"content": json.dumps({"nonce": n, "canary": "", "items": [
            {"id": f"R{i}", "restatement": f"R{i} says.", "unclear": False, "why": ""}
            for i in (1, 2, 3)]}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}

    _stub_litellm(monkeypatch, script=[formalize, restate, restate])
    _calibrated_formalize(monkeypatch)
    _api_choice(root)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    out = rd.run_fresh_readers(root, root / "m.als", root / "req.md", readers=1)
    assert out["proven_fresh"] and out["compared"]["agree"]
    assert len(out["warnings"]) == 1 and "R3" in out["warnings"][0]


def _repair_answers():
    bad = [{"name": "O", "body": "all e Expense | one e.owner", "req": ["R1"], "unclear": ""},
           {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
            "unclear": ""}]
    good = [{"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
            {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
             "unclear": ""}]
    return bad, good


def _repair_script(*facts_list):
    def answer(facts):
        def one(prompt):
            import re
            n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
            return {"content": json.dumps({"nonce": n, "canary": "", "facts": facts}),
                    "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}
        return one
    return [answer(f) for f in facts_list]


def _restate_pair():
    def restate(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return {"content": json.dumps({"nonce": n, "canary": "", "items": [
            {"id": f"R{i}", "restatement": f"R{i} says.", "unclear": False, "why": ""}
            for i in (1, 2)]}),
                "prompt_tokens": 10, "completion_tokens": 5, "model": "anthropic/claude-x"}
    return [restate, restate]


def test_repair_loop_fixes_an_alloy_slip_and_records_both_versions(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm
    bad, good = _repair_answers()
    calls = _stub_litellm(monkeypatch, script=_repair_script(bad, good) + _restate_pair())
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=1,
                               formalize_variant="full")
    assert out["proven_fresh"] and out["compared"]["agree"]
    recs = [json.loads(ln) for ln in (proj / ".deixon" / "judge.jsonl").read_text().splitlines()]
    versions = [r["prompt_version"] for r in recs if "formalize" in r["prompt_version"]]
    assert versions == ["readings-formalize-v4", "readings-formalize-v4-repair"]
    assert "type-check" in calls[1]["messages"][0]["content"]


def test_repair_exhaustion_refuses_with_the_last_error(proj, monkeypatch, tmp_path):
    from test_judge import _stub_litellm
    bad, _ = _repair_answers()
    _stub_litellm(monkeypatch, script=_repair_script(bad, bad, bad))
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    with pytest.raises(rd.ReadingRefused, match="type-check") as ei:
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=1,
                             formalize_variant="full")
    assert "3 attempts" in str(ei.value)


def test_formalize_end_to_end_through_the_recorded_envelope(proj, monkeypatch, tmp_path):
    """run_fresh_readers with the litellm layer served by the recorded cassette envelope (real field
    paths), not a hand-shaped stub: JSON answers in, assembled Alloy judged by Alloy out."""
    from test_judge_cassette import _replay

    def formalize(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return json.dumps({"nonce": n, "canary": "", "facts": [
            {"name": "O", "body": "all e: Expense | one e.owner", "req": ["R1"], "unclear": ""},
            {"name": "A", "body": "all e: Expense | no e.approver & e.owner", "req": ["R2"],
             "unclear": ""}]})

    def restate(prompt):
        import re
        n = re.search(r'"nonce": "([0-9a-f]{12})', prompt).group(1)
        return json.dumps({"nonce": n, "canary": "", "items": [
            {"id": "R1", "restatement": "One owner each.", "unclear": False, "why": ""},
            {"id": "R2", "restatement": "Approvers differ.", "unclear": False, "why": ""}]})

    _replay(monkeypatch, [formalize, formalize, restate, restate])
    _calibrated_formalize(monkeypatch)
    _api_choice(proj)
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv(jd.KEY_ENV, str(tmp_path / "k.key"))
    out = rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    assert out["proven_fresh"] and out["compared"]["agree"]
    assert len(out["readings"]) == 2
    texts = [open(p).read() for p in out["readings"]]
    assert all(t.startswith("-- @reading ") and "fact O {" in t for t in texts)
