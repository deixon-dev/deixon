"""Five confirmation behaviours, each beside its control.

    guard an answered option value at a predicate guard (after unlisted options became "default"). A server
          channel's ``ready()`` reads
          ``job_lookahead``; at the default 0 no code is dead, so the deployment's regions cannot act. A
          counterexample step taken at that guard, in a state the answered value excludes, is refuted citing the
          answer, but only when the spec takes the predicate in one step and the code cannot switch threads inside it
          (CPython with the GIL). The split-guard spec's shape (the spec pauses inside the expression), free-threaded CPython, a
          switch point inside the predicate, and a value that does not exclude the step are never refuted
    cov   coverage's ``stale_tags`` resolves tag forms with the lint's rule (``tagged_forms.names_code``), and a form
          written in a project function claims it as a modelled function (``modelled_private``)
    end   ``<library.Class>:ended``: a Thread/Timer/Process ending with no call; checked against the target's run to
          its end, and ``is_alive()``/``exitcode`` reads
    lib   the F5 placeholder's library form: ``@code <library.Class.method>`` is lint-clean on a definition,
          ``@external`` is not (the template change is a proposed hunk: skeleton/tla.py is not changed here)
    len   ``<collection>:len``: a length snapshot and what a ``range(len(x), n)`` loop has left

Every confirmation runs real TLC over code written here or in ``tests/fixtures/confirm_cases/``; the code is never
imported.
"""

from __future__ import annotations

import shutil
from answers_helper import person_froze  # the person's file, frozen when placed
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton import tagged_forms
from deixon_engine.survey.coverage import coverage_map, spec_code_refs
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module

HERE = Path(__file__).resolve().parent
CASE = HERE / "fixtures" / "confirm_cases" / "spool"
CLIENT = "cr-test"


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return root


def _confirm(root: Path, pkg: str, name: str, runtime: str = "cpython-gil"):
    index = build_index(str(root))
    facts = concurrency_facts(index)
    d = root / pkg / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime=runtime, facts=facts, library=[])


def _effects(c, var):
    return [e for e in c.effects if e.kind == "effects" and e.detail.get("variable") == var]


# ================================================== whole / split guard: an answer at a predicate guard

GIL = "deployment:\n  profile: library\n  dimensions: {python_runtime: cpython-gil, library_usage: several threads}\n" \
      "  confirm: true\n"
FT = GIL.replace("cpython-gil", "cpython-free-threaded")


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _guard_case(tmp_path: Path, module: str, answers: str | None, *, subs: dict | None = None,
        spec_subs: dict | None = None, lookahead: int = 1) -> dict:
    """confirm_counterexample on a copy of the spool fixture, as an agent calls it (the MCP tool; the runtime from
    the answers file's deployment). ``subs``: {file: [(old, new)]} edits of the code; ``spec_subs``: of the
    spec; ``lookahead``: the cfg's Lookahead."""
    root = tmp_path / "spool"
    shutil.copytree(CASE, root)
    cfg = root / "spool" / ".deixon" / f"{module}.cfg"
    cfg.write_text(cfg.read_text().replace("CONSTANT Lookahead = 1", f"CONSTANT Lookahead = {lookahead}"))
    for rel, pairs in (subs or {}).items():
        p = root / rel
        text = p.read_text()
        for a, b in pairs:
            assert a in text, (rel, a)
            text = text.replace(a, b)
        p.write_text(text)
    d = root / "spool" / ".deixon"
    for a, b in (spec_subs or {}).items():
        text = (d / f"{module}.tla").read_text()
        assert a in text, a
        (d / f"{module}.tla").write_text(text.replace(a, b))
    if answers is not None:
        (root / ".deixon").mkdir(exist_ok=True)
        (root / ".deixon" / "answers.yaml").write_text(
            f'decided_by: {{client: {CLIENT}, by: maintainer, at: "2026-10-11"}}\n' + answers)
        person_froze(root)
    else:
        from deixon_engine.refine.begin import note_stateless
        note_stateless(str(root), "confirm tests run outside a run")
    out = _tool("confirm_counterexample")(root=str(root), bundle="spool", module=str(d / f"{module}.tla"),
                                          cfg=str(d / f"{module}.cfg"))
    assert "confirmation" in out, out
    return out["confirmation"]


def _pred(c: dict) -> list[dict]:
    return [e for e in c["effects"] if e["kind"] == "deployment" and e["detail"].get("predicate")]


def _pred_notes(c: dict) -> list[str]:
    return [a for a in c["assumptions"] if "reads job_lookahead" in a]


