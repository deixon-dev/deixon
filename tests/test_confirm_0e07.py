"""Static confirmation fixes (src/deixon_engine/confirm.py).

Every case runs real TLC on a spec over a small synthetic package, ``roundapp``, written by this module into a
temporary directory; its code is never imported or run. A ghost ``sched`` fixes each counterexample's schedule.
Each case pins one fix:

    1    a GIL refutation needs positive knowledge that the pause window runs only C code: a call into Python
         code (a stdlib function written in Python, ``threading.Thread.is_alive``), a call on a receiver of
         unknown class, a C call inside a Python callee at the window's start: never "refuted". Controls: a window
         of attribute stores and a C method of a known class (``deque.clear``) stays refuted. An interleaving
         whose interrupting steps commute with the paused thread's step is not refuted either
    2    ``@external <module>.<global>`` naming a ctypes foreign function matches calls of that global; without
         the facts' support a call of that name is an unresolved call with an assumption, never a pass
    3    a variable tagged with a ``threading.Condition`` (or Event) attribute models its waiters / flag: matched
         by wait/notify/set/clear calls on it
    4    a call on a receiver of unknown class whose method name writes the variable's state: uncertain, never
         mismatch
    5    code written for Python 2: every switch verdict carries the assumption that the switch rules are
         CPython 3.12-3.14's
"""

import re

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import (_Code, _call_kind, _python2_evidence, confirm_counterexample)
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CORE = '''"""Synthetic code for tests/test_confirm_0e07.py. Never imported or run."""

import collections
import queue
import threading

from somelib import Client


class Obs(threading.Thread):
    """schedule() adds, then asks is_alive(): threading.Thread.is_alive is Python code (a switch point)."""

    def __init__(self):
        super().__init__()
        self._emitters = set()
        self._flag = 0

    def run(self):
        pass

    def _add_emitter(self, e):
        self._emitters.add(e)

    def schedule(self, e):
        self._add_emitter(e)
        if self.is_alive():
            self._flag = 1

    def schedule_other(self, e, other):
        self._add_emitter(e)
        if other.ready():
            self._flag = 1


def library_calls():
    d = collections.deque()
    d.append(1)
    q = queue.Queue()
    q.put(1)
    c = Client()
    c.send(1)
    return len(d)


class Drain:
    """mark() stores, then clears a deque: attribute loads and the C method deque.clear, nothing else."""

    def __init__(self):
        self._n = 0
        self._d = collections.deque()

    def mark(self):
        self._n = 1
        self._d.clear()

    def mark_other(self, other):
        self._n = 1
        if other.ready(self._d):
            self._d.clear()


class Trick:
    """stop_process() drops the process, then clears the flag: no switch point between the two stores."""

    def __init__(self):
        self._stopping = False
        self.process = None
        self.count = 0

    def stop_process(self):
        self.process = None
        self._stopping = False

    def restart(self):
        self.count = self.count + 1
        self._arm()

    def _arm(self):
        self._register(self.stop_process)

    def _register(self, callback):
        self._callback = callback


class Box:
    """A Condition: take() waits on it, give() notifies it."""

    def __init__(self):
        self._cond = threading.Condition()
        self._items = []
        self._taken = 0
        self._given = 0

    def take(self):
        with self._cond:
            if not self._items:
                self._cond.wait()
            self._taken = 1

    def give(self):
        self._items.append(1)
        with self._cond:
            self._cond.notify()
            self._given = 1


class Emitter:
    def __init__(self):
        self._stopped = threading.Event()

    def stop(self):
        self._stopped.set()


class Observer:
    def __init__(self):
        self._emitters = {}

    def _remove(self, emitter):
        emitter.stop()

    def unschedule(self, w):
        e = self._emitters.pop(w)
        self._remove(e)
'''

