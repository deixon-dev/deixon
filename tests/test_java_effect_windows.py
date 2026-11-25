"""A Java step's effects read between its location and the thread's next one."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries

ROOT = Path(__file__).parent / "fixtures" / "java" / "windows"
FILE = "src/main/java/wn/Windows.java"
AT = {"a": "a = 1;", "call": "helper();", "c": "c = 3;"}


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _spec(first: str | None, writes: str, then: str | None) -> str:
    """Thread w runs First (located at ``first``, writing ``writes``), then, when ``then`` is given, Then (located
    there); thread r reads in between. The invariant fails once r has read after First."""
    def at(frag):
        return f"\\* @at {FILE}: \"{frag}\" within Windows.run\n" if frag else ""
    then_act = (f"\\* @code wn.Windows.run\n{at(then)}Then == pc[\"w\"] = \"then\" /\\ pc' = [pc EXCEPT ![\"w\"] = "
                f"\"done\"] /\\ UNCHANGED <<x, seen>>\n" if then else "")
    after = "then" if then else "done"
    return f"""---- MODULE Win ----
EXTENDS Integers
VARIABLES
    \\* @code wn.Windows.{writes}
    x,
    \\* @ghost
    seen,
    pc
Init == x = 0 /\\ seen = FALSE /\\ pc = [t \\in {{"w", "r"}} |-> "start"]
\\* @code wn.Windows.run
{at(first)}First == pc["w"] = "start" /\\ x' = 1 /\\ pc' = [pc EXCEPT !["w"] = "{after}"] /\\ UNCHANGED seen
{then_act}\\* @code wn.Windows.read
Read == pc["r"] = "start" /\\ pc["w"] # "start" /\\ seen' = TRUE /\\ pc' = [pc EXCEPT !["r"] = "done"] /\\ UNCHANGED x
Done == pc["w"] = "done" /\\ pc["r"] = "done" /\\ UNCHANGED <<x, seen, pc>>
Next == First \\/ {"Then \\/ " if then else ""}Read \\/ Done
TypeOK == x \\in 0..1 /\\ seen \\in BOOLEAN
NotSeen == ~seen
====
"""


def _confirm(q, tmp_path, text):
    spec, cfg = tmp_path / "Win.tla", tmp_path / "Win.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NotSeen\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


def _effects(c):
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "effects"] + \
        [r for r in c.reasons if "writes x" in r]


@pytest.mark.parametrize("first, writes, then, verdict, why", [
    (AT["a"], "a", AT["call"], "confirmed", None),
    (AT["a"], "c", AT["call"], "mismatch", "outside the step's window"),
    (AT["a"], "c", AT["c"], "mismatch", "outside the step's window"),   # the next step's own line is not this one's
    (AT["call"], "b", AT["c"], "confirmed", None),
    (None, "c", None, "confirmed", None),                 # no location: the whole function, as before step windows
    (AT["c"], "c", None, "confirmed", None),              # the thread's last step: to the end of the function
])
def test_a_located_steps_write_is_read_in_its_window(q, tmp_path, first, writes, then, verdict, why):
    c = _confirm(q, tmp_path, _spec(first, writes, then))
    assert c.verdict == verdict, (c.verdict, c.reasons)
    if why:
        assert any(why in r for r in c.reasons)


def test_not_checked_drops_the_effects_line_only_when_every_step_is_located(q, tmp_path):
    located = _confirm(q, tmp_path, _spec(AT["a"], "a", AT["call"]))
    whole = _confirm(q, tmp_path, _spec(None, "c", None))
    assert not any(n.startswith("effects") for n in located.not_checked)
    assert any(n.startswith("effects") for n in whole.not_checked)


def test_a_lambda_starting_on_a_line_does_not_own_it(q):
    line = next(i for i, t in enumerate((ROOT / FILE).read_text().splitlines(), 1) if "apply(v -> b = v);" in t)
    assert q.function_at(FILE, line) == "wn.Windows.viaLambda"
