"""Upfront worst-case blanket approval (preview + one elicitation + bulk record).

The rule: one approval records the worst case for every open U0-family
question and confirms the covered deployment models; it never overwrites an
existing answer and always enumerates fresh.
"""

import asyncio
import json
from pathlib import Path

import mcp.types as mt
import pytest
import yaml
from mcp.client import Client

from answers_helper import person_froze
from deixon_engine.deploy.blanket import approval_message, collect, worst_case_token
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests/fixtures"
ELICITATION = {"action": "accept", "request_id": "test", "client": "test-client"}


def test_collect_on_codeless_root_is_refused(tmp_path):
    from deixon_engine.errors import Refusal
    with pytest.raises(Refusal, match="greenfield"):
        collect(str(tmp_path), "empty")


def test_worst_case_tokens_per_dimension():
    assert worst_case_token("python_runtime") == "unknown"
    assert worst_case_token("gil_specialisation") == "unknown"
    assert worst_case_token("java_runtime") == "unknown"
    assert worst_case_token("instances") == "worst case"
    assert worst_case_token("library_usage") == "worst case"
    assert worst_case_token("db_isolation") == "worst case"


def test_preview_lists_deployment_unknowns_with_tokens(tmp_path):
    import shutil
    root = tmp_path / "shopproj"
    shutil.copytree(FIX / "shop", root)
    plan = collect(str(root), "shop")
    assert plan["deployment"], "shop ships deployment files, so models are proposed"
    for entry in plan["deployment"]:
        store = DeploymentStore(str(root))
        assert entry["profile"] in store.profiles("shop")
        assert [d["dimension"] for d in entry["dims"]] == store.load("shop", entry["profile"]).unknown()
        for d in entry["dims"]:
            assert d["worst_case"] == worst_case_token(d["dimension"])


def test_preview_lists_typed_subjects_and_skips_answered(tmp_path):
    import shutil
    from deixon_engine.deploy.answers import QuestionAnswers
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    plan = collect(str(root), "shop")
    by_kind: dict[str, list] = {}
    for s in plan["subjects"]:
        by_kind.setdefault(s["kind"], []).append(s)
    assert by_kind.get("usage") and by_kind.get("failure")
    assert all(s["worst_case"] == "unknown" for ss in by_kind.values() for s in ss)
    assert all("question" in s and s["question"] for ss in by_kind.values() for s in ss)
    assert QuestionAnswers(str(root)).get(plan["subjects"][0]["subject"]) is None
    QuestionAnswers(str(root)).record("usage:orders.service.Order", "q", "threads", via="elicitation",
                                      elicitation=dict(ELICITATION))
    again = collect(str(root), "shop")
    assert "usage:orders.service.Order" not in [s["subject"] for s in again["subjects"]]
    assert "usage:orders.service.Order" in again["already_answered"]


def test_preview_excludes_what_has_no_worst_case(tmp_path):
    import shutil
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    plan = collect(str(root), "shop")
    reasons = {e["family"]: e["reason"] for e in plan["excluded"]}
    assert "options" in reasons and "scope" in reasons and "process_target" in reasons
    assert not [s for s in plan["subjects"] if s["kind"] in ("option", "process_target", "scope")]


def _qapp(root):
    pkg = root / "qapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""typed questions."""\n')
    (pkg / "cases.py").write_text(
        '"""QP/QL shapes. Never imported or run."""\nimport multiprocessing\nimport threading\n\n'
        'LOCK = threading.Lock()\nSPAWN = multiprocessing.get_context("spawn")\n\n\n'
        "def work():\n    return 0\n\n\n"
        "def shutdown():\n    pass\n\n\n"
        "def unknown_method():\n    p = multiprocessing.Process(target=work)\n    p.start()\n    p.join()\n\n\n"
        "def locked_bump(counter):\n    with LOCK:\n        counter.value += 1\n\n\n"
        "def lock_around_value():\n    counter = multiprocessing.Value(\"i\", 0)\n"
        "    p = SPAWN.Process(target=locked_bump, args=(counter,))\n    p.start()\n"
        "    with LOCK:\n        counter.value += 1\n    p.join()\n")
    return root


def test_preview_lists_process_questions_with_unknown(tmp_path):
    plan = collect(str(_qapp(tmp_path)), "qapp")
    kinds = {(s["subject"], s["kind"]) for s in plan["subjects"]}
    assert ("start_method:qapp.cases.unknown_method", "start_method") in kinds
    assert any(k == "process_lock" for _, k in kinds)
    assert ("progress:qapp.cases.shutdown", "progress") in kinds
    assert all(s["worst_case"] == "unknown" for s in plan["subjects"] if s["kind"] in ("start_method", "process_lock"))


def _call(root, service, typed, seen):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "blanket tests run outside a run")

    async def person(ctx, params):
        seen["message"] = params.message
        seen.setdefault("forms", []).append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": typed})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool("assume_worst_case", {"root": str(root), "service": service})
    return json.loads(asyncio.run(go()).content[0].text)


