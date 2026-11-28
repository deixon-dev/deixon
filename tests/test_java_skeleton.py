"""TLA+ skeletons from Java facts, and the MCP tools on a Java tree.

The skeleton generator takes a per-slice skeleton's state from the concurrency facts; a Java tree's index names its
fields as members (``facts/raw.py`` ``_members``), so the skeleton declares them with resolving ``@code`` tags. The
fixture is ``tests/fixtures/java/v0``, extracted, never compiled or run."""
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs

FIX = Path(__file__).parent / "fixtures" / "java" / "v0"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def inputs():
    return java_inputs(FIX)


def _skeleton(inputs):
    from deixon_engine.skeleton import tla
    fs = sorted(q for q in inputs.facts.functions if q.startswith("fx.LocalLocks.Copy."))
    return tla.generate(inputs.index, inputs.index.bundles[0], functions=fs, facts=inputs.facts)


def test_a_java_slice_declares_its_field_and_lock_with_resolving_tags(inputs):
    sk = _skeleton(inputs)
    assert set(sk.slice["declared"]) >= {"fx.LocalLocks.Copy.x"}
    assert "@code fx.LocalLocks.Copy.x" in sk.text and "@code fx.LocalLocks.Copy.lock" in sk.text
    assert inputs.index.resolve("fx.LocalLocks.Copy.x").kind == "attribute"
    assert not sk.slice["ranked_out"]


def test_the_skeleton_is_byte_identical_and_says_java(inputs):
    a, b = _skeleton(inputs).text, _skeleton(java_inputs(FIX)).text
    assert a == b
    sk = _skeleton(inputs)
    assert "Python state" not in sk.text


def test_a_field_symbol_is_at_its_declaration_line(inputs):
    sym = inputs.index.resolve("fx.LocalLocks.Copy.x")
    line = (FIX / sym.file).read_text().splitlines()[sym.start - 1]
    assert "int x" in line or " x;" in line or " x =" in line


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _call(tools, name, **kw):
    return tools[name].fn(**kw)


def test_mcp_propose_slices_and_generate_skeleton_on_a_java_tree(tools, tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "v0"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "skeleton tests run outside a run")
    out = _call(tools, "propose_slices", root=str(root), limit=None)
    states = {s for p in out["scored_proposals"] for s in p.get("state") or []}
    assert "fx.Volatiles.Counter.x" in states
    sk = _call(tools, "generate_skeleton", root=str(root), bundle="fx",
               functions=["fx.Volatiles.Counter.inc", "fx.Volatiles.Counter.start$lambda@56:24"], module="Counter")
    assert "@code fx.Volatiles.Counter.x" in sk["text"] and "fx.Volatiles.Counter.x" in sk["declared"]


COUNTER_SPEC = r"""---- MODULE Counter ----
EXTENDS Integers

\* @origin agent
Threads == {"t1", "t2"}

VARIABLES
    \* @origin agent
    \* @code fx.Volatiles.Counter.x
    x,
    \* @origin agent
    \* @ghost
    tmp,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<x, tmp, pc>>

\* @origin agent
Init == x = 0 /\ tmp = [t \in Threads |-> 0] /\ pc = [t \in Threads |-> "read"]

\* @origin agent
\* @code fx.Volatiles.Counter.inc
Inc(t) == \/ pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = x] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED x
          \/ pc[t] = "write" /\ x' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Inc(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* No lost update: when both threads finish, both increments are counted.
NoLostUpdate == (\A t \in Threads : pc[t] = "done") => x = 2

====
"""


@pytest.mark.skipif(shutil.which("java") is None, reason="needs java for TLC")
def test_mcp_module_check_on_a_java_tree_resolves_java_tags(tools, tmp_path):
    # module_check reads the Java index, so @code fx.Volatiles.Counter.x resolves and TLC runs
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "v0"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "skeleton tests run outside a run")
    d = root / ".deixon"                   # a Java bundle's specs sit at its module root
    d.mkdir(parents=True, exist_ok=True)
    (d / "Counter.tla").write_text(COUNTER_SPEC)
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoLostUpdate\n")
    out = _call(tools, "module_check", root=str(root), bundle="fx", module="Counter", cfg="Counter.cfg")
    assert out.get("refused") is None, out
    assert out["outcome"] == "violated" and out["violated"] == "NoLostUpdate"


