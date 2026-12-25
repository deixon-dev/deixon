"""Project-loop proposals in the top 10 were skipped as "ordering of whole callbacks on a single loop, with [a sharing
question] open". The proposal said only "the open question is their order", or nothing about the
loop when a thread signal of the same item scored higher, and the item's sharing question (the thread signals') read as
a condition on the ordering. Now a proposal with a one-loop project-loop signal says which callbacks touch the item,
what order would fail, that no second thread or sharing answer is needed, and the ``@loop`` tag; each of its sharing
questions says what it ``gates``; ``choose_slices`` notes a skip that rests on "ordering only" or that question; and
the skills say so. Text only: ranks, scores, ids, GIL labels and signals are what they were.

The fixture is the project-loop shape of ``tests/test_project_loops_204a.py``: a ``Hub`` loop in one subpackage,
callbacks handed to it through an untyped parameter from another. Written to ``tmp_path`` and read statically."""

import textwrap
from dataclasses import asdict
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey import slices as sl
from deixon_engine.survey.slices import choose_slices, propose_slices, write_proposals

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

POLLER = """\
    class Poller:
        def __init__(self):
            self._fd_to_chan = {}
            self._chans = []

        def _register(self, chan, fd):
            self._fd_to_chan[fd] = chan
"""

# the same Poller with thread-safety intent (a lock) and a switch point inside its check-then-act: its caller-vs-caller
# signal now outscores the loop's ordering signal, so no loop text would reach the ``why`` without this change
POLLER_THREADY = """\
    import threading


    class Poller:
        def __init__(self):
            self._fd_to_chan = {}
            self._chans = []
            self._lock = threading.Lock()

        def _register(self, chan, fd):
            if fd not in self._fd_to_chan:
                self._note(fd)
                self._fd_to_chan[fd] = chan

        def _note(self, fd):
            with self._lock:
                self._chans.append(fd)
"""

