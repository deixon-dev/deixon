"""GIL-reachability over-claims.

Three shapes where the engine confirmed a race on cpython-gil that is free-threaded only,
each beside its control:

    1     a load and the append that uses it, one statement split into two actions on one
          line, with a blocking helper call above the line: the pause window between the
          two actions must not wrap around the whole function and credit that call.
    2     ``if name in self.d and len(self.d) > 1`` then ``self.d.pop(name)``: the ``len``
          call CPython 3.13+ may specialise inline is not a known switch point.
    3     ``if x in self.d.values()`` then a store through ``self.d[x]`` on the next line:
          the window starts after the CONTAINS_OP that completes the check, not at the
          ``.values()`` call inside the check expression.

Every case must land GIL-uncertain, never confirmed on the GIL and never refuted.
"""

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CHECKPOP = """\
    class C:
        def move(self, name):
            if name in self.startup_nodes and len(self.startup_nodes) > 1:
                node = self.startup_nodes.pop(name)
                self.startup_nodes[node] = 1

        def store(self, name, val):
            if name in self.startup_nodes.values():
                self.startup_nodes[name] = val
    """

CONTROL = """\
    def note(v):
        return v

    class C:
        def move(self, name):
            if name in self.startup_nodes:
                note(name)
                node = self.startup_nodes.pop(name)
    """


def _facts(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(tmp_path))


def _line(tmp_path: Path, needle: str) -> int:
    return next(i for i, l in enumerate((tmp_path / "pkg" / "m.py").read_text().splitlines(), 1)
                if needle in l)


def test_len_in_the_check_is_not_a_known_switch_point(tmp_path):
    facts = _facts(tmp_path, CHECKPOP)
    check = _line(tmp_path, "if name in self.startup_nodes and len(self.startup_nodes) > 1:")
    pop = _line(tmp_path, "node = self.startup_nodes.pop(name)")
    ok, why = facts.switch_window("pkg.m.C.move", check, pop)
    assert ok is None, why
    assert "specialise inline" in why


def test_values_call_inside_the_check_is_not_the_window_start(tmp_path):
    facts = _facts(tmp_path, CHECKPOP)
    check = _line(tmp_path, "if name in self.startup_nodes.values():")
    store = _line(tmp_path, "self.startup_nodes[name] = val")
    ok, why = facts.switch_window("pkg.m.C.store", check, store)
    assert ok is not True, why


def test_a_python_call_between_check_and_use_still_switches(tmp_path):
    facts = _facts(tmp_path, CONTROL)
    check = _line(tmp_path, "if name in self.startup_nodes:")
    pop = _line(tmp_path, "node = self.startup_nodes.pop(name)")
    ok, why = facts.switch_window("pkg.m.C.move", check, pop)
    assert ok is True, why


# ------------------------------------------------------------------ 1 at confirm level

POOL = """\
    import threading
    import time


    def _build():
        time.sleep(0)
        return 1


    class Pool:
        def __init__(self):
            self.conns = []
            self._t1 = threading.Thread(target=self.make)
            self._t2 = threading.Thread(target=self.reset)

        def start(self):
            self._t1.start()
            self._t2.start()

        def make(self):
            c = self._prep()
            self.conns.append(c)

        def _prep(self):
            time.sleep(0)
            return len(self.conns)

        def reset(self):
            self.conns = []
    """

SPEC = """\
    ---------------------------- MODULE PoolRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Pool.conns
        n,
        \\* @ghost
        gen,
        \\* @ghost
        seen,
        \\* @ghost
        lost,
        \\* per-thread program counter
        pc

    Threads == {"m", "r"}
    vars == <<n, gen, seen, lost, pc>>

    TypeOK == /\\ n \\in 0..2
              /\\ gen \\in 0..2
              /\\ seen \\in [Threads -> 0..2]
              /\\ lost \\in BOOLEAN
              /\\ pc \\in [Threads -> {"load", "append", "reset", "done"}]

    Init == /\\ n = 0
            /\\ gen = 0
            /\\ seen = [t \\in Threads |-> 0]
            /\\ lost = FALSE
            /\\ pc = [t \\in Threads |-> IF t = "m" THEN "load" ELSE "reset"]

    \\* @code Pool.make
    \\* @at pkg/pool.py: self.conns.append(c) within Pool.make
    MLoad(t) == /\\ pc[t] = "load"
                /\\ seen' = [seen EXCEPT ![t] = gen]
                /\\ pc' = [pc EXCEPT ![t] = "append"]
                /\\ UNCHANGED <<n, gen, lost>>

    \\* @code Pool.make
    \\* @at pkg/pool.py: self.conns.append(c) within Pool.make
    MAppend(t) == /\\ pc[t] = "append"
                  /\\ IF seen[t] = gen THEN n' = n + 1 /\\ UNCHANGED lost
                                       ELSE lost' = TRUE /\\ UNCHANGED n
                  /\\ pc' = [pc EXCEPT ![t] = "done"]
                  /\\ UNCHANGED <<gen, seen>>

    \\* @code Pool.reset
    \\* @at pkg/pool.py: self.conns = [] within Pool.reset
    RReset(t) == /\\ pc[t] = "reset"
                 /\\ gen' = gen + 1
                 /\\ n' = 0
                 /\\ pc' = [pc EXCEPT ![t] = "done"]
                 /\\ UNCHANGED <<seen, lost>>

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : MLoad(t) \\/ MAppend(t) \\/ RReset(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoLost == ~lost
    =========================================================================
    """

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLost\n"


def test_same_line_load_and_append_is_not_gil_confirmed(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "pool.py").write_text(textwrap.dedent(POOL))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    (d / "PoolRace.tla").write_text(textwrap.dedent(SPEC))
    (d / "PoolRace.cfg").write_text(CFG)
    index = build_index(str(tmp_path))
    run = run_tlc(d / "PoolRace.tla", d / "PoolRace.cfg")
    assert run.outcome == "invariant", (run.outcome, run.message)
    c = confirm_counterexample(index, run, d / "PoolRace.tla", d / "PoolRace.cfg",
                               runtime="unknown", facts=concurrency_facts(index), library=[])
    assert c.by_runtime["cpython-free-threaded"] == "confirmed", c.by_runtime
    assert c.by_runtime["cpython-gil"] == "uncertain", c.by_runtime
    assert c.verdict != "refuted"