def test_approve_records_all_confirms_models_and_writes_the_blanket_record(tmp_path):
    import shutil
    from deixon_engine.deploy.answers import QuestionAnswers
    from deixon_engine.elicitations import is_answered
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    seen: dict = {}
    out = _call(root, "shop", "yes", seen)
    assert out["status"] == "assumed" and out["recorded"] > 5 and out["confirmed"]
    assert "1) Yes; 2) No" in seen["message"] and "Full table in chat" in seen["message"]
    for subject in ("usage:orders.service.Order", "failure:worker_kill"):
        if subject in out["subjects"]:
            assert QuestionAnswers(str(root)).get(subject)["answer"] == "unknown"
            assert is_answered(str(root), "question", {"subject": subject}) is True
    store = DeploymentStore(str(root))
    for profile in out["confirmed"]:
        assert store.load_stored("shop", profile).confirmed is True
    from deixon_engine.layout import state_path
    rec = json.loads(state_path(str(root), "blanket.json").read_text())["approvals"][-1]
    assert rec["service"] == "shop" and len(rec["subjects"]) == out["recorded"]


def test_decline_records_nothing(tmp_path):
    import shutil
    from deixon_engine.deploy.answers import QuestionAnswers
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    note_stateless(str(root), "blanket tests run outside a run")

    async def person(ctx, params):
        return mt.ElicitResult(action="decline", content={"answer": ""})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool("assume_worst_case", {"root": str(root), "service": "shop"})
    out = json.loads(asyncio.run(go()).content[0].text)
    assert out["status"] == "open" and "decline" in out["reason"]
    assert QuestionAnswers(str(root)).all() == {}
    from deixon_engine.layout import state_path
    assert not state_path(str(root), "blanket.json").exists()


def test_second_approve_is_nothing_open_without_asking(tmp_path):
    import shutil
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    assert _call(root, "shop", "yes", {})["status"] == "assumed"
    seen: dict = {}
    out = _call(root, "shop", "yes", seen)
    assert out["status"] == "nothing-open" and seen == {}


def test_approve_never_overwrites_person_answers(tmp_path):
    import shutil
    from deixon_engine.deploy.answers import QuestionAnswers
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    QuestionAnswers(str(root)).record("failure:worker_kill", "q", "no", via="elicitation",
                                      elicitation=dict(ELICITATION))
    (root / ".deixon").mkdir(exist_ok=True)
    (root / ".deixon/answers.yaml").write_text(yaml.safe_dump(
        {"decided_by": {"client": "file-c"}, "usage": {"orders.service.Order": "threads"}}))
    person_froze(str(root))
    out = _call(root, "shop", "yes", {})
    assert "failure:worker_kill" not in out["subjects"] and "usage:orders.service.Order" not in out["subjects"]
    assert QuestionAnswers(str(root)).get("failure:worker_kill")["answer"] is False
    assert QuestionAnswers(str(root)).get("usage:orders.service.Order")["answer"] == "threads"


def test_approve_without_a_client_is_refused(tmp_path):
    import shutil
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop/shop", root)
    note_stateless(str(root), "blanket tests run outside a run")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["assume_worst_case"].fn
    out = asyncio.run(fn(str(root), "shop", ctx=None))
    assert out["status"] == "open" and "cannot be asked" in out["reason"]


def test_approval_message_fits_one_form_even_at_scale():
    from deixon_engine.refine.questions import FORM_LIMIT
    plan = {"counts": {"subjects": 120, "models": 3,
                       "families": {"deployment": 39, "usage": 20, "progress": 25, "failure": 21,
                                    "process": 15}},
            "deployment": [{"service": "s", "profile": "p%d" % i} for i in range(3)]}
    assert len(approval_message(plan)) + 100 <= FORM_LIMIT


@pytest.mark.parametrize("lang,fixture", [("go", "go/deploy"), ("node", "node/classes"),
                                           ("java", "java/container")])
def test_inputs_branch_per_language(tmp_path, lang, fixture):
    import shutil
    from deixon_engine.deploy.blanket import _inputs
    root = tmp_path / "x"
    shutil.copytree(FIX / fixture, root)
    _index, _facts, got, fams = _inputs(str(root))
    assert got == lang and fams is not None


def test_golden_inputs_ignore_an_unfrozen_answers_file(tmp_path):
    # the chain golden re-checks rely on: exports carry no freeze record, so even a tracked
    # answers file reads as nothing (not frozen); verdicts stay answer-less.
    from deixon_engine.deploy.answers import QuestionAnswers, load_answers_file
    (tmp_path / ".deixon").mkdir(exist_ok=True)
    (tmp_path / ".deixon/answers.yaml").write_text(yaml.safe_dump(
        {"decided_by": {"client": "c"}, "usage": {"pkg.Pool": "threads"}}))
    assert load_answers_file(str(tmp_path)) is None
    assert QuestionAnswers(str(tmp_path)).all() == {}
