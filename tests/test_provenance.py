"""T4: the provenance & disclosure record — four levels, one honest default, one non-upgrade rule.

Every row here is about the boundary deixon may not cross: a result is static-only
(``runtime_executed: false``), and an observation from another tool or a runtime run stays
``external-unverified`` — it can never serialize as a deixon-confirmed result.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest

from deixon_engine import provenance as P
from deixon_engine.diagnostics import IssueRefused
from deixon_engine.diagnostics import bundle as B
from deixon_engine.diagnostics import github as G
from deixon_engine.findings import contract as C
from deixon_engine.findings import report as R
from deixon_engine.findings import store as S

KIND = "wait-without-predicate-loop"


def code_record(basis: str, *, evidence: dict | None = None) -> dict:
    """A code-mode record whose locator follows §2.3's cell for its basis."""
    unit = {"path": "svc/worker.py", "function": "Worker.run", "text_digest": "t1"}
    if basis == "confirmed":
        loc = C.sites_locator("svc/worker.py", (1, 2), "d" * 64, 3)
        return C.mint_record(mode="code", kind=KIND, unit=unit, basis=basis, locator=loc,
                             witness={"artifact": "r/w.json", "digest": "w1",
                                      "scope": {"profile": "default"}},
                             confirm_ref={"checker": "confirm", "scope": "Worker.run", "tree": "head"},
                             evidence=evidence)
    reason = "unconfirmed" if basis == "proposed" else "read"
    return C.mint_record(mode="code", kind=KIND, unit=unit, basis=basis,
                         locator=C.no_locator(reason), evidence=evidence)


def report_of(records: list[dict]) -> R.Report:
    currents = [S.current_from(r) for r in records]
    comparison = S.compare({}, currents)
    head = R.MappingHead(units={C.unit_key(r): () for r in records})
    return R.build("r1", currents, comparison, diff=R.Diff(), head=head)


# ---------------------------------------------------------------- the schema-2.1 legacy migration


def test_the_schema_minor_is_2_1_and_a_new_record_carries_it():
    assert C.SCHEMA == "2.1"
    assert code_record("read")["schema"] == "2.1"


def test_a_pre_t4_record_without_evidence_validates_and_exports_migrated(tmp_path):
    record = code_record("read")
    legacy = {k: v for k, v in record.items() if k != "evidence"}
    legacy["schema"] = "2.0"
    store = S.Store(tmp_path)
    sighting = S.Sighting(round="r0", shape=legacy["shape"],
                          text_digest=legacy["unit"]["text_digest"], locator=legacy["locator"])
    store.write(legacy, sighting)                     # the write validates the legacy record, not refused
    assert C.validate(legacy, language="Python") == []
    exported = store.export_records("r0")
    assert len(exported) == 1
    ev = exported[0]["evidence"]
    assert ev["level"] == "uncertain"
    assert ev["tool"] == "deixon"
    assert ev["runtime_executed"] is False
    assert ev["level"] != "statically-confirmed"
    assert any("legacy" in note for note in ev["limits"]["assumptions"])


def test_a_pre_t4_confirmed_record_migrates_to_model_level_not_statically_confirmed():
    record = code_record("confirmed")
    legacy = {k: v for k, v in record.items() if k != "evidence"}
    legacy["schema"] = "2.0"
    assert C.validate(legacy, language="Python") == []
    migrated = C.legacy_evidence("confirmed")
    assert migrated["level"] == "model-level"
    assert migrated["level"] != "statically-confirmed"


def test_a_new_record_without_evidence_is_refused():
    record = code_record("read")
    missing = {k: v for k, v in record.items() if k != "evidence"}
    lines = [r.line() for r in C.validate(missing, language="Python")]
    assert any("evidence" in line for line in lines)


# ---------------------------------------------------------------- the four levels


@pytest.mark.parametrize("basis,level,source", [
    ("confirmed", "statically-confirmed", "deixon statically-confirmed"),
    ("confirmed", "model-level", "deixon model-level"),
    ("proposed", "model-level", "deixon model-level"),
    ("read", "uncertain", "deixon uncertain"),
    ("read", "external-unverified", "external observation: another tool"),
])
def test_each_level_serializes_cleanly(basis, level, source):
    record = code_record(basis, evidence=P.evidence(level=level, source=source))
    assert C.validate(record, language="Python") == []
    assert record["evidence"]["level"] == level
    assert record["evidence"]["runtime_executed"] is False


