"""The recovered-stub, waiver, and promote questions are registered kinds with answered rules.

accept_recovered, drop_recovered, waive_property, and promote_interface recorded
their questions under stub names no registry entry matched, so asked.jsonl
silently dropped them and open_questions never listed them. Every recorded
kind is now registered, each with the store state that answers it.
"""
import asyncio
import json
import shutil
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.elicitations import KINDS, TOOL, is_answered, open_questions
from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "workflow_scenarios" / "carry-ok"


def test_kinds_and_tools_cover_the_recovered_waive_and_promote_questions():
    assert {"accept-stub", "drop-stub", "waive-property", "promote-waive"} <= set(KINDS)
    assert TOOL["accept-stub"] == "accept_recovered"
    assert TOOL["drop-stub"] == "drop_recovered"
    assert TOOL["waive-property"] == "waive_property"
    assert TOOL["promote-waive"] == "promote_interface"


def test_every_recorded_kind_is_registered():
    import ast
    src = (ROOT / "src" / "deixon_engine" / "mcp" / "server.py").read_text()
    tree = ast.parse(src)
    used = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        if name in ("_ask_record", "record_asked") and len(node.args) >= 2:
            kind = node.args[1]
            if isinstance(kind, ast.Constant):
                used.add(kind.value)
    assert used <= set(KINDS), used - set(KINDS)


def test_accept_and_drop_answer_when_the_stub_is_disposed(tmp_path):
    p = tmp_path / ".deixon" / "workflow" / "recovered.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"stubs": {"k1": {"id": "R5", "status": "undisposed", "sentence": "R5: the pool never loses a job."}}}))
    assert not is_answered(tmp_path, "accept-stub", {"stub": "R5"})
    assert not is_answered(tmp_path, "drop-stub", {"stub": "R5"})
    assert not is_answered(tmp_path, "accept-stub", {"stub": "R9"})
    p.write_text(json.dumps({"stubs": {"k1": {"id": "R5", "status": "accepted", "sentence": "R5: the pool never loses a job."}}}))
    assert is_answered(tmp_path, "accept-stub", {"stub": "R5"})
    assert is_answered(tmp_path, "drop-stub", {"stub": "R5"})      # decided either way closes both


def _activate(run):
    for f in (FIX / "specs-r").iterdir():
        dst = run / "specs-r"
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, dst / f.name)
    from deixon_engine.workflow.active import record_active
    return record_active(run, module=str(run / "specs-r" / "Vault.tla"),
                         cfg=str(run / "specs-r" / "Vault.cfg"),
                         requirements=str(run / "specs-r" / "requirements.md"))


def test_waive_answers_when_a_fresh_waiver_exists(tmp_path):
    from deixon_engine.workflow.waivers import record_waiver
    _activate(tmp_path)
    about = {"property": "NoOverdraft"}
    assert not is_answered(tmp_path, "waive-property", about)
    record_waiver(tmp_path, "NoOverdraft", "counted elsewhere", {"action": "accept"})
    assert is_answered(tmp_path, "waive-property", about)
    assert not is_answered(tmp_path, "waive-property", {"property": "Other"})
    with open(tmp_path / "specs-r" / "Vault.tla", "a") as f:
        f.write("\n-- regenerated\n")
    assert not is_answered(tmp_path, "waive-property", about)     # void with the new text


def test_waive_answers_for_alloy_properties(tmp_path):
    from deixon_engine.workflow.active import record_active
    from deixon_engine.workflow.waivers import record_waiver
    (tmp_path / "r.als").write_text("sig Cell { v: Int }\n-- @req R1\nassert Bounded { all c: Cell | c.v >= 0 }\n"
                                    "check Bounded for 3\n")
    (tmp_path / "empty.tla").write_text("---- MODULE Empty ----\nEXTENDS Integers\n====\n")
    (tmp_path / "empty.cfg").write_text("SPECIFICATION Spec\n")
    record_active(tmp_path, module=str(tmp_path / "empty.tla"), cfg=str(tmp_path / "empty.cfg"),
                  requirements=str(tmp_path / "empty.tla"), alloy=str(tmp_path / "r.als"))
    about = {"property": "Bounded"}
    assert not is_answered(tmp_path, "waive-property", about)
    record_waiver(tmp_path, "Bounded", "counted elsewhere", {"action": "accept"})
    assert is_answered(tmp_path, "waive-property", about)


def test_promote_waive_answers_when_the_client_tree_records_it(tmp_path):
    client = tmp_path / "client"
    (client / ".deixon" / "workflow").mkdir(parents=True)
    about = {"provider": "shop", "version": "v3", "client": "c", "tree": str(client)}
    assert not is_answered(tmp_path, "promote-waive", about)
    assert not is_answered(tmp_path, "promote-waive", {"provider": "shop"})
    (client / ".deixon" / "workflow" / "waivers.jsonl").write_text(json.dumps(
        {"subject": "recheck", "provider": "shop", "version": "v3"}) + "\n")
    assert is_answered(tmp_path, "promote-waive", about)


def test_golden_accept_answers_when_the_store_holds_the_properties(tmp_path):
    store = tmp_path / "golden.json"
    about = {"store": str(store), "properties": ["S.tla:C.cfg:tla"]}
    assert not is_answered(tmp_path, "golden-accept", about)
    store.write_text(json.dumps({"properties": [{"spec": "S.tla", "cfg": "C.cfg", "lang": "tla"}]}))
    assert is_answered(tmp_path, "golden-accept", about)
    assert not is_answered(tmp_path, "golden-accept",
                           {"store": str(store), "properties": ["Other.tla:C.cfg:tla"]})


def test_issue_file_answers_when_the_manifest_records_filing(tmp_path):
    bundle = tmp_path / "b"
    bundle.mkdir()
    about = {"bundle": str(bundle)}
    assert not is_answered(tmp_path, "issue-file", about)
    (bundle / "manifest.json").write_text(json.dumps({"filed": {"issue_url": "https://x/1"}}))
    assert is_answered(tmp_path, "issue-file", about)


def _call(server, tool, args, *typed):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if isinstance(args.get("root"), str) and _P(args["root"]).is_dir():
        note_stateless(args["root"], "elicitation tests run outside a run")
    queue = list(typed)

    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def test_accept_pause_lists_open_then_answer_closes(tmp_path):
    p = tmp_path / ".deixon" / "workflow" / "recovered.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"stubs": {"k1": {"id": "R5", "status": "undisposed", "sentence": "R5: the pool never loses a job."}}}))
    server = build_server(prerequisite_problems=[])
    args = {"root": str(tmp_path), "stub": "R5", "wording": "my words"}
    out = _call(server, "accept_recovered", args, "what does accepting do?")
    assert out["paused_for_discussion"] is True
    listed = [q for q in open_questions(tmp_path) if q["kind"] == "accept-stub"]
    assert len(listed) == 1 and listed[0]["status"] == "discuss"
    out = _call(server, "accept_recovered", args, "yes")
    assert out["status"] == "accepted"
    assert not [q for q in open_questions(tmp_path) if q["kind"] == "accept-stub"]
