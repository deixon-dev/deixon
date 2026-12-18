"""T6: the reported-impact block — five sections, one honest not-established form, no vague wording.

Every row here is about the two ways the block can lie: a consequence that names no falsifiable
end-state ("may cause issues"), and a section left empty without saying what is not established.
The not-established form is the honest alternative to fabricating, not a way to skip the block.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest

from deixon_engine import impact as I
from deixon_engine.diagnostics import IssueRefused
from deixon_engine.diagnostics import bundle as B
from deixon_engine.diagnostics import github as G
from deixon_engine.diagnostics import redact as R
from deixon_engine.diagnostics import verify as V
from deixon_engine.findings import contract as C
from deixon_engine.findings import report as Rep
from deixon_engine.findings import store as S

KIND = "wait-without-predicate-loop"

FULL = I.impact(
    consequence="the shared counter is lost: both threads increment and one update overwrites the other",
    triggers=[{"condition": "two threads enter Worker.run concurrently", "plausibility": "unlikely"}],
    reachability="Worker.run is reachable from the public start() entry; assumes one Worker shared by two threads",
    counter_case="the caller holds a lock around Worker.run, so the two statements do not interleave",
    not_established=I.not_established_topics(),
)

TLA = """---- MODULE AcmeCounter ----
EXTENDS Naturals, TLC
CONSTANTS Limit
VARIABLES AcmeCount
TypeOK == AcmeCount \\in 0..Limit
Init == AcmeCount = 0
Bump == /\\ AcmeCount < Limit
        /\\ AcmeCount' = AcmeCount + 1
Next == Bump
Spec == Init /\\ [][Next]_AcmeCount
====
"""
CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\nCONSTANT Limit = 3\n"


def code_record(basis: str, *, impact: dict | None = None) -> dict:
    """A code-mode record whose locator follows §2.3's cell for its basis."""
    unit = {"path": "svc/worker.py", "function": "Worker.run", "text_digest": "t1"}
    if basis == "confirmed":
        loc = C.sites_locator("svc/worker.py", (1, 2), "d" * 64, 3)
        return C.mint_record(mode="code", kind=KIND, unit=unit, basis=basis, locator=loc,
                             witness={"artifact": "r/w.json", "digest": "w1",
                                      "scope": {"profile": "default"}},
                             confirm_ref={"checker": "confirm", "scope": "Worker.run", "tree": "head"},
                             impact=impact)
    reason = "unconfirmed" if basis == "proposed" else "read"
    return C.mint_record(mode="code", kind=KIND, unit=unit, basis=basis,
                         locator=C.no_locator(reason), impact=impact)


def report_of(records: list[dict]) -> Rep.Report:
    currents = [S.current_from(r) for r in records]
    comparison = S.compare({}, currents)
    head = Rep.MappingHead(units={C.unit_key(r): () for r in records})
    return Rep.build("r1", currents, comparison, diff=Rep.Diff(), head=head)


# ---------------------------------------------------------------- the schema-2.2 legacy migration


def test_the_schema_minor_is_2_2_and_a_new_record_carries_impact():
    assert C.SCHEMA == "2.2"
    record = code_record("read")
    assert record["schema"] == "2.2"
    assert record["impact"] == {"not_established": "impact not established"}


def test_a_pre_t6_record_without_impact_validates_and_exports_migrated(tmp_path):
    record = code_record("read")
    legacy = {k: v for k, v in record.items() if k != "impact"}
    legacy["schema"] = "2.1"
    assert C.validate(legacy, language="Python") == []
    store = S.Store(tmp_path)
    sighting = S.Sighting(round="r0", shape=legacy["shape"],
                          text_digest=legacy["unit"]["text_digest"], locator=legacy["locator"])
    store.write(legacy, sighting)
    exported = store.export_records("r0")
    assert len(exported) == 1
    imp = exported[0]["impact"]
    assert I.is_not_established(imp)
    assert "not established" in imp["not_established"]
    assert "legacy" in imp["not_established"]


def test_a_new_record_without_impact_is_refused():
    record = code_record("read")
    missing = {k: v for k, v in record.items() if k != "impact"}
    lines = [r.line() for r in C.validate(missing, language="Python")]
    assert any("impact" in line for line in lines)


def test_legacy_impact_is_not_established_not_fabricated():
    imp = C.legacy_impact()
    assert I.is_not_established(imp)
    assert "consequence" not in imp                      # nothing is invented on migration
    assert "not established" in imp["not_established"]


# ---------------------------------------------------------------- the five sections


