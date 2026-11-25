"""The tail pass must not serve a claimed live observation through a snapshot.

The engine confirmed a waiter-vs-tasks
race whose pause sits after ``task_records = list(self.tasks.values())``.
The tail analysis correctly found no conflict past the snapshot — then concluded the
thread "can be switched out after the label" and confirmed. But nothing after a
snapshot copy can observe the live object, so the claimed mid-traversal crash is
impossible there; hammered probes with a positive control show 0 crashes. ``_snapshot_severed`` turns that tail pass into GIL-uncertain when the paused
step's read of interfered state feeds a snapshot copy:

- a plain read keeps the pass (check-then-use staleness is still served);
- an interrupting step that reads what the paused thread wrote (the interrupt-reads-back shape) keeps it;
- ``reversed``/``iter``/comprehensions are not snapshots (they traverse live state);
- a call resolved to project code is not the builtin idiom.
"""

import textwrap
from pathlib import Path

from deixon_engine.confirm import _snapshot_call, _snapshot_severed, _Code
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _facts(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    ix = build_index(tmp_path)
    facts = concurrency_facts(ix)
    return _Code(ix, facts)


WAIT = "pkg.m.DFK.wait"
WIPE = "pkg.m.DFK.wipe"
TASKS = "pkg.m.DFK.tasks"


def _line(tmp_path: Path, needle: str) -> int:
    text = (tmp_path / "pkg" / "m.py").read_text()
    return next(i for i, line in enumerate(text.splitlines(), 1) if needle in line)


def _segs(code, q):
    lo, hi = code.lines_of(q)
    return [(q, lo, hi + 1)]


SNAP_SRC = """\
class DFK:
    def wait(self):
        task_records = list(self.tasks.values())
        for r in task_records:
            use(r)
    def wipe(self, tid):
        del self.tasks[tid]
"""


def test_list_snapshot_severs(tmp_path):
    code = _facts(tmp_path, SNAP_SRC)
    line = _line(tmp_path, "list(self.tasks")
    assert _snapshot_call(code, WAIT, line) == "list"
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is not None and TASKS in why and "cannot expose an interrupting write" in why, why


def test_copy_method_snapshot_severs(tmp_path):
    code = _facts(tmp_path, SNAP_SRC.replace("list(self.tasks.values())", "self.tasks.copy()"))
    line = _line(tmp_path, ".copy()")
    assert _snapshot_call(code, WAIT, line) == "self.tasks.copy"
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is not None, why


def test_dict_snapshot_severs(tmp_path):
    code = _facts(tmp_path, SNAP_SRC.replace("list(self.tasks.values())", "dict(self.tasks)"))
    line = _line(tmp_path, "dict(self.tasks)")
    assert _snapshot_call(code, WAIT, line) == "dict"
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is not None, why


def test_plain_read_keeps_the_pass(tmp_path):
    code = _facts(tmp_path, SNAP_SRC.replace("task_records = list(self.tasks.values())", "n = len(self.tasks)"))
    line = _line(tmp_path, "len(self.tasks)")
    assert _snapshot_call(code, WAIT, line) is None
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is None, why


def test_check_then_use_plain_load_keeps_the_pass(tmp_path):
    code = _facts(tmp_path, """\
class DFK:
    def check(self):
        t = self.tasks
        use(t)
    def wipe(self, tid):
        del self.tasks[tid]
""")
    line = _line(tmp_path, "t = self.tasks")
    why = _snapshot_severed(code, ("pkg.m.DFK.check", line), _segs(code, "pkg.m.DFK.check"),
                            [_segs(code, WIPE)])
    assert why is None, why


def test_pika_leg_keeps_the_pass(tmp_path):
    code = _facts(tmp_path, """\
class DFK:
    def publish(self):
        snap = list(self.tasks.values())
        self.ready = True
    def wipe(self, tid):
        if self.ready:
            del self.tasks[tid]
""")
    line = _line(tmp_path, "list(self.tasks")
    why = _snapshot_severed(code, ("pkg.m.DFK.publish", line), _segs(code, "pkg.m.DFK.publish"),
                            [_segs(code, WIPE)])
    assert why is None, why  # the interrupter reads what the paused thread wrote


def test_uninterfered_snapshot_keeps_the_pass(tmp_path):
    code = _facts(tmp_path, """\
class DFK:
    def wait(self):
        task_records = list(self.tasks.values())
        for r in task_records:
            use(r)
    def wipe(self, tid):
        del self.other[tid]
""")
    line = _line(tmp_path, "list(self.tasks")
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is None, why  # nothing the paused step read is written by the interrupter


def test_reversed_is_not_a_snapshot(tmp_path):
    code = _facts(tmp_path, SNAP_SRC.replace("list(self.tasks.values())", "reversed(self.tasks)"))
    line = _line(tmp_path, "reversed(self.tasks)")
    assert _snapshot_call(code, WAIT, line) is None
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is None, why


def test_iter_is_not_a_snapshot(tmp_path):
    code = _facts(tmp_path, SNAP_SRC.replace("list(self.tasks.values())", "iter(self.tasks)"))
    line = _line(tmp_path, "iter(self.tasks)")
    assert _snapshot_call(code, WAIT, line) is None


def test_project_resolved_copy_is_not_the_idiom(tmp_path):
    code = _facts(tmp_path, """\
class DFK:
    def copy(self, d):
        return d
    def wait(self):
        task_records = self.copy(self.tasks)
        for r in task_records:
            use(r)
    def wipe(self, tid):
        del self.tasks[tid]
""")
    line = _line(tmp_path, "self.copy(self.tasks)")
    assert _snapshot_call(code, WAIT, line) is None


def test_snapshot_on_another_line_does_not_fire(tmp_path):
    code = _facts(tmp_path, """\
class DFK:
    def wait(self):
        task_records = list(self.other.values())
        t = self.tasks
        use(task_records, t)
    def wipe(self, tid):
        del self.tasks[tid]
""")
    line = _line(tmp_path, "t = self.tasks")
    why = _snapshot_severed(code, (WAIT, line), _segs(code, WAIT), [_segs(code, WIPE)])
    assert why is None, why
