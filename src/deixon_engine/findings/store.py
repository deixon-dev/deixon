"""§2.5: the store, the disposition log, and the comparison function with its four link rules.

The store is append-only, per tree, keyed by fingerprint: one JSON entry per finding, carrying
the finding record, its shape history and its **sightings** (§2.0).  A sighting is one finding's
appearance in one report: the round's relation, address, baseline state, weight, the link to a
predecessor and the shape this round computed — the round-dependent facts, which is why the
finding record carries none of them.

The comparison function takes the previous round's entries and this round's findings and returns
exactly one state per finding and exactly one per previous finding.  One link in, one link out:
each rule fires at most once for a predecessor and at most once for a finding, and a predecessor
or a finding a rule linked leaves the pool for the later rules — so the exactly-oneness §2.7
counts is *produced* here rather than asserted afterwards.

The export at the bottom is the finding-goldens harness's input, and the harness's own
documented reading set is the interface: it reads ``fingerprint``, ``mode``, ``kind``, ``unit``,
``direction`` and ``sightings`` out of a record, each sighting's ``round``, ``rule`` and
``predecessor``, and it copies the rest.  A record handed to it therefore carries its identity,
its direction and the **sighting records** it was seen in — the last of which is what a link and a
disposition are read against (§2.5) — under the one name the harness looks in.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import contract as C

STATES = ("new", "carried", "changed-shape", "relinked", "gone-closed", "gone-unexplained")
#: §2.5's link rules, in their order, and there is no fifth: (1) same fingerprint, (2) direction,
#: (3) the same text digest at another key, (4) a link a person declared.  Rule 1 has no name of
#: its own beyond the identity it matches on, which is why ``same-identity`` reads as a rule here.
LINK_RULES = ("same-identity", "direction-changed", "moved", "renumbered", "declared")
PREDECESSOR_STATES = ("carried", "changed-shape", "relinked", "gone-closed", "gone-unexplained")
RULINGS = ("fixed", "withdrawn-by-person", "owner-ruled")
#: §2.5: written by a person, "never the renderer, never the comparison function, never a producer".
MACHINE_WRITERS = frozenset({"renderer", "compare", "comparison", "producer", "pipeline", "system",
                             "deixon", "engine", "unknown", ""})


#: §2.4: what a record may never change between rounds.  The witness and the scope are out of both
#: digests "because a second counterexample for the same defect is the same defect"; the text digest
#: and the locator are the *round's* facts and live on the sighting (§2.0), so a later round that
#: computed a second shape must not rewrite the record it appended to.
#: `schema` is deliberately absent: §2.5's migrated entry keeps the `schema: 1` record the first
#: sighting wrote while the later round's `schema: 2` finding appends a sighting to it, so the
#: encoding version cannot be part of what an entry must keep equal — 2.2's clause 8 is what
#: refuses two records of one fingerprint **in one run**, and that guard belongs to the run (§9
#: item 3), not to the store.
IDENTITY_FIELDS = ("mode", "kind", "direction", "fingerprint")
UNIT_IDENTITY = {"code": ("path", "function"), "requirements": ("req",)}


def identity(record: Mapping[str, Any]) -> dict:
    unit = record.get("unit") or {}
    return {**{k: record.get(k) for k in IDENTITY_FIELDS},
            "unit": {k: C.normalise_path(unit[k]) if k == "path" else unit.get(k)
                     for k in UNIT_IDENTITY.get(record.get("mode", ""), ())}}


class Refused(Exception):
    """A write the store refuses: the refusal is the mechanism, so it raises rather than repairs."""


# --- §2.0 the sighting ---------------------------------------------------------------------------------------


@dataclass
class Sighting:
    round: str
    shape: str
    text_digest: str
    locator: dict
    relation: str = "unknown"
    address: str = "unresolved"
    baseline: str = "open"
    weight: str = "advisory"
    state: str = "new"
    rule: str | None = None
    predecessor: str | None = None

    def as_dict(self) -> dict:
        return {"round": self.round, "shape": self.shape, "text_digest": self.text_digest,
                "locator": self.locator, "relation": self.relation, "address": self.address,
                "baseline": self.baseline, "weight": self.weight, "state": self.state,
                "rule": self.rule, "predecessor": self.predecessor}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Sighting":
        return cls(**{k: d[k] for k in ("round", "shape", "text_digest", "locator", "relation",
                                        "address", "baseline", "weight", "state", "rule", "predecessor")
                      if k in d})


@dataclass
class Entry:
    """One store entry: the record (written once), and every round's sighting."""

    record: dict
    sightings: list[Sighting] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        return self.record["fingerprint"]

    @property
    def last(self) -> Sighting:
        return self.sightings[-1]

    @property
    def shape(self) -> str:
        return self.sightings[-1].shape

    def shapes(self) -> list[dict]:
        return [{"round": s.round, "shape": s.shape} for s in self.sightings]

    def as_dict(self) -> dict:
        return {"fingerprint": self.fingerprint, "record": self.record,
                "shapes": self.shapes(), "sightings": [s.as_dict() for s in self.sightings]}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Entry":
        return cls(record=dict(d["record"]), sightings=[Sighting.from_dict(s) for s in d.get("sightings", [])])

    def export(self) -> dict:
        """The finding-goldens view of one entry: the record's fields, and the sightings it was seen in.

        The harness's documented reading set is the interface (``tools/findings_golden.py``): it reads
        ``fingerprint``, ``mode``, ``kind``, ``unit``, ``direction`` and ``sightings`` out of a record,
        and each sighting's ``round``, ``rule`` and ``predecessor``.  A sighting is either a round label
        or a record naming one, and a link belongs to a record's **latest** sighting — so the sighting
        dicts go where that reader looks for them, and the labels are carried beside them under a name
        that says what they are.  A second, differently-named list of the same dicts would be a wire the
        harness does not read: the same records would then compare as three false classes on a link the
        contract made correctly, and nothing on either side would be red.
        """
        out = dict(self.record)
        if "evidence" not in out and C.is_legacy_without_evidence(self.record):
            out["evidence"] = C.legacy_evidence(out["basis"])
        if "impact" not in out and C.is_legacy_without_impact(self.record):
            out["impact"] = C.legacy_impact()
        out["sightings"] = [s.as_dict() for s in self.sightings]
        out["sighting_rounds"] = [s.round for s in self.sightings]
        out["shape"] = self.shape
        return out


