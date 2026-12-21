#!/usr/bin/env python3
"""The unified publish preconditions, checked after the receipt verifies and before PyPI.

    check_publish_ready.py --receipt PATH --version V --commit SHA [--decision PATH ...]

The receipt verifier proves the receipt certifies the commit and the wheel, and (for a release at or after 0.8.0)
that it carries the extended gate set. This script is the rest of the bar, the preconditions that are not receipt
fields and that a person could otherwise skip on the way to PyPI. It is idempotent: it reads, refuses, or passes;
it writes nothing and makes no network calls.

Each of the following is a refusal, printed as its own line, and any refusal exits 2:

``signers-unset``           ``RELEASE_SIGNERS`` is unset or empty, so no signer allow-list is configured;
``extended-gates-missing``  the receipt does not carry every extended gate with exit 0 and a non-empty summary
                            (the same ``verify_receipt.check_gates`` the verifier runs, with the extended set
                            forced);
``no-decision-source``      no ``--decision`` path was given and ``$DEIXON_GOVERNANCE_REPO`` is unset, so there is
                            no decision record to read the next two preconditions from;
``owner-auth-missing``      no decision names the exact version and the exact 40-hex commit being published;
``trusted-publisher-missing`` no decision records the PyPI trusted-publisher attestation for ``release-gate.yml``
                            and the ``pypi`` environment.

The decision source is the governance decisions directory: ``--decision PATH`` names files directly, otherwise
``$DEIXON_GOVERNANCE_REPO`` is read and its ``decisions/*.md`` files are searched. The two decision preconditions
are text searches over those files, not a check of PyPI's settings (PyPI does not expose the registration to a
readable endpoint): the attestation is a recorded line, and its absence is the refusal. The trusted-publisher
registration itself is asserted by PyPI at the token exchange, not by this file.

Success prints one pass line and exits 0.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import verify_receipt  # noqa: E402  (one home for the gate set and the receipt read)

#: The directory inside ``$DEIXON_GOVERNANCE_REPO`` whose markdown files are the decision record.
DECISIONS_DIR = "decisions"

#: A full commit as the decision record must name it: 40 hex, matched as a token, never a prefix.
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


def resolve_decision_paths(decision_paths: list[str] | None, env: dict) -> list[Path] | None:
    """Where the decision record lives: the named files, else the governance decisions directory, else nothing.

    ``None`` means "no source was configured" -- distinct from "the configured source held no files", which is an
    empty list and therefore fails the decision checks on its own.
    """
    if decision_paths:
        return [Path(path).expanduser() for path in decision_paths]
    root = str(env.get("DEIXON_GOVERNANCE_REPO", "") or "").strip()
    if not root:
        return None
    decisions = Path(root).expanduser() / DECISIONS_DIR
    if not decisions.is_dir():
        return []
    return sorted(decisions.glob("*.md"))


def _names_version_and_sha(text: str, version: str, commit: str) -> bool:
    """A decision names this release only when it names both the version and the full commit.

    The version is matched whole, so ``0.7.0`` inside ``0.7.0.1`` is not the version; the commit is matched as a
    40-hex token, so a prefix is not the commit.
    """
    if commit not in _FULL_SHA.findall(text.lower()):
        return False
    return re.search(r"(?<![\d.])" + re.escape(version) + r"(?![\d.])", text) is not None


def owner_auth_found(paths: list[Path], version: str, commit: str) -> bool:
    """One decision file names the exact version and commit being published."""
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if _names_version_and_sha(text, version, commit):
            return True
    return False


def trusted_publisher_found(paths: list[Path]) -> bool:
    """One decision file carries a line attesting the trusted publisher for this workflow and the pypi environment.

    The pattern is deliberately a single line carrying all three facts -- the registration, this file's name, and
    the environment -- so three unrelated lines cannot be read as an attestation nobody wrote.
    """
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            low = line.lower()
            if "trusted publisher" in low and "release-gate.yml" in low and "pypi" in low:
                return True
    return False


def refusal_lines(receipt_path: str, version: str, commit: str,
                  decision_paths: list[str] | None, env: dict | None = None) -> list[str]:
    """One line per failing precondition, in the order they are checked. Empty means every precondition holds."""
    env = os.environ if env is None else env
    problems: list[str] = []

    if not str(env.get("RELEASE_SIGNERS", "") or "").strip():
        problems.append("signers-unset: RELEASE_SIGNERS is unset or empty, so no signer allow-list is configured")

    try:
        receipt = verify_receipt.read_receipt(Path(receipt_path))
    except verify_receipt.Refused as exc:
        return problems + [f"unreadable: the receipt cannot be read ({exc})"]
    try:
        verify_receipt.check_gates(receipt, verify_receipt.EXTENDED_GATES, True)
    except verify_receipt.Refused as exc:
        problems.append(f"extended-gates-missing: the receipt does not carry the extended gate set ({exc})")

    sources = resolve_decision_paths(decision_paths, env)
    if sources is None:
        problems.append(
            "no-decision-source: no decision source configured (no --decision path and $DEIXON_GOVERNANCE_REPO is "
            "unset)"
        )
    else:
        if not owner_auth_found(sources, version, commit):
            problems.append(
                f"owner-auth-missing: no decision names the authorized release {version} at {commit}"
            )
        if not trusted_publisher_found(sources):
            problems.append(
                "trusted-publisher-missing: no decision records the PyPI trusted-publisher attestation for "
                "release-gate.yml and the pypi environment"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check the unified publish preconditions, after the receipt verifies.")
    ap.add_argument("--receipt", required=True, help="the receipt the publish verified")
    ap.add_argument("--version", required=True, help="the version being published, without the v")
    ap.add_argument("--commit", required=True, help="the commit the tag names, all 40 hex")
    ap.add_argument("--decision", action="append", default=None, metavar="PATH",
                    help="a decision file to search (repeatable; default $DEIXON_GOVERNANCE_REPO/decisions/*.md)")
    args = ap.parse_args(argv)

    problems = refusal_lines(args.receipt, args.version, args.commit, args.decision)
    if problems:
        for problem in problems:
            print(f"refused: {problem}")
        return 2
    print(f"pass: the unified publish preconditions hold for {args.version} at {args.commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
