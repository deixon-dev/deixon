#!/usr/bin/env python3
"""The release receipt, checked where the release is assembled.

    verify_receipt.py <receipt> --tag-commit <sha> [--wheel <sha256> | --wheel-file <path>]
                      [--release <version>] [--signers NAME,NAME] [--require GATE,...] [--require-full]

Two places check a release receipt and they check different halves of it. The local ``pre-push`` hook runs the
release process's own verifier where the inputs it read are on disk, so that one re-derives their digest. This
script is what CI can do without them: it is run in the build that publishes, against the wheel built from the tag
in that same run and against the commit the tag names, so a receipt cannot be satisfied by what the pusher states.
Nothing here is taken on trust from the receipt:

``unreadable``          the file is not a receipt of a format this script reads;
``candidate-mismatch``  the receipt's ``engine_git`` is not the commit being released -- **all 40 hex**, the same
                        bytes, so a seven-character abbreviation that some other commit could also begin with is
                        not the commit -- or its ``wheel_sha256`` is not the digest of the wheel this run built
                        from that commit;
``release-mismatch``    ``--release`` names a version and the receipt's ``release`` is another one: a receipt that
                        certifies 0.6.0 does not certify a cut or a publish of 0.7.0;
``gate-missing``        one of the four gates is absent, is recorded with a non-zero exit, or carries an empty
                        summary -- a gate that says nothing is not a verdict;
``ledger-short``        the ledger summary numbers fewer ranked rows than the release rule binds (``RANKED_ROWS``);
``battery-empty``       the receipt records no battery cell, so the release rows were run by nothing;
``signature-refused``   the signature's reviewer is not one of the named reviewers allowed to sign here -- the three
                        seats this file ships with (``evaluator``, ``release-reviewer``, ``owner``) unless
                        ``--signers`` or ``$RELEASE_SIGNERS`` names others -- or it is not ``independent: true``, is
                        undated, or its role is not a reviewer's.

The three seats that sign are seats, not people: ``evaluator``, ``release-reviewer`` and ``owner``, so the
repository variable that configures them holds ``evaluator,release-reviewer,owner``. That value is the **shipped
default** as well (``DEFAULT_SIGNERS``), because a build with no configuration must still admit the signature an
honest seat gives --
the alternative, an empty allow-list, refuses every receipt and makes the variable load-bearing. Precedence:
``--signers`` wins, else ``$RELEASE_SIGNERS`` when it names anyone, else the three seats. An explicit ``--signers``
naming nobody refuses, since falling back would ignore the flag it was handed; an empty variable names nobody and
the default stands.

The digest over the inputs' bytes is re-derived by the release process's verifier, where those bytes are; this
script cannot, and does not pretend to. It checks the bindings -- commit, wheel, release number, counts, cells,
signer -- which are exactly the ones a person who can write a file could otherwise choose.

**What the signature binds.** The signature binds ``inputs_digest`` -- the four files the gates read -- and the
candidate pair ``(engine_git, wheel_sha256)``. It does **not** attest the gates' output: a reviewer can sign before
the run, which is the point of binding inputs. What the gates said is covered by the receipt's own ``digest``, which
hashes every field this script reads (the gates with their summaries, the ledger counts, the battery cells, the
signature block, ``written_at``) and the four inputs' bytes; no sentence here claims the signature vouches for it.

The extended gate set. A receipt for a release at or after 0.8.0 must also carry four more gates -- ``readiness``,
``engine-suite``, ``lockstep`` and ``owner-auth`` -- each with exit 0 and a non-empty summary. ``--require`` names
the extra gates to demand (defaulting to those four) and ``--require-full`` forces the extended set whatever the
receipt's release says; with neither flag an older receipt keeps the four-gate bar it was written for. A receipt of
another format is still refused.

Exit codes: 0 the receipt verifies; 2 any refusal. Nothing here writes anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

#: The receipt format this script reads. A receipt of another format is refused rather than half-understood.
FORMAT = 1

#: The release rule's denominator: every ranked row, not the first twenty.
RANKED_ROWS = 79

#: The gates the receipt must carry, each with a verdict.
GATE_NAMES = ("adequacy", "matrix", "gap-ledger", "battery")

#: The extra gates a receipt for a release at or after 0.8.0 must also carry. ``--require`` overrides this list;
#: ``--require-full`` forces the extended set whatever the receipt's release says.
EXTENDED_GATES = ("readiness", "engine-suite", "lockstep", "owner-auth")

#: The first release whose receipt carries the extended set. An older receipt keeps the four-gate bar it was
#: written for unless ``--require-full`` is passed.
EXTENDED_MIN_VERSION = (0, 8, 0)

MARKER = "deixon release receipt"

#: A commit as this script holds it: full length, lower-cased before the match. Nothing shorter is the commit.
_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")

#: The reviewers allowed to sign when nothing is configured: the three **seats**, not three people, and therefore
#: the same list the repository variable is documented to hold (``evaluator,release-reviewer,owner``). A default
#: of nobody would refuse the signature an honest seat gave; a default of anybody would admit any name in a JSON
#: file.
DEFAULT_SIGNERS = ("evaluator", "release-reviewer", "owner")


class Refused(Exception):
    """The receipt does not verify. The message is the refusal and is what the caller prints."""


def _refuse(rule: str, detail: str) -> Refused:
    return Refused(f"{rule}: {detail}")


def same_commit(a: str, b: str) -> bool:
    """One commit, spelled once: 40 hex on both sides and the same 40.

    An abbreviation is refused rather than expanded. Seven hex characters name a commit only while no other commit
    begins with them, and a receipt that certifies ``0b6ffca`` certifies whichever commit that turns out to be; the
    full form is the one fact a reader of the receipt can hold. A value that is not 40 hex at all -- a branch name,
    a tag, short hex -- is not a commit and is refused for the same reason.
    """
    x, y = str(a or "").strip().lower(), str(b or "").strip().lower()
    return bool(_FULL_SHA.match(x)) and x == y


def wheel_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _names(raw: str) -> tuple[str, ...]:
    """A comma-separated list of names, with the blanks a hand-written variable carries taken out."""
    return tuple(name.strip() for name in str(raw).split(",") if name.strip())


def allowed_signers(signers: str | None) -> tuple[str, ...]:
    """The named reviewers who may sign: ``--signers``, else ``$RELEASE_SIGNERS``, else the three seats.

    The variable overrides the shipped default, so a repository that names its reviewers is obeyed and one that
    names nobody still admits the seats. An empty *variable* names nobody, and the default stands; an explicit
    ``--signers`` that names nobody is a caller asking for an empty allow-list, and refusing every receipt is what
    that asks for -- falling back to a list the caller meant to replace would be a refusal dressed as a pass.
    """
    if signers is not None:
        names = _names(signers)
        if not names:
            raise _refuse(
                "signature-refused",
                "--signers names no reviewer, so no signature could be accepted: the flag was given and it named "
                "nobody, and defaulting past it would ignore it",
            )
        return names
    return _names(os.environ.get("RELEASE_SIGNERS", "")) or DEFAULT_SIGNERS


def read_receipt(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _refuse("unreadable", f"{path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("receipt") != MARKER:
        raise _refuse("unreadable", f"{path}: not a {MARKER}")
    if data.get("format") != FORMAT:
        raise _refuse("unreadable", f"{path}: receipt format {data.get('format')!r}, and this script reads {FORMAT}")
    return data


def check_candidate(receipt: dict, tag_commit: str, wheel: str) -> None:
    pair = receipt.get("candidate") or {}
    if not same_commit(pair.get("engine_git"), tag_commit):
        raise _refuse("candidate-mismatch", f"the receipt certifies {pair.get('engine_git')} and this run is {tag_commit}")
    if str(pair.get("wheel_sha256") or "").strip().lower() != str(wheel).strip().lower():
        raise _refuse(
            "candidate-mismatch",
            f"the receipt certifies wheel {pair.get('wheel_sha256')} and the wheel built here is {wheel}",
        )


def check_release(receipt: dict, release: str | None) -> None:
    """The receipt is for the release being cut or published, when the caller names one.

    A receipt binds a commit and a wheel. Two versions can be cut from one commit -- a fix-forward version, a
    re-tag -- and the receipt that certifies one is not a statement about the other's number. The caller names the
    version it is releasing (``--release``); a receipt carrying another one, or none at all, is refused.
    """
    if release is None:
        return
    named = str(receipt.get("release") or "").strip()
    if named != str(release).strip():
        raise _refuse(
            "release-mismatch",
            f"the receipt is for release {named or 'no version'} and the release being cut or published is {release}",
        )


def _version_parts(release: str | None) -> tuple[int, ...]:
    """A dotted version as integers, so the extended-set rule can compare ``0.8.0`` without string tricks.

    A release number is three numeric components (``0.7.0``); anything else -- a suffix, a build tag, or nothing at
    all -- is not a version this rule can place, so it counts as older than the extended-set floor.
    """
    text = str(release or "").strip()
    parts = text.split(".")
    if len(parts) < 2 or not all(part.isdigit() for part in parts):
        return ()
    return tuple(int(part) for part in parts)


def extended_required(require_full: bool, release: str | None) -> bool:
    """Whether the extended gate set is demanded: forced by ``--require-full``, else only from 0.8.0.

    A receipt that certifies 0.7.0 keeps the four-gate bar it was written for; a receipt for 0.8.0 or later is the
    new shape and must carry the extra gates. ``--require-full`` is the test and the escape hatch that demands the
    extended set whatever the receipt says.
    """
    if require_full:
        return True
    return _version_parts(release) >= EXTENDED_MIN_VERSION


def check_gates(receipt: dict, require: tuple[str, ...], extended: bool) -> None:
    gates = {gate.get("name"): gate for gate in receipt.get("gates") or [] if isinstance(gate, dict)}
    required = list(GATE_NAMES)
    if extended:
        required += list(require or ())
    missing = [name for name in dict.fromkeys(required) if name not in gates]
    if missing:
        raise _refuse("gate-missing", f"the receipt carries no {', '.join(missing)} gate")
    for name in dict.fromkeys(required):
        gate = gates[name]
        if gate.get("exit") != 0:
            raise _refuse("gate-missing", f"the receipt records {name} exit {gate.get('exit')}: a failing gate is not a receipt")
        if not str(gate.get("summary") or "").strip():
            raise _refuse("gate-missing", f"the receipt records no summary for {name}: a gate that says nothing is not a verdict")


def check_counts(receipt: dict) -> None:
    ranks = (receipt.get("ledger") or {}).get("ranks")
    try:
        numbered = int(ranks)
    except (TypeError, ValueError):
        raise _refuse("ledger-short", f"the receipt records no ranked-row count ({ranks!r})")
    if numbered < RANKED_ROWS:
        raise _refuse(
            "ledger-short",
            f"the ledger numbers {numbered} ranked rows and the release rule binds {RANKED_ROWS}: the rest would be "
            f"gaps nobody ranked",
        )
    cells = (receipt.get("battery") or {}).get("cells") or []
    if not cells:
        raise _refuse("battery-empty", "the receipt records no battery cell: nothing ran the release rows")


def check_signature(receipt: dict, signers: tuple[str, ...]) -> None:
    signature = receipt.get("signature") or {}
    who = str(signature.get("reviewer") or "").strip()
    if not who:
        raise _refuse("signature-refused", "the receipt names no reviewer")
    if who not in signers:
        raise _refuse(
            "signature-refused",
            f"{who!r} is not one of the reviewers allowed to sign here ({', '.join(signers)})",
        )
    if signature.get("independent") is not True:
        raise _refuse("signature-refused", f"{who!r}: the signature does not declare independent: true")
    if not str(signature.get("date") or "").strip():
        raise _refuse("signature-refused", f"{who!r}: the signature is undated")
    role = str(signature.get("role") or "").strip().lower()
    if role != "reviewer":
        raise _refuse("signature-refused", f"{who!r} signs as {role or 'no role'}, and only a reviewer signs a release")


def verify(receipt_path: Path, tag_commit: str, wheel: str, signers: str | None,
           release: str | None = None, require: tuple[str, ...] = (),
           require_full: bool = False) -> dict:
    receipt = read_receipt(receipt_path)
    names = allowed_signers(signers)
    check_candidate(receipt, tag_commit, wheel)
    check_release(receipt, release)
    check_gates(receipt, require, extended_required(require_full, receipt.get("release")))
    check_counts(receipt)
    check_signature(receipt, names)
    return {
        "engine_git": (receipt.get("candidate") or {}).get("engine_git"),
        "wheel_sha256": (receipt.get("candidate") or {}).get("wheel_sha256"),
        "release": receipt.get("release"),
        "reviewer": (receipt.get("signature") or {}).get("reviewer"),
        "digest": receipt.get("digest"),
        "gates": [gate.get("name") for gate in receipt.get("gates") or []],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check a release receipt against the tag and the wheel built for it.")
    ap.add_argument("receipt", help="the receipt that was attached to the release")
    ap.add_argument("--tag-commit", required=True, help="the commit the tag names, all 40 hex")
    ap.add_argument("--wheel", default=None, metavar="SHA256",
                    help="the wheel's digest (default: the digest of --wheel-file)")
    ap.add_argument("--wheel-file", default=None, help="the wheel this run built")
    ap.add_argument("--release", default=None,
                    help="the version being cut or published (default: the receipt's own release is not checked)")
    ap.add_argument("--signers", default=None,
                    help="comma-separated named reviewers who may sign (default $RELEASE_SIGNERS, else "
                         + ",".join(DEFAULT_SIGNERS) + ")")
    ap.add_argument("--require", default=None, metavar="GATE,...",
                    help="extra gates to demand when the extended set is active (default "
                         + ",".join(EXTENDED_GATES) + ")")
    ap.add_argument("--require-full", action="store_true",
                    help="demand the extended gate set whatever the receipt's release says")
    args = ap.parse_args(argv)
    wheel = args.wheel
    if wheel is None:
        if not args.wheel_file:
            print("refused: unreadable: no wheel digest and no wheel file to measure")
            return 2
        wheel = wheel_digest(Path(args.wheel_file))
    require = EXTENDED_GATES if args.require is None else _names(args.require)
    try:
        result = verify(Path(args.receipt), args.tag_commit, wheel, args.signers, args.release,
                        require=require, require_full=args.require_full)
    except Refused as exc:
        print(f"refused: {exc}")
        return 2
    print(
        f"pass: {args.receipt} certifies {result['engine_git']} wheel {result['wheel_sha256']} for release "
        f"{result['release']}, signed by {result['reviewer']}, gates {', '.join(result['gates'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
