"""Deployment questions, step 1: the headless answers file
``.deixon/answers.yaml``, the evidence policy asked once, ``confirm_deployment_model``'s corrections, the CLI's
recorder, and the database dimensions answered not-applicable from the code.

Headless sessions refuse every elicitation. The answers file is the person's answers
written before the run: each tool that would ask returns the file's answer, records it where answers live, and labels
it "answered by <client>". Controls: no file (the refusal stays), a file with no client (refused, nothing read), and
an answer given by elicitation (wins over the file's).
"""

import asyncio
import json
import textwrap

import pytest

import mcp.types as mt
from mcp.client import Client

from deixon_engine.deploy.infer import propose
from answers_helper import person_froze  # the person's file, frozen when placed
from deixon_engine.deploy.model import DIMENSIONS, DeploymentModel, Value
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.elicitations import open_questions
from deixon_engine.index.python import build_index
from deixon_engine.mcp.headless import call_tool as _headless_call
from deixon_engine.mcp.server import _model, build_server
from deixon_engine.sharing import SharingAnswers
from deixon_engine.survey.policy import load_policy

LIB = '''
"""A small library. Never imported or run."""
import multiprocessing


class Counter:
    def __init__(self):
        self.n = 0

    def bump(self):
        n = self.n
        self.n = n + 1


def work():
    return 0


def unknown_method():
    p = multiprocessing.Process(target=work)
    p.start()
    p.join()
'''


def _lib(root):
    from deixon_engine.refine.begin import note_stateless
    pkg = root / "qlib"
    pkg.mkdir(parents=True)
    note_stateless(str(root), "answers-file tests run outside a run")
    (pkg / "__init__.py").write_text('"""qlib."""\n')
    (pkg / "core.py").write_text(textwrap.dedent(LIB))
    return root


def _file(root, text):
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "answers.yaml").write_text(textwrap.dedent(text))
    person_froze(root)


def _cli(tool, args):
    return _headless_call(tool, args)


def _mcp(server, tool, args, *, elicit=None):
    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


ANSWERS = """\
    decided_by: {client: client-q, by: maintainer, at: "2026-10-10"}
    deployment:
      profile: library
      dimensions: {python_runtime: cpython-gil, library_usage: several threads, gil_specialisation: warmed}
      confirm: true
    evidence: {modes: [static], bug_requires: statically confirmed}
    sharing: {qlib.core.Counter: no}
    start_method: {qlib.core.unknown_method: spawn}
"""


def test_without_the_file_headless_still_refuses(tmp_path):
    root = _lib(tmp_path)
    out = _cli("choose_evidence_policy", {"root": str(root)})
    assert out["status"] == "unchosen" and out["recorded_as_open"] is True, out
    out = _cli("ask_deployment_question", {"root": str(root), "service": "qlib", "profile": "library",
                                                  "dimension": "python_runtime"})
    assert out["recorded_as_open"]


def test_a_file_without_a_client_is_never_read(tmp_path):
    root = _lib(tmp_path)
    _file(root, ANSWERS.replace("decided_by: {client: client-q, by: maintainer, at: \"2026-10-10\"}",
                                "decided_by: {by: maintainer}"))
    out = _cli("choose_evidence_policy", {"root": str(root)})
    assert not load_policy(root).evidence.chosen
    assert "answered by" not in _model(str(root), "qlib", "library").label()


def test_the_file_answers_every_elicitation_tool_headless(tmp_path):
    root = _lib(tmp_path)
    _file(root, ANSWERS)
    out = _cli("choose_evidence_policy", {"root": str(root)})
    assert out["status"] == "chosen" and out["answered_by"] == "client-q", out
    ev = load_policy(root).evidence
    assert ev.chosen and ev.decided_by["client"] == "client-q" and ev.decided_by["via"] == "answers-file"
    for dim, want in (("python_runtime", "cpython-gil"), ("library_usage", "several threads")):
        out = _cli("ask_deployment_question", {"root": str(root), "service": "qlib", "profile": "library",
                                                      "dimension": dim})
        assert out["status"] == "answered" and out["answered_by"] == "client-q", out
        m = DeploymentStore(root).load_stored("qlib", "library")
        assert m.get(dim) == want and m.values[dim].source == "answered by client-q (answers.yaml)"
    out = _cli("confirm_deployment_model", {"root": str(root), "service": "qlib", "profile": "library"})
    assert out["status"] == "confirmed", out
    label = _model(str(root), "qlib", "library").label()
    assert label.startswith("library (confirmed): a library") and label.endswith("; answered by client-q"), label
    out = _cli("answer_sharing_question", {"root": str(root), "question_id": "sharing:qlib.core.Counter"})
    assert out["shared"] is False and out["answered_by"] == "client-q", out
    assert SharingAnswers(root).get("qlib.core.Counter")["elicitation"]["via"] == "answers-file"
    out = _cli("answer_question", {"root": str(root), "question_id": "start_method:qlib.core.unknown_method"})
    assert out["answer"] == "spawn" and out["answered_by"] == "client-q", out
    assert not [q for q in open_questions(root) if q["kind"] != "question"], open_questions(root)