# --- §2.5 the store ------------------------------------------------------------------------------------------


class Store:
    """Append-only, keyed by fingerprint.  A rewrite of an existing entry is refused."""

    def __init__(self, root: str | os.PathLike) -> None:
        self.root = Path(root)
        self.entries_dir = self.root / "entries"
        self.rounds_dir = self.root / "rounds"
        self.entries_dir.mkdir(parents=True, exist_ok=True)
        self.rounds_dir.mkdir(parents=True, exist_ok=True)
        self.dispositions = DispositionLog(self.root / "dispositions.jsonl")
        self.baseline = Baseline(self.root / "baseline.json")

    # entries
    def read(self, fingerprint: str) -> Entry | None:
        path = self.entries_dir / f"{fingerprint}.json"
        return Entry.from_dict(json.loads(path.read_text())) if path.exists() else None

    def entries(self) -> dict[str, Entry]:
        out = {}
        for path in sorted(self.entries_dir.glob("*.json")):
            entry = Entry.from_dict(json.loads(path.read_text()))
            out[entry.fingerprint] = entry
        return out

    def write(self, record: Mapping[str, Any], sighting: Sighting, *,
              artefacts: Iterable[str] | None = None,
              sources: Mapping[str, str] | None = None) -> Entry:
        """Append a new entry, or append a sighting to an existing one.  Never rewrite a record.

        The store is one of §2.2's four callers: it validates the record and the sighting it is
        about to write, so a record the validator refuses cannot enter the store and be rendered
        later by a caller that forgot to ask.  ``sources`` is the encoding the round holds — path →
        the text the unit was read from — and where it is handed over, clause 3's resolution half is
        checked here, at the write, and not only by whoever produced the record.
        """
        refused = C.validate(record, artefacts=artefacts, sighting=sighting.as_dict(),
                             source=C.source_for(record, sources))
        if refused:
            raise Refused("; ".join(r.line() for r in refused))
        fp = record["fingerprint"]
        path = self.entries_dir / f"{fp}.json"
        if path.exists():
            entry = Entry.from_dict(json.loads(path.read_text()))
            if identity(entry.record) != identity(record):
                raise Refused(f"a store entry is not rewritten: {fp}")
            if any(s.round == sighting.round for s in entry.sightings):
                raise Refused(f"one sighting per round per finding: {fp} in {sighting.round}")
            entry.sightings.append(sighting)
        else:
            entry = Entry(record=dict(record), sightings=[sighting])
        path.write_text(json.dumps(entry.as_dict(), indent=2, sort_keys=True) + "\n")
        return entry

    # rounds
    def record_round(self, round_record: Mapping[str, Any]) -> dict:
        path = self.rounds_dir / f"{round_record['round']}.json"
        if path.exists():
            raise Refused(f"a round record is written once: {round_record['round']}")
        path.write_text(json.dumps(dict(round_record), indent=2, sort_keys=True) + "\n")
        return dict(round_record)

    def round_record(self, label: str) -> dict | None:
        path = self.rounds_dir / f"{label}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def rounds(self) -> list[dict]:
        """Every round record, in round order — read from the round's own field, never its filename.

        ``r10`` sorts before ``r2`` as a string, so a caller that takes the last filename reads a
        round from the calendar rather than from the sequence.  The label's trailing integer is the
        sequence (§2.7), and ``_round_key`` is the one function that reads it.
        """
        return sorted((json.loads(p.read_text()) for p in self.rounds_dir.glob("*.json")),
                      key=lambda record: _round_key(record.get("round")))

    def previous_round(self, label: str) -> dict | None:
        """The round immediately before ``label``: E2's denominator and the compared population.

        "Previous" is the greatest round label below this one, not the last file written and not
        the round that happens to sort last.
        """
        earlier = [record for record in self.rounds() if _round_key(record.get("round")) < _round_key(label)]
        return earlier[-1] if earlier else None

    def rounds_with_sightings(self) -> list[str]:
        """Every round label some entry was sighted in, in the store's own round order (§2.7).

        A caller that re-renders a stored round needs the label; a filing that no report has yet rendered has
        a sighting and no round record, so the labels cannot be read off the round records alone.
        """
        return sorted({s.round for entry in self.entries().values() for s in entry.sightings}, key=_round_key)

    def previous_entries(self, label: str) -> dict[str, Entry]:
        """The previous round's handed-in findings — the population the comparison states are over.

        A round record names the fingerprints it handed in, so the previous population is exactly
        that set (§2.7's E2 denominator), not every entry the store has ever held: an entry last
        sighted in an earlier round is not a finding the previous round handed in, and counting it
        makes a correct third round over a disappearance fail E2 forever.

        Where no round record exists yet — a pre-contract first-sighting write records no round —
        the fallback is the entries whose last sighting is the highest label below this round's.
        """
        entries = self.entries()
        previous = self.previous_round(label)
        if previous is not None and "records" in previous:
            # Presence, not emptiness: an explicit `records: []` says the round handed in nothing and is an
            # answer; a record with the key ABSENT is a shape the page does not mint, and reading it as zero
            # makes a correct round fail E2 — so only the absent key falls through to the fallback below.
            wanted = set(previous.get("records") or ())
            return {fp: entry for fp, entry in entries.items() if fp in wanted}
        earlier = [sighting.round for entry in entries.values() for sighting in entry.sightings
                   if _round_key(sighting.round) < _round_key(label)]
        if not earlier:
            return {}
        last = max(earlier, key=_round_key)
        return {fp: entry for fp, entry in entries.items() if _round_key(entry.last.round) == _round_key(last)}

    # the harness's two inputs
    def export_records(self, round_label: str | None = None, *,
                       sources: Mapping[str, str] | None = None) -> list[dict]:
        """The records the finding-goldens harness's ``snapshot(records, provenance)`` takes.

        A golden is **one run's** worth of records, so a round label narrows the export to the
        findings sighted in that round: an entry that outlives its sighting is not in this round's
        run, and exporting it would make every regression invisible.  ``sources`` is the encoding the
        round holds; handed over, clause 3's resolution half is re-checked against it here too, so an
        export cannot carry a locator the round's own text does not resolve.
        """
        entries = self.entries().values()
        if round_label is not None:
            entries = [e for e in entries if any(s.round == round_label for s in e.sightings)]
        entries = sorted(entries, key=lambda e: e.fingerprint)
        for entry in entries:                       # the export is §2.2's fourth caller: it validates too
            for sighting in entry.sightings:
                refused = C.validate(entry.record, sighting=sighting.as_dict(),
                                     source=C.source_for(entry.record, sources))
                if refused:
                    raise Refused("; ".join(r.line() for r in refused))
        return [e.export() for e in entries]

    def export_round(self, round_label: str, *, sources: Mapping[str, str] | None = None) -> dict:
        """One round, ready for the harness: its records and the disposition log that judges it."""
        return {"records": self.export_records(round_label, sources=sources),
                "dispositions": self.dispositions.lines()}

    def export_dispositions(self) -> list[dict]:
        return self.dispositions.lines()