REST = """\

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

ITEM = "pkg.transport.redis.Poller._fd_to_chan"
TAG = "`\\* @loop pkg.loop.hub.Hub: <threads>`"


def _proposals(root: Path, poller: str = POLLER):
    files = {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/transport/__init__.py": "",
             "pkg/loop/hub.py": HUB, "pkg/transport/redis.py": poller + REST}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    index = build_index(str(root))
    facts = concurrency_facts(index)
    return propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)


def _of(props, item):
    return next(p for p in props if item in p.state)


def _loop_signal(p):
    return any(s.label.startswith("one event loop: project loop loop:") for s in p.signals)


def test_a_loop_proposal_names_its_callbacks_what_fails_and_the_tag(tmp_path):
    p = _of(_proposals(tmp_path), ITEM)
    assert _loop_signal(p) and p.sharing_questions
    q = p.sharing_questions[0]["id"]
    # which callbacks, which access each makes
    assert "callback `Transport.on_readable` (in `Poller.on_readable`) reads it" in p.why
    assert "callback `register_with_event_loop.on_poll_start` (in `Poller._register`) writes it" in p.why
    # what order would fail, on one thread, without the sharing answer
    assert "can run between two callbacks of one object" in p.why
    assert "a stale read, a lost update or a use after close" in p.why
    assert "needs no second thread" in p.why and f"does not depend on {q}" in p.why
    # how to model it
    assert TAG in p.why and "kind `ordering`" in p.why
    # no longer "the open question is their order", which agents read as "ordering only"
    assert "the open question is their order" not in p.why


def test_the_loop_text_is_there_when_a_thread_signal_tops_the_proposal(tmp_path):
    p = _of(_proposals(tmp_path, POLLER_THREADY), ITEM)
    top = max(p.signals, key=lambda s: s.contribution if s.kind == "race" else -1)
    assert top.label == "" and "caller-vs-caller" in top.source        # the thread signal leads
    assert p.why.startswith("`Poller._fd_to_chan` is written by 1 function and reached from several user threads")
    assert "Also one event loop: 2 callbacks of the project event loop `Hub` access `Poller._fd_to_chan`" in p.why
    assert TAG in p.why and "reads it" in p.why


def test_each_sharing_question_of_a_loop_proposal_says_what_it_gates(tmp_path):
    props = _proposals(tmp_path)
    p = _of(props, ITEM)
    for q in p.sharing_questions:
        assert q["gates"].startswith("the thread signals only")
        assert "the one-loop ordering of the callbacks of `Hub` does not depend on it" in q["gates"]
    # control: a proposal with no one-loop project-loop signal keeps its questions as they were
    other = _of(props, "pkg.loop.hub.Hub.readers")
    assert not _loop_signal(other) and other.sharing_questions
    assert all(set(q) == {"id", "question"} for q in other.sharing_questions)
    assert "@loop" not in other.why


def test_the_text_changes_nothing_a_rank_or_verdict_reads(tmp_path, monkeypatch):
    """The safety rule: with and without the loop text, every field but ``why`` and the questions'
    ``gates`` is equal (ids, ranks, scores, GIL labels, signals, readers, open questions)."""
    with_text = [asdict(p) for p in _proposals(tmp_path / "a", POLLER_THREADY)]
    monkeypatch.setattr(sl, "_loop_member", lambda members: None)
    without = [asdict(p) for p in _proposals(tmp_path / "b", POLLER_THREADY)]
    for d in with_text + without:
        d.pop("why")
        for q in d["sharing_questions"]:
            q.pop("gates", None)
    assert with_text == without


def test_a_registry_loop_is_named_by_what_it_runs():
    """A registry loop's id is the class of the objects it drains, which agents read as a misnamed
    loop ("`_CallLater` is a timer object"); the proposal names it as the loop that runs those objects."""
    class F:
        project_loops = {"loop:pkg.ioloop.Timer": {"registry": {"drains": ["pkg.ioloop.Scheduler.poll"]}},
                         "loop:pkg.hub.Hub": {"drains": {"pkg.hub.Hub._ready": ["pkg.hub.Hub.run"]}}}
    assert sl._loop_desc(F, "loop:pkg.ioloop.Timer") == ("the project event loop that runs registered `Timer` objects "
                                                         "(drained in `Scheduler.poll`)")
    assert sl._loop_desc(F, "loop:pkg.hub.Hub") == "the project event loop `Hub`"


def _choose_setup(root):
    props = _proposals(root, POLLER_THREADY)
    write_proposals(root, props)
    loop_p, other = _of(props, ITEM), _of(props, "pkg.loop.hub.Hub.readers")
    assert loop_p.rank < other.rank
    screen = [{"id": p.id, "verdict": "survivor", "reason": "read it"} for p in props]
    return loop_p, other, screen


def test_choose_slices_notes_a_loop_skip_that_rests_on_ordering_only_or_its_sharing_question(tmp_path):
    loop_p, other, screen = _choose_setup(tmp_path)
    q = loop_p.sharing_questions[0]["id"]
    tail = [{"id": s["id"], "reason": "x"} for s in screen   # the eligible tail
            if s["id"] not in (loop_p.id, other.id)]
    for reason in (f"a race only if one Poller is shared across threads ({q} open)",
                   "ordering of whole callbacks on one loop only; synchronous code, no suspension"):
        res = choose_slices(tmp_path, [other.id], [{"id": loop_p.id, "reason": reason}, *tail], screened=screen)
        assert len(res["notes"]) == 1, reason
        note = res["notes"][0]
        assert note.startswith(f"{loop_p.id} (rank {loop_p.rank}) has a one-loop ordering signal on pkg.loop.hub.Hub")
        assert "`\\* @loop pkg.loop.hub.Hub: <threads>`" in note and "not examined" in note
        assert res["record"]["loop_skip_notes"] == res["notes"]
    assert f"{q} is about two user threads" in choose_slices(
        tmp_path, [other.id], [{"id": loop_p.id, "reason": f"{q} open"}, *tail],
        screened=screen)["notes"][0]


def test_choose_slices_notes_nothing_for_other_reasons_or_other_proposals(tmp_path):
    loop_p, other, screen = _choose_setup(tmp_path)
    tail = [{"id": s["id"], "reason": "x"} for s in screen   # the eligible tail
            if s["id"] not in (loop_p.id, other.id)]
    # a reason of its own: accepted, no note, and the record keeps its old shape
    res = choose_slices(tmp_path, [other.id], [{"id": loop_p.id, "reason": "same callbacks as an own slice"},
                                               *tail], screened=screen)
    assert "notes" not in res and "loop_skip_notes" not in res["record"]
    # a proposal with no loop signal, skipped on its own sharing question: no note
    oq = other.sharing_questions[0]["id"]
    res = choose_slices(tmp_path, [loop_p.id], [{"id": other.id, "reason": f"ordering only, {oq} open"},
                                                *tail], screened=screen)
    assert "notes" not in res


SKILLS = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"


def _flat(name: str) -> str:
    return " ".join((SKILLS / name).read_text().split())


def test_model_slice_says_loop_orderings_are_bugs_and_how_to_tag_them():
    t = _flat("model-slice-python.md")      # the project-loop section moved to the Python card
    assert "These are real bugs, not a weaker kind of race." in t
    assert "A timer callback can fire between two callbacks of one connection" in t
    assert ('"Ordering only" or "synchronous callbacks, no suspension" is therefore never a reason to skip such a '
            "proposal") in t
    assert "\\* @loop pkg.ioloop.Loop: {Cmd, Use, Timer}" in t                # the worked sketch
    assert 'Neither is "ordering only" on a project-loop proposal' in _flat("model-slice.md")  # section 0 stays


def test_model_slice_teaches_threading_discipline_for_own_slices():
    t = _flat("model-slice.md")                                    # I2H: prompt+gate ships as the filing discipline
    assert "First prove the claim has two threads" in t
    assert "name both threads with file:line" in t
    assert "Quote both caller chains in the reason" in t


def test_first_look_says_ordering_only_and_the_sharing_question_are_no_reasons_to_skip():
    t = _flat("first-look.md")
    assert ('"ordering only", "synchronous callbacks with no suspension" and the item\'s sharing question are NOT '
            "reasons to skip it") in t
    assert "It is a reason only for the thread signals" in t
    assert "\\* @loop pkg.ioloop.Loop: {Cmd, Timer, Use}" in t
    for name in ("model-slice.md", "first-look.md"):                          # still no codebase of the runs named
        assert "pyftpdlib" not in _flat(name) and "urwid" not in _flat(name)
