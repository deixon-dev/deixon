"""Skeleton side: class attributes were tagged "per instance".

A transport's ``Channel._queue_cache``, ``_stop_extender``, ``_n_channels`` and ``_unacked_extender`` are assigned
in the class body and mutated through ``self.X[...]`` / ``self.X.set()`` (or rebound on the class), so every
Channel in the process shares them; the slice skeleton said "per instance". Now an attribute assigned in the class
body and never rebound on an instance is tagged "per class: shared by every instance in the process", and the
skeleton reports it under ``class_level`` (``class_level`` / ``class_level_attributes`` are the helpers a
confirmation's sharing question can use). Controls: a class-body default an instance rebinds (``closed = False``
then ``self.closed = True``), one a subclass rebinds, and plain ``__init__`` state stay per instance.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import generate

BASE = '''class Base:
    closed = False

    def close(self):
        self.closed = True
'''

GC = '''import threading

from .base import Base


class Counter:
    def __init__(self):
        self.n = 0

    def inc(self):
        self.n += 1
        return self.n


class Channel(Base):
    _unacked_extender: threading.Thread = None
    _stop_extender = threading.Event()
    _n_channels = Counter()
    _queue_cache: dict = {}
    _mode = "a"

    def __init__(self):
        self._tmp = set()
        if self._n_channels.inc() == 1:
            Channel._unacked_extender = threading.Thread(target=self._extend)
            self._stop_extender.clear()

    def bind(self, queue):
        self._queue_cache[queue] = object()
        self._tmp.add(queue)
        self._mode = "b"
        self.closed = False

    def delete(self, queue):
        self._queue_cache.pop(queue, None)
        self._tmp.discard(queue)
        self._mode = "c"
        self._stop_extender.set()

    def _extend(self):
        while not self._stop_extender.wait(1):
            for q in self._queue_cache.values():
                pass


class Sub(Channel):
    def rebind(self):
        self._queue_cache = {}
'''

SLICE = ["gpkg.gc.Channel.bind", "gpkg.gc.Channel.delete"]


@pytest.fixture
def pkg(tmp_path) -> Path:
    root = tmp_path / "r52"
    (root / "gpkg").mkdir(parents=True)
    (root / "gpkg" / "__init__.py").write_text("")
    (root / "gpkg" / "base.py").write_text(BASE)
    (root / "gpkg" / "gc.py").write_text(GC.replace("class Sub(Channel):", "class Sub(Channel):  # noqa"))
    return root


def _notes(text: str) -> dict[str, str]:
    """variable -> its comment lines joined."""
    block = text.split("\nVARIABLES\n", 1)[1].split("\n\n", 1)[0]
    out, pending = {}, []
    for ln in block.splitlines():
        s = ln.strip()
        if s.startswith("\\*"):
            pending.append(s)
        elif s:
            out[s.rstrip(",")] = "\n".join(pending)
            pending = []
    return out


def _gc_without_sub(root: Path) -> None:
    (root / "gpkg" / "gc.py").write_text(GC.split("\n\nclass Sub(Channel):")[0] + "\n")


SHARED = "per class: shared by every instance in the process"


def test_class_body_state_mutated_in_place_is_tagged_per_class(pkg):
    _gc_without_sub(pkg)
    sk = generate(build_index(pkg), ("gpkg",), functions=SLICE, module="Gc",
                  state=["gpkg.gc.Channel._queue_cache", "gpkg.gc.Channel._stop_extender"])
    notes = _notes(sk.text)
    assert SHARED in notes["queue_cache"], notes["queue_cache"]          # unfixed: "per instance; ..."
    assert SHARED in notes["stop_extender"], notes["stop_extender"]
    assert "assigned in the class body of Channel and never rebound on an instance" in notes["queue_cache"]
    assert set(sk.slice["class_level"]) == {"gpkg.gc.Channel._queue_cache", "gpkg.gc.Channel._stop_extender"}


def test_control_instance_state_and_rebound_class_defaults_stay_per_instance(pkg):
    _gc_without_sub(pkg)
    sk = generate(build_index(pkg), ("gpkg",), functions=SLICE, module="Gc",
                  state=["gpkg.gc.Channel._tmp", "gpkg.gc.Channel._mode", "gpkg.base.Base.closed"])
    notes = _notes(sk.text)
    for v in ("tmp", "mode", "closed"):            # __init__ state; self._mode = "b"; self.closed = True
        assert notes[v].splitlines()[2].startswith("\\* per instance"), (v, notes[v])
        assert SHARED not in notes[v]
    assert not set(sk.slice.get("class_level") or {}) & {"gpkg.gc.Channel._tmp", "gpkg.gc.Channel._mode",
                                                         "gpkg.base.Base.closed"}


def test_the_helper_reads_class_rebinding_and_subclass_rebinding(pkg):
    from deixon_engine.skeleton.tla import class_level, class_level_attributes
    index = build_index(pkg)
    attrs = class_level_attributes(index, "gpkg.gc.Channel")
    # Channel._unacked_extender = Thread(...) rebinds it on the class: still one value for every Channel
    assert {"_unacked_extender", "_stop_extender", "_n_channels"} <= set(attrs)
    # Sub rebinds self._queue_cache: an instance may hold its own, so it is not one shared value
    assert "_queue_cache" not in attrs
    assert "_mode" not in attrs                                  # rebound on self in bind
    assert class_level(index, "gpkg.gc.Channel._n_channels")
    assert class_level(index, "gpkg.gc.Sub._stop_extender")     # inherited from Channel's body
    assert class_level(index, "gpkg.base.Base.closed") is None  # rebound on self in close
    assert class_level(index, "gpkg.gc.Channel._tmp") is None   # __init__ state
