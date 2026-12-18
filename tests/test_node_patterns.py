"""Node dispatcher pattern detectors (``facts/node_patterns.py``)."""

from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.facts import node_patterns as node_mod
from deixon_engine.facts.node_patterns import _callee_key, node_patterns
from deixon_engine.index.node_extract import extract_tree

FIX = Path(__file__).parent / "fixtures" / "node" / "patterns"
SRC = Path(node_mod.__file__)

#: One positive and one negative fixture per detector kind.
FIXTURE_PAIRS = {
    "listener-removed-unevenly": ("lane.severLane", "lane.unlinkDuct"),
    "sibling-teardown-sharing": ("gate.onOpen", "gate.onShut"),
    "destroy-then-redrive": ("revive.revive", "revive.reviveClean"),
    "reentrant-protocol-mutates-shared-resource": ("reentrant.BadPool.start", "reentrant.GoodPool.start"),
}

FIXTURE_ROW = "fixture-pair-reduced-to-one"
FIXTURE_PAIR_FILE = "revive.js"
FIXTURE_PAIR_OLD = (
    "function reviveClean (client) {\n"
    "  client.ctx.destroy(new Error('stale'), () => {})\n"
    "  if (client.link) {\n"
    "    connect(client)\n"
    "  }\n"
    "}\n")


@pytest.fixture(scope="module")
def raw():
    return extract_tree(FIX)


@pytest.fixture(scope="module")
def patterns(raw):
    return {(p.kind, p.function): p for p in node_patterns(raw)}


def test_uneven_removal_fires_and_balanced_is_quiet(patterns):
    assert ("listener-removed-unevenly", "lane.severLane") in patterns
    p = patterns["listener-removed-unevenly", "lane.severLane"]
    assert p.property == "exactly-once" and "upgradeLane" in p.evidence
    assert ("listener-removed-unevenly", "lane.unlinkDuct") not in patterns


def test_every_handler_removed_and_single_handler_groups_are_quiet(patterns):
    # Every handler of a >=2 group removed: nothing is left to fire.
    assert ("listener-removed-unevenly", "lane.closeHatch") not in patterns
    # One handler, itself removed: balanced, not uneven.
    assert ("listener-removed-unevenly", "lane.shutPipe") not in patterns
    # One registered handler but a removal naming a different one: the group-size guard
    # keeps the stray removal from reading as a leftover handler.
    assert ("listener-removed-unevenly", "lane.releaseLatch") not in patterns


def test_remove_all_and_unattributed_removals_silence(patterns):
    assert not [k for k, f in patterns if k == "listener-removed-unevenly" and "Flume" in f]
    assert not [k for k, f in patterns if k == "listener-removed-unevenly" and "Chute" in f]


def test_shared_teardown_fires_and_fan_out_is_quiet(patterns):
    assert ("sibling-teardown-sharing", "gate.onOpen") in patterns
    p = patterns["sibling-teardown-sharing", "gate.onOpen"]
    assert p.property == "lost update" and "releaseGate" in p.evidence
    assert "gate.onShut" in p.functions
    assert not [k for k, f in patterns if k == "sibling-teardown-sharing" and "Dock" in f]
    # One of a pair reaches the teardown: sharing needs two callers.
    assert not [k for k, f in patterns if k == "sibling-teardown-sharing" and "Vault" in f]


def test_callee_key_prefers_resolved_target():
    assert _callee_key({"targets": ["m.F"], "recv": "x", "method": "close"}) == ("target", "m.F")
    assert _callee_key({"targets": [], "recv": "s1", "method": "close"}) == ("text", "s1", "close")
    assert _callee_key({"targets": [], "recv": "s2", "method": "close"}) == ("text", "s2", "close")
    assert _callee_key({"targets": [], "recv": "?", "method": "<arg:on>"}) is None


def test_destroy_then_redrive_fires_and_guarded_is_quiet(patterns):
    assert ("destroy-then-redrive", "revive.revive") in patterns
    p = patterns["destroy-then-redrive", "revive.revive"]
    assert p.property == "lost update" and "connect" in p.evidence
    assert ("destroy-then-redrive", "revive.reviveClean") not in patterns
    assert ("destroy-then-redrive", "revive.halt") not in patterns


def test_unresolvable_callback_reads_as_absent(patterns):
    assert ("destroy-then-redrive", "revive.quench") in patterns


def test_vocabulary_matches_whole_words_not_prefixes(patterns):
    # ``ConnectionError`` carries "connection", not "connect": no redrive.
    assert ("destroy-then-redrive", "revive.reviveError") not in patterns


