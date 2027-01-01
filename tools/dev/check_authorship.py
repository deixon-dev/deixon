#!/usr/bin/env python3
"""CI authorship backstop: no commit in ``since..until`` carries an agent-pattern author or committer (#1068).

The pattern table below is a copy of gov ``tools/authorship.py``'s — this checker must run with only the tool
checkout, like the lockstep checker, so it cannot import gov. A change to either reader lands with the other, or
the drift is silent: ``tests/fixtures/authorship_verdicts.txt`` carries the rows both suites drive, and each
suite fails when its table disagrees with the file.

Honest scope, stated here: on a push to main this detects after landing (the commit is already public) — the
refusal there already happened or was bypassed locally; on a pull request it is a real pre-merge refusal. That
matches how the lockstep CI step already describes itself ("the landing-time backstop this repository can run on
its own").

Exit codes:

    0  no commit in the range carries an agent-pattern author or committer
    1  violations found
    2  unreadable inputs (the commit range) or an empty commit range — the CI checker convention, deliberately
       different from ``authorship.py range``'s empty-range pass (C10)
"""
from __future__ import annotations

import argparse
import subprocess
import sys

#: Exact email hosts refused (after lowercasing and stripping one trailing dot). Copy of the gov table.
HOSTS = frozenset({
    "localhost", "local", "example", "example.com", "example.org", "example.net", "deixon.local",
})
#: Host suffixes refused: ``x.<suffix>`` — and the bare ``<suffix>`` itself. Copy of the gov table.
WILDCARDS = frozenset({
    "localhost", "local", "example", "example.com", "example.org", "example.net",
    "invalid", "test", "deixon.local",
})
#: Name prefixes refused (case-insensitive). Copy of the gov table.
PREFIXES = ("fleet-", "fm-", "bot-")


def norm_host(host: str) -> str:
    host = host.strip().lower()
    return host[:-1] if host.endswith(".") else host


def email_refused(email: str) -> bool:
    host = norm_host(email.rsplit("@", 1)[-1] if "@" in email else "")
    if not host:
        return False
    if host in HOSTS:
        return True
    return any(host == w or host.endswith("." + w) for w in WILDCARDS)


def name_refused(name: str) -> bool:
    return name.strip().lower().startswith(PREFIXES)


def identity_refused(name: str, email: str) -> bool:
    return email_refused(email) or name_refused(name)


def git(*args: str) -> str:
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[:400])
    return p.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate a CI push on commit authorship.")
    parser.add_argument("--since", required=True, help="the older bound of the commit range (exclusive)")
    parser.add_argument("--until", default="HEAD", help="the newer bound of the commit range (default HEAD)")
    args = parser.parse_args(argv)

    try:
        log = git("log", "--format=%H%x01%an%x01%ae%x01%cn%x01%ce", f"{args.since}..{args.until}")
    except RuntimeError as exc:
        print(f"ERROR cannot read the commit range {args.since}..{args.until}: {exc}")
        return 2
    commits = [line.split("\x01") for line in log.splitlines() if line.count("\x01") == 4]
    if not commits:
        print(f"ERROR no commits in {args.since}..{args.until}; the range is empty")
        print("exit 2: the backstop could not read its inputs")
        return 2

    found: list[str] = []
    for sha, author_name, author_email, committer_name, committer_email in commits:
        where = f"{sha[:12]} {author_name} <{author_email}> / {committer_name} <{committer_email}>"
        if identity_refused(author_name, author_email):
            found.append(f"{where}: agent-pattern author")
        if identity_refused(committer_name, committer_email):
            found.append(f"{where}: agent-pattern committer")

    for finding in found:
        print(f"FAIL {finding}")
    print(f"{len(commits)} commit(s), {len(found)} violation(s)")
    if found:
        print("exit 1: a commit carries an agent-pattern author or committer")
        return 1
    print("exit 0: no commit carries an agent-pattern author or committer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
