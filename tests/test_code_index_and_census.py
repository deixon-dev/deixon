import re
"""Code index and census, deployment models, platform modules, interfaces and
refinement, the skeleton generator, coverage, and reproduction on real code.

Most tests run on a copy of ``fixtures/shop`` in ``tmp_path``: outside any git repository,
so the census reads no history and its counts cannot drift with this repository's commits.
"""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.checker.tlc import run_sany, run_tlc
from deixon_engine.compose.check import check_module_spec
from deixon_engine.compose.interfaces import (PublishRefused, bind_client, check_refinement, library,
                                                 neighbours_of, publish_interface, refinement_wrapper)
from deixon_engine.deploy.infer import propose
from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.deploy.store import ApprovalRefused, DeploymentStore, _require_elicitation
from deixon_engine.errors import LintRejected, Refusal, SpecError
from deixon_engine.index.python import build_index
from deixon_engine.layout import platform_dir
from deixon_engine.mcp.server import _bundle, build_server
from deixon_engine.repro import FindingLog, FindingRefused, Reproduction, failing_test, reproduce
from deixon_engine.skeleton.tla import generate, mapping, merge
from deixon_engine.survey.census import census
from deixon_engine.survey.coverage import coverage_map
from deixon_engine.tla.text import load_module, read_module

FIX = Path(__file__).resolve().parent / "fixtures"
ELICITED = {"action": "accept", "request_id": "7", "client": "test"}


@pytest.fixture
def shop(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    note_stateless(str(dest), "census tests run outside a run")
    return dest


@pytest.fixture
def index(shop):
    return build_index(shop)


@pytest.fixture
def models(shop, index):
    return propose(shop, "shop", index=index)


def inv_paths(root: Path):
    d = root / "shop" / "inventory" / ".deixon"
    return d / "Inventory.tla", d / "Inventory.cfg"


def orders_paths(root: Path):
    d = root / "shop" / "orders" / ".deixon"
    return d / "Orders.tla", d / "Orders.cfg"


def iface_path(root: Path) -> Path:
    return root / ".deixon" / "interfaces" / "shop.inventory" / "Inventory_Iface.tla"


# ---------------------------------------------------------------- code index and census

def test_index_modules_bundles_and_boundary(index):
    assert list(index.modules) == ["shop", "shop.admin", "shop.inventory", "shop.notify", "shop.orders",
                                   "shop.payments"]
    assert ("shop.notify", "shop.orders") in index.bundles
    assert sorted(m for b in index.bundles for m in b) == sorted(index.modules)   # each module in one bundle
    assert [s.target for s in index.of("missing-import")] == ["shop.billing"]
    assert index.modules["shop.inventory"].exported == [
        "shop.inventory.service.InventoryService.available", "shop.inventory.service.InventoryService.reserve",
        "shop.inventory.service.InventoryService.restock"]


def test_bundles_come_from_file_level_cycles_and_ignore_type_only_imports(tmp_path):
    """The root package's hub imports a subpackage, whose files import the root's leaf
    utilities. Package level shows a cycle; file level does not, so the packages stay separate."""
    pkg = tmp_path / "app"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "errors.py").write_text("class Oops(Exception): pass\n")
    (pkg / "client.py").write_text("from app.sub import worker\n")
    (pkg / "sub" / "__init__.py").write_text("")
    (pkg / "sub" / "worker.py").write_text("from typing import TYPE_CHECKING\nfrom app.errors import Oops\n"
                                           "if TYPE_CHECKING:\n    from app.client import Client\n")
    ix = build_index(tmp_path)
    assert ix.imports["app"] == ["app.sub"] and ix.imports["app.sub"] == ["app"]   # package-level cycle
    assert ix.bundles == [("app",), ("app.sub",)]                                 # but not a bundle
    # a real file-level loop (no TYPE_CHECKING guard) does merge them
    (pkg / "sub" / "worker.py").write_text("from app.errors import Oops\nfrom app.client import Client\n")
    assert build_index(tmp_path).bundles == [("app", "app.sub")]


def test_index_resolves_code_tags_by_symbol_never_by_line(index):
    assert index.resolve("InventoryService.reserve").name == "shop.inventory.service.InventoryService.reserve"
    assert index.resolve("sql:stock.qty") is not None
    assert index.resolve("sql:nowhere.col") is None
    assert index.resolve("reserve") is not None and index.resolve("InventoryService.nope") is None