def test_a_constructor_is_not_a_redrive(patterns):
    # ``new Dispatch()`` is a constructor, not a redrive call.
    assert ("destroy-then-redrive", "revive.reviveNew") not in patterns
    # The real redrive after it is still the one reported.
    p = patterns["destroy-then-redrive", "revive.reviveAfterNew"]
    assert "`connect`" in p.evidence


def test_the_fixture_fires_exactly_these_patterns(patterns):
    assert set(patterns) == {
        ("listener-removed-unevenly", "lane.severLane"),
        ("sibling-teardown-sharing", "gate.onOpen"),
        ("destroy-then-redrive", "revive.revive"),
        ("destroy-then-redrive", "revive.quench"),
        ("destroy-then-redrive", "revive.reviveAfterNew"),
        ("reentrant-protocol-mutates-shared-resource", "reentrant.BadPool.start"),
        ("reentrant-protocol-mutates-shared-resource", "reentrant.BadCursor.symbol:iterator"),
    }


def test_non_literal_event_names_are_a_disclosed_ceiling(raw, patterns):
    # The variable name forms no row; the template literal forms one row whose event is
    # unknown. When the extractor learns to name these, this test flips (and the module
    # docstring's ceiling sentence with it).
    rows = [d for d in raw["deferred"] if d.get("scheduler") == "lane.openValve"]
    assert [r.get("event") for r in rows] == [None]
    assert not [k for k in patterns if "Valve" in k[1]]


def test_method_calls_on_parameter_receivers_are_a_disclosed_ceiling(raw, patterns):
    # ``client.resume()`` and ``slot.close()`` resolve unresolved: counted, never rowed
    # (module docstring). Pinned so the ceiling is visible when it lifts.
    calls = {f["q"]: [c.get("method") for c in f.get("calls", [])]
             for f in raw["functions"]}
    assert "resume" not in calls.get("revive.cycle", [])
    assert ("destroy-then-redrive", "revive.cycle") not in patterns
    assert "close" not in calls.get("lane.looseA", [])
    assert not [k for k in patterns if k[0] == "sibling-teardown-sharing"
                and k[1] in ("lane.looseA", "lane.looseB")]


def test_node_arm_wires_all_three_kinds(raw):
    from deixon_engine.facts.raw import inputs_from_raw
    pats = inputs_from_raw(raw, FIX).patterns
    assert {p.kind for p in pats} == {
        "listener-removed-unevenly", "sibling-teardown-sharing", "destroy-then-redrive",
        "reentrant-protocol-mutates-shared-resource"}


def test_reentrant_protocol_mutates_shared_resource(patterns):
    assert ("reentrant-protocol-mutates-shared-resource", "reentrant.BadPool.start") in patterns
    p = patterns["reentrant-protocol-mutates-shared-resource", "reentrant.BadPool.start"]
    assert p.property == "exactly-once" and "reentrant protocol method" in p.evidence
    assert ("reentrant-protocol-mutates-shared-resource", "reentrant.GoodPool.start") not in patterns
    # ``[Symbol.iterator]`` is the directive's Node shape: the unguarded one fires, the guarded one is quiet.
    assert ("reentrant-protocol-mutates-shared-resource", "reentrant.BadCursor.symbol:iterator") in patterns
    q = patterns["reentrant-protocol-mutates-shared-resource", "reentrant.BadCursor.symbol:iterator"]
    assert q.property == "exactly-once" and "reentrant protocol method" in q.evidence
    assert ("reentrant-protocol-mutates-shared-resource", "reentrant.GoodCursor.symbol:iterator") not in patterns


# ------------------------------------------------------------------------- rule 12: the mutation row and replay

#: The Node detector rows named for this file: deleting one rule in a copy of the detector module must
#: redden that detector's positive test on the same extracted fixture. One row per detector
#: (listener-removed-unevenly, sibling-teardown-sharing, destroy-then-redrive).
MUTANTS = {
    "listener-removed-unevenly-rule-deleted": (
        "        if len(handlers) < 2 or key in cleared or key in unattributed:\n"
        "            continue\n",
        "        if True:  # mutation: the listener-removed-unevenly rule is deleted\n"
        "            continue\n",
        "test_uneven_removal_fires_and_balanced_is_quiet",
    ),
    "sibling-teardown-sharing-rule-deleted": (
        "            if len(sharers) < 2:\n"
        "                continue\n",
        "            if True:  # mutation: the sibling-teardown-sharing rule is deleted\n"
        "                continue\n",
        "test_shared_teardown_fires_and_fan_out_is_quiet",
    ),
    "destroy-then-redrive-rule-deleted": (
        "        if redrive is None:\n"
        "            continue\n",
        "        if True:  # mutation: the destroy-then-redrive rule is deleted\n"
        "            continue\n",
        "test_destroy_then_redrive_fires_and_guarded_is_quiet",
    ),
    "reentrant-rule-deleted": (
        "        if reads:\n            continue                                    # guarded: reads an active flag before the write\n",
        "        if False:\n            continue\n",
        "test_reentrant_protocol_mutates_shared_resource",
    ),
}


