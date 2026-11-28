"""Engine defects in the first-look report, skeleton and coverage, libraries with no deployment files, control
cfgs in the dead-action lint, and the missing ``module_check`` trace.

Every fixture is synthetic: the shop fixture, the clean Reservation control, and small packages written
into ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.checker.tlc import run_sany, run_tlc
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import ApprovalRefused, DeploymentStore
from deixon_engine.errors import LintRejected, Refusal
from deixon_engine.gates import check_tla
from deixon_engine.index.python import build_index
from deixon_engine.layout import module_spec_dir
from deixon_engine.lints import tla as T
from deixon_engine.mcp.server import build_server
from deixon_engine.repro import FindingLog
from deixon_engine.skeleton.tla import _chosen_functions, generate
from deixon_engine.survey.coverage import coverage_map, is_skeleton_placeholder, modelling_refs
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look, spec_cfgs
from deixon_engine.tla.cfg import load_cfg, read_cfg
from deixon_engine.tla.text import load_module, read_module

FIX = Path(__file__).resolve().parent / "fixtures"
ELICITED = {"action": "accept", "request_id": "9", "client": "test"}


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


@pytest.fixture
def shop(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    note_stateless(str(dest), "defect tests run outside a run")
    return dest


# a library: a client class whose method names clash with TLA+ structure, private helpers, no deployment files
LIB = '''
import threading

MAX_QUEUE = 4


class Message:
    def next(self):
        return 1

    def init(self):
        return 2


class Client:
    def __init__(self):
        self._lock = threading.Lock()
        self.state = "idle"

    def publish(self, m):
        with self._lock:
            self._queue_packet(m)

    def _queue_packet(self, m):
        if self.state == "idle":
            self.state = "busy"

    def _handle_ack(self):
        if self.state == "busy":
            self.state = "idle"
'''


@pytest.fixture
def lib(tmp_path) -> Path:
    root = tmp_path / "libroot"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "__init__.py").write_text("")
    (root / "lib" / "client.py").write_text(LIB)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "defect tests run outside a run")
    return root


# ================================================================ skeleton

def test_e9a_an_action_named_like_a_structural_definition_gets_a_suffix_and_keeps_its_code_tag(lib, tmp_path):
    index = build_index(lib)
    sk = generate(index, ("lib",))
    mod = read_module(sk.text)
    assert "NextOp" in mod.definitions and "InitOp" in mod.definitions
    assert mod.definitions["NextOp"].tags.code == ["lib.client.Message.next"]
    assert mod.definitions["InitOp"].tags.code == ["lib.client.Message.init"]
    # Next, Init are the spec's own, defined once each
    assert sk.text.count("\nNext ==") == 1 and sk.text.count("\nInit ==") == 1
    assert sk.elements["NextOp"] == ["lib.client.Message.next"]
    p = tmp_path / f"{sk.name}.tla"
    p.write_text(sk.text)
    assert run_sany(p).ok, run_sany(p).errors          # SANY accepts it
    p.write_text(sk.text.replace("NextOp(t) ==", "Next(t) =="))
    assert not run_sany(p).ok                             # the old name: Next defined twice


def test_e9b_a_per_slice_skeleton_has_only_the_chosen_functions_private_ones_included(lib):
    index = build_index(lib)
    sk = generate(index, ("lib",), functions=["lib.client.Client._queue_packet", "Client._handle_ack"],
                  module="QueueSlice")
    mod = read_module(sk.text)
    assert sk.name == "QueueSlice" and mod.name == "QueueSlice"
    actions = {n: d.tags.code for n, d in mod.definitions.items() if d.params == "(t)"}
    assert actions == {"QueuePacket": ["lib.client.Client._queue_packet"],
                       "HandleAck": ["lib.client.Client._handle_ack"]}
    assert "Publish" not in mod.definitions                  # an exported op not chosen is left out
    assert "Per-slice skeleton" in sk.text
    # without functions, behaviour is unchanged: one action per exported operation
    whole = generate(index, ("lib",))
    assert "Publish" in read_module(whole.text).definitions and "QueuePacket" not in read_module(whole.text).definitions


def test_e9b_a_function_the_index_cannot_resolve_or_a_bad_module_name_is_refused(lib):
    index = build_index(lib)
    with pytest.raises(Refusal, match="not a function or method"):
        _chosen_functions(index, ["lib.client.Client._nope"])
    with pytest.raises(Refusal, match="not a function or method"):
        generate(index, ("lib",), functions=["lib.client.MAX_QUEUE"])
    with pytest.raises(Refusal, match="not a TLA\\+ module name"):
        generate(index, ("lib",), functions=["Client._handle_ack"], module="Bad-Name")


def test_e9b_the_tool_writes_a_per_slice_skeleton_beside_the_bundle_one(lib):
    out = _tool("generate_skeleton")(root=str(lib), bundle="lib", functions=["Client._handle_ack"],
                                     module="AckSlice", write=True)
    assert out["module"] == "AckSlice" and out["path"].endswith("AckSlice.tla")
    assert "HandleAck(t) == FALSE" in Path(out["path"]).read_text()
    refused = _tool("generate_skeleton")(root=str(lib), bundle="lib", functions=["nowhere.fn"])
    assert refused["refused"] == "Refusal"


# ================================================================ coverage

def _spec_dir(index) -> Path:
    d = module_spec_dir(index, ("lib",))
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_e9c_a_placeholder_named_next_beside_the_specs_next_is_not_modelled(lib):
    index = build_index(lib)
    # the skeleton as it was generated before the rename: Next(t) == FALSE beside Next == FALSE
    text = ("---- MODULE Lib ----\nVARIABLES x\nvars == <<x>>\nInit == FALSE\n"
            "\\* @code lib.client.Message.next\n\\* @not-checked not modelled yet\nNext(t) == FALSE\n\n"
            "\\* @origin generated\nNext == FALSE\n====\n")
    (_spec_dir(index) / "Lib.tla").write_text(text)
    row = next(r for r in coverage_map(build_index(lib)) if r.bundle == "lib")
    assert row.modelled == [] and "lib.client.Message.next" in row.unmodelled


def test_e9c_a_written_body_still_tagged_not_checked_is_a_placeholder(lib):
    index = build_index(lib)
    p = _spec_dir(index) / "Pub.tla"
    p.write_text("---- MODULE Pub ----\nVARIABLES x\nvars == <<x>>\nInit == x = 0\n"
                 "\\* @code lib.client.Client.publish\n\\* @not-checked parked\nPub == x' = x + 1\n"
                 "Next == UNCHANGED x\n====\n")
    assert modelling_refs(p) == []
    p.write_text(p.read_text().replace("\\* @not-checked parked\n", ""))
    assert modelling_refs(p) == ["lib.client.Client.publish"]


def test_e9d_modelled_private_functions_are_counted_and_listed_apart_from_exported_ones(lib):
    index = build_index(lib)
    d = _spec_dir(index)
    (d / "Queue.tla").write_text(
        "---- MODULE Queue ----\nVARIABLES st\nvars == <<st>>\nInit == st = \"idle\"\n"
        "\\* @code lib.client.Client._queue_packet\nQueue == st = \"idle\" /\\ st' = \"busy\"\n"
        "\\* @code lib.client.Client._handle_ack\nAck == st = \"busy\" /\\ st' = \"idle\"\n"
        "\\* @code lib.client.Client.publish\nPublishStub(t) == FALSE\n"
        "Next == Queue \\/ Ack\n====\n")
    # the generated skeleton beside it is listed as a skeleton, not as a spec
    (d / "Lib.tla").write_text(generate(index, ("lib",)).text)
    row = next(r for r in coverage_map(build_index(lib)) if r.bundle == "lib")
    assert row.modelled_private == ["lib.client.Client._handle_ack", "lib.client.Client._queue_packet"]
    assert row.modelled == []                       # publish's only action is a FALSE placeholder
    assert [Path(s).name for s in row.specs] == ["Queue.tla"]
    assert [Path(s).name for s in row.skeletons] == ["Lib.tla"]
    assert row.depth == "partial spec"


# ================================================================ the first-look report

def test_e8c_d_every_cfg_of_a_spec_is_assigned_and_skeletons_are_skipped(tmp_path):
    d = tmp_path / "spec"
    d.mkdir()
    for name, init in (("A", "x = 0"), ("AB", "x = 0"), ("Skel", "FALSE")):
        (d / f"{name}.tla").write_text(f"---- MODULE {name} ----\nVARIABLES x\nInit == {init}\n"
                                       f"Next == x' = x\n{'OnlyA == TRUE' if name == 'A' else ''}\n====\n")
    for cfg, text in (("A.cfg", "INIT Init\nNEXT Next\n"), ("A_raised.cfg", "INIT Init\nNEXT Next\n"),
                      ("AB_control.cfg", "INIT Init\nNEXT Next\n"), ("Skel.cfg", "INIT Init\nNEXT Next\n"),
                      ("Free.cfg", "INIT Init\nNEXT Next\nINVARIANT OnlyA\n"),
                      ("Shared.cfg", "INIT Init\nNEXT Next\n")):
        (d / cfg).write_text(text)
    specs = [p for p in sorted(d.glob("*.tla")) if not is_skeleton_placeholder(p)]
    assert [p.name for p in specs] == ["A.tla", "AB.tla"]
    got = {s.name: sorted(c.name for c in cs) for s, cs in spec_cfgs(specs).items()}
    # the longest exact name wins (never a bare prefix, test_defects_bcb5.py); a freely
    # named cfg goes to the one spec defining its operators; an ambiguous one (Shared) and the skeleton's own
    # cfg are not run
    assert got == {"A.tla": ["A.cfg", "A_raised.cfg", "Free.cfg"], "AB.tla": ["AB_control.cfg"]}


def _confirmation(log: FindingLog, cid: str, subject: str, violated: str, verdict: str) -> None:
    log._append("confirmations.jsonl", {"id": cid, "subject": subject, "violated": violated, "verdict": verdict,
                                         "reasons": [], "assumptions": [], "not_checked": [], "runtime": "unknown"})


def test_e8a_b_c_a_confirmed_bug_is_not_listed_again_and_recorded_model_level_findings_are(shop):
    spec_dir = shop / "shop" / "inventory" / ".deixon"
    # a second cfg beside the spec, and a skeleton placeholder that must not be checked
    (spec_dir / "Inventory_stock2.cfg").write_text((spec_dir / "Inventory.cfg").read_text()
                                                    .replace("InitialStock = 1", "InitialStock = 2"))
    (spec_dir / "InventorySkel.tla").write_text("---- MODULE InventorySkel ----\nVARIABLES x\nInit == FALSE\n"
                                                "Next == FALSE\n====\n")
    log = FindingLog(shop)
    _confirmation(log, "c-bug", "Inventory", "NoOversell", "confirmed")
    log.report(title="oversell (statically confirmed)", status="bug", subject="Inventory", property="NoOversell",
               catalogue="lost update", confirmation_id="c-bug")
    _confirmation(log, "c-ml", "Orders", "SomethingElse", "mismatch")
    log.report(title="a model-level suspicion", status="model-level finding", subject="Orders",
               property="SomethingElse", catalogue="lost update", confirmation_id="c-ml")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    checked = [(c["spec"].rsplit("/", 1)[-1], c["cfg"].rsplit("/", 1)[-1]) for c in r["depth"]["checked"]]
    assert checked == [("Inventory.tla", "Inventory.cfg"), ("Inventory.tla", "Inventory_stock2.cfg")]
    assert all(c["outcome"] == "violated" and "explained_by" in c for c in r["depth"]["checked"])
    assert [b["title"] for b in r["sections"]["1_bugs"]] == ["oversell (statically confirmed)"]
    ml = r["sections"]["2_model_level_findings"]
    assert [m["title"] for m in ml] == ["a model-level suspicion"]      # recorded, and the bug is not repeated
    assert ml[0]["source"] == "report_finding" and "not reproduced" in ml[0]["label"]


def test_e8b_a_depth_violation_matching_a_recorded_model_level_finding_is_attached_to_it(shop):
    log = FindingLog(shop)
    _confirmation(log, "c1", "Inventory", "NoOversell", "uncertain")
    log.report(title="oversell, unconfirmed", status="model-level finding", subject="Inventory",
               property="NoOversell", catalogue="lost update", confirmation_id="c1")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    [ml] = r["sections"]["2_model_level_findings"]
    assert ml["title"] == "oversell, unconfirmed"
    assert [c["cfg"].rsplit("/", 1)[-1] for c in ml["rechecked"]] == ["Inventory.cfg"]


# ================================================================ libraries

def test_e12_propose_says_what_it_searched_and_asks_the_library_questions(lib):
    out = _tool("propose_deployment_model")(root=str(lib), service="lib")
    assert out["profiles"] == []
    assert out["note"].startswith("no deployment configuration found: ")
    assert "YAML" in out["note"] and "Dockerfile" in out["note"] and "library" in out["note"]
    assert [q["dimension"] for q in out["questions"]] == ["python_runtime", "gil_specialisation",
                                                          "library_usage"]
    assert all(q["profile"] == "library" for q in out["questions"])
    assert "Which applications use it" in out["questions"][2]["question"]


def test_e12_a_library_answer_is_stored_without_a_proposed_model_by_elicitation_only(lib):
    store = DeploymentStore(lib)
    with pytest.raises(ApprovalRefused):
        store.record_answer("lib", "library", "library_usage", "threads", via="agent", elicitation=None)
    with pytest.raises(Refusal, match="unknown deployment dimension"):
        store.record_answer("lib", "library", "bogus", "postgres", via="elicitation", elicitation=ELICITED)
    m = store.record_answer("lib", "none", "python_runtime", "cpython-gil", via="elicitation", elicitation=ELICITED)
    assert m.kind == "library" and m.profile == "library"
    assert store.load("lib", "library").unknown() == ["gil_specialisation", "library_usage"]
    assert store.load("lib", "none").get("python_runtime") == "cpython-gil"
    # a library model checks one copy and names itself
    assert m.checked_copies()[0] == 1 and "a library" in m.label()
    assert DeploymentModel.from_json(m.to_json()).kind == "library"
    # a service model's JSON is unchanged by the new kind field
    assert "kind" not in json.loads(DeploymentModel("svc", "prod").to_json())


def test_e12_ask_deployment_question_works_for_a_library_with_no_stored_profile(lib):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "two apps, each from a worker thread pool"})
    out = _call("ask_deployment_question", {"root": str(lib), "service": "lib", "profile": "library",
                                            "dimension": "library_usage"}, elicit=person)
    assert out["status"] == "answered" and out["still_unknown"] == ["python_runtime", "gil_specialisation"]
    m = DeploymentStore(lib).load("lib", "library")
    assert m.values["library_usage"].status == "answered" and "elicitation" in m.values["library_usage"].source
    again = _tool("propose_deployment_model")(root=str(lib), service="lib")
    assert [q["dimension"] for q in again["questions"]] == ["python_runtime", "gil_specialisation"]
    assert "library" in again["library"]["label"]


# ================================================================ control cfgs

@pytest.fixture
def dead(tmp_path):
    m = (FIX / "clean" / "Reservation.tla").read_text().replace(
        "Next == Reserve \\/ Finish \\/ Done",
        "Refill == stock > MaxStock /\\ stock' = stock /\\ UNCHANGED <<reserved, done>>\n\n"
        "Next == Reserve \\/ Finish \\/ Done \\/ Refill")
    c = (FIX / "clean" / "Reservation.cfg").read_text()
    (tmp_path / "Reservation.tla").write_text(m)
    return tmp_path, m, c


def test_e14_a_control_cfg_with_a_reason_turns_the_dead_action_refusal_into_a_warning(dead):
    d, _, c = dead
    cfg = d / "Reservation.cfg"
    cfg.write_text(c)
    with pytest.raises(LintRejected, match="TLA-DEAD-ACTION"):
        check_tla(d / "Reservation.tla", cfg, profile="none", neighbours={})
    cfg.write_text("\\* @control Refill is off on purpose: this cfg isolates reservation\n" + c)
    v, run = check_tla(d / "Reservation.tla", cfg, profile="none", neighbours={})
    assert v.outcome == "clean"
    warnings = T.run_warnings(run, load_module(d / "Reservation.tla"), load_cfg(cfg))
    assert [w.code for w in warnings] == ["TLA-DEAD-ACTION"] and "control cfg" in warnings[0].message
    out = _tool("tla_check")(module=str(d / "Reservation.tla"), cfg=str(cfg))
    assert out["outcome"] == "clean" and any("Refill" in w for w in out["warnings"])


def test_e14_the_marker_needs_a_reason_and_applies_to_its_own_cfg_only(dead):
    d, m, c = dead
    bare = d / "Reservation.cfg"
    bare.write_text("\\* @control\n" + c)
    with pytest.raises(LintRejected, match="gives no reason"):
        check_tla(d / "Reservation.tla", bare, profile="none", neighbours={})
    run = run_tlc(d / "Reservation.tla", bare, timeout=120)
    unmarked = read_cfg(c)
    assert T.run_warnings(run, read_module(m), unmarked) == []
    assert [f.code for f in T.lint_dead_actions(run, read_module(m), unmarked)] == ["TLA-DEAD-ACTION"]
    # the marker survives re-rendering (module_check stages the cfg rebound to a profile)
    assert read_cfg(read_cfg("\\* @control why\n" + c).render()).control == "why"


# ================================================================ module_check / tla_check traces

def test_module_check_returns_the_counterexample_trace(shop):
    _tool("propose_deployment_model")(root=str(shop), service="shop")
    d = shop / "shop" / "inventory" / ".deixon"
    out = _tool("module_check")(root=str(shop), bundle="shop.inventory", module=str(d / "Inventory.tla"),
                                cfg=str(d / "Inventory.cfg"), service="shop", profile="prod")
    assert out["outcome"] == "violated" and out["violated"] == "NoOversell"
    assert out["trace"][0].startswith("1. start: ") and len(out["trace"]) > 2
    assert any("[code: InventoryService.reserve]" in line for line in out["trace"])


def test_tla_check_returns_the_trace_and_a_clean_run_has_none(tmp_path):
    m = (FIX / "clean" / "Reservation.tla").read_text().replace("EventuallyClosed == <>done",
                                                               "EventuallyClosed == <>done\n\nFew == reserved < 2")
    c = (FIX / "clean" / "Reservation.cfg").read_text()
    (tmp_path / "Reservation.tla").write_text(m)
    (tmp_path / "Reservation.cfg").write_text(c + "INVARIANT Few\n")
    out = _tool("tla_check")(module=str(tmp_path / "Reservation.tla"), cfg=str(tmp_path / "Reservation.cfg"))
    assert out["outcome"] == "violated" and out["violated"] == "Few"
    assert out["trace"][-1].startswith("3. Reserve [code: InventoryService.reserve]: ")
    clean = _tool("tla_check")(module=str(FIX / "clean" / "Reservation.tla"), cfg=str(FIX / "clean" / "Reservation.cfg"))
    assert clean["outcome"] == "clean" and "trace" not in clean
