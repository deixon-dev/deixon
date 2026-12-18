"""Every TLA+ meta-pattern of the property catalogue has a tested starting point.

For each catalogue entry with ``formalism: tla`` there is a directory
``src/deixon_engine/catalogue/examples/<id>/`` holding:

  Good.tla + Good.cfg  the template instantiated in a small model; the gate (lints, real TLC,
                       falsification) gives a clean verdict, and every instantiated property is
                       shown able to fail (a mutant of the model's mechanism violates it).
  Bad.tla + Bad.cfg    the same model with one commented flaw; TLC reports a violation of the
                       property named below (for deadlock: TLC's own deadlock check).

The test fails when an entry has no example, when an example drifts from its template, or when
either verdict changes.
"""

import re
from pathlib import Path

import pytest

from deixon_engine import catalogue
from deixon_engine.gates import check_tla

EXAMPLES = Path(catalogue.__file__).resolve().parent / "examples"
NONE = dict(profile="none", neighbours={}, timeout=120)

TLA_ENTRIES = [m for m in catalogue.load() if m.formalism == "tla"]

# id -> (the properties Good instantiates from the template, the property Bad violates;
#        None means TLC's deadlock check)
EXPECTED = {
    "mutual-exclusion": (("MutualExclusion",), "MutualExclusion"),
    "data-consistency": (("NoLostUpdate", "AtMostOnce"), "NoLostUpdate"),
    "ordering-causality": (("CausalOrder",), "CausalOrder"),
    "termination": (("Termination",), "Termination"),
    "progress": (("Progress",), "Progress"),
    "responsiveness": (("Responsive", "Bounded"), "Bounded"),
    "consensus": (("Agreement", "Validity"), "Agreement"),
    "replication": (("Converges", "ReadYourWrites"), "Converges"),
    "atomicity": (("NoTornState",), "NoTornState"),
    "interleaving": (("StockNonNegative",), "StockNonNegative"),
    "async-ordering": (("CallbackOnce", "CallbackInOrder"), "CallbackInOrder"),
    "deadlock": (("NoWaitCycle",), None),
    "livelock": (("NoLivelock",), "NoLivelock"),
    "sequential-invariant": (("TypeOK", "ShippedOnlyIfPaid"), "ShippedOnlyIfPaid"),
    "reentrant-resource-lifecycle": (("PoolCardinality", "NoDuplicateDelivery", "NoLostItem"), "NoLostItem"),
}

IDS = [m.id for m in TLA_ENTRIES]


def _definition(text: str, name: str) -> str:
    """The text of a top-level definition, up to the next one."""
    m = re.search(rf"^{name}\s*==(.*?)(?=^\w[\w(), ]*==|^====)", text, re.M | re.S)
    assert m, f"no definition {name}"
    return m.group(1)


def test_every_tla_entry_has_an_example_and_nothing_else_does():
    assert len(TLA_ENTRIES) >= 1
    missing = [m.id for m in TLA_ENTRIES if not all((EXAMPLES / m.id / f).is_file()
                                                    for f in ("Good.tla", "Good.cfg", "Bad.tla", "Bad.cfg"))]
    assert not missing, f"catalogue entries with no TLA+ example: {missing}"
    assert set(EXPECTED) == set(IDS), "EXPECTED must name exactly the catalogue's TLA+ entries"


@pytest.mark.parametrize("mid", IDS)
def test_good_instantiates_the_catalogue_template(mid):
    """Each template line appears verbatim in Good.tla (as a 'Template:' comment), and each
    property the template names concretely is a declared obligation of Good.cfg."""
    entry = catalogue.by_id(mid)
    good = (EXAMPLES / mid / "Good.tla").read_text()
    cfg = (EXAMPLES / mid / "Good.cfg").read_text()
    assert "\\* Template:" in good
    for line in (l.strip() for l in entry.template.splitlines()):
        if line:
            assert line in good, f"{mid}: Good.tla does not quote the template line {line!r}"
    for name in re.findall(r"^\s*([A-Za-z]\w*)\s*==", entry.template, re.M):
        assert re.search(rf"^(INVARIANT|PROPERTY)\s+{name}\s*$", cfg, re.M), f"{mid}: {name} not declared"
    for name in EXPECTED[mid][0]:
        assert re.search(rf"^(INVARIANT|PROPERTY)\s+{name}\s*$", cfg, re.M), f"{mid}: {name} not declared"


@pytest.mark.parametrize("mid", IDS)
def test_good_is_clean_and_every_instantiated_property_can_fail(mid):
    d = EXAMPLES / mid
    v, _ = check_tla(d / "Good.tla", d / "Good.cfg", **NONE)
    assert v.outcome == "clean", (v.outcome, v.violated, v.detail)
    assert v.distinct_states and v.distinct_states > 1
    for name in EXPECTED[mid][0]:
        assert name in v.falsified, f"{mid}: {name} NOT shown able to fail (unrefuted {v.unrefuted})"
        assert name not in v.unrefuted


@pytest.mark.parametrize("mid", IDS)
def test_bad_violates_the_property(mid):
    d = EXAMPLES / mid
    bad = (d / "Bad.tla").read_text()
    assert "FLAW" in bad, f"{mid}: Bad.tla must say what its flaw is"
    v, run = check_tla(d / "Bad.tla", d / "Bad.cfg", **NONE, falsify=False)
    expected = EXPECTED[mid][1]
    if expected is None:
        assert (v.outcome, run.outcome) == ("deadlock", "deadlock"), (v.outcome, v.violated, v.detail)
    else:
        assert (v.outcome, v.violated) == ("violated", expected), (v.outcome, v.violated, v.detail)
        # a liveness counterexample here is a real bug, not a bound artefact
        assert v.artefacts == ()


def test_deadlock_bad_is_also_a_wait_cycle():
    d = EXAMPLES / "deadlock"
    v, _ = check_tla(d / "Bad.tla", d / "BadWaitCycle.cfg", **NONE, falsify=False)
    assert (v.outcome, v.violated) == ("violated", "NoWaitCycle")


def test_liveness_examples_honour_the_fairness_assumption():
    """Every liveness entry's Good spec is fair; at least one Bad's flaw is the missing fairness."""
    missing_fairness = []
    for m in TLA_ENTRIES:
        if m.kind != "liveness":
            continue
        good = _definition((EXAMPLES / m.id / "Good.tla").read_text(), "Spec")
        bad = _definition((EXAMPLES / m.id / "Bad.tla").read_text(), "Spec")
        assert re.search(r"\b[WS]F_", good), f"{m.id}: Good's Spec has no fairness condition"
        if not re.search(r"\b[WS]F_", bad):
            missing_fairness.append(m.id)
    assert missing_fairness, "no liveness example shows a missing fairness condition"
    for mid in missing_fairness:
        bad = (EXAMPLES / mid / "Bad.tla").read_text()
        assert re.search(r"FLAW: the fairness assumption is missing", bad)