def test_guard_control_without_answers_the_whole_counterexample_is_confirmed(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", None)
    assert c["runtime"] == "unknown" and c["verdict"] == "confirmed", c["reasons"]
    assert c["by_runtime"] == {"cpython-gil": "confirmed", "cpython-free-threaded": "confirmed"}
    assert not _pred(c) and not _pred_notes(c)
    c = _guard_case(tmp_path / "g", "ChannelWholeGuard", GIL)                 # a runtime, no options: unchanged
    assert c["verdict"] == "confirmed" and not _pred(c) and not _pred_notes(c)


def test_whole_guard_at_the_default_lookahead_is_refuted_citing_the_answer(tmp_path):
    """The spec reads ready() whole, in one step, and the code has no switch point before the predicate's last
    read of modelled state (``len(self.jobs)``): with jobs queued, ready() is False at lookahead 0."""
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL)
    assert c["verdict"] == "refuted", c["reasons"]
    (p,) = _pred(c)
    assert p["status"] == "refuted"
    r = p["reason"]
    assert f"job_lookahead = default (0) (answered by {CLIENT} (options._unlisted: default))" in r, r
    assert "jobs = 1" in r and "it is False with the answer" in r
    assert "TLC cannot take the step from that state with Lookahead = 0" in r
    assert "control: TLC takes the step with Lookahead = 1" in r
    assert "the code cannot switch threads inside it" in r
    assert c["reasons"] == [r]


def test_whole_guard_an_explicit_answer_refutes_too_and_a_tagged_constant_binds(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {job_lookahead: 0}\n" + GIL)
    assert c["verdict"] == "refuted" and _pred(c)[0]["detail"]["answer"] == "0"
    # the constant bound by its @code tag instead of its comment
    c = _guard_case(tmp_path / "t", "ChannelWholeGuard", "options: {job_lookahead: 0}\n" + GIL, spec_subs={
        "\\* settings.job_lookahead (code default 0)":
            "\\* @code spool.settings.Settings.job_lookahead"})
    assert c["verdict"] == "refuted" and "its @code spool.settings" in _pred(c)[0]["reason"]


def test_whole_guard_at_lookahead_5_is_not_refuted(tmp_path):
    """A deployment with lookahead 5: ready() with one job queued is True, so the step stands."""
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {job_lookahead: 5}\n" + GIL)
    assert c["verdict"] == "confirmed", c["reasons"]
    assert not _pred(c) and not _pred_notes(c)


def test_split_guard_the_spec_pausing_inside_the_expression_is_not_refuted(tmp_path):
    """split-guard: ready() split after the flags, before len(self.jobs). The answered value does not exclude the
    interleaving that pauses there; the verdict is the switch analysis's."""
    c = _guard_case(tmp_path, "ChannelSplitGuard", "options: {_unlisted: default}\n" + GIL)
    assert c["verdict"] == "confirmed", c["reasons"]
    assert not _pred(c)
    notes = _pred_notes(c)
    assert notes and all("not refuted on the answer" in n for n in notes), notes
    assert any("the spec pauses inside the expression" in n for n in notes), notes
    assert any("inside the expression (it starts at" in n for n in notes), notes      # the step anchored mid-way
    # the same with no answers: the same verdict
    assert _guard_case(tmp_path / "n", "ChannelSplitGuard", GIL)["verdict"] == "confirmed"


SPLIT_FIRST_READS_ALL = {
    # a split spec whose first step decides on the whole predicate, constant included: still a pause before the
    # predicate's last read of modelled state (jobs), so still left to the switch analysis
    'ReadState(t) == /\\ t = Main /\\ pc[t] = "readstate"\n'
    '                /\\ pc\' = [pc EXCEPT ![t] = IF closing \\/ drain_then_close THEN "done" ELSE "ready"]':
    'ReadState(t) == /\\ t = Main /\\ pc[t] = "readstate"\n'
    '                /\\ pc\' = [pc EXCEPT ![t] = IF closing \\/ drain_then_close \\/ jobs > Lookahead\n'
    '                                           THEN "done" ELSE "ready"]',
}


def test_split_guard_a_pause_before_the_last_modelled_read_blocks_the_check_even_when_the_first_step_reads_the_constant(
        tmp_path):
    c = _guard_case(tmp_path, "ChannelSplitGuard", "options: {_unlisted: default}\n" + GIL, spec_subs=SPLIT_FIRST_READS_ALL)
    assert c["verdict"] != "refuted", c["reasons"]
    assert any("the spec pauses inside the expression" in n for n in _pred_notes(c))


def test_whole_guard_a_pause_after_the_last_modelled_read_does_not_block_it(tmp_path):
    """Only pending_out_len (not modelled) follows ``len(self.jobs)``: a second step anchored there changes
    nothing the answer decides, and the first step is refuted."""
    spec_subs = {
        'IF closing \\/ drain_then_close \\/ jobs > Lookahead\n'
        '                                          THEN "done" ELSE "enqueue"]':
        'IF closing \\/ drain_then_close \\/ jobs > Lookahead\n'
        '                                          THEN "done" ELSE "readout"]',
        "\\* @origin agent\n\\* @code spool.channel.SpoolChannel.read_in":
        '\\* @origin agent\n\\* @code spool.channel.SpoolChannel.ready\n'
        '\\* @at spool/channel.py: or self.pending_out_len within SpoolChannel.ready\n'
        'ReadOut(t) == /\\ t = Main /\\ pc[t] = "readout"\n'
        '              /\\ pc\' = [pc EXCEPT ![t] = "enqueue"]\n'
        '              /\\ UNCHANGED <<lock, drain_then_close, jobs, closing>>\n\n'
        "\\* @origin agent\n\\* @code spool.channel.SpoolChannel.read_in",
        '{"ready", "enqueue",': '{"ready", "readout", "enqueue",',
        "\\E t \\in Threads : Ready(t)": "\\E t \\in Threads : Ready(t) \\/ ReadOut(t)",
    }
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, spec_subs=spec_subs)
    assert c["verdict"] == "refuted", c["reasons"]
    assert _pred(c)[0]["detail"]["step"] == 0


