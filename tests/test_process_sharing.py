"""Process-level concurrency, phase 2: process contexts,
shared-memory objects by start method, and lifecycle facts (``index/process_sharing.py``).

A typical ``cli.main`` waits for its worker processes with ``while any(p.exitcode is None ...)``, a
check of the children that their exit races. Every case below sits beside its twin (shared / not shared, locked /
unlocked, ordered / not ordered), so each test fails on an engine without process sharing (no process context, no
candidate) and
on one that over-shares, drops or refutes. The tests read only public fields (``process_contexts``, ``process_facts``,
``candidates``, ``questions``), so on an engine without process sharing each fails on its own assertion.

Every fixture is a small package written to a temporary directory; nothing is imported or run.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import deixon_engine.index.concurrency as conc
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

NA = "n/a (separate processes)"

CASES = '''
"""Process-sharing shapes (tests/test_process_sharing.py). Never imported or run."""
import multiprocessing
import threading

LOCK = threading.Lock()
SPAWN = multiprocessing.get_context("spawn")
FORK = multiprocessing.get_context("fork")
G_SPAWN = SPAWN.Value("i", 0)
G_FORK = FORK.Value("i", 0)
G_PLAIN = {}


def bump(counter, data):
    counter.value += 1                              # CHILD-BUMP
    data.append(1)                                  # CHILD-APPEND


def plain_and_value():
    counter = multiprocessing.Value("i", 0)
    data = []
    p = SPAWN.Process(target=bump, args=(counter, data))
    p.start()
    counter.value += 1                              # PARENT-BUMP
    data.append(2)                                  # PARENT-APPEND
    p.join()


def locked_bump(counter):
    with LOCK:
        counter.value += 1                          # CHILD-LOCKED


def lock_around_value():
    counter = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=locked_bump, args=(counter,))
    p.start()
    with LOCK:
        counter.value += 1                          # PARENT-LOCKED
    p.join()


def racy_child(v):
    n = v.value                                     # CHILD-READ
    v.value = n + 1                                 # CHILD-WRITE


def never_refuted():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=racy_child, args=(v,))
    p.start()
    v.value = 0                                     # PARENT-WRITE
    p.join()


def work():
    return 0                                        # WORK-END


def idle():
    return 0


def wait_children():
    procs = []
    for _ in range(2):
        p = SPAWN.Process(target=work)
        p.start()
        procs.append(p)
    while any(q.exitcode is None for q in procs):   # EXITCODE-CHECK
        for q in procs:
            q.join(timeout=1)                       # JOIN-TIMEOUT
            if not q.is_alive():                    # IS-ALIVE
                break


def joined_child():
    p = SPAWN.Process(target=idle)
    p.start()
    p.join()
    return p.exitcode                               # AFTER-JOIN


def unknown_method():
    p = multiprocessing.Process(target=work)
    p.start()
    p.join()


def use_spawn_global():
    G_SPAWN.value += 1                              # SPAWN-GLOBAL-CHILD
    G_PLAIN["k"] = 1                                # PLAIN-GLOBAL-CHILD


def spawn_global():
    p = SPAWN.Process(target=use_spawn_global)
    p.start()
    G_SPAWN.value += 1                              # SPAWN-GLOBAL-PARENT
    G_PLAIN["k"] = 2
    p.join()


def use_fork_global():
    G_FORK.value += 1                               # FORK-GLOBAL-CHILD


def fork_global():
    p = FORK.Process(target=use_fork_global)
    p.start()
    G_FORK.value += 1                               # FORK-GLOBAL-PARENT
    p.join()


def child_idle(v):
    return 0                                        # PP-CHILD-IDLE


def pp_helper(v):
    v.value = 2                                     # PP-WRITE-HELPER


def pp_unlocked():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=child_idle, args=(v,))
    p.start()
    v.value = 1                                     # PP-WRITE-STARTER
    pp_helper(v)                                    # PP-HELPER-CALL
    p.join()


def pp_locked_helper(v):
    with LOCK:
        v.value = 3                                 # PP-LOCKED-HELPER


def pp_locked():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=child_idle, args=(v,))
    p.start()
    with LOCK:
        v.value = 1                                 # PP-LOCKED-STARTER
    pp_locked_helper(v)
    p.join()


def pp_touch(v):
    v.value += 1                                    # PP-TOUCH-CHILD


def pp_mixed():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=pp_touch, args=(v,))
    p.start()
    v.value = 1                                     # PP-MIXED-STARTER
    pp_helper(v)                                    # PP-MIXED-HELPER-CALL
    p.join()


def pp_nested():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=child_idle, args=(v,))

    def writer():
        v.value = 9                                 # PP-NESTED-WRITER

    p.start()
    v.value = 1                                     # PP-NESTED-STARTER
    writer()
    p.join()


def life_two_readers():
    p = SPAWN.Process(target=child_idle, args=(multiprocessing.Value("i", 0),))
    p.start()
    a = p.exitcode                                  # PP-LIFE-READ-1
    b = p.exitcode                                  # PP-LIFE-READ-2
    p.join()


def pp_child_a(v):
    return 0                                        # PP-CHILD-A


def pp_child_b(v):
    return 0                                        # PP-CHILD-B


def pp_disjoint():
    v = multiprocessing.Value("i", 0)
    p1 = SPAWN.Process(target=pp_child_a, args=(v,))
    p1.start()
    pp_helper(v)                                    # PP-DISJOINT-HELPER
    p1.join()
    p2 = SPAWN.Process(target=pp_child_b, args=(v,))
    p2.start()
    v.value = 1                                     # PP-DISJOINT-STARTER
    p2.join()


def pp_ordered_touch(v):
    v.value += 1                                    # PP-ORDERED-TOUCH-CHILD


def pp_ordered():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=pp_ordered_touch, args=(v,))
    p.start()
    v.value = 1                                     # PP-ORDERED-STARTER

    def worker():
        v.value = 2                                 # PP-ORDERED-THREAD-WRITE

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    p.join()
'''


FORK_CASES = '''
"""Process sharing with fork sites: Process.start() under fork is a fork site; after_in_child runs in the child. Never run."""
import multiprocessing
import os
import threading

FORKCTX = multiprocessing.get_context("fork")


def _before():
    pass


def _after_parent():
    pass


def _after_child():
    pass


os.register_at_fork(before=_before, after_in_parent=_after_parent, after_in_child=_after_child)


def child_main(v):
    v.value = 1                                     # FORKED-CHILD-WRITE


def poll():
    pass


def fork_with_thread():
    v = multiprocessing.Value("i", 0)
    t = threading.Thread(target=poll)
    t.start()
    p = FORKCTX.Process(target=child_main, args=(v,))
    p.start()                                       # START-AFTER-THREAD
    seen = v.value                                  # FORKED-PARENT-READ
    p.join()
    t.join()
    return seen
'''


R03_CASES = '''
"""Grand-nested closure captures through the process frontier (R-03). Never imported or run."""
import multiprocessing
import threading

LOCK = threading.Lock()
SPAWN = multiprocessing.get_context("spawn")
FORK = multiprocessing.get_context("fork")


def fx_grand():
    v = FORK.Value("i", 0)                               # GRAND-V
    def mid():
        def target():
            v.value = 1                               # GRAND-CHILD-WRITE
        p = FORK.Process(target=target)               # GRAND-CTOR
        p.start()                                     # GRAND-START
        v.value = 2                                   # GRAND-PARENT-WRITE
        p.join()
    mid()


def fx_followed(t):
    v = FORK.Value("i", 0)                             # FOLLOWED-V
    def target():
        v.value = 1                                   # FOLLOWED-CHILD-WRITE
    p = FORK.Process(target=t)                        # FOLLOWED-CTOR
    p.start()                                         # FOLLOWED-START
    v.value = 2                                       # FOLLOWED-PARENT-WRITE
    p.join()
    def caller():
        fx_followed(target)
    caller()


def fx_single():
    v = FORK.Value("i", 0)                              # SINGLE-V
    def target():
        v.value = 1                                   # SINGLE-CHILD-WRITE
    p = FORK.Process(target=target)                   # SINGLE-CTOR
    p.start()                                         # SINGLE-START
    v.value = 2                                       # SINGLE-PARENT-WRITE
    p.join()


def fx_grand_spawn():
    v = SPAWN.Value("i", 0)
    def mid():
        def target():
            v.value = 3                               # GSPAWN-CHILD-WRITE
        p = SPAWN.Process(target=target)              # GSPAWN-CTOR
        p.start()                                     # GSPAWN-START
        v.value = 4                                   # GSPAWN-PARENT-WRITE
        p.join()
    mid()


def fx_deep_child(v):
    v.value = 2                                       # DEEP-CHILD-WRITE


def fx_deep_parent():
    v = multiprocessing.Value("i", 0)
    def mid():
        def writer():
            v.value = 1                               # DEEP-PARENT-WRITE
        writer()
    p = SPAWN.Process(target=fx_deep_child, args=(v,))
    p.start()
    mid()
    p.join()


def fx_overlap_child(v):
    v.value = 2                                       # OVERLAP-CHILD-WRITE


def fx_overlap():
    v = multiprocessing.Value("i", 0)                   # OVERLAP-V
    def mid():
        def writer():
            v.value = 1                               # OVERLAP-WRITE
        writer()
    p = SPAWN.Process(target=fx_overlap_child, args=(v,))
    p.start()
    mid()
    p.join()


def fx_idle(v):
    return 0


def fx_deep_pair():
    v = multiprocessing.Value("i", 0)
    def mid1():
        def writer1():
            v.value = 1                               # PAIR-WRITE-1
        writer1()
    def mid2():
        def writer2():
            v.value = 2                               # PAIR-WRITE-2
        writer2()
    p = SPAWN.Process(target=fx_idle, args=(v,))
    p.start()
    mid1()
    mid2()
    p.join()


def fx_deep_pair_locked():
    v = multiprocessing.Value("i", 0)
    def mid1():
        def writer1():
            with LOCK:
                v.value = 1                           # PAIR-LOCKED-1
        writer1()
    def mid2():
        def writer2():
            with LOCK:
                v.value = 2                           # PAIR-LOCKED-2
        writer2()
    p = SPAWN.Process(target=fx_idle, args=(v,))
    p.start()
    mid1()
    mid2()
    p.join()


def fx_callee_hit():
    v = FORK.Value("i", 0)                         # HIT-V
    def helper():
        v.value = 1                                   # HIT-HELPER-WRITE
    def target():
        n = v.value                                   # HIT-TARGET-TOUCH
        helper()
    p = FORK.Process(target=target)
    p.start()
    v.value = 2                                       # HIT-PARENT-WRITE
    p.join()


def fx_callee_miss():
    v = FORK.Value("i", 0)
    def helper():
        v.value = 1                                   # MISS-HELPER-WRITE
    def target():
        helper()
    p = FORK.Process(target=target)
    p.start()
    v.value = 2                                       # MISS-PARENT-WRITE
    p.join()
'''


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("procshare") / "procshare"
    pkg = r / "procshareapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Process-sharing fixtures."""\n')
    (pkg / "cases.py").write_text(textwrap.dedent(CASES))
    (pkg / "forks.py").write_text(textwrap.dedent(FORK_CASES))
    (pkg / "r03.py").write_text(textwrap.dedent(R03_CASES))
    return r


