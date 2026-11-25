"""Window group A.

Two of the three census cases yield to code facts the engine already had
but did not consult at the decisive point:

- LiveRefreshThread: a known blocking call (Thread.join) at a pause
  window's start parks the thread and releases the GIL. The facts knew
  it blocked; confirm's window check never asked.
- TaskRace (spdcheck): a step whose @at line touches the state only
  through a local (progress = self._progress; if not progress:) has its
  access at the binding load above it.

The third case (PubSub set.remove) does not yield soundly: the
argument/element types are uninferable, so hash/eq callbacks before the
effect cannot be excluded and the maybe stands. No test asserts it.
"""

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _confirm(tmp_path, code, spec, cfg, mod):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(code))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    (d / f"{mod}.tla").write_text(textwrap.dedent(spec))
    (d / f"{mod}.cfg").write_text(cfg)
    index = build_index(str(tmp_path))
    run = run_tlc(d / f"{mod}.tla", d / f"{mod}.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), (run.outcome, run.message)
    return confirm_counterexample(index, run, d / f"{mod}.tla", d / f"{mod}.cfg",
                                  runtime="unknown", facts=concurrency_facts(index), library=[])


JOIN_CODE = """\
    import threading


    class Worker:
        def __init__(self):
            self._thread = None
            self._on = False
            self._t = threading.Thread(target=self.start)

        def kick(self):
            self._t.start()

        def start(self):
            self._thread = threading.Thread(target=self._spin)
            self._thread.start()
            self._on = True

        def _spin(self):
            pass

        def stop(self):
            if self._thread is not None:
                self._thread.join()
                self._thread = None
    """

JOIN_SPEC = """\
    ---------------------------- MODULE JoinRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Worker._thread
        thread,
        \\* @ghost
        gen2alive,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<thread, gen2alive, pc>>

    TypeOK == /\\ thread \\in 0..2
              /\\ gen2alive \\in BOOLEAN
              /\\ pc \\in [Threads -> {"sjoin", "sjoined", "tstart", "done"}]

    Init == /\\ thread = 1
            /\\ gen2alive = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "sjoin" ELSE "tstart"]

    \\* @code Worker.start
    \\* @at pkg/m.py: self._thread = threading.Thread(target=self._spin) within Worker.start
    TStart(t) == /\\ pc[t] = "tstart"
                 /\\ t = 2
                 /\\ thread' = 2
                 /\\ gen2alive' = TRUE
                 /\\ pc' = [pc EXCEPT ![t] = "done"]

    \\* @code Worker.stop
    \\* @at pkg/m.py: self._thread.join() within Worker.stop
    SJoinWait(t) == /\\ pc[t] = "sjoin"
                    /\\ t = 1
                    /\\ pc' = [pc EXCEPT ![t] = "sjoined"]
                    /\\ UNCHANGED <<thread, gen2alive>>

    \\* @code Worker.stop
    \\* @at pkg/m.py: self._thread = None within Worker.stop
    SFinish(t) == /\\ pc[t] = "sjoined"
                  /\\ t = 1
                  /\\ thread' = 0
                  /\\ pc' = [pc EXCEPT ![t] = "done"]
                  /\\ UNCHANGED gen2alive

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : TStart(t) \\/ SJoinWait(t) \\/ SFinish(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoLeak == thread = 0 => ~gen2alive
    =========================================================================
    """


def test_a_blocking_join_at_the_window_start_is_a_switch_point(tmp_path):
    c = _confirm(tmp_path, JOIN_CODE, JOIN_SPEC,
                 "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLeak\n", "JoinRace")
    assert c.by_runtime["cpython-gil"] == "confirmed", c.by_runtime


BIND_CODE = """\
    import threading


    class Task:
        def __init__(self):
            self._progress = []
            self._lock = threading.Lock()
            self._t = threading.Thread(target=self.clear)

        def start(self):
            self._t.start()

        def clear(self):
            self._progress.clear()

        def get_speed(self):
            with self._lock:
                progress = self._progress
                if not progress:
                    return None
                return progress[-1]
    """

BIND_SPEC = """\
    ---------------------------- MODULE BindRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Task._progress
        nprog,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<nprog, err, pc>>

    TypeOK == /\\ nprog \\in 0..1
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"check", "idx", "clear", "done"}]

    Init == /\\ nprog = 1
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "check" ELSE "clear"]

    \\* @code Task.get_speed
    \\* @at pkg/m.py: if not progress: within Task.get_speed
    SpdCheck(t) == /\\ pc[t] = "check"
                   /\\ t = 1
                   /\\ pc' = [pc EXCEPT ![t] = IF nprog = 0 THEN "done" ELSE "idx"]
                   /\\ UNCHANGED <<nprog, err>>

    \\* @code Task.get_speed
    \\* @at pkg/m.py: return progress[-1] within Task.get_speed
    SpdIndex(t) == /\\ pc[t] = "idx"
                   /\\ t = 1
                   /\\ err' = (nprog = 0)
                   /\\ pc' = [pc EXCEPT ![t] = "done"]
                   /\\ UNCHANGED nprog

    \\* @code Task.clear
    \\* @at pkg/m.py: self._progress.clear() within Task.clear
    Clear(t) == /\\ pc[t] = "clear"
                /\\ t = 2
                /\\ nprog' = 0
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED err

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : SpdCheck(t) \\/ SpdIndex(t) \\/ Clear(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoEmptyIndex == ~err
    =========================================================================
    """


def test_a_step_through_a_local_binds_at_the_loading_line(tmp_path):
    c = _confirm(tmp_path, BIND_CODE, BIND_SPEC,
                 "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoEmptyIndex\n", "BindRace")
    # the check-to-index pause is decided (no switch point), not a maybe:
    # its window is pinned at the binding load above the check line
    checks = [ch for p in c.preemptions or [] for ch in p.checks
              if ch.kind == "switch" and p.step == "spdcheck"]
    assert checks, [ (p.step, [ (ch.kind, ch.status) for ch in p.checks]) for p in c.preemptions or []]
    assert any("cannot switch" in (ch.reason or "") and "no switch point between them" in (ch.reason or "") for ch in checks), \
        [ch.reason for ch in checks]
    assert c.by_runtime["cpython-gil"] != "confirmed", c.by_runtime
