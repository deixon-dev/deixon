"""Golden properties may be Alloy structural checks, not only TLA specs:
review presents them, accept baselines them, a flip blocks under --gate."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path


from deixon_engine.guard import jit  # noqa: E402
from test_golden_jit import _commit  # noqa: E402

ALS_HOLDS = """\
    module PoolStruct
    sig Res {}
    sig State { idle: set Res, dirty: set Res }
    fact Disjoint { all s: State | no s.idle & s.dirty }
    -- No resource is both idle and checked out at once.
    assert NoBoth { all s: State | no s.idle & s.dirty }
    run Witness { some s: State | some s.dirty } for 3
    check NoBoth for 3
    """

ALS_VIOLATED = ALS_HOLDS.replace(
    "    fact Disjoint { all s: State | no s.idle & s.dirty }\n", "")


def _repo(tmp_path: Path, als: str) -> Path:
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text("class Pool:\n    pass\n")
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    (d / "Pool.als").write_text(textwrap.dedent(als))
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True,
                   capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    _commit(repo, "code")
    return repo


def test_alloy_review_presents_claim_and_holds(tmp_path):
    repo = _repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store, [],
                                None, [("Pool.als", "NoBoth")])
    assert "(alloy)" in sheet
    assert "No resource is both idle and checked out at once." in sheet
    assert records[0]["verdict"] == "holds", records
    assert not store.exists()


def test_alloy_accept_baselines_and_flip_blocks(tmp_path):
    repo = _repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [],
                          "accept", [("Pool.als", "NoBoth")],
                          accept_decided_by={"action": "accept", "request_id": "t"})
    assert "ACCEPTED" in sheet
    data = json.loads(store.read_text())
    assert data["properties"][0]["lang"] == "alloy"
    assert data["properties"][0]["verdict_at_approve"] == "holds", data
    # the model re-derived from changed code now admits the bad state
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_VIOLATED))
    _commit(repo, "structural regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["blocking"] == 1 and code == 1, report


def test_domain_lists_and_structural_limit(tmp_path):
    import pytest
    repo = _repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", [("Pool.als", "NoBoth")],
                 accept_decided_by={"action": "accept", "request_id": "t"})
    with pytest.raises(ValueError, match="structural property limit"):
        jit.approve(str(repo), "HEAD", "pkg", store, [], [("Pool.als", "NoBoth")],
                    structural_limit=0)
    data = jit.approve(str(repo), "HEAD", "pkg", store, [], [("Pool.als", "NoBoth")],
                       structural_limit=1)
    lists = jit.property_lists(data)
    assert len(lists["structural"]) == 1 and lists["temporal"] == []
    assert data["limits"] == {"structural": 1}
    # accepting a second structural property through review now hits the cap
    (repo / "pkg" / ".deixon" / "Pool2.als").write_text(
        textwrap.dedent(ALS_HOLDS).replace("PoolStruct", "PoolStruct2"))
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    _commit(repo, "second model")
    with pytest.raises(ValueError, match="structural property limit"):
        jit.review(str(repo), "HEAD", "pkg", store, [],
                   "accept", [("Pool2.als", "NoBoth")])


def test_alloy_accept_refused_without_claim(tmp_path):
    import pytest
    repo = _repo(tmp_path, ALS_HOLDS.replace(
        "    -- No resource is both idle and checked out at once.\n", ""))
    store = repo / "golden.json"
    with pytest.raises(ValueError, match="English claim"):
        jit.review(str(repo), "HEAD", "pkg", store, [],
                   "accept", [("Pool.als", "NoBoth")])
    assert not store.exists()
