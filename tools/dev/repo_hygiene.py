#!/usr/bin/env python3
"""The public repository hygiene gate (tools/dev/repo_hygiene.py).

    repo_hygiene.py --root DIR [--allow ALLOW_JSON] [--json]

Audits a git repository's tracked content and its working tree for the things that must not be published
from a shared, public repository, and for the personal data that a shared checkout must not carry:

  * forbidden tracked junk      -- files committed that a repository has no business holding: macOS and
                                   editor droppings, Python bytecode, class files, virtualenvs, environment
                                   files and conventional private-key filenames. A name on this list is a
                                   finding whatever the file holds.
  * large files                 -- any tracked file over the size ceiling (default 1 MiB). Real, documented
                                   assets are exempted by path in the allow list.
  * broken symlinks             -- a tracked symlink whose target is absent from the tree.
  * nested git metadata         -- a .git directory or worktree marker file anywhere below the repository
                                   root, tracked or not. A nested clone or worktree is how one repository
                                   smuggles another one's history and state into a checkout.
  * leak patterns in text       -- a home-directory path, a machine temp path, the session-state marker, the
                                   owner's username, a PEM private-key block or a common token shape, in any
                                   tracked text file. The rules are compiled from parts so this file does not
                                   itself carry the literal it refuses; the personal-username list defaults to
                                   the owner's username and is overridable in the allow list.
  * malformed tracked JSON/YAML -- every tracked .json must parse with the standard library, and every tracked
                                   .yaml/.yml with PyYAML when it is importable. Without PyYAML the YAML parse
                                   is skipped and reported, not failed: the gate does not require it.

The allow list (tools/dev/repo_hygiene_allow.json, or --allow) documents the exceptions the current tree
legitimately needs: a size exemption for the checked-in Java extractor jar, and whole-file exemptions for the
leak check's own generic patterns and selftest plants. The allow list file is configuration, not content, so it
is not itself scanned for leak patterns (that is what lets it hold a configured username list).

Exit status: 0 clean, 1 one or more unaccepted findings, 2 unmeasurable (no git repository, no git binary, a
missing root, or an unreadable allow list).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:
    import yaml as _yaml
    YAML = _yaml
except ImportError:                     # pragma: no cover - exercised by the skip note, not this import
    YAML = None

# The allow list that a default run (no --allow) reads, next to this file.
DEFAULT_ALLOW = Path(__file__).resolve().parent / "repo_hygiene_allow.json"

# The leak-pattern literals are assembled from parts so this file, which the gate itself scans when run on the
# repository, does not carry the literal each rule refuses. The home, private-key and token rules are self-safe
# because a character class breaks the match; the scratch path, the session-state marker and the username are
# split below for the same reason.
SCRATCH = "/" + "private/tmp"
COMMANDCODE = "." + "commandcode"
DEFAULT_USERNAME = "ashi" + "tpatel"
DEFAULT_USERNAMES = (DEFAULT_USERNAME,)

#: A size ceiling is a policy, and the allow list may raise it; this is the shipped default.
DEFAULT_MAX_SIZE = 1_048_576

_HOME = re.compile(r"/Users/[A-Za-z0-9._-]+/|/home/[a-z0-9._-]+/")
_SCRATCH = re.compile(re.escape(SCRATCH))
_COMMANDCODE = re.compile(re.escape(COMMANDCODE))
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
#: The token shapes this gate refuses, kept to formats that are unambiguous: a GitHub fine-grained or classic
#: personal access token, an AWS access-key id, a Slack token, an OpenAI/Anthropic-style key and a Google API
#: key. A generic "looks like a secret" heuristic is deliberately not here: it flags ordinary code.
_TOKEN = re.compile(
    r"gh[pousr]_[A-Za-z0-9]{36}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
)

#: The leak rules in one table, rule name to compiled pattern, so each can be disabled by one line.
_LEAK_RULES = (
    ("home-path", _HOME),
    ("scratch-path", _SCRATCH),
    ("commandcode", _COMMANDCODE),
    ("private-key", _PRIVATE_KEY),
    ("token", _TOKEN),
)

#: Names a shared repository must not hold, as (rule, reason). Compiled-bytecode and virtualenv directories are
#: matched on any path component; the rest on the file's own name.
_JUNK_DIRS = ("__pycache__", ".venv", "venv")
_PRIVATE_KEY_NAMES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk")


class Unmeasurable(Exception):
    """The audit could not be measured: no git repository, no git binary, or an unreadable allow list."""


def _f(rule: str, path: str, line: int | None, reason: str) -> dict:
    finding = {"rule": rule, "path": path, "reason": reason}
    if line is not None:
        finding["line"] = line
    return finding


def load_allowlist(path: Path) -> dict:
    """The allow list as a mapping, or an empty policy when it is absent.

    Raises ``OSError``/``json.JSONDecodeError`` on an unreadable or malformed file: a bad allow list is not a
    clean run, it is an unmeasurable one.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def top_level(root: Path) -> Path:
    """The repository's top-level directory, or ``Unmeasurable`` when ``root`` is not in one."""
    proc = _git(root, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        raise Unmeasurable(f"{root} is not inside a git repository (git rev-parse failed)")
    return Path(proc.stdout.strip()).resolve()


def tracked_entries(top: Path) -> list[tuple[str, str]]:
    """Every tracked path (repository-relative) with its index mode, as ``(path, mode)``.

    ``git ls-files -s`` yields ``<mode> <sha> <stage>\\t<path>``; mode ``120000`` is a symlink. A failure here
    is a repository this gate cannot measure.
    """
    proc = _git(top, "ls-files", "-s", "-z")
    if proc.returncode != 0:
        raise Unmeasurable(f"git ls-files failed in {top}: {proc.stderr.strip()}")
    entries = []
    for record in proc.stdout.split("\x00"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode = meta.split(" ", 1)[0]
        entries.append((path, mode))
    return entries


def _junk_reason(rel: str) -> str | None:
    """Why a tracked path is junk, or ``None``. The name is the offence; the file's content is irrelevant."""
    name = Path(rel).name
    parts = Path(rel).parts
    if name == ".DS_Store":
        return "macOS finder metadata"
    if name == ".env":
        return "environment file"
    if name.startswith(".env.") and name[len(".env."):] not in ("example", "sample", "template"):
        return "environment file"
    if name.endswith((".pyc", ".pyo", ".class")):
        return "compiled bytecode"
    if any(part in _JUNK_DIRS for part in parts):
        return "junk directory"
    if name in _PRIVATE_KEY_NAMES:
        return "private-key filename"
    return None


def _text_lines(path: Path) -> list[str] | None:
    """A file's lines, or ``None`` when it is not UTF-8 text (binary files are not scanned for text patterns)."""
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return None


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _json_error(path: Path, rel: str) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        return _f("bad-json", rel, exc.lineno, f"{exc.msg} at column {exc.colno}")
    return None


def _yaml_error(path: Path, rel: str) -> dict | None:
    if YAML is None:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None
    try:
        list(YAML.safe_load_all(text))
    except YAML.YAMLError as exc:
        line = None
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            line = mark.line + 1
        first = (str(exc).splitlines() or ["invalid YAML"])[0]
        return _f("bad-yaml", rel, line, first)
    return None


def _nested_git(top: Path) -> list[dict]:
    """Every .git entry below the repository root: a directory (a clone) or a file (a worktree marker).

    The root's own .git -- a directory in a normal clone, a file in a linked worktree -- is the repository's
    metadata and is excluded. Anything deeper is another repository's state inside this one.
    """
    findings = []
    top = top.resolve()
    for dirpath, dirnames, filenames in os.walk(top, topdown=True, followlinks=False):
        is_root = Path(dirpath).resolve() == top
        if is_root:
            dirnames[:] = [d for d in dirnames if d != ".git"]
            filenames = [f for f in filenames if f != ".git"]
        else:
            for d in list(dirnames):
                if d == ".git":
                    findings.append(_f("nested-git", Path(dirpath, d).relative_to(top).as_posix(),
                                       None, "nested .git directory (a clone) inside the repository"))
                    dirnames.remove(d)
        for name in filenames:
            if name == ".git":
                findings.append(_f("nested-git", Path(dirpath, name).relative_to(top).as_posix(),
                                   None, "nested .git file (a worktree marker) inside the repository"))
    return findings


def audit(root: Path, allow: dict | None = None, allow_path: Path | None = None) -> dict:
    """The whole gate over one repository, returned as ``{"findings": [...], "skipped": [...]}``.

    ``allow`` is the parsed allow-list policy (``None`` means none); ``allow_path`` is the file it came from,
    which is configuration rather than content and so is excluded from the scan.
    """
    allow = allow or {}
    top = top_level(root)
    max_size = int(allow.get("max_size_bytes", DEFAULT_MAX_SIZE))
    usernames = list(allow.get("personal_usernames") or DEFAULT_USERNAMES)
    skip = {str(allow_path.resolve())} if allow_path is not None else set()

    findings: list[dict] = []
    skipped: list[str] = []
    if YAML is None:
        skipped.append("yaml: PyYAML is not importable; tracked .yaml/.yml files were not parsed")

    for rel, mode in tracked_entries(top):
        path = top / rel
        if str(path.resolve()) in skip:
            continue

        reason = _junk_reason(rel)
        if reason:
            findings.append(_f("junk-file", rel, None, reason))

        size = _size(path)
        if mode != "120000" and size is not None and size > max_size:
            findings.append(_f("large-file", rel, None, f"{size} bytes exceeds {max_size} bytes"))

        if mode == "120000" and path.is_symlink() and not path.exists():
            findings.append(_f("broken-symlink", rel, None, "symlink target is missing"))

        lines = _text_lines(path)
        if lines is not None:
            for i, line in enumerate(lines, 1):
                for rule, pattern in _LEAK_RULES:
                    for match in pattern.finditer(line):
                        findings.append(_f(rule, rel, i, match.group(0)))
                for username in usernames:
                    if username in line:
                        findings.append(_f("personal-name", rel, i, username))

        if rel.endswith(".json"):
            err = _json_error(path, rel)
            if err:
                findings.append(err)
        elif rel.endswith((".yaml", ".yml")):
            err = _yaml_error(path, rel)
            if err:
                findings.append(err)

    findings += _nested_git(top)
    return {"findings": findings, "skipped": skipped}


def accepted(finding: dict, allow: dict) -> bool:
    """Whether one finding is covered by a documented exception in the allow list.

    A large file is exempted by path under ``large_files``; every other rule by a whole-file path or a
    ``path:line`` selector under ``allow.<rule>``. A finding with no line (a junk file, a broken symlink, a
    nested .git) is exempted by path alone.
    """
    rule = finding["rule"]
    if rule == "large-file":
        return finding["path"] in (allow.get("large_files") or {})
    entries = (allow.get("allow") or {}).get(rule) or {}
    if finding["path"] in entries:
        return True
    line = finding.get("line")
    return line is not None and f"{finding['path']}:{line}" in entries


def _report_allowlist(path: Path | None) -> Path | None:
    """The allow-list file a run reads: ``--allow`` when given, else the checked-in default when it exists."""
    if path is not None:
        return path
    return DEFAULT_ALLOW if DEFAULT_ALLOW.is_file() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=Path("."), help="repository to audit (default: current directory)")
    ap.add_argument("--allow", type=Path, help="allow-list JSON (default: tools/dev/repo_hygiene_allow.json)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON to stdout")
    a = ap.parse_args(argv)

    root = a.root.resolve()
    if not root.is_dir():
        if a.json:
            print(json.dumps({"error": f"no such directory: {root}"}))
        else:
            print(f"repo-hygiene: unmeasurable: no such directory: {root}", file=sys.stderr)
        return 2

    allow_path = _report_allowlist(a.allow)
    if a.allow is not None and not a.allow.is_file():
        if a.json:
            print(json.dumps({"error": f"allow list not found: {a.allow}"}))
        else:
            print(f"repo-hygiene: unmeasurable: allow list not found: {a.allow}", file=sys.stderr)
        return 2

    try:
        allow = load_allowlist(allow_path) if allow_path is not None else {}
    except (OSError, json.JSONDecodeError) as exc:
        if a.json:
            print(json.dumps({"error": f"unreadable allow list {allow_path}: {exc}"}))
        else:
            print(f"repo-hygiene: unmeasurable: unreadable allow list {allow_path}: {exc}", file=sys.stderr)
        return 2

    try:
        report = audit(root, allow=allow, allow_path=allow_path)
    except Unmeasurable as exc:
        if a.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(f"repo-hygiene: unmeasurable: {exc}", file=sys.stderr)
        return 2

    findings = report["findings"]
    unaccepted = [f for f in findings if not accepted(f, allow)]

    if a.json:
        print(json.dumps({
            "root": str(root),
            "allow": str(allow_path) if allow_path is not None else None,
            "findings": findings,
            "unaccepted": unaccepted,
            "skipped": report["skipped"],
        }, indent=1))
    else:
        for f in unaccepted:
            where = f"{f['path']}:{f['line']}" if f.get("line") is not None else f["path"]
            print(f"{f['rule']}: {where}: {f['reason']}")
        accepted_n = len(findings) - len(unaccepted)
        for note in report["skipped"]:
            print(f"skipped: {note}")
        if unaccepted:
            print(f"{len(unaccepted)} unaccepted finding(s); {accepted_n} accepted")
        else:
            print(f"clean: 0 unaccepted findings ({accepted_n} accepted exception(s))")
    return 1 if unaccepted else 0


if __name__ == "__main__":
    sys.exit(main())
