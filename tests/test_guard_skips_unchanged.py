"""golden_run skips unchanged work. An unchanged package is not re-derived; a property
whose inputs are those it was approved on reuses its approval verdict. A TLA property's inputs
include every Python file in the repository, because its confirmation indexes the whole tree."""

import json
import subprocess
import textwrap

from deixon_engine.guard import jit
from test_golden_jit import BUGGY, FIXED, _commit
from test_golden_jit_alloy import ALS_HOLDS, ALS_VIOLATED, _repo as _alloy_repo
from test_golden_jit_review import _repo

TLA = [("Counter.tla", "Counter.cfg")]
ALS = [("Pool.als", "NoBoth")]


def _change(repo, rel, text, msg="change"):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, msg)


def _spy(monkeypatch, name):
    calls, real = [], getattr(jit, name)

    def spy(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(jit, name, spy)
    return calls


def _forbid(monkeypatch, name):
    def boom(*a, **k):
        raise AssertionError(f"{name} ran, but nothing it depends on changed")
    monkeypatch.setattr(jit, name, boom)


def _approved(tmp_path, code=FIXED):
    repo = _repo(tmp_path, code)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, TLA, "accept", accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, TLA)
    return repo, store


def test_an_unchanged_package_is_not_rederived(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    _change(repo, "README.md", "docs only\n")
    _forbid(monkeypatch, "_propose")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert code == 0 and stats["rederived"] is False and stats["items"] == 0
    assert "no temporal or structural change in modelled slices" in report
    assert "nothing under pkg changed in HEAD~1..HEAD: slices not re-derived" in report


def test_a_changed_package_is_rederived_on_both_revisions(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    _change(repo, "pkg/c.py", textwrap.dedent(FIXED) + "\n# a comment\n")
    calls = _spy(monkeypatch, "_propose")
    _, _, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, cache=False)   # the derivation cache aside
    assert stats["rederived"] is True and len(calls) == 2


def test_approve_records_each_propertys_inputs(tmp_path):
    _, store = _approved(tmp_path)
    [p] = json.loads(store.read_text())["properties"]
    assert len(p["inputs"]) == 16 and int(p["inputs"], 16) >= 0


def test_a_property_whose_inputs_are_unchanged_reuses_its_approval_verdict(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    _change(repo, "README.md", "docs only\n")
    _forbid(monkeypatch, "property_verdict")
    _forbid(monkeypatch, "_propose")
    code, _, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert code == 0 and stats["properties_reused"] == 1 and stats["properties_checked"] == 0


def test_a_tla_property_is_rechecked_when_python_outside_the_package_changes(tmp_path, monkeypatch):
    # confirm indexes the whole exported tree, so a caller outside pkg can change the verdict
    repo, store = _approved(tmp_path)
    _change(repo, "tools/helper.py", "def helper():\n    return 1\n")
    _forbid(monkeypatch, "_propose")
    calls = _spy(monkeypatch, "property_verdict")
    _, _, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert stats["rederived"] is False                      # the slices still skip
    assert len(calls) == 1 and stats["properties_checked"] == 1 and stats["properties_reused"] == 0


def test_an_alloy_property_is_reused_when_only_python_changes(tmp_path, monkeypatch):
    # an Alloy verdict runs only the model files, so code changes cannot move it
    repo = _alloy_repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", ALS, accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, [], ALS)
    _change(repo, "tools/helper.py", "def helper():\n    return 1\n")
    _forbid(monkeypatch, "alloy_property_verdict")
    _, _, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert stats["properties_reused"] == 1 and stats["properties_checked"] == 0


def test_an_alloy_property_is_rechecked_when_its_model_changes(tmp_path):
    repo = _alloy_repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", ALS, accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, [], ALS)
    _change(repo, "pkg/.deixon/Pool.als", textwrap.dedent(ALS_VIOLATED), "structural regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["properties_checked"] == 1 and stats["blocking"] == 1 and code == 1, report


def test_a_regression_under_the_property_is_still_checked_and_blocks(tmp_path):
    repo, store = _approved(tmp_path)
    _change(repo, "pkg/c.py", textwrap.dedent(BUGGY), "regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["properties_checked"] == 1 and stats["blocking"] == 1 and code == 1, report


def test_a_store_without_inputs_rechecks_its_properties(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    data = json.loads(store.read_text())
    for p in data["properties"]:
        del p["inputs"]                                    # a store written before inputs were recorded
    store.write_text(json.dumps(data))
    _change(repo, "README.md", "docs only\n")
    calls = _spy(monkeypatch, "property_verdict")
    _, _, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, cache=False)   # the derivation cache aside
    assert len(calls) == 1 and stats["properties_checked"] == 1
