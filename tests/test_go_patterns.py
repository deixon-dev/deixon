"""Go lifecycle pattern detectors (``facts/go_patterns.py``)."""

from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.facts import go_patterns as go_mod
from deixon_engine.facts.go_patterns import channel_identity, go_patterns
from deixon_engine.index.go import extract

FIX = Path(__file__).parent / "fixtures" / "go" / "patterns"
SRC = Path(go_mod.__file__)

#: One positive and one negative fixture per detector kind.
FIXTURE_PAIRS = {
    "double-close": ("DoubleClose", "CloseOnce"),
    "send-on-closed": ("SendAfterClose", "DeferredCloseFallback"),
    "waitgroup-add-after-go": ("LateAdd", "EarlyAdd"),
    "once-reentrant": ("NestedDo", "Init"),
    "reentrant-protocol-mutates-shared-resource": ("BadPool.Reset", "GoodPool.Reset"),
}

FIXTURE_ROW = "fixture-pair-reduced-to-one"
FIXTURE_PAIR_FILE = "ch.go"
FIXTURE_PAIR_OLD = (
    "func EarlyAdd() {\n"
    "\twg.Add(1)\n"
    "\tgo worker()\n"
    "}\n")

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def raw():
    return extract(FIX)


@pytest.fixture(scope="module")
def patterns(raw):
    return {(p.kind, p.function): p for p in go_patterns(raw, FIX)}


def test_double_close_fires_and_close_once_is_quiet(patterns):
    assert ("double-close", "DoubleClose") in patterns
    assert ("double-close", "CloseOnce") not in patterns
    p = patterns["double-close", "DoubleClose"]
    assert p.line == 9 and p.property == "panic freedom" and "second close panics" in p.evidence


def test_send_after_close_fires(patterns):
    assert ("send-on-closed", "SendAfterClose") in patterns
    assert ("send-on-closed", "CloseOnce") not in patterns
    assert "exclusive branches" in patterns["send-on-closed", "SendAfterClose"].evidence


def test_a_deferred_close_is_not_a_close_before_the_send(patterns, raw):
    """``defer close(fallbackCh)`` runs at the function's return, after the send written in the body, so nothing
    is sent on a closed channel. The deferred close is still a close for the count: ``close(ch)`` beside
    ``defer close(ch)`` panics."""
    assert ("send-on-closed", "DeferredCloseFallback") not in patterns
    assert ("double-close", "DeferredAndImmediateClose") in patterns
    deferred = [o for o in raw["channels"]["ops"] if o["function"] == "DeferredCloseFallback"]
    assert [o.get("defer", False) for o in deferred if o["kind"] == "close"] == [True]


def test_a_literal_in_a_deferred_call_runs_at_its_own_lines(patterns, raw):
    """The defer marks the *call*, not the statements of a literal passed to it: a close inside such a literal
    runs at its own line, before the send below it, and is still reported (the review of the defer fix found the
    flag reaching a closure body)."""
    lit = [k for k in patterns if k[1].startswith("DeferredArgClosure$func@")]
    assert [k for k in lit if k[0] == "send-on-closed"], sorted(patterns)
    body = [o for o in raw["channels"]["ops"] if o["function"].startswith("DeferredArgClosure$func@")]
    assert [o.get("defer", False) for o in body] == [False, False]


def test_reverting_the_defer_fix_reddens_its_named_test(raw):
    """The defer fact is what holds the negative: with it dropped from the detector, the false hit returns."""
    old = 'if o["kind"] == "close" and not o.get("defer")'
    source = SRC.read_text()
    assert source.count(old) == 1
    name = "deixon_engine.facts._go_patterns_mutant"
    mutant = types.ModuleType(name)
    mutant.__package__ = "deixon_engine.facts"
    sys.modules[name] = mutant
    try:
        exec(compile(source.replace(old, 'if o["kind"] == "close"'), str(SRC) + " (mutant)", "exec"),
             mutant.__dict__)
    finally:
        sys.modules.pop(name, None)
    got = {(p.kind, p.function) for p in mutant.go_patterns(raw, FIX)}
    assert ("send-on-closed", "DeferredCloseFallback") in got
    with pytest.raises(AssertionError):
        test_a_deferred_close_is_not_a_close_before_the_send(
            {(p.kind, p.function): p for p in mutant.go_patterns(raw, FIX)}, raw)


def test_add_after_go_fires_and_early_add_is_quiet(patterns):
    assert ("waitgroup-add-after-go", "LateAdd") in patterns
    assert ("waitgroup-add-after-go", "EarlyAdd") not in patterns
    assert ("waitgroup-add-after-go", "Balanced") not in patterns


