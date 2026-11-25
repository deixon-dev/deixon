"""Three causes of wrong-direction "refuted" verdicts on real races.

- **1** A process pool's ``_adjust_process_count`` builds a new semaphore on every pass
  of its loop (``safe_guard_lock = self._context.BoundedSemaphore(1)``; or a ``worker_exit_lock``) and acquires it.
  The facts keyed the local as ``function:name``, one object for every call and every thread, and
  confirm refuted the real over-spawn race "assuming both use one object". The proposer's "every write holds ...safe_guard_lock"
  discount on ``_processes`` came from the same key. Now a lock a function builds in a local (every binding a lock
  constructor, no closure reads it) is still keyed, but never counted as held (``_Engine.fresh_lock``).
- **2** A thread paused
  in ``Condition.wait`` was taken to hold the condition's lock. A wait releases it while it blocks. A wait at the
  line where the pause ends: the lock is not held; one elsewhere in the window, or a window inside a project
  condition's ``wait``: uncertain (``confirm._cond_waits``).
- **3** A server channel's ``_flush_some``'s entry lockset came only from the call paths the facts
  resolve; ``handle_write`` reaches it through ``self._flush_exception(flush)`` -> ``flush(do_close=...)``, a call
  the facts leave unresolved, so ``outbuf_lock`` counted as held on the loop thread. Now an unresolved call whose
  callee follows exactly from locals and parameters contributes its lockset like any call; one that only may call
  the function (by name, arity, or a function taken as a value) makes the lock uncertain (``confirm._entry_locks``).

Controls: a lock stored on ``self`` still refutes the race it prevents; a Condition held around a section with no
wait still counts as held; a function reached only from locked, resolved callers still has the lock on entry.

Each case runs real TLC over a small package written here and ``confirm_counterexample`` over it (never imported).
"""

import re
import sys

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

POOL = '''"""Shape 1: a process pool's _adjust_process_count. Never imported or run."""
import threading


class Worker:
    def __init__(self, guard):
        self.guard = guard
        self.pid = id(self)

    def start(self):
        pass


class Pool:
    def __init__(self, n):
        self._max = n
        self._procs = {}
        self._mgmt_lock = threading.Lock()
        self._adj_lock = threading.Lock()
        self._thread = threading.Thread(target=self._manager)
        self._thread.start()

    def _manager(self):
        while True:
            self._adjust()
            self._adjust_locked()

    def submit(self):
        with self._mgmt_lock:
            self._adjust()
            self._adjust_locked()

    def _adjust(self):
        for _ in range(len(self._procs), self._max):
            guard = threading.BoundedSemaphore(1)
            guard.acquire()
            p = Worker(guard)
            p.start()
            self._procs[p.pid] = p

    def _adjust_locked(self):
        with self._adj_lock:
            for _ in range(len(self._procs), self._max):
                p = Worker(None)
                p.start()
                self._procs[p.pid] = p

    def run_closure(self):
        lock = threading.Lock()

        def work():
            with lock:
                self._procs.clear()
        threading.Thread(target=work).start()
        with lock:
            self._procs.clear()
'''

DISPATCH = '''"""Shape 2: a server's handler thread (stdlib Condition); a pool's own Condition and
Event (a project condition whose wait releases its lock). Never imported or run."""
import threading
from collections import deque


class Dispatcher:
    def __init__(self):
        self.lock = threading.Lock()
        self.queue_cv = threading.Condition(self.lock)
        self.queue = deque()
        self.active = 0
        self.thread = threading.Thread(target=self.handler)
        self.thread.start()

    def handler(self):
        while True:
            with self.lock:
                while not self.queue:
                    self.active -= 1
                    self.queue_cv.wait()
                    self.active += 1
                task = self.queue.popleft()
            task()

    def add_task(self, task):
        with self.lock:
            self.queue.append(task)
            self.active += 1
            self.queue_cv.notify()


class Cond:
    def __init__(self, lock=None):
        self._lock = lock or threading.RLock()
        self._sleeping = threading.Semaphore(0)
        self._woken = threading.Semaphore(0)
        self._wait_sem = threading.Semaphore(0)

    def __enter__(self):
        return self._lock.__enter__()

    def __exit__(self, *args):
        return self._lock.__exit__(*args)

    def wait(self, timeout=None):
        self._sleeping.release()
        self._lock.release()
        try:
            return self._wait_sem.acquire(True, timeout)
        finally:
            self._woken.release()
            self._lock.acquire()

    def notify_all(self):
        while self._sleeping.acquire(False):
            self._wait_sem.release()


class Event:
    def __init__(self):
        self._cond = Cond(threading.Lock())
        self._flag = False

    def set(self):
        with self._cond:
            self._flag = True
            self._cond.notify_all()

    def clear(self):
        with self._cond:
            self._flag = False

    def wait(self, timeout=None):
        with self._cond:
            if not self._flag:
                self._cond.wait(timeout)
            if self._flag:
                return True
            return False


class Waiter:
    def __init__(self):
        self.ev = Event()
        self.thread = threading.Thread(target=self.run)
        self.thread.start()

    def run(self):
        self.ev.wait()
'''

