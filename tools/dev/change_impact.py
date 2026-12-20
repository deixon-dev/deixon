#!/usr/bin/env python3
"""Change impact over the capability map (tools/dev/change_impact.py).

    change_impact.py --repo DIR [--base REF --head REF] [--map FILE] [--exceptions FILE]
                    [--report] [--json]

Reads the capability map (docs/developer/capability-map.yaml), the claim registry
(docs/claims.md) and the owner's timed exceptions (docs/developer/capability-exceptions.yaml),
then reports:

  * referential integrity -- every claim id the map names exists in docs/claims.md, and every
    claim row there maps to at least one capability (no orphan claim).
  * required surfaces -- every test/doc/pin/golden path glob in the map matches at least one
    tracked file, so a referenced surface cannot rot into a dangling path.
  * unmapped paths -- every tracked code path (src/, tools/, shims/, extractors/, examples/,
    .github/) is mapped to at least one capability; the rest (tests, docs, root files) are
    listed when unmapped rather than silently dropped. ``unmapped_allowlist`` holds the
    repo-wide infra paths with their reasons.
  * exceptions -- the exceptions file is schema-valid, and no exception has passed its
    ``expires`` date (a stale waiver is a finding, not a waiver).

With ``--base REF --head REF`` it also computes the change:

  * changed paths -> capability ids (a changed code path is matched against the map's code
    globs; a changed test or doc path against the corresponding lists).
  * default-deny -- a changed code path that maps to no capability is a finding (the map is
    the only place a code path may be unmapped; a change to it is refused until it is mapped
    or allowlisted).
  * delta record -- every capability with ``delta_required: true`` whose code changed must be
    named by a ``Capability:`` trailer on some commit in ``base..head`` (comma-separated ids),
    or be covered by a non-expired exception that waives ``delta_record``.
  * re-certification -- a claim whose linked capability's code changed and whose ``certified``
    date is older than the head commit is reported as needing re-certification, unless a
    non-expired exception waives ``recertification``.

Exit status: 0 clean, 1 one or more failing findings, 2 unmeasurable (no git repository, a
missing base or head, an unreadable or malformed map/claims/exceptions file). ``--report`` is
non-failing: the same findings are printed but the exit status is 0 unless the run itself is
unmeasurable. ``--json`` prints the report as one JSON document.

The tool is standard-library only: it does not import the deixon engine, and it parses the two
YAML files itself over the small subset those files use (block mappings, block sequences, flow
sequences of scalars, quoted and plain scalars, booleans, integers, full-line comments). A file
that uses anything outside that subset is refused as unmeasurable, never mis-read.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_MAP = "docs/developer/capability-map.yaml"
DEFAULT_EXCEPTIONS = "docs/developer/capability-exceptions.yaml"
DEFAULT_CLAIMS = "docs/claims.md"

#: A tracked path under one of these is code, and the default-deny applies to it.
CODE_ROOTS = ("src/", "tools/", "shims/", "extractors/", "examples/", ".github/")

#: The finding kinds a non-expired exception may waive.
WAIVABLE = ("delta_record", "recertification")

#: The capability fields that are path globs, in one place for the surface check.
PATH_FIELDS = ("code", "tests", "docs", "pins", "golden")

#: The capability fields every capability must carry, and the type each must have.
CAP_SCHEMA = {
    "title": str,
    "owner": str,
    "code": list,
    "tests": list,
    "docs": list,
    "claims": list,
    "pins": list,
    "golden": list,
    "delta_required": bool,
    "public_surface": bool,
    "eval_required": bool,
    "blog_policy": str,
}
BLOG_POLICIES = ("evidence-only", "grade-gated", "none")


class Unmeasurable(Exception):
    """The run could not be measured: no repo, a missing ref, or an unreadable input file."""


# ------------------------------------------------------------------------------------------ YAML subset


def _yaml_scalar(text: str):
    """One scalar value of the supported subset -> a Python value.

    Raises ``Unmeasurable`` on anything the subset does not cover, so a file that grew a shape
    the loader cannot read is refused rather than mis-read.
    """
    s = text.strip()
    if s in ("", "~", "null"):
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_yaml_scalar(part) for part in _split_flow(inner)]
    if re.fullmatch(r"-?[0-9]+", s):
        return int(s)
    if s.startswith(("[", "{", "|", ">")) or s.endswith(":"):
        raise Unmeasurable(f"YAML subset cannot read scalar {s!r}")
    return s


def _split_flow(inner: str) -> list[str]:
    """Split a flow-sequence body on top-level commas, respecting quotes."""
    parts, buf, depth, quote = [], [], 0, None
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in "[{(":
            depth += 1
            buf.append(ch)
        elif ch in "]})":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return parts


def _kv(line: str) -> tuple[str, str]:
    """One ``key: value`` line (or a key with an empty value) -> ``(key, value_or_empty)``."""
    m = re.match(r"^([^:]+):(?:\s+(.*))?$", line)
    if not m:
        raise Unmeasurable(f"YAML subset cannot read line {line!r}")
    return m.group(1).strip(), (m.group(2) or "").strip()


def _tokenize(text: str) -> list[tuple[int, str]]:
    lines = []
    for raw in text.splitlines():
        stripped = raw.rstrip()
        if not stripped.strip() or stripped.lstrip().startswith("#"):
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append((indent, stripped.lstrip(" ")))
    return lines


def _parse_block(lines: list[tuple[int, str]], start: int, indent: int):
    """Parse one block node (mapping or sequence) beginning at ``start``, of ``indent``."""
    pos = start
    if pos >= len(lines):
        return {}, pos
    if lines[pos][0] != indent:
        raise Unmeasurable(f"YAML subset: bad indent at {lines[pos][1]!r}")
    if lines[pos][1].startswith("-"):
        return _parse_seq(lines, pos, indent)
    return _parse_map(lines, pos, indent)


def _parse_map(lines, pos, indent):
    out: dict = {}
    while pos < len(lines):
        cur_indent, content = lines[pos]
        if cur_indent < indent:
            break
        if cur_indent != indent:
            raise Unmeasurable(f"YAML subset: bad indent at {content!r}")
        if content.startswith("-"):
            break
        key, value = _kv(content)
        if value == "":
            pos += 1
            if pos < len(lines) and lines[pos][0] > indent:
                out[key], pos = _parse_block(lines, pos, lines[pos][0])
            else:
                out[key] = None
        else:
            out[key] = _yaml_scalar(value)
            pos += 1
    return out, pos


def _parse_seq(lines, pos, indent):
    out: list = []
    while pos < len(lines):
        cur_indent, content = lines[pos]
        if cur_indent < indent:
            break
        if cur_indent != indent or not (content.startswith("- ") or content == "-"):
            break
        if content == "-":
            pos += 1
            if pos < len(lines) and lines[pos][0] > indent:
                item, pos = _parse_block(lines, pos, lines[pos][0])
                out.append(item)
            else:
                out.append(None)
            continue
        rest = content[2:].strip()
        # An item is a mapping only when its text opens with a simple ``key:`` (the keys this
        # schema uses are lowercase identifiers); a path scalar never does. A mapping item may
        # span the deeper lines that follow it, which are its sibling keys.
        if re.match(r"^[a-z_][a-z0-9_-]*:", rest):
            item: dict = {}
            key, value = _kv(rest)
            if value == "":
                pos += 1
                if pos < len(lines) and lines[pos][0] > indent:
                    item[key], pos = _parse_block(lines, pos, lines[pos][0])
                else:
                    item[key] = None
            else:
                item[key] = _yaml_scalar(value)
                pos += 1
            while pos < len(lines) and lines[pos][0] > indent \
                    and not (lines[pos][1].startswith("- ") or lines[pos][1] == "-"):
                key2, value2 = _kv(lines[pos][1])
                if value2 == "":
                    pos += 1
                    if pos < len(lines) and lines[pos][0] > indent:
                        item[key2], pos = _parse_block(lines, pos, lines[pos][0])
                    else:
                        item[key2] = None
                else:
                    item[key2] = _yaml_scalar(value2)
                    pos += 1
            out.append(item)
        else:
            out.append(_yaml_scalar(rest))
            pos += 1
    return out, pos


def load_yaml(path: Path) -> dict:
    """The supported YAML subset of ``path`` as a mapping, or ``Unmeasurable``."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise Unmeasurable(f"cannot read {path}: {exc}") from exc
    lines = _tokenize(text)
    if not lines:
        return {}
    node, pos = _parse_block(lines, 0, lines[0][0])
    if pos != len(lines):
        raise Unmeasurable(f"YAML subset: unparsed line {lines[pos][1]!r} in {path}")
    if not isinstance(node, dict):
        raise Unmeasurable(f"YAML subset: {path} must be a mapping at the top level")
    return node


