"""F3 golden integrity: approve-to-clear needs the person's yes (F3a), the behind horizon (F3b),
and the consumed golden digest (F3c).

Rule 2 negative tests plus the S3 stickiness rows, one file. Mechanism:
1. jit.approve refuses an approval over a property that newly fails versus the store
   (ClearedItemsRefused, bound to the clearing flips' fingerprint); golden_approve asks the person,
   quoting each cleared claim: yes writes and logs it in the store's ``cleared`` (carried into
   ``<store>.history/``); no, a decline or no client writes nothing and the question stays open.
   Any other flip clears no guard item, so it asks nothing.
2. A behind store past the policy's ``golden.max_behind_commits`` / ``golden.max_behind_days``
   horizon claims nothing (``claim`` ``"none"``, ``can_refuse`` false, the note names the horizon).
3. record_review stores the golden digest beside the review id, and check_review_report's hermetic
   re-run refuses when the re-run's digest differs (the store swapped under the review).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.guard import jit
from deixon_engine.review import golden as golden_mod

from test_approve_keeps_properties import _two_accepted
from test_change_review import FIX, IFACE, INV, _fix_the_lost_update
from test_golden_jit import _commit
from test_golden_jit_alloy import ALS_HOLDS, ALS_VIOLATED
from test_review_report import CLAIM, _entry, _touched_list

needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="Alloy needs Java")
PERSON = {"action": "accept", "request_id": "test-person", "client": "test"}


# -- F3a: approve-to-clear needs elicitation -----------------------------------------------------

def _props(verdicts):
    return [{"spec": "Pool.als", "cfg": "NoBoth", "lang": "alloy",
             "verdict_at_approve": v, "claim": "pools never mix"} for v in verdicts]


def test_approve_diff_names_flips_in_store_order():
    old = [{"spec": "A.als", "cfg": "C", "lang": "alloy", "verdict_at_approve": "holds", "claim": "old A"},
           {"spec": "B.als", "cfg": "C", "lang": "alloy", "verdict_at_approve": "confirmed", "claim": "old B"},
           {"spec": "C.als", "cfg": "C", "lang": "alloy", "verdict_at_approve": "holds", "claim": "old C"}]
    new = [dict(p, verdict_at_approve=v, claim=f"new {p['spec']}")
           for p, v in zip(old, ["confirmed", "holds", "holds"])]
    assert jit.approve_diff(old, new) == [
        {"spec": "A.als", "cfg": "C", "lang": "alloy", "was": "holds", "now": "confirmed", "claim": "new A.als"},
        {"spec": "B.als", "cfg": "C", "lang": "alloy", "was": "confirmed", "now": "holds", "claim": "new B.als"}]
    assert jit.approve_diff(old, old) == []
    assert jit.approve_diff([], new) == []          # a first approval flips nothing
    assert jit.approve_diff(None, None) == []


def _flipped(tmp_path):
    """Two accepted Alloy properties approved holding, then one violated and committed."""
    repo, store = _two_accepted(tmp_path)
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    assert [p["verdict_at_approve"] for p in first["properties"]] == ["holds", "holds"]
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_VIOLATED))
    _commit(repo, "structural change")
    return repo, store


@needs_java
def test_approve_refuses_a_newly_failing_property_without_the_person(tmp_path):
    repo, store = _flipped(tmp_path)
    before = store.read_text()
    with pytest.raises(jit.ClearedItemsRefused, match="newly fails"):
        jit.approve(str(repo), "HEAD", "pkg", store)
    with pytest.raises(jit.ClearedItemsRefused, match="newly fails"):
        jit.approve(str(repo), "HEAD", "pkg", store,
                    cleared_decided_by={"action": "decline", "request_id": "r"})
    with pytest.raises(jit.ClearedItemsRefused, match="newly fails"):
        jit.approve(str(repo), "HEAD", "pkg", store,
                    cleared_decided_by={**PERSON, "cleared_fp": "a yes for other verdicts"})
    assert store.read_text() == before


@needs_java
def test_a_fixed_known_defect_reapproves_without_elicitation(tmp_path):
    repo, store = _two_accepted(tmp_path)
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_VIOLATED))
    _commit(repo, "structural change")
    with pytest.raises(jit.ClearedItemsRefused) as exc:
        jit.approve(str(repo), "HEAD", "pkg", store)
    jit.approve(str(repo), "HEAD", "pkg", store,
                cleared_decided_by={**PERSON, "cleared_fp": exc.value.fp})
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_HOLDS))
    _commit(repo, "fix")
    again = jit.approve(str(repo), "HEAD", "pkg", store)   # confirmed -> holds clears no guard item
    assert [p["verdict_at_approve"] for p in again["properties"]] == ["holds", "holds"]


@needs_java
def test_the_persons_yes_over_flips_writes_and_logs_cleared(tmp_path):
    repo, store = _flipped(tmp_path)
    with pytest.raises(jit.ClearedItemsRefused) as exc:
        jit.approve(str(repo), "HEAD", "pkg", store)
    assert [(f["spec"], f["was"], f["now"]) for f in exc.value.flips] == [
        ("Pool.als", "holds", "confirmed")]
    assert "No resource is both idle and checked out at once." in str(exc.value)
    data = jit.approve(str(repo), "HEAD", "pkg", store,
                       cleared_decided_by={**PERSON, "cleared_fp": exc.value.fp})
    assert [p["verdict_at_approve"] for p in data["properties"]] == ["confirmed", "holds"]
    assert [(c["spec"], c["was"], c["now"]) for c in data["cleared"]] == [
        ("Pool.als", "holds", "confirmed")]
    assert data["cleared"][0]["decided_by"]["request_id"] == "test-person"
    # S3a: the history entry counts the flipped verdicts
    hdir = store.parent / (store.name + ".history")
    n = int((hdir / "LATEST").read_text().strip())
    entry = json.loads((hdir / f"{n}.json").read_text())
    assert len(entry["cleared"]) == 1
    assert entry["cleared"][0]["claim"] == data["cleared"][0]["claim"]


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


def _approve_call(tools, repo, store, ctx):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "golden-cleared tests run outside a run")
    return asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=str(store), ctx=ctx))


@needs_java
def test_golden_approve_asks_quoting_each_cleared_claim(tmp_path, tools):
    repo, store = _flipped(tmp_path)
    ctx = _ctx("yes")
    out = _approve_call(tools, repo, store, ctx)
    assert "refused" not in out, out
    assert len(_ctx.shown) == 1
    question = _ctx.shown[0]
    assert "Pool.als:NoBoth" in question and "holds -> confirmed" in question
    assert "No resource is both idle and checked out at once." in question
    assert [(c["spec"], c["was"], c["now"]) for c in json.loads(store.read_text())["cleared"]] == [
        ("Pool.als", "holds", "confirmed")]


@needs_java
def test_golden_approve_without_the_person_leaves_flips_open(tmp_path, tools):
    from deixon_engine.refine.begin import note_stateless
    repo, store = _flipped(tmp_path)
    before = store.read_text()
    out = _approve_call(tools, repo, store, None)
    assert out["refused"] == "ClearedNeedsThePerson" and out["recorded_as_open"] is True
    assert out["flips"][0]["spec"] == "Pool.als" and out["cleared_fp"]
    note_stateless(str(repo), "golden-cleared tests run outside a run")
    kinds = [q.get("kind") for q in tools["open_questions"].fn(str(repo))["open"]]
    assert "golden-cleared" in kinds
    out = _approve_call(tools, repo, store, _ctx("no"))
    assert out["refused"] == "ClearedNeedsThePerson" and out["reason"] == "the person said no"
    assert store.read_text() == before


def test_cleared_question_closes_when_the_store_logs_the_yes(tmp_path):
    from deixon_engine.elicitations import is_answered
    store = tmp_path / "store.json"
    store.write_text(json.dumps({"cleared": []}))
    about = {"store": str(store),
             "flips": [{"spec": "Pool.als", "cfg": "NoBoth", "lang": "alloy"}]}
    assert not is_answered(tmp_path, "golden-cleared", about)
    store.write_text(json.dumps({"cleared": [{"spec": "Pool.als", "cfg": "NoBoth", "lang": "alloy"}]}))
    assert is_answered(tmp_path, "golden-cleared", about)


# -- F3b: the behind horizon --------------------------------------------------------------------

def _git(repo: Path, *args: str, env=None) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


def _dated_commit(repo: Path, msg: str, when: int | None = None) -> None:
    env = None
    if when is not None:
        env = {**os.environ, "GIT_AUTHOR_DATE": f"{when} +0000", "GIT_COMMITTER_DATE": f"{when} +0000"}
    _git(repo, "commit", "-qam", msg, env=env)


@pytest.fixture
def behind(tmp_path):
    """A git repository three commits deep, and a store approved at the first: behind by two, with the
    property's inputs matching the head's own, so the review reuses the approval verdict and runs no solver."""
    repo = tmp_path / "repo"
    (repo / "pkg" / ".deixon").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_HOLDS))
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _dated_commit(repo, "the pool")
    base_sha = _git(repo, "rev-parse", "HEAD")
    (repo / "pkg" / "c.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _dated_commit(repo, "second")
    (repo / "pkg" / "d.py").write_text("y = 2\n")
    _git(repo, "add", "-A")
    _dated_commit(repo, "third")
    head_sha = _git(repo, "rev-parse", "HEAD")
    base = tmp_path / "base"
    head = tmp_path / "head"
    shutil.copytree(repo, base, ignore=shutil.ignore_patterns(".git"))
    shutil.copytree(repo, head, ignore=shutil.ignore_patterns(".git"))
    blobs = golden_mod.blobs_of(head)
    store = tmp_path / "store.json"
    store.write_text(json.dumps({"version": 1, "ref": base_sha, "pkg": "pkg", "slices": {},
                                 "properties": [{"id": "Pool.als", "spec": "Pool.als", "cfg": "NoBoth",
                                                 "lang": "alloy", "verdict_at_approve": "holds",
                                                 "claim": "pools never mix",
                                                 "inputs": jit.property_inputs(blobs, "pkg", "alloy")}]},
                                indent=1))
    return {"repo": repo, "base": base, "head": head, "store": store, "head_sha": head_sha}


def _assess(bank, **policy):
    if policy:
        lines = ["golden:"] + [f"  {k}: {v}" for k, v in policy.items()]
        (bank["head"] / ".deixon").mkdir(exist_ok=True)
        (bank["head"] / ".deixon" / "policy.yaml").write_text("\n".join(lines) + "\n")
    return golden_mod.assess(bank["base"], bank["head"], str(bank["store"]), source="argument", pkg="pkg",
                             git_root=bank["repo"], head_sha=bank["head_sha"])


def test_behind_store_with_no_horizon_keeps_its_claim(behind):
    block = _assess(behind)
    assert block["state"] == "behind" and block["behind"] == 2, block["note"]
    assert block["claim"] != "none" and block["can_refuse"] is True
    assert block["properties_reused"] == 1 and block["properties_checked"] == 0


def test_behind_store_at_horizon_plus_one_claims_nothing(behind):
    block = _assess(behind, max_behind_commits=1)
    assert block["state"] == "behind" and block["behind"] == 2
    assert block["claim"] == "none" and block["can_refuse"] is False
    assert "golden.max_behind_commits=1" in block["note"] and "re-approve at the landed tip" in block["note"]


def test_behind_store_at_the_horizon_keeps_its_claim(behind):
    block = _assess(behind, max_behind_commits=2)
    assert block["claim"] != "none" and block["can_refuse"] is True


def test_days_horizon_claims_nothing_past_it(tmp_path):
    now = int(time.time())
    repo = tmp_path / "repo"
    (repo / "pkg" / ".deixon").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_HOLDS))
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _dated_commit(repo, "the pool", when=now - 10 * 86400)
    base_sha = _git(repo, "rev-parse", "HEAD")
    (repo / "pkg" / "c.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _dated_commit(repo, "second")
    head_sha = _git(repo, "rev-parse", "HEAD")
    base = tmp_path / "base"
    head = tmp_path / "head"
    shutil.copytree(repo, base, ignore=shutil.ignore_patterns(".git"))
    shutil.copytree(repo, head, ignore=shutil.ignore_patterns(".git"))
    blobs = golden_mod.blobs_of(head)
    store = tmp_path / "store.json"
    store.write_text(json.dumps({"version": 1, "ref": base_sha, "pkg": "pkg", "slices": {},
                                 "properties": [{"id": "Pool.als", "spec": "Pool.als", "cfg": "NoBoth",
                                                 "lang": "alloy", "verdict_at_approve": "holds",
                                                 "claim": "pools never mix",
                                                 "inputs": jit.property_inputs(blobs, "pkg", "alloy")}]},
                                indent=1))
    (head / ".deixon").mkdir(exist_ok=True)
    (head / ".deixon" / "policy.yaml").write_text("golden:\n  max_behind_days: 5\n")
    block = golden_mod.assess(base, head, str(store), source="argument", pkg="pkg",
                              git_root=repo, head_sha=head_sha)
    assert block["state"] == "behind" and block["behind"] == 1
    assert block["claim"] == "none" and block["can_refuse"] is False
    assert "golden.max_behind_days=5" in block["note"]
    (head / ".deixon" / "policy.yaml").write_text("golden:\n  max_behind_days: 30\n")
    within = golden_mod.assess(base, head, str(store), source="argument", pkg="pkg",
                               git_root=repo, head_sha=head_sha)
    assert within["claim"] != "none" and within["can_refuse"] is True


def test_golden_horizon_keys_load_and_refuse_misspellings(tmp_path):
    from deixon_engine.survey.policy import PolicyError, load_policy
    p = tmp_path / ".deixon" / "policy.yaml"
    p.parent.mkdir(parents=True)
    p.write_text("golden:\n  max_behind_commits: 100\n  max_behind_days: 30\n")
    policy = load_policy(tmp_path)
    assert (policy.max_behind_commits, policy.max_behind_days) == (100, 30)
    p.write_text("golden:\n  max_behind: 100\n")
    with pytest.raises(PolicyError, match="unknown key golden.max_behind"):
        load_policy(tmp_path)
    p.write_text("golden:\n  max_behind_commits: many\n")
    with pytest.raises(PolicyError, match="must be a non-negative integer"):
        load_policy(tmp_path)
    p.write_text("sweep:\n  every_days: 7\n")
    assert load_policy(tmp_path).max_behind_commits is None


# -- F3c: the digest is consumed -----------------------------------------------------------------

def _shop(tmp_path):
    from deixon_engine.compose.interfaces import publish_interface
    from deixon_engine.index.python import build_index
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    _fix_the_lost_update(base)
    return base, head


def _slices_store(path: Path, code_hash: str) -> Path:
    path.write_text(json.dumps({"version": 1, "ref": "HEAD", "pkg": "shop",
                                "slices": {"k": {"code_hash": code_hash, "approved": True, "verdict": None}},
                                "properties": []}, indent=1))
    return path


def test_record_review_stores_the_golden_digest(tmp_path):
    from deixon_engine.layout import state_path
    from deixon_engine.review.report import record_review
    out = {"implications": [], "breaks": [], "restores": [], "out_of_clone_clients": [], "modules": [],
           "golden": {"digest": "ab" * 32}}
    record_review(tmp_path, out)
    recs = [json.loads(line) for line in state_path(tmp_path, "reviews.jsonl").read_text().splitlines()]
    assert [r for r in recs if r.get("record") == "review"][0]["golden_digest"] == "ab" * 32


def test_refuse_when_store_swapped_names_the_mismatch(tmp_path):
    from deixon_engine.layout import state_path
    from deixon_engine.review import ReviewRefused
    from deixon_engine.review.report import _refuse_when_store_swapped, review_id
    out = {"implications": [], "breaks": [], "restores": [], "out_of_clone_clients": [], "modules": [],
           "golden": {"digest": "bb" * 32}}
    state_path(tmp_path, "reviews.jsonl").parent.mkdir(parents=True, exist_ok=True)
    state_path(tmp_path, "reviews.jsonl").write_text(
        json.dumps({"record": "review", "id": review_id(out), "golden_digest": "aa" * 32}) + "\n")
    with pytest.raises(ReviewRefused, match="store swapped under the review"):
        _refuse_when_store_swapped(tmp_path, out)
    try:
        _refuse_when_store_swapped(tmp_path, {**out, "golden": {"digest": "aa" * 32}})
    except ReviewRefused:
        pytest.fail("the same bytes must not read as swapped")


def test_swap_bytes_then_recheck_refuses(tmp_path):
    from deixon_engine.review import ReviewRefused
    from deixon_engine.review.diff import review
    from deixon_engine.review.report import check_review_report, record_review
    base, head = _shop(tmp_path)
    store = _slices_store(tmp_path / "store.json", "0" * 40)
    out = review(base, head, service="shop", profile="prod", store=str(store))
    assert out["breaks"] == ["NoOversell"] and out["golden"]["digest"]
    record_review(base, out)
    e = out["implications"][0]
    report = {"entries": [_entry(e, f"Two shoppers oversell the last unit. {CLAIM}")],
              "touched": _touched_list(out),
              "golden": [{"id": i["id"], "sentence": f"Golden: {i['because']}"}
                         for i in out["golden"]["items"]]}
    assert check_review_report(base, head, "shop", report, profile="prod", store=str(store))["pass"] is True
    _slices_store(store, "f" * 40)                    # the same path, different bytes
    with pytest.raises(ReviewRefused, match="store swapped under the review"):
        check_review_report(base, head, "shop", report, profile="prod", store=str(store))
