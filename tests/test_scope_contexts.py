"""Scope and contexts.

    1.    scope answers reach the census (scope "deployment": unused code left out of the counts, with a record of
          what was left out) and shared private bases: a private base used only through subclasses the answers rule
          out is ruled out; with one subclass in use, the base's methods only that subclass dispatches to stay; a
          private function only unused code calls is ruled out; proposals keep no function only such pairs reach,
          and thread-safety intent shown only by unused code does not count
    2.    who runs an object's loop (usage: {X: {..., loop: own_thread | caller_thread | library_thread}}, or
          usage: none): the library's loop thread is replaced by the application's own thread, or removed (its
          code runs on the caller's thread), in the facts, proposals and confirmations
    3.    a function only a child process runs is reached from its process context (never alongside thread
          contexts), and the GIL never refutes a pause there; a callable a thread start passes in args and the
          target calls through its parameter runs in that thread's context
    4.    a thread target's parameter given weakref.ref(x) at the start is typed as that reference, so calling
          it gives x's class

Real TLC runs every confirmation; every answered case sits beside a control (no answers file, the contrasting
answer, or a shape the rule must not touch).
"""

from __future__ import annotations

import json
from answers_helper import person_froze  # the person's file, frozen when placed
import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server

CLIENT = "client-sc"

