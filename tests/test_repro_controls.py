"""Reproduction controls, harness ergonomics and the deterministic-defect gate (src/deixon_engine/repro.py).

Defects fixed here:
- the default serial control (sorted names) can itself be the failing order, and a control that
  hangs was counted as a failure; both turned an ordering race into a "deterministic defect";
- a confirmed static confirmation with a one-thread counterexample could not be a deterministic defect;
- harness: the src layout was not on sys.path, a worker exception aborted the tool, and
  ``locate(within=...)`` took only a function object;
- ``repro.SHIMS`` was a source-tree path, missing from an installed wheel.

Every fixture is synthetic: a tiny package in a src layout under tmp_path and a counterexample built by hand.
"""

import sys
import tomllib
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.repro import (DETERMINISTIC, INCONCLUSIVE, SHIMS, FindingLog, FindingRefused, _load_harness,
                                    _other_orders, reproduce, scheduling_label)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import DeterministicScheduler, ScheduleError, locate  # noqa: E402

APP = '''
import time


class Conn:
    def __init__(self, hold=0.0):
        self.connected = False
        self.stop = False
        self.errors = []
        self.hold = hold

    def connect(self):
        self.connected = True            # @step connect
        # the network loop: with hold > 0 it runs until a publisher stops it (bounded, so a test never
        # leaves a thread spinning for long)
        end = time.monotonic() + self.hold
        while self.hold and not self.stop and time.monotonic() < end:
            time.sleep(0.005)

    def publish(self):
        if not self.connected:           # @step publish
            self.errors.append("published before connect")
        self.stop = True

    def publish_or_raise(self):
        if not self.connected:           # @step publish
            raise RuntimeError("not connected")
        self.stop = True
'''

HARNESS = '''
import inspect

from {pkg} import conn


def setup(copies):
    return {{"c": conn.Conn(hold={hold})}}


def workers(ctx, threads):
    c = ctx["c"]
    return {{t: (c.connect if "net" in t else c.{publish}) for t in threads}}


def points():
    path = inspect.getsourcefile(conn)
    lines = open(path).read().splitlines()
    return {{(path, i): m.split("@step ")[1].strip() for i, m in enumerate(lines, start=1) if "@step" in m}}


def check(ctx, results):
    return "; ".join(ctx["c"].errors) or None
'''


def _forget(pkg):
    for m in [m for m in sys.modules if m.split(".")[0] == pkg]:
        del sys.modules[m]


_N = iter(range(10_000))


@pytest.fixture
def app(tmp_path):
    """A project in the src layout: <root>/src/<pkg>/conn.py; the harness imports <pkg> by name."""
    pkg = f"ordapp{next(_N)}"
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "conn.py").write_text(APP)
    (root / ".deixon").mkdir()

    def harness(*, hold=0.0, publish="publish"):
        h = root / ".deixon" / f"harness_{next(_N)}.py"
        h.write_text(HARNESS.format(pkg=pkg, hold=hold, publish=publish))
        return h

    yield root, pkg, harness
    _forget(pkg)


def _run(steps: list[tuple[str, str]], threads: list[str]) -> TLCRun:
    """A counterexample: each step one thread's action, the thread its single argument."""
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    return TLCRun("invariant", "ConnectedFirst", 12, 5, 5, len(trace) - 1, tuple(trace), None, {}, False, "", None)


PUBLISH_FIRST = [("caller", "publish"), ("net", "connect")]


# ---------------------------------------------------------------- the default control is the failing order

def test_a_failing_default_order_with_a_passing_other_order_is_an_order_dependent_reproduction(app):
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(), root=root, copies=1, subject="Conn", runs=3)
    # sorted names (caller, net) is the failing order: publish before connect
    assert rep.serial_orders[0] == {"order": ["caller", "net"], "outcome": "fails",
                                    "message": "published before connect"}
    assert rep.serial_orders[1]["order"] == ["net", "caller"] and rep.serial_orders[1]["outcome"] == "holds"
    assert rep.reproduced and not rep.deterministic
    assert rep.order_dependent and rep.passing_order == ["net", "caller"]
    assert rep.control is None and rep.control_ran.startswith("serial, order net, caller: held")
    assert "sorted thread names: caller, net failed" in rep.control_ran
    # a schedule-dependent race: whole calls in one order fail, so no switch inside a call is needed
    assert rep.kind == "race" and rep.failing_order == ["caller", "net"]
    assert rep.label == scheduling_label(["caller", "net"], ["net", "caller"], rep.control_ran)
    assert rep.label.startswith("race: whole calls in order caller, net fail")
    assert rep.gil_reachable is True and "any runtime" in rep.gil["note"] and rep.gil["pauses"] == []

    log = FindingLog(root)
    log.record_reproduction(rep)
    common = dict(title="publish before connect", subject="Conn", property="ConnectedFirst", catalogue="ordering-causality",
                  reproduction_id=rep.id)
    with pytest.raises(FindingRefused, match="depends on the order of the threads"):
        log.report(status="deterministic defect", **common)
    f = log.report(status="bug", **common)
    assert f["order_dependent"] is True and f["passing_order"] == ["net", "caller"]
    assert f["kind"] == "race" and f["failing_order"] == ["caller", "net"] and f["gil_reachable"] is True
    assert f["kind_label"].startswith("race: whole calls in order caller, net fail")
    assert f["evidence"] == "reproduced on the code"


