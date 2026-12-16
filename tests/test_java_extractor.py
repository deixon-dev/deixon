import os
import subprocess
import sys
"""The Java extractor v0 and the shared pairing (``facts/raw.py``) on the fixture ``tests/fixtures/java/v0``: each
v0 rule's good case forms no pair and its look-alike does."""
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract, java_inputs

FIX = Path(__file__).parent / "fixtures" / "java" / "v0"
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def inputs():
    return java_inputs(FIX)


@pytest.fixture(scope="module")
def cands(inputs):
    return {c.state.removeprefix("fx."): c for c in inputs.facts.candidates}


def thread_paired(c) -> bool:
    return any(a.context != "caller" or b.context != "caller" for a, b in c.pairs)


@pytest.mark.parametrize("state", ["Locks.Plain.x", "Locks.TwoMonitors.x", "Locks.LockedLate.x", "Values.Plain.x",
                                   "Pools.Task.x", "Pools.Worker.x", "Caller.Base.x", "Locks.MixedEntry.x"])
def test_look_alikes_pair_with_a_thread(cands, state):
    assert state in cands and cands[state].kind == "cross-context" and thread_paired(cands[state])


@pytest.mark.parametrize("state", ["Locks.Synced.x", "Locks.Reentrant.x", "Locks.CalleeHeld.x", "Values.Final.x",
                                   "Values.Atomic.x", "Values.Concurrent.x", "Pools.Single.x"])
def test_good_cases_form_no_candidate(cands, state):
    assert state not in cands


def test_the_pools_workers_conflict_with_each_other(cands):
    assert "two workers of one executor (several workers) conflict on this item" in cands["Pools.Task.x"].notes


def test_a_caller_read_then_write(cands):
    c = cands["Caller.Counter.x"]
    assert c.kind == "caller-read-then-write" and c.depends_on_sharing and c.question


def test_virtual_dispatch_reaches_the_override(cands):
    assert any(a.function == "fx.Caller.Derived.handle" and a.context.startswith("thread:")
               for p in cands["Caller.Base.x"].pairs for a in p)


def test_synchronized_and_lock_keys(inputs):
    fns = inputs.facts.functions
    assert fns["fx.Locks.Synced.bump"]["accesses"][0]["locks"] == ["monitor:fx.Locks.Synced"]
    run = fns["fx.Locks.Reentrant.start$anon@64:24.run"]["accesses"]
    assert all(a["locks"] == ["fx.Locks.Reentrant.lock"] for a in run)


def test_contexts_and_their_kinds(inputs):
    ctx = {c.id: c for c in inputs.facts.contexts}
    assert ctx["pool:fx.Pools.Single.bump"].workers == 1 and ctx["pool:fx.Pools.Single.bump"].handoff == "pool"
    assert ctx["pool:fx.Pools.Task.submit$lambda@14:25"].workers is None
    assert "thread:fx.Pools.Worker.run" in ctx
    assert ctx["caller"].kind == "caller" and "fx.Locks.Plain.get" in ctx["caller"].entries


def test_index_is_java_and_files_are_modules_of_their_package(inputs):
    ix = inputs.index
    assert ix.language == "java" and list(ix.modules) == ["fx", "fx2"]
    assert ix.dotted["src/main/java/fx/Locks.java"] == "fx.Locks"
    assert ix.symbols["fx.Locks.Plain.get"].kind == "method" and ix.symbols["fx.Locks"].kind == "class"


@pytest.mark.parametrize("state", ["Volatiles.Flag.x", "Volatiles.Published.x", "Volatiles.TwoSetters.x"])
def test_single_volatile_accesses_are_not_races(cands, state):
    # a volatile write happens-before every later read, and each access is atomic
    assert state not in cands


def test_a_volatile_read_then_write_still_pairs(cands):
    assert cands["Volatiles.Counter.x"].kind == "cross-context" and thread_paired(cands["Volatiles.Counter.x"])
    assert cands["Volatiles.Once.x"].kind == "caller-read-then-write"


