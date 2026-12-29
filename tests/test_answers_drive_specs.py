"""Answers drive specs: typed deployment answers change the
facts, the slice proposals, the skeleton and the static confirmation, not only the checklist that asked them.

    A  an answered option value makes the branch it excludes inactive (``deploy/effects.py``): facts record it,
       proposals drop or demote races that need it, the skeleton header says so, confirm refutes a step there
       (uncertain, with a dependency, when the guard's evaluation is ambiguous)
    B  ``scope:`` unused modules and classes leave the sharing questions, F2, derived sharing and proposals
    C  derived sharing from ``usage: threads`` stops at the library's own threads and at unused scope
    D  an answers-file (or elicited) value corrects an inferred deployment dimension, labelled "corrected by"
    E  a lifecycle-only F2 answer reaches confirm (``mcp.server._sharing_answers``)

Real TLC runs every confirmation. Every answered case sits beside its controls: no answers file (and a file with no
option or scope answer) leaves facts, proposals, skeleton and confirmation byte-identical, and the contrasting
answer leaves the code active.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

import pytest
from answers_helper import person_froze  # the person's file, frozen when placed

from deixon_engine.checker.tlc import run_sany, run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.tla.text import read_module

EL = {"action": "accept", "request_id": "t-q4", "client": "pytest", "client_version": "0", "at": 0.0}
CLIENT = "client-q4"

FILES = {
    "dq/__init__.py": "from .conn import Conn\nfrom .client import Client\n",
    "dq/conn.py": '''\
        import threading

        from .watch import Watcher


        class Settings:
            cleanup_interval = 0
            mode = "memory"


        class Conn:
            def __init__(self, enable_cleanup=False, handler_cancel=False, settings=None):
                self._cleanup_on = enable_cleanup
                self.handler_cancel = handler_cancel
                self.adj = settings or Settings()
                self.pending = {}
                self.closed = False
                self._task = None
                if self._cleanup_on:
                    threading.Thread(target=self._cleanup_loop).start()
                    Watcher(self).start()

            def _cleanup_loop(self):
                while not self.closed:
                    self._sweep()

            def _sweep(self):
                for k in list(self.pending):
                    del self.pending[k]

            def put(self, k):
                if k not in self.pending:
                    self.pending[k] = 1

            def cancel(self):
                if self.handler_cancel and self._task is not None:
                    self._task = None

            def tick(self):
                if self.adj.cleanup_interval > 0:
                    self.pending.clear()
                if self.adj.mode == "redis":
                    return self._redis_flush()
                return 0

            def _redis_flush(self):
                n = len(self.pending)
                self.pending = {}
                return n

            def wait(self, timeout=None):
                if timeout is None:
                    self.pending.clear()
        ''',
    "dq/client.py": '''\
        import threading

        from .transports.memory import MemoryTransport
        from .transports.redis import RedisTransport


        class Stats:
            def __init__(self):
                self.count = 0

            def incr(self):
                if self.count >= 0:
                    self.count = self.count + 1


        class _Buffer:
            def __init__(self):
                self.items = []
                self.size = 0

            def add(self, x):
                if self.size < 10:
                    self.items.append(x)
                    self.size = self.size + 1


        class Client:
            def __init__(self, backend="memory", batching=True):
                self._no_batch = not batching
                self.buf = _Buffer()
                self.stats = Stats()
                self.transport = RedisTransport() if backend == "redis" else MemoryTransport()
                self._flusher = threading.Thread(target=self._flush_loop)
                self._flusher.start()

            def send(self, x):
                if not self._no_batch:
                    self.buf.add(x)
                self.transport.put(x)

            def flush(self, timeout=5):
                if timeout > 0:
                    self.buf.items = []

            def _flush_loop(self):
                while True:
                    self.stats.incr()
        ''',
    "dq/watch.py": '''\
        import threading


        class Watcher(threading.Thread):
            def __init__(self, conn):
                threading.Thread.__init__(self)
                self.conn = conn

            def run(self):
                while not self.conn.closed:
                    self.conn.pending.clear()
        ''',
    "dq/lever.py": '''\
        class Lever:
            def __init__(self, fast_path=False):
                self._fast = fast_path
                self.hits = 0

            def disable(self):
                self._fast = False

            def run(self):
                if self._fast:
                    self.hits = self.hits + 1
        ''',
    "dq/pool.py": '''\
        class Pool:
            def __init__(self):
                self.closed = False
                self.items = []

            def put(self, x):
                if not self.closed:
                    self.items.append(x)

            def close(self):
                self.closed = True
                self.items = None
        ''',
    "dq/transports/__init__.py": "",
    "dq/transports/memory.py": '''\
        class MemoryTransport:
            def __init__(self):
                self.store = {}

            def put(self, k):
                if k not in self.store:
                    self.store[k] = 1
        ''',
    "dq/transports/redis.py": '''\
        class RedisTransport:
            def __init__(self):
                self.store = {}

            def put(self, k):
                if k not in self.store:
                    self.store[k] = 1
        ''',
}

OFF = {"enable_cleanup": "False", "handler_cancel": "False", "cleanup_interval": "0", "mode": "memory"}
ON = {"enable_cleanup": "True", "handler_cancel": "True", "cleanup_interval": "10", "mode": "redis"}


def _yaml(options: dict | None = None, scope: dict | None = None, extra: str = "") -> str:
    out = f'decided_by: {{client: {CLIENT}, by: maintainer, at: "2026-10-10"}}\n'
    if options:
        out += "options: " + json.dumps(options) + "\n"
    if scope:
        out += "scope: " + json.dumps(scope) + "\n"
    return out + extra


def _root(base: Path, answers_yaml: str | None = None, typed: dict | None = None, files: dict | None = None) -> Path:
    from deixon_engine.refine.begin import note_stateless
    base.mkdir(parents=True, exist_ok=True)
    note_stateless(str(base), "answers fixture used outside a run")
    for rel, text in {**FILES, **(files or {})}.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    if answers_yaml is not None:
        (base / ".deixon").mkdir(exist_ok=True)
        (base / ".deixon" / "answers.yaml").write_text(answers_yaml)
        person_froze(base)
    if typed:
        from deixon_engine.deploy.answers import QuestionAnswers
        qa = QuestionAnswers(base)
        for subject, answer in typed.items():
            qa.record(subject, "q", answer, via="elicitation", elicitation=dict(EL))
    return base


def _facts(root: Path):
    return concurrency_facts(build_index(str(root)))


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _norm(d):
    if isinstance(d, dict):
        return {k: _norm(v) for k, v in d.items() if k not in ("seconds", "saved", "cost")}
    if isinstance(d, list):
        return [_norm(x) for x in d]
    return d


@pytest.fixture(scope="module")
def plain(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("q4") / "plain")


@pytest.fixture(scope="module")
def off(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("q4") / "off", _yaml(OFF))


@pytest.fixture(scope="module")
def on(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("q4") / "on", _yaml(ON))


def _regions(facts) -> dict:
    """(function, kind) -> region; a function with two regions of one kind is keyed by its option too."""
    out = {}
    for r in facts.deployment.get("inactive", []):
        out.setdefault((r["function"], r["kind"]), r)
        out[(r["function"], r["kind"], r["option"])] = r
    return out


# ----------------------------------------------------------------------------- controls: no answers, no change

def _fjson(root: Path, as_root: Path) -> str:
    """The facts' JSON (detail included), timings dropped and the root path written as ``as_root``."""
    d = json.loads(_facts(root).to_json(detail=True).replace(str(root), str(as_root)))
    d.pop("seconds")
    return json.dumps(d, sort_keys=True)


