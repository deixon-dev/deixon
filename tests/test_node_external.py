"""An `@external` effect the region cannot corroborate reads uncertain, not mismatch.

Some `@external` mismatches (real ones among them) came where the attributed call
hides where the facts cannot see (nested `.apply` handlers, chained calls). Absence there
is not evidence of absence: Node-only (Java and Go are not covered yet), downgrade-only (the
makes_call pass tier stands), and nothing filed moves (mismatches never file).
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "kind_external"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _tags(external=(), code=()):
    tags = SimpleNamespace(code=list(code))
    tags.external_calls = lambda: list(external)
    return tags


def _made_no_call():
    return SimpleNamespace(made=False, how="", sites=[])


def test_external_silent_region_is_uncertain_on_node():
    from deixon_engine.confirm_java import _effect
    q = SimpleNamespace(language="node", makes_call=lambda f, c: _made_no_call(),
                        unresolved_calls=lambda f: [])
    c = _effect(q, ["hub.listenDistEvent"], "mbox", ["external"], _tags(("Queue.distEmit",)), "step 0")
    assert c.status == "uncertain" and "cannot corroborate or deny" in c.reason


def test_external_silent_region_still_mismatches_off_node():
    from deixon_engine.confirm_java import _effect
    q = SimpleNamespace(language="java", makes_call=lambda f, c: _made_no_call(),
                        unresolved_calls=lambda f: [])
    c = _effect(q, ["hub.listenDistEvent"], "mbox", ["external"], _tags(("Queue.distEmit",)), "step 0")
    assert c.status == "mismatch"


def test_unattributed_write_still_mismatches_on_node():
    from deixon_engine.confirm_java import _effect
    q = SimpleNamespace(language="node", makes_call=lambda f, c: _made_no_call(),
                        unresolved_calls=lambda f: [], is_lock=lambda r: False,
                        writes=lambda f, r: [])
    c = _effect(q, ["hub.listenDistEvent"], "mbox", ["python-state"], _tags(code=("hub.box",)), "step 0")
    assert c.status == "mismatch"


TEMPLATE = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @external Queue.distEmit
    mbox,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<mbox, pc>>

\* @origin agent
Init == mbox = 0 /\ pc = [t \in {{"a", "b"}} |-> "r"]

\* @origin agent
\* @code hub.listenDistEvent
DeliverA == pc["a"] = "r" /\ mbox' = mbox + 1 /\ pc' = [pc EXCEPT !["a"] = "done"]

\* @origin agent
\* @code hub.listenDistEvent
DeliverB == pc["b"] = "r" /\ mbox' = mbox + 1 /\ pc' = [pc EXCEPT !["b"] = "done"]

\* @origin agent
TypeOK == mbox \in 0..2 /\ pc \in [{{"a", "b"}} -> {{"r", "done"}}]

\* @origin agent
Next == DeliverA \/ DeliverB

\* @origin agent
\* Test invariant, violated on purpose: both deliveries land, so mbox is 2, not 1.
BothLand == (pc["a"] = "done" /\ pc["b"] = "done") => (mbox = 1)

====
"""


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import NodeQueries
    return NodeQueries(FIX)


def test_nested_apply_region_tolerates_its_external(q, tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    spec = tmp_path / "DistEmit.tla"
    spec.write_text(TEMPLATE.format(name="DistEmit"))
    cfg = tmp_path / "DistEmit.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT BothLand\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    c = confirm_counterexample(q, run, spec, cfg)
    assert c.verdict == "uncertain", c.reasons
    assert any("cannot corroborate or deny" in r for r in c.reasons), c.reasons
