"""refine/requirements.py feature slices: ## Feature headings, system-wide NFRs, per-feature extraction."""

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.refine.features import check_inside
from deixon_engine.refine.requirements import extract_feature, read_requirements

DOC = """\
## Feature checkout

R1. Shoppers place orders.
R2. Payment is captured on placement.

## Feature refunds

R3. Support agents refund orders.
NFR-1. Refunds settle within one step bound.
"""


def test_feature_headings_assign_slices_in_order():
    reqs = read_requirements(DOC)
    assert reqs.features() == ["checkout", "refunds"]
    assert reqs.items["R1"].feature == "checkout"
    assert reqs.items["R3"].feature == "refunds"


def test_nfr_is_system_wide_whatever_heading_it_sits_under():
    reqs = read_requirements(DOC)
    assert reqs.items["NFR-1"].system_wide
    assert not reqs.items["R1"].system_wide


def test_unsliced_lists_heading_less_functional_requirements_only():
    reqs = read_requirements("R9. Orphaned rule.\n\nNFR-2. Global bound.\n")
    assert reqs.unsliced() == ["R9"]
    assert read_requirements(DOC).unsliced() == []


def test_duplicates_refuse_across_features():
    from deixon_engine.refine.requirements import DuplicateRequirement
    with pytest.raises(DuplicateRequirement, match="R1"):
        read_requirements("## Feature a\n\nR1. One.\n\n## Feature b\n\nR1. Two.\n")


def test_extract_feature_keeps_slice_plus_system_wide_nfrs_in_order():
    out = extract_feature(DOC, "checkout")
    reqs = read_requirements(out)
    assert sorted(reqs.ids) == ["NFR-1", "R1", "R2"]
    assert out.index("R1.") < out.index("R2.") < out.index("NFR-1.")


def test_extract_feature_keeps_continuation_lines():
    out = extract_feature("## Feature a\n\nR1. First line.\nsecond line.\n", "a")
    assert read_requirements(out).items["R1"].sentence == "First line. second line."


def test_extract_unknown_feature_refused():
    with pytest.raises(KeyError):
        extract_feature(DOC, "nope")


def test_module_headings_still_work_beside_features():
    reqs = read_requirements("## Module billing\n\n## Feature pay\n\nR1. Pays.\n")
    assert reqs.items["R1"].module == "billing"
    assert reqs.items["R1"].feature == "pay"


def test_check_inside_refuses_files_outside_the_feature(tmp_path):
    home = tmp_path / ".deixon" / "features" / "f"
    home.mkdir(parents=True)
    inside = home / "req.md"
    inside.write_text("R1. Pays.\n")
    assert check_inside(tmp_path, "f", inside) == home.resolve()
    outside = tmp_path / "elsewhere.md"
    outside.write_text("R1. Pays.\n")
    with pytest.raises(Refusal, match="outside"):
        check_inside(tmp_path, "f", outside)