def test_whole_guard_a_step_anchored_inside_the_expression_is_not_refuted(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, spec_subs={
        "@at spool/channel.py: return not ( within SpoolChannel.ready":
            "@at spool/channel.py: or len(self.jobs) > self.settings.job_lookahead within "
            "SpoolChannel.ready"})
    assert c["verdict"] != "refuted", c["reasons"]
    assert any("inside the expression (it starts at" in n for n in _pred_notes(c))


def test_whole_guard_free_threaded_is_not_refuted(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + FT)
    assert c["runtime"] == "cpython-free-threaded" and c["verdict"] == "confirmed", c["reasons"]
    assert not _pred(c)
    assert any("free-threaded CPython can switch threads inside it" in n for n in _pred_notes(c))


def test_whole_guard_an_unknown_runtime_is_uncertain_refuted_only_with_the_gil(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n")
    assert c["runtime"] == "unknown" and c["verdict"] == "uncertain"
    assert c["by_runtime"] == {"cpython-gil": "refuted", "cpython-free-threaded": "confirmed"}, c["by_runtime"]
    (p,) = _pred(c)
    assert p["status"] == "uncertain" and "free-threaded CPython can switch inside the predicate" in p["reason"]


def test_whole_guard_a_switch_point_inside_the_predicate_is_not_refuted(tmp_path):
    """The same predicate with ``len(self.jobs)`` read first: the call (CPython may specialise it inline, or
    check the eval breaker after it) comes before the reads of closing and drain_then_close."""
    reorder = {"spool/channel.py": [(
        "            self.closing\n            or self.drain_then_close\n"
        "            or len(self.jobs) > self.settings.job_lookahead\n",
        "            len(self.jobs) > self.settings.job_lookahead\n"
        "            or self.closing\n            or self.drain_then_close\n")]}
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, subs=reorder)
    assert c["verdict"] != "refuted", c["reasons"]
    notes = _pred_notes(c)
    assert notes and "the code may switch threads inside it" in notes[0] and "len(self.jobs)" in notes[0], notes


def test_whole_guard_an_unlisted_keyword_default_is_no_answer_but_an_explicit_one_is(tmp_path):
    """``_unlisted: default`` answers only real settings (deploy/effects.py's gate): a keyword default holds only
    when no caller passes the argument."""
    kw = {"spool/settings.py": [(
        "    job_lookahead = 0\n    read_bytes = 8192\n\n    def __init__(self, **kw):\n",
        "    read_bytes = 8192\n\n    def __init__(self, job_lookahead=0, **kw):\n"
        "        self.job_lookahead = job_lookahead\n")]}
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, subs=kw)
    assert c["verdict"] == "confirmed" and not _pred(c) and not _pred_notes(c), c["reasons"]
    c = _guard_case(tmp_path / "x", "ChannelWholeGuard", "options: {job_lookahead: 0}\n" + GIL, subs=kw)
    assert c["verdict"] == "refuted", c["reasons"]


def test_whole_guard_a_constant_naming_no_option_binds_nothing(tmp_path):
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, spec_subs={
        "\\* settings.job_lookahead (code default 0)": "\\* how many jobs may wait"})
    assert c["verdict"] == "confirmed" and not _pred(c) and not _pred_notes(c), c["reasons"]