FILES = {
    "sx/__init__.py": "from .servers import Server, ThreadedServer, ProcessServer\nfrom .client import Client\n"
                      "from .pool import Pool\n",
    "sx/servers.py": '''\
        import multiprocessing
        import threading


        class _Codec:
            def __init__(self):
                self.table = {}

            def encode(self, k):
                if k not in self.table:
                    self.table[k] = len(self.table)


        class JsonCodec(_Codec):
            pass


        class Server:
            def __init__(self):
                self.conns = []
                self.codec = _Codec()

            def send(self, k):
                self.codec.encode(k)

            def serve(self, c):
                if c not in self.conns:
                    self.conns.append(c)

            def close_all(self):
                self.conns = []


        class _SpawnerBase(Server):
            _lock = None

            def __init__(self):
                super().__init__()
                self._tasks = []
                self.served = 0

            def _start_task(self, *args, **kwargs):
                raise NotImplementedError

            def _count(self):
                self.served = self.served + 1

            def handle(self, c):
                self._count()
                t = self._start_task(target=self._loop, args=(c,))
                t.start()
                with self._lock:
                    self._tasks.append(t)

            def _loop(self, c):
                self._count()
                if self._tasks:
                    self._tasks.pop()

            def close_all(self):
                for t in self._tasks[:]:
                    t.join()
                del self._tasks[:]


        class ThreadedServer(_SpawnerBase):
            _lock = threading.Lock()

            def _start_task(self, *args, **kwargs):
                return threading.Thread(*args, **kwargs)

            def _count(self):
                self.served = self.served + 2

            def accept(self, c):
                self.handle(c)

            def stop(self):
                self.close_all()


        class ProcessServer(_SpawnerBase):
            _lock = multiprocessing.Lock()

            def _start_task(self, *args, **kwargs):
                return multiprocessing.Process(*args, **kwargs)

            def _count(self):
                self.served = self.served + 3

            def accept(self, c):
                self.handle(c)

            def stop(self):
                self.close_all()


        def snapshot(s: ThreadedServer):
            if s._tasks:
                s._tasks = []


        def watch(s: ThreadedServer):
            n = len(s._tasks)
            return n


        def start_watch(s: ThreadedServer):
            threading.Thread(target=watch, args=(s,)).start()
        ''',
    "sx/transport/__init__.py": "",
    "sx/transport/base.py": '''\
        class Channel:
            def __init__(self):
                self._consumers = {}
                self.cycle = None

            def basic_consume(self, tag):
                if tag not in self._consumers:
                    self._consumers[tag] = 1

            def basic_cancel(self, tag):
                if tag in self._consumers:
                    del self._consumers[tag]

            def _reset_cycle(self):
                self.cycle = None

            def purge(self):
                self.cycle = None
        ''',
    "sx/transport/sqs.py": '''\
        import threading

        from .base import Channel


        class SqsChannel(Channel):
            def __init__(self):
                super().__init__()
                self._lock = threading.Lock()
                self._client = None

            def basic_cancel(self, tag):
                self._reset_cycle()
                super().basic_cancel(tag)

            def client(self):
                if self._client is None:
                    self._client = object()
                    self.purge()
                return self._client
        ''',
    "sx/transport/memory.py": '''\
        from .base import Channel


        class MemoryChannel(Channel):
            def drain(self):
                self.basic_cancel("x")
        ''',
    "sx/client.py": '''\
        import threading


        class Client:
            def __init__(self):
                self._out = []
                self._thread = None
                self.state = 0
                self.sent = 0
                self._handlers = []
                self.on_message(self._on_ping)

            def on_message(self, cb):
                self._handlers.append(cb)

            def _on_ping(self, c):
                self.state = 3

            def publish(self, m):
                n = self.sent
                self._out.append(m)
                self.state = 1
                self.sent = n + 1

            def loop(self):
                if self._out:
                    self._out.pop(0)
                self.state = 2
                for h in self._handlers:
                    h(self)

            def clear(self):
                self._out = []

            def loop_forever(self):
                while self.state >= 0:
                    self.loop()

            def loop_start(self):
                self._thread = threading.Thread(target=self._thread_main)
                self._thread.start()

            def _thread_main(self):
                self.loop_forever()
        ''',
    "sx/pool.py": '''\
        import multiprocessing
        import threading
        import weakref


        class Stats:
            def __init__(self):
                self.count = 0


        def _proc_worker(stats: Stats):
            v = stats.count
            stats.count = v + 1


        def _shared_helper(stats: Stats):
            stats.count = 0


        def _thread_worker(stats: Stats):
            v = stats.count
            stats.count = v + 1
            _shared_helper(stats)


        def _manager(pool_ref, other):
            pool = pool_ref()
            if pool is not None:
                pool._adjust()
            other.size = 1


        class _Feeder:
            def __init__(self):
                self._buf = []
                self.errors = 0

            def _start(self):
                threading.Thread(target=_Feeder._feed, args=(self._buf, self._on_error, self._never)).start()

            @staticmethod
            def _feed(buf, onerror, never):
                try:
                    buf.pop()
                except IndexError as e:
                    onerror(e)

            def _on_error(self, e):
                v = self.errors
                self.errors = v + 1

            def _never(self):
                self.errors = 0


        class Pool:
            def __init__(self):
                self._ctx = multiprocessing.get_context()
                self.stats = Stats()
                self.n = 0
                self.size = 0
                self.feeder = _Feeder()

            def start(self):
                p = self._ctx.Process(target=_proc_worker, args=(self.stats,))
                p.start()
                q = self._ctx.Process(target=_shared_helper, args=(self.stats,))
                q.start()
                threading.Thread(target=_thread_worker, args=(self.stats,)).start()
                threading.Thread(target=_manager, args=(weakref.ref(self), self)).start()
                self.feeder._start()

            def _adjust(self):
                v = self.n
                self.n = v + 1

            def resize(self):
                self._adjust()

            def reset(self):
                self.n = 0

            def reset_errors(self):
                self.feeder.errors = 0
        ''',
}


def _yaml(body: str = "") -> str:
    return f'decided_by: {{client: {CLIENT}, by: maintainer, at: "2026-10-11"}}\n' + textwrap.dedent(body)


def _root(base: Path, answers_yaml: str | None = None) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    if answers_yaml is None:
        from deixon_engine.refine.begin import note_stateless
        note_stateless(str(base), "scope tests run outside a run")
    for rel, text in FILES.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    if answers_yaml is not None:
        (base / ".deixon").mkdir(exist_ok=True)
        (base / ".deixon" / "answers.yaml").write_text(answers_yaml)
        person_froze(base)
    return base


def _facts(root: Path):
    return concurrency_facts(build_index(str(root)))


