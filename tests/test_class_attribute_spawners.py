"""Threads and processes started through a callable a CLASS binds (``concurrency.py`` header, "Execution contexts";
``process_sharing.py``).

A server's ``_SpawnerBase.handle_accepted`` runs ``t = self._start_task(target=self._loop, args=(handler,))``, and
each subclass binds ``_start_task``: ``ThreadedFTPServer`` to a method returning ``threading.Thread(*args,
**kwargs)``, ``MultiprocessFTPServer`` to one returning ``multiprocessing.Process(*args, **kwargs)`` (at HEAD
``self._mp_context.Process``, a context a class-body ``if`` binds). The stored-factory rule covers instance
attributes only, and a constructor whose target hides in the function's own ``**kwargs`` was no spawner, so such
a server had one context.

1. A thread constructor given the function's own ``*args`` / ``**kwargs`` is a spawner of its callers' ``target=``.
2. A class-body binding (``_start_task = threading.Thread``, ``staticmethod(...)``, a project spawner function) is
   its own class's: each binding in the receiver's family that starts its argument is a start of its kind; a binding
   that starts nothing adds nothing; an instance store of the attribute leaves the call to the stored-factory rule.
3. The process side (the process context flow): a ``Process(*args, **kwargs)`` forwarding its starter's ``**kwargs`` takes the
   target each call site passes; class-body bindings (also inside ``if`` blocks) feed the context flow.
4. The unresolved hook: ``process_facts["unresolved"]`` carries the starts whose target or receiver the engine could not
   follow.

Each coverage test fails without these rules and passes now; the controls pass on both. Fixtures are written
to ``tmp_path`` and read statically, never run."""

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


BASE = """\
    import threading
    import multiprocessing


    class Base:
    {base_binding}

        def __init__(self):
            self.active = []
            self.served = 0

        def _loop(self, handler):
            self.served += 1

        def handle_accepted(self, handler):
            t = self._start_task(target=self._loop, args=(handler,))
            t.start()
            self.served += 1
            self.active.append(t)

        def reap(self):
            for t in self.active[:]:
                if not t.is_alive():
                    self.active.remove(t)


    {subclasses}
"""
METHODS = """\
    class Threaded(Base):
        def _start_task(self, *args, **kwargs):
            return threading.Thread(*args, **kwargs)


    class Multi(Base):
        def _start_task(self, *args, **kwargs):
            return multiprocessing.Process(*args, **kwargs)
"""
ABSTRACT = """\
        def _start_task(self, *args, **kwargs):
            raise NotImplementedError("must be implemented in subclass")"""
CLASS_ATTRS = """\
    class Threaded(Base):
        _start_task = threading.Thread


    class StaticThreaded(Base):
        _start_task = staticmethod(threading.Thread)


    class Multi(Base):
        _start_task = multiprocessing.Process
"""
LOOP = "pkg.srv.Base._loop"
THREAD = "thread:" + LOOP
PROCESS = "process:" + LOOP


def _srv(base_binding, subclasses):
    return {"pkg/srv.py": BASE.replace("    {base_binding}", base_binding or "        _start_task = None")
            .replace("    {subclasses}", textwrap.indent(textwrap.dedent(subclasses), "    "))}


def _ctx(facts, cid):
    return next((c for c in facts.contexts if c.id == cid), None)


def _pctx(facts, cid):
    return next((c for c in facts.process_contexts if c.id == cid), None)


def test_a_method_returning_thread_of_its_own_kwargs_starts_its_callers_target(tmp_path):
    """Each subclass overrides ``_start_task``; the thread binding gives a thread context."""
    facts = _facts(tmp_path, _srv(ABSTRACT, METHODS))
    ctx = _ctx(facts, THREAD)
    assert ctx is not None and ctx.entries == [LOOP]
    assert any("pkg.srv.Threaded._start_task() in pkg.srv.Base.handle_accepted" in ev for ev in ctx.evidence)
    (c,) = [c for c in facts.candidates if c.state == "pkg.srv.Base.served"]
    assert THREAD in c.contexts and "caller" in c.contexts


def test_the_process_binding_of_the_same_call_is_a_process_context(tmp_path):
    """``multiprocessing.Process(*args, **kwargs)`` takes the target ``handle_accepted`` passes: a process context
    (process facts, gil n/a), never a thread one."""
    facts = _facts(tmp_path, _srv(ABSTRACT, METHODS))
    pc = _pctx(facts, PROCESS)
    assert pc is not None and pc.entries == [LOOP]
    (st,) = [s for s in facts.process_facts["starts"] if s["function"] == "pkg.srv.Multi._start_task"]
    assert st["targets"] == [LOOP]
    assert "pkg.srv.Base.handle_accepted" in st["via"][0]["how"]
    assert not any(c.id.startswith("thread:") and "Multi" in " ".join(c.evidence) for c in facts.contexts)