def test_a_volatile_does_not_protect_the_contents(cands):
    c = cands["Volatiles.MapHolder.x"]
    # the item write reads the field first (``x.put`` loads ``x``): a read-then-write, so never volatile-safe
    assert c.kind == "cross-context" and thread_paired(c)


@pytest.mark.parametrize("state", ["LocalLocks.ReadWrite.x", "LocalLocks.Upgrade.x", "LocalLocks.Copy.x"])
def test_locks_through_locals_name_their_field(cands, state):
    # a local holding a lock field, or its read/write lock, is keyed by the field
    assert state not in cands


@pytest.mark.parametrize("state", ["LocalLocks.TwoFields.x", "LocalLocks.Mixed.x", "LocalLocks.Param.x"])
def test_locals_of_unknown_or_several_locks_keep_their_pairs(cands, state):
    assert state in cands and thread_paired(cands[state])


def _ctx_pairs(c):
    return {(a.context.split("$")[0], b.context.split("$")[0]) for a, b in c.pairs}


def test_an_owners_copy_against_the_users_object_is_a_sharing_question(cands):
    # the pool's thread reads its own copy; the caller sets the user's object
    c = cands["Owners.Config.x"]
    assert c.owner_only and c.depends_on_sharing and c.question and c.owners == ["fx.Owners.Pool.config"]
    assert c.score < cands["Locks.Plain.x"].score - 3


def test_two_owned_fields_of_different_sites_do_not_pair(cands):
    assert ("thread:fx.Owners.TwoOwned.readB", "thread:fx.Owners.TwoOwned.start") not in _ctx_pairs(cands["Owners.Other.x"])
    assert ("thread:fx.Owners.TwoOwned.start", "thread:fx.Owners.TwoOwned.readB") not in _ctx_pairs(cands["Owners.Other.x"])


@pytest.fixture(scope="module")
def build():
    from deixon_engine.facts.raw import _Build, _Raw
    from deixon_engine.index.java import extract
    return _Build(_Raw(extract(FIX), FIX))


def test_unknown_receivers_outside_the_caller_and_unowned_fields_stay_facts(build, cands):
    # the 6-pair sample keeps one pair per (function, line), so the kinds are read on the full raw accesses
    xs = build.raw["fx.Owners.Other.x"]
    loose = [x for x in xs if "Loose" in x[0].id and x[1]["rw"] == "write"]
    reader = [x for x in xs if x[0].id == "thread:fx.Owners.TwoOwned.readB"]
    assert loose and reader and all(build.pair_kind(x, y) == "hard" for x in loose for y in reader)
    c = cands["Owners.Box.x"]
    assert not c.owner_only and ("caller", "thread:fx.Owners.Unowned.start") in _ctx_pairs(c) | {
        (b, a) for a, b in _ctx_pairs(c)}


@pytest.mark.parametrize("state", ["Callbacks.Named.x", "Callbacks.Anon.x", "Callbacks.ViaLambda.x"])
def test_library_callbacks_run_in_a_callback_context(cands, state):
    # a Watcher / AsyncCallback (named, anonymous, or a lambda passed as one) runs on ZooKeeper's event thread
    c = cands[state]
    assert c.kind == "cross-context" and "callback:org.apache.zookeeper" in c.contexts


def test_a_synchronous_lambda_is_no_callback(cands, inputs):
    assert "Callbacks.Sync.x" not in cands
    assert not any("Sync" in q for c in inputs.facts.contexts if c.id.startswith("callback:") for q in c.entries)


def test_one_event_thread_per_library_package(cands):
    # both watchers run on one thread: no pair between two callback contexts
    assert not any(a.context.startswith("callback:") and b.context.startswith("callback:")
                   for a, b in cands["Callbacks.Two.x"].pairs)


def test_a_library_listener_by_name_is_a_callback(cands, inputs):
    assert "callback:org.example.events" in cands["Callbacks.OnChange.x"].contexts
    ctx = next(c for c in inputs.facts.contexts if c.id == "callback:org.example.events")
    assert any("structure+name" in e for e in ctx.evidence)


