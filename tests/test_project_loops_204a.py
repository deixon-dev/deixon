"""Project event loops, phase 1: project event loops
seen across the whole package, untyped receivers resolved by interface, and one-loop ORDERING candidates for ranking.

The shapes are a messaging library's: the loop class (``Hub``) lives in one subpackage and the
code that hands it callbacks in another, through an untyped parameter (``register_with_event_loop(self, connection,
loop)``: the application passes the Hub). Before, no slot of the Hub was seen (``copy(self.on_tick)``, a tuple taken
out of ``readers[fd]``, a container returned by ``_pop_ready()``), ``loop.add_reader`` resolved to nothing, and every
access of the poller's ``_fd_to_chan`` was caller-vs-caller behind a sharing question, with the reader whose KeyError
is the bug (``on_readable``) not in the proposal. Now (``concurrency.py`` "Project event loops"; ``slices.py``
``readers``) the Hub is ``loop:pkg.loop.hub.Hub``, ``loop`` resolves to it ("structure+interface"), and the two
callbacks give a one-loop ordering candidate that lists the reader.

Part 4's rule is tested too: the overlay only adds ``project_loops`` and ``loop_candidates``; every fact a verdict
reads (contexts, candidates, questions, per-function detail) is what it was, a callback also run as a
``threading.Thread`` target keeps the thread rules, and no project-loop candidate is ever "unreachable". Fixtures are
written to ``tmp_path`` and read statically, never run."""

import textwrap
from dataclasses import asdict

import pytest

from deixon_engine.index import concurrency as conc
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

HUB = """\
    import threading
    from copy import copy


    class Hub:
        def __init__(self):
            self.readers = {}
            self.writers = {}
            self.on_tick = set()
            self._ready = set()
            self._ready_lock = threading.Lock()

        def call_soon(self, callback):
            with self._ready_lock:
                self._ready.add(callback)
            return callback

        def add(self, fd, callback, flags, args=()):
            dest = self.readers if flags & 1 else self.writers
            dest[fd] = callback, args

        def add_reader(self, fd, callback, *args):
            return self.add(fd, callback, 1, args)

        def remove(self, fd):
            self.readers.pop(fd, None)

        def _pop_ready(self):
            with self._ready_lock:
                ready = self._ready
                self._ready = set()
                return ready

        def create_loop(self, poll):
            readers, writers = self.readers, self.writers
            while 1:
                todo = self._pop_ready()
                for item in todo:
                    item()
                for tick_callback in copy(self.on_tick):
                    tick_callback()
                for fd in poll():
                    cb, cbargs = readers[fd]
                    cb(*cbargs)
                yield
"""

TRANSPORT = """\
    class Poller:
        def __init__(self):
            self._fd_to_chan = {}
            self._chans = []

        def _register(self, chan, fd):
            self._fd_to_chan[fd] = chan

        def on_poll_start(self):
            for chan in self._chans:
                self._register(chan, chan.fd)

        def on_readable(self, fd):
            chan = self._fd_to_chan[fd]
            chan.read()


    class Transport:
        def __init__(self):
            self.cycle = Poller()

        def register_with_event_loop(self, connection, loop):
            cycle = self.cycle
            cycle_poll_start = cycle.on_poll_start
            add_reader = loop.add_reader

            def on_poll_start():
                cycle_poll_start()
                for fd in (3, 4):
                    add_reader(fd, self.on_readable, fd)
            loop.on_tick.add(on_poll_start)

        def on_readable(self, fd):
            self.cycle.on_readable(fd)
"""

# the same callback also run as a ``threading.Thread`` target
THREADED = TRANSPORT + """\

    def debug_drain():
        import threading
        transport = Transport()
        threading.Thread(target=transport.on_readable, args=(3,)).start()
"""

# a second structural loop with the same interface: the receiver is ambiguous
HUB2 = HUB.replace("class Hub:", "class OtherHub:")

# a receiver that also uses a member no loop class has
ODD = TRANSPORT.replace("            loop.on_tick.add(on_poll_start)\n",
                        "            loop.on_tick.add(on_poll_start)\n            loop.frobnicate()\n")

# a class with the same method NAMES but no drain: names alone never make a loop
NAMES_ONLY = """\
    class Reactor:
        def __init__(self):
            self.handlers = {}
            self.on_tick = set()

        def add_reader(self, fd, callback, *args):
            self.handlers[fd] = callback
"""

