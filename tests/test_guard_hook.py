"""The advisory CI job as a local post-commit hook. It installs only over its own hook, never
makes a commit wait or fail, and writes a report for every commit, whatever happens."""

import fcntl
import json
import os
import subprocess
import sys
import time

import pytest

from deixon_engine.guard import hook, jit
from test_golden_jit import FIXED
from test_golden_jit_review import _repo

ENV = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": os.environ.get("HOME", "/tmp")}


# The commit window must survive a thrashed machine, not just a quiet one: the gate runs
# 274 files cold on shared runners, where process spawn once stalled past 20 s. A hung commit
# still trips this; normal commits return in about a second.
def _commit_file(repo, rel, text, env=None, timeout=60):
    (repo / rel).write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    t0 = time.time()
    r = subprocess.run(["git", "-C", str(repo), "commit", "-qm", rel], capture_output=True, text=True,
                       env={**ENV, **(env or {})}, timeout=timeout)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                         text=True).stdout.strip()
    return r, sha, time.time() - t0


def _wait_for(path, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        if path.exists():
            return path.read_text()
        time.sleep(0.2)
    return None


def _wait_for_content(path, expected, seconds=90):
    """Poll until the background hook finishes writing: it writes the per-commit report and
    latest.txt separately, so a single read races the second write."""
    end = time.time() + seconds
    while time.time() < end:
        if path.exists() and path.read_text() == expected:
            return path.read_text()
        time.sleep(0.2)
    return path.read_text() if path.exists() else None


def _store(repo):
    store = repo / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    return "golden.json"


def test_install_writes_an_executable_marked_hook_and_is_idempotent(tmp_path):
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    text = p.read_text()
    assert hook.MARKER in text and os.access(p, os.X_OK) and text.rstrip().endswith("exit 0")
    assert "nohup" in text and text.count(" &\n") == 1                  # detached: the commit never waits
    assert hook.install(str(repo), "pkg", "golden.json").read_text() == text


def test_a_foreign_post_commit_hook_is_never_replaced_or_removed(tmp_path):
    repo = _repo(tmp_path, FIXED)
    p = hook.hook_path(str(repo))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("#!/bin/sh\necho mine\n")
    with pytest.raises(hook.HookRefused, match="not written by this installer"):
        hook.install(str(repo), "pkg", "golden.json")
    with pytest.raises(hook.HookRefused, match="not written by this installer"):
        hook.uninstall(str(repo))
    assert p.read_text() == "#!/bin/sh\necho mine\n"


def test_uninstall_removes_only_its_own_hook(tmp_path):
    repo = _repo(tmp_path, FIXED)
    assert hook.uninstall(str(repo)) is False
    p = hook.install(str(repo), "pkg", "golden.json")
    assert hook.uninstall(str(repo)) is True and not p.exists()


def test_installing_outside_a_git_repository_is_refused(tmp_path):
    with pytest.raises(hook.HookRefused, match="is not a git repository"):
        hook.hook_path(str(tmp_path))


def test_core_hooks_path_is_honoured(tmp_path):
    repo = _repo(tmp_path, FIXED)
    subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", "myhooks"], check=True)
    assert hook.install(str(repo), "pkg", "golden.json") == repo / "myhooks" / "post-commit"


def test_a_commit_never_waits_for_the_guard(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = _store(repo)
    hook.install(str(repo), "pkg", store, python=sys.executable)
    out = hook.report_dir(str(repo))
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)                      # the guard cannot finish while we hold this
        r, sha, _ = _commit_file(repo, "README.md", "docs\n")
        assert r.returncode == 0, r.stderr                    # the commit returned, guard still queued
        assert not (out / f"{sha[:12]}.txt").exists()
    report = _wait_for(out / f"{sha[:12]}.txt")
    assert report is not None, "no report after the lock was released"
    assert f"commit:  {sha}" in report and "no temporal or structural change in modelled slices" in report
    latest = _wait_for_content(out / "latest.txt", report)
    assert latest == report, "latest.txt never caught up with the report"


def test_the_guard_can_be_turned_off_for_one_commit(tmp_path):
    repo = _repo(tmp_path, FIXED)
    hook.install(str(repo), "pkg", _store(repo), python=sys.executable)
    r, sha, _ = _commit_file(repo, "README.md", "docs\n", env={"DEIXON_GUARD": "0"})
    assert r.returncode == 0
    assert _wait_for(hook.report_dir(str(repo)) / f"{sha[:12]}.txt", seconds=3) is None


def test_run_reports_a_first_commit_a_missing_store_and_a_guard_error(tmp_path, monkeypatch):
    repo = _repo(tmp_path, FIXED)
    first = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                           text=True).stdout.strip()
    first_report = hook.run(str(repo), "pkg", "golden.json", first).read_text()
    assert "has no parent: nothing to compare" in first_report
    # the dash means exactly one thing: this commit is a root commit. A run stopped in the queue never read
    # the parent at all, and says so (tests/test_guard_hook_budget.py), so the two cannot be confused.
    assert "parent:  -\n" in first_report, first_report
    _, sha, _ = _commit_file(repo, "README.md", "docs\n")
    assert "no golden store at" in hook.run(str(repo), "pkg", "golden.json", sha).read_text()
    _store(repo)

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(jit, "run", broken)
    text = hook.run(str(repo), "pkg", "golden.json", sha).read_text()
    assert "the guard failed" in text and "RuntimeError: boom" in text