def test_a_given_serial_order_that_fails_is_checked_against_the_other_orders_too(app):
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(), root=root, copies=1, subject="Conn", runs=2,
                    control=["caller", "net"])
    assert rep.reproduced and rep.order_dependent and rep.passing_order == ["net", "caller"]
    assert "the serial, given order: caller, net failed" in rep.control_ran


def test_a_failure_in_every_serial_order_with_two_threads_is_a_race(app):
    root, _, harness = app
    h = harness()
    h.write_text(h.read_text().replace('return "; ".join(ctx["c"].errors) or None', 'return "wrong in every order"'))
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), h, root=root, copies=1, subject="Conn", runs=2)
    # every whole-call order fails, yet two threads take part
    assert rep.reproduced and not rep.deterministic and not rep.order_dependent and rep.kind == "race"
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "fails"]
    assert rep.error is None
    assert rep.label.startswith("race: fails in every serial order of whole calls (2 run)")
    assert "it still needs threads caller, net" in rep.label and rep.gil_reachable is True


def test_a_single_thread_trace_fails_without_any_interleaving(app):
    root, _, harness = app
    rep = reproduce(_run([("caller", "publish")], ["caller"]), harness(), root=root, copies=1, subject="Conn",
                    runs=2)
    assert rep.deterministic and len(rep.serial_orders) == 1


def test_the_orders_tried_are_every_other_permutation_up_to_four_threads_then_rotations_and_reverses():
    assert _other_orders(["a", "b"]) == [["b", "a"]]
    assert len(_other_orders(list("abcd"))) == 23
    five = _other_orders(list("abcde"))
    assert ["b", "c", "d", "e", "a"] in five and ["e", "d", "c", "b", "a"] in five and len(five) == 9


# ---------------------------------------------------------------- an order that cannot complete

def test_when_the_other_order_hangs_the_control_is_inconclusive_not_deterministic(app):
    # caller, net fails; net, caller never completes: the network loop runs until a publisher stops it
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(hold=3.0), root=root, copies=1, subject="Conn",
                    runs=2, timeout=0.5)
    assert len(rep.failures) == 2
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "did not complete"]
    assert not rep.deterministic and not rep.reproduced
    assert rep.control_inconclusive.startswith(INCONCLUSIVE)
    assert rep.error.startswith(INCONCLUSIVE) and "every serial order that completed fails" in rep.error
    log = FindingLog(root)
    log.record_reproduction(rep)
    common = dict(title="t", subject="Conn", property="ConnectedFirst", catalogue="data-consistency", reproduction_id=rep.id)
    for status in ("deterministic defect", "bug"):
        with pytest.raises(FindingRefused, match="control is inconclusive"):
            log.report(status=status, **common)


def test_a_default_control_that_hangs_is_never_a_failure(app):
    # sorted names put the network loop first: the default control itself hangs
    root, _, harness = app
    steps = [("b_caller", "publish"), ("a_net", "connect")]
    rep = reproduce(_run(steps, ["a_net", "b_caller"]), harness(hold=3.0), root=root, copies=1, subject="Conn",
                    runs=2, timeout=0.5)
    assert rep.serial_orders[0]["order"] == ["a_net", "b_caller"]
    assert rep.serial_orders[0]["outcome"] == "did not complete"
    assert not rep.deterministic and not rep.reproduced and rep.control_inconclusive
    assert rep.error.startswith(INCONCLUSIVE) and not rep.error.startswith(DETERMINISTIC)


# ---------------------------------------------------------------- harness ergonomics

def test_the_harness_loader_adds_the_src_layout(app):
    root, pkg, harness = app
    _load_harness(harness(), root)
    assert str(root / "src") in sys.path and str(root) in sys.path


def test_a_worker_exception_is_the_runs_outcome_and_does_not_abort_the_replay(app):
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(publish="publish_or_raise"), root=root,
                    copies=1, subject="Conn", runs=2)
    assert rep.failures == ["error: RuntimeError: not connected"] * 2
    assert rep.serial_orders[0]["message"] == "error: RuntimeError: not connected"
    assert rep.reproduced and rep.order_dependent          # the classification saw the error