@pytest.mark.parametrize("state", ["Factories.GuavaMap.x", "Factories.KeySet.x"])
def test_factory_made_concurrent_collections_are_synchronised(cands, state):
    # Maps.newConcurrentMap(), ConcurrentHashMap.newKeySet() are concurrent collections
    assert state not in cands


def test_a_plain_factory_collection_still_pairs(cands):
    assert thread_paired(cands["Factories.PlainMap.x"])


def _kinds(build, state, ctx_part, writes=False):
    xs = build.raw[state]
    side = [x for x in xs if ctx_part in x[0].id and (not writes or x[1]["rw"] == "write")]
    caller = [x for x in xs if x[0].id == "caller" and (x[1]["rw"] == "write" or any(y[1]["rw"] == "write" for y in side))]
    return {build.pair_kind(x, y) for x in side for y in caller if "write" in (x[1]["rw"], y[1]["rw"])}


def test_a_fresh_local_iterator_never_pairs_with_another_context(build):
    # Itr it = deque.iterator() held in a local, never passed on: confined to the run that made it
    assert _kinds(build, "fx.Confined.Itr.x", "Locals.drain") == {None}


def test_a_field_from_a_library_interface_factory_is_owned(build):
    # source.iterator() on an Iterable reaches only Deque.iterator, which returns new: the field is owned
    assert _kinds(build, "fx.Confined.Itr.x", "Held.start") == {"escaped"}


@pytest.mark.parametrize("ctx", ["Escapes.start", "FromParam.start", "HeldShared.start"])
def test_escaping_unfresh_or_unowned_receivers_stay_hard(build, ctx):
    # the writes through the local itself (Escapes also reads through consume's parameter, which is hard anyway)
    assert _kinds(build, "fx.Confined.Itr.x", ctx, writes=True) == {"hard"}


def test_a_library_iterator_does_not_reach_project_iterators(build):
    # map.entrySet().iterator() is library-made; its next() runs no project Itr.next
    assert not any("LibraryIter" in x[0].id for x in build.raw["fx.Confined.Itr.x"])


@pytest.mark.parametrize("cls", ["ParamIter", "MixedIter"])
def test_an_iterator_of_unknown_or_mixed_origin_still_reaches_them(build, cls):
    assert any(cls in x[0].id and x[1]["rw"] == "write" for x in build.raw["fx.Confined.Itr.x"])


def test_an_element_a_library_method_returns_still_dispatches(build):
    # ref.get() may return a project Runnable, so task.run() still reaches Job2.run (unlike a library view)
    assert any("Weak" in x[0].id and x[1]["rw"] == "write" for x in build.raw["fx.Confined.Job2.y"])


def test_a_library_view_through_a_local_does_not_reach_project_iterators(build):
    # m = new HashMap<>() held in a local, assigned once: m.entrySet().iterator() is library-made
    assert not any("LocalLibraryIter" in x[0].id for x in build.raw["fx.Confined.Itr.x"])


@pytest.mark.parametrize("cls", ["TwiceAssignedIter", "ParamMapIter", "ParamShadowIter"])
def test_a_library_view_through_a_reassigned_or_parameter_local_still_reaches_them(build, cls):
    assert any(cls in x[0].id and x[1]["rw"] == "write" for x in build.raw["fx.Confined.Itr.x"])


def test_a_library_view_on_a_generic_local_does_not_reach_project_iterators(build):
    # m.entrySet().iterator() on a local TreeMap<Box<T>, String>: Set by the JDK's own return type
    xs = build.raw["fx.Confined.Itr.x"]
    assert not any("Gen.start$" in x[0].id for x in xs)
    assert any("Gen.startWith$" in x[0].id and x[1]["rw"] == "write" for x in xs)


def test_jdk_return_types_by_reflection(build):
    calls = [c for f in build.r.raw["functions"] if "Gen.start$lambda" in f["q"] for c in f["calls"]]
    assert {c["text"]: c["rtype"] for c in calls if c["status"] == "ext"}["m.entrySet().iterator()"] == "java.util.Set"
    first = [c for f in build.r.raw["functions"] if f["q"] == "fx.Confined.Gen.first" for c in f["calls"]]
    assert {c["text"]: c["rtype"] for c in first}["Arrays.stream(arr).iterator()"] is None   # overloads disagree


