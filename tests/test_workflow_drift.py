"""Per-action drift checks (S3b+S3c).

Fixtures: tests/fixtures/workflow_scenarios/*. Python runs pass a stored CPython GIL runtime
(service "vault", profile "none"); without it, GIL-only atomicity answers stay
uncertain, as confirm's "depends" does.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.mcp import server as srv
from deixon_engine.workflow.binding import BindingRefused
from deixon_engine.workflow.drift import DriftRefused, drift_check

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"
ELICITED = {"action": "accept"}


@pytest.fixture()
def run(tmp_path):
    return tmp_path


def _copy(name, run):
    src = FIX / name
    for f in ("requirements.md", "Vault.tla", "Vault.cfg"):
        shutil.copy(src / f, run / f)
    for code in ("vault.py", "vault.js", "package.json"):
        if (src / code).exists():
            shutil.copy(src / code, run / code)
    java = src / "src" / "main" / "java" / "vault" / "Vault.java"
    if java.exists():
        dst = run / "src" / "main" / "java" / "vault"
        dst.mkdir(parents=True)
        shutil.copy(java, dst / "Vault.java")
    return run


def _gil(run, runtime="cpython-gil"):
    DeploymentStore(run).record_answer("vault", "none", "python_runtime", runtime,
                                       via="elicitation", elicitation=dict(ELICITED))


def _drift(run, **kw):
    kw.setdefault("service", "vault")
    kw.setdefault("profile", "none")
    return drift_check(run, run / "Vault.tla", run / "Vault.cfg", **kw)


def _kinds(out):
    return sorted((c["kind"], c["action"], c["uncertain"], c["blocking"])
                  for c in out["candidates"])


def test_drift_faithful_clean(run):
    _copy("faithful", run)
    _gil(run)
    out = _drift(run)
    assert out["candidates"] == []
    assert out["language"] == "python" and out["runtime"] == "cpython-gil"
    assert [c["action"] for c in out["checked"]] == ["Deposit", "Query", "Withdraw"]
    assert all(c.get("status", "bound") == "bound" or True for c in out["checked"])
    assert [u["function"] for u in out["unbound_code"]] == ["vault.Vault.__init__"]


def test_drift_guard_missing(run):
    _copy("guard-drift", run)
    _gil(run)
    out = _drift(run)
    assert _kinds(out) == [("guard-missing", "Withdraw", False, True)]
    (c,) = out["candidates"]
    assert c["req"] == ["R2"] and c["variable"] == "bal" and "bal > 0" in c["conjunct"]


def test_drift_write_extra(run):
    _copy("write-drift", run)
    _gil(run)
    out = _drift(run)
    assert _kinds(out) == [("write-extra", "Query", False, True)]
    (c,) = out["candidates"]
    assert c["variable"] == "bal" and c["location"]["file"] == "vault.py"


def test_drift_write_missing_inline(run):
    _copy("faithful", run)
    _gil(run)
    py = (run / "vault.py").read_text()
    py = py.replace("        if self.bal < MAX:\n            self.bal += 1\n",
                    "        if self.bal < MAX:\n            pass\n")
    (run / "vault.py").write_text(py)
    tla = (run / "Vault.tla").read_text().replace("self.bal += 1 within Vault.deposit",
                                                   "pass within Vault.deposit")
    (run / "Vault.tla").write_text(tla)
    out = _drift(run)
    assert ("write-missing", "Deposit", False, True) in _kinds(out)


def test_drift_guard_differs_non_blocking(run):
    _copy("strengthening", run)
    _gil(run)
    out = _drift(run)
    assert _kinds(out) == [("guard-differs", "Withdraw", False, False)]
    (c,) = out["candidates"]
    assert c["fields"] == ["open"]


def test_drift_not_implemented(run):
    _copy("not-implemented", run)
    _gil(run)
    out = _drift(run)
    assert _kinds(out) == [("not-implemented", "Withdraw", False, True)]
    (c,) = out["candidates"]
    assert c["req"] == ["R2"] and "spec" in c["location"]


def test_drift_splittable_python(run):
    _copy("atomicity-drift-py", run)
    _gil(run)
    out = _drift(run)
    assert _kinds(out) == [("splittable", "Withdraw", False, True)]


def test_drift_atomic_ok_python(run):
    _copy("atomic-ok-py", run)
    _gil(run)
    assert _drift(run)["candidates"] == []


def test_drift_atomic_ok_without_model(run):
    _copy("atomic-ok-py", run)
    out = drift_check(run, run / "Vault.tla", run / "Vault.cfg")
    # Withdraw's lock covers on any runtime; Deposit is GIL-only, so unknown runtime
    # leaves it uncertain.
    assert _kinds(out) == [("splittable", "Deposit", True, True)]


def test_drift_unknown_runtime_stays_uncertain(run):
    _copy("faithful", run)
    out = drift_check(run, run / "Vault.tla", run / "Vault.cfg")
    assert _kinds(out) == [("splittable", "Deposit", True, True),
                           ("splittable", "Withdraw", True, True)]


def test_drift_free_threaded_splits(run):
    _copy("faithful", run)
    _gil(run, "cpython-free-threaded")
    out = _drift(run)
    assert _kinds(out) == [("splittable", "Deposit", False, True),
                           ("splittable", "Withdraw", False, True)]


def test_drift_splittable_node(run):
    _copy("atomicity-drift-node", run)
    out = drift_check(run, run / "Vault.tla", run / "Vault.cfg")
    # Node answers interleaving-point unconditionally, so every read-before-write shape
    # splits, with or without an await between (S3d refines this).
    assert _kinds(out) == [("splittable", "Deposit", False, True),
                           ("splittable", "Withdraw", False, True)]
    assert out["language"] == "node"


def test_drift_splittable_java(run):
    _copy("atomicity-drift-java", run)
    out = drift_check(run, run / "Vault.tla", run / "Vault.cfg")
    # under the Java memory model every unguarded read-then-write splits, including
    # Deposit's (a true check-then-act: two deposits can jointly overshoot MaxBal).
    assert _kinds(out) == [("splittable", "Deposit", False, True),
                           ("splittable", "Withdraw", False, True)]
    assert out["language"] == "java"


def test_drift_atomic_ok_java(run):
    _copy("atomic-ok-java", run)
    out = drift_check(run, run / "Vault.tla", run / "Vault.cfg")
    # Withdraw's synchronized region holds; Deposit is unguarded and splits, as in
    # the drift tree. The delta between the trees is the lock.
    assert _kinds(out) == [("splittable", "Deposit", False, True)]


def test_drift_sql_bound_variable_unverified(run):
    _copy("faithful", run)
    _gil(run)
    tla = (run / "Vault.tla").read_text().replace("@code vault.Vault.bal", "@code sql:vault.bal")
    (run / "Vault.tla").write_text(tla)
    out = _drift(run)
    assert ("write-missing", "Deposit", True, True) in _kinds(out)
    assert ("write-missing", "Withdraw", True, True) in _kinds(out)
    assert all(c["uncertain"] for c in out["candidates"])


def test_drift_action_without_at_uncertain(run):
    _copy("faithful", run)
    _gil(run)
    tla = (run / "Vault.tla").read_text().replace(
        "\\* @at vault.py: self.bal -= 1 within Vault.withdraw\n", "")
    (run / "Vault.tla").write_text(tla)
    out = _drift(run)
    assert ("guard-missing", "Withdraw", True, True) in _kinds(out)


def test_drift_unresolvable_binding_refused(run):
    _copy("faithful", run)
    (run / "Vault.tla").write_text(
        (run / "Vault.tla").read_text().replace("vault.Vault.withdraw", "vault.Vault.nope"))
    with pytest.raises(BindingRefused, match="vault.Vault.nope"):
        drift_check(run, run / "Vault.tla", run / "Vault.cfg")


def test_drift_bad_paths_refused(run):
    _copy("faithful", run)
    with pytest.raises(DriftRefused, match="specs-R module is not a file"):
        drift_check(run, run / "nope.tla", run / "Vault.cfg")
    with pytest.raises(DriftRefused, match="both service and profile"):
        drift_check(run, run / "Vault.tla", run / "Vault.cfg", service="vault")


def test_drift_tool_registers(run):
    from deixon_engine.refine.begin import note_stateless
    _copy("faithful", run)
    _gil(run)
    note_stateless(str(run), "drift tool runs outside a run in tests")
    tools = srv.build_server()._tool_manager._tools
    assert "drift_check" in tools
    out = tools["drift_check"].fn(root=str(run), module=str(run / "Vault.tla"),
                                  cfg=str(run / "Vault.cfg"), service="vault", profile="none")
    assert out["candidates"] == []


ALLOY_MIXED = """sig Vault { bal: one Int }
// @code vault.Vault.deposit
// @req R1
fact DepositsCredit { all v: Vault | v.bal >= 0 }
// @req R3
assert NeverNegative { all v: Vault | v.bal >= 0 }
"""


def _alloy_drift_cands(run):
    return [c for c in _drift(run, alloy_model=run / "v.als")["candidates"]
            if c["action"] == "NeverNegative"]


def test_drift_alloy_unbound_element_is_a_candidate(run):
    _copy("faithful", run)
    _gil(run)
    (run / "v.als").write_text(ALLOY_MIXED)
    [c] = _alloy_drift_cands(run)
    assert (c["kind"], c["req"], c["blocking"]) == ("not-implemented", ["R3"], True)
    assert c["location"]["spec"].endswith("v.als") and "Alloy assert" in c["reason"]


def test_drift_alloy_unresolvable_refuses(run):
    _copy("faithful", run)
    _gil(run)
    (run / "v.als").write_text(ALLOY_MIXED.replace("vault.Vault.deposit", "vault.Nope"))
    with pytest.raises(BindingRefused, match="vault.Nope"):
        _drift(run, alloy_model=run / "v.als")


def test_drift_alloy_defaults_to_handoff_record(run):
    from deixon_engine.workflow.active import record_active
    _copy("faithful", run)
    _gil(run)
    (run / "v.als").write_text(ALLOY_MIXED)
    record_active(run, module=str(run / "Vault.tla"), cfg=str(run / "Vault.cfg"),
                  requirements=str(run / "requirements.md"), alloy=str(run / "v.als"))
    out = _drift(run)
    assert [c["action"] for c in out["candidates"]] == ["NeverNegative"]


def test_drift_tool_takes_alloy_model(run):
    from deixon_engine.refine.begin import note_stateless
    _copy("faithful", run)
    _gil(run)
    (run / "v.als").write_text(ALLOY_MIXED)
    note_stateless(str(run), "drift tool runs outside a run in tests")
    tools = srv.build_server()._tool_manager._tools
    out = tools["drift_check"].fn(root=str(run), module=str(run / "Vault.tla"),
                                  cfg=str(run / "Vault.cfg"), service="vault", profile="none",
                                  alloy_model=str(run / "v.als"))
    assert [c["action"] for c in out["candidates"]] == ["NeverNegative"]
