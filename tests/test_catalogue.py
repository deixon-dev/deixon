"""The property catalogue: one vocabulary of meta-patterns for specs from code and from requirements."""
import copy

import pytest
import yaml

from deixon_engine.catalogue import (PATH, RACE_PROPERTIES, CatalogueError, by_id, for_alias, for_signal, load,
                                        parse)
from deixon_engine.index.patterns import KINDS as PATTERN_KINDS

# the meta-patterns' fixed numbers (18 and 20 are unused)
REGISTRY_NUMBERS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 19, 21}


def test_the_catalogue_covers_the_corpus_meta_patterns():
    c = load()
    assert {m.number for m in c} == REGISTRY_NUMBERS and len({m.id for m in c}) == len(c)
    assert {m.formalism for m in c if m.domain == "structural" and m.id != "sequential-invariant"} == {"alloy"}
    assert all(m.questions and m.template.strip() for m in c)


def test_every_detector_and_race_property_points_to_a_meta_pattern():
    for k in PATTERN_KINDS:
        assert for_signal(f"pattern:{k}"), k
    for p in RACE_PROPERTIES:
        assert for_signal(f"race:{p}"), p
    assert for_signal("pattern:wait-without-predicate-loop") == ["progress"]
    assert for_signal("pattern:lock-order-cycle") == ["deadlock"]


def test_3_audited_remedy_wordings():
    """The remedy audit's rewords, pinned verbatim (a revert must fail)."""
    remedies = {m.id: m.remedies for m in load()}
    assert "Make the update idempotent so applying it twice is safe." in remedies["data-consistency"]
    assert "Order the steps explicitly: sequence numbers or a single ordered queue." in \
        remedies["ordering-causality"]
    assert "Ensure every registered callback is eventually invoked or explicitly cancelled." in remedies["progress"]
    assert "Move callbacks out from under the lock: snapshot under the lock, call after releasing it." in \
        remedies["deadlock"]
    assert "Restore the invariant before every return: every exit path leaves it holding." in \
        remedies["sequential-invariant"]
    assert "Initialize the attribute on every path: no conditional store without a default." in \
        remedies["sequential-invariant"]
    assert "Keep dependents consistent with the referent: update or invalidate them together, under one lock." in \
        remedies["consistency-coherence"]


def test_the_earlier_six_class_names_resolve():
    for name, mid in (("lost update", "data-consistency"), ("mutual exclusion", "mutual-exclusion"),
                      ("exactly-once", "data-consistency"), ("eventual progress", "progress"),
                      ("orphaned reference", "consistency-coherence"), ("cycles", "relational-properties")):
        assert mid in for_alias(name), name


def _data():
    return yaml.safe_load(PATH.read_text())


@pytest.mark.parametrize("change, message", [
    (lambda e: e["code_signals"].append("pattern:no-such-detector"), "unknown code signal"),
    (lambda e: e.update(domain="spatial"), "domain must be"),
    (lambda e: e.pop("questions"), "fields must be exactly"),
    (lambda e: e.update(questions=[]), "at least one question"),
    (lambda e: e["overlaps"].append("no-such-pattern"), "overlaps unknown"),
    (lambda e: e.update(template="  "), "template must be non-empty"),
])
def test_a_malformed_entry_is_refused(change, message):
    d = copy.deepcopy(_data())
    change(d["meta_patterns"][0])
    with pytest.raises(CatalogueError, match=message):
        parse(d)


def test_duplicates_and_unknown_ids_are_refused():
    d = copy.deepcopy(_data())
    d["meta_patterns"].append(copy.deepcopy(d["meta_patterns"][0]))
    with pytest.raises(CatalogueError, match="duplicate"):
        parse(d)
    with pytest.raises(CatalogueError, match="no meta-pattern"):
        by_id("no-such")
    with pytest.raises(CatalogueError, match="meta_patterns list"):
        parse({"other": []})


def test_every_meta_pattern_has_a_checked_example_directory():
    from deixon_engine.catalogue import example_dir
    for m in load():
        d = example_dir(m.id)
        names = {p.name for p in d.iterdir()}
        assert ({"Good.tla", "Good.cfg", "Bad.tla", "Bad.cfg"} <= names if m.formalism == "tla"
                else {"good.als", "bad.als"} <= names), m.id
    with pytest.raises(CatalogueError, match="no meta-pattern"):
        example_dir("no-such")
