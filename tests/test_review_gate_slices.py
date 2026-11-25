"""The review gate regenerates a per-slice skeleton as that slice, under the review's model.

``gate_spec_edits`` compared a spec's generated elements with the whole-bundle skeleton. Every recorded spec starts
from a per-slice skeleton, whose ``vars`` and actions differ from the bundle's, so a faithful regeneration of the
slice was refused ("generated element vars differs from what the generator produces"). A per-slice skeleton now
records its arguments (``regenerate with: functions=... state=...``), and the gate regenerates from them under the
deployment model the review runs.
"""

import re
import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.infer import propose
from deixon_engine.index.python import build_index
from deixon_engine.review.diff import gate_spec_edits
from deixon_engine.skeleton.tla import generate, merge

FIX = Path(__file__).resolve().parent / "fixtures"
RESTOCK = ["shop.inventory.service.InventoryService.restock"]     # a slice smaller than its bundle
TOUCHED = {"shop.inventory.service.InventoryService.restock"}
BUNDLE = ("shop.inventory",)


@pytest.fixture
def index(tmp_path):
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return build_index(dest)


@pytest.fixture
def prod(index):
    return propose(index.root, "shop", index=index)["prod"]


def _older(text: str) -> str:
    """The same slice as an earlier regeneration declared it (fewer variables in ``vars``)."""
    return re.sub(r"vars == <<[^>]*>>", "vars == <<pc>>", text)


def test_a_per_slice_skeleton_records_how_to_regenerate_it(index):
    sk = generate(index, BUNDLE, functions=RESTOCK, module="Restock").text
    assert "\\* regenerate with: functions=shop.inventory.service.InventoryService.restock" in sk
    assert "regenerate with" not in generate(index, BUNDLE).text      # a bundle skeleton needs no arguments


def test_a_faithful_slice_regeneration_passes_the_gate(index, prod):
    sk = generate(index, BUNDLE, prod, functions=RESTOCK, module="Restock").text
    assert gate_spec_edits(_older(sk), sk, TOUCHED, index, BUNDLE, prod) == []


def test_a_generated_element_unlike_the_slice_regeneration_is_still_refused(index, prod):
    sk = generate(index, BUNDLE, prod, functions=RESTOCK, module="Restock").text
    edited = re.sub(r"vars == <<[^>]*>>", "vars == <<pc, db>>", sk)
    problems = gate_spec_edits(_older(sk), edited, TOUCHED, index, BUNDLE, prod)
    assert problems == ["generated element vars differs from what the generator produces from the head code; "
                        "mark it @origin agent if it was refined"]


def test_the_review_model_decides_what_the_generator_produces(index, prod):
    # generated under prod (pods, a database): regenerating without the model drops its platform state
    sk = generate(index, BUNDLE, prod, functions=RESTOCK, module="Restock").text
    assert gate_spec_edits(_older(sk), sk, TOUCHED, index, BUNDLE, None) != []
    assert gate_spec_edits(_older(sk), sk, TOUCHED, index, BUNDLE, prod) == []


def test_an_older_per_slice_spec_without_the_line_is_not_falsely_refused(index, prod):
    sk = generate(index, BUNDLE, prod, functions=RESTOCK, module="Restock").text
    old_style = "\n".join(ln for ln in sk.splitlines() if "regenerate with:" not in ln) + "\n"
    assert gate_spec_edits(_older(old_style), old_style, TOUCHED, index, BUNDLE, prod) == []


def test_regeneration_keeps_exactly_one_current_header_line(index):
    first = generate(index, BUNDLE, functions=RESTOCK, module="Restock").text
    again = generate(index, BUNDLE, functions=RESTOCK + ["shop.inventory.service.InventoryService.available"],
                     module="Restock").text
    merged = merge(first, again, index).text
    lines = [ln for ln in merged.splitlines() if "regenerate with:" in ln]
    assert lines == ["\\* regenerate with: functions=shop.inventory.service.InventoryService.restock,"
                     "shop.inventory.service.InventoryService.available"]
