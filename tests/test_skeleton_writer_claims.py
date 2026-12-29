"""The skeleton's writer claims are verified against the code.

Three false claims users reported:
- ``Request.script_name`` "never rebound on an instance" (it is rebound at
  wsgi.py:102 through a local built by ``wrappers.Request(...)``);
- ``Manager.root`` "written by Manager.registerChild" (it only reads ``root``
  and writes ``self.root._ticks``);
- ``MemoryMonitor._start``/``stop`` as writers of ``Manager._running`` (they
  write a MemoryMonitor instance's own ``_running``; proposal #1 and the skeleton's
  ``not_declared`` both listed them).
"""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import class_level_attributes, slice_state

REQ = """\
class Request:
    script_name = ""

    def __init__(self, path):
        self.path = path


def handle(env):
    req = Request(env.get("PATH_INFO", ""))
    req.script_name = env.get("SCRIPT_NAME", "")
    return req
"""

REQ_CLEAN = """\
class Request:
    script_name = ""

    def __init__(self, path):
        self.path = path
"""

ROOT = """\
class Manager:
    def __init__(self):
        self.root = self
        self._ticks = 0

    def register(self):
        self.root = self

    def registerChild(self, component):
        self.components.add(component)
        self.root._ticks = self.root.getTicks()

    def getTicks(self):
        return self._ticks
"""

RUNNING = """\
class Manager:
    def __init__(self):
        self._running = False

    def run(self):
        self._running = True

    def stop(self):
        self._running = False


class Controller(Manager):
    pass


class MemoryMonitor(Controller):
    def _start(self):
        self._running = True

    def stop(self):
        self._running = False
"""


def _pkg(tmp_path: Path, src: str, name: str = "m"):
    root = tmp_path / "r112"
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / f"{name}.py").write_text(textwrap.dedent(src))
    return root


def test_rebound_through_a_constructed_local_is_not_class_level(tmp_path):
    index = build_index(_pkg(tmp_path, REQ))
    assert "script_name" not in class_level_attributes(index, "pkg.m.Request")


def test_control_an_unrebound_class_attribute_is_still_class_level(tmp_path):
    index = build_index(_pkg(tmp_path, REQ_CLEAN))
    assert "script_name" in class_level_attributes(index, "pkg.m.Request")


def test_attribute_of_attribute_store_is_not_a_write_of_the_inner_attribute(tmp_path):
    index = build_index(_pkg(tmp_path, ROOT))
    facts = concurrency_facts(index)
    sl = slice_state(index, ["pkg.m.Manager.registerChild"], None, facts)
    assert "pkg.m.Manager.registerChild" not in sl.not_declared.get("pkg.m.Manager.root", [])


def test_control_a_direct_store_is_still_a_write(tmp_path):
    index = build_index(_pkg(tmp_path, ROOT))
    facts = concurrency_facts(index)
    sl = slice_state(index, ["pkg.m.Manager.register"], None, facts)
    # the direct store is still a write of root ...
    assert sl.writers.get("pkg.m.Manager.root") == ["pkg.m.Manager.register"]
    # ... but root is declared now: the W2-06 gate holds a race candidate on it
    # (registerChild-read x register-write), so it leaves not_declared.
    assert sl.declared.get("pkg.m.Manager.root") == (
        "racing: written by Manager.register, and the concurrency facts hold a race candidate on it")
    assert "pkg.m.Manager.root" not in sl.not_declared


def test_subclass_own_attribute_write_is_not_a_write_of_the_base(tmp_path):
    index = build_index(_pkg(tmp_path, RUNNING))
    facts = concurrency_facts(index)
    chosen = ["pkg.m.Manager.run", "pkg.m.Manager.stop",
              "pkg.m.MemoryMonitor._start", "pkg.m.MemoryMonitor.stop"]
    sl = slice_state(index, chosen, ["pkg.m.Manager._running"], facts)
    assert sorted(sl.writers.get("pkg.m.Manager._running", [])) == [
        "pkg.m.Manager.run", "pkg.m.Manager.stop"]


RUNNING_THREAD = """\
import threading


class Manager:
    def __init__(self):
        self._running = False

    def run(self):
        self._running = True

    def stop(self):
        self._running = False


class Controller(Manager):
    pass


class MemoryMonitor(Controller):
    def __init__(self):
        super().__init__()
        self.t = threading.Thread(target=self._start)
        self.t.start()

    def _start(self):
        self._running = True

    def stop(self):
        self._running = False
"""


def test_proposals_list_only_the_base_writers(tmp_path):
    from deixon_engine.survey.slices import propose_slices
    root = _pkg(tmp_path, RUNNING_THREAD)
    index = build_index(root)
    facts = concurrency_facts(index)
    props = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    hits = [p for p in props if "pkg.m.Manager._running" in (p.writers or {})]
    assert len(hits) == 1
    assert hits[0].writers["pkg.m.Manager._running"] == ["pkg.m.Manager.run", "pkg.m.Manager.stop"]
