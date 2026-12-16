"""The text reader (option D step 1): weak facts with no toolchain.

The whole file runs with `lean`/`lake` hidden (autouse fixture): nothing
here may start a toolchain.
"""

from __future__ import annotations

import os
import shutil
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.index import lean_text as lean_mod

SRC = Path(lean_mod.__file__)


@pytest.fixture(autouse=True)
def _no_toolchain(monkeypatch):
    which = shutil.which
    monkeypatch.setattr(shutil, "which",
                        lambda c: None if c in ("lean", "lake") else which(c))


TREE = '''import Lib

namespace Demo

def mkCounter : IO (IO.Ref Nat) :=
  IO.mkRef 0

def incr (r : IO.Ref Nat) : IO Unit := do
  let v ← r.get
  r.set (v + 1)

def get2 (r : IO.Ref Nat) : IO Nat :=
  r.get

def race : IO Nat := do
  let r ← mkCounter
  let t ← IO.asTask (incr r) 0
  let _ ← IO.ofExcept t.get
  readCounter r

def readCounter (r : IO.Ref Nat) : IO Nat :=
  r.get

def localRef : IO Nat := do
  let r ← IO.mkRef 0
  r.get

def notRef (x : Nat) : Nat :=
  x + 1

structure Chain where
  next : Chain
  val : Nat

/-- The ledger total always equals the sum of its bookings; updates keep it consistent. -/
structure Ledger where
  total : Nat

axiom myAx : Nat → Nat

theorem usesAx : myAx 0 = myAx 0 :=
  rfl

unsafe def uw : IO Unit := IO.println "x"

partial def ploop (n : Nat) : Nat :=
  ploop (n + 1)

def withSorry : Nat :=
  sorry

def usesSorry : Nat :=
  withSorry + 1

example : 2 + 2 = 4 := by
  native_decide

@[extern "spot_sym"]
def extFn (n : Nat) : Nat :=
  n + 1

def closureSpawn : IO Unit := do
  let t ← Task.spawn (fun () => 1)
  pure ()

end Demo

def tail : Nat := by
  admit
'''

LIB = '''def helper : Nat :=
  1

private def priv : Nat :=
  2
'''


@pytest.fixture(scope="module")
def doc():
    from deixon_engine.index.lean_text import emit_tree
    return emit_tree({"Tree.lean": TREE, "Lib.lean": LIB})


def _fns(doc):
    return {f["q"]: f for f in doc["functions"]}


def test_shape_and_provenance(doc):
    assert doc["dxfacts_raw"] == 3 and doc["language"] == "lean"
    assert doc["provenance"] == {"reader": "lean-text"}
    assert doc["imports"] == {"Lib.lean": [], "Tree.lean": ["Lib"]}
    assert {f["path"] for f in doc["files"]} == {"Lib.lean", "Tree.lean"}
    assert doc["stats"]["files"] == 2 and doc["stats"]["decls"] == 20
    assert doc["stats"]["anonymous_skipped"] == 1
    assert doc["stats"]["weak_untargeted_starts"] == 1
    assert doc["stats"]["weak_receiverless_ops"] == 0
    assert doc["stats"]["sorry_word_shadowed"] is False
    assert any("weak" in line for line in doc["limits"])


def test_names_namespaces_and_spans(doc):
    fns = _fns(doc)
    assert fns["Demo.incr"]["start"] == 8 and fns["Demo.incr"]["end"] == 10
    assert fns["Demo.race"]["start"] == 15 and fns["Demo.race"]["end"] == 19
    assert fns["Demo.extFn"]["start"] == 59 and fns["Demo.extFn"]["end"] == 60
    assert fns["tail"]["start"] == 68 and fns["helper"]["start"] == 1
    assert fns["priv"]["public"] is False and fns["Demo.incr"]["public"] is True
    assert fns["Demo.uw"]["safety"] == "unsafe" and fns["Demo.incr"]["safety"] == ""
    classes = {c["name"]: c for c in doc["classes"]}
    assert classes["Demo.Chain"]["kind"] == "struct"
    assert classes["Demo.Chain"]["start"] == 31 and classes["Demo.Chain"]["end"] == 33
    assert classes["Demo.Ledger"]["start"] == 36 and classes["Demo.Ledger"]["end"] == 37


