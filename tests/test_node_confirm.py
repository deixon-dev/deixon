"""Static confirmation of Node counterexamples through the query interface.

Small specs written here, checked by TLC (``checker.tlc.run_tlc``), confirmed by ``confirm_node`` against the
Node fixture ``tests/fixtures/node/confirm`` (extracted, never run). The lost-update template mirrors Go's:
threads ``a`` and ``b`` read ``total`` into a ghost, then write it back plus one; which code each step runs is
the actions' ``@code`` tags, so one template gives every verdict. Also the ``trace/points`` node arm (``within``
through ``index/node_ranges``).
"""

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "confirm"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")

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
NoLostUpdate == (pc["a"] = "done" /\ pc["b"] = "done") => (x = 2)

====
"""


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import NodeQueries
    return NodeQueries(FIX)


def _confirm(q, tmp_path, name, a, b, x="counter.total"):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    xtag = f"\\* @code {x}"
    tag = lambda f: f"\\* @code {f}" if f else "\\* an environment step: no project function"   # noqa: E731
    spec = tmp_path / f"{name}.tla"
    spec.write_text(TEMPLATE.format(name=name, xtag=xtag, atag=tag(a), btag=tag(b)))
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


def test_two_loop_callers_confirm_with_the_node_model(q, tmp_path):
    c = _confirm(q, tmp_path, "LostUpdate", "counter.bump", "counter.bump")
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "node"
    assert any("Node memory model" in a for a in c.assumptions)
    assert c.depends_on == []


def test_located_steps_confirm_through_points(q, tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    atag = "\\* @code counter.bump\n\\* @at counter.js: const t = total within counter.bump"
    btag = "\\* @code counter.bump\n\\* @at counter.js: total = t + 1 within counter.bump"
    spec = tmp_path / "Located.tla"
    spec.write_text(TEMPLATE.format(name="Located", xtag="\\* @code counter.total", atag=atag, btag=btag))
    cfg = tmp_path / "Located.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    c = confirm_counterexample(q, run, spec, cfg)
    assert c.verdict == "confirmed", c.reasons
    assert c.locations["ReadA"]["line"] == 4 and c.locations["WriteB"]["line"] == 6


def test_a_step_whose_code_never_writes_the_variable_mismatches(q, tmp_path):
    c = _confirm(q, tmp_path, "NeverWrites", "counter.bump", "counter.read", x="counter.total")
    assert c.verdict == "mismatch" and any("never does" in r for r in c.reasons)


def test_a_pause_with_no_await_on_the_loop_is_uncertain_not_confirmed(tmp_path):
    from deixon_engine.queries import NodeQueries
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "package.json").write_text('{"name": "fx-sync", "version": "1.0.0"}')
    (tree / "sync.js").write_text("let total = 0;\n\nfunction bumpSync() {\n  const t = total;\n"
                                  "  total = t + 1;\n}\n\nmodule.exports = { bumpSync };\n")
    q2 = NodeQueries(tree)
    assert q2.contexts("sync.bumpSync") == {"caller"} and q2.awaits("sync.bumpSync") == []
    c = _confirm(q2, tmp_path, "SyncPause", "sync.bumpSync", "sync.bumpSync", x="sync.total")
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    assert any("no await" in r for r in c.reasons), c.reasons

def test_node_queries_answer_from_facts(q):
    assert q.language == "node"
    assert q.contexts("counter.bump") == {"caller"}
    assert q.one_thread("caller") is False
    assert q.entry_locks("counter.bump", "caller") == frozenset()
    assert q.writes("counter.bump", "counter.total") != []
    assert q.writes("counter.read", "counter.total") == []
    assert q.is_lock("counter.total") is False
    assert q.unresolved_calls("counter.bump") == []
    assert q.function_at("counter.js", 6) == "counter.bump"
    assert q.span("counter.bump") == (3, 7)


def test_points_within_resolves_through_node_ranges():
    from deixon_engine.trace.points import resolve_point
    access = Path(__file__).parent / "fixtures" / "node" / "access"
    assert resolve_point(access, "loads.js", "this.slots[k] = v", within="loads.Slots.put") == 21
    assert resolve_point(access, "loads.js", "m[i][0]", within="readAll") == 8
    classes = Path(__file__).parent / "fixtures" / "node" / "classes"
    assert resolve_point(classes, "counter.ts", "this.n += by", within="counter.Counter.bump") == 14