def test_a_full_impact_validates_and_serializes():
    record = code_record("read", impact=FULL)
    assert C.validate(record, language="Python") == []
    assert record["impact"] == FULL


def test_a_vague_consequence_is_refused():
    vague = I.impact(consequence="may cause issues",
                     triggers=[{"condition": "two threads", "plausibility": "unlikely"}],
                     reachability="entry point", counter_case="caught",
                     not_established=I.not_established_topics())
    record = code_record("read", impact=vague)
    lines = [r.line() for r in C.validate(record, language="Python")]
    assert any("impact" in line and "vague" in line for line in lines)


def test_a_specific_falsifiable_consequence_passes():
    record = code_record("read", impact=FULL)
    assert C.validate(record, language="Python") == []


def test_trigger_plausibility_is_a_closed_ordinal_not_a_rate():
    rate = I.impact(consequence="the counter is lost",
                    triggers=[{"condition": "two threads", "plausibility": "1%"}],
                    reachability="entry", counter_case="caught",
                    not_established=I.not_established_topics())
    causes = I.validate(rate)
    assert any("ordinal" in c and "rate" in c for c in causes)
    for ordinal in ("deterministic", "rare", "unknown"):
        ok = I.impact(consequence="the counter is lost",
                      triggers=[{"condition": "two threads", "plausibility": ordinal}],
                      reachability="entry", counter_case="caught",
                      not_established=I.not_established_topics())
        assert I.validate(ok) == [], ordinal


def test_not_established_must_name_the_three_topics():
    missing = I.impact(consequence="the counter is lost",
                       triggers=[{"condition": "x", "plausibility": "unlikely"}],
                       reachability="entry", counter_case="caught",
                       not_established=["business intent: not established",
                                        "maintainer priority: not established"])
    assert any("frequency" in c for c in I.validate(missing))


def test_an_empty_section_needs_a_not_established_reason():
    empty = I.impact(consequence="the counter is lost",
                     triggers=[{"condition": "x", "plausibility": "unlikely"}],
                     reachability="", counter_case="caught",
                     not_established=I.not_established_topics())
    assert any("reachability is empty" in c for c in I.validate(empty))
    fixed = I.impact(consequence="the counter is lost",
                     triggers=[{"condition": "x", "plausibility": "unlikely"}],
                     reachability="", counter_case="caught",
                     not_established=I.not_established_topics("reachability: not established"))
    assert I.validate(fixed) == []


def test_the_not_established_form_is_explicit():
    assert I.validate({"not_established": "impact not established: a read-only finding"}) == []
    assert I.validate({"not_established": ""})
    assert any("says 'not established'" in c
               for c in I.validate({"not_established": "some other reason"}))
    assert any("extra keys" in c
               for c in I.validate({"not_established": "impact not established", "consequence": "x"}))


# ---------------------------------------------------------------- the renderer block


def test_the_renderer_always_emits_the_reported_impact_block():
    text = report_of([]).render()
    assert "Reported impact" in text
    assert "(1) extent" in text
    assert text.index("Provenance & Disclosure") < text.index("Reported impact") < text.index("(1) extent")


def test_the_renderer_prints_consequence_triggers_and_not_established():
    text = report_of([code_record("read", impact=FULL)]).render()
    assert "consequence: the shared counter is lost" in text
    assert "trigger: two threads enter Worker.run concurrently [unlikely]" in text
    assert "reachability: Worker.run is reachable" in text
    assert "counter-case: the caller holds a lock" in text
    assert "business intent: not established" in text
    assert "maintainer priority: not established" in text


def test_the_renderer_prints_the_not_established_form():
    text = report_of([code_record("read")]).render()
    assert "not established — impact not established" in text
    assert "consequence:" not in text


# ---------------------------------------------------------------- the bundle record


def _proj(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "AcmeCounter.tla").write_text(TLA)
    (root / "src" / "AcmeCounter.cfg").write_text(CFG)
    return root


def _approved(tmp_path, *, impact: dict | None = None):
    root = _proj(tmp_path)
    out = B.collect_bundle(str(root), "tla_check", "boom",
                           [str(root / "src" / "AcmeCounter.tla"),
                            str(root / "src" / "AcmeCounter.cfg")],
                           impact=impact)
    bundle = Path(out["bundle"])
    R.redact_bundle(bundle)
    V.verify_repro(bundle, "none", reason="notes only")
    B.record_review(bundle, "approve")
    return bundle


