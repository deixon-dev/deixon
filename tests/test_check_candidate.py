"""The pre-build candidate check: a frozen candidate already names the release, in tree and history.

`tools/release/check_candidate.py` runs at freeze, before any cut attempt or trial spend. It
reads two version sources at the candidate (S1 ``pyproject.toml`` ``[project] version``, S2
``src/deixon_engine/__init__.py`` ``__version__``) plus the bump commit that transitioned main
to the release, and refuses unless the candidate's tree names the intended version and descends
from that bump. Every refusal exits 2 with one ``refused:`` line per failing precondition; a
pass exits 0 with one ``pass:`` line.

All cases build synthetic git repos under ``tmp_path``, so they are fast, hermetic, and
exercise the shipped ``refusal_lines()`` + ``main()`` path (no network, no real build).
"""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "release" / "check_candidate.py"

S1 = "pyproject.toml"
S2 = "src/deixon_engine/__init__.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_candidate_tool", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_candidate = _load()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def _init(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    return repo


def _write(repo: Path, rel: str, content: str) -> None:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _short(repo: Path, sha: str) -> str:
    return _git(repo, "rev-parse", "--short=12", sha).stdout.strip()


def _pyproject(version: str) -> str:
    return f'[project]\nname = "x"\nversion = "{version}"\n'


def _init_py(version: str) -> str:
    return f'__version__ = "{version}"\n'


def _both(repo: Path, version: str) -> None:
    _write(repo, S1, _pyproject(version))
    _write(repo, S2, _init_py(version))


def _main(repo: Path, commit: str, expect: str, bump: str) -> int:
    return check_candidate.main(["--repo", str(repo), "--commit", commit,
                                 "--expect-version", expect, "--bump", bump])


def test_eligible_candidate_passes(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _write(repo, "README.md", "an unrelated file\n")
    cand = _commit(repo, "child")

    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == []
    assert _main(repo, cand, "9.9.9", bump) == 0
    cand12, bump12 = _short(repo, cand), _short(repo, bump)
    assert capsys.readouterr().out.strip() == (
        f"pass: {cand12} is eligible for 9.9.9 (S1+S2 name it, descends from {bump12})")


def test_pre_bump_candidate_refuses_both_sources(tmp_path, capsys):
    """The 0.8.0 shape: the candidate predates the bump, so both sources name the old version."""
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    cand = _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")

    cand12, bump12 = _short(repo, cand), _short(repo, bump)
    expected = [
        "stamp-split: the candidate tree names 9.9.8 in pyproject.toml and this release is 9.9.9",
        "stamp-split: the candidate tree names 9.9.8 in src/deixon_engine/__init__.py "
        "and this release is 9.9.9",
        f"predates-bump: {cand12} does not descend from the 9.9.9 version bump {bump12}",
    ]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [f"refused: {line}" for line in expected]


def test_split_stamp_names_only_the_offender(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    # S1 bumped, S2 forgotten: only the __init__.py line.
    _write(repo, S1, _pyproject("9.9.9"))
    _write(repo, S2, _init_py("9.9.8"))
    cand = _commit(repo, "split")
    expected = ["stamp-split: the candidate tree names 9.9.8 in src/deixon_engine/__init__.py "
                "and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"
    # Mirror: S1 forgotten, S2 bumped.
    _write(repo, S1, _pyproject("9.9.8"))
    _write(repo, S2, _init_py("9.9.9"))
    mirror = _commit(repo, "mirror")
    mexpected = ["stamp-split: the candidate tree names 9.9.8 in pyproject.toml "
                 "and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), mirror, "9.9.9", bump) == mexpected
    assert _main(repo, mirror, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {mexpected[0]}"


def test_absent_source_is_ineligible(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    # Candidate tree lacks S2.
    (repo / S2).unlink()
    _write(repo, S1, _pyproject("9.9.9"))
    cand = _commit(repo, "no-s2")
    expected = ["stamp-split: the candidate tree names absent in src/deixon_engine/__init__.py "
                "and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"
    # S1 is [project]-less TOML.
    _write(repo, S1, '[build-system]\nrequires = ["setuptools"]\n')
    _write(repo, S2, _init_py("9.9.9"))
    cand2 = _commit(repo, "projectless")
    expected2 = ["stamp-split: the candidate tree names absent in pyproject.toml "
                 "and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), cand2, "9.9.9", bump) == expected2
    assert _main(repo, cand2, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected2[0]}"


def test_wrong_bump_sha_refuses_as_not_a_bump(tmp_path, capsys):
    """A random ancestor as --bump refuses even though ancestry would pass (no vacuous pass)."""
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    old = _commit(repo, "before")
    _both(repo, "9.9.9")
    _commit(repo, "bump")
    _write(repo, "README.md", "child\n")
    cand = _commit(repo, "child")

    old12 = _short(repo, old)
    expected = [
        f"not-a-bump: {old12} names 9.9.8 in pyproject.toml and is no 9.9.9 version bump",
        f"not-a-bump: {old12} names 9.9.8 in src/deixon_engine/__init__.py "
        f"and is no 9.9.9 version bump",
    ]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", old) == expected
    assert _main(repo, cand, "9.9.9", old) == 2
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [f"refused: {line}" for line in expected]


def test_unrelated_candidate_refuses_ancestry_only(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    base = _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _git(repo, "checkout", "-qb", "side", base)
    _both(repo, "9.9.9")
    side = _commit(repo, "hand-carry")
    _git(repo, "checkout", "-q", "main")

    side12, bump12 = _short(repo, side), _short(repo, bump)
    expected = [f"predates-bump: {side12} does not descend from the 9.9.9 version bump {bump12}"]
    assert check_candidate.refusal_lines(str(repo), side, "9.9.9", bump) == expected
    assert _main(repo, side, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"


def test_unresolvable_sha_refuses(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    dead = "deadbeef" * 5

    expected = [f"unresolvable: {dead} names no commit in {repo}"]
    assert check_candidate.refusal_lines(str(repo), dead, "9.9.9", bump) == expected
    assert _main(repo, dead, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"


def test_exact_compare_rejects_prefix(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _write(repo, "README.md", "child\n")
    cand = _commit(repo, "child")

    # Tree names 9.9.9, expected 9.9.90: exact compare refuses (no prefix match).
    lines = check_candidate.refusal_lines(str(repo), cand, "9.9.90", bump)
    assert _main(repo, cand, "9.9.90", bump) == 2
    capsys.readouterr()
    assert any("stamp-split:" in line and "pyproject.toml" in line for line in lines)
    assert any("stamp-split:" in line and "__init__.py" in line for line in lines)
    assert any("not-a-bump:" in line for line in lines)
    # Mirror: tree names 9.9.90, expected 9.9.9.
    repo2 = _init(tmp_path / "repo2")
    _both(repo2, "9.9.8")
    _commit(repo2, "before")
    _both(repo2, "9.9.90")
    bump2 = _commit(repo2, "bump")
    _write(repo2, "README.md", "child\n")
    cand2 = _commit(repo2, "child")
    lines2 = check_candidate.refusal_lines(str(repo2), cand2, "9.9.9", bump2)
    assert _main(repo2, cand2, "9.9.9", bump2) == 2
    capsys.readouterr()
    assert any("stamp-split:" in line for line in lines2)
    assert any("not-a-bump:" in line for line in lines2)


def test_nonliteral_version_is_unparseable(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _write(repo, S1, _pyproject("9.9.9"))
    _write(repo, S2, '__version__ = "9.9." + "9"\n')
    cand = _commit(repo, "dynamic")

    expected = ["stamp-split: the candidate tree names unparseable in "
                "src/deixon_engine/__init__.py and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"


def test_bump_naming_parent_refuses_as_not_a_transition(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _write(repo, "P.txt", "post-bump\n")
    post = _commit(repo, "post")
    _write(repo, "C.txt", "child\n")
    cand = _commit(repo, "child")

    post12, bump12 = _short(repo, post), _short(repo, bump)
    expected = [
        f"not-a-transition: {post12} is no transition to 9.9.9 "
        f"(first parent {bump12} already names 9.9.9 in pyproject.toml)",
        f"not-a-transition: {post12} is no transition to 9.9.9 "
        f"(first parent {bump12} already names 9.9.9 in src/deixon_engine/__init__.py)",
    ]
    # --bump names the post-bump commit, candidate is its child.
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", post) == expected
    assert _main(repo, cand, "9.9.9", post) == 2
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [f"refused: {line}" for line in expected]
    # --bump-is-the-candidate: the FM pastes the candidate sha as --bump.
    assert check_candidate.refusal_lines(str(repo), post, "9.9.9", post) == expected
    assert _main(repo, post, "9.9.9", post) == 2
    out2 = capsys.readouterr().out.strip().splitlines()
    assert out2 == [f"refused: {line}" for line in expected]


def test_candidate_is_bump_passes(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")

    bump12 = _short(repo, bump)
    assert check_candidate.refusal_lines(str(repo), bump, "9.9.9", bump) == []
    assert _main(repo, bump, "9.9.9", bump) == 0
    assert capsys.readouterr().out.strip() == (
        f"pass: {bump12} is eligible for 9.9.9 (S1+S2 name it, descends from {bump12})")
    # Root-bump variant: the bump is a root commit, so the transition step passes.
    root_repo = _init(tmp_path / "root")
    _both(root_repo, "9.9.9")
    root = _commit(root_repo, "root-bump")
    root12 = _short(root_repo, root)
    assert check_candidate.refusal_lines(str(root_repo), root, "9.9.9", root) == []
    assert _main(root_repo, root, "9.9.9", root) == 0
    assert capsys.readouterr().out.strip() == (
        f"pass: {root12} is eligible for 9.9.9 (S1+S2 name it, descends from {root12})")
    # And a child of that root is eligible too.
    _write(root_repo, "C.txt", "child\n")
    child = _commit(root_repo, "child")
    child12 = _short(root_repo, child)
    assert check_candidate.refusal_lines(str(root_repo), child, "9.9.9", root) == []
    assert _main(root_repo, child, "9.9.9", root) == 0
    assert capsys.readouterr().out.strip() == (
        f"pass: {child12} is eligible for 9.9.9 (S1+S2 name it, descends from {root12})")


def test_shallow_clone_refuses(tmp_path, capsys):
    src = _init(tmp_path / "src")
    _both(src, "9.9.8")
    _commit(src, "before")
    _both(src, "9.9.9")
    _commit(src, "bump")
    dst = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{src}", str(dst)],
                   capture_output=True, text=True, check=True)
    tip = _git(dst, "rev-parse", "HEAD").stdout.strip()
    assert _git(dst, "rev-parse", "--is-shallow-repository").stdout.strip() == "true"

    expected = [f"shallow: {dst} is a shallow clone, so the ancestry check would be unreliable "
                f"(re-clone without --depth, cf. evals repo evals/release/PRE-TAG.md F5)"]
    assert check_candidate.refusal_lines(str(dst), tip, "9.9.9", tip) == expected
    assert _main(dst, tip, "9.9.9", tip) == 2
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [f"refused: {expected[0]}"]  # no later step runs


def test_unresolvable_bump_and_first_offender_order(tmp_path, capsys):
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    dead_bump = "b" * 40
    dead_commit = "c" * 40

    # Unresolvable --bump alone names the bump sha.
    expected = [f"unresolvable: {dead_bump} names no commit in {repo}"]
    assert check_candidate.refusal_lines(str(repo), bump, "9.9.9", dead_bump) == expected
    assert _main(repo, bump, "9.9.9", dead_bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"
    # Both shas unresolvable: only the --commit line (first-offender order).
    expected2 = [f"unresolvable: {dead_commit} names no commit in {repo}"]
    assert check_candidate.refusal_lines(str(repo), dead_commit, "9.9.9", dead_bump) == expected2
    assert _main(repo, dead_commit, "9.9.9", dead_bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected2[0]}"


def test_bump_blob_absent_or_unparseable(tmp_path, capsys):
    # Bump tree lacks S2.
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    (repo / S2).unlink()
    _write(repo, S1, _pyproject("9.9.9"))
    bump = _commit(repo, "bump-no-s2")
    _both(repo, "9.9.9")
    cand = _commit(repo, "child")
    bump12 = _short(repo, bump)
    expected = [f"not-a-bump: {bump12} names absent in src/deixon_engine/__init__.py "
                f"and is no 9.9.9 version bump"]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"
    # Bump S1 is [project]-less TOML.
    repo2 = _init(tmp_path / "repo2")
    _both(repo2, "9.9.8")
    _commit(repo2, "before")
    _write(repo2, S1, '[build-system]\nrequires = ["setuptools"]\n')
    _write(repo2, S2, _init_py("9.9.9"))
    bump2 = _commit(repo2, "bump-projectless")
    _both(repo2, "9.9.9")
    cand2 = _commit(repo2, "child")
    bump212 = _short(repo2, bump2)
    expected2 = [f"not-a-bump: {bump212} names absent in pyproject.toml "
                 f"and is no 9.9.9 version bump"]
    assert check_candidate.refusal_lines(str(repo2), cand2, "9.9.9", bump2) == expected2
    assert _main(repo2, cand2, "9.9.9", bump2) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected2[0]}"


@pytest.mark.parametrize("rel,content,token", [
    (S1, '[build-system]\nrequires = ["setuptools"]\n', "absent"),
    (S2, "x = 1\n", "absent"),
    (S2, '__version__ = "9.9." + "9"\n', "unparseable"),
    (S1, "[[[\n", "unparseable"),
    (S2, "def broken(:\n", "unparseable"),
])
def test_actual_token_subcases(tmp_path, capsys, rel, content, token):
    """Each <actual> token on both message paths: the candidate side and the bump side."""
    # Candidate side: good bump, bad candidate.
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _both(repo, "9.9.9")
    _write(repo, rel, content)
    cand = _commit(repo, "bad-candidate")
    expected = [f"stamp-split: the candidate tree names {token} in {rel} "
                f"and this release is 9.9.9"]
    assert check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump) == expected
    assert _main(repo, cand, "9.9.9", bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected[0]}"
    # Bump side: bad bump, good candidate.
    repo2 = _init(tmp_path / "repo2")
    _both(repo2, "9.9.8")
    _commit(repo2, "before")
    _both(repo2, "9.9.9")
    _write(repo2, rel, content)
    bad_bump = _commit(repo2, "bad-bump")
    _both(repo2, "9.9.9")
    cand2 = _commit(repo2, "child")
    bad12 = _short(repo2, bad_bump)
    expected2 = [f"not-a-bump: {bad12} names {token} in {rel} and is no 9.9.9 version bump"]
    assert check_candidate.refusal_lines(str(repo2), cand2, "9.9.9", bad_bump) == expected2
    assert _main(repo2, cand2, "9.9.9", bad_bump) == 2
    assert capsys.readouterr().out.strip() == f"refused: {expected2[0]}"


def test_git_failures_refuse_as_git_error(tmp_path, capsys, monkeypatch):
    good = "e" * 40
    # --repo /nonexistent.
    lines = check_candidate.refusal_lines("/nonexistent", good, "9.9.9", good)
    assert len(lines) == 1 and lines[0].startswith("git-error: resolve failed: ")
    assert check_candidate.main(["--repo", "/nonexistent", "--commit", good,
                                 "--expect-version", "9.9.9", "--bump", good]) == 2
    captured = capsys.readouterr()
    assert captured.out.startswith("refused: git-error: resolve failed: ")
    assert "Traceback" not in captured.out + captured.err
    # Non-repo directory.
    plain = tmp_path / "plain"
    plain.mkdir()
    lines2 = check_candidate.refusal_lines(str(plain), good, "9.9.9", good)
    assert len(lines2) == 1 and lines2[0].startswith("git-error: resolve failed: ")
    assert "not a git repository" in lines2[0]
    assert check_candidate.main(["--repo", str(plain), "--commit", good,
                                 "--expect-version", "9.9.9", "--bump", good]) == 2
    captured2 = capsys.readouterr()
    assert captured2.out.startswith("refused: git-error: resolve failed: ")
    assert "Traceback" not in captured2.out + captured2.err
    # Missing-object read is a git-error: delete the candidate's S1 blob (kept distinct from
    # the bump's by a comment, so the bump reads still pass).
    repo = _init(tmp_path / "repo")
    _both(repo, "9.9.8")
    _commit(repo, "before")
    _both(repo, "9.9.9")
    bump = _commit(repo, "bump")
    _write(repo, S1, _pyproject("9.9.9") + "# child comment\n")
    _write(repo, S2, _init_py("9.9.9"))
    cand = _commit(repo, "child")
    blob = _git(repo, "rev-parse", f"{cand}:{S1}").stdout.strip()
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    cand12 = _short(repo, cand)
    lines3 = check_candidate.refusal_lines(str(repo), cand, "9.9.9", bump)
    assert len(lines3) == 1
    assert lines3[0].startswith(f"git-error: read {cand12}:{S1} failed: ")
    assert _main(repo, cand, "9.9.9", bump) == 2
    captured3 = capsys.readouterr()
    assert captured3.out.startswith(f"refused: git-error: read {cand12}:{S1} failed: ")
    assert "Traceback" not in captured3.out + captured3.err
    # Missing-path read is absent, not a git-error (the C4/C5 boundary).
    repo4 = _init(tmp_path / "repo4")
    _both(repo4, "9.9.8")
    _commit(repo4, "before")
    _both(repo4, "9.9.9")
    bump4 = _commit(repo4, "bump")
    (repo4 / S2).unlink()
    _write(repo4, S1, _pyproject("9.9.9"))
    cand4 = _commit(repo4, "no-s2")
    lines4 = check_candidate.refusal_lines(str(repo4), cand4, "9.9.9", bump4)
    assert len(lines4) == 1 and "names absent in" in lines4[0]
    assert "git-error" not in lines4[0]
    # Every git invocation carries GIT_NO_LAZY_FETCH=1.
    seen: list[str | None] = []
    real_run = subprocess.run

    def _spy(*args, **kwargs):
        if args and args[0] and args[0][0] == "git":
            seen.append((kwargs.get("env") or {}).get("GIT_NO_LAZY_FETCH"))
        return real_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _spy)
    repo5 = _init(tmp_path / "repo5")
    _both(repo5, "9.9.8")
    _commit(repo5, "before")
    _both(repo5, "9.9.9")
    bump5 = _commit(repo5, "bump")
    _write(repo5, "C.txt", "child\n")
    cand5 = _commit(repo5, "child")
    seen.clear()
    assert check_candidate.refusal_lines(str(repo5), cand5, "9.9.9", bump5) == []
    assert seen, "no git invocations were observed"
    assert all(value == "1" for value in seen)