def test_a_java_bundle_s_spec_directory_is_its_module_root(tmp_path):
    # beside the nearest build file above the package; else above a standard src/main/java; never inside
    # the package's own directories (where they used to go)
    from deixon_engine.layout import module_spec_dir
    root = tmp_path / "multi"
    pkg = root / "mod-a" / "src" / "main" / "java" / "org" / "x"
    pkg.mkdir(parents=True)
    (pkg / "A.java").write_text("package org.x;\npublic class A { int f; }\n")
    (root / "mod-a" / "pom.xml").write_text("<project/>")
    ix = java_inputs(root).index
    assert module_spec_dir(ix, ix.bundle_of("org.x")) == (root / "mod-a" / ".deixon").resolve()
    (root / "mod-a" / "pom.xml").unlink()
    ix = java_inputs(root).index
    assert module_spec_dir(ix, ix.bundle_of("org.x")) == (root / "mod-a" / ".deixon").resolve()



def test_mcp_temporal_questions_on_a_java_tree_lists_java_operations(tools, tmp_path):
    # the Java index's methods, not a Python index of the Java tree (which found none); no synthetic
    # lambda or anonymous-class method is an operation
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "v0"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "skeleton tests run outside a run")
    out = _call(tools, "temporal_questions", root=str(root))
    ops = {o["op"] for o in out["F4"]["operations"]}
    assert "fx.Callbacks.Anon.get" in ops                 # a Python index of this tree finds no operation at all
    from deixon_engine.deploy.temporal import progress_candidates
    every = {o["op"] for o in progress_candidates(java_inputs(root).index, limit=500)}
    assert "fx.Waits.shutdown" in every and not any("$" in o for o in every)   # not make$anon@6:16.close


def test_the_build_file_wins_over_the_source_layout(tmp_path):
    # a non-standard source root (code/java): the build file's directory, not the source root's parent
    from deixon_engine.layout import module_spec_dir
    root = tmp_path / "odd"
    pkg = root / "mod-a" / "code" / "java" / "org" / "x"
    pkg.mkdir(parents=True)
    (pkg / "A.java").write_text("package org.x;\npublic class A { int f; }\n")
    (root / "mod-a" / "build.gradle").write_text("")
    ix = java_inputs(root).index
    assert module_spec_dir(ix, ix.bundle_of("org.x")) == (root / "mod-a" / ".deixon").resolve()
    (root / "mod-a" / "build.gradle").unlink()
    ix = java_inputs(root).index
    assert module_spec_dir(ix, ix.bundle_of("org.x")) == (root / "mod-a" / "code" / ".deixon").resolve()


def test_a_java_lambda_is_cited_with_a_hash_and_resolves(inputs):
    # an @ would end the tag (start$lambda@77:24 was cut to ...start); the skeleton writes #, the index reads it
    from deixon_engine.tla.text import tla_tags
    from deixon_engine.trace.tags import code_ref_uses_line_number
    sk = _skeleton(inputs)
    assert "@code fx.LocalLocks.Copy.start$lambda#77:24" in sk.text
    assert tla_tags("\\* @code fx.LocalLocks.Copy.start$lambda#77:24").code == ["fx.LocalLocks.Copy.start$lambda#77:24"]
    assert inputs.index.resolve("fx.LocalLocks.Copy.start$lambda#77:24").name == "fx.LocalLocks.Copy.start$lambda@77:24"
    assert not code_ref_uses_line_number("fx.LocalLocks.Copy.start$lambda#77:24")
    assert code_ref_uses_line_number("pkg.mod.f#12") and code_ref_uses_line_number("pkg/mod.py:40")