def test_census_matches_the_hand_count(index, models):
    hand = json.loads((FIX / "shop" / "CENSUS_HAND_COUNT.json").read_text())
    c = census(index, list(models.values()))
    got = c.counts()
    for key, want in hand.items():
        if not key.startswith("_"):
            assert got[key] == want, key
    assert c.multi_writer == hand["_items"]["multi_writer_states"]
    assert [list(b) for b in c.cycles] == hand["_items"]["import_cycles"]
    assert c.boundary.denominator.startswith("this clone holds 6 modules (")
    assert c.boundary.denominator.endswith("; the full system size is unknown")
    assert f"{len(index.bundles)} bundle" in c.boundary.denominator and " files" in c.boundary.denominator


def test_census_mismatches_depend_on_the_profile(index, models):
    c = census(index, [models["dev"], models["prod"]])
    kinds = {m.kind for m in c.mismatches["prod"] if m.status == "mismatch"}
    assert "in-process lock guards shared state" in kinds and "in-memory cache with several copies" in kinds
    assert not [m for m in c.mismatches["dev"] if m.status == "mismatch"]
    # the unkeyed consumer depends on an unanswered question, and says so
    open_ = [m for m in c.mismatches["prod"] if m.status == "open"]
    assert open_ and open_[0].depends_on == "messaging: unanswered question"
    # a census that counted a module it should not have: shop.admin has no lock, so no lock mismatch
    assert not [m for m in c.mismatches["prod"] if m.module == "shop.admin"]


# ---------------------------------------------------------------- deployment models

def test_deployment_inferred_per_profile_with_sources(models):
    prod, dev = models["prod"], models["dev"]
    assert prod.get("instances") == "2-12" and "HorizontalPodAutoscaler" in prod.values["instances"].source
    assert prod.get("db_isolation") == "read_committed" and prod.get("processes") == "2"
    assert dev.get("instances") == "1"
    assert prod.checked_copies()[0] == 2 and dev.checked_copies()[0] == 1
    # the queue's semantics are written nowhere; nor is which Python runs the threads the code starts
    assert [d for d, _ in prod.questions()] == ["messaging", "python_runtime", "gil_specialisation"]
    assert prod.platform_modules() == ["Db_ReadCommitted", "Pod_CrashRestart", "RollingDeploy_TwoVersions"]
    assert "UNCONFIRMED" in prod.label()


def test_deployment_answers_and_confirmation_only_by_elicitation(shop, models):
    store = DeploymentStore(shop)
    store.save_proposal(models["prod"])
    with pytest.raises(ApprovalRefused):
        store.record_answer("shop", "prod", "messaging", "at-least-once", via="agent", elicitation=None)
    with pytest.raises(ApprovalRefused):
        store.confirm("shop", "prod", shown=store.load("shop", "prod").text_for_confirmation(),
                      via="elicitation", elicitation=ELICITED)     # messaging still unanswered
    m = store.record_answer("shop", "prod", "messaging", "at-least-once, ordered per partition",
                            via="elicitation", elicitation=ELICITED)
    assert m.values["messaging"].status == "answered" and "Queue_AtLeastOnce" in m.platform_modules()
    m = store.record_answer("shop", "prod", "python_runtime", "cpython-gil", via="elicitation", elicitation=ELICITED)
    m = store.record_answer("shop", "prod", "gil_specialisation", "warmed", via="elicitation",
                            elicitation=ELICITED)
    with pytest.raises(ApprovalRefused):
        store.confirm("shop", "prod", shown="something else", via="elicitation", elicitation=ELICITED)
    with pytest.raises(ApprovalRefused):
        store.confirm("shop", "prod", shown=m.text_for_confirmation(), via="agent", elicitation=None)
    m = store.confirm("shop", "prod", shown=m.text_for_confirmation(), via="elicitation", elicitation=ELICITED)
    assert m.confirmed and "(confirmed)" in m.label()
    # re-inference keeps the person's answer; a changed model loses its confirmation
    again = propose(shop, "shop", index=build_index(shop))["prod"]
    store.save_proposal(again)
    assert store.load("shop", "prod").confirmed
    again.values["instances"] = Value("5", "edited", "inferred")
    store.save_proposal(again)
    reloaded = store.load("shop", "prod")
    assert not reloaded.confirmed and reloaded.get("messaging").startswith("at-least-once")