# --- §2.5 the disposition log --------------------------------------------------------------------------------


def line_id(line: Mapping[str, Any]) -> str:
    """A line's own identity, computed from its content: ``supersedes`` names one of these."""
    body = {k: line.get(k) for k in ("schema", "fingerprint", "disposition", "who", "round", "reason", "supersedes")}
    return C.sha256_hex(json.dumps(body, sort_keys=True, separators=(",", ":")))


class DispositionLog:
    """Append-only, one line per ruling, and the effective ruling is the end of the ``supersedes`` chain."""

    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path)

    def lines(self) -> list[dict]:
        """Every ruling, in the order written.

        A line that is not JSON is refused with the store's own ``Refused``, naming the file and the
        line. It used to raise a bare ``JSONDecodeError``: the callers that read a ruling (``append``,
        ``export_round``, the tool's ``except Refused``) could not tell a store that refused from a
        crash."""
        if not self.path.exists():
            return []
        out = []
        for n, ln in enumerate(self.path.read_text().splitlines(), 1):
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except ValueError as exc:
                raise Refused(f"{self.path.name} line {n} is not JSON ({exc}): a ruling that cannot "
                              "be read is refused, never dropped") from exc
        return out

    def append(self, ruling: Mapping[str, Any]) -> dict:
        line = dict(ruling)
        if line.get("schema") not in (None, C.SCHEMA):
            raise Refused("a disposition line is written to this contract's schema")
        line.setdefault("schema", C.SCHEMA)
        for key in ("fingerprint", "disposition", "who", "round", "reason"):
            if not str(line.get(key) or "").strip():
                raise Refused(f"a ruling carries {key}")
        if line["disposition"] not in RULINGS:
            raise Refused(f"not a ruling: {line['disposition']!r} (open is the absence of one)")
        if str(line["who"]).strip().lower() in MACHINE_WRITERS:
            raise Refused(f"a ruling is a person's, and {line['who']!r} is not one")
        existing = self.lines()
        current = self.effective_from(existing, line["fingerprint"])
        supersedes = line.get("supersedes")
        if current is not None and not supersedes:
            raise Refused("a second line without supersedes; changing one's mind is a new line, not an edit")
        if supersedes and supersedes != line_id(current) if current else supersedes:
            raise Refused(f"supersedes names no line for {line['fingerprint']}: {supersedes!r}")
        line["id"] = line_id(line)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")
        return line

    def effective_from(self, lines: Sequence[Mapping[str, Any]], fingerprint: str) -> dict | None:
        mine = [ln for ln in lines if ln.get("fingerprint") == fingerprint]
        if not mine:
            return None
        superseded = {ln.get("supersedes") for ln in mine if ln.get("supersedes")}
        live = [ln for ln in mine if line_id(ln) not in superseded]
        return live[-1] if live else None

    def effective(self, fingerprint: str) -> dict | None:
        return self.effective_from(self.lines(), fingerprint)

    def closes(self, fingerprint: str, last_sighting: str | None) -> tuple[bool, str, dict | None]:
        """§2.5: closed where a person's ruling exists whose round is at or after the last sighting."""
        ruling = self.effective(fingerprint)
        if ruling is None:
            return False, "missing", None
        if ruling["disposition"] not in RULINGS:
            return False, "not-a-ruling", ruling
        if str(ruling["who"]).strip().lower() in MACHINE_WRITERS:
            return False, "not-a-person", ruling
        if _round_key(ruling.get("round")) < _round_key(last_sighting):
            return False, "predates-last-sighting", ruling
        return True, "closed", ruling


