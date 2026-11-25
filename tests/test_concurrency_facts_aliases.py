"""Static concurrency facts (src/deixon_engine/index/concurrency.py): one object under two names (must- and
may-aliases through constructors, call sites, forwarded parameters, property getters and class objects), queue and
deque operations as writes, and ctypes foreign functions as external call targets.

Every fixture is a small synthetic package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import _Analysis, concurrency_facts
from deixon_engine.index.python import build_index

# A dispatcher creates a queue; emitters built by it (directly, through a class object and through a subclass
# that forwards its parameter to super().__init__) store it under another name; the dispatcher's thread takes from
# it through a parameter.
SHARED = '''
import collections
import queue
import threading


class Bus(queue.Queue):
    pass


class Emitter(threading.Thread):
    def __init__(self, out, *, tag=0):
        super().__init__()
        self._out = out
        self._tag = tag

    def run(self):
        self._out.put(1)                                  # EMIT-PUT

    def size(self):
        return self._out.qsize()                          # EMIT-QSIZE

    def detach(self):
        self._out = None                                  # REBIND


class LoudEmitter(Emitter):
    def __init__(self, out, *, tag=0):
        super().__init__(out, tag=tag)


class Dispatcher(threading.Thread):
    def __init__(self, emitter_class: type[Emitter], tag: int = 0):
        super().__init__()
        self._q = Bus()
        self._tag = tag
        self._emitter_class = emitter_class
        self._lock = threading.Lock()
        self._seen = []

    @property
    def q(self):
        return self._q

    def add(self):
        e = self._emitter_class(self.q, tag=self._tag)    # CLASS-OBJECT
        e.start()
        return Emitter(out=self._q)                       # KEYWORD

    def run(self):
        while True:
            self.drain(self.q)

    def drain(self, q):
        item = q.get(block=True)                          # DRAIN-GET
        q.task_done()                                     # DRAIN-DONE
        return item


def make():
    return Dispatcher(LoudEmitter)
'''

# Not a must-alias: two call sites pass different queues; an attribute whose source is re-bound outside __init__.
MAYBE = '''
import queue
import threading


class Sink:
    def __init__(self, q):
        self._q = q

    def push(self):
        self._q.put(0)


class Two:
    def __init__(self):
        self._a = queue.Queue()
        self._b = queue.Queue()
        self._c = queue.Queue()

    def build(self):
        Sink(self._a)
        Sink(self._b)

    def reset(self):
        self._c = queue.Queue()                           # RESET

    def build_c(self):
        return Keeper(self._c)

    def stop(self):
        self._a.put(None)


class Keeper:
    def __init__(self, q):
        self._q = q

    def push(self):
        self._q.put(1)


class Conf:
    def __init__(self, timeout: float):
        self._timeout = timeout

    def child(self):
        return Child(self._timeout)


class Child:
    def __init__(self, timeout):
        self._timeout = timeout
'''

# A lock and a list passed to a worker: one lock, so the guarded appends do not race.
LOCKED = '''
import collections
import threading


class Owner:
    def __init__(self):
        self._lock = threading.Lock()
        self._items = []
        self._d = collections.deque()
        self._w = Worker(self._lock, self._items, self._d)

    def add(self, x):
        with self._lock:
            self._items.append(x)                         # OWNER-APPEND

    def push(self, x):
        self._d.append(x)                                 # OWNER-DEQUE

    def start(self):
        threading.Thread(target=self._w.run).start()


class Worker:
    def __init__(self, lock, items, d):
        self._lock = lock
        self._items = items
        self._d = d

    def run(self):
        with self._lock:
            self._items.append(0)                         # WORKER-APPEND
        self.take(self._d)

    def take(self, d):
        return d.popleft()                                # WORKER-POPLEFT
'''


def line_of(text: str, tag: str) -> int:
    return next(i for i, l in enumerate(textwrap.dedent(text).splitlines(), 1) if tag in l)


@pytest.fixture(scope="module")
def facts(tmp_path_factory):
    root = tmp_path_factory.mktemp("conc_alias")
    pkg = root / "al"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    for name, src in (("shared", SHARED), ("maybe", MAYBE), ("locked", LOCKED)):
        (pkg / f"{name}.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(root))


def accs(facts, func, line):
    return [a for a in facts.functions[func]["accesses"] if a["line"] == line]


def cand(facts, state):
    return next((c for c in facts.candidates if c.state == state), None)


Q = "al.shared.Dispatcher._q"


# ----------------------------------------------------------------------------- must-aliases

def test_an_attribute_stored_from_a_constructor_parameter_is_the_creators_item(facts):
    assert facts.canonical("al.shared.Emitter._out") == Q
    assert facts.canonical(Q) == Q
    names = facts.aliases(Q)
    assert "al.shared.Emitter._out" in names
    # through a property getter, a keyword argument, a class object (type[Emitter]) and super().__init__
    assert {"al.shared.Emitter.__init__.out", "al.shared.LoudEmitter.__init__.out",
            "al.shared.Dispatcher.drain.q"} <= set(names)
    assert set(facts.aliases("al.shared.Emitter._out")) == ({Q} | set(names)) - {"al.shared.Emitter._out"}
    assert facts.state_aliases[Q]["evidence"]


def test_accesses_through_any_alias_are_attributed_to_the_one_item(facts):
    put = accs(facts, "al.shared.Emitter.run", line_of(SHARED, "EMIT-PUT"))
    assert {(a["state"], a["rw"], a.get("name")) for a in put if a["via"] == "put"} == \
        {(Q, "write", "al.shared.Emitter._out")}
    get = accs(facts, "al.shared.Dispatcher.drain", line_of(SHARED, "DRAIN-GET"))
    assert [(a["state"], a["rw"], a["via"], a["name"]) for a in get] == \
        [(Q, "write", "get", "al.shared.Dispatcher.drain.q")]
    fns = {a.function for a in facts.accesses("al.shared.Emitter._out")}
    assert {"al.shared.Emitter.run", "al.shared.Dispatcher.drain"} <= fns
    assert facts.accesses("al.shared.Emitter._out") == facts.accesses(Q)


def test_rebinding_an_alias_name_is_not_a_write_of_the_object(facts):
    rb = accs(facts, "al.shared.Emitter.detach", line_of(SHARED, "REBIND"))
    assert [(a["state"], a["rw"]) for a in rb] == [("al.shared.Emitter._out", "write")]


def test_a_class_object_called_is_a_constructor_of_each_class_it_may_be(facts):
    calls = [c for c in facts.functions["al.shared.Dispatcher.add"]["calls"]
             if c["line"] == line_of(SHARED, "CLASS-OBJECT") and c["text"] == "self._emitter_class"]
    assert len(calls) == 1 and calls[0]["status"] == "proj"
    assert {"al.shared.Emitter.__init__", "al.shared.LoudEmitter.__init__"} <= set(calls[0]["targets"])


def test_the_candidate_carries_its_aliases(facts):
    # the queue item Q has no candidate (below), so the deque item carries the check
    c = cand(facts, "al.locked.Owner._d")
    assert c is not None and {"al.locked.Worker._d", "al.locked.Worker.take.d"} <= set(c.aliases)


# ----------------------------------------------------------------------------- queue operations

def test_queue_put_get_and_task_done_are_internally_locked_writes_and_qsize_a_read(facts):
    get = accs(facts, "al.shared.Dispatcher.drain", line_of(SHARED, "DRAIN-GET"))
    done = accs(facts, "al.shared.Dispatcher.drain", line_of(SHARED, "DRAIN-DONE"))
    size = accs(facts, "al.shared.Emitter.size", line_of(SHARED, "EMIT-QSIZE"))
    assert [(a["rw"], a["via"]) for a in get] == [("write", "get")]
    assert [(a["rw"], a["via"]) for a in done] == [("write", "task_done")]
    assert ("read", "qsize") in {(a["rw"], a["via"]) for a in size}
    # the put and the get (both internally locked) never pair with each other, and neither pairs with a
    # plain load of the attribute holding the queue: with no rebind of Q, it has no candidate at all
    assert cand(facts, Q) is None


def test_a_queue_get_through_an_aliased_parameter_blocks_on_a_project_queue_subclass(facts):
    b = facts.blocking_calls("al.shared.Dispatcher.drain", transitive=False)
    assert [(x["op"], x["on"]) for x in b] == [("queue-get", "Queue")]


def test_deque_operations_are_unlocked_writes_and_follow_an_aliased_parameter(facts):
    own = accs(facts, "al.locked.Owner.push", line_of(LOCKED, "OWNER-DEQUE"))
    pop = accs(facts, "al.locked.Worker.take", line_of(LOCKED, "WORKER-POPLEFT"))
    assert [(a["state"], a["rw"], a["via"]) for a in own if a["rw"] == "write"] == \
        [("al.locked.Owner._d", "write", "append")]
    assert [(a["state"], a["rw"], a["via"], a["name"]) for a in pop] == \
        [("al.locked.Owner._d", "write", "popleft", "al.locked.Worker.take.d")]
    c = cand(facts, "al.locked.Owner._d")
    assert c is not None and c.kind == "cross-context"           # a deque is not internally locked


def test_an_aliased_lock_is_one_lock_so_guarded_writes_through_two_names_do_not_race(facts):
    assert facts.canonical("al.locked.Worker._lock") == "al.locked.Owner._lock"
    assert facts.canonical("al.locked.Worker._items") == "al.locked.Owner._items"
    w = accs(facts, "al.locked.Worker.run", line_of(LOCKED, "WORKER-APPEND"))
    assert any(a["state"] == "al.locked.Owner._items" and a["locks"] == ["al.locked.Owner._lock"] for a in w)
    c = cand(facts, "al.locked.Owner._items")
    guarded = {line_of(LOCKED, "OWNER-APPEND"), line_of(LOCKED, "WORKER-APPEND")}
    assert c is None or not any({p[0].line, p[1].line} == guarded for p in c.pairs)
    assert c is None or all(p[0].function == "al.locked.Owner.__init__" for p in c.pairs)   # only the unguarded read


# ----------------------------------------------------------------------------- not merged

def test_two_call_sites_passing_different_objects_make_a_may_alias_not_a_merge(facts):
    assert facts.canonical("al.maybe.Sink._q") == "al.maybe.Sink._q"
    assert facts.aliases("al.maybe.Sink._q") == []
    assert facts.may_alias("al.maybe.Sink._q") == ["al.maybe.Two._a", "al.maybe.Two._b"]
    assert facts.may_alias("al.maybe.Sink.__init__.q") == ["al.maybe.Two._a", "al.maybe.Two._b"]
    push = [a for a in facts.functions["al.maybe.Sink.push"]["accesses"] if a["rw"] == "write"]
    assert {a["state"] for a in push} == {"al.maybe.Sink._q"}


def test_a_source_rebound_after_construction_is_only_a_may_alias(facts):
    assert facts.canonical("al.maybe.Keeper._q") == "al.maybe.Keeper._q"
    assert facts.may_alias("al.maybe.Keeper._q") == ["al.maybe.Two._c"]


def test_immutable_values_are_never_aliases(facts):
    assert facts.canonical("al.maybe.Child._timeout") == "al.maybe.Child._timeout"
    assert facts.may_alias("al.maybe.Child._timeout") == []
    assert "al.maybe.Conf._timeout" not in facts.state_aliases


# ----------------------------------------------------------------------------- ctypes foreign functions

CTYPES = '''
import ctypes
import sys
from ctypes import c_int

libc = ctypes.CDLL(None)
pylib = ctypes.PyDLL(None)

if sys.platform.startswith("linux"):
    rm_watch = ctypes.CFUNCTYPE(c_int, c_int, c_int, use_errno=True)(("inotify_rm_watch", libc))
    proto = ctypes.CFUNCTYPE(c_int)
    init = proto(("inotify_init", libc))
else:
    rm_watch = None

close_fd = libc.close
held = pylib.held_gil


class Watch:
    def __init__(self):
        self.fd = init()                                  # CALL-INIT

    def remove(self, wd):
        rm_watch(self.fd, wd)                             # CALL-RM
        libc.inotify_add_watch(self.fd, b"/", 0)          # CALL-DIRECT
        close_fd(self.fd)                                 # CALL-CLOSE
'''

USER = '''
from . import cfun


def remove(wd):
    cfun.rm_watch(3, wd)                                  # CALL-VIA-MODULE
'''


@pytest.fixture(scope="module")
def cfacts(tmp_path_factory):
    root = tmp_path_factory.mktemp("conc_ctypes")
    pkg = root / "cf"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "cfun.py").write_text(textwrap.dedent(CTYPES))
    (pkg / "user.py").write_text(textwrap.dedent(USER))
    return concurrency_facts(build_index(root))


def calls_at(facts, func, src, tag):
    return [(c["text"], c["status"]) for c in facts.functions[func]["calls"] if c["line"] == line_of(src, tag)]


def test_ctypes_globals_are_external_call_targets(cfacts):
    t = cfacts.ctypes_targets
    assert set(t) >= {"cf.cfun.rm_watch", "cf.cfun.init", "cf.cfun.close_fd", "cf.cfun.held",
                      "cf.cfun.libc.inotify_add_watch"}
    assert t["cf.cfun.rm_watch"]["kind"] == "ctypes" and t["cf.cfun.rm_watch"]["foreign"] == "inotify_rm_watch"
    assert t["cf.cfun.rm_watch"]["lib"] == "cf.cfun.libc" and t["cf.cfun.rm_watch"]["how"] == "prototype"
    assert t["cf.cfun.init"]["how"] == "prototype" and t["cf.cfun.close_fd"]["how"] == "attribute"
    assert t["cf.cfun.libc.inotify_add_watch"]["how"] == "direct" and t["cf.cfun.libc.inotify_add_watch"]["global"] is None
    assert t["cf.cfun.held"]["releases_gil"] is False and t["cf.cfun.close_fd"]["releases_gil"] is True
    assert "cf.cfun.proto" not in t and "cf.cfun.libc" not in t


def test_calls_of_ctypes_targets_resolve_to_them(cfacts):
    assert calls_at(cfacts, "cf.cfun.Watch.remove", CTYPES, "CALL-RM") == [("cf.cfun.rm_watch", "ext")]
    assert calls_at(cfacts, "cf.cfun.Watch.remove", CTYPES, "CALL-DIRECT") == \
        [("cf.cfun.libc.inotify_add_watch", "ext")]
    assert calls_at(cfacts, "cf.cfun.Watch.remove", CTYPES, "CALL-CLOSE") == [("cf.cfun.close_fd", "ext")]
    assert calls_at(cfacts, "cf.cfun.Watch.__init__", CTYPES, "CALL-INIT") == [("cf.cfun.init", "ext")]
    assert calls_at(cfacts, "cf.user.remove", USER, "CALL-VIA-MODULE") == [("cf.cfun.rm_watch", "ext")]
    assert not any("rm_watch" in k or "init" == k for k, _ in cfacts.calls["top_unresolved"])


DYNAMIC = {
    "dyn/__init__.py": "",
    "dyn/base.py": '''\
        class Meta(type):
            pass

        class Base:
            def ping(self):
                return 1

        Component = Meta("Component", (Base,), {})

        def factory(name, bases, ns):
            return None

        Fake = factory("Fake", (Base,), {})
    ''',
    "dyn/use.py": '''\
        from dyn.base import Component, Fake

        class Client(Component):
            pass

        class Other(Fake):
            pass
    ''',
}


def test_metaclass_created_bases_splice_into_mro(tmp_path):
    for rel, text in DYNAMIC.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    an = _Analysis(build_index(str(tmp_path)))
    an.run(None)
    # Component = Meta("Component", (Base,), {}): Client gains Base in its mro
    assert an.e.mro("dyn.use.Client") == ["dyn.use.Client", "dyn.base.Base"]
    assert "dyn.use.Client" in an.e.subclasses("dyn.base.Base")
    assert an.e.lookup("dyn.use.Client", "ping") == "dyn.base.Base.ping"
    # a same-shaped factory call that is not a type creates nothing
    assert an.e.mro("dyn.use.Other") == ["dyn.use.Other"]
