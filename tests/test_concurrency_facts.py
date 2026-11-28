"""The static concurrency facts (src/deixon_engine/index/concurrency.py).

Each fact kind has a positive and a negative case over the hand-written fixtures in
tests/fixtures/concurrency/basic/conc, one module per fact kind. Nothing in the fixtures is
imported or run: the facts come from ``ast`` and the compiled bytecode only.
"""

import json
import sys
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.index.concurrency import _resolve_bundle, concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).resolve().parent / "fixtures" / "concurrency" / "basic"


@pytest.fixture(scope="module")
def index():
    return build_index(FIX)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def cand(facts, state):
    return next((c for c in facts.candidates if c.state == state), None)


def contexts_with(facts, entry):
    return [c for c in facts.contexts if c.kind != "caller" and entry in c.entries]


def line_of(text: str, needle: str) -> int:
    return next(i for i, l in enumerate(text.splitlines(), 1) if needle in l)


# ----------------------------------------------------------------------------- static only

def test_the_fixtures_are_never_imported(facts):
    assert not [m for m in sys.modules if m == "conc" or m.startswith("conc.")]


# ----------------------------------------------------------------------------- contexts

def test_thread_starts_are_contexts(facts):
    work = contexts_with(facts, "conc.threads.work")
    # Thread(target=work) is a thread of its own; executor.submit(work) runs it on the executor's worker
    assert sorted((c.kind, c.handoff) for c in work) == [("thread", ""), ("thread", "pool")]
    assert all(len(c.evidence) == 1 for c in work)
    assert [c.id for c in work if c.handoff] == ["pool:ThreadPoolExecutor()"]
    assert contexts_with(facts, "conc.threads.tick")[0].kind == "thread"     # Timer
    assert contexts_with(facts, "conc.threads.low")[0].kind == "thread"      # _thread.start_new_thread
    # sorted(key=tick) runs tick on this thread: not a second context for tick
    assert len(contexts_with(facts, "conc.threads.tick")) == 1


def test_callbacks_are_contexts_and_a_plain_argument_is_not(facts):
    for entry, via in (("conc.callbacks.Watcher._done", "add_done_callback"),
                       ("conc.callbacks.Watcher._on_watch", "watch="),
                       ("conc.callbacks.Watcher.close", "atexit.register")):
        ctxs = contexts_with(facts, entry)
        assert len(ctxs) == 1 and ctxs[0].kind == "callback", entry
        assert via in ctxs[0].evidence[0] and "conc/callbacks.py:" in ctxs[0].evidence[0]
    assert not contexts_with(facts, "conc.callbacks.Watcher._not_a_callback")


def test_a_project_spawner_starts_a_thread(facts):
    ctxs = contexts_with(facts, "conc.spawn.Conn.loop")
    assert len(ctxs) == 1 and ctxs[0].kind == "thread" and "Handler.spawn" in ctxs[0].evidence[0]
    assert ctxs[0].note == ""
    # the spawner's own Thread(target=func) is not a context of its own
    assert not [c for c in facts.contexts if c.kind == "thread" and not c.entries]
    # a receiver of unknown class resolves by method name only when every such method spawns, and says so
    other = contexts_with(facts, "conc.spawn.Conn.other")
    assert len(other) == 1 and "receiver class unknown" in other[0].note


def test_asyncio_tasks_are_contexts_with_their_model(facts):
    for entry in ("conc.aio.Counter.worker", "conc.aio.Counter.other"):
        ctxs = contexts_with(facts, entry)
        assert len(ctxs) == 1 and ctxs[0].kind == "async-task" and ctxs[0].model == "asyncio"


def test_the_caller_context_is_every_public_function(facts):
    caller = next(c for c in facts.contexts if c.kind == "caller")
    assert "conc.unlocked.Unlocked.peek" in caller.entries and "conc.threads.main" in caller.entries
    assert "conc.unlocked.Unlocked._run" not in caller.entries          # underscored: not public


# ----------------------------------------------------------------------------- call graph

def test_resolved_calls_and_unresolved_ones_are_counted_not_guessed(facts):
    calls = {c["text"]: c for c in facts.functions["conc.unresolved.use"]["calls"]}
    assert calls["w.frobnicate"]["status"] == "proj"
    assert calls["w.frobnicate"]["targets"] == ["conc.unresolved.Widget.frobnicate"]
    assert calls["len"]["status"] == "ext"
    # a parameter's value, and a method on a receiver of unknown class: unresolved, no target
    assert calls["cb"]["status"] == "unresolved" and calls["cb"]["targets"] == []
    assert calls["thing.frobnicate"]["status"] == "unresolved" and calls["thing.frobnicate"]["targets"] == []
    assert facts.calls["unresolved"] >= 2
    assert ["thing.frobnicate", 1] in facts.calls["top_unresolved"]


