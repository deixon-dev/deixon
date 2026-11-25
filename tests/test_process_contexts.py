"""Processes started the way
process pools start them (``index/process_sharing.py``).

Process contexts were not found in a pool that starts its workers through a multiprocessing context object
(``mp_context.Process``, ``self._context.Process``, ``ForkProcess = get_context("fork").Process``), hands the target in
through a parameter, or subclasses ``Process``. Each case below has its twin: a context object never used for a
``Process``, a target parameter no project caller binds, a ``.Process(target=...)`` on a receiver that is no context.
The positive cases fail on an engine without this support (no process context, no candidate); the negative ones
fail on an engine that guesses (a context for an unknown target, a start on any ``.Process`` attribute). The tests read only
public fields (``process_contexts``, ``process_facts``, ``candidates``, ``questions``).

Every fixture is a small package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

NA = "n/a (separate processes)"
PKG = "poolstartapp.cases"

CASES = '''
"""Process-pool shapes (tests/test_process_contexts.py). Never imported or run."""
import multiprocessing
from multiprocessing import get_context

ForkProcess = get_context("fork").Process
UNUSED = multiprocessing.get_context("spawn")


def make_ctx():
    return multiprocessing.get_context("forkserver")


def launch(name, function, ctx, *args):
    proc = ctx.Process(target=function, name=name, args=args)
    proc.start()
    return proc


def pool_worker(counter):
    counter.value += 1                              # POOL-CHILD


class Pool:
    def __init__(self, context=multiprocessing):
        self.ctx = context
        self.workers = {}
        self.counter = multiprocessing.Value("i", 0)

    def new_worker(self):
        worker = launch("w", pool_worker, self.ctx, self.counter)
        self.workers[worker.pid] = worker

    def inspect(self):
        return [w for w in list(self.workers.values()) if not w.is_alive()]     # POOL-INSPECT


def executor_worker():
    return None


class Executor:
    def __init__(self, context=None):
        if context is None:
            context = make_ctx()
        self._context = context
        self._procs = []

    def spawn(self):
        p = self._context.Process(target=executor_worker)
        p.start()
        self._procs.append(p)

    def alive(self):
        return sum(p.is_alive() for p in self._procs)                          # EXEC-ALIVE


def alias_child():
    return None


def alias_start():
    p = ForkProcess(target=alias_child)
    p.start()
    while p.exitcode is None:                       # ALIAS-CHECK
        pass


class Worker(multiprocessing.Process):
    def run(self):
        return None


def sub_start():
    w = Worker()
    w.start()
    return w.is_alive()                             # SUB-ALIVE


def init_job():
    return None


class Runner(multiprocessing.Process):
    def __init__(self, job):
        super().__init__(target=job)


def runner_start():
    r = Runner(init_job)
    r.start()
    return r.exitcode                               # RUNNER-EXIT


def never_process():
    q = UNUSED.Queue()
    q.put(1)


def run_given(fn):
    p = multiprocessing.Process(target=fn)          # NO-CALLER
    p.start()
    p.join()


def not_a_context(obj, f):
    return obj.Process(target=f)                    # NOT-A-CONTEXT
'''


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("poolstart") / "poolstart"
    pkg = r / "poolstartapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Process-pool fixtures."""\n')
    (pkg / "cases.py").write_text(textwrap.dedent(CASES))
    return r


@pytest.fixture(scope="module")
def facts(root):
    return concurrency_facts(build_index(root))


def line(tag: str) -> int:
    for i, text in enumerate(textwrap.dedent(CASES).splitlines(), 1):
        if f"# {tag}" in text:
            return i
    raise AssertionError(tag)


def pctx(facts, target: str):
    return next((c for c in facts.process_contexts if c.id == f"process:{PKG}.{target}"), None)


def lifecycle_cands(facts, target: str):
    """Process candidates on a lifecycle whose child context is ``target``'s."""
    cid = f"process:{PKG}.{target}"
    return [c for c in facts.candidates if c.state.endswith(":lifecycle") and cid in c.contexts]


def touches(c, fn: str, ln: int) -> bool:
    return any(a.function == f"{PKG}.{fn}" and a.line == ln for p in c.pairs for a in p)


def start_of(facts, tag: str):
    where = f"poolstartapp/cases.py:{line(tag)}"
    return next((s for s in facts.process_facts.get("starts", []) if s["start"] == where), None)


def test_context_parameter_and_target_parameter_followed_to_callers(facts):
    """``ctx.Process(target=function, args=args)`` in a helper whose ``ctx`` and ``function`` are parameters: the
    caller binds ``ctx`` to ``self.ctx`` (the ``multiprocessing`` module by default) and ``function`` to
    ``pool_worker``; the child is ``pool_worker`` and its exit races the pool's ``is_alive()`` check of the process
    objects it keeps in ``self.workers``."""
    c = pctx(facts, "pool_worker")
    assert c is not None, [x.id for x in facts.process_contexts]
    assert c.entries == [f"{PKG}.pool_worker"]
    assert any(f"in {PKG}.launch)" in ev for ev in c.evidence)
    cands = lifecycle_cands(facts, "pool_worker")
    hit = [x for x in cands if touches(x, "Pool.inspect", line("POOL-INSPECT"))]
    assert hit, [(x.state, [(a.function, a.line) for p in x.pairs for a in p]) for x in cands]
    assert all(x.gil == NA for x in hit)
    # the module as the context is the default context: the start method is a question, not an assumption
    launch_start = next(s for s in facts.process_facts["starts"] if s["function"] == f"{PKG}.launch")
    assert launch_start["methods"] == ["default"]
    assert launch_start["targets"] == [f"{PKG}.pool_worker"]
    assert any(q.id.startswith("QP") and f"`{PKG}.launch`" in q.question and "start method" in q.question
               for q in facts.questions)


