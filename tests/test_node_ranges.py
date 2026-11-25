"""Func ranges for history and labels (tree-sitter on text, same collection as the extractor)."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.index.node_extract import extract_tree
from deixon_engine.index.node_ranges import node_ranges

FIX = Path(__file__).parent / "fixtures" / "node"


def test_ranges_name_every_function_relative_to_the_module():
    src = (FIX / "access" / "loads.js").read_text()
    assert node_ranges(src, ".js") == [(4, 4, "$init$1"), (7, 18, "readAll"),
                                      (20, 20, "Slots.constructor"), (21, 21, "Slots.put"),
                                      (22, 22, "Slots.get")]


def test_ranges_cover_ts_classes_and_functions():
    src = (FIX / "classes" / "counter.ts").read_text()
    names = [n for _, _, n in node_ranges(src, ".ts")]
    assert names == ["Counter.constructor", "Counter.bump", "Counter.read", "NamedCounter.attach",
                     "NamedCounter.bump", "makeCounter"]


def test_ranges_join_extractor_q_names_on_every_fixture():
    for area in ["commonjs", "esm", "workers", "async", "cluster", "classes", "package", "access"]:
        raw = extract_tree(FIX / area)
        current = {f["q"] for f in raw["functions"]}
        for f in raw["files"]:
            mod = f["path"].rsplit(".", 1)[0].replace("/", ".")
            src = (FIX / area / f["path"]).read_text(errors="replace")
            for _, _, name in node_ranges(src, "." + f["path"].rsplit(".", 1)[-1]):
                assert f"{mod}.{name}" in current, (area, f["path"], name)


def test_ranges_cover_every_non_init_function():
    raw = extract_tree(FIX / "access")
    current = {f["q"] for f in raw["functions"] if not f["q"].endswith(".$init")}
    src = (FIX / "access" / "loads.js").read_text()
    assert {f"loads.{n}" for _, _, n in node_ranges(src, ".js")} == current


def test_ranges_never_fail():
    assert node_ranges("function f( {", ".js") == []
    assert node_ranges("const x = 1;", ".py") == []
    assert node_ranges("", ".ts") == []
