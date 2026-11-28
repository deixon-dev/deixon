"""The evidence policy: what deixon may do to gather evidence, chosen by a person."""
import pytest
from policy_helper import person_chose  # a weaker setting the person chose
import yaml

from deixon_engine.evidence import default_bug_level, reachable
from deixon_engine.survey.policy import Evidence, PolicyError, load_policy

DECIDED = {"action": "accept", "request_id": "7", "client": "test", "at": 0}


def _write(root, evidence):
    (root / ".deixon").mkdir(exist_ok=True)
    (root / ".deixon" / "policy.yaml").write_text(yaml.safe_dump({"evidence": evidence}))
    return load_policy(root)


def test_without_a_choice_the_policy_is_static_only(tmp_path):
    ev = load_policy(tmp_path).evidence
    assert ev == Evidence() and not ev.chosen and ev.allows("static") and not ev.allows("run_local")


def test_a_section_nobody_chose_does_not_allow_running_code(tmp_path):
    # e.g. written by an agent: no elicitation record, so it counts for nothing
    ev = _write(tmp_path, {"modes": ["run_local"], "bug_requires": "reproduced on the code"}).evidence
    assert not ev.chosen and not ev.allows("run_local") and ev.bug_requires == "statically confirmed"


def test_a_persons_choice_is_read_with_its_defaults(tmp_path):
    ev = _write(tmp_path, {"modes": ["run_local"], "decided_by": DECIDED}).evidence
    assert ev.chosen and ev.allows("run_local") and not ev.allows("run_test_env")
    assert ev.modes == ("static", "run_local") and ev.bug_requires == "reproduced on the code"


@pytest.mark.parametrize("evidence, message", [
    ({"modes": ["run_test_env"], "decided_by": DECIDED}, "needs test_environment"),
    ({"modes": ["run_test_env"], "test_environment": "prod-eu", "decided_by": DECIDED}, "production"),
    ({"modes": ["static"], "test_environment": "staging", "decided_by": DECIDED}, "run_test_env is not among"),
    ({"modes": ["observations"], "decided_by": DECIDED}, "needs the log or trace paths"),
    ({"modes": ["static"], "bug_requires": "reproduced on the code", "decided_by": DECIDED}, "cannot be reached"),
    ({"modes": ["static"], "bug_requires": "model-level", "decided_by": DECIDED}, "never a bug"),
    ({"modes": ["fuzz"], "decided_by": DECIDED}, "modes must be"),
    ({"modes": ["static"], "decided_by": {"client": "x"}}, "elicitation record"),
    ({"modes": ["static"], "extra": 1}, "unknown key"),
])
def test_refusals(tmp_path, evidence, message):
    with pytest.raises(PolicyError, match=message):
        _write(tmp_path, evidence)


def test_a_preproduction_environment_is_not_mistaken_for_production(tmp_path):
    ev = _write(tmp_path, {"modes": ["run_test_env"], "test_environment": "preprod", "decided_by": DECIDED}).evidence
    assert ev.test_environment == "preprod" and ev.bug_requires == "reproduced against real services"


def test_levels_reachable_per_mode():
    assert reachable(["static"]) == ("model-level", "statically confirmed")
    assert reachable(["observations"])[-1] == "observed in the system"
    assert default_bug_level(["static", "run_local", "run_test_env"]) == "reproduced on the code"


def test_parse_evidence_refuses_directly():
    from deixon_engine.survey.policy import parse_evidence
    with pytest.raises(PolicyError, match="expected a mapping"):
        parse_evidence(["static"])
    # reading observations makes "observed in the system" reachable, but a bug still needs only
    # static confirmation unless the person asks for more
    ev = parse_evidence({"modes": ["observations"], "observations": ["logs/a.jsonl"], "decided_by": DECIDED})
    assert ev.bug_requires == "statically confirmed" and not ev.allows("run_local")


def test_running_code_is_refused_fresh_and_allowed_only_on_replay(tmp_path, monkeypatch):
    # static-only: fresh invocations refuse whatever the policy records;
    # the recorded-call replay sets DEIXON_REPLAY and keeps the old policy check.
    from deixon_engine.survey.policy import RunNotAllowed, require_running_allowed
    monkeypatch.delenv("DEIXON_REPLAY", raising=False)
    with pytest.raises(RunNotAllowed, match="static-only"):
        require_running_allowed(tmp_path)
    _write(tmp_path, {"modes": ["run_local"], "decided_by": DECIDED})
    with pytest.raises(RunNotAllowed, match="refuse fresh invocations"):
        require_running_allowed(tmp_path)
    monkeypatch.setenv("DEIXON_REPLAY", "1")
    assert require_running_allowed(tmp_path).allows("run_local")
    _write(tmp_path, {"modes": ["observations"], "observations": ["a.log"], "decided_by": DECIDED})
    with pytest.raises(RunNotAllowed, match="the person chose"):
        require_running_allowed(tmp_path)


def test_a_choice_is_stored_only_with_its_elicitation_record(tmp_path):
    from deixon_engine.survey.policy import write_evidence
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("first_look:\n  depth_slices: 2\n")
    person_chose(tmp_path)
    with pytest.raises(PolicyError, match="elicitation record"):
        write_evidence(tmp_path, {"modes": ["run_local"]})
    write_evidence(tmp_path, {"modes": ["run_local"], "decided_by": DECIDED})
    pol = load_policy(tmp_path)
    assert pol.depth_slices == 2 and pol.evidence.allows("run_local")       # other sections kept
    assert pol.screen_slices == 50                                          # the default screen
    (tmp_path / ".deixon" / "policy.yaml").write_text("first_look:\n  screen_slices: 10\n")
    person_chose(tmp_path)
    assert load_policy(tmp_path).screen_slices == 10