def test_scopes_and_root_escape():
    from deixon_engine.index.lean_text import emit_tree
    d = emit_tree({"S.lean": "namespace A\ndef f1 : Nat := 1\nnamespace B.C\n"
                              "def f2 : Nat := 2\nend B.C\ndef f3 : Nat := 3\nend A\n"
                              "section S\ndef f4 : Nat := 4\nend S\nmutual\n"
                              "def f5 : Nat := 6\nend\nnamespace Z\n"
                              "def _root_.f6 : Nat := 7\nend Z\n"})
    assert sorted(f["q"] for f in d["functions"]) == [
        "A.B.C.f2", "A.f1", "A.f3", "f4", "f5", "f6"]


def test_ref_ops_need_ref_typed_receivers(doc):
    fns = _fns(doc)
    acc = lambda q: {(a["rw"], a["state"], a["line"]) for a in fns[q]["accesses"]}
    assert acc("Demo.incr") == {("read", "VAR(r)", 9), ("write", "VAR(r)", 10)}
    assert acc("Demo.get2") == {("read", "VAR(r)", 13)}
    assert acc("Demo.readCounter") == {("read", "VAR(r)", 22)}
    assert acc("Demo.localRef") == {("read", "VAR(r)", 26)}
    assert acc("Demo.notRef") == set()
    assert acc("Demo.race") == set()   # t.get: t is no Ref, and joins are not rows


def test_calls_resolve_by_name_and_skip_locals(doc):
    fns = _fns(doc)
    calls = lambda q: {(c["targets"][0], c["line"]) for c in fns[q]["calls"]}
    assert calls("Demo.incr") == set()
    assert calls("Demo.race") == {("Demo.mkCounter", 16), ("Demo.incr", 17),
                                  ("Demo.readCounter", 19)}
    assert calls("Demo.ploop") == {("Demo.ploop", 47)}
    assert calls("Demo.usesAx") == {("Demo.myAx", 41)}
    assert calls("Demo.usesSorry") == {("Demo.withSorry", 53)}


def test_starts_resolve_same_line_targets(doc):
    starts = [(s["function"], s["targets"], s["line"]) for s in doc["starts"]]
    assert ("Demo.race", ["Demo.incr"], 17) in starts
    assert ("Demo.closureSpawn", [], 63) in starts


def test_trust_spots_and_transitive_users(doc):
    t = doc["lean_trust"]
    assert t["grade"] == "weak"
    assert t["sorry_spotted"] == [{"file": "Tree.lean", "line": 50, "decl": "Demo.withSorry"},
                                       {"file": "Tree.lean", "line": 69, "decl": "tail"}]
    assert t["sorry_trans_spotted"] == ["Demo.usesSorry"]
    assert t["axioms_spotted"] == [{"decl": "Demo.myAx", "file": "Tree.lean", "line": 39}]
    assert t["axiom_users_spotted"] == [{"decl": "Demo.usesAx", "axioms": ["Demo.myAx"]}]
    assert t["unsafe_spotted"] == ["Demo.uw"]
    assert t["partial_spotted"] == ["Demo.ploop"]
    assert t["native_spotted"] == [{"file": "Tree.lean", "line": 56, "decl": None}]
    assert t["extern_spotted"] == [{"decl": "Demo.extFn", "sym": "spot_sym",
                                    "file": "Tree.lean", "line": 59}]
    assert "sorry_direct" not in t and "extern" not in t   # no closed lists to misread


def test_sorry_word_shadowed_by_a_declaration():
    from deixon_engine.index.lean_text import emit_tree
    d = emit_tree({"A.lean": "def admit : Nat := 0\ndef f : Nat :=\n  admit + sorry\n"})
    assert d["stats"]["sorry_word_shadowed"] is True
    assert d["lean_trust"]["sorry_spotted"] == []


def test_tokenizer_edges():
    from deixon_engine.index.lean_text import _strip_spans
    code = _strip_spans("def f := 1 -- def g\n"
                        "/- def h /- nested -/ still -/\n"
                        'def s := "a\\"b" ++ s!"x#{f 1}u" ++ \'c\'\n'
                        "def id'ok := waiter'\n")
    assert "def g" not in code[0] and code[0].startswith("def f")
    assert "def" not in code[1]
    assert code[2].startswith("def s :=") and '"a' not in code[2] and "'c'" not in code[2]
    assert "f 1" in code[2]                      # interpolation is code
    assert "id'ok" in code[3] and "waiter'" in code[3]


