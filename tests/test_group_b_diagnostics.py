"""Window group B diagnostics.

Group B's blockers are step/model semantics, not switch facts. Confirm
now names the authoring fix in the record's post-decision
`diagnostics` (never a verdict input):

- effect-timing: the only switch point is inside a later blocking
  call, before its effect and after its own loads — split the
  step at the call;
- unlocated-step: a step with no location (no `@at`, no points
  entry) — give its action the tag, anchored on its `@code` function;
- derived-state: a variable tagged to a derived form (:iter/:tmp/:len)
  the code never produces as tagged — @ghost bookkeeping or explicit
  modelling, never a state tag.
"""

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _run(tmp_path, code_name, code, spec_name, spec):
    (tmp_path / "pkg").mkdir(parents=True, exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / code_name).write_text(textwrap.dedent(code))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / f"{spec_name}.tla").write_text(textwrap.dedent(spec))
    (d / f"{spec_name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoErr\n")
    index = build_index(str(tmp_path))
    run = run_tlc(d / f"{spec_name}.tla", d / f"{spec_name}.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), run.outcome
    return confirm_counterexample(index, run, d / f"{spec_name}.tla", d / f"{spec_name}.cfg",
                                  runtime="unknown", facts=concurrency_facts(index), library=[])


JOIN_CODE = """\
    import threading


    class Manager:
        def __init__(self):
            self._thread = None

        def start(self):
            self._thread = threading.Thread(target=self.run)
            self._thread.start()

        def join(self):
            if self._thread is not None:
                self._thread.join()

        def run(self):
            self._thread = None
    """

JOIN_SPEC = """\
    ---------------------------- MODULE JoinRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Manager._thread
        has,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<has, err, pc>>

    TypeOK == /\\ has \\in BOOLEAN
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"check", "join", "clear", "done"}]

    Init == /\\ has = TRUE
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "check" ELSE "clear"]

    \\* @code Manager.join
    \\* @at pkg/m.py: if self._thread is not None: within Manager.join
    ACheck(t) == /\\ pc[t] = "check"
                 /\\ t = 1
                 /\\ pc' = [pc EXCEPT ![t] = IF has THEN "join" ELSE "done"]
                 /\\ UNCHANGED <<has, err>>

    \\* @code Manager.join
    \\* @at pkg/m.py: self._thread.join() within Manager.join
    AJ(t) == /\\ pc[t] = "join"
             /\\ t = 1
             /\\ err' = ~has
             /\\ pc' = [pc EXCEPT ![t] = "done"]
             /\\ UNCHANGED has

    \\* @code Manager.run
    \\* @at pkg/m.py: self._thread = None within Manager.run
    BClear(t) == /\\ pc[t] = "clear"
                 /\\ t = 2
                 /\\ has' = FALSE
                 /\\ pc' = [pc EXCEPT ![t] = "done"]
                 /\\ UNCHANGED err

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : ACheck(t) \\/ AJ(t) \\/ BClear(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoErr == ~err
    =========================================================================
    """


def test_effect_timing_diagnostic_names_the_step_split(tmp_path):
    c = _run(tmp_path, "m.py", JOIN_CODE, "JoinRace", JOIN_SPEC)
    assert c.by_runtime["cpython-gil"] == "uncertain", c.by_runtime   # nothing decided
    diag = [d for d in c.diagnostics if d.get("shape") == "effect-timing"]
    assert len(diag) == 1, c.diagnostics
    assert "split the step at the call" in diag[0]["hint"]


BAG_CODE = """\
    import threading


    class Bag:
        def __init__(self):
            self._items = [1]
            self.last = 0
            self._t = threading.Thread(target=self.clear)

        def start(self):
            self._t.start()

        def clear(self):
            self._items = []

        def take(self):
            if len(self._items) > 0:
                self.last = self._items[-1]
    """

BAG_CODE_ITER = BAG_CODE.replace(
    "        def take(self):\n            if len(self._items) > 0:",
    "        def take(self):\n            for _x in self._items:\n                pass\n"
    "            if len(self._items) > 0:")

BAG_SPEC = """\
    ---------------------------- MODULE SnapRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Bag._items
        nitems,
        \\* @code Bag._items:iter
        snap,
        \\* @code Bag.last
        last,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<nitems, snap, last, err, pc>>

    TypeOK == /\\ nitems \\in 0..1
              /\\ snap \\in 0..1
              /\\ last \\in 0..1
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"check", "use", "clear", "done"}]

    Init == /\\ nitems = 1
            /\\ snap = 0
            /\\ last = 0
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "check" ELSE "clear"]

    \\* @code Bag.take
    \\* @at pkg/m.py: if len(self._items) > 0: within Bag.take
    Check(t) == /\\ pc[t] = "check"
                /\\ t = 1
                /\\ snap' = 1
                /\\ pc' = [pc EXCEPT ![t] = IF nitems = 0 THEN "done" ELSE "use"]
                /\\ UNCHANGED <<nitems, last, err>>

    \\* @code Bag.take
    \\* @at pkg/m.py: self.last = self._items[-1] within Bag.take
    Use(t) == /\\ pc[t] = "use"
              /\\ t = 1
              /\\ err' = (nitems = 0)
              /\\ last' = 1
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED <<nitems, snap>>

    \\* @code Bag.clear
    \\* @at pkg/m.py: self._items = [] within Bag.clear
    Clear(t) == /\\ pc[t] = "clear"
                /\\ t = 2
                /\\ nitems' = 0
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED <<snap, last, err>>

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Check(t) \\/ Use(t) \\/ Clear(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoErr == ~err
    =========================================================================
    """


def test_derived_state_diagnostic_names_the_tag(tmp_path):
    c = _run(tmp_path / "a", "m.py", BAG_CODE, "SnapRace", BAG_SPEC)
    diag = [d for d in c.diagnostics if d.get("shape") == "derived-state"]
    assert len(diag) == 1, c.diagnostics
    assert diag[0]["variable"] == "snap" and diag[0]["tag"].endswith(":iter")
    assert "@ghost" in diag[0]["hint"]


def test_no_derived_state_diagnostic_when_the_code_iterates(tmp_path):
    c = _run(tmp_path / "b", "m.py", BAG_CODE_ITER, "SnapRace", BAG_SPEC)
    assert not [d for d in c.diagnostics if d.get("shape") == "derived-state"], c.diagnostics


#: The same spec with one step left unlocated: no `@at` on the action and no points file.
UNLOCATED_SPEC = BAG_SPEC.replace(
    "    \\* @at pkg/m.py: self._items = [] within Bag.clear\n", "")


def test_unlocated_step_diagnostic_names_the_fix(tmp_path):
    assert BAG_SPEC.count("@at ") == 3 and UNLOCATED_SPEC.count("@at ") == 2   # Clear lost its tag
    c = _run(tmp_path, "m.py", BAG_CODE, "SnapRace", UNLOCATED_SPEC)
    diag = [d for d in c.diagnostics if d.get("shape") == "unlocated-step"]
    assert len(diag) == 1, c.diagnostics
    assert "clear" in diag[0]["step"].lower(), diag[0]
    assert "give its action an @at tag" in diag[0]["hint"]