def test_require_elicitation_and_load_refuse(tmp_path):
    with pytest.raises(ApprovalRefused):
        _require_elicitation("elicitation", {"action": "decline"}, "x")
    with pytest.raises(Refusal):
        DeploymentStore(tmp_path).load("nope", "prod")


# ---------------------------------------------------------------- platform modules

def _variant(tmp_path, src: Path, cfg_text: str, replace=()):
    text = src.read_text()
    for a, b in replace:
        text = text.replace(a, b)
    (tmp_path / src.name).write_text(text)
    (tmp_path / src.with_suffix(".cfg").name).write_text(cfg_text)
    return tmp_path / src.name, tmp_path / src.with_suffix(".cfg").name


def test_read_committed_admits_a_lost_update_and_serializable_excludes_it(tmp_path):
    src = platform_dir() / "probes" / "LostUpdate.tla"
    cfg = (platform_dir() / "probes" / "LostUpdate.cfg").read_text()
    m, c = _variant(tmp_path, src, cfg)
    rc = run_tlc(m, c, library=[platform_dir()], timeout=60)
    assert rc.outcome == "invariant" and rc.violated == "NoLostUpdate"
    m, c = _variant(tmp_path, src, cfg, [("INSTANCE Db_ReadCommitted", "INSTANCE Db_Serializable")])
    ser = run_tlc(m, c, library=[platform_dir()], timeout=60)
    assert ser.outcome == "clean" and ser.distinct_states > 1


def test_crash_restart_loses_in_memory_state_only_when_crashes_are_possible(tmp_path):
    src = platform_dir() / "probes" / "CrashLoss.tla"
    cfg = (platform_dir() / "probes" / "CrashLoss.cfg").read_text()
    m, c = _variant(tmp_path, src, cfg)
    assert run_tlc(m, c, library=[platform_dir()], timeout=60).violated == "NothingAckedIsLost"
    m, c = _variant(tmp_path, src, cfg.replace("MaxCrashes = 1", "MaxCrashes = 0"))
    assert run_tlc(m, c, library=[platform_dir()], timeout=60).outcome == "clean"


def test_frozen_lint_sees_writes_made_through_an_instance(tmp_path):
    from deixon_engine.lints.tla import lint_frozen_variables
    from deixon_engine.tla.cfg import read_cfg
    src = (platform_dir() / "probes" / "LostUpdate.tla").read_text().replace(
        "\\* Every committed increment", "CounterBounded == db[\"c\"] <= 2\n"
        "NoRowLock == rowlock[\"c\"] = 0\n\\* Every committed increment")
    (tmp_path / "LostUpdate.tla").write_text(src)
    mod = load_module(tmp_path / "LostUpdate.tla")
    cfg = read_cfg("SPECIFICATION Spec\nINVARIANT CounterBounded\nINVARIANT NoRowLock\n")
    frozen = {f.message.split()[1] for f in lint_frozen_variables(mod, cfg, [platform_dir()])}
    # db is written only inside Db!DbWrite; rowlock only by DbLock/DbUnlock, which the spec never calls
    assert frozen == {"NoRowLock"}
    # without the platform module on the path the lint cannot see Db!DbWrite's write
    assert {f.message.split()[1] for f in lint_frozen_variables(mod, cfg, [])} == {"CounterBounded", "NoRowLock"}


# ---------------------------------------------------------------- a bug that needs two instances

def test_two_instance_bug_found_with_two_and_not_with_one(shop, index, models):
    mod, cfg = inv_paths(shop)
    dev, _, dev_notes = check_module_spec(index, ("shop.inventory",), mod, cfg, models["dev"])
    assert dev.outcome == "clean" and dev.bounds["Instances"] == "1"
    assert "NoOversell" in dev.falsified                   # the property can fail: it is not vacuous
    prod, run, notes = check_module_spec(index, ("shop.inventory",), mod, cfg, models["prod"], falsify=False)
    assert prod.outcome == "violated" and prod.violated == "NoOversell" and prod.bounds["Instances"] == "2"
    assert prod.profile.startswith("prod (UNCONFIRMED)") and "checked with 2" in prod.profile
    assert any("Pod_CrashRestart" in n for n in notes)       # what the profile implies but the spec omits
    # the same two instances on a serializable database: the platform module decides
    ser = DeploymentModel("shop", "prod-ser", dict(models["prod"].values))
    ser.values["db_isolation"] = Value("serializable", "test", "answered")
    v, _, notes = check_module_spec(index, ("shop.inventory",), mod, cfg, ser, falsify=False)
    assert v.outcome == "clean" and any("Db_Serializable" in n for n in notes)


