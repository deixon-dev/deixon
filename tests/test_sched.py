"""Deferred-callback schedulers (``sched:`` loop candidates).

A register method (storing its parameter into a slot) plus a dispatch method of
the same class calling the slot's contents -- with no driving ``while`` loop --
is a scheduler: the registered callables and the dispatch are runs, caller code
calling into it (or a registered callback's siblings) are steps, and conflicting
accesses give ``sched:<class>`` ordering candidates. Ranking only, like project event loops.

Fixtures are written to ``tmp_path`` and read statically, never run."""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _facts(root, files):
    return concurrency_facts(_write(root, files))


def _sched(facts):
    return [c for c in facts.loop_candidates if (c.project_loop or "").startswith("sched:")]


TWO_CB = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def poll(self):
                for cb in self.cbs:
                    cb()

            def reset(self):
                del self.cbs[:]
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, sched):
                sched.register(self.tick)
                sched.register(self.tock)

            def teardown(self, sched):
                sched.reset()
                self.n = 0

        def setup():
            s = Sched()
            b = Box()
            b.arm(s)
    """,
}


def test_two_callbacks_form_a_sched_candidate_with_steps(tmp_path):
    f = _facts(tmp_path, TWO_CB)
    assert "sched:pkg.sched.Sched" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.work.Box.n"]
    assert c.caller_only is False
    assert set(c.callbacks) >= {"pkg.work.Box.tick", "pkg.work.Box.tock"}
    assert c.caller_steps == ["pkg.work.Box.teardown"]
    assert c.confidence == "structure"
    assert "register" in f.project_loops["sched:pkg.sched.Sched"]["question"]


ONE_CB_SIBLING = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def poll(self):
                for cb in self.cbs:
                    cb()
    """,
    "pkg/dev.py": """\
        from pkg.sched import Sched

        class Dev:
            def __init__(self):
                self.buf = []

            def on_data(self):
                self.buf.append(1)

            def arm(self, sched):
                sched.register(self.on_data)

            def close(self):
                self.buf = []

        def setup():
            Dev().arm(Sched())
    """,
}


def test_one_site_sibling_teardown_forms_caller_only(tmp_path):
    f = _facts(tmp_path, ONE_CB_SIBLING)
    (c,) = [c for c in _sched(f) if c.state == "pkg.dev.Dev.buf"]
    assert c.project_loop == "sched:pkg.sched.Sched"
    assert c.caller_only is True
    assert c.caller_steps == ["pkg.dev.Dev.close"]
    assert c.callbacks == ["pkg.dev.Dev.on_data"]
    assert c.step_pairs, "the teardown-vs-callback pair is the evidence"


CTOR_ONLY = {
    "pkg/cfg.py": """\
        class Cfg:
            def __init__(self, cb):
                self.cb = cb

            def run(self):
                self.cb()
    """,
}


def test_constructor_only_slot_forms_nothing(tmp_path):
    f = _facts(tmp_path, CTOR_ONLY)
    assert _sched(f) == []
    assert [k for k in f.project_loops if k.startswith("sched:")] == []


OBSERVER = {
    "pkg/obs.py": """\
        class Obs:
            def __init__(self):
                self.lis = []

            def notify(self, cb):
                self.lis.append(cb)
                for h in self.lis:
                    h()
    """,
}


def test_dispatch_storing_its_own_slot_is_a_notify_not_a_scheduler(tmp_path):
    f = _facts(tmp_path, OBSERVER)
    assert _sched(f) == []


ELEM_SLOT = {
    "pkg/move.py": """\
        class Move:
            def __init__(self):
                self.tcs = []
    """,
    "pkg/sched.py": """\
        from pkg.move import Move

        class Lookahead:
            def __init__(self):
                self.cur = Move()

            def get_last(self):
                return self.cur

        class Sched:
            def __init__(self, look):
                self.look = look

            def register(self, cb):
                last = self.look.get_last()
                last.tcs.append(cb)

            def flush(self, moves):
                for m in moves:
                    for cb in m.tcs:
                        cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched, Lookahead

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, sched):
                sched.register(self.tick)
                sched.register(self.tock)

        def setup():
            Box().arm(Sched(Lookahead()))
    """,
}


