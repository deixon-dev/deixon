"""Kind labels from located actions, with confidence.

Confirmed-GIL races carried ``undetermined`` because any
unlocated action (or pc-self-loop step) anywhere in the spec forces it. Two
changes in ``confirm.py``'s whole-calls kind check:

1. ``_call_boundaries`` no longer bails when an action has readable labels
   but no location in a project function (an adversarial ``@origin agent``
   action such as ``BgCallbackReentrant``, unlocated by design): labels such
   an action touches are ambiguous (taken both ways by the strict/permissive
   re-checks), never inside a call. Truly unreadable actions (pc assigned in
   a form whose labels cannot be read, pc moved with no top-level guard)
   still bail, as before.
2. When the attribution re-check fails (a step of the model moves no pc but
   changes state, e.g. a self-loop store), the violating behavior itself is
   consulted: if every step of it moves some thread's pc, the failure needs
   a thread switch inside a call — a race, qualified by the confidence
   caveat in its reason. A violating behavior that itself uses
   pc-stationary steps stays ``undetermined``.

These tests pin the boundary classification and the trace scan without TLC;
``tests/test_r124_replay.py`` replays four recorded calls with real TLC."""

from types import SimpleNamespace

from deixon_engine.confirm import _call_boundaries


def _mod(defs):
    return SimpleNamespace(definitions={n: SimpleNamespace(body=b) for n, b in defs.items()})


def _run(*pcs):
    return SimpleNamespace(trace=[SimpleNamespace(values={"pc": p, "x": "0"}) for p in pcs])


def _related(a, b):
    return a == b  # faithful core of confirm's related: == first, so None == None


ACT_A = 'A ==\n    /\\ pc[t] = "L1"\n    /\\ pc\' = [pc EXCEPT ![t] = "L2"]\n    /\\ UNCHANGED x'
ACT_B = 'B ==\n    /\\ pc[t] = "L2"\n    /\\ pc\' = [pc EXCEPT ![t] = "L3"]\n    /\\ UNCHANGED x'
ACT_C = 'C ==\n    /\\ pc[t] = "L2"\n    /\\ pc\' = [pc EXCEPT ![t] = "L3"]\n    /\\ UNCHANGED x'


def test_unlocated_action_labels_are_ambiguous_not_fatal():
    mod = _mod({"A": ACT_A, "B": ACT_B})
    cb = _call_boundaries(mod, _run('<<"L1">>'), "pc", {"A": "f"}, _related)
    assert not isinstance(cb, str), cb
    mid, bound, amb, unlocated = cb
    assert "L2" in amb and "L2" not in mid
    assert unlocated == {"B": ["L2", "L3"]}


def test_unlocated_only_labels_are_ambiguous_not_mid():
    u1 = 'U1 ==\n    /\\ pc[t] = "L4"\n    /\\ pc\' = [pc EXCEPT ![t] = "L5"]\n    /\\ UNCHANGED x'
    u2 = 'U2 ==\n    /\\ pc[t] = "L5"\n    /\\ pc\' = [pc EXCEPT ![t] = "L6"]\n    /\\ UNCHANGED x'
    mod = _mod({"A": ACT_A, "U1": u1, "U2": u2})
    cb = _call_boundaries(mod, _run('<<"L1">>'), "pc", {"A": "f"}, _related)
    mid, bound, amb, unlocated = cb
    assert "L5" in amb and "L5" not in mid   # None == None must not make it inside
    assert unlocated == {"U1": ["L4", "L5"], "U2": ["L5", "L6"]}


def test_unlocated_boundary_label_stays_boundary():
    mod = _mod({"A": ACT_A, "B": ACT_B})
    cb = _call_boundaries(mod, _run('<<"L1">>'), "pc", {"A": "f"}, _related)
    mid, bound, amb, unlocated = cb
    assert "L3" in bound           # entered by B, left by nothing
    assert "L1" in bound           # initial


def test_located_classification_unchanged():
    mod = _mod({"A": ACT_A, "C": ACT_C})
    cb = _call_boundaries(mod, _run('<<"L1">>'), "pc", {"A": "f", "C": "f"}, _related)
    mid, bound, amb, unlocated = cb
    assert "L2" in mid and not amb and not unlocated


