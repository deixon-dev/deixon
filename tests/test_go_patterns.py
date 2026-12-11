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


def test_identity_never_guesses(raw):
    ident = channel_identity(raw)
    assert all(v is None or v.split(":")[0] in ("alloc", "param", "field") for v in ident.values())
