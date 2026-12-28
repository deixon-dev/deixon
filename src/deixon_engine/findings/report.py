"""§2.7: the diff-informed report — one renderer, seven blocks, one order, six equations.

The report is a function of three inputs: this round's findings, the store (§2.5), and the change
under review as ``review_diff`` already computes it.  ``relation`` is minted here and by nothing
else, because it is a property of a (finding, change) pair and not of the finding — which is why
it is a sighting field and cannot move a fingerprint.

Two rules in this module are the ones a reviewer should read first.

**No block is capped.**  The renderer takes no count, no top-N and no truncation flag, and a
block that prints fewer rows than it counts fails the arithmetic (§2.7, §4).

**A comparison state is a row attribute, never a block.**  ``new``, ``carried``,
``changed-shape`` and ``relinked`` are printed *in* the row; only ``gone`` is a block, because a
previous finding that is absent has no row of its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import contract as C
from .. import impact as I
from .. import provenance as P
from .store import Comparison, Current, Refused, Sighting, Store

BLOCKS = ("introduced", "in-touched", "outside", "unknown", "suppressed", "gone")
PREDECESSOR_SEPARATOR = "|"      # a merged row's two predecessors, as a rendering would join them
GATE_REACH = ("gate reach: Python and Alloy at site granularity; Java, Go, Node, Lean and TLA+ at "
              "unit granularity (there a gate can fire only on a wholly added unit)")


# --- §2.7 `relation`, one function, four values, and a printed address -----------------------------------------


@dataclass(frozen=True)
class Diff:
    """What ``review_diff`` already computes: base, head, changed files, added lines, touched slices."""

    changed_files: frozenset[str] = frozenset()
    added: Mapping[str, frozenset[int]] = field(default_factory=dict)
    touched: frozenset[str] = frozenset()

    @classmethod
    def of(cls, changed_files: Iterable[str], added: Mapping[str, Iterable[int]] = (),
           touched: Iterable[str] = ()) -> "Diff":
        return cls(frozenset(C.normalise_path(p) for p in changed_files),
                   {C.normalise_path(k): frozenset(v) for k, v in dict(added).items()},
                   frozenset(touched))


@dataclass
class Subject:
    """What a rung resolved, and which lines it covers in the head tree."""

    address: str
    lines: frozenset[int] = frozenset()
    failure: str | None = None


class MappingHead:
    """A head tree as a table: what resolves, where, and what does not."""

    def __init__(self, units: Mapping[str, Any] = (), sites: Mapping[tuple[str, tuple[int, ...]], Any] = (),
                 missing: Iterable[str] = ()) -> None:
        self.units = dict(units)              # unit key → line set
        self.sites = dict(sites)              # (path, ordinals) → line set
        self.missing = set(missing)

    def has_unit(self, record) -> bool:
        return C.unit_key(record) in self.units

    def has_sites(self, record) -> bool:
        loc = record["locator"]
        if loc["kind"] != "sites":
            return False
        return (C.unit_key(record), tuple(loc["path"])) in self.sites

    def unit_lines(self, record) -> frozenset[int]:
        return frozenset(self.units.get(C.unit_key(record), ()))

    def site_lines(self, record) -> frozenset[int]:
        loc = record["locator"]
        return frozenset(self.sites.get((C.unit_key(record), tuple(loc["path"])), ()))

    def why(self, record) -> str:
        u = record["unit"]
        return f"unit not found: {u.get('path') or u.get('req')}" if record["mode"] == "code" else f"unit not found: {u['req']}"


class TreeHead(MappingHead):
    """A real directory, resolved through the contract's own encoder — never a second address vocabulary."""

    def __init__(self, root: str | Path, units: Mapping[str, str]) -> None:
        root = Path(root)
        unit_lines: dict[str, set[int]] = {}
        site_lines: dict[tuple[str, tuple[int, ...]], set[int]] = {}
        for key, unit_name in units.items():
            path_part, _, function = key.partition("::")
            target = root / path_part
            if not target.exists():
                continue
            try:
                enc = C.encode(target.read_text(encoding="utf-8"), function)
            except (KeyError, SyntaxError):
                continue
            span = range(enc.sites[0].line if enc.sites else 1, (enc.sites[-1].line if enc.sites else 0) + 1)
            unit_lines[key] = set(span)
            for ordinals in [tuple(enc.ordinals())]:
                site_lines[(key, ordinals)] = {s.line for s in enc.sites}
        super().__init__(units=unit_lines, sites=site_lines)