def _fjson(root: Path) -> str:
    def strip(d):
        if isinstance(d, dict):
            return {k: strip(v) for k, v in d.items() if k != "seconds"}
        return [strip(x) for x in d] if isinstance(d, list) else d
    return json.dumps(strip(json.loads(_facts(root).to_json(detail=True).replace(str(root), "<root>"))))


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _props(root: Path) -> dict:
    from deixon_engine.survey.slices import propose_slices
    idx = build_index(str(root))
    return propose_slices(idx, root=str(root), history_root=None).to_dict(limit=1000)


def _prop(out: dict, state: str) -> dict | None:
    return next((p for p in out["scored_proposals"] if p.get("state") == [state]), None)


def _census(root: Path) -> dict:
    from deixon_engine.survey.census import census
    return json.loads(census(build_index(str(root))).to_json())


def _norm(d, root: Path):
    return json.loads(json.dumps(d).replace(str(root), "<root>"))


@pytest.fixture(scope="module")
def plain(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("sc") / "plain")


ALL_SPAWNERS_UNUSED = _yaml("""\
    scope:
      unused: [sx.servers.ThreadedServer, sx.servers.ProcessServer, sx.transport.sqs]
    """)
THREADED_USED = _yaml("""\
    scope:
      used: [sx.servers.ThreadedServer]
      unused: [sx.servers.ProcessServer]
    """)


@pytest.fixture(scope="module")
def unused_all(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("sc") / "unused_all", ALL_SPAWNERS_UNUSED)


@pytest.fixture(scope="module")
def threaded(tmp_path_factory) -> Path:
    return _root(tmp_path_factory.mktemp("sc") / "threaded", THREADED_USED)


def _dead(facts) -> dict:
    return {r["function"]: r for r in ((facts.deployment or {}).get("scope") or {}).get("dead", [])}


# ----------------------------------------------------------------------------- shared private bases

def test_a_private_base_whose_subclasses_are_all_unused_is_ruled_out(unused_all):
    f = _facts(unused_all)
    d = _dead(f)
    assert d["sx.servers._SpawnerBase"]["kind"] == "base-class"
    assert "ThreadedServer (unused)" in d["sx.servers._SpawnerBase"]["why"]
    assert f"answered by {CLIENT}" in d["sx.servers._SpawnerBase"]["why"]
    eff = f.deployment["candidates"]
    for st in ("sx.servers._SpawnerBase._tasks", "sx.servers._SpawnerBase.served"):
        assert eff[st]["inactive_pairs"] == eff[st]["pairs"], eff[st]
    from deixon_engine.deploy.effects import dead_reason
    assert dead_reason(f.deployment, "sx.servers._SpawnerBase.handle", None, None)


def test_control_a_constructed_private_base_and_the_public_base_stay(unused_all):
    # _Codec is a private base too, but Server constructs it: never ruled out, though JsonCodec is answered nowhere
    f = _facts(_root(unused_all.parent / "codec", _yaml("""\
        scope:
          unused: [sx.servers.JsonCodec]
        """)))
    assert "sx.servers._Codec" not in _dead(f) and "sx.servers._Codec.encode" not in _dead(f)
    d = _dead(_facts(unused_all))
    assert not any(k.startswith("sx.servers.Server") for k in d)


def test_with_one_subclass_used_only_its_dispatch_targets_stay(threaded):
    f = _facts(threaded)
    d = _dead(f)
    assert {k for k, r in d.items() if r["kind"] == "base-method"} == {"sx.servers._SpawnerBase._count",
                                                                        "sx.servers._SpawnerBase._start_task"}
    assert "sx.servers._SpawnerBase" not in d and "sx.servers._SpawnerBase.handle" not in d
    assert "sx.servers.ThreadedServer._count" not in d
    # the candidate on the base's state stays: a ThreadedServer pair needs none of the ruled-out code
    eff = f.deployment["candidates"]["sx.servers._SpawnerBase.served"]
    assert eff["inactive_pairs"] < eff["pairs"], eff
    assert "sx.servers._SpawnerBase._tasks" not in f.deployment["candidates"]


def test_control_no_subclass_answered_rules_out_nothing(plain, tmp_path):
    f = _facts(_root(tmp_path / "other", _yaml("""\
        scope:
          unused: [sx.transport.memory]
        """)))
    assert not any(k.startswith("sx.servers") for k in _dead(f))


