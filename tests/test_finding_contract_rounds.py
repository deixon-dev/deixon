"""§2.5's store and comparison states, §2.7's seven blocks and six equations, and the golden harness.

Every identity here plants a **second** as well as a **missing** term (§5), and the plants are
*renderings*: as in the review that accepted the page, the rules produce the round and the test
varies what the report prints, because the defect class at issue is a report whose arithmetic
closes over links it did not make.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

from deixon_engine.findings import contract as C
from deixon_engine.findings import report as R
from deixon_engine.findings import run as RUN
from deixon_engine.findings import store as S

KIND = "wait-without-predicate-loop"
MODULE = "def alpha():\n    a = 1\n    b = 2\n\n\ndef beta():\n    c = 3\n"


# --- builders -------------------------------------------------------------------------------------------------


def code(unit: str = "m.py::alpha", *, kind: str = KIND, direction: str = "none", td: str = "t1",
         ordinals: tuple[int, ...] = (1,), probes: int = 2, basis: str = "confirmed",
         locator: dict | None = None, schema: str = C.SCHEMA) -> dict:
    """A code-mode record over a unit named as a key; the text digest is a fact of the round."""
    path, _, function = unit.partition("::")
    loc = locator if locator is not None else C.sites_locator(path, ordinals, "d" * 64, probes)
    return C.mint_record(mode="code", kind=kind, unit={"path": path, "function": function, "text_digest": td},
                         basis=basis, direction=direction, locator=loc,
                         witness={"artifact": "r/w.json", "digest": "w1", "scope": {"profile": "default"}},
                         confirm_ref={"checker": "c", "scope": function, "tree": "head"}, schema=schema)


def req(kind: str = "spec-unfaithful", direction: str = "weaker", *, td: str = "r1", unit: str = "REQ-1",
        ordinal: int = 1, basis: str = "confirmed") -> dict:
    loc = C.sites_locator("docs/req.md", [ordinal], "e" * 64, 2,
                          comparable="length-equal") if kind == "spec-unfaithful" else \
        C.no_locator("reading-differs")
    return C.mint_record(mode="requirements", kind=kind, unit={"req": unit, "text_digest": td}, basis=basis,
                         direction=direction, locator=loc,
                         witness={"artifact": "r/w.json", "digest": "w1", "scope": {"scope": 3}},
                         confirm_ref={"checker": "compare_readings", "scope": unit, "tree": "head"})


#: the head tree: alpha's first site spans two lines, only one of which the change added — so the
#: default round is `in-touched` and the tests that need `introduced` say so with their own head.
HEAD = R.MappingHead(units={"m.py::alpha": {2, 3}, "m.py::beta": {5}, "REQ-1": {1}, "REQ-2": {1},
                            "REQ-3": {1}, "REQ-7": {1}, "REQ-9": {1}},
                     sites={("m.py::alpha", (1,)): {2, 3}, ("m.py::alpha", (1, 2)): {2, 3},
                            ("m.py::alpha", (1, 2, 3)): {2, 3}},
                     missing=["gone.py::gamma"])
ADDED = R.MappingHead(units={"m.py::alpha": {2}}, sites={("m.py::alpha", (1,)): {2}})
#: the change under review: one file, one added line, and the requirement identifiers it touches —
#: a requirements review's diff names @reqs, which is what a requirement unit resolves against.
DIFF = R.Diff.of(["m.py", "REQ-1", "REQ-2", "REQ-3", "REQ-7", "REQ-9"], {"m.py": [2]}, ["m.py::alpha"])
GATES = R.Gates([])


def round_of(tmp_path, label: str, records, *, diff: Diff = DIFF, head: R.MappingHead = HEAD,
             refusals=(), pre_contract=(0, 0), gates: R.Gates = GATES, baseline=None, **kw) -> R.Report:
    """One invocation: §2.4's 'the replay's re-run is a second invocation', so a fresh Run each round."""
    store = S.Store(tmp_path)
    if baseline is not None:
        store.baseline.write(baseline)
    run = RUN.Run(store, label)
    return run.produce_round(records, diff=diff, head=head, gates=gates, refusals=refusals,
                             pre_contract=pre_contract, change="one file", bound="@1", constants="L=2",
                             checked="alpha, beta", **kw)


def handmade(rows: dict, comparison: S.Comparison, extent: dict | None = None,
            refusals=()) -> R.Report:
    """A report as a *rendering* — the structure a defective renderer would hand over."""
    base = {"handed_in": 0, "suppressed": 0, "suppressed_with_predecessor": 0, "previous_handed_in": 0,
            "unknown": 0, "incomplete": len(refusals), "pre_contract_written": 0, "pre_contract_reached": 0,
            "change": "x", "bound": "", "constants": "", "checked": ""}
    base.update(extent or {})
    return R.Report(round="r9", rows=rows, extent=base, refusals=list(refusals), comparison=comparison)


def row(fp: str, *, predecessor: str | None = None, state: str = "carried", record: dict | None = None) -> R.Row:
    return R.Row(fingerprint=fp, record=record or code(), state=state, rule="same-identity",
                 predecessor=predecessor, relation="in-touched", address="unit", weight="advisory")


# --- §2.5 the store: append-only, one entry per finding, one sighting per round --------------------------------


def test_a_carried_finding_is_one_finding(tmp_path):
    a = code()
    r1 = round_of(tmp_path, "r1", [a])
    assert r1.rows["in-touched"] and r1.equations_hold()
    r2 = round_of(tmp_path, "r2", [code()])
    assert r2.rows["in-touched"][0].state == "carried"
    entry = S.Store(tmp_path).entries()[a["fingerprint"]]
    assert [s.round for s in entry.sightings] == ["r1", "r2"]
    assert entry.record == a                                   # the record is written once and never edited
    assert r2.equations_hold()


def test_a_shape_change_links_and_does_not_duplicate(tmp_path):
    a = code(td="t1")
    round_of(tmp_path, "r1", [a])
    r2 = round_of(tmp_path, "r2", [code(td="t2")])
    assert r2.rows["in-touched"][0].state == "changed-shape"
    assert r2.rows["in-touched"][0].components == ("text digest",)
    assert r2.rows["gone"] == []
    assert len(S.Store(tmp_path).entries()) == 1
    shapes = [h["shape"] for h in S.Store(tmp_path).entries()[a["fingerprint"]].shapes()]
    assert len(shapes) == 2 and shapes[0] != shapes[1]


def test_a_renumbered_unit_links_by_text_digest(tmp_path):
    round_of(tmp_path, "r1", [req(unit="REQ-1", td="same")])
    r2 = round_of(tmp_path, "r2", [req(unit="REQ-7", td="same")])
    assert r2.rows["in-touched"][0].state == "relinked"
    assert r2.rows["in-touched"][0].rule == "renumbered"
    assert r2.rows["gone"] == []
    assert r2.equations_hold()


def test_a_moved_unit_links_as_moved(tmp_path):
    round_of(tmp_path, "r1", [code("m.py::alpha", td="same")])
    r2 = round_of(tmp_path, "r2", [code("m.py::beta", td="same")])
    assert r2.rows["in-touched"][0].rule == "moved"
    assert r2.rows["in-touched"][0].state == "relinked"


def test_a_carried_round_writes_one_sighting_per_round(tmp_path):
    store = S.Store(tmp_path)
    RUN.Run(store, "r1").produce_round([code()], diff=DIFF, head=HEAD)
    with pytest.raises(S.Refused):                     # one sighting per round per finding
        store.write(code(), S.Sighting(round="r1", shape=code()["shape"], text_digest="t1",
                                       locator=code()["locator"]))
    rewritten = dict(code(), kind="blocking-under-lock")      # one fingerprint, another claim: never rewritten
    with pytest.raises(S.Refused):
        store.write(rewritten, S.Sighting(round="r2", shape=rewritten["shape"], text_digest="t1",
                                          locator=rewritten["locator"]))
    # a later round's second shape is appended to the sighting and leaves the record alone
    RUN.Run(store, "r2").produce_round([code(td="t2")], diff=DIFF, head=HEAD)
    entry = store.entries()[code()["fingerprint"]]
    assert entry.record["unit"]["text_digest"] == "t1"          # the record is what round 1 wrote
    assert entry.sightings[-1].text_digest == "t2"              # the round's own fact is on the sighting


# --- §2.5's link rules: one link in, one link out -------------------------------------------------------------


def test_a_direction_flip_links_as_direction_changed(tmp_path):
    round_of(tmp_path, "r1", [req("spec-unfaithful", "weaker")])
    r2 = round_of(tmp_path, "r2", [req("spec-unfaithful", "stronger")])
    successor = r2.rows["in-touched"][0]
    assert successor.state == "relinked" and successor.rule == "direction-changed"
    assert successor.predecessor is not None
    assert r2.rows["gone"] == []                                   # a flip is not a disappearance
    assert r2.equations_hold() and r2.link_identity_failures() == []


def test_two_direction_matches_do_not_link(tmp_path):
    # (i) one predecessor, two findings differing from it in direction alone
    round_of(tmp_path, "r1", [req("spec-unfaithful", "weaker")])
    r2 = round_of(tmp_path, "r2", [req("spec-unfaithful", "stronger"), req("spec-unfaithful", "both")])
    assert [r.state for r in r2.rows["in-touched"]] == ["new", "new"]
    (gone,) = r2.rows["gone"]
    assert gone.state == "gone-unexplained" and gone.modifier == "unlinked"
    assert r2.equations_hold()
    # (ii) the mirror: two predecessors, one finding, so the order decides nothing
    tmp2 = tmp_path / "mirror"
    round_of(tmp2, "r1", [req("spec-unfaithful", "weaker"), req("spec-unfaithful", "stronger")])
    forward = round_of(tmp2, "r2", [req("spec-unfaithful", "both")])
    tmp3 = tmp_path / "mirror-reversed"
    round_of(tmp3, "r1", [req("spec-unfaithful", "stronger"), req("spec-unfaithful", "weaker")])
    backward = round_of(tmp3, "r2", [req("spec-unfaithful", "both")])
    assert [r.state for r in forward.rows["in-touched"]] == ["new"]
    assert sorted(g.modifier for g in forward.rows["gone"]) == ["unlinked", "unlinked"]
    assert [g.detail for g in forward.rows["gone"]] == [g.detail for g in backward.rows["gone"]]
    assert forward.render().split("equations")[1] == backward.render().split("equations")[1]


def test_a_live_predecessor_is_not_relinked(tmp_path):
    """r2.5's B1: `weaker` stays, `stronger` arrives — one carried row, one new row, no predecessor with two."""
    round_of(tmp_path, "r1", [req("spec-unfaithful", "weaker")])
    r2 = round_of(tmp_path, "r2", [req("spec-unfaithful", "weaker"), req("spec-unfaithful", "stronger")])
    states = sorted((r.state, r.rule) for r in r2.rows["in-touched"])
    assert states == [("carried", "same-identity"), ("new", None)]
    assert r2.rows["gone"] == []
    assert r2.equations_hold() and r2.link_identity_failures() == []


