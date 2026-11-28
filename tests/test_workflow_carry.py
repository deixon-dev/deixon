"""Carry-over of @req properties, waivers, the S5 approve gate and archive.

Fixtures: tests/fixtures/workflow_scenarios/carry-ok (carried), vacuous-carry (unrefuted).
"""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.guard import jit
from deixon_engine.mcp import server as srv
from deixon_engine.workflow.active import load_active, record_active
from deixon_engine.workflow.archive import ArchiveRefused, archive_specs_r
from deixon_engine.workflow.carry import CarryRefused, carry_properties
from deixon_engine.workflow.waivers import WaiverRefused, record_waiver

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios"


@pytest.fixture()
def run(tmp_path):
    return tmp_path


def _ctx(answer="yes", action="accept"):
    async def elicit(text, schema):
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                can_send_request=True,
                                client_params=SimpleNamespace(
                                    client_info=SimpleNamespace(name="scripted", version="0"))),
        request_id="scripted-1", elicit=elicit)


def _tree(name, run):
    src = FIX / name
    for sub in ("specs-r", "specs-i"):
        for f in (src / sub).iterdir():
            dst = run / sub
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, dst / f.name)
    return run


def _git_repo(run):
    """A package layout golden review/approve accept: code + specs-I under pkg/."""
    pkg = run / "pkg"
    (pkg / ".deixon").mkdir(parents=True)
    shutil.copy(FIX / "faithful" / "vault.py", pkg / "vault.py")
    for f in (run / "specs-i").iterdir():
        shutil.copy(f, pkg / ".deixon" / f.name)

    def git(*args):
        subprocess.run(["git", "-C", str(run), *args], check=True,
                       capture_output=True, text=True)
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    return run


def _activate(run, where=None):
    where = where or run
    return record_active(where, module=str(run / "specs-r" / "Vault.tla"),
                         cfg=str(run / "specs-r" / "Vault.cfg"),
                         requirements=str(run / "specs-r" / "requirements.md"))


def test_carry_ok_lists_carried(run):
    _tree("carry-ok", run)
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == [] and out["invalid"] == []
    (p,) = out["properties"]
    assert (p["property"], p["status"]) == ("NoOverdraft", "carried")
    assert p["req"] == ["R1", "R2", "R3", "R4"]
    (c,) = p["carriers"]
    assert c["holds"] is True and c["falsifiable"] is True


def test_carry_vacuous_counts_not_carried(run):
    _tree("vacuous-carry", run)
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == ["NoOverdraft"]
    (p,) = out["properties"]
    assert p["status"] == "unrefuted"


def test_carry_missing_reported(run):
    _tree("carry-ok", run)
    text = (run / "specs-i" / "VaultI.tla").read_text()
    text = text.replace("NoOverdraft_I == bal >= 0", "NoOverdraft_I == bal >= 0")
    text = text.replace("* @carried-from NoOverdraft\n", "")
    (run / "specs-i" / "VaultI.tla").write_text(text)
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == ["NoOverdraft"]
    assert out["properties"][0]["status"] == "missing"


def test_carry_invalid_dangling_and_unkept_req(run):
    _tree("carry-ok", run)
    text = (run / "specs-i" / "VaultI.tla").read_text()
    text = text.replace("@carried-from NoOverdraft", "@carried-from Nope")
    (run / "specs-i" / "VaultI.tla").write_text(text)
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == ["NoOverdraft"]
    assert any("Nope" in i["reason"] for i in out["invalid"])


def test_carry_invalid_temporal_carrier(run):
    _tree("carry-ok", run)
    text = (run / "specs-i" / "VaultI.tla").read_text()
    text = text.replace("NoOverdraft_I == bal >= 0", "NoOverdraft_I == <>(bal >= 0)")
    (run / "specs-i" / "VaultI.tla").write_text(text)
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == ["NoOverdraft"]
    assert any("never judged" in i["reason"] for i in out["invalid"])


def test_carrier_temporal_scanner(run):
    from deixon_engine.workflow.carry import _carrier_temporal
    mod = run / "M.tla"
    mod.write_text("---- MODULE M ----\nEXTENDS Naturals\nVARIABLE x\n"
                   "A == x > 0\nB == []<>(x > 0)\nC == x' = x + 1\n"
                   "D == x = \"user's\"\n====\n")
    assert _carrier_temporal(str(mod), "A") is None
    assert _carrier_temporal(str(mod), "B") == "[]"
    assert _carrier_temporal(str(mod), "C") == "prime"
    assert _carrier_temporal(str(mod), "D") is None
    assert _carrier_temporal(str(mod), "Missing") is None


