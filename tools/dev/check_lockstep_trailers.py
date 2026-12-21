#!/usr/bin/env python3
"""CI lockstep backstop: a landing that touches ``src/deixon_engine/`` must carry a ``Claim/Evidence:`` trailer.

The product repository has no evals release matrix, so this is the claims-existence + ``none — reason`` half only;
the matrix-mapped half lives in the evals gate (``evals/release/check_lockstep.py``). Each commit in
``since..until`` touching ``src/deixon_engine/`` must carry a trailer naming a claim id that exists in
``docs/claims.md``, or ``none — <reason>``. Silence is the violation.

Exit codes:

    0  every evidence-affecting commit in the range carries a well-formed trailer naming an existing claim id
       (or ``none — reason``); also 0 when the range is non-empty but no commit touches an evidence path
    1  violations found
    2  unreadable/missing inputs (the claims registry, the commit range) or an empty commit range
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

CLAIM_ID_RE = re.compile(r"C-[A-Z0-9-]+")
TRAILER_RE = re.compile(r"^Claim/Evidence:[ \t]*(.*)$", re.MULTILINE)
NONE_RE = re.compile(r"^\s*none\b\s*[—–:,\-]?\s*(?P<reason>.*)$", re.IGNORECASE)
EVIDENCE_PATH = "src/deixon_engine/"


def git(*args: str) -> str:
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[:400])
    return p.stdout


def parse_claim_ids(text: str) -> set[str]:
    """The claim ids of the product's ``docs/claims.md``: the first cell of every registry row ``| C-... |``."""
    ids: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and CLAIM_ID_RE.fullmatch(cells[0]):
            ids.add(cells[0])
    return ids


def value_violations(where: str, value: str, claims: set[str]) -> list[str]:
    """One trailer value's problems: no reason on ``none``, or a claim id that does not exist."""
    match = NONE_RE.match(value)
    if match:
        if not (match.group("reason") or "").strip():
            return [f"{where}: Claim/Evidence says none with no reason"]
        return []
    ids = CLAIM_ID_RE.findall(value)
    if not ids:
        return [f"{where}: names neither a claim id nor `none — reason`"]
    return [f"{where}: names {cid}, which is not a row in docs/claims.md" for cid in ids if cid not in claims]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate a CI push on Claim/Evidence trailers.")
    parser.add_argument("--since", required=True, help="the older bound of the commit range (inclusive)")
    parser.add_argument("--until", default="HEAD", help="the newer bound of the commit range (default HEAD)")
    parser.add_argument("--claims", default="docs/claims.md", help="the claims registry (default docs/claims.md)")
    args = parser.parse_args(argv)

    errors: list[str] = []
    try:
        claims_text = Path(args.claims).read_text(encoding="utf-8")
    except OSError as exc:
        claims_text = ""
        errors.append(f"cannot read claims registry {args.claims}: {exc}")
    claims = parse_claim_ids(claims_text)

    try:
        log = git("log", "--format=%H%x09%s", f"{args.since}..{args.until}", "--", EVIDENCE_PATH)
    except RuntimeError as exc:
        print(f"ERROR cannot read the commit range {args.since}..{args.until}: {exc}")
        return 2
    commits = [line.split("\t", 1) for line in log.splitlines() if "\t" in line]

    if not commits:
        try:
            total = git("log", "--format=%H", f"{args.since}..{args.until}")
        except RuntimeError as exc:
            print(f"ERROR cannot read the commit range {args.since}..{args.until}: {exc}")
            return 2
        if not total.splitlines():
            errors.append(f"no commits in {args.since}..{args.until}; the range is empty")

    found: list[str] = []
    for sha, subject in commits:
        body = git("show", "-s", "--format=%B", sha)
        values = [m.group(1).strip() for m in TRAILER_RE.finditer(body)]
        where = f"{sha[:12]} {subject}"
        if not values:
            found.append(f"{where}: touches {EVIDENCE_PATH} and carries no Claim/Evidence trailer")
            continue
        for value in values:
            found += value_violations(where, value, claims)

    for error in errors:
        print(f"ERROR {error}")
    for finding in found:
        print(f"FAIL {finding}")
    print(f"{len(commits)} evidence-affecting commit(s), {len(claims)} claim row(s), {len(found)} violation(s)")
    if errors:
        print("exit 2: the backstop could not read its inputs")
        return 2
    if found:
        print("exit 1: an evidence-affecting commit lacks a Claim/Evidence trailer or names an unknown claim")
        return 1
    if not commits:
        print("0 evidence-affecting commits in a non-empty range — pass")
        return 0
    print("exit 0: every evidence-affecting commit names an existing claim (or `none — reason`)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