def _round_key(label: Any) -> tuple:
    import re
    digits = re.search(r"(\d+)$", str(label))
    return (0, int(digits.group(1)), "") if digits else (1, 0, str(label))


# --- §2.7 block (6): the baseline file for suppression -------------------------------------------------------


class Baseline:
    """§8's before-list: a required reason and expiry date, and the expiry check that returns a finding."""

    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path)

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return list(json.loads(self.path.read_text()).get("entries", []))

    def write(self, entries: Iterable[Mapping[str, Any]]) -> None:
        out = []
        for e in entries:
            for key in ("fingerprint", "reason", "expires", "by"):
                if not str(e.get(key) or "").strip():
                    raise Refused(f"a suppression carries {key}")
            out.append(dict(e))
        self.path.write_text(json.dumps({"entries": out}, indent=2, sort_keys=True) + "\n")

    def active(self, round_label: str) -> dict[str, dict]:
        """Unexpired entries, by fingerprint; an expired one suppresses nothing."""
        return {e["fingerprint"]: e for e in self.entries() if _round_key(e["expires"]) >= _round_key(round_label)}


# --- §2.5 the comparison function ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Link:
    """The state of one finding this round, and the link that produced it."""

    state: str                 # new | carried | changed-shape | relinked
    rule: str | None = None    # same-identity | direction-changed | moved | renumbered | declared
    predecessor: str | None = None
    reason: str | None = None
    components: tuple[str, ...] = ()


