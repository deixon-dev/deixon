"""Kind labels say what the code needs — one thread, or two.

Kind mismatches came in two patterns: schedule-dependent failures that need no mid-call
switch were labelled ``deterministic`` ("fails in every serial order") or ``ordering``
while they are races; and a failure exhibited
single-threaded was labelled ``ordering`` instead of ``deterministic``. Kinds describe
model serial orders no longer: a failure needing two threads is a ``race`` — by a switch inside
a call, by its schedule of whole calls, or in every whole-call order — and ``deterministic``
means shown single-threaded. ``ordering`` survives only for tasks of one event loop.

The re-checks themselves are pinned where they live (``test_kind_381a`` for the model's
single-mover run, ``test_repro_kinds``/``test_repro_controls``/``test_repro_isolation`` for the
serial orders, ``test_confirm_2a9a`` for loops). These tests pin the new labels in words and
the finding a schedule-dependent static confirmation makes.
"""

import json

from deixon_engine.repro import FindingLog, every_order_fails_label, scheduling_label


def test_a_schedule_dependent_race_says_which_order_failed_and_which_held():
    assert scheduling_label(["b", "a"], ["a", "b"], "serial, sorted thread names: a, b") == (
        "race: whole calls in order b, a fail while order a, b holds; "
        "no thread switch inside a call is needed")


def test_a_schedule_dependent_race_with_no_passing_order_names_the_control():
    assert scheduling_label(["setter", "waiter"], None, "the model's completing schedule") == (
        "race: whole calls in order setter, waiter fail while the control (the model's completing "
        "schedule) holds; no thread switch inside a call is needed")


def test_an_every_order_fails_race_says_two_threads_still_take_part():
    assert every_order_fails_label(["caller", "net"], 2, "serial, sorted thread names: caller, net",
                                   "wrong in every order") == (
        "race: fails in every serial order of whole calls (2 run) and in the counterexample's "
        "interleaving (the control, serial, sorted thread names: caller, net, did not hold: wrong in "
        "every order); it still needs threads caller, net")


def test_a_scheduling_race_confirmation_reports_a_bug_with_its_failing_order(tmp_path):
    d = tmp_path / ".deixon"
    d.mkdir()
    with (d / "confirmations.jsonl").open("a") as fh:
        fh.write(json.dumps({"id": "s1", "verdict": "confirmed", "schedule": [["1", "a"], ["2", "b"]],
                             "reasons": [], "assumptions": [], "not_checked": [], "runtime": "unknown",
                             "kind": "race", "kind_reason": "race: ... no thread switch inside a call",
                             "kind_order": ["2", "1"]}) + "\n")
    log = FindingLog(tmp_path)
    f = log.report(title="t", status="bug", subject="S", property="P", catalogue="atomicity",
                   confirmation_id="s1")
    assert f["kind"] == "race" and f["failing_order"] == ["2", "1"]
    assert f["kind_label"] == ("race: whole calls in order 2, 1 fail; no thread switch inside a call is "
                               "needed, but one thread alone does not reach it")


def test_a_switch_needing_race_confirmation_keeps_the_static_race_label(tmp_path):
    d = tmp_path / ".deixon"
    d.mkdir()
    with (d / "confirmations.jsonl").open("a") as fh:
        fh.write(json.dumps({"id": "r1", "verdict": "confirmed", "schedule": [["1", "a"], ["2", "b"]],
                             "reasons": [], "assumptions": [], "not_checked": [], "runtime": "unknown",
                             "kind": "race", "kind_reason": "race: ... needs a thread switch inside a call",
                             "kind_order": []}) + "\n")
    log = FindingLog(tmp_path)
    f = log.report(title="t", status="bug", subject="S", property="P", catalogue="atomicity",
                   confirmation_id="r1")
    assert f["kind"] == "race" and "failing_order" not in f
    assert f["kind_label"].startswith("race: fails only when a thread switch happens inside a call")
