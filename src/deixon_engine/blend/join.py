"""The join: one quoted obligation against one located code path, scored and either speced or refused.

A row is a **candidate**, not a bug. It carries the anchor (quote, ``file:line``), the resolved subject, the
entry point the subject's description is scoped to, the located consume sites and the guards the reader found,
and the design's four evidenced components:

* **S** severity of the modality (the lexicon's number, not CVSS);
* **R** reachability, by the design's fact rule: ``1.0`` when the resolved entry *is* the registered handler of the
  named tool or a manifest-declared entry point (a lookup on the manifest and the registry), ``0.7`` internal
  caller-resolved, ``0.3`` conditional/unresolved dispatch, ``0`` no code path;
* **C** control gap: ``1.0`` when no located consume of the subject sits under a guard, ``0.6`` when some do and
  some do not, ``0`` when every one does;
* **N** novelty by **span**, never by similarity: disjoint from the code-only spans ``1.0``, overlapping with a
  newly quoted obligation ``0.5``, the same span ``0``. The spans are printed with the row.

``priority = 100 × (0.35S + 0.25R + 0.25C + 0.15N)``, floored, and a candidate is speced only when
``priority ≥ 60`` **and** ``R ≥ 0.7`` **and** (``C > 0`` or the S6 census printed its scope and passed its
guarded-writer control). Everything else is a refusal row with a reason from the closed list.

The row never says an instruction set and a codebase correspond or fail to correspond, and never that a model
obeys an instruction: it says that, at the located path, the quoted obligation has — or has not — an enforcing
code path, and it prints the universe it looked in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .anchors import Anchor
from .code import Reader, Site
from .errors import Refused

_IDENT_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: A subject located at more sites than this is not attributable to one obligation: the row is refused rather than
#: printed as a wall of sites, and the count is what makes the refusal checkable.
MAX_SUBJECT_SITES = 12


@dataclass
class SubjectReading:
    """What the code half says about one subject of an anchor."""

    subject: str
    consumes: list[Site] = field(default_factory=list)
    not_in_scope: list[Site] = field(default_factory=list)
    guarded: list[Site] = field(default_factory=list)
    unguarded: list[Site] = field(default_factory=list)
    raises: list[Site] = field(default_factory=list)
    declarations: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if self.raises:
            return "ENFORCED"
        if not self.consumes:
            return "NO-PATH"
        if not self.unguarded:
            return "ENFORCED"
        return "ABSENT"

    def to_dict(self) -> dict:
        return {"subject": self.subject, "verdict": self.verdict,
                "not_an_option_read": [f"{s.file}:{s.line}" for s in self.not_in_scope],
                "consumes": [c.to_dict() for c in self.consumes],
                "guarded": [f"{c.file}:{c.line}" for c in self.guarded],
                "unguarded": [c.to_dict() for c in self.unguarded],
                "enforcing_actions": [r.to_dict() for r in self.raises],
                "declared_at": self.declarations}


@dataclass
class Row:
    id: str
    anchor: Anchor
    entry_name: str
    entry_file: str
    entry_line: int
    readings: list[SubjectReading]
    s: float
    r: float
    c: float
    n: float
    priority: int
    eligible: bool
    why: str
    spans: list[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if any(r.verdict == "ABSENT" for r in self.readings):
            return "ABSENT"
        if all(r.verdict == "ENFORCED" for r in self.readings):
            return "ENFORCED"
        return "PARTIAL"

    def to_dict(self) -> dict:
        return {"row": self.id, "verdict": self.verdict, "anchor": self.anchor.to_dict(),
                "entry": {"name": self.entry_name, "path": self.entry_file, "line": self.entry_line},
                "subjects": [r.to_dict() for r in self.readings],
                "s": self.s, "r": self.r, "c": self.c, "n": self.n, "priority": self.priority,
                "eligible": self.eligible, "why": self.why, "code_spans": list(self.spans)}


def resolve_entry(anchor: Anchor, boundary, reader: Reader) -> tuple[str, str, int, float, str]:
    """The entry an anchor's heading names, by the allow-listed exact-name lookup on the manifest and the
    registry. Returns ``(name, file, line, tier, how)``; ``tier`` 0.3 when the heading decides nothing."""
    tokens = [t for t in _IDENT_TOKEN.findall(anchor.heading) if len(t) > 2]
    for token in tokens:
        for entry in boundary.entries:
            if token in (entry.name, entry.symbol) and entry.rel:
                declared = (reader.find_declarations(entry.symbol or entry.name)
                            or reader.find_declarations(token))
                if declared:
                    return entry.name, declared[0].file, declared[0].line, entry.tier, \
                        f"manifest/registry name {token!r}, declared at {declared[0].file}:{declared[0].line}"
                return entry.name, entry.rel, entry.line, entry.tier, f"manifest/registry name {token!r}"
    for token in tokens:
        found = reader.find_declarations(token)
        if found:
            first = found[0]
            return token, first.file, first.line, 0.7, f"code declaration {token!r} (internal caller-resolved)"
    return "", "", 0, 0.3, ("the heading names no entry the registry or the code declares: dispatch unresolved"
                            if anchor.heading else "the anchor sits under no heading")


def read_subject(subject: str, reader: Reader, scope_file: str) -> SubjectReading:
    """Every consume site of ``subject`` inside the anchored entry's file, and whether a guard is on its path.

    A consume is guarded when a guard encloses it, or when a guard **in the same function, before it** names the
    subject — the ``if (!valid(x)) throw`` shape. Nothing else counts: a guard that names a different value is not
    read as covering this one, which is the conservative direction (it loses findings, never invents them)."""
    reading = SubjectReading(subject=subject)
    reading.declarations = [f"{d.file}:{d.line}" for d in reader.find_declarations(subject)]
    tree_sites = reader.all_sites()
    sites = [s for s in tree_sites if not scope_file or s.file == scope_file]
    guards = [s for s in sites if s.kind == "guard" and subject in s.names]
    constructors = {s.func for s in sites if s.kind == "decl" and s.text in ("constructor", "__init__")}
    # The code calling *through* the value ("options.generateMask(mask)") is the enforcing action for an obligation
    # about a callback being invoked, wherever in the tree it lives: the entry's own file need not hold it.
    # A callback obligation is met where the code *invokes* the value. Constructing it (``new this.options.X(..)``)
    # is not an invocation and not a check: it is the use the obligation is about.
    reading.raises = [s for s in tree_sites if s.kind == "consume" and not s.is_new
                      and subject in s.option_reads and s.callee.endswith(subject)]
    for site in sites:
        if site.kind != "consume" or subject not in site.names:
            continue
        if subject not in site.option_reads and not site.callee.endswith(subject):
            reading.not_in_scope.append(site)     # the name appears, but not as this entry's option
            continue
        reading.consumes.append(site)
        on_path = any(g.line <= site.line and g.func == site.func for g in guards)
        # A guard in the constructor is on the object's path too: an option checked once, when the object is built,
        # is checked for every method that reads it. The site is still printed, so a reader can disagree.
        at_construction = any(g.func in constructors for g in guards)
        (reading.guarded if (site.guards or on_path or at_construction) else reading.unguarded).append(site)
    if not reading.consumes:
        reading.raises = reading.raises or [s for s in sites if s.kind == "raise" and subject in s.names]
    return reading


def novelty(anchor: Anchor, spans: list[tuple[str, int]], code_only_spans) -> tuple[float, str]:
    """N by span overlap, never by similarity: disjoint 1.0, overlapping 0.5, the same span 0."""
    if not code_only_spans:
        return 1.0, "no code-only span overlaps: disjoint, new = 1.0"
    mine = {(f, ln) for f, ln in spans}
    same_file = {(f, ln) for f, ln in code_only_spans if f in {m for m, _ in mine}}
    if mine & same_file:
        return 0.0, f"the same span is already a code-only proposal ({sorted(mine & same_file)}): duplicate"
    if same_file:
        return 0.5, (f"a code-only span touches the same file ({sorted(same_file)}), with a newly quoted "
                     "obligation: refine = 0.5")
    return 1.0, "disjoint from every code-only span: new = 1.0"


def score(s: float, r: float, c: float, n: float) -> int:
    return int(100 * (0.35 * s + 0.25 * r + 0.25 * c + 0.15 * n))


def join(anchors, boundary, reader: Reader, *, code_only_spans=None, census=None) -> tuple[list[Row], list[Refused]]:
    """Join every anchor to the code half: a scored row where both halves meet, a refusal where they do not."""
    rows: list[Row] = []
    refusals: list[Refused] = []
    census_ok = bool(census is not None and census.control.get("verdict") == "PASSED")
    for anchor in anchors:
        name, rel, line, tier, how = resolve_entry(anchor, boundary, reader)
        readings: list[SubjectReading] = []
        block: list[Refused] = []
        for subject in anchor.subjects:
            if anchor.addressed_to_user:
                block.append(Refused(
                    "no-code-path", f"{anchor.file}:{anchor.line} “{anchor.quote}”", subject,
                    f"the consumed inputs of {rel or 'the tree'}",
                    "an obligation on the code: this sentence puts the duty on its reader (\"by the user\")",
                    "record it as a requirements/duty row, or anchor the sentence that binds the code"))
                continue
            reading = read_subject(subject, reader, rel)
            if len(reading.consumes) > MAX_SUBJECT_SITES:
                block.append(Refused(
                    "ambiguous-or-unresolved-subject", f"{anchor.file}:{anchor.line} “{anchor.quote}”", subject,
                    f"{len(reading.consumes)} consume sites in {rel or 'the tree'}",
                    "a subject attributable to one obligation: this name resolves to "
                    f"{len(reading.consumes)} sites (first: "
                    f"{', '.join(f'{c.file}:{c.line}' for c in reading.consumes[:3])})",
                    "anchor the specific call the obligation governs"))
                continue
            if reading.verdict == "NO-PATH":
                elsewhere = reader.consumes(subject)
                if elsewhere:
                    block.append(Refused(
                        "no-both-halves-mismatch",
                        f"{anchor.file}:{anchor.line} “{anchor.quote}”",
                        subject, f"the anchored entry's file ({rel or 'none'}); the subject is used only at "
                        f"{', '.join(f'{c.file}:{c.line}' for c in elsewhere[:5])}",
                        "one path that holds both the obligation and the use",
                        "anchor the obligation's own entry, or name the subject the located path consumes"))
                elif reading.declarations or anchor.declares_cardinality:
                    block.append(Refused(
                        "declaration-only", f"{anchor.file}:{anchor.line} “{anchor.quote}”", subject,
                        f"the consumed inputs of {rel or 'the tree'}",
                        "a code path that consumes the subject: it is declared, not implemented here",
                        "keep the row as a scope note until code consumes the subject"))
                else:
                    block.append(Refused(
                        "ambiguous-or-unresolved-subject", f"{anchor.file}:{anchor.line} “{anchor.quote}”",
                        subject, f"{len(reader.production_files)} production files",
                        "a declaration or a consume of the literal subject (no synonyms are guessed)",
                        "name the subject exactly as the code or the registry spells it"))
                continue
            readings.append(reading)
        if block:
            refusals.extend(block)
            continue
        unguarded = sum(len(r.unguarded) for r in readings)
        total = sum(len(r.consumes) for r in readings)
        c = 1.0 if total and unguarded == total else 0.6 if unguarded else 0.0
        spans = [(s.file, s.line) for r in readings for s in r.consumes]
        n, n_why = novelty(anchor, spans, code_only_spans)
        s = anchor.severity
        pr = score(s, tier, c, n)
        control = all(r.verdict == "ENFORCED" for r in readings)
        eligible = bool(pr >= 60 and tier >= 0.7 and (c > 0 or census_ok) and not control)
        why = (f"S={s} ({anchor.modality}) R={tier} ({how}) C={c} N={n} ({n_why}); threshold 60 and R>=0.7 and "
               f"(C>0 or a passed S6 census)"
               + (" -> a control row: the obligation has an enforcing path in scope, so nothing is speced"
                  if control and pr >= 60 else "" if eligible else " -> not speced"))
        rows.append(Row(id=f"R{len(rows) + 1}", anchor=anchor, entry_name=name or "-", entry_file=rel,
                        entry_line=line, readings=readings, s=s, r=tier, c=c, n=n, priority=pr,
                        eligible=eligible, why=why, spans=[f"{f}:{ln}" for f, ln in spans]))
    return rows, refusals
