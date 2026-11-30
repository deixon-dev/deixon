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
    root = tmp_path_factory.mktemp("leanrace")
    (root / "Confirm.lean").write_text(PKG)
    (root / "lakefile.lean").write_text(LAKEFILE)
    (root / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    specdir = root / ".deixon"
    specdir.mkdir()
    (specdir / "Race.tla").write_text(SPEC)
    (specdir / "Race.cfg").write_text(CFG)
    return root


def _confirmed(root: Path, spec: str = "Race"):
    from deixon_engine.compose.check import check_module_spec
    from deixon_engine.confirm_lean import confirm_counterexample
    from deixon_engine.index.lean import lean_inputs
    from deixon_engine.queries import LeanQueries
    from deixon_engine.skeleton.tla import require_classified, require_claims
    inp = lean_inputs(root)
    mod, cfg = str(root / ".deixon" / f"{spec}.tla"), str(root / ".deixon" / f"{spec}.cfg")
    require_classified(mod, cfg)
    require_claims(mod, cfg)
    v, run, _ = check_module_spec(inp.index, ("(default)",), mod, cfg, None, falsify=False)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(LeanQueries(root), run, mod, cfg, subject=v.subject)


def test_lost_update_confirms(pkg):
    conf = _confirmed(pkg)
    assert conf.verdict == "confirmed", conf.reasons
    assert conf.violated == "NoLostUpdate"


def test_step_anchored_at_the_wrong_function_mismatches(pkg):
    bad = SPEC.replace('@at Confirm.lean: "r.set (v + 1)"', '@at Confirm.lean: "IO.mkRef 0"')
    (pkg / ".deixon" / "RaceBad.tla").write_text(bad.replace("MODULE Race", "MODULE RaceBad"))
    (pkg / ".deixon" / "RaceBad.cfg").write_text(CFG)
    conf = _confirmed(pkg, "RaceBad")
    assert conf.verdict == "mismatch", conf.verdict