def test_bundle_impact_defaults_to_not_established_and_validates(tmp_path):
    out = B.collect_bundle(str(_proj(tmp_path)), "tla_check", "boom")
    mf = B.load_manifest(out["bundle"])
    assert mf["impact"] == {"not_established": "impact not established"}
    assert B.validate_bundle_impact(mf) == []


def test_bundle_impact_renders_in_the_body(tmp_path):
    out = B.collect_bundle(str(_proj(tmp_path)), "tla_check", "boom", impact=FULL)
    mf = B.load_manifest(out["bundle"])
    text = "\n".join(G._impact_lines(mf))
    assert text.startswith("Reported impact")
    assert "consequence: the shared counter is lost" in text
    assert "trigger: two threads enter Worker.run concurrently [unlikely]" in text
    assert "not established: business intent: not established" in text


def test_a_bundle_with_a_vague_impact_is_refused_at_filing(tmp_path):
    vague = I.impact(consequence="may cause issues",
                     triggers=[{"condition": "x", "plausibility": "unlikely"}],
                     reachability="entry", counter_case="caught",
                     not_established=I.not_established_topics())
    bundle = _approved(tmp_path, impact=vague)
    with pytest.raises(IssueRefused, match="impact record refused"):
        G.filing_gates(bundle, "o/r", "t")


# ---------------------------------------------------------------- the mutation rows (rule 12)

ROOT = Path(__file__).resolve().parents[1]


def _assert_vague_refused(contract_module, tmp_path):
    """A finding whose impact carries a vague consequence is refused by the validator."""
    vague = I.impact(consequence="may cause issues",
                     triggers=[{"condition": "x", "plausibility": "unlikely"}],
                     reachability="entry", counter_case="caught",
                     not_established=I.not_established_topics())
    record = code_record("read", impact=vague)
    lines = [r.line() for r in contract_module.validate(record, language="Python")]
    assert any("impact" in line and "vague" in line for line in lines), (
        "a vague consequence was accepted")


def _assert_new_record_without_impact_refused(contract_module, tmp_path):
    """A new (schema 2.2) record without impact is refused; the legacy path does not widen to it."""
    record = code_record("read")
    missing = {k: v for k, v in record.items() if k != "impact"}
    lines = [r.line() for r in contract_module.validate(missing, language="Python")]
    assert any("impact" in line for line in lines), "a new record without impact was accepted"


def _assert_bundle_vague_refused(github_module, tmp_path):
    """A bundle whose impact carries a vague consequence is refused at filing, not filed."""
    vague = I.impact(consequence="may cause issues",
                     triggers=[{"condition": "x", "plausibility": "unlikely"}],
                     reachability="entry", counter_case="caught",
                     not_established=I.not_established_topics())
    bundle = _approved(tmp_path, impact=vague)
    try:
        github_module.filing_gates(bundle, "o/r", "t")
    except IssueRefused as exc:
        assert "impact record refused" in str(exc), f"refused for another reason: {exc}"
        return
    raise AssertionError("a bundle whose impact carries a vague consequence was not refused at filing")


MUTATIONS = {
    "vague-impact-finding-gate": {
        "module": "deixon_engine.findings.contract",
        "old": '    for cause in I.validate(impact):\n',
        "new": '    for cause in []:   # mutation: a vague impact serializes as a finding\n',
        "probe": _assert_vague_refused,
    },
    "legacy-migration-widened-past-new-records": {
        "module": "deixon_engine.findings.contract",
        "old": '    return major in SCHEMA_MAJORS and (major == 1 or (major == 2 and minor < IMPACT_MINOR))\n',
        "new": '    return True   # mutation: every record without impact is treated as legacy\n',
        "probe": _assert_new_record_without_impact_refused,
    },
    "vague-impact-filing-gate": {
        "module": "deixon_engine.diagnostics.github",
        "old": '    causes = validate_bundle_impact(manifest)\n',
        "new": '    causes = []   # mutation: an impact the validator refused still files\n',
        "probe": _assert_bundle_vague_refused,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    real = Path(importlib.import_module(qualname).__file__)
    source = real.read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    for data in real.parent.glob("*.yaml"):          # sealed records read from ``__file__``'s directory
        (folder / data.name).write_text(data.read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def test_every_mutation_row_bites(tmp_path):
    expected = {"vague-impact-finding-gate", "legacy-migration-widened-past-new-records",
                "vague-impact-filing-gate"}
    assert set(MUTATIONS) == expected
    for name, row in sorted(MUTATIONS.items()):
        healthy = importlib.import_module(row["module"])
        row["probe"](healthy, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)
