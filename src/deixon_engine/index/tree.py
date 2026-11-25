"""The index of any tree, Java, Go, Node or Python, for the tools that take a tree and build its index
themselves (``review``, ``gate``, the guard). A Java tree's index comes from the extractor (``index.java``); a Go
tree's from its extractor (``index.go``); a Node tree's from ``index.node``; any other tree's from
``index.python``. Dispatch order java > go > node > python."""

from __future__ import annotations

from pathlib import Path


def tree_inputs(root: str | Path):
    """The extractor inputs (index, facts, patterns, census) of a Java, Go or Node tree, else None."""
    from .go import go_inputs, is_go_tree
    from .java import is_java_tree, java_inputs
    from .node import is_node_tree, node_inputs
    if is_java_tree(root):
        return java_inputs(root)
    if is_go_tree(root):
        return go_inputs(root)
    return node_inputs(root) if is_node_tree(root) else None


def tree_index(root: str | Path, java=None):
    """The tree's index: ``java``'s (``tree_inputs``) when given, else the Java index of a Java tree, else Python's."""
    from .python import build_index
    java = java if java is not None else tree_inputs(root)
    return java.index if java is not None else build_index(root)