# ------------------------------------------------------------------------------------------- glob matching


def glob_regex(pattern: str) -> re.Pattern:
    """A glob -> a regex matching one repo-relative posix path, segment by segment.

    ``**`` crosses directories (``a/**`` matches ``a/b`` and ``a/b/c``), ``*`` matches within a
    segment, ``?`` matches one character, everything else is literal.
    """
    out, i, n = [], 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:[^/]*/)*")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(path: str, globs: list[str], compiled: dict[str, re.Pattern]) -> bool:
    return any(compiled.setdefault(g, glob_regex(g)).match(path) for g in globs)


# ---------------------------------------------------------------------------------------------- git helpers


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise Unmeasurable(f"git {' '.join(args)} failed in {repo}: {proc.stderr.strip()}")
    return proc.stdout


def top_level(repo: Path) -> Path:
    return Path(_git(repo, "rev-parse", "--show-toplevel").strip()).resolve()


def tracked_files(repo: Path) -> list[str]:
    return _git(repo, "ls-files", "-z").split("\x00")[:-1]


def changed_files(repo: Path, base: str, head: str) -> list[str]:
    return _git(repo, "diff", "--name-only", "--find-renames", base, head).splitlines()


def head_date(repo: Path, head: str) -> str:
    """The head commit's committer date as an ISO date (YYYY-MM-DD), for claim staleness."""
    return _git(repo, "log", "-1", "--format=%cs", head).strip()


