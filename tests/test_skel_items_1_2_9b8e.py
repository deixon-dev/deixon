"""Skeleton analysis items 1-2.

Item 1, the status-machine scaffold: two status fields on one class declare ``<Class>Ids`` once (declaring it twice
got slices refused); a guarded transition is emitted only for a field the skeleton
declares (it cited an undeclared variable, which SANY rejects); a value written through another object's
attribute (``self._context.state = RUNNING``, an imported constant, or an enum member) is in the value set
(a value set used to miss RUNNING/CLOSED/STOPPED).

Item 2: declare by relevance, ranked (the proposal's state, the locks held while touching it, same-function
read-then-write partners, race-candidate partners, the rest), at most ``RELEVANCE_CAP`` variables, the tail
under ``not_declared`` with its reason and a count line; pre-start writes (a function only ``__init__`` calls) and
locks held in a local are not declared; example/demo/test/main functions get no placeholder; a helper passed by
reference (a partial, a timer) or called from a handed-off closure is never inlined, and every inlined helper
has a placeholder of its own marked "inlined into X".

Each test fails on HEAD 48e297c (an export, ``-o pythonpath="<export>/src <export>/shims/python"``); the
controls pass on both.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_sany
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import generate, slice_state
from deixon_engine.tla.text import read_module


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def _sany_ok(tmp_path: Path, text: str) -> tuple[bool, list[str]]:
    mod = read_module(text)
    p = tmp_path / "sany" / f"{mod.name}.tla"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    r = run_sany(p)
    return r.ok, list(r.errors)


def _gen(root: Path, bundle: str, functions: list[str], state: list[str] | None = None, module: str = "Sl"):
    index = build_index(root)
    facts = concurrency_facts(index)
    return generate(index, (bundle,), functions=functions, module=module, state=state, facts=facts)


# ------------------------------------------------------------------------------------------ item 1: the status-machine scaffold

CHANNEL = '''import threading


class Channel:
    def __init__(self):
        self._recv_state = "open"
        self._send_state = "open"
        self._recv_buf = []

    def close_recv(self):
        if self._recv_state == "open":
            self._recv_state = "closed"
        self._recv_buf.clear()

    def close_send(self):
        if self._send_state == "open":
            self._send_state = "closed"

    def feed(self, data):
        if self._recv_state == "open":
            self._recv_buf.append(data)
        if self._send_state == "closed":
            self._send_state = "eof"
'''


@pytest.fixture
def chan(tmp_path) -> Path:
    return _write(tmp_path / "c10", {"cpkg/__init__.py": "", "cpkg/chan.py": CHANNEL})


def test_two_status_fields_on_one_class_declare_its_ids_once_and_parse(chan, tmp_path):
    sk = _gen(chan, "cpkg", ["cpkg.chan.Channel.close_recv", "cpkg.chan.Channel.close_send",
                             "cpkg.chan.Channel.feed"], module="ChanSlice")
    mod = read_module(sk.text)
    assert {"Channel_recv_state", "Channel_send_state"} <= set(mod.variables)
    assert list(mod.constants).count("ChannelIds") == 1
    assert "objects whose cpkg.chan.Channel._recv_state, cpkg.chan.Channel._send_state are modelled" in sk.text
    ok, errors = _sany_ok(tmp_path, sk.text)
    assert ok, errors


PIPE = '''class Pipe:
    def __init__(self):
        self.state = "idle"

    def open(self):
        if self.state == "idle":
            self.state = "open"

    def close(self):
        if self.state == "open":
            self.state = "closed"
'''


def test_control_a_single_status_field_class_keeps_its_ids_line_and_transitions(tmp_path):
    root = _write(tmp_path / "p", {"ppkg/__init__.py": "", "ppkg/pipe.py": PIPE})
    sk = _gen(root, "ppkg", ["ppkg.pipe.Pipe.open", "ppkg.pipe.Pipe.close"], module="PipeSlice")
    mod = read_module(sk.text)
    assert set(mod.variables) == {"Pipe_state", "pc"} and list(mod.constants).count("PipeIds") == 1
    # the constant's comment and the transitions are what HEAD wrote
    assert "    \\* objects whose ppkg.pipe.Pipe.state is modelled\n    PipeIds" in sk.text
    assert {"OpenOpen", "CloseClosed"} <= set(mod.definitions)
    assert _sany_ok(tmp_path, sk.text)[0]


GUARDED = '''import threading


class Door:
    def __init__(self):
        self._lock = threading.Lock()
        self.state = "open"
        self.visits = 0

    def shut(self):
        with self._lock:
            if self.state == "open":
                self.state = "shut"

    def knock(self):
        self.visits += 1

    def peek(self):
        return self.visits
'''


def test_a_transition_is_emitted_only_for_a_declared_status_field(tmp_path):
    root = _write(tmp_path / "g", {"gpkg/__init__.py": "", "gpkg/door.py": GUARDED})
    sk = _gen(root, "gpkg", ["gpkg.door.Door.shut", "gpkg.door.Door.knock", "gpkg.door.Door.peek"],
              module="DoorSlice")
    mod = read_module(sk.text)
    # Door.state: one listed function touches it, under the lock, no race candidate -> not declared
    assert "Door_state" not in mod.variables and "DoorIds" not in mod.constants
    assert "state machine" not in sk.text, "a transition cites a variable the skeleton does not declare"
    ok, errors = _sany_ok(tmp_path, sk.text)
    assert ok, errors


COMMON = '''import enum

STOPPED = 0
RUNNING = 1
CLOSED = 2
CREATED = 3


class Phase(enum.Enum):
    DRAINING = 4
'''

POOLCTX = '''import threading

from .common import CREATED, RUNNING, STOPPED, Phase
from . import common


class Context:
    def __init__(self):
        self.state = CREATED
        self.tasks = []


class Pool:
    def __init__(self):
        self._context = Context()

    def start(self):
        self._context.state = RUNNING
        threading.Thread(target=self.run).start()

    def run(self):
        while self._context.state == RUNNING:
            self._context.tasks.append(1)

    def close(self):
        self._context.state = common.CLOSED

    def drain(self):
        self._context.state = Phase.DRAINING

    def stop(self):
        self._context.state = STOPPED
'''


def test_a_value_written_through_another_objects_attribute_is_in_the_value_set(tmp_path):
    root = _write(tmp_path / "v", {"vpkg/__init__.py": "", "vpkg/common.py": COMMON, "vpkg/pool.py": POOLCTX})
    sk = _gen(root, "vpkg", ["vpkg.pool.Pool.start", "vpkg.pool.Pool.run", "vpkg.pool.Pool.close",
                             "vpkg.pool.Pool.drain", "vpkg.pool.Pool.stop"], state=["vpkg.pool.Context.state"],
              module="CtxState")
    values = next(d for n, d in read_module(sk.text).definitions.items() if n.endswith("Values"))
    got = set(v.strip().strip('"') for v in values.body.strip("{} \n").split(","))
    assert {"RUNNING", "STOPPED", "CLOSED", "DRAINING", "CREATED"} <= got, got


# ------------------------------------------------------------------------------- item 2a: relevance

WIDE = '''import threading


class Hub:
    def __init__(self):
        self._lock = threading.Lock()
        self.count = 0
        self.limit = 0
        self.a1 = self.a2 = self.a3 = self.a4 = self.a5 = self.a6 = self.a7 = self.a8 = self.a9 = 0
        self.cfg = None
        self._setup()

    def _setup(self):
        self.cfg = {"x": 1}

    def reload(self):
        return self.cfg

    def bump(self):
        with self._lock:
            self.count += 1
        if self.limit < self.count:
            self.limit = self.count

    def reset(self):
        with self._lock:
            self.count = 0

    def churn(self):
        self.a1 = 1; self.a2 = 1; self.a3 = 1; self.a4 = 1; self.a5 = 1
        self.a6 = 1; self.a7 = 1; self.a8 = 1; self.a9 = 1

    def churn2(self):
        self.a1 = 2; self.a2 = 2; self.a3 = 2; self.a4 = 2; self.a5 = 2
        self.a6 = 2; self.a7 = 2; self.a8 = 2; self.a9 = 2
'''

WIDE_FNS = ["wpkg.hub.Hub.bump", "wpkg.hub.Hub.reset", "wpkg.hub.Hub.churn", "wpkg.hub.Hub.churn2",
            "wpkg.hub.Hub._setup", "wpkg.hub.Hub.reload"]


@pytest.fixture
def wide(tmp_path) -> Path:
    return _write(tmp_path / "w", {"wpkg/__init__.py": "", "wpkg/hub.py": WIDE})


def test_relevance_the_slice_state_its_lock_and_partner_come_first_and_the_tail_is_named(wide, tmp_path):
    sk = _gen(wide, "wpkg", WIDE_FNS, state=["wpkg.hub.Hub.count"], module="HubCount")
    mod = read_module(sk.text)
    declared = [v for v in mod.variables if v != "pc"]
    assert len(declared) <= 8, declared
    assert {"count", "Hub_lock", "limit"} <= set(declared)       # the state, its lock, its read-then-write partner
    out = sk.slice["ranked_out"]
    tail = [k for k, why in out.items() if why.startswith("ranked ")]
    assert len(tail) == 12 - 8 and all(k in sk.slice["not_declared"] for k in tail)
    assert f"\\* not declared: {len(tail)} more racing item(s) ranked below the first 8" in sk.text
    assert sk.slice["rank"]["wpkg.hub.Hub.count"] == 0 and sk.slice["rank"]["wpkg.hub.Hub._lock"] == 1
    assert sk.slice["rank"]["wpkg.hub.Hub.limit"] == 2
    assert _sany_ok(tmp_path, sk.text)[0]


PRESTART = '''class Svc:
    def __init__(self):
        self.count = 0
        self.cfg = None
        self.configure()

    def configure(self):
        self.cfg = {"x": 1}

    def reload(self):
        return self.cfg

    def bump(self):
        self.count += 1
'''


def test_a_write_by_a_function_only_init_calls_is_construction_not_racing_state(tmp_path):
    # gunicorn's Arbiter.setup, called from __init__ only: its writes happen before any other thread sees the object
    root = _write(tmp_path / "ps", {"ppkg/__init__.py": "", "ppkg/svc.py": PRESTART})
    sk = _gen(root, "ppkg", ["ppkg.svc.Svc.configure", "ppkg.svc.Svc.reload", "ppkg.svc.Svc.bump"],
              state=["ppkg.svc.Svc.count"], module="SvcCount")
    assert "ppkg.svc.Svc.cfg" not in sk.slice["declared"]
    assert "ppkg.svc.Svc.cfg" in sk.slice["not_declared"]
    assert set(read_module(sk.text).variables) == {"count", "pc"}


CALLBACK_IN_INIT = '''class Conn:
    def __init__(self):
        self._cbs = []

    def on_close(self, cb):
        self._cbs.append(cb)


class Chan:
    def __init__(self):
        self.ready = False
        self.conn = Conn()
        self.conn.on_close(self._closed)

    def _closed(self):
        self.ready = False

    def wait(self):
        return self.ready
'''


def test_control_a_callback_registered_in_init_is_not_pre_start(tmp_path):
    # a RobustChannel.__close_callback: __init__ registers it (the facts' only "caller"), it runs later
    root = _write(tmp_path / "cb", {"cbpkg/__init__.py": "", "cbpkg/chan.py": CALLBACK_IN_INIT})
    sk = _gen(root, "cbpkg", ["cbpkg.chan.Chan._closed", "cbpkg.chan.Chan.wait"], module="ChanReady")
    assert "cbpkg.chan.Chan.ready" in sk.slice["declared"]


SMALL = '''import threading


class Box:
    def __init__(self):
        self._lock = threading.Lock()
        self.items = []
        self.size = 0

    def put(self, x):
        with self._lock:
            self.items.append(x)
            self.size += 1

    def take(self):
        with self._lock:
            self.size -= 1
            return self.items.pop()
'''


def test_control_a_small_relevant_slice_keeps_all_its_variables(tmp_path):
    root = _write(tmp_path / "s", {"spkg/__init__.py": "", "spkg/box.py": SMALL})
    fns = ["spkg.box.Box.put", "spkg.box.Box.take"]
    sk = _gen(root, "spkg", fns, state=["spkg.box.Box.items"], module="BoxItems")
    assert set(read_module(sk.text).variables) == {"items", "size", "Box_lock", "pc"}
    assert not sk.slice.get("ranked_out")


LOCAL_LOCK = '''import threading


class Tally:
    def __init__(self):
        self.count = 0

    def add(self, block):
        with block:
            self.count += 1

    def reset(self):
        self.count = 0
'''


def test_a_lock_held_in_a_local_is_not_a_variable(tmp_path):
    # 26 "no code symbol" lock variables survived 0 of 26 (skeleton analysis, B): named for the agent instead
    root = _write(tmp_path / "ll", {"lpkg/__init__.py": "", "lpkg/tally.py": LOCAL_LOCK})
    sk = _gen(root, "lpkg", ["lpkg.tally.Tally.add", "lpkg.tally.Tally.reset"], state=["lpkg.tally.Tally.count"],
              module="TallyCount")
    assert sk.slice["locks"] == {}
    assert set(read_module(sk.text).variables) == {"count", "pc"}
    lock = next(k for k in sk.slice["ranked_out"] if "block" in k)
    assert sk.slice["ranked_out"][lock].startswith("a lock held in a local") and lock in sk.slice["not_declared"]
    assert f"\\* not declared: {lock} (acquired by Tally.add; a lock held in a local" in sk.text


# ------------------------------------------------------------------------- item 2b: example placeholders

def test_an_example_or_main_function_gets_no_placeholder(tmp_path):
    root = _write(tmp_path / "e", {
        "spkg/__init__.py": "", "spkg/box.py": SMALL,
        "examples/__init__.py": "",
        "examples/client.py": "from spkg.box import Box\n\n\ndef main():\n    b = Box()\n    b.put(1)\n"})
    index = build_index(root)
    sk = generate(index, ("spkg",), functions=["spkg.box.Box.put", "spkg.box.Box.take", "examples.client.main"],
                  module="BoxEx", facts=concurrency_facts(index))
    defs = read_module(sk.text).definitions
    assert "Main" not in defs and "Put" in defs and "Take" in defs
    assert "\\* not modelled: examples.client.main (an example, demo, test or main entry point" in sk.text


def test_a_test_function_the_index_does_not_resolve_no_longer_refuses_the_skeleton(tmp_path):
    # slices that list t.unit.test_* functions, which the index leaves out, used to be refused
    root = _write(tmp_path / "t", {"spkg/__init__.py": "", "spkg/box.py": SMALL})
    index = build_index(root)
    sk = generate(index, ("spkg",), functions=["spkg.box.Box.put", "spkg.box.Box.take",
                                               "t.unit.test_box.BoxCase.test_put_take#12"],
                  module="BoxT", facts=concurrency_facts(index))
    assert {"Put", "Take"} <= set(read_module(sk.text).definitions)
    assert "\\* not modelled: t.unit.test_box.BoxCase.test_put_take (an example, demo, test or main" in sk.text


# ---------------------------------------------------------------------------- item 2c: never inline a hand-off

SERVER = '''import functools


class Journal:
    def __init__(self):
        self.records = []

    def append(self, rec, done):
        self.records.append(rec)
        done(None)


class Server:
    def __init__(self, loop):
        self.journal = Journal()
        self.loop = loop
        self._leases = {}
        self._waiters = []

    def grant(self, job):
        self._leases[job] = 1
        self.journal.append(job, functools.partial(self._written, job))

    def _written(self, job, failure):
        self._leases.pop(job, None)

    def release(self, job):
        self._leases.pop(job, None)
        self._tidy()

    def _tidy(self):
        self._leases.clear()

    def wait(self, t):
        self._waiters.append(t)

        def on_timeout():
            self._gc()
        self.loop.add_timeout(t, on_timeout)

    def _gc(self):
        self._waiters.clear()

    def notify(self):
        self._waiters.pop()
'''

SERVER_FNS = ["hpkg.server.Server.grant", "hpkg.server.Server._written", "hpkg.server.Server.release",
              "hpkg.server.Server._tidy", "hpkg.server.Server.wait", "hpkg.server.Server._gc",
              "hpkg.server.Server.notify"]


@pytest.fixture
def server(tmp_path) -> Path:
    return _write(tmp_path / "h", {"hpkg/__init__.py": "", "hpkg/server.py": SERVER})


def test_a_helper_passed_by_reference_is_never_inlined(server):
    sk = _gen(server, "hpkg", SERVER_FNS, module="Leases")
    assert "hpkg.server.Server._written" not in sk.slice["inlined"]
    assert "passes it by reference" in sk.slice["handed_off"]["hpkg.server.Server._written"]
    defs = read_module(sk.text).definitions
    assert defs["Written"].tags.code == ["hpkg.server.Server._written"]
    assert "hpkg.server.Server._written" not in defs["Grant"].tags.code
    assert "\\* not inlined: hpkg.server.Server._written (Server.grant passes it by reference" in sk.text


def test_a_helper_called_from_a_handed_off_closure_is_never_inlined(server):
    sk = _gen(server, "hpkg", SERVER_FNS, module="Leases")
    assert "hpkg.server.Server._gc" not in sk.slice["inlined"]
    assert sk.slice["handed_off"]["hpkg.server.Server._gc"].startswith("called from the closure on_timeout")
    assert "hpkg.server.Server._gc" not in read_module(sk.text).definitions["Wait"].tags.code


def test_control_a_plain_synchronous_helper_stays_inlined(server):
    sk = _gen(server, "hpkg", SERVER_FNS, module="Leases")
    assert sk.slice["inlined"]["hpkg.server.Server._tidy"] == ["hpkg.server.Server.release"]
    defs = read_module(sk.text).definitions
    assert defs["Release"].tags.code == ["hpkg.server.Server.release", "hpkg.server.Server._tidy"]
    assert "\\* inlined helper: hpkg.server.Server._tidy has no step of its own; modelled inside Server.release" \
        in sk.text


def test_an_inlined_helper_has_its_own_placeholder_marked_inlined_into_its_host(server):
    sk = _gen(server, "hpkg", SERVER_FNS, module="Leases")
    defs = read_module(sk.text).definitions
    assert defs["Tidy"].tags.code == ["hpkg.server.Server._tidy"] and defs["Tidy"].body.strip() == "FALSE"
    assert defs["Tidy"].tags.not_checked
    assert "\\* inlined into Release: called only from listed functions" in sk.text
