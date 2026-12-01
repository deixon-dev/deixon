"""Static confirmation on Lean code, end to end: real TLC on a hand-written spec.

A minimal Lake package (a Task/IO.Ref race) is written into a temporary directory; the flow
extracts it, checks a lost-update spec with TLC, and confirms the counterexample statically.
Pins: the violation confirms (not mismatch/uncertain), and a step anchored at the wrong
function mismatches (windows are same-function, not vacuous). Needs the Lean toolchain.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                                reason="needs the Lean toolchain")

PKG = '''namespace Confirm

def mkCounter : IO (IO.Ref Nat) :=
  IO.mkRef 0

def incr (r : IO.Ref Nat) : IO Unit := do
  let v ← r.get
  r.set (v + 1)

def readCounter (r : IO.Ref Nat) : IO Nat :=
  r.get

def race : IO Nat := do
  let r ← mkCounter
  let t ← IO.asTask (incr r) 0
  let _ ← IO.ofExcept t.get
  readCounter r

end Confirm
'''

LAKEFILE = '''import Lake
open Lake DSL

package race where
  version := v!"0.1.0"

@[default_target]
lean_lib Confirm where
'''

SPEC = '''---- MODULE Race ----
EXTENDS Integers, FiniteSets

CONSTANTS Threads

\\* @bound MaxVal counter
CONSTANT MaxVal

VARIABLES
    \\* @code VAR(r)
    counter,
    pc

vars == <<counter, pc>>

\\* Counter and program counters stay well-typed.
TypeOK == counter \\in 0..MaxVal /\\ pc \\in [1..Threads -> {"start", "read", "done"}]

Init == counter = 0 /\\ pc = [t \\in 1..Threads |-> "start"]

\\* @code Confirm.incr
\\* @at Confirm.lean: "let v ← r.get"
IncrRead(t) == pc[t] = "start" /\\ pc' = [pc EXCEPT ![t] = "read"] /\\ UNCHANGED counter

\\* The write observes a stale value: the counter only grows, so any value
\\* at or below the current one over-approximates the read-then-write.
\\* @code Confirm.incr
\\* @at Confirm.lean: "r.set (v + 1)"
IncrWrite(t) == pc[t] = "read" /\\ counter < MaxVal /\\ \\E stale \\in 0..counter : counter' = stale + 1 /\\ pc' = [pc EXCEPT ![t] = "done"]

Next == \\E t \\in 1..Threads : IncrRead(t) \\/ IncrWrite(t)
Spec == Init /\\ [][Next]_vars

\\* No lost update: when both increments finish, both are counted.
NoLostUpdate == ((\\A t \\in 1..Threads : pc[t] = "done") => (counter = 2))
====
'''

CFG = "CONSTANTS Threads = 2 MaxVal = 3\nSPECIFICATION Spec\nINVARIANT TypeOK NoLostUpdate\n"


@pytest.fixture(scope="module")
def pkg(tmp_path_factory):
    from deixon_engine.index import lean
    root = tmp_path_factory.mktemp("leanrace")
    (root / "Confirm.lean").write_text(PKG)
    (root / "lakefile.lean").write_text(LAKEFILE)
    (root / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    lean._ensure_build(root)     # tests build fixtures knowingly; the product path never builds
    specdir = root / ".deixon"
    specdir.mkdir()
    (specdir / "Race.tla").write_text(SPEC)
    (specdir / "Race.cfg").write_text(CFG)
    return root


@pytest.fixture(scope="module")
def pkgdoc(pkg):
    from conftest import run_lean_exporter
    return run_lean_exporter(pkg)


def _confirmed(root: Path, doc: dict, spec: str = "Race"):
    from deixon_engine.compose.check import check_module_spec
    from deixon_engine.confirm_lean import confirm_counterexample
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.queries import LeanQueries
    from deixon_engine.skeleton.tla import require_classified, require_claims
    inp = inputs_from_raw(doc, root)
    mod, cfg = str(root / ".deixon" / f"{spec}.tla"), str(root / ".deixon" / f"{spec}.cfg")
    require_classified(mod, cfg)
    require_claims(mod, cfg)
    v, run, _ = check_module_spec(inp.index, ("(default)",), mod, cfg, None, falsify=False)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(LeanQueries(root, raw=doc), run, mod, cfg, subject=v.subject)


def test_lost_update_confirms(pkg, pkgdoc):
    conf = _confirmed(pkg, pkgdoc)
    assert conf.verdict == "confirmed", conf.reasons
    assert conf.violated == "NoLostUpdate"


def test_step_anchored_at_the_wrong_function_mismatches(pkg, pkgdoc):
    bad = SPEC.replace('@at Confirm.lean: "r.set (v + 1)"', '@at Confirm.lean: "IO.mkRef 0"')
    (pkg / ".deixon" / "RaceBad.tla").write_text(bad.replace("MODULE Race", "MODULE RaceBad"))
    (pkg / ".deixon" / "RaceBad.cfg").write_text(CFG)
    conf = _confirmed(pkg, pkgdoc, "RaceBad")
    assert conf.verdict == "mismatch", conf.verdict


FIXC = Path(__file__).parent / "fixtures" / "lean" / "confirm"


def _waits_spec(threads: dict[str, tuple[str, str]]) -> str:
    """Each thread runs one call and parks at its location; nothing ever wakes it."""
    acts, names = [], []
    for t, (fn, frag) in threads.items():
        name = "Go" + t.capitalize()
        names.append(name)
        acts.append(f"\\* @code Confirm.{fn}\n\\* @at Confirm.lean: \"{frag}\"\n"
                    f"{name} == pc[\"{t}\"] = \"start\" /\\ pc' = [pc EXCEPT ![\"{t}\"] = \"wait{t}\"] "
                    "/\\ UNCHANGED tick\n")
        # the label it parks at names the action that would run next, which never becomes enabled
        acts.append(f"\\* @code Confirm.{fn}\n\\* @at Confirm.lean: \"{frag}\"\n"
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


@pytest.fixture(scope="module")
def qc():
    from conftest import lean_facts_doc
    from deixon_engine.queries import LeanQueries
    return LeanQueries(FIXC, raw=lean_facts_doc(FIXC))


def _confirm_waits(q, tmp_path, name, text):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_lean import confirm_counterexample
    spec, cfg = tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "deadlock", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


@pytest.mark.parametrize("threads, verdict, why", [
    ({"a": ("awaitTask", "Task.get t")}, "confirmed", None),
    ({"w": ("waitTask", "IO.wait t")}, "confirmed", None),
    ({"n": ("waitAnyTask", "IO.waitAny ts h")}, "confirmed", None),
    ({"r": ("waitRestTask", "IO.waitAny' ts h")}, "confirmed", None),
    ({"v": ("runAwait", "awaitTask t")}, "confirmed", None),
    ({"i": ("incr", "r.set (v + 1)")}, "uncertain", "makes no blocking call"),
])
def test_a_thread_parked_at_a_task_join_and_its_lookalikes(qc, tmp_path, threads, verdict, why):
    c = _confirm_waits(qc, tmp_path, "WaitsDeadlock", _waits_spec(threads))
    assert c.verdict == verdict, (c.verdict, c.reasons)
    if why:
        assert any(why in r for r in c.reasons)


def test_a_join_deadlock_carries_its_assumption(qc, tmp_path):
    c = _confirm_waits(qc, tmp_path, "WaitsDeadlock", _waits_spec({"a": ("awaitTask", "Task.get t")}))
    assert c.verdict == "confirmed"
    assert any("not necessarily at line" in a and "Confirm.awaitTask" in a
               for a in c.assumptions), c.assumptions