@dataclass(frozen=True)
class PredecessorState:
    """The state of one previous finding, and the row that prints it."""

    state: str                 # carried | changed-shape | relinked | gone-closed | gone-unexplained
    successor: str | None = None
    rule: str | None = None
    modifier: str | None = None        # "unlinked" | "refused this round"
    detail: str | None = None
    ruling: dict | None = None


@dataclass
class Comparison:
    findings: dict[str, Link] = field(default_factory=dict)
    predecessors: dict[str, PredecessorState] = field(default_factory=dict)

    @property
    def relinked_findings(self) -> int:
        return sum(1 for f in self.findings.values() if f.state == "relinked")

    @property
    def relinked_predecessors(self) -> int:
        return sum(1 for p in self.predecessors.values() if p.state == "relinked")

    def count(self, state: str) -> int:
        if state in PREDECESSOR_STATES:
            return sum(1 for p in self.predecessors.values() if p.state == state)
        return sum(1 for f in self.findings.values() if f.state == state)


@dataclass
class Current:
    """One finding this round, with the round-dependent facts the comparison needs."""

    record: dict
    text_digest: str
    locator: dict
    shape: str

    @property
    def fingerprint(self) -> str:
        return self.record["fingerprint"]

    @property
    def keys(self) -> tuple[str, str, str]:
        return (self.record["mode"], self.record["kind"], C.unit_key(self.record))


def current_from(record: Mapping[str, Any]) -> Current:
    """A finding this round, with its shape computed by the one function that computes shapes."""
    rec = dict(record)
    return Current(record=rec, text_digest=rec["unit"]["text_digest"], locator=rec["locator"],
                   shape=C.finding_shape(rec))


def _differs_only(x: Current, y: Current) -> bool:
    return (x.record["mode"], x.record["kind"], C.unit_key(x.record)) == \
        (y.record["mode"], y.record["kind"], C.unit_key(y.record)) and x.record["direction"] != y.record["direction"]


def _prev_keys(entry: Entry) -> tuple[str, str, str]:
    rec = entry.record
    return (rec["mode"], rec["kind"], C.unit_key(rec))


def _near_misses(entry: Entry, pool: Sequence[Current]) -> list[str]:
    """Findings this predecessor nearly joined: same mode and kind and unit key, or the same text digest."""
    rec = entry.record
    out = []
    for f in pool:
        if f.record["mode"] != rec["mode"] or f.record["kind"] != rec["kind"]:
            continue
        if C.unit_key(f.record) == C.unit_key(rec) or f.text_digest == entry.last.text_digest:
            out.append(f.fingerprint)
    return sorted(out)


