"""A method defined twice in one class can be addressed.

A pool module (``kombu/resource.py`` in the fixture below) defines ``Resource.acquire`` and ``Resource.release`` again under
``if os.environ.get('KOMBU_DEBUG_POOL'):``. ``@at ... within Resource.acquire`` was refused ("2 definitions ...;
qualify it further", with no way to), and the index kept only the debug ``acquire``, so its local ``R`` was
unknown to ``@code``. Now ``within`` names the one definition whose lines hold the fragment, a trailing number
(``Resource.release.2``) picks a definition by its place in the file, and the members of every definition are
recorded under the shared name.
"""
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.trace.points import PointError, resolve_point
from deixon_engine.trace.tags import parse_at

RESOURCE = '''import os


class Resource:
    def acquire(self, block=False, timeout=None):
        R = self._resource.get(block=block)
        R = self.prepare(R)

        def release():
            self.release(R)
        R.release = release
        return R

    def release(self, resource):
        self._dirty.discard(resource)
        self._resource.put_nowait(resource)

    if os.environ.get('KOMBU_DEBUG_POOL'):
        _orig_acquire = acquire
        _orig_release = release

        def acquire(self, *args, **kwargs):
            r = self._orig_acquire(*args, **kwargs)
            self._next_resource_id += 1
            return r

        def release(self, resource):
            self._dirty.discard(resource)
            return self._orig_release(resource)
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "kombu").mkdir()
    (tmp_path / "kombu" / "__init__.py").write_text("")
    (tmp_path / "kombu" / "resource.py").write_text(RESOURCE)
    return tmp_path


def _line(text: str) -> int:
    return next(i for i, line in enumerate(RESOURCE.splitlines(), 1) if text in line)


def test_within_a_repeated_name_finds_the_definition_holding_the_fragment(root):
    f = "kombu/resource.py"
    assert resolve_point(root, f, "R = self._resource.get", within="Resource.acquire") == _line("R = self._resource.get")
    assert resolve_point(root, f, "self._next_resource_id += 1", within="kombu.resource.Resource.acquire") == \
        _line("self._next_resource_id += 1")
    assert resolve_point(root, f, "put_nowait", within="Resource.release") == _line("put_nowait")


def test_a_fragment_in_several_definitions_names_one_by_number(root):
    f = "kombu/resource.py"
    with pytest.raises(PointError) as e:
        resolve_point(root, f, "self._dirty.discard(resource)", within="Resource.release")
    msg = str(e.value)
    assert "2 definitions named 'Resource.release'" in msg and "Resource.release.2 (lines" in msg
    hits = [i for i, line in enumerate(RESOURCE.splitlines(), 1) if "self._dirty.discard(resource)" in line]
    assert resolve_point(root, f, "self._dirty.discard(resource)", within="Resource.release.1") == hits[0]
    assert resolve_point(root, f, "self._dirty.discard(resource)", within="Resource.release.2") == hits[1]
    assert resolve_point(root, f, "self._dirty.discard(resource)", within="Resource.release#2") == hits[1]
    assert resolve_point(root, f, "self._dirty.discard(resource)",
                         within="kombu.resource.Resource.release.2") == hits[1]
    with pytest.raises(PointError, match="asks for definition 3 of 'Resource.release'"):
        resolve_point(root, f, "self._dirty.discard(resource)", within="Resource.release.3")
    with pytest.raises(PointError, match="none of them contain"):
        resolve_point(root, f, "no such text", within="Resource.release")


def test_the_numbered_within_parses_in_an_at_tag():
    at = parse_at("kombu/resource.py: self._dirty.discard(resource) within Resource.release.2")
    assert (at.fragment, at.within, at.error) == ("self._dirty.discard(resource)", "Resource.release.2", None)


def test_locals_of_every_definition_are_members(root):
    m = build_index(root).members()
    for local in ("R", "block", "timeout", "r", "args", "kwargs"):
        assert f"kombu.resource.Resource.acquire.{local}" in m, local
    assert m["kombu.resource.Resource.acquire.R"].kind == "local"
    assert "kombu.resource.Resource.release.resource" in m
