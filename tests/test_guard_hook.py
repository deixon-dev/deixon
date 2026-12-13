"""The advisory CI job as a local post-commit hook. It installs only over its own hook, and in that hook it keeps
the blocks it did not write; it never makes a commit wait or fail, and writes a report for every commit, whatever
happens."""

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from deixon_engine.guard import hook, jit
from guard_install_mutations import ENDS_THE_HOOK, FOREIGN, FOREIGN_MARK, HAND, MUTATIONS, measure_all, render, \
    under_an_exit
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


# ------------------------------------------------- a hook that also carries blocks somebody else maintains
# The installer rewrote the whole file, so a re-install silently took with it a hand-maintained reminder that sat
# beside the guard block. It keeps what it did not write now: the tests below say so, and
# tests/guard_install_mutations.py replays the ways that promise can be removed again.

def _planted(tmp_path):
    """A repository whose post-commit carries the guard and, above it, a block this installer did not write: the
    shape of a hook that also holds a hand-maintained reminder."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    assert p.read_text().startswith("#!/bin/sh\n")
    p.write_text(p.read_text().replace("#!/bin/sh\n", "#!/bin/sh\n" + FOREIGN, 1))
    assert FOREIGN_MARK in p.read_text()
    return repo, p


def test_a_block_the_installer_did_not_write_survives_a_reinstall(tmp_path):
    repo, p = _planted(tmp_path)
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert FOREIGN in text, "the re-install deleted the block it did not write"      # byte for byte, in one piece
    assert text.count(FOREIGN) == 1
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    assert text.count(block) == 1 and text.count(hook.MARKER) == 1                   # one guard block, and ours
    assert text.startswith("#!/bin/sh\n") and text.rstrip().endswith("exit 0")
    assert "--budget 1800" in text and "</dev/null" in text and text.count(" &\n") == 1


def test_a_reinstall_over_a_planted_block_is_idempotent(tmp_path):
    repo, _ = _planted(tmp_path)
    first = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert FOREIGN in first
    assert hook.install(str(repo), "pkg", "golden.json").read_text() == first


def test_the_guard_lands_above_a_hook_that_ends_in_exit(tmp_path):
    """A hand-written hook often ends in `exit 0`. The guard block ends in one as well, so a block put under that
    line would be installed and never run: it goes above it, and everything takes its turn."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    under_an_exit(p, repo, hook)
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert FOREIGN in text and text.count(hook.MARKER) == 1
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    above = text[:text.index(block)]
    stranded = [line.strip() for line in above.splitlines() if ENDS_THE_HOOK.match(line.strip())]
    assert not stranded, f"the guard sits under {stranded[0:1]}, which ends the shell, so it never runs:\n{above}"
    assert text.rstrip().endswith("exit 0")     # the file's own line is kept, under the block that goes first


def test_a_stale_guard_block_is_replaced_not_doubled(tmp_path):
    repo, _ = _planted(tmp_path)
    text = hook.install(str(repo), "pkg", "golden.json", budget=45).read_text()
    assert "--budget 45" in text and "--budget 1800" not in text
    assert text.count(hook.MARKER) == 1 and FOREIGN in text


def test_uninstall_takes_out_the_guard_and_leaves_the_other_block(tmp_path):
    repo, p = _planted(tmp_path)
    assert hook.uninstall(str(repo)) is True
    assert p.exists(), "uninstall deleted the file, and the block it did not write with it"
    text = p.read_text()
    assert hook.MARKER not in text and FOREIGN in text


def test_a_first_install_writes_exactly_the_hook_text(tmp_path):
    """An empty hooks directory gets the documented file and nothing else, so the block a re-install writes is the
    same bytes a first install writes."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    assert p.read_text() == hook.hook_text(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)


def test_a_last_line_with_no_newline_is_not_glued_to_the_block(tmp_path):
    """A hook can end mid-line. The block is inserted, never pasted onto the last line: an edit that carries a
    foreign line into the guard's first line would run neither."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    p.write_text("#!/bin/sh\n" + block + "echo tail")        # the last line has no newline of its own
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert "echo tail\n" + block in text, text
    assert text.count(hook.MARKER) == 1


