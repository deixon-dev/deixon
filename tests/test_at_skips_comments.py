"""``@at`` fragment resolution skips comments.

A tag for ``self._cache.clear() within Manager._dispatcher`` also matched the neighbouring comment
("# Don't call self._cache.clear() from other threads"), forcing an ``occurrence 2`` workaround. The matcher now matches code only.
"""

import textwrap

import pytest

from deixon_engine.trace.points import PointError, resolve_point

MOD = """\
    class Manager:
        def _dispatcher(self, event):
            # Don't call self._cache.clear() from other threads,
            # this may interfere with cache rebuild.
            self._cache.clear()
            self._cache_needs_refresh = False  # self._cache.clear() must stay single

        def other(self):
            x = "# self._cache.clear() in a string is code, not a comment"
            return x
    """


def _root(tmp_path):
    (tmp_path / "m.py").write_text(textwrap.dedent(MOD))
    return tmp_path


def test_comment_quoting_the_fragment_is_skipped(tmp_path):
    root = _root(tmp_path)
    line = resolve_point(root, "m.py", "self._cache.clear()", within="Manager._dispatcher")
    assert MOD.splitlines()[line - 1].strip() == "self._cache.clear()"


def test_trailing_comment_does_not_force_occurrence(tmp_path):
    root = _root(tmp_path)
    # without the fix this is ambiguous (code line 5/7 in the module + trailing comment at the
    # refresh line); now the refresh line's comment text does not match.
    line = resolve_point(root, "m.py", "self._cache.clear()", within="Manager._dispatcher")
    assert "self._cache_needs_refresh" not in MOD.splitlines()[line - 1]


def test_hash_inside_a_string_still_matches(tmp_path):
    root = _root(tmp_path)
    line = resolve_point(root, "m.py", "# self._cache.clear() in a string", within="Manager.other")
    assert "x = " in MOD.splitlines()[line - 1]


def test_comment_only_match_is_refused_with_comment_lines(tmp_path):
    root = _root(tmp_path)
    with pytest.raises(PointError, match="only comments match"):
        resolve_point(root, "m.py", "interfere with cache rebuild", within="Manager._dispatcher")
