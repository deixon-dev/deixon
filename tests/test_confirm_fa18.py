"""Defects in static confirmation (src/deixon_engine/confirm.py).

Every case runs real TLC on a two-thread lost-update spec over a small package written here (never imported or
run: confirm.py reads it with ast and dis). Thread "a" runs actions RA then WA, thread "b" RB then WB; each
action is located by an ``@at`` tag, so the window under test is the one between a thread's read and its write.

    1   a coroutine driven on its own OS thread, interrupted from another thread, is judged by thread rules
        (it was judged by asyncio rules and refuted on every runtime)
    2   a C call whose return lies in the window (``b"".join(self.buf)``, whose name is a blocking method's) is a
        switch point (it was skipped as "known C code" and refuted under the GIL)
    policy  a window with no call, RESUME, back-edge, with or attribute access that could run Python code still
        refutes under the GIL; one whose second access is a C call, or that reads an attribute of a receiver of
        unknown class, is uncertain
    3   a thread's final pc label that names no action leaves its last region's end unknown: uncertain, never a
        silent pass (a label such as "register")
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import _Code, confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Confirmation cases (tests/test_confirm_fa18.py). Never imported or run by the tests."""

import threading


def note(value):
    return value


class Joiner:
    """R2: the read is a C call named like a blocking method (bytes.join), then the write."""

    def __init__(self):
        self.buf = [b"x"]
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.flush()

    def flush(self):
        data = b"".join(self.buf)
        self.buf = []
        return data


class Tight:
    """Policy: nothing between the read and the write but locals, an int operator and plain attributes."""

    def __init__(self):
        self.val = 0
        self.step = 1
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.incr()

    def incr(self):
        v = self.val
        w = v + self.step
        self.val = w


class Appender:
    """Policy: the second access is itself a C call (deque.append)."""

    def __init__(self):
        import collections
        self.items = collections.deque()
        self.size = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.push(1)

    def push(self, x):
        n = self.size
        self.items.append(x)


class Peeker:
    """Policy: an attribute of a receiver whose class is not known lies in the window."""

    def __init__(self, other):
        self.val = 0
        self.other = other
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.bump()

    def bump(self):
        v = self.val
        flag = self.other.flag
        self.val = v + 1


class Looper:
    """R1: a coroutine driven by the object's own thread; poke() runs on the user's threads."""

    def __init__(self):
        self.val = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        c = self.step()
        try:
            c.send(None)
        except StopIteration:
            pass

    async def step(self):
        v = self.val
        note(v)
        self.val = v + 1

    def poke(self):
        v = self.val
        note(v)
        self.val = v + 1
'''

SPEC = r'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code {valtag}
    val,
    \* @ghost
    tmp,
    \* per-thread program counter
    pc

Threads == {{"a", "b"}}

vars == <<val, tmp, pc>>

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> IF t = "a" THEN "ra" ELSE "rb"]

\* @at lostapp/cases.py: {ra} within {fa}
RA == /\ pc["a"] = "ra"
      /\ tmp' = [tmp EXCEPT !["a"] = val]
      /\ pc' = [pc EXCEPT !["a"] = "wa"]
      /\ UNCHANGED val

\* @at lostapp/cases.py: {wa} within {fa}
WA == /\ pc["a"] = "wa"
      /\ val' = tmp["a"] + 1
      /\ pc' = [pc EXCEPT !["a"] = "{final}"]
      /\ UNCHANGED tmp

\* @at lostapp/cases.py: {rb} within {fb}
RB == /\ pc["b"] = "rb"
      /\ tmp' = [tmp EXCEPT !["b"] = val]
      /\ pc' = [pc EXCEPT !["b"] = "wb"]
      /\ UNCHANGED val

\* @at lostapp/cases.py: {wb} within {fb}
WB == /\ pc["b"] = "wb"
      /\ val' = tmp["b"] + 1
      /\ pc' = [pc EXCEPT !["b"] = "{final}"]
      /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "{final}"
        /\ UNCHANGED vars

Next == RA \/ WA \/ RB \/ WB \/ Done

Spec == Init /\ [][Next]_vars

NoLostUpdate == (\A t \in Threads : pc[t] = "{final}") => val = 2
=============================================================================
'''