def test_the_honest_default_level_follows_the_basis():
    assert code_record("confirmed")["evidence"]["level"] == "statically-confirmed"
    assert code_record("proposed")["evidence"]["level"] == "model-level"
    assert code_record("read")["evidence"]["level"] == "uncertain"


def test_external_unverified_is_never_a_default():
    # every default level and source are deixon's own; an external observation must be chosen and named
    for basis in ("confirmed", "proposed", "read"):
        ev = code_record(basis)["evidence"]
        assert ev["level"] != "external-unverified"
        assert not ev["source"].lower().startswith("external")


# ---------------------------------------------------------------- the non-upgrade rule


def test_an_external_observation_cannot_serialize_as_confirmed():
    record = code_record("confirmed",
                         evidence=P.evidence(level="external-unverified",
                                             source="external observation: another tool"))
    lines = [r.line() for r in C.validate(record, language="Python")]
    assert any("evidence" in line and "confirmed" in line for line in lines)


def test_a_confirmed_finding_cannot_be_labelled_uncertain():
    record = code_record("confirmed", evidence=P.evidence(level="uncertain"))
    assert C.validate(record, language="Python")


def test_a_deixon_level_cannot_carry_an_external_source():
    record = code_record("read", evidence=P.evidence(level="uncertain",
                                                     source="external observation: another tool"))
    assert C.validate(record, language="Python")


def test_runtime_executed_true_is_refused():
    record = code_record("read", evidence=P.evidence(level="uncertain", runtime_executed=True))
    lines = [r.line() for r in C.validate(record, language="Python")]
    assert any("runtime_executed" in line for line in lines)


# ---------------------------------------------------------------- the renderer block


def test_the_renderer_always_emits_the_disclosure_block(tmp_path):
    empty = report_of([])
    text = empty.render()
    assert "Provenance & Disclosure" in text
    assert "runtime_executed: false" in text
    assert "(1) extent" in text
    assert text.index("Provenance & Disclosure") < text.index("(1) extent")


def test_the_renderer_counts_each_level_before_technical_detail():
    records = [
        code_record("confirmed"),
        code_record("proposed"),
        code_record("read"),
        code_record("read", evidence=P.evidence(level="external-unverified",
                                                source="external observation: another tool")),
    ]
    text = report_of(records).render()
    assert "statically-confirmed 1" in text
    assert "model-level 1" in text
    assert "uncertain 1" in text
    assert "external-unverified 1" in text
    # the per-row disclosure is printed with each finding, not only in the aggregate
    assert "level: external-unverified" in text


def test_a_row_prints_its_level():
    record = code_record("read", evidence=P.evidence(level="external-unverified",
                                                     source="external observation: another tool"))
    report = report_of([record])
    row = report.rows["outside"][0]
    assert "level: external-unverified" in row.line()


# ---------------------------------------------------------------- the bundle record


def _proj(tmp_path):
    root = tmp_path / "proj"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_bundle_evidence_defaults_to_uncertain_and_validates(tmp_path):
    out = B.collect_bundle(str(_proj(tmp_path)), "tla_check", "boom")
    mf = B.load_manifest(out["bundle"])
    ev = mf["evidence"]
    assert ev["level"] == "uncertain"
    assert ev["tool"] == "deixon" and ev["runtime_executed"] is False
    assert ev["engine"]["version"] and set(ev["limits"]) == {"assumptions", "unchecked", "not_run"}
    assert B.validate_bundle_evidence(mf) == []


def test_bundle_external_unverified_renders_its_own_labelled_paragraph(tmp_path):
    ev = P.evidence(level="external-unverified", source="external observation: another tool")
    out = B.collect_bundle(str(_proj(tmp_path)), "tla_check", "boom", evidence=ev)
    mf = B.load_manifest(out["bundle"])
    text = "\n".join(G._disclosure_lines(mf))
    assert text.startswith("Provenance & Disclosure")
    assert "evidence level: external-unverified" in text
    assert "NOT verified by deixon" in text