# ----------------------------------------------------------------------------- accesses and closure

def test_an_access_two_calls_down_belongs_to_the_thread(facts):
    c = cand(facts, "conc.closure.Deep.x")
    assert c is not None and c.kind == "cross-context"
    thread_write = next(a for p in c.pairs for a in p if a.context == "thread:conc.closure.Deep._run" and a.rw == "write")
    assert thread_write.function == "conc.closure.Deep._step2"
    assert [p.split(":")[0] for p in thread_write.path] == ["conc.closure.Deep._run", "conc.closure.Deep._step",
                                                            "conc.closure.Deep._step2"]


def test_module_globals_are_state(facts):
    c = cand(facts, "conc.globals_mod.CACHE")
    assert c is not None and {"caller", "thread:conc.globals_mod.fill"} <= set(c.contexts)
    assert any(a.via == "item" and a.rw == "write" for a in c.accesses)
    # LIMIT is a module-level constant nobody writes: never a candidate
    assert cand(facts, "conc.globals_mod.LIMIT") is None


def test_construction_writes_are_not_candidates(facts):
    inits = [a for a in facts.functions["conc.unlocked.Unlocked.__init__"]["accesses"]]
    assert inits and all(a["via"] == "construction" for a in inits)


# ----------------------------------------------------------------------------- locksets

def test_an_access_under_the_same_lock_in_both_contexts_is_not_a_candidate(facts):
    assert cand(facts, "conc.locked.Locked.count") is None


def test_the_same_access_without_the_lock_is_a_candidate(facts):
    c = cand(facts, "conc.unlocked.Unlocked.count")
    assert c is not None and set(c.contexts) == {"caller", "thread:conc.unlocked.Unlocked._run"}
    assert c.common_lockset == [] and all(a.locks == [] for p in c.pairs for a in p)


def test_a_lock_taken_in_the_caller_covers_the_callee(facts):
    assert cand(facts, "conc.callee_lock.Covered.n") is None


def test_a_lock_held_at_only_some_call_sites_does_not_cover_the_callee(facts):
    c = cand(facts, "conc.callee_mixed.Mixed.n")
    assert c is not None
    thread = [a for a in c.accesses if a.context.startswith("thread:")]
    caller = [a for a in c.accesses if a.context == "caller"]
    assert thread and all(a.locks == ["conc.callee_mixed.Mixed._lock"] for a in thread)
    assert caller and all(a.locks == [] for a in caller)          # the intersection over add / add_unlocked


def test_linear_acquire_release(facts):
    run = facts.functions["conc.manual.Manual._run"]["accesses"]
    assert [a["locks"] for a in run if a["state"] == "conc.manual.Manual.v"] == [["conc.manual.Manual._lock"]]
    get = [a for a in facts.functions["conc.manual.Manual.get"]["accesses"] if a["state"] == "conc.manual.Manual.v"]
    assert [a["locks"] for a in get] == [["conc.manual.Manual._lock"], []]    # after release(): not held


# ----------------------------------------------------------------------------- switch points

def test_a_read_then_write_with_nothing_between_is_gil_unreachable(facts):
    src = (FIX / "conc" / "atomic.py").read_text()
    check, act = line_of(src, 'if self.state == "closed"'), line_of(src, "self.queue.append(item)")
    assert facts.can_switch_between("conc.atomic.Box.offer", check, act) is False
    w = next(w for w in cand(facts, "conc.atomic.Box.state").windows if w.function == "conc.atomic.Box.offer")
    assert w.switch is False and "no switch point" in w.reason and "assumes" in w.reason


def test_a_call_between_the_read_and_the_write_is_a_switch_point(facts):
    src = (FIX / "conc" / "atomic.py").read_text()
    check, act = line_of(src, 'if self.state2 == "closed"'), line_of(src, "self.queue2.append(item)")
    assert facts.can_switch_between("conc.atomic.Box.offer2", check, act) is True
    w = next(w for w in cand(facts, "conc.atomic.Box.state2").windows if w.function == "conc.atomic.Box.offer2")
    assert w.switch is True and "self.log" in w.reason


def test_an_asyncio_coroutine_switches_only_at_its_awaits(facts):
    src = (FIX / "conc" / "aio.py").read_text()
    await_line = line_of(src, "await asyncio.sleep(0)")
    assert facts.functions["conc.aio.Counter.worker"]["switch_points"] == [[await_line, "await/yield"]]
    assert facts.can_switch_between("conc.aio.Counter.worker", await_line - 1, await_line + 1) is True
    r, w = line_of(src, "x = self.n"), line_of(src, "self.n = x + 1")
    # a call is no switch point for a coroutine (cooperative), though it is one for a thread
    assert facts.can_switch_between("conc.aio.Counter.other", r, w) is False
    assert facts.can_switch_between("conc.aio.Counter.other", r, w, model="threads") is True