def compare(previous: Mapping[str, Entry], current: Sequence[Current], *,
            dispositions: DispositionLog | None = None,
            declared: Sequence[Mapping[str, Any]] = (),
            refusals: Sequence[C.Refusal] = (),
            suppressed: Iterable[str] = ()) -> Comparison:
    """§2.5's five states plus ``new``, over one previous round and one round of findings.

    ``suppressed`` fingerprints count as present in the round for rule 2's first condition: "a
    suppressed sighting counts as present, because the finding is still in the round".
    """
    cur = list(current)
    cur_by_fp = {f.fingerprint: f for f in cur}
    suppressed = set(suppressed)
    present = set(cur_by_fp) | suppressed
    result = Comparison()
    linked_prev: set[str] = set()
    linked_cur: set[str] = set()

    # (1) same fingerprint → carried, or changed-shape with the changed components named
    for fp in sorted(set(previous) & set(cur_by_fp)):
        link, comps = _compare_shape(previous[fp], cur_by_fp[fp])
        result.findings[fp] = Link(link, "same-identity", fp, None, comps)
        result.predecessors[fp] = PredecessorState(link, successor=fp, rule="same-identity")
        linked_prev.add(fp)
        linked_cur.add(fp)

    def pool_prev() -> list[str]:
        return [fp for fp in sorted(previous) if fp not in linked_prev]

    def pool_cur() -> list[str]:
        return [fp for fp in sorted(cur_by_fp) if fp not in linked_cur]

    # (2) direction-changed, with its three conditions
    for pfp in pool_prev():
        if pfp in present:                                  # a flip is only a flip when the old identity is absent
            continue
        p = previous[pfp]
        matches = [fp for fp in pool_cur() if _differs_only(cur_by_fp[fp], _entry_as_current(p))]
        if len(matches) != 1:
            continue
        target = matches[0]
        back = [q for q in pool_prev() if _differs_only(_entry_as_current(previous[q]), cur_by_fp[target])]
        if len(back) != 1 or back[0] != pfp:
            continue
        reason = f"direction-changed: {p.record['direction']} → {cur_by_fp[target].record['direction']}"
        result.findings[target] = Link("relinked", "direction-changed", pfp, reason)
        result.predecessors[pfp] = PredecessorState("relinked", successor=target, rule="direction-changed")
        linked_prev.add(pfp)
        linked_cur.add(target)

    # (3) moved / renumbered: same mode, kind, direction and text digest, different unit key
    for pfp in pool_prev():
        p = previous[pfp]
        matches = [fp for fp in pool_cur()
                   if (cur_by_fp[fp].record["mode"], cur_by_fp[fp].record["kind"], cur_by_fp[fp].record["direction"])
                   == (p.record["mode"], p.record["kind"], p.record["direction"])
                   and cur_by_fp[fp].text_digest == p.last.text_digest
                   and C.unit_key(cur_by_fp[fp].record) != C.unit_key(p.record)]
        if len(matches) != 1:
            continue
        target = matches[0]
        claims = [q for q in pool_prev()
                  if previous[q].record["direction"] == p.record["direction"]
                  and previous[q].last.text_digest == cur_by_fp[target].text_digest]
        if len(claims) != 1:
            continue
        rule = "renumbered" if p.record["mode"] == "requirements" else "moved"
        result.findings[target] = Link("relinked", rule, pfp, f"{rule}: same text digest, unit key changed")
        result.predecessors[pfp] = PredecessorState("relinked", successor=target, rule=rule)
        linked_prev.add(pfp)
        linked_cur.add(target)

    # (4) a link a person declared: refused where it is redundant, and refused where it would double
    for decl in declared:
        pfp, sfp = decl.get("fingerprint"), decl.get("successor")
        if not decl.get("who") or not decl.get("round"):
            raise Refused("a declared link carries the person who made it and the round")
        if pfp not in previous or sfp not in cur_by_fp:
            raise Refused(f"a declared link names a predecessor and a successor that exist: {pfp} → {sfp}")
        if pfp in linked_prev:
            made_by = next((f.rule for f in result.findings.values() if f.predecessor == pfp), None)
            if made_by is not None and made_by != "declared":
                raise Refused("a declared link that a mechanical rule would also have made is redundant")
            raise Refused("a declared link would give a predecessor a second successor")
        if sfp in linked_cur:
            raise Refused("a declared link would give a successor a second predecessor")
        result.findings[sfp] = Link("relinked", "declared", pfp, f"declared by {decl['who']} in {decl['round']}")
        result.predecessors[pfp] = PredecessorState("relinked", successor=sfp, rule="declared")
        linked_prev.add(pfp)
        linked_cur.add(sfp)

    # the findings no rule attached
    for fp in pool_cur_of(cur_by_fp, linked_cur):
        result.findings[fp] = Link("new")

    # every previous finding takes exactly one of the five states
    refused_keys = [(r.mode, r.kind, r.unit_key, r.direction, r.field) for r in refusals]
    for pfp in sorted(previous):
        if pfp in linked_prev:
            continue
        p = previous[pfp]
        closed, _why, ruling = (False, "missing", None)
        if dispositions is not None:
            closed, _why, ruling = dispositions.closes(pfp, p.last.round)
        if closed:
            result.predecessors[pfp] = PredecessorState("gone-closed", ruling=ruling)
            continue
        modifier, detail = _refusal_modifier(p, previous, linked_prev, refused_keys)
        if modifier is None:
            near = _near_misses(p, [cur_by_fp[fp] for fp in pool_cur_of(cur_by_fp, linked_cur)])
            if near:
                modifier, detail = "unlinked", ", ".join(near)
        result.predecessors[pfp] = PredecessorState("gone-unexplained", modifier=modifier, detail=detail)
    return result


