#!/usr/bin/env python3
"""The pre-build candidate-eligibility check: the frozen candidate already names the release.

    check_candidate.py --repo <tool-clone> --commit <candidate-sha>
        --expect-version <x.y.z> --bump <bump-sha>

Read-only: it reads blobs by ref, never checks out, never builds, never writes. All four
arguments are required. ``--expect-version`` is the release being frozen, ``--bump`` the single
version-bump commit by which main acquired that version (the merge commit when the bump lands
via merge). Both come from the release plan, never discovered: the tree cannot know the intent.

Each of the following is a refusal, printed as its own line, and any refusal exits 2:

``unresolvable``      a named sha names no commit in the repo (first offender: ``--commit``, then ``--bump``);
``shallow``           the repo is a shallow clone, so the ancestry check would be unreliable;
``not-a-bump``        the named bump commit's tree does not name the expected version in a source;
``not-a-transition``  the named bump commit is no transition to the version (its first parent
                      already names it in a source);
``stamp-split``       the candidate tree names another version (or nothing parseable) in a source;
``predates-bump``     the candidate does not descend from the bump commit;
``git-error``         a git invocation itself failed (bad repo, missing objects).

Steps 1-2 gate: the first failing gate step returns immediately with only its line(s). Steps
3-6 collect: all run, one line per failing precondition in check order. Success prints one pass
line and exits 0. Every git invocation runs with ``GIT_NO_LAZY_FETCH=1``, so a partial clone
cannot silently fetch over the network.
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
import tomllib

#: The two version sources, in check order. S1 stamps the wheel filename and METADATA Version;
#: S2 stamps the engine-reported and recorded version. Both parsed, never regexed or imported.
S1_PATH = "pyproject.toml"
S2_PATH = "src/deixon_engine/__init__.py"


class GitError(Exception):
    """A git invocation itself failed. Carries the refusal line's operation and detail."""

    def __init__(self, op: str, detail: str):
        self.op = op
        self.detail = detail
        super().__init__(f"git-error: {op} failed: {detail}")


