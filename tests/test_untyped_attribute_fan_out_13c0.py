"""An attribute write on a receiver whose type is unknown fanned out.

A pool's ``Resource.acquire`` does ``R.release = release`` on ``R``, a local taken from the pool, whose class the code
index cannot tell; the concurrency facts matched every class with a ``.release`` attribute, and the Resource slice
skeleton declared one VARIABLE per match (~30), many named ``Channel_release``: invalid TLA+, deleted by hand in most
sessions. Now one site resolved to several classes is one item (``<function>:<receiver>.<attr>``), one
variable; two owners of one class name never share a variable name; and a skeleton that would declare a name twice
is refused, never emitted.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_sany
from deixon_engine.errors import Refusal
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import generate
from deixon_engine.tla.text import read_module

CHANNEL = "class Channel:\n    def __init__(self):\n        self.release = None\n"

RES = '''from . import memory, redis


class Resource:
    def __init__(self):
        self._dirty = set()

    def new(self, kind):
        if kind == 1:
            return redis.Channel()
        return memory.Channel()

    def acquire(self, kind):
        R = self.new(kind)
        self._dirty.add(R)

        def release():
            self.release(R)
        R.release = release
        return R

    def release(self, resource):
        self._dirty.discard(resource)

    def borrow(self):
        return self.acquire(1)
'''

SLICE = ["rpkg.res.Resource.acquire", "rpkg.res.Resource.release", "rpkg.res.Resource.borrow"]


@pytest.fixture
def pkg(tmp_path) -> Path:
    root = tmp_path / "r50"
    (root / "rpkg").mkdir(parents=True)
    (root / "rpkg" / "__init__.py").write_text("")
    (root / "rpkg" / "redis.py").write_text(CHANNEL)
    (root / "rpkg" / "memory.py").write_text(CHANNEL)
    (root / "rpkg" / "res.py").write_text(RES)
    return root


def _variables(text: str) -> list[str]:
    """The VARIABLES block's names in order, duplicates kept (read_module would fold them)."""
    block = text.split("\nVARIABLES\n", 1)[1].split("\n\n", 1)[0]
    return [ln.strip().rstrip(",") for ln in block.splitlines() if ln.strip() and not ln.strip().startswith("\\*")]


def _sany_ok(sk, tmp_path) -> bool:
    p = tmp_path / f"{sk.name}.tla"
    p.write_text(sk.text)
    return run_sany(p).ok


def test_an_untyped_receivers_attribute_is_one_variable_not_one_per_matching_class(pkg, tmp_path):
    # relevance: an item the code index cannot name is declared only when the slice's proposal names
    # it; otherwise it is one item under not_declared (test_not_declared_... below), never a variable per class
    item = "rpkg.res.Resource.acquire:R.release"
    # the tool result names the item in the lint-clean dot form
    dotted = "rpkg.res.Resource.acquire.R.release"
    plain = generate(build_index(pkg), ("rpkg",), functions=SLICE, module="Res")
    assert dotted in plain.slice["not_declared"] and dotted not in plain.slice["declared"]
    assert item not in plain.slice["not_declared"]
    assert not any(n.endswith("release") for n in _variables(plain.text))
    sk = generate(build_index(pkg), ("rpkg",), functions=SLICE, module="Res", state=[item])
    names = _variables(sk.text)
    assert len(names) == len(set(names)), names                    # unfixed: Channel_release twice
    assert "R_release" in names
    assert not any(n.endswith("Channel_release") for n in names), names
    assert dotted in sk.slice["declared"] and item not in sk.slice["declared"]
    assert sk.slice["untyped"][dotted] == ["rpkg.memory.Channel.release", "rpkg.redis.Channel.release"]
    assert not any(k.endswith("Channel.release") for k in sk.slice["declared"])
    assert "an object whose class the code index cannot tell (it matches 2 classes with a .release: " \
           "memory.Channel, redis.Channel)" in sk.text
    assert _sany_ok(sk, tmp_path)


def test_not_declared_an_untyped_write_is_one_item_named_for_the_agent(pkg):
    sk = generate(build_index(pkg), ("rpkg",), functions=["rpkg.res.Resource.acquire", "rpkg.res.Resource.release"],
                  module="Res2")
    nd = sk.slice["not_declared"]
    # the item reads in the dot form the VARIABLE lint accepts
    assert list(k for k in nd if "release" in k and "Resource.release" not in k) == \
        ["rpkg.res.Resource.acquire.R.release"], nd                 # unfixed: one row per Channel class
    assert "\\* not declared: rpkg.res.Resource.acquire.R.release (written by Resource.acquire; the attribute " \
           "release of R, an object whose class the code index cannot tell: it matches 2 classes with a .release, " \
           "so it is one item, not one per class)" in sk.text


def test_control_a_self_attribute_is_never_collapsed(pkg):
    # self._dirty is written on self (its class is known): declared under its own symbol, tagged @code
    sk = generate(build_index(pkg), ("rpkg",), functions=SLICE, module="Res")
    mod = read_module(sk.text)
    assert mod.declaration_tags["dirty"][1].code == ["rpkg.res.Resource._dirty"]


def test_two_owners_of_one_class_name_get_distinct_variable_names(pkg, tmp_path):
    # both Channel.release items declared (the slice's state): unfixed, both were Channel_release
    sk = generate(build_index(pkg), ("rpkg",), functions=["rpkg.res.Resource.release"], module="Two",
                  state=["rpkg.redis.Channel.release", "rpkg.memory.Channel.release"])
    names = _variables(sk.text)
    assert len(names) == len(set(names)), names
    assert {"memory_Channel_release", "redis_Channel_release"} <= set(names), names
    assert _sany_ok(sk, tmp_path)


def test_a_skeleton_declaring_one_name_twice_is_refused():
    from deixon_engine.skeleton.tla import _require_unique
    with pytest.raises(Refusal, match="Channel_release more than once"):
        _require_unique([("Channel_release", ""), ("pc", ""), ("Channel_release", "")], [("Threads", "")])
    with pytest.raises(Refusal, match="Threads more than once"):
        _require_unique([("Threads", "")], [("Threads", "")])
    _require_unique([("a", ""), ("b", "")], [("Threads", "")])       # control: distinct names pass
