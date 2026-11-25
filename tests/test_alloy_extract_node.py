"""Tree-sitter extraction for JavaScript/TypeScript (needs the grammars)."""

import shutil
from pathlib import Path

import pytest

ts_js = pytest.importorskip("tree_sitter_javascript", reason="needs tree-sitter-javascript")
ts_ts = pytest.importorskip("tree_sitter_typescript", reason="needs tree-sitter-typescript")

from deixon_engine.skeleton.extract_ts import (
    available, extract_js_method, grammar_for_suffix, verify_ts,
)

FIX = Path(__file__).parent / "fixtures" / "node" / "extract"

F = {"items": "set Elem", "by_id": "Elem -> lone Elem", "n": "Int"}

JS = b"""
class Bag {
    constructor() { this.items = []; this.n = 0; }
    add(x) { this.items.push(x); }
    guarded(x) { if (x == null) { return; } this.items.push(x); }
    has(x) { return this.items.includes(x); }
    bump(by) { this.n += by; }
    tick() { this.n++; }
    late(by = 1) { this.n += by; }
    clear() { this.items = []; }
    opt(x) { this.items?.push(x); }
    loop() { for (const s of this.items) { console.log(s); } }
}
"""

TS = b"""
export class TBag {
    private items: string[] = [];
    private n: number = 0;
    add(x: string): void { this.items.push(x); }
    has(x: string): boolean { return this.items.includes(x); }
    bump(by: number): void { this.n += by; }
    read(): boolean { return this.n > 0; }
    clear(): void { this.items = []; }
    late(by: number = 1): void { this.n += by; }
}
"""


def test_available_agrees_with_imports():
    assert available("javascript") and available("typescript") and available("tsx")


def test_grammar_for_suffix():
    assert grammar_for_suffix("bag.js") == "javascript"
    assert grammar_for_suffix("a.mjs") == "javascript"
    assert grammar_for_suffix("t.ts") == "typescript"
    assert grammar_for_suffix("v.tsx") == "tsx"
    assert grammar_for_suffix("w.jsx") == "tsx"
    assert grammar_for_suffix("Main.java") is None


def test_js_ops_guards_and_fence():
    add = extract_js_method(JS, "javascript", "Bag", "add", F)
    assert add.kind == "op" and add.params == [("x", "Elem")]
    assert add.lines == ["s2.items = s.items + x"]
    assert add.touched == {"items"}
    assert verify_ts(JS, "javascript", "Bag", "add", add) is None
    gd = extract_js_method(JS, "javascript", "Bag", "guarded", F)
    assert gd.lines == ["s2.items = s.items + x"]   # the null check is vacuous
    g = extract_js_method(JS, "javascript", "Bag", "has", F)
    assert (g.kind, g.lines) == ("guard", ["x in s.items"])
    assert extract_js_method(JS, "javascript", "Bag", "bump", F).lines == ["s2.n = plus[s.n, by]"]
    assert extract_js_method(JS, "javascript", "Bag", "tick", F).lines == ["s2.n = plus[s.n, 1]"]
    assert extract_js_method(JS, "javascript", "Bag", "late", F) is None    # defaults out
    assert extract_js_method(JS, "javascript", "Bag", "clear", F) is None   # rebind out
    assert extract_js_method(JS, "javascript", "Bag", "opt", F) is None     # ?. out
    assert extract_js_method(JS, "javascript", "Bag", "loop", F) is None
    assert extract_js_method(JS, "javascript", "Bag", "missing", F) is None


def test_js_map_subscript_and_delete():
    src = (b"class M { put(k, v) { this.by_id[k] = v; } "
           b"drop(k) { delete this.by_id[k]; } "
           b"get(k) { return this.by_id[k]; } }")
    put = extract_js_method(src, "javascript", "M", "put", F)
    assert put.lines == ["s2.by_id = s.by_id ++ k -> v"]
    assert put.params == [("k", "Elem"), ("v", "Elem")]
    assert extract_js_method(src, "javascript", "M", "drop", F).lines == [
        "s2.by_id = s.by_id - (k <: s.by_id)"]
    assert extract_js_method(src, "javascript", "M", "get", F) is None   # non-bool return


