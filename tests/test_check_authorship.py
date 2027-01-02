"""Direct tests for the CI authorship script (tools/dev/check_authorship.py).

The script is the authorship backstop: no commit in ``since..until`` carries an agent-pattern author or
committer. Exit codes: 0 clean, 1 violations, 2 unreadable inputs or an empty range (the CI checker
convention — deliberately different from gov authorship.py range's empty-range pass; C10).

The pattern table is driven from the shared fixture ``tests/fixtures/authorship_verdicts.txt`` — the same
rows the gov suite drives — so the copied table cannot drift from the one home silently. Live behaviour
(exit codes, FAIL lines) runs the script as a subprocess, exactly as CI runs it, over freshly built git
repositories. The fixture also supplies the test's own agent and owner identities, so this file carries no
email literal the leak gates would refuse.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "dev" / "check_authorship.py"
FIXTURE = ROOT / "tests" / "fixtures" / "authorship_verdicts.txt"

sys.path.insert(0, str(ROOT / "tools" / "dev"))
import check_authorship as ca  # noqa: E402  (the table; live behaviour below runs the script as CI does)


def load_rows():
    """(verdict_rows, exit_rows) of the shared fixture both suites drive."""
    verdicts, exits = [], []
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        kind, _, rest = line.partition("|")
        if kind == "exit":
            exits.append(tuple(rest.split("|")))
        else:
            name, _, email = rest.partition("|")
            verdicts.append((name, email, kind == "refuse"))
    return verdicts, exits


VERDICTS, EXITS = load_rows()
AGENT = next((n, e) for n, e, r in VERDICTS if r)
OWNER = next((n, e) for n, e, r in VERDICTS if n == "Ashit Patel" and not r and "noreply" in e)


def test_the_table_judges_every_shared_row():
    assert VERDICTS, "the shared fixture carries no verdict rows"
    for name, email, refused in VERDICTS:
        assert ca.identity_refused(name, email) is refused, f"{name} <{email}>"


def test_the_fixture_encodes_both_empty_range_exits():
    by = {(checker, case): code for checker, case, code in EXITS}
    assert by[("gov-range", "empty")] == "0" and by[("ci-checker", "empty")] == "2"


def git(repo, *a, env):
    return subprocess.run(["git", "-C", str(repo), *a], check=True,
                          capture_output=True, text=True, env=env)


def commit_as(repo, env, name, email, msg="c"):
    e = dict(env, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email,
             GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email)
    (repo / "f.txt").write_text(msg + "\n", encoding="utf-8")
    git(repo, "add", "-A", env=e)
    git(repo, "commit", "-qm", msg, env=e)
    return git(repo, "rev-parse", "HEAD", env=e).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_AUTHOR_NAME", raising=False)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL", raising=False)
    monkeypatch.delenv("GIT_COMMITTER_NAME", raising=False)
    monkeypatch.delenv("GIT_COMMITTER_EMAIL", raising=False)
    r = tmp_path / "repo"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True, env=env)
    base = commit_as(r, env, *OWNER, msg="base")
    return r, env, base


def run(repo, *a):
    return subprocess.run([sys.executable, str(SCRIPT), *a], cwd=str(repo),
                          capture_output=True, text=True)


def test_an_agent_authored_commit_is_exit_1_with_fail(repo):
    r, env, base = repo
    agent = commit_as(r, env, *AGENT, msg="agent")
    p = run(r, "--since", base, "--until", "HEAD")
    assert p.returncode == 1, p.stdout + p.stderr
    assert "FAIL" in p.stdout and agent[:12] in p.stdout and "agent-pattern author" in p.stdout


def test_a_committer_only_violation_is_exit_1(repo):
    r, env, base = repo
    e = dict(env, GIT_AUTHOR_NAME=OWNER[0], GIT_AUTHOR_EMAIL=OWNER[1],
             GIT_COMMITTER_NAME=AGENT[0], GIT_COMMITTER_EMAIL=AGENT[1])
    (r / "f.txt").write_text("mixed\n", encoding="utf-8")
    git(r, "add", "-A", env=e)
    git(r, "commit", "-qm", "mixed", env=e)
    p = run(r, "--since", base, "--until", "HEAD")
    assert p.returncode == 1 and "agent-pattern committer" in p.stdout


def test_an_owner_only_range_is_exit_0(repo):
    r, env, base = repo
    commit_as(r, env, *OWNER, msg="owner")
    p = run(r, "--since", base, "--until", "HEAD")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "exit 0" in p.stdout


def test_an_empty_range_is_exit_2(repo):
    r, env, base = repo
    p = run(r, "--since", base, "--until", base)
    assert p.returncode == 2 and "the range is empty" in p.stdout


def test_an_unreadable_range_is_exit_2(repo):
    r, env, base = repo
    p = run(r, "--since", "0" * 40, "--until", "HEAD")
    assert p.returncode == 2 and "cannot read the commit range" in p.stdout