def test_backslash_newline_keeps_line_alignment():
    from deixon_engine.index.lean_text import _strip_spans
    text = 'def s := "a\\\n  b"\ndef t := 1\n'
    code = _strip_spans(text)
    assert len(code) == len(text.split("\n"))
    assert code[2].strip().startswith("def t")


def test_idents_keep_suffix_punctuation():
    from deixon_engine.index.lean_text import emit_tree
    d = emit_tree({"Q.lean": "def findIdx? (p : Nat) : Nat :=\n  p\n\n"
                              "def get! (n : Nat) : Nat :=\n  n + 1\n"})
    assert sorted(f["q"] for f in d["functions"]) == ["findIdx?", "get!"]


def test_emission_is_deterministic():
    from deixon_engine.index.lean_text import emit_tree
    import json
    a = json.dumps(emit_tree({"Tree.lean": TREE, "Lib.lean": LIB}), sort_keys=True)
    b = json.dumps(emit_tree({"Lib.lean": LIB, "Tree.lean": TREE}), sort_keys=True)
    assert a == b


@pytest.fixture()
def textroot(tmp_path):
    (tmp_path / "Tree.lean").write_text(TREE)
    (tmp_path / "Lib.lean").write_text(LIB)
    return tmp_path


def test_text_inputs_propose_a_labeled_race(textroot):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    from deixon_engine.index.lean_text import emit_tree, is_weak_facts, is_weak_raw
    from deixon_engine.survey.slices import propose_slices
    raw = lean.extract(textroot)          # bare tree, no package files needed
    assert is_weak_raw(raw)
    assert raw["dxfacts_raw"] == 3
    inp = inputs_from_raw(raw, textroot)
    assert is_weak_facts(inp.facts)
    assert any("text-weak" in line for line in inp.facts.limits)
    assert inp.facts._derived["provenance"] == {"reader": "lean-text"}
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk)
    race = [s for s in props if "VAR(r)" in (s.state or [])]
    assert len(race) == 1
    assert set(race[0].functions) >= {"Demo.incr", "Demo.readCounter"}
    assert "text-weak facts" in race[0].why
    assert not is_weak_raw({})
    assert not is_weak_facts(object())


def test_confirm_refuses_weak_facts(textroot):
    import pytest

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_lean import confirm_counterexample
    from deixon_engine.index import lean
    from deixon_engine.queries import LeanQueries
    q = LeanQueries(textroot, raw=lean.extract(textroot))
    with pytest.raises(ConfirmRefused, match="weak grade"):
        confirm_counterexample(q, None, "spec", "cfg")


def test_confirm_refuses_missing_or_empty_doc():
    import pytest

    from types import SimpleNamespace

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_lean import confirm_counterexample
    for raw in (None, {}):
        with pytest.raises(ConfirmRefused, match="no facts document"):
            confirm_counterexample(SimpleNamespace(r=SimpleNamespace(raw=raw)),
                                   None, "spec", "cfg")


def test_alloy_confirm_refuses_weak_facts(textroot):
    import pytest

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_alloy import confirm_alloy_instance
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    facts = inputs_from_raw(lean.extract(textroot), textroot).facts
    with pytest.raises(ConfirmRefused, match="weak grade"):
        confirm_alloy_instance(None, facts, "model.als", "check1")


def test_confirm_refuses_stripped_weak_doc(textroot):
    import pytest

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_lean import confirm_counterexample
    from deixon_engine.index import lean
    from deixon_engine.queries import LeanQueries
    weak = lean.extract(textroot)
    del weak["provenance"]
    q = LeanQueries(textroot, raw=weak)
    with pytest.raises(ConfirmRefused, match="weak grade"):
        confirm_counterexample(q, None, "spec", "cfg")


def test_alloy_confirm_refuses_missing_facts():
    import pytest

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_alloy import confirm_alloy_instance
    with pytest.raises(ConfirmRefused, match="no facts"):
        confirm_alloy_instance(None, None, "model.als", "check1")


def test_grade_survives_the_codec(textroot):
    from deixon_engine.facts import contract
    from deixon_engine.index import lean
    from deixon_engine.index.lean_text import is_weak_facts
    inp = lean.lean_inputs(textroot)
    assert is_weak_facts(contract.loads(contract.dumps(inp)).facts)