def test_a_private_function_only_unused_code_calls_is_ruled_out(unused_all, plain, tmp_path):
    d = _dead(_facts(unused_all))
    assert d["sx.transport.base.Channel._reset_cycle"]["kind"] == "callee"
    assert "sx.transport.sqs" in d["sx.transport.base.Channel._reset_cycle"]["entries"]
    # control: the same answer without sqs leaves it (MemoryChannel calls basic_cancel, not _reset_cycle; sqs does)
    f = _facts(_root(tmp_path / "keep", _yaml("""\
        scope:
          unused: [sx.transport.memory]
        """)))
    assert "sx.transport.base.Channel._reset_cycle" not in _dead(f)
    # a public function is never ruled out this way, whoever calls it (purge: only SqsChannel.client calls it)
    assert "sx.transport.base.Channel.basic_cancel" not in d and "sx.transport.base.Channel.purge" not in d


def test_proposals_drop_the_base_races_and_keep_no_unused_function(plain, unused_all, threaded):
    base = _props(plain)
    assert _prop(base, "sx.servers._SpawnerBase._tasks") and _prop(base, "sx.servers._SpawnerBase.served")
    out = _props(unused_all)
    assert _prop(out, "sx.servers._SpawnerBase._tasks") is None
    assert any("dropped the race candidate on sx.servers._SpawnerBase._tasks" in n for n in out["notes"])
    t = _props(threaded)
    served = _prop(t, "sx.servers._SpawnerBase.served")
    assert served is not None and served["functions"] == ["sx.servers.ThreadedServer._count"], served
    assert sorted(_prop(base, "sx.servers._SpawnerBase.served")["functions"]) == [
        "sx.servers.ProcessServer._count", "sx.servers.ThreadedServer._count", "sx.servers._SpawnerBase._count"]
    assert served["score"] < _prop(base, "sx.servers._SpawnerBase.served")["score"]
    assert "left out sx.servers.ProcessServer._count, sx.servers._SpawnerBase._count" in json.dumps(served)
    # reader-linking respects the same scope: the only recorded read of served is the ruled-out
    # base method's, so the threaded proposal links nothing, while the plain one links it
    assert served["readers"] == {}
    assert _prop(base, "sx.servers._SpawnerBase.served")["readers"] == {
        "sx.servers._SpawnerBase.served": ["sx.servers._SpawnerBase._count"]}


def test_intent_shown_only_by_unused_code_does_not_count(plain, unused_all):
    base = _prop(_props(plain), "sx.transport.base.Channel._consumers")
    out = _prop(_props(unused_all), "sx.transport.base.Channel._consumers")
    assert "thread-safety intent: sx.transport.sqs.SqsChannel" in json.dumps(base)
    assert "sx.transport.sqs" not in json.dumps(out) and out["score"] < base["score"]


def test_census_leaves_out_unused_code_and_says_what(plain, unused_all, threaded):
    b, u = _census(plain), _census(unused_all)
    assert b["scope"] == "local" and "deployment" not in b
    assert u["scope"] == "deployment"
    dep = u["deployment"]
    assert dep["excluded_sites"]["lock"]["count"] == 4, dep["excluded_sites"]
    assert u["counts"]["lock_sites"] == b["counts"]["lock_sites"] - 4
    assert dep["excluded_files"] == ["sx/transport/sqs.py"]
    assert not any(r["file"] == "sx/transport/sqs.py" for r in u["risk_files"])
    assert set(dep["excluded_concurrency"]["candidates"]) >= {"sx.servers._SpawnerBase._tasks",
                                                               "sx.servers._SpawnerBase.served"}
    assert u["counts"]["concurrency"]["candidates"] == b["counts"]["concurrency"]["candidates"] - len(
        dep["excluded_concurrency"]["candidates"])
    assert u["boundary"]["size"] == b["boundary"]["size"]
    t = _census(threaded)
    assert t["deployment"]["excluded_concurrency"]["candidates"] == []      # served keeps a live ThreadedServer pair