# ---------------------------------------------------------------- through the server

import asyncio
import json
import shutil
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.mcp.server import build_server
from deixon_engine.repro import FindingLog, FindingRefused, Reproduction

FIX = Path(__file__).resolve().parent / "fixtures"


def _call(server, tool, args, *, elicit=None):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if isinstance(args.get("root"), str) and _P(args["root"]).is_dir():
        note_stateless(args["root"], "evidence tests run outside a run")

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _answer(content, action="accept"):
    async def elicit(ctx, params):
        return mt.ElicitResult(action=action, content=content)
    return elicit


def _typed(*answers):
    """Each of the policy's five text forms answered in turn (run locally? run in a test env? which env?
    which logs? what a bug needs)."""
    queue = list(answers)

    async def elicit(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})
    return elicit


def test_the_person_chooses_the_evidence_policy_by_elicitation(tmp_path):
    (tmp_path / "logs").mkdir()                                    # observation paths must exist
    (tmp_path / "logs" / "a.jsonl").write_text("")
    (tmp_path / "logs" / "b.jsonl").write_text("")
    server = build_server(prerequisite_problems=[])
    no_client = _call(server, "choose_evidence_policy", {"root": str(tmp_path)})
    assert no_client["status"] == "unchosen" and "elicitation" in no_client["reason"]
    declined = _call(server, "choose_evidence_policy", {"root": str(tmp_path)}, elicit=_answer(None, "decline"))
    assert declined["status"] == "unchosen" and not load_policy(tmp_path).evidence.chosen
    prod = _call(server, "choose_evidence_policy", {"root": str(tmp_path)},
                 elicit=_typed("no", "yes", "prod", "none", "none"))
    assert prod["status"] == "unchosen" and "production" in prod["reason"]
    out = _call(server, "choose_evidence_policy", {"root": str(tmp_path)},
                elicit=_typed("yes", "no", "logs/a.jsonl, logs/b.jsonl", "none"))
    assert out["status"] == "chosen"
    ev = load_policy(tmp_path).evidence
    assert ev.chosen and ev.modes == ("static", "run_local", "observations")
    assert ev.observations == ("logs/a.jsonl", "logs/b.jsonl") and ev.bug_requires == "reproduced on the code"
    assert ev.decided_by["action"] == "accept" and ev.decided_by["request_id"]


def test_the_shell_cannot_choose_for_the_person():
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "deixon_engine.mcp.cli", "choose_evidence_policy", "{}"],
                       capture_output=True, text=True, env={**__import__("os").environ,
                                                           "PYTHONPATH": str(FIX.parent.parent / "src")})
    assert r.returncode == 2 and "elicitation" in json.loads(r.stdout)["refused"]


def test_the_reproduce_tools_refuse_to_run_code_without_a_choice(tmp_path):
    from test_defects_compose_repro import _tool
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "counterapp"
    shutil.copytree(FIX / "defects_compose" / "counterapp", root)
    note_stateless(str(root), "evidence tests run outside a run")
    (root / ".deixon" / "policy.yaml").unlink()
    d = root / ".deixon" / "compositions"
    out = _tool("reproduce_composition_counterexample")(root=str(root), spec=str(d / "Counting.tla"),
                                                         cfg=str(d / "Counting.cfg"),
                                                         harness=str(d / "harness_counting.py"))
    assert out["refused"] == "RunNotAllowed" and "static-only" in out["reason"]
    assert not (root / ".deixon" / "reproductions.jsonl").exists()        # nothing ran


def test_a_finding_states_its_evidence_and_meets_the_policys_bar(tmp_path):
    log = FindingLog(tmp_path)
    log.record_reproduction(Reproduction("r1", "S", "P", [], 1, 5, ["x"] * 5, None, True))
    common = dict(title="t", subject="S", property="P", catalogue="data-consistency")
    assert log.report(status="bug", reproduction_id="r1", **common)["evidence"] == "reproduced on the code"
    assert log.report(status="model-level finding", **common)["evidence"] == "model-level"
    _write(tmp_path, {"modes": ["run_test_env"], "test_environment": "staging", "decided_by": DECIDED})
    with pytest.raises(FindingRefused, match="reproduced against real services"):
        log.report(status="bug", reproduction_id="r1", **common)


def test_the_first_look_shows_the_policy_and_never_asks_for_the_retired_choice(tmp_path):
    # static-only has no evidence choice to ask for, so the first look no longer asks for one
    from deixon_engine.survey.policy import Policy
    from deixon_engine.survey.report import first_look
    shop = tmp_path / "shop"
    shutil.copytree(FIX / "shop", shop)
    r = first_look(shop, "shop", policy=Policy(depth_slices=0))
    assert r["evidence_policy"]["chosen"] is False
    assert not any("choose_evidence_policy" in a for a in r["approvals_open"])
    _write(shop, {"modes": ["run_local"], "decided_by": DECIDED})
    r = first_look(shop, "shop", policy=load_policy(shop))
    assert r["evidence_policy"]["chosen"] is True and not any("choose_evidence_policy" in a for a in r["approvals_open"])


def test_modes_built_in_code_without_a_choice_still_allow_nothing_but_static():
    ev = Evidence(modes=("static", "run_local"))
    assert not ev.chosen and not ev.allows("run_local") and ev.allows("static")