def test_cache_domains_bumped_past_elaborated_keys():
    # pre-D1 caches keyed dx-lean-raw/inputs 1: the bumped domains must
    # differ, or a stale elaborated entry could serve a text read.
    from deixon_engine.index.lean_cache import _SPEC
    assert (_SPEC.raw_domain, _SPEC.inputs_domain) == ("dx-lean-raw 2", "dx-lean-inputs 2")


def test_walk_skips_deps_and_build(tmp_path):
    from deixon_engine.index import lean
    (tmp_path / "M.lean").write_text("def f : Nat := 1\n")
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    (tmp_path / "lake-manifest.json").write_text('{"version": "1.3.0", "packagesDir": "lake-packages",\n'
                                                 ' "packages": [], "name": "t"}\n')
    dep = tmp_path / "lake-packages" / "dep"
    dep.mkdir(parents=True)
    (dep / "D.lean").write_text("def evil : Nat := 2\n")
    blib = tmp_path / ".lake" / "build" / "lib" / "lean"
    blib.mkdir(parents=True)
    (blib / "M.olean").write_text("garbage")
    assert lean._modules(tmp_path) == ["M"]
    assert {f["q"] for f in lean.extract(tmp_path)["functions"]} == {"f"}
    assert "D.evil" not in str(lean.extract(tmp_path))


def test_text_cache_roundtrip(textroot):
    import shutil as _shutil

    from deixon_engine.index import lean
    first = lean.extract(textroot)
    assert lean.extract(textroot) == first
    _shutil.rmtree(textroot / ".deixon", ignore_errors=True)
    assert lean.extract(textroot) == first


def test_text_pipeline_runs_with_empty_path(textroot, monkeypatch):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    from deixon_engine.survey.slices import propose_slices
    monkeypatch.setenv("PATH", "")          # any spawn at all fails here
    raw = lean.extract(textroot)
    inp = inputs_from_raw(raw, textroot)
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk, history_root=None)
    assert [s for s in props if "VAR(r)" in (s.state or [])]


def test_every_proposal_track_marks_weak(textroot):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    from deixon_engine.survey.slices import propose_slices
    inp = inputs_from_raw(lean.extract(textroot), textroot)
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk)
    tracks = {"out": list(props), "init": list(props.init), "structural": list(props.structural)}
    seen: set[str] = set()
    for name, ps in tracks.items():
        for p in ps:
            seen.add(p.track)
            assert "text-weak facts" in p.why, name
    assert seen <= {"scored", "pattern", "sequential", "structural"}
    assert "scored" in seen and "structural" in seen
    assert props.init == []                # sequential track is Python-only
    assert [p for p in props if p.track == "pattern"] == []   # Lean has no pattern track


def test_weak_label_covers_all_three_tracks():
    from deixon_engine.survey.slices import SliceProposal, _mark_text_weak

    def _p():
        return SliceProposal(id="sl-x", rank=1, score=0.0, why="evidence.", properties=[],
                             state=[], functions=[], writers={}, contexts=[], modules=[],
                             needs_composition=False, sharing_questions=[], gil="", signals=[])
    outs, inits, structs = [_p()], [_p()], [_p()]
    _mark_text_weak(outs, inits, structs)
    assert all("text-weak facts" in p.why for p in outs + inits + structs)


def test_init_label_applied_at_call_site(textroot, monkeypatch):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    from deixon_engine.survey import slices
    from deixon_engine.survey.slices import SliceProposal, propose_slices
    p = SliceProposal(id="sl-init", rank=1, score=0.0, why="evidence.", properties=[],
                      state=[], functions=[], writers={}, contexts=[], modules=[],
                      needs_composition=False, sharing_questions=[], gil="", signals=[])
    monkeypatch.setattr(slices, "_init_track", lambda index: [p])
    inp = inputs_from_raw(lean.extract(textroot), textroot)
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk)
    assert len(props.init) == 1
    assert "text-weak facts" in props.init[0].why


def test_seam_refuses_weak_doc():
    import pytest

    from deixon_engine.index.lean_text import emit_tree
    from deixon_engine.review.lean_seam import SeamRefused, check
    doc = emit_tree({"M.lean": '@[extern "s"]\ndef f (n : Nat) : Nat :=\n  n + 1\n'})
    with pytest.raises(SeamRefused, match="weak grade"):
        check(doc, [])


