"""The S3a binding check.

Fixtures: tests/fixtures/workflow_scenarios/faithful (Python), not-implemented, atomicity-drift-java.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.mcp import server as srv
from deixon_engine.workflow.binding import BindingRefused, check_binding

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"


@pytest.fixture()
def faithful(tmp_path):
    for f in ("Vault.tla", "Vault.cfg", "vault.py"):
        shutil.copy(FIX / "faithful" / f, tmp_path / f)
    return tmp_path


def _line(run, rel, fragment):
    lines = (run / rel).read_text().splitlines()
    hits = [i for i, l in enumerate(lines, 1) if fragment in l]
    assert len(hits) == 1, f"{fragment} matches {hits}"
    return hits[0]


def test_binding_faithful_lists_bound_actions_and_unbound_code(faithful):
    out = check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg")
    assert out["bound"] == ["Deposit", "Query", "Withdraw"]
    assert out["unbound_actions"] == [] and out["untagged"] == []
    assert out["variables"] == {"bal": ["vault.Vault.bal"], "open": ["vault.Vault.open"]}
    by_action = {a["action"]: a for a in out["actions"]}
    assert by_action["Withdraw"]["req"] == ["R2"]
    assert by_action["Withdraw"]["at"] == [
        {"file": "vault.py", "line": _line(faithful, "vault.py", "self.bal -= 1"),
         "function": "vault.Vault.withdraw", "fragment": "self.bal -= 1",
         "within": "Vault.withdraw"}]
    assert out["coverage"]["Withdraw"]["functions"] == ["vault.Vault.withdraw"]
    assert out["unbound_code"] == [{"function": "vault.Vault.__init__", "file": "vault.py",
                                   "line": _line(faithful, "vault.py", "def __init__")}]

    # the invariant carries @req but is not a next-state action: never unbound
    assert "NoOverdraft" not in [a["action"] for a in out["actions"]]


def test_binding_unbound_action_reported_not_refused(tmp_path):
    for f in ("Vault.tla", "Vault.cfg", "vault.py"):
        shutil.copy(FIX / "not-implemented" / f, tmp_path / f)
    out = check_binding(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg")
    assert out["bound"] == ["Deposit", "Query"]
    assert out["unbound_actions"] == [{"action": "Withdraw", "req": ["R2"]}]
    assert [u["function"] for u in out["unbound_code"]] == ["vault.Vault.__init__",
                                                            "vault.Vault.withdraw"]


def test_binding_unresolvable_code_refused(faithful):
    text = (faithful / "Vault.tla").read_text().replace("vault.Vault.withdraw", "vault.Vault.nope")
    (faithful / "Vault.tla").write_text(text)
    with pytest.raises(BindingRefused, match="vault.Vault.nope"):
        check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg")


def test_binding_ambiguous_at_refused(faithful):
    text = (faithful / "Vault.tla").read_text().replace("self.bal -= 1", "self.bal")
    (faithful / "Vault.tla").write_text(text)
    with pytest.raises(BindingRefused, match="ambiguous"):
        check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg")


def test_binding_java(tmp_path):
    src = FIX / "atomicity-drift-java"
    shutil.copy(src / "Vault.tla", tmp_path / "Vault.tla")
    shutil.copy(src / "Vault.cfg", tmp_path / "Vault.cfg")
    dst = tmp_path / "src" / "main" / "java" / "vault"
    dst.mkdir(parents=True)
    shutil.copy(src / "src" / "main" / "java" / "vault" / "Vault.java", dst / "Vault.java")
    out = check_binding(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg")
    assert out["bound"] == ["Deposit", "Query", "Withdraw"]
    assert out["unbound_actions"] == []
    assert [u["function"] for u in out["unbound_code"]] == ["vault.Vault.audit"]
    ats = next(a for a in out["actions"] if a["action"] == "Withdraw")["at"]
    assert [a["line"] for a in ats] == sorted(a["line"] for a in ats) and len(ats) == 2
    assert {a["function"] for a in ats} == {"vault.Vault.withdraw"}


ALLOY_OK = "// @code vault.Vault.bal\nsig Balance {}\n"
ALLOY_BAD = "// @code vault.Nope\nsig Balance {}\n"
ALLOY_AT = "// @code vault.Vault.bal\n// @at vault.py: self.bal\nsig Balance {}\n"


def test_binding_alloy_model_tags_checked(faithful):
    (faithful / "vault.als").write_text(ALLOY_OK)
    out = check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg",
                        alloy_model=faithful / "vault.als")
    assert out["alloy"] == {"elements": [{"paragraph": "Balance", "kind": "sig",
                                          "code": ["vault.Vault.bal"]}],
                             "unbound_elements": []}


def test_binding_alloy_req_without_code_is_unbound(faithful):
    (faithful / "vault.als").write_text(
        "sig Vault { bal: one Int }\n"
        "// @req R3\nassert NeverNegative { all v: Vault | v.bal >= 0 }\n")
    out = check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg",
                        alloy_model=faithful / "vault.als")
    [u] = out["alloy"]["unbound_elements"]
    assert (u["paragraph"], u["kind"], u["req"]) == ("NeverNegative", "assert", ["R3"])


def test_binding_alloy_bad_code_and_at_refused(faithful):
    (faithful / "vault.als").write_text(ALLOY_BAD)
    with pytest.raises(BindingRefused, match="vault.Nope"):
        check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg",
                      alloy_model=faithful / "vault.als")
    (faithful / "vault.als").write_text(ALLOY_AT)
    with pytest.raises(BindingRefused, match="@at locates TLA"):
        check_binding(faithful, faithful / "Vault.tla", faithful / "Vault.cfg",
                      alloy_model=faithful / "vault.als")


def test_binding_tool_registers(faithful):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(faithful), "binding tool runs outside a run in tests")
    tools = srv.build_server()._tool_manager._tools
    assert "check_binding" in tools
    out = tools["check_binding"].fn(root=str(faithful), module=str(faithful / "Vault.tla"),
                                    cfg=str(faithful / "Vault.cfg"))
    assert out["bound"] == ["Deposit", "Query", "Withdraw"]