def _git(repo: str, op: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run one git command in ``repo``. Spawn failures raise ``GitError``; exits never do."""
    env = dict(os.environ)
    env["GIT_NO_LAZY_FETCH"] = "1"
    try:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, env=env)
    except OSError as exc:
        first = str(exc).strip().splitlines()
        raise GitError(op, first[0] if first else "spawn failed")


def _first_line(proc: subprocess.CompletedProcess[bytes]) -> str:
    err = proc.stderr.decode("utf-8", "replace").strip()
    if err:
        return err.splitlines()[0]
    return f"exit {proc.returncode}"


def _resolve(repo: str, sha: str) -> str | None:
    """The commit ``sha`` names, or None when it names no commit. A bad repo raises ``GitError``.

    ``--quiet`` leaves stderr empty for an unresolvable sha (exit 1) while a bad repo still
    reports itself (exit 128 with a fatal), which is the boundary between the two refusals.
    """
    proc = _git(repo, "resolve", "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    if proc.returncode == 0:
        return proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    if not err:
        return None
    raise GitError("resolve", err.splitlines()[0])


def _is_shallow(repo: str) -> bool:
    """True unless the repo prints ``false``. A failed query raises ``GitError``."""
    proc = _git(repo, "shallow-check", "rev-parse", "--is-shallow-repository")
    if proc.returncode != 0:
        raise GitError("shallow-check", _first_line(proc))
    return proc.stdout.decode("utf-8", "replace").strip() != "false"


def _short(repo: str, full: str) -> str:
    """The ``--short=12`` abbrev of a resolved commit. Failures are ``resolve`` errors."""
    proc = _git(repo, "resolve", "rev-parse", "--short=12", full)
    if proc.returncode != 0:
        raise GitError("resolve", _first_line(proc))
    return proc.stdout.decode("utf-8", "replace").strip()


def _first_parent(repo: str, bump_full: str) -> str | None:
    """The bump's first parent, or None when the bump is a root commit (which passes)."""
    proc = _git(repo, "first-parent", "rev-parse", "--verify", "--quiet", f"{bump_full}^1")
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace").strip()


def _is_ancestor(repo: str, bump_full: str, commit_full: str) -> bool:
    """Whether the candidate descends from the bump (self-ancestry counts). Never a git-error."""
    proc = _git(repo, "ancestry", "merge-base", "--is-ancestor", bump_full, commit_full)
    return proc.returncode == 0


def _read_blob(repo: str, full: str, short: str, path: str) -> bytes | None:
    """The blob at ``full:path``, or None when the path is missing from that tree.

    Git reports a missing path two ways: ``does not exist in`` when the path is absent from
    the working tree too, ``exists on disk, but not in`` when the checkout holds a file the
    named tree lacks (a live checkout at the tip reading an older tree). Both mean the blob
    is missing from that tree, so both are None; every other failure is a read error. A bad
    sha can report the same sentences, but reads only run for resolved commits.
    """
    op = f"read {short}:{path}"
    proc = _git(repo, op, "show", f"{full}:{path}")
    if proc.returncode == 0:
        return proc.stdout
    err = proc.stderr.decode("utf-8", "replace").strip()
    if "does not exist in" in err or "exists on disk, but not in" in err:
        return None
    raise GitError(op, err.splitlines()[0] if err else f"exit {proc.returncode}")


def _parse_s1(blob: bytes) -> tuple[str, str | None]:
    """(actual token, parsed version or None) for ``pyproject.toml``."""
    try:
        data = tomllib.loads(blob.decode("utf-8"))
    except Exception:
        return ("unparseable", None)
    project = data.get("project")
    if not isinstance(project, dict):
        return ("absent", None)
    version = project.get("version")
    if version is None:
        return ("absent", None)
    if not isinstance(version, str):
        return ("unparseable", None)
    return (version, version)


def _parse_s2(blob: bytes) -> tuple[str, str | None]:
    """(actual token, parsed version or None) for ``__init__.py``. Last top-level wins."""
    try:
        tree = ast.parse(blob.decode("utf-8"))
    except Exception:
        return ("unparseable", None)
    found = False
    last: ast.expr | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    found = True
                    last = node.value
                    break
        elif isinstance(node, ast.AnnAssign):
            if (isinstance(node.target, ast.Name) and node.target.id == "__version__"
                    and node.value is not None):
                found = True
                last = node.value
    if not found or last is None:
        return ("absent", None)
    if isinstance(last, ast.Constant) and isinstance(last.value, str):
        return (last.value, last.value)
    return ("unparseable", None)


def _source_at(repo: str, full: str, short: str, path: str,
               parse) -> tuple[str, str | None]:
    blob = _read_blob(repo, full, short, path)
    if blob is None:
        return ("absent", None)
    return parse(blob)


def _evaluate(repo: str, commit: str, expect_version: str,
              bump: str) -> tuple[list[str], str | None, str | None]:
    """(refusal lines in check order, commit12 or None, bump12 or None).

    Gate steps return immediately; collect steps accumulate. A ``GitError`` aborts the
    remaining steps with the lines collected so far plus the git-error line.
    """
    problems: list[str] = []
    # 1. Resolve, --commit first, then --bump.
    try:
        commit_full = _resolve(repo, commit)
    except GitError as exc:
        return ([str(exc)], None, None)
    if commit_full is None:
        return ([f"unresolvable: {commit} names no commit in {repo}"], None, None)
    try:
        bump_full = _resolve(repo, bump)
    except GitError as exc:
        return ([str(exc)], None, None)
    if bump_full is None:
        return ([f"unresolvable: {bump} names no commit in {repo}"], None, None)
    # 2. Shallow.
    try:
        shallow = _is_shallow(repo)
    except GitError as exc:
        return ([str(exc)], None, None)
    if shallow:
        return ([f"shallow: {repo} is a shallow clone, so the ancestry check would be "
                 f"unreliable (re-clone without --depth, cf. evals repo "
                 f"evals/release/PRE-TAG.md F5)"], None, None)
    # Abbrevs, before the reads that name them in their error ops.
    try:
        commit12 = _short(repo, commit_full)
        bump12 = _short(repo, bump_full)
    except GitError as exc:
        return ([str(exc)], None, None)
    # 3. Bump-is-a-bump.
    try:
        bump_s1_actual, bump_s1 = _source_at(repo, bump_full, bump12, S1_PATH, _parse_s1)
        bump_s2_actual, bump_s2 = _source_at(repo, bump_full, bump12, S2_PATH, _parse_s2)
    except GitError as exc:
        return (problems + [str(exc)], commit12, bump12)
    if bump_s1 != expect_version:
        problems.append(f"not-a-bump: {bump12} names {bump_s1_actual} in {S1_PATH} "
                        f"and is no {expect_version} version bump")
    if bump_s2 != expect_version:
        problems.append(f"not-a-bump: {bump12} names {bump_s2_actual} in {S2_PATH} "
                        f"and is no {expect_version} version bump")
    # 4. Transition: the bump's first parent must not already name the version.
    try:
        parent_full = _first_parent(repo, bump_full)
    except GitError as exc:
        return (problems + [str(exc)], commit12, bump12)
    if parent_full is not None:
        try:
            parent12 = _short(repo, parent_full)
            _, parent_s1 = _source_at(repo, parent_full, parent12, S1_PATH, _parse_s1)
            _, parent_s2 = _source_at(repo, parent_full, parent12, S2_PATH, _parse_s2)
        except GitError as exc:
            return (problems + [str(exc)], commit12, bump12)
        if parent_s1 == expect_version:
            problems.append(f"not-a-transition: {bump12} is no transition to {expect_version} "
                            f"(first parent {parent12} already names {expect_version} in {S1_PATH})")
        if parent_s2 == expect_version:
            problems.append(f"not-a-transition: {bump12} is no transition to {expect_version} "
                            f"(first parent {parent12} already names {expect_version} in {S2_PATH})")
    # 5. Content.
    try:
        cand_s1_actual, cand_s1 = _source_at(repo, commit_full, commit12, S1_PATH, _parse_s1)
        cand_s2_actual, cand_s2 = _source_at(repo, commit_full, commit12, S2_PATH, _parse_s2)
    except GitError as exc:
        return (problems + [str(exc)], commit12, bump12)
    if cand_s1 != expect_version:
        problems.append(f"stamp-split: the candidate tree names {cand_s1_actual} in {S1_PATH} "
                        f"and this release is {expect_version}")
    if cand_s2 != expect_version:
        problems.append(f"stamp-split: the candidate tree names {cand_s2_actual} in {S2_PATH} "
                        f"and this release is {expect_version}")
    # 6. Ancestry.
    try:
        ancestor = _is_ancestor(repo, bump_full, commit_full)
    except GitError as exc:
        return (problems + [str(exc)], commit12, bump12)
    if not ancestor:
        problems.append(f"predates-bump: {commit12} does not descend from the {expect_version} "
                        f"version bump {bump12}")
    return (problems, commit12, bump12)


def refusal_lines(repo: str, commit: str, expect_version: str, bump: str) -> list[str]:
    """One line per failing precondition, in check order. Empty means eligible."""
    problems, _, _ = _evaluate(repo, commit, expect_version, bump)
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check a frozen candidate names the release.")
    ap.add_argument("--repo", required=True, help="a clone holding both commits (read only)")
    ap.add_argument("--commit", required=True, help="the frozen candidate commit")
    ap.add_argument("--expect-version", required=True, help="the release being frozen, without the v")
    ap.add_argument("--bump", required=True, help="the release's version-bump commit")
    args = ap.parse_args(argv)

    problems, commit12, bump12 = _evaluate(args.repo, args.commit, args.expect_version, args.bump)
    if problems:
        for problem in problems:
            print(f"refused: {problem}")
        return 2
    if commit12 is None or bump12 is None:  # unreachable: gates passed, so abbrevs exist
        print("refused: git-error: resolve failed: abbrev missing for a resolved commit")
        return 2
    print(f"pass: {commit12} is eligible for {args.expect_version} "
          f"(S1+S2 name it, descends from {bump12})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