def test_a_field_records_its_declaration_line(build):
    # the line a field symbol (the index's members) points at
    c = build.r.classes["fx.LocalLocks.Copy"]
    lines = (FIX / c["file"]).read_text().splitlines()
    assert {f["name"]: "x" in lines[f["line"] - 1] for f in c["fields"]}["x"]



def test_each_lock_acquisition_records_where_it_is_released(build):
    # a synchronized block's body end, a synchronized method's end, a lock()'s matching unlock()
    acq = {q: f["acquires"] for q, f in build.r.fns.items()}
    (w,) = acq["fx.Held.Partial.work"]
    src = (FIX / build.r.fns["fx.Held.Partial.work"]["file"]).read_text().splitlines()
    assert w["lock"] == "fx.Held.Partial.m" and "synchronized (m)" in src[w["line"] - 1]
    assert src[w["end"] - 1].strip() == "}" and "y = 2;" in src[w["end"] - 2]
    synced = build.r.fns["fx.Locks.Synced.bump"]
    assert synced["acquires"][0]["end"] == synced["end"]
    lines = (FIX / build.r.fns["fx.Locks.Reentrant.get"]["file"]).read_text().splitlines()
    a = acq["fx.Locks.Reentrant.get"][0]
    assert ".lock()" in lines[a["line"] - 1] and ".unlock()" in lines[a["end"] - 1]


def _chain_kinds(build, state, ctx_part):
    """Pair kinds of the writes in contexts named ``ctx_part`` against every access of another thread context."""
    xs = build.raw[state]
    side = [x for x in xs if ctx_part in x[0].id and x[1]["rw"] == "write"]
    other = [y for y in xs if y[0].id != "caller" and ctx_part not in y[0].id]
    assert side and other
    return {build.pair_kind(x, y) for x in side for y in other}


@pytest.mark.parametrize("state, ctx", [("fx.Chains.B.w", "Chains.Fresh.start$"), ("fx.Chains.B.mode", "Chains.FreshAnon.start$"),
                                        ("fx.Chains.B.w", "Chains.FreshIface.start$")])
def test_a_fluent_chain_on_a_fresh_object_pairs_with_no_other_thread(build, state, ctx):
    # f.make().watch(x).go(): watch runs before go hands the object to the consumer; each thread builds its own
    assert _chain_kinds(build, state, ctx) == {None}


def test_two_threads_with_their_own_fresh_objects_do_not_pair(build):
    xs = [x for x in build.raw["fx.Chains.B.w"] if "Chains.Fresh.start$" in x[0].id]
    assert len({x[0].id for x in xs}) == 2 and {build.pair_kind(x, y) for x in xs for y in xs if x[0] is not y[0]} == {None}


@pytest.mark.parametrize("state, ctx", [("fx.Chains.B.w", "Chains.PublishedFirst.start$"), ("fx.Chains.B.w", "Chains.NotFresh.start$"),
                                        ("fx.Chains.B.w", "Chains.Kept.start$"), ("fx.Chains.B.mode", "Chains.NotFreshAnon.start$"),
                                        ("fx.Chains.B.w", "Chains.WritesAfter.start$"), ("fx.Chains.B.w", "Chains.Middle.start$")])
def test_a_chain_handed_off_first_unfresh_or_kept_still_pairs(build, state, ctx):
    assert "hard" in _chain_kinds(build, state, ctx)


def test_returns_self_and_publishes_self(build):
    f = build.r.fns
    assert f["fx.Chains.B.watch"]["returns_self"] and f["fx.Chains.B.mode"]["returns_self"]
    assert not f["fx.Chains.F.make"]["returns_self"] and not f["fx.Chains.B.go"]["returns_self"]
    assert f["fx.Chains.B.go"]["publishes_self"] and f["fx.Chains.B.goFirst"]["publishes_self"]
    assert not f["fx.Chains.B.watch"]["publishes_self"] and not f["fx.Chains.B.mode"]["publishes_self"]