def test_control_no_option_or_scope_answer_leaves_the_facts_byte_identical(plain, tmp_path):
    base = _fjson(plain, plain)
    for i, text in enumerate([_yaml(), _yaml(extra="usage: {dq.client.Client: none}\n")]):
        j = _fjson(_root(tmp_path / f"r{i}", text), plain)
        assert j == base, i
        assert '"deployment"' not in j


# ----------------------------------------------------------------------------- A: option values reach the facts

def test_answered_option_values_make_the_excluded_branches_inactive(off):
    f = _facts(off)
    r = _regions(f)
    by = f"answered by {CLIENT}"
    # a stored option (self._cleanup_on = enable_cleanup) guards a thread start: the body is inactive, and the thread
    # body and its helper, referenced only there, are inactive as a whole
    assert r[("dq.conn.Conn.__init__", "if body")]["option"] == "enable_cleanup"
    assert r[("dq.conn.Conn._cleanup_loop", "callee")]["by"] == by
    assert r[("dq.conn.Conn._sweep", "callee")]["value"] == "False"
    # `x and other`: false when x is false, whatever the other operand is
    assert r[("dq.conn.Conn.cancel", "if body")]["test"] == "self.handler_cancel and self._task is not None"
    # a settings attribute through an attribute chain (self.adj.X), a comparison with a literal and a string mode
    assert "self.adj.cleanup_interval > 0" in r[("dq.conn.Conn.tick", "if body", "cleanup_interval")]["why"]
    assert "self.adj.mode == 'redis'" in r[("dq.conn.Conn.tick", "if body", "mode")]["why"]
    assert r[("dq.conn.Conn._redis_flush", "callee")]["option"] == "mode"
    assert all(x["by"] == by for x in f.deployment["inactive"])
    assert {a["subject"] for a in f.deployment["answers"]} == {f"option:{k}" for k in OFF}


def test_facts_with_answers_are_deterministic(tmp_path):
    root = _root(tmp_path / "det", _yaml(OFF, {"unused": ["dq.transports.redis"]}))
    a, b = _fjson(root, root), _fjson(root, root)
    assert a == b and '"deployment"' in a