def pool_cur_of(cur_by_fp: Mapping[str, Current], linked_cur: Iterable[str]) -> list[str]:
    return [fp for fp in sorted(cur_by_fp) if fp not in set(linked_cur)]


def _entry_as_current(entry: Entry) -> Current:
    """A previous entry as the comparison needs it: its record, and the shape the last round computed."""
    return Current(record=entry.record, text_digest=entry.last.text_digest, locator=entry.last.locator,
                   shape=entry.shape)


def current_of(entry: Entry) -> Current:
    """One stored entry as this round's finding, for a caller that re-renders a stored round (§2.7).

    The round's own facts are on the sighting (§2.0), not on the record: the record is written once and
    never rewritten, so a renderer that read the shape off it would print the first round's shape forever.
    """
    if not entry.sightings:
        raise Refused(f"an entry with no sighting has no round's shape to render: {entry.fingerprint}")
    return _entry_as_current(entry)


def _compare_shape(previous: Entry, current: Current) -> tuple[str, tuple[str, ...]]:
    if previous.shape == current.shape:
        return "carried", ()
    comps = []
    if previous.last.text_digest != current.text_digest:
        comps.append("text digest")
    if C.locator_component(previous.last.locator) != C.locator_component(current.locator):
        comps.append("locator")
    return "changed-shape", tuple(comps) or ("unknown",)


def _refusal_modifier(p: Entry, previous: Mapping[str, Entry], linked_prev: set[str],
                      refused: Sequence[tuple[str, str, str, str, str]]) -> tuple[str | None, str | None]:
    """§2.2: a predecessor whose keys a refusal line this round carries prints ``refused this round``.

    And §9 item 1's closing mechanism: where the refusal's **unit** is what failed, its line carries
    ``unit: unknown`` and no key can match it.  The keys that did *not* fail still separate — mode,
    kind, direction — and where exactly **one** unmatched predecessor answers to them, the
    predecessor is named.  Where more than one answers, nothing is attributed: ambiguity is
    printed as ambiguity, which is what the page does everywhere else an exactly-one rule cannot
    fire.
    """
    rec = p.record
    key = C.unit_key(rec)
    for mode, kind, unit_key, direction, fld in refused:
        if unit_key == "unknown":
            continue                                  # the reconstruction failure is handled below
        if (mode, kind, direction) != (rec["mode"], rec["kind"], rec["direction"]):
            continue
        if unit_key != key:
            continue
        return "refused this round", fld
    # the reconstruction-failure case: the line's unit key is unknown, so the match is by the keys that stood
    for mode, kind, unit_key, direction, fld in refused:
        if unit_key != "unknown":
            continue
        if (mode, kind, direction) != (rec["mode"], rec["kind"], rec["direction"]):
            continue
        candidates = [fp for fp in previous
                      if fp not in linked_prev and previous[fp].record["mode"] == mode
                      and previous[fp].record["kind"] == kind
                      and previous[fp].record["direction"] == direction]
        if len(candidates) == 1:
            return "refused this round", fld
        return None, None
    return None, None
