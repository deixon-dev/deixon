"""Scheduler dispatch through a helper, decorator-discovered callbacks.

An event framework's fix (a client's ``addReader`` moved from the ``registered``
handler to ``ready()``) needs two bridges the basic scheduler overlay lacks. The
dispatch reads its slots through a helper (``Manager.__handleEvent`` iterates
``self._getHandlers(...)``), and the registered callbacks are decorator-marked
methods (``@handler``) collected by introspection (``getmembers``), never
passed at a resolvable call site.

A same-class helper that reads a registered slot (and never writes it) whose
result a dispatch iterates and calls is a dispatch of that slot. A register
call whose argument flows from ``inspect.getmembers`` registers the
decorator-marked methods of the call site's class hierarchy: marked means the
decorator assigns attributes on the function it decorates and returns that
same function (a ``functools``-style wrapper returning a new function marks
nothing). One marked method stays weak (teardown-only), like one site.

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


HUB = '''\
    class Hub:
        def __init__(self):
            self._handlers = []
            self._cache = {}

        def add(self, handler, channel):
            self._handlers.append(handler)

        def handlers_for(self, channel):
            if channel in self._cache:
                return self._cache[channel]
            out = [h for h in self._handlers if h.channel == channel]
            self._cache[channel] = out
            return out

        def emit(self, channel):
            for h in self.handlers_for(channel):
                h()
'''

MARKS = '''\
    def handler(channel):
        def wrap(f):
            f.handler = True
            f.channel = channel
            return f
        return wrap

    def cache(f):
        seen = {}

        def wrap(*a):
            if a not in seen:
                seen[a] = f(*a)
            return seen[a]
        return wrap
'''

EVENTS = {
    "pkg/hub.py": HUB,
    "pkg/marks.py": MARKS,
    "pkg/comp.py": '''\
        import inspect
        from pkg.marks import handler

        class Comp:
            def __init__(self):
                self.n = 0

            @handler("tick")
            def on_tick(self):
                self.n += 1

            @handler("tick")
            def on_tock(self):
                self.n += 2

            def wire(self, hub):
                for _name, m in inspect.getmembers(self):
                    if getattr(m, "handler", False):
                        hub.add(m, getattr(m, "channel", "tick"))

            def wire2(self, hub):
                found = [v for k, v in inspect.getmembers(self) if getattr(v, "handler", False)]
                for m in found:
                    hub.add(m, "tick")

            def reset(self):
                self.n = 0

        def setup():
            from pkg.hub import Hub
            h = Hub()
            c = Comp()
            c.wire(h)
            c.reset()
    ''',
}


def test_helper_dispatch_and_decorator_callbacks_form_sched_candidate(tmp_path):
    f = _facts(tmp_path, EVENTS)
    assert "sched:pkg.hub.Hub" in f.project_loops
    loop = f.project_loops["sched:pkg.hub.Hub"]
    assert loop["drains"] == {"pkg.hub.Hub._handlers": ["pkg.hub.Hub.emit"]}
    assert sorted(loop["callbacks"]) == ["pkg.comp.Comp.on_tick", "pkg.comp.Comp.on_tock"]
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.Comp.n"]
    assert c.caller_only is False
    assert set(c.callbacks) >= {"pkg.comp.Comp.on_tick", "pkg.comp.Comp.on_tock"}
    assert c.caller_steps == ["pkg.comp.Comp.reset"]
    assert c.confidence == "structure+decorator"
    assert "add" in f.project_loops["sched:pkg.hub.Hub"]["question"]


EVENTS_NEG = {
    "pkg/hub.py": '''\
        class HubWrite:
            def __init__(self):
                self._handlers = []

            def add(self, handler):
                self._handlers.append(handler)

            def handlers(self):
                out = self._handlers
                self._handlers = []
                return out

            def emit(self):
                for h in self.handlers():
                    h()

        class HubNoCall:
            def __init__(self):
                self._handlers = []

            def add(self, handler):
                self._handlers.append(handler)

            def handlers(self):
                return list(self._handlers)

            def emit(self):
                for h in self.handlers():
                    print(h)

        class HubUnreg:
            def __init__(self):
                self._handlers = []
                self._names = []

            def add(self, handler):
                self._handlers.append(handler)

            def names(self):
                return list(self._names)

            def emit(self):
                for h in self.names():
                    h()

        class HubOneShot:
            def __init__(self):
                self._handlers = []

            def add(self, handler):
                self._handlers.append(handler)

            def handlers(self):
                return list(self._handlers)

            def runone(self):
                h = self.handlers()[0]
                h()

        class HubDirect:
            def __init__(self):
                self._cbs = []

            def register(self, cb):
                self._cbs.append(cb)

            def poll(self):
                for cb in self._cbs:
                    cb()
    ''',
    "pkg/work.py": '''\
        from pkg.hub import HubDirect

        class Box:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def arm(self, hub):
                hub.register(self.tick)
                hub.register(self.tock)

        def setup():
            h = HubDirect()
            b = Box()
            b.arm(h)
    ''',
}


def test_helper_boundaries_stay_silent(tmp_path):
    f = _facts(tmp_path, EVENTS_NEG)
    # the control proves registers and direct dispatches work in this tree
    assert "sched:pkg.hub.HubDirect" in f.project_loops
    assert [c for c in _sched(f) if c.state == "pkg.work.Box.n"]
    # a helper that writes the slot, an iterated-but-never-called helper, a
    # helper reading an unregistered slot, and a one-shot take: no scheduler
    assert "sched:pkg.hub.HubWrite" not in f.project_loops
    assert "sched:pkg.hub.HubNoCall" not in f.project_loops
    assert "sched:pkg.hub.HubUnreg" not in f.project_loops
    assert "sched:pkg.hub.HubOneShot" not in f.project_loops


EVENTS_MARK = {
    "pkg/hub.py": '''\
        class Hub:
            def __init__(self):
                self._cbs = []

            def register(self, cb):
                self._cbs.append(cb)

            def poll(self):
                for cb in self._cbs:
                    cb()
    ''',
    "pkg/marks.py": MARKS,
    "pkg/comp.py": '''\
        import inspect
        from pkg.marks import cache

        class Comp:
            def __init__(self):
                self.n = 0

            @cache
            def tick(self):
                self.n += 1
                return self.n

            def wire(self, hub):
                for _name, m in inspect.getmembers(self):
                    hub.register(m)

        def setup():
            from pkg.hub import Hub
            h = Hub()
            c = Comp()
            c.wire(h)
    ''',
}


def test_a_wrapper_returning_a_new_function_marks_nothing(tmp_path):
    f = _facts(tmp_path, EVENTS_MARK)
    # @cache returns a new wrapper: nothing is marked, no callback is stored,
    # and the dispatch nobody calls stays lifecycle wiring, not a scheduler
    assert "sched:pkg.hub.Hub" not in f.project_loops
    assert not _sched(f)


EVENTS_SCOPE = {
    "pkg/hub.py": textwrap.dedent(HUB) + textwrap.dedent('''\

        class HubPlain:
            def __init__(self):
                self._cbs = []

            def register(self, cb):
                self._cbs.append(cb)

            def poll(self):
                for cb in self._cbs:
                    cb()

        class HubHelp:
            def __init__(self):
                self._cbs = []
                self._cache = {}

            def register(self, cb):
                self._cbs.append(cb)

            def cbs_for(self):
                if "all" in self._cache:
                    return self._cache["all"]
                out = list(self._cbs)
                self._cache["all"] = out
                return out

            def poll(self):
                for cb in self.cbs_for():
                    cb()
    '''),
    "pkg/marks.py": MARKS,
    "pkg/comp.py": '''\
        import inspect
        from pkg.marks import handler

        class CompPlain:
            def __init__(self):
                self.n = 0

            @handler("tick")
            def on_tick(self):
                self.n += 1

            @handler("tick")
            def on_tock(self):
                self.n += 2

            @handler("tick")
            def on_idle(self):
                self.n += 3

            def wire(self, hub):
                hub.register(self.on_tick)
                hub.register(self.on_tock)

        class CompHelp:
            def __init__(self):
                self.n = 0

            def tick(self):
                self.n += 1

            def tock(self):
                self.n += 2

            def wire(self, hub):
                hub.register(self.tick)
                hub.register(self.tock)

        class Other:
            @handler("tick")
            def o_meth(self):
                return 1

        def setup():
            from pkg.hub import HubPlain, HubHelp
            a = CompPlain()
            a.wire(HubPlain())
            b = CompHelp()
            b.wire(HubHelp())
    ''',
    "pkg/site.py": '''\
        import inspect
        from pkg.marks import handler

        class CompSite:
            def __init__(self):
                self.n = 0

            @handler("tick")
            def s_tick(self):
                self.n += 1

            def wire(self, hub):
                for _name, m in inspect.getmembers(self):
                    if getattr(m, "handler", False):
                        hub.add(m, "tick")

        def setup_site():
            from pkg.hub import Hub
            c = CompSite()
            c.wire(Hub())
    ''',
}


def test_resolved_sites_add_no_decorator_callbacks(tmp_path):
    f = _facts(tmp_path, EVENTS_SCOPE)
    loop = f.project_loops["sched:pkg.hub.HubPlain"]
    # on_idle is marked but never passed: only the resolved refs register
    assert sorted(loop["callbacks"]) == ["pkg.comp.CompPlain.on_tick", "pkg.comp.CompPlain.on_tock"]
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.CompPlain.n"]
    assert c.confidence == "structure"


def test_helper_dispatch_with_resolved_callbacks(tmp_path):
    f = _facts(tmp_path, EVENTS_SCOPE)
    assert "sched:pkg.hub.HubHelp" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.CompHelp.n"]
    assert c.confidence == "structure+helper"


def test_marks_outside_the_site_hierarchy_are_not_callbacks(tmp_path):
    f = _facts(tmp_path, EVENTS_SCOPE)
    assert "sched:pkg.hub.Hub" in f.project_loops
    cbs = f.project_loops["sched:pkg.hub.Hub"]["callbacks"]
    assert cbs == ["pkg.site.CompSite.s_tick"]


EVENTS_LONE = {
    "pkg/hub.py": '''\
        class Hub1:
            def __init__(self):
                self._handlers = []
                self._cache = {}
                self.count = 0

            def add(self, handler, channel):
                self._handlers.append(handler)

            def handlers_for(self, channel):
                if channel in self._cache:
                    return self._cache[channel]
                out = list(self._handlers)
                self._cache[channel] = out
                return out

            def emit(self, channel):
                self.count += 1
                for h in self.handlers_for(channel):
                    h()

        class Hub2:
            def __init__(self):
                self._handlers = []
                self._cache = {}
                self.count = 0

            def add(self, handler, channel):
                self._handlers.append(handler)

            def handlers_for(self, channel):
                if channel in self._cache:
                    return self._cache[channel]
                out = list(self._handlers)
                self._cache[channel] = out
                return out

            def emit(self, channel):
                self.count += 1
                for h in self.handlers_for(channel):
                    h()

        HUB1 = Hub1()
        HUB2 = Hub2()
    ''',
    "pkg/marks.py": MARKS,
    "pkg/comp.py": '''\
        import inspect
        from pkg.hub import HUB1, HUB2
        from pkg.marks import handler

        class Solo:
            @handler("tick")
            def on_only(self):
                return HUB1.count

            def wire(self, hub):
                for _name, m in inspect.getmembers(self):
                    if getattr(m, "handler", False):
                        hub.add(m, "tick")

        class Duo:
            @handler("tick")
            def on_a(self):
                return HUB2.count

            @handler("tick")
            def on_b(self):
                return HUB2.count + 1

            def wire(self, hub):
                for _name, m in inspect.getmembers(self):
                    if getattr(m, "handler", False):
                        hub.add(m, "tick")

        def setup():
            from pkg.hub import Hub1, Hub2
            Solo().wire(Hub1())
            Duo().wire(Hub2())
    ''',
}


def test_a_single_decorator_callback_stays_weak(tmp_path):
    f = _facts(tmp_path, EVENTS_LONE)
    assert "sched:pkg.hub.Hub1" in f.project_loops
    assert "sched:pkg.hub.Hub2" in f.project_loops
    # one marked method: the drain-vs-callback pair is teardown-only, like one site
    assert not [c for c in _sched(f) if c.project_loop == "sched:pkg.hub.Hub1"]
    assert [c for c in _sched(f) if c.project_loop == "sched:pkg.hub.Hub2"]


EVENTS_INH = {
    "pkg/hub.py": '''\
        class Hub:
            def __init__(self):
                self._cbs = []

            def register(self, cb):
                self._cbs.append(cb)

            def poll(self):
                for cb in self._cbs:
                    cb()

            def internal(self):
                return len(self._cbs)
    ''',
    "pkg/comp.py": '''\
        from pkg.hub import Hub

        class Comp(Hub):
            def __init__(self):
                super().__init__()
                self.n = 0

            def on_tick(self):
                self.n += 1

            def on_tock(self):
                self.n += 2

            def setup(self):
                self.n = 0

            def wire(self, hub):
                hub.register(self.on_tick)
                hub.register(self.on_tock)

        def setup_all():
            h = Hub()
            c = Comp()
            c.wire(h)
            c.setup()
            h.internal()
    ''',
}


def test_a_lifecycle_sibling_inside_the_hierarchy_is_a_step(tmp_path):
    f = _facts(tmp_path, EVENTS_INH)
    assert "sched:pkg.hub.Hub" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.Comp.n"]
    # setup is the component's lifecycle inside the loop hierarchy (the
    # components extend the loop): a step, like any session-ending hook
    # (setup_all is a step too, through the pre-existing into path)
    assert "pkg.comp.Comp.setup" in c.caller_steps
    # the loop's own internal helper is not a sibling of any callback: no step
    assert "pkg.hub.Hub.internal" not in c.caller_steps


EVENTS_TOUCHFRAME = {
    "pkg/hub.py": '''\
        class Hub:
            def __init__(self):
                self._cbs = []

            def register(self, cb):
                self._cbs.append(cb)

            def readers(self):
                return list(self._cbs)

            def poll(self):
                for cb in self._cbs:
                    cb()
    ''',
    "pkg/comp.py": '''\
        from pkg.hub import Hub

        class Comp:
            def __init__(self):
                self.n = 0

            def on_tick(self):
                self.n += 1

            def on_tock(self):
                self.n += 2

            def wire(self, hub):
                hub.register(self.on_tick)
                hub.register(self.on_tock)

            def touch(self, hub):
                hub.readers()
                return self.n

        def poke(c: Comp, hub):
            hub.readers()
            return c.n

        def setup():
            h = Hub()
            c = Comp()
            c.wire(h)
            c.touch(h)
            poke(c, h)
    ''',
}


def test_into_path_sibling_keeps_own_frame_access(tmp_path):
    f = _facts(tmp_path, EVENTS_TOUCHFRAME)
    assert "sched:pkg.hub.Hub" in f.project_loops
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.Comp.n"]
    # touch calls into the loop (readers) AND reads n in its own frame
    # (a connect reads _poller while _on_registered writes it):
    # the own frame pairs
    assert "pkg.comp.Comp.touch" in c.caller_steps


def test_into_path_pure_caller_drops_own_frame_access(tmp_path):
    f = _facts(tmp_path, EVENTS_TOUCHFRAME)
    (c,) = [c for c in _sched(f) if c.state == "pkg.comp.Comp.n"]
    # poke is not a lifecycle sibling (a module function): its frame reads
    # precede the callbacks it fires (causal), so its own frame stays out
    assert "pkg.comp.poke" not in c.caller_steps