def test_a_linked_predecessor_is_not_gone(tmp_path):
    round_of(tmp_path, "r1", [req("spec-unfaithful", "weaker")])
    r2 = round_of(tmp_path, "r2", [req("spec-unfaithful", "stronger")])
    assert r2.rows["gone"] == []
    assert r2.comparison.relinked_predecessors == 1


def test_a_split_links_one_and_names_the_other(tmp_path):
    round_of(tmp_path, "r1", [req(unit="REQ-1", td="same")])
    r2 = round_of(tmp_path, "r2", [req(unit="REQ-1", td="same"), req(unit="REQ-2", td="same")])
    by_unit = {r.record["unit"]["req"]: r for r in r2.rows["in-touched"]}
    assert by_unit["REQ-1"].state == "carried"
    assert by_unit["REQ-2"].state == "new"
    assert r2.equations_hold()
    # (ii) the predecessor's key gone and two units carrying its digest: rule 3 fires on neither
    tmp2 = tmp_path / "gone-key"
    round_of(tmp2, "r1", [req(unit="REQ-1", td="same")])
    r2 = round_of(tmp2, "r2", [req(unit="REQ-2", td="same"), req(unit="REQ-3", td="same")])
    assert [r.state for r in r2.rows["in-touched"]] == ["new", "new"]
    (gone,) = r2.rows["gone"]
    # the near-miss names both candidates, each by its identity — that is the modifier's whole job
    assert gone.modifier == "unlinked"
    named = gone.detail.split(", ")
    assert len(named) == 2 and all(len(n) == 64 for n in named)
    assert r2.equations_hold()


def test_unlinked_is_a_modifier_and_never_a_state(tmp_path):
    round_of(tmp_path, "r1", [req("spec-unfaithful", "weaker")])
    r2 = round_of(tmp_path, "r2", [req("spec-unfaithful", "stronger"), req("spec-unfaithful", "both")])
    text = r2.render()
    extent = text.split("(2) introduced")[0]
    assert "unlinked: " not in extent                        # the states' line lists no modifier
    assert "gone-unexplained" in text
    assert r2.equations_hold()
    assert {e.name: e.lhs for e in r2.equations()}["E2"] == 1   # the term is gone-unexplained, once


def test_only_the_four_link_rules_link(tmp_path):
    """Every rule a round can fire is one of 2.5's, in its order, and there is no fifth."""
    used: set[str] = set()
    a, b = code("m.py::alpha"), code("m.py::beta")
    pair = tmp_path / "carry"
    used |= {link.rule for link in round_of(pair, "r1", [a, b]).comparison.findings.values()}
    used |= {link.rule for link in round_of(pair, "r2", [a, b]).comparison.findings.values()}
    flip = tmp_path / "3"
    round_of(flip, "r1", [req("spec-unfaithful", "weaker")])
    used |= {link.rule for link in round_of(flip, "r2", [req("spec-unfaithful", "stronger")]).comparison.findings.values()}
    moved = tmp_path / "4"
    round_of(moved, "r1", [code("m.py::alpha", td="same")])
    used |= {link.rule for link in round_of(moved, "r2", [code("m.py::beta", td="same")]).comparison.findings.values()}
    used.discard(None)                                   # a `new` finding carries no rule, which is the point
    assert used <= set(S.LINK_RULES)
    assert used == {"same-identity", "direction-changed", "moved"}
    assert S.LINK_RULES == ("same-identity", "direction-changed", "moved", "renumbered", "declared")
    # a fifth rule would have to appear in this module, and the only rule names it spells are these
    source = Path(S.__file__).read_text()
    assert '"declared"' in source and "rule-5" not in source


