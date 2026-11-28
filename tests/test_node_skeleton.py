"""Both skeleton arms read Node rows (TLA+ reachability/state from facts, Alloy fields/ops from rows)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def access(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "access"
    shutil.copytree(FIX / "access", root)
    note_stateless(str(root), "node skeleton tests run outside a run")
    return str(root)


@pytest.fixture()
def classes(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "classes"
    shutil.copytree(FIX / "classes", root)
    note_stateless(str(root), "node skeleton tests run outside a run")
    return str(root)


def _bundle(root):
    from deixon_engine.index.node import node_inputs
    return "+".join(node_inputs(root).index.bundles[0])


def test_tla_slice_declares_row_state_with_resolving_cites(access, tools):
    out = tools["generate_skeleton"].fn(root=access, bundle=_bundle(access),
                                        functions=["loads.Slots.put", "loads.Slots.get"],
                                        module="SlotsSlice")
    assert "@code loads.Slots.slots" in out["text"]
    assert "@code loads.Slots.get" in out["text"] and "@code loads.Slots.put" in out["text"]
    assert "written by Slots.put; accessed by Slots.get, Slots.put" in out["text"]
    assert "models loads.Slots.slots (no code symbol to cite)" not in out["text"]


def test_tla_callees_follow_facts_edges(access, tools):
    from deixon_engine.index.node import node_inputs
    from deixon_engine.skeleton.tla import _Source, _callees
    ix = node_inputs(access).index
    src = _Source(ix)
    reached = _callees(src, ["loads.Slots.put"], set(ix.modules), facts=node_inputs(access).facts)
    assert reached == ["loads.Slots.put"]  # put calls nothing: the closure is itself, from rows
    out = tools["generate_skeleton"].fn(root=access, bundle=_bundle(access),
                                        functions=["loads.readAll"], module="TrySlice")
    assert "@code loads.readAll" in out["text"]


def test_alloy_typed_fields_and_ops(classes, tools):
    out = tools["generate_alloy_skeleton"].fn(root=classes, class_ref="counter.Counter",
                                              pattern="relational-properties")
    assert out["fields"] == ["n"] and out["operations"] == ["bump", "read"]
    assert out["omitted"] == ["name: string, not a container or an integer: omitted"]


def test_alloy_untyped_item_field_reads_as_container(access, tools):
    out = tools["generate_alloy_skeleton"].fn(root=access, class_ref="loads.Slots",
                                              pattern="relational-properties")
    assert out["fields"] == ["slots"] and out["operations"] == ["put", "get"]
    assert out["omitted"] == []


def test_the_node_memory_model_lives_in_model_slice_only():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    texts = {p.name: p.read_text() for p in skills.glob("*.md")}
    homes = [n for n, t in texts.items() if "## The Node.js memory model" in t]
    assert homes == ["model-slice.md"]
    section = texts["model-slice.md"].split("## The Node.js memory model", 1)[1].split("## Classifying", 1)[0]
    for must in ("runs to completion", "SharedArrayBuffer", "structured-clone", "postMessage",
                 "stale", "transfer", "Atomics.wait", "pc[Notifier]", "no join"):
        assert must in section
    for forbidden in ("piscina", "kafkajs", "tinypool", "workerpool", "moleculer", "discord",
                      "undici", "socket.io", "mqtt", "mocha"):
        assert forbidden not in section


HANDSHAKE = """---- MODULE NodeHandshake ----
EXTENDS Integers
CONSTANT Threads, Waiter, Notifier
ASSUME {Waiter, Notifier} = Threads
VARIABLES pc, flag
vars == <<pc, flag>>
TypeOK == pc \\in [Threads -> {"wait", "notify", "done"}] /\\ flag \\in BOOLEAN
Init == pc = [t \\in Threads |-> IF t = Waiter THEN "wait" ELSE "notify"] /\\ flag = FALSE
Notify == /\\ pc[Notifier] = "notify"
          /\\ flag' = TRUE /\\ pc' = [pc EXCEPT ![Notifier] = "done"]
Wait == /\\ pc[Waiter] = "wait" /\\ flag
        /\\ pc' = [pc EXCEPT ![Waiter] = "done"] /\\ UNCHANGED flag
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == Notify \\/ Wait \\/ Done
Spec == Init /\\ [][Next]_vars /\\ WF_vars(Next)
BothDone == []<>((pc[Waiter] = "done") /\\ (pc[Notifier] = "done"))
====
"""

HANDSHAKE_CFG = """CONSTANTS Threads = {w, n} Waiter = w Notifier = n
SPECIFICATION Spec
INVARIANT TypeOK
PROPERTY BothDone
"""


def test_tlc_judges_the_handshake_miniature(tmp_path):
    from deixon_engine.mcp.server import build_server
    (tmp_path / "NodeHandshake.tla").write_text(HANDSHAKE)
    (tmp_path / "NodeHandshake.cfg").write_text(HANDSHAKE_CFG)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["tla_check"].fn(module=str(tmp_path / "NodeHandshake.tla"),
                                cfg=str(tmp_path / "NodeHandshake.cfg"))
    assert out["outcome"] == "clean", out