# ---------------------------------------------------------------- interfaces and refinement

def test_module_refines_its_interface_and_a_seeded_break_is_caught(shop, index, models, tmp_path):
    mod, cfg = inv_paths(shop)
    lib = library(index)
    ok, _ = check_refinement(mod, cfg, iface_path(shop), profile="dev", lib=lib)
    assert ok.outcome == "clean"
    broken = tmp_path / "Inventory.tla"
    broken.write_text(mod.read_text().replace(
        "\\* @saturation\nDone ==",
        "Restock == /\\ db[\"stock\"] < InitialStock\n"
        "           /\\ Db!DbWrite(1, \"stock\", db[\"stock\"] + 1)\n"
        "           /\\ UNCHANGED <<pc, seen, lockedBy, sold>>\n\n\\* @saturation\nDone ==").replace(
        "        \\/ Done", "        \\/ Restock\n        \\/ Done"))
    bad, run = check_refinement(broken, cfg, iface_path(shop), profile="dev", lib=lib)
    assert bad.outcome == "violated" and bad.violated == "RefinesInterface"
    assert "does NOT refine" in bad.detail


def test_refinement_refuses_an_interface_over_undeclared_variables(shop, tmp_path, index):
    mod, cfg = inv_paths(shop)
    iface = tmp_path / "Other_Iface.tla"
    iface.write_text("---- MODULE Other_Iface ----\nVARIABLES nowhere\nISpec == nowhere = 0 /\\ [][FALSE]_nowhere\n====\n")
    with pytest.raises(SpecError):
        check_refinement(mod, cfg, iface, profile="dev", lib=library(index))
    with pytest.raises(SpecError):
        refinement_wrapper(load_module(mod), read_module("---- MODULE X ----\nVARIABLES db\nI == db = 0\n====\n"))


def test_publishing_records_partial_coverage_and_refuses_what_it_must(shop, index, tmp_path):
    mod, _ = inv_paths(shop)
    rec = publish_interface(index, ("shop.inventory",), iface_path(shop), module_spec=mod)
    assert rec.partial and rec.operations == ["shop.inventory.service.InventoryService.reserve"]
    assert "shop.inventory.service.InventoryService.restock" in rec.unmodelled
    with pytest.raises(PublishRefused):            # not in this clone
        publish_interface(index, ("shop.billing",), iface_path(shop))
    assumed = shop / "shop" / "orders" / ".deixon" / "assumed" / "shop.billing" / "Billing_Iface.tla"
    assumed.parent.mkdir(parents=True)
    assumed.write_text("---- MODULE Billing_Iface ----\nVARIABLES inv\n====\n")
    with pytest.raises(PublishRefused):            # an assumed interface is never published
        publish_interface(index, ("shop.inventory",), assumed)
    lone = tmp_path / "Lone.tla"
    lone.write_text("---- MODULE Lone ----\nVARIABLES qty\n====\n")
    with pytest.raises(PublishRefused):            # the module spec does not declare the interface's variables
        publish_interface(index, ("shop.inventory",), iface_path(shop), module_spec=lone)
    bound = bind_client(shop, "shop.inventory", "shop.notify+shop.orders")
    assert bound.clients == {"shop.notify+shop.orders": rec.version}
    with pytest.raises(Refusal):
        bind_client(shop, "shop.payments", "shop.notify+shop.orders")


def test_client_checked_against_the_published_interface(shop, index, models):
    mod, cfg = orders_paths(shop)
    v, _, notes = check_module_spec(index, ("shop.notify", "shop.orders"), mod, cfg, models["dev"],
                                    touched=["shop.payments"])
    assert v.outcome == "clean"
    assert v.neighbours == {"shop.inventory": "published", "shop.payments": "unconstrained"}
    assert "ReservedMatchesSold" in v.falsified