def _ctx_states(build, ctx_part, state):
    return [x for x in build.raw.get(state, []) if ctx_part in x[0].id]


def test_a_private_parameter_takes_its_call_sites_values_and_narrows_dispatch(build):
    # drain(deque.iterator()) is its only call: it.next() reaches Itr.next, not every project Iterator's
    assert _ctx_states(build, "Drainer.start$", "fx.Params.Itr.x")
    assert not _ctx_states(build, "Drainer.start$", "fx.Params.Other.y")


@pytest.mark.parametrize("ctx", ["Drainer.startPublic$", "Drainer.startFeed$"])
def test_a_public_or_mixed_parameter_still_dispatches_to_every_implementer(build, ctx):
    # drainPublic is a caller entry (any iterator); drainMixed also takes feed's parameter (the caller reaches it)
    assert _ctx_states(build, ctx, "fx.Params.Other.y")


def test_a_field_stored_from_this_through_a_constructor_is_owned(build):
    # new Op(this) is Op's only construction: Op.t holds a Task, a project object (owned)
    assert build.sites["fx.Params.Op.t"] == frozenset({"class:fx.Params.Task"})
    side = [x for x in build.raw["fx.Params.Task.x"] if "Consumer.start$" in x[0].id]
    caller = [x for x in build.raw["fx.Params.Task.x"] if x[0].id == "caller" and x[2].endswith("Task.set")]
    assert side and caller and {build.pair_kind(x, y) for x in side for y in caller} == {"escaped"}


def test_a_field_also_stored_from_a_public_parameter_is_not_owned(build):
    assert build.sites["fx.Params.Op2.t"] is None


def test_a_local_holding_this_is_not_fresh(build):
    side = [x for x in build.raw["fx.Params.SelfLocal.v"] if "SelfLocal.start$" in x[0].id and x[1]["rw"] == "write"]
    caller = [x for x in build.raw["fx.Params.SelfLocal.v"] if x[0].id == "caller"]
    assert side and caller and "hard" in {build.pair_kind(x, y) for x in side for y in caller}


def test_a_class_site_meets_a_new_site_of_that_class(build):
    # Op.t holds some Task; Holder.mine holds a new Task: they may be one object
    a = [x for x in build.raw["fx.Params.Task.x"] if "Consumer.start$" in x[0].id]
    b = [x for x in build.raw["fx.Params.Task.x"] if "Holder.start$" in x[0].id]
    assert a and b and "hard" in {build.pair_kind(x, y) for x in a for y in b}


def test_narrowing_skips_library_made_values(build):
    # drainBoth gets the deque's iterator and a JDK ArrayList's: Itr.next only
    assert _ctx_states(build, "Drainer.startBoth$", "fx.Params.Itr.x")
    assert not _ctx_states(build, "Drainer.startBoth$", "fx.Params.Other.y")


def test_a_call_to_a_later_declared_method_of_the_same_class_resolves(build):
    # run() calls bump(), declared after it; the pass-1 method names, not the functions walked so far
    calls = {c["text"]: c for c in build.r.fns["fx.Later.run"]["calls"]}
    assert calls["bump(m)"]["status"] == "proj" and calls["bump(m)"]["targets"] == ["fx.Later.bump"]
    assert calls["notDeclaredAnywhere(m)"]["status"] == "unresolved"
    assert any(x[0].id.startswith("thread:") and x[2] == "fx.Later.bump" for x in build.raw["fx.Later.x"])


def test_super_names_the_base_even_when_declared_later(build):
    calls = {c["text"]: c for c in build.r.fns["fx.Later.Child.m"]["calls"]}
    assert calls["super.m(q)"]["targets"] == ["fx.Later.Base.m"]


