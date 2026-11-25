"""Threads and processes a DECORATOR starts (``concurrency.py`` header, "Execution contexts"; ``process_sharing.py``).

Some pool libraries start their manager threads and worker processes by decorating the function:
``@thread.spawn(daemon=True, name='task_scheduler') def task_scheduler_loop(context)`` and ``@spawn(name=
'worker_process', daemon=True) def worker_process(params, channel)``. The decorator returns a wrapper that, called,
starts a thread or process running the function -- in one version through ``function_handler(launcher, decorator, *args,
**kwargs)``, which binds ``launch_thread`` to a parameter the wrapper calls. A call of the decorated name was a
plain call edge, so those trees had no thread and no process context.

1. A decorator (or decorator factory) whose wrapper starts a thread whose target is the decorated function -- a
   closure variable bound to it, also through parameters, ``*args`` tuples, locals and a launcher bound to a
   project spawner -- makes every call of the decorated name a thread start: a context with the function as its
   entry, never a call edge, and the function no caller entry.
2. A target that is a lambda or nested function calling the decorated function counts too.
3. The process side: such a ``Process(target=...)`` gives the process flow a process context at each call site of the decorated
   name, with that site's arguments when the wrapper passes its own ``*args`` on.
4. ``from pkg import spawn`` where ``pkg/spawn.py`` exists and ``pkg/__init__.py`` binds ``spawn`` names the
   function (Python's rule), for decorator names.

Each coverage test fails without the decorator rule and passes now; the controls (a decorator that starts
nothing, one that starts something else) pass on both. Fixtures are written to ``tmp_path`` and read statically,
never run."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _facts(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return concurrency_facts(build_index(str(root)))


def _ctx(facts, cid):
    return next((c for c in facts.contexts if c.id == cid), None)


def _caller(facts):
    return next(c for c in facts.contexts if c.id == "caller")


# the 2015 layout: a launcher bound to a parameter of a generic handler, a decorator applied through it
UTILS = """\
    def function_handler(launcher, decorator, *args, **kwargs):
        if not args and kwargs and 'target' in kwargs:
            return launcher(kwargs.pop('target'), **kwargs)
        elif args and not kwargs:
            return decorator(args[0], launcher)
        elif not args and kwargs:
            def wrap(function):
                return decorator(function, launcher, **kwargs)
            return wrap
        raise ValueError("keywords only")
"""

THREADS = """\
    from threading import Thread
    from functools import wraps

    from pkg.utils import function_handler


    def decorate(function, launcher, **properties):
        @wraps(function)
        def wrapper(*args, **kwargs):
            return launcher(function, args=args, kwargs=kwargs, **properties)
        return wrapper


    def spawn(*args, **kwargs):
        return function_handler(launch_thread, decorate, *args, **kwargs)


    def launch_thread(target, name=None, daemon=False, args=(), kwargs={}):
        thread = Thread(target=target, name=name, args=args, kwargs=kwargs)
        thread.daemon = daemon
        thread.start()
        return thread
"""

PROCS = """\
    import os
    from multiprocessing import Process

    from pkg.utils import function_handler


    def decorate(function, launcher, **properties):
        def wrapper(*args, **kwargs):
            if os.name == 'nt':
                target, args = dump(function, args)
            else:
                target = function
            return launcher(target, args=args, kwargs=kwargs, **properties)
        return wrapper


    def dump(function, args):
        return function, args


    def spawn(*args, **kwargs):
        return function_handler(launch_process, decorate, *args, **kwargs)


    def launch_process(target, name=None, daemon=False, args=(), kwargs={}):
        process = Process(target=target, name=name, args=args, kwargs=kwargs)
        process.daemon = daemon
        process.start()
        return process
"""

POOL = """\
    from pkg import threads
    from pkg.procs import spawn


    class Context:
        def __init__(self):
            self.alive = True
            self.tasks = {}
            self.workers = {}


    class Pool:
        def __init__(self, n):
            self._context = Context()
            self._n = n

        def start(self):
            self._managers = (manager_loop(self._context),)
            for _ in range(self._n):
                w = worker(self._context.alive, self._n)
                self._context.workers[w.pid] = w

        def schedule(self, key):
            self._context.tasks[key] = 1


    @threads.spawn(daemon=True, name='manager')
    def manager_loop(context):
        while context.alive:
            _drain(context)


    def _drain(context):
        if context.tasks:
            context.tasks.popitem()


    @spawn(name='worker', daemon=True)
    def worker(alive, limit):
        while alive and limit:
            limit -= 1