def test_a_declared_link_needs_a_name_and_a_date_and_is_refused_where_redundant(tmp_path):
    prev = {code()["fingerprint"]: S.Entry(record=code(), sightings=[S.Sighting(
        round="r1", shape=code()["shape"], text_digest="t1", locator=code()["locator"])])}
    fp = code()["fingerprint"]
    with pytest.raises(S.Refused):
        S.compare(prev, [S.current_from(code())], declared=[{"fingerprint": fp, "successor": fp}])
    with pytest.raises(S.Refused):                            # redundant: rule 1 already made it
        S.compare(prev, [S.current_from(code())],
                  declared=[{"fingerprint": fp, "successor": fp, "who": "owner", "round": "r2"}])


# --- §2.5 the disposition log ---------------------------------------------------------------------------------


def test_gone_reads_the_disposition_log(tmp_path):
    a = code()
    round_of(tmp_path, "r1", [a])
    store = S.Store(tmp_path)
    store.dispositions.append({"fingerprint": a["fingerprint"], "disposition": "fixed", "who": "owner",
                              "round": "r2", "reason": "the lock is held now"})
    r2 = round_of(tmp_path, "r2", [])
    (gone,) = r2.rows["gone"]
    assert gone.state == "gone-closed"
    assert gone.ruling["disposition"] == "fixed" and gone.ruling["who"] == "owner"
    assert "fixed by owner" in r2.render()
    assert r2.equations_hold()


def test_gone_without_a_disposition_is_unexplained(tmp_path):
    round_of(tmp_path, "r1", [code()])
    r2 = round_of(tmp_path, "r2", [])
    (gone,) = r2.rows["gone"]
    assert gone.state == "gone-unexplained" and gone.ruling is None
    # B1: the next round is correct and empty, and the disappearance is not re-printed or re-counted
    r3 = round_of(tmp_path, "r3", [])
    assert r3.rows["gone"] == []
    assert {e.name: (e.lhs, e.rhs) for e in r3.equations()}["E2"] == (0, 0)
    assert r3.equations_hold()


def test_a_ruling_dated_before_the_last_sighting_does_not_close_it(tmp_path):
    a = code()
    round_of(tmp_path, "r1", [a])
    store = S.Store(tmp_path)
    store.dispositions.append({"fingerprint": a["fingerprint"], "disposition": "fixed", "who": "owner",
                              "round": "r0", "reason": "older round"})
    r2 = round_of(tmp_path, "r2", [])
    assert r2.rows["gone"][0].state == "gone-unexplained"


def test_a_disposition_log_is_append_only(tmp_path):
    path = tmp_path / "dispositions.jsonl"
    log = S.DispositionLog(path)
    first = log.append({"fingerprint": "fp1", "disposition": "fixed", "who": "owner", "round": "r2", "reason": "a"})
    with pytest.raises(S.Refused):                            # a second line that supersedes nothing
        log.append({"fingerprint": "fp1", "disposition": "owner-ruled", "who": "owner", "round": "r3", "reason": "b"})
    second = log.append({"fingerprint": "fp1", "disposition": "owner-ruled", "who": "owner", "round": "r3",
                         "reason": "b", "supersedes": first["id"]})
    assert log.effective("fp1")["disposition"] == "owner-ruled"      # the chain resolves to the later word
    assert len(log.lines()) == 2                                     # and both rounds survive
    with pytest.raises(S.Refused):                                   # a ruling by a machine is not a ruling
        log.append({"fingerprint": "fp1", "disposition": "fixed", "who": "renderer", "round": "r4", "reason": "c"})
    with pytest.raises(S.Refused):                                   # `open` is the absence of a ruling
        log.append({"fingerprint": "fp2", "disposition": "open", "who": "owner", "round": "r4", "reason": "d"})


# --- §2.2's refusal, and §9 item 1's closing mechanism --------------------------------------------------------


def test_an_incomplete_finding_is_counted_not_dropped(tmp_path):
    refusal = C.Refusal("code", KIND, "m.py::alpha", "none", "locator",
                        "probe budget: 30 sites > 24; the ceiling on unit size")
    r1 = round_of(tmp_path, "r1", [code("m.py::beta")], refusals=[refusal], incomplete=1)
    text = r1.render()
    assert "incomplete: 1" in text
    for key in ("mode=code", "kind=" + KIND, "unit_key=m.py::alpha", "direction=none", "field=locator"):
        assert key in text
    assert {e.name: (e.lhs, e.rhs) for e in r1.equations()}["E4"] == (1, 1)
    # a refusal line carrying only a kind fails: the five keys are what a predecessor can be matched on
    thin = C.Refusal("code", KIND, "unknown", "none", "locator")
    assert "unit_key=unknown" in thin.line() and "unit_key=" in thin.line()
    # the producer's count larger than the printed lines fails E4
    plant = round_of(tmp_path / "plant", "r1", [code("m.py::beta")], refusals=[refusal], incomplete=2)
    assert {e.name: e.ok for e in plant.equations()}["E4"] is False


def test_the_validator_is_the_one_caller_of_four(tmp_path):
    """§2.2: the producer, the renderer, the store and the export all ask the same validator.

    Each path gets a record the validator refuses and is expected to refuse it too.  The record is
    forged *after* ``mint_record`` (a shape that does not recompute, clause 5), which is the case a
    constructor cannot catch by construction and a caller that does not validate accepts.
    """
    record = code()
    forged = dict(record, shape="0" * 64)

    # (1) the store refuses before it writes
    store = S.Store(tmp_path / "store")
    with pytest.raises(S.Refused):
        store.write(forged, S.Sighting(round="r1", shape=forged["shape"], text_digest="t1",
                                       locator=forged["locator"]))
    assert store.entries() == {}

    # (2) the producer refuses before it compares or writes
    producer = S.Store(tmp_path / "producer")
    with pytest.raises(S.Refused):
        RUN.Run(producer, "r1").produce_round([forged], diff=DIFF, head=HEAD)
    assert producer.entries() == {}

    # (3) the renderer refuses what it would otherwise render
    current = S.Current(record=forged, text_digest="t1", locator=forged["locator"], shape=forged["shape"])
    with pytest.raises(S.Refused):
        R.build("r1", [current], S.Comparison(), diff=DIFF, head=HEAD)

    # (4) the JSON export refuses a stored entry that no longer validates
    good = code()
    store.write(good, S.Sighting(round="r1", shape=good["shape"], text_digest="t1", locator=good["locator"]))
    path = store.entries_dir / f"{good['fingerprint']}.json"
    entry = json.loads(path.read_text())
    entry["record"]["shape"] = "0" * 64
    path.write_text(json.dumps(entry))
    with pytest.raises(S.Refused):
        store.export_records()


def test_clause_four_containment_is_asked_in_the_writing_path(tmp_path):
    """§2.2 clause 4: the witness must be one of the round's artefacts, and the producer supplies them."""
    store = S.Store(tmp_path)
    with pytest.raises(S.Refused):
        RUN.Run(store, "r1").produce_round([code()], diff=DIFF, head=HEAD, artefacts={"other"})
    assert store.entries() == {}
    report = RUN.Run(store, "r2").produce_round([code()], diff=DIFF, head=HEAD, artefacts={"w1"})
    assert report.equations_hold()