def test_a_parameter_with_a_project_and_a_library_value_is_fresh(build):
    # drainBoth gets the deque's new Itr2 and a JDK list's iterator; the library-made value runs no project
    # method, so it does not stop the local being confined (as the iterator narrowing already skips it)
    r = build.r
    c = next(c for c in r.fns["fx.Params.Mixed2.drainBoth"]["calls"] if c.get("method") == "next")
    assert r.owner_of(c["recv"], "?") == {"fresh:fx.Params.Mixed2.drainBoth#it"}
    lib = next(c for c in r.fns["fx.Params.Mixed2.libOnly"]["calls"] if c.get("method") == "hasNext")
    assert not r.fresh(lib["recv"]["values"][0])           # only library-made values: not fresh, as before


def test_all_fresh_accesses_do_not_pair_within_a_context(cands):
    # every Itr2 a caller thread uses it built itself: no caller pair on Itr2.w
    assert "Params.Itr2.w" not in cands


def test_an_access_with_one_non_fresh_owner_still_pairs_within_a_context(cands):
    # Itr3.next is reached through a fresh local and through the field kept: the field's object is shared
    assert "Params.Itr3.v" in cands and cands["Params.Itr3.v"].kind.startswith("caller")


def test_a_locked_field_access_keeps_its_lock_beside_a_fresh_one(cands):
    # the caller's Itr4.u access is reached through kept (under m) and through a fresh local (unlocked): its
    # lockset is the kept node's, so it does not pair with the thread's access under m
    assert "Params.Itr4.u" not in cands


def test_an_unlocked_field_access_still_pairs_beside_a_locked_fresh_one(cands):
    # Mixed5: the caller's kept.next() is unlocked (the fresh use is the locked one): the pair with the thread stays
    assert "Params.Itr5.s" in cands and cands["Params.Itr5.s"].kind == "cross-context"


def _recv(build, fn, method):
    return next(c["recv"] for c in build.r.fns[fn]["calls"] if c.get("method") == method)


def test_a_lambda_captured_parameter_and_a_local_argument_reach_the_field(build):
    # drain's lambda captures drain's parameter; prune passes the local c = this.cfg
    r = build.r
    lam = next(q for q in r.fns if q.startswith("fx.Params.Owner.drain$lambda@"))
    assert _recv(build, lam, "isFlag")["values"] == ["param:fx.Params.Owner.drain#0"]
    assert next(c for c in r.fns["fx.Params.Owner.prune"]["calls"] if c.get("method") == "drain")["args"] \
        == ["field:fx.Params.Owner.cfg"]
    for fn, m in ((lam, "isFlag"), ("fx.Params.Owner.drain", "getLimit")):
        assert r.owner_of(_recv(build, fn, m), "?") == {"fx.Params.Owner.cfg"}


@pytest.mark.parametrize("state", ["fx.Params.Cfg.flag", "fx.Params.Cfg.limit"])
def test_the_callers_setter_meets_the_owned_copy_only_as_escaped(build, state):
    side = [x for x in build.raw[state] if "Owner.start$" in x[0].id]
    caller = [x for x in build.raw[state] if x[0].id == "caller" and x[1]["rw"] == "write"]
    assert side and caller and {build.pair_kind(x, y) for x in side for y in caller} == {"escaped"}


def test_an_anonymous_class_capture_and_a_twice_assigned_local_stay_unknown(build):
    r = build.r
    lam = next(q for q in r.fns if q.startswith("fx.Params.Owner.drainAnon$anon@") and "$lambda@" in q)
    assert r.owner_of(_recv(build, lam, "isFlag"), "?") == {"?"}
    assert next(c for c in r.fns["fx.Params.Owner.pruneTwice"]["calls"] if c.get("method") == "drainTwice")["args"] \
        == ["?"]
    assert r.owner_of(_recv(build, "fx.Params.Owner.drainTwice", "getLimit"), "?") == {"?"}


def _args(build, fn, method):
    return next(c["args"] for c in build.r.fns[fn]["calls"] if c.get("method") == method)


def test_a_captured_parameter_passed_as_an_argument_reaches_the_field(build):
    # drainVia's lambda passes its captured parameter on to limitOf
    r = build.r
    lam = next(q for q in r.fns if q.startswith("fx.Params.Owner.drainVia$lambda@"))
    assert _args(build, lam, "limitOf") == ["param:fx.Params.Owner.drainVia#0"]
    assert r.owner_of(_recv(build, "fx.Params.Owner.limitOf", "getLimit"), "?") == {"fx.Params.Owner.cfg"}