"""


def test_decorator_factory_through_a_launcher_starts_a_thread(tmp_path):
    f = _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/threads.py": THREADS, "pkg/procs.py": PROCS,
                          "pkg/pool.py": POOL})
    c = _ctx(f, "thread:pkg.pool.manager_loop")
    assert c is not None, [x.id for x in f.contexts]
    assert c.kind == "thread" and c.entries == ["pkg.pool.manager_loop"]
    assert any("pkg/pool.py:" in ev and "@threads.spawn(daemon=True, name='manager')" in ev
               and "launch_thread" in ev for ev in c.evidence), c.evidence
    assert "is decorated" in c.note and "whose wrapper starts it" in c.note
    # the decorated function runs on its thread, not on the caller's: no caller entry, no call edge into it
    assert "pkg.pool.manager_loop" not in _caller(f).entries
    assert set(f.contexts_reaching("pkg.pool._drain")) == {"thread:pkg.pool.manager_loop"}
    # the pool's state is now a cross-context candidate, not a caller-only one
    cand = next(x for x in f.candidates if x.state == "pkg.pool.Context.tasks")
    assert cand.kind == "cross-context" and "thread:pkg.pool.manager_loop" in cand.contexts


def test_process_decorator_gives_a_process_context_per_call_site(tmp_path):
    f = _facts(tmp_path, {"pkg/utils.py": UTILS, "pkg/threads.py": THREADS, "pkg/procs.py": PROCS,
                          "pkg/pool.py": POOL})
    ids = [c.id for c in f.process_contexts]
    assert "process:pkg.pool.worker" in ids, ids
    pc = next(c for c in f.process_contexts if c.id == "process:pkg.pool.worker")
    assert pc.entries == ["pkg.pool.worker"]
    # its start is resolved through the decorator, so the process flow no longer lists the launcher's target as unresolved
    assert f.process_facts["unresolved"] == []
    start = next(s for s in f.process_facts["starts"] if s["function"] == "pkg.procs.launch_process")
    assert start["targets"] == ["pkg.pool.worker"]
    assert any("decorated @spawn(name='worker', daemon=True): its call at" in v["how"] for v in start["via"])
    # a function a decorator starts on a process never runs on a user thread
    assert "pkg.pool.worker" not in _caller(f).entries
    # no thread or caller context reaches it; its process context does
    assert set(f.contexts_reaching("pkg.pool.worker")) == {"process:pkg.pool.worker"}


CLOSURE_SPAWN = """\
    from functools import wraps
    from threading import Thread


    def launch(function, name, daemon, args, kwargs):
        thread = Thread(target=function, name=name, args=args, kwargs=kwargs)
        thread.daemon = daemon
        thread.start()
        return thread


    def spawn(*args, **kwargs):
        name = None
        daemon = False
        if len(args) > 0 and len(kwargs) == 0:
            function = args[0]

            @wraps(function)
            def wrapper(*args, **kwargs):
                return launch(function, name, daemon, args, kwargs)
            return wrapper
        elif len(kwargs) > 0 and len(args) == 0:
            name = kwargs.pop('name', None)
            daemon = kwargs.pop('daemon', False)

            def wrap(function):
                @wraps(function)
                def wrapper(*args, **kwargs):
                    return launch(function, name, daemon, args, kwargs)
                return wrapper
            return wrap
        raise ValueError("keywords only")
"""

CLOSURE_USE = """\
    from pkg.spawner import spawn


    class Box:
        def __init__(self):
            self.items = []

        def run(self):
            bare(self)
            parametrized(self)


    @spawn
    def bare(box):
        box.items.append(1)


    @spawn(daemon=True, name='p')
    def parametrized(box):
        box.items.pop()
