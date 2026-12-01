"""The Lean extractor over the committed fixture (product path: ``lean --run`` over a built tree).

Covers the raw document's shape, the trust inventory's plants, the race rows and sane
positions, and the no-build refusals (unbuilt, stale, foreign toolchain). Needs the Lean
toolchain (like the Go tests need Go); the fixtures build knowingly, the product never does.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"

pytestmark = pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                                reason="needs the Lean toolchain")


@pytest.fixture(scope="module")
def raw():
    from deixon_engine.index import lean
    lean._ensure_build(FIX)      # tests build fixtures knowingly; the product path never builds
    return lean.extract(FIX)


def test_is_lean_tree_needs_a_package():
    from deixon_engine.index.lean import is_lean_tree
    assert is_lean_tree(FIX)
    assert not is_lean_tree(FIX.parent)
    assert not is_lean_tree(Path(__file__).parent / "fixtures" / "go")


def test_toolchain_probes_are_cached_per_process():
    from deixon_engine.index import lean
    lean._toolchain.cache_clear()
    lean._lean_lib.cache_clear()
    lean._our_version.cache_clear()
    first, second = lean._toolchain(), lean._toolchain()
    assert first == second
    assert lean._toolchain.cache_info()[:2] == (1, 1)      # one probe, one hit
    assert lean._lean_lib(first) == lean._lean_lib(first)
    assert lean._lean_lib.cache_info()[:2] == (1, 1)
    assert lean._our_version() == lean._our_version()
    assert lean._our_version.cache_info()[:2] == (1, 1)


def test_doc_shape(raw):
    assert raw["dxfacts_raw"] == 1 and raw["language"] == "lean"
    fns = {f["q"]: f for f in raw["functions"]}
    assert {"Confirm.incr", "Confirm.readCounter", "Confirm.race"} <= set(fns)
    assert {c["name"] for c in raw["classes"]} >= {"Confirm.Acct", "Confirm.Ledger", "Confirm.Chain"}
    assert raw["files"] and all("error" in f for f in raw["files"])


def test_trust_inventory_plants(raw):
    t = raw["lean_trust"]
    assert t["sorry_direct"] == ["Confirm.badWF", "Confirm.badWF.eq_def", "Confirm.sorryNum"]
    assert t["sorry_trans"] == t["sorry_direct"]
    assert any(u["decl"] == "Confirm.usesAx" and u["axioms"] == ["Confirm.myAx"] for u in t["axioms"])
    assert "Confirm.unsafeWrite" in t["unsafe"]
    assert "Confirm.ploop" in t["partial"]
    assert t["native_lines"].get("Confirm.lean") == [37]
    assert "Confirm.wfLog" not in t["partial"]
    assert "Confirm.badWF" in t["sorry_trans"]
    ext = {e["decl"]: e for e in t["extern"]}
    assert ext["Confirm.goodExt"]["sym"] == "lean_confirm_good"
    assert ext["Confirm.arityExt"]["lean_arity"] == 2
    assert ext["Confirm.missingExt"]["sym"] == "lean_confirm_missing"


def test_race_rows(raw):
    fns = {f["q"]: f for f in raw["functions"]}
    acc = {(a["rw"], a["state"], a["op"]) for a in fns["Confirm.incr"]["accesses"]}
    assert ("read", "VAR(r)", "ST.Ref.get") in acc
    assert ("write", "VAR(r)", "ST.Ref.set") in acc
    assert [(a["rw"], a["state"]) for a in fns["Confirm.readCounter"]["accesses"]] == [("read", "VAR(r)")]
    assert len(raw["starts"]) == 1
    s = raw["starts"][0]
    assert (s["kind"], s["function"], s["targets"]) == ("thread", "Confirm.race", ["Confirm.incr"])


def test_join_rows(raw):
    fns = {f["q"]: f for f in raw["functions"]}
    joins = {(j["function"], j["text"], j["value"]) for j in raw["task_joins"]}
    assert joins == {("Confirm.race", "Task.get", "VAR(t)"),
                     ("Confirm.awaitTask", "Task.get", "VAR(t)"),
                     ("Confirm.waitTask", "IO.wait", "VAR(t)"),
                     ("Confirm.waitAnyTask", "IO.waitAny", "VAR(ts)"),
                     ("Confirm.waitRestTask", "IO.waitAny'", "VAR(ts)")}
    for j in raw["task_joins"]:
        assert j["file"] == "Confirm.lean" and j["line"] == fns[j["function"]]["start"]
    assert "Confirm.runAwait" not in {j["function"] for j in raw["task_joins"]}


def test_positions_point_into_the_fixture(raw):
    for f in raw["functions"]:
        if not f["file"]:
            continue
        p = FIX / f["file"]
        assert p.is_file()
        assert 1 <= f["start"] <= f["end"] <= len(p.read_text().splitlines())
    fns = {f["q"]: f for f in raw["functions"]}
    assert fns["Confirm.sorryNum"]["start"] == 11
    assert fns["Confirm.race"]["file"] == "Confirm.lean"


def test_inputs_and_race_proposal(raw):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.survey.slices import propose_slices
    inp = inputs_from_raw(raw, FIX)
    assert inp.language == "lean"
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk)
    race = [s for s in props if "VAR(r)" in (s.state or [])]
    assert len(race) == 1
    assert set(race[0].functions) >= {"Confirm.incr", "Confirm.readCounter"}
    assert "mutual exclusion" in race[0].properties or "lost update" in race[0].properties


_TINY_LAKEFILE = '''import Lake
open Lake DSL

package tiny where
  version := v!"0.1.0"

@[default_target]
lean_lib Base where

@[default_target]
lean_lib Top where
'''

_TINY_TOOLCHAIN = "leanprover/lean4:v4.36.0\n"
_TINY_BASE = "def baseNum : Nat := 1\n"
_TINY_TOP = "import Base\n\ndef topNum : Nat := baseNum + 1\n"


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    from deixon_engine.index import lean
    root = tmp_path_factory.mktemp("leantiny")
    (root / "Base.lean").write_text(_TINY_BASE)
    (root / "Top.lean").write_text(_TINY_TOP)
    (root / "lakefile.lean").write_text(_TINY_LAKEFILE)
    (root / "lean-toolchain").write_text(_TINY_TOOLCHAIN)
    lean._ensure_build(root)
    return root


def _write_lone_module(root: Path, toolchain: str = _TINY_TOOLCHAIN):
    (root / "Tiny.lean").write_text("def tinyNum : Nat := 1\n")
    (root / "lakefile.lean").write_text(_TINY_LAKEFILE.replace(
        "@[default_target]\nlean_lib Base where\n\n", "").replace("Top", "Tiny"))
    (root / "lean-toolchain").write_text(toolchain)


def test_unbuilt_tree_refuses_without_building(tmp_path):
    from deixon_engine.index import lean
    _write_lone_module(tmp_path)
    with pytest.raises(lean.LeanError, match="is not built"):
        lean.extract(tmp_path)
    assert not (tmp_path / ".lake").exists()   # the refusal builds nothing


def test_stale_tree_refuses_until_rebuilt(tiny):
    import subprocess

    from deixon_engine.index import lean
    lake = shutil.which("lake")
    assert lean.extract(tiny)["language"] == "lean"          # fresh: reads
    (tiny / "Base.lean").write_text(_TINY_BASE + "-- touched\n")
    with pytest.raises(lean.LeanError) as e:
        lean.extract(tiny)                                    # dep edit, no rebuild: refuses
    assert "changed since it was built" in str(e.value) and "Base.lean" in str(e.value)
    subprocess.run([lake, "build", "Base"], cwd=tiny, capture_output=True, check=True, timeout=600)
    assert lean.extract(tiny)["language"] == "lean"          # comment-only partial rebuild: fresh
    (tiny / "Base.lean").write_text(_TINY_BASE.replace("1", "2"))
    subprocess.run([lake, "build", "Base"], cwd=tiny, capture_output=True, check=True, timeout=600)
    with pytest.raises(lean.LeanError) as e:
        lean.extract(tiny)                                    # semantic dep change, Top stale: refuses
    assert "Base.lean" in str(e.value) and "Top" in str(e.value)
    lean._ensure_build(tiny)                                  # full rebuild: fresh again
    assert lean.extract(tiny)["language"] == "lean"
    (tiny / "Top.lean").write_text(_TINY_TOP + "-- touched\n")
    with pytest.raises(lean.LeanError) as e:
        lean.extract(tiny)                                    # own edit, no rebuild: refuses
    assert "changed since it was built" in str(e.value) and "Top.lean" in str(e.value)
    (tiny / "Top.lean").write_text(_TINY_TOP)
    lean._ensure_build(tiny)
    assert lean.extract(tiny)["language"] == "lean"


def test_extraction_needs_no_lake_on_path(tiny, monkeypatch):
    from deixon_engine.index import lean
    shutil.rmtree(tiny / ".deixon", ignore_errors=True)      # force the produce path, not cache
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda c: None if c == "lake" else which(c))
    assert lean.extract(tiny)["language"] == "lean"


@pytest.mark.parametrize("toolchain, bit", [
    ("leanprover/lean4:v4.34.1\n", "below the 4.36 floor"),
    ("leanprover/lean4:v9.99.0\n", "newer than this engine's"),
])
def test_foreign_toolchain_refuses_naming_the_range(tmp_path, toolchain, bit):
    from deixon_engine.index import lean
    _write_lone_module(tmp_path, toolchain)
    with pytest.raises(lean.LeanError) as e:
        lean.extract(tmp_path)
    assert bit in str(e.value)                               # version judged before any build check


def test_unparseable_toolchain_is_not_judged(tmp_path):
    from deixon_engine.index import lean
    _write_lone_module(tmp_path, "nightly-2024-01-01\n")
    with pytest.raises(lean.LeanError) as e:
        lean.extract(tmp_path)
    assert "is not built" in str(e.value)                    # falls through to the build check