def _load_mutant(source: str):
    name = "deixon_engine.facts._node_patterns_mutant_replay"
    mutant = types.ModuleType(name)
    mutant.__package__ = "deixon_engine.facts"
    sys.modules[name] = mutant
    try:
        exec(compile(source, str(SRC) + " (mutant)", "exec"), mutant.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mutant


def test_mutants_have_unique_anchors_and_named_tests():
    expected = {
        "listener-removed-unevenly-rule-deleted",
        "sibling-teardown-sharing-rule-deleted",
        "destroy-then-redrive-rule-deleted",
        "reentrant-rule-deleted",
    }
    assert set(MUTANTS) == expected
    assert len(MUTANTS) == len(node_mod.KINDS) == 4
    for name, (old, new, test_name) in MUTANTS.items():
        text = SRC.read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {SRC}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def test_mutants_replay(raw):
    """Each row's named test passes on the shipped detector and fails on the patched copy."""
    for name, (old, new, test_name) in MUTANTS.items():
        source = SRC.read_text()
        healthy = {(p.kind, p.function): p for p in node_patterns(raw)}
        globals()[test_name](healthy)
        mutant = _load_mutant(source.replace(old, new, 1))
        with pytest.raises(AssertionError):
            globals()[test_name]({(p.kind, p.function): p for p in mutant.node_patterns(raw)})

def check_fixture_pairs(patterns, raw) -> None:
    """Every detector's positive fires and its negative fixture is present and quiet."""
    names = {f["q"] for f in raw["functions"]}
    for kind, (positive, negative) in sorted(FIXTURE_PAIRS.items()):
        assert (kind, positive) in patterns, f"{kind}: positive fixture {positive} did not fire"
        assert negative in names, f"{kind}: negative fixture {negative} is absent from the tree"
        assert (kind, negative) not in patterns, f"{kind}: negative fixture {negative} fired"


def test_every_detector_has_a_positive_and_a_negative_fixture(patterns, raw):
    check_fixture_pairs(patterns, raw)


# ---------------------------------------------------------------- rule 12: mutation rows and replay

#: The fixture-pair row is a separate table from the detector rows in ``MUTANTS`` above:
#: reducing a negative control to nothing leaves its detector positive firing and reddens
#: ``test_every_detector_has_a_positive_and_a_negative_fixture``.
FIXTURE_MUTANTS = {
    "fixture-pair-reduced-to-one": (FIXTURE_PAIR_OLD, ""),
}


def test_mutant_table_has_the_fixture_pair_row():
    assert set(FIXTURE_MUTANTS) == {"fixture-pair-reduced-to-one"}
    old, new = FIXTURE_MUTANTS["fixture-pair-reduced-to-one"]
    assert old != new
    assert (FIX / FIXTURE_PAIR_FILE).read_text().count(old) == 1, "fixture-pair site not found exactly once"
    assert callable(test_every_detector_has_a_positive_and_a_negative_fixture)


@pytest.mark.parametrize("label", sorted(FIXTURE_MUTANTS))
def test_mutant_is_caught(label, raw, patterns, tmp_path):
    check_fixture_pairs(patterns, raw)
    old, new = FIXTURE_MUTANTS[label]
    assert (FIX / FIXTURE_PAIR_FILE).read_text().count(old) == 1, "fixture-pair site not found exactly once"
    reduced = tmp_path / "reduced"
    shutil.copytree(FIX, reduced)
    target = reduced / FIXTURE_PAIR_FILE
    text = target.read_text()
    assert text.count(old) == 1, "fixture-pair site not found exactly once in the copy"
    target.write_text(text.replace(old, new))
    mutant_raw = extract_tree(reduced)
    mutant_patterns = {(p.kind, p.function): p for p in node_patterns(mutant_raw)}
    assert set(mutant_patterns) == set(patterns), "the positive still fires after the pair is reduced"
    with pytest.raises(AssertionError):
        check_fixture_pairs(mutant_patterns, mutant_raw)