def test_a_refused_predecessor_says_so(tmp_path):
    """§5's row, extended by §9 item 1 to the reconstruction failure: the row names its predecessor."""
    a = code("m.py::alpha")
    round_of(tmp_path, "r1", [a])
    # the producer refuses the same finding this round, and its **unit** is what failed
    refusal = C.Refusal("code", KIND, "unknown", "none", "unit",
                        "the stored output does not rebuild the unit key")
    r2 = round_of(tmp_path, "r2", [], refusals=[refusal], incomplete=1)
    (gone,) = r2.rows["gone"]
    assert gone.state == "gone-unexplained"                 # the modifier adds no term
    assert gone.modifier == "refused this round" and gone.detail == "unit"
    assert gone.fingerprint == a["fingerprint"]             # the predecessor it belongs to, named
    assert "refused this round: unit" in r2.render()
    assert {e.name: e.ok for e in r2.equations()}["E2"] is True
    # the planted second: where two predecessors answer to the same keys, nothing is attributed
    two = tmp_path / "two"
    round_of(two, "r1", [code("m.py::alpha"), code("m.py::beta")])
    r2 = round_of(two, "r2", [], refusals=[refusal], incomplete=1)
    assert [g.modifier for g in r2.rows["gone"]] == [None, None]
    # a refusal whose keys are known but different leaves the predecessor unmatched rather than guessed
    other = C.Refusal("code", "blocking-under-lock", "m.py::alpha", "none", "locator")
    three = tmp_path / "other-key"
    round_of(three, "r1", [code("m.py::alpha")])
    r2 = round_of(three, "r2", [], refusals=[other], incomplete=1)
    assert r2.rows["gone"][0].modifier is None


def test_a_suppressed_finding_keeps_its_predecessor_state(tmp_path):
    third = code("m.py::alpha", kind="blocking-under-lock")
    round_of(tmp_path, "r1", [code("m.py::alpha"), code("m.py::beta"), third])
    # three findings saved in round 1; round 2 carries all three and suppresses one of them
    kept = [code("m.py::alpha"), code("m.py::beta"), third]
    store = S.Store(tmp_path)
    store.baseline.write([{"fingerprint": kept[0]["fingerprint"], "reason": "accepted risk",
                           "expires": "r9", "by": "owner"}])
    r2 = round_of(tmp_path, "r2", kept)
    assert r2.suppressed == 1
    assert r2.suppressed_with_predecessor == 1
    assert r2.comparison.predecessors[kept[0]["fingerprint"]].state == "carried"
    assert {e.name: (e.lhs, e.rhs) for e in r2.equations()}["E2"] == (3, 3)
    assert r2.equations_hold()
    assert "of which with a predecessor: 1" in r2.render()


def test_suppression_requires_a_reason_and_an_expiry(tmp_path):
    store = S.Store(tmp_path)
    for missing in ({"reason": "x", "expires": "r9"}, {"by": "owner", "expires": "r9"},
                    {"by": "owner", "reason": "x"}):
        with pytest.raises(S.Refused):
            store.baseline.write([dict({"fingerprint": "fp"}, **missing)])


def test_an_expired_suppression_reports_again(tmp_path):
    a = code()
    round_of(tmp_path, "r1", [a])
    store = S.Store(tmp_path)
    store.baseline.write([{"fingerprint": a["fingerprint"], "reason": "accepted risk",
                           "expires": "r1", "by": "owner"}])
    r2 = round_of(tmp_path, "r2", [a])
    assert r2.suppressed == 0 and len(r2.rows["in-touched"]) == 1


# --- §2.7 the relation ladder, the weight, and the blocks -----------------------------------------------------


def test_relation_is_computed_and_never_guessed():
    diff = R.Diff.of(["m.py"], {"m.py": [2]})
    head = R.MappingHead(units={"m.py::alpha": {2}, "m.py::beta": {5}, "other.py::delta": {9}},
                         sites={("m.py::alpha", (1,)): {2}})
    assert R.relation(code(), head, diff).address == "introduced|site"
    assert R.relation(code("m.py::beta"), head, diff).address.startswith("in-touched|unit")
    assert R.relation(code("other.py::delta"), head, diff).address.startswith("outside")
    assert R.relation(code("gone.py::gamma"), head, diff).address == "unknown|unresolved"
    # an unknown subject is never `outside`, even when its file is in the diff
    assert R.relation(code("gone.py::gamma"), head, R.Diff.of(["gone.py"])).address == "unknown|unresolved"


def test_a_locator_less_finding_relates_at_unit_granularity(tmp_path):
    java = C.mint_record(mode="code", kind=KIND, unit={"path": "m.java", "function": "alpha", "text_digest": "t1"},
                         basis="confirmed", locator=C.no_locator("vocabulary-not-filled"),
                         witness={"artifact": "r/w.json", "digest": "w1", "scope": {}},
                         confirm_ref={"checker": "c", "scope": "alpha", "tree": "head"})
    head = R.MappingHead(units={"m.java::alpha": {1, 2}})
    r = round_of(tmp_path, "r1", [java], head=head, diff=R.Diff.of(["m.java"]))
    (row,) = r.rows["in-touched"]
    assert row.address == "unit" and row.relation == "in-touched"
    assert r.rows["unknown"] == [] and r.rows["outside"] == []


def test_unknown_rows_have_a_block(tmp_path):
    head = R.MappingHead(units={}, sites={}, missing=["gone.py::gamma"])
    r = round_of(tmp_path, "r1", [code("gone.py::gamma")], head=head)
    assert len(r.rows["unknown"]) == 1
    assert "did not resolve" in r.render() or "not found" in r.render() or r.rows["unknown"][0].address == "unresolved"
    assert r.equations_hold()


def test_an_unknown_surge_is_an_event(tmp_path):
    head = R.MappingHead(units={}, sites={})
    r1 = round_of(tmp_path, "r1", [code("gone.py::gamma")], head=head)
    r2 = round_of(tmp_path, "r2", [code("gone.py::gamma"), code("gone.py::delta")], head=head,
                  previous_unknown=1)
    assert "unknown rose: 1 → 2" in r2.render()
    assert "unknown rose" not in r1.render()


def test_outside_diff_findings_are_still_reported(tmp_path):
    r = round_of(tmp_path, "r1", [code("m.py::beta")], diff=R.Diff.of(["other.py"]))
    assert len(r.rows["outside"]) == 1
    assert "outside" in r.render()
    assert r.equations_hold()


def test_only_an_introduced_confirmed_finding_can_gate(tmp_path):
    gates = R.Gates([{"mode": "code", "kind": KIND, "language": "Python", "on_since": "r1",
                      "by": "owner", "reason": "measured"}])
    introduced = round_of(tmp_path / "a", "r1", [code("m.py::alpha", ordinals=(1,))], gates=gates,
                          head=ADDED, diff=R.Diff.of(["m.py"], {"m.py": [2]}))
    assert introduced.rows["introduced"][0].weight == "gate"
    outside = round_of(tmp_path / "b", "r1", [code("m.py::beta")], gates=gates, diff=R.Diff.of(["other.py"]))
    assert outside.rows["outside"][0].weight == "advisory"
    assert R.weight(code(), "introduced|site", gates, "Java") == "advisory"      # unlisted row
    assert R.weight(code(basis="read", locator=C.no_locator("read")), "introduced|unit", gates, "Python") == "advisory"


