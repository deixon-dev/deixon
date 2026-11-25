"""Method line ranges of Java source for history (``index/java_ranges.py``)."""
from deixon_engine.index.java_ranges import java_ranges

SRC = '''package p;
/* a comment with { braces } */
public class A {
    private String s = "a { string";
    @SuppressWarnings("unchecked")
    public A(int x) {
        if (x > 0) { s = "}"; }
    }
    public void go() throws java.io.IOException {
        Runnable r = () -> { int y = 1; };
        char c = '{';
    }
    static class Inner {
        void run() {
            synchronized (this) {
            }
        }
    }
    interface I { void f(); }
}
class Other {
    void g() {
    }
}
'''


def test_methods_constructors_and_nested_types():
    assert java_ranges(SRC, "A") == [(5, 8, "<init>"), (9, 12, "go"), (14, 17, "Inner.run")]


def test_a_file_of_another_name_gives_nothing():
    assert java_ranges(SRC, "B") == []


def test_unbalanced_text_never_raises():
    assert isinstance(java_ranges("class A { void f() { \"unterminated\n }", "A"), list)