def commit_bodies(repo: Path, base: str, head: str) -> list[str]:
    return _git(repo, "log", "--format=%B%x00", f"{base}..{head}").split("\x00")


# ----------------------------------------------------------------------------------------------- the model


def schema_problems(capabilities: dict) -> list[str]:
    """Why the map's shape is wrong, if it is. A wrong shape is unmeasurable, not a finding."""
    problems = []
    if not isinstance(capabilities, dict):
        return ["the map document is not a mapping"]
    caps = capabilities.get("capabilities")
    if not isinstance(caps, dict) or not caps:
        problems.append("the map has no capabilities mapping")
        return problems
    for cap_id, cap in caps.items():
        if not isinstance(cap, dict):
            problems.append(f"{cap_id}: not a mapping")
            continue
        for field, wanted in CAP_SCHEMA.items():
            if field not in cap:
                problems.append(f"{cap_id}: missing field {field!r}")
            elif not isinstance(cap[field], wanted):
                problems.append(f"{cap_id}: field {field!r} is not {wanted.__name__}")
        if cap.get("blog_policy") not in BLOG_POLICIES:
            problems.append(f"{cap_id}: blog_policy {cap.get('blog_policy')!r} not one of {BLOG_POLICIES}")
    allow = capabilities.get("unmapped_allowlist")
    if not isinstance(allow, list):
        problems.append("unmapped_allowlist is not a list")
    else:
        for entry in allow:
            if not isinstance(entry, dict) or "path" not in entry or "reason" not in entry:
                problems.append(f"unmapped_allowlist entry {entry!r} lacks path/reason")
    return problems