def test_a_gate_below_rung_one_names_its_unit(tmp_path):
    gates = R.Gates([{"mode": "code", "kind": KIND, "language": "Python", "on_since": "r1",
                      "by": "owner", "reason": "measured"}])
    py = round_of(tmp_path / "py", "r1", [code("m.py::alpha", ordinals=(1,))], gates=gates,
                  head=ADDED, diff=R.Diff.of(["m.py"], {"m.py": [2]}))
    assert py.rows["introduced"][0].weight == "gate"
    # the same evidence on a row without sites is in-touched at unit granularity, and advisory
    java = C.mint_record(mode="code", kind=KIND, unit={"path": "m.java", "function": "alpha", "text_digest": "t1"},
                         basis="confirmed", locator=C.no_locator("vocabulary-not-filled"),
                         witness={"artifact": "r/w.json", "digest": "w1", "scope": {}},
                         confirm_ref={"checker": "c", "scope": "alpha", "tree": "head"})
    r = round_of(tmp_path / "java", "r1", [java], gates=gates,
                 head=R.MappingHead(units={"m.java::alpha": {1, 2}}), diff=R.Diff.of(["m.java"]))
    assert r.rows["in-touched"][0].weight == "advisory"
    assert R.GATE_REACH in r.render()


def test_a_gate_needs_a_name_and_a_date():
    for missing in ("by", "on_since", "reason", "language"):
        entry = {"mode": "code", "kind": KIND, "language": "Python", "on_since": "r1", "by": "owner",
                 "reason": "measured"}
        entry.pop(missing)
        with pytest.raises(ValueError):
            R.Gates([entry])
    assert R.Gates.load(Path(C.__file__).with_name("gates.yaml")).entries == []


# --- §2.7 the six equations, each with a planted second and a planted absence ---------------------------------


def test_block_counts_sum_to_the_rows(tmp_path):
    base = round_of(tmp_path, "r1", [code("m.py::alpha"), code("m.py::beta")])
    assert base.equations_hold() and base.link_identity_failures() == []

    # E1: a row printed in two blocks (second), and a row printed in no block (absence)
    two_blocks = copy.deepcopy(base)
    two_blocks.rows["outside"].append(two_blocks.rows["in-touched"][0])
    assert {e.name: e.ok for e in two_blocks.equations()}["E1"] is False
    no_block = copy.deepcopy(base)
    no_block.rows["in-touched"] = no_block.rows["in-touched"][:-1]
    assert {e.name: e.ok for e in no_block.equations()}["E1"] is False

    # E1b: a state counted for a finding that was not handed in (the second), and a finding with no state
    extra_state = copy.deepcopy(base)
    extra_state.comparison.findings["ghost"] = S.Link("carried", "same-identity", "ghost")
    assert {e.name: e.ok for e in extra_state.equations()}["E1b"] is False
    no_state = copy.deepcopy(base)
    no_state.comparison.findings.pop(no_state.rows["in-touched"][0].fingerprint)
    assert {e.name: e.ok for e in no_state.equations()}["E1b"] is False

    # E2: a previous finding in two states (second), and one in no state (absence)
    second = copy.deepcopy(base)
    second.extent["previous_handed_in"] = 3
    assert {e.name: e.ok for e in second.equations()}["E2"] is False
    absent = copy.deepcopy(base)
    absent.extent["previous_handed_in"] = 3
    absent.comparison.predecessors.clear()
    assert {e.name: e.ok for e in absent.equations()}["E2"] is False

    # E4: the producer's count larger than the printed lines
    refusal = C.Refusal("code", KIND, "m.py::alpha", "none", "locator")
    e4 = round_of(tmp_path / "e4", "r1", [code("m.py::beta")], refusals=[refusal], incomplete=2)
    assert {e.name: e.ok for e in e4.equations()}["E4"] is False

    # E2 over the reviewer's B1 case: one finding, its disappearance, and two correct empty rounds.
    # The previous population is the previous round's handed-in set, so r3 and r4 close at 0 = 0 and
    # the one disappearance is printed once, in r2, rather than re-printed forever.
    three = tmp_path / "three"
    round_of(three, "r1", [code()])
    r2 = round_of(three, "r2", [])
    assert {e.name: (e.lhs, e.rhs) for e in r2.equations()}["E2"] == (1, 1)
    for label in ("r3", "r4"):
        later = round_of(three, label, [])
        assert {e.name: (e.lhs, e.rhs) for e in later.equations()}["E2"] == (0, 0)
        assert later.rows["gone"] == []
        assert later.equations_hold()


def test_an_absent_records_key_falls_back_and_an_empty_one_is_an_answer(tmp_path):
    """**The delta review's F4, closed on its own terms, after I declined it wrongly.** The remedy is
    presence-based: a round record whose `records` key is *absent* falls through to the entries last sighted
    below it, while an explicit `records: []` is an answer — the round handed in nothing. Getting that the
    other way round (falling through whenever the list is empty) resurrects B1's failure, because the writer
    does write `records: []` for an empty round.

    Both halves are asserted on the field that actually breaks: **E2's left side**, not
    `previous_handed_in` (which comes from the record's own `handed_in`)."""
    import json
    a = code()

    absent = tmp_path / "absent"
    round_of(absent, "r1", [a])
    (rec,) = list(absent.glob("rounds/*.json"))
    d = json.loads(rec.read_text()); d.pop("records", None); rec.write_text(json.dumps(d))
    r2 = round_of(absent, "r2", [a])
    assert {e.name: e.lhs for e in r2.equations()}["E2"] == 1, "the fallback must find the entry r1 sighted"
    assert r2.equations_hold()

    # A branch probe, not a minted shape: this fixture keeps `handed_in: 1` while emptying `records`, so its
    # `(0, 1)` is honest and `equations_hold()` is deliberately not claimed for it.
    empty = tmp_path / "empty"
    round_of(empty, "r1", [a])
    (rec2,) = list(empty.glob("rounds/*.json"))
    d2 = json.loads(rec2.read_text()); d2["records"] = []; rec2.write_text(json.dumps(d2))
    r2b = round_of(empty, "r2", [a])
    assert {e.name: e.lhs for e in r2b.equations()}["E2"] == 0, "an explicit empty list is an answer, not a gap"


def test_e2_reads_the_previous_rounds_handed_in_not_the_whole_store(tmp_path):
    """The reviewer's B1 case: r1 one finding, r2/r3/r4 empty and correct, E2 closes from r3 on."""
    a = code()
    r1 = round_of(tmp_path, "r1", [a])
    r2 = round_of(tmp_path, "r2", [])
    r3 = round_of(tmp_path, "r3", [])
    r4 = round_of(tmp_path, "r4", [])
    assert {e.name: (e.lhs, e.rhs) for e in r1.equations()}["E2"] == (0, 0)
    assert {e.name: (e.lhs, e.rhs) for e in r2.equations()}["E2"] == (1, 1)
    (gone,) = r2.rows["gone"]
    assert gone.fingerprint == a["fingerprint"] and gone.state == "gone-unexplained"
    for later in (r3, r4):
        assert later.previous_handed_in == 0
        assert {e.name: (e.lhs, e.rhs) for e in later.equations()}["E2"] == (0, 0)
        assert later.rows["gone"] == []
        assert later.equations_hold()