def test_a_client_that_copies_its_neighbour_is_rejected(shop, index, models):
    mod, cfg = orders_paths(shop)
    mod.write_text(mod.read_text().replace(
        "            /\\ Inv!IReserve\n",
        "            /\\ db' = [db EXCEPT ![\"stock\"] = @ - 1]\n            /\\ sold' = sold + 1\n"))
    with pytest.raises(LintRejected) as exc:
        check_module_spec(index, ("shop.notify", "shop.orders"), mod, cfg, models["dev"])
    assert any(f.code == "CLIENT-WRITES-NEIGHBOUR" for f in exc.value.findings)


def test_unknown_instance_is_refused(index):
    mod = read_module("---- MODULE C ----\nX == INSTANCE Nowhere_Iface\n====\n")
    with pytest.raises(SpecError):
        neighbours_of(index, mod)


# ---------------------------------------------------------------- skeleton generator

def test_skeleton_is_byte_identical_across_runs_and_checkouts(shop, index, models, tmp_path):
    first = generate(index, ("shop.inventory",), models["prod"]).text
    assert generate(build_index(shop), ("shop.inventory",), models["prod"]).text == first
    other = tmp_path / "elsewhere" / "shop"
    shutil.copytree(shop, other)
    oi = build_index(other)
    assert generate(oi, ("shop.inventory",), propose(other, "shop", index=oi)["prod"]).text == first
    for b in index.bundles:
        a = generate(index, b, models["prod"]).text
        assert a == generate(index, b, models["prod"]).text


def test_skeleton_content_parses_and_cannot_reach_a_verdict(shop, index, models, tmp_path):
    sk = generate(index, ("shop.notify", "shop.orders"), models["prod"])
    assert "@code shop.orders.service.place_order" in sk.text and "@code sql:orders.status" in sk.text
    assert 'OrdersStatusValues == {"cancelled", "new", "paid", "rejected", "reserved"}' in sk.text
    assert "MarkPaidPaid(e) == /\\ Order_status[e] = \"reserved\"" in sk.text   # a guarded transition, in full
    assert "INSTANCE Db_ReadCommitted" in sk.text and "INSTANCE Pod_CrashRestart" in sk.text
    assert "Init == FALSE" in sk.text
    path = tmp_path / f"{sk.name}.tla"
    path.write_text(sk.text)
    assert run_sany(path, library=[platform_dir()]).ok
    inv = generate(index, ("shop.inventory",), models["dev"]).text
    assert "@bound MaxReserve" in inv and "code value 10" in inv and "INSTANCE Pod_CrashRestart" not in inv


def test_regeneration_keeps_agent_elements_and_flags_changed_code(shop, index, models):
    sk = generate(index, ("shop.inventory",), models["prod"])
    refined = sk.text.replace(
        "\\* @origin generated\n\\* @code shop.inventory.service.InventoryService.reserve",
        "\\* @origin agent\n\\* @code shop.inventory.service.InventoryService.reserve").replace(
        "Reserve(t) == FALSE", "Reserve(t) == pc[t] = \"idle\" /\\ UNCHANGED vars")
    m = mapping(index, {"Reserve": ["shop.inventory.service.InventoryService.reserve"]})
    same = merge(refined, sk.text, index, m)
    assert "Reserve(t) == pc[t] = \"idle\"" in same.text and same.kept == ["Reserve"] and not same.revisit
    svc = shop / "shop" / "inventory" / "service.py"
    svc.write_text(svc.read_text().replace("self.reserved += qty", "self.reserved += qty  # counted"))
    changed = build_index(shop)
    res = merge(refined, generate(changed, ("shop.inventory",), models["prod"]).text, changed, m)
    assert "Reserve(t) == pc[t] = \"idle\"" in res.text
    assert res.revisit == ["Reserve: shop.inventory.service.InventoryService.reserve changed"]


# ---------------------------------------------------------------- coverage map

def test_coverage_map_three_states_each_module_once(index, models):
    rows = coverage_map(index, census(index, list(models.values())))
    names = [r.bundle for r in rows]
    assert len(names) == len(set(names))
    by = {r.bundle: r for r in rows}
    assert by["shop.inventory"].depth == "partial spec"
    assert by["shop.inventory"].modelled == ["shop.inventory.service.InventoryService.reserve"]
    assert by["shop.notify+shop.orders"].depth == "partial spec"
    assert by["shop.payments"].depth == "census only" and by["shop.payments"].state == "examined"
    assert by["shop.billing"].state == "not in this clone"
    present = {m for r in rows if r.state != "not in this clone" for m in r.members}
    assert present == set(index.modules)


