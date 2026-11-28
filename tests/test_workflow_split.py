"""Lazy split models (S3d).

Fixtures: tests/fixtures/workflow_scenarios/oversell (violates), harmless-split (holds),
atomicity-drift-java / -node (holds on other languages).
"""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.mcp import server as srv
from deixon_engine.workflow.split import SplitRefused, check_split, split_skeleton

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"


@pytest.fixture()
def oversell(tmp_path):
    for f in ("requirements.md", "Stock.tla", "Stock.cfg", "shop.py"):
        shutil.copy(FIX / "oversell" / f, tmp_path / f)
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


def test_split_oversell_violates_confirmed_outline(oversell):
    out = split_skeleton(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", "Reserve")
    assert out["steps"] == ["ReserveRead", "ReserveWrite"]
    assert out["bounds"] == {"threads": ["t1", "t2"], "operations_per_thread": 1}
    r = check_split(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", out["module"])
    assert r["verdict"] == "violated" and r["violated"] == "NoOversell"
    assert r["confirmation"]["verdict"] == "confirmed"
    assert r["confirmation"]["kind"] == "race"
    assert r["skipped"] == [{"property": "StockBounded", "reason": "not checked: liveness"}]
    d = r["drift"]
    assert (d["kind"], d["action"], d["confirmed"], d["blocking"]) == \
        ("splittable", "Reserve", True, True)
    assert "NOT EXECUTED" in d["outline"] and "reserve" in d["outline"]
    assert "shop.py" in d["outline"] and r["confirmation_id"]


def test_split_harmless_holds_recorded(tmp_path):
    _copy("harmless-split", tmp_path)
    out = split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")
    r = check_split(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", out["module"])
    assert r["verdict"] == "holds" and r["harmless"] is True
    assert r["bounds"]["threads"] == ["t1", "t2"]
    recs = (tmp_path / ".deixon" / "workflow" / "splits.jsonl").read_text().splitlines()
    rec = json.loads(recs[-1])
    assert rec["verdict"] == "holds" and rec["action"] == "Withdraw"


def test_split_lint_refuses_edited_action(oversell):
    out = split_skeleton(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", "Reserve")
    text = Path(out["module"]).read_text()
    text = text.replace("Query == stock >= 0 /\\ UNCHANGED vars",
                        "Query == stock >= 1 /\\ UNCHANGED vars")
    Path(out["module"]).write_text(text)
    with pytest.raises(SplitRefused, match="Query changed outside the split action"):
        check_split(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", out["module"])


def test_split_typeok_break_refused(oversell):
    out = split_skeleton(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", "Reserve")
    text = Path(out["module"]).read_text()
    text = text.replace("stock' = tmp_stock[t] - tmp_n[t]", "stock' = tmp_stock[t] + 100")
    Path(out["module"]).write_text(text)
    with pytest.raises(SplitRefused, match="breaks TypeOK"):
        check_split(oversell, oversell / "Stock.tla", oversell / "Stock.cfg", out["module"])


def test_split_refuses_without_candidate(tmp_path):
    _copy("atomic-ok-py", tmp_path)
    with pytest.raises(SplitRefused, match="no splittable drift"):
        split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")


def test_split_refuses_disjunctive_action(tmp_path):
    _copy("faithful", tmp_path)
    tla = (tmp_path / "Vault.tla").read_text().replace(
        "Withdraw == bal > 0 /\\ bal' = bal - 1 /\\ UNCHANGED open",
        "Withdraw == (bal > 0 /\\ bal' = bal - 1) \\/ (bal = 0 /\\ UNCHANGED bal)")
    (tmp_path / "Vault.tla").write_text(tla)
    with pytest.raises(SplitRefused, match="disjunctive"):
        split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")


def test_split_refuses_multi_site_action(tmp_path):
    _copy("faithful", tmp_path)
    tla = (tmp_path / "Vault.tla").read_text().replace(
        "Next == Deposit \\/ Withdraw \\/ Query",
        "Next == Deposit \\/ Withdraw \\/ Query \\/ Withdraw")
    (tmp_path / "Vault.tla").write_text(tla)
    with pytest.raises(SplitRefused, match="2 times"):
        split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")


def test_split_holds_java(tmp_path):
    _copy("atomicity-drift-java", tmp_path)
    out = split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")
    r = check_split(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", out["module"])
    assert r["verdict"] == "holds" and r["harmless"] is True


def test_split_holds_node(tmp_path):
    _copy("atomicity-drift-node", tmp_path)
    out = split_skeleton(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", "Withdraw")
    r = check_split(tmp_path, tmp_path / "Vault.tla", tmp_path / "Vault.cfg", out["module"])
    assert r["verdict"] == "holds" and r["harmless"] is True


def test_split_tools_register(oversell):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(oversell), "split tools run outside a run in tests")
    tools = srv.build_server()._tool_manager._tools
    assert "split_skeleton" in tools and "check_split" in tools
    out = tools["split_skeleton"].fn(root=str(oversell), module=str(oversell / "Stock.tla"),
                                     cfg=str(oversell / "Stock.cfg"), action="Reserve")
    assert out["split"] == "StockReserveSplit"
