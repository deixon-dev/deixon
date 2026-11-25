"""Phase 5 miner (survey/miner.py): fix census, bundle co-occurrence, idiom
candidates, freeze reuse, survey order, and delta compare — all on synthetic
git repos in tmp_path (no real project is mined here)."""

import json
import subprocess
from pathlib import Path

from deixon_engine.survey.miner import compare_reports, iter_fix_diffs, mine, survey
from deixon_engine.survey.store import SpecStore

V1 = """import threading

def setup():
    pass

def run():
    print("run")
"""

V2 = """import threading

def setup():
    t = threading.Thread(target=run)
    t.start()

def run():
    print("run")
"""

V3 = """import threading

def setup():
    t = threading.Thread(target=run)
    t.start()
    bus.connect(run)

def run():
    print("run")
"""


def _repo(root: Path, commits: list[tuple[str, str]]) -> Path:
    root.mkdir(exist_ok=True)
    env = {"GIT_CONFIG_NOSYSTEM": "1", "HOME": str(root), "PATH": "/usr/bin:/bin"}
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env, timeout=60)
    for msg, body in commits:
        (root / "w.py").write_text(body)
        subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t",
                        "add", "."], check=True, env=env, timeout=60)
        subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", msg], check=True, env=env, timeout=60)
    return root


def _fix_repo(root: Path) -> Path:
    docs = V2.replace('print("run")', 'print("run")  # docs')
    return _repo(root, [("initial", V1), ("fix race in setup", V2), ("docs tweak", docs),
                        ("fix handler registration", V3)])


# ---------------------------------------------------------------- census + co-occurrence


def test_fix_diffs_and_census(tmp_path):
    root = _fix_repo(tmp_path / "r")
    fixes, scanned, status = iter_fix_diffs(root)
    assert scanned == 4
    assert sorted(f["subject"] for f in fixes) == ["fix handler registration", "fix race in setup"]
    assert status.startswith("history from")
    report = mine(root)
    assert report["fix_commits"] == 2
    assert report["calibration"]["fixes"].get("w.setup", 0) >= 1
    assert report["status"].startswith("history from")


def test_cooccurrence_counts_bundles_and_excludes_async(tmp_path):
    root = _fix_repo(tmp_path / "r")
    co = mine(root)["cooccurrence"]
    assert co["new-thread"]["fix_commits"] == 1
    assert co["new-callback"]["fix_commits"] == 1
    assert co["new-lock"]["fix_commits"] == 0
    assert co["async-task"]["fix_commits"] == 0


def test_idiom_candidates_rank_call_shapes(tmp_path):
    root = _fix_repo(tmp_path / "r")
    idioms = mine(root, top_idioms=10)["idiom_candidates"]
    by_shape = {c["shape"]: c["fix_commits"] for c in idioms}
    assert by_shape.get("threading.Thread") == 1
    assert by_shape.get("bus.connect") == 1
    assert all(c["example_sha"] for c in idioms)


def test_keyword_call_shapes_filtered(tmp_path):
    body = V1 + "\ndef f():\n    return(len([1]))\n"
    root = _repo(tmp_path / "r", [("initial", V1), ("fix return", body)])
    by_shape = {c["shape"]: c["fix_commits"] for c in mine(root, top_idioms=50)["idiom_candidates"]}
    assert "return" not in by_shape
    assert by_shape.get("len") == 1


def test_async_task_counted_as_context_not_thread(tmp_path):
    body = V1.replace("    pass", "    asyncio.create_task(run())")
    root = _repo(tmp_path / "r", [("initial", V1), ("fix hang on shutdown", body)])
    co = mine(root)["cooccurrence"]
    assert co["async-task"]["fix_commits"] == 1
    assert co["new-thread"]["fix_commits"] == 0


def test_no_history_status(tmp_path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "w.py").write_text(V1)
    report = mine(tmp_path / "plain")
    assert report["status"].startswith("no history")
    assert report["fix_commits"] == 0


# ---------------------------------------------------------------- freeze + survey + compare


def test_mine_freezes_baseline_via_hunt(tmp_path):
    root = _fix_repo(tmp_path / "r")
    store = SpecStore(tmp_path / "store")
    report = mine(root, store)
    assert report["baseline"] is not None
    assert store.has(report["baseline"]["fingerprint"])
    assert report["baseline"]["git_commit"] is not None


def test_survey_keeps_then_yours_order(tmp_path):
    a = _fix_repo(tmp_path / "a")
    b = _repo(tmp_path / "b", [("initial", V1)])
    got = survey([("klipper", str(a)), ("yours", str(b))], tmp_path / "store")
    assert got["order"] == ["klipper", "yours"]
    assert got["reports"]["klipper"]["fix_commits"] == 2
    assert got["reports"]["yours"]["fix_commits"] == 0


def test_compare_reports_delta(tmp_path):
    root = _fix_repo(tmp_path / "r")
    old = mine(root)
    (root / "w.py").write_text(V3.replace('print("run")', 'print("run2")'))
    env = {"GIT_CONFIG_NOSYSTEM": "1", "HOME": str(root), "PATH": "/usr/bin:/bin"}
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qam", "fix print"], check=True, env=env, timeout=60)
    new = mine(root, SpecStore(tmp_path / "store"))
    delta = compare_reports(old, new)
    assert delta["fix_commit_delta"] == 1
    assert delta["baseline_changed"] is True
    assert isinstance(delta["idioms_new"], list)
    assert json.dumps(delta)