def relation(record: Mapping[str, Any], head: MappingHead, diff: Diff) -> Subject:
    """§2.7's ladder: the locator's span, else the unit, else neither — and only then ``unknown``.

    ``unknown`` is never ``outside``: ``outside`` is a claim about the diff, ``unknown`` is a claim
    about our own knowledge, and collapsing the second into the first hides a new defect behind a
    confident word.
    """
    resolved = C.resolve_locator(record, head)
    if resolved.rung == 3:
        # §2.7: "unknown is never outside" — the value is `unknown` and the failure is printed beside it
        return Subject("unknown|unresolved", frozenset(), resolved.failure)
    path = C.normalise_path(record["unit"].get("path", "")) if record["mode"] == "code" else record["unit"]["req"]
    lines = head.site_lines(record) if resolved.rung == 1 else head.unit_lines(record)
    added = diff.added.get(path, frozenset())
    address = resolved.address
    if lines and lines <= added:
        return Subject(f"introduced|{address}", frozenset(lines))
    if path in diff.changed_files or C.unit_key(record) in diff.touched:
        return Subject(f"in-touched|{address}", frozenset(lines))
    return Subject(f"outside|{address}", frozenset(lines))


# --- §2.7 the weight: one function, and `gates.yaml` read by it and nothing else -------------------------------


class Gates:
    """One entry per (mode, kind, language row), with `on_since`, `by` and `reason`; unlisted is `off`."""

    REQUIRED = ("mode", "kind", "language", "on_since", "by", "reason")

    def __init__(self, entries: Sequence[Mapping[str, Any]] = ()) -> None:
        self.entries = [self._checked(e) for e in entries]

    @classmethod
    def load(cls, path: str | Path) -> "Gates":
        import yaml
        p = Path(path)
        if not p.exists():
            return cls(())
        return cls(list(yaml.safe_load(p.read_text()) or []))

    @classmethod
    def _checked(cls, entry: Mapping[str, Any]) -> dict:
        missing = [k for k in cls.REQUIRED if not str(entry.get(k) or "").strip()]
        if missing:
            raise ValueError(f"a gate entry needs {', '.join(cls.REQUIRED)}; missing {', '.join(missing)}")
        return dict(entry)

    def is_on(self, mode: str, kind: str, language: str) -> bool:
        return any(e["mode"] == mode and e["kind"] == kind and e["language"] == language for e in self.entries)


def weight(record: Mapping[str, Any], relation_value: str, gates: Gates, language: str) -> str:
    """``gate`` iff the relation is ``introduced`` and the basis is ``confirmed`` and the file lists it ``on``."""
    head = relation_value.split("|")[0]
    return "gate" if head == "introduced" and record["basis"] == "confirmed" and \
        gates.is_on(record["mode"], record["kind"], language) else "advisory"


# --- the report ----------------------------------------------------------------------------------------------