def test_a_guard_block_whose_end_cannot_be_seen_is_refused(tmp_path):
    """The installer tells its own text from everybody else's by where the block ends. A file whose marker has no
    closing `exit 0` under it cannot be cut safely, so it is refused and left alone rather than guessed at."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    whole = p.read_text()
    broken = whole[:whole.rindex("\nexit 0")] + "\n"          # the block's closing line is gone
    p.write_text(broken)
    with pytest.raises(hook.HookRefused, match="no closing"):
        hook.strip_guard(broken, str(p))
    with pytest.raises(hook.HookRefused, match="no closing"):
        hook.install(str(repo), "pkg", "golden.json")
    assert p.read_text() == broken


# ------------------------------------- the marker text is not the installer's identity
# Ownership was decided by the marker *substring*, and so was where the block ended: any line that begins with the
# marker text started "the guard block", which ran to the next bare `exit 0`, whichever block that exit belonged to.
# A hand reminder whose own comment opens with the marker text was therefore cut, its echoes with it, on a re-install.
# The block is recognised by the lines it writes now; the case below is that hook, and tests/guard_install_mutations.py
# replays the reading that cut it. ``HAND`` is that module's, so the test and the row's probe cannot part company.


def _handed(tmp_path):
    """A repository whose post-commit is the installer's, with a hand-maintained block above the guard block whose own
    comment line begins with the marker text."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    p.write_text(p.read_text().replace("#!/bin/sh\n", "#!/bin/sh\n" + HAND, 1))
    assert HAND in p.read_text()
    return repo, p


def test_a_comment_that_only_begins_with_the_marker_is_kept_whole(tmp_path):
    """A marker-prefixed line that is not the installer's block is somebody else's, and everything under it is theirs:
    the re-install neither cuts it nor refuses, and the guard block is still the installer's own, once."""
    repo, p = _handed(tmp_path)
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    assert HAND in text, "the re-install cut a comment, and both echoes under it, for opening with the marker text"
    assert text.count(block) == 1, "the guard block is not the one the installer writes, or not there once"
    assert text.count(hook.MARKER) == 2, "the hand comment, and the guard's own marker line, and nothing else"
    assert text.startswith("#!/bin/sh\n") and text.count(" &\n") == 1
    assert hook.install(str(repo), "pkg", "golden.json").read_text() == text, "the hand block moved on a second install"
    assert hook.uninstall(str(repo)) is True
    assert p.read_text() == "#!/bin/sh\n" + HAND, "uninstall took the hand block out with the guard"


def test_a_file_that_only_begins_like_the_marker_is_not_the_installers(tmp_path):
    """A file carrying nothing but a comment that opens with the marker text was counted as one this installer had
    written, so a guard block was appended to somebody else's hook. Ownership is the installer's own marker line."""
    repo = _repo(tmp_path, FIXED)
    p = hook.hook_path(str(repo))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("#!/bin/sh\n" + HAND)
    with pytest.raises(hook.HookRefused, match="not written by this installer"):
        hook.install(str(repo), "pkg", "golden.json")
    with pytest.raises(hook.HookRefused, match="not written by this installer"):
        hook.uninstall(str(repo))
    assert p.read_text() == "#!/bin/sh\n" + HAND