CHANNEL = '''"""Shape 3: a server channel's handle_write -> _flush_exception(flush) -> flush(do_close=...). Never imported
or run."""
import threading


class Channel:
    def __init__(self):
        self.outbuf_lock = threading.Lock()
        self.outbufs = []
        self.extra = []
        self.locked = []
        self.requests = []
        self.sent = 0
        self.callbacks = [self._flush_extra]

    def handle_write(self):
        if not self.requests:
            flush = self._flush_some
        else:
            flush = None
        self._flush_exception(flush)

    def _flush_exception(self, flush, do_close=True):
        if flush:
            return flush(do_close=do_close)
        return None

    def _flush_some(self, do_close=True):
        n = len(self.outbufs)
        self.sent += n
        self.outbufs = []
        return n

    def send_continue(self):
        with self.outbuf_lock:
            self.outbufs.append(1)
            self._flush_some()

    def handle_op(self, name):
        return getattr(self, name)()

    def _flush_extra(self):
        n = len(self.extra)
        self.sent += n
        self.extra = []
        return n

    def send_extra(self):
        with self.outbuf_lock:
            self.extra.append(1)
            self._flush_extra()

    def _drain_extra(self):
        n = len(self.extra)
        self.extra = []
        return n

    def handle_locked(self):
        with self.outbuf_lock:
            self._flush_locked()

    def _flush_locked(self):
        n = len(self.locked)
        self.sent += n
        self.locked = []
        return n

    def send_locked(self):
        with self.outbuf_lock:
            self.locked.append(1)
            self._flush_locked()


class Server:
    def __init__(self):
        self.channel = Channel()
        self.thread = threading.Thread(target=self._work)
        self.thread.start()

    def _work(self):
        while True:
            self.channel.send_continue()
            self.channel.send_extra()
            self.channel.send_locked()
            with self.channel.outbuf_lock:
                self.channel._drain_extra()
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Unfinished\n"


def scheduled(name, pkg, mod, variables, init, actions, order, pcs, types_of, defs=""):
    """A spec whose one behaviour runs ``order`` (thread names), each thread's actions in turn (as in
    tests/test_confirm_4e01.py). ``actions``: (name, @at text, pc label, body)."""
    decl = "".join(f"    \\* {tag}\n    {v},\n" for v, tag in variables)
    names = [v for v, _ in variables] + ["sched", "pc"]
    acts, nxt = [], []
    for act, at, frm, body in actions:
        acts.append(f"""\\* @at {pkg}/{mod}.py: {at}
{act}(t) == sched /= <<>> /\\ Head(sched) = t /\\ pc[t] = "{frm}" /\\ sched' = Tail(sched) {body}
""")
        nxt.append(f"(\\E t \\in Threads : {act}(t))")
    pc_init = "(" + " @@ ".join(f'"{t}" :> "{p}"' for t, p in pcs.items()) + ")"
    labels = sorted({frm for _, _, frm, _ in actions} | {x for *_, body in actions
                                                         for x in re.findall(r'pc EXCEPT !\[t\] = "(\w+)"', body)})
    types = [f"{v} \\in {types_of[v]}" for v, _ in variables]
    return f"""---- MODULE {name} ----
EXTENDS Naturals, Sequences, TLC, FiniteSets

VARIABLES
{decl}    \\* @ghost
    sched,
    pc

Threads == {{{", ".join(f'"{t}"' for t in pcs)}}}

vars == <<{", ".join(names)}>>
{defs}
Init == /\\ sched = <<{", ".join(f'"{t}"' for t in order)}>>
        /\\ pc = {pc_init}
{"".join(f"        /{chr(92)} {i}{chr(10)}" for i in init)}
{"".join(acts)}
Next == {" \\/ ".join(nxt)}

Spec == Init /\\ [][Next]_vars

TypeOK == /\\ Len(sched) <= {len(order)} /\\ \\A i \\in 1..Len(sched) : sched[i] \\in Threads
          /\\ pc \\in [Threads -> {{{", ".join(f'"{x}"' for x in labels)}}}]
{"".join(f"          /{chr(92)} {x}{chr(10)}" for x in types)}
Unfinished == sched /= <<>>
====
"""


def _go(lbl):
    return f"pc' = [pc EXCEPT ![t] = \"{lbl}\"]"


@pytest.fixture(scope="module")
def apps(tmp_path_factory):
    out = {}
    for pkg, mod, code in (("lockpool", "pool", POOL), ("lockdisp", "dispatch", DISPATCH), ("lockchan", "channel", CHANNEL)):
        root = tmp_path_factory.mktemp(pkg) / pkg
        (root / pkg / ".deixon").mkdir(parents=True)
        (root / pkg / "__init__.py").write_text("")
        (root / pkg / f"{mod}.py").write_text(code)
        index = build_index(root)
        out[pkg] = (root, mod, index, concurrency_facts(index))
    return out


def _confirm(apps, pkg, name, variables, init, actions, order, pcs, types_of, defs=""):
    root, mod, index, facts = apps[pkg]
    d = root / pkg / ".deixon"
    (d / f"{name}.tla").write_text(scheduled(name, pkg, mod, variables, init, actions, order, pcs, types_of, defs))
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, (pkg,), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime="cpython-gil",
                                  facts=facts)


def _locks(c):
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "locks"]


def _refuting_locks(c):
    return [ch.reason for ch in _locks(c) if ch.status == "refuted"]


# ------------------------------------------------------------------------------- 1

def _over_spawn(apps, name, func, worker):
    """The over-spawn: both threads read len(_procs) before either stores its new worker. Each thread's pause starts after the per-pass
    lock is acquired and ends at the store."""
    read = f"p = Worker({worker}) within Pool.{func}"
    store = f"self._procs[p.pid] = p within Pool.{func}"
    return _confirm(
        apps, "lockpool", name, [("n", "@code lockpool.pool.Pool._procs"), ("seen", "@ghost")],
        ["n = 0", "seen = [x \\in {\"m\", \"u\"} |-> 0]"],
        [("MRead", read, "mread", f"/\\ seen' = [seen EXCEPT ![t] = n] /\\ UNCHANGED n /\\ {_go('mspawn')}"),
         ("MSpawn", store, "mspawn", f"/\\ n' = n + 1 /\\ UNCHANGED seen /\\ {_go('done')}"),
         ("URead", read, "uread", f"/\\ seen' = [seen EXCEPT ![t] = n] /\\ UNCHANGED n /\\ {_go('uspawn')}"),
         ("USpawn", store, "uspawn", f"/\\ n' = n + 1 /\\ UNCHANGED seen /\\ {_go('done')}")],
        ["m", "u", "m", "u"], {"m": "mread", "u": "uread"},
        {"n": "0..2", "seen": "[{\"m\", \"u\"} -> 0..2]"})


def test_a_lock_built_on_each_loop_pass_is_keyed_but_never_held(apps):
    """The facts still name the local lock (tags, acquisitions), as a fresh one; it is in no held set."""
    root, mod, index, facts = apps["lockpool"]
    eng = facts._engine
    key = "lockpool.pool.Pool._adjust:guard"
    assert key in eng.e.fresh_locks
    assert any(lk == key for lk, *_ in eng.e.fns["lockpool.pool.Pool._adjust"].acquires)
    held = eng.held_lines("lockpool.pool.Pool._adjust")
    assert held and not any(key in h for h in held.values()), held
    assert not any(key in a.held for a in eng.e.fns["lockpool.pool.Pool._adjust"].accs)


def test_a_closure_lock_stays_shared(apps):
    """A local read by a nested function is shared with the threads that function runs on: still held."""
    root, mod, index, facts = apps["lockpool"]
    eng = facts._engine
    key = "lockpool.pool.Pool.run_closure:lock"
    assert key not in eng.e.fresh_locks
    assert any(key in h for h in eng.held_lines("lockpool.pool.Pool.run_closure").values())


def test_over_spawn_on_a_per_pass_lock_is_not_refuted(apps):
    """The over-spawn race with a lock built afresh on every pass."""
    c = _over_spawn(apps, "OverSpawnFresh", "_adjust", "guard")
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    assert not any("_adjust:guard" in ch.reason and ch.status != "pass" for ch in _locks(c)), \
        [ch.reason for ch in _locks(c)]
    assert c.verdict == "confirmed", c.reasons


def test_control_a_lock_on_self_still_refutes(apps):
    """``with self._adj_lock`` around the read and the store: the race it prevents stays refuted."""
    c = _over_spawn(apps, "OverSpawnShared", "_adjust_locked", "None")
    assert c.verdict == "refuted", c.reasons
    assert any("lockpool.pool.Pool._adj_lock" in r for r in _refuting_locks(c)), [ch.reason for ch in _locks(c)]


def test_the_proposer_discount_uses_the_same_rule(apps):
    """A proposal's "every write holds ...safe_guard_lock" came from the same key. No write
    of ``_procs`` holds the per-pass lock; the ``_adjust_locked`` writes hold the shared one."""
    root, mod, index, facts = apps["lockpool"]
    eng = facts._engine
    writes = [a for q in ("lockpool.pool.Pool._adjust", "lockpool.pool.Pool._adjust_locked")
              for a in eng.e.fns[q].accs if a.state == "lockpool.pool.Pool._procs" and a.rw == "write"]
    assert writes
    assert all("lockpool.pool.Pool._adjust:guard" not in a.held for a in writes)
    assert any("lockpool.pool.Pool._adj_lock" in a.held for a in writes)


# ------------------------------------------------------------------------------- 2

def _handler_waits(apps, name, idle_at, wait_at, wait_body="UNCHANGED <<q, active>>", defs=""):
    """A close-drop shape: the handler thread goes idle and waits on
    ``queue_cv``; the loop thread's add_task appends under ``self.lock`` in between."""
    return _confirm(
        apps, "lockdisp", name, [("q", "@code lockdisp.dispatch.Dispatcher.queue"),
                               ("active", "@code lockdisp.dispatch.Dispatcher.active")],
        ["q = 0", "active = 1"],
        [("Idle", f"{idle_at} within Dispatcher.handler", "idle",
          f"/\\ active' = active - 1 /\\ UNCHANGED q /\\ {_go('wait')}"),
         ("Wait", f"{wait_at} within Dispatcher.handler", "wait", f"/\\ {wait_body} /\\ {_go('done')}"),
         ("Enq", "self.queue.append(task) within Dispatcher.add_task", "enq",
          f"/\\ q' = q + 1 /\\ UNCHANGED active /\\ {_go('done')}")],
        ["h", "m", "h"], {"h": "idle", "m": "enq"}, {"q": "0..1", "active": "0..1"}, defs)


def test_a_thread_paused_in_condition_wait_does_not_hold_its_lock(apps):
    c = _handler_waits(apps, "HandlerWait", "self.active -= 1", "self.queue_cv.wait()")
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    assert all(ch.status == "pass" for ch in _locks(c)), [ch.reason for ch in _locks(c)]


def test_a_pause_that_ends_at_the_wait_does_not_hold_the_lock(apps):
    """The handler's next step is the wait itself (it touches no modelled variable, so its pause ends on the
    ``queue_cv.wait()`` line, as CloseDrop's ``Wait`` did at task.py:72): the thread may be paused in the wait."""
    c = _handler_waits(apps, "HandlerWaitEnd", "self.active -= 1", "self.queue_cv.wait()", "UNCHANGED Data",
                       "Data == <<q, active>>\n")
    assert not _refuting_locks(c)
    assert all(ch.status == "pass" for ch in _locks(c)), [ch.reason for ch in _locks(c)]
    assert c.verdict != "refuted", c.reasons


def test_control_the_lock_is_held_around_a_section_with_no_wait(apps):
    """The handler paused between ``self.active -= 1`` and ``self.active += 1`` with the wait in between holds the
    lock only on paths around the wait: never refuted; with no wait in the window (``task = popleft()`` to the
    ``with`` body's end, the loop thread's add_task in between) it still refutes."""
    c = _confirm(
        apps, "lockdisp", "AddTaskHeld", [("q", "@code lockdisp.dispatch.Dispatcher.queue"),
                                        ("active", "@code lockdisp.dispatch.Dispatcher.active")],
        ["q = 0", "active = 0"],
        [("Put", "self.queue.append(task) within Dispatcher.add_task", "append",
          f"/\\ q' = q + 1 /\\ UNCHANGED active /\\ {_go('count')}"),
         ("Count", "self.active += 1 within Dispatcher.add_task", "count",
          f"/\\ active' = active + 1 /\\ UNCHANGED q /\\ {_go('done')}"),
         ("Pop", "task = self.queue.popleft() within Dispatcher.handler", "pop",
          f"/\\ q' = 0 /\\ UNCHANGED active /\\ {_go('done')}")],
        ["m", "h", "m"], {"m": "append", "h": "pop"}, {"q": "0..1", "active": "0..1"})
    assert c.verdict == "refuted", c.reasons
    assert any("lockdisp.dispatch.Dispatcher.lock" in r for r in _refuting_locks(c)), [ch.reason for ch in _locks(c)]


def test_a_project_condition_wait_releases_its_lock(apps):
    """W woke in ``Cond.wait`` (after ``_woken.release()``, before the lock is
    re-acquired); S's ``clear()`` takes ``_cond`` before W checks the flag."""
    c = _confirm(
        apps, "lockdisp", "EventWait", [("flag", "@code lockdisp.dispatch.Event._flag"), ("res", "@ghost")],
        ["flag = TRUE", "res = TRUE"],
        [("Woke", "self._woken.release() within Cond.wait", "woke", f"/\\ UNCHANGED <<flag, res>> /\\ {_go('check')}"),
         ("Check", "if self._flag: within Event.wait", "check",
          f"/\\ res' = flag /\\ UNCHANGED flag /\\ {_go('done')}"),
         ("Clear", "self._flag = False within Event.clear", "clear",
          f"/\\ flag' = FALSE /\\ UNCHANGED res /\\ {_go('done')}")],
        ["w", "s", "w"], {"w": "woke", "s": "clear"}, {"flag": "BOOLEAN", "res": "BOOLEAN"})
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    assert any("lockdisp.dispatch.Event._cond" in ch.reason and "condition wait" in ch.reason
               for ch in _locks(c) if ch.status == "uncertain"), [ch.reason for ch in _locks(c)]


# ------------------------------------------------------------------------------- 3

def _lost_append(apps, name, flush_fn, buf, append_in):
    """The loop thread is paused in the flush between reading and clearing the buffer; the worker
    appends under ``outbuf_lock`` in between."""
    return _confirm(
        apps, "lockchan", name, [("buf", f"@code lockchan.channel.Channel.{buf}"), ("seen", "@ghost")],
        ["buf = 1", "seen = 0"],
        [("Read", f"n = len(self.{buf}) within Channel.{flush_fn}", "read",
          f"/\\ seen' = buf /\\ UNCHANGED buf /\\ {_go('clear')}"),
         ("Clear", f"self.{buf} = [] within Channel.{flush_fn}", "clear",
          f"/\\ buf' = 0 /\\ UNCHANGED seen /\\ {_go('done')}"),
         ("Add", f"self.{buf}.append(1) within Channel.{append_in}", "append",
          f"/\\ buf' = buf + 1 /\\ UNCHANGED seen /\\ {_go('done')}")],
        ["l", "w", "l"], {"l": "read", "w": "append"}, {"buf": "0..2", "seen": "0..2"})


def test_a_call_through_a_parameter_counts_as_an_unlocked_caller(apps):
    """``handle_write`` -> ``_flush_exception(flush)`` -> ``flush(do_close=...)``: the callee follows exactly from
    the local and the parameter, so ``_flush_some`` is reached on the loop thread with no lock held."""
    c = _lost_append(apps, "LostAppend", "_flush_some", "outbufs", "send_continue")
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    assert all(ch.status == "pass" for ch in _locks(c)), [ch.reason for ch in _locks(c)]


def test_the_interrupting_thread_need_side(apps):
    """The worker is paused in ``_flush_some`` (it holds ``outbuf_lock`` on entry there),
    and the loop thread's step in ``_flush_some`` was taken to need it."""
    c = _confirm(
        apps, "lockchan", "NeedSide", [("buf", "@code lockchan.channel.Channel.outbufs"), ("seen", "@ghost")],
        ["buf = 1", "seen = 0"],
        [("WRead", "n = len(self.outbufs) within Channel._flush_some", "wread",
          f"/\\ seen' = buf /\\ UNCHANGED buf /\\ {_go('wclear')}"),
         ("WClear", "self.outbufs = [] within Channel._flush_some", "wclear",
          f"/\\ buf' = 0 /\\ UNCHANGED seen /\\ {_go('done')}"),
         ("LClear", "self.outbufs = [] within Channel._flush_some", "lclear",
          f"/\\ buf' = 0 /\\ UNCHANGED seen /\\ {_go('done')}")],
        ["w", "l", "w"], {"w": "wread", "l": "lclear"}, {"buf": "0..2", "seen": "0..2"})
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)


def test_a_guessed_indirect_caller_makes_the_lock_uncertain(apps):
    """``getattr(self, name)()`` may call ``_flush_extra`` (taken as a value into ``self.callbacks``): the lock may
    not be held on entry, but which function the call runs is a guess, so uncertain, never confirmed on it."""
    c = _lost_append(apps, "LostExtra", "_flush_extra", "extra", "send_extra")
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    unc = [ch.reason for ch in _locks(c) if ch.status == "uncertain"]
    assert any("may not be held on entry to lockchan.channel.Channel._flush_extra" in r and "getattr(self, name)" in r
               for r in unc), [ch.reason for ch in _locks(c)]
    assert c.verdict == "uncertain", c.reasons


def test_need_side_with_a_guessed_caller_is_uncertain(apps):
    """The worker, paused in ``_drain_extra`` (reached only from its own thread, under ``outbuf_lock``), holds the
    lock; the loop thread's step in ``_flush_extra`` was taken to need it, but ``getattr(self, name)()`` may reach
    ``_flush_extra`` without it: uncertain, not refuted."""
    c = _confirm(
        apps, "lockchan", "NeedSideExtra", [("buf", "@code lockchan.channel.Channel.extra"), ("seen", "@ghost")],
        ["buf = 1", "seen = 0"],
        [("WRead", "n = len(self.extra) within Channel._drain_extra", "wread",
          f"/\\ seen' = buf /\\ UNCHANGED buf /\\ {_go('wclear')}"),
         ("WClear", "self.extra = [] within Channel._drain_extra", "wclear",
          f"/\\ buf' = 0 /\\ UNCHANGED seen /\\ {_go('done')}"),
         ("LClear", "self.extra = [] within Channel._flush_extra", "lclear",
          f"/\\ buf' = 0 /\\ UNCHANGED seen /\\ {_go('done')}")],
        ["w", "l", "w"], {"w": "wread", "l": "lclear"}, {"buf": "0..2", "seen": "0..2"})
    assert c.verdict != "refuted", c.reasons
    assert not _refuting_locks(c)
    assert any("may not be needed by thread l on entry to lockchan.channel.Channel._flush_extra" in ch.reason
               for ch in _locks(c) if ch.status == "uncertain"), [ch.reason for ch in _locks(c)]


def test_control_resolved_locked_callers_still_yield_the_lock(apps):
    """``_flush_locked`` is called only from ``with self.outbuf_lock`` blocks the facts resolve: refuted."""
    c = _lost_append(apps, "LostLocked", "_flush_locked", "locked", "send_locked")
    assert c.verdict == "refuted", c.reasons
    assert any("lockchan.channel.Channel.outbuf_lock" in r for r in _refuting_locks(c)), [ch.reason for ch in _locks(c)]


def test_the_packages_are_never_imported(apps):
    for pkg in ("lockpool", "lockdisp", "lockchan"):
        assert pkg not in sys.modules and not any(m.startswith(pkg + ".") for m in sys.modules)