def test_control_contrasting_values_leave_the_code_active(on):
    f = _facts(on)
    r = _regions(f)
    # enable_cleanup True: the thread starts; handler_cancel True: `True and <unknown>` decides nothing;
    # cleanup_interval 10: the clear runs
    for key in [("dq.conn.Conn.__init__", "if body"), ("dq.conn.Conn._sweep", "callee"),
                ("dq.conn.Conn.cancel", "if body"), ("dq.conn.Conn.tick", "if body"),
                ("dq.conn.Conn._redis_flush", "callee")]:
        assert key not in r, key
    # mode redis: the redis branch always returns, so what follows it does not run
    after = r[("dq.conn.Conn.tick", "after the if (its body always leaves)")]
    assert after["option"] == "mode" and after["evaluates"] is True


def test_ambiguous_guards_are_recorded_never_acted_on(tmp_path):
    f = _facts(_root(tmp_path / "amb", _yaml({"timeout": "3", "fast_path": "False"})))
    amb = {(a["function"], a["option"]): a for a in f.deployment["ambiguous"]}
    # two definitions of timeout with different defaults (None, 5): the answer may mean either
    assert "different defaults" in amb[("dq.conn.Conn.wait", "timeout")]["why"]
    # control: in Client.flush `timeout > 0` is true with 3, and its if has no else: nothing is excluded at all
    assert ("dq.client.Client.flush", "timeout") not in amb
    # an attribute the option is stored into, also assigned something else
    assert "also assigned" in amb[("dq.lever.Lever.run", "fast_path")]["why"]
    assert not f.deployment["inactive"]
    assert not f.deployment["candidates"]


def test_an_unexported_class_built_only_in_inactive_code_is_inactive(off, tmp_path):
    w = _regions(_facts(off)).get(("dq.watch.Watcher", "class"))
    assert w is not None and "no instance exists" in w["why"] and w["option"] == "enable_cleanup"
    # a skeleton listing a method of the class says so
    sk = _tool("generate_skeleton")(root=str(off), bundle="dq", functions=["dq.watch.Watcher.run",
                                                                          "dq.conn.Conn.put"], module="Watch")
    assert any(n.startswith("dq.watch.Watcher.run (in class dq.watch.Watcher") for n in sk["deployment"]), sk.get(
        "deployment")
    # control: the person says the class is used (built by user code): it stays active
    f = _facts(_root(tmp_path / "used", _yaml(OFF, {"used": ["dq.watch.Watcher"]})))
    assert ("dq.watch.Watcher", "class") not in _regions(f)
    # control: a class the package exports is public API a user may build: never inactive
    f = _facts(_root(tmp_path / "exp", _yaml(OFF), files={
        "dq/__init__.py": "from .conn import Conn\nfrom .client import Client\nfrom .watch import Watcher\n"}))
    assert ("dq.watch.Watcher", "class") not in _regions(f)
    assert ("dq.conn.Conn._sweep", "callee") in _regions(f)


def test_a_stored_transform_of_the_option_is_applied(tmp_path):
    """``self._no_batch = not batching``: the attribute holds the negation, so ``not self._no_batch`` is the
    option's own value."""
    f = _facts(_root(tmp_path / "nb", _yaml({"batching": "False"})))
    assert ("dq.client.Client.send", "if body") in _regions(f)
    g = _facts(_root(tmp_path / "b", _yaml({"batching": "True"})))
    assert not g.deployment["inactive"] and not g.deployment["ambiguous"]


def test_default_answer_uses_the_literal_code_default(tmp_path):
    f = _facts(_root(tmp_path / "dflt", _yaml({"enable_cleanup": "default"})))
    assert ("dq.conn.Conn._sweep", "callee") in _regions(f)


# ----------------------------------------------------------------------------- B: scope

def test_unused_scope_removes_sharing_questions_and_most_specific_entry_wins(plain, tmp_path):
    abouts = {q.about for q in _facts(plain).questions}
    assert "dq.transports.redis.RedisTransport" in abouts
    f = _facts(_root(tmp_path / "sc", _yaml(scope={"unused": ["dq.transports"], "used": ["dq.transports.memory"]})))
    abouts2 = {q.about for q in f.questions}
    assert abouts - abouts2 == {"dq.transports.redis.RedisTransport"}
    assert [q["about"] for q in f.deployment["scope"]["questions_removed"]] == ["dq.transports.redis.RedisTransport"]
    eff = f.deployment["candidates"]["dq.transports.redis.RedisTransport.store"]
    assert eff["inactive_pairs"] == eff["pairs"] and "unused scope dq.transports" in eff["why"][0]
    assert "dq.transports.memory.MemoryTransport.store" not in f.deployment["candidates"]
    # control: a scope that names only used code changes no question
    g = _facts(_root(tmp_path / "used", _yaml(scope={"used": ["dq.transports.redis"]})))
    assert {q.about for q in g.questions} == abouts
    assert not g.deployment["candidates"]


