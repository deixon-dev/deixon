"""Periodic-task-seriality marker: demote iff every state is touched only by one scheduled-once task."""

from types import SimpleNamespace

from deixon_engine.survey.markers import build_serial_tasks, mark

TASK = "fx.W.HouseKeeper.run"


def _p(**kw):
    d = dict(properties=["lost update"], state=["fx.W.previous"], functions=[TASK],
             writers={"fx.W.previous": [TASK]}, contexts=[], cycle_pairs=[])
    d.update(kw)
    return SimpleNamespace(**d)


def _acc(fn, rw="read", via="attribute", static=False):
    return (fn, {"state": "fx.W.previous", "rw": rw, "locks": [], "locks_with_entry": [],
                 "final": False, "via": via, "static": static})


def _fns(*fn_accs):
    out = {}
    for q, accs in fn_accs:
        out.setdefault(q, {"entry_locks": [], "accesses": [], "calls": []})["accesses"].extend(accs)
    return out


def _facts(reaching=None, handoffs=None):
    return SimpleNamespace(contexts=[],
                           _derived={"function_contexts": reaching or {},
                                     "handoffs": handoffs or {}})


def _hands(task=TASK, starter="fx.W.<init>", api="scheduleWithFixedDelay"):
    return {starter: [{"targets": [task], "api": api, "contexts": ["pool:x"]}]}


def test_serial_task_demotes():
    acc = _acc(TASK, "write")[1]
    fns = _fns((TASK, [acc, _acc(TASK, "read")[1]]),
               ("fx.W.<init>", [dict(_acc(TASK, "write")[1], via="construction")]))
    callers = {TASK: set(), "fx.W.<init>": set()}
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands()), fns, callers)
    assert st == {"fx.W.previous": True}
    m, a = mark(_p(), fns, {}, serial_task=st)
    assert "SERIAL-TASK" in m and any("serial" in x or "periodic" in x for x in a)


def test_static_state_silent():
    fns = _fns((TASK, [dict(_acc(TASK, "write")[1], static=True)]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands()), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_second_accessor_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]), ("fx.W.other", [_acc(TASK, "read")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands()), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_in_repo_caller_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands()), fns, {TASK: {"fx.W.main"}})
    assert st == {"fx.W.previous": False}


def test_caller_reached_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x", "caller"]}, _hands()), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_two_schedules_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    hands = dict(_hands())
    hands["fx.W.again"] = [{"targets": [TASK], "api": "scheduleWithFixedDelay", "contexts": ["pool:y"]}]
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, hands), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_non_init_schedule_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands(starter="fx.W.boot")), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_wrong_api_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands(api="submit")), fns, {TASK: set()})
    assert st == {"fx.W.previous": False}


def test_deadlock_framing_silent():
    fns = _fns((TASK, [_acc(TASK, "write")[1]]))
    st = build_serial_tasks(_facts({TASK: ["pool:x"]}, _hands()), fns, {TASK: set()})
    m, _ = mark(_p(properties=["deadlock freedom"]), fns, {}, serial_task=st)
    assert "SERIAL-TASK" not in m


def test_no_param_silent():
    m, _ = mark(_p(), _fns((TASK, [_acc(TASK, "write")[1]])), {})
    assert "SERIAL-TASK" not in m


def test_missing_facts_is_empty():
    assert build_serial_tasks(SimpleNamespace(), {}, {}) == {}