def test_seam_tool_refuses_weak_tree(tmp_path, admitting_pool):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    (tmp_path / "M.lean").write_text('@[extern "s"]\ndef f (n : Nat) : Nat :=\n  n + 1\n')
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text("int s(void) { return 0; }\n")
    note_stateless(str(tmp_path), "seam tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["check_extern_seam"].fn(root=str(tmp_path))
    assert out["refused"] == "SeamRefused" and "weak grade" in out["reason"]


def test_drift_refuses_weak_tree(textroot):
    import pytest

    from deixon_engine.workflow.drift import DriftRefused, queries_for
    with pytest.raises(DriftRefused, match="weak grade"):
        queries_for(textroot, "lean")


def _weak_lake_tree(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    (tmp_path / "M.lean").write_text("def f : Nat := 1\n")
    note_stateless(str(tmp_path), "confirm-entry tests run outside a run")
    return str(tmp_path)


def _tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_tlc_tool_refuses_weak_tree_first(tmp_path, admitting_pool):
    tools = _tools()
    out = tools["confirm_counterexample"].fn(root=_weak_lake_tree(tmp_path), bundle="b",
                                             module="nope", cfg="nope")
    assert out["refused"] == "ConfirmRefused" and "reads as text" in out["reason"], out


def test_alloy_tool_refuses_weak_tree_before_model(tmp_path, admitting_pool):
    tools = _tools()
    out = tools["confirm_alloy_instance"].fn(root=_weak_lake_tree(tmp_path),
                                             model="nope.als", check="Z")
    assert out["refused"] == "ConfirmRefused" and "reads as text" in out["reason"], out


def test_alloy_tool_refuses_lakefile_only_tree(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    note_stateless(str(tmp_path), "confirm-entry tests run outside a run")
    tools = _tools()
    out = tools["confirm_alloy_instance"].fn(root=str(tmp_path), model="nope.als", check="Z")
    assert out["refused"] == "ConfirmRefused", out


def test_composition_tool_refuses_weak_tree(tmp_path, admitting_pool):
    tools = _tools()
    out = tools["confirm_composition_counterexample"].fn(root=_weak_lake_tree(tmp_path),
                                                         spec="nope", cfg="nope")
    assert out["refused"] == "ConfirmRefused" and "reads as text" in out["reason"], out


def test_volume_too_full_refuses_before_the_seam(tmp_path, monkeypatch, default_pool_knobs):
    """The other side of the fixture: the admission is still in front of the subject, and still refuses.

    The tests above settle the admission so their own subject is reached. This one keeps the product's
    knobs and puts the pool on a volume as full as the runner's, where the call is refused
    ``VolumeTooFull`` before the seam is read at all. The numbers are the runner's own: 13,389 MiB free
    against the default floor. Without both directions, a fixture that silenced the admission for good
    would leave the suite green.
    """
    from conftest import ADMISSION_FLOOR_MB

    from deixon_engine import rundir
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEIXON_RUN_POOL", str(tmp_path / "pool"))
    monkeypatch.setenv("DX_POOL_WAIT", "0")
    # the runner's root volume on the red run; os.statvfs_result's fifth field, f_bavail, is what is read
    monkeypatch.setattr(
        rundir, "_statvfs",
        lambda path: os.statvfs_result((1 << 20, 1 << 20, 10**9, 13_389, 13_389, 0, 0, 0, 0, 255)))
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    (tmp_path / "M.lean").write_text('@[extern "s"]\ndef f (n : Nat) : Nat :=\n  n + 1\n')
    note_stateless(str(tmp_path), "admission tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["check_extern_seam"].fn(root=str(tmp_path))
    assert out["refused"] == "VolumeTooFull", out
    assert f"free 13389 MiB is below the {ADMISSION_FLOOR_MB} MiB" in out["reason"], out


def test_refuse_if_weak_tree_marks_and_spares(tmp_path):
    import pytest

    from types import SimpleNamespace

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_lean import refuse_if_weak_tree
    root = _weak_lake_tree(tmp_path)
    with pytest.raises(ConfirmRefused, match="reads as text"):
        refuse_if_weak_tree(root)
    refuse_if_weak_tree(root, lang="python")   # other languages never refused here
    refuse_if_weak_tree(str(tmp_path / "missing"))
    refuse_if_weak_tree(root, inputs=SimpleNamespace(facts=SimpleNamespace()),
                        lang="lean")           # elaborated passthrough: unmarked facts proceed


def test_stripped_built_facts_still_refuse(textroot):
    import pytest

    from types import SimpleNamespace

    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_lean import refuse_if_weak_tree
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index import lean
    from deixon_engine.index.lean_text import is_weak_facts
    assert not is_weak_facts(SimpleNamespace(_derived={"provenance": None}))
    weak = lean.extract(textroot)
    del weak["provenance"]
    inp = inputs_from_raw(weak, textroot)
    assert is_weak_facts(inp.facts)
    from deixon_engine.facts import contract
    assert is_weak_facts(contract.loads(contract.dumps(inp)).facts)
    with pytest.raises(ConfirmRefused, match="reads as text"):
        refuse_if_weak_tree(textroot, inputs=inp, lang="lean")


def test_census_surfaces_work_on_lean(textroot):
    from deixon_engine.facts.raw import lean_census
    from deixon_engine.index import lean
    c = lean_census(lean.extract(textroot), textroot)
    assert c.modules == ["(default)"]
    assert "Lean file(s)" in c.boundary.denominator
    assert [s for s in c.sites["worker"] if s["function"] == "Demo.race"]


def test_census_report_names_weak_on_lean(tmp_path, admitting_pool):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    (tmp_path / "lakefile.lean").write_text("import Lake\nopen Lake DSL\npackage t where\n")
    (tmp_path / "M.lean").write_text("def f : Nat := 1\n")
    note_stateless(str(tmp_path), "census tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["census_report"].fn(root=str(tmp_path))
    assert "text-weak" in out["not_detected"]


def test_dollar_application_reads_antiquotation_skips():
    from deixon_engine.index.lean_text import emit_tree
    src = ("def t1 : Nat := id $ 3\n"
           "theorem t2 : True := id $ trivial\n"
           "abbrev t3 := id $ 5\n"
           "instance : Inhabited Nat := id $ default\n"
           "macro_rules | `(tactic| done) => `(tactic| exact $prf)\n"
           "syntax \"def\" $nm \" := \" $val : command\n"
           "def $n := 0\n"
           "def outer : Nat :=\n"
           "  let q := `(\n"
           "  def $m : Nat := 0\n"
           "  )\n"
           "  0\n"
           "def mkGen : Command :=\n"
           "  `(def generated := $body)\n")
    d = emit_tree({"A.lean": src})
    names = sorted(f["q"] for f in d["functions"])
    assert names == ["mkGen", "outer", "t1", "t2", "t3"], names
    # only the real anonymous `instance` counts: template lines never start
    # commands (removing the skip would count `def $n`/`def $m` too)
    assert d["stats"]["anonymous_skipped"] == 1
    assert d["lean_trust"].get("sorry_spotted", []) == []


def test_sorry_outside_named_decls_spotted_unattributed():
    from deixon_engine.index.lean_text import emit_tree
    src = ("def named : Nat := 1\n"
           "example : True := sorry\n"
           "instance : Inhabited Nat := ⟨sorry⟩\n"
           "#eval (sorry : Nat)\n")
    d = emit_tree({"A.lean": src})
    got = [(r["line"], r["decl"]) for r in d["lean_trust"]["sorry_spotted"]]
    assert got == [(2, None), (3, None), (4, None)], got
    assert d["lean_trust"]["sorry_trans_spotted"] == []


def test_variable_and_brace_ref_binders_spotted():
    from deixon_engine.index.lean_text import emit_tree
    src = ("variable (g : IO.Ref Nat)\n"
           "variable {h : IO.Ref Nat}\n"
           "def useVar : IO Nat := g.get\n"
           "def useVarBrace : IO Nat := h.get\n"
           "def useImp {r : IO.Ref Nat} : IO Nat := r.get\n"
           "def useInst [s : IO.Ref Nat] : IO Nat := s.get\n"
           "def val : Nat := 1\n"
           "def useStruct : Nat :=\n"
           "  let cfg := { val := (1 : Nat) }\n"
           "  val + 1\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    acc = lambda q: {(a["rw"], a["state"], a["line"]) for a in fns[q]["accesses"]}
    assert acc("useVar") == {("read", "VAR(g)", 3)}
    assert acc("useVarBrace") == {("read", "VAR(h)", 4)}
    assert acc("useImp") == {("read", "VAR(r)", 5)}
    assert acc("useInst") == {("read", "VAR(s)", 6)}
    calls = {(c["targets"][0], c["line"]) for c in fns["useStruct"]["calls"]}
    # first line wins per target; the field-position `val` reads as a call
    # (name-resolution over-approx, as before) — a bound `val` would give none
    assert calls == {("val", 9)}


def test_multiline_variable_binders_spotted():
    from deixon_engine.index.lean_text import emit_tree
    src = ("variable {m : Type}\n"
           "  (g : IO.Ref Nat)\n"
           "def useG : IO Nat := g.get\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    acc = {(a["rw"], a["state"], a["line"]) for a in fns["useG"]["accesses"]}
    assert acc == {("read", "VAR(g)", 3)}


def test_paren_ref_types_missed_as_disclosed():
    from deixon_engine.index.lean_text import emit_tree
    src = ("variable (g : IO.Ref (Option Nat))\n"
           "def useG : IO Nat := g.get\n"
           "def useH (h : IO.Ref (Option Nat)) : IO Nat := h.get\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    assert fns["useG"]["accesses"] == []
    assert fns["useH"]["accesses"] == []


def test_multichar_receivers_not_truncated():
    from deixon_engine.index.lean_text import emit_tree
    src = ("def f (r : IO.Ref Nat) (box : IO.Ref Nat) (cache : IO.Ref Nat) : IO Nat := do\n"
           "  let a ← r.get\n"
           "  let b ← box.get\n"
           "  let c ← cache.get\n"
           "  box.set 1\n"
           "  cache.set 2\n"
           "  a\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    acc = {(a["rw"], a["state"], a["line"]) for a in fns["f"]["accesses"]}
    assert acc == {("read", "VAR(r)", 2), ("read", "VAR(box)", 3), ("read", "VAR(cache)", 4),
                   ("write", "VAR(box)", 5), ("write", "VAR(cache)", 6)}, acc


def test_brace_paren_ref_types_spotted():
    from deixon_engine.index.lean_text import emit_tree
    src = ("variable {g : IO.Ref (Option Nat)}\n"
           "def useG : IO Nat := g.get\n"
           "def useH {h : IO.Ref (Option Nat)} : IO Nat := h.get\n"
           "def useI [i : IO.Ref (Option Nat)] : IO Nat := i.get\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    acc = lambda q: {(a["rw"], a["state"]) for a in fns[q]["accesses"]}
    assert acc("useG") == {("read", "VAR(g)")}
    assert acc("useH") == {("read", "VAR(h)")}
    assert acc("useI") == {("read", "VAR(i)")}


def _server_tree(var_line):
    return ("structure Server where\n"
            "  dummy : Nat\n"
            + var_line +
            "def Server.handle (s : Server) (r : IO.Ref Nat) : IO Unit := do\n"
            "  r.set 1\n"
            "  sorry\n"
            "def main : IO Unit := do\n"
            "  let r ← IO.mkRef 0\n"
            "  let t ← IO.asTask (srv.handle r) 0\n"
            "  r.get\n")


def _check_server_calls(d, sorry_line, use_line):
    fns = {f["q"]: f for f in d["functions"]}
    calls = {(c["targets"][0], c["line"]) for c in fns["main"]["calls"]}
    assert ("Server.handle", use_line) in calls, calls
    spawns = [s for s in d["starts"] if s["function"] == "main"]
    assert [t for s in spawns for t in s["targets"]] == ["Server.handle"]
    assert [(r["line"], r["decl"]) for r in d["lean_trust"]["sorry_spotted"]] == [
        (sorry_line, "Server.handle")]
    assert d["lean_trust"]["sorry_trans_spotted"] == ["main"]


def test_variable_line_changes_no_call_spawns_or_users():
    from deixon_engine.index.lean_text import emit_tree
    # with the line: the variable must not hide the call, the spawn target,
    # or the transitive sorry user
    d = emit_tree({"A.lean": _server_tree("variable (srv : Server)\n")})
    _check_server_calls(d, 6, 9)
    # without the line: identical (the control)
    d = emit_tree({"A.lean": _server_tree("")})
    _check_server_calls(d, 5, 8)


def test_section_variable_changes_nothing_outside():
    from deixon_engine.index.lean_text import emit_tree
    d = emit_tree({"A.lean": _server_tree("section\nvariable (srv : Server)\nend\n")})
    _check_server_calls(d, 8, 11)


def test_brace_binder_hides_no_call():
    from deixon_engine.index.lean_text import emit_tree
    src = ("structure Server where\n"
           "  dummy : Nat\n"
           "def Server.handle (s : Server) : Nat := sorry\n"
           "def main {srv : Server} : Nat := srv.handle\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    calls = {(c["targets"][0], c["line"]) for c in fns["main"]["calls"]}
    # the `Server` type mention also resolves (name over-approx, as before)
    assert ("Server.handle", 4) in calls, calls
    assert d["lean_trust"]["sorry_trans_spotted"] == ["main"]


def test_anonymous_and_meta_lines_yield_spots_not_edges():
    from deixon_engine.index.lean_text import emit_tree
    src = ("def withSorry : Nat := sorry\n"
           "example : Nat := withSorry\n"
           "#eval withSorry\n")
    d = emit_tree({"A.lean": src})
    fns = {f["q"]: f for f in d["functions"]}
    assert sorted(fns) == ["withSorry"]   # the example yields no row, so no edge
    assert [(r["line"], r["decl"]) for r in d["lean_trust"]["sorry_spotted"]] == [(1, "withSorry")]
    assert d["lean_trust"]["sorry_trans_spotted"] == []


def test_sorry_on_template_line_is_unattributed():
    from deixon_engine.index.lean_text import emit_tree
    src = ("def a : Nat := 1\n"
           "def user : Nat := a\n"
           "macro_rules | `(tactic| done) => `(tactic| exact $prf sorry)\n")
    d = emit_tree({"A.lean": src})
    got = [(r["line"], r["decl"]) for r in d["lean_trust"]["sorry_spotted"]]
    assert got == [(3, None)], got
    assert d["lean_trust"]["sorry_trans_spotted"] == []


MALFORMED_LEAN = {
    "Broken.lean": "def broken ( : Nat :=\n  (\n",
    "Good.lean": "def good : Nat := 1\n",
    "Unsupported.lean": "def $generated : Nat := 0\n",
}


def test_unparseable_and_unsupported_source_are_reported_not_fatal():
    """Malformed and unsupported source still becomes file rows and leaves valid declarations readable."""
    from deixon_engine.index.lean_text import emit_tree
    d = emit_tree(MALFORMED_LEAN)
    assert [f["path"] for f in d["files"]] == ["Broken.lean", "Good.lean", "Unsupported.lean"]
    assert all(f["error"] is None for f in d["files"])
    assert "good" in {f["q"] for f in d["functions"]}


MUTATIONS = {
    "unparseable-file-raised-as-fatal": (
        "    for i, ln in enumerate(code):\n"
        "        if not ln.strip():\n"
        "            continue\n",
        "    for i, ln in enumerate(code):\n"
        "        if not ln.strip():\n"
        "            continue\n"
        "        if ln.count(\"(\") != ln.count(\")\"):\n"
        "            raise ValueError(f\"{rel}:{i + 1}: malformed Lean source\")\n",
        "test_unparseable_and_unsupported_source_are_reported_not_fatal",
    ),
}


def _load_mutant(source: str):
    name = "deixon_engine.index._lean_text_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "deixon_engine.index"
    sys.modules[name] = mod
    try:
        exec(compile(source, str(SRC) + " (mutant)", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mod


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"unparseable-file-raised-as-fatal"}
    assert len(MUTATIONS) == 1
    source = SRC.read_text()
    for name, (old, new, test_name) in MUTATIONS.items():
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def test_mutations_replay():
    source = SRC.read_text()
    original = lean_mod.emit_tree
    try:
        globals()[MUTATIONS["unparseable-file-raised-as-fatal"][2]]()
        for name, (old, new, test_name) in MUTATIONS.items():
            mutant = _load_mutant(source.replace(old, new))
            lean_mod.emit_tree = mutant.emit_tree
            with pytest.raises((ValueError, AssertionError)):
                globals()[test_name]()
    finally:
        lean_mod.emit_tree = original