def test_scope_is_a_typed_answer_too(tmp_path):
    from deixon_engine.deploy.answers import QuestionAnswers, resolve_typed, validate
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import headless_answer
    assert validate("scope:dq.transports.redis", "Unused") == "unused"
    for bad in [("scope:dq.transports.redis", "maybe"), ("scope:not a name", "unused")]:
        with pytest.raises(Refusal):
            validate(*bad)
    assert resolve_typed(None, "scope:dq.lever")[1] == "scope"
    root = _root(tmp_path / "t", _yaml(scope={"unused": ["dq.lever"]}))
    out = headless_answer("answer_question", {"root": str(root), "question_id": "scope:dq.lever"}, elicitable=False)
    assert out["status"] == "answered" and out["answer"] == "unused" and out["answered_by"] == CLIENT
    assert QuestionAnswers(root).stored()["scope:dq.lever"]["answer"] == "unused"
    # an elicited scope answer acts like the file's
    el = _root(tmp_path / "el", typed={"scope:dq.lever": "unused"})
    assert "dq.lever.Lever" not in {q.about for q in _facts(el).questions}


def test_unknown_scope_names_are_reported_and_a_bad_scope_refuses_the_file(tmp_path):
    f = _facts(_root(tmp_path / "um", _yaml(scope={"unused": ["dq.nothere"]})))
    assert f.deployment["scope"]["unmatched"] == ["dq.nothere"]
    from deixon_engine.deploy.answers import AnswersFileError, load_answers_file
    for bad in ({"unused": "dq.x"}, {"unused": ["dq.x"], "used": ["dq.x"]}, {"maybe": ["dq.x"]},
                {"unused": ["not a name"]}):
        r = _root(tmp_path / f"bad{len(str(bad))}", _yaml(scope=bad))
        with pytest.raises(AnswersFileError):
            load_answers_file(r)


# ----------------------------------------------------------------------------- A/B: proposals

def _props(root: Path) -> dict:
    return _tool("propose_slices")(root=str(root), limit=50)


def test_control_proposals_without_answers_are_unchanged(plain, tmp_path):
    a = _norm(_props(plain))
    other = _root(tmp_path / "noop", _yaml())
    b = json.loads(json.dumps(_norm(_props(other))).replace(str(other), str(plain)))
    assert a == b
    assert "deployment" not in a["sources"]


def test_proposals_drop_races_that_need_inactive_or_unused_code(plain, tmp_path):
    states = lambda out: {s for p in out["scored_proposals"] + out["pattern_proposals"] for s in p["state"]}  # noqa: E731
    base = states(_props(plain))
    assert {"dq.conn.Conn.pending", "dq.conn.Conn._task", "dq.transports.redis.RedisTransport.store"} <= base
    out = _props(_root(tmp_path / "drop", _yaml(OFF, {"unused": ["dq.transports.redis"]})))
    gone = base - states(out)
    assert gone == {"dq.conn.Conn.pending", "dq.conn.Conn._task", "dq.transports.redis.RedisTransport.store"}, gone
    notes = " | ".join(out["notes"])
    for s in gone:
        assert f"dropped the race candidate on {s}" in notes
    assert "enable_cleanup = False (answered by client-q4" in notes and "unused scope dq.transports.redis" in notes
    assert "3 race candidate(s) dropped" in out["sources"]["deployment"]


def test_proposals_demote_a_race_whose_pairs_are_partly_inactive(plain, tmp_path):
    def pending(out):
        return next(p for p in out["scored_proposals"] if p["state"] == ["dq.conn.Conn.pending"])
    base = pending(_props(plain))
    # the cleanup thread runs (its pairs stay), the redis flush and the interval clear do not
    out = _props(_root(tmp_path / "part", _yaml({"enable_cleanup": "True", "mode": "memory", "cleanup_interval": "0"})))
    p = pending(out)
    assert p["score"] < base["score"], (p["score"], base["score"])
    race = [s for s in p["signals"] if s["kind"] == "race"]
    assert any("partly inactive under the deployment answers" in s["label"] for s in race)
    assert any("conflicting pairs need code that does not run" in s["detail"] for s in race)


# ----------------------------------------------------------------------------- A/B: skeleton header

SLICE = ["dq.conn.Conn.put", "dq.conn.Conn._sweep", "dq.conn.Conn.tick"]


def _skel(root: Path) -> dict:
    return _tool("generate_skeleton")(root=str(root), bundle="dq", functions=SLICE, module="Pending")