def test_the_label_names_the_client_even_before_any_tool_runs(tmp_path):
    root = _lib(tmp_path)
    _file(root, ANSWERS)
    m = _model(str(root), "qlib", "library")
    assert m.get("python_runtime") == "cpython-gil" and m.confirmed
    assert "answered by client-q" in m.label()


def test_an_elicited_answer_wins_over_the_file(tmp_path, admitting_pool):
    root = _lib(tmp_path)
    _file(root, ANSWERS)
    server = build_server(prerequisite_problems=[])
    out = _mcp(server, "answer_sharing_question", {"root": str(root), "question_id": "sharing:qlib.core.Counter"})
    assert out["answered_by"] == "client-q"
    SharingAnswers(root).record("qlib.core.Counter", "q", True, via="elicitation",
                                elicitation={"action": "accept", "request_id": "e-1"})
    from deixon_engine.mcp.server import _sharing_answers
    answers, _ = _sharing_answers(str(root), build_index(str(root)))
    assert answers["qlib.core.Counter"]["shared"] is True


def test_the_evidence_policy_is_not_asked_again_once_chosen(tmp_path, admitting_pool):
    root = _lib(tmp_path)
    server = build_server(prerequisite_problems=[])
    asked = []

    typed = ["yes", "no", "none", "none"]               # one text form per field; no environment after No

    async def elicit(ctx, params):
        asked.append(params)
        return mt.ElicitResult(action="accept", content={"answer": typed[len(asked) - 1]})
    first = _mcp(server, "choose_evidence_policy", {"root": str(root)}, elicit=elicit)
    assert first["status"] == "chosen" and len(asked) == 4
    again = _mcp(server, "choose_evidence_policy", {"root": str(root)}, elicit=elicit)
    assert again["status"] == "chosen" and again["already_chosen"] and len(asked) == 4, again
    assert again["evidence"]["modes"] == ["static", "run_local"]
    out = _cli("choose_evidence_policy", {"root": str(root)})        # the shell too: no refusal
    assert out["already_chosen"]


def _known_model(root):
    m = DeploymentModel("shop", "prod")
    for d in DIMENSIONS:
        m.values[d] = Value("1" if d in ("instances", "processes", "threads") else "", "test", "inferred")
    DeploymentStore(root).save_proposal(m)


def test_corrections_are_read(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "answers-file tests run outside a run")
    _known_model(tmp_path)
    server = build_server(prerequisite_problems=[])

    pages = []

    async def elicit(ctx, params):                                               # one form per page
        pages.append(params.message)
        typed = "No; threads: 8; profile: library\nsomething else" if len(pages) == 1 else "yes"
        return mt.ElicitResult(action="accept", content={"answer": typed})      # typed, after "No"
    out = _mcp(server, "confirm_deployment_model", {"root": str(tmp_path), "service": "shop", "profile": "prod"},
               elicit=elicit)
    assert out["status"] == "unconfirmed" and out["corrections_applied"] == {"threads": "8"}, out
    assert out["profile_correction"] == "library" and out["unparsed"] == "something else"
    assert len(pages) >= 2 and all(len(p) <= 280 for p in pages)
    m = DeploymentStore(tmp_path).load("shop", "prod")
    assert m.get("threads") == "8" and m.values["threads"].status == "answered" and not m.confirmed


def test_headless_records_no_confirmation_while_dimensions_are_unknown(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "answers-file tests run outside a run")
    (tmp_path / "b").mkdir(exist_ok=True)
    note_stateless(str(tmp_path / "b"), "answers-file tests run outside a run")
    m = DeploymentModel("shop", "prod")
    DeploymentStore(tmp_path).save_proposal(m)                       # every dimension unknown
    out = _cli("confirm_deployment_model", {"root": str(tmp_path), "service": "shop", "profile": "prod"})
    assert out["status"] == "unconfirmed", out
    kinds = {q["kind"] for q in open_questions(tmp_path)}
    assert "confirm-deployment" not in kinds and "deployment" in kinds, kinds
    # control: with every dimension known, the confirmation is what is owed
    _known_model(tmp_path / "b")
    _cli("confirm_deployment_model", {"root": str(tmp_path / "b"), "service": "shop", "profile": "prod"})
    assert {q["kind"] for q in open_questions(tmp_path / "b")} == {"confirm-deployment"}


MANIFEST = """\
    apiVersion: apps/v1
    kind: Deployment
    metadata:
      name: svc
    spec:
      replicas: 2
"""


def test_database_dimensions_not_applicable_without_sql(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "svc.yaml").write_text(textwrap.dedent(MANIFEST))
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "__init__.py").write_text("def handler():\n    return 1\n")
    m = next(iter(propose(tmp_path, "svc", index=build_index(str(tmp_path))).values()))
    for d in ("db_engine", "db_isolation"):
        assert m.values[d].status == "not-applicable" and "no SQL" in m.values[d].source, m.values[d]
    # control: with SQL in the code, the engine is still a question
    (tmp_path / "svc" / "db.py").write_text("def save(cur):\n    cur.execute(\"UPDATE orders SET paid = 1\")\n")
    m = next(iter(propose(tmp_path, "svc", index=build_index(str(tmp_path))).values()))
    assert m.values["db_engine"].status == "unknown"