def test_coverage_reports_a_stale_tag(shop, index):
    mod, _ = inv_paths(shop)
    mod.write_text(mod.read_text().replace("\\* @code InventoryService.reserve\n\\* Takes",
                                           "\\* @code InventoryService.reserve_v2\n\\* Takes"))
    rows = {r.bundle: r for r in coverage_map(build_index(shop))}
    assert rows["shop.inventory"].stale_tags == ["InventoryService.reserve_v2"]
    assert rows["shop.payments"].state == "present but unexamined"   # no census given


# ---------------------------------------------------------------- reproduction and the bug gate

def _prod_counterexample(shop, index, models):
    mod, cfg = inv_paths(shop)
    v, run, _ = check_module_spec(index, ("shop.inventory",), mod, cfg, models["prod"], falsify=False)
    return v, run


def test_counterexample_reproduces_on_the_real_code_with_a_passing_control(shop, index, models, tmp_path):
    v, run = _prod_counterexample(shop, index, models)
    harness = shop / "shop" / "inventory" / ".deixon" / "harness_no_oversell.py"
    rep = reproduce(run, harness, root=shop, copies=2, subject=v.subject)
    assert rep.reproduced and len(rep.failures) == rep.runs and rep.control is None
    assert rep.schedule == [("1", "read"), ("2", "read"), ("1", "write"), ("2", "write")]
    test = tmp_path / "test_repro.py"
    test.write_text(failing_test(rep, harness, shop))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 1 and "1 failed" in r.stdout          # the generated test fails while the bug exists


def test_a_harness_whose_check_ignores_the_interleaving_reproduces_in_every_order(shop, index, models):
    v, run = _prod_counterexample(shop, index, models)
    harness = shop / "shop" / "inventory" / ".deixon" / "harness_always.py"
    src = (shop / "shop" / "inventory" / ".deixon" / "harness_no_oversell.py").read_text()
    harness.write_text(src.replace("    if left + sold != INITIAL:", "    if True:"))
    rep = reproduce(run, harness, root=shop, copies=2, subject=v.subject)
    # two threads take part, so it is a race — but the label says every serial order fails,
    # not the counterexample's interleaving specifically
    assert rep.reproduced and rep.kind == "race" and rep.error is None
    assert rep.label.startswith("race: fails in every serial order of whole calls")


def test_reproduce_refuses_without_a_counterexample(shop, index, models):
    mod, cfg = inv_paths(shop)
    _, run, _ = check_module_spec(index, ("shop.inventory",), mod, cfg, models["dev"], falsify=False)
    with pytest.raises(Refusal):
        reproduce(run, "unused.py", root=shop, copies=1, subject="Inventory")


def test_a_bug_needs_a_reproduction_that_reproduced(shop):
    log = FindingLog(shop)
    common = dict(title="oversell", subject="Inventory", property="NoOversell", catalogue="lost update")
    with pytest.raises(FindingRefused):
        log.report(status="bug", **common)
    log.record_reproduction(Reproduction("r-no", "Inventory", "NoOversell", [], 2, 5, [], None, False,
                                         "the property held on the real code"))
    with pytest.raises(FindingRefused):
        log.report(status="bug", reproduction_id="r-no", **common)
    with pytest.raises(FindingRefused):
        log.report(status="probably", **common)
    log.record_reproduction(Reproduction("r-yes", "Inventory", "NoOversell", [], 2, 5, ["x"] * 5, None, True))
    assert log.report(status="bug", reproduction_id="r-yes", **common)["status"] == "bug"
    assert log.report(status="model-level finding", **common)["status"] == "model-level finding"


# ---------------------------------------------------------------- MCP tools