def test_untyped_dispatch_receiver_links_by_attribute_name(tmp_path):
    f = _facts(tmp_path, ELEM_SLOT)
    assert "sched:pkg.sched.Sched" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.work.Box.n"]
    assert c.confidence == "structure+name"
    assert set(c.callbacks) >= {"pkg.work.Box.tick", "pkg.work.Box.tock"}


WRONG_CLASS = {
    "pkg/move.py": """\
        class Move:
            def __init__(self):
                self.tcs = []
    """,
    "pkg/other.py": """\
        class Other:
            def __init__(self):
                self.tcs = []
    """,
    "pkg/sched.py": """\
        from pkg.move import Move
        from pkg.other import Other

        class Sched:
            def __init__(self):
                self.move = Move()

            def register(self, cb):
                self.move.tcs.append(cb)

            def flush(self):
                o = Other()
                for cb in o.tcs:
                    cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def tick(self):
                pass

            def arm(self, sched):
                sched.register(self.tick)
                sched.register(self.tick)

        def setup():
            Box().arm(Sched())
    """,
}


def test_dispatch_over_a_typed_other_class_never_links(tmp_path):
    f = _facts(tmp_path, WRONG_CLASS)
    assert [k for k in f.project_loops if k.startswith("sched:")] == []
    assert _sched(f) == []


WEAK_DRAIN_PAIR = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []
                self.total = 0

            def register(self, cb):
                self.cbs.append(cb)

            def poll(self):
                seen = self.total
                for cb in self.cbs:
                    cb()
                return seen
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self, sched):
                self.sched = sched

            def tick(self):
                self.sched.total += 1

            def arm(self):
                self.sched.register(self.tick)

        def setup():
            Box(Sched()).arm()
    """,
}


LOOKUP_LOCAL = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def poll(self):
                for cb in self.cbs:
                    cb()
    """,
    "pkg/hub.py": """\
        class Hub:
            def __init__(self):
                self.objs = {}

            def lookup(self, name):
                return self.objs.get(name)
    """,
    "pkg/work.py": """\
        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, hub):
                s = hub.lookup("sched")
                s.register(self.tick)
                s.register(self.tock)
    """,
}


def test_register_calls_on_lookup_locals_resolve_by_interface(tmp_path):
    f = _facts(tmp_path, LOOKUP_LOCAL)
    (c,) = [c for c in _sched(f) if c.state == "pkg.work.Box.n"]
    assert c.project_loop == "sched:pkg.sched.Sched"
    assert c.confidence == "structure+interface"
    assert set(c.callbacks) >= {"pkg.work.Box.tick", "pkg.work.Box.tock"}


def test_one_site_drain_vs_callback_pair_forms_nothing(tmp_path):
    # The dispatch reads ``total`` and the one callback writes it, but a single
    # registration site forms caller-vs-callback candidates only: no steps here.
    f = _facts(tmp_path, WEAK_DRAIN_PAIR)
    assert "sched:pkg.sched.Sched" in f.project_loops      # the scheduler is listed ...
    assert _sched(f) == []                                  # ... but forms no candidate


# Five boundaries keep the overlay from re-modelling what the rules already cover. Each has a
# negative control here; the positive twins are TWO_CB/ONE_CB_SIBLING/ELEM_SLOT above.


WHILE_DRIVEN = {
    "pkg/sched.py": """\
        import collections


        class Sched:
            def __init__(self):
                self.cbs = collections.deque()
                self.running = True

            def register(self, cb):
                self.cbs.append(cb)

            def run(self):
                while self.running:
                    cb = self.cbs.popleft()
                    cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, sched):
                sched.register(self.tick)
                sched.register(self.tock)

        def setup():
            Box().arm(Sched())
    """,
}


def test_a_state_an_r48_candidate_covers_forms_no_sched_candidate(tmp_path):
    # project-loop candidates subsume the overlay per (state, class) at merge: the unit is still listed (WEAK_DRAIN_PAIR
    # precedent), but its candidate for the loop-covered state is dropped, so the evidence counts once.
    f = _facts(tmp_path, WHILE_DRIVEN)
    assert "loop:pkg.sched.Sched" in f.project_loops
    assert "sched:pkg.sched.Sched" in f.project_loops
    assert _sched(f) == []
    (c,) = [c for c in f.loop_candidates if c.state == "pkg.work.Box.n"]
    assert c.project_loop == "loop:pkg.sched.Sched"


