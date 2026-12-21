"""Lake's file hash, pinned: recorded pairs plus live toolchain agreement.

The pairs below are real ``.trace`` hashes (4.36.0 toolchain) for exact
input bytes — if Lake ever changes its hash, these fail loudly here
instead of silently passing or refusing every tree.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

# (input bytes, recorded trace hash): empty, comment-only, no-trailing-newline,
# single newline, CRLF (normalized) and lone CR (preserved)
PAIRS = [
    (b"", "21c42906adea99f5"),
    (b"--\n", "1650cd7166359ab2"),
    (b"--a\n", "2d5c0f4b9d620f88"),
    (b"--ab\n", "55e3fe296086b6a7"),
    (b"--a", "289b7416eabef28d"),
    (b"\n", "41d9af0df83e2eee"),
    (b"--x\r\ndef cr : Nat := 1\r\n", "9085696d19285a91"),
    (b"--y\rdef lf : Nat := 2\n", "fe15ad99e0886ff8"),
]


@pytest.mark.parametrize("data, want", PAIRS)
def test_recorded_pairs(data, want):
    from deixon_engine.index.lean_hash import file_hash
    assert file_hash(data) == want


@pytest.mark.parametrize("data, want", [
    # Lean `hash` of `String.toUTF8` of these, printed by the 4.36
    # toolchain: the source_hashes convention (exact bytes)
    (b"", 9877294847684254529),
    (b"\n", 12725806677685968135),
    (b"--a\n", 15091791436449453859),
    (b"--x\r\ndef cr : Nat := 1\r\n", 7698927731127862336),
])
def test_source_hash_int_matches_the_toolchain(data, want):
    from deixon_engine.index.lean_hash import source_hash_int
    assert source_hash_int(data) == want


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_agrees_with_the_real_toolchain():
    import json

    from deixon_engine.index import lean
    from deixon_engine.index.lean_hash import file_hash
    fix = Path(__file__).parent / "fixtures" / "lean" / "confirm"
    lean._ensure_build(fix)
    trace = json.loads((fix / ".lake" / "build" / "lib" / "lean" / "Confirm.trace").read_text())
    seen = []

    def walk(x):
        if (isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
                and x[0].endswith("Confirm.lean") and isinstance(x[1], str)):
            seen.append(x[1])
        elif isinstance(x, list):
            for y in x:
                walk(y)

    walk(trace["inputs"])
    assert len(seen) == 1
    assert file_hash((fix / "Confirm.lean").read_bytes()) == seen[0]


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_import_hash_matches_live_artifacts(tmp_path):
    import json

    from deixon_engine.index import lean
    from deixon_engine.index.lean_hash import file_hash, import_hash
    (tmp_path / "Base.lean").write_text("def baseNum : Nat := 1\n")
    (tmp_path / "Top.lean").write_text("import Base\n\ndef topNum : Nat := baseNum + 1\n")
    (tmp_path / "lakefile.lean").write_text(
        'import Lake\nopen Lake DSL\n\npackage tiny where\n  version := v!"0.1.0"\n\n'
        '@[default_target]\nlean_lib Base where\n\n@[default_target]\nlean_lib Top where\n')
    (tmp_path / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    lean._ensure_build(tmp_path)
    lib = tmp_path / ".lake" / "build" / "lib" / "lean"
    top = json.loads((lib / "Top.trace").read_text())
    rec = None

    def walk(x):
        nonlocal rec
        if isinstance(x, list) and len(x) == 2 and x[0] == "Base:importAllArts":
            rec = x[1]
        elif isinstance(x, list):
            for y in x:
                walk(y)

    walk(top["inputs"])
    assert rec is not None
    assert import_hash((lib / "Base.olean").read_bytes()) == rec
    # and the output hashes are plain content hashes of the artifacts
    base = json.loads((lib / "Base.trace").read_text())
    assert base["outputs"]["o"] == [file_hash((lib / "Base.olean").read_bytes()) + ".olean"]


def test_the_hash_is_deterministic_for_the_same_facts():
    """``index/lean_hash`` is a pure function of its bytes: no refusal branch, so determinism is the pin."""
    from deixon_engine.index.lean_hash import file_hash, file_hash_int, import_hash, source_hash_int
    for data in (b"", b"--a\n", b"--x\r\ndef cr : Nat := 1\r\n", b"\x00\xffole"):
        assert file_hash(data) == file_hash(data)
        assert file_hash_int(data) == file_hash_int(data)
        assert source_hash_int(data) == source_hash_int(data)
    assert import_hash(b"olean-bytes") == import_hash(b"olean-bytes")


def test_the_hash_distinguishes_different_facts():
    """Different input bytes give different hashes (the whole point of a source-identity hash)."""
    from deixon_engine.index.lean_hash import file_hash, file_hash_int, source_hash_int
    assert file_hash(b"--a\n") != file_hash(b"--ab\n")
    assert file_hash_int(b"--a\n") != file_hash_int(b"--ab\n")
    assert source_hash_int(b"--a\n") != source_hash_int(b"--ab\n")
    assert file_hash(b"") != file_hash(b"\n")