def test_whole_guard_a_spec_whose_guard_disagrees_with_the_code_is_not_refuted(tmp_path):
    """The code reads pending_out_len before len(self.jobs), and the spec models it (``outbufs`` = 0), so the
    code's guard is decided in the step's state: True with the cfg's Lookahead = 2 and True with the answer 1
    (1 > 1 is false). The spec's own guard is wrong (``>=``, drain_then_close left out): TLC takes the step with 2
    and cannot with 1. The answer changes nothing in the code here, so nothing is refuted."""
    reorder = {"spool/channel.py": [(
        "            or len(self.jobs) > self.settings.job_lookahead\n            or self.pending_out_len\n",
        "            or self.pending_out_len\n            or len(self.jobs) > self.settings.job_lookahead\n")]}
    spec_subs = {
        "IF closing \\/ drain_then_close \\/ jobs > Lookahead": "IF closing \\/ jobs >= Lookahead",
        "    \\* @origin agent\n    pc\n": "    \\* @origin agent\n    \\* @code spool.channel.SpoolChannel.pending_out_len\n"
                                         "    outbufs,\n    \\* @origin agent\n    pc\n",
        "vars == <<lock, drain_then_close, jobs, closing, pc>>":
            "vars == <<lock, drain_then_close, jobs, closing, outbufs, pc>>",
        "Init == /\\ lock = NoOne": "Init == /\\ outbufs = 0\n        /\\ lock = NoOne",
        "UNCHANGED <<": "UNCHANGED <<outbufs, ",
    }
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {job_lookahead: 1}\n" + GIL, subs=reorder,
            spec_subs=spec_subs, lookahead=2)
    assert c["verdict"] == "confirmed", c["reasons"]          # every step located: the check ran and stayed quiet
    assert not _pred(c) and not _pred_notes(c)


def test_whole_guard_a_spec_step_that_does_not_read_the_constant_is_not_refuted(tmp_path):
    """The spec's Ready leaves the lookahead term out: the answer cannot be cited against a step the model takes
    whatever the option's value (TLC takes it with the answer too)."""
    c = _guard_case(tmp_path, "ChannelWholeGuard", "options: {_unlisted: default}\n" + GIL, spec_subs={
        "IF closing \\/ drain_then_close \\/ jobs > Lookahead": "IF closing \\/ drain_then_close"})
    assert c["verdict"] != "refuted", c["reasons"]
    assert any("TLC did not show the spec cannot take the step" in n for n in _pred_notes(c)), _pred_notes(c)


# ============================================================================ len: <collection>:len

LEN_CODE = {
    "lenapp/__init__.py": "",
    "lenapp/pool.py": '''\
        import threading


        class Pool:
            def __init__(self, n):
                self._max = n
                self._workers = {}
                self._manager = threading.Thread(target=self._manage)
                self._manager.start()

            def _manage(self):
                while True:
                    self.adjust()

            def submit(self, fn):
                self.adjust()
                return fn

            def adjust(self):
                for _ in range(len(self._workers), self._max):
                    w = object()
                    self._workers[id(w)] = w

            def size(self):
                return len(self._workers)

            def each(self):
                for w in list(self._workers.values()):
                    print(w)
        ''',
}


def _overspawn(tag: str) -> str:
    return rf'''---- MODULE Overspawn ----
\* a pool's over-spawn: two threads snapshot len(_workers) in range(len(self._workers), self._max), then
\* each spawns what its snapshot left
EXTENDS Integers

CONSTANT Max

VARIABLES
    \* @code lenapp.pool.Pool._workers
    workers,
    \* what range(len(self._workers), self._max) has left, per thread
    \* @code {tag}
    todo,
    pc

vars == <<workers, todo, pc>>
T == {{"u", "m"}}

Init == /\ workers = 0
        /\ todo = [t \in T |-> 0]
        /\ pc = [t \in T |-> "snap"]

\* @at lenapp/pool.py: for _ in range(len(self._workers), self._max): within Pool.adjust
Snap(t) == /\ pc[t] = "snap"
           /\ todo' = [todo EXCEPT ![t] = Max - workers]
           /\ pc' = [pc EXCEPT ![t] = IF Max - workers > 0 THEN "spawn" ELSE "done"]
           /\ UNCHANGED workers

\* @at lenapp/pool.py: self._workers[id(w)] = w within Pool.adjust
Spawn(t) == /\ pc[t] = "spawn"
            /\ workers' = workers + 1
            /\ todo' = [todo EXCEPT ![t] = todo[t] - 1]
            /\ pc' = [pc EXCEPT ![t] = IF todo[t] > 1 THEN "spawn" ELSE "done"]

Done == /\ \A t \in T : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in T : Snap(t) \/ Spawn(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoOverSpawn == workers <= Max
====
'''


@pytest.fixture()
def lenapp(tmp_path):
    def make(tag: str) -> Path:
        root = _write(tmp_path / tag.replace(":", "_").replace(".", "_"), LEN_CODE)
        d = root / "lenapp" / ".deixon"
        d.mkdir(parents=True, exist_ok=True)
        (d / "Overspawn.tla").write_text(_overspawn(tag))
        (d / "Overspawn.cfg").write_text("SPECIFICATION Spec\nCONSTANT Max = 1\nINVARIANT NoOverSpawn\n")
        return root
    return make