def test_switch_points_of_a_function(facts):
    pts = facts.functions["conc.atomic.Box.offer2"]["switch_points"]
    kinds = [k for _, k in pts]
    assert kinds[0] == "RESUME" and "call self.log" in kinds
    offer = [k for _, k in facts.functions["conc.atomic.Box.offer"]["switch_points"]]
    # the append is a switch point too, but after its effect: it does not split the check from the act
    assert "call self.queue.append" in offer and "call self.log" not in offer


def line_in(text: str, func: str, needle: str) -> int:
    """The first line containing ``needle`` after ``def func(``."""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines, 1) if f"def {func}(" in l)
    return next(i for i, l in enumerate(lines, 1) if i > start and needle in l)


def test_leaving_a_for_loop_from_its_body_switches_at_the_back_edge_under_threads_only(facts):
    src = (FIX / "conc" / "loops.py").read_text()
    body, after = line_in(src, "drain", "self.total = x"), line_in(src, "drain", "self.flag = True")
    ok, why = facts.switch_window("conc.loops.Loops.drain", body, after, "threads")
    assert ok is True and "JUMP_BACKWARD" in why
    # a cooperative model does not switch at a back-edge: undecided, and not "no path"
    ok, why = facts.switch_window("conc.loops.Loops.drain", body, after, "asyncio")
    assert ok is None and "back-edge" in why and "no path" not in why


def test_the_same_line_twice_is_an_empty_window(facts):
    # (line, line) used to credit the loop back-edge ("the same access on the next
    # iteration"), against can_switch_between's own "same iteration of any loop" contract. A window
    # from an instruction to itself is one pass, not two iterations, so it is empty. True round trips
    # (the same action twice) go through confirm._switch_wrap, which still credits the back-edge
    # (test_two_pauses_at_one_loop_header_have_the_back_edge_between_them, green).
    src = (FIX / "conc" / "loops.py").read_text()
    line = line_in(src, "spin", "self.total += 1")
    for model in ("threads", "asyncio"):
        ok, why = facts.switch_window("conc.loops.Loops.spin", line, line, model)
        assert ok is False and "one instruction twice" in why, (model, ok, why)


def test_an_early_return_arm_has_no_path_to_the_statement_after_the_if(facts):
    src = (FIX / "conc" / "loops.py").read_text()
    arm, after = line_in(src, "guard", "self.total = 0"), line_in(src, "guard", "self.items.append(item)")
    for model in ("threads", "asyncio"):
        ok, why = facts.switch_window("conc.loops.Loops.guard", arm, after, model)
        assert ok is None and why.startswith("no path"), model
    # inside a loop too: the return leaves the function, never reaching the back-edge
    arm, after = line_in(src, "guard_in_loop", "self.total = 0"), line_in(src, "guard_in_loop", "self.items.append(item)")
    ok, why = facts.switch_window("conc.loops.Loops.guard_in_loop", arm, after, "threads")
    assert ok is None and why.startswith("no path")


def test_an_unknown_function_or_line_is_none(facts):
    assert facts.can_switch_between("conc.nowhere.f", 1, 2) is None
    assert facts.can_switch_between("conc.atomic.Box.offer", 1, 2) is None


# ----------------------------------------------------------------------------- candidates and questions

def test_a_caller_only_read_then_write_is_a_sharing_question(facts):
    c = cand(facts, "conc.sharing.Res.held")
    assert c is not None and c.kind == "caller-read-then-write" and c.depends_on_sharing
    assert c.gil == "unreachable" and c.windows and all(w.switch is False for w in c.windows)
    q = next(q for q in facts.questions if q.id == c.question)
    assert q.question == "Is one `conc.sharing.Res` object used by several threads at once?"
    assert q.states == ["conc.sharing.Res.held"] and q.evidence
    # write only, and read-then-write under a lock: no candidate, no question
    assert cand(facts, "conc.sharing.Res.last") is None and cand(facts, "conc.sharing.Res.safe") is None


def test_a_module_global_read_then_write_asks_about_the_module(facts):
    c = cand(facts, "conc.globals_mod.hits")
    q = next(q for q in facts.questions if q.id == c.question)
    assert "conc.globals_mod" in q.question and "`hits`" in q.question


def test_a_cross_context_candidate_asks_nothing(facts):
    c = cand(facts, "conc.unlocked.Unlocked.count")
    assert not c.depends_on_sharing and c.question == ""


