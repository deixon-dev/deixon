"""Static confirmation fixes (src/deixon_engine/confirm.py).

Every case runs real TLC on a spec over a small synthetic package, ``wireapp``, written by this module
into a temporary directory; its code is never imported or run. Each case pins one fix:

    1    a coarse match must be a write of the variable's own attribute: a function tag does not let a
         write of another attribute stand for it; a write of the attribute on a receiver of unknown class
         is uncertain, never a pass
    2    a step that primes a variable but leaves its value as it was is still checked; the reason says so
    3    a thread paused twice at a loop header, with an iteration in between, can be switched out at the
         loop's back-edge: never "no switch point" under the GIL
    4    @external socket.socket.send matches a send on a factory's result, through a project wrapper
         method, and through a project class typed beside the factory's result; never on a receiver of
         another known class
    5    a variable for who holds a lock (@code on a Lock attribute) is matched by acquire/release
    ids  a confirmation's id changes when the spec's tags change
"""

import re
import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CORE = '''"""Synthetic code for tests/test_confirm_fixes_e185.py. Never imported or run."""

import io
import socket
import threading


def note(value):
    return value


def make_conn(host):
    return socket.create_connection((host, 1883))


class Msg:
    def __init__(self, mid):
        self.mid = mid
        self.state = 0


class Wrapper:
    """A project class that wraps a socket and sends through it."""

    def __init__(self, sock):
        self._raw = sock

    def send(self, data):
        return self._raw.send(data)


class Worker:
    """A worker thread and the user's threads both run work()."""

    def __init__(self, host):
        self._sent = 0
        self._hits = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.work([])


class Other(Worker):
    def work(self, items):
        v = self._sent
        note(v)
        self._hits = v + 1


class Loose(Worker):
    def work(self, items):
        v = self._sent
        note(v)
        for m in items:
            m.state = v + 1


class Exact(Worker):
    def work(self, items):
        v = self._sent
        note(v)
        self._sent = v + 1


class Factory(Worker):
    def __init__(self, host):
        super().__init__(host)
        self._sock = socket.create_connection((host, 1883))

    def work(self, items):
        v = self._sent
        note(v)
        self._sock.send(b"x")


class Wrapped(Worker):
    def __init__(self, host):
        super().__init__(host)
        self._sock = make_conn(host)

    def _sock_send(self, data):
        return self._sock.send(data)

    def work(self, items):
        v = self._sent
        note(v)
        self._sock_send(b"x")


class WebSock(Worker):
    def __init__(self, host):
        super().__init__(host)
        self._sock = Wrapper(socket.create_connection((host, 1883)))

    def work(self, items):
        v = self._sent
        note(v)
        self._sock.send(b"x")


class Either(Worker):
    def __init__(self, host, ws):
        super().__init__(host)
        sock = make_conn(host)
        if ws:
            sock = Wrapper(sock)
        self._sock = sock

    def work(self, items):
        v = self._sent
        note(v)
        self._sock.send(b"x")


class Buffer(Worker):
    def __init__(self, host):
        super().__init__(host)
        self._sock = io.BytesIO()

    def work(self, items):
        v = self._sent
        note(v)
        self._sock.send(b"x")


class Guard:
    def __init__(self):
        self._lock = threading.Lock()
        self._n = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.bump()

    def bump(self):
        self._lock.acquire()
        v = self._n
        self._lock.release()
        note(v)
        self._n = v + 1


class Sloppy:
    def __init__(self):
        self._lock = threading.Lock()
        self._n = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.bump()

    def lock(self):
        self._lock.acquire()

    def mark(self):
        pass

    def unmark(self):
        pass

    def bump(self):
        self.mark()
        v = self._n
        self.unmark()
        note(v)
        self._n = v + 1


class Queue:
    def __init__(self):
        self._queue = []
        self._done = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self._drain()

    def _drain(self):
        for item in self._queue:
            self._done = item

    def push(self, x):
        self._queue.append(x)
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n"


def lost_update(name: str, cls: str, *, node_tag: str, write: str, extra: str = "", bump: str | None = None) -> str:
    """Two threads read ``node``, then write it plus one (a lost update), in ``cls.work``: the read step
    at ``v = self._sent``, the write step at ``write``. ``bump``: also an unconditional ``mark' = mark +
    Bump[t]`` in the write step, ``mark`` tagged ``@code wireapp.core.Worker._hits``."""
    m = bump is not None
    return f"""---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \\* {node_tag}
    node,
    \\* @code wireapp.core.{cls}.work.v
    tmp,
{"    " + chr(92) + "* @code wireapp.core.Worker._hits" + chr(10) + "    mark," + chr(10) if m else ""}    pc

Threads == {{"a", "b"}}
{("Bump == " + bump) if m else ""}

vars == <<node, tmp, pc{", mark" if m else ""}>>

TypeOK == /\\ node \\in 0..2
          /\\ tmp \\in [Threads -> 0..2]
          /\\ pc \\in [Threads -> {{"read", "write", "done"}}]

Init == /\\ node = 0
        /\\ tmp = [t \\in Threads |-> 0]
        /\\ pc = [t \\in Threads |-> "read"]{(chr(10) + "        /" + chr(92) + " mark = 0") if m else ""}

\\* @at wireapp/core.py: v = self._sent within {cls}.work
Read(t) == /\\ pc[t] = "read"
           /\\ tmp' = [tmp EXCEPT ![t] = node]
           /\\ pc' = [pc EXCEPT ![t] = "write"]
           /\\ UNCHANGED node{(chr(10) + "           /" + chr(92) + " UNCHANGED mark") if m else ""}

\\* @at wireapp/core.py: {write} within {cls}.work
Write(t) == /\\ pc[t] = "write"
            /\\ node' = tmp[t] + 1
            /\\ pc' = [pc EXCEPT ![t] = "done"]
            /\\ UNCHANGED tmp{(chr(10) + "            /" + chr(92) + " mark' = mark + Bump[t]") if m else ""}
{extra}
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars

Next == \\/ \\E t \\in Threads : Read(t) \\/ Write(t)
        \\/ Done

Spec == Init /\\ [][Next]_vars

NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => node = 2
====
"""


LOCK = """---- MODULE Lock ----
EXTENDS Naturals

VARIABLES
    \\* @code wireapp.core.Guard._lock
    owner,
    \\* @code wireapp.core.Guard._n
    n,
    \\* @code wireapp.core.Guard.bump.v
    tmp,
    pc

Threads == {"a", "b"}

vars == <<owner, n, tmp, pc>>

TypeOK == /\\ owner \\in Threads \\cup {"none"}
          /\\ n \\in 0..2
          /\\ tmp \\in [Threads -> 0..2]
          /\\ pc \\in [Threads -> {"take", "read", "drop", "put", "done"}]

Init == /\\ owner = "none"
        /\\ n = 0
        /\\ tmp = [t \\in Threads |-> 0]
        /\\ pc = [t \\in Threads |-> "take"]

\\* @at wireapp/core.py: self._lock.acquire() within Guard.bump
Take(t) == /\\ pc[t] = "take"
           /\\ owner = "none"
           /\\ owner' = t
           /\\ pc' = [pc EXCEPT ![t] = "read"]
           /\\ UNCHANGED <<n, tmp>>

\\* @at wireapp/core.py: v = self._n within Guard.bump
Read(t) == /\\ pc[t] = "read"
           /\\ tmp' = [tmp EXCEPT ![t] = n]
           /\\ pc' = [pc EXCEPT ![t] = "drop"]
           /\\ UNCHANGED <<n, owner>>

\\* @at wireapp/core.py: self._lock.release() within Guard.bump
Drop(t) == /\\ pc[t] = "drop"
           /\\ owner' = "none"
           /\\ pc' = [pc EXCEPT ![t] = "put"]
           /\\ UNCHANGED <<n, tmp>>

\\* @at wireapp/core.py: self._n = v + 1 within Guard.bump
Put(t) == /\\ pc[t] = "put"
          /\\ n' = tmp[t] + 1
          /\\ pc' = [pc EXCEPT ![t] = "done"]
          /\\ UNCHANGED <<tmp, owner>>

\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars

Next == \\/ \\E t \\in Threads : Take(t) \\/ Read(t) \\/ Drop(t) \\/ Put(t)
        \\/ Done

Spec == Init /\\ [][Next]_vars

NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => n = 2
====
"""

# thread a (the worker) goes round _drain's loop twice; thread b (the user's) pushes in between
LOOP = """---- MODULE Loop ----
EXTENDS Naturals

VARIABLES
    \\* @code wireapp.core.Queue._queue
    q,
    \\* @ghost
    its,
    \\* @ghost
    mid,
    pc

vars == <<q, its, mid, pc>>

TypeOK == /\\ q \\in 0..2
          /\\ its \\in 0..2
          /\\ mid \\in BOOLEAN
          /\\ pc \\in [{"a", "b"} -> {"iter", "push", "done"}]

Init == /\\ q = 0
        /\\ its = 0
        /\\ mid = FALSE
        /\\ pc = [t \\in {"a", "b"} |-> IF t = "a" THEN "iter" ELSE "push"]

\\* @at wireapp/core.py: for item in self._queue: within Queue._drain
Iter(t) == /\\ pc[t] = "iter"
           /\\ its' = its + 1
           /\\ pc' = [pc EXCEPT ![t] = IF its + 1 = 2 THEN "done" ELSE "iter"]
           /\\ UNCHANGED <<q, mid>>

\\* @at wireapp/core.py: self._queue.append(x) within Queue.push
Push(t) == /\\ pc[t] = "push"
           /\\ q' = q + 1
           /\\ mid' = (its = 1)
           /\\ pc' = [pc EXCEPT ![t] = "done"]
           /\\ UNCHANGED its

\\* @saturation
Done == /\\ \\A t \\in {"a", "b"} : pc[t] = "done"
        /\\ UNCHANGED vars

Next == \\/ Iter("a") \\/ Push("b")
        \\/ Done

Spec == Init /\\ [][Next]_vars

NoLostUpdate == pc["a"] = "done" => ~mid
====
"""

SEND = "@external socket.socket.send"


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("confirm_paho") / "wireapp"
    (root / "wireapp" / ".deixon").mkdir(parents=True)
    (root / "wireapp" / "__init__.py").write_text("")
    (root / "wireapp" / "core.py").write_text(CORE)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name, text, runtime="cpython-free-threaded", violated="NoLostUpdate"):
    d = app / "wireapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("wireapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    assert run.outcome == "invariant" and run.violated == violated, (run.outcome, run.violated)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime, facts=facts)


def effects(c, var):
    return [e for e in c.effects if e.detail.get("variable") == var]


def test_the_fixture_code_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Plain", lost_update("Plain", "Exact", node_tag="@code wireapp.core.Worker._sent",
                                                    write="self._sent = v + 1"))
    assert not [m for m in sys.modules if m == "wireapp" or m.startswith("wireapp.")]


# -----------------------------------------------------------------------------  1: coarse matching

def test_a_function_tag_does_not_let_a_write_of_another_attribute_stand_for_the_variable(app, index, facts):
    """node is tagged with Worker._sent and with the function work(); the only write in the write step's
    region is to _hits. Before the fix the coarse rule accepted it ("the region writes or runs ...")."""
    tag = "@code wireapp.core.Worker._sent wireapp.core.Other.work"
    c = confirm(app, index, facts, "Coarse", lost_update("Coarse", "Other", node_tag=tag, write="self._hits = v + 1"))
    ws = [e for e in effects(c, "node") if not e.detail.get("same_value")]
    assert ws and all(e.status != "pass" for e in ws), [(e.status, e.reason) for e in ws]
    assert all(e.status == "mismatch" and "never writes wireapp.core.Worker._sent" in e.reason for e in ws)
    assert not any("matched coarsely" in a for a in c.assumptions)
    assert c.verdict == "mismatch"


def test_a_function_tag_alone_still_matches_coarsely_and_says_so(app, index, facts):
    """With no attribute named, the function tag is the variable's whole mapping: coarse, as before."""
    c = confirm(app, index, facts, "Fn", lost_update("Fn", "Other", node_tag="@code wireapp.core.Other.work",
                                                     write="self._hits = v + 1"))
    ws = [e for e in effects(c, "node")]
    assert ws and all(e.status == "pass" and e.detail.get("coarse") for e in ws)
    assert any("matched coarsely" in a for a in c.assumptions)


def test_a_write_of_the_attribute_on_a_receiver_of_unknown_class_is_uncertain_never_a_pass(app, index, facts):
    """``for m in items: m.state = ...`` with items an untyped parameter: it may be Msg.state, or not."""
    c = confirm(app, index, facts, "Untyped", lost_update("Untyped", "Loose", node_tag="@code wireapp.core.Msg.state",
                                                          write="for m in items:"))
    ws = [e for e in effects(c, "node") if not e.detail.get("same_value")]
    assert ws and all(e.status == "uncertain" for e in ws), [(e.status, e.reason) for e in ws]
    assert all("m.state = v + 1" in e.reason and "class the static facts do not know" in e.reason for e in ws)
    assert c.verdict == "uncertain"


def test_an_exact_write_of_the_attribute_still_passes(app, index, facts):
    c = confirm(app, index, facts, "Exact", lost_update("Exact", "Exact", node_tag="@code wireapp.core.Worker._sent",
                                                        write="self._sent = v + 1"))
    assert all(e.status == "pass" for e in effects(c, "node")) and c.verdict == "confirmed", c.reasons


# ------------------------------------------------------------------------------ 2: value-based writes

def test_a_write_that_leaves_the_value_as_it_was_is_still_checked_and_the_reason_says_how_to_fix_the_spec(
        app, index, facts):
    """mark' = mark + Bump[t], Bump all 0: primed unconditionally, never changed; work() never writes _hits.
    Still a mismatch (a lost update's second write also stores the value already there, and must be checked),
    but the reason points at a conditional write."""
    c = confirm(app, index, facts, "Same", lost_update("Same", "Exact", node_tag="@code wireapp.core.Worker._sent",
                                                       write="self._sent = v + 1", bump='[t \\in Threads |-> 0]'))
    ms = effects(c, "mark")
    assert ms and all(e.status == "mismatch" and e.detail.get("same_value") for e in ms), \
        [(e.status, e.reason) for e in ms]
    assert all("write the spec's update conditionally" in e.reason for e in ms)
    assert c.verdict == "mismatch", c.reasons


def test_a_write_that_changes_the_value_still_needs_a_code_write(app, index, facts):
    c = confirm(app, index, facts, "Changed", lost_update("Changed", "Exact", node_tag="@code wireapp.core.Worker._sent",
                                                          write="self._sent = v + 1", bump='[t \\in Threads |-> 1]'))
    ms = effects(c, "mark")
    assert any(e.status == "mismatch" and not e.detail.get("same_value") for e in ms)
    assert c.verdict == "mismatch"


# -----------------------------------------------------------------------------  3: a loop iteration between pauses

def test_two_pauses_at_one_loop_header_have_the_back_edge_between_them(app, index, facts):
    c = confirm(app, index, facts, "Loop", LOOP, runtime="cpython-gil")
    assert c.schedule == [["a", "iter"], ["b", "push"], ["a", "iter"]]
    pre = next(p for p in c.preemptions if p.thread == "a" and p.next_step == "iter")
    [sw] = [x for x in pre.checks if x.kind == "switch"]
    assert sw.status == "pass" and "back-edge" in sw.reason, sw.reason
    assert c.verdict == "confirmed", c.reasons
    u = confirm(app, index, facts, "Loop", LOOP, runtime="unknown")
    assert u.by_runtime["cpython-gil"] != "refuted" and u.by_runtime["cpython-gil"] == "confirmed"


# ------------------------------------------------------------------------------ 4: external calls

@pytest.mark.parametrize("cls, write, why", [
    ("Factory", 'self._sock.send(b"x")', "the result of create_connection()"),
    ("Wrapped", 'self._sock_send(b"x")', "class is unknown"),         # through a project wrapper method
    ("WebSock", 'self._sock.send(b"x")', "create_connection()"),      # through Wrapper.send, to its socket
    # Wrapper(socket.create_connection(..)) disputes Wrapper.__init__'s sock, so _raw is no longer also "Wrapper"
    ("Either", 'self._sock.send(b"x")', "the result of create_connection()"),
])
def test_an_external_send_matches_through_factories_and_wrappers_and_says_so(app, index, facts, cls, write, why):
    c = confirm(app, index, facts, f"Send{cls}", lost_update(f"Send{cls}", cls, node_tag=SEND, write=write))
    ws = effects(c, "node")
    assert ws and all(e.status == "pass" and e.detail["matched"] == "by-name" for e in ws), \
        [(e.status, e.reason) for e in ws]
    assert any(why in e.detail["receiver"] for e in ws), [e.detail for e in ws]
    assert any(a.startswith("node: matched by method name on an untyped receiver") for a in c.assumptions)
    assert c.verdict == "confirmed", c.reasons


def test_an_external_send_never_matches_a_receiver_of_another_known_class(app, index, facts):
    c = confirm(app, index, facts, "SendBuffer", lost_update("SendBuffer", "Buffer", node_tag=SEND,
                                                             write='self._sock.send(b"x")'))
    ws = [e for e in effects(c, "node") if not e.detail.get("same_value")]
    assert c.verdict == "mismatch" and ws and all(e.status == "mismatch" for e in ws)


# ------------------------------------------------------------------------------ 5: lock-holder variables

def test_a_lock_holder_variable_is_matched_by_acquire_and_release(app, index, facts):
    c = confirm(app, index, facts, "Lock", LOCK)
    os_ = effects(c, "owner")
    assert len(os_) >= 2 and all(e.status == "pass" and e.detail.get("lock") for e in os_), \
        [(e.status, e.reason) for e in os_]
    assert any("calls acquire()" in e.reason for e in os_) and any("calls release()" in e.reason for e in os_)
    assert not [e for e in c.effects if e.status == "mismatch"]


def test_a_lock_holder_step_whose_code_does_not_touch_the_lock_is_a_mismatch(app, index, facts):
    """Sloppy.bump marks and unmarks instead of acquiring: _lock is a lock (built from threading.Lock and
    acquired in lock()), but the Take and Drop steps' code never touches it."""
    t = LOCK.replace("MODULE Lock", "MODULE LockOff").replace("Guard", "Sloppy").replace(
        "self._lock.acquire() within", "self.mark() within").replace("self._lock.release() within", "self.unmark() within")
    c = confirm(app, index, facts, "LockOff", t)
    bad = [e for e in effects(c, "owner") if e.status == "mismatch"]
    assert len(bad) >= 2 and all("never acquires or releases" in e.reason for e in bad), \
        [(e.status, e.reason) for e in effects(c, "owner")]
    assert c.verdict == "mismatch"


# ----------------------------------------------------------------------------- ids and reasons

def test_a_confirmation_id_changes_with_the_specs_tags(app, index, facts):
    """The same counterexample, re-run after a retag, gets a new id (never one id for two verdicts)."""
    a = lost_update("Retag", "Factory", node_tag="@external socket.socket.recv", write='self._sock.send(b"x")')
    b = lost_update("Retag", "Factory", node_tag=SEND, write='self._sock.send(b"x")')
    c1, c2 = confirm(app, index, facts, "Retag", a), confirm(app, index, facts, "Retag", b)
    assert c1.verdict != c2.verdict and c1.id != c2.id
    assert confirm(app, index, facts, "Retag", b).id == c2.id         # the same content: the same id


def test_no_reason_is_cut_off_mid_sentence():
    src = (Path(__file__).resolve().parents[1] / "src" / "deixon_engine" / "confirm.py").read_text()
    assert not re.search(r"which may\"", src)