@pytest.fixture(scope="module")
def facts(root):
    return concurrency_facts(build_index(root))


def line(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def rline(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(R03_CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def pcands(facts, starter: str, suffix: str = "", mod: str = "cases"):
    """The cross-process candidates (gil "n/a (separate processes)" or a process context) on items of ``starter``."""
    pre = f"procshareapp.{mod}.{starter}."
    return [c for c in facts.candidates if c.state.startswith(pre) and c.state.endswith(suffix)
            and any(x.startswith(("process:", "fork:")) for x in c.contexts)]


def pair_lines(c) -> set[tuple]:
    return {(a.function.rsplit(".", 1)[-1], a.line, a.rw) for p in c.pairs for a in p}


def pp_cands(facts, starter: str, suffix: str = "", mod: str = "cases"):
    """The plain (thread-rule) parent-parent candidates on items of ``starter``: no process context and
    not a ProcessCandidate (which is how a second same-state candidate stays separable)."""
    pre = f"procshareapp.{mod}.{starter}."
    return [c for c in facts.candidates if c.state.startswith(pre) and c.state.endswith(suffix)
            and not isinstance(c, conc.ProcessCandidate)
            and not any(x.startswith(("process:", "fork:")) for x in c.contexts)]


def pctx(facts, target: str):
    return next((c for c in getattr(facts, "process_contexts", []) if c.id == f"process:procshareapp.cases.{target}"),
                None)


def test_plain_object_passed_to_spawned_process_not_shared(facts):
    ctx = pctx(facts, "bump")
    assert ctx is not None and ctx.kind == "process"
    ns = [x for x in getattr(facts, "process_facts", {}).get("not_shared", []) if x.get("parameter") == "data"]
    assert ns and "plain object" in ns[0]["why"] and "copy" in ns[0]["why"], ns
    states = {c.state for c in pcands(facts, "plain_and_value")}
    assert not any(".data@" in s for s in states), states        # the plain list: not shared
    assert any(".counter@" in s for s in states), states         # its twin, a Value in the same start: shared
    # the parent's and the child's appends to the list are never paired as one object
    for c in facts.candidates:
        assert ("bump", line("CHILD-APPEND"), "write") not in pair_lines(c)


def test_value_used_by_parent_and_child_is_cross_process_candidate(facts):
    cs = [c for c in pcands(facts, "plain_and_value") if ".counter@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert c.kind == "cross-context" and set(c.contexts) == {"caller", "process:procshareapp.cases.bump"}
    assert c.gil == NA and "separate processes" in c.gil_note
    lines = pair_lines(c)
    assert ("bump", line("CHILD-BUMP"), "write") in lines
    assert ("plain_and_value", line("PARENT-BUMP"), "write") in lines or \
        ("plain_and_value", line("PARENT-BUMP"), "read") in lines
    assert getattr(c, "item_kind", "") == "shm" and getattr(c, "start_method", []) == ["spawn"]


def test_threading_lock_around_value_never_drops_it(facts):
    cs = pcands(facts, "lock_around_value")
    cs = [c for c in cs if ".counter@" in c.state]
    assert len(cs) == 1, [c.state for c in pcands(facts, "lock_around_value")]
    c = cs[0]
    assert ("locked_bump", line("CHILD-LOCKED"), "write") in pair_lines(c)
    assert any(line("PARENT-LOCKED") == a.line for p in c.pairs for a in p)
    # every pair holds the lock by name: lowered and asked, never dropped
    assert all(set(p[0].locks) & set(p[1].locks) for p in c.pairs)
    assert getattr(c, "lock_question", "") and "one object in both processes" in c.lock_question
    q = next((q for q in facts.questions if q.id == c.question), None)
    assert q is not None and c.state in q.states and "Threading locks copy on fork" in q.question
    twin = [x for x in pcands(facts, "plain_and_value") if ".counter@" in x.state][0]
    assert c.score < twin.score                                   # lower rank than the unlocked twin


def test_process_pair_never_refuted(root, facts, monkeypatch):
    cs = [c for c in pcands(facts, "never_refuted") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert {("racy_child", line("CHILD-WRITE"), "write"), ("never_refuted", line("PARENT-WRITE"), "write")} <= \
        pair_lines(c) or ("racy_child", line("CHILD-READ"), "read") in pair_lines(c)
    # the thread rules alone find no switch point in the child's read-then-write: across processes that refutes nothing
    assert any(w.switch is False for w in c.windows)
    assert c.gil == NA and "unreachable" in c.gil_note
    assert not any(x.gil == "unreachable" for x in facts.candidates if x.state.startswith("procshareapp.cases.")
                   and any(k.startswith("process:") for k in x.contexts))
    # nothing process sharing does removes or changes another candidate
    monkeypatch.setattr(conc, "PROCESS_SHARING", False)
    off = concurrency_facts(build_index(root))
    mine = {x.state for x in facts.candidates if any(k.startswith(("process:", "fork:")) for k in x.contexts)}
    # parent-parent candidates are plain thread candidates on a process-shared state (no process context);
    # they are process-sharing findings too, so the on/off equality compares everything process sharing does
    # not touch, i.e. every state outside raw_process_shared.
    mine |= set(getattr(facts._engine, "raw_process_shared", {}))
    assert mine and not any(x.state in mine for x in off.candidates)
    on = [x for x in facts.candidates if x.state not in mine]
    key = lambda x: (x.state, x.kind, x.gil, x.score, tuple(x.contexts), len(x.pairs), tuple(x.notes))  # noqa: E731
    assert sorted(map(key, on)) == sorted(map(key, off.candidates))


def test_child_exit_vs_parent_exitcode_check_then_act(facts):
    cs = pcands(facts, "wait_children", ":lifecycle")
    assert len(cs) == 1
    c = cs[0]
    assert c.gil == NA and "process:procshareapp.cases.work" in c.contexts
    lines = pair_lines(c)
    assert ("work", line("WORK-END"), "write") in lines            # the child's exit
    assert ("wait_children", line("EXITCODE-CHECK"), "read") in lines
    assert ("wait_children", line("IS-ALIVE"), "read") in lines or ("wait_children", line("IS-ALIVE"), "write") in lines
    assert ("wait_children", line("JOIN-TIMEOUT"), "read") in lines
    # the twin: exitcode read after a join() with no timeout is ordered after the exit: no candidate
    assert pcands(facts, "joined_child", ":lifecycle") == []


def test_unknown_start_method_is_a_question(facts):
    starts = {s["function"].rsplit(".", 1)[-1]: s for s in getattr(facts, "process_facts", {}).get("starts", [])}
    assert starts["unknown_method"]["methods"] == ["default"]
    qs = [q for q in facts.questions if "Which multiprocessing start method" in q.question]
    about = {q.about.rsplit(".", 1)[-1] for q in qs}
    assert "unknown_method" in about, [q.about for q in qs]
    # one short form; the numbered choices (fork, spawn, forkserver) carry the methods
    assert "does not set one on every path" in next(q for q in qs if q.about.endswith("unknown_method")).question
    # the twins: get_context("spawn") and get_context("fork") are read where the code sets them, no question
    assert starts["plain_and_value"]["methods"] == ["spawn"] and starts["fork_global"]["methods"] == ["fork"]
    assert not about & {"plain_and_value", "fork_global", "spawn_global"}


def test_global_under_explicit_spawn_not_shared(facts):
    ns = getattr(facts, "process_facts", {}).get("not_shared", [])
    g = [x for x in ns if x["object"] == "procshareapp.cases.G_SPAWN"]
    assert g and "spawn" in g[0]["why"] and "re-imports" in g[0]["why"], ns
    p = [x for x in ns if x["object"] == "procshareapp.cases.G_PLAIN"]
    assert p and "plain object" in p[0]["why"]
    assert not any(c.state in ("procshareapp.cases.G_SPAWN", "procshareapp.cases.G_PLAIN") and
                   "process:procshareapp.cases.use_spawn_global" in c.contexts for c in facts.candidates)
    # the twin: the same shape under get_context("fork") is inherited, so shared
    f = [c for c in facts.candidates if c.state == "procshareapp.cases.G_FORK"
         and "process:procshareapp.cases.use_fork_global" in c.contexts]
    assert len(f) == 1 and f[0].gil == NA and getattr(f[0], "inherited", False)
    assert {("use_fork_global", line("FORK-GLOBAL-CHILD"), "write")} <= pair_lines(f[0])


def fline(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(FORK_CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def test_process_start_under_fork_is_an_r63_fork_site_and_after_in_child_runs_in_the_child(facts):
    reach = set(facts._engine.closures["caller"][0])
    # the forking thread runs before and after_in_parent at p.start(); after_in_child runs in the child
    assert {"procshareapp.forks._before", "procshareapp.forks._after_parent"} <= reach
    assert "procshareapp.forks._after_child" not in reach
    ctx = next((c for c in getattr(facts, "process_contexts", []) if c.id == "process:procshareapp.forks.child_main"), None)
    assert ctx is not None and "procshareapp.forks._after_child" in ctx.entries
    # a thread started before the fork: a fact and a signal on the start's candidates, never a verdict
    fw = [x for x in getattr(facts, "process_facts", {}).get("fork_while_threads", [])
          if x["function"] == "procshareapp.forks.fork_with_thread"]
    assert fw and fw[0]["fork"].endswith(f":{fline('START-AFTER-THREAD')}") and fw[0]["threads"]
    c = next(c for c in facts.candidates if c.state.startswith("procshareapp.forks.fork_with_thread.v@"))
    assert c.gil == NA and getattr(c, "fork_threads", [])
    assert {("child_main", fline("FORKED-CHILD-WRITE"), "write"),
            ("fork_with_thread", fline("FORKED-PARENT-READ"), "read")} <= pair_lines(c)


# ---------------------------------------------------------------- B6 parent-parent pairs


def test_parent_parent_unlocked_writers_are_thread_candidate(facts):
    cs = [c for c in pp_cands(facts, "pp_unlocked") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert c.kind == "caller-caller" and c.contexts == ["caller", "caller"]
    assert c.gil != NA and not isinstance(c, conc.ProcessCandidate)
    assert not any("process:" in x for x in c.contexts)
    lines = pair_lines(c)
    assert ("pp_unlocked", line("PP-WRITE-STARTER"), "write") in lines
    assert ("pp_helper", line("PP-WRITE-HELPER"), "write") in lines


def test_parent_parent_locked_twin_named_drop(facts):
    assert pp_cands(facts, "pp_locked") == []
    drops = getattr(facts, "process_facts", {}).get("parent_parent_dropped", [])
    ds = [d for d in drops if d["state"].startswith("procshareapp.cases.pp_locked.")]
    assert len(ds) == 1
    d = ds[0]
    assert "lock in common" in d["reason"] and "LOCK" in d["reason"]
    assert [f.rsplit(".", 1)[-1] for f in d["functions"]] == ["pp_locked", "pp_locked_helper"]
    assert d["locks"] == ["procshareapp.cases.LOCK"]


def test_parent_parent_pairs_not_folded_into_process_candidate(facts):
    pcs = [c for c in pcands(facts, "pp_mixed") if ".v@" in c.state]
    assert len(pcs) == 1
    pc = pcs[0]
    assert isinstance(pc, conc.ProcessCandidate)
    # parent-child only, byte-identical to today: no parent-parent pair moved in
    assert pair_lines(pc) == {("pp_helper", line("PP-WRITE-HELPER"), "write"),
                              ("pp_mixed", line("PP-MIXED-STARTER"), "write"),
                              ("pp_touch", line("PP-TOUCH-CHILD"), "read")}
    assert getattr(pc, "locked_pairs", 0) == 0
    pps = [c for c in pp_cands(facts, "pp_mixed") if ".v@" in c.state]
    assert len(pps) == 1 and pps[0].kind == "caller-caller"
    assert {("pp_helper", line("PP-WRITE-HELPER"), "write"),
            ("pp_mixed", line("PP-MIXED-STARTER"), "write")} == pair_lines(pps[0])


def test_parent_parent_nested_writer_pairs(facts):
    cs = [c for c in pp_cands(facts, "pp_nested") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert c.kind == "caller-caller"
    lines = pair_lines(c)
    assert ("writer", line("PP-NESTED-WRITER"), "write") in lines
    assert ("pp_nested", line("PP-NESTED-STARTER"), "write") in lines


def test_lifecycle_two_parent_readers_not_paired(facts):
    assert pp_cands(facts, "life_two_readers") == []
    drops = getattr(facts, "process_facts", {}).get("parent_parent_dropped", [])
    ds = [d for d in drops if d["state"].startswith("procshareapp.cases.life_two_readers.")]
    assert ds and all(d["reason"] == "lifecycle parent–parent" for d in ds)
    pcs = pcands(facts, "life_two_readers", ":lifecycle")
    assert len(pcs) == 1
    assert any("parent–parent lifecycle" in n for n in pcs[0].notes)


def test_parent_parent_disjoint_stretches_do_not_pair(facts):
    assert pp_cands(facts, "pp_disjoint") == []
    assert [c for c in pcands(facts, "pp_disjoint") if ".v@" in c.state] == []
    # disjoint child stretches are silent, not a named drop
    drops = getattr(facts, "process_facts", {}).get("parent_parent_dropped", [])
    assert not any(d["state"].startswith("procshareapp.cases.pp_disjoint.") for d in drops)


def test_single_parent_rmw_is_not_a_parent_parent_pair(facts):
    # plain_and_value's one parent read-modify-write is the parent side of its ProcessCandidate, not a
    # same-process parent-parent pair (C1 exclusion): no caller-* candidate, no drop record.
    assert not any(c.kind in ("caller-read-then-write", "caller-caller")
                   for c in facts.candidates if c.state.startswith("procshareapp.cases.plain_and_value."))
    drops = getattr(facts, "process_facts", {}).get("parent_parent_dropped", [])
    assert not any(d["state"].startswith("procshareapp.cases.plain_and_value.") for d in drops)


def test_parent_parent_ordered_writer_dropped_by_start_join(facts):
    # a starter write before t.start() plus a nested writer run as that thread: rule S orders the two
    # writes, so no plain parent-parent candidate survives — the pair is named, not silent.
    assert pp_cands(facts, "pp_ordered") == []
    drops = getattr(facts, "process_facts", {}).get("parent_parent_dropped", [])
    ds = [d for d in drops if d["state"].startswith("procshareapp.cases.pp_ordered.")]
    assert len(ds) == 1
    d = ds[0]
    assert d["reason"] == "ordered by start/join"
    assert d["functions"] == ["procshareapp.cases.pp_ordered", "procshareapp.cases.pp_ordered.worker"]
    assert d["contexts"] == ["caller", "thread:procshareapp.cases.pp_ordered.worker"]
    # the sibling ProcessCandidate still forms over the child's touch (parent-child) and names the drop
    pcs = [c for c in pcands(facts, "pp_ordered") if ".v@" in c.state]
    assert len(pcs) == 1
    pc = pcs[0]
    assert isinstance(pc, conc.ProcessCandidate)
    assert "process:procshareapp.cases.pp_ordered_touch" in pc.contexts
    assert pair_lines(pc) == {("pp_ordered_touch", line("PP-ORDERED-TOUCH-CHILD"), "read"),
                              ("pp_ordered", line("PP-ORDERED-STARTER"), "write"),
                              ("worker", line("PP-ORDERED-THREAD-WRITE"), "write")}
    assert any("ordered by start/join" in n for n in pc.notes)


# ---------------------------------------------------------------- R-03 grand-nested closure captures

R03 = "procshareapp.r03"


def r03_items(facts, starter: str):
    """The non-lifecycle process-sharing items of an ``r03`` starter."""
    pre = f"{R03}.{starter}."
    return {k: v for k, v in facts.process_facts["items"].items()
            if k.startswith(pre) and not k.endswith(":lifecycle")}


def test_r03_grand_nested_cell_recorded_and_paired(facts):
    tq = f"{R03}.fx_grand.mid.target"
    st = f"{R03}.fx_grand.v@{rline('GRAND-V')}"
    items = r03_items(facts, "fx_grand")
    assert list(items) == [st]
    it = items[st]
    assert it["kind"] == "shm" and it["inherited"] is True and it["question"] == ""
    assert it["how"] == [f"closure cell v of {tq}, inherited by the child under fork "
                         f"(procshareapp/r03.py:{rline('GRAND-CTOR')})"]
    assert it["contexts"] == [f"process:{tq}"]
    cs = [c for c in pcands(facts, "fx_grand", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert isinstance(c, conc.ProcessCandidate)
    assert c.kind == "cross-context" and set(c.contexts) == {"caller", f"process:{tq}"}
    assert c.gil == NA and "separate processes" in c.gil_note
    assert getattr(c, "lock_question", "") == ""
    assert getattr(c, "item_kind", "") == "shm" and getattr(c, "start_method", []) == ["fork"]
    assert getattr(c, "inherited", False) is True
    assert pair_lines(c) == {("target", rline("GRAND-CHILD-WRITE"), "write"),
                             ("mid", rline("GRAND-PARENT-WRITE"), "write")}


def test_r03_followed_target_cell_recorded_and_paired(facts):
    tq = f"{R03}.fx_followed.target"
    st = f"{R03}.fx_followed.v@{rline('FOLLOWED-V')}"
    starts = [s for s in facts.process_facts["starts"] if s["function"] == f"{R03}.fx_followed"]
    assert len(starts) == 1 and "followed through" in starts[0]["via"][0]["how"]
    items = r03_items(facts, "fx_followed")
    assert list(items) == [st]
    it = items[st]
    assert it["kind"] == "shm" and it["inherited"] is True and it["question"] == ""
    assert it["how"] == [f"closure cell v of {tq}, inherited by the child under fork "
                         f"(procshareapp/r03.py:{rline('FOLLOWED-CTOR')})"]
    assert it["contexts"] == [f"process:{tq}"]
    cs = [c for c in pcands(facts, "fx_followed", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert isinstance(c, conc.ProcessCandidate)
    assert c.kind == "cross-context" and set(c.contexts) == {"caller", f"process:{tq}"}
    assert c.gil == NA and "separate processes" in c.gil_note
    assert getattr(c, "lock_question", "") == ""
    assert getattr(c, "item_kind", "") == "shm" and getattr(c, "start_method", []) == ["fork"]
    assert getattr(c, "inherited", False) is True
    assert pair_lines(c) == {("target", rline("FOLLOWED-CHILD-WRITE"), "write"),
                             ("fx_followed", rline("FOLLOWED-PARENT-WRITE"), "write")}


def test_r03_single_level_twin_byte_identical(facts):
    tq = f"{R03}.fx_single.target"
    st = f"{R03}.fx_single.v@{rline('SINGLE-V')}"
    items = r03_items(facts, "fx_single")
    assert list(items) == [st]
    it = items[st]
    assert it["kind"] == "shm" and it["inherited"] is True and it["question"] == ""
    assert it["how"] == [f"closure cell v of {tq}, inherited by the child under fork "
                         f"(procshareapp/r03.py:{rline('SINGLE-CTOR')})"]
    assert it["contexts"] == [f"process:{tq}"]
    cs = [c for c in pcands(facts, "fx_single", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert isinstance(c, conc.ProcessCandidate)
    assert c.kind == "cross-context" and set(c.contexts) == {"caller", f"process:{tq}"}
    assert c.gil == NA and "separate processes" in c.gil_note
    assert getattr(c, "lock_question", "") == ""
    assert getattr(c, "item_kind", "") == "shm" and getattr(c, "start_method", []) == ["fork"]
    assert getattr(c, "inherited", False) is True
    assert pair_lines(c) == {("target", rline("SINGLE-CHILD-WRITE"), "write"),
                             ("fx_single", rline("SINGLE-PARENT-WRITE"), "write")}


def test_r03_grand_cell_under_spawn_named_not_shared(facts):
    pre = f"{R03}.fx_grand_spawn."
    assert r03_items(facts, "fx_grand_spawn") == {}
    ns = [x for x in facts.process_facts["not_shared"] if x.get("object") == f"{R03}.fx_grand_spawn.v"]
    assert len(ns) == 1
    assert ns[0]["start"] == f"procshareapp/r03.py:{rline('GSPAWN-CTOR')}"
    assert ns[0]["why"] == (f"closure cell v of {R03}.fx_grand_spawn.mid.target under spawn: the child "
                            "re-imports the module and builds its own (a different object)")
    assert [c for c in facts.candidates if c.state.startswith(pre)] == []


def test_r03_depth_two_parent_write_paired(facts):
    items = r03_items(facts, "fx_deep_parent")
    states = [k for k in items if ".v@" in k]
    assert len(states) == 1 and "shared under every start method" in items[states[0]]["how"][0]
    cs = [c for c in pcands(facts, "fx_deep_parent", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert isinstance(c, conc.ProcessCandidate) and c.gil == NA
    assert getattr(c, "lock_question", "") == ""
    assert pair_lines(c) == {("writer", rline("DEEP-PARENT-WRITE"), "write"),
                             ("fx_deep_child", rline("DEEP-CHILD-WRITE"), "write")}


def test_r03_overlap_writer_pairs_once(facts):
    wq = f"{R03}.fx_overlap.mid.writer"
    st = f"{R03}.fx_overlap.v@{rline('OVERLAP-V')}"
    cs = [c for c in pcands(facts, "fx_overlap", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1 and cs[0].state == st
    assert pair_lines(cs[0]) == {("writer", rline("OVERLAP-WRITE"), "write"),
                                 ("fx_overlap_child", rline("OVERLAP-CHILD-WRITE"), "write")}
    assert facts.functions[wq]["process_shared"] == [
        {"state": st, "rw": "write", "line": rline("OVERLAP-WRITE"), "locks": [], "via": "attribute",
         "role": "parent", "contexts": [f"process:{R03}.fx_overlap_child"]}]


def test_r03_depth_two_parent_pair_is_thread_candidate(facts):
    cs = [c for c in pp_cands(facts, "fx_deep_pair", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert c.kind == "caller-caller" and c.contexts == ["caller", "caller"]
    assert c.gil != NA and not isinstance(c, conc.ProcessCandidate)
    assert not any("process:" in x for x in c.contexts)
    assert pair_lines(c) == {("writer1", rline("PAIR-WRITE-1"), "write"),
                             ("writer2", rline("PAIR-WRITE-2"), "write")}


def test_r03_depth_two_locked_pair_named_drop(facts):
    assert pp_cands(facts, "fx_deep_pair_locked", mod="r03") == []
    drops = facts.process_facts.get("parent_parent_dropped", [])
    ds = [d for d in drops if d["state"].startswith(f"{R03}.fx_deep_pair_locked.")]
    assert len(ds) == 1
    d = ds[0]
    assert "lock in common" in d["reason"] and "LOCK" in d["reason"]
    assert d["functions"] == [f"{R03}.fx_deep_pair_locked.mid1.writer1",
                              f"{R03}.fx_deep_pair_locked.mid2.writer2"]
    assert d["locks"] == [f"{R03}.LOCK"]


def test_r03_callee_hit_candidate_and_dual_role_accs_unchanged(facts):
    hq = f"{R03}.fx_callee_hit.helper"
    st = f"{R03}.fx_callee_hit.v@{rline('HIT-V')}"
    cs = [c for c in pcands(facts, "fx_callee_hit", mod="r03") if ".v@" in c.state]
    assert len(cs) == 1
    c = cs[0]
    assert isinstance(c, conc.ProcessCandidate) and c.gil == NA
    assert getattr(c, "lock_question", "") == ""
    assert pair_lines(c) == {("fx_callee_hit", rline("HIT-PARENT-WRITE"), "write"),
                             ("helper", rline("HIT-HELPER-WRITE"), "write"),
                             ("target", rline("HIT-TARGET-TOUCH"), "read")}
    accs = facts.functions[hq]["process_shared"]
    assert len(accs) == 2
    assert sorted(a["role"] for a in accs) == ["child", "parent"]
    assert {(a["state"], a["rw"], a["line"], a["via"]) for a in accs} == {
        (st, "write", rline("HIT-HELPER-WRITE"), "attribute")}


def test_r03_callee_miss_stays_silent(facts):
    pre = f"{R03}.fx_callee_miss."
    assert r03_items(facts, "fx_callee_miss") == {}
    assert [c for c in facts.candidates if c.state.startswith(pre)] == []


# ------------------------------------------------ mutation rows (C2 bite proofs, A3 covered rows)

REPO = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
CONC = "index/concurrency.py"        # relative to src/deixon_engine, the root _mutant links from
PS = "index/process_sharing.py"

MUTATIONS = {
    "revert-parent-parent-collection": (
        CONC,
        '                    if rx[0] == ry[0] == "parent":\n'
        '                        pp.append((x, y))         # the parent\'s own uses: judged by the thread rules below\n'
        '                        continue\n',
        '                    if rx[0] == ry[0] == "parent":\n'
        '                        continue                  # mutation: revert to bare skip\n',
        "test_parent_parent_unlocked_writers_are_thread_candidate",
    ),
    "delete-parent-parent-lock-gate": (
        CONC,
        '            if x[3] & y[3]:\n'
        '                drop(x, y, "lock in common", x[3] & y[3])\n'
        '                continue\n',
        '            # mutation: lock gate removed\n',
        "test_parent_parent_locked_twin_named_drop",
    ),
    "remove-parent-parent-cids-gate": (
        CONC,
        '            if not (rx[1] & ry[1]):\n'
        '                continue                              # disjoint child stretches: two runs, not a conflict (silent)\n',
        '            # mutation: cids gate removed\n',
        "test_parent_parent_disjoint_stretches_do_not_pair",
    ),
    "delete-parent-parent-ordered-gate": (
        CONC,
        '            if self._ordered(x, y):\n'
        '                drop(x, y, "ordered by start/join")\n'
        '                continue\n',
        '            # mutation: _ordered gate removed\n',
        "test_parent_parent_ordered_writer_dropped_by_start_join",
    ),
    # ------------------------------------------------ R-03 §6.1: each chain link bites
    "r03-restore-child-outer-single-link": (
        PS,
        '                outer = w.pt(e.fns[gf.outer]) if gf.outer in e.fns else None\n',
        '                sc0 = var["scope"]\n'
        '                outer = w.pt(sc0) if gf.outer == sc0.q else None  # mutation: single-link outer\n',
        "test_r03_followed_target_cell_recorded_and_paired",
    ),
    "r03-restore-inherited-binder-single-link": (
        PS,
        '        for x in sorted(loaded):\n'
        '            b = e.binder(gf, x)\n'
        '            if b is not None and b is not gf:\n',
        '        for x in sorted(loaded):\n'
        '            b = e.binder(gf, x)\n'
        '            if b is outer.fn:  # mutation: single-link binder\n',
        "test_r03_grand_nested_cell_recorded_and_paired",
    ),
    "r03-restore-parent-walk-single-level": (
        PS,
        '                    if h is not fn and h is not gf and _under(e, h, fn.q):\n',
        '                    if h.outer == fn.q and h is not gf:  # mutation: one-level walk\n',
        "test_r03_depth_two_parent_write_paired",
    ),
    "r03-remove-parent-nested-walk": (
        PS,
        '                for q in sorted(e.fns):\n'
        '                    h = e.fns[q]\n'
        '                    if h is not fn and h is not gf and _under(e, h, fn.q):\n'
        '                        for a in _accesses(w.pt(h), pair_items, procs):\n'
        '                            accs.append((q, a, "parent", cid))\n',
        '                pass  # mutation: nested walk removed\n',
        "test_parent_parent_nested_writer_pairs",
    ),
    "r03-drop-inherited-how": (
        PS,
        '                    item(x, k, cid, f"{via}, inherited by the child under fork ({where})", inherited=True,\n'
        '                         question=qtext if not certain else "")\n',
        '                    item(x, k, cid, "", inherited=True,  # mutation: how dropped\n'
        '                         question=qtext if not certain else "")\n',
        "test_r03_grand_nested_cell_recorded_and_paired",
    ),
    "r03-spawn-lists-inherited-item": (
        PS,
        '                    if not may_fork:\n'
        '                        out["not_shared"].append({"start": where, "object": name, "why": (\n'
        "                            f\"{via} under {', '.join(sorted(methods))}: the child re-imports the module and builds its \"\n"
        '                            f"own (a different object)")})\n'
        '                        continue\n',
        '                    pass  # mutation: spawn lists inherited items\n',
        "test_r03_grand_cell_under_spawn_named_not_shared",
    ),
    "r03-drop-process-gil-na": (
        CONC,
        '            if isinstance(c, ProcessCandidate):\n'
        '                # separate processes; the GIL orders nothing between them. The verdict may only move to "n/a"\n'
        '                c.gil_note = (f"separate processes: the GIL does not apply between them, every window is reachable"\n'
        '                              f"; the thread rules\' windows, for reference: {c.gil} ({c.gil_note})")\n'
        '                c.gil = NA_PROCESS_GIL\n',
        '            pass  # mutation: process gil n/a removed\n',
        "test_r03_grand_nested_cell_recorded_and_paired",
    ),
    "r03-force-process-lock-question": (
        CONC,
        '        if locked == len(pairs):\n',
        '        if True:  # mutation: lock question forced\n',
        "test_r03_grand_nested_cell_recorded_and_paired",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"revert-parent-parent-collection", "delete-parent-parent-lock-gate",
                              "remove-parent-parent-cids-gate", "delete-parent-parent-ordered-gate",
                              "r03-restore-child-outer-single-link", "r03-restore-inherited-binder-single-link",
                              "r03-restore-parent-walk-single-level", "r03-remove-parent-nested-walk",
                              "r03-drop-inherited-how", "r03-spawn-lists-inherited-item",
                              "r03-drop-process-gil-na", "r03-force-process-lock-question"}
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (REPO / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(REPO / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    """One test of this file, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join([str(mutant), str(REPO / "shims" / "python")])
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