def test_a_block_an_older_installer_wrote_is_still_its_own(tmp_path):
    """The block is recognised by its lines with its argument slots free, not by the exact text one version wrote: a
    hook an older installer wrote is replaced rather than doubled -- that one's marker carried a parenthesised suffix,
    and its spawn line had no `</dev/null`."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    older = block.replace(hook.MARKER + ":", hook.MARKER + " (older):", 1).replace(" </dev/null", "", 1)
    assert " (older):" in older and "</dev/null" not in older
    p.write_text("#!/bin/sh\n" + FOREIGN + older)
    text = hook.install(str(repo), "pkg", "golden.json").read_text()
    assert FOREIGN in text, "the block the installer did not write went with the one an older install did"
    assert text.count(hook.MARKER) == 1 and "(older)" not in text, "the old block was left behind beside the new one"
    assert text.count(block) == 1


def test_the_block_shape_is_the_lines_the_installer_writes(tmp_path):
    """The matcher and the writer are one thing: every block `guard_block` writes, for any arguments, is this
    installer's own, and a line that only begins with the marker text is not."""
    repo = str((tmp_path / "r").resolve())
    blocks = [hook.guard_block(repo, "pkg", "golden.json", sys.executable, **args) for args in
              ({}, {"review": False}, {"service": "shop", "review_timeout": 60}, {"budget": 45},
               {"review": False, "service": "a b'c", "review_timeout": 7, "budget": 3})]
    for block in blocks:
        lines = block.splitlines(keepends=True)
        assert len(lines) == len(hook._BLOCK_SHAPE), "guard_block's lines and the shape have parted company"
        assert hook.own_block_at(lines, 0) == len(lines) - 1, f"the installer's own block is not its own: {block}"
        assert hook.is_own_marker_line(lines[0]) and hook.has_own_marker(block)
    assert not hook.is_own_marker_line(HAND.splitlines()[0]), "a comment that only begins with the marker is ours"
    assert hook.own_block_at((HAND + blocks[0]).splitlines(keepends=True), 0) is None, \
        "the hand comment's block was read as the installer's, so its end was taken from somebody else's `exit 0`"


def test_a_crlf_hook_keeps_its_bytes(tmp_path):
    """The hook is read and written with no newline translation: a file whose lines end CRLF is not re-encoded by an
    installer that has no business changing the bytes it did not write. Its own block is the other half, and the only
    way to see it is the file on disk: the block goes in with LF endings whatever the hook uses, so a wholly-CRLF hook
    is mixed afterwards. Comparing text against `guard_block` cannot see that -- it moves with the writer."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    hand = HAND.replace("\n", "\r\n")
    p.write_bytes(b"#!/bin/sh\r\n" + hand.encode() + p.read_bytes()[len("#!/bin/sh\n"):])
    assert b"echo reminder-b\r\n" in p.read_bytes()
    text = hook.install(str(repo), "pkg", "golden.json").read_bytes()
    assert hand.encode() in text, "the CRLF bytes the installer did not write were translated away"
    assert hook.install(str(repo), "pkg", "golden.json").read_bytes() == text
    guard = text[text.rindex(hook.MARKER.encode()):]       # the block's own lines, as the file holds them
    assert b"\r\n" not in guard, ("the guard block was written in the hook's own ending, so the manual's 'its own "
                                  "block it writes with LF endings' is false and the file is not mixed")
    assert guard.endswith(b"exit 0\n"), "the block does not close on an LF line"


def test_a_byte_that_is_not_utf8_comes_back_as_u_fffd(tmp_path):
    """The manual's other sentence, measured: the hook is decoded to text and written back as text, so a byte that is
    not valid UTF-8 cannot survive a re-install — it comes back as U+FFFD, the three bytes `EF BF BD`. A Latin-1 hook
    is not exotic (an older editor on a Windows machine writes one), and this test is what keeps the sentence true: an
    installer that learns to keep such a byte takes the sentence with it."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    p.write_bytes(b"#!/bin/sh\r\necho caf\xe9\r\n" + p.read_bytes()[len("#!/bin/sh\n"):])
    hook.install(str(repo), "pkg", "golden.json")
    kept = p.read_bytes()
    assert b"echo caf\xef\xbf\xbd\r\n" in kept, "the manual says such a byte comes back as U+FFFD; it did not"
    assert b"echo caf\xe9" not in kept, \
        "the byte the manual says does not survive came through, so the sentence is false"