def test_control_the_census_without_scope_answers_keeps_its_bytes(plain, tmp_path):
    other = _root(tmp_path / "opts", _yaml("""\
        options: {batching: "False"}
        """))
    assert json.dumps(_norm(_census(plain), plain)) == json.dumps(_norm(_census(other), other))


# ----------------------------------------------------------------------------- who runs the loop

LIB = "thread:sx.client.Client._thread_main"
APP = "app-thread:sx.client.Client.loop_forever"


def _loop_root(tmp_path: Path, name: str, body: str | None) -> Path:
    return _root(tmp_path / name, None if body is None else _yaml(body))


def test_own_thread_replaces_the_library_loop_thread(plain, tmp_path):
    base = _facts(plain)
    assert LIB in [c.id for c in base.contexts]
    f = _facts(_loop_root(tmp_path, "own", "usage:\n  sx.client.Client: {use: threads, loop: own_thread}\n"))
    ids = [c.id for c in f.contexts]
    assert APP in ids and LIB not in ids
    (row,) = f.deployment["loop_threads"]
    assert (row["answer"], row["library_contexts"], row["replaced_by"]) == ("own_thread", [LIB], APP)
    c = next(c for c in f.candidates if c.state == "sx.client.Client._out")
    assert set(c.contexts) == {"caller", APP} and c.kind == "cross-context"
    assert set(next(x for x in base.candidates if x.state == "sx.client.Client._out").contexts) == {"caller", LIB}


@pytest.mark.parametrize("body", [
    "usage:\n  sx.client.Client: {use: none, loop: caller_thread}\n",
    "usage:\n  sx.client.Client: none\n",                                       # derived from usage none
    "usage:\n  sx.client.Client: {use: threads, loop: caller_thread}\n",
])
def test_caller_thread_removes_the_library_loop_thread(tmp_path, body):
    f = _facts(_loop_root(tmp_path, "caller", body))
    ids = [c.id for c in f.contexts]
    assert LIB not in ids and not any(i.startswith(("loop:sx.client", "app-thread:")) for i in ids), ids
    assert all(set(c.contexts) == {"caller"} for c in f.candidates if c.state.startswith("sx.client."))
    (row,) = f.deployment["loop_threads"]
    assert row["answer"] == "caller_thread" and row["library_contexts"] == [LIB]
    assert row["derived_from_usage_none"] == ("loop:" not in body)


@pytest.mark.parametrize("body", [
    None,
    "usage:\n  sx.client.Client: {use: threads, close_concurrent: yes}\n",
    "usage:\n  sx.client.Client: {use: threads, loop: library_thread}\n",
    "usage:\n  sx.client.Client: none\nloop:\n  sx.client.Client: no\n",          # loop no: not one thread
])
def test_control_answers_that_keep_the_library_loop_thread(plain, tmp_path, body):
    f = _facts(_loop_root(tmp_path, "keep", body))
    assert [c.id for c in f.contexts] == [c.id for c in _facts(plain).contexts]
    rows = (f.deployment or {}).get("loop_threads") or []
    assert all(not r["library_contexts"] for r in rows)
    if body is None or "close_concurrent" in body:
        assert _fjson(_loop_root(tmp_path, "keep2", body)) == _fjson(plain)


def test_an_object_with_no_library_loop_thread_is_unmatched(tmp_path):
    f = _facts(_loop_root(tmp_path, "um", "usage:\n  sx.pool.Pool: {use: threads, loop: own_thread}\n"))
    (row,) = f.deployment["loop_threads"]
    assert row["unmatched"] and "acts on nothing" in row["why"]
    assert [c.id for c in f.contexts if c.id.startswith("app-thread")] == []


def test_answer_form_is_validated_and_typed(tmp_path):
    from deixon_engine.deploy.answers import AnswersFileError, load_answers_file, validate
    r = _loop_root(tmp_path, "bad", "usage:\n  sx.client.Client: {use: threads, loop: sometimes}\n")
    with pytest.raises(AnswersFileError):
        load_answers_file(r)
    assert validate("loop_thread:sx.client.Client", "Own_Thread") == "own_thread"
    with pytest.raises(Exception):
        validate("loop_thread:sx.client.Client", "yes")


