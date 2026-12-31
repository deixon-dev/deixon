#!/usr/bin/env python3
"""Cut a release wheel: the only supported way to cut one.

    cut_wheel.py --commit <sha> --outdir <dir> --cutter <seat-or-name>
        (--expect-version <x.y.z> | --no-expect-version) [--print-record]

One script plus one pin file is what "one wheel per commit" holds for. A trial or RC cut, the gate's
rebuild, the cut job's build and a local rebuild all invoke this script at the commit; the toolchain comes
from ``tools/release/build-pins.txt`` and nowhere else, so a pin change without a script run is a no-op by
construction and a wheel cut any other way is not the commit's file.

``--cutter`` is always required and is used verbatim in the ``cutter:`` line of the record. Exactly one of
``--expect-version`` and ``--no-expect-version`` is required: a trial or RC cut, the cut job and a rebuild
pass the version being cut, and the gate -- which has no version input -- passes ``--no-expect-version``.

Behavior, in order: the commit must exist; ``HEAD`` must be that commit; the tree must be clean;
``SOURCE_DATE_EPOCH`` is the commit's own timestamp; the pins are installed and handed to the isolated
build as a pip constraint file; the wheel is built; exactly one wheel must result; with
``--expect-version`` the wheel's ``METADATA`` version must equal it. Stdout is one line,
``<sha256hex>  <bytes>  <filename>``, and with ``--print-record`` a blank line plus the wheel-cut record
block after it.

Exit codes: 0 the wheel is cut; 2 any refusal, with the reason on stderr; a failing ``pip`` or ``build``
subprocess propagates its own non-zero exit.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import os
import subprocess
import sys
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

#: The only pin source, beside this script. Read as bytes and handed to the isolated build verbatim.
PINS_FILE = Path(__file__).with_name("build-pins.txt")


def refuse(message: str) -> None:
    """Refuse the cut: the reason on stderr, exit code 2."""
    print(message, file=sys.stderr)
    raise SystemExit(2)


def _git(args: list[str], cwd: str | os.PathLike[str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def resolve_commit(sha: str) -> str | None:
    """The full commit ``sha`` names, or None when it names no commit."""
    done = _git(["rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"])
    if done.returncode != 0:
        return None
    return done.stdout.strip()


def commit_epoch(repo: str | os.PathLike[str], commit: str) -> str:
    """The commit's own timestamp in seconds: the value ``SOURCE_DATE_EPOCH`` is set from."""
    done = _git(["log", "-1", "--format=%ct", commit], cwd=repo)
    if done.returncode != 0:
        refuse(f"cut_wheel.py: refusing: {commit} names no commit")
    return done.stdout.strip()


def build_environment(repo: str | os.PathLike[str], commit: str) -> dict[str, str]:
    """The environment the wheel is built in: this process's, with ``SOURCE_DATE_EPOCH`` exported from the
    commit being built -- a fact of the tag, never the runner's clock."""
    env = dict(os.environ)
    env["SOURCE_DATE_EPOCH"] = commit_epoch(repo, commit)
    return env


def wheel_version(wheel_path: str | os.PathLike[str]) -> str:
    """The version the wheel names, read from its ``*.dist-info/METADATA`` ``Version:`` field.

    A zip read plus an email-header parse, compared exactly by the caller. The file name is never read: a
    substring test on it admits a wheel for ``0.7.0-py3`` beside a cut of ``0.7.0``.
    """
    with zipfile.ZipFile(wheel_path) as archive:
        candidates = sorted(
            name for name in archive.namelist()
            if len(name.split("/")) == 2 and name.split("/")[1] == "METADATA"
            and name.split("/")[0].endswith(".dist-info")
        )
        if not candidates:
            return ""
        metadata = archive.read(candidates[0])
    message = BytesParser().parsebytes(metadata)
    return message.get("Version") or ""


def check_wheel_version(wheel_path: str | os.PathLike[str], expected: str) -> None:
    """Refuse unless the wheel names the version being cut. Pure over the wheel path: no build, no network."""
    actual = wheel_version(wheel_path)
    if actual != expected:
        refuse(f"cut_wheel.py: refusing: the wheel names version {actual} and this cut is {expected}")


