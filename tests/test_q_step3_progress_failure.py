"""Deployment questions, step 3: F4 (progress and timeouts) and F5 (failure model).

F4 asks per operation "must it return once called: yes, yes within N seconds, or no?" (``progress:<op>``); F5 asks
which failures the code must survive (``failure:<kind>``). Both are typed answers stored like the others (elicited,
or from the headless ``.deixon/answers.yaml``, refused whole when malformed), and both drive the skeleton: an
operation callers expect to return gets weak fairness (``Fairness``, conjoined to ``Spec``) and a commented-out
candidate liveness property naming it; a failure answered yes gets a FALSE placeholder action with a template.

Real SANY and TLC run on the scaffold: refined the way an agent would, the candidate property holds under the
generated fairness, fails without it (stuttering), and fails once the worker-crash placeholder is written into
Next. Controls: no answers (or answers naming nothing in the slice) leave the skeleton byte-identical; the relevance
cap's declared set is unchanged; malformed answers are refused and nothing in the file is read.
"""

from __future__ import annotations

import asyncio
import json
import re
import textwrap
from pathlib import Path

import mcp.types as mt
import pytest
from answers_helper import person_froze  # the person's file, frozen when placed
from mcp.client import Client

from deixon_engine.checker.tlc import run_sany, run_tlc
from deixon_engine.errors import Refusal
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp import cli
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import RELEVANCE_CAP, generate
from deixon_engine.tla.text import read_module

EL = {"action": "accept", "request_id": "t-3", "client": "pytest", "client_version": "0", "at": 0.0}

POOL = '''
import threading


class Pool:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = []
        self._closed = False

    def submit(self, job):
        with self._lock:
            if self._closed:
                raise RuntimeError("closed")
            self._jobs.append(job)

    def close(self, timeout=None):
        with self._lock:
            self._closed = True
            self._jobs.clear()

    def closed_flag(self):
        return self._closed
'''

FNS = ["ppkg.pool.Pool.submit", "ppkg.pool.Pool.close"]

ANSWERS = """\
    decided_by: {client: client-q, by: maintainer, at: "2026-10-10"}
    progress:
      Pool.close: {expects_return: yes, within_s: 30}
      ppkg.pool.Pool.submit: no
    failure: {worker_kill: yes, conn_drop: no, sigterm: drain}
"""


def _pkg(root: Path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    pkg = root / "ppkg"
    pkg.mkdir(parents=True)
    note_stateless(str(root), "typed-question tests run outside a run")
    (pkg / "__init__.py").write_text('"""ppkg."""\n')
    (pkg / "pool.py").write_text(textwrap.dedent(POOL))
    return root


def _file(root: Path, text: str) -> None:
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "answers.yaml").write_text(textwrap.dedent(text))
    person_froze(root)


def _qa(root):
    from deixon_engine.deploy.answers import QuestionAnswers   # imported here so each test fails on its own
    return QuestionAnswers(root)


def _rec(answer, client="client-q"):
    return {"answer": answer, "elicitation": {"via": "answers-file", "client": client, "action": "accept"}}


def _gen(root, temporal=None, functions=FNS, module="Sl", **kw):
    index = build_index(root)
    kw = dict(kw, temporal=temporal) if temporal is not None else kw
    return generate(index, ("ppkg",), functions=functions, module=module, facts=concurrency_facts(index), **kw)


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _mcp(tool, args, *, elicit=None):
    server = build_server(prerequisite_problems=[])

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _sany(tmp_path: Path, text: str, sub: str = "sany"):
    mod = read_module(text)
    p = tmp_path / sub / f"{mod.name}.tla"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return run_sany(p)


TEMPORAL = {"progress:Pool.close": _rec({"expects_return": True, "within_s": 30.0}),
            "progress:ppkg.pool.Pool.submit": _rec({"expects_return": False, "within_s": None}),
            "failure:worker_kill": _rec(True), "failure:conn_drop": _rec(False), "failure:sigterm": _rec("drain")}


# ------------------------------------------------------------------------------------------ answers