def _call(server, tool, args, *, elicit=None):
    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def test_server_confirms_a_deployment_model_only_through_the_person(shop):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "propose_deployment_model", {"root": str(shop), "service": "shop"})
    assert out["prod"]["questions"][0]["dimension"] == "messaging"
    no_client = _call(server, "ask_deployment_question",
                      {"root": str(shop), "service": "shop", "profile": "prod", "dimension": "messaging"})
    assert no_client["status"] == "open" and "does not support MCP elicitation" in no_client["reason"]

    async def answers(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "at-least-once"})
    out = _call(server, "ask_deployment_question",
                {"root": str(shop), "service": "shop", "profile": "prod", "dimension": "messaging"}, elicit=answers)
    assert out["status"] == "answered" and out["still_unknown"] == ["python_runtime", "gil_specialisation"]

    async def runtime(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "cpython-gil"})
    out = _call(server, "ask_deployment_question",
                {"root": str(shop), "service": "shop", "profile": "prod", "dimension": "python_runtime"},
                elicit=runtime)
    assert out["status"] == "answered" and out["still_unknown"] == ["gil_specialisation"]

    async def warmed(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "warmed"})
    out = _call(server, "ask_deployment_question",
                {"root": str(shop), "service": "shop", "profile": "prod", "dimension": "gil_specialisation"},
                elicit=warmed)
    assert out["status"] == "answered" and out["still_unknown"] == []
    shown = []

    async def confirms(ctx, params):
        shown.append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": "yes"})       # typed
    out = _call(server, "confirm_deployment_model", {"root": str(shop), "service": "shop", "profile": "prod"},
                elicit=confirms)
    # the model is shown over short forms, each within the limit, and confirmed when every page is right
    assert out["status"] == "confirmed" and any("answered: messaging = at-least-once" in p for p in shown)
    assert len(shown) >= 2 and all(len(p) <= 280 for p in shown)
    conf = DeploymentStore(shop).load("shop", "prod").confirmation
    assert conf["client"] is not None and conf["pages"] == [p.split("\nRight?")[0] for p in shown]


def test_server_census_coverage_and_skeleton(shop):
    server = build_server(prerequisite_problems=[])
    c = _call(server, "census_report", {"root": str(shop)})
    assert c["counts"]["import_cycles"] == 1
    cov = _call(server, "coverage", {"root": str(shop)})
    assert {r["bundle"] for r in cov["modules"]} >= {"shop.inventory", "shop.billing"}
    sk = _call(server, "generate_skeleton", {"root": str(shop), "bundle": "shop.payments", "write": True})
    assert Path(sk["path"]).read_text() == sk["text"]
    again = _call(server, "generate_skeleton", {"root": str(shop), "bundle": "shop.payments", "write": True})
    assert again["kept"] == [] and Path(again["path"]).read_text() == sk["text"]
    refused = _call(server, "report_finding", {"root": str(shop), "title": "t", "status": "bug", "subject": "s",
                                               "property": "p", "catalogue": "c"})
    assert refused["refused"] == "FindingRefused"


def test_server_bundle_lookup_refuses_an_absent_module(index):
    assert _bundle(index, "shop.orders") == ("shop.notify", "shop.orders")
    with pytest.raises(Refusal):
        _bundle(index, "shop.billing")


@pytest.mark.parametrize("fixed, reproduced", [("0", True), ("1", False)])
def test_a_deadlock_counterexample_reproduces_as_a_hang_and_the_fix_removes_it(monkeypatch, fixed, reproduced):
    from deixon_engine.repro import complete_schedule
    hang = FIX / "hang"
    monkeypatch.setenv("DXE_FIXED", fixed)
    for m in [m for m in sys.modules if m in ("lostwakeup",)]:
        del sys.modules[m]
    run = run_tlc(hang / "Wait.tla", hang / "Wait.cfg", timeout=60)
    assert run.outcome == "deadlock"
    control = complete_schedule(hang / "Wait.tla", hang / "Wait.cfg")
    assert control == [("waiter", "wait"), ("setter", "set"), ("waiter", "wake")]
    rep = reproduce(run, hang / "harness.py", root=hang, copies=1, subject="Wait", control=control, timeout=2)
    assert rep.schedule == [("setter", "set"), ("waiter", "wait")]
    assert rep.reproduced is reproduced and rep.control is None
    assert (rep.failures == ["hang: waiter never finished"] * 5) is reproduced


def test_code_that_hangs_in_every_order_is_not_a_reproduction(monkeypatch):
    from deixon_engine.repro import complete_schedule
    hang = FIX / "hang"
    monkeypatch.setenv("DXE_FIXED", "broken")
    run = run_tlc(hang / "Wait.tla", hang / "Wait.cfg", timeout=60)
    rep = reproduce(run, hang / "harness.py", root=hang, copies=1, subject="Wait",
                    control=complete_schedule(hang / "Wait.tla", hang / "Wait.cfg"), timeout=1)
    # the waiter hangs whatever the order: no interleaving makes it fail, so it is a deterministic defect,
    # never a reproduced race
    assert len(rep.failures) == 5 and rep.control and "hang" in rep.control
    assert not rep.reproduced and rep.kind == "deterministic" and "self-deadlock" in rep.error


