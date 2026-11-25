"""Unlocated-step diagnostics.

Specs read uncertain when no step has a location (no
@at, no points.json). Confirm now
names each unlocated step in the record's post-decision diagnostics
with its @code anchor target. An unlocated step is never silently
anchored at its @code function: steps of one function would share
the anchor and collapse the switch windows between them.
"""

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = """\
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

SPEC_BODY = """\
    VARIABLES
        \\* @code Bag._items
        nitems,
        \\* @code Bag.last
        last,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<nitems, last, err, pc>>

    TypeOK == /\\ nitems \\in 0..1
              /\\ last \\in 0..1
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"check", "use", "clear", "done"}]

    Init == /\\ nitems = 1
            /\\ last = 0
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "check" ELSE "clear"]

    CHECK_STEP

    USE_STEP

    \\* @code Bag.clear
    AT_CLEAR
    Clear(t) == /\\ pc[t] = "clear"
                /\\ t = 2
                /\\ nitems' = 0
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED <<last, err>>

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Check(t) \\/ Use(t) \\/ Clear(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoErr == ~err
    """

CHECK = """\\* @code Bag.take
    Check(t) == /\\ pc[t] = "check"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF nitems = 0 THEN "done" ELSE "use"]
                /\\ UNCHANGED <<nitems, last, err>>"""

CHECK_AT = """\\* @code Bag.take
    \\* @at pkg/m.py: if len(self._items) > 0: within Bag.take
    Check(t) == /\\ pc[t] = "check"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF nitems = 0 THEN "done" ELSE "use"]
                /\\ UNCHANGED <<nitems, last, err>>"""

USE = """\\* @code Bag.take
    Use(t) == /\\ pc[t] = "use"
              /\\ t = 1
              /\\ err' = (nitems = 0)
              /\\ last' = 1
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED nitems"""

USE_AT = """\\* @code Bag.take
    \\* @at pkg/m.py: self.last = self._items[-1] within Bag.take
    Use(t) == /\\ pc[t] = "use"
              /\\ t = 1
              /\\ err' = (nitems = 0)
              /\\ last' = 1
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED nitems"""

CLEAR_AT = "\\* @at pkg/m.py: self._items = [] within Bag.clear"


def _flat(fragment):
    return "\n".join(line[4:] if line.startswith("    ") else line
                     for line in fragment.splitlines())


def _spec(check, use, clear_at):
    body = (textwrap.dedent(SPEC_BODY)
            .replace("CHECK_STEP", _flat(check)).replace("USE_STEP", _flat(use))
            .replace("AT_CLEAR", clear_at))
    return ("---------------------------- MODULE AnchRace ----------------------------\n"
            "EXTENDS Naturals\n\n" + body +
            "\n=========================================================================\n")


def _run(tmp_path, spec_text):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(CODE))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / "AnchRace.tla").write_text(spec_text)
    (d / "AnchRace.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoErr\n")
    index = build_index(str(tmp_path))
    run = run_tlc(d / "AnchRace.tla", d / "AnchRace.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), run.outcome
    return confirm_counterexample(index, run, d / "AnchRace.tla", d / "AnchRace.cfg",
                                  runtime="unknown", facts=concurrency_facts(index), library=[])


def test_unlocated_steps_are_named_with_their_anchor_target(tmp_path):
    c = _run(tmp_path, _spec(CHECK, USE, CLEAR_AT))
    assert c.verdict == "uncertain", c.verdict          # nothing decided, as today
    diag = {d["step"]: d for d in c.diagnostics if d.get("shape") == "unlocated-step"}
    assert set(diag) == {"check", "use"}, c.diagnostics
    assert diag["check"]["code"] and "Bag.take" in diag["check"]["code"]
    assert "points.json" in diag["check"]["hint"]


def test_no_unlocated_diagnostic_once_every_step_is_located(tmp_path):
    c = _run(tmp_path, _spec(CHECK_AT, USE_AT, CLEAR_AT))
    assert not [d for d in c.diagnostics if d.get("shape") == "unlocated-step"], c.diagnostics