def test_the_previous_round_is_read_by_its_own_field_not_by_the_filename(tmp_path):
    """The reviewer's B2 case: r11's previous round is r10, not the ``r9`` a filename sort puts last."""
    a, b = code("m.py::alpha"), code("m.py::beta")
    for n in range(1, 10):
        round_of(tmp_path, f"r{n}", [a])
    r10 = round_of(tmp_path, "r10", [a, b])
    r11 = round_of(tmp_path, "r11", [a, b])
    assert {e.name: (e.lhs, e.rhs) for e in r10.equations()}["E2"] == (1, 1)
    assert {e.name: (e.lhs, e.rhs) for e in r11.equations()}["E2"] == (2, 2)
    assert r11.previous_handed_in == 2
    assert r11.equations_hold()
    assert [r["round"] for r in S.Store(tmp_path).rounds()] == [f"r{n}" for n in range(1, 12)]


def test_a_predecessor_has_exactly_one_successor():
    """§5's row: which equation refuses which report, and where the identity of the link is asserted."""
    p0, p1, s0, s1 = "P0" * 32, "P1" * 32, "S0" * 32, "S1" * 32
    links = {s0: S.Link("carried", "same-identity", p0), s1: S.Link("carried", "same-identity", p1)}
    preds = {p0: S.PredecessorState("carried", successor=s0), p1: S.PredecessorState("carried", successor=s1)}

    # the reviewer's eighth case: the recorded links are S0→P0 and S1→P1, and the report prints S0→P1, S1→P0
    swapped = handmade({"in-touched": [row(s0, predecessor=p1), row(s1, predecessor=p0)]},
                       S.Comparison(findings=dict(links), predecessors=dict(preds)),
                       {"handed_in": 2, "previous_handed_in": 2})
    assert all(e.ok for e in swapped.equations())              # every equation closes …
    assert swapped.link_identity_failures()                    # … and §5's assertion fails, which is the point

    control = handmade({"in-touched": [row(s0, predecessor=p0), row(s1, predecessor=p1)]},
                       S.Comparison(findings=dict(links), predecessors=dict(preds)),
                       {"handed_in": 2, "previous_handed_in": 2})
    assert all(e.ok for e in control.equations()) and control.link_identity_failures() == []

    # one predecessor printed by two rows: E3 fails 2 ≠ 1 and E3b fails 2 ≠ 1
    mirror_links = {s0: S.Link("relinked", "moved", p0), s1: S.Link("relinked", "moved", p0)}
    mirror_preds = {p0: S.PredecessorState("relinked", successor=s0)}
    mirror = handmade({"in-touched": [row(s0, predecessor=p0), row(s1, predecessor=p0)]},
                      S.Comparison(findings=dict(mirror_links), predecessors=dict(mirror_preds)),
                      {"handed_in": 2, "previous_handed_in": 1})
    eq = {e.name: (e.lhs, e.rhs) for e in mirror.equations()}
    assert eq["E3"] == (2, 1) and eq["E3b"] == (2, 1)
    assert mirror.link_identity_failures()

    # the merged report: one row naming two predecessors, relinked: 2 against one successor
    merged_links = {s0: S.Link("relinked", "moved", p0)}
    merged_preds = {p0: S.PredecessorState("relinked", successor=s0),
                    p1: S.PredecessorState("relinked", successor=s0)}
    merged = handmade({"in-touched": [R.Row(fingerprint=s0, record=code(), state="relinked", rule="moved",
                                            predecessor=p0 + R.PREDECESSOR_SEPARATOR + p1, relation="in-touched",
                                            address="unit", weight="advisory")]},
                      S.Comparison(findings=merged_links, predecessors=merged_preds),
                      {"handed_in": 1, "previous_handed_in": 2})
    eq = {e.name: (e.lhs, e.rhs) for e in merged.equations()}
    assert eq["E3b"] == (1, 2)                                  # E3b refuses it
    assert eq["E3"] == (2, 2)                                   # E3 closes it, by design
    assert "relinked: 1 / 2" in merged.render()                 # and the count is printed where it differs
    folded = copy.deepcopy(merged)
    folded.render = folded.render
    text = folded.render().replace("relinked: 1 / 2", "relinked: 1")
    assert "relinked: 1 / 2" not in text


def test_the_three_passing_merge_fixtures_still_pass(tmp_path):
    """§5 names three merges as passing: the digest-survives form, the both-digests-gone form, and the B1 pair."""
    # (b) one predecessor's digest survives and it is the sole claimant: relinked 1 + one gone-unexplained
    round_of(tmp_path / "b", "r1", [req(unit="REQ-1", td="keep"), req(unit="REQ-2", td="lose")])
    b = round_of(tmp_path / "b", "r2", [req(unit="REQ-9", td="keep")])
    assert [r.state for r in b.rows["in-touched"]] == ["relinked"]
    assert sorted(g.state for g in b.rows["gone"]) == ["gone-unexplained"]
    assert b.equations_hold() and b.link_identity_failures() == []
    # (a) no sole claimant: both gone-unexplained, one new
    round_of(tmp_path / "a", "r1", [req(unit="REQ-1", td="one"), req(unit="REQ-2", td="two")])
    a = round_of(tmp_path / "a", "r2", [req(unit="REQ-9", td="merged")])
    assert [r.state for r in a.rows["in-touched"]] == ["new"]
    assert sorted(g.state for g in a.rows["gone"]) == ["gone-unexplained", "gone-unexplained"]
    assert a.equations_hold() and a.link_identity_failures() == []
    # (c) the r2.5 B1 pair: one link, the other row new
    round_of(tmp_path / "c", "r1", [req("spec-unfaithful", "weaker")])
    c = round_of(tmp_path / "c", "r2", [req("spec-unfaithful", "weaker"), req("spec-unfaithful", "stronger")])
    assert c.equations_hold() and c.link_identity_failures() == []


# --- §2.7's clean control -------------------------------------------------------------------------------------


def test_a_clean_round_reports(tmp_path):
    r = round_of(tmp_path, "r1", [code("m.py::alpha")])
    text = r.render()
    for block in ("(1) extent", "(2) introduced", "(3) in-touched", "(4) outside", "(5) unknown",
                  "(6) suppressed", "(7) gone"):
        assert block in text
    assert "incomplete: 0" in text and "pre-contract: 0 / 0" in text and "unknown: 0" in text
    assert all(e.ok for e in r.equations())


# --- §2.9 numbers 1, 5 and 5b, as tests -----------------------------------------------------------------------


def test_a_reformat_keeps_every_fingerprint():
    """Number 1, as a test: a whitespace, comment and import-order round moves no fingerprint."""
    module = ("import os, sys\n\n\ndef alpha():\n    a = 1\n    b = 2\n\n\n"
              "def beta():\n    c = 3\n")
    reformatted = ("import sys\nimport os\n\n\ndef alpha():\n\n    a = 1   # a note\n    b = 2\n\n\n"
                   "def beta():\n    c = 3\n")
    for function in ("alpha", "beta"):
        before = C.mint_record(mode="code", kind=KIND,
                               unit={"path": "m.py", "function": function,
                                     "text_digest": C.text_digest(module, function)},
                               basis="read", locator=C.no_locator("read"))
        after = C.mint_record(mode="code", kind=KIND,
                              unit={"path": "m.py", "function": function,
                                    "text_digest": C.text_digest(reformatted, function)},
                              basis="read", locator=C.no_locator("read"))
        assert before["fingerprint"] == after["fingerprint"]
        assert before["shape"] == after["shape"]                     # Number 5's zero, on the same edit


def test_a_reformat_keeps_every_shape():
    module = "def alpha():\n    a = 1\n    b = 2\n"
    joined = "def alpha():\n    a = 1; b = 2\n"
    assert C.text_digest(module, "alpha") == C.text_digest(joined.replace("; ", "\n    "), "alpha")
    assert C.text_digest(module, "alpha") == C.text_digest("def alpha():\n        a = 1\n        b = 2\n", "alpha")