CFG = "SPECIFICATION Spec\nINVARIANT NoLostUpdate\n"

CASES = {
    # name: (val tag, thread a's function and lines, thread b's, final label)
    "Joiner": ("Joiner.buf", ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"),
               ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"), "done"),
    "Tight": ("Tight.val", ("Tight.incr", "v = self.val", "self.val = w"),
              ("Tight.incr", "v = self.val", "self.val = w"), "done"),
    "Appender": ("Appender.items", ("Appender.push", "n = self.size", "self.items.append(x)"),
                 ("Appender.push", "n = self.size", "self.items.append(x)"), "done"),
    "Peeker": ("Peeker.val", ("Peeker.bump", "v = self.val", "self.val = v + 1"),
               ("Peeker.bump", "v = self.val", "self.val = v + 1"), "done"),
    "Looper": ("Looper.val", ("Looper.step", "v = self.val", "self.val = v + 1"),
               ("Looper.poke", "v = self.val", "self.val = v + 1"), "done"),
    # R6: the same Tight race, its threads ending at a label that names no action
    "TightLabel": ("Tight.val", ("Tight.incr", "v = self.val", "self.val = w"),
                   ("Tight.incr", "v = self.val", "self.val = w"), "register"),
    # R6 control: a terminal final label is where the thread stops being modelled
    "JoinerDone": ("Joiner.buf", ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"),
                   ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"), "finished"),
    "JoinerLabel": ("Joiner.buf", ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"),
                    ("Joiner.flush", 'data = b"".join(self.buf)', "self.buf = []"), "transmit"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("confirmcases") / "lost"
    pkg = root / "lostapp"
    (pkg / ".deixon").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, (tag, (fa, ra, wa), (fb, rb, wb), final) in CASES.items():
        (pkg / ".deixon" / f"{name}.tla").write_text(SPEC.format(
            name=name, valtag=tag, fa=fa, ra=ra, wa=wa, fb=fb, rb=rb, wb=wb, final=final))
        (pkg / ".deixon" / f"{name}.cfg").write_text(CFG)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-gil"):
    d = app / "lostapp" / ".deixon"
    if name not in _RUNS:
        _, run, _ = check_module_spec(index, ("lostapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
        assert run.outcome == "invariant" and run.violated == "NoLostUpdate"
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime,
                                  facts=facts)


def switch_of(conf, thread):
    """The switch check of the preemption of ``thread`` between its read and its write."""
    out = [c for p in conf.preemptions if p.thread == thread and p.next_step is not None
           for c in p.checks if c.kind == "switch"]
    assert out, f"no preemption of thread {thread} between its two steps: {conf.schedule}"
    return out[0]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Tight")
    assert "lostapp" not in sys.modules and not any(m.startswith("lostapp.") for m in sys.modules)


# ------------------------------------------------------------------------------ 2

def test_a_c_call_returning_inside_the_window_is_a_switch_point(app, index, facts):
    """``b"".join(self.buf)`` then ``self.buf = []``: CPython checks the eval breaker after the C call returns,
    after the read and before the write. Not refuted under the GIL."""
    c = confirm(app, index, facts, "Joiner", runtime="cpython-gil")
    sw = [x for p in c.preemptions for x in p.checks if x.kind == "switch" and p.next_step is not None]
    assert sw and all(x.status == "pass" for x in sw), [x.reason for x in sw]
    assert any("C call that returns inside the window" in x.reason and "join" in x.reason for x in sw)
    assert c.verdict != "refuted", c.reasons


def test_both_runtimes_agree_when_the_gil_can_switch(app, index, facts):
    c = confirm(app, index, facts, "Joiner", runtime="unknown")
    assert c.by_runtime.get("cpython-gil") != "refuted", c.reasons
    assert c.by_runtime.get("cpython-gil") == c.by_runtime.get("cpython-free-threaded")


# ----------------------------------------------------------------------------- refutation policy

def test_a_call_free_window_of_plain_accesses_still_refutes_under_the_gil(app, index, facts):
    """``v = self.val; w = v + self.step; self.val = w``: LOAD_FAST/STORE_FAST, a plain attribute of a known class
    and BINARY_OP on ints only. Measured: no switch in such a window (probe_switch_r5.py, ``w_nocall``)."""
    gil = confirm(app, index, facts, "Tight", runtime="cpython-gil")
    assert gil.verdict == "refuted", gil.reasons
    # only a thread whose check-to-use span is call-free refutes the finding; a pause with no
    # check-to-use span of its own (a, whose interrupter only reads) is not essential and stays uncertain
    refuting = [switch_of(gil, t) for t in ("a", "b") if switch_of(gil, t).status == "refuted"]
    assert refuting, [switch_of(gil, t).reason for t in ("a", "b")]
    assert any("no call, RESUME, back-edge, with or attribute access" in s.reason for s in refuting)
    free = confirm(app, index, facts, "Tight", runtime="cpython-free-threaded")
    assert free.verdict != "refuted"


def test_a_window_whose_second_access_is_a_c_call_is_uncertain_not_refuted(app, index, facts):
    c = confirm(app, index, facts, "Appender", runtime="cpython-gil")
    sw = switch_of(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "second access is a C call" in sw.reason
    assert c.verdict != "refuted", c.reasons


def test_an_attribute_of_a_receiver_of_unknown_class_in_the_window_is_uncertain(app, index, facts):
    c = confirm(app, index, facts, "Peeker", runtime="cpython-gil")
    sw = switch_of(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "flag" in sw.reason and "not known" in sw.reason
    assert c.verdict != "refuted", c.reasons


# ------------------------------------------------------------------------------ 1

def test_a_coroutine_interrupted_from_another_os_thread_follows_thread_rules(app, index, facts):
    """Looper.step is a coroutine its own thread drives; poke() runs on the user's threads. The window holds
    ``note(v)``, a switch point under the GIL; under asyncio rules (no await) it was refuted on every runtime."""
    for rt in ("cpython-gil", "cpython-free-threaded"):
        c = confirm(app, index, facts, "Looper", runtime=rt)
        sw = switch_of(c, "a")
        assert sw.detail.get("model") == "threads", sw.reason
        assert sw.status == "pass", sw.reason
        assert c.verdict != "refuted", (rt, c.reasons)


def _stub_code(contexts, is_async=True):
    code = _Code.__new__(_Code)
    fn = SimpleNamespace(is_async=is_async)
    code.eng = SimpleNamespace(e=SimpleNamespace(fns={"m.C.f": fn}))
    code.facts = SimpleNamespace(context=lambda cid: contexts.get(cid))
    return code


def _ctx(model, kind="thread", starts=1):
    return SimpleNamespace(model=model, kind=kind, evidence=["x.py:1"] * starts)


def test_switch_model_needs_every_interrupting_step_on_the_same_context():
    ctxs = {"thread:Sel.run": _ctx("threads"), "thread:Other.run": _ctx("threads"), "caller": _ctx("threads", "caller"),
            "task:a": _ctx("asyncio", "async-task"), "task:b": _ctx("asyncio", "async-task"),
            "thread:Multi.run": _ctx("threads", starts=2)}
    code = _stub_code(ctxs)
    # the same single execution context: the interrupting step runs only when the coroutine suspends
    assert code.switch_model("m.C.f", {"thread:Sel.run"}, {"thread:Sel.run"})[0] == "asyncio"
    # asyncio tasks and callbacks only
    assert code.switch_model("m.C.f", {"task:a"}, {"task:b"})[0] == "asyncio"
    # another OS thread, the user's threads, a context started at several places, mixed, unknown: thread rules
    assert code.switch_model("m.C.f", {"thread:Sel.run"}, {"thread:Other.run"})[0] == "threads"
    assert code.switch_model("m.C.f", {"thread:Sel.run"}, {"caller"})[0] == "threads"
    assert code.switch_model("m.C.f", {"caller"}, {"caller"})[0] == "threads"
    assert code.switch_model("m.C.f", {"thread:Multi.run"}, {"thread:Multi.run"})[0] == "threads"
    assert code.switch_model("m.C.f", {"task:a"}, {"task:b", "thread:Other.run"})[0] == "threads"
    assert code.switch_model("m.C.f", {"thread:Sel.run"}, set())[0] == "threads"
    assert code.switch_model("m.C.f", {"thread:Sel.run"}, {"nowhere"})[0] == "threads"
    assert code.switch_model("m.C.f", set(), {"thread:Sel.run"})[0] == "threads"
    why = code.switch_model("m.C.f", {"thread:Sel.run"}, {"thread:Other.run"})[1]
    assert "not one event loop" in why


def test_a_cooperative_context_interrupted_by_a_thread_follows_thread_rules():
    ctxs = {"greenlet:g": _ctx("gevent", "greenlet"), "greenlet:h": _ctx("gevent", "greenlet"),
            "thread:T.run": _ctx("threads")}
    code = _stub_code(ctxs, is_async=False)
    assert code.switch_model("m.C.f", {"greenlet:g"}, {"greenlet:h"})[0] == "gevent"
    assert code.switch_model("m.C.f", {"greenlet:g"}, {"thread:T.run"})[0] == "threads"
    assert code.switch_model("m.C.f", {"greenlet:g"}, set())[0] == "threads"


# ------------------------------------------------------------------------------ 3

def test_a_final_label_that_names_no_action_is_uncertain_never_a_silent_pass(app, index, facts):
    """The Joiner race ends both threads at "transmit", which names no action: where their last steps end is
    unknown. With the terminal label "finished" the same race is not made uncertain by it."""
    for rt in ("cpython-free-threaded", "cpython-gil"):
        c = confirm(app, index, facts, "JoinerLabel", runtime=rt)
        assert c.verdict == "uncertain", (rt, c.verdict, c.reasons)
        assert any("final pc label 'transmit' names no action" in r for r in c.uncertain), c.uncertain
        done = confirm(app, index, facts, "JoinerDone", runtime=rt)
        assert not any("final pc label" in r for r in done.uncertain), done.uncertain


def test_the_label_does_not_hide_a_refutation(app, index, facts):
    c = confirm(app, index, facts, "TightLabel", runtime="cpython-gil")
    assert c.verdict == "refuted", c.reasons
    assert any("final pc label 'register' names no action" in r for r in c.uncertain)


# ----------------------------------------------------------------------------- Python 2 evidence scope

def _py2_tree(root: Path, vendored_only: bool) -> Path:
    pkg = root / "p2app"
    (pkg / "vendor").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "vendor" / "__init__.py").write_text("")
    (pkg / "vendor" / "selectors34.py").write_text("from collections import Mapping\n\n\nclass M(Mapping):\n    pass\n")
    own = "def f():\n    return 1\n" if vendored_only else "from collections import Mapping\n\n\ndef f():\n    return 1\n"
    (pkg / "core.py").write_text(own)
    return root


def test_vendored_python2_code_puts_no_python2_assumption_on_the_switch_rules(tmp_path):
    """A vendored ``selectors34.py`` (a collections ABC alias) made every switch verdict
    assume the code targets Python 2. Vendored files (``census.python2_scope``) are not the package's evidence;
    the same line in the package's own module still is."""
    from deixon_engine.confirm import _python2_evidence
    vend = build_index(_py2_tree(tmp_path / "v", vendored_only=True))
    assert _python2_evidence(SimpleNamespace(index=vend)) is None
    own = build_index(_py2_tree(tmp_path / "o", vendored_only=False))
    got = _python2_evidence(SimpleNamespace(index=own))
    assert got is not None and "p2app/core.py" in got and "vendor" not in got
