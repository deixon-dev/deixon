"""Go lifecycle pattern detectors (``facts/go_patterns.py``)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.go_patterns import channel_identity, go_patterns
from deixon_engine.index.go import extract

FIX = Path(__file__).parent / "fixtures" / "go" / "patterns"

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
