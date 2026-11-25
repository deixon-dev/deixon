"""``@at`` locations in Java files (``trace/points.resolve_point``).

``within`` is found with ``index/java_ranges`` (no Java parser), comments and literals are skipped, and overloads
that share a name are told apart by place, as Python's ``Name.2``."""
import pytest

from deixon_engine.trace.points import PointError, resolve_point

SRC = """package p;

public class Lock {
    // x = 1; in a comment
    private int x;

    public void acquire() {
        x = 1;
    }

    public void acquire(int n) {
        x = n;
        x = 1;
    }

    public static class Inner {
        int y;

        void run() {
            y = 1;
        }
    }
}
"""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Lock.java").write_text(SRC)
    return tmp_path


def test_within_a_method_by_its_full_or_short_name(root):
    assert resolve_point(root, "src/Lock.java", "y = 1;", within="p.Lock.Inner.run") == 20
    assert resolve_point(root, "src/Lock.java", "y = 1;", within="Inner.run") == 20


def test_a_comment_never_matches(root):
    with pytest.raises(PointError, match="ambiguous"):
        resolve_point(root, "src/Lock.java", "x = 1;")          # two code lines, the comment not counted
    assert resolve_point(root, "src/Lock.java", "x = 1;", occurrence=1) == 8


def test_overloads_are_told_apart_by_place(root):
    with pytest.raises(PointError, match="2 definitions"):
        resolve_point(root, "src/Lock.java", "x = 1;", within="Lock.acquire")
    assert resolve_point(root, "src/Lock.java", "x = 1;", within="Lock.acquire.2") == 13
    assert resolve_point(root, "src/Lock.java", "x = n;", within="Lock.acquire") == 12


def test_the_span_picker_and_hit_finder_refuse_directly():
    # the helpers resolve_point shares between Python and Java, each refusing on its own
    from deixon_engine.trace.points import _one_hit, _pick_span
    with pytest.raises(PointError, match="asks for definition 3"):
        _pick_span([(1, 2), (4, 5)], 3, "f", "f.3", "a.java", "x", ["x"] * 5)
    with pytest.raises(PointError, match="ambiguous"):
        _one_hit([1, 2], (1, 2), ["x", "x"], ["x", "x"], "x", "a.java", None)