def test_a_length_snapshot_and_its_range_are_written_by_len_and_the_loop(lenapp):
    root = lenapp("lenapp.pool.Pool._workers:len")
    c = _confirm(root, "lenapp", "Overspawn")
    todo = _effects(c, "todo")
    assert todo and all(e.status == "pass" for e in todo), [e.reason for e in todo]
    assert any("reads `len(self._workers)`" in e.reason for e in todo)
    assert any("advances `for _ in range(len(self._workers), self._max)`" in e.reason for e in todo)
    assert c.verdict == "confirmed", c.reasons
    assert tagged_forms.resolves(build_index(str(root)), "lenapp.pool.Pool._workers:len")


def test_control_the_iteration_form_on_a_range_over_the_length_stays_a_mismatch(lenapp):
    """The shape before the form existed: ``:iter`` names an iteration of _workers (``each`` makes one), which
    the snapshot's steps never make."""
    c = _confirm(lenapp("lenapp.pool.Pool._workers:iter"), "lenapp", "Overspawn")
    assert c.verdict == "mismatch" and any("never iterates _workers" in r for r in c.reasons), c.reasons


def test_control_a_collection_never_measured_names_nothing(lenapp):
    c = _confirm(lenapp("lenapp.pool.Pool._max:len"), "lenapp", "Overspawn")
    assert c.verdict == "uncertain"
    assert any("never reads len(_max)" in r for r in c.reasons), c.reasons


def test_control_a_step_inside_the_loop_body_does_not_advance_it(lenapp, tmp_path):
    """A step from one body line to another (no header, no exit through the loop's end) writes no ``:len`` state."""
    root = lenapp("lenapp.pool.Pool._workers:len")
    d = root / "lenapp" / ".deixon"
    text = (d / "Overspawn.tla").read_text().replace(
        "\\* @at lenapp/pool.py: self._workers[id(w)] = w within Pool.adjust",
        "\\* @at lenapp/pool.py: w = object() within Pool.adjust").replace(
        'Spawn(t) == /\\ pc[t] = "spawn"\n            /\\ workers\' = workers + 1\n',
        'Spawn(t) == /\\ pc[t] = "spawn"\n            /\\ workers\' = workers + 1\n'
        '            /\\ pc[t] # "never"\n').replace(
        'IF todo[t] > 1 THEN "spawn" ELSE "done"]', 'IF todo[t] > 1 THEN "spawn" ELSE "store"]').replace(
        "Done == ", "\\* @at lenapp/pool.py: self._workers[id(w)] = w within Pool.adjust\n"
        "Store(t) == /\\ pc[t] = \"store\" /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<workers, todo>>\n\n"
        "Done == ").replace("Snap(t) \\/ Spawn(t)", "Snap(t) \\/ Spawn(t) \\/ Store(t)")
    (d / "Overspawn.tla").write_text(text)
    c = _confirm(root, "lenapp", "Overspawn")
    spawn = [e for e in _effects(c, "todo") if "w = object()" in e.reason or "(u spawn)" in e.reason
             or "(m spawn)" in e.reason]
    assert spawn and all(e.status == "mismatch" for e in spawn), [e.reason for e in _effects(c, "todo")]


# ============================================================================ end: <library.Class>:ended

END_CODE = {
    "endapp/__init__.py": "",
    "endapp/svc.py": '''\
        import multiprocessing
        import threading
        import time


        class Service:
            def __init__(self):
                self.queue = []
                self._stopping = False
                self._thread = threading.Thread(target=self._run)
                self._thread.start()

            def _run(self):
                while not self._stopping:
                    time.sleep(0.01)
                return

            def stop(self):
                self._stopping = True

            def submit(self, item):
                if self._thread.is_alive():
                    self.queue.append(item)


        def _worker(q):
            while True:
                item = q.get()
                if item is None:
                    return
                print(item)


        class Pool:
            def __init__(self):
                self._procs = {}
                self._q = multiprocessing.Queue()

            def spawn(self):
                p = multiprocessing.Process(target=_worker, args=(self._q,))
                p.start()
                self._procs[p.pid] = p

            def reap(self):
                for pid, p in list(self._procs.items()):
                    if p.exitcode is not None:
                        del self._procs[pid]
        ''',
}


