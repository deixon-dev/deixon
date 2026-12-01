"""TLA+ skeletons for Lean slices (evidence for the "all five languages" line)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"

pytestmark = pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                                reason="needs the Lean toolchain")


@pytest.fixture(scope="module")
def inputs():
    from deixon_engine.index import lean
    lean._ensure_build(FIX)      # tests build fixtures knowingly; the product path never builds
    return lean.lean_inputs(FIX)


def _skeleton(inputs):
    from deixon_engine.skeleton import tla
    return tla.generate(inputs.index, inputs.index.bundles[0],
                        functions=["Confirm.incr", "Confirm.readCounter"],
                        module="LeanRace", facts=inputs.facts)


def test_a_lean_slice_declares_its_ref_and_placeholders(inputs):
    sk = _skeleton(inputs)
    assert set(sk.slice["declared"]) >= {"VAR(r)"}
    assert "VAR_r" in sk.text
    assert "\\* @code VAR(r)" in sk.text
    assert "racing: written by incr" in sk.text
    assert "\\* @code Confirm.incr" in sk.text
    assert "\\* @code Confirm.readCounter" in sk.text
    assert "Incr(t) == FALSE" in sk.text
    assert "ReadCounter(t) == FALSE" in sk.text
    assert "Next == FALSE" in sk.text
    assert "regenerate with: functions=Confirm.incr,Confirm.readCounter" in sk.text
    assert not sk.slice["ranked_out"]


def test_the_skeleton_is_byte_identical(inputs):
    from deixon_engine.index import lean
    assert _skeleton(inputs).text == _skeleton(lean.lean_inputs(FIX)).text