def test_ts_ops_guards_and_fence():
    add = extract_js_method(TS, "typescript", "TBag", "add", F)
    assert add.kind == "op" and add.lines == ["s2.items = s.items + x"]
    assert verify_ts(TS, "typescript", "TBag", "add", add) is None
    assert extract_js_method(TS, "typescript", "TBag", "has", F).lines == ["x in s.items"]
    assert extract_js_method(TS, "typescript", "TBag", "bump", F).lines == ["s2.n = plus[s.n, by]"]
    assert extract_js_method(TS, "typescript", "TBag", "read", F).lines == ["s.n > 0"]
    assert extract_js_method(TS, "typescript", "TBag", "clear", F) is None
    assert extract_js_method(TS, "typescript", "TBag", "late", F) is None


def test_verify_catches_mismatches():
    ex = extract_js_method(JS, "javascript", "Bag", "add", F)
    ex.touched.add("nope")
    assert "nope" in verify_ts(JS, "javascript", "Bag", "add", ex)
    ex = extract_js_method(JS, "javascript", "Bag", "add", F)
    ex.params.append(("ghost", "Elem"))
    assert "ghost" in (verify_ts(JS, "javascript", "Bag", "add", ex) or "")


def test_generate_carries_extracted_js_bodies(tmp_path, monkeypatch):
    from deixon_engine.index.node import extract, node_inputs
    from deixon_engine.skeleton.alloy import generate
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "extract"
    shutil.copytree(FIX, root)
    inp = node_inputs(root)
    sk = generate(inp.index, "bag.Bag", pattern="consistency-coherence", raw=extract(root))
    assert sk.elements["extracted"] == ["add"]
    assert sk.elements["guards"] == ["has"]
    assert "s2.items = s.items + x" in sk.text
    assert "pred has[s: State" in sk.text


def test_generate_carries_extracted_ts_bodies(tmp_path, monkeypatch):
    from deixon_engine.index.node import extract, node_inputs
    from deixon_engine.skeleton.alloy import generate
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "extract"
    shutil.copytree(FIX, root)
    inp = node_inputs(root)
    sk = generate(inp.index, "tbag.TBag", pattern="consistency-coherence", raw=extract(root))
    assert sk.elements["extracted"] == ["add", "bump"]
    assert sk.elements["guards"] == ["has", "read"]
    assert "s2.n = plus[s.n, by]" in sk.text


def _node_generate(tmp_path, monkeypatch, class_ref):
    from deixon_engine.index.node import extract, node_inputs
    from deixon_engine.skeleton.alloy import generate
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "extract"
    shutil.copytree(FIX, root)
    inp = node_inputs(root)
    return generate(inp.index, class_ref, pattern="consistency-coherence", raw=extract(root))


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_private_names_are_omitted_and_the_skeleton_parses(tmp_path, monkeypatch):
    from deixon_engine.checker.alloy import run_alloy_text
    sk = _node_generate(tmp_path, monkeypatch, "priv.Vault")
    assert sk.elements["fields"] == ["items"]
    assert "#hidden" not in sk.elements["operations"]
    assert any("#vault" in n for n in sk.skipped)
    code = "\n".join(l for l in sk.text.splitlines() if not l.startswith("--"))
    assert "#" not in code
    run = run_alloy_text(sk.text, timeout=180)
    assert not run.timed_out and all(c.error is None for c in run.commands)


def test_all_private_state_refuses_with_the_note(tmp_path, monkeypatch):
    from deixon_engine.errors import Refusal
    with pytest.raises(Refusal) as ei:
        _node_generate(tmp_path, monkeypatch, "tempty.TEmpty")
    assert "#x" in str(ei.value)