def test_approve_gate_passes_and_archive_moves(run):
    _tree("carry-ok", run)
    _git_repo(run)
    record_active(run / "pkg", module=str(run / "specs-r" / "Vault.tla"),
                  cfg=str(run / "specs-r" / "Vault.cfg"),
                  requirements=str(run / "specs-r" / "requirements.md"))
    store = run / "store" / "golden.json"
    store.parent.mkdir(parents=True)
    jit.review(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], "accept", [], accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], [])
    approved = json.loads((run / "pkg" / ".deixon" / "workflow" / "approved.json").read_text())
    assert approved["carried"] == ["NoOverdraft"]
    out = archive_specs_r(run / "pkg", "E1")
    assert [m["to"] for m in out["moved"]] and load_active(run / "pkg") is None
    assert (run / "specs-r" / "requirements.md").is_file()  # intent stays
    assert not (run / "specs-r" / "Vault.tla").exists()
    from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done
    with pytest.raises(WorkflowRefused, match="no active specs-R"):
        workflow_done(run / "pkg")


def test_approve_refused_while_missing(run):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(run), "carry tests run outside a run")
    _tree("vacuous-carry", run)
    _git_repo(run)
    record_active(run / "pkg", module=str(run / "specs-r" / "Vault.tla"),
                  cfg=str(run / "specs-r" / "Vault.cfg"),
                  requirements=str(run / "specs-r" / "requirements.md"))
    store = run / "store" / "golden.json"
    store.parent.mkdir(parents=True)
    jit.review(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], "accept", [], accept_decided_by={"action": "accept", "request_id": "t"})
    with pytest.raises(ValueError, match="uncarried"):
        jit.approve(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], [])
    tools = srv.build_server()._tool_manager._tools
    out = asyncio.run(tools["golden_approve"].fn(repo=str(run), pkg="pkg", store=str(store),
                                                 properties=["VaultI.tla:VaultI.cfg"]))
    assert out["refused"] == "ApproveRefused" and "uncarried" in out["reason"]


def test_waiver_record_and_effect(run):
    _tree("vacuous-carry", run)
    _activate(run)
    with pytest.raises(WaiverRefused, match="person's yes"):
        record_waiver(run, "NoOverdraft", "out of scope", {"action": "agent-says-so"})
    with pytest.raises(WaiverRefused, match="unknown @req property"):
        record_waiver(run, "Nope", "why", {"action": "accept"})
    rec = record_waiver(run, "NoOverdraft", "counted elsewhere", {"action": "accept"})
    assert rec["property"] == "NoOverdraft"
    out = carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                           run / "specs-i")
    assert out["missing"] == [] and out["properties"][0]["status"] == "waived"


def test_waive_tool_elicitation_only(run):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(run), "carry tests run outside a run")
    _tree("vacuous-carry", run)
    _activate(run)
    tools = srv.build_server()._tool_manager._tools
    out = asyncio.run(tools["waive_property"].fn(root=str(run), property="NoOverdraft",
                                                 reason="counted elsewhere", ctx=None))
    assert out["refused"] == "WaiverNeedsThePerson" and out["recorded_as_open"] is True
    out = asyncio.run(tools["waive_property"].fn(root=str(run), property="NoOverdraft",
                                                 reason="counted elsewhere", ctx=_ctx("yes")))
    assert out["status"] == "waived" and out["waiver"]["property"] == "NoOverdraft"


def test_archive_validations(run):
    _tree("carry-ok", run)
    _activate(run)
    with pytest.raises(ArchiveRefused, match="unknown entry"):
        archive_specs_r(run, "E9")
    with pytest.raises(ArchiveRefused, match="no golden approval"):
        archive_specs_r(run, "E1")


def test_archive_refuses_after_edit(run):
    _tree("carry-ok", run)
    _git_repo(run)
    record_active(run / "pkg", module=str(run / "specs-r" / "Vault.tla"),
                  cfg=str(run / "specs-r" / "Vault.cfg"),
                  requirements=str(run / "specs-r" / "requirements.md"))
    store = run / "store" / "golden.json"
    store.parent.mkdir(parents=True)
    jit.review(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], "accept", [], accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(run), "HEAD", "pkg", store, [("VaultI.tla", "VaultI.cfg")], [])
    with (run / "specs-r" / "Vault.tla").open("a") as f:
        f.write("\n\\* a late comment\n")
    with pytest.raises(ArchiveRefused, match="changed since the approval"):
        archive_specs_r(run / "pkg", "E1")


