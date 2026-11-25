"""Fresh readers the engine runs itself, and a label for readings it did not run.

The drafting agent could hand over its own model as a "fresh" reading and clear the gate. Now:
1. with the person's reader command set, run_fresh_readers runs each reader in an empty folder with only its brief,
   and the gate counts only those readings: agent-supplied readings no longer clear it;
2. with none set, agent-supplied readings still clear the gate, labelled "recorded, not proven fresh";
3. refusals: no command, a command that fails, a command that is missing;
4. the gates report which it is (``fresh_readings``).
"""

import json
import sys

import pytest

from deixon_engine.forge import readings as rd
from deixon_engine.integrations.record import set_choice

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
if "write Alloy facts" in brief:
    print("Here is the file:\n```alloy\n-- @reading " + n + "\n-- @req R1\nfact O { all e: Expense | one e.owner }\n"
          "-- @req R2\nfact A { all e: Expense | no e.approver & e.owner }\n```")
else:
    print(json.dumps({"nonce": n, "canary": "", "items": [
        {"id": "R1", "restatement": "One owner each.", "unclear": False, "why": ""},
        {"id": "R2", "restatement": "Approvers are not the owner.", "unclear": False, "why": ""}]}))
'''


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "req.md").write_text(REQ)
    (tmp_path / "m.als").write_text(MODEL)
    set_choice(tmp_path, "fresh-readers", True)
    return tmp_path


@pytest.fixture
def reader(tmp_path, monkeypatch):
    script = tmp_path / "reader.py"
    script.write_text(READER)
    log = tmp_path / "reader.log"
    monkeypatch.setenv("FAKE_READER_LOG", str(log))
    monkeypatch.setenv(rd.READER_ENV, f"{sys.executable} {script}")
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
    assert len(runs) == 3 and all(r["cwd_files"] == [] for r in runs)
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


def test_without_a_reader_command_agent_readings_count_but_are_labelled(proj, monkeypatch):
    monkeypatch.delenv(rd.READER_ENV, raising=False)
    c, r = _agent_readings(proj)
    assert "not proven fresh" in c["origin"] and "not proven fresh" in r["origin"]
    assert rd.done_reasons(proj, proj / "req.md") == []                               # advisory: still clears
    assert rd.proof(proj, proj / "req.md") == "recorded, not proven fresh"


def test_refusals(proj, monkeypatch, tmp_path):
    monkeypatch.delenv(rd.READER_ENV, raising=False)
    with pytest.raises(rd.ReadingRefused, match="no reader command"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(rd.READER_ENV, "/no/such/reader-binary -p")
    with pytest.raises(rd.ReadingRefused, match="not found"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(rd.READER_ENV, f"{sys.executable} -c 'import sys; sys.exit(3)'")
    with pytest.raises(rd.ReadingRefused, match="exited 3"):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md")
    monkeypatch.setenv(rd.READER_ENV, f"{sys.executable} -c 'print(1)'")
    with pytest.raises(rd.ReadingRefused):
        rd.run_fresh_readers(proj, proj / "m.als", proj / "req.md", readers=0)


def test_extract_finds_the_reading_in_a_chatty_answer():
    out = "Sure.\n```alloy\n-- @reading 0123456789ab\nfact F { }\n```\nDone."
    assert rd._extract("formalize", out).startswith("-- @reading 0123456789ab")
    j = 'Here you go: {"nonce": "x", "items": []} thanks'
    assert json.loads(rd._extract("restate", j)) == {"nonce": "x", "items": []}


def test_the_gates_report_whether_readings_are_proven_fresh(proj, monkeypatch):
    monkeypatch.delenv(rd.READER_ENV, raising=False)
    from deixon_engine.mcp.server import build_server
    done_check = build_server(prerequisite_problems=[])._tool_manager._tools["done_check"].fn
    _agent_readings(proj)
    out = done_check(str(proj / "m.als"), str(proj / "req.md"), str(proj))
    assert out["fresh_readings"] == "recorded, not proven fresh"


def test_run_reader_refuses_directly(monkeypatch):
    """Rule 2: each refusal of run_reader itself (found by test_rules)."""
    b = {"brief": "restate these requirements", "kind": "restate"}
    monkeypatch.delenv(rd.READER_ENV, raising=False)
    with pytest.raises(rd.ReadingRefused, match="no reader command"):
        rd.run_reader(b)
    monkeypatch.setenv(rd.READER_ENV, "/no/such/reader-binary")
    with pytest.raises(rd.ReadingRefused, match="was not found"):
        rd.run_reader(b)
    monkeypatch.setenv(rd.READER_ENV, f"{sys.executable} -c 'import time; time.sleep(5)'")
    with pytest.raises(rd.ReadingRefused, match="ran past"):
        rd.run_reader(b, timeout=0.5)
    monkeypatch.setenv(rd.READER_ENV, f"{sys.executable} -c 'import sys; sys.exit(4)'")
    with pytest.raises(rd.ReadingRefused, match="exited 4"):
        rd.run_reader(b)
