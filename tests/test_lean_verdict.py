"""A verdict on a Lean tree through the shipped path (option D step 2's whole point).

Before step 2 every tool that would turn a Lean proposal into a verdict refused on every real
tree, because the only facts path the product could take was the weak text one. These tests call
the MCP tools themselves — not the confirm functions — and pin both directions: with the person's
export the verdict is reached, and without it the refusal is still there. Delete the ingestion and
the positive tests fail; that is what makes them bite.

The package is constructed (this repository's tests never ship another project's code); the real
tree run is recorded in the step-2 report, not here.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                                reason="needs the Lean toolchain")

PKG = '''namespace Confirm

def mkCounter : IO (IO.Ref Nat) :=
  IO.mkRef 0

def incr (r : IO.Ref Nat) : IO Unit := do
  let v ← r.get
  r.set (v + 1)

def readCounter (r : IO.Ref Nat) : IO Nat :=
  r.get

def race : IO Nat := do
  let r ← mkCounter
  let t ← IO.asTask (incr r) 0
  let _ ← IO.ofExcept t.get
  readCounter r

end Confirm
'''

LAKEFILE = '''import Lake
open Lake DSL

package race where
  version := v!"0.1.0"

@[default_target]
lean_lib Confirm where
'''

SPEC = '''---- MODULE Race ----
EXTENDS Integers, FiniteSets

CONSTANTS Threads

\\* @bound MaxVal counter
CONSTANT MaxVal

VARIABLES
    \\* @code VAR(r)
    counter,
    pc

vars == <<counter, pc>>

\\* Counter and program counters stay well-typed.
TypeOK == counter \\in 0..MaxVal /\\ pc \\in [1..Threads -> {"start", "read", "done"}]

Init == counter = 0 /\\ pc = [t \\in 1..Threads |-> "start"]

\\* @code Confirm.incr
\\* @at Confirm.lean: "let v ← r.get"
IncrRead(t) == pc[t] = "start" /\\ pc' = [pc EXCEPT ![t] = "read"] /\\ UNCHANGED counter

\\* @code Confirm.incr
\\* @at Confirm.lean: "r.set (v + 1)"
IncrWrite(t) == pc[t] = "read" /\\ counter < MaxVal /\\ \\E stale \\in 0..counter : counter' = stale + 1 /\\ pc' = [pc EXCEPT ![t] = "done"]

Next == \\E t \\in 1..Threads : IncrRead(t) \\/ IncrWrite(t)
Spec == Init /\\ [][Next]_vars

\\* No lost update: when both increments finish, both are counted.
NoLostUpdate == ((\\A t \\in 1..Threads : pc[t] = "done") => (counter = 2))
====
'''

CFG = "CONSTANTS Threads = 2 MaxVal = 3\nSPECIFICATION Spec\nINVARIANT TypeOK NoLostUpdate\n"


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """A built Lake package with a hand-written spec: the tree's sources are what the export covers."""
    from deixon_engine.index import lean
    root = tmp_path_factory.mktemp("verdict")
    (root / "Confirm.lean").write_text(PKG)
    (root / "lakefile.lean").write_text(LAKEFILE)
    (root / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    lean._ensure_build(root)          # tests build fixtures knowingly; the product path never builds
    (root / ".deixon").mkdir()
    (root / ".deixon" / "Race.tla").write_text(SPEC)
    (root / ".deixon" / "Race.cfg").write_text(CFG)
    (root / "c").mkdir()
    (root / "c" / "stubs.c").write_text("int no_such_symbol(void) { return 0; }\n")
    return root


@pytest.fixture(scope="module")
def export(tree):
    """The person's own export, exactly as the documented command produces it."""
    from conftest import run_lean_exporter
    p = tree / ".deixon" / "lean-facts.json"
    p.write_text(json.dumps(run_lean_exporter(tree)))
    return p


@pytest.fixture()
def tools(tree):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tree), "verdict tests run outside a run")
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def with_export(export, monkeypatch):
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(export))
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    return export


@pytest.fixture()
def without_export(monkeypatch):
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)
    monkeypatch.setenv("DX_LEAN_CACHE", "0")


def _weak(reason: str) -> bool:
    """The weak-grade wall's own wording: what every Lean refusal said before step 2."""
    return "as text (weak grade" in reason


