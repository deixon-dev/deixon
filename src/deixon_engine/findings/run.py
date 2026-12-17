"""The writer's invocation: §2.1's record, §2.0's sighting, and the two passes one **run** holds.

§9's third item is the sentence this module turns into a mechanism.  The page says the
first-sighting write "is **its own pass**, so the replay's re-run is a second invocation and no run
holds two records of one fingerprint across two majors. That last clause is a discipline and not
yet a mechanism — a single process that both wrote the `schema: 1` records and re-ran the producer
would break clause 8."  Here one invocation *is* one ``Run``, clause 8's fingerprint set belongs to
the run and not to a pass, and a second pass that writes a fingerprint the first pass already wrote
is refused — by the run, before the store is touched, which is why the refusal is clause 8's and
not a store accident.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from . import contract as C
from .report import Diff, Gates, MappingHead, Report, build
from .store import Refused, Sighting, Store, compare, current_from


@dataclass
class Raw:
    """A stored round's raw output, as the retention table kept it — the material of a first sighting."""

    mode: str
    kind: str
    direction: str = "none"
    path: str | None = None
    function: str | None = None
    req: str | None = None
    source: str | None = None          # the stored text of the unit, when the retention kept it
    predicate: str | None = None
    witness: Any = "none"


class Run:
    """One invocation of the writer.  Everything it writes is one run's worth of findings."""

    def __init__(self, store: Store | None = None, round_label: str = "r1") -> None:
        self.store = store
        self.round_label = round_label
        self.written: dict[str, str] = {}          # fingerprint → the pass that wrote it, in this run
        self.passes: list[str] = []

    # §2.2 clause 8, over the run and not over a pass
    def _claim(self, record: Mapping[str, Any], pass_name: str) -> None:
        fp = record["fingerprint"]
        if fp in self.written:
            raise C.RunRefused(
                f"clause 8: {fp} is already in this run ({self.written[fp]}), and a second record of one "
                f"fingerprint is a refusal and not a merge — {pass_name} cannot write it again")

    def write(self, record: Mapping[str, Any], sighting: Sighting, *, pass_name: str,
              artefacts: Iterable[str] | None = None, source: str | None = None) -> None:
        self._claim(record, pass_name)
        refusals = C.validate(record, artefacts=artefacts, sighting=sighting.as_dict(), source=source)
        if refusals:
            raise Refused("; ".join(r.line() for r in refusals))
        if self.store is not None:
            self.store.write(record, sighting, artefacts=artefacts)
        self.written[record["fingerprint"]] = pass_name

    # the first pass: §2.1's migration path, one record written once at first sighting
    def first_sighting(self, items: Sequence[Raw], *, round_label: str | None = None) -> tuple[list[dict], list[C.Refusal]]:
        label = round_label or self.round_label
        self.passes.append("first-sighting")
        records: list[dict] = []
        refusals: list[C.Refusal] = []
        for item in items:
            rebuilt = _rebuild(item)
            if rebuilt is None:
                refusals.append(C.Refusal(item.mode, item.kind, "unknown", item.direction, "unit",
                                          "the stored output does not rebuild the unit key"))
                continue
            record = C.mint_record(mode=item.mode, kind=item.kind, unit=rebuilt, direction=item.direction,
                                   witness=item.witness, locator=C.no_locator("pre-contract"),
                                   basis="read", schema="1.0")
            sighting = Sighting(round=label, shape=record["shape"], text_digest=rebuilt["text_digest"],
                                locator=record["locator"], relation="unknown", address="unresolved",
                                state="new")
            self.write(record, sighting, pass_name="first-sighting", source=item.source)
            records.append(record)
        return records, refusals

    # the second pass: the producer's round, compared, rendered and written
    def produce_round(self, records: Sequence[Mapping[str, Any]], *, diff: Diff, head: MappingHead,
                      gates: Gates = Gates(), refusals: Sequence[C.Refusal] = (),
                      language: str | None = None, pre_contract: tuple[int, int] = (0, 0),
                      previous_unknown: int | None = None, bound: str = "", constants: str = "",
                      change: str = "", checked: str = "", grade: str = "", incomplete: int | None = None,
                      artefacts: Iterable[str] | None = None,
                      sources: Mapping[str, str] | None = None,
                      round_label: str | None = None) -> Report:
        """One round, and ``sources`` is the encoding it holds: path → the text it read the unit from.

        §2.2 clause 3's resolution half is only a check where the caller holds the encoding, and a
        round produced over a changed tree *is* such a caller — so the mapping is threaded into every
        validation this invocation makes: the producer's own check here, the renderer's, and the store
        write that persists the sighting.  A record whose ordinals do not resolve in the text the round
        holds, or whose span digest is another span's, is refused before it is stored or rendered.
        """
        self.passes.append("produce")
        label = round_label or self.round_label
        currents = [current_from(r) for r in records]
        clash = C.check_one_per_fingerprint([c.record for c in currents])
        if clash:
            raise C.RunRefused("; ".join(r.line() for r in clash))
        for current in currents:                      # clause 8 over the run, before anything is compared
            self._claim(current.record, "produce")
        # §2.2 clauses 3, 4 and 5 at the producer: the round's artefacts and sources, and the sighting
        # this round computes, are what make the resolution, containment and sighting halves callable
        # rather than parameterised
        for current in currents:
            sighting = {"shape": current.shape, "text_digest": current.text_digest, "locator": current.locator}
            refused = C.validate(current.record, language=language, artefacts=artefacts, sighting=sighting,
                                 source=C.source_for(current.record, sources))
            if refused:
                raise Refused("; ".join(r.line() for r in refused))
        previous = self.store.previous_entries(label) if self.store is not None else {}
        comparison = compare(previous, currents,
                             dispositions=self.store.dispositions if self.store is not None else None,
                             refusals=refusals,
                             suppressed=set(self.store.baseline.active(label)) if self.store else set())
        report = build(label, currents, comparison, diff=diff, head=head, gates=gates,
                       store=self.store, refusals=refusals, language=language, pre_contract=pre_contract,
                       previous_unknown=previous_unknown, bound=bound, constants=constants,
                       change=change, checked=checked, grade=grade, incomplete=incomplete, artefacts=artefacts,
                       sources=sources)
        if self.store is not None:
            report.persist(self.store, artefacts=artefacts, sources=sources)
        for current in currents:
            self.written[current.fingerprint] = "produce"
        return report


def _rebuild(item: Raw) -> dict | None:
    """Rebuild a unit from stored output: the digest is recomputed, never guessed."""
    if item.mode == "code":
        if not item.path or not item.function or not item.source:
            return None
        try:
            digest = C.text_digest(item.source, item.function)
        except (KeyError, SyntaxError):
            return None
        return {"path": C.normalise_path(item.path), "function": item.function, "text_digest": digest}
    if not item.req or not item.predicate:
        return None
    return {"req": item.req, "text_digest": C.requirements_text_digest(item.predicate)}