def test_the_answers_file_gives_f4_and_f5_as_typed_answers(tmp_path):
    root = _pkg(tmp_path)
    _file(root, ANSWERS)
    qa = _qa(root).all()
    assert qa["progress:Pool.close"]["answer"] == {"expects_return": True, "within_s": 30.0}
    assert qa["progress:ppkg.pool.Pool.submit"]["answer"] == {"expects_return": False, "within_s": None}
    assert qa["failure:worker_kill"]["answer"] is True and qa["failure:conn_drop"]["answer"] is False
    assert qa["failure:sigterm"]["answer"] == "drain"
    assert qa["failure:sigterm"]["elicitation"]["client"] == "client-q"
    assert qa["failure:sigterm"]["elicitation"]["via"] == "answers-file"


@pytest.mark.parametrize("bad", [
    "progress: {Pool.close: maybe}",
    "progress: {Pool.close: {expects_return: no, within_s: 30}}",       # a bound only with yes
    "progress: {Pool.close: {expects_return: yes, within_s: -1}}",
    "progress: {Pool.close: {expects_return: yes, within_s: soon}}",
    "progress: {Pool.close: {within_s: 30}}",
    "progress: {Pool.close: {expects_return: yes, deadline: 3}}",
    "progress: {'not a name': yes}",
    "progress: [Pool.close]",
    "failure: {meteor: yes}",
    "failure: {sigterm: yes}",
    "failure: {worker_kill: often}",
])
def test_a_malformed_f4_or_f5_section_refuses_the_whole_file(tmp_path, bad):
    from deixon_engine.deploy.answers import AnswersFileError, load_answers_file
    root = _pkg(tmp_path)
    _file(root, 'decided_by: {client: client-q}\nfailure: {worker_kill: yes}\n' if bad.startswith("progress")
          else 'decided_by: {client: client-q}\nprogress: {Pool.close: yes}\n')
    assert load_answers_file(root) is not None                    # the well-formed half alone is read
    _file(root, 'decided_by: {client: client-q}\nsharing: {ppkg.pool.Pool: yes}\n' + bad + "\n")
    with pytest.raises(AnswersFileError):
        load_answers_file(root)
    assert _qa(root).all() == {}                                  # nothing in it is read


def test_typed_validation_refuses_malformed_f4_f5_answers(tmp_path):
    from deixon_engine.deploy.answers import resolve_typed, validate
    assert validate("progress:p.Pool.close", "yes") == {"expects_return": True, "within_s": None}
    assert validate("progress:p.Pool.close", {"expects_return": "yes", "within_s": "2.5"}) == \
        {"expects_return": True, "within_s": 2.5}
    assert validate("failure:sigterm", False) == "no" and validate("failure:partition", "no") is False
    for subject, answer in (("progress:x", "sometimes"), ("progress:x", {"expects_return": "no", "within_s": 1}),
                            ("failure:sigterm", "yes"), ("failure:meteor", "yes"), ("failure:worker_kill", "2")):
        with pytest.raises(Refusal):
            validate(subject, answer)
    with pytest.raises(Refusal):
        resolve_typed(None, "F5:meteor")
    with pytest.raises(Refusal):
        _qa(tmp_path).record("progress:x", "q", "maybe", via="elicitation", elicitation=dict(EL))
    assert resolve_typed(None, "F4:ppkg.pool.Pool.close")[:2] == ("progress:ppkg.pool.Pool.close", "progress")
    subject, kind, text = resolve_typed(None, "F5:sigterm")
    assert (subject, kind) == ("failure:sigterm", "failure") and text.endswith("SIGTERM: drain or kill?")   # the choices list the answers


def test_the_shell_records_the_files_f4_f5_answers_and_refuses_without_one(tmp_path):
    root = _pkg(tmp_path)
    code, out = cli._call(["answer_question", json.dumps({"root": str(root), "question_id": "F5:worker_kill"})])
    assert code == 2 and out["recorded_as_open"], out             # no file: the person is owed the question
    _file(root, ANSWERS)
    code, out = cli._call(["answer_question", json.dumps({"root": str(root), "question_id": "F4:Pool.close"})])
    assert code == 0 and out["answered_by"] == "client-q", out
    assert out["answer"] == {"expects_return": True, "within_s": 30.0}
    code, out = cli._call(["answer_question", json.dumps({"root": str(root), "question_id": "failure:sigterm"})])
    assert code == 0 and out["answer"] == "drain", out
    stored = _qa(root).stored()
    assert stored["progress:Pool.close"]["elicitation"]["via"] == "answers-file"
    assert stored["failure:sigterm"]["answer"] == "drain"