def test_a_black_run_churns_only_the_re_tokenised_units():
    module = "def alpha():\n    a = handle('x')\n\n\ndef beta():\n    b = 2\n"
    formatted = "def alpha():\n    a = handle(\"x\")\n\n\ndef beta():\n    b = 2\n"
    assert C.text_digest(module, "alpha") != C.text_digest(formatted, "alpha")
    assert C.text_digest(module, "beta") == C.text_digest(formatted, "beta")


# --- §2.1's migration path and §9 item 3's mechanism ----------------------------------------------------------


TEN = "\n\n\n".join(f"def unit{i}():\n    value{i} = {i}\n    return value{i}" for i in range(10))


def ten_records(schema: str = C.SCHEMA, marker: str = "") -> list[dict]:
    out = []
    for i in range(10):
        out.append(C.mint_record(
            mode="code", kind=KIND,
            unit={"path": f"m{i}{marker}.py", "function": f"unit{i}",
                  "text_digest": C.text_digest(TEN, f"unit{i}")},
            basis="confirmed" if schema == C.SCHEMA else "read",
            locator=C.sites_locator(f"m{i}{marker}.py", [1], "a" * 64, 2) if schema == C.SCHEMA
            else C.no_locator("pre-contract"),
            witness={"artifact": "r/w.json", "digest": "w1", "scope": {}} if schema == C.SCHEMA else "none",
            confirm_ref={"checker": "c", "scope": f"unit{i}", "tree": "head"} if schema == C.SCHEMA else None,
            schema=schema))
    return out


def ten_head() -> R.MappingHead:
    return R.MappingHead(units={f"m{i}.py::unit{i}": {1, 2} for i in range(10)},
                         sites={(f"m{i}.py::unit{i}", (1,)): {1} for i in range(10)})


def ten_raw() -> list[RUN.Raw]:
    return [RUN.Raw(mode="code", kind=KIND, path=f"m{i}.py", function=f"unit{i}", source=TEN)
            for i in range(10)]


def test_pre_contract_findings_enter_at_first_sighting(tmp_path):
    store = S.Store(tmp_path)
    run = RUN.Run(store, "r0")
    raw = ten_raw() + [RUN.Raw(mode="code", kind=KIND, function="unit9")]        # the last cannot be rebuilt
    records, refusals = run.first_sighting(raw)
    assert len(records) == 10 and all(r["schema"] == "1.0" for r in records)
    assert all(r["locator"] == C.no_locator("pre-contract") for r in records)
    assert len(refusals) == 1 and refusals[0].unit_key == "unknown" and refusals[0].field == "unit"
    assert len(store.entries()) == 10
    # the extent block prints the two figures, and they differ by exactly the refusals
    report = RUN.Run(store, "r1").produce_round(
        [], diff=DIFF, head=ten_head(), refusals=refusals, pre_contract=(len(records), len(raw)))
    assert "pre-contract: 10 / 11" in report.render()
    assert report.extent["pre_contract_reached"] - report.extent["pre_contract_written"] == len(refusals)


def test_a_migrated_finding_links_and_is_not_new(tmp_path):
    store = S.Store(tmp_path)
    RUN.Run(store, "r0").first_sighting(ten_raw())
    report = RUN.Run(store, "r1").produce_round(ten_records(), diff=DIFF, head=ten_head(), pre_contract=(10, 10))
    states = [r.state for r in report.rows["in-touched"] + report.rows["outside"]]
    assert states.count("changed-shape") == 10
    assert "new" not in states
    assert report.rows["gone"] == []
    entry = store.entries()[ten_records()[0]["fingerprint"]]
    assert entry.record["schema"] == "1.0"                       # the record is still the pre-contract one
    shapes = entry.shapes()
    assert C.finding_shape(entry.record) == shapes[0]["shape"]   # recomputed from the schema 1 record
    sighting = entry.sightings[-1]
    assert C.finding_shape(entry.record, text_digest=sighting.text_digest,
                           locator=sighting.locator) == shapes[-1]["shape"]     # and from the sighting
    assert shapes[0]["shape"] != shapes[-1]["shape"]             # `changed-shape (locator)`
    assert all("locator" in r.components for r in report.rows["in-touched"] + report.rows["outside"])


def test_a_first_sighting_write_is_its_own_pass(tmp_path):
    """§9 item 3's closing test: both passes in one process, under different round labels.

    The labels differ on purpose.  With both passes labelled ``r1`` the red comes from the *store's*
    one-sighting-per-round guard, so the test would stay red if the run's mechanism did nothing.  Here
    the store guard cannot fire — two labels are two legitimate sightings — and the refusal is the
    run's clause 8, which is the mechanism §9's third item asks for.
    """
    store = S.Store(tmp_path)
    run = RUN.Run(store, "r0")
    run.first_sighting(ten_raw(), round_label="r0")
    with pytest.raises(C.RunRefused):
        run.produce_round(ten_records(), diff=DIFF, head=ten_head(), round_label="r1")
    assert len(store.entries()) == 10
    assert all(len(e.sightings) == 1 for e in store.entries().values())
    # and the same two passes as two invocations are accepted, which is what §2.4 says is legitimate
    store2 = S.Store(tmp_path / "two-invocations")
    RUN.Run(store2, "r0").first_sighting(ten_raw(), round_label="r0")
    report = RUN.Run(store2, "r1").produce_round(ten_records(), diff=DIFF, head=ten_head(), round_label="r1")
    assert len(report.rows["in-touched"]) + len(report.rows["outside"]) == 10


# --- the one implementation of each function ------------------------------------------------------------------


def test_one_fingerprint_function():
    """§2.4: two functions, five callers, no copies — and no second implementation in the tree."""
    src = Path(C.__file__).parent.parent
    for name in ("def finding_fingerprint", "def finding_shape", "def unit_key", "def encode("):
        hits = [p for p in src.rglob("*.py") if name in p.read_text()]
        assert hits == [Path(C.__file__)], (name, [str(h) for h in hits])
    assert C.finding_fingerprint is C.finding_fingerprint


# --- the golden-comparison harness, which was waiting for this output -----------------------------------------

GOLDENS = Path(os.environ.get("DEIXON_FINDING_GOLDENS",
                              Path(__file__).resolve().parents[2] / "deixon-evals-finding-goldens"
                              / "tools" / "findings_golden.py"))

PROVENANCE = {"engine_sha": "engine-at-this-build", "dataset_sha": "the-round-pair", "model": "none",
              "temperature": 0.0, "contract_pin": "41dc09a9"}