def test_usage_questions_ask_who_runs_the_loop(plain, tmp_path):
    out = _tool("usage_questions")(root=str(plain))
    qs = [q for o in out["objects"] for q in o["questions"] if q["subject"] == "loop_thread:sx.client.Client"]
    assert len(qs) == 1 and LIB in qs[0]["text"]
    own = _loop_root(tmp_path, "uq", "usage:\n  sx.client.Client: {use: threads, loop: own_thread}\n")
    out2 = _tool("usage_questions")(root=str(own))
    q2 = [q for o in out2["objects"] for q in o["questions"] if q["subject"] == "loop_thread:sx.client.Client"]
    assert q2 and q2[0]["answered"]["answer"] == "own_thread"
    assert out2["loop_threads"][0]["replaced_by"] == APP
    assert not any(q["subject"].startswith("loop_thread:sx.pool") for o in out["objects"] for q in o["questions"])


def test_proposals_and_skeleton_follow_the_answer(plain, tmp_path):
    own = _loop_root(tmp_path, "pp", "usage:\n  sx.client.Client: {use: threads, loop: own_thread}\n")
    p = _prop(_props(own), "sx.client.Client._out")
    assert set(p["contexts"]) == {"caller", APP}
    assert set(_prop(_props(plain), "sx.client.Client._out")["contexts"]) == {"caller", LIB}
    assert any("replaced by " + APP in n for n in _props(own)["notes"])
    sk = _tool("generate_skeleton")(root=str(own), bundle="sx", functions=["sx.client.Client.loop_forever",
                                                                "sx.client.Client.publish"])
    assert any("runs on the application's own thread" in x for x in sk.get("deployment") or []), sk.get("deployment")


# ----------------------------------------------------------------------------- contexts the facts never reached

def test_a_process_target_is_reached_from_its_process_context_only(plain):
    f = _facts(plain)
    assert f.contexts_reaching("sx.pool._proc_worker") == {"process:sx.pool._proc_worker": frozenset()}
    assert f.context("process:sx.pool._proc_worker").kind == "process"
    # control: a function a thread also runs keeps its thread contexts alone (a child's copy pairs with nothing)
    assert set(f.contexts_reaching("sx.pool._shared_helper")) == {"thread:sx.pool._thread_worker"}
    assert "process:sx.pool._proc_worker" not in [c.id for c in f.contexts]


def test_no_gil_refutation_in_code_only_a_child_process_runs(plain):
    f = _facts(plain)
    ok, why = f.switch_window("sx.pool._proc_worker", 12, 13, "threads")
    assert ok is True and "only child processes run this code" in why
    assert f.switch_window("sx.pool._proc_worker", 12, 13, "processes")[0] is True
    # control: the same two lines in a thread target: the thread rules' answer stands
    ok2, why2 = f.switch_window("sx.pool._thread_worker", 21, 22, "threads")
    assert ok2 is False and "child process" not in why2


def test_a_callable_passed_in_thread_args_runs_in_that_thread(plain):
    f = _facts(plain)
    assert set(f.contexts_reaching("sx.pool._Feeder._on_error")) == {"thread:sx.pool._Feeder._feed"}
    # control: passed too, but never called by the target
    assert f.contexts_reaching("sx.pool._Feeder._never") == {}


def test_a_weakref_handed_to_a_thread_types_the_targets_parameter(plain):
    f = _facts(plain)
    assert set(f.contexts_reaching("sx.pool.Pool._adjust")) == {"caller", "thread:sx.pool._manager"}
    c = next(c for c in f.candidates if c.state == "sx.pool.Pool.n")
    assert c.kind == "cross-context" and "thread:sx.pool._manager" in c.contexts
    e = f._engine.e
    assert e.param_types.get(("sx.pool._manager", "pool_ref")) == {"ref:sx.pool.Pool", "ext:ref"}
    # control: the other argument (the pool itself, not a weak reference) stays untyped
    assert not e.param_types.get(("sx.pool._manager", "other"))


# ----------------------------------------------------------------------------- confirmations, real TLC