def test_elicited_f4_f5_answers_use_their_schemas_and_win_over_the_file(tmp_path):
    root = _pkg(tmp_path)
    seen = {}

    def answer(*typed):                                       # each form is typed text
        queue = list(typed)

        async def elicit(ctx, params):
            seen.setdefault("schemas", []).append(params.requested_schema)
            seen.setdefault("messages", []).append(params.message)
            return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})
        return elicit
    out = _mcp("answer_question", {"root": str(root), "question_id": "F4:ppkg.pool.Pool.close"},
               elicit=answer("yes", "5"))
    assert out["status"] == "answered" and out["answer"] == {"expects_return": True, "within_s": 5.0}, out
    assert all(set(s["properties"]) == {"answer"} for s in seen["schemas"]) and len(seen["schemas"]) == 2
    out = _mcp("answer_question", {"root": str(root), "question_id": "failure:sigterm"},
               elicit=answer("kill"))
    assert out["answer"] == "kill", out
    assert "1) drain; 2) kill; 3) no" in seen["messages"][2]
    out = _mcp("answer_question", {"root": str(root), "question_id": "failure:conn_drop"},
               elicit=answer("yes"))
    assert out["answer"] is True, out
    _file(root, ANSWERS)                                          # the file says drain; the person said kill
    assert _qa(root).all()["failure:sigterm"]["answer"] == "kill"
    assert _qa(root).all()["progress:ppkg.pool.Pool.close"]["answer"]["within_s"] == 5.0


def test_temporal_questions_lists_waits_and_guesses_failures(tmp_path):
    root = _pkg(tmp_path)
    (root / "ppkg" / "procs.py").write_text("import multiprocessing\n\n\ndef start():\n    "
                                            "multiprocessing.Process(target=print).start()\n")
    out = _tool("temporal_questions")(root=str(root))
    ops = {c["op"]: c for c in out["F4"]["operations"]}
    assert "ppkg.pool.Pool.close" in ops and "timeout=None" in ops["ppkg.pool.Pool.close"]["why"]
    assert "ppkg.pool.Pool.submit" not in ops and "ppkg.pool.Pool.closed_flag" not in ops
    f5 = {f["kind"]: f for f in out["F5"]["failures"]}
    assert f5["worker_kill"]["best_guess"] == "yes" and f5["worker_kill"]["at"].startswith("ppkg/procs.py:")
    assert f5["hostile_peer"]["best_guess"] == "no" and f5["sigterm"]["action"] == "SigTerm"
    _file(root, ANSWERS)
    out = _tool("temporal_questions")(root=str(root))
    assert out["F4"]["answered"]["Pool.close"]["by"] == "answered by client-q"
    assert out["F5"]["answered"]["sigterm"]["answer"] == "drain"
    flq = _tool("propose_deployment_model")(root=str(root), service="ppkg")["first_look_questions"]
    assert flq["F4"]["id"] == "F4" and flq["F5"]["id"] == "F5"


# ------------------------------------------------------------------------------------------ skeleton

def test_no_answers_leave_the_skeleton_byte_identical(tmp_path):
    root = _pkg(tmp_path)
    base = _gen(root).text
    assert "Fairness ==" not in base and "F4" not in base and "F5" not in base
    assert _gen(root, temporal={}).text == base
    # answers naming nothing in this slice, or failures all answered no, change nothing either
    assert _gen(root, temporal={"progress:other.Thing.stop": _rec({"expects_return": True, "within_s": None}),
                                "failure:worker_kill": _rec(False), "failure:sigterm": _rec("no")}).text == base
    # nor does the tool, with no file, a file without F4/F5, or a malformed file (refused, nothing read)
    gs = _tool("generate_skeleton")
    assert gs(root=str(root), bundle="ppkg", functions=FNS, module="Sl")["text"] == base
    _file(root, 'decided_by: {client: client-q}\nsharing: {ppkg.pool.Pool: yes}\n')
    out = gs(root=str(root), bundle="ppkg", functions=FNS, module="Sl")
    assert out["text"] == base and "temporal" not in out
    _file(root, 'decided_by: {client: client-q}\nmeteor_section: {x: 1}\nfailure: {worker_kill: yes}\n')
    out = gs(root=str(root), bundle="ppkg", functions=FNS, module="Sl")
    assert out["text"] == base and "unknown section" in out["answers_file_refused"]


