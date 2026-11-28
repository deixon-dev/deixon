"""A spec can name a Java ``synchronized`` monitor. Fixture
``tests/fixtures/java/monitor``: ``mon.Book.reserve`` is ``synchronized`` and checks then puts; ``force`` puts with no
lock; ``version`` is a static ``synchronized`` method."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.queries import JavaQueries
from deixon_engine.skeleton.tagged_forms import names_code
from deixon_engine.survey.coverage import coverage_map

ROOT = Path(__file__).parent / "fixtures" / "java" / "monitor"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")
SPEC = r"""---- MODULE Hold ----
EXTENDS Integers

VARIABLES
    \* @code mon.Book.holder
    holder,
    \* @code monitor:mon.Book
    owner,
    pc

vars == <<holder, owner, pc>>

TypeOK == holder \in {"none", "r", "f"} /\ owner \in {"none", "r"}
          /\ pc \in [{"r", "f"} -> {"start", "check", "put", "unlock", "done"}]

Init == holder = "none" /\ owner = "none" /\ pc = [t \in {"r", "f"} |-> "start"]

\* @code mon.Book.reserve
\* @at src/main/java/mon/Book.java: public synchronized boolean reserve within Book.reserve
Lock == pc["r"] = "start" /\ owner = "none" /\ owner' = "r" /\ pc' = [pc EXCEPT !["r"] = "check"] /\ UNCHANGED holder

\* @code mon.Book.reserve
\* @at src/main/java/mon/Book.java: if (holder.containsKey(seat)) { within Book.reserve
Check == pc["r"] = "check" /\ pc' = [pc EXCEPT !["r"] = IF holder = "none" THEN "put" ELSE "unlock"] /\ UNCHANGED <<holder, owner>>

\* @code mon.Book.reserve
\* @at src/main/java/mon/Book.java: holder.put(seat, customer); within Book.reserve
Put == pc["r"] = "put" /\ holder' = "r" /\ pc' = [pc EXCEPT !["r"] = "unlock"] /\ UNCHANGED owner

\* @code mon.Book.reserve
\* @at src/main/java/mon/Book.java: return true; within Book.reserve
Unlock == pc["r"] = "unlock" /\ owner' = "none" /\ pc' = [pc EXCEPT !["r"] = "done"] /\ UNCHANGED holder

\* @code mon.Book.force
\* @at src/main/java/mon/Book.java: holder.put(seat, customer); within Book.force
Force == pc["f"] = "start" /\ holder' = "f" /\ pc' = [pc EXCEPT !["f"] = "done"] /\ UNCHANGED owner

Done == (\A t \in {"r", "f"} : pc[t] = "done") /\ UNCHANGED vars

Next == Lock \/ Check \/ Put \/ Unlock \/ Force \/ Done

Spec == Init /\ [][Next]_vars

\* What reserve saw free is still free when it puts.
SawFree == pc["r"] = "put" => holder = "none"
\* Once reserve has put and returned, the seat stays its customer's.
Kept == pc["r"] = "done" /\ holder # "none" => holder = "r"
====
"""


@pytest.fixture(scope="module")
def index():
    return java_inputs(ROOT).index


def test_the_monitor_forms_name_code_and_others_do_not(index):
    assert names_code(index, "monitor:mon.Book") and names_code(index, "monitor:mon.Book.class")
    assert names_code(index, "monitor:mon.Book.holder")                   # synchronized (lockField)
    assert not names_code(index, "monitor:mon.Nope") and not names_code(index, "monitor:mon.Book.reserve")
    assert not names_code(index, "monitor:")


def test_a_monitor_variable_s_steps_match_the_code(tmp_path):
    spec, cfg = tmp_path / "Hold.tla", tmp_path / "Hold.cfg"
    spec.write_text(SPEC)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Kept\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant"
    c = confirm_counterexample(JavaQueries(ROOT), run, spec, cfg)
    assert c.verdict == "confirmed"
    owner = [e for e in c.effects if "writes owner" in e.reason]
    assert owner and all(e.status == "pass" and "monitor:mon.Book" in e.reason for e in owner)


def test_the_coverage_map_does_not_call_the_tag_stale(tmp_path):
    root = tmp_path / "monitor"
    shutil.copytree(ROOT, root)
    (root / ".deixon").mkdir()
    (root / ".deixon" / "Hold.tla").write_text(SPEC)
    rows = [r for r in coverage_map(java_inputs(root).index) if any("Hold.tla" in x for x in r.specs)]
    assert rows and not any("monitor:mon.Book" in t for r in rows for t in r.stale_tags)


def test_module_check_accepts_the_tagged_spec(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    root = tmp_path / "monitor"
    shutil.copytree(ROOT, root)
    note_stateless(str(root), "tag tests run outside a run")
    (root / ".deixon").mkdir(exist_ok=True)
    (root / ".deixon" / "Hold.tla").write_text(SPEC)
    (root / ".deixon" / "Hold.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT SawFree\n"
                                                   "INVARIANT Kept\n")
    out = build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn(
        root=str(root), bundle="mon", module="Hold", cfg="Hold.cfg")
    assert "refused" not in out and out["outcome"] == "violated", out
