"""Tree-sitter extraction for Java/Go (needs the grammar packages)."""

import shutil

import pytest

ts_java = pytest.importorskip("tree_sitter_java", reason="needs tree-sitter-java")
ts_go = pytest.importorskip("tree_sitter_go", reason="needs tree-sitter-go")

from deixon_engine.skeleton.extract_ts import available, extract_go_method, extract_java_method, verify_ts

F = {"items": "set Elem", "by_id": "Elem -> lone Elem", "n": "Int"}

JAVA = b"""
class Bag {
    private java.util.Set<String> items = new java.util.HashSet<>();
    private int n = 0;
    public void add(String x) {
        if (x == null) {
            return;
        }
        this.items.add(x);
        this.n = this.n + 1;
    }
    public boolean isEmpty() {
        return this.items.isEmpty();
    }
    public void loop() {
        for (String s : items) { System.out.println(s); }
    }
}
"""

GO = b"""
package pkg
type Bag struct {
	items []string
	n     int
}
func (b *Bag) Add(x string) {
	b.items = append(b.items, x)
	b.n++
}
func (b *Bag) Take() {
	if b.n == 0 {
		return
	}
	b.n--
}
func (b *Bag) Size() int {
	return b.n
}
func (b *Bag) Loop() {
	for _, v := range b.items {
		println(v)
	}
}
"""


def test_available_agrees_with_imports():
    assert available("java") and available("go") and not available("node")


def test_java_ops_guards_and_fence():
    add = extract_java_method(JAVA, "Bag", "add", F)
    assert add.kind == "op" and add.params == [("x", "Elem")]
    assert add.lines == ["s2.items = s.items + x", "s2.n = plus[s.n, 1]"]
    assert add.touched == {"items", "n"}
    assert verify_ts(JAVA, "java", "Bag", "add", add) is None
    g = extract_java_method(JAVA, "Bag", "isEmpty", F)
    assert (g.kind, g.lines) == ("guard", ["no s.items"])
    assert extract_java_method(JAVA, "Bag", "loop", F) is None
    assert extract_java_method(JAVA, "Bag", "missing", F) is None


def test_java_map_and_guards():
    src = (b"class M { public void put(String k, String v) { this.by_id.put(k, v); } "
           b"public boolean has(String k) { return this.by_id.containsKey(k); } "
           b"public int get(String k) { return 0; } }")
    put = extract_java_method(src, "M", "put", F)
    assert put.lines == ["s2.by_id = s.by_id ++ k -> v"]
    assert put.params == [("k", "Elem"), ("v", "Elem")]
    has = extract_java_method(src, "M", "has", F)
    assert has.lines == ["some k.(s.by_id)"]


def test_go_ops_guards_and_fence():
    add = extract_go_method(GO, "Bag", "Add", F)
    assert add.kind == "op" and add.params == [("x", "Elem")]
    assert add.lines == ["s2.items = s.items + x", "s2.n = plus[s.n, 1]"]
    assert verify_ts(GO, "go", "Bag", "Add", add) is None
    take = extract_go_method(GO, "Bag", "Take", F)
    assert take.lines == ["(not (s.n = 0))", "s2.n = minus[s.n, 1]"]
    assert extract_go_method(GO, "Bag", "Size", F) is None
    assert extract_go_method(GO, "Bag", "Loop", F) is None
    assert extract_go_method(GO, "Other", "Add", F) is None


def test_go_map_delete_and_nil():
    src = (b"package p\nfunc (b *M) drop(k string) { delete(b.by_id, k) }\n"
           b"func (b *M) clear() { b.by_id = nil }\n")
    assert extract_go_method(src, "M", "drop", F).lines == ["s2.by_id = s.by_id - (k <: s.by_id)"]
    assert extract_go_method(src, "M", "clear", F).lines == ["no s2.by_id"]


def test_verify_catches_mismatches():
    ex = extract_java_method(JAVA, "Bag", "add", F)
    ex.touched.add("nope")
    assert "nope" in verify_ts(JAVA, "java", "Bag", "add", ex)
    ex = extract_java_method(JAVA, "Bag", "add", F)
    ex.params.append(("ghost", "Elem"))
    assert "ghost" in (verify_ts(JAVA, "java", "Bag", "add", ex) or "")


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_generate_carries_extracted_java_bodies(tmp_path):
    from deixon_engine.index.java import extract, java_inputs
    from deixon_engine.skeleton.alloy import generate
    d = tmp_path / "src" / "main" / "java" / "al"
    d.mkdir(parents=True)
    (d / "Bag.java").write_text(
        "package al;\nimport java.util.HashSet;\nimport java.util.Set;\n"
        "public class Bag {\n"
        "    private Set<String> items = new HashSet<>();\n"
        "    private int n = 0;\n"
        "    public void add(String x) {\n"
        "        items.add(x);\n"
        "        n = n + 1;\n"
        "    }\n"
        "    public boolean isEmpty() {\n"
        "        return items.isEmpty();\n"
        "    }\n"
        "}\n")
    inp = java_inputs(tmp_path)
    sk = generate(inp.index, "al.Bag", pattern="consistency-coherence", raw=extract(tmp_path))
    assert "s2.items = s.items + x and s2.n = plus[s.n, 1]" in sk.text
    assert "pred isEmpty[s: State]" in sk.text


@pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")
def test_generate_carries_extracted_go_bodies(tmp_path):
    from deixon_engine.index.go import extract, go_inputs
    from deixon_engine.skeleton.alloy import generate
    (tmp_path / "go.mod").write_text("module example.com/bag\n\ngo 1.21\n")
    (tmp_path / "bag.go").write_text(
        "package pkg\n\ntype Bag struct {\n\titems []string\n\tn     int\n}\n\n"
        "func (b *Bag) Add(x string) {\n\tb.items = append(b.items, x)\n\tb.n++\n}\n")
    inp = go_inputs(tmp_path)
    sk = generate(inp.index, "Bag", pattern="consistency-coherence", raw=extract(tmp_path))
    assert "s2.items = s.items + x and s2.n = plus[s.n, 1]" in sk.text