THREAD_BODY = {
    "pkg/sched.py": """\
        import threading


        class Sched(threading.Thread):
            def __init__(self):
                super().__init__(daemon=True)
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def run(self):
                for cb in self.cbs:
                    cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def arm(self, sched):
                sched.register(self.tick)

        def setup():
            Box().arm(Sched())
    """,
}


def test_a_dispatch_on_a_thread_subclass_run_keeps_the_thread_rules(tmp_path):
    f = _facts(tmp_path, THREAD_BODY)
    assert [k for k in f.project_loops if k.startswith("sched:")] == []
    assert _sched(f) == []


ONE_TAKE = {
    "pkg/sched.py": """\
        import heapq


        class Sched:
            def __init__(self):
                self.h = []

            def register(self, prio, cb):
                heapq.heappush(self.h, (prio, cb))

            def fire_next(self):
                _, cb = heapq.heappop(self.h)
                cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def go(self, sched):
                sched.register(1, self.tick)
                sched.register(2, self.tock)
                sched.fire_next()

        def setup():
            Box().go(Sched())
    """,
}


def test_a_single_take_dispatch_outside_any_loop_is_no_scheduler(tmp_path):
    f = _facts(tmp_path, ONE_TAKE)
    assert [k for k in f.project_loops if k.startswith("sched:")] == []
    assert _sched(f) == []


CONSUMING = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def fire(self):
                for cb in self.cbs:
                    cb()
                del self.cbs
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def go(self, sched):
                sched.register(self.tick)
                sched.register(self.tock)
                sched.fire()

        def setup():
            Box().go(Sched())
    """,
}


def test_a_dispatch_that_deletes_its_slot_fires_once(tmp_path):
    f = _facts(tmp_path, CONSUMING)
    assert [k for k in f.project_loops if k.startswith("sched:")] == []
    assert _sched(f) == []


CTOR_WIRED = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []

            def register(self, cb):
                self.cbs.append(cb)

            def shutdown(self):
                for cb in self.cbs:
                    cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self, sched):
                self.n = 0
                sched.register(self.tick)

            def tick(self):
                self.n += 1

        def setup():
            Box(Sched())
    """,
}


def test_ctor_only_wiring_with_an_uncalled_dispatch_is_lifecycle(tmp_path):
    f = _facts(tmp_path, CTOR_WIRED)
    assert [k for k in f.project_loops if k.startswith("sched:")] == []
    assert _sched(f) == []


def test_a_called_dispatch_saves_ctor_only_wiring(tmp_path):
    # the twin: the same wiring, but something calls the dispatch, so the unit is operated.
    wired = dict(CTOR_WIRED)
    wired["pkg/work.py"] = CTOR_WIRED["pkg/work.py"].replace(
        "        def setup():\n            Box(Sched())\n",
        "        def setup():\n            s = Sched()\n            Box(s)\n            s.shutdown()\n")
    f = _facts(tmp_path, wired)
    assert "sched:pkg.sched.Sched" in f.project_loops


HANDOFF_ONLY = {
    "pkg/sched.py": """\
        class Sched:
            def __init__(self):
                self.cbs = []
                self.tags = []

            def register(self, cb):
                self.cbs.append(cb)

            def tag(self, t):
                self.tags.append(t)

            def poll(self):
                for cb in self.cbs:
                    cb()
    """,
    "pkg/work.py": """\
        from pkg.sched import Sched

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, sched):
                sched.register(self.tick)
                sched.register(self.tock)

            def feed(self, sched, t):
                sched.tag(t)

        def setup():
            Box().arm(Sched())
    """,
}


def test_a_caller_that_only_feeds_the_queue_is_no_sched_step(tmp_path):
    # the caller-step rule for schedulers: ``feed`` only calls a register of the class, so it is never a caller step;
    # the callback-vs-callback candidate stands on its own.
    f = _facts(tmp_path, HANDOFF_ONLY)
    assert "sched:pkg.sched.Sched" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.work.Box.n"]
    assert not c.caller_only
    assert "pkg.work.Box.feed" not in c.caller_steps
    assert not [c for c in _sched(f) if "pkg.work.Box.feed" in c.caller_steps]
