"""Static confirmation of a deadlock counterexample on Java."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries

ROOT = Path(__file__).parent / "fixtures" / "java" / "deadlock"
FILE = "src/main/java/dl/Deadlocks.java"


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _order_spec(cls: str, outer_a: str, inner_b: str, outer_b: str, inner_a: str) -> str:
    """Thread x takes a then b in ``ab``; thread y takes b then a in ``ba``: the lock-order deadlock."""
    def act(name, me, frm, to, lock, frag, fn):
        other = "ob" if lock == "oa" else "oa"
        # the outer step takes its lock; the inner one takes the other, runs, and leaves both
        effect = (f"{lock}' = \"{me}\" /\\ UNCHANGED {other}" if to != "done" else
                  f"{lock}' = \"none\" /\\ {other}' = \"none\"")
        return (f"\\* @code dl.Deadlocks.{cls}.{fn}\n"
                f"\\* @at {FILE}: \"{frag}\" within Deadlocks.{cls}.{fn}\n"
                f"{name} == pc[\"{me}\"] = \"{frm}\" /\\ {lock} = \"none\" /\\ {effect}\n"
                f"    /\\ pc' = [pc EXCEPT ![\"{me}\"] = \"{to}\"]\n")
    return f"""---- MODULE {cls}Deadlock ----
VARIABLES
    \\* @code dl.Deadlocks.{cls}.a
    oa,
    \\* @code dl.Deadlocks.{cls}.b
    ob,
    pc
vars == <<oa, ob, pc>>
Init == oa = "none" /\\ ob = "none" /\\ pc = [t \\in {{"x", "y"}} |-> IF t = "x" THEN "abouter" ELSE "baouter"]
{act("AbOuter", "x", "abouter", "abinner", "oa", outer_a, "ab")}
{act("AbInner", "x", "abinner", "done", "ob", inner_b, "ab")}
{act("BaOuter", "y", "baouter", "bainner", "ob", outer_b, "ba")}
{act("BaInner", "y", "bainner", "done", "oa", inner_a, "ba")}
Done == pc["x"] = "done" /\\ pc["y"] = "done" /\\ UNCHANGED vars
Next == AbOuter \\/ AbInner \\/ BaOuter \\/ BaInner \\/ Done
TypeOK == oa \\in {{"none", "x", "y"}} /\\ ob \\in {{"none", "x", "y"}}
====
"""


def _confirm(q, tmp_path, name, text):
    spec, cfg = tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "deadlock", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


def test_two_monitors_taken_in_opposite_orders_are_a_confirmed_deadlock(q, tmp_path):
    c = _confirm(q, tmp_path, "OrderDeadlock", _order_spec("Order", "synchronized (a) {", "synchronized (b) {",
                                                           "synchronized (b) {", "synchronized (a) {"))
    assert c.verdict == "confirmed", (c.verdict, c.reasons)


def test_the_same_orders_with_a_trylock_inside_are_uncertain(q, tmp_path):
    c = _confirm(q, tmp_path, "TryDeadlock", _order_spec("Try", "a.lock();", "if (b.tryLock()) {",
                                                         "b.lock();", "if (a.tryLock()) {"))
    assert c.verdict == "uncertain" and any("makes no blocking call" in r for r in c.reasons)


def _waits_spec(threads: dict[str, tuple[str, str]]) -> str:
    """Each thread runs one call and parks at its location; nothing ever wakes it."""
    acts, names = [], []
    for t, (fn, frag) in threads.items():
        name = "Go" + t.capitalize()
        names.append(name)
        acts.append(f"\\* @code dl.Deadlocks.Waits.{fn}\n\\* @at {FILE}: \"{frag}\" within Deadlocks.Waits.{fn}\n"
                    f"{name} == pc[\"{t}\"] = \"start\" /\\ pc' = [pc EXCEPT ![\"{t}\"] = \"wait{t}\"] /\\ UNCHANGED tick\n")
        # the label it parks at names the action that would run next, which never becomes enabled
        acts.append(f"\\* @code dl.Deadlocks.Waits.{fn}\n\\* @at {FILE}: \"{frag}\" within Deadlocks.Waits.{fn}\n"
                    f"Wait{t} == pc[\"{t}\"] = \"wait{t}\" /\\ FALSE /\\ UNCHANGED <<pc, tick>>\n")
    ts = ", ".join(f'"{t}"' for t in threads)
    return f"""---- MODULE WaitsDeadlock ----
