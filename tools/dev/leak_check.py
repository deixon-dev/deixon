#!/usr/bin/env python3
"""Scan a tree bound for the public tool repo for content that must not be published.

    leak_scan.py --root DIR [--deny FILE] [--allow FILE] [--json OUT]
    leak_scan.py selftest

Generic rules (public: they name no private folder):
  home-path      /Users/<name>/, /home/<name>/ (absolute home paths; "~/folder" in instructions is fine; specific
                 folder names belong in a caller's deny list)
  scratch-path   /private/tmp/, /private/var/folders/, /var/folders/ (machine temp paths)
  email          any address except @example.com/.org/.net, .invalid, .test, users.noreply.github.com,
                 noreply@anthropic.com
With --deny, every line of FILE (case-insensitive; a # at a word start begins a comment, so repo#123 is a token) is
a forbidden token. The caller supplies the deny list; this repository does not hold one, and the scan says nothing
about what a deny list names.
With --allow, each line "RULE PATH[:LINE]" accepts one hit, or "RULE PATH ~ SNIPPET" accepts a hit on any
line containing SNIPPET (so an allowed line survives edits above it); accepted hits are reported but don't fail.
Exits 1 on any unaccepted hit. Binary files are skipped, and so are environment droppings
(.git, virtualenvs, build/, dist/, target/, egg-info, __pycache__, .pytest_cache,
node_modules):
they are git-barred, so they cannot leak through a commit, and scanning them only flags
third-party bytes.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

GENERIC = [
    ("home-path", re.compile(r"/Users/[A-Za-z0-9._-]+/|/home/[a-z0-9._-]+/")),
    ("scratch-path", re.compile(r"/private/tmp/|/private/var/folders/|(?<!private)/var/folders/")),
]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMAIL_OK = re.compile(r"@(?:example\.(?:com|org|net)|[^@\s]*\.invalid|[^@\s]*\.test|users\.noreply\.github\.com)$|"
                      r"^noreply@anthropic\.com$", re.I)


def load_list(path: Path | None) -> list[str]:
    if not path:
        return []
    out = []
    for line in path.read_text().splitlines():
        line = re.split(r"(?:^|\s)#", line, maxsplit=1)[0].strip()   # "#" starts a comment only at a word start
        if line:
            out.append(line)
    return out


SKIP_DIRS = {".git", ".venv", "venv", "build", "dist", "target", "__pycache__", ".pytest_cache",
             "node_modules"}


def _skipped(parts) -> bool:
    return any(p in SKIP_DIRS or p.endswith(".egg-info") for p in parts)


def scan(root: Path, deny: list[str]) -> list[dict]:
    deny_re = [(d, re.compile(re.escape(d), re.I)) for d in deny]
    hits = []
    for f in sorted(p for p in root.rglob("*") if p.is_file() and not _skipped(p.relative_to(root).parts)):
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        rel = f.relative_to(root).as_posix()
        for i, line in enumerate(lines, 1):
            for rule, pat in GENERIC:
                for m in pat.finditer(line):
                    hits.append({"rule": rule, "path": rel, "line": i, "match": m.group(0), "text": line})
            for m in EMAIL.finditer(line):
                if not EMAIL_OK.search(m.group(0)):
                    hits.append({"rule": "email", "path": rel, "line": i, "match": m.group(0), "text": line})
            for d, pat in deny_re:
                if pat.search(line):
                    hits.append({"rule": "deny", "path": rel, "line": i, "match": d, "text": line})
    return hits


def accepted(hit: dict, allow: list[str]) -> bool:
    for a in allow:
        rule, _, where = a.partition(" ")
        if rule != hit["rule"]:
            continue
        if " ~ " in where:
            p, _, snip = where.partition(" ~ ")
            if p == hit["path"] and snip and snip in hit.get("text", ""):
                return True
            continue
        p, _, ln = where.partition(":")
        if p == hit["path"] and (not ln or int(ln) == hit["line"]):
            return True
    return False


def selftest() -> int:
    plants = {"home-path": "at /Users/someone/x", "scratch-path": "out /private/" + "tmp/x",
              "email": "mail a.person@mailhost.net", "deny": "the HeldOutProject case"}
    ok = True
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "clean.py").write_text("x = 1  # ~/.cache/tool, ~/driver-keys, /tmp/work, noreply@anthropic.com, a@b.invalid\n")
        if scan(root, ["heldoutproject"]):
            print("control: FALSE POSITIVE", scan(root, ["heldoutproject"]))
            ok = False
        else:
            print("control (clean file): passes")
        for rule, text in plants.items():
            (root / "plant.txt").write_text(text + "\n")
            fired = any(h["rule"] == rule for h in scan(root, ["heldoutproject"]))
            print(f"{rule}: {'fires' if fired else 'DID NOT FIRE'}")
            ok &= fired
        (root / "plant.txt").write_text(plants["email"] + "\n")
        hits = scan(root, [])
        ok &= all(accepted(h, ["email plant.txt:1"]) for h in hits) and bool(hits)
        print("allow list: " + ("accepts the named hit" if ok else "FAILED"))
        (root / "moved.txt").write_text("padding\nthe HeldOutProject guard line\n")
        moved = [h for h in scan(root, ["heldoutproject"]) if h["path"] == "moved.txt"]
        snip_ok = (len(moved) == 1 and moved[0]["line"] == 2
                   and accepted(moved[0], ["deny moved.txt ~ HeldOutProject guard line"]))
        (root / "moved.txt").write_text("the HeldOutProject case elsewhere\n")
        moved2 = [h for h in scan(root, ["heldoutproject"]) if h["path"] == "moved.txt"]
        snip_ok = snip_ok and len(moved2) == 1 and not accepted(
            moved2[0], ["deny moved.txt ~ HeldOutProject guard line"])
        print("allow ~snippet: " + ("accepts the moved line, refuses other lines" if snip_ok else "FAILED"))
        ok &= snip_ok
        (root / ".venv" / "bin").mkdir(parents=True)
        (root / ".venv" / "bin" / "activate").write_text("#!/Users/someone/x\nmail a.person@mailhost.net\n")
        venv_hits = [h for h in scan(root, ["heldoutproject"]) if h["path"].startswith(".venv/")]
        print(".venv skip: " + ("passes" if not venv_hits else f"FAILED {venv_hits}"))
        ok &= not venv_hits
    return 0 if ok else 1


def main() -> int:
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--deny", type=Path)
    ap.add_argument("--allow", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    hits = scan(a.root, load_list(a.deny))
    allow = load_list(a.allow)
    bad = [h for h in hits if not accepted(h, allow)]
    if a.json:
        a.json.write_text(json.dumps({"hits": hits, "unaccepted": len(bad)}, indent=1) + "\n")
    by_rule: dict[str, int] = {}
    for h in bad:
        by_rule[h["rule"]] = by_rule.get(h["rule"], 0) + 1
    for h in bad[:40]:
        print(f"{h['rule']}: {h['path']}:{h['line']}: {h['match']}")
    print(f"{len(bad)} unaccepted hit(s) {json.dumps(by_rule, sort_keys=True)}; {len(hits) - len(bad)} accepted")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