def parse_claims(text: str) -> dict[str, dict]:
    """The claim registry's rows, id -> {area, certified}, read from its markdown table."""
    out: dict[str, dict] = {}
    for line in text.splitlines():
        if not line.startswith("| C-"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 8:
            raise Unmeasurable(f"claims.md row has {len(cells)} cells, expected 8: {line[:60]!r}")
        out[cells[0]] = {"area": cells[5], "certified": cells[7]}
    if not out:
        raise Unmeasurable("claims.md has no claim rows")
    return out


def _claim_cover(claims_in_map: dict[str, list[str]]) -> dict[str, list[str]]:
    """claim id -> capability ids that reference it (reverse of the map's claims lists)."""
    cover: dict[str, list[str]] = {}
    for cap_id, claims in claims_in_map.items():
        for claim in claims:
            cover.setdefault(claim, []).append(cap_id)
    return cover


def load_exceptions(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    doc = load_yaml(path)
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        raise Unmeasurable(f"exceptions file {path} must be a mapping with schema: 1")
    return doc.get("exceptions") or []


def exception_problems(exceptions: list[dict], today: str) -> list[str]:
    """Why an exception is not a valid, non-expired waiver."""
    problems = []
    for exc in exceptions:
        if not isinstance(exc, dict):
            problems.append(f"exception is not a mapping: {exc!r}")
            continue
        if not exc.get("id") or not exc.get("reason") or not exc.get("expires"):
            problems.append(f"exception {exc.get('id')!r} lacks id/reason/expires")
            continue
        expires = str(exc["expires"])
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
            problems.append(f"exception {exc['id']} has a non-ISO expires date {expires!r}")
            continue
        if expires < today:
            problems.append(f"exception {exc['id']} expired on {expires}")
        waives = exc.get("waives") or []
        if not isinstance(waives, list) or any(w not in WAIVABLE for w in waives):
            problems.append(f"exception {exc['id']} waives {waives!r}, not a subset of {WAIVABLE}")
    return problems


def _exception_covers(exceptions: list[dict], kind: str, capability: str | None, today: str) -> bool:
    for exc in exceptions:
        if not isinstance(exc, dict):
            continue
        if kind not in (exc.get("waives") or []):
            continue
        if str(exc.get("expires") or "") < today:
            continue
        scope = exc.get("scope") or {}
        if isinstance(scope, dict) and scope.get("capability") not in (None, capability):
            continue
        return True
    return False


# ---------------------------------------------------------------------------------------------- the check


def build_report(repo: Path, base: str | None, head: str | None, map_path: Path, exceptions_path: Path | None):
    top = top_level(repo)
    map_doc = load_yaml(map_path)
    problems = schema_problems(map_doc)
    if problems:
        raise Unmeasurable(f"malformed capability map {map_path}: {'; '.join(problems)}")
    capabilities = map_doc["capabilities"]
    allow = map_doc.get("unmapped_allowlist") or []
    compiled: dict[str, re.Pattern] = {}
    claims_text = (top / DEFAULT_CLAIMS).read_text(encoding="utf-8")
    claims = parse_claims(claims_text)
    exceptions = load_exceptions(exceptions_path)
    today = _dt.date.today().isoformat()

    findings: list[dict] = []

    def cap_of_path(path: str, field: str) -> set[str]:
        return {cid for cid, cap in capabilities.items()
                if matches(path, cap.get(field) or [], compiled)}

    # referential integrity: both directions.
    for cap_id, cap in capabilities.items():
        for claim in cap.get("claims") or []:
            if claim not in claims:
                findings.append({"kind": "missing-claim", "failing": True,
                                 "path": map_path.name, "message": f"{cap_id} names claim {claim}, absent from docs/claims.md"})
    cover = _claim_cover({cid: c.get("claims") or [] for cid, c in capabilities.items()})
    for claim in claims:
        if claim not in cover:
            findings.append({"kind": "orphan-claim", "failing": True,
                             "path": DEFAULT_CLAIMS, "message": f"claim {claim} maps to no capability"})

    # required surfaces: every referenced path glob resolves to at least one tracked file.
    files = tracked_files(top)
    for cap_id, cap in capabilities.items():
        for field in PATH_FIELDS:
            for glob in cap.get(field) or []:
                if field == "claims":
                    continue
                if not any(matches(f, [glob], compiled) for f in files):
                    findings.append({"kind": "missing-surface", "failing": True,
                                     "path": map_path.name,
                                     "message": f"{cap_id}.{field} glob {glob!r} matches no tracked file"})

    # unmapped paths: every tracked file is mapped, or allowlisted.
    for f in files:
        if matches(f, [a["path"] for a in allow], compiled):
            continue
        code_caps = cap_of_path(f, "code")
        if code_caps:
            continue
        any_caps = cap_of_path(f, "code") | cap_of_path(f, "tests") | cap_of_path(f, "docs") \
            | cap_of_path(f, "pins") | cap_of_path(f, "golden")
        is_code = f.startswith(CODE_ROOTS)
        if is_code:
            findings.append({"kind": "unmapped-code", "failing": True, "path": f,
                             "message": f"code path {f} maps to no capability and is not allowlisted"})
        elif not any_caps:
            findings.append({"kind": "unmapped-other", "failing": False, "path": f,
                             "message": f"path {f} maps to no capability and is not allowlisted"})

    # exceptions: schema and expiry.
    for problem in exception_problems(exceptions, today):
        findings.append({"kind": "stale-exemption", "failing": True,
                         "path": exceptions_path.name if exceptions_path else DEFAULT_EXCEPTIONS,
                         "message": problem})

    # change-mode findings.
    if base is not None and head is not None:
        changed = changed_files(top, base, head)
        head_day = head_date(top, head)
        bodies = commit_bodies(top, base, head)
        trailers: set[str] = set()
        for body in bodies:
            for line in body.splitlines():
                m = re.match(r"^Capability:\s*(.+)$", line.strip())
                if m:
                    trailers.update(re.split(r"[,\s]+", m.group(1).strip()))

        changed_code_caps: set[str] = set()
        for f in changed:
            if not f.startswith(CODE_ROOTS):
                continue
            if matches(f, [a["path"] for a in allow], compiled):
                continue  # allowlisted infra: no capability, no default-deny, no delta
            caps = cap_of_path(f, "code")
            if not caps:
                findings.append({"kind": "unmapped-code", "failing": True, "path": f,
                                 "message": f"changed code path {f} maps to no capability (default-deny)"})
            changed_code_caps |= caps

        for cid in sorted(changed_code_caps):
            cap = capabilities[cid]
            if cap.get("delta_required") and cid not in trailers \
                    and not _exception_covers(exceptions, "delta_record", cid, today):
                findings.append({"kind": "missing-delta", "failing": True, "path": cid,
                                 "message": f"capability {cid} code changed but no Capability: trailer names it"})

            for claim in cap.get("claims") or []:
                certified = claims[claim]["certified"]
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", certified):
                    continue
                if certified < head_day and not _exception_covers(exceptions, "recertification", cid, today):
                    findings.append({"kind": "stale-claim", "failing": True, "path": claim,
                                     "message": f"claim {claim} (certified {certified}) is stale: capability {cid} "
                                                f"code changed after {head_day}"})

    failing = [f for f in findings if f["failing"]]
    return {"repo": str(top), "base": base, "head": head, "map": str(map_path),
            "findings": findings, "failing": failing,
            "counts": {k: sum(1 for f in findings if f["kind"] == k) for k in sorted({f["kind"] for f in findings})}}


def _print(report: dict, json_out: bool) -> None:
    if json_out:
        print(json.dumps(report, indent=1))
        return
    if not report["findings"]:
        print("clean: 0 findings")
        return
    for f in report["findings"]:
        mark = "F" if f["failing"] else "note"
        print(f"{mark}: {f['kind']}: {f['path']}: {f['message']}")
    print(f"{len(report['failing'])} failing finding(s), {len(report['findings']) - len(report['failing'])} noted")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, default=Path("."), help="repository to check (default: current directory)")
    ap.add_argument("--base", help="base commit of the change")
    ap.add_argument("--head", help="head commit of the change")
    ap.add_argument("--map", type=Path, default=Path(DEFAULT_MAP), help="capability map YAML")
    ap.add_argument("--exceptions", type=Path, default=Path(DEFAULT_EXCEPTIONS),
                    help="owner's expiring exceptions YAML")
    ap.add_argument("--report", action="store_true", help="report findings but never fail (non-failing)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    a = ap.parse_args(argv)

    repo = a.repo.resolve()
    if not repo.is_dir():
        print(f"change-impact: unmeasurable: no such directory: {repo}", file=sys.stderr)
        return 2
    if (a.base is None) != (a.head is None):
        print("change-impact: unmeasurable: --base and --head must be given together", file=sys.stderr)
        return 2

    map_path = a.map if a.map.is_absolute() else repo / a.map
    if not map_path.is_file():
        print(f"change-impact: unmeasurable: map not found: {map_path}", file=sys.stderr)
        return 2
    exceptions_path = a.exceptions if a.exceptions.is_absolute() else repo / a.exceptions
    if a.exceptions is not None and not exceptions_path.is_file():
        print(f"change-impact: unmeasurable: exceptions file not found: {exceptions_path}", file=sys.stderr)
        return 2

    try:
        report = build_report(repo, a.base, a.head, map_path,
                              exceptions_path if exceptions_path.is_file() else None)
    except (Unmeasurable, OSError) as exc:
        if a.json:
            print(json.dumps({"error": str(exc)}))
        else:
            print(f"change-impact: unmeasurable: {exc}", file=sys.stderr)
        return 2

    _print(report, a.json)
    if a.report:
        return 0
    return 1 if report["failing"] else 0


if __name__ == "__main__":
    sys.exit(main())
