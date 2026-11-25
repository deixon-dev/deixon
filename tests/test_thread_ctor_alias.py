"""A call of a local name bound to ``threading.Thread`` is a thread start.

An event framework's ``Manager.start`` starts its run thread through a local
conditional alias — ``Task = Process if process else Thread; Task(target=self.run)`` — which the
engine did not recognise, so confirm attributed the run side to ``callback:Manager._signalHandler``
instead of ``thread:Manager.run``, so ``Manager.run`` was not detected as a thread context. The alias is now followed to
the constructor.
"""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

ALIAS = """\
    from threading import Thread
    from multiprocessing import Process

    class Manager:
        def start(self, process=False):
            Task = Process if process else Thread
            self._task = Task(target=self.run, name="m")
            self._task.start()

        def run(self):
            pass
    """

DIRECT_ALIAS = """\
    from threading import Thread

    class Manager:
        def start(self):
            T = Thread
            self._task = T(target=self.run)
            self._task.start()

        def run(self):
            pass
    """

NOT_A_CTOR = """\
    from multiprocessing import Process

    class Manager:
        def start(self):
            Task = Process
            self._task = Task(target=self.run)
            self._task.start()

        def run(self):
            pass
    """


def _facts(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(tmp_path))


def test_conditional_thread_alias_is_a_thread_start(tmp_path):
    facts = _facts(tmp_path, ALIAS)
    ids = [c.id for c in facts.contexts]
    assert "thread:pkg.m.Manager.run" in ids
    ctx = next(c for c in facts.contexts if c.id == "thread:pkg.m.Manager.run")
    assert any("as Task" in e and "threading.Thread(target=...)" in e for e in ctx.evidence), ctx.evidence


def test_direct_thread_alias_is_a_thread_start(tmp_path):
    facts = _facts(tmp_path, DIRECT_ALIAS)
    assert "thread:pkg.m.Manager.run" in [c.id for c in facts.contexts]


def test_process_only_alias_is_no_thread_start(tmp_path):
    # The Process branch belongs to process sharing (process_sharing follows the alias); the thread rules must
    # not claim a thread context from it.
    facts = _facts(tmp_path, NOT_A_CTOR)
    assert "thread:pkg.m.Manager.run" not in [c.id for c in facts.contexts]
