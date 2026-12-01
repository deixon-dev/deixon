"""TLA+ skeletons for Lean slices (evidence for the "all five languages" line)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"


@pytest.fixture(scope="module")
def inputs():
    from conftest import lean_facts_doc
    from deixon_engine.facts.raw import inputs_from_raw
    return inputs_from_raw(lean_facts_doc(FIX), FIX)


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
    from conftest import lean_facts_doc
    from deixon_engine.facts.raw import inputs_from_raw
    assert _skeleton(inputs).text == _skeleton(inputs_from_raw(lean_facts_doc(FIX), FIX)).text