def test_an_unreadable_hook_is_refused_not_raised(tmp_path, capsys):
    """A hook the installer cannot read used to end the install in a raw `PermissionError` out of `main`: no file
    named, nothing said of what was left alone. It is refused, and the file is untouched."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    whole = p.read_bytes()
    p.chmod(0o000)
    try:
        with pytest.raises(hook.HookRefused, match="cannot be read"):
            hook._read_hook(p)
        assert hook.main(["install", "--repo", str(repo), "--pkg", "pkg", "--store", "golden.json"]) == 2
        out = capsys.readouterr().out
        assert out.startswith("refused: ") and "cannot be read" in out and "PermissionError" in out, out
        assert hook.main(["uninstall", "--repo", str(repo)]) == 2
        out = capsys.readouterr().out
        assert out.startswith("refused: ") and "cannot be read" in out, out
    finally:
        p.chmod(0o644)
    assert p.read_bytes() == whole


def test_an_unreadable_hook_position_is_refused_even_for_a_directory(tmp_path, capsys):
    """The same refusal where the hook path is not a file at all: whichever way the read fails, it is a refusal that
    names the path, never an `OSError` out of `main` (this shape needs no permission bits, so it holds for any user)."""
    repo = _repo(tmp_path, FIXED)
    p = hook.hook_path(str(repo))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.mkdir()
    assert hook.main(["install", "--repo", str(repo), "--pkg", "pkg", "--store", "golden.json"]) == 2
    out = capsys.readouterr().out
    assert out.startswith("refused: ") and "cannot be read" in out, out
    assert hook.main(["uninstall", "--repo", str(repo)]) == 2
    assert p.is_dir()


def test_an_unwritable_hook_directory_is_refused_not_raised(tmp_path, capsys):
    """The write is refused the same way the read is: the same class of error, with the path in the message."""
    repo = _repo(tmp_path, FIXED)
    hooks = hook.hook_path(str(repo)).parent
    hooks.mkdir(parents=True, exist_ok=True)
    hooks.chmod(0o500)
    try:
        with pytest.raises(hook.HookRefused, match="cannot be written"):
            hook._write_hook(hooks / "post-commit", "#!/bin/sh\n")
        assert hook.main(["install", "--repo", str(repo), "--pkg", "pkg", "--store", "golden.json"]) == 2
    finally:
        hooks.chmod(0o755)
    out = capsys.readouterr().out
    assert out.startswith("refused: ") and "cannot be written" in out, out
    assert not (hooks / "post-commit").exists()


def test_install_refuses_a_hook_that_would_strand_the_block(tmp_path):
    """An `exit 0` in the middle of a hook, with commands of the hook's own under it, leaves the block nowhere to go:
    below that line it is installed and never runs, and above it is above somebody else's commands. Refused, and the
    file untouched -- the same invariant the tests assert across every line above the block."""
    repo = _repo(tmp_path, FIXED)
    p = hook.install(str(repo), "pkg", "golden.json")
    block = hook.guard_block(str(Path(repo).resolve()), "pkg", "golden.json", sys.executable)
    text = "#!/bin/sh\n" + FOREIGN + "exit 0\necho after the exit\n" + block
    p.write_text(text)
    with pytest.raises(hook.HookRefused, match="ends the shell above where the guard block goes"):
        hook.install(str(repo), "pkg", "golden.json")
    assert p.read_text() == text


def test_every_mutation_that_drops_a_foreign_block_fails_the_preserve_test(tmp_path):
    """The executable break-verification list: the rows live in ``guard_install_mutations.py`` and are measured
    here, over that module's own fixtures, so the table cannot become prose again."""
    fixtures = {"root": tmp_path / "measure"}
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures)
    assert [v.row.name for v in verdicts] == ["install-rewrites-the-file", "block-lands-under-an-exit",
                                              "stale-block-left-behind", "uninstall-deletes-the-file",
                                              "marker-text-is-the-identity", "ownership-by-marker-substring",
                                              "unreadable-hook-raises", "crlf-translated-away",
                                              "stranding-not-refused", "block-written-in-the-hook-ending"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)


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
    assert "has no parent: nothing to compare" in hook.run(str(repo), "pkg", "golden.json", first).read_text()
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