def _two(name: str, var: str, init: int, read_at: str, write_at: str, other_at: str, other: str, inv: str,
         read_eff: str = "UNCHANGED x", ghost_v: bool = True) -> str:
    return f"""---- MODULE {name} ----
EXTENDS Integers
VARIABLES
    \\* @code {var}
    x,
    \\* @ghost
    v,
    pc
vars == <<x, v, pc>>
Th == {{1, 2}}
Init == x = {init} /\\ v = 0 /\\ pc = [t \\in Th |-> IF t = 1 THEN "read" ELSE "other"]
\\* @at {read_at}
Read(t) == t = 1 /\\ pc[t] = "read" /\\ v' = x /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED x
\\* @at {write_at}
Write(t) == t = 1 /\\ pc[t] = "write" /\\ x' = v + 1 /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED v
\\* @at {other_at}
Other(t) == t = 2 /\\ pc[t] = "other" /\\ x' = {other} /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED v
\\* @saturation
Done == (\\A t \\in Th : pc[t] = "done") /\\ UNCHANGED vars
Next == (\\E t \\in Th : Read(t) \\/ Write(t) \\/ Other(t)) \\/ Done
Spec == Init /\\ [][Next]_vars
{inv}
====
"""


SPECS = {
    # a worker process's read-modify-write interrupted by a thread's reset
    "Proc": _two("Proc", "sx.pool.Stats.count", 5, "sx/pool.py: v = stats.count within _proc_worker",
                 "sx/pool.py: stats.count = v + 1 within _proc_worker",
                 "sx/pool.py: stats.count = 0 within _shared_helper", "0",
                 "Inv == (\\A t \\in Th : pc[t] = \"done\") => x # 6"),
    # the feeder's error hook interrupted by the caller's reset
    "Feed": _two("Feed", "sx.pool._Feeder.errors", 5, "sx/pool.py: v = self.errors within _Feeder._on_error",
                 "sx/pool.py: self.errors = v + 1 within _Feeder._on_error",
                 "sx/pool.py: self.feeder.errors = 0 within Pool.reset_errors", "0",
                 "Inv == (\\A t \\in Th : pc[t] = \"done\") => x # 6"),
    # the manager thread's adjust (through the weak reference) interrupted by the caller's reset
    "Adjust": _two("Adjust", "sx.pool.Pool.n", 5, "sx/pool.py: v = self.n within Pool._adjust",
                   "sx/pool.py: self.n = v + 1 within Pool._adjust", "sx/pool.py: self.n = 0 within Pool.reset",
                   "0", "Inv == (\\A t \\in Th : pc[t] = \"done\") => x # 6"),
    # control: two workers of one process target: never "one thread cannot interrupt itself"
    "Procs": _two("Procs", "sx.pool.Stats.count", 5, "sx/pool.py: v = stats.count within _proc_worker",
                  "sx/pool.py: stats.count = v + 1 within _proc_worker",
                  "sx/pool.py: stats.count = v + 1 within _proc_worker", "0",
                  "Inv == (\\A t \\in Th : pc[t] = \"done\") => x # 6"),
    # the loop's pop interrupted by the caller's clear
    "Clear": _two("Clear", "sx.client.Client._out", 5, "sx/client.py: if self._out: within Client.loop",
                  "sx/client.py: self._out.pop(0) within Client.loop", "sx/client.py: self._out = [] within Client.clear",
                  "0", "Inv == (\\A t \\in Th : pc[t] = \"done\") => x # 6"),
}


