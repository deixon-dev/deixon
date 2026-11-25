"""Reviews read base decisions, and results carry their origin.

A review of base -> head reads the base's person-decided state, and lists the head's edits to it. The holes
were shown before the fix:
- a screen record written only in the head marked the touched proposal "screened: falsified";
- a scope answer written only in the head made the touched flag disappear.

The guard judges a commit against the golden store its parent committed, and a property dropped in the same
commit is BLOCKING.

Review results carry ``origin`` (introduced, touched, pre-existing, resolved).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine import layout
from deixon_engine.compose.interfaces import bind_client, publish_interface
from deixon_engine.guard.hook import parent_store, store_changes
from deixon_engine.index.python import build_index
from deixon_engine.index.tree import tree_index
from deixon_engine.review.decisions import decision_changes
from deixon_engine.review.diff import review, touched_symbols
from deixon_engine.review.touched import NEW, base_proposals, origin, touched_proposals

FIX = Path(__file__).resolve().parent / "fixtures"
SINGLE = FIX / "slices" / "single"


def _pair(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(SINGLE, base)
    shutil.copytree(SINGLE, head)
    p = head / "svc" / "box.py"
    p.write_text(p.read_text().replace("def drain(self", "def drain(self, *_unused", 1))
    return base, head


def _drain_flags(base, head):
    return [f for f in review(base, head, service="svc")["touched_proposals"]["proposals"]
            if "svc.box.Box.drain" in f["functions"]]


# ---------------------------------------------------------------- the review reads the base's decisions


def test_a_head_only_screen_record_does_not_mark_the_touched_proposal(tmp_path):
    base, head = _pair(tmp_path)
    pid = _drain_flags(base, head)[0]["id"]
    d = head / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "choices.jsonl").write_text(json.dumps({"screen": [{"id": pid, "verdict": "falsified", "reason": "x"}]}) + "\n")
    r = review(base, head, service="svc")
    flag = next(f for f in r["touched_proposals"]["proposals"] if f["id"] == pid)
    assert flag["status"] == "unscreened"
    assert {"file": "slices/choices.jsonl", "subject": f"proposal:{pid}", "base": None,
            "head": "screened: falsified"} in r["decision_changes"]["changes"]


def test_a_head_only_scope_answer_does_not_hide_the_touched_proposal(tmp_path):
    base, head = _pair(tmp_path)
    (head / ".deixon").mkdir()
    (head / ".deixon" / "answers.yaml").write_text("decided_by: {client: dev-bot}\nscope: {unused: [svc.box]}\n")
    assert _drain_flags(base, head)
    subjects = {c["subject"] for c in review(base, head, service="svc")["decision_changes"]["changes"]}
    assert "answers.yaml.scope.unused" in subjects


def test_the_bases_own_decisions_still_apply(tmp_path):
    """A screen record the base holds (a decision already accepted) is the one the review uses."""
    base, head = _pair(tmp_path)
    pid = _drain_flags(base, head)[0]["id"]
    d = base / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "choices.jsonl").write_text(json.dumps({"screen": [{"id": pid, "verdict": "survivor", "reason": "x"}]}) + "\n")
    r = review(base, head, service="svc")
    assert next(f for f in r["touched_proposals"]["proposals"] if f["id"] == pid)["status"] == "screened: survivor"
    assert any(c["subject"] == f"proposal:{pid}" and c["head"] is None for c in r["decision_changes"]["changes"])


def test_a_lazy_check_on_the_head_is_the_reviews_own_evidence(tmp_path):
    """A checker verdict recorded on the head by the lazy check is read from the head, and is no decision change."""
    base, head = _pair(tmp_path)
    pid = _drain_flags(base, head)[0]["id"]
    d = head / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "lazy.jsonl").write_text(json.dumps({"id": pid, "class": "introduced"}) + "\n")
    r = review(base, head, service="svc")
    assert next(f for f in r["touched_proposals"]["proposals"] if f["id"] == pid)["status"] == \
        "lazy-checked: introduced"
    assert r["decision_changes"]["changes"] == []


def test_no_decision_change_is_said_so(tmp_path):
    base, head = _pair(tmp_path)
    assert decision_changes(base, head) == {"changes": [], "note": "the change edits no person-decided state"}


def test_the_redirect_covers_decision_paths_only_and_ends_with_the_window(tmp_path):
    base, head = _pair(tmp_path)
    with layout.decisions_from(head, base):
        assert layout.state_path(head, "answers.yaml") == base / ".deixon" / "answers.yaml"
        assert layout.state_path(head, "slices", "choices.jsonl").parent.parent.parent == base
        assert layout.state_path(head, "slices", "proposals.json").parent.parent.parent == head   # not a decision
        assert layout.state_path(base, "answers.yaml").parent.parent == base                     # the base itself
        assert layout.state_rel(head, "policy.yaml") == ".deixon/policy.yaml (the base's)"
        assert layout.decisions_redirected(head) and not layout.decisions_redirected(base)
    assert layout.state_path(head, "answers.yaml").parent.parent == head
    assert not layout.decisions_redirected(head)


def test_no_envelope_is_archived_into_the_base_during_a_review(tmp_path, monkeypatch):
    from deixon_engine.driver.backing import archive, archive_dir
    base, head = _pair(tmp_path)
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", "k:" + "0" * 64)
    with layout.decisions_from(head, base):
        archive(head, {"payload": {"driver": {"id": "d"}}, "signature": "s", "key_id": "k"})
    assert not archive_dir(base).exists() and not archive_dir(head).exists()


# ---------------------------------------------------------------- the guard judges against the parent's store


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                               "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"}).stdout.strip()


def _store(props, limits=None):
    return json.dumps({"version": 1, "properties": [{"spec": s, "cfg": c, "lang": "tla"} for s, c in props],
                       "limits": limits or {}}, indent=1) + "\n"


def test_a_property_dropped_in_the_commit_is_blocking_and_the_parent_store_is_judged(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    store = repo / ".deixon" / "golden.json"
    store.parent.mkdir()
    store.write_text(_store([("A.tla", "A.cfg"), ("B.tla", "B.cfg")]))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    parent = _git(repo, "rev-parse", "HEAD")
    store.write_text(_store([("B.tla", "B.cfg"), ("C.tla", "C.cfg")]))
    _git(repo, "commit", "-qam", "drop A")
    commit = _git(repo, "rev-parse", "HEAD")
    with parent_store(str(repo), store, parent, commit) as (judged, notes):
        held = {p["spec"] for p in json.loads(judged.read_text())["properties"]}
        assert held == {"A.tla", "B.tla"} and judged != store
    assert notes[0] == "golden store changed in this commit:"
    assert any(n.startswith("  BLOCKING golden property dropped in this commit: A.tla:A.cfg") for n in notes)
    assert any(n.startswith("  FYI golden property added in this commit: C.tla:C.cfg") for n in notes)


def test_an_untracked_or_new_store_is_read_as_before_and_said_so(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "x").write_text("1")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    parent = _git(repo, "rev-parse", "HEAD")
    store = repo / "golden.json"
    store.write_text(_store([("A.tla", "A.cfg")]))
    (repo / "x").write_text("2")
    _git(repo, "commit", "-qam", "edit")
    commit = _git(repo, "rev-parse", "HEAD")
    with parent_store(str(repo), store, parent, commit) as (judged, notes):
        assert judged == store and "not tracked by git" in notes[0]
    _git(repo, "add", "golden.json")
    _git(repo, "commit", "-qm", "store")
    with parent_store(str(repo), store, commit, _git(repo, "rev-parse", "HEAD")) as (judged, notes):
        assert judged == store and notes == ["golden store new in this commit: judged against it as committed"]


def test_store_changes_rules():
    assert store_changes(_store([("A.tla", "A.cfg")]), _store([("A.tla", "A.cfg")])) == []
    lowered = store_changes(_store([], {"temporal": 5}), _store([], {"temporal": 3}))
    assert lowered == ["golden store changed in this commit:", "  WARN golden limit temporal lowered in this "
                       "commit: 5 -> 3"]
    gone = store_changes(_store([("A.tla", "A.cfg")]), None)
    assert gone[1].startswith("  BLOCKING golden property dropped in this commit: A.tla:A.cfg")


# ---------------------------------------------------------------- origins


def test_origin_rules():
    p = {"id": "sl-1", "code_hash": "h1"}
    assert origin(p, NEW, None) == "introduced" and origin(p, NEW, {}) == "introduced"
    assert origin(p, "in its functions", None) is None
    assert origin(p, "in its functions", {"sl-1": "h1"}) == "pre-existing"
    assert origin(p, "in its functions", {"sl-1": "h0"}) == "touched"
    assert origin(p, "in its functions", {"sl-2": "h1"}) == "touched"           # regrouped by the change


def test_a_touched_proposal_whose_code_changed_is_touched_and_counted(tmp_path):
    base, head = _pair(tmp_path)
    r = review(base, head, service="svc")
    assert {f["origin"] for f in _drain_flags(base, head)} == {"touched"}
    assert r["origins"]["counts"].get("touched", 0) >= 1 and "touched" in r["origins"]["summary"]


def _shop(tmp_path):
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    inv = "shop/inventory/.deixon/Inventory.tla"
    publish_interface(build_index(base), ("shop.inventory",),
                      base / ".deixon/interfaces/shop.inventory/Inventory_Iface.tla", module_spec=base / inv)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    head = tmp_path / "head"
    shutil.copytree(base, head)
    return base, head, inv


def test_a_violation_at_base_and_head_is_pre_existing(tmp_path):
    base, head, inv = _shop(tmp_path)
    p = head / "shop/inventory/service.py"
    t = p.read_text()
    p.write_text(t.replace('raise ValueError("cannot reserve that many at once")',
                           'raise ValueError("cannot reserve that many units at once")', 1))
    r = review(base, head, service="shop", profile="prod")
    mod = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert mod["origins"][inv] == "pre-existing" and r["breaks"] == [] and r["restores"] == []
    assert r["origins"]["counts"]["pre-existing"] >= 1


def test_a_fix_is_resolved(tmp_path):
    from test_change_review import _fix_the_lost_update
    base, head, inv = _shop(tmp_path)
    _fix_the_lost_update(head)
    r = review(base, head, service="shop", profile="prod")
    mod = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert r["restores"] == ["NoOversell"] and mod["origins"][inv] == "resolved"


def test_a_decision_removed_is_a_change_even_when_its_value_was_empty(tmp_path):
    base, head = _pair(tmp_path)
    (base / ".deixon").mkdir()
    (base / ".deixon" / "answers.json").write_text(json.dumps({"questions": {"loop:W": {"answer": None}}}))
    changes = decision_changes(base, head)["changes"]
    assert changes == [{"file": "answers.json", "subject": "answer:loop:W", "base": None, "head": None}]
