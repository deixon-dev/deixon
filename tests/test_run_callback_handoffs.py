"""run_callback on a loop receiver hands the
callable to that loop's context; the same name on a non-loop receiver
does not."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''
class Queue:
    def __init__(self, hub):
        self.hub = hub
        self.items = []

    def schedule(self):
        self.hub.loop.run_callback(self._drain)

    def schedule_other(self):
        self.worker.run_callback(self._other)

    def _drain(self):
        self.items.pop()

    def _other(self):
        self.items.append(1)
'''


def _facts(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "q.py").write_text(textwrap.dedent(CODE))
    return concurrency_facts(build_index(str(tmp_path)))


def test_loop_run_callback_reaches_its_callable(tmp_path):
    f = _facts(tmp_path)
    got = f.contexts_reaching("pkg.q.Queue._drain")
    assert got and any(k.startswith("loop:") for k in got), got


def test_non_loop_run_callback_does_not(tmp_path):
    f = _facts(tmp_path)
    got = f.contexts_reaching("pkg.q.Queue._other")
    assert not any(k.startswith("loop:") for k in got), got