@pytest.fixture(scope="module")
def specs(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("scspecs")
    for name, text in SPECS.items():
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT Inv\n")
    return d


_RUNS: dict = {}


def _confirm(root: Path, specs: Path, name: str, runtime: str = "cpython-gil", sharing: bool = False):
    if name not in _RUNS:
        run = run_tlc(specs / f"{name}.tla", specs / f"{name}.cfg")
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    index = build_index(str(root))
    answers = None
    if sharing:
        from deixon_engine.mcp.server import _sharing_answers
        answers = _sharing_answers(str(root), index)[0]
    return confirm_counterexample(index, _RUNS[name], specs / f"{name}.tla", specs / f"{name}.cfg",
                                  runtime=runtime, facts=concurrency_facts(index), answers=answers, library=[])


def _ctx_checks(c):
    return [x for p in c.preemptions for x in p.checks if x.kind == "contexts"]


def _switch_checks(c):
    return [x for p in c.preemptions for x in p.checks if x.kind == "switch"]


def test_confirm_a_worker_process_step_gets_its_process_context(plain, specs):
    c = _confirm(plain, specs, "Proc")
    ctx = _ctx_checks(c)
    assert ctx and all(x.status == "pass" for x in ctx), [(x.status, x.reason) for x in ctx]
    assert any("process:sx.pool._proc_worker" in x.reason for x in ctx)
    sw = _switch_checks(c)
    assert sw and all(x.status == "pass" for x in sw), [(x.status, x.reason) for x in sw]
    assert any("only child processes run this code" in x.reason for x in sw)
    assert c.verdict == "confirmed", c.reasons
    assert not any("no execution context reaches sx.pool._proc_worker" in r for r in c.reasons)


def test_control_two_worker_processes_are_never_one_thread(plain, specs):
    c = _confirm(plain, specs, "Procs")
    assert c.verdict != "refuted", c.reasons
    ctx = _ctx_checks(c)
    assert ctx and all(x.status == "uncertain" for x in ctx) and "not provably one thread" in ctx[0].reason


@pytest.mark.parametrize("name,ctx_id", [("Feed", "thread:sx.pool._Feeder._feed"), ("Adjust", "thread:sx.pool._manager")])
def test_confirm_reaches_the_hook_and_the_weakref_receiver(plain, specs, name, ctx_id):
    c = _confirm(plain, specs, name, runtime="cpython-free-threaded")
    ctx = _ctx_checks(c)
    assert ctx and all(x.status == "pass" for x in ctx) and ctx_id in ctx[0].reason, [x.reason for x in ctx]
    assert c.verdict == "confirmed", c.reasons


def test_confirm_names_the_application_loop_thread_or_refutes_under_one_thread(plain, specs, tmp_path):
    base = _confirm(plain, specs, "Clear", runtime="cpython-free-threaded", sharing=True)
    assert base.verdict == "confirmed" and LIB in _ctx_checks(base)[0].reason
    own = _confirm(_loop_root(tmp_path, "own", "usage:\n  sx.client.Client: {use: threads, loop: own_thread}\n"),
                   specs, "Clear", runtime="cpython-free-threaded", sharing=True)
    r = _ctx_checks(own)[0].reason
    assert own.verdict == "confirmed" and APP in r and LIB not in r
    one = _confirm(_loop_root(tmp_path, "one", "usage:\n  sx.client.Client: none\n"), specs, "Clear",
                   runtime="cpython-free-threaded", sharing=True)
    assert one.verdict == "refuted", one.reasons
    assert "not used by several threads at once" in _ctx_checks(one)[0].reason
    # control: a usage answer with no loop key keeps the library's loop thread and the verdict
    ctl = _confirm(_loop_root(tmp_path, "ctl", "usage:\n  sx.client.Client: {use: threads, close_concurrent: yes}\n"),
                   specs, "Clear", runtime="cpython-free-threaded", sharing=True)
    assert (ctl.verdict, ctl.kind) == (base.verdict, base.kind) and LIB in _ctx_checks(ctl)[0].reason


def test_census_drops_the_risk_row_of_a_wholly_unused_module(plain, unused_all, tmp_path):
    whole = _census(_root(tmp_path / "whole", _yaml("""\
        scope:
          unused: [sx.transport]
        """)))
    assert whole["deployment"]["excluded_risk_modules"] == ["sx.transport"]
    assert [r["module"] for r in whole["risk"]] == ["sx"]
    assert not any(f["file"].startswith("sx/transport/") for r in whole["risk"] for f in r.get("files", []))
    # control: one file of it unused keeps the module's row (its other files are in use)
    part = _census(unused_all)
    assert part["deployment"]["excluded_risk_modules"] == []
    assert {r["module"] for r in part["risk"]} == {r["module"] for r in _census(plain)["risk"]}