def _orphan(alive_tag: str, *, seen: bool = False, exit_at: str = "return") -> str:
    """The submit-after-exit race: the caller checks is_alive(), the worker thread's target returns, the caller
    queues work no thread will take. ``seen``: the caller's check also records what it observed, in a variable tagged
    ``threading.Thread:ended``."""
    seen_decl = "    \\* @code threading.Thread:ended\n    seen,\n" if seen else ""
    seen_vars = ", seen" if seen else ""
    seen_init = "        /\\ seen = FALSE\n" if seen else ""
    seen_check = "            /\\ seen' = ~alive\n" if seen else ""
    seen_unch = ", seen" if seen else ""
    tick = ""
    if exit_at != "return":
        tick = (f'\\* @at endapp/svc.py: {exit_at} within Service._run\n'
                f'Tick(t) == /\\ t = "w" /\\ pc[t] = "exit"\n'
                f'           /\\ alive\' = FALSE\n'
                f'           /\\ pc\' = [pc EXCEPT ![t] = "leave"]\n'
                f'           /\\ UNCHANGED <<queued{seen_unch}>>\n\n'
                f'\\* @at endapp/svc.py: return within Service._run\n'
                f'Leave(t) == /\\ t = "w" /\\ pc[t] = "leave"\n'
                f'            /\\ pc\' = [pc EXCEPT ![t] = "done"]\n'
                f'            /\\ UNCHANGED <<alive, queued{seen_unch}>>\n\n')
        worker = "Tick(t) \\/ Leave(t)"
    else:
        tick = ('\\* @at endapp/svc.py: return within Service._run\n'
                'Exit(t) == /\\ t = "w" /\\ pc[t] = "exit"\n'
                '           /\\ alive\' = FALSE\n'
                '           /\\ pc\' = [pc EXCEPT ![t] = "done"]\n'
                f'           /\\ UNCHANGED <<queued{seen_unch}>>\n\n')
        worker = "Exit(t)"
    return rf'''---- MODULE Orphan ----
EXTENDS Integers

VARIABLES
    \* @code {alive_tag}
    alive,
    \* @code endapp.svc.Service.queue
    queued,
{seen_decl}    pc

vars == <<alive, queued{seen_vars}, pc>>
T == {{"c", "w"}}

Init == /\ alive = TRUE
        /\ queued = 0
{seen_init}        /\ pc = [t \in T |-> IF t = "c" THEN "check" ELSE "exit"]

\* @at endapp/svc.py: if self._thread.is_alive(): within Service.submit
Check(t) == /\ t = "c" /\ pc[t] = "check"
{seen_check}            /\ pc' = [pc EXCEPT ![t] = IF alive THEN "append" ELSE "done"]
            /\ UNCHANGED <<alive, queued>>

\* @at endapp/svc.py: self.queue.append(item) within Service.submit
Append(t) == /\ t = "c" /\ pc[t] = "append"
             /\ queued' = queued + 1
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<alive{seen_unch}>>

{tick}Done == /\ \A t \in T : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in T : Check(t) \/ Append(t) \/ {worker}) \/ Done

Spec == Init /\ [][Next]_vars

NoOrphan == alive \/ queued = 0
====
'''


def _one(name: str, tag: str, at: str, func: str) -> str:
    return rf'''---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \* @code {tag}
    v,
    pc

vars == <<v, pc>>

Init == /\ v = 0
        /\ pc = [t \in {{"s"}} |-> "go"]

\* @at endapp/svc.py: {at} within {func}
Go(t) == /\ pc[t] = "go"
         /\ v' = 1
         /\ pc' = [pc EXCEPT ![t] = "done"]

Done == /\ \A t \in {{"s"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"s"}} : Go(t)) \/ Done

Spec == Init /\ [][Next]_vars

Unchanged == v = 0
====
'''


@pytest.fixture()
def endapp(tmp_path):
    def make(name: str, text: str, inv: str) -> Path:
        root = tmp_path / name
        if not root.exists():
            _write(root, END_CODE)
        d = root / "endapp" / ".deixon"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text(f"SPECIFICATION Spec\nINVARIANT {inv}\n")
        return root
    return make


def test_a_thread_whose_target_returns_ends_with_no_call(endapp):
    c = _confirm(endapp("Orphan", _orphan("threading.Thread.start threading.Thread:ended"), "NoOrphan"),
                 "endapp", "Orphan")
    (e,) = _effects(c, "alive")
    assert e.status == "pass" and "runs endapp.svc.Service._run (a threading.Thread's target) to its end" in e.reason
    assert c.verdict == "confirmed", c.reasons


def test_control_without_the_form_the_end_is_a_mismatch(endapp):
    """A resize-alive shape: the worker's exit makes none of start/terminate/kill."""
    c = _confirm(endapp("Orphan", _orphan("threading.Thread.start"), "NoOrphan"), "endapp", "Orphan")
    assert c.verdict == "mismatch" and any("never calls threading.Thread.start" in r for r in c.reasons), c.reasons


def test_control_a_step_that_does_not_reach_the_targets_end_is_a_mismatch(endapp):
    c = _confirm(endapp("Orphan", _orphan("threading.Thread:ended", exit_at="time.sleep(0.01)"), "NoOrphan"),
                 "endapp", "Orphan")
    (e,) = _effects(c, "alive")
    assert e.status == "mismatch" and "runs a threading.Thread's target to its end or reads is_alive()" in e.reason