\\* two variables: TLC prints a one-variable state without its conjunct bullet, which checker.tlc does not read
VARIABLES
    pc,
    \\* @ghost
    tick
Init == pc = [t \\in {{{ts}}} |-> "start"] /\\ tick = 0
{"".join(acts)}
Next == {" \\/ ".join(names)}
TypeOK == tick = 0 /\\ pc \\in [{{{ts}}} -> {{"start", {", ".join(f'"wait{t}"' for t in threads)}}}]
====
"""


@pytest.mark.parametrize("threads, verdict, why", [
    ({"c": ("consume", "got = q.take();"), "w": ("waitFor", "latch.await();")}, "confirmed", None),
    ({"p": ("pollOnce", "q.poll(1, TimeUnit.SECONDS)")}, "uncertain", "makes no blocking call"),
    ({"i": ("idle", "got = got + 1;")}, "uncertain", "makes no blocking call"),
    ({"h": ("viaHelper", "consume();")}, "confirmed", None),
    # a listed method in its timed form returns (added after mutant 3 survived: poll is not a listed method at all)
    ({"b": ("waitBriefly", "latch.await(1, TimeUnit.SECONDS);")}, "uncertain", "makes no blocking call"),
    # a timed wait inside a loop that re-tests its condition blocks while the condition holds (an assumption)
    ({"l": ("waitInLoop", "mon.wait(100);")}, "confirmed", None),
    ({"s": ("sleepPoll", "Thread.sleep(10);")}, "confirmed", None),
    ({"v": ("viaTimedHelper", "sleepPoll();")}, "confirmed", None),
    ({"a": ("waitAfterLoop", "latch.await(1, TimeUnit.SECONDS);")}, "uncertain", "makes no blocking call"),
    # added after mutant 2 survived: a timed wait under an if, not a loop, still returns
    ({"f": ("waitInIf", "latch.await(1, TimeUnit.SECONDS);")}, "uncertain", "makes no blocking call"),
])
def test_a_thread_parked_at_a_blocking_call_and_its_lookalikes(q, tmp_path, threads, verdict, why):
    c = _confirm(q, tmp_path, "WaitsDeadlock", _waits_spec(threads))
    assert c.verdict == verdict, (c.verdict, c.reasons)
    if why:
        assert any(why in r for r in c.reasons)


def test_a_lock_entry_no_other_parked_thread_holds_is_uncertain(q, tmp_path):
    # x takes a and parks entering b; y parks entering b at its outer block: neither holds b, so neither wait is shown
    spec = _order_spec("Order", "synchronized (a) {", "synchronized (b) {", "synchronized (b) {", "synchronized (a) {")
    spec = spec.replace('BaOuter == pc["y"] = "baouter" /\\ ob = "none"', 'BaOuter == pc["y"] = "baouter" /\\ FALSE')
    spec = spec.replace('AbInner == pc["x"] = "abinner" /\\ ob = "none"', 'AbInner == pc["x"] = "abinner" /\\ FALSE')
    c = _confirm(q, tmp_path, "OrderDeadlock", spec)
    assert c.verdict == "uncertain" and any("which no other parked thread holds" in r for r in c.reasons), c.reasons


def test_a_timed_wait_in_a_loop_carries_its_assumption(q, tmp_path):
    c = _confirm(q, tmp_path, "WaitsDeadlock", _waits_spec({"l": ("waitInLoop", "mon.wait(100);")}))
    assert c.verdict == "confirmed"
    assert any("waits with a timeout inside the while loop" in a for a in c.assumptions), c.assumptions