def test_the_scheduler_returns_worker_errors_when_asked_and_raises_them_by_default():
    def boom():
        x = 1  # @step only
        raise ValueError(f"boom {x}")

    s = DeterministicScheduler({"w": boom}, raise_errors=False)
    out = s.run([("w", "only")])
    assert isinstance(out["w"], ValueError) and set(s.errors) == {"w"}
    with pytest.raises(ValueError, match="boom"):
        DeterministicScheduler({"w": boom}).run([("w", "only")])


class _Holder:
    def first(self):
        return "needle one"

    @property
    def prop(self):
        return "needle prop"


def test_locate_takes_a_dotted_name_as_well_as_a_function():
    mod = sys.modules[__name__]
    by_obj = locate(mod, "needle", within=_Holder.first)
    assert locate(mod, "needle", within="_Holder.first") == by_obj
    assert locate(_Holder, "needle", within="_Holder.first") == by_obj         # any object of the file
    assert locate(mod, "needle", within=f"{__name__}._Holder.first") == by_obj   # fully qualified
    assert locate(mod, "needle", within="_Holder.prop")[1] == by_obj[1] + 4      # a property: its getter
    with pytest.raises(ScheduleError, match="no such function"):
        locate(mod, "needle", within="_Holder.missing")


# ---------------------------------------------------------------- a one-thread static confirmation

def _confirmation(log, cid, verdict, schedule):
    log._append("confirmations.jsonl", {"id": cid, "verdict": verdict, "schedule": schedule, "reasons": [],
                                        "assumptions": [], "not_checked": [], "runtime": "unknown"})


def test_a_confirmed_one_thread_confirmation_is_a_deterministic_defect_statically_confirmed(tmp_path):
    log = FindingLog(tmp_path)
    _confirmation(log, "one", "confirmed", [["net", "pubrel"], ["net", "resend"]])
    _confirmation(log, "two", "confirmed", [["net", "pubrel"], ["caller", "publish"]])
    _confirmation(log, "bad", "refuted", [["net", "pubrel"]])
    common = dict(title="resent after pubrel", subject="Inflight", property="NoResend", catalogue="data-consistency")
    rec = log.report(status="deterministic defect", confirmation_id="one", **common)
    assert rec["status"] == "deterministic defect" and rec["evidence"] == "statically confirmed"
    # the refusal also names the kind; a record with no kind is undetermined, not deterministic
    with pytest.raises(FindingRefused, match="exactly one thread.*has 2 thread\\(s\\) \\(caller, net\\).*undetermined"):
        log.report(status="deterministic defect", confirmation_id="two", **common)
    with pytest.raises(FindingRefused, match="is refuted, not confirmed"):
        log.report(status="deterministic defect", confirmation_id="bad", **common)
    with pytest.raises(FindingRefused, match="must cite a reproduction"):
        log.report(status="deterministic defect", **common)
    with pytest.raises(FindingRefused, match="has one thread \\(net\\): it needs no interleaving"):
        log.report(status="bug", confirmation_id="one", **common)
    assert log.report(status="bug", confirmation_id="two", **common)["evidence"] == "statically confirmed"
    # still subject to the policy's bug_requires
    (tmp_path / ".deixon" / "policy.yaml").write_text(
        "evidence:\n  modes: [static, run_local]\n  bug_requires: reproduced on the code\n"
        "  decided_by: {action: accept, request_id: r1}\n")
    with pytest.raises(FindingRefused, match="requires a deterministic defect to be 'reproduced on the code'"):
        log.report(status="deterministic defect", confirmation_id="one", **common)


# ---------------------------------------------------------------- dxshim ships in the wheel

def test_dxshim_is_packaged_and_shims_resolves_in_the_source_tree():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["packages"]["find"]
    assert "shims/python" in cfg["where"] and "dxshim*" in cfg["include"] and "deixon_engine*" in cfg["include"]
    assert SHIMS == ROOT / "shims" / "python"


def test_shims_falls_back_to_the_installed_dxshim(monkeypatch, tmp_path):
    import deixon_engine.repro as repro
    site = tmp_path / "site"
    (site / "dxshim").mkdir(parents=True)
    (site / "dxshim" / "__init__.py").write_text("")
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda p: False if p == SHIMS / "dxshim" / "__init__.py" else real(p))
    monkeypatch.setattr(sys, "path", [str(site)] + [p for p in sys.path if Path(p).resolve() != SHIMS])
    for m in [m for m in sys.modules if m.split(".")[0] == "dxshim"]:
        monkeypatch.delitem(sys.modules, m)
    assert repro._shims() == site.resolve()