def test_candidates_are_ranked_and_serialise(facts):
    scores = [c.score for c in facts.candidates]
    assert scores == sorted(scores, reverse=True)
    d = json.loads(facts.to_json())
    assert "functions" not in d and d["counts"]["candidates"] == len(facts.candidates)
    assert "functions" in json.loads(facts.to_json(detail=True))
    assert facts.counts()["contexts_by_kind"]["caller"] == 1


# ----------------------------------------------------------------------------- bundles

def test_a_bundle_limits_the_report(index):
    f = concurrency_facts(index, "conc")
    assert f.bundle == "conc" and f.candidates


def test_an_unknown_bundle_is_refused(index):
    with pytest.raises(Refusal):
        _resolve_bundle(index, "no_such_module")


# ----------------------------------------------------------------------------- the MCP tool and the census

def test_the_mcp_tool_returns_plain_data(tmp_path):
    import os
    import shutil
    import subprocess

    from deixon_engine.refine.begin import note_stateless
    root = Path(__file__).resolve().parents[1]
    work = tmp_path / "basic"
    shutil.copytree(FIX, work)
    note_stateless(str(work), "cli smoke test runs outside a run")
    r = subprocess.run([sys.executable, "-m", "deixon_engine.mcp.cli", "concurrency_facts",
                        json.dumps({"root": str(work), "bundle": "conc"})], cwd=root, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(root / "src")}, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["counts"]["candidates"] > 0 and "functions" not in out
    r = subprocess.run([sys.executable, "-m", "deixon_engine.mcp.cli", "concurrency_facts",
                        json.dumps({"root": str(work), "bundle": "nope"})], cwd=root, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(root / "src")}, timeout=120)
    assert "no module or bundle named" in json.loads(r.stdout)["reason"]


def test_the_census_counts_the_concurrency_facts(index, facts):
    from deixon_engine.survey.census import census
    got = census(index).counts()["concurrency"]
    want = facts.counts()
    assert got == {k: want[k] for k in ("contexts", "candidates", "questions", "unresolved_calls")}


def test_a_function_passed_to_a_spawner_is_not_called_by_the_caller(facts):
    c = cand(facts, "conc.spawn.Worker.done")
    assert c is not None and "thread:conc.spawn.Worker._loop" in c.contexts
    assert not [a for a in c.accesses if a.context == "caller" and a.function.endswith("._loop")]


def test_a_function_passed_to_other_project_code_is_called_on_this_thread(facts):
    # Watcher.helper(self._not_a_callback): an edge from __init__, not a context
    calls = facts.functions["conc.callbacks.Watcher.__init__"]["calls"]
    assert any(c["targets"] == ["conc.callbacks.Watcher._not_a_callback"] for c in calls)


def test_accesses_of_an_item_carry_the_context_lockset(facts):
    acc = [a for a in facts.accesses("conc.callee_lock.Covered.n") if a.via != "construction"]
    assert acc and all(a.locks == ["conc.callee_lock.Covered._lock"] for a in acc)
    assert all(a.path[-1] == a.function for a in acc)
    assert {a.context for a in acc} == {"caller", "thread:conc.callee_lock.Covered._run"}
    assert facts.accesses("conc.nowhere.x") == []


def test_a_public_thread_body_is_not_a_caller_entry_but_a_public_callback_is(facts):
    caller = next(c for c in facts.contexts if c.kind == "caller")
    assert "conc.spawn.Conn.loop" not in caller.entries            # runs on its thread, not the user's
    assert "conc.spawn.Conn.start" in caller.entries
    assert "conc.callbacks.Watcher.close" in caller.entries        # an atexit callback users also call


# ----------------------------------------------------------------------------- writes through a local alias

def _writes(facts, func, state):
    return [a for a in facts.functions[func]["accesses"] if a["state"] == state and a["rw"] == "write"]


def test_a_loop_over_a_tuple_of_attributes_writes_each_of_them(facts):
    f = "conc.aliases.Pumps.stop_both"
    assert _writes(facts, f, "conc.aliases.Pumps.a") and _writes(facts, f, "conc.aliases.Pumps.b")


def test_an_assigned_alias_and_a_subscript_store_through_it_write_the_attribute(facts):
    assert _writes(facts, "conc.aliases.Pumps.put_one", "conc.aliases.Pumps.a")
    assert _writes(facts, "conc.aliases.Pumps.store", "conc.aliases.Pumps.d")


def test_elements_parameters_and_mixed_bindings_are_not_aliases(facts):
    assert not _writes(facts, "conc.aliases.Pumps.join_all", "conc.aliases.Pumps.workers")
    assert not [a for a in facts.functions["conc.aliases.Pumps.param"]["accesses"] if a["rw"] == "write"]
    assert not _writes(facts, "conc.aliases.Pumps.rebound", "conc.aliases.Pumps.a")
    assert not _writes(facts, "conc.aliases.Pumps.param_or_attr", "conc.aliases.Pumps.a")