@dataclass
class Row:
    fingerprint: str
    record: dict
    state: str
    rule: str | None
    predecessor: str | None
    relation: str
    address: str
    weight: str
    components: tuple[str, ...] = ()
    first_seen: str | None = None
    modifier: str | None = None
    detail: str | None = None
    ruling: dict | None = None

    @property
    def short(self) -> str:
        return self.fingerprint[:12]

    @property
    def printed_predecessors(self) -> tuple[str, ...]:
        """The predecessors this row prints — one, normally; two where a renderer merged a row.

        §2.7's E3 counts *predecessors printed* and not rows: "every such row prints exactly one and
        a row that printed two adds two", which is what makes the merged report close E3 at 2 = 2
        and fail E3b at 1 ≠ 2.  The renderer in this module prints one, so the two-predecessor form
        exists only as the plant a defective rendering is made of.
        """
        return tuple(p for p in (self.predecessor or "").split(PREDECESSOR_SEPARATOR) if p)

    def line(self) -> str:
        unit = self.record["unit"]
        subject = unit.get("path", "") + "::" + unit.get("function", "") if self.record["mode"] == "code" else unit["req"]
        bits = [f"{self.record['kind']}", subject]
        if self.record["direction"] != "none":
            bits.append(f"direction: {self.record['direction']}")
        bits.append(f"[{self.short}]")
        evidence = self.record.get("evidence") or {}
        if evidence.get("level"):
            bits.append(f"level: {evidence['level']}")
        bits.append(f"{self.state}{' (' + ', '.join(self.components) + ')' if self.components else ''}")
        if self.rule:
            bits.append(f"rule: {self.rule}")
        if self.predecessor:
            bits.append(f"pred: {self.predecessor[:12]}")
        bits.append(f"address: {self.address}")
        bits.append(self.weight)
        if self.first_seen:
            bits.append(f"first seen: {self.first_seen}")
        if self.modifier:
            bits.append(f"{self.modifier}: {self.detail}")
        if self.ruling:
            bits.append(f"{self.ruling['disposition']} by {self.ruling['who']}")
        return "  " + " · ".join(bits)


@dataclass
class Equation:
    name: str
    lhs: int
    rhs: int
    detail: str

    @property
    def ok(self) -> bool:
        return self.lhs == self.rhs

    def line(self) -> str:
        mark = "ok" if self.ok else "FAIL"
        return f"  {self.name}({self.lhs},{self.rhs}) {mark}   {self.detail}"