def test_an_is_alive_read_is_where_the_code_observes_the_end(endapp):
    c = _confirm(endapp("Orphan", _orphan("threading.Thread.start threading.Thread:ended", seen=True), "NoOrphan"),
                 "endapp", "Orphan")
    seen = _effects(c, "seen")
    assert seen and seen[0].status == "pass" and "reads `self._thread.is_alive()`" in seen[0].reason, seen
    assert c.verdict == "confirmed", c.reasons


def test_a_process_target_and_an_exitcode_read(endapp):
    c = _confirm(endapp("PExit", _one("PExit", "multiprocessing.Process:ended", "return", "_worker"), "Unchanged"),
                 "endapp", "PExit")
    (e,) = _effects(c, "v")
    assert e.status == "pass" and "runs endapp.svc._worker (a multiprocessing.Process's target)" in e.reason
    c = _confirm(endapp("PRead", _one("PRead", "multiprocessing.Process:ended", "if p.exitcode is not None:",
                                      "Pool.reap"), "Unchanged"), "endapp", "PRead")
    (e,) = _effects(c, "v")
    assert e.status == "pass" and "reads `p.exitcode`" in e.reason, e.reason
    # control: a thread's form does not name the process target, nor exitcode
    c = _confirm(endapp("PThr", _one("PThr", "threading.Thread:ended", "return", "_worker"), "Unchanged"),
                 "endapp", "PThr")
    assert _effects(c, "v")[0].status == "mismatch"


def test_control_a_class_with_no_target_names_nothing(endapp):
    c = _confirm(endapp("TTimer", _one("TTimer", "threading.Timer:ended", "return", "_worker"), "Unchanged"),
                 "endapp", "TTimer")
    assert c.verdict == "uncertain" and any("no threading.Timer target the facts resolve" in r for r in c.reasons)
    index = build_index(str(endapp("TTimer", _one("TTimer", "threading.Timer:ended", "return", "_worker"),
                                   "Unchanged")))
    assert tagged_forms.resolves(index, "threading.Timer:ended")          # the lint accepts it: a real class
    assert not tagged_forms.resolves(index, "threading.Event:ended")      # not a thread, timer or process
    assert not tagged_forms.resolves(index, "endapp.svc.Service:ended")   # a project class deriving from none


# ============================================================================ cov: coverage resolves forms as lint does

COV_CODE = {
    "covapp/__init__.py": "",
    "covapp/m.py": '''\
        import threading


        class Reg:
            def __init__(self):
                self._d = {}
                self.count = 0

            def sweep(self):
                for k in self._d:
                    print(k)

            def sweep_snapshot(self):
                keys = list(self._d)
                for k in keys:
                    print(k)

            def bump(self):
                self.count += 1

            def size(self):
                return len(self._d)


        def patch(q, hook):
            q._put = hook


        def _helper(q):
            q._put = None


        def wait_on(timeout):
            lock = threading.Condition()
            with lock:
                lock.wait(timeout)


        def start():
            t = threading.Thread(target=wait_on, args=(1,))
            t.start()
            return t
        ''',
}

COV_SPEC = r'''---- MODULE Cov ----
EXTENDS Naturals

VARIABLES
    \* @code covapp.m.Reg._d:iter covapp.m.Reg.sweep_snapshot.keys:iter
    it,
    \* @code covapp.m.Reg.count:tmp
    tmp,
    \* @code covapp.m.Reg._d:len
    n,
    \* @code threading.Thread.start threading.Thread:ended
    life,
    \* @code covapp.m.patch.q._put
    hooked,
    \* @code covapp.m.wait_on.lock
    holder,
    \* @code threading.Timer.cancel
    timer,
    \* @code covapp.m.Reg._gone
    gone,
    \* @code covapp.m.Reg._nope:iter
    nope

vars == <<it, tmp, n, life, hooked, holder, timer, gone, nope>>

Init == /\ it = 0 /\ tmp = 0 /\ n = 0 /\ life = 0 /\ hooked = 0 /\ holder = 0 /\ timer = 0 /\ gone = 0 /\ nope = 0

\* @code covapp.m._helper.q._put
Unhook == /\ hooked' = 0
          /\ UNCHANGED <<it, tmp, n, life, holder, timer, gone, nope>>

\* @code covapp.m.Reg.sweep_snapshot.keys:iter
Sweep == /\ it' = 1
         /\ UNCHANGED <<tmp, n, life, hooked, holder, timer, gone, nope>>

Next == Unhook \/ Sweep

Spec == Init /\ [][Next]_vars
====
'''


@pytest.fixture()
def covapp(tmp_path):
    root = _write(tmp_path / "cov", COV_CODE)
    d = root / "covapp" / ".deixon"
    d.mkdir(parents=True)
    (d / "Cov.tla").write_text(COV_SPEC)
    (d / "Cov.cfg").write_text("SPECIFICATION Spec\n")
    return root