def test_skeleton_header_names_inactive_code(plain, off, on, tmp_path):
    base = _skel(plain)
    assert "deployment answer" not in base["text"] and "deployment" not in base
    sk = _skel(off)
    lines = [ln for ln in sk["text"].splitlines() if ln.startswith("\\* deployment answer: ")]
    assert any("dq.conn.Conn._sweep" in ln and "enable_cleanup = False (answered by client-q4)" in ln for ln in lines)
    assert any("dq.conn.Conn.tick" in ln and "cleanup_interval = 0" in ln for ln in lines)
    assert sk["deployment"] and len(sk["deployment"]) == len(lines)
    # the header is the only difference: the declarations are the skeleton's own
    strip = lambda t: [ln for ln in t.splitlines() if not ln.startswith("\\* deployment answer: ")]  # noqa: E731
    assert strip(sk["text"]) == base["text"].splitlines()
    r = run_sany(_write(tmp_path, sk["text"]))
    assert r.ok, r.errors
    # control: with the cleanup on and no interval answer, nothing is said about _sweep
    assert "dq.conn.Conn._sweep" not in "\n".join(_skel(on).get("deployment", []))
    # control: a file without option or scope answers gives the plain bytes
    other = _root(tmp_path / "noop", _yaml())
    assert _skel(other)["text"] == base["text"]


def test_merge_replaces_the_deployment_lines(off, tmp_path):
    from deixon_engine.skeleton.tla import _keep_header
    sk = _skel(off)["text"]
    assert "\\* deployment answer: " in sk
    agent = sk.replace("\\* deployment answer: ", "\\* deployment answer: OLD ", 1)
    merged, _ = _keep_header(agent, sk)
    assert "OLD" not in merged and merged.count("\\* deployment answer: ") == sk.count("\\* deployment answer: ")


def test_the_same_answers_in_two_orders_leave_the_spec_bytes_identical(tmp_path):
    """Applying the same option answers in two insertion orders leaves the skeleton bytes identical."""
    forward = dict(OFF.items())
    backward = dict(reversed(list(OFF.items())))
    a = _root(tmp_path / "order-forward", _yaml(forward))
    b = _root(tmp_path / "order-backward", _yaml(backward))
    ta, tb = _skel(a)["text"], _skel(b)["text"]
    assert "\\* deployment answer: " in ta
    assert ta == tb


def test_a_question_whose_answer_lands_nowhere_stays_open_and_the_spec_does_not_change(tmp_path):
    """A null answer for the question lands nowhere: the question stays open and the spec bytes do not move."""
    from deixon_engine.mcp.server import headless_answer
    from deixon_engine.refine.questions import QuestionLog, question_id
    qid = question_id("custom", "Is the pool shared?")
    root = _root(tmp_path / "nowhere", _yaml(extra=f"questions: {{{qid}: null}}\n"))
    before = _skel(root)["text"]
    out = headless_answer("ask_user", {"root": str(root), "kind": "custom", "question": "Is the pool shared?",
                                      "requirement_ids": ["R1"]}, elicitable=False)
    assert out is None
    assert [q.id for q in QuestionLog(root).open()] == [qid]
    assert _skel(root)["text"] == before


def _write(tmp_path: Path, text: str) -> Path:
    mod = read_module(text)
    p = tmp_path / "sany" / f"{mod.name}.tla"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


# ----------------------------------------------------------------------------- A/B: confirm, with real TLC

def _spec(name: str, other_at: str, var: str = "dq.conn.Conn.pending", first: tuple = (
        "dq/conn.py: if k not in self.pending: within Conn.put", "dq/conn.py: self.pending[k] = 1 within Conn.put")):
    return f'''---- MODULE {name} ----
EXTENDS Integers
VARIABLES
    \\* @code {var}
    pending,
    pc
vars == <<pending, pc>>
Th == {{1, 2}}
Init == pending = {{}} /\\ pc = [t \\in Th |-> IF t = 1 THEN "check" ELSE "other"]
\\* @at {first[0]}
Check(t) == t = 1 /\\ pc[t] = "check" /\\ pc' = [pc EXCEPT ![t] = "add"] /\\ UNCHANGED pending
\\* @at {first[1]}
Add(t) == t = 1 /\\ pc[t] = "add" /\\ pending' = pending \\cup {{1}} /\\ pc' = [pc EXCEPT ![t] = "done"]
\\* @at {other_at}
Other(t) == t = 2 /\\ pc[t] = "other" /\\ pending' = {{}} /\\ pc' = [pc EXCEPT ![t] = "done"]
\\* @saturation
Done == (\\A t \\in Th : pc[t] = "done") /\\ UNCHANGED vars
Next == (\\E t \\in Th : Check(t) \\/ Add(t) \\/ Other(t)) \\/ Done
Spec == Init /\\ [][Next]_vars
NoLost == (\\A t \\in Th : pc[t] = "done") => 1 \\in pending
====
'''


