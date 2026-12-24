"""Generation-precision fences.

Each fence fires on its false-positive shape and spares the two real bugs' shapes
(two full writers; joint writers plus partials).
"""

from deixon_engine.index.structure import _candidate


def _c(writes, parents=(), doc="", fields=None):
    fields = fields if fields is not None else {f: True for ws in writes.values() for f in ws}
    return _candidate("C.K", "f.py", 1, fields, writes, list(parents), doc)


def test_merged_only_group_is_fenced_and_says_linked():
    # no one method writes all of {a, b, c}: pairs only, merged transitively
    c = _c({"C.K.m1": {"a", "b"}, "C.K.m2": {"b", "c"}})
    assert any("merged-only" in f for f in c["fenced"])
    assert "linked across methods" in c["evidence"]
    assert not c["evidence"].startswith("one method writes")


def test_joint_group_says_one_method_writes_together():
    c = _c({"C.K.m1": {"a", "b"}, "C.K.m2": {"a"}})
    assert c["fenced"] == []
    assert "one method writes a, b together" in c["evidence"]


def test_single_writer_no_partial_is_fenced():
    c = _c({"C.K.m1": {"a", "b"}})
    assert any("single-writer" in f for f in c["fenced"])


def test_two_full_writers_are_spared_like_t5():
    # the full-writers shape: register + unregister each write the whole group; the
    # divergence is throw-ordering, invisible to write-sets, so no fence fires
    c = _c({"C.K.register": {"a", "b", "c"}, "C.K.unregister": {"a", "b", "c"}})
    assert c["fenced"] == []


def test_partials_spare_the_candidate_like_t11():
    c = _c({"C.K.add": {"a", "b"}, "C.K.drop": {"a"}})
    assert c["fenced"] == []
    assert c["partial"] == ["C.K.drop"]


def test_doc_or_shape_without_a_group_is_fenced():
    c = _c({}, doc="Every entry is in exactly one account.")
    assert c["rules"] == ["invariant doc"]
    assert any("property-less" in f for f in c["fenced"])
    c = _c({}, parents=["up"])
    assert c["rules"] == ["parent link"]
    assert any("property-less" in f for f in c["fenced"])


def test_doc_with_a_group_is_spared_like_t16():
    c = _c({"C.K.add": {"a", "b"}, "C.K.drop": {"a"}}, doc="Kept in step.")
    assert c["fenced"] == []


def test_fenced_scores_quarter_and_says_so():
    from deixon_engine.survey.slices import STRUCT_FENCED, structural_evidence
    assert STRUCT_FENCED == 0.25
    # the factor applies outside structural_evidence (multiplicative, not additive)
    assert structural_evidence({"rules": ["co-write"], "partial": [], "functions": ["C.m"]}, False) == [2.0]


def test_fenced_scores_quarter_of_unfenced():
    from types import SimpleNamespace

    from deixon_engine.survey import slices

    def cand(fenced):
        return {"class": "A.X", "rules": ["co-write"], "evidence": "e", "functions": ["A.X.m"],
                "file": "a.py", "partial": [], "pattern": "consistency-coherence", "state": ["A.X.f"],
                "writers": {}, "invariant": "", "fenced": fenced}

    facts = SimpleNamespace(_derived={"structural": [cand([])]}, functions={})
    index = SimpleNamespace(language="python", symbols={}, bundle_of=lambda m: None,
                            module_of_file=lambda f: None)
    full = slices._structural_track(index, facts)[0].score
    facts = SimpleNamespace(_derived={"structural": [cand(["single-writer-no-partial: x"])]}, functions={})
    quarter = slices._structural_track(index, facts)[0].score
    assert full == 4 * quarter > 0


def test_twins_collapse_to_one():
    from types import SimpleNamespace

    from deixon_engine.survey import slices
    # twins are (class, file, line, rules, evidence): the A.X pair is one analyzed
    # definition with one claim, so it collapses; B.Y stays. Distinct classes that
    # share only a short name no longer collapse (test_proposal_drop_notes item 11).
    cands = [
        {"class": "A.X", "rules": ["co-write"], "evidence": "same claim",
         "functions": [], "file": "a.py", "partial": [], "pattern": "consistency-coherence",
         "state": [], "writers": {}, "invariant": ""},
        {"class": "A.X", "rules": ["co-write"], "evidence": "same claim",
         "functions": [], "file": "a.py", "partial": [], "pattern": "consistency-coherence",
         "state": [], "writers": {}, "invariant": ""},
        {"class": "B.Y", "rules": ["co-write"], "evidence": "same claim",
         "functions": [], "file": "b.py", "partial": [], "pattern": "consistency-coherence",
         "state": [], "writers": {}, "invariant": ""},
    ]
    facts = SimpleNamespace(_derived={"structural": cands}, functions={})
    index = SimpleNamespace(language="python", symbols={}, bundle_of=lambda m: None,
                            module_of_file=lambda f: None)
    out = slices._structural_track(index, facts)
    assert [p.structure["class"] for p in out] == ["A.X", "B.Y"]