def test_answers_scaffold_fairness_a_candidate_property_and_failure_placeholders(tmp_path):
    root = _pkg(tmp_path)
    base = _gen(root)
    sk = _gen(root, temporal=TEMPORAL)
    mod = read_module(sk.text)
    # the relevance cap's declared set and the variables are unchanged: the scaffold declares nothing
    assert sk.slice["declared"] == base.slice["declared"] and mod.variables == read_module(base.text).variables
    assert mod.definitions["Spec"].body.strip() == "Init /\\ [][Next]_vars /\\ Fairness"
    fair = mod.definitions["Fairness"].body
    assert "WF_vars(\\E t \\in 1..Threads : Close(t))" in fair
    assert "Submit" not in fair and "WorkerCrash" not in fair and "SigTerm" not in fair
    # the candidate property names the operation, commented out; the bound in seconds gets its tick form
    assert '\\*   CloseReturns == \\A t \\in 1..Threads : pc[t] = "Close" ~> pc[t] = "Done"' in sk.text
    assert "CloseNotStuck == " in sk.text and "CloseInTime == " in sk.text and "within 30 s" in sk.text
    assert "CloseReturns" not in mod.definitions
    assert "F4: callers expect close to return within 30 s (answered by client-q)" in sk.text
    assert "F4: callers do not rely on submit returning (answered by client-q)" in sk.text
    # failures answered yes get a FALSE, not-checked placeholder; one answered no gets none
    assert mod.definitions["WorkerCrash"].body.strip() == "FALSE" and mod.definitions["WorkerCrash"].params
    assert mod.definitions["SigTerm"].body.strip() == "FALSE" and "must drain" in sk.text
    assert "ConnDrop" not in mod.definitions
    for n in ("WorkerCrash", "SigTerm"):
        assert mod.definitions[n].tags.not_checked and not mod.definitions[n].tags.code
    assert "@code <library.Class.method> for a library call" in sk.text
    r = _sany(tmp_path, sk.text)
    assert r.ok, r.errors


def test_the_scaffold_adds_no_lint_finding(tmp_path):
    from deixon_engine.compose.interfaces import library
    from deixon_engine.lints.tla import lint_static
    from deixon_engine.survey.coverage import spec_code_refs
    from deixon_engine.tla.cfg import load_cfg
    root = _pkg(tmp_path)
    index = build_index(root)
    codes = []
    for i, text in enumerate((_gen(root).text, _gen(root, temporal=TEMPORAL).text)):
        d = tmp_path / f"lint{i}"
        d.mkdir()
        (d / "Sl.tla").write_text(text)
        (d / "Sl.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nCONSTANTS Threads = 2\nInstances = 1\n")
        mod = read_module(text, d / "Sl.tla")
        refs = {r for r in spec_code_refs(d / "Sl.tla") if index.resolve(r) is not None}
        codes.append(sorted(f.code for f in lint_static(mod, load_cfg(d / "Sl.cfg"), code_symbols=refs,
                                                        library=library(index, None), code_root=index.root,
                                                        code_index=index)))
    assert codes[1] == codes[0], codes


def test_a_dotted_tail_matches_only_on_a_name_boundary(tmp_path):
    root = _pkg(tmp_path)
    base = _gen(root).text
    for key in ("ool.close", "close_all", "Pool.clos"):
        assert _gen(root, temporal={f"progress:{key}": _rec({"expects_return": True, "within_s": None})}).text \
            == base, key
    assert "Fairness ==" in _gen(root, temporal={"progress:close": _rec({"expects_return": True,
                                                                         "within_s": None})}).text


def test_the_tool_builds_the_scaffold_from_the_file_and_from_elicited_answers(tmp_path):
    root = _pkg(tmp_path)
    gs = _tool("generate_skeleton")
    _file(root, ANSWERS)
    out = gs(root=str(root), bundle="ppkg", functions=FNS, module="Sl")
    assert out["text"] == _gen(root, temporal=TEMPORAL).text
    assert out["temporal"]["failure:sigterm"] == {"answer": "drain", "by": "answered by client-q"}
    (root / ".deixon" / "answers.yaml").unlink()
    _qa(root).record("failure:partition", "q", "yes", via="elicitation", elicitation=dict(EL))
    out = gs(root=str(root), bundle="ppkg", functions=FNS, module="Sl")
    assert "PeerSilent == FALSE" in out["text"] and "answered by a person (elicitation t-3)" in out["text"]
    assert "Fairness ==" not in out["text"]


