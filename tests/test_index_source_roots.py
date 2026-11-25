"""``src/`` is a source root only when it holds Python.

A polyglot monorepo with non-Python ``src/`` (C++/Java) and Python elsewhere
(C++ in ``src/``, Python in ``python/``, say) used to index 0 files.
"""

from deixon_engine.index.python import _source_roots, build_index


def _write(root, rel, text="x = 1\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_polyglot_src_without_python_falls_back_to_root(tmp_path):
    _write(tmp_path, "src/main.cc", "int main() { return 0; }\n")
    _write(tmp_path, "python/pkg/__init__.py", "")
    _write(tmp_path, "python/pkg/mod.py")
    assert _source_roots(tmp_path) == [tmp_path]
    index = build_index(tmp_path)
    assert "pkg" in index.modules or "python.pkg" in index.modules


def test_src_layout_with_python_still_prefers_src(tmp_path):
    _write(tmp_path, "src/pkg/__init__.py", "")
    _write(tmp_path, "src/pkg/mod.py")
    assert _source_roots(tmp_path) == [tmp_path / "src"]
    index = build_index(tmp_path)
    assert "pkg" in index.modules


def test_tree_without_src_indexes_root(tmp_path):
    _write(tmp_path, "pkg/__init__.py", "")
    _write(tmp_path, "pkg/mod.py")
    assert _source_roots(tmp_path) == [tmp_path]
    index = build_index(tmp_path)
    assert "pkg" in index.modules