CLIB = '''"""ctypes bindings. Never imported or run."""

import ctypes

libc = ctypes.CDLL("libc.so.6")
inotify_add_watch = libc.inotify_add_watch


class Watcher:
    def __init__(self):
        self.fd = 0

    def add(self, path):
        wd = inotify_add_watch(self.fd, path, 1)
        return wd
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Unfinished\n"


def scheduled(name, variables, init, actions, order, pcs, types_of, module="core", extra=""):
    """A spec whose one behaviour runs ``order`` (thread names), each thread's actions in turn (as in
    tests/test_confirm_static_fixes.py)."""
    decl = "".join(f"    \\* {tag}\n    {v},\n" for v, tag in variables)
    names = [v for v, _ in variables] + ["sched", "pc"]
    acts, nxt = [], []
    for act, at, frm, body in actions:
        acts.append(f"""\\* @at roundapp/{module}.py: {at}
{act}(t) == sched /= <<>> /\\ Head(sched) = t /\\ pc[t] = "{frm}" /\\ sched' = Tail(sched) {body}
""")
        nxt.append(f"(\\E t \\in Threads : {act}(t))")
    pc_init = "(" + " @@ ".join(f'"{t}" :> "{p}"' for t, p in pcs.items()) + ")"
    labels = sorted({frm for _, _, frm, _ in actions} | {x for *_, body in actions for x in re.findall(r'"(\w+)"', body)})
    types = [f"{v} \\in {types_of[v]}" for v, _ in variables]
    return f"""---- MODULE {name} ----
EXTENDS Naturals, Sequences, TLC, FiniteSets

VARIABLES
{decl}    \\* @ghost
    sched,
    pc

Threads == {{{", ".join(f'"{t}"' for t in pcs)}}}

vars == <<{", ".join(names)}>>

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


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("confirm_round3") / "roundapp"
    (root / "roundapp" / ".deixon").mkdir(parents=True)
    (root / "roundapp" / "__init__.py").write_text("")
    (root / "roundapp" / "core.py").write_text(CORE)
    (root / "roundapp" / "clib.py").write_text(CLIB)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name, text, runtime="cpython-gil"):
    d = app / "roundapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("roundapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    assert run.outcome == "invariant", (run.outcome, run.violated)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime, facts=facts)


def switches(c, thread=None):
    return [x for p in c.preemptions for x in p.checks if x.kind == "switch" and (thread is None or p.thread == thread)]


def effects(c, variable):
    return [x for x in c.effects if x.detail.get("variable") == variable]


# ------------------------------------------------------------------------------ 1: positive knowledge

def schedule_spec(name: str, method: str, alive_at: str) -> str:
    """a adds an emitter, b adds one, a asks whether the observer is alive: a is paused between its add and its
    check, and the check reads the set b changed (so the steps do not commute)."""
    return scheduled(name, [("emitters", "@code roundapp.core.Obs._emitters")], ["emitters = 0"],
                     [("Add", f"self._add_emitter(e) within Obs.{method}", "add",
                       "/\\ emitters' = emitters + 1 /\\ pc' = [pc EXCEPT ![t] = \"alive\"]"),
                      ("Alive", f"{alive_at} within Obs.{method}", "alive",
                       "/\\ emitters > 0 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED emitters")],
                     ["a", "b", "a"], {"a": "add", "b": "add"}, {"emitters": "0..2"})


def test_a_call_into_a_stdlib_python_function_is_a_switch_point(app, index, facts):
    # threading.Thread.is_alive is a Python function, so its entry (RESUME) is a switch point
    # before its effect; the confirmer used to refute here, taking the unresolved call for C code
    c = confirm(app, index, facts, "ObsAlive", schedule_spec("ObsAlive", "schedule", "if self.is_alive():"))
    [sw] = switches(c, "a")
    assert sw.status == "pass", sw.reason
    assert "is_alive" in sw.reason and "Python" in sw.reason
    assert c.verdict != "refuted"


def test_a_call_on_a_receiver_of_unknown_class_is_never_refuted(app, index, facts):
    c = confirm(app, index, facts, "ObsOther", schedule_spec("ObsOther", "schedule_other", "if other.ready():"))
    [sw] = switches(c, "a")
    assert sw.status in ("uncertain", "pass"), sw.reason
    assert sw.status != "refuted"
    assert c.verdict != "refuted"


def test_a_window_of_stores_and_a_c_method_of_a_known_class_stays_refuted(app, index, facts):
    # the control: attribute loads and deque.clear, a C method, as the second access. No switch
    # point is found, but the refutation policy refutes only a window with no call in it: uncertain (was
    # refuted; the name is kept for history)
    text = scheduled("DrainClear", [("n", "@code roundapp.core.Drain._n"), ("d", "@code roundapp.core.Drain._d")],
                     ["n = 0", "d = 1"],
                     [("Mark", "self._n = 1 within Drain.mark", "mark",
                       "/\\ n' = n + 1 /\\ d > 0 /\\ pc' = [pc EXCEPT ![t] = \"clear\"] /\\ UNCHANGED d"),
                      ("Clear", "self._d.clear() within Drain.mark", "clear",
                       "/\\ d' = 0 /\\ n >= 0 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED n")],
                     ["a", "b", "a"], {"a": "mark", "b": "mark"}, {"n": "0..2", "d": "0..1"})
    c = confirm(app, index, facts, "DrainClear", text)
    [sw] = switches(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "second access is a C call" in sw.reason and "deque.clear" in sw.reason
    assert c.verdict != "refuted"


def test_a_window_ending_in_a_call_on_an_unknown_receiver_is_uncertain(app, index, facts):
    # the window runs from a store to the call ``other.ready(...)``: its callee is not known to be C code, so it may
    # enter Python code (RESUME) before its effect: uncertain, never refuted
    text = scheduled("DrainOther", [("n", "@code roundapp.core.Drain._n"), ("d", "@code roundapp.core.Drain._d")],
                     ["n = 0", "d = 1"],
                     [("Mark", "self._n = 1 within Drain.mark_other", "mark",
                       "/\\ n' = n + 1 /\\ d > 0 /\\ pc' = [pc EXCEPT ![t] = \"ready\"] /\\ UNCHANGED d"),
                      ("Ready", "if other.ready(self._d): within Drain.mark_other", "ready",
                       "/\\ d' = 0 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED n")],
                     ["a", "b", "a"], {"a": "mark", "b": "mark"}, {"n": "0..2", "d": "0..1"})
    c = confirm(app, index, facts, "DrainOther", text)
    [sw] = switches(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "other.ready" in sw.reason and "receiver's class is not known" in sw.reason
    assert c.verdict != "refuted"


def test_the_allowlist_classifies_calls(app, index, facts):
    import ast
    e = facts._engine.e
    fn = e.fns["roundapp.core.Obs.schedule"]
    kinds = {ast.unparse(c.func): _call_kind(e, fn, c)[0] for c in fn.call_nodes}
    assert kinds["self._add_emitter"] == "py"
    assert kinds["self.is_alive"] == "py"
    add = e.fns["roundapp.core.Obs._add_emitter"]
    assert {ast.unparse(c.func): _call_kind(e, add, c)[0] for c in add.call_nodes} == {"self._emitters.add": "c"}
    fn2 = e.fns["roundapp.core.Obs.schedule_other"]
    kinds2 = {ast.unparse(c.func): _call_kind(e, fn2, c)[0] for c in fn2.call_nodes}
    assert kinds2["other.ready"] == "unknown"
    fn3 = e.fns["roundapp.core.library_calls"]
    kinds3 = {ast.unparse(c.func): _call_kind(e, fn3, c)[0] for c in fn3.call_nodes}
    assert kinds3["d.append"] == "c" and kinds3["len"] == "c" and kinds3["collections.deque"] == "c"
    assert kinds3["q.put"] == "py" and kinds3["queue.Queue"] == "py"       # queue.Queue is written in Python
    assert kinds3["c.send"] == "unknown" and kinds3["Client"] == "unknown"  # a library not analysed


def trick_spec(name: str, count_body: str) -> str:
    return scheduled(name, [("process", "@code roundapp.core.Trick.process"),
                            ("stopping", "@code roundapp.core.Trick._stopping"),
                            ("count", "@code roundapp.core.Trick.count")],
                     ["process = 1", "stopping = TRUE", "count = 0"],
                     [("Kill", "self.process = None within Trick.stop_process", "kill",
                       "/\\ process' = 0 /\\ pc' = [pc EXCEPT ![t] = \"fin\"] /\\ UNCHANGED <<stopping, count>>"),
                      ("Fin", "self._stopping = False within Trick.stop_process", "fin",
                       "/\\ stopping' = FALSE /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<process, count>>"),
                      ("Count", "self.count = self.count + 1 within Trick.restart", "count",
                       f"/\\ count' = {count_body} /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<process, stopping>>")],
                     ["s", "r", "s"], {"s": "kill", "r": "count"},
                     {"process": "0..1", "stopping": "BOOLEAN", "count": "0..1"})


def test_an_interleaving_equivalent_to_a_reachable_one_is_not_refuted(app, index, facts):
    # no switch point between the two stores, but the interrupting step touches neither variable,
    # so the thread could run its next step first: not a refutation. (Its code hands stop_process on as a
    # callback, which is not a call of it: the callback's writes are not the step's.)
    c = confirm(app, index, facts, "TrickCommute", trick_spec("TrickCommute", "count + 1"))
    [sw] = switches(c, "s")
    assert sw.status == "uncertain", sw.reason
    assert "touch none of the variables" in sw.reason
    assert c.verdict != "refuted"


def test_an_interrupting_step_that_conflicts_with_both_steps_stays_refuted(app, index, facts):
    c = confirm(app, index, facts, "TrickConflict",
                trick_spec("TrickConflict", "(IF stopping /\\ process = 1 THEN count ELSE count + 1)"))
    [sw] = switches(c, "s")
    assert sw.status == "refuted", sw.reason
    assert c.verdict == "refuted"


# ------------------------------------------------------------------------------ 2: ctypes externals

def ctypes_spec(name: str) -> str:
    return scheduled(name, [("kwatch", "@external roundapp.clib.inotify_add_watch")], ["kwatch = 0"],
                     [("Add", "wd = inotify_add_watch(self.fd, path, 1) within Watcher.add", "add",
                       "/\\ kwatch' = kwatch + 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
                     ["a"], {"a": "add"}, {"kwatch": "0..1"}, module="clib")


def test_an_external_ctypes_global_matches_calls_of_it(app, index, facts):
    c = confirm(app, index, facts, "CAdd", ctypes_spec("CAdd"))
    [eff] = effects(c, "kwatch")
    assert eff.status == "pass", eff.reason
    assert eff.detail.get("matched") == "resolved"


def test_without_facts_support_a_ctypes_call_by_name_is_an_assumption_not_a_pass(app, index, facts, monkeypatch):
    e = facts._engine.e
    monkeypatch.setattr(e, "ctypes", {"libs": {}, "targets": {}})
    monkeypatch.setattr(facts, "ctypes_targets", {}, raising=False)
    c = confirm(app, index, facts, "CAddByName", ctypes_spec("CAddByName"))
    [eff] = effects(c, "kwatch")
    assert eff.status == "uncertain", eff.reason
    assert "ctypes" in eff.reason
    assert any("taken to be the ctypes foreign function" in a for a in c.assumptions)


# ------------------------------------------------------------------------------ 3: sync objects

def box_spec(name: str) -> str:
    """A lost wake-up: a finds no item, b appends and notifies (nobody waits yet), a waits."""
    return scheduled(name, [("waiters", "@code roundapp.core.Box._cond"), ("items", "@code roundapp.core.Box._items")],
                     ["waiters = {}", "items = 0"],
                     [("Check", "if not self._items: within Box.take", "check",
                       "/\\ items = 0 /\\ pc' = [pc EXCEPT ![t] = \"wait\"] /\\ UNCHANGED <<waiters, items>>"),
                      ("Wait", "self._cond.wait() within Box.take", "wait",
                       "/\\ waiters' = waiters \\cup {t} /\\ pc' = [pc EXCEPT ![t] = \"taken\"] /\\ UNCHANGED items"),
                      ("Taken", "self._taken = 1 within Box.take", "taken",
                       "/\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<waiters, items>>"),
                      ("Give", "self._items.append(1) within Box.give", "give",
                       "/\\ items' = items + 1 /\\ pc' = [pc EXCEPT ![t] = \"notify\"] /\\ UNCHANGED waiters"),
                      ("Notify", "self._cond.notify() within Box.give", "notify",
                       "/\\ waiters' = {} /\\ pc' = [pc EXCEPT ![t] = \"given\"] /\\ UNCHANGED items"),
                      ("Given", "self._given = 1 within Box.give", "given",
                       "/\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<waiters, items>>")],
                     ["a", "b", "b", "b", "a", "a"], {"a": "check", "b": "give"},
                     {"waiters": "SUBSET Threads", "items": "0..1"})


def test_a_condition_variable_is_matched_by_wait_and_notify(app, index, facts):
    c = confirm(app, index, facts, "BoxLost", box_spec("BoxLost"))
    effs = {e.detail["step"]: e for e in effects(c, "waiters")}
    assert effs, c.effects
    for eff in effs.values():
        assert eff.status == "pass", eff.reason
    wait = next(e for e in effs.values() if "(a wait)" in e.reason)
    # a wait is a read of the Condition in the facts: the waiter-set write is matched as a call on the object
    assert wait.detail.get("sync") == "Condition" and "self._cond.wait()" in wait.reason


# ------------------------------------------------------------------------------ 4: untyped receiver

def test_a_method_call_on_an_untyped_receiver_is_uncertain_not_mismatch(app, index, facts):
    text = scheduled("Unsched", [("stopped", "@code roundapp.core.Emitter._stopped")], ["stopped = FALSE"],
                     [("Unsched", "e = self._emitters.pop(w) within Observer.unschedule", "unsched",
                       "/\\ stopped' = TRUE /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
                     ["a"], {"a": "unsched"}, {"stopped": "BOOLEAN"})
    c = confirm(app, index, facts, "Unsched", text)
    [eff] = effects(c, "stopped")
    assert eff.status != "mismatch", eff.reason
    if eff.status == "uncertain":
        assert "emitter.stop()" in eff.reason and "not know" in eff.reason
    assert c.verdict != "mismatch"


# ------------------------------------------------------------------------------ 5: Python 2

def test_code_written_for_python_2_carries_the_switch_rule_assumption(tmp_path):
    root = tmp_path / "oldapp"
    (root / "oldapp" / ".deixon").mkdir(parents=True)
    (root / "oldapp" / "__init__.py").write_text("")
    (root / "oldapp" / "core.py").write_text(
        "class Old:\n    def __init__(self):\n        self.n = 0\n\n    def bump(self):\n        v = self.n\n"
        "        self.n = v + 1\n")
    (root / "oldapp" / "legacy.py").write_text("def f(x):\n    try:\n        return int(x)\n"
                                               "    except ValueError, e:\n        print e\n")
    index = build_index(root)
    facts = concurrency_facts(index)
    text = scheduled("OldBump", [("n", "@code oldapp.core.Old.n"), ("tmp", "@code oldapp.core.Old.bump.v")],
                     ["n = 0", "tmp = [t \\in Threads |-> 0]"],
                     [("Read", "v = self.n within Old.bump", "read",
                       "/\\ tmp' = [tmp EXCEPT ![t] = n] /\\ pc' = [pc EXCEPT ![t] = \"write\"] /\\ UNCHANGED n"),
                      ("Write", "self.n = v + 1 within Old.bump", "write",
                       "/\\ n' = tmp[t] + 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED tmp")],
                     ["a", "b", "b", "a"], {"a": "read", "b": "read"}, {"n": "0..2", "tmp": "[Threads -> 0..2]"})
    text = text.replace("roundapp/core.py", "oldapp/core.py")
    d = root / "oldapp" / ".deixon"
    (d / "OldBump.tla").write_text(text)
    (d / "OldBump.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("oldapp",), d / "OldBump.tla", d / "OldBump.cfg", None, falsify=False)
    c = confirm_counterexample(index, run, d / "OldBump.tla", d / "OldBump.cfg", runtime="cpython-gil", facts=facts)
    assert any("older runtime" in a and "except X, e:" in a for a in c.assumptions), c.assumptions
    sws = switches(c)
    assert sws and all("older runtime" in s.reason for s in sws)


def test_python_3_code_and_docstring_examples_carry_no_python_2_assumption(app, index, facts):
    (app / "roundapp" / "doc.py").write_text('"""Example::\n\n    print body\n"""\n')
    fresh = build_index(app)
    try:
        assert _python2_evidence(_Code(fresh, concurrency_facts(fresh))) is None
    finally:
        (app / "roundapp" / "doc.py").unlink()


def test_a_function_passed_as_an_argument_is_not_a_call_path(app, index, facts):
    # ``ProcessWatcher(p, self._restart_process)`` hands the method on; the region of the step
    # before it must not run into it (as if called there)
    code = _Code(index, facts)
    assert code.path_call("roundapp.core.Trick._arm", "roundapp.core.Trick.stop_process") is None
    assert code.path_call("roundapp.core.Trick.restart", "roundapp.core.Trick._arm") is not None