def test_unrelated_functions_stay_ambiguous():
    mod = _mod({"A": ACT_A, "C": ACT_C})
    cb = _call_boundaries(mod, _run('<<"L1">>'), "pc", {"A": "f", "C": "g"}, _related)
    mid, bound, amb, unlocated = cb
    assert "L2" in amb and "L2" not in mid and not unlocated


def test_unreadable_pc_form_still_bails():
    bad = 'D ==\n    /\\ pc[t] = "L1"\n    /\\ pc\' = F(pc)\n    /\\ UNCHANGED x'
    cb = _call_boundaries(_mod({"D": bad}), _run('<<"L1">>'), "pc", {"D": "f"}, _related)
    assert isinstance(cb, str) and "cannot be read" in cb


def test_unguarded_pc_move_still_bails():
    bad = 'D ==\n    /\\ x > 0\n    /\\ pc\' = [pc EXCEPT ![t] = "L2"]\n    /\\ UNCHANGED x'
    cb = _call_boundaries(_mod({"D": bad}), _run('<<"L1">>'), "pc", {"D": "f"}, _related)
    assert isinstance(cb, str) and "no top-level guard" in cb


# ---------------------------------------------------------------- trace scan (Fix B)

def _st(*states):
    return SimpleNamespace(trace=[SimpleNamespace(values=dict(s)) for s in states])


def test_stationary_changing_step_detected():
    from deixon_engine.confirm import _trace_stationary
    run = _st({"pc": '<<"a">>', "x": "1"}, {"pc": '<<"a">>', "x": "2"})
    assert _trace_stationary(run, "pc") == [1]


def test_all_moving_trace_clean():
    from deixon_engine.confirm import _trace_stationary
    run = _st({"pc": '<<"a">>', "x": "1"}, {"pc": '<<"b">>', "x": "1"})
    assert _trace_stationary(run, "pc") == []


def test_pure_stutter_clean():
    from deixon_engine.confirm import _trace_stationary
    run = _st({"pc": '<<"a">>', "x": "1"}, {"pc": '<<"a">>', "x": "1"})
    assert _trace_stationary(run, "pc") == []


def test_later_stationary_step_indexed():
    from deixon_engine.confirm import _trace_stationary
    run = _st({"pc": '<<"a">>', "x": "1"}, {"pc": '<<"b">>', "x": "1"},
              {"pc": '<<"b">>', "x": "9"})
    assert _trace_stationary(run, "pc") == [2]


def _tagged_mod(defs):
    from types import SimpleNamespace
    return SimpleNamespace(definitions={n: SimpleNamespace(body=b, tags=SimpleNamespace(saturation=False))
                                        for n, b in defs.items()})


SELFLOOP = 'S ==\n    /\\ pc[t] = "L1"\n    /\\ pc\' = [pc EXCEPT ![t] = "L1"]\n    /\\ x\' = x + 1'
STUTTER = 'T ==\n    /\\ pc[t] = "L2"\n    /\\ pc\' = pc\n    /\\ x\' = x + 1'


def test_stationary_labels_self_loop_and_stutter():
    from deixon_engine.confirm import _stationary_labels
    mod = _tagged_mod({"S": SELFLOOP, "T": STUTTER, "A": ACT_A})
    assert _stationary_labels(mod, "pc") == {"L1", "L2"}


def test_unknown_changers_skips_init_next_and_clean():
    from deixon_engine.confirm import _unknown_changers
    mod = _tagged_mod({"Init": 'Init == /\\ pc = [t \\in 1..2 |-> "L1"]\n    /\\ x = 0',
                       "Next": "Next == \\/ A \\/ S",
                       "Inv": "Inv == x >= 0",
                       "Tick": "Tick == x' = x + 1"})
    assert _unknown_changers(mod, "pc") == ["Tick"]


def test_step_ok_other_thread_stationary():
    from deixon_engine.confirm import _step_ok
    assert _step_ok({"1": "mid", "2": "loop"}, {"mid"}, {"loop"}) is True
    assert _step_ok({"1": "mid", "2": "loop"}, {"mid"}, {"loop", "mid"}) is False
    assert _step_ok({"1": "mid"}, {"mid"}, {"loop"}) is False