def test_confirm_reaches_confirmed_on_the_product_path(tree, tools, with_export):
    """The survey's central gap: a verdict, from the shipped tool, over a person-exported document."""
    r = tools["confirm_counterexample"].fn(root=str(tree), bundle="(default)", module="Race", cfg="Race")
    assert "refused" not in r, r
    conf = r["confirmation"]
    assert conf["verdict"] == "confirmed", conf.get("reasons")
    assert conf["violated"] == "NoLostUpdate"
    assert conf["evidence"] == "statically confirmed"


def test_confirm_still_refuses_without_the_export(tree, tools, without_export):
    """The same call on the same tree, text-read: the refusal is what step 2 replaces."""
    r = tools["confirm_counterexample"].fn(root=str(tree), bundle="(default)", module="Race", cfg="Race")
    assert r.get("refused") == "ConfirmRefused", r
    assert _weak(r["reason"]), r["reason"]


def test_the_seam_check_runs_instead_of_refusing(tree, tools, with_export):
    """G3: the tool whose production behaviour was "always refuse" now checks the real seam."""
    r = tools["check_extern_seam"].fn(root=str(tree))
    assert "refused" not in r, r
    assert set(r) >= {"passed", "failures", "report"}
    assert isinstance(r["passed"], bool)


def test_the_seam_check_still_refuses_a_text_read(tree, tools, without_export):
    r = tools["check_extern_seam"].fn(root=str(tree))
    assert r.get("refused") == "SeamRefused", r
    assert _weak(r["reason"]), r["reason"]


def test_drift_gets_facts_instead_of_a_refusal(tree, with_export):
    """Every drift path funnels through ``queries_for``; it must build Lean queries now."""
    from deixon_engine.workflow.drift import queries_for
    q, _ = queries_for(tree, "lean")
    assert q.language == "lean" and q.r.fns


def test_drift_still_refuses_a_text_read(tree, without_export):
    from deixon_engine.workflow.drift import DriftRefused, queries_for
    with pytest.raises(DriftRefused, match="read as text"):
        queries_for(tree, "lean")


def test_composition_takes_elaborated_passthrough(tree, tools, with_export):
    """Revisit site 1 (condition 3): the tool gets past the gate and fails on its *spec* argument."""
    r = tools["confirm_composition_counterexample"].fn(root=str(tree), spec="NoSuchSpec", cfg="Race")
    assert r.get("refused"), r
    assert not _weak(r["reason"]), r["reason"]     # not the weak-facts wall any more


def test_composition_still_refuses_a_text_read(tree, tools, without_export):
    r = tools["confirm_composition_counterexample"].fn(root=str(tree), spec="NoSuchSpec", cfg="Race")
    assert r.get("refused"), r
    assert _weak(r["reason"]), r["reason"]


def test_alloy_instance_stays_refused(tree, tools, with_export):
    """Revisit site 2 (condition 3): this refusal stays until the Lean Alloy track is wired."""
    r = tools["confirm_alloy_instance"].fn(root=str(tree), model="NoSuchModel", check="NoSuchCheck")
    assert r.get("refused") == "ConfirmRefused", r
    assert _weak(r["reason"]), r["reason"]


def test_model_derived_tests_refuses_a_lean_tree(tree, tools):
    """G1 of the static-only audit: no adapter on a Lean tree, refused before anything is imported."""
    r = tools["model_derived_tests"].fn(module="Race", cfg="Race", adapter="no_such_adapter.py",
                                        root=str(tree))
    assert r.get("refused") == "Refusal", r
    assert "Lean" in r["reason"] and "statically" in r["reason"], r["reason"]


def test_the_lean_refusal_is_raised_where_a_negative_test_names_it(tree, tmp_path):
    """GOVERNANCE Rule 2's shape: the refusal is a plain function, so `pytest.raises` reaches it as an
    exception. The two tests above pin what the MCP tool does with it; this one pins that it is raised
    somewhere a negative test can name, which a literal raise inside the tool's closure is not."""
    from deixon_engine.errors import Refusal
    from deixon_engine.testgen.model_tests import refuse_lean_tree
    with pytest.raises(Refusal):
        refuse_lean_tree(tree)
    assert refuse_lean_tree(tmp_path) is None       # and it stays Lean-only


def test_model_derived_tests_is_unchanged_off_a_lean_tree(tmp_path, tools):
    """The refusal is Lean-only: a non-Lean root reaches the adapter and fails on that, not on the tree."""
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "verdict tests run outside a run")
    r = tools["model_derived_tests"].fn(module="Nope", cfg="Nope", adapter="no_such_adapter.py",
                                        root=str(tmp_path))
    assert r.get("refused"), r                       # it gets as far as resolving the spec
    assert "Lean" not in r["reason"], r["reason"]
