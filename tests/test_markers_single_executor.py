"""Single-executor confinement: demote iff every access runs only on one single-thread executor."""

from types import SimpleNamespace

from deixon_engine.survey.markers import build_thread_roles, mark

POOL = "pool:fx.W.task"
EXEC = "fx.W.exec"


def _p(**kw):
    d = dict(properties=["lost update"], state=["fx.C.x"], functions=["fx.C.a", "fx.C.b"],
             writers={"fx.C.x": ["fx.C.a"]}, contexts=[], cycle_pairs=[])
    d.update(kw)
    return SimpleNamespace(**d)


def _fns(rws=("write", "read"), accesses=None):
    out = {}
    for q, rw in zip(("fx.C.a", "fx.C.b"), rws):
        out[q] = {"entry_locks": [], "accesses": accesses or [
            {"state": "fx.C.x", "rw": rw, "locks": [], "locks_with_entry": []}], "calls": []}
    return out


def _roles(reaching, single=(POOL,)):
    return {"reaching": reaching, "single": set(single),
            "state_fns": {"fx.C.x": {"fx.C.a", "fx.C.b"}}}


def test_confined_to_one_single_executor_demotes():
    roles = _roles({"fx.C.a": [POOL], "fx.C.b": [POOL]})
    m, a = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" in m and any("exec" in x or "single" in x for x in a)


def test_split_across_two_executors_silent():
    roles = _roles({"fx.C.a": [POOL], "fx.C.b": ["pool:fx.W.other"]}, single=(POOL, "pool:fx.W.other"))
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_caller_reachable_silent():
    roles = _roles({"fx.C.a": [POOL], "fx.C.b": [POOL, "caller"]})
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_multi_worker_pool_silent():
    roles = _roles({"fx.C.a": [POOL], "fx.C.b": [POOL]}, single=())
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_callback_poisoned_silent():
    roles = _roles({"fx.C.a": [POOL], "fx.C.b": [POOL, "callback:java.util"]})
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_unreached_fn_silent():
    roles = _roles({"fx.C.a": [POOL]})
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_no_recorded_access_silent():
    roles = {"reaching": {"fx.C.a": [POOL], "fx.C.b": [POOL]}, "single": {POOL}, "state_fns": {}}
    m, _ = mark(_p(), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_partially_unrecorded_state_silent():
    roles = {"reaching": {"fx.C.a": [POOL], "fx.C.b": [POOL]}, "single": {POOL},
             "state_fns": {"fx.C.x": {"fx.C.a", "fx.C.b"}}}
    m, _ = mark(_p(state=["fx.C.x", "fx.C.y"]), _fns(), {}, thread_roles=roles)
    assert "SINGLE-EXECUTOR" not in m


def test_no_roles_silent():
    m, _ = mark(_p(), _fns(), {})
    assert "SINGLE-EXECUTOR" not in m


class _Facts:
    def __init__(self, contexts, derived):
        self.contexts = contexts
        self._derived = derived


def _ctx(cid, workers=None):
    return SimpleNamespace(id=cid, kind="pool", workers=workers)


def test_build_thread_roles_construction_init_included():
    fns = _fns()
    fns["fx.W.<init>"] = {"entry_locks": [], "accesses": [
        {"state": EXEC, "rw": "write", "locks": [], "locks_with_entry": [],
         "via": "construction", "line": 10}], "calls": []}
    facts = _Facts(
        [_ctx(POOL, 1), _ctx("pool:fx.W.multi", None), SimpleNamespace(id="caller", kind="caller", workers=None)],
        {"function_contexts": {"fx.C.a": [POOL], "fx.C.b": [POOL]},
         "handoffs": {"fx.W.boot": [{"contexts": [POOL], "executor": EXEC},
                                    {"contexts": ["pool:fx.W.multi"], "executor": "fx.W.mexec"}]}})
    roles = build_thread_roles(facts, fns)
    assert roles["single"] == {POOL}
    assert roles["state_fns"]["fx.C.x"] == {"fx.C.a", "fx.C.b"}


def test_build_thread_roles_unseen_init_excluded():
    fns = _fns()
    facts = _Facts(
        [_ctx(POOL, 1)],
        {"function_contexts": {"fx.C.a": [POOL], "fx.C.b": [POOL]},
         "handoffs": {"fx.W.boot": [{"contexts": [POOL], "executor": EXEC}]}})
    assert build_thread_roles(facts, fns)["single"] == set()


def test_build_thread_roles_two_line_construction_excluded():
    fns = _fns()
    fns["fx.W.<init>"] = {"entry_locks": [], "accesses": [
        {"state": EXEC, "rw": "write", "locks": [], "locks_with_entry": [],
         "via": "construction", "line": 10},
        {"state": EXEC, "rw": "write", "locks": [], "locks_with_entry": [],
         "via": "construction", "line": 20}], "calls": []}
    facts = _Facts(
        [_ctx(POOL, 1)],
        {"function_contexts": {"fx.C.a": [POOL], "fx.C.b": [POOL]},
         "handoffs": {"fx.W.boot": [{"contexts": [POOL], "executor": EXEC}]}})
    assert build_thread_roles(facts, fns)["single"] == set()


def test_build_thread_roles_reassigned_executor_excluded():
    fns = _fns()
    fns["fx.C.c"] = {"entry_locks": [], "accesses": [
        {"state": EXEC, "rw": "write", "locks": [], "locks_with_entry": []}], "calls": []}
    facts = _Facts(
        [_ctx(POOL, 1)],
        {"function_contexts": {"fx.C.a": [POOL], "fx.C.b": [POOL]},
         "handoffs": {"fx.W.boot": [{"contexts": [POOL], "executor": EXEC}]}})
    assert build_thread_roles(facts, fns)["single"] == set()


def test_build_thread_roles_missing_handoff_info_excluded():
    fns = _fns()
    facts = _Facts(
        [_ctx(POOL, 1)],
        {"function_contexts": {"fx.C.a": [POOL], "fx.C.b": [POOL]},
         "handoffs": {"fx.W.boot": [{"contexts": [POOL]}]}})
    assert build_thread_roles(facts, fns)["single"] == set()


def test_build_thread_roles_no_derived_is_none():
    assert build_thread_roles(SimpleNamespace(), _fns()) is None
