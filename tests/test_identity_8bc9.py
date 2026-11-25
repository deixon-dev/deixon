"""Object identity: owner paths and allocation sites.

A sans-I/O library may have one ``Protocol`` and three I/O ``Connection`` classes (threads, asyncio, trio), each building
and owning its own ``Protocol``. The facts used to treat ``Protocol.<attr>`` as one state item, so a thread of the
sync Connection was paired with a task of the asyncio one. An access now carries its owner path (the attribute the
object is reached through, also into the callee's ``self``), and two owners pair only when some object may flow into
both (``concurrency.py`` module docstring, "Which object"). Fixtures are synthetic, written to ``tmp_path`` and read
statically, never run."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

PROTO = """\
    class {name}:
        def __init__(self):
            self.state = 0
            self.buf = []

        def feed(self, d):
            self.buf.append(d)
            self.state = self.state + 1

        def _flush(self):
            self.buf = []
            self.state = 0
"""

THREADED = """\
    import threading

    from .proto import {name}


    class TConn:
        def __init__(self, proto):
            self.proto = proto

        def start(self):
            threading.Thread(target=self.reader).start()

        def reader(self):
            while True:
                self.proto.feed(b"x")


    def connect_threaded():
        p = {name}()
        return TConn(p)
"""

ASYNC = """\
    import asyncio

    from .proto import {name}


    class AConn:
        def __init__(self, proto):
            self.proto = proto

        def _start(self):
            # private: no caller entry reaches the coroutine call (a public one would put run() in the caller
            # context too, the same code reached from two contexts)
            asyncio.ensure_future(self.run())

        async def run(self):
            self.proto.feed(b"y")
            await asyncio.sleep(0)


    def connect_async():
        p = {name}()
        return AConn(p)
"""


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _facts(root):
    return concurrency_facts(build_index(str(root)))


def _project(root, name="_Proto", extra: dict | None = None, threaded=THREADED, aio=ASYNC):
    files = {"pkg/__init__.py": "", "pkg/proto.py": PROTO.format(name=name),
             "pkg/threaded.py": threaded.format(name=name), "pkg/aio.py": aio.format(name=name)}
    files.update(extra or {})
    _write(root, files)
    return _facts(root)


def _cands(f, prefix):
    return [c for c in f.candidates if c.state.startswith(prefix)]


def _kinds(f, c):
    return {f.context(x).kind if f.context(x) else x for x in c.contexts}


# ------------------------------------------------------------------------------------------ the gap


def test_two_owners_each_building_their_own_object_are_not_paired(tmp_path):
    f = _project(tmp_path)
    assert not _cands(f, "pkg.proto._Proto."), [(c.state, c.contexts) for c in _cands(f, "pkg.proto._Proto.")]
    # each access names its owner: the thread reaches the object through TConn.proto, the task through AConn.proto
    owners = {(a.context.split(":")[0], tuple(a.owner)) for a in f.accesses("pkg.proto._Proto.buf")}
    assert ("thread", ("pkg.threaded.TConn.proto",)) in owners
    assert ("async-task", ("pkg.aio.AConn.proto",)) in owners


def test_one_construction_handed_to_both_owners_is_a_candidate(tmp_path):
    # refuting control: the same object flows into both owners' attributes
    both = """\
        from .proto import _Proto
        from .threaded import TConn
        from .aio import AConn


        def connect_both():
            p = _Proto()
            return TConn(p), AConn(p)
    """
    f = _project(tmp_path, extra={"pkg/both.py": both})
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing
    assert {"thread", "async-task"} <= _kinds(f, cs[0])


def test_object_taken_out_of_one_owner_and_handed_to_another_is_a_candidate(tmp_path):
    handoff = """\
        from .threaded import connect_threaded
        from .aio import AConn


        def bridge():
            t = connect_threaded()
            return AConn(t.proto)
    """
    f = _project(tmp_path, extra={"pkg/bridge.py": handoff})
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing


def test_owner_attribute_from_an_untraceable_source_is_a_candidate(tmp_path):
    # refuting control: AConn's object comes out of a library container the facts cannot follow
    aio = ASYNC.replace("""\
        def __init__(self, proto):
            self.proto = proto""", """\
        def __init__(self, pool: list):
            self.proto: {name} = pool.pop()""")
    f = _project(tmp_path, aio=aio)
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing
    assert {"thread", "async-task"} <= _kinds(f, cs[0])


def test_owner_attribute_stored_on_a_receiver_of_unknown_class_is_a_candidate(tmp_path):
    # refuting control: ``c.proto = p`` on an untyped receiver may store anything into any ``*.proto``
    rebind = """\
        def rebind(c, p):
            c.proto = p
    """
    f = _project(tmp_path, extra={"pkg/rebind.py": rebind})
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing


def test_one_owner_used_by_two_threads_keeps_its_candidate(tmp_path):
    # refuting control: one TConn (one owner attribute) reached from two thread contexts
    threaded = THREADED.replace("""\
        def start(self):
            threading.Thread(target=self.reader).start()""", """\
        def start(self):
            threading.Thread(target=self.reader).start()
            threading.Thread(target=self.writer).start()

        def writer(self):
            self.proto.feed(b"w")""")
    f = _project(tmp_path, threaded=threaded)
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing
    ctx = [x for x in cs[0].contexts if x.startswith("thread:")]
    assert len(ctx) == 2, cs[0].contexts


def test_caller_using_the_object_directly_is_a_sharing_question_naming_the_owner(tmp_path):
    # a public Proto: its public methods are entries of the caller context, reached with no owner. Against the
    # owned objects of the thread and the task this is a race only if code uses an owner's object outside it
    f = _project(tmp_path, name="Proto")
    cs = _cands(f, "pkg.proto.Proto.buf")
    assert cs, [c.state for c in f.candidates]
    c = cs[0]
    assert c.owner_only and c.depends_on_sharing and c.kind == "cross-context"
    assert c.owners == ["pkg.aio.AConn.proto", "pkg.threaded.TConn.proto"]
    # the thread and the task are still never paired with each other
    for p in c.pairs:
        assert "caller" in {a.context for a in p}
    q = next(q for q in f.questions if q.id == c.question)
    assert "pkg.threaded.TConn.proto" in q.question and "owner" in q.question
    assert c.score < 10


def test_public_constructor_fed_by_user_code_against_an_owned_object_is_a_sharing_question(tmp_path):
    # AConn is never built by the project: its object is whatever user code passes. Pairing it with the thread's
    # project-built object needs user code to pass that object in (a sharing question), never a fact
    aio = ASYNC.replace("""\
    def connect_async():
        p = {name}()
        return AConn(p)