def test_alloy_carry_inline(run):
    rals = """sig Cell { v: Int }
fact NonNeg { all c: Cell | c.v >= 0 }
-- @req R1
assert Bounded { all c: Cell | c.v >= 0 }
check Bounded for 3
"""
    ials = """sig Cell { v: Int }
fact NonNeg { all c: Cell | c.v >= 0 }
-- the bound, carried from specs-R.
-- @req R1
-- @carried-from Bounded
assert Bounded_I { all c: Cell | c.v >= 0 }
check Bounded_I for 3
"""
    (run / "r.als").write_text(rals)
    (run / "i").mkdir()
    (run / "i" / "i.als").write_text(ials)
    (run / "empty.tla").write_text("---- MODULE Empty ----\nEXTENDS Integers\n====\n")
    (run / "empty.cfg").write_text("SPECIFICATION Spec\n")
    out = carry_properties(run, run / "empty.tla", run / "empty.cfg", run / "i",
                           alloy_model=run / "r.als")
    assert out["missing"] == []
    (p,) = [p for p in out["properties"] if p["property"] == "Bounded"]
    assert p["status"] == "carried"


def test_carry_bad_inputs_refused(run):
    from deixon_engine.workflow.carry import CarryRefused
    _tree("carry-ok", run)
    with pytest.raises(CarryRefused, match="specs-R module is not a file"):
        carry_properties(run, run / "nope.tla", run / "specs-r" / "Vault.cfg", run / "specs-i")
    with pytest.raises(CarryRefused, match="specs-I root is not a directory"):
        carry_properties(run, run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                         run / "nope")


def test_carry_ambiguous_obligation_refused(run):
    from deixon_engine.workflow.carry import CarryRefused, specs_r_obligations
    _tree("carry-ok", run)
    (run / "r.als").write_text("sig Cell { v: Int }\n-- @req R9\nassert NoOverdraft { all c: Cell | c.v >= 0 }\n"
                               "check NoOverdraft for 3\n")
    with pytest.raises(CarryRefused, match="ambiguous obligation 'NoOverdraft'"):
        specs_r_obligations(run / "specs-r" / "Vault.tla", run / "specs-r" / "Vault.cfg",
                            run / "r.als")


def test_waivable_refusals(run):
    from deixon_engine.workflow.waivers import WaiverRefused, waivable
    _tree("carry-ok", run)
    with pytest.raises(WaiverRefused, match="no active specs-R"):
        waivable(run, "NoOverdraft")
    record_active(run, module=str(run / "specs-r" / "Vault.tla"),
                  cfg=str(run / "specs-r" / "Vault.cfg"),
                  requirements=str(run / "specs-r" / "requirements.md"))
    with pytest.raises(WaiverRefused, match="unknown @req property"):
        waivable(run, "Nope")
    assert waivable(run, "NoOverdraft")["name"] == "NoOverdraft"


def test_alloy_waiver_counts_while_its_text_stands(run):
    (run / "r.als").write_text("sig Cell { v: Int }\n-- @req R1\nassert Bounded { all c: Cell | c.v >= 0 }\n"
                               "check Bounded for 3\n")
    (run / "empty.tla").write_text("---- MODULE Empty ----\nEXTENDS Integers\n====\n")
    (run / "empty.cfg").write_text("SPECIFICATION Spec\n")
    (run / "i").mkdir()
    from deixon_engine.workflow.carry import carry_status
    record_active(run, module=str(run / "empty.tla"), cfg=str(run / "empty.cfg"),
                  requirements=str(run / "empty.tla"), alloy=str(run / "r.als"))
    record_waiver(run, "Bounded", "out of scope for this copy", {"action": "accept"})
    out = carry_status(run, run / "empty.tla", run / "empty.cfg", run / "i", run / "r.als")
    (p,) = [p for p in out["properties"] if p["property"] == "Bounded"]
    assert p["status"] == "waived", out


def test_tools_register(run):
    tools = srv.build_server()._tool_manager._tools
    assert "carry_properties" in tools and "waive_property" in tools
    assert "archive_specs_r" in tools
