"""Static confirmation where the code and the model place an access differently (src/deixon_engine/confirm.py).

Every case runs real TLC on a spec over tests/fixtures/confirm/fixapp, whose code is never imported
or run. Each pins one fix:

    pause window  Gate.offer: the early-return arm writes the checked state (as a future's
                  ``set_exception(...); return`` does). The window starts at the check, the last access the
                  thread can go on from to its next step, so it is refuted under the GIL, not uncertain.
    early write   Pool.stop pops a worker on the line before the ``worker.join()`` its Reap step is
                  anchored at. That is the model's order when no other thread's step
                  in between touches the workers (Pool: the ticker beats), and a mismatch when one does
                  (Grow: the ticker grows the pool).
"""

import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).resolve().parent / "fixtures" / "confirm" / "fixapp"

# Pool with the ticker growing the pool (it touches workers) instead of beating
GROW = [("\\* @code Pool._beat\nBeat(t) == /\\ pc[t] = \"beat\"", "\\* @code Pool._grow\nGrow(t) == /\\ pc[t] = \"grow\""),
        ("/\\ beats' = beats + 1\n           /\\ pc' = [pc EXCEPT ![t] = \"done\"]\n"
         "           /\\ UNCHANGED <<running, workers>>",
         "/\\ workers' = workers + 1\n           /\\ pc' = [pc EXCEPT ![t] = \"done\"]\n"
         "           /\\ UNCHANGED <<running, beats>>"),
        ("ELSE \"beat\"", "ELSE \"grow\""),
        ("Halt(t) \\/ Beat(t) \\/ Reap(t)", "Halt(t) \\/ Grow(t) \\/ Reap(t)")]


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("confirm_fixes") / "fixapp"
    shutil.copytree(FIX, root)
    d = root / "fixapp" / ".deixon"
    text = (d / "Pool.tla").read_text().replace("MODULE Pool", "MODULE Grow")
    for a, b in GROW:
        assert a in text, a
        text = text.replace(a, b)
    (d / "Grow.tla").write_text(text)
    (d / "Grow.cfg").write_text((d / "Pool.cfg").read_text())
    pts = (d / "Pool.points.json").read_text()
    old = '"beat": {"file": "fixapp/gates.py", "fragment": "self.beats += 1", "within": "Pool._beat"}'
    assert old in pts
    (d / "Grow.points.json").write_text(pts.replace(
        old, '"grow": {"file": "fixapp/gates.py", "fragment": "self.workers.append(object())", "within": "Pool._grow"}'))
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name, runtime):
    d = app / "fixapp" / ".deixon"
    _, run, _ = check_module_spec(index, ("fixapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime, facts=facts)


def line_of(needle: str) -> int:
    return next(i for i, l in enumerate((FIX / "fixapp" / "gates.py").read_text().splitlines(), 1) if needle in l)


def test_the_fixture_code_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Gate", "cpython-gil")
    assert not [m for m in sys.modules if m == "fixapp" or m.startswith("fixapp.")]


# ----------------------------------------------------------------------------- the pause window

def test_a_write_on_an_early_return_arm_does_not_start_the_pause_window(app, index, facts):
    c = confirm(app, index, facts, "Gate", "cpython-gil")
    assert c.violated == "NothingQueuedWhenClosed"
    assert c.schedule == [["a", "check"], ["b", "close"], ["a", "act"]]
    # the arm's `self._reject()` has no path to the append: the window runs from the check to the
    # append, with no switch point in between under the GIL. The refutation policy: the window's second
    # access is a C call (``self.queue.append``), so a static reading alone no longer refutes it: uncertain
    # (was refuted). The window judged is still the check to the append, never the early-return arm.
    pre = next(p for p in c.preemptions if p.thread == "a" and p.step == "check")
    [sw] = [x for x in pre.checks if x.kind == "switch"]
    assert sw.status == "uncertain" and "no switch point" in sw.reason and "no path" not in sw.reason
    assert "second access is a C call" in sw.reason and "append" in sw.reason
    assert c.verdict != "refuted" and not any("no path" in u for u in c.uncertain)
    # the window it judged: the check to the append, both in Gate.offer
    fq = "fixapp.gates.Gate.offer"
    assert facts.switch_window(fq, line_of('if self.state == "closed"'), line_of("self.queue.append(item)"),
                               "threads")[0] is False
    assert facts.switch_window(fq, line_of("self._reject()"), line_of("self.queue.append(item)"),
                               "threads") == (None, "no path from the first access to the second in one iteration")
    # free-threaded, the same schedule is real
    assert confirm(app, index, facts, "Gate", "cpython-free-threaded").verdict == "confirmed"


# ----------------------------------------------------------------------------- the early write

def test_a_write_just_before_the_steps_anchor_is_the_models_order_when_nobody_touches_it_between(app, index, facts):
    c = confirm(app, index, facts, "Pool", "cpython-free-threaded")
    assert c.schedule == [["a", "halt"], ["b", "beat"], ["a", "reap"]]
    eff = {(e.detail.get("step"), e.detail.get("variable")): e for e in c.effects}
    reap = eff[(2, "workers")]
    assert reap.status == "pass" and reap.detail.get("early") is True
    assert "just before this step's anchor" in reap.reason and "fixapp.gates.Pool.workers" in reap.reason
    assert any(a.startswith("workers: written just before its step's anchor") for a in c.assumptions)
    assert c.verdict != "mismatch" and not [e for e in c.effects if e.status == "mismatch"]
    assert c.verdict == "confirmed"


def test_a_write_just_before_the_anchor_is_a_mismatch_when_another_thread_touches_it_between(app, index, facts):
    c = confirm(app, index, facts, "Grow", "cpython-free-threaded")
    assert c.schedule == [["a", "halt"], ["b", "grow"], ["a", "reap"]]
    bad = [e for e in c.effects if e.status == "mismatch"]
    assert len(bad) == 1 and bad[0].detail == {"step": 2, "variable": "workers"}
    assert bad[0].reason.startswith("abstraction mismatch") and "order differs" in bad[0].reason
    assert "step 1 (b grow)" in bad[0].reason
    assert c.verdict == "mismatch" and c.reasons[0].startswith("abstraction mismatch")
    assert not any("written just before its step's anchor" in a for a in c.assumptions)


def test_one_code_write_is_not_credited_to_two_model_steps(app, index, facts, tmp_path):
    """Halt and Reap both write `workers` in the model, but the code pops once (in Halt's region):
    crediting that pop to Reap too would count one write twice."""
    d = app / "fixapp" / ".deixon"
    t = (d / "Pool.tla").read_text().replace("MODULE Pool", "MODULE Twice")
    a = "/\\ running' = FALSE\n           /\\ pc' = [pc EXCEPT ![t] = \"reap\"]\n           /\\ UNCHANGED <<workers, beats>>"
    assert a in t
    t = t.replace(a, "/\\ running' = FALSE\n           /\\ workers' = workers - 1\n           /\\ pc' = [pc EXCEPT ![t] = \"reap\"]\n"
                     "           /\\ UNCHANGED beats").replace("workers = 1", "workers = 2")
    (d / "Twice.tla").write_text(t)
    shutil.copyfile(d / "Pool.cfg", d / "Twice.cfg")
    shutil.copyfile(d / "Pool.points.json", d / "Twice.points.json")
    c = confirm(app, build_index(app), concurrency_facts(build_index(app)), "Twice", "cpython-free-threaded")
    assert c.verdict == "mismatch"
    assert not any(e.detail.get("early") for e in c.effects)


def test_an_earlier_write_is_not_credited_when_a_step_in_between_has_no_location(app, index, facts):
    """If another thread's step between the two has no code location, nobody can say it left the state
    alone: the early write is uncertain, not a pass."""
    import json
    d = app / "fixapp" / ".deixon"
    (d / "Blind.tla").write_text((d / "Pool.tla").read_text().replace("MODULE Pool", "MODULE Blind"))
    shutil.copyfile(d / "Pool.cfg", d / "Blind.cfg")
    pts = json.loads((d / "Pool.points.json").read_text())
    pts.pop("beat")
    (d / "Blind.points.json").write_text(json.dumps(pts))
    c = confirm(app, build_index(app), concurrency_facts(build_index(app)), "Blind", "cpython-free-threaded")
    eff = {(e.detail.get("step"), e.detail.get("variable")): e for e in c.effects}
    reap = eff[(2, "workers")]
    assert reap.status == "uncertain" and "has no location" in reap.reason
    assert c.verdict != "confirmed"
