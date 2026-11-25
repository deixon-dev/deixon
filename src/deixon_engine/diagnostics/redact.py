"""Redaction: project tokens become neutral names, and the scan proves it.

Mining is exhaustive over the raw texts (every word-like token that is not
a language keyword, a conventional name, a single character, or digits), so
every spelling variant becomes its own token. Renaming is longest-first so
composites map wholly. Anything the map leaves behind is either a leak (an
original token surviving in the redacted tree) or an unknown (an unmapped
identifier the person must map or explicitly allowlist with a reason).
Default-deny: filing requires zero leaks and zero unaccounted unknowns.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import IssueRefused
from .bundle import load_manifest

WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")

TLA_KEYWORDS = frozenset("""
MODULE EXTENDS INSTANCE LOCAL CONSTANT CONSTANTS VARIABLE VARIABLES ASSUME ASSUMPTION
AXIOM THEOREM LEMMA PROPOSITION COROLLARY PROOF QED OBVIOUS OMITTED BY DEF SUFFICES
HAVE TAKE WITNESS PICK USE HIDE RECURSIVE TRUE FALSE BOOLEAN STRING IF THEN ELSE CASE
OTHER LET IN CHOOSE DOMAIN SUBSET UNION INTERSECT EXCEPT ENABLED UNCHANGED Head Tail
Append Len Seq SubSeq SelectSeq Len Nat Int Real Infinity Print Assert Len Prime
TLC TLCExt Integers Naturals Sequences FiniteSets Bags IOUtils TLCGet TLCSet
INIT NEXT INITS NEXTS INVARIANT INVARIANTS PROPERTY PROPERTIES CONSTRAINT CONSTRAINTS
ACTION_CONSTRAINT CHECK_DEADLOCK ALIAS VIEW SYMMETRY CONSTANTDEF QR_Q
""".split())

ALLOY_KEYWORDS = frozenset("""
sig fact assert pred fun run check for but exactly extends in set lone one some no all
disj let not and or implies iff else Int String seq ord univ iden none sum plus minus
mul div rem card no some lone one abstract enum open as private this module seq_ord
Int_bitwidth overlaps all_ints min max next prev first last rest ints
""".split())

CONVENTIONAL = frozenset("""
Init Next Spec TypeOK Done Stuttering pc InitNext Temporal Config FiniteSet NatSet
tla cfg als tla2sany StandardModules
""".split())

def _keywords() -> frozenset:
    return TLA_KEYWORDS | ALLOY_KEYWORDS | CONVENTIONAL


def mine_tokens(texts: list[str]) -> list[str]:
    """Every word-like token that could be project vocabulary, sorted."""
    words: set[str] = set()
    for t in texts:
        words.update(WORD_RE.findall(t))
    kw = _keywords()
    return sorted(w for w in words
                  if len(w) >= 2 and not w.isdigit() and w not in kw
                  and not (w.startswith("__") and w.endswith("__")))


def _style(token: str) -> str:
    core = token.lstrip("_")
    if core.isupper():
        return "S"
    if core[:1].isupper():
        return "T"
    return "v"


def make_map(tokens: list[str], used: set[str], pins: dict[str, str] | None = None) -> dict[str, str]:
    """Neutral names per style class (S/T/v + number), deterministic. Pins win."""
    pins = pins or {}
    for k, v in pins.items():
        if not IDENT_RE.match(v) or v in _keywords():
            raise IssueRefused(f"pinned replacement {v!r} for {k!r} is not a usable identifier")
    taken = set(used) | set(pins.values())
    counters: dict[str, int] = {}
    mapping = dict(pins)
    for tok in sorted(set(tokens) - set(pins)):
        prefix = _style(tok)
        n = counters.get(prefix, 0) + 1
        while f"{prefix}{n}" in taken:
            n += 1
        counters[prefix] = n
        name = f"{prefix}{n}"
        taken.add(name)
        mapping[tok] = name
    return mapping


def _read_text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise IssueRefused(f"{path.name} is not UTF-8 text: convert it to text or drop it from the bundle")


def _apply_to_text(text: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return text
    pattern = re.compile(r"\b(" + "|".join(re.escape(k) for k in
                                           sorted(mapping, key=len, reverse=True)) + r")\b")
    return pattern.sub(lambda m: mapping[m.group(1)], text)


def redact_bundle(bundle: str | Path, rename_map: dict[str, str] | None = None,
                  allowlist: dict[str, str] | None = None) -> dict:
    """Write redacted/ with the map applied (plus path renames), then scan."""
    bundle = Path(bundle)
    load_manifest(bundle)
    raw = bundle / "raw"
    allowlist = allowlist or {}
    for tok, reason in allowlist.items():
        if not reason or not reason.strip():
            raise IssueRefused(f"allowlisted {tok!r} needs a recorded reason")
    texts = []
    for p in sorted(raw.rglob("*")):
        if p.is_file():
            texts.append(_read_text(p))
    manifest = load_manifest(bundle)
    file_texts = list(texts)
    texts.append(" ".join([manifest.get("note", ""), manifest.get("tool", ""),
                           json.dumps(manifest.get("args", {}))]))
    file_paths = [str(p.relative_to(raw)) for p in raw.rglob("*") if p.is_file()]
    mined = mine_tokens(texts + file_paths)
    file_tokens = set(mine_tokens(file_texts + file_paths))
    used = set(WORD_RE.findall("\n".join(texts)))
    mapping = make_map([t for t in mined if t not in allowlist], used, rename_map)
    red = bundle / "redacted"
    if red.exists():
        for p in sorted(red.rglob("*")):
            if p.is_file():
                p.unlink()
    for p in sorted(raw.rglob("*")):
        if not p.is_file():
            continue
        rel = _apply_to_text(str(p.relative_to(raw)).replace("/", "\x00"), mapping).replace("\x00", "/")
        dest = red / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_apply_to_text(_read_text(p), mapping))
    (bundle / "map.json").write_text(json.dumps({"map": mapping, "allowlist": allowlist,
                                                 "suggested": mined,
                                                 "file_tokens": sorted(file_tokens)}, indent=2))
    report = leak_scan(bundle)
    report["suggested"] = mined
    return report


def leak_scan(bundle: str | Path) -> dict:
    """Original tokens surviving in redacted bytes (leaks) + unmapped identifiers (unknowns)."""
    bundle = Path(bundle)
    mf = bundle / "map.json"
    if not mf.is_file():
        raise IssueRefused("no map.json: run redact_issue_bundle before scanning")
    saved = json.loads(mf.read_text())
    mapping, allowlist = saved["map"], saved.get("allowlist", {})
    red = bundle / "redacted"
    leaks, seen_texts = [], []
    for p in sorted(red.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(red))
        for tok in mapping:
            if tok in rel:
                leaks.append({"token": tok, "file": rel, "line": 0})
        text = _read_text(p)
        seen_texts.append(text)
        for i, line in enumerate(text.splitlines(), 1):
            for tok in mapping:
                if tok in line:
                    leaks.append({"token": tok, "file": rel, "line": i})
    values = set(mapping.values())
    unknowns = [w for w in mine_tokens(seen_texts) if w not in values and w not in allowlist]
    for p in sorted(red.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(red))
        for i, line in enumerate(_read_text(p).splitlines(), 1):
            for run in re.findall(r"[^\x00-\x7F]{2,}", line):
                unknowns.append(f"non-ascii:{rel}:{i}:{run[:20]}")
    uncovered = []
    for p in sorted((bundle / "raw").rglob("*")):
        if not p.is_file():
            continue
        rel = _apply_to_text(str(p.relative_to(bundle / "raw")).replace("/", "\x00"),
                             mapping).replace("\x00", "/")
        if not (red / rel).is_file():
            uncovered.append(str(p.relative_to(bundle / "raw")))
    report = {"leaks": leaks, "unknowns": sorted(set(unknowns)), "uncovered": uncovered,
              "allowlisted": sorted(allowlist),
              "clean": not leaks and not unknowns and not uncovered}
    (bundle / "leak.json").write_text(json.dumps(report, indent=2))
    return report
