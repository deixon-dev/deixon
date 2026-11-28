"""Design-slice monitor: slicing shape, gaps, complexity signal, @req coverage."""

from deixon_engine.refine.behaviour import BehaviourReport, requirements_done
from deixon_engine.refine.requirements import read_requirements
from deixon_engine.refine.slices import SINGLE_SPEC_LIMIT, monitor

MULTI = """## Feature queue
R1. Producers enqueue jobs.
R2. Workers dequeue jobs.
R3. Acked jobs are forgotten.
## Feature delayed
R4. Delayed jobs fire at their due time.
R5. Due jobs join their queue.
NFR1. One deployment.
"""

MIXED = "R6. Cancelled jobs never run.\n" + MULTI

FLAT7 = "\n".join(f"R{i}. Requirement {i}." for i in range(1, 8)) + "\n"
FLAT6 = "\n".join(f"R{i}. Requirement {i}." for i in range(1, 7)) + "\n"


def test_multi_slice_shape():
    r = monitor(MULTI)
    assert [s.name for s in r.slices] == ["queue", "delayed"]
    assert r.slices[0].reqs == ["R1", "R2", "R3"]
    assert r.slices[1].reqs == ["R4", "R5"]
    assert r.unsliced == []
    assert r.n_functional == 5
    assert not r.slicing_advised
    assert r.reasons == []


def test_mixed_state_names_unsliced():
    r = monitor(MIXED)
    assert r.unsliced == ["R6"]
    assert any("R6" in reason and "no feature slice" in reason for reason in r.reasons)


def test_nfr_never_unsliced():
    r = monitor("## Feature queue\nR1. Jobs run.\nNFR1. One deployment.\n")
    assert r.unsliced == []


def test_complexity_advisory_boundary():
    assert not monitor(FLAT6).slicing_advised
    r = monitor(FLAT7)
    assert r.slicing_advised
    assert any(str(SINGLE_SPEC_LIMIT) in reason for reason in r.reasons)


def test_thin_slice_flagged():
    r = monitor("## Feature queue\nR1. Jobs run.\nR2. Jobs ack.\n## Feature stats\nR3. Depth is counted.\n")
    thin = [s for s in r.slices if s.thin]
    assert [s.name for s in thin] == ["stats"]
    assert any("stats" in reason and "thin" in reason for reason in r.reasons)


def test_model_coverage_per_slice():
    tla = "* @req R1 R2\n* @req R4\n"
    r = monitor(MULTI, {"m.tla": tla})
    by_name = {s.name: s for s in r.slices}
    assert by_name["queue"].tagged == ["R1", "R2"]
    assert by_name["queue"].untagged == ["R3"]
    assert by_name["delayed"].tagged == ["R4"]
    assert by_name["delayed"].untagged == ["R5"]


def test_no_models_no_coverage_claims():
    r = monitor(MULTI)
    assert all(s.tagged == [] and s.untagged == [] for s in r.slices)


def _clean(reqs):
    fals = {rid: ["ob"] for rid in reqs.ids}
    return BehaviourReport(findings=[], coverage={}, falsifiable=fals)


def test_done_gate_mixed_state_blocks():
    reqs = read_requirements(MIXED)
    ok, reasons = requirements_done(reqs, _clean(reqs), open_questions=0, unaccepted_scenarios=0)
    assert not ok
    assert any("R6" in reason and "no feature slice" in reason for reason in reasons)


def test_done_gate_flat_doc_unaffected():
    reqs = read_requirements(FLAT6)
    ok, reasons = requirements_done(reqs, _clean(reqs), open_questions=0, unaccepted_scenarios=0)
    assert ok and reasons == []