def test_latest_only_ever_holds_the_head_commits_report(tmp_path):
    repo = _repo(tmp_path, FIXED)
    _store(repo)
    _, old, _ = _commit_file(repo, "README.md", "one\n")
    _, new, _ = _commit_file(repo, "README.md", "two\n")
    out = hook.report_dir(str(repo))
    hook.run(str(repo), "pkg", "golden.json", new)
    hook.run(str(repo), "pkg", "golden.json", old)             # finishes last, but is not HEAD
    assert (out / f"{old[:12]}.txt").exists()
    assert f"commit:  {new}" in (out / "latest.txt").read_text()


# ----------------------------------------------------------------------------- touched proposals in the report

RACE = '''import threading
import time


class Box:
    def __init__(self):
        self.count = 0
        self._worker = threading.Thread(target=self._work)

    def _work(self):
        v = self.count
        time.sleep(0)
        self.count = v + 1

    def bump(self):
        v = self.count
        time.sleep(0)
        self.count = v + {n}

    def describe(self):
        return "{label}"
'''


def _race_repo(tmp_path):
    repo = tmp_path / "race"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "box.py").write_text(RACE.format(n=1, label="a box"))
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={**ENV})
    return repo


def _sha(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


BOX_SPEC = """---- MODULE Box ----
EXTENDS Naturals
VARIABLES n
TypeOK == n \\in 0..10
Init == n = 0
Step == n < 10 /\\ n' = n + 1
Done == n >= 10 /\\ UNCHANGED n
Next == Step \\/ Done
Spec == Init /\\ [][Next]_n
NonNeg == n >= 0
====
"""
BOX_CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NonNeg\n"
BOX_CODE = '"""A box."""\n\n\ndef step(n):\n    """Advance the counter."""\n    return n + 1\n'
BOX_CODE2 = '"""A box."""\n\n\ndef step(n):\n    """Advance the counter."""\n    return n + 2\n'


def _spec_repo(tmp_path):
    repo = tmp_path / "shop"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "box.py").write_text(BOX_CODE)
    (repo / "pkg" / ".deixon").mkdir()
    (repo / "pkg" / ".deixon" / "Box.tla").write_text(BOX_SPEC)
    (repo / "pkg" / ".deixon" / "Box.cfg").write_text(BOX_CFG)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={**ENV})
    return repo


def test_g1_a_commit_to_a_race_writer_names_the_touched_proposal(tmp_path):
    repo = _race_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="a box"))
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    section = text.split("touched proposals:")[1]
    assert "pkg.box.Box.count" in section and "writes its state" in section and "unscreened" in section
    assert "touched seconds:" in text


def test_g1_a_commit_outside_the_package_says_nothing_changed(tmp_path):
    repo = _race_repo(tmp_path)
    _commit_file(repo, "README", "notes")
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    assert "no change under pkg" in text.split("touched proposals:")[1]


def test_g1_a_failing_proposer_is_written_and_the_report_stands(tmp_path, monkeypatch):
    from deixon_engine.review import touched
    repo = _race_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="a box"))

    def boom(*a, **k):
        raise RuntimeError("proposer crashed")
    monkeypatch.setattr(touched, "touched_proposals", boom)
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    assert "touched proposals unavailable: RuntimeError: proposer crashed" in text


def test_g1_the_section_can_be_turned_off(tmp_path, monkeypatch):
    repo = _race_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="a box"))
    monkeypatch.setenv("DEIXON_TOUCHED", "0")
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    assert "off (DEIXON_TOUCHED=0)" in text.split("touched proposals:")[1]


# ----------------------------------------------------------------------------- the parent's proposals, cached

def test_g2_a_warm_cache_answers_from_the_parent_s_proposals(tmp_path):
    repo = _race_repo(tmp_path)
    hook.run(str(repo), "pkg", "golden.json", _sha(repo))          # the base commit: its proposals are cached
    assert list(hook._cache_dir(str(repo)).glob("*.json"))
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="a box"))
    t0 = time.time()
    section = hook.touched_section(str(repo), "pkg", _sha(repo) + "^", _sha(repo))
    assert time.time() - t0 < 5
    assert "(from the parent's proposals, cached)" in section and "pkg.box.Box.count" in section


def test_g2_a_cold_cache_answers_as_g1_and_caches_the_commit(tmp_path):
    repo = _race_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="a box"))
    section = hook.touched_section(str(repo), "pkg", _sha(repo) + "^", _sha(repo))
    assert "cached" not in section and "pkg.box.Box.count" in section
    tree = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD:pkg"], capture_output=True, text=True).stdout.strip()
    assert hook._cache_get(str(repo), tree) is not None