def goldens():
    import importlib.util
    if not GOLDENS.exists():
        pytest.skip(f"the finding-goldens harness is not on this machine: {GOLDENS}")
    spec = importlib.util.spec_from_file_location("findings_golden", GOLDENS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module          # the harness's own loader does this, for the same reason
    spec.loader.exec_module(module)
    return module


# --- the harness's own comparison, over this build's export -----------------------------------------------
#
# These tests assert `FG.compare`'s return value and nothing else.  A test that asserted a local
# re-implementation of the classification would pass against a harness that still reports a correctly
# linked flip as `lost` + `disposition-violation` + `new` — three false classes on a link the contract
# made correctly — because it would never ask the harness.  The harness's documented reading set is the
# interface (`tools/findings_golden.py`: ``sightings``, each sighting's ``round``, ``rule`` and
# ``predecessor``), so the export writes the sighting dicts where the harness reads them, and a
# disagreement between the two sides is red here rather than invisible.


def test_the_golden_harness_reads_what_the_writer_writes(tmp_path):
    FG = goldens()
    store = S.Store(tmp_path)
    alpha, beta = code("m.py::alpha"), code("m.py::beta")
    RUN.Run(store, "r1").produce_round([alpha, beta], diff=DIFF, head=HEAD)
    golden = FG.snapshot(store.export_records("r1"), PROVENANCE, store.export_dispositions())
    assert {r["fingerprint"] for r in golden["records"]} == {alpha["fingerprint"], beta["fingerprint"]}
    assert [r["sightings"] for r in golden["records"]]                    # a record with no sighting is refused
    assert all(C.check_hex64(r["fingerprint"]) for r in golden["records"])

    # round 2: alpha is carried, beta is gone with no ruling, and a new finding arrives
    gamma = code("m.py::alpha", kind="blocking-under-lock")
    report = RUN.Run(store, "r2").produce_round([code("m.py::alpha"), gamma], diff=DIFF, head=HEAD)
    current = FG.snapshot(store.export_records("r2"), PROVENANCE, store.export_dispositions())
    found = FG.compare(golden, current)
    assert [(f.cls, f.evidence.get("fingerprint")) for f in found] == [
        ("lost", beta["fingerprint"]),
        ("disposition-violation", beta["fingerprint"]),
        ("new", gamma["fingerprint"]),
    ]
    assert report.equations_hold() and report.link_identity_failures() == []
    # and a ruling a person wrote in the losing round's own round closes it, quietly.  The harness
    # reads the disposition log from the **golden** side ("it carries the append-only disposition log
    # too"), so the golden is re-minted with the log that grew — its records and provenance unchanged.
    store.dispositions.append({"fingerprint": beta["fingerprint"], "disposition": "fixed", "who": "owner",
                              "round": "r2", "reason": "the reads are ordered now"})
    closed_golden = FG.snapshot(store.export_records("r1"), PROVENANCE, store.export_dispositions())
    assert [f.cls for f in FG.compare(closed_golden, current)] == ["new"]


def test_the_golden_harness_sees_a_direction_change_as_a_linked_pair(tmp_path):
    """A flip is one finding in two directions, and the harness says so — through its own ``compare``.

    §2.4 puts ``direction`` in the fingerprint, so a stronger and a weaker finding on one unit are
    **two identities**; §2.5's rule 2 is what makes them one finding, and §2.7's E3b counts the two
    ends of that link.  A harness whose model is "a fingerprint that is absent is gone" reports the
    old one ``lost`` with a ``disposition-violation`` and the new one ``new`` — three false classes on
    a correctly linked round — so this asserts the classes the harness returns, on the export the
    writer writes: the link rides on ``sightings``, where the harness's documented reading set says a
    sighting lives, and the verdict is ``weakened`` and nothing else.
    """
    FG = goldens()
    store = S.Store(tmp_path)
    stronger = req("spec-unfaithful", "stronger")
    weaker = req("spec-unfaithful", "weaker")
    head = R.MappingHead(units={"REQ-1": {1}})
    RUN.Run(store, "r1").produce_round([stronger], diff=R.Diff.of(["REQ-1"]), head=head)
    golden = FG.snapshot(store.export_records("r1"), PROVENANCE)
    report = RUN.Run(store, "r2").produce_round([weaker], diff=R.Diff.of(["REQ-1"]), head=head)
    current = FG.snapshot(store.export_records("r2"), PROVENANCE)
    assert stronger["fingerprint"] != weaker["fingerprint"]
    # the contract linked the flip: the row carries rule 2 and its predecessor, and the store holds
    # the predecessor's sighting plus the successor's, one round each — one finding, two identities
    (row,) = report.rows["in-touched"]
    assert (row.fingerprint, row.state, row.rule, row.predecessor) == \
        (weaker["fingerprint"], "relinked", "direction-changed", stronger["fingerprint"])
    entries = S.Store(tmp_path).entries()
    assert set(entries) == {stronger["fingerprint"], weaker["fingerprint"]}
    assert [s.round for s in entries[stronger["fingerprint"]].sightings] == ["r1"]
    (sighting,) = entries[weaker["fingerprint"]].sightings
    assert (sighting.round, sighting.rule, sighting.predecessor) == ("r2", "direction-changed", stronger["fingerprint"])
    # the harness's own comparison, over the export the writer wrote: one class, and no false three.
    # This is the assertion the row exists for — a local re-implementation would pass whatever the
    # harness says, and a wire the harness does not read gives `lost`, `disposition-violation`, `new`.
    found = FG.compare(golden, current)
    assert [f.cls for f in found] == ["weakened"]
    assert found[0].evidence["fingerprint"] == weaker["fingerprint"]
    assert found[0].evidence["predecessor"] == stronger["fingerprint"]
    # and the reason it can: the export carries the link where the harness's reading set says it lives
    (exported,) = [r for r in store.export_records("r2") if r["fingerprint"] == weaker["fingerprint"]]
    assert exported["sightings"][-1]["predecessor"] == stronger["fingerprint"]
    assert exported["sightings"][-1]["rule"] == "direction-changed"
    assert exported["sighting_rounds"] == ["r2"]
    # the class is unreachable from a correctly minted record: the old shape of it was the same
    # fingerprint with the direction moved and not recomputed, which §2.2 clause 5 refuses
    assert any("does not recompute" in r.line() for r in C.validate(dict(stronger, direction="weaker")))


def test_the_golden_harness_sees_a_rule_three_move_as_a_relink(tmp_path):
    """Rule 3's move is a new fingerprint by construction: not ``lost``, not ``new``, and not ``weakened``."""
    FG = goldens()
    store = S.Store(tmp_path)
    alpha, beta = code("m.py::alpha", td="same"), code("m.py::beta", td="same")
    RUN.Run(store, "r1").produce_round([alpha], diff=DIFF, head=HEAD)
    golden = FG.snapshot(store.export_records("r1"), PROVENANCE)
    report = RUN.Run(store, "r2").produce_round([beta], diff=DIFF, head=HEAD)
    current = FG.snapshot(store.export_records("r2"), PROVENANCE)
    (row,) = report.rows["in-touched"]
    assert (row.state, row.rule, row.predecessor) == ("relinked", "moved", alpha["fingerprint"])
    assert report.rows["gone"] == []
    assert [(f.cls, f.evidence.get("fingerprint")) for f in FG.compare(golden, current)] == []


def test_the_golden_harness_sees_a_collision_and_two_worlds(tmp_path):
    FG = goldens()
    store = S.Store(tmp_path)
    RUN.Run(store, "r1").produce_round([code()], diff=DIFF, head=HEAD)
    records = store.export_records("r1")
    assert [f.cls for f in FG.compare(FG.snapshot(records, PROVENANCE), FG.snapshot(records, PROVENANCE))] == []
    collided = list(records) + list(records)
    assert [f.cls for f in FG.compare(FG.snapshot(collided, PROVENANCE), FG.snapshot(collided, PROVENANCE))] == \
        ["identity-collision"]
    other = dict(PROVENANCE, engine_sha="another-engine")
    assert [f.cls for f in FG.compare(FG.snapshot(records, PROVENANCE),
                                      FG.snapshot(records, other))] == ["incomparable"]