@dataclass
class Report:
    round: str
    rows: dict[str, list[Row]]
    extent: dict[str, Any]
    refusals: list[C.Refusal]
    comparison: Comparison
    currents: list[Current] = field(default_factory=list)

    # counts -------------------------------------------------------------------------------------------------
    def rows_in(self, *blocks: str) -> int:
        return sum(len(self.rows.get(b, [])) for b in blocks)

    @property
    def handed_in(self) -> int:
        return int(self.extent["handed_in"])

    @property
    def suppressed(self) -> int:
        return int(self.extent["suppressed"])

    @property
    def suppressed_with_predecessor(self) -> int:
        return int(self.extent["suppressed_with_predecessor"])

    @property
    def previous_handed_in(self) -> int:
        return int(self.extent["previous_handed_in"])

    def state_count(self, state: str) -> int:
        """A **finding's** state — the population E1b partitions, which is why the two are separate counts."""
        return sum(1 for f in self.comparison.findings.values() if f.state == state)

    def predecessor_count(self, state: str) -> int:
        """A **predecessor's** state — the population E2 and E3 partition (§2.7)."""
        return sum(1 for p in self.comparison.predecessors.values() if p.state == state)

    def predecessors_printed(self) -> int:
        """§2.7 E3's left side: every predecessor a row in blocks (2)–(5) prints — one per row."""
        return sum(len(r.printed_predecessors) for b in ("introduced", "in-touched", "outside", "unknown")
                   for r in self.rows.get(b, []))

    # the six equations --------------------------------------------------------------------------------------
    def equations(self) -> list[Equation]:
        printed = self.predecessors_printed()
        pred_with_a_row = (self.predecessor_count("carried") + self.predecessor_count("changed-shape")
                           + self.predecessor_count("relinked") - self.suppressed_with_predecessor)
        return [
            Equation("E1", self.rows_in("introduced", "in-touched", "outside", "unknown") + self.suppressed,
                     self.handed_in, "rows(2)-(5) + suppressed = handed in"),
            Equation("E1b", self.state_count("new") + self.state_count("carried")
                     + self.state_count("changed-shape") + self.state_count("relinked"), self.handed_in,
                     "new + carried + changed-shape + relinked = handed in"),
            Equation("E2", self.predecessor_count("carried") + self.predecessor_count("changed-shape")
                     + self.predecessor_count("relinked") + self.predecessor_count("gone-closed")
                     + self.predecessor_count("gone-unexplained"), self.previous_handed_in,
                     "the five predecessor states = the previous round's handed-in count"),
            Equation("E3", printed, pred_with_a_row,
                     "predecessors printed by rows (2)-(5) = carried + changed-shape + relinked - suppressed-with-a-predecessor"),
            Equation("E3b", self.comparison.relinked_findings, self.comparison.relinked_predecessors,
                     "relinked over this round's findings = relinked over the previous round's"),
            # E4 counts the **producer's** refusals against the printed lines: "a producer count larger
            # than the number of printed lines" (two refusals, one line) is the plant that fails it.
            Equation("E4", int(self.extent.get("incomplete", len(self.refusals))), len(self.refusal_lines()),
                     "incomplete = the number of printed refusal lines"),
        ]

    def equations_hold(self) -> bool:
        return all(e.ok for e in self.equations())

    def refusal_lines(self) -> list[str]:
        return [r.line() for r in self.refusals]

    # provenance & disclosure --------------------------------------------------------------------------------
    def evidence_counts(self) -> dict[str, int]:
        """One count per level, over this round's handed-in findings (``currents``)."""
        counts = {lv: 0 for lv in P.LEVELS}
        for current in self.currents:
            lvl = (current.record.get("evidence") or {}).get("level")
            if lvl in counts:
                counts[lvl] += 1
        return counts

    def provenance_block(self) -> list[str]:
        """The fixed Provenance & Disclosure block, rendered before any technical detail.

        It is always emitted — even for an empty round — because the disclosure is about the
        reporter, not about any one finding.  External observations are counted but never folded
        into a deixon level.
        """
        counts = self.evidence_counts()
        engine = P.engine_identity()
        for current in self.currents:
            eng = (current.record.get("evidence") or {}).get("engine") or {}
            if eng.get("version"):
                engine = {"version": eng.get("version"), "digest": eng.get("digest")}
                break
        tool = f"deixon {engine['version']}" + (f" ({engine['digest']})" if engine.get("digest") else "")
        levels = " · ".join(f"{lv} {counts[lv]}" for lv in P.LEVELS)
        return [
            "Provenance & Disclosure",
            f"  reporter: {tool} — automated static analysis; not a maintainer, not a runtime user",
            "  static-only: deixon read the code/model and did not run it",
            "  runtime_executed: false",
            f"  evidence levels: {levels}",
            "  external observations stay labelled external-unverified and are never counted as deixon confirmation",
            "  limits: assumptions/unchecked/not-run are carried per finding (see each row's level); nothing was run",
        ]

    # reported impact ----------------------------------------------------------------------------------------
    def impact_block(self) -> list[str]:
        """The Reported impact block, one entry per handed-in finding, before technical detail.

        It is always emitted, even for an empty round, because the impact is the part of the
        report that says why a finding matters.  A finding migrated from a pre-T6 record, or one
        whose producer could not state a consequence honestly, prints the not-established form
        and never a fabricated end-state.
        """
        lines = ["Reported impact"]
        if not self.currents:
            lines.append("  (no findings this round)")
            return lines
        for current in self.currents:
            rec = current.record
            unit = rec["unit"]
            subject = (unit.get("path", "") + "::" + unit.get("function", "")
                       if rec["mode"] == "code" else unit["req"])
            short = current.fingerprint[:12]
            imp = rec.get("impact") or I.not_established_default()
            if I.is_not_established(imp):
                lines.append(f"  {short} {rec['kind']} {subject}: not established — {imp['not_established']}")
                continue
            lines.append(f"  {short} {rec['kind']} {subject}:")
            lines.append(f"    consequence: {imp['consequence']}")
            for trigger in imp.get("triggers", []):
                lines.append(f"    trigger: {trigger['condition']} [{trigger['plausibility']}]")
            # P3: the reachability slot is never silently omitted — a determinable
            # reachability is printed, and an undetermined one says so explicitly.
            reachability = str(imp.get("reachability", "")).strip()
            lines.append(f"    reachability: {reachability or 'not checked'}")
            if str(imp.get("counter_case", "")).strip():
                lines.append(f"    counter-case: {imp['counter_case']}")
            lines.append("    not established: " + "; ".join(imp.get("not_established", [])))
        return lines

    # §5's assertion -----------------------------------------------------------------------------------------
    def link_identity_failures(self) -> list[str]:
        """§5's exactly-one row: every row prints the predecessor recorded for its finding, and no other.

        The scope is 2.7's: **rows in blocks (2)–(5)**, because a block-(7) row prints a *previous
        finding* and not a predecessor.
        """
        failures = []
        recorded = {fp: link.predecessor for fp, link in self.comparison.findings.items()}
        printed_by: dict[str, list[str]] = {}
        for block in ("introduced", "in-touched", "outside", "unknown"):
            for row in self.rows.get(block, []):
                want = recorded.get(row.fingerprint)
                printed = row.printed_predecessors
                if printed == () and want is None:
                    continue
                if tuple(printed) != (() if want is None else (want,)):
                    failures.append(
                        f"{row.fingerprint}: prints {list(printed)} where the comparison recorded {want!r}")
                for p in printed:
                    printed_by.setdefault(p, []).append(row.fingerprint)
        for predecessor, printers in printed_by.items():
            owners = [fp for fp, link in self.comparison.findings.items() if link.predecessor == predecessor]
            for row_fp in printers:
                if owners and row_fp not in owners:
                    failures.append(f"{row_fp}: prints {predecessor[:12]}, recorded for {owners[0][:12]}")
            if predecessor not in recorded.values() and len(printers) > 1:
                failures.append(f"predecessor {predecessor[:12]} is printed by {len(printers)} rows")
        # every predecessor a rule linked is printed by exactly one row in blocks (2)–(5), unless suppressed
        for fp, link in self.comparison.findings.items():
            if link.predecessor is None:
                continue
            if any(x.fingerprint == fp for x in self.rows.get("suppressed", [])):
                continue
            if len(printed_by.get(link.predecessor, [])) > 1:
                failures.append(f"predecessor {link.predecessor[:12]} is printed by "
                                f"{len(printed_by[link.predecessor])} rows")
        return failures

    # rendering ----------------------------------------------------------------------------------------------
    def render(self) -> str:
        e = self.extent
        out: list[str] = []
        out.append(f"round {self.round} — findings {e['handed_in']}, rows {self.rows_in('introduced','in-touched','outside','unknown')}"
                   f", suppressed {e['suppressed']}, refusals {len(self.refusals)}, unknown {e['unknown']}")
        out.append("")
        out.extend(self.provenance_block())
        out.append("")
        out.extend(self.impact_block())
        out.append("")
        out.append(f"(1) extent — {e['change']}")
        out.append(f"  bound: {e['bound']}")
        out.append(f"  constants: {e['constants']}")
        out.append(f"  checked: {e['checked']}")
        out.append(f"  grade: {e.get('grade') or 'not stated'}")
        out.append(f"  incomplete: {int(e.get('incomplete', len(self.refusals)))}")
        for line in self.refusal_lines():
            out.append(f"  {line}")
        out.append(f"  pre-contract: {e['pre_contract_written']} / {e['pre_contract_reached']}")
        out.append(f"  unknown: {e['unknown']}")
        if e.get("unknown_rose"):
            out.append(f"  unknown rose: {e['unknown_rose']} ({e['unknown_rose_cause']})")
        states = " ".join(
            f"{state}: {self.predecessor_count(state) if state.startswith('gone') else self.state_count(state)}"
            for state in ("new", "carried", "changed-shape", "relinked", "gone-closed", "gone-unexplained"))
        out.append(f"  {states}")
        if self.comparison.relinked_findings != self.comparison.relinked_predecessors:
            out.append(f"  relinked: {self.comparison.relinked_findings} / {self.comparison.relinked_predecessors}")
        else:
            out.append(f"  relinked: {self.comparison.relinked_findings}")
        out.append(f"  {GATE_REACH}")
        titles = {"introduced": "(2) introduced — this change is answerable for these",
                  "in-touched": "(3) in-touched — pre-existing in changed code; cause: unknown",
                  "outside": "(4) outside — not in this change, and never suppressed by the diff",
                  "unknown": "(5) unknown — the subject did not resolve; what failed is printed"}
        for block in ("introduced", "in-touched", "outside", "unknown"):
            rows = self.rows.get(block, [])
            out.append("")
            out.append(f"{titles[block]} — {len(rows)}")
            out.extend(r.line() for r in rows)
        suppressed = self.rows.get("suppressed", [])
        out.append("")
        out.append(f"(6) suppressed — {len(suppressed)} (of which with a predecessor: {self.suppressed_with_predecessor})")
        for r in suppressed:
            out.append(f"  {r.record['kind']} [{r.short}] {r.detail}")
        gone = self.rows.get("gone", [])
        out.append("")
        out.append(f"(7) gone — {len(gone)}")
        out.extend(r.line() for r in gone)
        out.append("")
        out.append("equations")
        out.extend(eq.line() for eq in self.equations())
        return "\n".join(out) + "\n"

    # writing the round --------------------------------------------------------------------------------------
    def persist(self, store: Store, *, artefacts: Iterable[str] | None = None,
                sources: Mapping[str, str] | None = None) -> None:
        """Write one sighting per finding (§2.0) and the round record E2 of the next round reads.

        The sighting is validated with the record (§2.2 clauses 3, 4 and 5): clause 3's resolution
        half needs the encoding the round holds, clause 5's second half is about *the shape this round
        computed*, which only exists here, and clause 4's containment half is about the round's
        artefacts, which the producer hands over.  ``sources`` is that encoding — path → text — and it
        travels with the write so the store refuses what the producer would have refused.
        """
        by_fp = {f.fingerprint: f for f in self.currents}
        rows_by_fp = {r.fingerprint: (block, r) for block, rows in self.rows.items() for r in rows}
        for fp, current in by_fp.items():
            block, row = rows_by_fp.get(fp, ("suppressed", None))
            link = self.comparison.findings.get(fp)
            sighting = Sighting(
                round=self.round, shape=current.shape, text_digest=current.text_digest, locator=current.locator,
                relation=row.relation if row else "unknown", address=row.address if row else "unresolved",
                baseline="suppressed" if block == "suppressed" else "open",
                weight=row.weight if row else "advisory",
                state=link.state if link else "new",
                rule=link.rule if link else None, predecessor=link.predecessor if link else None)
            refused = C.validate(current.record, artefacts=artefacts, sighting=sighting.as_dict(),
                                 source=C.source_for(current.record, sources))
            if refused:
                raise Refused("; ".join(r.line() for r in refused))
            store.write(current.record, sighting, sources=sources)
        store.record_round({"round": self.round, "handed_in": self.handed_in, "suppressed": self.suppressed,
                            "suppressed_with_predecessor": self.suppressed_with_predecessor,
                            "unknown": self.extent["unknown"],
                            "records": sorted(by_fp)})


