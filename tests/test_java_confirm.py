"""Static confirmation of Java counterexamples through the query interface.

Small specs written here, checked by TLC (``checker.tlc.run_tlc``), confirmed by ``confirm_java`` against the Java
fixture ``tests/fixtures/java/v0`` (extracted, never compiled or run). Each spec is a lost update between two modelled
threads, ``a`` and ``b``: each reads ``x`` into a ghost, then writes it back plus one; which code each step runs is the
actions' ``@code`` tags, so one template gives every verdict."""
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR

FIX = Path(__file__).parent / "fixtures" / "java" / "v0"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")

TEMPLATE = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    {xtag}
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
Init == x = 0 /\ tmp = [t \in {{"a", "b"}} |-> 0] /\ pc = [t \in {{"a", "b"}} |-> "r"]

\* @origin agent
{atag}
ReadA == pc["a"] = "r" /\ tmp' = [tmp EXCEPT !["a"] = x] /\ pc' = [pc EXCEPT !["a"] = "w"] /\ UNCHANGED x

\* @origin agent
{atag}
WriteA == pc["a"] = "w" /\ x' = tmp["a"] + 1 /\ pc' = [pc EXCEPT !["a"] = "done"] /\ UNCHANGED tmp

\* @origin agent
{btag}
ReadB == pc["b"] = "r" /\ tmp' = [tmp EXCEPT !["b"] = x] /\ pc' = [pc EXCEPT !["b"] = "w"] /\ UNCHANGED x

\* @origin agent
{btag}
WriteB == pc["b"] = "w" /\ x' = tmp["b"] + 1 /\ pc' = [pc EXCEPT !["b"] = "done"] /\ UNCHANGED tmp

\* @origin agent
TypeOK == x \in 0..2 /\ tmp \in [{{"a", "b"}} -> 0..2] /\ pc \in [{{"a", "b"}} -> {{"r", "w", "done"}}]

\* @origin agent
Next == ReadA \/ WriteA \/ ReadB \/ WriteB

\* @origin agent
\* No lost update: once both threads are done, both increments are counted.
NoLostUpdate == (pc["a"] = "done" /\ pc["b"] = "done") => x = 2