def format_record(*, cutter: str, script_sha: str, pin_lines: list[str], build: str, setuptools: str,
                   wheel: str, epoch: str, digest: str, nbytes: int) -> str:
    """The wheel-cut record block, byte-exact: field order fixed, two-space indents, LF after every line.

    ``cutter`` is used verbatim; ``pin_lines`` are the pin-file lines in file order; the three installed
    versions are measured from the installing environment by the caller, never copied from the pin file.
    """
    lines = [
        "wheel-cut:",
        f"  cutter: {cutter}",
        f"  script: tools/release/cut_wheel.py @ {script_sha}",
        f"  pins: {', '.join(pin_lines)}",
        f"  build: {build}",
        f"  setuptools: {setuptools}",
        f"  wheel: {wheel}",
        f"  source_date_epoch: {epoch}",
        f"  wheel_sha256: {digest}",
        f"  bytes: {nbytes}",
    ]
    return "\n".join(lines) + "\n"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cut_wheel.py", description=__doc__)
    parser.add_argument("--commit", required=True, help="the commit to cut the wheel from (HEAD must be it)")
    parser.add_argument("--outdir", required=True, help="the directory to build the wheel into (created if missing)")
    parser.add_argument("--cutter", required=True, help="who cuts: used verbatim in the record's cutter: line")
    parser.add_argument("--expect-version", default=None, metavar="x.y.z",
                        help="the version being cut: the wheel's METADATA version must equal it")
    parser.add_argument("--no-expect-version", action="store_true",
                        help="cut without a version check (gate rebuilds only: the gate has no version input)")
    parser.add_argument("--print-record", action="store_true",
                        help="print the wheel-cut record block after the digest line")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if (args.expect_version is None) == (not args.no_expect_version):
        refuse("cut_wheel.py: refusing: pass --expect-version <x.y.z> or --no-expect-version "
               "(gate rebuilds only)")

    resolved = resolve_commit(args.commit)
    if resolved is None:
        refuse(f"cut_wheel.py: refusing: {args.commit} names no commit")
    head = _git(["rev-parse", "HEAD"]).stdout.strip()
    if head != resolved:
        refuse(f"cut_wheel.py: refusing: HEAD is {head} but --commit is {resolved}")
    toplevel = _git(["rev-parse", "--show-toplevel"]).stdout.strip()
    os.chdir(toplevel)
    changed = _git(["status", "--porcelain"]).stdout.splitlines()
    if changed:
        refuse(f"cut_wheel.py: refusing: working tree at {resolved} is not clean "
               f"({len(changed)} changed/untracked paths)")

    env = build_environment(toplevel, resolved)
    os.environ["SOURCE_DATE_EPOCH"] = env["SOURCE_DATE_EPOCH"]

    pip = subprocess.run(["python", "-m", "pip", "install", "--disable-pip-version-check",
                          "-r", "tools/release/build-pins.txt"], env=env)
    if pip.returncode != 0:
        return pip.returncode
    installed = {name: importlib.metadata.version(name) for name in ("build", "setuptools", "wheel")}

    pins = PINS_FILE.read_bytes()
    runner_temp = os.environ.get("RUNNER_TEMP")
    if runner_temp:
        constraint = Path(runner_temp) / "build-constraints.txt"
        constraint.write_bytes(pins)
    else:
        with tempfile.NamedTemporaryFile(mode="wb", prefix="build-constraints-", suffix=".txt",
                                         delete=False) as handle:
            handle.write(pins)
            constraint = Path(handle.name)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    build_env = {**env, "PIP_CONSTRAINT": str(constraint)}
    built = subprocess.run(["python", "-m", "build", "--wheel", "--outdir", args.outdir], env=build_env)
    if built.returncode != 0:
        return built.returncode

    wheels = sorted(outdir.glob("*.whl"))
    if len(wheels) != 1:
        refuse(f"cut_wheel.py: refusing: expected one wheel in {args.outdir}, found {len(wheels)}")
    wheel = wheels[0]

    if args.expect_version is not None:
        check_wheel_version(wheel, args.expect_version)

    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    sys.stdout.write(f"{digest}  {wheel.stat().st_size}  {wheel.name}\n")
    if args.print_record:
        pin_lines = PINS_FILE.read_text().splitlines()
        sys.stdout.write("\n" + format_record(
            cutter=args.cutter, script_sha=resolved, pin_lines=pin_lines,
            build=installed["build"], setuptools=installed["setuptools"], wheel=installed["wheel"],
            epoch=env["SOURCE_DATE_EPOCH"], digest=digest, nbytes=wheel.stat().st_size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