def build(round_label: str, currents: Sequence[Current], comparison: Comparison, *,
          diff: Diff, head: MappingHead, gates: Gates = Gates(),
          store: Store | None = None, refusals: Sequence[C.Refusal] = (),
          language: str | None = None, pre_contract: tuple[int, int] | None = None,
          incomplete: int | None = None, artefacts: Iterable[str] | None = None,
          sources: Mapping[str, str] | None = None,
          previous_unknown: int | None = None, bound: str = "", constants: str = "",
          change: str = "", checked: str = "", grade: str = "") -> Report:
    """Render one round: seven blocks, every count printed, six equations evaluated.

    The renderer is one of §2.2's four callers: a record the validator refuses is never rendered.
    ``previous`` and ``previous_round`` are read by the same two store functions the comparison
    reads, so E2's population and its denominator are one round's handed-in findings and not two
    different populations (§2.7).  ``sources`` is the encoding the round holds, and it is what makes
    clause 3's resolution half a check here rather than at the store alone.
    """
    known = store.entries() if store is not None else {}
    previous = store.previous_entries(round_label) if store is not None else {}
    previous_round = store.previous_round(round_label) if store is not None else None
    suppressed_fps = set(store.baseline.active(round_label)) if store is not None else set()

    rows: dict[str, list[Row]] = {b: [] for b in BLOCKS}
    for current in currents:
        rec = current.record
        sighting = {"shape": current.shape, "text_digest": current.text_digest, "locator": current.locator}
        refused = C.validate(rec, language=language, artefacts=artefacts, sighting=sighting,
                             source=C.source_for(rec, sources))
        if refused:
            raise Refused("; ".join(r.line() for r in refused))
        link = comparison.findings.get(current.fingerprint)
        subject = relation(rec, head, diff)
        rel, _, address = subject.address.partition("|")
        lang = C.language_of(rec, language)
        row = Row(fingerprint=current.fingerprint, record=rec, state=link.state if link else "new",
                  rule=link.rule if link else None, predecessor=link.predecessor if link else None,
                  relation=rel, address=address or "unresolved",
                  weight=weight(rec, subject.address, gates, lang),
                  components=link.components if link else (),
                  first_seen=(known[current.fingerprint].sightings[0].round
                              if current.fingerprint in known else round_label))
        if rel == "unknown":
            row.detail = subject.failure                       # block (5): what failed to resolve
        block = "suppressed" if current.fingerprint in suppressed_fps else rel
        if block == "suppressed":
            entry = store.baseline.active(round_label)[current.fingerprint]
            row.detail = f"{entry['reason']} (expires {entry['expires']}, by {entry['by']})"
        rows[block].append(row)

    gone: list[Row] = []
    for fp, state in sorted(comparison.predecessors.items()):
        if state.state not in ("gone-closed", "gone-unexplained"):
            continue
        entry = known.get(fp)
        record = entry.record if entry else {}
        gone.append(Row(fingerprint=fp, record=record, state=state.state, rule=state.rule,
                        predecessor=None, relation="gone", address="—", weight="—",
                        first_seen=entry.sightings[0].round if entry and entry.sightings else None,
                        modifier=state.modifier, detail=state.detail, ruling=state.ruling))
    rows["gone"] = gone

    suppressed_with_pred = sum(1 for r in rows["suppressed"]
                               if comparison.findings.get(r.fingerprint) and
                               comparison.findings[r.fingerprint].predecessor)
    unknown = len(rows["unknown"])
    rose = None
    if previous_unknown is not None and unknown > previous_unknown:
        rose = f"{previous_unknown} → {unknown}"
    extent = {
        "handed_in": len(currents),
        "incomplete": len(refusals) if incomplete is None else int(incomplete),
        "suppressed": len(rows["suppressed"]),
        "suppressed_with_predecessor": suppressed_with_pred,
        "previous_handed_in": (int((previous_round or {}).get("handed_in", len(previous)))
                                if previous_round else len(previous)),
        "unknown": unknown,
        "unknown_rose": rose,
        "unknown_rose_cause": "the resolve failures in block (5)" if rose else "",
        "pre_contract_written": (pre_contract or (0, 0))[0],
        "pre_contract_reached": (pre_contract or (0, 0))[1],
        "change": change or "no change described",
        "bound": bound or "none stated",
        "constants": constants or "none stated",
        "checked": checked or "not stated",
        "grade": grade or "not stated",
    }
    return Report(round=round_label, rows=rows, extent=extent, refusals=list(refusals),
                  comparison=comparison, currents=list(currents))