def test_a_deadlock_replay_needs_a_control(tmp_path):
    from deixon_engine.repro import complete_schedule
    hang = FIX / "hang"
    # nothing marks completion: no @saturation tag, and the completion step is not a guarded Done either
    text = (hang / "Wait.tla").read_text().replace("\\* @saturation\n", "")
    (tmp_path / "Wait.tla").write_text(re.sub(r"\bDone\b", "Finish", text))
    (tmp_path / "Wait.cfg").write_text((hang / "Wait.cfg").read_text())
    sched = complete_schedule(tmp_path / "Wait.tla", tmp_path / "Wait.cfg")
    assert not sched and sched.missing == "no-saturation" and "@saturation" in sched.reason
    # an untagged guarded Done is inferred as the completion step, and the result says so
    (tmp_path / "Wait.tla").write_text(text)
    inferred = complete_schedule(tmp_path / "Wait.tla", tmp_path / "Wait.cfg")
    assert inferred and inferred.note
    run = run_tlc(hang / "Wait.tla", hang / "Wait.cfg", timeout=60)
    with pytest.raises(Refusal):
        reproduce(run, hang / "harness.py", root=hang, copies=1, subject="Wait")


def test_the_default_control_runs_each_thread_to_completion():
    """The counterexample covers only some of each thread's steps. Replaying thread 1's steps and
    then thread 2's would let thread 2 reset the counter while thread 1 is mid-call: a control that
    fails for the same reason as the bug. The control must run each thread to completion first."""
    from deixon_engine.checker.tlc import TLCRun, TraceState
    hang = FIX / "hang"
    trace = (TraceState(1, "Init", {}), TraceState(2, "Reset", {}, ("1",)), TraceState(3, "Reset", {}, ("2",)),
             TraceState(4, "Incr", {}, ("1",)), TraceState(5, "Incr", {}, ("2",)))
    run = TLCRun("invariant", "OneCallAtATime", 12, 5, 5, 4, trace, None, {}, False, "", None)
    rep = reproduce(run, hang / "shared_harness.py", root=hang, copies=1, subject="Shared", timeout=2)
    assert rep.reproduced and rep.control is None and len(rep.failures) == 5


def test_a_file_this_python_cannot_parse_is_reported_not_fatal(tmp_path):
    pkg = tmp_path / "old"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "ok.py").write_text("def f():\n    return 1\n")
    (pkg / "legacy.py").write_text("def g(:\n    return 1\n")                  # no Python reads this
    # valid before Python 3.7: read now through the Python 2 rewrite (index/py2.py), not reported
    (pkg / "asyncname.py").write_text("def h(async=True):\n    return async\n")
    ix = build_index(tmp_path)
    assert "old.ok.f" in ix.symbols
    [s] = ix.of("unparsed-file")
    assert s.file == "old/legacy.py"
    assert census(ix).boundary.unparsed_files == [f"old/legacy.py:{s.line} ({s.note})"]
    assert ix.py2_files["old/asyncname.py"]["renames"] == {"async": "async_"}
    assert "old.asyncname.h" in ix.symbols


def test_a_dangling_symlink_is_reported_not_fatal(tmp_path):
    # a project may ship dangling module-alias symlinks: the index reports
    # the file and moves on, like an unparseable file
    pkg = tmp_path / "old"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "ok.py").write_text("def f():\n    return 1\n")
    (pkg / "alias.py").symlink_to("gone.py")
    (tmp_path / "q.sql").symlink_to("gone.sql")
    ix = build_index(tmp_path)
    assert "old.ok.f" in ix.symbols
    [s] = ix.of("unparsed-file")
    assert s.file == "old/alias.py" and s.note.startswith("unreadable:")


def test_no_deployment_facts_proposes_no_model(tmp_path):
    """A library with only CI and docs YAML: no deployment model of unknowns, just nothing."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "test.yml").write_text("on: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "mkdocs.yaml").write_text("site_name: lib\n")
    assert propose(tmp_path, "lib") == {}