"""


def test_closure_decorator_bare_and_parametrized(tmp_path):
    f = _facts(tmp_path, {"pkg/spawner.py": CLOSURE_SPAWN, "pkg/use.py": CLOSURE_USE})
    for q in ("pkg.use.bare", "pkg.use.parametrized"):
        c = _ctx(f, f"thread:{q}")
        assert c is not None, (q, [x.id for x in f.contexts])
        assert q not in _caller(f).entries
    assert any(ev.startswith("pkg/use.py:9 (@spawn -> pkg.spawner.launch() in pkg.use.Box.run")
               for ev in _ctx(f, "thread:pkg.use.bare").evidence)


LAMBDA_DECOS = """\
    import threading


    def in_lambda(f):
        def wrapper(*a, **k):
            t = threading.Thread(target=lambda: f(*a, **k))
            t.start()
            return t
        return wrapper


    def in_nested(f):
        def wrapper(*a, **k):
            def run():
                f(*a, **k)
            t = threading.Thread(target=run, daemon=True)
            t.start()
            return t
        return wrapper


    class Job:
        def __init__(self):
            self.done = 0

        def go(self):
            one(self)
            two(self)


    @in_lambda
    def one(job):
        job.done += 1


    @in_nested
    def two(job):
        job.done += 1
"""


def test_wrapper_target_a_lambda_or_nested_function_calling_it(tmp_path):
    f = _facts(tmp_path, {"pkg/m.py": LAMBDA_DECOS})
    assert _ctx(f, "thread:pkg.m.one") is not None, [x.id for x in f.contexts]
    assert _ctx(f, "thread:pkg.m.two") is not None, [x.id for x in f.contexts]
    cand = next(x for x in f.candidates if x.state == "pkg.m.Job.done")
    assert {"thread:pkg.m.one", "thread:pkg.m.two"} <= set(cand.contexts)


PKG_THREAD_INIT = """\
    from .spawn import spawn
"""

PKG_THREAD_SPAWN = """\
    import threading


    def spawn(name=None):
        def wrap(function):
            def wrapper(*args):
                t = threading.Thread(target=function, args=args, name=name)
                t.start()
                return t
            return wrapper
        return wrap
"""

PKG_USER = """\
    from ..thread import spawn as spawn_thread


    class State:
        def __init__(self):
            self.n = 0

        def kick(self):
            loop(self)


    @spawn_thread(name='loop')
    def loop(state):
        state.n += 1
"""


def test_package_init_binding_shadows_its_submodule(tmp_path):
    f = _facts(tmp_path, {"pkg/thread/__init__.py": PKG_THREAD_INIT, "pkg/thread/spawn.py": PKG_THREAD_SPAWN,
                          "pkg/proc/__init__.py": "", "pkg/proc/user.py": PKG_USER})
    c = _ctx(f, "thread:pkg.proc.user.loop")
    assert c is not None, [x.id for x in f.contexts]
    assert "@spawn_thread(name='loop')" in c.evidence[0]


# ---- controls: decorators that start nothing, or start something else

CONTROLS = """\
    import threading
    from functools import wraps

    _REGISTRY = {}


    def logged(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            print("calling", function.__name__)
            return function(*args, **kwargs)
        return wrapper


    def register(function):
        _REGISTRY[function.__name__] = function
        return function


    def heartbeat():
        pass


    def with_heartbeat(function):
        def wrapper(*args, **kwargs):
            threading.Thread(target=heartbeat).start()
            return function(*args, **kwargs)
        return wrapper


    class Counter:
        def __init__(self):
            self.n = 0

        def bump(self):
            a(self)
            b(self)
            c(self)


    @logged
    def a(counter):
        counter.n += 1


    @register
    def b(counter):
        counter.n += 1


    @with_heartbeat
    def c(counter):
        counter.n += 1
"""


def test_control_decorators_that_start_nothing_or_something_else(tmp_path):
    f = _facts(tmp_path, {"pkg/c.py": CONTROLS})
    ids = [x.id for x in f.contexts]
    for q in ("pkg.c.a", "pkg.c.b", "pkg.c.c"):
        assert f"thread:{q}" not in ids, ids
        assert "caller" in f.contexts_reaching(q)     # still a call edge from the caller's code
    # the heartbeat thread is the wrapper's own start (the plain rules), with its own entry, not the decorated one
    assert "thread:pkg.c.heartbeat" not in ids or _ctx(f, "thread:pkg.c.heartbeat").entries == ["pkg.c.heartbeat"]
    assert not f.process_contexts