LOOP = "loop:pkg.loop.hub.Hub"
REG = "pkg.transport.redis.Transport.register_with_event_loop"


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _facts(root, files):
    _write(root, {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/transport/__init__.py": "", **files})
    index = build_index(str(root))
    return index, concurrency_facts(index)


def _loop_cand(facts, suffix):
    return [c for c in facts.loop_candidates if c.state.endswith(suffix)]


def test_loop_in_one_subpackage_is_detected_and_an_untyped_parameter_resolves_to_it(tmp_path):
    """The Hub is in ``pkg.loop``, its user in ``pkg.transport``; the callables arrive through the
    untyped ``loop`` parameter."""
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": TRANSPORT})
    loop = facts.project_loops[LOOP]
    assert loop["class"] == "pkg.loop.hub.Hub"
    # the slots: a returned container, ``copy(self.on_tick)`` and a tuple unpacked from ``readers[fd]``
    assert set(loop["drains"]) >= {"pkg.loop.hub.Hub._ready", "pkg.loop.hub.Hub.on_tick", "pkg.loop.hub.Hub.readers"}
    rec = [r for r in loop["receivers"] if r["function"] == REG and r["parameter"] == "loop"]
    assert rec and rec[0]["confidence"] == "structure+interface"
    assert set(rec[0]["members"]) == {"add_reader", "on_tick"}
    assert rec[0]["handoff_uses"]
    # the hand-offs from the other subpackage: through the bound-method alias and the slot store on the receiver
    got = {(h["function"], tuple(h["targets"]), h["slot"]) for h in loop["handoffs"]}
    assert (f"{REG}.on_poll_start", ("pkg.transport.redis.Transport.on_readable",), "pkg.loop.hub.Hub.readers") in got
    assert (REG, (f"{REG}.on_poll_start",), "pkg.loop.hub.Hub.on_tick") in got
    assert all(h["confidence"] == "structure+interface" for h in loop["handoffs"] if h["function"].startswith(REG))


def test_two_callbacks_give_a_one_loop_ordering_candidate_with_the_reader(tmp_path):
    index, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": TRANSPORT})
    (c,) = _loop_cand(facts, "Poller._fd_to_chan")
    assert c.project_loop == LOOP and c.one_loop and c.confidence == "structure+interface"
    assert c.readers == ["pkg.transport.redis.Poller.on_readable"]
    assert c.writers == ["pkg.transport.redis.Poller._register"]
    assert set(c.callbacks) == {"pkg.transport.redis.Transport.on_readable", f"{REG}.on_poll_start"}
    assert c.gil == "no-window" and "unreachable" not in c.gil
    assert c.loop_question.startswith("Are `Hub`'s callbacks and ") and "`Hub.add_reader`" in c.loop_question
    # the thread-rule candidate of the same item is untouched: not one-loop, a caller signal as before
    old = [x for x in facts.candidates if x.state.endswith("Poller._fd_to_chan")]
    assert all(not x.one_loop and not isinstance(x, conc.LoopCandidate) for x in old)
    props = propose_slices(index, root=tmp_path, patterns=None, history_root=None, facts=facts)
    p = next(p for p in props if "pkg.transport.redis.Poller._fd_to_chan" in p.state)
    # merged loop+race: the loop pair-reader plus the thread candidate's recorded reader
    assert p.readers == {"pkg.transport.redis.Poller._fd_to_chan": ["pkg.transport.redis.Poller._register",
                                                                     "pkg.transport.redis.Poller.on_readable"]}
    assert "pkg.transport.redis.Poller.on_readable" in p.functions
    assert any(s.label.startswith(f"one event loop: project loop {LOOP} (structure+interface)") for s in p.signals)
    assert p.open_questions == [c.loop_question]
    # ``writers`` keeps its meaning: the facts' writers of the item
    assert p.writers["pkg.transport.redis.Poller._fd_to_chan"] == ["pkg.transport.redis.Poller._register"]


def test_cross_thread_entry_keeps_the_thread_rules(tmp_path):
    """``Hub.call_soon`` is public and takes ``_ready_lock``: other threads call it, so ``_ready`` gets no
    ordering candidate."""
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": TRANSPORT})
    cross = facts.project_loops[LOOP]["cross_thread"]
    assert {"function": "pkg.loop.hub.Hub.call_soon", "why": "public and takes a lock"} in cross
    assert not _loop_cand(facts, "Hub._ready")


def test_callback_also_run_as_a_thread_target_keeps_the_thread_rules(tmp_path):
    """``Transport.on_readable`` is handed to the loop AND started as a ``threading.Thread`` target, so the
    item it reads is reached from a thread: no one-loop ordering candidate, and the thread candidate stands."""
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": THREADED})
    assert not _loop_cand(facts, "Poller._fd_to_chan")
    (c,) = [x for x in facts.candidates if x.state.endswith("Poller._fd_to_chan")]
    assert c.kind == "cross-context" and not c.one_loop
    assert any(x.startswith("thread:") for x in c.contexts)
    assert "one event loop" not in c.gil_note        # the GIL rules judged it, as before


def test_two_fitting_loops_resolve_nothing(tmp_path):
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/loop/other.py": HUB2,
                                 "pkg/transport/redis.py": TRANSPORT})
    assert {LOOP, "loop:pkg.loop.other.OtherHub"} <= set(facts.project_loops)
    for k, v in facts.project_loops.items():
        if k.startswith("loop:"):
            assert not any(r["function"] == REG for r in v["receivers"])
            assert not any(h["function"].startswith(REG) for h in v["handoffs"])
    amb = [r for r in facts.project_loops["ambiguous_receivers"] if r["function"] == REG]
    assert amb and amb[0]["fits"] == ["pkg.loop.hub.Hub", "pkg.loop.other.OtherHub"]
    assert not _loop_cand(facts, "Poller._fd_to_chan")