def test_nested_do_fires_and_single_do_is_quiet(patterns):
    assert ("once-reentrant", "NestedDo") in patterns
    assert ("once-reentrant", "Init") not in patterns
    assert patterns["once-reentrant", "NestedDo"].property == "deadlock freedom"


def test_identity_resolves_same_function_allocs(raw):
    ident = channel_identity(raw)
    close9 = ident[("DoubleClose", 9, "close")]
    assert close9 == ident[("DoubleClose", 8, "close")] and close9.startswith("alloc:DoubleClose:ch:")
    assert ident[("SendAfterClose", 21, "close")] == ident[("SendAfterClose", 23, "send")]
    assert ident[("SelectLoop", 30, "recv")] == "param:SelectLoop:done"
    assert ident[("SelectLoop", 32, "recv")] == "param:SelectLoop:work"


def test_reentrant_protocol_mutates_shared_resource(patterns):
    assert ("reentrant-protocol-mutates-shared-resource", "BadPool.Reset") in patterns
    p = patterns["reentrant-protocol-mutates-shared-resource", "BadPool.Reset"]
    assert p.state == "BadPool.cursor" and p.property == "exactly-once"
    assert "reentrant protocol method" in p.evidence
    assert ("reentrant-protocol-mutates-shared-resource", "GoodPool.Reset") not in patterns


def test_identity_never_guesses(raw):
    ident = channel_identity(raw)
    assert all(v is None or v.split(":")[0] in ("alloc", "param", "field") for v in ident.values())


# ------------------------------------------------------------------------- rule 12: the mutation row and replay

#: The Go detector rows named for this file: deleting one rule in a copy of the detector module
#: must redden that detector's positive test on the same extracted fixture. One row per detector
#: (double-close, send-on-closed, waitgroup-add-after-go, once-reentrant).
MUTANTS = {
    "double-close-rule-deleted": (
        "    for func_key, ops in sorted(by_key.items()):\n"
        "        if len(ops) < 2:\n"
        "            continue\n",
        "    for func_key, ops in sorted(by_key.items()):\n"
        "        if True:  # mutation: the double-close rule is deleted\n"
        "            continue\n",
        "test_double_close_fires_and_close_once_is_quiet",
    ),
    "send-on-closed-rule-deleted": (
        "        if not closes or not any(s > closes[0] for s in sends):\n"
        "            continue\n",
        "        if True:  # mutation: the send-on-closed rule is deleted\n"
        "            continue\n",
        "test_send_after_close_fires",
    ),
    "waitgroup-add-after-go-rule-deleted": (
        "            late = [a for a in adds if a > g and not any(g < w < a for w in waits)]\n",
        "            late = []  # mutation: the waitgroup-add-after-go rule is deleted\n",
        "test_add_after_go_fires_and_early_add_is_quiet",
    ),
    "once-reentrant-rule-deleted": (
        "                if lq.startswith(q + \"$func@\") and lf.get(\"start\") == c.get(\"line\") and any(\n",
        "                if False and lq.startswith(q + \"$func@\") and lf.get(\"start\") == c.get(\"line\") and any(\n",
        "test_nested_do_fires_and_single_do_is_quiet",
    ),
    "reentrant-rule-deleted": (
        "        if reads:\n            continue                                    # guarded: reads an active flag before the write\n",
        "        if False:\n            continue\n",
        "test_reentrant_protocol_mutates_shared_resource",
    ),
}


def _load_mutant(source: str):
    name = "deixon_engine.facts._go_patterns_mutant_replay"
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
        "double-close-rule-deleted",
        "send-on-closed-rule-deleted",
        "waitgroup-add-after-go-rule-deleted",
        "once-reentrant-rule-deleted",
        "reentrant-rule-deleted",
    }
    assert set(MUTANTS) == expected
    assert len(MUTANTS) == len(go_mod.KINDS) == 5
    for name, (old, new, test_name) in MUTANTS.items():
        text = SRC.read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {SRC}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def test_mutants_replay(raw):
    """Each row's named test passes on the shipped detector and fails on the patched copy."""
    for name, (old, new, test_name) in MUTANTS.items():
        source = SRC.read_text()
        healthy = {(p.kind, p.function): p for p in go_patterns(raw, FIX)}
        globals()[test_name](healthy)
        mutant = _load_mutant(source.replace(old, new, 1))
        with pytest.raises(AssertionError):
            globals()[test_name]({(p.kind, p.function): p for p in mutant.go_patterns(raw, FIX)})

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
    mutant_raw = extract(reduced)
    mutant_patterns = {(p.kind, p.function): p for p in go_patterns(mutant_raw, reduced)}
    assert set(mutant_patterns) == set(patterns), "the positive still fires after the pair is reduced"
    with pytest.raises(AssertionError):
        check_fixture_pairs(mutant_patterns, mutant_raw)
