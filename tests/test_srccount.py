"""``index/srccount``: manifest-less source counts that dispatch a tree's language.

One pruned walk feeds every detector; hidden directories, ``node_modules`` and ``__pycache__`` never
vote, so a dependency checkout or virtualenv cannot decide a tree's language.
"""

from __future__ import annotations

from deixon_engine.index.srccount import source_counts


def _write(root, rel: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("")


def test_source_counts_dispatch_java_go_node_and_python(tmp_path):
    _write(tmp_path, "Main.java")
    _write(tmp_path, "main.go")
    _write(tmp_path, "app.js")
    _write(tmp_path, "util.ts")
    _write(tmp_path, "setup.py")
    # pruned: dependencies, bytecode caches and hidden directories never vote
    _write(tmp_path, "node_modules/dep/ignored.js")
    _write(tmp_path, "__pycache__/ignored.pyc")
    _write(tmp_path, ".hidden/skip.go")
    assert source_counts(tmp_path) == {"java": 1, "go": 1, "node": 2, "py": 1}


def test_an_empty_tree_counts_zero_everywhere(tmp_path):
    assert source_counts(tmp_path) == {"java": 0, "go": 0, "node": 0, "py": 0}
