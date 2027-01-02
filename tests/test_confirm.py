"""Static confirmation of TLC counterexamples (src/deixon_engine/confirm.py).

Every case runs real TLC on a spec over tests/fixtures/confirm/confapp, whose code is never imported
or run: confirm.py reads it with ast and dis. Each check has a confirming and a refuting case:

    contexts   Service (a worker thread and the user's threads) vs Pump (one worker thread only);
               Counter (the user's threads only) depends on the sharing question, refuted when the
               person answers no; Solo (user-driven sides sharing one static root) is uncertain,
               Duo (two static roots) still confirms
    locks      Counter vs LockedCounter (the read and the write under one lock)
    switch     Counter (a call between the read and the write) vs TightCounter (nothing between:
               refuted under the GIL, confirmed on free-threaded CPython)
    effects    Counter vs a spec whose Read step also writes `hits`, which that code never writes
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import ConfirmRefused, confirm_counterexample, schedule_of
from deixon_engine.deploy.infer import propose
from deixon_engine.facts.pyemit import emit
from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.deploy.model import DeploymentModel, Value, python_runtime
from deixon_engine.deploy.store import ApprovalRefused
from deixon_engine.errors import LintRejected, Refusal
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import lint_at_tags
from deixon_engine.mcp.headless import call_tool
from deixon_engine.mcp.server import build_server
from deixon_engine.repro import FindingLog, FindingRefused
from deixon_engine.sharing import SharingAnswers, resolve_question
from deixon_engine.tla.cfg import TlcConfig
from deixon_engine.tla.text import read_module
from deixon_engine.trace.points import PointError, _from_at, resolve_point, step_points
from deixon_engine.trace.tags import At, parse_tags

FIX = Path(__file__).resolve().parent / "fixtures" / "confirm" / "confapp"
ELICITED = {"action": "accept", "request_id": "t-1", "client": "test"}

HITS = [("    \\* @code {C}.incr.v\n    tmp,", "    \\* @code {C}.incr.v\n    tmp,\n    \\* @code {C}.hits\n    hits,"),
        ("vars == <<val, tmp, pc>>", "vars == <<val, tmp, pc, hits>>"),
        ("          /\\ tmp \\in [Threads -> 0..2]", "          /\\ tmp \\in [Threads -> 0..2]\n          /\\ hits \\in 0..2"),
        ("        /\\ tmp = [t \\in Threads |-> 0]", "        /\\ tmp = [t \\in Threads |-> 0]\n        /\\ hits = 0"),
        ("           /\\ UNCHANGED val\n", "           /\\ hits' = hits + 1\n           /\\ UNCHANGED val\n"),
        ("            /\\ UNCHANGED tmp\n", "            /\\ UNCHANGED <<tmp, hits>>\n")]


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    """A copy of the fixture with one spec per class, made from Counter.tla by renaming the class."""
    root = tmp_path_factory.mktemp("confirm") / "confapp"
    shutil.copytree(FIX, root)
    d = root / "confapp" / ".deixon"

    def variant(name, cls, extra=()):
        text = (d / "Counter.tla").read_text().replace("MODULE Counter", f"MODULE {name}") \
            .replace("Counter.", f"{cls}.")
        points = (d / "Counter.points.json").read_text().replace("Counter.", f"{cls}.")
        for a, b in extra:
            text, points = text.replace(a.format(C=cls), b.format(C=cls)), points.replace(a, b)
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text((d / "Counter.cfg").read_text())
        (d / f"{name}.points.json").write_text(points)

    for cls in ("TightCounter", "LockedCounter", "Service", "Solo", "Duo"):
        variant(cls, cls)
    variant("Pump", "Pump", [("Pump.incr", "Pump._incr")])
    variant("Hits", "Counter", HITS)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def run_of(app, index, name):
    if name not in _RUNS:
        d = app / "confapp" / ".deixon"
        _, run, _ = check_module_spec(index, ("confapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
        _RUNS[name] = run
    return _RUNS[name]


def confirm(app, index, facts, name, runtime="cpython-gil", answers=None, spec=None):
    d = app / "confapp" / ".deixon"
    return confirm_counterexample(index, run_of(app, index, name), spec or d / f"{name}.tla", d / f"{name}.cfg",
                                  runtime=runtime, answers=answers, facts=facts)


def checks(conf, kind):
    return [c for p in conf.preemptions for c in p.checks if c.kind == kind] + \
        [c for c in conf.effects if c.kind == kind]


# ----------------------------------------------------------------------------- strictly static

def test_the_fixture_code_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Service")
    assert not [m for m in sys.modules if m == "confapp" or m.startswith("confapp.")]


# ----------------------------------------------------------------------------- the confirmed case

def test_an_unlocked_lost_update_across_two_contexts_with_a_call_between_is_confirmed(app, index, facts):
    c = confirm(app, index, facts, "Service")
    assert c.violated == "NoLostUpdate" and c.schedule == [["a", "read"], ["b", "read"], ["a", "write"], ["b", "write"]]
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.reasons == []
    ctx = checks(c, "contexts")[0]
    assert ctx.status == "pass" and "different execution contexts" in ctx.reason and "thread:" in ctx.reason
    sw = checks(c, "switch")[0]
    assert sw.status == "pass" and "call note" in sw.reason
    # the Read step writes tmp (a local of incr) and the Write step val (the attribute): both found in the code
    eff = {(e.detail.get("step"), e.detail.get("variable")): e for e in c.effects}
    assert eff[(0, "tmp")].status == "pass" and "Service.incr.v" in eff[(0, "tmp")].reason
    assert eff[(2, "val")].status == "pass" and "Service.val" in eff[(2, "val")].reason
    assert c.not_checked and c.not_checked[0].startswith("branch conditions checked only in part")
    assert not any("sharing" in d for d in c.depends_on)
    assert c.locations["read"]["source"] == "@at on Read" and c.locations["write"]["source"] == "Service.points.json"


# ----------------------------------------------------------------------------- 1. contexts

def test_caller_only_code_depends_on_the_sharing_question(app, index, facts):
    c = confirm(app, index, facts, "Counter")
    assert c.verdict == "confirmed"
    ctx = checks(c, "contexts")[0]
    assert ctx.status == "depends" and ctx.detail["question"] == "sharing:confapp.counters.Counter"
    assert any("Is one `confapp.counters.Counter` object used by several threads" in d for d in c.depends_on)
    assert any("assumed yes" in a for a in c.assumptions)


def test_a_sharing_answer_decides_the_contexts_check(app, index, facts):
    no = {"confapp.counters.Counter": {"shared": False}}
    c = confirm(app, index, facts, "Counter", answers=no)
    assert c.verdict == "refuted" and any("is not used by several threads" in r for r in c.reasons)
    yes = {"confapp.counters.Counter": {"shared": True}}
    c = confirm(app, index, facts, "Counter", answers=yes)
    assert c.verdict == "confirmed" and checks(c, "contexts")[0].status == "pass"
    assert not any("sharing" in d for d in c.depends_on)


def test_steps_that_run_only_on_one_worker_thread_are_refuted(app, index, facts):
    c = confirm(app, index, facts, "Pump")
    assert c.verdict == "refuted"
    assert any("both run only on thread:confapp.counters.Pump._loop" in r for r in c.reasons)


def test_user_driven_sides_sharing_one_static_root_are_uncertain(app, index, facts):
    c = confirm(app, index, facts, "Solo")
    assert c.verdict == "uncertain"
    ctx = [x for x in checks(c, "contexts") if x.status == "uncertain"]
    assert ctx and "single static root" in ctx[0].reason
    assert ctx[0].detail["root"] == "confapp.counters.Solo._on_term"


def test_user_driven_sides_with_two_static_roots_still_confirm(app, index, facts):
    c = confirm(app, index, facts, "Duo")
    assert c.verdict == "confirmed"
    assert checks(c, "contexts")[0].status == "pass"


# ----------------------------------------------------------------------------- 2. locks

def test_two_threads_under_one_lock_are_refuted(app, index, facts):
    c = confirm(app, index, facts, "LockedCounter", runtime="cpython-free-threaded")
    assert c.verdict == "refuted" and c.evidence == "model-level"
    lk = [x for x in checks(c, "locks") if x.status == "refuted"]
    assert lk and "would block on confapp.counters.LockedCounter._lock" in lk[0].reason
    assert checks(confirm(app, index, facts, "Service"), "locks")[0].status == "pass"


# ----------------------------------------------------------------------------- 3. switch points

def test_a_window_with_no_switch_point_is_refuted_under_the_gil_and_confirmed_free_threaded(app, index, facts):
    gil = confirm(app, index, facts, "TightCounter", runtime="cpython-gil")
    assert gil.verdict == "refuted" and any("real only on free-threaded Python" in r for r in gil.reasons)
    free = confirm(app, index, facts, "TightCounter", runtime="cpython-free-threaded")
    assert free.verdict == "confirmed" and checks(free, "switch")[0].reason.startswith("free-threaded")


def test_an_unknown_runtime_gives_both_verdicts_and_depends_on_the_runtime_question(app, index, facts):
    c = confirm(app, index, facts, "TightCounter", runtime="unknown")
    assert c.verdict == "uncertain" and c.by_runtime == {"cpython-gil": "refuted", "cpython-free-threaded": "confirmed"}
    assert any(d.startswith("python_runtime") for d in c.depends_on)
    assert any("depends on the runtime question" in u for u in c.uncertain)
    # where both runtimes agree, the verdict stands
    assert confirm(app, index, facts, "Service", runtime="unknown").verdict == "confirmed"


def test_pypy_switch_points_are_not_modelled(app, index, facts):
    c = confirm(app, index, facts, "Service", runtime="pypy")
    assert c.verdict == "uncertain" and any("PyPy" in u for u in c.uncertain)


def test_a_window_with_no_3x_switch_point_is_confirmed_on_python_2(app, index, facts):
    """TightCounter's window holds no CPython 3.12-3.14 switch point, so it is
    refuted on cpython-gil; Python 2 switches between any two bytecodes, so it is confirmed on cpython2-gil."""
    gil = confirm(app, index, facts, "TightCounter", runtime="cpython-gil")
    assert gil.verdict == "refuted"
    py2 = confirm(app, index, facts, "TightCounter", runtime="cpython2-gil")
    assert py2.verdict == "confirmed"
    sw = checks(py2, "switch")[0]
    assert sw.status == "pass" and "Python 2 with the GIL" in sw.reason
    assert any("Python 2 switch rules applied" in a for a in py2.assumptions)


# ----------------------------------------------------------------------------- 4. effects

def test_a_step_that_writes_what_its_code_never_writes_is_an_abstraction_mismatch(app, index, facts):
    c = confirm(app, index, facts, "Hits", runtime="cpython-free-threaded")
    # a mismatch says the spec does not follow the code; it never refutes the interleaving
    assert c.verdict == "mismatch" and c.reasons and c.reasons[0].startswith("abstraction mismatch")
    bad = [e for e in c.effects if e.status == "mismatch"]
    assert bad and bad[0].reason.startswith("abstraction mismatch") and "hits" in bad[0].reason
    assert "confapp.counters.Counter.hits" in bad[0].reason


def test_a_variable_without_code_tag_leaves_its_steps_uncertain(app, index, facts, tmp_path):
    d = app / "confapp" / ".deixon"
    spec = d / "NoTag.tla"
    spec.write_text((d / "Service.tla").read_text().replace("MODULE Service", "MODULE NoTag")
                    .replace("    \\* @code Service.val\n", ""))
    shutil.copyfile(d / "Service.points.json", d / "NoTag.points.json")
    try:
        c = confirm(app, index, facts, "Service", spec=spec)
    finally:
        spec.unlink()
        (d / "NoTag.points.json").unlink()
    assert c.verdict == "uncertain" and any("val carries no @code" in u for u in c.uncertain)


def test_a_step_without_a_location_is_uncertain(app, index, facts):
    d = app / "confapp" / ".deixon"
    saved = (d / "Service.points.json").read_text()
    (d / "Service.points.json").write_text("{}")
    try:
        c = confirm(app, index, facts, "Service")
    finally:
        (d / "Service.points.json").write_text(saved)
    assert c.verdict == "uncertain" and any("write have no location" in u for u in c.uncertain)


# ----------------------------------------------------------------------------- refusals

def _run(outcome, trace=(), violated="NoLostUpdate"):
    return TLCRun(outcome, violated, 12, 5, 5, 3, tuple(trace), None, {}, False, "", None)


def test_confirm_refuses_what_is_not_a_counterexample(app, index, facts):
    d = app / "confapp" / ".deixon"
    with pytest.raises(ConfirmRefused, match="no counterexample"):
        confirm_counterexample(index, _run("clean"), d / "Service.tla", d / "Service.cfg", facts=facts)
    with pytest.raises(ConfirmRefused, match="runtime must be"):
        confirm_counterexample(index, run_of(app, index, "Service"), d / "Service.tla", d / "Service.cfg",
                               runtime="jython", facts=facts)
    with pytest.raises(ConfirmRefused, match="does not declare"):
        confirm_counterexample(index, _run("invariant", run_of(app, index, "Service").trace, "Other"),
                               d / "Service.tla", d / "Service.cfg", facts=facts)


def test_confirm_refuses_facts_without_an_analysis(app, index):
    # engine-less facts (the through-raw path) are refused, never half-confirmed.
    facts = inputs_from_raw(emit(str(app)), str(app)).facts
    assert getattr(facts, "_engine", None) is None
    d = app / "confapp" / ".deixon"
    s0 = TraceState(1, "Init", {"pc": '(a :> "r")', "x": "0"})
    s1 = TraceState(2, "A", {"pc": '(a :> "w")', "x": "1"})
    with pytest.raises(ConfirmRefused, match="no analysis to query"):
        confirm_counterexample(index, _run("invariant", [s0, s1]),
                               d / "Service.tla", d / "Service.cfg", facts=facts)


def test_a_step_that_moves_no_single_thread_is_refused():
    mod = read_module("---- MODULE M ----\nVARIABLES pc, x\nA == x' = 1\n====\n")
    s0 = TraceState(1, "Init", {"pc": '(a :> "r" @@ b :> "r")', "x": "0"})
    s1 = TraceState(2, "A", {"pc": '(a :> "w" @@ b :> "w")', "x": "1"})
    with pytest.raises(ConfirmRefused, match="cannot be attributed"):
        schedule_of(_run("invariant", [s0, s1]), mod)


# ----------------------------------------------------------------------------- @at tags and points files

def test_at_tags_parse_with_within_occurrence_and_quotes():
    [a] = parse_tags('\\* @at pkg/m.py: "    x = 1" within C.f occurrence 2').at
    assert a == At("pkg/m.py", "    x = 1", "C.f", 2)
    assert parse_tags("\\* the old @at tag").at == []           # prose, not a tag
    assert parse_tags("\\* @at nothing").at[0].error


def lines_with(needle: str) -> list[int]:
    return [i for i, l in enumerate((FIX / "confapp" / "counters.py").read_text().splitlines(), 1) if needle in l]


def test_resolve_point_finds_one_line_and_refuses_the_rest(app):
    reads = lines_with("v = self.val")
    assert resolve_point(app, "confapp/counters.py", "v = self.val", within="Counter.incr") == reads[0]
    assert resolve_point(app, "confapp/counters.py", "v = self.val", within="confapp.counters.Counter.incr") == reads[0]
    assert resolve_point(app, "confapp/counters.py", "v = self.val", occurrence=2) == reads[1]
    with pytest.raises(PointError, match="ambiguous"):
        resolve_point(app, "confapp/counters.py", "v = self.val")
    with pytest.raises(PointError, match="no definition"):
        resolve_point(app, "confapp/counters.py", "v = self.val", within="Pump.incr")   # it is _incr
    with pytest.raises(PointError, match="no line"):
        resolve_point(app, "confapp/counters.py", "nowhere()", within="Counter.incr")
    with pytest.raises(PointError, match="outside the repository"):
        resolve_point(app, "../outside.py", "x")
    with pytest.raises(PointError, match="cannot read"):
        resolve_point(app, "confapp/missing.py", "x")
    with pytest.raises(PointError, match="occurrence 9"):
        resolve_point(app, "confapp/counters.py", "v = self.val", occurrence=9)
    with pytest.raises(PointError, match="no source fragment"):
        _from_at(app, "s", At("f.py", "", error="the @at tag names no source fragment"), "@at on S")


def test_lint_refuses_an_at_tag_that_does_not_name_one_line(app):
    good = read_module("---- MODULE M ----\nVARIABLES x\nInit == x = 0\n"
                       "\\* @at confapp/counters.py: v = self.val within Counter.incr\nA == x' = 1\n====\n")
    assert good.definitions["A"].tags.at and lint_at_tags(good, TlcConfig(), code_root=app) == []
    assert lint_at_tags(good, TlcConfig(), code_root=None) == []      # no code at hand: not linted
    amb = read_module("---- MODULE M ----\nVARIABLES x\nInit == x = 0\n\\* @at confapp/counters.py: v = self.val\n"
                      "A == x' = 1\n====\n")
    [f] = lint_at_tags(amb, TlcConfig(), code_root=app)
    assert f.code == "TAG-AT-UNRESOLVED" and "ambiguous" in f.message
    two = read_module("---- MODULE M ----\nVARIABLES x\nInit == x = 0\n\\* @at confapp/counters.py: def note\n"
                      "\\* @at confapp/counters.py: return value\nA == x' = 1\n====\n")
    assert [f.code for f in lint_at_tags(two, TlcConfig(), code_root=app)] == ["TAG-AT-MULTIPLE"]
    # directly under VARIABLES, a comment annotates the variable: the tag would be lost, so it is refused
    lost = read_module("---- MODULE M ----\nVARIABLES x\n\\* @at confapp/counters.py: def note\n"
                       "A == x' = 1\n====\n")
    assert [f.code for f in lint_at_tags(lost, TlcConfig(), code_root=app)] == ["TAG-AT-MISPLACED"]


def test_module_check_rejects_a_spec_whose_at_tag_drifted(app, index, tmp_path):
    d = app / "confapp" / ".deixon"
    bad = d / "Drift.tla"
    bad.write_text((d / "Service.tla").read_text().replace("MODULE Service", "MODULE Drift")
                   .replace("v = self.val within Service.incr", "v = self.value within Service.incr"))
    shutil.copyfile(d / "Service.cfg", d / "Drift.cfg")
    try:
        with pytest.raises(LintRejected, match="TAG-AT-UNRESOLVED"):
            check_module_spec(index, ("confapp",), bad, d / "Drift.cfg", None, falsify=False)
    finally:
        bad.unlink()
        (d / "Drift.cfg").unlink()


def test_step_points_reads_both_sources_and_refuses_a_step_located_twice(app, tmp_path):
    d = app / "confapp" / ".deixon"
    pts = step_points(app, d / "Counter.tla")
    assert (pts["read"].line, pts["write"].line) == (lines_with("v = self.val")[0], lines_with("self.val = v + 1")[0])
    spec = tmp_path / "Twice.tla"
    spec.write_text((d / "Counter.tla").read_text())
    (tmp_path / "Twice.points.json").write_text(json.dumps(
        {"read": {"file": "confapp/counters.py", "fragment": "v = self.val", "within": "Counter.incr"}}))
    with pytest.raises(PointError, match="located twice"):
        step_points(app, spec)
    (tmp_path / "Twice.points.json").write_text("[1]")
    with pytest.raises(PointError, match="must map"):
        step_points(app, spec)
    (tmp_path / "Twice.points.json").write_text("{not json")
    with pytest.raises(PointError, match="not JSON"):
        step_points(app, spec)
    (tmp_path / "Twice.points.json").write_text(json.dumps({"write": {"file": "confapp/counters.py"}}))
    with pytest.raises(PointError, match="needs a file and a fragment"):
        step_points(app, spec)
    (tmp_path / "Twice.points.json").write_text(json.dumps({"write": {"file": "a", "fragment": "b", "line": 3}}))
    with pytest.raises(PointError, match="unknown key"):
        step_points(app, spec)


def test_code_tags_resolve_attributes_and_locals(index):
    assert index.resolve("Counter.val").kind == "attribute"
    assert index.resolve("confapp.counters.LockedCounter._lock").kind == "attribute"
    assert index.resolve("Counter.incr.v").kind == "local"
    assert index.resolve("Counter.nope") is None and index.resolve("Counter.incr.nope") is None
    assert index.resolve("Counter.incr").kind == "method"          # definitions still win
    assert "confapp.counters.Counter.val" not in index.symbols      # not operations


# ----------------------------------------------------------------------------- findings

def _conf_record(app, index, facts, name, runtime="cpython-gil"):
    c = confirm(app, index, facts, name, runtime=runtime)
    return c


def test_a_confirmed_confirmation_makes_a_bug_statically_confirmed_under_a_static_policy(app, index, facts,
                                                                                       tmp_path):
    log = FindingLog(tmp_path)
    good, bad = confirm(app, index, facts, "Service"), confirm(app, index, facts, "LockedCounter")
    log.record_confirmation(good)
    log.record_confirmation(bad)
    common = dict(title="lost update", subject="Service", property="NoLostUpdate", catalogue="lost update")
    rec = log.report(status="bug", confirmation_id=good.id, **common)
    assert rec["status"] == "bug" and rec["evidence"] == "statically confirmed"
    assert rec["not_checked"][0].startswith("branch conditions checked only in part")
    with pytest.raises(FindingRefused, match="is refuted, not confirmed"):
        log.report(status="bug", confirmation_id=bad.id, **common)
    with pytest.raises(FindingRefused, match="no static confirmation"):
        log.report(status="bug", confirmation_id="nope", **common)
    with pytest.raises(FindingRefused, match="must cite a reproduction"):
        log.report(status="deterministic defect", confirmation_id=good.id, **common)
    # a model-level finding citing a refuted confirmation stays model-level
    assert log.report(status="model-level finding", confirmation_id=bad.id, **common)["evidence"] == "model-level"
    # a policy that requires reproduction on the code refuses a bug shown only statically
    (tmp_path / ".deixon" / "policy.yaml").write_text(
        "evidence:\n  modes: [static, run_local]\n  bug_requires: reproduced on the code\n"
        "  decided_by: {action: accept, request_id: r1}\n")
    with pytest.raises(FindingRefused, match="requires a bug to be 'reproduced on the code'"):
        log.report(status="bug", confirmation_id=good.id, **common)


def _seed_confirmation_ids(tmp_path, *ids):
    (tmp_path / ".deixon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".deixon" / "confirmations.jsonl").write_text(
        "".join(json.dumps({"id": i}) + "\n" for i in ids))


def test_a_transposed_confirmation_id_suggests_the_recorded_one(tmp_path):
    # an id was once refused as '3a3ae8a1c4d4', a transposition of the recorded '3a3ae8a1d8c4'
    _seed_confirmation_ids(tmp_path, "3a3ae8a1d8c4")
    with pytest.raises(FindingRefused, match=r"did you mean '3a3ae8a1d8c4'\?"):
        FindingLog(tmp_path).report(title="t", status="model-level finding", subject="S", property="P",
                                    catalogue="atomicity", confirmation_id="3a3ae8a1c4d4")


def test_a_far_off_confirmation_id_gets_no_suggestion(tmp_path):
    _seed_confirmation_ids(tmp_path, "3a3ae8a1d8c4")
    with pytest.raises(FindingRefused) as e:
        FindingLog(tmp_path).report(title="t", status="model-level finding", subject="S", property="P",
                                    catalogue="atomicity", confirmation_id="nope")
    assert "did you mean" not in str(e.value)


def test_an_ambiguous_transposition_gets_no_suggestion(tmp_path):
    _seed_confirmation_ids(tmp_path, "000000000000", "000000000011")
    with pytest.raises(FindingRefused) as e:
        FindingLog(tmp_path).report(title="t", status="model-level finding", subject="S", property="P",
                                    catalogue="atomicity", confirmation_id="000000000001")
    assert "did you mean" not in str(e.value)


# ----------------------------------------------------------------------------- the MCP tools

def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _call(server, tool, args, *, elicit=None):
    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def test_the_tool_confirms_under_a_static_only_policy_and_records_the_confirmation(app, tmp_path, admitting_pool):
    root = tmp_path / "confapp"
    shutil.copytree(app, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "confirm tests run outside a run")
    d = root / "confapp" / ".deixon"
    args = {"root": str(root), "bundle": "confapp", "module": str(d / "Service.tla"), "cfg": str(d / "Service.cfg")}
    assert call_tool("confirm_counterexample", args)["confirmation"]["verdict"] == "confirmed"   # over the protocol too
    out = _tool("confirm_counterexample")(**args)
    assert out["confirmation"]["verdict"] == "confirmed" and out["evidence"] == "statically confirmed"
    assert out["confirmation"]["runtime"] == "unknown" and out["branch_conditions"].startswith("branch conditions checked only in part")
    assert out["verdict"]["violated"] == "NoLostUpdate"
    cid = out["confirmation"]["id"]
    assert FindingLog(root).confirmation(cid)["verdict"] == "confirmed"
    rec = _tool("report_finding")(root=str(root), title="t", status="bug", subject="Service", property="NoLostUpdate",
                                  catalogue="lost update", confirmation_id=cid)
    assert rec["evidence"] == "statically confirmed"
    # the runtime comes from the deployment model
    store_dir = root / ".deixon" / "deployment" / "confapp"
    store_dir.mkdir(parents=True)
    m = DeploymentModel("confapp", "prod", {"python_runtime": Value("cpython-gil", "answered", "answered")})
    (store_dir / "prod.json").write_text(m.to_json())
    tight = dict(args, module=str(d / "TightCounter.tla"), cfg=str(d / "TightCounter.cfg"), service="confapp",
                 profile="prod")
    out = _tool("confirm_counterexample")(**tight)
    assert out["confirmation"]["runtime"] == "cpython-gil" and out["confirmation"]["verdict"] == "refuted"
    assert out["finding_kind"].startswith("model-level finding")


def test_confirm_refuses_todo_marked_unclassified(app, tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "confapp"
    shutil.copytree(app, root)
    note_stateless(str(root), "confirm tests run outside a run")
    d = root / "confapp" / ".deixon"
    p = d / "Service.tla"
    text = p.read_text()
    anchor = next(ln for ln in text.splitlines() if ln.startswith("VARIABLE"))
    p.write_text(text.replace(anchor, "\\* TODO(agent): classify this variable\n" + anchor, 1))
    out = _tool("confirm_counterexample")(root=str(root), bundle="confapp", module=str(p),
                                          cfg=str(d / "Service.cfg"))
    assert out["refused"] == "ClassificationRefused" and "TODO-marked" in out["reason"], out


def test_the_tool_returns_a_refusal_for_a_clean_spec(app, tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "confapp"
    shutil.copytree(app, root)
    note_stateless(str(root), "confirm tests run outside a run")
    d = root / "confapp" / ".deixon"
    (d / "Clean.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    shutil.copyfile(d / "Service.tla", d / "Clean.tla")
    (d / "Clean.tla").write_text((d / "Clean.tla").read_text().replace("MODULE Service", "MODULE Clean"))
    out = _tool("confirm_counterexample")(root=str(root), bundle="confapp", module=str(d / "Clean.tla"),
                                          cfg=str(d / "Clean.cfg"))
    assert out["refused"] in ("ConfirmRefused", "LintRejected")


def test_a_composition_counterexample_is_confirmed_through_its_tool(tmp_path, admitting_pool):
    root = tmp_path / "counterapp"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "defects_compose" / "counterapp", root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "confirm tests run outside a run")
    comp = root / ".deixon" / "compositions"
    (comp / "Counting.points.json").write_text(json.dumps({
        "cread": {"file": "counterapp/counter.py", "fragment": "v = self.val"},
        "cwrite": {"file": "counterapp/counter.py", "fragment": "self.val = v + 1"}}))
    out = _tool("confirm_composition_counterexample")(root=str(root), spec=str(comp / "Counting.tla"),
                                                      cfg=str(comp / "Counting.cfg"))
    c = out["confirmation"]
    assert c["schedule"][0][1] == "cread" and c["by_runtime"]["cpython-gil"] == "refuted"
    assert c["verdict"] == "uncertain"            # its variables carry no @code; GIL vs free-threaded differs
    assert not [m for m in sys.modules if m == "counterapp" or m.startswith("counterapp.")]


def test_sharing_answers_come_only_from_the_person(app, tmp_path, admitting_pool):
    root = tmp_path / "confapp"
    shutil.copytree(app, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "confirm tests run outside a run")
    args = {"root": str(root), "question_id": "sharing:confapp.counters.Counter"}
    assert call_tool("answer_sharing_question", args)["status"] == "open"     # headless cannot reach the person either
    server = build_server(prerequisite_problems=[])
    no_client = _call(server, "answer_sharing_question", args)
    assert no_client["status"] == "open" and "elicitation" in no_client["reason"]
    asked = []

    async def says_no(ctx, params):
        asked.append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": "2"})          # typed, "2" is No
    out = _call(server, "answer_sharing_question", args, elicit=says_no)
    assert out == {"status": "answered", "about": "confapp.counters.Counter", "shared": False,
                   "question": "Is one `confapp.counters.Counter` object used by several threads at once?"}
    assert len(asked) == 1 and asked[0].splitlines()[0] == out["question"]
    assert SharingAnswers(root).get("confapp.counters.Counter")["shared"] is False
    d = root / "confapp" / ".deixon"
    res = _tool("confirm_counterexample")(root=str(root), bundle="confapp", module=str(d / "Counter.tla"),
                                          cfg=str(d / "Counter.cfg"))
    assert res["confirmation"]["verdict"] == "refuted"


def test_the_sharing_store_refuses_answers_not_from_the_person(tmp_path, facts):
    store = SharingAnswers(tmp_path)
    with pytest.raises(ApprovalRefused):
        store.record("x.C", "q?", True, via="agent", elicitation=None)
    with pytest.raises(Refusal, match="yes, no or unknown"):
        store.record("x.C", "q?", "maybe", via="elicitation", elicitation=ELICITED)
    store.record("x.C", "q?", "yes", via="elicitation", elicitation=ELICITED)
    assert store.get("x.C")["shared"] is True                       # U1: elicited Literals record normalized
    store.record("x.C", "q?", True, via="elicitation", elicitation=ELICITED)
    assert store.get("x.C")["shared"] is True
    store.path.write_text("{broken")
    with pytest.raises(Refusal, match="not JSON"):
        store._load()
    assert resolve_question(facts, "sharing:confapp.counters.Counter")[0] == "confapp.counters.Counter"
    with pytest.raises(Refusal, match="neither a class nor a module"):
        resolve_question(facts, "sharing:confapp.nothing.Here")
    with pytest.raises(Refusal, match="no sharing question"):
        resolve_question(facts, "Q999")


# ----------------------------------------------------------------------------- the runtime question

def test_python_runtime_is_inferred_only_from_explicit_evidence(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "prod.yaml").write_text("kind: Deployment\nspec:\n  replicas: 2\n")
    assert propose(tmp_path, "svc")["prod"].values["python_runtime"].status == "unknown"
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim AS build\nFROM python:3.13t-slim\n")
    v = propose(tmp_path, "svc")["prod"].values["python_runtime"]
    assert (v.value, v.status) == ("cpython-free-threaded", "inferred") and "python:3.13t-slim" in v.source
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\n")
    assert propose(tmp_path, "svc")["prod"].get("python_runtime") == "cpython-gil"
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nENV PYTHON_GIL=0\n")
    assert propose(tmp_path, "svc")["prod"].get("python_runtime") == "cpython-free-threaded"
    (tmp_path / "Dockerfile").unlink()
    (tmp_path / "deploy" / "prod.yaml").write_text(
        "kind: Deployment\nspec:\n  template:\n    spec:\n      containers:\n      - name: app\n"
        "        env:\n        - name: PYTHON_GIL\n          value: \"0\"\n")
    assert propose(tmp_path, "svc")["prod"].get("python_runtime") == "cpython-free-threaded"
    (tmp_path / "deploy" / "prod.yaml").write_text("services:\n  app:\n    image: app\n    environment:\n"
                                                   "      PYTHON_GIL: 0\n")
    assert propose(tmp_path, "svc")["prod"].get("python_runtime") == "cpython-free-threaded"
    (tmp_path / "deploy" / "prod.yaml").write_text("kind: Deployment\nspec:\n  replicas: 1\n")
    (tmp_path / ".python-version").write_text("pypy3.10\n")
    assert propose(tmp_path, "svc")["prod"].get("python_runtime") == "pypy"


@pytest.mark.parametrize("answer, runtime", [("cpython-gil", "cpython-gil"), ("free-threaded 3.13t", "cpython-free-threaded"),
                                             ("PyPy 7.3", "pypy"), ("CPython 3.12", "cpython-gil"), ("", "unknown"),
                                             ("no idea", "unknown"), ("no GIL", "cpython-free-threaded")])
def test_the_runtime_answer_is_read_conservatively(answer, runtime):
    m = DeploymentModel("s", "p", {"python_runtime": Value(answer, "a person", "answered" if answer else "unknown")})
    assert python_runtime(m) == runtime
    assert python_runtime(None) == "unknown"


def test_the_skills_send_a_static_only_agent_to_confirm_counterexample():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    for name in ("model-slice.md", "first-look.md"):
        text = skills.joinpath(name).read_text()
        assert "confirm_counterexample" in text
        assert "branch conditions checked only in part" in " ".join(text.split()), name


def test_a_deadlock_is_confirmed_only_where_the_blocked_thread_waits_on_a_blocking_call(tmp_path, admitting_pool):
    root = tmp_path / "waitapp"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "defects_compose" / "waitapp", root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "confirm tests run outside a run")
    d = root / "waitapp" / ".deixon"
    pts = {"set": {"file": "waitapp/result.py", "fragment": "with self._cond:", "within": "Result.set"},
           "wait": {"file": "waitapp/result.py", "fragment": "with self._cond:", "within": "Result.wait"},
           "waiting": {"file": "waitapp/result.py", "fragment": "self._cond.wait()", "within": "Result.wait"}}
    (d / "Wait.points.json").write_text(json.dumps(pts))
    args = {"root": str(root), "bundle": "waitapp", "module": str(d / "Wait.tla"), "cfg": str(d / "Wait.cfg")}
    c = _tool("confirm_counterexample")(**args)["confirmation"]
    assert c["outcome"] == "deadlock"
    [dead] = [e for e in c["effects"] if e["kind"] == "deadlock"]
    assert dead["status"] == "pass" and "self._cond.wait" in dead["reason"]
    # parked where nothing blocks: the model's deadlock may be an artefact, so never confirmed
    pts["waiting"] = {"file": "waitapp/result.py", "fragment": "return self._ready", "within": "Result.wait"}
    (d / "Wait.points.json").write_text(json.dumps(pts))
    c = _tool("confirm_counterexample")(**args)["confirmation"]
    [dead] = [e for e in c["effects"] if e["kind"] == "deadlock"]
    assert dead["status"] == "uncertain" and c["verdict"] != "confirmed"
    assert not [m for m in sys.modules if m == "waitapp" or m.startswith("waitapp.")]


def test_a_mismatch_never_outranks_a_real_refutation_or_counts_as_one(app, index, facts):
    from deixon_engine.confirm import VERDICTS
    assert VERDICTS == ("confirmed", "refuted", "mismatch", "uncertain")


# ------------------------------------------------------------------- mutation rows and replay

HERE = Path(__file__).resolve()
ROOT = Path(__file__).resolve().parents[1]


MUTATIONS = {
    "shared-answer-treated-as-unshared": (
        "confirm.py",
        '        if ans is not None and ans.get("shared") is False:',
        '        if ans is not None and ans.get("shared") in (False, True):  # mutation: a shared answer is treated as unshared',
        "test_a_sharing_answer_decides_the_contexts_check",
    ),
    "gil-switch-refutation-turned-into-a-pass": (
        "confirm.py",
        '    return Check("switch", "refuted", f"CPython with the GIL cannot switch threads here ({why}); real only on "',
        '    return Check("switch", "pass", f"CPython with the GIL cannot switch threads here ({why}); real only on "',
        "test_a_window_with_no_switch_point_is_refuted_under_the_gil_and_confirmed_free_threaded",
    ),
    "ambiguous-at-tag-resolves-instead-of-refusing": (
        "trace/points.py",
        """        raise PointError(f"{fragment!r} is ambiguous in {where}: lines {', '.join(map(str, hits))} match; "
                         "add 'within <function>' or 'occurrence <n>'")""",
        '        return hits[0]   # mutation: an ambiguous @at fragment resolves to its first line, not a refusal',
        "test_resolve_point_finds_one_line_and_refuses_the_rest",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"shared-answer-treated-as-unshared", "gil-switch-refutation-turned-into-a-pass",
                              "ambiguous-at-tag-resolves-instead-of-refusing"}
    assert len(MUTATIONS) == 3
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)

    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