def test_a_member_no_loop_has_resolves_nothing(tmp_path):
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": ODD})
    loop = facts.project_loops[LOOP]
    assert not any(r["function"] == REG for r in loop["receivers"])
    assert not any(h["function"].startswith(REG) for h in loop["handoffs"])
    assert not _loop_cand(facts, "Poller._fd_to_chan")


def test_method_names_without_a_drain_make_no_loop(tmp_path):
    _, facts = _facts(tmp_path, {"pkg/loop/hub.py": NAMES_ONLY, "pkg/transport/redis.py": TRANSPORT})
    assert not facts.project_loops and not facts.loop_candidates


@pytest.mark.parametrize("transport", [TRANSPORT, THREADED], ids=["loop-only", "also-a-thread-target"])
def test_the_overlay_changes_no_fact_a_verdict_reads(tmp_path, monkeypatch, transport):
    """With and without the project-loop overlay, contexts, candidates, questions and the per-function
    detail (confirm, repro and the census read these) are equal."""
    files = {"pkg/loop/hub.py": HUB, "pkg/transport/redis.py": transport}
    _, with_overlay = _facts(tmp_path / "a", files)
    monkeypatch.setattr(conc._Analysis, "_project_loops", lambda self, bundle: ({}, []))
    _, without = _facts(tmp_path / "b", files)
    assert with_overlay.project_loops and not without.project_loops and not without.loop_candidates
    for k in ("contexts", "candidates", "questions", "functions", "asyncio_only", "calls"):
        a, b = getattr(with_overlay, k), getattr(without, k)
        if k in ("contexts", "candidates", "questions"):
            a, b = [asdict(x) for x in a], [asdict(x) for x in b]
        assert str(a).replace(str(tmp_path / "a"), "R") == str(b).replace(str(tmp_path / "b"), "R"), k
    assert '"project_loops"' not in without.to_json() and '"project_loops"' in with_overlay.to_json()


# a protocol parser whose handlers set the next handler (a ``_recv_handler``): drained under a while loop,
# but nothing outside hands it work, so it is no project loop
STATE_MACHINE = """\
    class Parser:
        def __init__(self):
            self._buf = b""
            self._n = 0
            self._recv_handler = self._recv_version

        def data_received(self, data):
            self._buf += data
            while self._buf and self._recv_handler():
                pass

        def _recv_version(self):
            self._n += 1
            self._recv_handler = self._recv_header
            return True

        def _recv_header(self):
            self._n += 1
            self._finish()
            return False

        def _finish(self):
            self._recv_handler = self._recv_header
"""


def test_a_state_machine_handler_slot_is_no_project_loop(tmp_path):
    _, facts = _facts(tmp_path, {"pkg/loop/parser.py": STATE_MACHINE})
    assert not facts.project_loops and not facts.loop_candidates