def test_class_attributes_bound_to_thread_and_process_classes(tmp_path):
    """``_start_task = threading.Thread`` / ``staticmethod(threading.Thread)`` start a thread each;
    ``_start_task = multiprocessing.Process`` a process."""
    facts = _facts(tmp_path, _srv("", CLASS_ATTRS))
    ctx = _ctx(facts, THREAD)
    assert ctx is not None and ctx.entries == [LOOP]
    evs = " ".join(ctx.evidence)
    assert "pkg.srv.Threaded._start_task()" in evs and "pkg.srv.StaticThreaded._start_task()" in evs
    assert "pkg.srv.Multi" not in evs
    assert _pctx(facts, PROCESS) is not None


def test_a_project_spawner_bound_bare_takes_self_first(tmp_path):
    """``_start_task = spawn`` (a plain function: an instance call passes ``self`` first) and ``staticmethod(spawn2)``
    both start the target their callers pass."""
    src = """\
        import threading


        def spawn(owner, target):
            t = threading.Thread(target=target)
            t.start()
            return t


        def spawn2(target):
            return threading.Thread(target=target)


        class Base:
            _start_task = None

            def _loop(self):
                pass

            def _other(self):
                pass

            def serve(self):
                self._start_task(self._loop)


        class Bare(Base):
            _start_task = spawn


        class Static(Base):
            _start_task = staticmethod(spawn2)
    """
    facts = _facts(tmp_path, {"pkg/srv.py": src})
    ctx = _ctx(facts, THREAD)
    assert ctx is not None and ctx.entries == [LOOP]
    evs = " ".join(ctx.evidence)
    assert "pkg.srv.Bare._start_task()" in evs and "pkg.srv.Static._start_task()" in evs


def test_a_context_bound_in_a_class_body_if_reaches_the_process_flow(tmp_path):
    """``if ...: _mp_context = multiprocessing.get_context("fork") else: ... = get_context()``,
    and ``_start_task`` returns ``self._mp_context.Process(*args, **kwargs)``."""
    sub = """\
        class Multi(Base):
            if multiprocessing.get_start_method() == "forkserver":
                _mp_context = multiprocessing.get_context(method="fork")
            else:
                _mp_context = multiprocessing.get_context()

            def _start_task(self, *args, **kwargs):
                return self._mp_context.Process(*args, **kwargs)
    """
    facts = _facts(tmp_path, _srv(ABSTRACT, sub))
    pc = _pctx(facts, PROCESS)
    assert pc is not None and pc.entries == [LOOP]
    (st,) = [s for s in facts.process_facts["starts"] if s["function"] == "pkg.srv.Multi._start_task"]
    assert "fork" in st["methods"]


def test_a_class_attribute_bound_to_a_non_spawner_starts_nothing(tmp_path):
    """Control: ``staticmethod(make_record)`` (a function that starts nothing) and ``dict``: no context."""
    sub = """\
        def make_record(*args, **kwargs):
            return dict(*args, **kwargs)


        class Plain(Base):
            _start_task = staticmethod(make_record)


        class Dicty(Base):
            _start_task = dict
    """
    facts = _facts(tmp_path, _srv("", sub))
    assert [c.id for c in facts.contexts] == ["caller"]
    assert not facts.process_contexts


def test_an_instance_store_of_the_attribute_leaves_the_call_to_the_stored_value_rule(tmp_path):
    """Control: ``self._start_task = lambda **kw: None`` in ``__init__`` overrides the class's binding on every
    object, and the stored-factory rule starts nothing for a lambda: no thread context."""
    sub = """\
        class Threaded(Base):
            _start_task = threading.Thread

            def __init__(self):
                Base.__init__(self)
                self._start_task = lambda **kw: None
    """
    facts = _facts(tmp_path, _srv("", sub))
    assert _ctx(facts, THREAD) is None


def test_a_thread_given_other_args_is_no_spawner(tmp_path):
    """Control: ``threading.Thread(*self.extra)`` forwards no parameter of the function: nothing starts."""
    sub = """\
        class Threaded(Base):
            extra = ()

            def _start_task(self, *args, **kwargs):
                return threading.Thread(*self.extra)
    """
    facts = _facts(tmp_path, _srv(ABSTRACT, sub))
    assert _ctx(facts, THREAD) is None


def test_unresolved_process_targets_reach_the_facts(tmp_path):
    """The unresolved hook: a forwarded ``Process(*args, **kwargs)`` whose caller passes no target, and a ``.Process(target=)``
    on a receiver no path shows to be a context, are listed in ``process_facts["unresolved"]``."""
    src = """\
        import multiprocessing


        def work():
            pass


        class Runner:
            def __init__(self, ctx):
                self.ctx = ctx

            def make(self, *args, **kwargs):
                return multiprocessing.Process(*args, **kwargs)

            def go(self):
                self.make(name="x").start()
                self.ctx.Process(target=work).start()
    """
    facts = _facts(tmp_path, {"pkg/run.py": src})
    un = facts.process_facts["unresolved"]
    whats = sorted(u["what"] for u in un)
    assert whats == ["receiver", "target"], un
    (t,) = [u for u in un if u["what"] == "target"]
    assert "passes no `target`" in t["why"]
