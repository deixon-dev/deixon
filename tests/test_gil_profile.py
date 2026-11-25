"""The gil_profile runtime answer.

A `len` call that CPython may specialise inline is a maybe from source
alone; the declared runtime profile decides it:
- warmed: specialised, no eval-breaker check after it — not a switch;
- unwarmed: unspecialised, its return checks — a switch point;
- absent: today's maybe, unchanged.

The spec below has the len call as the ONLY candidate in the decisive
window. On realistic cases the same profile also
rules out every other switch-free check-to-use pause in the TLC
pause-needed gate, including pauses whose interrupting step leaves every
pc unchanged. A window carrying a candidate the profile does not decide
(a Python ``__len__``, generator iteration) stays uncertain under
``warmed``: the profile decides specialisation, nothing else.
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

SPEC = """\
    ---------------------------- MODULE LenRace ----------------------------
    EXTENDS Naturals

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

    \\* @code Bag.take
    \\* @at pkg/m.py: if len(self._items) > 0: within Bag.take
    Check(t) == /\\ pc[t] = "check"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF nitems = 0 THEN "done" ELSE "use"]
                /\\ UNCHANGED <<nitems, last, err>>

    \\* @code Bag.take
    \\* @at pkg/m.py: self.last = self._items[-1] within Bag.take
    Use(t) == /\\ pc[t] = "use"
              /\\ t = 1
              /\\ err' = (nitems = 0)
              /\\ last' = 1
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED nitems

    \\* @code Bag.clear
    \\* @at pkg/m.py: self._items = [] within Bag.clear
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

    NoStaleUse == ~err
    =========================================================================
    """

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoStaleUse\n"


def _confirm(tmp_path, profile):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(CODE))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / "LenRace.tla").write_text(textwrap.dedent(SPEC))
    (d / "LenRace.cfg").write_text(CFG)
    index = build_index(str(tmp_path))
    run = run_tlc(d / "LenRace.tla", d / "LenRace.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), run.outcome
    return confirm_counterexample(index, run, d / "LenRace.tla", d / "LenRace.cfg",
                                  runtime="unknown", facts=concurrency_facts(index),
                                  library=[], gil_profile=profile)


def test_no_profile_keeps_the_maybe(tmp_path):
    c = _confirm(tmp_path, None)
    assert c.by_runtime["cpython-gil"] == "uncertain", c.by_runtime


def test_warmed_profile_decides_no_switch(tmp_path):
    c = _confirm(tmp_path, "warmed")
    assert c.by_runtime["cpython-gil"] == "refuted", c.by_runtime
    assert c.by_runtime["cpython-free-threaded"] == "confirmed", c.by_runtime


def test_unwarmed_profile_decides_a_switch(tmp_path):
    c = _confirm(tmp_path, "unwarmed")
    assert c.by_runtime["cpython-gil"] == "confirmed", c.by_runtime


PLAIN_CODE = """\
    class C:
        def __init__(self):
            self.d = {}

        def take(self, name: str):
            return self.d.pop(name)

        def take_any(self, key):
            return self.d.pop(key)
    """


def test_profile_decides_only_the_specialisation_maybe():
    # the profile decides specialisation only: any other maybe, and every
    # maybe with no profile declared, passes through unchanged, so a span
    # carrying a candidate the profile does not decide stays undecided
    from types import SimpleNamespace

    from deixon_engine.confirm import _gil_profile_decide
    len_maybe = (None, "maybe a switch point between them: a C call that CPython 3.13+ may "
                       "specialise inline with no eval-breaker check after it (len): maybe a switch point")
    assert _gil_profile_decide(SimpleNamespace(gil_profile="warmed"), len_maybe)[0] is False
    assert _gil_profile_decide(SimpleNamespace(gil_profile="unwarmed"), len_maybe)[0] is True
    assert _gil_profile_decide(SimpleNamespace(gil_profile=None), len_maybe)[0] is None
    other = (None, "iteration (may call a Python __iter__)")
    assert _gil_profile_decide(SimpleNamespace(gil_profile="warmed"), other) == other
    known = (True, "a call into Python code: a switch point")
    assert _gil_profile_decide(SimpleNamespace(gil_profile="warmed"), known) == known


GATE_SPEC = """\
    ---------------------------- MODULE GateRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @ghost
        members,
        \\* @ghost
        crashed,
        \\* @ghost
        arg,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<members, crashed, arg, pc>>

    TypeOK == /\\ members \\subseteq {"n"}
              /\\ crashed \\in BOOLEAN
              /\\ arg \\in [Threads -> {"-", "n"}]
              /\\ pc \\in [Threads -> {"chk", "pop", "commit", "done"}]

    Init == /\\ members = {"n"}
            /\\ crashed = FALSE
            /\\ arg = [t \\in Threads |-> "-"]
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "chk" ELSE "commit"]

    Check(t) == /\\ pc[t] = "chk"
                /\\ arg' = [arg EXCEPT ![t] = "n"]
                /\\ pc' = [pc EXCEPT ![t] = IF "n" \\in members THEN "pop" ELSE "done"]
                /\\ UNCHANGED <<members, crashed>>

    Pop(t) == /\\ pc[t] = "pop"
              /\\ IF arg[t] \\in members
                   THEN /\\ members' = members \\ {arg[t]}
                        /\\ UNCHANGED crashed
                   ELSE /\\ crashed' = TRUE
                        /\\ UNCHANGED members
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED arg

    Commit(t) == /\\ pc[t] = "commit"
                 /\\ members' = {}
                 /\\ pc' = [pc EXCEPT ![t] = "commit"]
                 /\\ UNCHANGED <<crashed, arg>>

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Check(t) \\/ Pop(t) \\/ Commit(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoCrash == ~crashed
    =========================================================================
    """


def test_pause_gate_strict_catches_pc_stationary_interrupter(tmp_path):
    # Commit rebinds the state and loops back to its own label, so it
    # leaves every pc unchanged: the default gate lets it through while a
    # thread sits at the paused label; the strict (warmed) gate does not
    from deixon_engine.confirm import _pause_needed
    from deixon_engine.tla.text import load_module
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text("x = 1\n")
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    spec = d / "GateRace.tla"
    cfg = d / "GateRace.cfg"
    spec.write_text(textwrap.dedent(GATE_SPEC))
    cfg.write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoCrash\n")
    index = build_index(str(tmp_path))
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    mod = load_module(spec)
    loose = _pause_needed(spec, cfg, run, mod, "pc", [("chk", "pop")], index, library=[])
    assert loose[0] == "not needed", loose
    strict = _pause_needed(spec, cfg, run, mod, "pc", [("chk", "pop")], index, library=[],
                           strict=True)
    assert strict[0] == "needed", strict


MOVE_CODE = """\
    import threading


    class Mgr:
        def __init__(self):
            self.startup = {}
            self.cache = {}
            self._t = threading.Thread(target=self.commit)

        def start(self):
            self._t.start()

        def commit(self):
            self.startup = {}
            self.cache = {}

        def move(self, name: str):
            if name in self.startup and len(self.startup) > 1:
                node = self.startup.pop(name)
                self.startup[name] = node
            if name in self.cache and len(self.cache) > 1:
                node = self.cache.pop(name)
                self.cache[name] = node
    """

MOVE_SPEC = """\
    ---------------------------- MODULE MoveRace ----------------------------
    EXTENDS Naturals, FiniteSets

    VARIABLES
        \\* @code Mgr.startup
        startup,
        \\* @code Mgr.cache
        cache,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<startup, cache, err, pc>>

    TypeOK == /\\ startup \\subseteq {"n", "m"}
              /\\ cache \\subseteq {"n", "m"}
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"mchks", "mpops", "mstores", "mchkc", "mpopc", "mstorec",
                                       "commit", "done"}]

    Init == /\\ startup = {"n", "m"}
            /\\ cache = {"n", "m"}
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "mchks" ELSE "commit"]

    \\* @code Mgr.move
    \\* @at pkg/m3.py: if name in self.startup and len(self.startup) > 1: within Mgr.move
    MChkS(t) == /\\ pc[t] = "mchks"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF "n" \\in startup /\\ Cardinality(startup) > 1
                                            THEN "mpops" ELSE "mchkc"]
                /\\ UNCHANGED <<startup, cache, err>>

    \\* @code Mgr.move
    \\* @at pkg/m3.py: node = self.startup.pop(name) within Mgr.move
    MPopS(t) == /\\ pc[t] = "mpops"
                /\\ t = 1
                /\\ IF "n" \\in startup
                     THEN /\\ startup' = startup \\ {"n"}
                          /\\ pc' = [pc EXCEPT ![t] = "mstores"]
                          /\\ UNCHANGED err
                     ELSE /\\ err' = TRUE
                          /\\ pc' = [pc EXCEPT ![t] = "done"]
                          /\\ UNCHANGED startup
                /\\ UNCHANGED cache

    \\* @code Mgr.move
    \\* @at pkg/m3.py: self.startup[name] = node within Mgr.move
    MStoreS(t) == /\\ pc[t] = "mstores"
                  /\\ t = 1
                  /\\ startup' = startup \\cup {"n"}
                  /\\ pc' = [pc EXCEPT ![t] = "mchkc"]
                  /\\ UNCHANGED <<cache, err>>

    \\* @code Mgr.move
    \\* @at pkg/m3.py: if name in self.cache and len(self.cache) > 1: within Mgr.move
    MChkC(t) == /\\ pc[t] = "mchkc"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF "n" \\in cache /\\ Cardinality(cache) > 1
                                            THEN "mpopc" ELSE "done"]
                /\\ UNCHANGED <<startup, cache, err>>

    \\* @code Mgr.move
    \\* @at pkg/m3.py: node = self.cache.pop(name) within Mgr.move
    MPopC(t) == /\\ pc[t] = "mpopc"
                /\\ t = 1
                /\\ IF "n" \\in cache
                     THEN /\\ cache' = cache \\ {"n"}
                          /\\ pc' = [pc EXCEPT ![t] = "mstorec"]
                          /\\ UNCHANGED err
                     ELSE /\\ err' = TRUE
                          /\\ pc' = [pc EXCEPT ![t] = "done"]
                          /\\ UNCHANGED cache
                /\\ UNCHANGED startup

    \\* @code Mgr.move
    \\* @at pkg/m3.py: self.cache[name] = node within Mgr.move
    MStoreC(t) == /\\ pc[t] = "mstorec"
                  /\\ t = 1
                  /\\ cache' = cache \\cup {"n"}
                  /\\ pc' = [pc EXCEPT ![t] = "done"]
                  /\\ UNCHANGED <<startup, err>>

    \\* @code Mgr.commit
    \\* @at pkg/m3.py: self.startup = {} within Mgr.commit
    Commit(t) == /\\ pc[t] = "commit"
                 /\\ t = 2
                 /\\ startup' = {}
                 /\\ cache' = {}
                 /\\ pc' = [pc EXCEPT ![t] = "done"]
                 /\\ UNCHANGED err

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ (\\E t \\in Threads : MChkS(t) \\/ MPopS(t) \\/ MStoreS(t) \\/ MChkC(t)
                 \\/ MPopC(t) \\/ MStoreC(t) \\/ Commit(t))
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoKeyErr == ~err
    =========================================================================
    """


def _move_confirm(tmp_path, profile):
    (tmp_path / "pkg").mkdir(parents=True, exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m3.py").write_text(textwrap.dedent(MOVE_CODE))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / "MoveRace.tla").write_text(textwrap.dedent(MOVE_SPEC))
    (d / "MoveRace.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoKeyErr\n")
    index = build_index(str(tmp_path))
    run = run_tlc(d / "MoveRace.tla", d / "MoveRace.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), run.outcome
    return confirm_counterexample(index, run, d / "MoveRace.tla", d / "MoveRace.cfg",
                                  runtime="unknown", facts=concurrency_facts(index),
                                  library=[], gil_profile=profile)


def test_warmed_gate_rules_out_every_switch_free_pair(tmp_path):
    # TLC can reach the same KeyError through either dict's check-to-pop
    # pause; ruling out only the trace's pair leaves the other, so the
    # warmed gate must rule out both (the second dict's window is the
    # same len-plus-plain-pop shape the profile decides)
    assert _move_confirm(tmp_path / "w", "warmed").by_runtime["cpython-gil"] == "refuted"
    assert _move_confirm(tmp_path / "n", None).by_runtime["cpython-gil"] == "uncertain"
    assert _move_confirm(tmp_path / "u", "unwarmed").by_runtime["cpython-gil"] == "confirmed"


def test_plain_container_call_needs_proven_plain_keys(tmp_path):
    import ast

    from deixon_engine.confirm import _plain_container_call
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(PLAIN_CODE))
    index = build_index(str(tmp_path))
    e = concurrency_facts(index)._engine.e
    fn = e.fns["pkg.m.C.take"]
    call = next(n for n in ast.walk(fn.node) if isinstance(n, ast.Call))
    assert _plain_container_call(e, fn, call) is True
    fn2 = e.fns["pkg.m.C.take_any"]
    call2 = next(n for n in ast.walk(fn2.node) if isinstance(n, ast.Call))
    assert _plain_container_call(e, fn2, call2) is False
