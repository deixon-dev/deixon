"""Engine defects spec authors hit in interfaces, compositions and reproduction.

Every test runs real SANY/TLC and real code under the deterministic scheduler; the MCP tools
are called as the shell CLI calls them (the tool's function, with the server's gates).
"""

import json
import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.compose.composition import lint_composition
from deixon_engine.compose.interfaces import lint_client_imports
from deixon_engine.mcp.headless import call_tool
from deixon_engine.mcp.server import build_server
from deixon_engine.errors import Refusal
from deixon_engine.repro import FindingLog, FindingRefused, _load_harness, reproduce, require_thread_steps
from deixon_engine.tla.text import read_module

FIX = Path(__file__).resolve().parent / "fixtures"
DC = FIX / "defects_compose"


@pytest.fixture(autouse=True)
def _replay_env(monkeypatch):
    # these tests exercise the replay machinery (recorded-harness regression coverage), the one
    # path on which running code stays allowed (the tool is otherwise static-only)
    monkeypatch.setenv("DEIXON_REPLAY", "1")


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _forget(*packages):
    for m in [m for m in sys.modules if m.split(".")[0] in packages]:
        del sys.modules[m]


@pytest.fixture
def shop(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    note_stateless(str(dest), "compose tests run outside a run")
    return dest


@pytest.fixture
def waitapp(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "waitapp"
    shutil.copytree(DC / "waitapp", dest)
    note_stateless(str(dest), "compose tests run outside a run")
    _forget("waitapp")
    yield dest
    _forget("waitapp")


@pytest.fixture
def counterapp(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "counterapp"
    shutil.copytree(DC / "counterapp", dest)
    note_stateless(str(dest), "compose tests run outside a run")
    _forget("counterapp")
    yield dest
    _forget("counterapp")


def _wait_args(root: Path, **extra) -> dict:
    d = root / "waitapp" / ".deixon"
    return {"root": str(root), "bundle": "waitapp", "module": str(d / "Wait.tla"), "cfg": str(d / "Wait.cfg"),
            "harness": str(d / "harness_wait.py"), **extra}


def _counting_args(root: Path, harness: str = "harness_counting.py", **extra) -> dict:
    d = root / ".deixon" / "compositions"
    return {"root": str(root), "spec": str(d / "Counting.tla"), "cfg": str(d / "Counting.cfg"),
            "harness": str(d / harness), **extra}


# ---------------------------------------------------------------- 6: publishing an interface that instantiates one

ORDERS_IFACE = """---------------------------- MODULE Orders_Iface ----------------------------
\\* Published interface of shop.orders. PARTIAL: place_order only. It relies on shop.inventory
\\* through that module's published interface.
EXTENDS Naturals

CONSTANTS InitialStock, OrderIds

VARIABLES db, sold, status

Inv == INSTANCE Inventory_Iface

OVars == <<db, sold, status>>

OInit == /\\ Inv!IInit
         /\\ status = [o \\in OrderIds |-> "new"]

\\* @code shop.orders.service.place_order
OPlace(o) == /\\ status[o] = "new"
             /\\ Inv!IReserve
             /\\ status' = [status EXCEPT ![o] = "reserved"]

OSpec == OInit /\\ [][\\E o \\in OrderIds : OPlace(o)]_OVars
=============================================================================
"""


def test_6_an_interface_that_instantiates_a_published_interface_can_be_published(shop, admitting_pool):
    spec_dir = shop / "shop" / "orders" / ".deixon"
    (spec_dir / "Orders_Iface.tla").write_text(ORDERS_IFACE)
    out = _tool("publish_module_interface")(root=str(shop), bundle="shop.orders",
                                            interface=str(spec_dir / "Orders_Iface.tla"),
                                            module_spec=str(spec_dir / "Orders.tla"))
    assert "refused" not in out, out
    assert out["module"] == "Orders_Iface" and out["operations"] == ["shop.orders.service.place_order"]
    assert (shop / ".deixon" / "interfaces" / "shop.notify+shop.orders" / "Orders_Iface.tla").exists()
    # still a real parse: an interface instantiating something nobody published is refused
    (spec_dir / "Orders_Iface.tla").write_text(ORDERS_IFACE.replace("INSTANCE Inventory_Iface",
                                                                   "INSTANCE Nowhere_Iface"))
    bad = _tool("publish_module_interface")(root=str(shop), bundle="shop.orders",
                                            interface=str(spec_dir / "Orders_Iface.tla"),
                                            module_spec=str(spec_dir / "Orders.tla"))
    assert bad["refused"] == "PublishRefused" and "does not parse" in bad["reason"]


# ---------------------------------------------------------------- 7: refinement with an assumed interface

BILLING_ASSUMED = """---------------------------- MODULE Billing_Assumed ----------------------------
\\* shop.inventory's assumption about shop.billing (not in this clone): a price per unit.
EXTENDS Naturals

UnitPrice == 3
=============================================================================
"""


def test_7_refinement_check_resolves_the_module_specs_assumed_interfaces(shop, admitting_pool):
    spec_dir = shop / "shop" / "inventory" / ".deixon"
    assumed = spec_dir / "assumed" / "shop.billing"
    assumed.mkdir(parents=True)
    (assumed / "Billing_Assumed.tla").write_text(BILLING_ASSUMED)
    mod = spec_dir / "Inventory.tla"
    mod.write_text(mod.read_text().replace("\nvars ==", "\nBill == INSTANCE Billing_Assumed\n\nvars ==", 1))
    assert "Bill == INSTANCE Billing_Assumed" in mod.read_text()
    iface = shop / ".deixon" / "interfaces" / "shop.inventory" / "Inventory_Iface.tla"
    args = dict(root=str(shop), module=str(mod), cfg=str(spec_dir / "Inventory.cfg"), interface=str(iface))
    out = _tool("refinement_check")(**args)                      # the bundle is found from the module's place
    assert out.get("outcome") == "clean", out
    assert _tool("refinement_check")(**args, bundle="shop.inventory")["outcome"] == "clean"


# ---------------------------------------------------------------- 8, 9: deadlock reproduction through the tool

def test_8_a_deadlock_is_reproduced_through_the_tool_with_the_models_completing_control(waitapp, admitting_pool):
    out = _tool("reproduce_counterexample")(**_wait_args(waitapp))
    assert "refused" not in out, out
    rep = out["reproduction"]
    assert out["verdict"]["outcome"] == "deadlock"
    assert rep["schedule"] == [["setter", "set"], ["waiter", "wait"]] or \
        rep["schedule"] == [("setter", "set"), ("waiter", "wait")]
    assert rep["failures"] == ["hang: waiter never finished"] * rep["runs"]
    assert rep["reproduced"] is True and rep["control"] is None
    assert "completing schedule" in rep["control_ran"] and "waiter" in rep["control_ran"]
    assert out["failing_test"] is not None
    assert FindingLog(waitapp).report(title="lost wakeup", status="bug", subject="Wait", property="deadlock",
                                      catalogue="deadlock", reproduction_id=rep["id"])["status"] == "bug"


def test_8_the_headless_client_reproduces_the_deadlock_too(waitapp):
    out = call_tool("reproduce_counterexample", _wait_args(waitapp))
    assert out["reproduction"]["reproduced"] is True


def test_9_reproduce_counterexample_carries_the_unconstrained_neighbours(waitapp, admitting_pool):
    out = _tool("reproduce_counterexample")(**_wait_args(waitapp, touched=["zkserver"]))
    assert out["verdict"]["neighbours"] == {"zkserver": "unconstrained"}
    assert "zkserver: unconstrained" in out["verdict"]["strength"]


# ---------------------------------------------------------------- 10: explicit control; deterministic defects

ORDER_DEPENDENT_CHECK = '''

def check(ctx, results):
    # fails whenever caller b's call returned first (the counterexample makes both return 1)
    return "b returned 1" if results.get("b") == 1 else None
'''


def _counterexample(run_actions):
    trace = [TraceState(1, "Init", {"pc": '[a |-> "read", b |-> "read"]'})]
    pcs = {"a": "read", "b": "read"}
    for i, (action, t, nxt) in enumerate(run_actions, start=2):
        pcs[t] = nxt
        trace.append(TraceState(i, action, {"pc": "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"},
                                (t,)))
    return TLCRun("invariant", "AllCounted", 12, 5, 5, len(trace) - 1, tuple(trace), None, {}, False, "", None)


LOST_UPDATE = [("CRead", "a", "write"), ("CRead", "b", "write"), ("CWrite", "a", "done"), ("CWrite", "b", "done")]


def test_10_an_explicit_control_order_is_run_and_reported(counterapp, tmp_path):
    src = counterapp / ".deixon" / "compositions" / "harness_counting.py"
    harness = src.parent / "harness_order.py"
    harness.write_text(src.read_text().split("\ndef check")[0] + ORDER_DEPENDENT_CHECK)
    run = _counterexample(LOST_UPDATE)
    default = reproduce(run, harness, root=counterapp, copies=1, subject="Counting")
    assert default.reproduced and default.control_ran == "serial, sorted thread names: a, b"
    given = reproduce(run, harness, root=counterapp, copies=1, subject="Counting", control=["b", "a"])
    # the given order fails and the other serial order holds: an order-dependent reproduction, whose control is the order that held
    assert given.control_ran.startswith("serial, order a, b: held (the serial, given order: b, a failed")
    assert given.reproduced and given.order_dependent and given.passing_order == ["a", "b"]
    assert given.serial_orders[0] == {"order": ["b", "a"], "outcome": "fails", "message": "b returned 1"}
    assert given.id != default.id                       # a different control is a different reproduction
    sched = reproduce(run, harness, root=counterapp, copies=1, subject="Counting",
                      control=[("a", "cread"), ("a", "cwrite"), ("b", "cread"), ("b", "cwrite")])
    assert sched.reproduced and sched.control_ran.startswith("schedule, given:")
    with pytest.raises(Exception, match="every thread"):
        reproduce(run, harness, root=counterapp, copies=1, subject="Counting", control=["a"])


def test_10_a_defect_that_fails_in_every_order_with_two_threads_is_a_race(counterapp, admitting_pool):
    src = counterapp / ".deixon" / "compositions" / "harness_counting.py"
    always = src.parent / "harness_always.py"
    always.write_text(src.read_text().split("\ndef check")[0] +
                      "\n\ndef check(ctx, results):\n    return 'the counter API is wrong in every order'\n")
    out = _tool("reproduce_composition_counterexample")(**_counting_args(counterapp, "harness_always.py",
                                                                         control=["b", "a"]))
    rep = out["reproduction"]
    # every whole-call order fails, yet two threads take part — a race, not a deterministic defect
    assert rep["reproduced"] is True and rep["deterministic"] is False and rep["kind"] == "race"
    assert rep["control_ran"] == "serial, given order: b, a"
    assert rep["error"] is None and "finding_kind" not in out
    assert rep["label"].startswith("race: fails in every serial order of whole calls")
    assert "it still needs threads" in rep["label"] and rep["gil_reachable"] is True
    f = FindingLog(counterapp).report(title="t", status="bug", subject="Counting", property="AllCounted",
                                      catalogue="data-consistency", reproduction_id=rep["id"])
    assert f["kind"] == "race"
    with pytest.raises(FindingRefused, match="reproduced as a race"):
        FindingLog(counterapp).report(title="t", status="deterministic defect", subject="Counting",
                                      property="AllCounted", catalogue="data-consistency", reproduction_id=rep["id"])


def test_10_the_module_tool_takes_an_explicit_control(waitapp, admitting_pool):
    out = _tool("reproduce_counterexample")(**_wait_args(waitapp, control=[["waiter", "wait"], ["setter", "set"]]))
    rep = out["reproduction"]
    assert rep["control_ran"].startswith("schedule, given:") and rep["reproduced"] is True


# ---------------------------------------------------------------- 11: replaying a composition counterexample

def test_11_a_composition_counterexample_is_replayed_on_the_real_code(counterapp, admitting_pool):
    out = _tool("reproduce_composition_counterexample")(**_counting_args(counterapp))
    assert "refused" not in out, out
    rep = out["reproduction"]
    assert out["verdict"]["outcome"] == "violated" and rep["violated"] == "AllCounted"
    assert rep["reproduced"] is True and rep["control"] is None and len(rep["failures"]) == rep["runs"]
    assert [tuple(s) for s in rep["schedule"]] == [("a", "cread"), ("b", "cread"), ("a", "cwrite"), ("b", "cwrite")]
    assert rep["control_ran"] == "serial, sorted thread names: a, b"
    assert out["failing_test"] is not None


def test_11_a_composition_whose_steps_are_not_thread_steps_is_refused_with_its_reason(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    comp = tmp_path / "composition"
    shutil.copytree(FIX / "composition", comp)
    note_stateless(str(comp), "compose tests run outside a run")
    shutil.copyfile(DC / "counterapp" / ".deixon" / "policy.yaml", comp / ".deixon" / "policy.yaml")
    harness = tmp_path / "h.py"
    harness.write_text("def setup(c): return {}\ndef workers(c, t): return {}\ndef points(): return {}\n"
                       "def check(c, r): return None\n")
    out = _tool("reproduce_composition_counterexample")(
        root=str(comp), spec=str(comp / "system/ShopSystem.tla"), cfg=str(comp / "system/ShopSystem.cfg"),
        harness=str(harness))
    assert out["refused"] == "Refusal"
    assert "program counter" in out["reason"] and "pc" in out["reason"]


# ---------------------------------------------------------------- 14: a primed read in a property is not a write

def test_14_a_primed_read_in_a_property_is_not_a_client_write(counterapp):
    spec = counterapp / ".deixon" / "compositions" / "Counting.tla"
    text = spec.read_text().replace(
        "\n=====", "\n\\* Action property: a step that changes val is a caller's write step.\n"
        "CountedUnderWrite == [][val' # val => \\E t \\in Threads : pc[t] = \"write\" /\\ pc'[t] = \"done\"]_vars\n"
        "\n=====", 1)
    assert "CountedUnderWrite" in text
    assert lint_composition(read_module(text), counterapp) == []
    # an action of the spec that sets the interface's state itself is still refused
    direct = text.replace("Write(t) == C!CWrite(t)",
                          "Write(t) == /\\ pc[t] = \"write\"\n            /\\ val' = tmp[t] + 1\n"
                          "            /\\ pc' = [pc EXCEPT ![t] = \"done\"]\n            /\\ UNCHANGED tmp")
    found = lint_composition(read_module(direct), counterapp)
    assert {f.message.split()[0] for f in found if f.code == "CLIENT-WRITES-NEIGHBOUR"} == {"Write"}


def test_14_an_action_reached_only_through_the_next_relation_is_still_checked(counterapp):
    lib = [counterapp / ".deixon" / "interfaces" / "counterapp"]
    mod = read_module("---- MODULE M ----\nVARIABLES val, tmp, pc\nC == INSTANCE Counter_Iface WITH Callers <- {1}\n"
                      "Bump == val' = val + 1 /\\ UNCHANGED <<tmp, pc>>\nStep == Bump\nNext == Step\n"
                      "Spec == C!CInit /\\ [][Next]_<<val, tmp, pc>>\n====\n")
    assert [f.message.split()[0] for f in lint_client_imports(mod, lib=lib)] == ["Bump"]


# ---------------------------------------------------------------- 21: the harness is a registered module

HARNESS_21 = '''import sys
from dxshim.scheduler import locate

ME = sys.modules[__name__]
VERSION = {version}

def setup(copies): return {{}}
def workers(ctx, threads): return {{}}
def points(): return {{locate(sys.modules[__name__], "VERSION ="): "v"}}
def check(ctx, results): return None
'''


def test_21_the_harness_module_is_in_sys_modules_while_it_runs(tmp_path):
    h = tmp_path / "harness_self.py"
    h.write_text(HARNESS_21.format(version=1))
    mod = _load_harness(h, tmp_path)
    assert mod.ME is mod and sys.modules[mod.__name__] is mod
    assert list(mod.points().values()) == ["v"]
    h.write_text(HARNESS_21.format(version=2))
    again = _load_harness(h, tmp_path)                    # a reload replaces the registered module
    assert again.VERSION == 2 and sys.modules[again.__name__] is again
    h.write_text("raise RuntimeError('broken harness')\n")
    with pytest.raises(RuntimeError):
        _load_harness(h, tmp_path)
    assert again.__name__ not in sys.modules              # a failed load leaves nothing half-registered


def test_21_a_harness_that_fails_to_load_is_not_left_in_sys_modules_either(tmp_path):
    h = tmp_path / "harness_bad.py"
    h.write_text("import sys\nassert sys.modules[__name__]\nraise ValueError('bad')\n")
    with pytest.raises(ValueError):
        _load_harness(h, tmp_path)
    assert not [m for m, v in sys.modules.items() if getattr(v, "__file__", None) == str(h)]


# ---------------------------------------------------------------- refusals of the new code (test_rules)

def test_11_require_thread_steps_refuses_a_step_that_names_no_thread_of_pc():
    pcs = {"pc": '[a |-> "read", b |-> "read"]'}
    run = TLCRun("invariant", "P", 12, 2, 2, 1,
                 (TraceState(1, "Init", pcs), TraceState(2, "Check", pcs, ("o1",))), None, {}, False, "", None)
    with pytest.raises(Refusal, match="not a thread"):
        require_thread_steps(run)
    no_pc = TLCRun("invariant", "P", 12, 2, 2, 1, (TraceState(1, "Init", {}), TraceState(2, "Check", {}, ("o1",))),
                   None, {}, False, "", None)
    with pytest.raises(Refusal, match="program counter"):
        require_thread_steps(no_pc)
    labelled = TLCRun("invariant", "P", 12, 2, 2, 1,
                      (TraceState(1, "Init", pcs),
                       TraceState(2, '<C!CRead("a") line 1, col 1 to line 1, col 9 of module M>', pcs)),
                      None, {}, False, "", None)
    require_thread_steps(labelled)                       # an instantiated operator's step binds to its thread


def test_11_the_composition_tool_refuses_a_clean_composition(counterapp, admitting_pool):
    cfg = counterapp / ".deixon" / "compositions" / "Counting.cfg"
    cfg.write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    spec = cfg.with_suffix(".tla")
    spec.write_text(spec.read_text().replace("\\* Catalogue property", "\\* @not-checked\n\\* Catalogue property"))
    out = _tool("reproduce_composition_counterexample")(**_counting_args(counterapp))
    assert out.get("refused") == "Refusal" and "no counterexample" in out["reason"], out


# ---------------------------------------------------------------- 12 (lead's addition): sibling cfgs through module_check

def test_12_module_check_sees_the_module_specs_sibling_cfgs(counterapp, admitting_pool):
    d = counterapp / "counterapp" / ".deixon"
    for cfg, prop in (("Counter.cfg", None), ("Counter_counted.cfg", "AllCounted")):
        out = _tool("module_check")(root=str(counterapp), bundle="counterapp", module=str(d / "Counter.tla"),
                                    cfg=str(d / cfg))
        assert out.get("outcome") == "clean", out
        assert "@not-checked" not in (d / "Counter.tla").read_text()
    (d / "Counter_counted.cfg").unlink()                 # with no cfg checking AllCounted it is an orphan again
    out = _tool("module_check")(root=str(counterapp), bundle="counterapp", module=str(d / "Counter.tla"),
                                cfg=str(d / "Counter.cfg"))
    assert out.get("refused") == "LintRejected" and "AllCounted" in json.dumps(out, default=str), out


# ---------------------------------------------------------------- the 'deterministic defect' finding status

def _always_failing(counterapp) -> dict:
    src = counterapp / ".deixon" / "compositions" / "harness_counting.py"
    (src.parent / "harness_always.py").write_text(
        src.read_text().split("\ndef check")[0] + "\n\ndef check(ctx, results):\n    return 'wrong in every order'\n")
    return _tool("reproduce_composition_counterexample")(**_counting_args(counterapp, "harness_always.py"))


def test_a_race_in_every_order_is_recorded_as_a_bug_and_listed(counterapp, admitting_pool):
    from deixon_engine.survey.policy import Policy
    from deixon_engine.survey.report import first_look
    out = _always_failing(counterapp)
    rep = out["reproduction"]
    assert out["failing_test"] is not None                     # it fails on the real code: a test pins it
    # two threads take part, so failing in every order is a race, not a deterministic defect
    assert rep["reproduced"] is True and rep["kind"] == "race"
    log = FindingLog(counterapp)
    common = dict(title="counter wrong in every order", subject="Counting", property="AllCounted", catalogue="data-consistency",
                  reproduction_id=rep["id"])
    rec = log.report(status="bug", **common)
    assert rec["status"] == "bug" and rec["kind"] == "race"
    with pytest.raises(FindingRefused, match="reproduced as a race"):   # a deterministic claim says what to use
        log.report(status="deterministic defect", **common)
    bugs = first_look(counterapp, "counterapp", policy=Policy(depth_slices=0))["sections"]["1_bugs"]
    assert [(b["status"], b["kind_label"]) for b in bugs] == [("bug", rep["label"])]


def test_a_deterministic_defect_is_recorded_under_its_own_status_and_listed_with_the_bugs(counterapp):
    from deixon_engine.repro import DETERMINISTIC
    from deixon_engine.survey.policy import Policy
    from deixon_engine.survey.report import first_look
    src = counterapp / ".deixon" / "compositions" / "harness_counting.py"
    always = src.parent / "harness_always.py"
    always.write_text(src.read_text().split("\ndef check")[0] +
                      "\n\ndef check(ctx, results):\n    return 'wrong with one thread'\n")
    trace = [TraceState(1, "Init", {"pc": '[a |-> "read"]'})]
    pcs = {"a": "read"}
    for i, (action, nxt) in enumerate([("CRead", "write"), ("CWrite", "done")], start=2):
        pcs["a"] = nxt
        trace.append(TraceState(i, action, {"pc": '[a |-> "%s"]' % nxt}, ("a",)))
    run = TLCRun("invariant", "AllCounted", 12, 5, 5, len(trace) - 1, tuple(trace), None, {}, False, "", None)
    rep = reproduce(run, always, root=counterapp, copies=1, subject="Counting", runs=2)
    assert rep.deterministic and rep.kind == "deterministic" and not rep.reproduced
    log = FindingLog(counterapp)
    log.record_reproduction(rep)
    rec = log.report(title="counter wrong alone", status="deterministic defect", subject="Counting",
                     property="AllCounted", catalogue="data-consistency", reproduction_id=rep.id)
    assert rec["status"] == "deterministic defect" and rec["kind"] == "deterministic"
    bugs = first_look(counterapp, "counterapp", policy=Policy(depth_slices=0))["sections"]["1_bugs"]
    assert [(b["status"], b.get("label")) for b in bugs] == [("deterministic defect", DETERMINISTIC)]


def test_a_race_or_an_unreproduced_run_is_refused_as_a_deterministic_defect(counterapp, admitting_pool):
    race = _tool("reproduce_composition_counterexample")(**_counting_args(counterapp))["reproduction"]
    assert race["reproduced"] is True
    log = FindingLog(counterapp)
    common = dict(title="t", subject="Counting", property="AllCounted", catalogue="data-consistency")
    with pytest.raises(FindingRefused, match="reproduced as a race"):
        log.report(status="deterministic defect", reproduction_id=race["id"], **common)
    src = counterapp / ".deixon" / "compositions" / "harness_counting.py"
    (src.parent / "harness_never.py").write_text(
        src.read_text().split("\ndef check")[0] + "\n\ndef check(ctx, results):\n    return None\n")
    held = _tool("reproduce_composition_counterexample")(**_counting_args(counterapp, "harness_never.py"))
    assert held["reproduction"]["reproduced"] is False and held["reproduction"]["deterministic"] is False
    with pytest.raises(FindingRefused, match="model-level finding"):
        log.report(status="deterministic defect", reproduction_id=held["reproduction"]["id"], **common)
    with pytest.raises(FindingRefused, match="must cite a reproduction"):
        log.report(status="deterministic defect", **common)
    with pytest.raises(FindingRefused, match="status must be one of"):
        log.report(status="defect", reproduction_id=race["id"], **common)