def test_a_bundle_external_unverified_without_an_external_source_is_refused(tmp_path):
    root = _proj(tmp_path)
    out = B.collect_bundle(str(root), "tla_check", "boom",
                           evidence=P.evidence(level="external-unverified",
                                               source="external observation: another tool"))
    bundle = Path(out["bundle"])
    mf = B.load_manifest(bundle)
    mf["evidence"]["source"] = "deixon statically-confirmed"   # the upgrade attempt
    B.save_manifest(bundle, mf)
    assert B.validate_bundle_evidence(mf)
    with pytest.raises(IssueRefused, match="provenance record refused"):
        G.filing_gates(bundle, "o/r", "t")


def test_a_bundle_with_runtime_executed_true_is_refused(tmp_path):
    root = _proj(tmp_path)
    out = B.collect_bundle(str(root), "tla_check", "boom",
                           evidence=P.evidence(level="uncertain", runtime_executed=True))
    bundle = Path(out["bundle"])
    assert B.validate_bundle_evidence(B.load_manifest(bundle))
    with pytest.raises(IssueRefused, match="provenance record refused"):
        G.filing_gates(bundle, "o/r", "t")


# ---------------------------------------------------------------- the mutation rows (rule 12)

ROOT = Path(__file__).resolve().parents[1]


def _assert_external_upgrade_refused(github_module, tmp_path):
    """An external claim whose origin was edited away is refused at filing, not uploaded."""
    root = _proj(tmp_path)
    out = B.collect_bundle(str(root), "tla_check", "boom",
                           evidence=P.evidence(level="external-unverified",
                                               source="external observation: another tool"))
    bundle = Path(out["bundle"])
    mf = B.load_manifest(bundle)
    mf["evidence"]["source"] = "deixon statically-confirmed"
    B.save_manifest(bundle, mf)
    try:
        github_module.filing_gates(bundle, "o/r", "t")
    except IssueRefused as exc:
        assert "provenance record refused" in str(exc), f"refused for another reason: {exc}"
        return
    raise AssertionError("a bundle whose external claim lost its external source was not refused")


def _assert_external_confirmed_refused(contract_module, tmp_path):
    """A confirmed record carrying an external-unverified observation is refused by the validator."""
    record = code_record("confirmed", evidence=P.evidence(level="external-unverified",
                                                          source="external observation: another tool"))
    lines = [r.line() for r in contract_module.validate(record, language="Python")]
    assert any("evidence" in line and "confirmed" in line for line in lines), (
        "a confirmed record carrying an external-unverified observation was accepted")


def _assert_new_record_without_evidence_refused(contract_module, tmp_path):
    """A new (schema 2.1) record without evidence is refused; the legacy path does not widen to it."""
    record = code_record("read")
    missing = {k: v for k, v in record.items() if k != "evidence"}
    lines = [r.line() for r in contract_module.validate(missing, language="Python")]
    assert any("evidence" in line for line in lines), "a new record without evidence was accepted"


MUTATIONS = {
    "external-upgrade-filing-gate": {
        "module": "deixon_engine.diagnostics.github",
        "old": '    causes = validate_bundle_evidence(manifest)\n'
               '    if causes:\n'
               '        raise IssueRefused("provenance record refused: " + "; ".join(causes))\n',
        "new": '    causes = validate_bundle_evidence(manifest)\n'
               '    if False:   # mutation: an external claim lost its external source and still files\n'
               '        raise IssueRefused("provenance record refused: " + "; ".join(causes))\n',
        "probe": _assert_external_upgrade_refused,
    },
    "external-upgrade-finding-gate": {
        "module": "deixon_engine.findings.contract",
        "old": '    for cause in P.validate(evidence, basis=record["basis"]):\n'
               '        out.append(_refuse(record, "evidence", cause))\n'
               '    if out:\n'
               '        return out\n',
        "new": '    for cause in []:   # mutation: an external observation serializes as a confirmed finding\n'
               '        out.append(_refuse(record, "evidence", cause))\n'
               '    if out:\n'
               '        return out\n',
        "probe": _assert_external_confirmed_refused,
    },
    "legacy-migration-widened-past-new-records": {
        "module": "deixon_engine.findings.contract",
        "old": '    return major in SCHEMA_MAJORS and (major == 1 or (major == 2 and minor < EVIDENCE_MINOR))\n',
        "new": '    return True   # mutation: every record without evidence is treated as legacy\n',
        "probe": _assert_new_record_without_evidence_refused,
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
    expected = {"external-upgrade-filing-gate", "external-upgrade-finding-gate",
                "legacy-migration-widened-past-new-records"}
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