CLOSE = r'''---- MODULE Close ----
EXTENDS Integers
VARIABLES
    \* @code dq.pool.Pool.closed
    closed,
    \* @code dq.pool.Pool.items
    items,
    \* @ghost
    err,
    pc
vars == <<closed, items, err, pc>>
Th == {1, 2}
Init == closed = FALSE /\ items = "list" /\ err = FALSE /\ pc = [t \in Th |-> IF t = 1 THEN "check" ELSE "close"]
\* @at dq/pool.py: if not self.closed: within Pool.put
Check(t) == t = 1 /\ pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF closed THEN "done" ELSE "append"]
            /\ UNCHANGED <<closed, items, err>>
\* @at dq/pool.py: self.items.append(x) within Pool.put
Append(t) == t = 1 /\ pc[t] = "append" /\ err' = (items = "none") /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<closed, items>>
\* @at dq/pool.py: self.closed = True within Pool.close
Close(t) == t = 2 /\ pc[t] = "close" /\ closed' = TRUE /\ items' = "none" /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED err
\* @saturation
Done == (\A t \in Th : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Th : Check(t) \/ Append(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
'''

SPECS = {
    "Sweep": (_spec("Sweep", "dq/conn.py: del self.pending[k] within Conn._sweep"), "NoLost"),
    "Tick": (_spec("Tick", "dq/conn.py: self.pending.clear() within Conn.tick"), "NoLost"),
    "Wait": (_spec("Wait", "dq/conn.py: self.pending.clear() within Conn.wait"), "NoLost"),
    "Redis": (_spec("Redis", "dq/transports/redis.py: self.store[k] = 1 within RedisTransport.put",
                    var="dq.transports.redis.RedisTransport.store",
                    first=("dq/transports/redis.py: if k not in self.store: within RedisTransport.put",
                           "dq/transports/redis.py: self.store[k] = 1 within RedisTransport.put")), "NoLost"),
    "Close": (CLOSE, "NoErr"),
}