def test_coverage_calls_only_real_stale_tags_stale(covapp):
    index = build_index(str(covapp))
    (row,) = [r for r in coverage_map(index) if r.bundle == "covapp"]
    assert row.stale_tags == ["covapp.m.Reg._gone", "covapp.m.Reg._nope:iter"], row.stale_tags


def test_coverage_and_the_lint_decide_with_one_rule(covapp):
    """A reference is stale in coverage exactly when the lint (compose/check.py's ``code_symbols``) rejects it."""
    from deixon_engine.lints.tla import lint_tags
    index = build_index(str(covapp))
    spec = covapp / "covapp" / ".deixon" / "Cov.tla"
    refs = spec_code_refs(spec)
    symbols = {r for r in refs if tagged_forms.names_code(index, r)}
    unknown = sorted({f.message.split(" cites ")[1].split(",")[0] for f in
                      lint_tags(load_module(spec), load_cfg(spec.with_suffix(".cfg")), code_symbols=symbols)
                      if f.code == "TAG-CODE-UNKNOWN"})
    (row,) = [r for r in coverage_map(index) if r.bundle == "covapp"]
    assert unknown == row.stale_tags


def test_a_form_written_in_a_private_function_claims_it(covapp):
    index = build_index(str(covapp))
    (row,) = [r for r in coverage_map(index) if r.bundle == "covapp"]
    assert "covapp.m._helper" in row.modelled_private, row.modelled_private
    assert "covapp.m.Reg.sweep_snapshot" in row.modelled or "covapp.m.Reg.sweep_snapshot" in row.modelled_private
    assert tagged_forms.form_function(index, "covapp.m._helper.q._put") == "covapp.m._helper"
    assert tagged_forms.form_function(index, "covapp.m.Reg.sweep_snapshot.keys:iter") == "covapp.m.Reg.sweep_snapshot"
    # an attribute's form, a library form and an ordinary reference name no function
    assert [tagged_forms.form_function(index, r) for r in ("covapp.m.Reg._d:iter", "threading.Thread:ended",
                                                           "threading.Timer.cancel", "covapp.m.Reg.sweep")] == [None] * 4


# ============================================================================ lib: the F5 placeholder's library form

PLACEHOLDER = r'''---- MODULE Crash ----
EXTENDS Naturals

VARIABLES
    \* @code covapp.m.Reg.count
    x

Init == x = 0

\* @origin generated
\* F5 failure model (answered by cr-test): a worker thread or process dies at any point
\* {TAG}
\* @not-checked not modelled yet: the body is a placeholder
WorkerCrash(w) == FALSE

Next == x' = x

Spec == Init /\ [][Next]_x
====
'''


def _lint(covapp: Path, tag: str):
    from deixon_engine.lints.tla import lint_tags, lint_variable_kinds
    index = build_index(str(covapp))
    d = covapp / "covapp" / ".deixon"
    (d / "Crash.tla").write_text(PLACEHOLDER.replace("{TAG}", tag))
    (d / "Crash.cfg").write_text("SPECIFICATION Spec\n")
    mod, cfg = load_module(d / "Crash.tla"), load_cfg(d / "Crash.cfg")
    symbols = {r for r in spec_code_refs(d / "Crash.tla") if tagged_forms.names_code(index, r)}
    rules = [f.code for f in lint_variable_kinds(mod, cfg, code_index=index) + lint_tags(mod, cfg, code_symbols=symbols)]
    (row,) = [r for r in coverage_map(index) if r.bundle == "covapp"]
    return rules, row


def test_the_library_form_on_the_placeholder_is_lint_clean_as_code_not_external(covapp):
    rules, row = _lint(covapp, "@code threading.Thread.is_alive")
    assert rules == [] and "threading.Thread.is_alive" not in row.stale_tags, (rules, row.stale_tags)
    rules, _ = _lint(covapp, "@external threading.Thread.is_alive")
    assert rules == ["TAG-EXTERNAL-MISPLACED"]          # why the template must say @code (proposed hunk)


def test_the_templates_documented_library_form_is_lint_clean(covapp):
    from deixon_engine.skeleton.tla import _failure_defs
    (d,) = _failure_defs({"failure:worker_kill": {"answer": "yes", "by": "maintainer", "client": CLIENT}}, set())
    line = next(c for c in d.comments if c.startswith("template:"))
    form = line.split("for a library call")[0].rsplit(",", 1)[-1].strip().split(" <")[0]
    rules, _ = _lint(covapp, f"{form} threading.Thread.is_alive")
    assert rules == [], (line, rules)


def test_the_packages_are_never_imported(lenapp, endapp):
    _confirm(lenapp("lenapp.pool.Pool._workers:len"), "lenapp", "Overspawn")
    assert not any(m.split(".")[0] in ("lenapp", "endapp", "spool", "covapp") for m in sys.modules)