def test_the_relevance_cap_holds_with_answers(tmp_path):
    attrs = [f"a{i}" for i in range(12)]
    body = "\n".join(f"        self.{a} = 0" for a in attrs)
    use = "\n".join(f"        self.{a} = self.{a} + 1" for a in attrs)
    src = (f"class Wide:\n    def __init__(self):\n{body}\n\n    def bump(self):\n{use}\n\n"
           f"    def stop(self):\n{use}\n")
    pkg = tmp_path / "ppkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "wide.py").write_text(src)
    fns = ["ppkg.wide.Wide.bump", "ppkg.wide.Wide.stop"]
    base = _gen(tmp_path, functions=fns, module="W")
    sk = _gen(tmp_path, functions=fns, module="W",
              temporal={"progress:Wide.stop": _rec({"expects_return": True, "within_s": None}),
                        "failure:worker_kill": _rec(True)})
    vb, vs = read_module(base.text).variables, read_module(sk.text).variables
    assert vs == vb and len([v for v in vs if v != "pc"]) <= RELEVANCE_CAP
    assert sk.slice["declared"] == base.slice["declared"] and sk.slice["ranked_out"] == base.slice["ranked_out"]
    assert "Stop(t))" in read_module(sk.text).definitions["Fairness"].body


# ------------------------------------------------------------------------------------------ TLC on the scaffold

def _refined(text: str, *, crash: bool = False, fairness: bool = True) -> str:
    """The scaffold as an agent refines it: Init, Close's body, Next, and the candidate property uncommented."""
    def sub(pattern, repl):
        nonlocal text
        new = re.sub(pattern, lambda m: repl, text, count=1, flags=re.M)
        assert new != text, pattern
        text = new
    sub(r"^Init == FALSE$", 'Init == /\\ Pool_lock = 0 /\\ closed = FALSE /\\ jobs = 0\n'
                            '        /\\ pc = [t \\in 1..Threads |-> "Close"]')
    sub(r"^Close\(t\) == FALSE$", 'Close(t) == /\\ pc[t] = "Close" /\\ closed\' = TRUE /\\ jobs\' = 0\n'
                                  '             /\\ pc\' = [pc EXCEPT ![t] = "Done"] /\\ UNCHANGED Pool_lock')
    sub(r"^WorkerCrash\(w\) == FALSE$", 'WorkerCrash(w) == /\\ pc[w] = "Close" /\\ pc\' = [pc EXCEPT ![w] = "dead"]\n'
                                        '                   /\\ UNCHANGED <<Pool_lock, closed, jobs>>')
    sub(r"^Next == FALSE$", "Next == \\/ \\E t \\in 1..Threads : Close(t)" +
        ("\n        \\/ \\E w \\in 1..Threads : WorkerCrash(w)" if crash else ""))
    sub(r"^\\\*   CloseReturns == ", "CloseReturns == ")
    if not fairness:
        sub(r"^Spec == Init /\\ \[\]\[Next\]_vars /\\ Fairness$", "Spec == Init /\\ [][Next]_vars")
    return text


def _tlc(tmp_path: Path, text: str, sub: str):
    d = tmp_path / sub
    d.mkdir()
    (d / "Sl.tla").write_text(text)
    (d / "Sl.cfg").write_text("SPECIFICATION Spec\nCONSTANTS Threads = 2\nInstances = 1\nINVARIANT TypeOK\n"
                              "PROPERTY CloseReturns\n")
    return run_tlc(d / "Sl.tla", d / "Sl.cfg", deadlock=False, timeout=120)


def test_tlc_the_candidate_property_holds_under_the_generated_fairness_only(tmp_path):
    root = _pkg(tmp_path)
    text = _gen(root, temporal=TEMPORAL).text
    good = _tlc(tmp_path, _refined(text), "fair")
    assert good.outcome == "clean" and good.distinct_states and good.distinct_states > 1, good.message
    unfair = _tlc(tmp_path, _refined(text, fairness=False), "unfair")
    assert unfair.outcome == "property" and unfair.violated == "CloseReturns", unfair.message
    # the F5 placeholder, once written into Next, breaks the property even under fairness: a crashed worker never
    # returns from close
    crash = _tlc(tmp_path, _refined(text, crash=True), "crash")
    assert crash.outcome == "property" and crash.violated == "CloseReturns", crash.message