""", "").replace("def __init__(self, proto):", "def __init__(self, proto: {name}):")
    f = _project(tmp_path, aio=aio)
    cs = _cands(f, "pkg.proto._Proto.buf")
    assert cs and cs[0].owner_only and cs[0].depends_on_sharing
    assert cs[0].owners == ["pkg.aio.AConn.proto", "pkg.threaded.TConn.proto"]


def test_lock_taken_on_the_owner_path_holds_inside_the_callee(tmp_path):
    # the caller reaches feed through TConn.send under TConn's lock, and the thread under the same lock: the
    # owner node of the call path carries the lock even though Proto.feed is also a caller entry (no lock)
    threaded = """\
        import threading

        from .proto import {name}


        class TConn:
            def __init__(self, proto):
                self.proto = proto
                self.mutex = threading.Lock()

            def start(self):
                threading.Thread(target=self.reader).start()

            def reader(self):
                while True:
                    with self.mutex:
                        self.proto.feed(b"x")

            def send(self, d):
                with self.mutex:
                    self.proto.feed(d)


        def connect_threaded():
            p = {name}()
            return TConn(p)
    """
    f = _project(tmp_path, name="Proto", threaded=threaded, aio="")
    for c in _cands(f, "pkg.proto.Proto."):
        assert c.owner_only, (c.state, c.kind, [[(a.context, a.function, a.locks, a.owner) for a in p] for p in c.pairs])


# ------------------------------------------------------------------------------------------ a shared object keeps its candidate


LOGURU = """\
    import threading


    class Core:
        def __init__(self):
            self.handlers = {}

        def add(self, k, h):
            self.handlers[k] = h


    class Logger:
        def __init__(self, core):
            self._core = core

        def add(self, k, h):
            self._core.add(k, h)

        def opt(self):
            return Logger(self._core)

        def log(self):
            for h in self._core.handlers.values():
                h()


    logger = Logger(core=Core())


    def worker():
        logger.opt().add("w", print)


    def start():
        threading.Thread(target=worker).start()
"""


def test_one_core_shared_through_the_global_logger_keeps_its_candidate(tmp_path):
    _write(tmp_path, {"lg/__init__.py": "", "lg/_logger.py": LOGURU})
    f = _facts(tmp_path)
    cs = _cands(f, "lg._logger.Core.handlers")
    assert cs and cs[0].kind == "cross-context" and not cs[0].depends_on_sharing, \
        [(c.state, c.kind, c.depends_on_sharing) for c in f.candidates]
    # the worker thread reaches Core through Logger._core (the opt() copy passes the same object along)
    assert any("lg._logger.Logger._core" in a.owner and a.context.startswith("thread:")
               for a in f.accesses("lg._logger.Core.handlers"))
