"""The F4 progress scaffold reaches the methods an answer is about, and temporal_questions marks answers.

An answer on ``FTPServer.close_all`` gave no F4 on the slice listing
``_SpawnerBase.close_all`` (which overrides it), and ``temporal_questions`` listed answered operations without saying
so. Here: an answer on ``pkg.Base.m`` reaches every override or implementation of ``m`` (through a mixin too); an
answer on a subclass that inherits ``m`` reaches the base method a slice lists only when the slice is about that
subclass; an operation's own answer always wins; and ``F4`` marks answered operations, lists answered ones it would
not ask about, and stops asking them. Controls: no answers, or answers on unrelated classes, change no byte.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_sany
from answers_helper import person_froze  # the person's file, frozen when placed
from deixon_engine.deploy.temporal import f4_question, mark_answered
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import generate
from deixon_engine.tla.text import read_module

EL = {"action": "accept", "request_id": "t-105", "client": "pytest", "client_version": "0", "at": 0.0}

SERVERS = '''
import threading


class Acceptor:
    def close_all(self):
        pass


class FTPServer(Acceptor):
    def __init__(self):
        self._lock = threading.Lock()
        self._conns = []

    def serve_forever(self, timeout=None):
        with self._lock:
            self._conns.append(1)

    def close_all(self):
        with self._lock:
            self._conns.clear()


class _SpawnerBase(FTPServer):
    def __init__(self):
        super().__init__()
        self._tasks = []

    def serve_forever(self, timeout=None):
        self._tasks.append(1)

    def close_all(self):
        self._tasks.clear()


class Threaded(_SpawnerBase):
    def start(self):
        self._started = True


class Other:
    def close_all(self):
        self._x = []


class Mixin:
    def close_all(self):
        self._m = []


class Mixed(Mixin, FTPServer):
    pass
'''

SP = "spkg.servers."


def _pkg(root: Path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    pkg = root / "spkg"
    pkg.mkdir(parents=True)
    note_stateless(str(root), "override tests run outside a run")
    (pkg / "__init__.py").write_text('"""spkg."""\n')
    (pkg / "servers.py").write_text(textwrap.dedent(SERVERS))
    return root


def _rec(answer, client="client-b"):
    return {"answer": answer, "elicitation": {"via": "answers-file", "client": client, "action": "accept"}}


YES30 = {"expects_return": True, "within_s": 30.0}
YES = {"expects_return": True, "within_s": None}
NO = {"expects_return": False, "within_s": None}


def _gen(root, functions, temporal=None, **kw):
    index = build_index(root)
    kw = dict(kw, temporal=temporal) if temporal is not None else kw
    return generate(index, ("spkg",), functions=[SP + f for f in functions], module="Sl",
                    facts=concurrency_facts(index), **kw)


def _fair(text: str) -> str:
    mod = read_module(text)
    return mod.definitions["Fairness"].body if "Fairness" in mod.definitions else ""


def _f4(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith("\\* F4:")]


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _file(root: Path, text: str) -> None:
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "answers.yaml").write_text(textwrap.dedent(text))
    person_froze(root)


# ------------------------------------------------------------------------------------------ skeleton

def test_an_answer_on_the_base_method_reaches_its_override(tmp_path):
    root = _pkg(tmp_path)
    fns = ["_SpawnerBase.close_all", "_SpawnerBase.serve_forever"]
    base = _gen(root, fns)
    assert _gen(root, fns, temporal={}).text == base.text
    sk = _gen(root, fns, temporal={f"progress:{SP}FTPServer.close_all": _rec(YES30)})
    fair = _fair(sk.text)
    assert "WF_vars(\\E t \\in 1..Threads : CloseAll(t))" in fair
    assert "ServeForever" not in fair                     # the other method of the class is not answered
    assert _f4(sk.text) == [
        "\\* F4: callers expect close_all to return within 30 s (answered by client-b, for "
        "spkg.servers.FTPServer.close_all, which _SpawnerBase.close_all overrides): under weak fairness in "
        "Fairness, with a candidate property there"]
    assert "CloseAllInTime == " in sk.text
    # the scaffold declares nothing: the declared set and variables are unchanged
    assert sk.slice["declared"] == base.slice["declared"]
    assert read_module(sk.text).variables == read_module(base.text).variables
    p = tmp_path / "sany" / "Sl.tla"
    p.parent.mkdir()
    p.write_text(sk.text)
    r = run_sany(p)
    assert r.ok, r.errors
    # the most distant base (Acceptor, which FTPServer overrides too) reaches it as well
    sk2 = _gen(root, fns, temporal={f"progress:{SP}Acceptor.close_all": _rec(YES)})
    assert "CloseAll(t)" in _fair(sk2.text) and "for spkg.servers.Acceptor.close_all" in sk2.text


def test_a_tail_key_and_a_mixin_override_are_reached(tmp_path):
    root = _pkg(tmp_path)
    # the key's tail names the class (``FTPServer.close_all``), as answers files often do
    sk = _gen(root, ["_SpawnerBase.close_all"], temporal={"progress:FTPServer.close_all": _rec(YES)})
    assert "CloseAll(t)" in _fair(sk.text)
    # Mixin is no subclass of FTPServer, but in Mixed(Mixin, FTPServer) its close_all comes first in the MRO
    sk = _gen(root, ["Mixin.close_all"], temporal={f"progress:{SP}FTPServer.close_all": _rec(YES)})
    assert "CloseAll(t)" in _fair(sk.text) and "which Mixin.close_all overrides" in sk.text


def test_an_answer_never_reaches_unrelated_classes_or_bases(tmp_path):
    root = _pkg(tmp_path)
    for fns in (["Other.close_all"], ["FTPServer.close_all"], ["Acceptor.close_all"]):
        base = _gen(root, fns).text
        # Other is unrelated; FTPServer and Acceptor are BASES of _SpawnerBase: an answer on the override does
        # not say the base method returns
        out = _gen(root, fns, temporal={f"progress:{SP}_SpawnerBase.close_all": _rec(YES)}).text
        assert out == base, fns
    # the method name must match: an answer on close_all says nothing about serve_forever
    base = _gen(root, ["_SpawnerBase.serve_forever"]).text
    assert _gen(root, ["_SpawnerBase.serve_forever"],
                temporal={f"progress:{SP}FTPServer.close_all": _rec(YES)}).text == base


def test_the_operations_own_answer_wins_over_its_base_answer(tmp_path):
    root = _pkg(tmp_path)
    sk = _gen(root, ["_SpawnerBase.close_all"], temporal={
        f"progress:{SP}FTPServer.close_all": _rec(YES), f"progress:{SP}_SpawnerBase.close_all": _rec(NO)})
    assert "Fairness ==" not in sk.text
    assert _f4(sk.text) == ["\\* F4: callers do not rely on close_all returning (answered by client-b): no "
                            "fairness is assumed for it"]
    # the nearest base wins over a farther one
    sk = _gen(root, ["_SpawnerBase.close_all"], temporal={
        f"progress:{SP}Acceptor.close_all": _rec(YES), f"progress:{SP}FTPServer.close_all": _rec(NO)})
    assert "Fairness ==" not in sk.text and "for spkg.servers.FTPServer.close_all" in sk.text


def test_a_subclass_answer_reaches_the_inherited_base_method_only_for_that_receiver(tmp_path):
    root = _pkg(tmp_path)
    t = {f"progress:{SP}Threaded.close_all": _rec(YES)}       # Threaded inherits _SpawnerBase.close_all
    # the slice lists only the base method: its receiver is _SpawnerBase, not Threaded -> no F4
    base = _gen(root, ["_SpawnerBase.close_all"]).text
    assert _gen(root, ["_SpawnerBase.close_all"], temporal=t).text == base
    # the slice is about Threaded (it lists Threaded.start): the answer applies
    sk = _gen(root, ["_SpawnerBase.close_all", "Threaded.start"], temporal=t)
    assert "CloseAll(t)" in _fair(sk.text)
    assert "for spkg.servers.Threaded.close_all, which this slice's Threaded inherits from _SpawnerBase" in sk.text
    # ... or declares Threaded's state
    sk = _gen(root, ["_SpawnerBase.close_all"], temporal=t, state=[SP + "Threaded._started"])
    assert "CloseAll(t)" in _fair(sk.text)
    # Threaded does not inherit FTPServer.close_all (_SpawnerBase overrides it): no F4 there, receiver or not
    base = _gen(root, ["FTPServer.close_all", "Threaded.start"]).text
    assert _gen(root, ["FTPServer.close_all", "Threaded.start"], temporal=t).text == base


def test_bundle_skeleton_reaches_overrides_too(tmp_path):
    root = _pkg(tmp_path)
    index = build_index(root)
    base = generate(index, ("spkg",)).text
    sk = generate(index, ("spkg",), temporal={f"progress:{SP}Acceptor.close_all": _rec(YES)}).text
    fair = _fair(sk)
    # Acceptor.close_all itself, FTPServer's override and Mixin's (through Mixed's MRO); never Other's
    assert [ln.strip() for ln in fair.splitlines()] == [
        "/\\ WF_vars(\\E t \\in 1..Threads : CloseAll(t))",
        "/\\ WF_vars(\\E t \\in 1..Threads : FTPServerCloseAll(t))",
        "/\\ WF_vars(\\E t \\in 1..Threads : MixinCloseAll(t))"]
    assert "which FTPServer.close_all overrides" in sk and "which Mixin.close_all overrides" in sk
    assert "@code spkg.servers.Other.close_all" in sk and generate(index, ("spkg",), temporal={}).text == base


# ------------------------------------------------------------------------------------------ temporal_questions

def test_f4_marks_answered_operations_and_lists_the_rest():
    cands = [{"op": "p.A.close", "subject": "progress:p.A.close", "why": "w", "file": "f:1", "best_guess": "yes"},
             {"op": "p.B.join", "subject": "progress:p.B.join", "why": "w", "file": "f:2", "best_guess": "yes"}]
    plain = f4_question(cands)
    assert "answered_not_listed" not in plain and all("answered" not in c for c in plain["operations"])
    assert "Already answered" not in plain["question"] and "`p.A.close`, `p.B.join`" in plain["question"]
    assert f4_question(cands, {}) == plain
    ans = {"A.close": {"answer": YES, "by": "answered by client-v1"},
           "p.A.close": {"answer": NO, "by": "answered by a person (elicitation r-1)"},
           "p.Z.publish": {"answer": YES, "by": "answered by client-v1"}}
    q = f4_question(cands, ans)
    ops = {c["op"]: c for c in q["operations"]}
    # the most specific key marks the candidate; its source is the elicitation
    assert ops["p.A.close"]["answered"] == {"subject": "progress:p.A.close", "answer": NO,
                                             "by": "answered by a person (elicitation r-1)", "source": "elicitation"}
    assert "answered" not in ops["p.B.join"]
    assert [(r["op"], r["source"]) for r in q["answered_not_listed"]] == [("p.Z.publish", "answers file")]
    # asked: only the unanswered one; the answered are named as such
    assert "`p.B.join`?" in q["question"] and "`p.A.close`?" not in q["question"]
    assert "Already answered (not asked again): `p.A.close`, `p.Z.publish`." in q["question"]
    assert mark_answered(cands, None) == (cands, [])


def test_temporal_questions_marks_file_and_elicited_answers(tmp_path):
    root = _pkg(tmp_path)
    tq = _tool("temporal_questions")
    out = tq(root=str(root))["F4"]
    assert "answered_not_listed" not in out and not any("answered" in c for c in out["operations"])
    assert f"{SP}FTPServer.serve_forever" in {c["op"] for c in out["operations"]}
    _file(root, """\
        decided_by: {client: client-b, by: maintainer, at: "2026-10-11"}
        progress:
          spkg.servers.FTPServer.serve_forever: yes
          spkg.servers.FTPServer.close_all: {expects_return: yes, within_s: 30}
        """)
    out = tq(root=str(root))["F4"]
    ops = {c["op"]: c for c in out["operations"]}
    assert ops[f"{SP}FTPServer.serve_forever"]["answered"]["by"] == "answered by client-b"
    assert ops[f"{SP}FTPServer.serve_forever"]["answered"]["source"] == "answers file"
    # close_all is no wait by name and has no timeout: F4 does not list it, but says it is answered
    assert f"{SP}FTPServer.close_all" not in ops
    assert [r["op"] for r in out["answered_not_listed"]] == [f"{SP}FTPServer.close_all"]
    assert f"`{SP}FTPServer.serve_forever`?" not in out["question"]
    from deixon_engine.deploy.answers import QuestionAnswers
    QuestionAnswers(root).record(f"progress:{SP}_SpawnerBase.serve_forever", "q", YES, via="elicitation",
                                 elicitation=dict(EL))
    out = tq(root=str(root))["F4"]
    # a private class's method is never an F4 candidate: listed as answered, from the elicitation
    rest = {r["op"]: r for r in out["answered_not_listed"]}
    assert rest[f"{SP}_SpawnerBase.serve_forever"]["source"] == "elicitation"
    assert rest[f"{SP}_SpawnerBase.serve_forever"]["by"] == "answered by a person (elicitation t-105)"