def test_self_context_bound_to_a_get_context_wrapper(facts):
    """``self._context`` bound in ``__init__`` to a parameter or to a project function returning
    ``get_context("forkserver")``: ``self._context.Process`` starts a forkserver child, and the executor's
    ``is_alive()`` over ``self._procs`` races its exit."""
    c = pctx(facts, "executor_worker")
    assert c is not None
    s = next(s for s in facts.process_facts["starts"] if s["function"] == f"{PKG}.Executor.spawn")
    assert s["methods"] == ["forkserver"], s
    assert not any(q.id.startswith("QP") and f"`{PKG}.Executor.spawn`" in q.question for q in facts.questions)
    cands = lifecycle_cands(facts, "executor_worker")
    assert any(touches(x, "Executor.alive", line("EXEC-ALIVE")) for x in cands)
    assert all(x.gil == NA for x in cands)


def test_module_alias_of_a_context_process(facts):
    """``ForkProcess = get_context("fork").Process``: calling it starts a fork child; the parent's ``exitcode``
    check-then-act races the child's exit."""
    c = pctx(facts, "alias_child")
    assert c is not None
    s = next(s for s in facts.process_facts["starts"] if s["function"] == f"{PKG}.alias_start")
    assert s["methods"] == ["fork"]
    cands = lifecycle_cands(facts, "alias_child")
    assert any(touches(x, "alias_start", line("ALIAS-CHECK")) for x in cands)
    assert all(x.gil == NA for x in cands)


def test_process_subclass_run_and_init_target(facts):
    """A ``Process`` subclass: the child runs its ``run``; a subclass that overrides no ``run`` runs the target its
    ``__init__`` passes to ``super().__init__``, followed to the constructor's argument."""
    c = pctx(facts, "Worker.run")
    assert c is not None, [x.id for x in facts.process_contexts]
    assert any(touches(x, "sub_start", line("SUB-ALIVE")) for x in lifecycle_cands(facts, "Worker.run"))
    r = pctx(facts, "init_job")
    assert r is not None, [x.id for x in facts.process_contexts]
    assert any(touches(x, "runner_start", line("RUNNER-EXIT")) for x in lifecycle_cands(facts, "init_job"))
    for t in ("Worker.run", "init_job"):
        assert all(x.gil == NA for x in lifecycle_cands(facts, t))


def test_negative_controls_unused_context_unknown_target_and_non_context_receiver(facts):
    """No guess: a context object used only for a ``Queue`` makes no process; a target parameter no project caller
    binds is a question with no context; ``obj.Process(target=f)`` on a receiver no path shows to be a context is no
    start, and is reported as unresolved. The twin (``alias_start``'s ``ForkProcess``) is a context."""
    assert pctx(facts, "alias_child") is not None
    for c in facts.process_contexts:
        assert not any(f"in {PKG}.never_process)" in ev or f"in {PKG}.not_a_context)" in ev for ev in c.evidence)
        assert f"{PKG}.never_process" not in c.entries
    assert not any(s["function"] in (f"{PKG}.never_process", f"{PKG}.not_a_context")
                   for s in facts.process_facts["starts"])
    # run_given(fn): no caller -> no context guessed, a question about the target instead
    s = start_of(facts, "NO-CALLER")
    assert s is not None and s["targets"] == []
    tq = [q for q in facts.questions if q.id.startswith("QP") and f"`{PKG}.run_given`" in q.question
          and "Which function" in q.question]
    assert tq, [q.question[:100] for q in facts.questions]
    assert not any(any(f"in {PKG}.run_given)" in ev for ev in c.evidence) for c in facts.process_contexts)
    unres = [x for x in facts.process_facts["not_shared"] if x.get("unresolved")]
    assert any(x["start"] == f"poolstartapp/cases.py:{line('NOT-A-CONTEXT')}" and x["unresolved"] == "receiver"
               for x in unres), unres
    assert any(x["start"] == f"poolstartapp/cases.py:{line('NO-CALLER')}" and x["unresolved"] == "target" for x in unres)


def test_process_candidates_never_refuted(facts):
    """Every candidate these starts add keeps the process-sharing safety rule: ``gil`` "n/a (separate processes)",
    no refutation."""
    added = [c for t in ("pool_worker", "executor_worker", "alias_child", "Worker.run", "init_job")
             for c in lifecycle_cands(facts, t)]
    assert added
    for c in added:
        assert c.gil == NA
        assert getattr(c, "verdict", None) not in ("refuted",)
        assert "unreachable" not in str(c.gil)