def test_a_captured_local_with_two_values_is_passed_as_unknown(build):
    lam = next(q for q in build.r.fns if q.startswith("fx.Params.Owner.drainMulti$lambda@"))
    assert _args(build, lam, "limitOfMulti") == ["?"]


def _census(build, cands):
    from deixon_engine.facts.raw import _index, _risk
    return {r["module"]: r for r in _risk(_index(build.r, FIX), cands, build)}


def test_the_census_prior_does_not_depend_on_the_candidates(build, inputs):
    # the prior is structural; counting candidates made every pairing pass rescale it
    assert _census(build, []) == _census(build, inputs.facts.candidates)


def test_the_census_counts_each_structural_reason(build):
    rs = _census(build, [])
    fx, fx2 = rs["fx"]["reasons"], rs["fx2"]["reasons"]
    assert fx2 == {"multi-writer state": 1}                 # fx2.Poke writes fx.Shared.v; fx writes it too
    assert fx["multi-writer state"] == 1 and fx["lock"] > 0 and fx["worker or consumer"] > 0
    assert fx["check-then-act"] > 0
    assert rs["fx2"]["score"] == 3


def test_a_locked_read_then_write_is_not_check_then_act(build):
    from deixon_engine.facts.raw import _check_then_act
    f = build.r.fns
    assert _check_then_act(f["fx.Volatiles.Counter.inc"]) == {"fx.Volatiles.Counter.x"}      # x++, no lock
    assert _check_then_act(f["fx.Shared.set"]) == set()                                       # a write, no read
    locked = [q for q, g in f.items() if g["acquires"] and any(a["rw"] == "write" and a["held"] for a in g["accesses"])
              and any(a["rw"] == "read" for a in g["accesses"])]
    assert locked and all(not any(a["held"] and a["state"] in _check_then_act(f[q]) for a in f[q]["accesses"]
                                  if a["rw"] == "write" and a["held"]) for q in locked)


def test_the_v0_fixture_yields_fact_rows(monkeypatch):
    """The per-language fixture is not empty: at least one fact row comes out of it."""
    monkeypatch.setenv("DX_JAVA_CACHE", "0")
    inp = java_inputs(FIX)
    assert inp.facts.functions, "the v0 fixture yielded no function fact rows"
    assert inp.facts.candidates, "the v0 fixture yielded no candidate fact rows"


def test_an_unparseable_file_is_reported_not_fatal(tmp_path, monkeypatch):
    """A malformed Java source is a per-file error row; the valid file still yields its facts."""
    root = tmp_path / "java_bad"
    root.mkdir()
    (root / "Bad.java").write_text("package p;\npublic class Bad { this is not java }\n")
    (root / "Good.java").write_text(
        "package p;\npublic class Good { public int f() { return 1; } }\n")
    monkeypatch.setenv("DX_JAVA_CACHE", "0")
    raw = extract(root)
    by_path = {f["path"]: f["error"] for f in raw["files"]}
    assert by_path["Bad.java"] and by_path["Good.java"] is None
    assert "p.Good.f" in {f["q"] for f in raw["functions"]}


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "fixture-emptied-of-its-facts": (
        "index/java.py",
        '    return java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                 err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n',
        '    raw = java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n    return {**raw, "functions": [], "classes": [], "starts": []}   # mutation: the fixture\'s facts are emptied\n',
        "test_the_v0_fixture_yields_fact_rows",
    ),
    "unparseable-file-raised-as-fatal": (
        "index/java.py",
        '    return java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                 err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n',
        '    raw = java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n    if any(f.get("error") for f in raw.get("files", [])):\n        raise JavaError(next(f["error"] for f in raw["files"] if f.get("error")))\n    return raw\n',
        "test_an_unparseable_file_is_reported_not_fatal",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"fixture-emptied-of-its-facts", "unparseable-file-raised-as-fatal"}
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