# requirements questions from the file

QUESTIONS_FILE = """
decided_by: {client: client-q, by: maintainer, at: "2026-10-10"}
questions: {QID1: "the pool is shared", QID2: 2, QID3: true, QID4: null}
"""


def _qid(kind, text):
    from deixon_engine.refine.questions import question_id
    return question_id(kind, text)


def test_the_file_answers_ask_user_from_the_shell(tmp_path):
    from deixon_engine.refine.questions import QuestionLog
    root = _lib(tmp_path)
    qid = _qid("custom", "Is the pool shared?")
    _file(root, QUESTIONS_FILE.replace("QID1", qid).replace("QID2", "Q-x").replace("QID3", "Q-y")
          .replace("QID4", "Q-z"))
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                                  "requirement_ids": ["R1"]})
    assert out["status"] == "answered" and out["answer"] == "the pool is shared", out
    assert out["via"] == "answers-file"
    q = QuestionLog(root).questions()[qid]
    assert q.status == "answered" and q.elicitation["client"] == "client-q"
    assert q.elicitation["via"] == "answers-file" and "sha256" in q.elicitation


def test_a_file_answer_outside_the_choices_needs_follow_up(tmp_path):
    root = _lib(tmp_path)
    qid = _qid("custom", "Pick one?")
    _file(root, QUESTIONS_FILE.replace("QID1", qid).replace("QID2", "Q-x").replace("QID3", "Q-y")
          .replace("QID4", "Q-z"))
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "Pick one?",
                                  "requirement_ids": ["R1"], "choices": ["alpha", "beta"]})
    assert out["status"] == "answered" and "needs_follow_up" in out, out


def test_a_missing_key_falls_through_to_refusal(tmp_path):
    root = _lib(tmp_path)
    _file(root, QUESTIONS_FILE.replace("QID1", "Q-other").replace("QID2", "Q-x").replace("QID3", "Q-y")
          .replace("QID4", "Q-z"))
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                                  "requirement_ids": ["R1"]})
    assert out["status"] == "open" and "elicitation" in out["reason"], out


def test_numbers_bools_and_nulls_coerce_or_skip(tmp_path):
    root = _lib(tmp_path)
    b, c, d = _qid("custom", "B?"), _qid("custom", "C?"), _qid("custom", "D?")
    _file(root, QUESTIONS_FILE.replace("QID1", "Q-x").replace("QID2", b).replace("QID3", c)
          .replace("QID4", d))
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "B?",
                                  "requirement_ids": ["R1"]})
    assert out["answer"] == "2", out
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "C?",
                                  "requirement_ids": ["R1"]})
    assert out["answer"] == "yes", out
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "D?",
                                  "requirement_ids": ["R1"]})
    assert out["status"] == "open", out      # null skipped, nothing left


def test_a_malformed_questions_section_falls_through_to_open(tmp_path):
    from deixon_engine.deploy.answers import AnswersFileError, load_answers_file
    from deixon_engine.refine.questions import QuestionLog
    root = _lib(tmp_path)
    qid = _qid("custom", "Is the pool shared?")
    _file(root, 'decided_by: {client: client-q}\nquestions: ["not", "a", "mapping"]\n')
    with pytest.raises(AnswersFileError, match="must be a mapping"):
        load_answers_file(root)
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                                  "requirement_ids": ["R1"]})
    assert out["status"] == "open", out
    assert QuestionLog(root).questions()[qid].status == "open"
    _file(root, 'decided_by: {client: client-q}\nquestions: {%s: [a, b]}\n' % qid)
    with pytest.raises(AnswersFileError, match="must be text"):
        load_answers_file(root)
    out = _cli("ask_user", {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                                  "requirement_ids": ["R1"]})
    assert out["status"] == "open", out


def test_the_file_answers_through_mcp_without_elicitation(tmp_path, admitting_pool):
    from deixon_engine.mcp.server import build_server
    root = _lib(tmp_path)
    qid = _qid("custom", "Is the pool shared?")
    _file(root, QUESTIONS_FILE.replace("QID1", qid).replace("QID2", "Q-x").replace("QID3", "Q-y")
          .replace("QID4", "Q-z"))
    out = _mcp(build_server(prerequisite_problems=[]), "ask_user",
               {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                "requirement_ids": ["R1"]})
    assert out["status"] == "answered" and out["answer"] == "the pool is shared", out
    assert out["via"] == "answers-file"


def test_a_file_provenance_without_its_shape_is_refused(tmp_path):
    from deixon_engine.errors import Refusal
    from deixon_engine.refine.questions import QuestionLog
    log = QuestionLog(tmp_path)
    q = log.ask("custom", "Is the pool shared?", ["R1"])
    with pytest.raises(Refusal, match="MCP elicitation"):
        log.record_answer(q.id, "yes", via="answers-file", elicitation={"action": "accept"})
