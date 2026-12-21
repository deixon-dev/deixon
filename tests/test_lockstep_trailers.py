"""Direct unit tests for the CI lockstep trailer script (tools/dev/check_lockstep_trailers.py).

The script is a landing-time backstop: every commit in ``since..until`` that touches
``src/deixon_engine/`` must carry a ``Claim/Evidence:`` trailer naming a claim id that exists in
``docs/claims.md``, or ``none — reason``. Silence is the violation. Exit codes: 0 pass (including a
non-empty range whose commits touch no evidence path), 1 violations, 2 unreadable inputs or an empty
range.

The script is driven as a subprocess (``sys.executable`` + script path), exactly as CI runs it, and
over a freshly built git repository, so the exit code is the script's truth rather than an import.

The boundary asserted here is the product script's own: it checks claim *existence* only -- a trailer
must name a claim id that is a row in ``docs/claims.md`` -- not the matrix mapping of which claim
covers which evidence. The matrix-mapped half lives in the release gate outside this repository, so
these tests demand existence and do not demand a matrix.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "dev" / "check_lockstep_trailers.py"

# A fresh repository per test carries its own registry, so the fixture never depends on the real
# docs/claims.md and the one claim id it recognises is spelled here.
CLAIMS_TEXT = (
    "# fixture claims registry\n"
    "\n"
    "| id | wording |\n"
    "|---|---|\n"
    "| C-FIXTURE-1 | a claim that exists in the fixture registry |\n"
)

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
       "HOME": "/tmp"}


def _base_repo(tmp_path: Path) -> Path:
    """A git repository with a claim registry and one evidence-path file, committed at ``base``."""
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "claims.md").write_text(CLAIMS_TEXT, encoding="utf-8")
    (repo / "src" / "deixon_engine").mkdir(parents=True)
    (repo / "src" / "deixon_engine" / "engine.py").write_text("def base():\n    return 1\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base"], check=True, env=ENV)
    return repo


def _sha(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


def _commit(repo: Path, subject: str, body: str | None = None) -> None:
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    args = ["git", "-C", str(repo), "commit", "-q", "-m", subject]
    if body is not None:
        args += ["-m", body]
    subprocess.run(args, check=True, capture_output=True, text=True, env=ENV)


def _evidence_repo(tmp_path: Path, subject: str, body: str | None = None) -> tuple[Path, str]:
    """A base repository plus one commit that touches ``src/deixon_engine/``, with ``body`` as its
    trailer (or none). Returns the repository and the base sha, so ``base..HEAD`` is that one commit."""
    repo = _base_repo(tmp_path)
    since = _sha(repo)
    (repo / "src" / "deixon_engine" / "engine.py").write_text("def changed():\n    return 2\n")
    _commit(repo, subject, body)
    return repo, since


def _docs_repo(tmp_path: Path) -> tuple[Path, str]:
    """A base repository plus one wording-only commit outside ``src/deixon_engine/``."""
    repo = _base_repo(tmp_path)
    since = _sha(repo)
    (repo / "README.md").write_text("wording only\n")
    _commit(repo, "docs only")
    return repo, since


def _run(repo: Path, since: str, until: str = "HEAD", claims: str = "docs/claims.md",
         script: Path = SCRIPT) -> subprocess.CompletedProcess:
    """Run the script over ``repo`` the way CI does: as a subprocess, with the repo as its cwd."""
    return subprocess.run(
        [sys.executable, str(script), "--since", since, "--until", until, "--claims", claims],
        cwd=str(repo), capture_output=True, text=True)


# ----------------------------------------------------------------------------------- the behaviours

def test_an_evidence_commit_with_a_valid_claim_trailer_passes(tmp_path):
    repo, since = _evidence_repo(tmp_path, "add a valid claim", "Claim/Evidence: C-FIXTURE-1")
    r = _run(repo, since)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 violation(s)" in r.stdout
    assert "exit 0" in r.stdout


def test_an_evidence_commit_with_none_and_a_reason_passes(tmp_path):
    repo, since = _evidence_repo(tmp_path, "no claim yet", "Claim/Evidence: none — reason")
    r = _run(repo, since)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 violation(s)" in r.stdout


def test_an_evidence_commit_with_no_trailer_is_a_violation(tmp_path):
    repo, since = _evidence_repo(tmp_path, "silent evidence change")
    r = _run(repo, since)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "carries no Claim/Evidence trailer" in r.stdout
    assert "silent evidence change" in r.stdout          # the report names the commit's subject ...
    assert _sha(repo)[:12] in r.stdout                   # ... and its sha prefix


def test_none_without_a_reason_is_a_violation(tmp_path):
    repo, since = _evidence_repo(tmp_path, "bare none", "Claim/Evidence: none")
    r = _run(repo, since)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Claim/Evidence says none with no reason" in r.stdout


def test_a_trailer_naming_an_unknown_claim_is_a_violation(tmp_path):
    repo, since = _evidence_repo(tmp_path, "unknown claim", "Claim/Evidence: C-UNKNOWN-9")
    r = _run(repo, since)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "names C-UNKNOWN-9, which is not a row in docs/claims.md" in r.stdout


def test_a_docs_only_commit_passes_with_zero_evidence(tmp_path):
    repo, since = _docs_repo(tmp_path)
    r = _run(repo, since)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 evidence-affecting commits in a non-empty range — pass" in r.stdout


def test_an_empty_range_is_an_input_error(tmp_path):
    repo = _base_repo(tmp_path)
    since = _sha(repo)
    r = _run(repo, since, until=since)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "no commits in" in r.stdout
    assert "the range is empty" in r.stdout
    assert "exit 2" in r.stdout


def test_a_missing_claims_file_is_an_input_error(tmp_path):
    repo, since = _evidence_repo(tmp_path, "valid but unreadable registry", "Claim/Evidence: C-FIXTURE-1")
    r = _run(repo, since, claims="docs/missing.md")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "cannot read claims registry docs/missing.md" in r.stdout
    assert "exit 2" in r.stdout


# --------------------------------------------------------------------------------- the replay (Rule 12)

#: The shape each mutation row drives, built by the same helpers the behaviour tests use, so a row
#: cannot drift from the case it claims to cover.
REPLAY = {
    "no-trailer": lambda tmp_path: _evidence_repo(tmp_path, "silent evidence change"),
    "none-without-reason": lambda tmp_path: _evidence_repo(tmp_path, "bare none", "Claim/Evidence: none"),
    "unknown-claim-id": lambda tmp_path: _evidence_repo(tmp_path, "unknown claim",
                                                        "Claim/Evidence: C-UNKNOWN-9"),
}

#: Each row disables one line of the script and names the behaviour it must redden: the healthy script
#: reports the planted commit (exit 1) and, with that line gone, the same commit passes (exit 0), so
#: the line is load-bearing rather than prose.
MUTATIONS = {
    # a missing trailer read as an ordinary evidence commit: the report's silence is the whole violation.
    "trailer-requirement-neutered": (
        "if not values:",
        "if False:   # mutation: a missing trailer is not reported",
        "no-trailer",
    ),
    # a `none` with no reason accepted as a reason: the missing-reason check is dropped.
    "none-reason-neutered": (
        'if not (match.group("reason") or "").strip():',
        'if False:   # mutation: a `none` with no reason is not reported',
        "none-without-reason",
    ),
    # an unknown claim id accepted as existing: the existence check is dropped. The replacement is
    # comment-free because the clause sits inside the same line as the comprehension's closing `]`,
    # and a trailing comment would swallow it into a syntax error rather than a mutant.
    "unknown-id-neutered": (
        "if cid not in claims",
        "if False",
        "unknown-claim-id",
    ),
}


def _mutant(tmp_path: Path, needle: str, replacement: str) -> Path:
    """A copy of the script with one line disabled, runnable as a subprocess on the same fixtures."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    path = tmp_path / "check_lockstep_trailers_mutant.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    return path


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_reddens_the_behaviour_it_names(name, tmp_path):
    """The line is load-bearing: the healthy script reports the planted commit, and with that line
    gone the same commit passes."""
    needle, replacement, fixture = MUTATIONS[name]
    repo, since = REPLAY[fixture](tmp_path)
    healthy = _run(repo, since)
    assert healthy.returncode == 1, f"{fixture} is not reported as the fault it is: {healthy.stdout}"
    mutant = _run(repo, since, script=_mutant(tmp_path, needle, replacement))
    assert mutant.returncode == 0, \
        f"{name}: with {needle!r} disabled the shape still passes, so the mutation is not the trap"
