"""Engine defects in the per-slice skeleton, the first-look report, open questions, bare spec names, and
TLA-ORPHAN and controls.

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

from deixon_engine.checker.tlc import run_sany
from deixon_engine.elicitations import open_questions
from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import lint_orphan_definitions, sibling_cfgs
from deixon_engine.mcp.headless import call_tool
from deixon_engine.mcp.server import PathRefused, _model, build_server, resolve_spec_path
from deixon_engine.repro import FindingLog
from deixon_engine.skeleton.tla import generate, merge
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look, pair_cfgs
from deixon_engine.tla.cfg import cfg_owner, load_cfg, read_cfg
from deixon_engine.tla.text import load_module, read_module
from deixon_engine.trace.tags import parse_tags

FIX = Path(__file__).resolve().parent / "fixtures"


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


# ================================================================ per-slice skeleton

FRAMES = '''
FRAME_MAX_SIZE = 131072
FRAME_HEADER_SIZE = 7


def frame_size(n):
    return min(n, FRAME_MAX_SIZE)
'''

TIMERS = '''
import heapq
import threading

from pkg import frames
from pkg.frames import FRAME_HEADER_SIZE

MAX_TIMERS = 8
MAX_RETRIES = 3


class Base:
    def __init__(self):
        self._closed = False


class Timer(Base):
    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._heap = []
        self._cancels = 0
        self._ids = {}

    def call_later(self, delay, cb):
        with self._lock:
            self._check()
            heapq.heappush(self._heap, (delay, cb))

    def _check(self):
        if len(self._heap) >= MAX_TIMERS:
            raise RuntimeError("full")

    def cancel(self, tid):
        with self._lock:
            self._cancels += 1
            del self._ids[tid]

            def later():
                self._closed = True
            return later

    def send(self, n):
        return frames.frame_size(n) + FRAME_HEADER_SIZE + MAX_RETRIES
'''


@pytest.fixture
def pkg(tmp_path) -> Path:
    root = tmp_path / "pkgroot"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "frames.py").write_text(FRAMES)
    (root / "pkg" / "timers.py").write_text(TIMERS)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "defect tests run outside a run")
    return root


def _bounds(text: str) -> set[str]:
    return {c for line in text.splitlines() for c, _ in parse_tags(line).bound}


def test_a_slice_skeleton_has_only_the_bounds_its_functions_or_their_callees_read(pkg):
    index = build_index(pkg)
    whole = generate(index, ("pkg",))
    assert _bounds(whole.text) == {"FrameHeaderSize", "FrameMaxSize", "MaxRetries", "MaxTimers"}
    # call_later reads MAX_TIMERS only through its callee _check; no listed function reads a frame size
    sk = generate(index, ("pkg",), functions=["pkg.timers.Timer.call_later", "Timer.cancel"], module="TimerSlice")
    assert _bounds(sk.text) == {"MaxTimers"}
    # through a module alias (frames.frame_size reads FRAME_MAX_SIZE) and a from-import
    send = generate(index, ("pkg",), functions=["Timer.send"], module="Send")
    assert _bounds(send.text) == {"FrameHeaderSize", "FrameMaxSize", "MaxRetries"}


def test_a_slice_skeleton_declares_every_attribute_its_functions_write_tagged_code(pkg):
    index = build_index(pkg)
    sk = generate(index, ("pkg",), functions=["pkg.timers.Timer.call_later", "Timer.cancel"], module="TimerSlice")
    mod = read_module(sk.text)
    # heappush(self._heap), self._cancels += 1, del self._ids[k], and self._closed in a nested function are all
    # found; the skeleton declares only racing state, and each of these has one listed writer and no other listed
    # reader, so they are named as not declared instead; the lock the functions take keeps its own variable
    assert set(mod.variables) == {"Timer_lock", "pc"}
    assert {"pkg.timers.Timer._heap", "pkg.timers.Timer._cancels", "pkg.timers.Timer._ids",
            "pkg.timers.Base._closed"} <= set(sk.slice["not_declared"])
    for line in sk.text.splitlines():
        for ref in parse_tags(line).code:
            assert index.resolve(ref) is not None, line
    tagged = {r for line in sk.text.splitlines() for r in parse_tags(line).code}
    assert "pkg.timers.Timer._lock" in tagged
    assert "not declared: pkg.timers.Timer._heap (written by Timer.call_later)" in sk.text
    assert "Instances" in mod.constants
    # a slice whose functions share the heap declares it (the racing state is kept)
    both = generate(index, ("pkg",), functions=["pkg.timers.Timer.call_later", "Timer._check"], module="Heap")
    assert "pkg.timers.Timer._heap" in {r for line in both.text.splitlines() for r in parse_tags(line).code}


AGENT = '''---- MODULE TimerSlice ----
\\* The agent's model of the timer heap: one loop thread, one caller.
EXTENDS Naturals, FiniteSets, Sequences

CONSTANTS
    \\* @origin agent  role-fixed threads
    Loop, Caller

VARIABLES
    \\* @origin agent  @code pkg.timers.Timer._heap
    heap,
    \\* @origin agent
    pc

\\* @origin agent
Threads == {Loop, Caller}

\\* @origin agent
vars == <<heap, pc>>

\\* @origin agent
Init == heap = <<>> /\\ pc = [t \\in Threads |-> "start"]

\\* @origin agent
\\* @code pkg.timers.Timer.cancel
CancelTimer(t) == /\\ pc[t] = "start" /\\ heap' = heap /\\ pc' = [pc EXCEPT ![t] = "done"]

\\* @origin agent
Next == \\E t \\in Threads : CancelTimer(t)

\\* @origin agent
Spec == Init /\\ [][Next]_vars
====
'''


def test_regenerating_over_an_agent_spec_keeps_its_header_and_skips_clashing_names(pkg, tmp_path):
    index = build_index(pkg)
    sk = generate(index, ("pkg",), functions=["pkg.timers.Timer.call_later", "Timer.cancel"], module="TimerSlice")
    res = merge(AGENT, sk.text, index)
    mod = read_module(res.text)
    assert "The agent's model of the timer heap" in res.text and "header" in res.kept
    assert "Threads" not in mod.constants and mod.definitions["Threads"].tags.origin == "agent"
    assert "Cancel" not in mod.definitions                      # CancelTimer already models Timer.cancel
    assert "CallLater" in mod.definitions                       # not modelled yet: its placeholder is added
    assert any(s.startswith("CONSTANT Threads") for s in res.skipped)
    assert any(s.startswith("Cancel:") for s in res.skipped)
    assert not any("FrameMaxSize" in ln for ln in res.text.splitlines())
    # the agent's own declarations keep their comments; the merged module parses, and a second merge changes nothing
    assert mod.variables.count("heap") == 1 and "@origin agent  @code pkg.timers.Timer._heap" in res.text
    out = tmp_path / "out" / "TimerSlice.tla"
    out.parent.mkdir()
    out.write_text(res.text)
    assert run_sany(out).ok, run_sany(out).errors
    assert merge(res.text, sk.text, index).text == res.text


def test_the_tool_reports_what_the_merge_skipped(pkg, admitting_pool):
    index = build_index(pkg)
    from deixon_engine.layout import module_spec_dir
    d = module_spec_dir(index, ("pkg",))
    d.mkdir(parents=True)
    (d / "TimerSlice.tla").write_text(AGENT)
    out = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Timer.call_later", "Timer.cancel"],
                                     module="TimerSlice", write=True)
    assert any(s.startswith("CONSTANT Threads") for s in out["skipped"])
    assert "The agent's model" in Path(out["path"]).read_text()


# ================================================================ the first-look report

def _module(name: str, extra: str = "") -> str:
    return f"---- MODULE {name} ----\nVARIABLES x\nInit == x = 0\nNext == x' = x\n{extra}\n====\n"


def test_a_cfg_pairs_with_the_longest_exact_module_name_or_its_spec_marker(tmp_path):
    d = tmp_path / "spec"
    d.mkdir()
    for n in ("TsClose", "TsCloseControl"):
        (d / f"{n}.tla").write_text(_module(n))
    for cfg, text in (("TsClose.cfg", ""), ("TsClose_raised.cfg", ""), ("TsCloseControl.cfg", ""),
                      ("TsCloseControl_b2.cfg", ""), ("TsCloseLateControl.cfg", "\\* @spec TsCloseControl\n"),
                      ("TsCloseOther.cfg", ""), ("Gone.cfg", "\\* @spec Nowhere\n")):
        (d / cfg).write_text(text + "INIT Init\nNEXT Next\n")
    got, lone = pair_cfgs(sorted(d.glob("*.tla")))
    assert {s.name: sorted(c.name for c in cs) for s, cs in got.items()} == {
        "TsClose.tla": ["TsClose.cfg", "TsClose_raised.cfg"],
        "TsCloseControl.tla": ["TsCloseControl.cfg", "TsCloseControl_b2.cfg", "TsCloseLateControl.cfg"]}
    # a bare prefix pairs with nothing (both modules define its operators), and a marker naming no module is unpaired
    assert sorted(p.name for p in lone) == ["Gone.cfg", "TsCloseOther.cfg"]
    assert cfg_owner("TsCloseControl.cfg", ["TsClose", "TsCloseControl"]) == "TsCloseControl"
    assert cfg_owner("TsClosex.cfg", ["TsClose"]) is None
    # the lints read the same pairing
    assert sorted(sibling_cfgs(load_module(d / "TsClose.tla"))) == ["TsClose.cfg", "TsClose_raised.cfg"]
    assert "TsCloseLateControl.cfg" in sibling_cfgs(load_module(d / "TsCloseControl.tla"))
    # the marker survives a render (a cfg rebound to a profile keeps it)
    assert read_cfg(load_cfg(d / "TsCloseLateControl.cfg").render()).spec == "TsCloseControl"


def _reproduction(log: FindingLog, rid: str, subject: str, violated: str, reproduced: bool = True) -> None:
    log._append("reproductions.jsonl", {"id": rid, "subject": subject, "violated": violated,
                                         "reproduced": reproduced, "deterministic": False})


def test_c_d_recorded_findings_controls_and_explanations(shop):
    spec_dir = shop / "shop" / "inventory" / ".deixon"
    (spec_dir / "Inventory_ctl.cfg").write_text("\\* @control the defect left in on purpose: expected to fail\n"
                                                + (spec_dir / "Inventory.cfg").read_text())
    log = FindingLog(shop)
    _reproduction(log, "r-inv", "Inventory", "NoOversell")
    # recorded as model-level although it reproduced on the code (as an agent may record it), and one whose spec lives
    # outside every bundle's spec directory
    log._append("findings.jsonl", {"title": "oversell, reproduced", "status": "model-level finding",
                                   "subject": "Inventory", "property": "NoOversell", "catalogue": "lost update",
                                   "reproduction": "r-inv", "profile": "none", "evidence": "reproduced on the code"})
    log._append("findings.jsonl", {"title": "a work-dir spec's finding", "status": "model-level finding",
                                   "subject": "Elsewhere_OffLoop", "property": "NoNoneCall", "catalogue": "x",
                                   "reproduction": None, "profile": "none", "evidence": "model-level"})
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    ml = {m["title"]: m for m in r["sections"]["2_model_level_findings"]}
    assert set(ml) == {"oversell, reproduced", "a work-dir spec's finding"}
    assert "not reproduced" not in ml["oversell, reproduced"]["label"]
    assert "reproduced on the code" in ml["oversell, reproduced"]["label"]
    assert "not reproduced" in ml["a work-dir spec's finding"]["label"]
    checked = {c["cfg"].rsplit("/", 1)[-1]: c for c in r["depth"]["checked"]}
    assert checked["Inventory.cfg"]["explained_by"] == "a recorded model-level finding (section 2)"
    assert "control" in checked["Inventory_ctl.cfg"]["explained_by"]
    assert [c["cfg"].rsplit("/", 1)[-1] for c in r["depth"]["controls"]] == ["Inventory_ctl.cfg"]
    assert all("bug" not in c.get("explained_by", "") for c in r["depth"]["checked"])
    assert r["sections"]["1_bugs"] == []


def test_a_reproduction_no_finding_records_is_not_called_a_bug(shop):
    _reproduction(FindingLog(shop), "r-only", "Inventory", "NoOversell")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    [c] = r["depth"]["checked"]
    assert "r-only" in c["explained_by"] and "bug" not in c["explained_by"]
    [m] = r["sections"]["2_model_level_findings"]
    assert "reproduced on the code" in m["label"] and "not reproduced" not in m["label"]


def test_unchanged_checks_are_reused_and_a_change_rechecks(shop):
    p = Policy(depth_slices=1, checker_seconds=600)
    first = first_look(shop, "shop", policy=p)
    assert first["budget"]["rechecked"] == 1 and first["budget"]["reused_from_cache"] == 0
    again = first_look(shop, "shop", policy=p)
    assert again["budget"]["rechecked"] == 0 and again["budget"]["reused_from_cache"] == 1
    [c] = again["depth"]["checked"]
    assert c["cached"] is True and c["outcome"] == "violated" and c["violated"] == "NoOversell"
    assert again["budget"]["checker_seconds_by_layer"]["3_depth"] == 0
    assert "not re-run" in again["budget"]["cache_note"]
    # code no tag cites changed: still reused
    svc = shop / "shop" / "inventory" / "service.py"
    svc.write_text(svc.read_text() + "\n\ndef _unrelated_helper():\n    return 1\n")
    assert first_look(shop, "shop", policy=p)["budget"]["reused_from_cache"] == 1
    # the code a tag cites changed (InventoryService.reserve): checked again
    svc.write_text(svc.read_text().replace("    def reserve(self, sku, qty=1):\n",
                                           "    def reserve(self, sku, qty=1):\n        qty = int(qty)\n"))
    assert first_look(shop, "shop", policy=p)["budget"]["rechecked"] == 1
    # the spec changed: checked again
    spec = shop / "shop" / "inventory" / ".deixon" / "Inventory.tla"
    spec.write_text(spec.read_text().replace("====", "\\* touched\n===="))
    assert first_look(shop, "shop", policy=p)["budget"]["rechecked"] == 1


def test_the_budget_stops_checks_and_reports_any_overrun(shop):
    spec_dir = shop / "shop" / "inventory" / ".deixon"
    (spec_dir / "Inventory_b.cfg").write_text((spec_dir / "Inventory.cfg").read_text()
                                              .replace("InitialStock = 1", "InitialStock = 2"))
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=0.01))
    b = r["budget"]
    # the first check starts within the budget and overruns it; the second is not started
    assert b["rechecked"] == 1 and b["depth_within_budget"] is False and b["depth_overrun_seconds"] > 0
    assert any("checker budget spent" in n for n in r["depth"]["not_reached_within_budget"])
    assert len(r["depth"]["checked"]) == 1


# ================================================================ open questions

LIB = '''
import threading


class Client:
    def __init__(self):
        self._lock = threading.Lock()
        self.n = 0

    def publish(self):
        with self._lock:
            self.n += 1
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


def test_refused_elicitations_are_open_questions_until_answered(lib, admitting_pool):
    # no elicitation in this client: each question is refused, and recorded as open at the refusal
    for tool, args in (("ask_deployment_question", {"service": "lib", "profile": "library",
                                                     "dimension": "python_runtime"}),
                       ("answer_sharing_question", {"question_id": "sharing:lib.client.Client"}),
                       ("choose_evidence_policy", {})):
        out = _call(tool, {"root": str(lib), **args})
        assert out.get("recorded_as_open") is True, out
    # the headless path refuses every elicitation tool before running it; the question is recorded too
    out = call_tool("ask_deployment_question", {"root": str(lib), "service": "lib", "profile": "none",
                                                "dimension": "library_usage"})
    assert out.get("recorded_as_open") is True or out.get("status") == "open", out
    got = _tool("open_questions")(root=str(lib))["open"]
    assert sorted((q["kind"], q["tool"]) for q in got) == [
        ("evidence-policy", "choose_evidence_policy"), ("library", "ask_deployment_question"),
        ("library", "ask_deployment_question"), ("sharing", "answer_sharing_question")]
    assert all(q["status"] == "refused" and q["reason"] for q in got)
    # answered by the person (elicitation): no longer open
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "cpython-gil"})
    _call("ask_deployment_question", {"root": str(lib), "service": "lib", "profile": "library",
                                      "dimension": "python_runtime"}, elicit=person)
    left = [q["about"].get("dimension") for q in open_questions(lib) if q["kind"] == "library"]
    assert left == ["library_usage"]


def test_a_library_with_open_questions_is_labelled_library_not_none(lib, admitting_pool):
    assert _model(str(lib), "lib", "none") is None                       # nothing asked: no model
    assert "library (UNCONFIRMED)" in _model(str(lib), "lib", "library").label()
    _call("ask_deployment_question", {"root": str(lib), "service": "lib", "profile": "library",
                                      "dimension": "library_usage"})
    assert "library (UNCONFIRMED)" in _model(str(lib), "lib", "none").label()


# ================================================================ bare names

def test_module_check_resolves_bare_names_and_refuses_unknown_ones(shop, admitting_pool):
    out = _tool("module_check")(root=str(shop), bundle="shop.inventory", module="Inventory", cfg="Inventory.cfg")
    assert "refused" not in out and out["outcome"] == "clean" and out["subject"] == "Inventory", out
    bad = _tool("module_check")(root=str(shop), bundle="shop.inventory", module="Inventry", cfg="Inventory.cfg")
    assert bad["refused"] == "PathRefused" and "Inventory.tla" in bad["reason"]
    nocfg = _tool("module_check")(root=str(shop), bundle="shop.inventory", module="Inventory", cfg="Nope")
    assert nocfg["refused"] == "PathRefused" and "Inventory.cfg" in nocfg["reason"]
    tla = _tool("tla_check")(module=str(shop / "nowhere" / "X.tla"), cfg="X.cfg")
    assert tla["refused"] == "PathRefused"


def test_an_ambiguous_bare_name_is_refused_with_its_candidates(shop):
    index = build_index(shop)
    other = shop / "shop" / "orders" / ".deixon" / "Inventory.tla"
    other.write_text((shop / "shop" / "inventory" / ".deixon" / "Inventory.tla").read_text())
    with pytest.raises(PathRefused, match="ambiguous"):
        resolve_spec_path("Inventory", ".tla", root=shop, index=index)
    # with the bundle named, its own spec directory decides
    got = resolve_spec_path("Inventory", ".tla", root=shop, index=index, bundle=("shop.inventory",))
    assert got.endswith("shop/inventory/.deixon/Inventory.tla")


# ================================================================ TLA-ORPHAN and controls

@pytest.fixture
def ctl(tmp_path):
    base = (FIX / "clean" / "Reservation.tla").read_text()
    (tmp_path / "Reservation.tla").write_text(base)
    (tmp_path / "Reservation.cfg").write_text((FIX / "clean" / "Reservation.cfg").read_text())
    (tmp_path / "ReservationControl.tla").write_text(base.replace("MODULE Reservation ", "MODULE ReservationControl "))
    return tmp_path


def _orphans(path: Path, cfg: str) -> list[str]:
    return [f.message.split()[0] for f in lint_orphan_definitions(load_module(path), read_cfg(cfg))]


def test_a_control_cfg_accepts_obligations_its_siblings_declare(ctl):
    only = "SPECIFICATION Spec\nCONSTANT MaxStock = 3\nINVARIANT Conserved\n"
    (ctl / "ReservationControl.cfg").write_text(only)
    # an unmarked cfg for the copy: TypeOK and EventuallyClosed are orphans
    assert sorted(_orphans(ctl / "ReservationControl.tla", only)) == ["EventuallyClosed", "TypeOK"]
    marked = "\\* @control the fixed copy, checked for Conserved only\n" + only
    (ctl / "ReservationControl.cfg").write_text(marked)
    assert _orphans(ctl / "ReservationControl.tla", marked) == []
    # a module whose cfgs are all control cfgs: a cfg checked from elsewhere is judged the same way
    assert _orphans(ctl / "ReservationControl.tla", only) == []
    # a bare marker is no control, and the refusal says why
    bare = "\\* @control\n" + only
    (ctl / "ReservationControl.cfg").write_text(bare)
    found = lint_orphan_definitions(load_module(ctl / "ReservationControl.tla"), read_cfg(bare))
    assert found and all("gives no reason" in f.message for f in found)


def test_not_checked_is_an_explicit_opt_out(ctl):
    only = "SPECIFICATION Spec\nCONSTANT MaxStock = 3\nINVARIANT Conserved\nINVARIANT TypeOK\n"
    p = ctl / "ReservationControl.tla"
    (ctl / "ReservationControl.cfg").write_text(only)
    assert _orphans(p, only) == ["EventuallyClosed"]
    p.write_text(p.read_text().replace("\\* @req R2\n", "\\* @req R2\n\\* @not-checked the copy checks safety only\n"))
    assert _orphans(p, only) == []