====
"""


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import JavaQueries
    return JavaQueries(FIX)


def _confirm(q, tmp_path, name, a, b, x="fx.Volatiles.Counter.x", external=None):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_java import confirm_counterexample
    xtag = f"\\* @external {external}" if external else f"\\* @code {x}"
    tag = lambda f: f"\\* @code {f}" if f else "\\* an environment step: no project function"   # noqa: E731
    spec = tmp_path / f"{name}.tla"
    spec.write_text(TEMPLATE.format(name=name, xtag=xtag, atag=tag(a), btag=tag(b)))
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


THREAD = "fx.Volatiles.Counter.start$lambda#56:24"     # a lambda, cited with # (an @ ends a tag)
CALLER = "fx.Volatiles.Counter.inc"


def test_a_thread_against_the_caller_is_confirmed(q, tmp_path):
    c = _confirm(q, tmp_path, "LostUpdate", THREAD, CALLER)
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "java"
    assert any("Java memory model" in a for a in c.assumptions)
    # the contexts pass rests on one shared object, paired by class
    assert c.depends_on and all("by class, not by instance" in d for d in c.depends_on)


def test_t1_not_checked_states_the_java_flow_bounds(q, tmp_path):
    c = _confirm(q, tmp_path, "LostUpdateNC", THREAD, CALLER)
    assert not any("not answered for Java" in n for n in c.not_checked)
    assert any("three deep" in n for n in c.not_checked)


def test_two_caller_threads_depend_on_sharing(q, tmp_path):
    c = _confirm(q, tmp_path, "Callers", CALLER, CALLER)
    assert c.verdict == "confirmed" and c.depends_on and "sharing" in c.depends_on[0]


def test_one_single_worker_pool_cannot_interrupt_itself(q, tmp_path):
    c = _confirm(q, tmp_path, "Single", "fx.Pools.Single.bump", "fx.Pools.Single.bump", x="fx.Pools.Single.x")
    assert c.verdict == "refuted" and any("one thread" in r for r in c.reasons)


def test_a_lock_both_steps_enter_with_refutes(q, tmp_path):
    c = _confirm(q, tmp_path, "Held", "fx.Held.Both.bump", "fx.Held.Both.drop", x="fx.Held.Both.x")
    assert c.verdict == "refuted" and any("fx.Held.Both.m" in r for r in c.reasons)


def test_a_step_whose_code_never_writes_the_variable_mismatches(q, tmp_path):
    c = _confirm(q, tmp_path, "Mismatch", THREAD, "fx.Locks.Plain.get")
    assert c.verdict == "mismatch" and any("abstraction mismatch" in r for r in c.uncertain)


def test_an_environment_step_leaves_it_uncertain(q, tmp_path):
    c = _confirm(q, tmp_path, "Env", THREAD, None)
    assert c.verdict == "uncertain" and any("environment step" in r for r in c.uncertain)


def test_an_external_variable_needs_its_call_in_the_region(q, tmp_path):
    # fx.Held.Chain.a reaches c() through b(): a transitive, resolved call
    c = _confirm(q, tmp_path, "Ext", "fx.Held.Chain.a", "fx.Held.Chain.a", external="fx.Held.Chain.c")
    assert all(e.status == "pass" for e in c.effects if "writes x" in e.reason)
    c = _confirm(q, tmp_path, "ExtMiss", "fx.Held.Chain.a", "fx.Locks.Plain.get", external="fx.Held.Chain.c")
    assert c.verdict == "mismatch"


def test_the_queries_on_known_fixture_functions(q):
    assert q.contexts("fx.Volatiles.Counter.inc") == {"caller"}
    assert q.one_thread("pool:fx.Pools.Single.bump") is True and q.one_thread("caller") is False
    assert q.entry_locks("fx.Held.Both.drop", "caller") == frozenset({"fx.Held.Both.m"})
    assert "monitor:fx.Locks.CalleeHeld" in q.region_locks("fx.Locks.CalleeHeld.get")
    assert q.writes("fx.Held.Chain.a", "fx.Held.Chain.y")[0].function == "fx.Held.Chain.c"
    assert q.makes_call("fx.Held.Chain.a", "fx.Held.Chain.c").how == "resolved"
    assert q.interleaving_point("fx.Held.Chain.a", "fx.Held.Chain.c")[0] is True
    # flows are answered now; across two functions a flow is not decided
    from deixon_engine.queries import Site
    assert q.flows(Site("fx.Held.Chain.a", "", 1), Site("fx.Held.Chain.c", "", 1)).answer == "unknown"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_mcp_confirm_counterexample_on_a_java_tree(tools, tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "v0"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "confirm tests run outside a run")
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "LostUpdate.tla").write_text(TEMPLATE.format(name="LostUpdate", xtag="\\* @code fx.Volatiles.Counter.x",
                                                      atag=f"\\* @code {THREAD}", btag=f"\\* @code {CALLER}"))
    (d / "LostUpdate.cfg").write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    out = tools["confirm_counterexample"].fn(root=str(root), bundle="fx", module="LostUpdate", cfg="LostUpdate.cfg")
    assert out.get("refused") is None, out
    assert out["confirmation"]["verdict"] == "confirmed" and out["evidence"] == "statically confirmed"


LOCATED = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code fx.Held.Partial.{var}
    v,
    \* @origin agent
    \* @ghost
    tmp,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<v, tmp, pc>>

\* @origin agent
TypeOK == v \in 0..2 /\ tmp \in [{{"a", "b"}} -> 0..2] /\ pc \in [{{"a", "b"}} -> {{"r", "w", "{alast}"}}]

\* @origin agent
Init == v = 0 /\ tmp = [t \in {{"a", "b"}} |-> 0] /\ pc = [t \in {{"a", "b"}} |-> "r"]

\* @origin agent
\* @code fx.Held.Partial.start$lambda#57:24
\* @at src/main/java/fx/Held.java: "{afrag}" within Held.Partial.start
ReadA == pc["a"] = "r" /\ tmp' = [tmp EXCEPT !["a"] = v] /\ pc' = [pc EXCEPT !["a"] = "w"] /\ UNCHANGED v

\* @origin agent
\* @code fx.Held.Partial.start$lambda#57:24
\* @at src/main/java/fx/Held.java: "{awfrag}" within Held.Partial.start
WriteA == pc["a"] = "w" /\ v' = tmp["a"] + 1 /\ pc' = [pc EXCEPT !["a"] = "{alast}"] /\ UNCHANGED tmp

\* @origin agent
\* @code fx.Held.Partial.work
\* @at src/main/java/fx/Held.java: "{bfrag}" within Held.Partial.work
ReadB == pc["b"] = "r" /\ tmp' = [tmp EXCEPT !["b"] = v] /\ pc' = [pc EXCEPT !["b"] = "w"] /\ UNCHANGED v

\* @origin agent
\* @code fx.Held.Partial.work
\* @at src/main/java/fx/Held.java: "{bfrag}" within Held.Partial.work
WriteB == pc["b"] = "w" /\ v' = tmp["b"] + 1 /\ pc' = [pc EXCEPT !["b"] = "done"] /\ UNCHANGED tmp

\* @origin agent
Next == ReadA \/ WriteA \/ ReadB \/ WriteB

\* @origin agent
\* No lost update: once both threads are past their writes, both increments are counted.
NoLostUpdate == (pc["a"] # "r" /\ pc["a"] # "w" /\ pc["b"] = "done") => v = 2

====
"""