def test_g2_sparse_touched_symbols_equal_the_full_ones(tmp_path):
    from deixon_engine.index.tree import tree_index
    from deixon_engine.review.diff import touched_symbols
    repo = _race_repo(tmp_path)
    (repo / "pkg" / "other.py").write_text("def f():\n    return 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "other"], check=True, env={**ENV})
    _commit_file(repo, "pkg/box.py", RACE.format(n=2, label="the box"))
    head = _sha(repo)
    changed = ["pkg/box.py"]
    sparse = touched_symbols(tree_index(hook._export(str(repo), head + "^", hook._sparse_paths(str(repo), head + "^", "pkg", changed), tmp_path / "sb")),
                             tree_index(hook._export(str(repo), head, hook._sparse_paths(str(repo), head, "pkg", changed), tmp_path / "sh")))
    full = touched_symbols(tree_index(hook._export(str(repo), head + "^", ["pkg"], tmp_path / "fb")),
                           tree_index(hook._export(str(repo), head, ["pkg"], tmp_path / "fh")))
    assert sparse == full and "pkg.box.Box.bump" in full and "pkg.box.Box.describe" in full


NEW_RACE = '''

class Tally:
    def __init__(self):
        self.n = 0
        self._t = threading.Thread(target=self._tick)

    def _tick(self):
        v = self.n
        time.sleep(0)
        self.n = v + 1

    def add(self):
        v = self.n
        time.sleep(0)
        self.n = v + 1
'''


def test_g2_a_proposal_the_commit_creates_is_added_to_the_report(tmp_path):
    repo = _race_repo(tmp_path)
    hook.run(str(repo), "pkg", "golden.json", _sha(repo))          # the parent's proposals are cached
    _commit_file(repo, "pkg/box.py", RACE.format(n=1, label="a box") + NEW_RACE)
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    section = text.split("touched proposals:")[1]
    assert "(from the parent's proposals, cached)" in section
    assert "updated with the commit's own proposals:" in section and "pkg.box.Tally.n" in section


# ----------------------------------------------------------------------------- E3: the change review, on by default


def test_install_bakes_review_on_service_and_timeout(tmp_path):
    repo = _race_repo(tmp_path)
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert "--no-review" not in text
    text = hook.install(str(repo), "pkg", "golden.json", review=False).read_text()
    assert "--no-review" in text
    text = hook.install(str(repo), "pkg", "golden.json", service="shop",
                        review_timeout=60).read_text()
    assert "--service shop" in text and "--review-timeout 60" in text
    assert hook.main(["install", "--repo", str(repo), "--pkg", "pkg", "--store", "golden.json",
                      "--no-review"]) == 0
    assert "--no-review" in (repo / ".git" / "hooks" / "post-commit").read_text()


def test_run_review_clean_change_reports_and_saves_json(tmp_path):
    repo = _spec_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", BOX_CODE2)
    sha = _sha(repo)
    text = hook.run(str(repo), "pkg", "golden.json", sha).read_text()
    section = text.split("E3 review:")[1]
    assert "service: shop" in section
    assert "1 module(s) re-checked" in section and "0 broken, 0 restored" in section
    assert "unchecked" not in section
    assert "review seconds:" in text
    full = hook.report_dir(str(repo)) / f"{sha[:12]}-review.json"
    assert json.loads(full.read_text())["breaks"] == []
    from deixon_engine.refine.begin import stateless
    assert stateless(str(repo)) is None   # the hook's one-shot bypass never stands afterwards


def test_run_review_spec_break_is_listed(tmp_path):
    repo = _spec_repo(tmp_path)
    _commit_file(repo, "pkg/.deixon/Box.tla",
                 BOX_SPEC.replace("NonNeg == n >= 0", "NonNeg == n >= 0 /\\ n < 0"))
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    section = text.split("E3 review:")[1]
    assert "1 broken" in section and "NonNeg" in section


def test_run_review_off_paths(tmp_path, monkeypatch):
    repo = _spec_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", BOX_CODE2)
    sha = _sha(repo)
    text = hook.run(str(repo), "pkg", "golden.json", sha, review=False).read_text()
    assert "off (installed with --no-review)" in text.split("E3 review:")[1]
    monkeypatch.setenv("DEIXON_REVIEW", "0")
    text = hook.run(str(repo), "pkg", "golden.json", sha).read_text()
    assert "off (DEIXON_REVIEW=0)" in text.split("E3 review:")[1]


def test_run_review_first_commit_has_no_parent(tmp_path):
    repo = _spec_repo(tmp_path)
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo)).read_text()
    assert "no parent: nothing to review" in text.split("E3 review:")[1]


def test_run_review_timeout_is_a_note_not_a_hang(tmp_path, monkeypatch):
    from deixon_engine.mcp import headless

    def boom(*a, **k):
        raise headless.HeadlessTimeout("review_commits did not answer in 7s")

    monkeypatch.setattr(headless, "call_tool", boom)
    repo = _spec_repo(tmp_path)
    _commit_file(repo, "pkg/box.py", BOX_CODE2)
    text = hook.run(str(repo), "pkg", "golden.json", _sha(repo), review_timeout=7).read_text()
    assert "review exceeded 7s and was stopped" in text.split("E3 review:")[1]
