"""The kind of a confirmed Node counterexample, decided in the model.

The first stub (`kind_note`, kind always None) is replaced by the whole-call re-check with
Node-built inputs: loop tasks that fail only through the loop's interleaving read
``ordering``, worker-involving failures needing two threads read ``race``, and
single-threaded failures read ``deterministic``. Undetermined keeps its reason, never a
guess. Specs written here, checked by TLC, confirmed by ``confirm_node`` against
``tests/fixtures/node/confirm`` (extracted, never run).
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "confirm"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


TEMPLATE = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code counter.total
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
Init == x = 0 /\ tmp = [t \in {threads} |-> 0] /\ pc = [t \in {threads} |-> "r"]

\* @origin agent
{atag}
ReadA == pc["a"] = "r" /\ tmp' = [tmp EXCEPT !["a"] = x] /\ pc' = [pc EXCEPT !["a"] = "w"] /\ UNCHANGED x

\* @origin agent
{atag}
WriteA == pc["a"] = "w" /\ x' = tmp["a"] + 1 /\ pc' = [pc EXCEPT !["a"] = "done"] /\ UNCHANGED tmp

\* @origin agent
TypeOK == x \in 0..2 /\ tmp \in [{threads} -> 0..2] /\ pc \in [{threads} -> {{"r", "w", "done"}}]

\* @origin agent
Next == ReadA \/ WriteA

\* @origin agent
\* Test invariant, violated on purpose: the single increment counts.
SingleUncounted == (pc["a"] = "done") => (x = 0)

====
"""

TWO = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code counter.total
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


def _confirm(q, tmp_path, name, text, cfg_text="INIT Init\nNEXT Next\nINVARIANT TypeOK\n"):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    spec = tmp_path / f"{name}.tla"
    spec.write_text(text)
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text(cfg_text)
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


def _tag(f):
    return f"\\* @code {f}" if f else "\\* an environment step: no project function"


def test_two_loop_callers_read_ordering(q, tmp_path):
    t = TWO.format(name="LoopOrdering", atag=_tag("counter.bump"), btag=_tag("counter.bump"))
    c = _confirm(q, tmp_path, "LoopOrdering", t,
                 "INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    assert c.verdict == "confirmed", c.reasons
    assert c.kind == "ordering", c.kind_reason
    assert c.kind_order == []
    assert "one Node event loop" in c.kind_reason and "(0 suspendable labels)" not in c.kind_reason


def test_single_thread_reads_deterministic(q, tmp_path):
    t = TEMPLATE.format(name="Single", threads='{"a"}', atag=_tag("counter.bump"))
    c = _confirm(q, tmp_path, "Single", t, "INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT SingleUncounted\n")
    assert c.verdict == "confirmed", c.reasons
    assert c.kind == "deterministic", c.kind_reason


def test_unconfirmed_keeps_no_kind(q, tmp_path):
    t = TWO.format(name="NoKind", atag=_tag(None), btag=_tag(None))
    c = _confirm(q, tmp_path, "NoKind", t, "INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    assert c.verdict != "confirmed"
    assert c.kind is None


def test_loop_task_needs_known_functions_without_worker_contexts():
    from deixon_engine.confirm_node import _is_loop_task
    steps = [SimpleNamespace(thread="a", action="ReadA"), SimpleNamespace(thread="a", action="WriteA")]
    fn_of = {"ReadA": "counter.bump", "WriteA": "counter.bump"}
    loop = SimpleNamespace(contexts=lambda f: {"caller"})
    assert _is_loop_task(loop, fn_of, steps, "a") is True
    worker = SimpleNamespace(contexts=lambda f: {"caller", "thread:job.run"})
    assert _is_loop_task(worker, fn_of, steps, "a") is False
    libcb = SimpleNamespace(contexts=lambda f: {"callback:pool"})
    assert _is_loop_task(libcb, fn_of, steps, "a") is False
    assert _is_loop_task(loop, {}, steps, "a") is False


def test_bounds_name_await_functions(q):
    assert q.awaits("counter.bump") == [5]
    assert q.awaits("counter.tick") == []
    assert q.awaits("no.such.fn") == []


def test_fn_of_prefers_code_tags():
    from deixon_engine.confirm_node import _fn_of
    mod = SimpleNamespace(definitions={
        "ReadA": SimpleNamespace(tags=SimpleNamespace(code=["counter.bump"]))})
    q = SimpleNamespace(is_function=lambda c: True, name=lambda f: f,
                        function_at=lambda fi, ln: "other.fn")
    assert _fn_of(q, mod, {}) == {"ReadA": "counter.bump"}


def test_loop_bounds_cover_labels_of_await_functions(tmp_path):
    from deixon_engine.confirm_node import _node_loop_bounds
    from deixon_engine.tla.text import load_module
    spec = tmp_path / "B.tla"
    spec.write_text(TWO.format(name="B", atag=_tag("counter.bump"), btag=_tag("counter.bump")))
    mod = load_module(spec)
    fn_of = {"ReadA": "counter.bump", "WriteA": "counter.bump",
             "ReadB": "counter.bump", "WriteB": "counter.bump"}
    steps = [SimpleNamespace(thread=t, action=a) for t in ("a", "b")
             for a in ("ReadA", "WriteA", "ReadB", "WriteB")]
    q = SimpleNamespace(awaits=lambda f: [5])
    bounds = _node_loop_bounds(q, mod, fn_of, "pc", {"a", "b"}, steps)
    assert bounds and all("counter.bump has awaits" in w for w in bounds.values())