def _located(q, tmp_path, name, var, afrag, bfrag, alast="done", b_after_a=False, awfrag=None):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_java import confirm_counterexample
    spec = tmp_path / f"{name}.tla"
    text = LOCATED.format(name=name, var=var, afrag=afrag, awfrag=awfrag or afrag, bfrag=bfrag, alast=alast)
    if b_after_a:      # b writes only after a has finished: a's last step is then followed by b's write
        text = text.replace('WriteB == pc["b"] = "w" /\\', f'WriteB == pc["b"] = "w" /\\ pc["a"] = "{alast}" /\\')
    spec.write_text(text)
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


def test_steps_located_inside_both_blocks_are_refuted_by_the_lock(q, tmp_path):
    # y = 1 and y = 2 are each inside synchronized (m): a thread parked there holds m
    c = _located(q, tmp_path, "InBlocks", "y", "y = 1;", "y = 2;")
    assert c.verdict == "refuted" and any("fx.Held.Partial.m" in r and "parked" in r for r in c.reasons)
    assert c.locations["ReadA"]["line"] == 60 and c.locations["ReadA"]["function"].endswith("start$lambda@57:24")


def test_steps_located_outside_the_blocks_pass_where_whole_functions_could_not_decide(q, tmp_path):
    # x = 1 and x = 2 are before each block: no lock held there; the whole-function rule was uncertain
    c = _located(q, tmp_path, "OutBlocks", "x", "x = 1;", "x = 2;")
    assert c.verdict == "confirmed", c.uncertain
    from deixon_engine.confirm_java import _locks_check
    assert _locks_check(q, ["fx.Held.Partial.start$lambda@57:24"], ["fx.Held.Partial.work"], "a", "b").status == \
        "uncertain"


def test_a_final_label_naming_no_action_falls_back_and_says_so(q, tmp_path):
    c = _located(q, tmp_path, "Parked", "x", "x = 1;", "x = 2;", alast="elsewhere", b_after_a=True)
    assert any("names no located action" in r for r in c.uncertain)


def test_a_final_label_naming_an_action_parks_the_thread_there(q, tmp_path):
    # a ends at "reada": parked at ReadA's line (x = 1, outside the block): the lock check is located, and passes
    c = _located(q, tmp_path, "ParkedAt", "x", "x = 1;", "x = 2;", alast="reada", b_after_a=True)
    assert c.verdict == "confirmed", c.uncertain
    assert any(x.kind == "locks" and "parked at src/main/java/fx/Held.java:58" in x.reason
               for p in c.preemptions for x in p.checks)


def test_a_line_after_a_block_holds_no_lock(q, tmp_path):
    # y = 3 and y = 4 follow each synchronized (m) block: m was released there
    c = _located(q, tmp_path, "AfterBlocks", "y", "y = 3;", "y = 4;")
    assert c.verdict == "confirmed", c.reasons + c.uncertain


def test_a_paused_thread_is_parked_at_its_next_steps_location(q, tmp_path):
    # a reads inside the block (y = 1), then is parked where it writes (y = 3, after the block): b's y = 2 inside the
    # block does not meet a held m. Parked at its own read's line it would seem to hold m
    c = _located(q, tmp_path, "NextLoc", "y", "y = 1;", "y = 2;", awfrag="y = 3;")
    assert all(not ("refuted" == x.status and x.kind == "locks") for p in c.preemptions for x in p.checks
               if p.thread == "a" and p.step == "reada"), c.reasons

