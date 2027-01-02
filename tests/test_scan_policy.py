"""A first-look setting that reads less than the default counts only with the person's yes.

set_scan_policy (or a hand edit of policy.yaml) used to shrink the first look with no record of the person.
Now:
1. a weaker setting without the person's record is not in force: the default is used, and the report says so;
2. set_scan_policy asks the person for weaker settings: yes stores them backed; no leaves them out; a decline or no
   client stores them unbacked with the question open;
3. stronger settings need nothing;
4. a person's record backs only the value they saw.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import yaml

from deixon_engine.layout import state_path
from deixon_engine.survey.policy import Policy, backed, load_policy, weaker, write_first_look


def _ctx(answer="yes", action="accept"):
    async def elicit(text, schema):
        _ctx.shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    _ctx.shown = []
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()), can_send_request=True,
                                client_params=SimpleNamespace(client_info=SimpleNamespace(name="scripted",
                                                                                          version="0"))),
        request_id="scripted-1", elicit=elicit)


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _set(tools, root, ctx=None, **kw):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "scan-policy tests run outside a run")
    return asyncio.run(tools["set_scan_policy"].fn(str(root), ctx=ctx, **kw))


def _open(tools, root):
    return [q for q in tools["open_questions"].fn(str(root))["open"] if q.get("kind") == "scan-policy"]


def test_which_settings_are_weaker():
    d = Policy()
    assert weaker("screen_slices", 0) and weaker("screen_slices", 10) and weaker("screen_slices", 100)
    assert not weaker("screen_slices", d.screen_slices) and not weaker("screen_slices", "all")
    assert weaker("depth_slices", 2) and not weaker("depth_slices", 5)
    assert weaker("structural_depth_slices", 1) and not weaker("structural_depth_slices", 4)
    assert weaker("structural_screen_slices", 10) and not weaker("structural_screen_slices", "all")
    assert weaker("depth_threshold", 2.5) and not weaker("depth_threshold", 1.0)
    assert weaker("checker_seconds", 60) and not weaker("checker_seconds", 1200)
    assert weaker("depth_max", 2) and not weaker("depth_max", 10)
    assert not weaker("depth_fraction", 0.1) and not weaker("reserved_severity_slot", True)


def test_a_hand_edited_weaker_value_is_not_in_force_and_the_report_says_so(tmp_path):
    p = state_path(tmp_path, "policy.yaml")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("first_look:\n  depth_slices: 1\n  screen_slices: 0\n  checker_seconds: 1200\n")
    pol = load_policy(tmp_path)
    assert (pol.depth_slices, pol.screen_slices, pol.checker_seconds) == (3, 50, 1200)
    assert set(pol.unbacked) == {("depth_slices", 1), ("screen_slices", 0)}
    from deixon_engine.survey.report import _approvals_open
    lines = _approvals_open(tmp_path, [], pol)
    assert any("first_look.screen_slices = 0 is not in force" in ln and "default 50 is used" in ln for ln in lines)


def test_no_client_stores_it_unbacked_and_the_question_stays_open(tmp_path, tools, admitting_pool):
    out = _set(tools, tmp_path, screen_slices=0)
    assert out["status"] == "not in force" and out["not_in_force"] == [{"key": "screen_slices", "value": 0}]
    assert load_policy(tmp_path).screen_slices == 50
    [q] = _open(tools, tmp_path)
    assert q["tool"] == "set_scan_policy" and "screen_slices = 0" in q["question"]


def test_the_persons_yes_puts_it_in_force(tmp_path, tools, admitting_pool):
    out = _set(tools, tmp_path, _ctx("yes"), screen_slices=0)
    assert out["status"] == "stored with the person's yes" and load_policy(tmp_path).screen_slices == 0
    rec = yaml.safe_load(state_path(tmp_path, "policy.yaml").read_text())["first_look"]["decided_by"]["screen_slices"]
    assert backed(rec) and rec["value"] == 0 and rec["client"] == "scripted"
    assert _open(tools, tmp_path) == []


def test_the_persons_no_leaves_it_out(tmp_path, tools, admitting_pool):
    out = _set(tools, tmp_path, _ctx("no"), screen_slices=0, depth_fraction=0.15)
    assert out["status"] == "the person said no" and out["left_out"] == {"screen_slices": 0}
    pol = load_policy(tmp_path)
    assert pol.screen_slices == 50 and pol.depth_fraction == 0.15 and pol.unbacked == ()
    assert _open(tools, tmp_path) == []


def test_a_decline_stores_it_unbacked_and_open(tmp_path, tools, admitting_pool):
    out = _set(tools, tmp_path, _ctx("", "decline"), screen_slices=0)
    assert out["status"] == "not in force" and load_policy(tmp_path).screen_slices == 50
    assert len(_open(tools, tmp_path)) == 1


def test_a_stronger_setting_needs_nothing(tmp_path, tools, admitting_pool):
    out = _set(tools, tmp_path, screen_slices="all", depth_fraction=0.2, depth_max=10)
    assert out["status"] == "stored" and load_policy(tmp_path).screen_slices == "all"


def test_a_persons_yes_backs_only_the_value_they_saw(tmp_path):
    write_first_look(tmp_path, decided_by={"action": "accept", "request_id": "r1", "client": "p"}, screen_slices=10)
    assert load_policy(tmp_path).screen_slices == 10
    write_first_look(tmp_path, screen_slices=0)                             # the agent, later, with no record
    pol = load_policy(tmp_path)
    assert pol.screen_slices == 50 and pol.unbacked == (("screen_slices", 0),)
    p = state_path(tmp_path, "policy.yaml")
    data = yaml.safe_load(p.read_text())
    data["first_look"]["decided_by"] = {"screen_slices": {"action": "accept", "request_id": "r1", "value": 10}}
    p.write_text(yaml.safe_dump(data))                                      # a record for another value
    assert load_policy(tmp_path).screen_slices == 50


def test_a_malformed_record_map_is_refused(tmp_path):
    from deixon_engine.survey.policy import PolicyError
    p = state_path(tmp_path, "policy.yaml")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("first_look:\n  decided_by: [x]\n")
    with pytest.raises(PolicyError, match="decided_by must map"):
        load_policy(tmp_path)


def test_headless_runs_it_without_a_client(tmp_path):
    from deixon_engine.mcp.headless import call_tool
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "scan-policy tests run outside a run")
    out = call_tool("set_scan_policy", {"root": str(tmp_path), "screen_slices": 0})
    assert out["status"] == "not in force"


def test_a_yes_does_not_come_back_after_the_setting_changed(tmp_path):
    """The person backed 10; the agent moved it to the default, then back to 10 on its own: not the person's."""
    write_first_look(tmp_path, decided_by={"action": "accept", "request_id": "r1", "client": "p"}, screen_slices=10)
    write_first_look(tmp_path, screen_slices=50)
    write_first_look(tmp_path, screen_slices=10)
    pol = load_policy(tmp_path)
    assert pol.screen_slices == 50 and pol.unbacked == (("screen_slices", 10),)
