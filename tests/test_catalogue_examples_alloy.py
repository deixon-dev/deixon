"""Every Alloy entry of the property catalogue has a tested starting point.

``src/deixon_engine/catalogue/examples/<id>/`` holds ``good.als`` (the template instantiated as
an assert that holds under the model's facts) and ``bad.als`` (the same model with one commented
flaw). Both go through the engine's only gate, ``check_alloy``, in the default deixon mode,
with real Alloy:

- good: clean, and falsification refutes every assert (each is shown able to fail);
- bad: every templated assert gets a counterexample.

The entry list comes from the catalogue itself, so a new Alloy entry without an example fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from deixon_engine.alloy.text import load_model
from deixon_engine.catalogue import PATH, load
from deixon_engine.gates import check_alloy

EXAMPLES = PATH.parent / "examples"
NONE = dict(profile="none", neighbours={})
ALLOY_IDS = [m.id for m in load() if m.formalism == "alloy"]


def _template_assert_patterns(template: str) -> list[re.Pattern]:
    """The assert names a template declares, placeholders (<Rel>) matching any identifier part."""
    names = re.findall(r"\bassert\s+([\w<>]+)", template)
    return [re.compile("^" + re.sub(r"<\w+>", r"\\w+", re.escape(n)) + "$") for n in names]


def _templated_asserts(entry_id: str, path: Path) -> list[str]:
    template = next(m.template for m in load() if m.id == entry_id)
    model = load_model(path)
    checked = {p.target for p in model.of("check")}
    out = []
    for pat in _template_assert_patterns(template):
        hits = [p.name for p in model.of("assert") if pat.match(p.name)]
        assert hits, f"{path}: no assert matches the template's {pat.pattern}"
        assert all(h in checked for h in hits), f"{path}: templated assert(s) {hits} not all checked"
        out += hits
    return out


def test_the_catalogue_has_alloy_entries():
    assert ALLOY_IDS, "no formalism: alloy entries in the catalogue"


def test_no_example_without_a_catalogue_entry():
    present = {p.name for p in EXAMPLES.iterdir() if p.is_dir() and (p / "good.als").exists()}
    assert present <= {m.id for m in load()}, "example directories for unknown catalogue ids"


@pytest.mark.parametrize("entry_id", ALLOY_IDS)
def test_example_exists(entry_id):
    for kind in ("good", "bad"):
        assert (EXAMPLES / entry_id / f"{kind}.als").is_file(), f"catalogue entry {entry_id} has no {kind}.als"


@pytest.mark.parametrize("entry_id", ALLOY_IDS)
def test_good_holds_and_every_assert_can_fail(entry_id):
    path = EXAMPLES / entry_id / "good.als"
    asserts = _templated_asserts(entry_id, path)
    v, _ = check_alloy(path, **NONE, timeout=120)
    assert v.outcome == "clean", f"{entry_id}/good.als: {v.violated}"
    assert v.unrefuted == (), f"{entry_id}/good.als: falsification could not refute {v.unrefuted}"
    assert set(asserts) <= set(v.falsified), f"{entry_id}/good.als: falsified only {v.falsified}"


@pytest.mark.parametrize("entry_id", ALLOY_IDS)
def test_bad_has_a_counterexample(entry_id):
    path = EXAMPLES / entry_id / "bad.als"
    asserts = _templated_asserts(entry_id, path)
    assert "FLAW" in path.read_text(), f"{entry_id}/bad.als does not mark its flaw"
    v, cmds = check_alloy(path, **NONE, timeout=120)
    countered = {c.label for c in cmds if c.check and c.counterexample}
    assert v.outcome == "violated" and set(asserts) <= countered, \
        f"{entry_id}/bad.als: counterexamples only for {sorted(countered)}, expected {asserts}"
