"""A question-shaped answer pauses any elicitation for discussion.

Every tool that asks the person through text forms handles a "discuss" answer
the same way: nothing is recorded as an answer, the question stays open, and
the result quotes what the person asked with what to do next (explain in chat,
then call the tool again). The coverage test pins "every": any elicit_text
caller without a discuss branch fails it.
"""
import asyncio
import json
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.mcp.server import build_server
from deixon_engine.survey.policy import load_policy

ROOT = Path(__file__).resolve().parent.parent


def _call(server, tool, args, *, elicit=None):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if isinstance(args.get("root"), str) and _P(args["root"]).is_dir():
        note_stateless(args["root"], "elicitation tests run outside a run")

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _typed(*answers):
    queue = list(answers)

    async def elicit(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})
    return elicit


def test_every_elicitation_tool_handles_discuss():
    import ast
    src = (ROOT / "src" / "deixon_engine" / "mcp" / "server.py").read_text()
    tree = ast.parse(src)
    missing = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.col_offset == 4:
            seg = ast.get_source_segment(src, node)
            if seg and "elicit_text(" in seg and '== "discuss"' not in seg and "== 'discuss'" not in seg:
                missing.append(node.name)
    assert missing == []


def test_choose_judge_pauses_without_recording_a_no(tmp_path):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)},
                elicit=_typed("what does hand-back mean?"))
    assert out["status"] == "unchosen" and out["paused_for_discussion"] is True
    assert out["their_question"] == {"yes": "what does hand-back mean?"}
    assert "choose_judge" in out["next"]
    assert not load_policy(tmp_path).judge.chosen
    open_q = _call(server, "open_questions", {"root": str(tmp_path)})
    jq = [q for q in open_q["open"] if q["kind"] == "judge-mode"]
    assert len(jq) == 1 and jq[0]["status"] == "discuss"
    out = _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_typed("yes"))
    assert out["status"] == "chosen"


def test_evidence_pause_lists_open_and_records_nothing(tmp_path):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_evidence_policy", {"root": str(tmp_path)},
                elicit=_typed("no", "what is a test env?"))
    assert out["status"] == "unchosen" and out["paused_for_discussion"] is True
    assert out["their_question"] == {"run_local": "no", "run_test_env": "what is a test env?"}
    assert not load_policy(tmp_path).evidence.chosen
    open_q = _call(server, "open_questions", {"root": str(tmp_path)})
    assert any(q["kind"] == "evidence-policy" and q["status"] == "discuss" for q in open_q["open"])


def test_setup_enable_pause_records_nothing(tmp_path, monkeypatch):
    (tmp_path / "k.key").write_text("sk-test")
    monkeypatch.setenv("DEIXON_JUDGE_KEY", str(tmp_path / "k.key"))
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_setup", {"root": str(tmp_path), "action": "enable"},
                elicit=_typed("what providers work?"))
    assert out["status"] == "not_enabled" and out["paused_for_discussion"] is True
    assert not (tmp_path / ".deixon" / "asked.jsonl").exists()


def test_free_text_dimension_pauses_instead_of_storing_garbage(tmp_path):
    from deixon_engine.deploy.store import DeploymentStore
    server = build_server(prerequisite_problems=[])
    args = {"root": str(tmp_path), "service": "mylib", "profile": "library", "dimension": "threads"}
    out = _call(server, "ask_deployment_question", args, elicit=_typed("what should threads be?"))
    assert out["status"] == "open" and out["paused_for_discussion"] is True
    assert out["their_question"] == {"answer": "what should threads be?"}
    assert not DeploymentStore(tmp_path).path("mylib", "library").exists()
    open_q = _call(server, "open_questions", {"root": str(tmp_path)})
    assert any(q["kind"] == "library" and q["status"] == "discuss" for q in open_q["open"])
    out = _call(server, "ask_deployment_question", args, elicit=_typed("8"))
    assert out["status"] == "answered"