@pytest.fixture(scope="module")
def specs(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("q4specs")
    for name, (text, inv) in SPECS.items():
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text(f"SPECIFICATION Spec\nINVARIANT {inv}\n")
    return d


_RUNS: dict = {}


def _confirm(root: Path, specs: Path, name: str, answers=None):
    if name not in _RUNS:
        run = run_tlc(specs / f"{name}.tla", specs / f"{name}.cfg")
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    index = build_index(str(root))
    return confirm_counterexample(index, _RUNS[name], specs / f"{name}.tla", specs / f"{name}.cfg",
                                  runtime="cpython-free-threaded", facts=concurrency_facts(index), answers=answers,
                                  library=[])


def _dep(c):
    return [e for e in c.effects if e.kind == "deployment"]


@pytest.mark.parametrize("name", ["Sweep", "Tick"])
def test_confirm_refutes_a_step_in_code_an_answered_option_excludes(plain, off, specs, name):
    base = _confirm(plain, specs, name)
    assert base.verdict == "confirmed" and not _dep(base), (base.verdict, base.reasons)
    c = _confirm(off, specs, name)
    assert c.verdict == "refuted", c.reasons
    (d,) = _dep(c)
    assert d.status == "refuted" and d.detail["option"] in ("enable_cleanup", "cleanup_interval")
    assert f"answered by {CLIENT}" in d.reason and d.reason in c.reasons[0]


@pytest.mark.parametrize("name", ["Sweep", "Tick"])
def test_control_confirm_with_the_code_active_keeps_its_verdict(plain, on, specs, name):
    base = _confirm(plain, specs, name)
    c = _confirm(on, specs, name)
    assert (c.verdict, c.by_runtime, c.kind, c.depends_on) == (base.verdict, base.by_runtime, base.kind,
                                                               base.depends_on)
    assert not _dep(c)


def test_confirm_ambiguous_guard_is_uncertain_and_depends_on_the_option(plain, specs, tmp_path):
    base = _confirm(plain, specs, "Wait")
    assert base.verdict == "confirmed", base.reasons
    c = _confirm(_root(tmp_path / "amb", _yaml({"timeout": "3"})), specs, "Wait")
    (d,) = _dep(c)
    assert d.status == "uncertain" and "ambiguous" in d.reason
    assert c.verdict == "uncertain"
    assert any(x.startswith("option:timeout:") for x in c.depends_on), c.depends_on


def test_confirm_refutes_a_step_in_unused_scope(plain, specs, tmp_path):
    base = _confirm(plain, specs, "Redis")
    assert not _dep(base)
    c = _confirm(_root(tmp_path / "sc", _yaml(scope={"unused": ["dq.transports.redis"]})), specs, "Redis")
    assert c.verdict == "refuted" and _dep(c)[0].detail["scope"] == "dq.transports.redis"
    u = _confirm(_root(tmp_path / "used", _yaml(scope={"used": ["dq.transports.redis"]})), specs, "Redis")
    assert (u.verdict, u.id) == (base.verdict, base.id)


@pytest.mark.parametrize("name", sorted(SPECS))
def test_control_confirm_without_option_or_scope_answers_is_unchanged(plain, specs, tmp_path, name):
    a = _confirm(plain, specs, name)
    b = _confirm(_root(tmp_path / "noop", _yaml()), specs, name)
    assert (a.verdict, a.id, a.by_runtime, a.kind, a.depends_on, a.reasons) == \
        (b.verdict, b.id, b.by_runtime, b.kind, b.depends_on, b.reasons)


# ----------------------------------------------------------------------------- E: a lifecycle-only answer

def _sharing(root: Path):
    from deixon_engine.mcp.server import _sharing_answers
    return _sharing_answers(str(root), build_index(str(root)))[0]


def test_lifecycle_only_answer_reaches_confirm(plain, specs, tmp_path):
    base = _confirm(plain, specs, "Close", answers=_sharing(plain))
    assert base.verdict != "refuted"
    root = _root(tmp_path / "life", typed={"lifecycle:dq.pool.Pool": False})
    answers = _sharing(root)
    assert answers["dq.pool.Pool"]["lifecycle"] is False and "shared" not in answers["dq.pool.Pool"]
    c = _confirm(root, specs, "Close", answers=answers)
    ref = [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts" and ch.status == "refuted"]
    assert ref and "lifecycle:dq.pool.Pool" in ref[0].reason and c.verdict == "refuted"
    # control: lifecycle yes refutes nothing
    yes = _root(tmp_path / "life-yes", typed={"lifecycle:dq.pool.Pool": True})
    assert _confirm(yes, specs, "Close", answers=_sharing(yes)).verdict == base.verdict


def test_lifecycle_only_answer_marks_no_proposal_sharing_question(tmp_path):
    out = _props(_root(tmp_path / "life", typed={"lifecycle:dq.pool.Pool": False}))
    assert not [q for p in out["scored_proposals"] for q in p["sharing_questions"] if "answered" in q]


# ----------------------------------------------------------------------------- C: the user's threads, not the library's

def test_usage_threads_derives_sharing_only_for_state_the_users_calls_reach(plain, tmp_path):
    from deixon_engine.deploy.usage import derived_report, usage_questions
    f = _facts(plain)
    sq = {q.about: q.id for q in f.questions}
    client = next(o for o in usage_questions(f)["objects"] if o["object"] == "dq.client.Client")
    assert sq["dq.client.Stats"] in client["covers"]           # Stats is in Client's family (held, and its thread)
    rep = derived_report(f, {"usage:dq.client.Client": {"answer": "threads", "elicitation": EL}})
    buf = rep["records"]["dq.client._Buffer"]
    assert buf["shared"] is True and buf["threads"] == "user"
    assert buf["via_methods"] == ["dq.client.Client.flush", "dq.client.Client.send"]
    # Stats is touched only by the flusher thread the library starts: no derived answer, and it says which
    assert "dq.client.Stats" not in rep["records"]
    (nd,) = [x for x in rep["not_derived"] if x["owner"] == "dq.client.Stats"]
    assert nd["threads"] == "library" and nd["contexts"] == ["thread:dq.client.Client._flush_loop"]
    # control: "none" still settles an owner only that object reaches as not shared (Stats is a public object of
    # its own, unanswered, so it stays open)
    none = derived_report(f, {"usage:dq.client.Client": {"answer": "none", "elicitation": EL}})["records"]
    assert none["dq.client._Buffer"]["shared"] is False and "dq.client.Stats" not in none


def test_derived_sharing_stops_at_unused_scope(tmp_path):
    from deixon_engine.deploy.usage import derived_report, usage_questions
    f = _facts(_root(tmp_path / "sc", _yaml(scope={"unused": ["dq.transports.redis", "dq.lever"]})))
    rep = derived_report(f, {"usage:dq.client.Client": {"answer": "threads", "elicitation": EL}})
    assert "dq.transports.redis.RedisTransport" not in rep["records"]
    assert rep["records"]["dq.transports.memory.MemoryTransport"]["shared"] is True
    objs = {o["object"] for o in usage_questions(f)["objects"]}
    assert "dq.lever.Lever" not in objs and "dq.client.Client" in objs
    # an answered object the deployment never uses settles nothing: no family, no derived answer
    g = _facts(_root(tmp_path / "sc2", _yaml(scope={"unused": ["dq.client.Client"]})))
    rep = derived_report(g, {"usage:dq.client.Client": {"answer": "threads", "elicitation": EL}})
    assert rep["records"] == {} and rep["not_derived"] == []
    assert "dq.client.Client" not in {o["object"] for o in usage_questions(g)["objects"]}


def test_usage_tool_reports_scope_and_not_derived(tmp_path):
    root = _root(tmp_path / "t", _yaml(scope={"unused": ["dq.transports.redis"]},
                                       extra="usage: {dq.client.Client: threads}\n"))
    out = _tool("usage_questions")(root=str(root))
    assert out["scope"]["questions_removed"][0]["about"] == "dq.transports.redis.RedisTransport"
    assert out["derived"]["dq.client._Buffer"]["threads"] == "user"
    assert out["not_derived"][0]["owner"] == "dq.client.Stats"


# ----------------------------------------------------------------------------- D: corrections

def _server_model():
    from deixon_engine.deploy.model import DeploymentModel, Value
    m = DeploymentModel("dqsvc", "server")
    m.values["instances"] = Value("1", "no manifest: one process started from the command line", "inferred")
    m.values["processes"] = Value("1", "no --workers flag", "inferred")
    m.values["threads"] = Value("1", "no thread start reachable", "inferred")
    return m


def _deploy_yaml(dims: dict, confirm: bool = False) -> str:
    return _yaml(extra=f"deployment: {{profile: server, dimensions: {json.dumps(dims)}"
                       + (", confirm: true" if confirm else "") + "}\n")


def test_answers_file_corrects_an_inferred_dimension(tmp_path):
    from deixon_engine.deploy.store import DeploymentStore
    root = _root(tmp_path / "corr", _deploy_yaml({"processes": "4", "threads": "1"}))
    store = DeploymentStore(root)
    store.save_proposal(_server_model())
    raw = store.load_stored("dqsvc", "server")
    m = store.load("dqsvc", "server")
    assert m.values["processes"].value == "4" and m.values["processes"].status == "answered"
    assert m.values["processes"].source.startswith(f"corrected by {CLIENT}, was 1 [inferred: no --workers flag]")
    # control: a value equal to the inference is no correction
    assert m.values["threads"] == raw.values["threads"]
    assert m.label().endswith(f"; corrected by {CLIENT} (processes)"), m.label()
    assert "checked with 2 in-process copies" in m.label() and "checked with 1" in raw.label()
    # control: the same stored model with no answers file keeps the inference and its label
    plain = DeploymentStore(_root(tmp_path / "nofile"))
    plain.save_proposal(_server_model())
    assert plain.load("dqsvc", "server").label() == raw.label() and "corrected" not in raw.label()


def test_an_elicited_answer_wins_over_the_files_correction(tmp_path):
    from deixon_engine.deploy.store import DeploymentStore
    root = _root(tmp_path / "el", _deploy_yaml({"processes": "4"}))
    store = DeploymentStore(root)
    store.save_proposal(_server_model())
    store.record_answer("dqsvc", "server", "processes", "2", via="elicitation", elicitation=dict(EL))
    m = store.load("dqsvc", "server")
    assert m.values["processes"].value == "2"
    assert m.values["processes"].source.startswith("corrected by a person (elicitation t-q4), was 1 [inferred")
    assert m.label().endswith("; corrected by a person (elicitation t-q4) (processes)"), m.label()
    # a re-inference keeps the person's correction
    store.save_proposal(_server_model())
    assert store.load_stored("dqsvc", "server").values["processes"].value == "2"


def test_headless_confirm_stores_the_correction_then_confirms(tmp_path):
    from deixon_engine.deploy.store import DeploymentStore
    from deixon_engine.mcp.server import headless_answer
    dims = {d: "n/a" for d in ("db_engine", "db_isolation", "db_replica_reads", "cache", "sessions", "messaging",
                               "failure", "rollout")}
    root = _root(tmp_path / "hc", _deploy_yaml({"processes": "4", "python_runtime": "cpython-gil",
                                                "gil_specialisation": "warmed", **dims},
                                               confirm=True))
    store = DeploymentStore(root)
    store.save_proposal(_server_model())
    out = headless_answer("confirm_deployment_model", {"root": str(root), "service": "dqsvc", "profile": "server"},
                          elicitable=False)
    assert out["status"] == "confirmed" and f"corrected by {CLIENT} (processes)" in out["label"], out
    raw = store.load_stored("dqsvc", "server")
    assert raw.confirmed and raw.values["processes"].source.startswith(f"corrected by {CLIENT}")


def test_confirm_deployment_model_corrections_parse_into_corrections():
    from deixon_engine.deploy.model import parse_corrections
    dims, prof, rest = parse_corrections("processes: 4; threads = 8\nit is a server", _server_model().dimensions())
    assert dims == {"processes": "4", "threads": "8"} and prof == "server" and rest == ""


# ------------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "answer-order-reaches-the-spec-bytes": (
        "deploy/effects.py",
        'def option_answers(answers: dict) -> dict[str, dict]:\n'
        '    return {k[len("option:"):]: v for k, v in sorted(answers.items()) if k.startswith("option:")}\n',
        'def option_answers(answers: dict) -> dict[str, dict]:\n'
        '    return {k[len("option:"):]: v for k, v in answers.items() if k.startswith("option:")}  '
        '# mutation: answer order reaches the spec bytes\n',
        "test_the_same_answers_in_two_orders_leave_the_spec_bytes_identical",
    ),
    "question-closed-without-an-answer": (
        "deploy/answers.py",
        '    v = qs.get(qid)\n'
        '    if v is None:\n'
        '        return None\n',
        '    v = qs.get(qid)\n'
        '    if v is None:\n'
        '        return {"answer": "", "elicitation": provenance(af)}  # mutation: closes the question with no answer\n',
        "test_a_question_whose_answer_lands_nowhere_stays_open_and_the_spec_does_not_change",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"answer-order-reaches-the-spec-bytes", "question-closed-without-an-answer"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
