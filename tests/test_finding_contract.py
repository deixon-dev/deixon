"""§5's rows for the finding contract, one test per rule, each named as §5 names it.

The discipline §5 states: every identity row plants a **second** as well as a **missing** term,
and every test here fails if the rule it names is reverted.  Where a row's own name is used, the
name is §5's (`designs/0.7.0-finding-contract.md`, §5) so the page and the suite can be read
against each other.

Rows §5 lists that this file does not carry, with the reason: the three site-clause rows
(`test_a_site_clause_resolves_no_single_site_to_the_unit_rule`,
`test_a_site_clause_refuses_a_non_comparable_unit`, `test_a_site_clause_waits_for_number_6`) govern
priority 2's direction table, which this page does not edit and this tree has no consumer of; they
are built when that clause is.  Everything else in §5 is here.
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

import pytest

from deixon_engine.findings import contract as C
from deixon_engine.findings import report as R
from deixon_engine.findings import run as RUN
from deixon_engine.findings import store as S

# --- fixtures ------------------------------------------------------------------------------------------------

#: §6's must-confirm fixture: a race between two statements under one ``with`` header, in a
#: decorated function, with a ``type X = int`` alias, an ``except*`` handler, a comprehension and
#: a nested ``def`` that carries a decorator of its own.
FIXTURE = '''\
import os, sys
import json


@dataclass
class Worker:
    @staticmethod
    @functools.cache
    def run(self):
        with lock:
            first = read()
            second = write()
        type Alias = int
        try:
            work()
        except* OSError as e:
            handle(e)
        return [i for i in range(3)]

    def drain(self):
        total = 0
        for item in self.queue:
            total += item
        return total
'''


def fixture_source(unit: str = "Worker.run") -> tuple[str, str]:
    return FIXTURE, unit


def encoded(unit: str = "Worker.run", source: str | None = None) -> C.Encoding:
    return C.encode(FIXTURE if source is None else source, unit)


def unit_of(unit: str = "Worker.run", source: str | None = None, path: str = "svc/worker.py") -> dict:
    src = FIXTURE if source is None else source
    return {"path": C.normalise_path(path), "function": unit, "text_digest": C.text_digest(src, unit)}


def confirmed_code(kind: str = "wait-without-predicate-loop", *, unit: str = "Worker.run",
                   source: str | None = None, path: str = "svc/worker.py",
                   ordinals: tuple[int, ...] = (1, 2), direction: str = "none") -> dict:
    """A confirmed Python code-mode finding with a real locator, minted by the contract's own probe."""
    src = FIXTURE if source is None else source
    enc = C.encode(src, unit)
    span = C.span_digest(enc, ordinals)
    loc = C.sites_locator(path, ordinals, span, enc.probes)
    unit_obj = unit_of(unit, src)
    unit_obj["path"] = C.normalise_path(path)          # the language row is read off the unit's own path
    return C.mint_record(mode="code", kind=kind, unit=unit_obj, basis="confirmed",
                         direction=direction, locator=loc,
                         witness={"artifact": "rounds/r1/witness.json", "digest": "w1", "scope": {"profile": "default"}},
                         confirm_ref={"checker": "confirm", "scope": unit, "tree": "head"})


def read_code(unit: str = "Worker.run", kind: str = "wait-without-predicate-loop", **kw) -> dict:
    return C.mint_record(mode="code", kind=kind, unit=unit_of(unit, kw.get("source")), basis="read",
                         locator=C.no_locator("read"))


def requirements_record(kind: str = "spec-unfaithful", direction: str = "weaker",
                        predicate: str = "always (a implies b) and (c implies d)",
                        basis: str = "confirmed", schema: str = C.SCHEMA) -> dict:
    unit = {"req": "REQ-1", "text_digest": C.requirements_text_digest(predicate)}
    if kind == "spec-unfaithful" and basis != "read":
        loc = C.sites_locator("docs/req.md", [1], "d" * 64, 2, comparable="length-equal")
        return C.mint_record(mode="requirements", kind=kind, unit=unit, basis=basis, direction=direction,
                             locator=loc, witness={"artifact": "rounds/r1/w.json", "digest": "w", "scope": {"scope": 3}},
                             confirm_ref={"checker": "compare_readings", "scope": "REQ-1", "tree": "head"},
                             schema=schema)
    return C.mint_record(mode="requirements", kind=kind, unit=unit, basis=basis, direction=direction,
                         locator=C.no_locator("no-single-encoding" if kind == "reading-differs" else "read"),
                         schema=schema)


def refusal_of(record: dict, **kw) -> list[str]:
    return [r.line() for r in C.validate(record, **kw)]


# --- the pins (§8: paths, separators, the normalisation, the assembler line) ----------------------------------


def test_the_pins_are_the_bytes_the_build_chose():
    assert C.PIN_SEPARATOR == "\x1f"
    assert C.UNIT_KEY_SEPARATOR == "::"
    enc = C.encode("def f():\n    a = 1\n    b = 2\n", "f")
    # §2.3b's assembler: token, one space, one newline between groups, one final newline
    assert C.unit_text(enc) == "a = 1 \nb = 2 \n"
    assert C.span_text(enc, [1, 2]) == "a = 1 \nb = 2 \n"
    assert C.span_text(enc, [1]) == "a = 1 \n"
    # §2.4's locator serialisation enters `shape` as surely as the tuple's separator does, so its
    # bytes are pinned beside it: `sites:<o1,o2,…>:<span_digest>` and `none:<reason>`
    assert C.PIN_SITES_PREFIX == "sites:" and C.PIN_SITES_ORDINAL_SEPARATOR == ","
    assert C.PIN_SITES_DIGEST_SEPARATOR == ":" and C.PIN_NONE_PREFIX == "none:"
    assert C.locator_component(C.sites_locator("svc/worker.py", (1, 2), "ab" * 32, 5)) == \
        "sites:1,2:" + "ab" * 32
    assert C.locator_component(C.no_locator("read")) == "none:read"


def test_a_unit_key_is_path_and_function_for_code_and_the_req_for_requirements():
    assert C.unit_key(confirmed_code()) == "svc/worker.py::Worker.run"
    assert C.unit_key(requirements_record()) == "REQ-1"
    # a leading ./ is not in the key (§2.4's normalisation), so the two paths are one finding
    a = confirmed_code(path="./svc/worker.py")
    assert a["fingerprint"] == confirmed_code(path="svc/worker.py")["fingerprint"]


# --- §2.2 clause 6: the field set is closed in both directions -------------------------------------------------


def test_finding_schema_refuses_each_missing_field():
    record = confirmed_code()
    for name in C.FIELDS:
        if name in C.CONDITIONAL_FIELDS:
            continue
        planted = {k: v for k, v in record.items() if k != name}
        assert any(name in line for line in refusal_of(planted, language="Python")), name


def test_finding_schema_is_closed():
    record = confirmed_code()
    for name in C.REFUSED_FIELDS:
        planted = dict(record, **{name: "anything"})
        lines = refusal_of(planted, language="Python")
        assert any(name in line for line in lines), name
    assert refusal_of(dict(record, **{"colour": "red"}), language="Python")


def test_an_unknown_schema_major_is_refused():
    record = dict(confirmed_code(), schema="3.0")
    assert any("unknown schema major" in line for line in refusal_of(record, language="Python"))


def test_the_schema_minor_is_2_1_and_pre_t4_records_migrate():
    assert C.SCHEMA == "2.1"
    assert confirmed_code()["schema"] == "2.1"
    # a pre-T4 2.0 record with no evidence validates through the legacy path, not refused
    legacy = {k: v for k, v in confirmed_code().items() if k != "evidence"}
    legacy["schema"] = "2.0"
    assert refusal_of(legacy, language="Python") == []
    # a 2.1 record with no evidence is still refused: the field is required on new records
    missing = {k: v for k, v in confirmed_code().items() if k != "evidence"}
    assert any("evidence" in line for line in refusal_of(missing, language="Python"))


def test_confirm_ref_is_present_exactly_where_the_record_is_confirmed():
    record = confirmed_code()
    assert not refusal_of(record, language="Python")
    without = {k: v for k, v in record.items() if k != "confirm_ref"}
    assert any("confirm_ref" in line for line in refusal_of(without, language="Python"))
    read = read_code()
    assert any("confirm_ref" in line for line in refusal_of(dict(read, confirm_ref={"a": "b"}), language="Python"))


# --- §2.2 clause 1 and 2: the closed enums, and direction where it applies ------------------------------------


def test_finding_enums_are_closed():
    record = confirmed_code()
    assert any("basis" in line for line in refusal_of(dict(record, basis="maybe"), language="Python"))
    assert any("direction" in line for line in refusal_of(dict(record, direction="sideways"), language="Python"))
    # a direction on a kind that has none
    assert any("direction" in line for line in refusal_of(dict(record, direction="weaker"), language="Python"))
    # a spec-unfaithful with no direction
    unfaithful = requirements_record()
    assert any("direction" in line for line in refusal_of(dict(unfaithful, direction="none")))
    # a kind from the other mode
    assert any("kind" in line for line in refusal_of(dict(record, kind="spec-unfaithful"), language="Python"))
    assert any("kind" in line for line in refusal_of(dict(unfaithful, kind="wait-without-predicate-loop")))


def test_no_host_path_and_no_clock():
    record = confirmed_code()
    assert refusal_of(record, language="Python") == []
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", json.dumps(record)), record
    host = copy.deepcopy(record)
    # built from parts so the literal host path never sits in this file (the leak check is right to refuse it)
    host["unit"]["path"] = "/" + "Users" + "/someone/tree/svc/worker.py"
    host["fingerprint"] = C.finding_fingerprint(host)
    host["shape"] = C.finding_shape(host)
    assert any("host path" in line for line in refusal_of(host, language="Python"))
    clock = confirmed_code()
    clock["witness"] = dict(clock["witness"], scope={"profile": "default", "at": "2026-12-10T11:22:00Z"})
    clock["shape"] = C.finding_shape(clock)
    assert any("wall-clock" in line for line in refusal_of(clock, language="Python", artefacts={"w1"}))
    # a field outside the set is refused too, and named as that rather than as a clock
    assert any("outside the closed set" in line for line in refusal_of(dict(confirmed_code(), checked_at="x")))


# --- §2.2 clause 3 and §2.3: the matrix, exhaustively ---------------------------------------------------------


def product() -> list[tuple[int, str, str, str, str]]:
    """Every tuple the page admits: 5 code rows x 3 bases + 2 requirements rows x 3 bases x 3 kind classes, per schema."""
    out = []
    for major in C.SCHEMA_MAJORS:
        for language in C.CODE_LANGUAGES:
            for basis in C.BASES:
                out.append((major, "code", basis, "catalogue", language))
        for language in C.REQUIREMENTS_LANGUAGES:
            for basis in C.BASES:
                for kind_cls in C.REQUIREMENTS_KIND_CLASSES:
                    out.append((major, "requirements", basis, kind_cls, language))
    return out


def test_the_matrix_is_total_and_disjoint(monkeypatch):
    tuples = product()
    assert len(tuples) == 66                                   # 2 x (15 code + 18 requirements)
    for schema_major, mode, basis, kind_cls, language in tuples:
        rows = C.rows_matching(schema_major, mode, basis, kind_cls, language)
        assert len(rows) == 1, (schema_major, mode, basis, kind_cls, language, [r.name for r in rows])
    # the planted deletion: the Lean `proposed` cell is what revision 2 did not have
    assert C.matrix_cell(2, "code", "proposed", "wait-without-predicate-loop", "Lean") == "unconfirmed"
    fewer = tuple(r for r in C._ROWS if r.name != "code-proposed")
    recorded = C._ROWS
    try:
        C._ROWS = fewer
        assert C.rows_matching(2, "code", "proposed", "catalogue", "Lean") == []
        with pytest.raises(LookupError):
            C.matrix_cell(2, "code", "proposed", "wait-without-predicate-loop", "Lean")
    finally:
        C._ROWS = recorded
    # the planted duplicate: a second `read` row makes a tuple match twice
    duplicate = C.MatrixRow("code-read-again", 2, "code", ("read",), C.CODE_KIND_CLASSES, C.CODE_LANGUAGES, "read")
    try:
        C._ROWS = recorded + (duplicate,)
        assert len(C.rows_matching(2, "code", "read", "catalogue", "Python")) == 2
        with pytest.raises(LookupError):
            C.matrix_cell(2, "code", "read", "wait-without-predicate-loop", "Python")
    finally:
        C._ROWS = recorded


def test_the_tla_row_cannot_read_as_reading_differs():
    """§2.3: a `reading-differs` tuple has one home on either language and is not the TLA+ `vocabulary-not-filled` cell."""
    assert C.matrix_cell(2, "requirements", "confirmed", "reading-differs", "TLA+") == "no-single-encoding"
    assert C.matrix_cell(2, "requirements", "confirmed", "consequence", "TLA+") == "vocabulary-not-filled"
    assert C.matrix_cell(2, "requirements", "confirmed", "reading-differs", "Alloy") == "no-single-encoding"


def test_locator_is_required_exactly_where_the_matrix_says():
    # a confirmed Python finding with no locator is a refusal, not a null
    record = confirmed_code()
    none = copy.deepcopy(record)
    none["locator"] = C.no_locator("read")
    none["shape"] = C.finding_shape(none)
    assert any("requires a locator" in line for line in refusal_of(none, language="Python"))
    # a confirmed Java finding with none is accepted, with `vocabulary-not-filled` printed
    java = confirmed_code(path="svc/Worker.java")
    java["locator"] = C.no_locator("vocabulary-not-filled")
    java["shape"] = C.finding_shape(java)
    assert not refusal_of(java)
    # a confirmed Lean finding is refused outright: the matrix's one `refused` cell
    lean = confirmed_code(path="Proofs/Basic.lean")
    lean["locator"] = C.no_locator("unconfirmed")
    lean["shape"] = C.finding_shape(lean)
    assert any("refuses this record" in line for line in refusal_of(lean))
    # a `basis: read` record with a locator object: its cell is `read`, so an object is refused there
    read = read_code()
    planted_read = dict(read, locator=record["locator"])
    planted_read["shape"] = C.finding_shape(planted_read)
    assert any("locator" in line for line in refusal_of(planted_read))
    # a `none` carrying another cell's reason
    borrowed = copy.deepcopy(java)
    borrowed["locator"] = C.no_locator("read")
    borrowed["shape"] = C.finding_shape(borrowed)
    assert any("another cell" in line for line in refusal_of(borrowed))
    # a schema 1 record with `none (read)`, and a schema 2 record with `none (pre-contract)`
    old = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="read",
                        locator=C.no_locator("read"), schema="1.0")
    assert any("another cell" in line for line in refusal_of(old))
    new = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="read",
                        locator=C.no_locator("pre-contract"), schema="2.0")
    assert any("another cell" in line for line in refusal_of(new))


def test_spec_unfaithful_requires_a_locator():
    record = requirements_record()
    planted = copy.deepcopy(record)
    planted["locator"] = C.no_locator("vocabulary-not-filled")
    planted["shape"] = C.finding_shape(planted)
    assert any("requires a locator" in line for line in refusal_of(planted))


def test_the_comparability_flag_is_absent_outside_its_one_kind():
    # present on a code-mode `sites` locator: refused
    code = confirmed_code()
    flagged = copy.deepcopy(code)
    flagged["locator"] = dict(code["locator"], **{"sites-comparable": "length-equal"})
    flagged["shape"] = C.finding_shape(flagged)
    assert any("sites-comparable" in line for line in refusal_of(flagged, language="Python"))
    # required on the one cell that requires it
    unfaithful = requirements_record()
    bare = copy.deepcopy(unfaithful)
    bare["locator"] = {k: v for k, v in unfaithful["locator"].items() if k != "sites-comparable"}
    bare["shape"] = C.finding_shape(bare)
    assert any("requires sites-comparable" in line for line in refusal_of(bare))
    # a `no-single-site` member carrying it is a key outside the member's set
    nss = C.mint_record(mode="requirements", kind="spec-unfaithful", unit=unfaithful["unit"], basis="confirmed",
                        direction="weaker", locator={"kind": "no-single-site", "probes": 3, "sites-comparable": "length-equal"},
                        witness=unfaithful["witness"], confirm_ref=unfaithful["confirm_ref"])
    assert any("outside this member" in line for line in refusal_of(nss))


def test_locator_and_operator_sites_share_one_enumeration():
    """§2.3a: the conjunct sites are enumerated by the mutator's rule — leftmost token, ordinal increasing.

    A second enumeration is what the page refuses, and the way to refuse it is that it disagrees on
    the same reference: ordering by a different key gives a different ordinal for at least one site,
    so a locator minted by it would address another conjunct.
    """
    predicate = "always (the first obligation holds) and (b) and (ccc)"
    sites = C.conjunct_spans(predicate)
    assert [n for n, _ in sites] == [1, 2, 3]
    assert sites[0][1].startswith("always")
    # a planted second enumeration, ordered by the number of tokens in the conjunct
    by_length = sorted(sites, key=lambda s: len(s[1].split()))
    assert [n for n, _ in by_length] != [1, 2, 3]
    assert [t for _, t in by_length] != [t for _, t in sites]


def test_sites_comparable_is_named_for_the_computation():
    assert C.sites_comparable("a and b", "c and d") == "length-equal"
    assert C.sites_comparable("a and b", "c") == "length-differs"
    assert len(C.conjunct_spans("always (a and b) and (c or d)")) == 2      # a nested `and` is not a top-level conjunct
    assert len(C.conjunct_spans("a implies b and c implies d")) == 2


# --- §2.1's locator union and §8's resolver over all three members --------------------------------------------


def test_locator_members_have_closed_key_sets():
    record = confirmed_code()
    borrowed = copy.deepcopy(record)
    borrowed["locator"] = {"kind": "no-single-site", "probes": 4, "path": [1]}
    borrowed["shape"] = C.finding_shape(borrowed)
    assert any("outside this member" in line for line in refusal_of(borrowed, language="Python", artefacts={"w1"}))
    nss = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="confirmed",
                        locator=C.no_single_site_locator(4),
                        witness={"artifact": "a", "digest": "w1", "scope": {}},
                        confirm_ref={"checker": "c", "scope": "s", "tree": "t"})
    assert not refusal_of(nss, language="Python", artefacts={"w1"})


def test_the_resolver_knows_all_three_members():
    record = confirmed_code()
    head = R.MappingHead(units={"svc/worker.py::Worker.run": {12, 13}},
                         sites={("svc/worker.py::Worker.run", (1, 2)): {12, 13}})
    assert C.resolve_locator(record, head) == C.Resolved(1, "site")
    nss = dict(record, locator=C.no_single_site_locator(9))
    assert C.resolve_locator(nss, head) == C.Resolved(2, "unit (no-single-site)")
    read = read_code()
    assert C.resolve_locator(read, head) == C.Resolved(2, "unit")
    assert C.resolve_locator(dict(record, unit={"path": "gone.py", "function": "x", "text_digest": "d"}), head).rung == 3


def test_no_single_site_has_a_computable_shape():
    record = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="confirmed",
                           locator=C.no_single_site_locator(4),
                           witness={"artifact": "a", "digest": "w1", "scope": {}},
                           confirm_ref={"checker": "c", "scope": "s", "tree": "t"})
    assert C.finding_shape(record) == C.finding_shape(record)
    other = dict(record, locator=C.no_single_site_locator(5))
    assert C.finding_shape(other) != C.finding_shape(record)            # probes is the member's only content
    sites = confirmed_code()
    assert C.finding_shape(dict(record, locator=sites["locator"])) != C.finding_shape(record)
    # `no-single-site:4` can never collide with a `sites` serialisation
    assert C.locator_component(C.no_single_site_locator(4)) == "no-single-site:4"


# --- §2.3b: the site rule is a node rule, the order is one order, the digest is one normalisation --------------


def test_code_mode_sites_are_one_enumeration():
    enc = encoded()
    keywords = [(s.ordinal, s.keyword) for s in enc.sites]
    assert keywords == [(1, "with"), (2, "first"), (3, "second"), (4, "type"), (5, "try"), (6, "work"),
                        (7, "except"), (8, "handle"), (9, "return")]
    # the decorators take no ordinal, the with header keeps its own, the comprehension is one site
    assert enc.decorator_groups == [["@", "staticmethod"], ["@", "functools", ".", "cache"]]
    assert [s.keyword for s in enc.sites].count("range") == 0
    # a second walk that sorts by line length disagrees with the canonical order on this fixture
    by_position = [(s.line, s.col) for s in enc.sites]
    by_length = sorted(by_position, key=lambda p: (len(enc.source.splitlines()[p[0] - 1]), p))
    assert by_position != by_length


def test_a_site_is_a_node_and_never_a_listed_form():
    """The two node types revision 2's fifteen-form list did not name: `type X = int` and `except* E as e`."""
    enc = encoded()
    kinds = {s.keyword: s for s in enc.sites}
    assert "type" in kinds and kinds["type"].node_type == "TypeAlias"
    assert "except" in kinds and kinds["except"].node_type == "ExceptHandler"
    # a literal fifteen-form list, implemented as revision 2 wrote it, leaves both without a site —
    # and every later ordinal moves, which is the failure the node rule exists to prevent
    listed = {"Expr", "Assign", "Return", "Raise", "Delete", "Assert", "Import"}
    without = [s for s in enc.sites if s.node_type not in listed]
    assert [s.ordinal for s in without] != [s.ordinal for s in enc.sites]


def test_span_digest_is_reformat_invariant():
    enc = encoded()
    src = FIXTURE.replace("            first = read()", "            first   =   read()   # a comment")
    src = src.replace("        with lock:", "        with   lock:").replace(
        "            second = write()", "            second = write()  ")
    other = encoded(source=src)
    assert [s.ordinal for s in other.sites] == [s.ordinal for s in enc.sites]
    assert C.span_digest(other, [1, 2, 3]) == C.span_digest(enc, [1, 2, 3])
    # a changed string quote style is a changed token — stated on the page, and pinned here
    single = FIXTURE.replace("            handle(e)", "            handle('e')")
    double = FIXTURE.replace("            handle(e)", '            handle("e")')
    assert C.text_digest(single, "Worker.run") != C.text_digest(double, "Worker.run")


def test_the_text_digest_is_the_span_normalisation_over_the_unit():
    base = C.text_digest(FIXTURE, "Worker.run")
    # a whitespace edit leaves the unit digest equal
    spaced = FIXTURE.replace("            first = read()", "            first    =    read()   ")
    assert C.text_digest(spaced, "Worker.run") == base
    # a quote-style edit inside the unit changes it (a comment does not)
    requoted = FIXTURE.replace("            handle(e)", "            handle('e')")
    assert C.text_digest(requoted, "Worker.run") != base
    assert C.text_digest(FIXTURE.replace("            handle(e)", "            handle(e)  # note"), "Worker.run") == base
    # a decorator added changes the unit's digest and no ordinal
    decorated = FIXTURE.replace("    @functools.cache\n", "    @functools.lru_cache\n    @functools.cache\n")
    enc_dec = C.encode(decorated, "Worker.run")
    assert [s.keyword for s in enc_dec.sites] == [s.keyword for s in encoded().sites]
    assert C.text_digest(decorated, "Worker.run") != base
    # a decorator added to a nested `def` inside the unit does the same: no ordinal, a new digest
    bare_nested = "def outer():\n    def inner():\n        pass\n    return inner\n"
    decorated_nested = "def outer():\n    @functools.cache\n    def inner():\n        pass\n    return inner\n"
    assert [s.keyword for s in C.encode(decorated_nested, "outer").sites] == \
        [s.keyword for s in C.encode(bare_nested, "outer").sites]
    assert C.text_digest(decorated_nested, "outer") != C.text_digest(bare_nested, "outer")
    # a module-level import split leaves every unit's digest equal while changing the file
    split = FIXTURE.replace("import os, sys", "import os\nimport sys")
    assert C.text_digest(split, "Worker.run") == base
    assert C.text_digest(split, "Worker.drain") == C.text_digest(FIXTURE, "Worker.drain")
    # a local import split inside the unit changes that unit's digest
    local = FIXTURE.replace("        type Alias = int", "        import json, os\n        type Alias = int")
    assert C.text_digest(local, "Worker.run") != base
    # two confirmations on one unit keep one text digest: the digest is a function of the unit and not of a slice
    assert C.text_digest(FIXTURE, "Worker.run") == C.text_digest(FIXTURE, "Worker.run")


def test_a_nested_def_is_one_population():
    """§9 item 2's closing test: the digest of a unit holding a nested `def`, each of its sites once.

    The unit's walk yields a nested body in place (§2.3b rule 5), so every site of the unit appears
    exactly once — no position twice — and the assembler's population is that list plus the
    decorator lists, which is what makes the digest recomputable from the enumeration alone.  A
    nested function addressed as its own unit is a *different* population, not a second count of
    this one: its sites sit inside this unit's list once and in its own list once, and the two
    lists are different units' encodings.
    """
    enc = encoded()
    positions = [(s.line, s.col) for s in enc.sites]
    assert len(positions) == len(set(positions))                     # each site once, never twice
    assert [s.ordinal for s in enc.sites] == list(range(1, len(enc.sites) + 1))
    groups = [tuple(t) for t in enc.site_tokens]
    assert len(groups) == len(enc.sites)
    # the assembler is exactly that list, once, plus the decorator lists once
    expected = C._assemble(list(enc.site_tokens) + enc.decorator_groups)
    assert C.unit_text(enc) == expected
    # a sibling unit's encoding is its own population, disjoint from this one's by position
    inner = encoded("Worker.drain")
    assert {(s.line, s.col) for s in inner.sites}.isdisjoint(set(positions))


def test_a_nested_def_inside_a_unit_appears_once_in_that_unit():
    source = "def outer():\n    a = 1\n    def inner():\n        b = 2\n    return inner\n"
    enc = C.encode(source, "outer")
    keywords = [s.keyword for s in enc.sites]
    assert keywords == ["a", "def", "b", "return"]                   # the nested body continues the sequence
    assert len(set((s.line, s.col) for s in enc.sites)) == 4
    inner = C.encode(source, "outer.inner")
    assert [s.keyword for s in inner.sites] == ["b"]
    # the outer unit's digest moves when the nested body moves, and the nested unit's does not
    edited = source.replace("        b = 2", "        b = 3")
    assert C.text_digest(edited, "outer") != C.text_digest(source, "outer")
    assert C.text_digest(edited, "outer.inner") != C.text_digest(source, "outer.inner")


def test_no_single_site_exists_in_code_mode():
    source = """def sync():
    def step1():
        touch(1)
    def step2():
        touch(2)
    def step3():
        touch(3)
    step1()
    step2()
    step3()
"""
    enc = C.encode(source, "sync")
    chain = (1, 2, 3, 4, 5, 6, 7, 8, 9)
    probe = C.drop_probe(enc, lambda kept: len(set(kept) & set(chain)) >= 3)   # any one drop leaves it reachable
    assert probe.path == []
    assert probe.refused is None
    loc = C.no_single_site_locator(probe.probes)
    assert loc == {"kind": "no-single-site", "probes": enc.probes}
    head = R.MappingHead(units={"m.py::sync": {1, 2}})
    record = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of("sync", source, path="m.py"), basis="confirmed",
                           locator=loc, witness={"artifact": "a", "digest": "w", "scope": {}},
                           confirm_ref={"checker": "c", "scope": "sync", "tree": "head"})
    assert C.resolve_locator(record, head) == C.Resolved(2, "unit (no-single-site)")


def test_the_must_confirm_fixture_names_both_statement_sites():
    enc = encoded()
    race = (2, 3)                                   # the two statements under one with header
    probe = C.drop_probe(enc, lambda kept: {2, 3} <= set(kept))
    assert probe.path == [2, 3]
    loc = C.sites_locator("svc/worker.py", probe.path, C.span_digest(enc, probe.path), probe.probes)
    record = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="confirmed", locator=loc,
                           witness={"artifact": "a", "digest": "w", "scope": {}},
                           confirm_ref={"checker": "c", "scope": "Worker.run", "tree": "head"})
    assert record["locator"]["path"] == [2, 3]
    assert 1 not in record["locator"]["path"]        # the with header keeps its own ordinal and is not the pair
    assert not refusal_of(record, language="Python", artefacts={"w"})
    # a locator naming one statement fails the fixture's own claim
    one = C.sites_locator("svc/worker.py", [2], C.span_digest(enc, [2]), enc.probes)
    assert C.finding_shape(dict(record, locator=one)) != C.finding_shape(record)


#: §5's clause-3 row is also the row a **round** takes, so its plants are driven through the producer:
#: one unit, two statement sites, so an ordinal of ``(99,)`` addresses no site of it and ``(1,)``'s
#: span is not ``(1, 2)``'s.
TWO_SITE = "def f(x):\n    a = read(x)\n    b = write(a)\n"


def test_locator_resolves_or_is_refused(tmp_path):
    enc = encoded()
    with pytest.raises(KeyError):
        C.encode(FIXTURE, "Worker.rebuild")                      # a unit that is not in this encoding
    # a real record, minted through the constructor, resolves against the encoding the record names
    record = confirmed_code(ordinals=(1, 2))
    assert not refusal_of(record, language="Python", artefacts={"w1"}, source=FIXTURE)
    # an ordinal that addresses no site of that encoding is refused.  `mint_record` mints it happily —
    # `shape` recomputes from whatever locator it is handed — so only resolution can refuse it.
    witness = {"artifact": "rounds/r1/witness.json", "digest": "w1", "scope": {"profile": "default"}}
    confirm_ref = {"checker": "confirm", "scope": "Worker.run", "tree": "head"}
    out_of_range = C.mint_record(
        mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="confirmed",
        locator=C.sites_locator("svc/worker.py", (1, 99), C.span_digest(enc, (1,)), enc.probes),
        witness=witness, confirm_ref=confirm_ref)
    assert any("does not resolve" in line
               for line in refusal_of(out_of_range, language="Python", artefacts={"w1"}, source=FIXTURE))
    # a span digest that is the digest of a different span is refused, recomputed rather than read —
    # the reviewer's "digest of no span": path (1,), digest the span of (1, 2)
    wrong_span = C.mint_record(
        mode="code", kind="wait-without-predicate-loop", unit=unit_of(), basis="confirmed",
        locator=C.sites_locator("svc/worker.py", (1,), C.span_digest(enc, (1, 2)), enc.probes),
        witness=witness, confirm_ref=confirm_ref)
    assert any("span digest does not match" in line
               for line in refusal_of(wrong_span, language="Python", artefacts={"w1"}, source=FIXTURE))
    # without the encoding the record alone cannot prove resolution; with it, the row can fail
    assert not refusal_of(wrong_span, language="Python", artefacts={"w1"})
    # a span digest of a different span is a different shape, and a planted one does not recompute
    planted = confirmed_code()
    planted["locator"] = dict(planted["locator"], span_digest="0" * 64)
    assert any("shape does not recompute" in line for line in refusal_of(planted, language="Python", artefacts={"w1"}))

    # --- and the same two records, on the path a round actually takes ------------------------------
    # A validator call is not a caller: clause 3 is a check only where the round holds the encoding,
    # and the round does — so the mapping of path → text is threaded into the producer, the renderer
    # and the store write, and the reviewer's two records are refused **at the write**.
    two = C.encode(TWO_SITE, "f")
    unit = {"path": "svc/two.py", "function": "f", "text_digest": C.text_digest(TWO_SITE, "f")}
    diff = R.Diff.of(["svc/two.py"], {"svc/two.py": [1, 2, 3]})
    head = R.MappingHead(units={"svc/two.py::f": {1, 2, 3}}, sites={("svc/two.py::f", (1,)): {2}})
    sources = {"svc/two.py": TWO_SITE}                       # the encoding this round holds
    for name, loc in {
        "ordinal-99": C.sites_locator("svc/two.py", (99,), C.span_digest(two, (1,)), two.probes),
        "wrong-span": C.sites_locator("svc/two.py", (1,), C.span_digest(two, (1, 2)), two.probes),
    }.items():
        planted_record = C.mint_record(
            mode="code", kind="wait-without-predicate-loop", unit=unit, basis="confirmed", locator=loc,
            witness=witness, confirm_ref={"checker": "confirm", "scope": "f", "tree": "head"})
        # (a) the round that holds no encoding writes it: this is the shape F1 named, and it is what a
        # revert of the threading restores — the producer and the store accept it and it is exported
        blind = S.Store(tmp_path / f"{name}-blind")
        report = RUN.Run(blind, "r1").produce_round([planted_record], diff=diff, head=head,
                                                   artefacts={"w1"})
        assert report.equations_hold() and len(blind.entries()) == 1
        assert len(blind.export_records("r1")) == 1
        # (b) the round that holds it refuses at the write — nothing stored, rendered or exported
        store = S.Store(tmp_path / name)
        with pytest.raises(S.Refused):
            RUN.Run(store, "r1").produce_round([planted_record], diff=diff, head=head,
                                              artefacts={"w1"}, sources=sources)
        assert store.entries() == {} and store.rounds() == []
        # (c) and the store refuses it at its own door, with the same evidence
        with pytest.raises(S.Refused):
            store.write(planted_record,
                        S.Sighting(round="r1", shape=planted_record["shape"],
                                   text_digest=unit["text_digest"], locator=loc),
                        sources=sources)
        assert store.entries() == {}
        # (d) an export cannot launder it back in either
        laundered = S.Store(tmp_path / f"{name}-laundered")
        laundered.write(planted_record, S.Sighting(round="r1", shape=planted_record["shape"],
                                                  text_digest=unit["text_digest"], locator=loc))
        with pytest.raises(S.Refused):
            laundered.export_records("r1", sources=sources)


# --- §2.2 clause 4 and 5: the witness, and the two digests recompute -------------------------------------------


def test_witness_is_an_instance_from_the_run():
    record = confirmed_code()
    prose = dict(record, witness="I saw the race in the logs")
    assert any("prose" in line for line in refusal_of(prose, language="Python"))
    assert any("do not contain" in line for line in refusal_of(record, language="Python", artefacts={"other"}))


def test_fingerprint_recomputes_from_its_tuple():
    record = confirmed_code()
    for planted in (
        C.sha256_hex(record["fingerprint"] + "L12"),                       # a line number in the tuple
        C.sha256_hex(record["fingerprint"] + record["witness"]["digest"]),  # the witness digest
        C.sha256_hex(record["fingerprint"] + "in-touched"),                 # the diff relation
    ):
        assert any("fingerprint does not recompute" in line
                   for line in refusal_of(dict(record, fingerprint=planted), language="Python", artefacts={"w1"}))


def test_a_decorator_changes_the_shape_not_the_fingerprint():
    base = confirmed_code()
    decorated = FIXTURE.replace("    @functools.cache\n", "    @functools.lru_cache\n")
    enc = C.encode(decorated, "Worker.run")
    after = C.mint_record(mode="code", kind=base["kind"],
                          unit=unit_of("Worker.run", decorated), basis="confirmed",
                          locator=C.sites_locator("svc/worker.py", tuple(base["locator"]["path"]),
                                                  C.span_digest(enc, tuple(base["locator"]["path"])), enc.probes),
                          witness=base["witness"], confirm_ref=base["confirm_ref"])
    assert after["fingerprint"] == base["fingerprint"]
    assert after["shape"] != base["shape"]


def test_two_units_with_the_same_text_are_two_findings():
    same_text = "def one():\n    value = 1\n\n\ndef two():\n    value = 1\n"
    a = C.mint_record(mode="code", kind="wait-without-predicate-loop",
                      unit={"path": "m.py", "function": "one", "text_digest": C.text_digest(same_text, "one")},
                      basis="read", locator=C.no_locator("read"))
    b = C.mint_record(mode="code", kind="wait-without-predicate-loop",
                      unit={"path": "m.py", "function": "two", "text_digest": C.text_digest(same_text, "two")},
                      basis="read", locator=C.no_locator("read"))
    assert a["unit"]["text_digest"] == b["unit"]["text_digest"]      # one sentence, two units
    assert a["fingerprint"] != b["fingerprint"]                      # and two findings
    # the unit key is in the shape as well as the fingerprint, so even the shape keeps them apart
    assert C.unit_key(a) in ("m.py::one",) and C.unit_key(b) == "m.py::two"


def test_one_finding_per_fingerprint_per_run():
    record = confirmed_code()
    assert C.check_one_per_fingerprint([record, dict(record)])[0].field == "fingerprint"
    assert C.check_one_per_fingerprint([record]) == []


def test_the_must_not_confirm_fixture_is_not_confirmed():
    """§6's must-not-confirm half, in the two pieces r2.5's A7 separated.

    The confirmer's own check not confirming on that body is a **producer** fact, named here and
    owned outside this contract.  The refusal this page owns is 2.2's clause 4: a `confirmed`
    record whose witness the round's stored artefacts do not contain is refused — and on the
    must-not-confirm body there is no such witness to hold.
    """
    without_lock = FIXTURE.replace("        with lock:\n            first = read()\n            second = write()",
                                   "        open_gate()\n        first = read()\n        second = write()")
    enc = C.encode(without_lock, "Worker.run")
    probe = C.drop_probe(enc, lambda kept: True)                     # no single site's removal removes a witness
    assert probe.path == []
    record = C.mint_record(mode="code", kind="wait-without-predicate-loop", unit=unit_of("Worker.run", without_lock),
                           basis="confirmed", locator=C.no_single_site_locator(probe.probes),
                           witness={"artifact": "rounds/r1/witness.json", "digest": "no-such-witness", "scope": {}},
                           confirm_ref={"checker": "confirm", "scope": "Worker.run", "tree": "head"})
    assert any("do not contain" in line for line in refusal_of(record, language="Python", artefacts={"w1"}))
    assert not refusal_of(record, language="Python", artefacts={"no-such-witness"})


# --- §9 item 4: the probe budget, read from its recording -----------------------------------------------------


def test_the_budget_is_below_the_thirty_statement_plant():
    """§5's probe row plants a 30-statement function; a budget of 30 would accept it, so the page's fixture needs < 30."""
    assert C.PROBE_BUDGET_RECORD["value"] == C.LOCATOR_PROBE_BUDGET
    assert C.PROBE_BUDGET_RECORD["value"] < 30
    measured = C.PROBE_BUDGET_RECORD["measurement"]
    assert measured["units"] > measured["over_budget_24"] > 0      # the distribution the constant sits beside
    assert measured["p95"] <= measured["p99"] <= measured["max"]
    assert measured["over_budget_24"] / measured["units"] < 0.10   # the ceiling costs less than a tenth of units


def test_a_slice_over_the_probe_budget_is_refused_not_truncated():
    """The expectation comes from the recording, not from the literal 24 (§9 item 4)."""
    budget = C.PROBE_BUDGET_RECORD["value"]
    over = "def big():\n" + "".join(f"    step{i}()\n" for i in range(budget + 1))
    enc = C.encode(over, "big")
    assert enc.probes == budget + 1
    record_shape = {"mode": "code", "kind": "wait-without-predicate-loop", "direction": "none",
                    "unit": {"path": "m.py", "function": "big"}}
    probe = C.drop_probe(enc, lambda kept: True, record=record_shape)
    assert probe.path == []
    assert probe.refused is not None
    assert probe.refused.field == "locator"
    assert "ceiling on unit size" in probe.refused.cause
    assert "solver" in probe.refused.cause                         # and it says it is not the solver's time
    # the ceiling case 2.3b states: a 30-statement function with one confirmed finding
    thirty = "def thirty():\n" + "".join(f"    step{i}()\n" for i in range(30))
    enc30 = C.encode(thirty, "thirty")
    assert enc30.probes >= 30 > budget
    assert C.drop_probe(enc30, lambda kept: True, record=record_shape).refused is not None
    # one site inside the budget is probed, never truncated
    under = "def small():\n" + "".join(f"    step{i}()\n" for i in range(budget))
    enc_under = C.encode(under, "small")
    assert enc_small_ok(enc_under, budget)


def enc_small_ok(enc: C.Encoding, budget: int) -> bool:
    probe = C.drop_probe(enc, lambda kept: True)
    assert probe.refused is None
    assert probe.probes == enc.probes == budget
    return probe.path == []


# ------------------------------------------------------------------- §1.5: two-process finding identity and the replay

PROBE_SCRIPT = r"""
import json, sys, tempfile
from pathlib import Path
from deixon_engine.findings import contract as C, report as R, run as RUN, store as S
src = "def f0():\n    pass\n\n\ndef f1():\n    pass\n\n\ndef f2():\n    pass\n\n\ndef f3():\n    pass\n\n\ndef f4():\n    pass\n\n\ndef f5():\n    pass\n"
records = [C.mint_record(mode="code", kind="wait-without-predicate-loop",
                         unit={"path": "m.py", "function": f"f{i}", "text_digest": C.text_digest(src, f"f{i}")},
                         basis="read", locator=C.no_locator("read")) for i in range(6)]
with tempfile.TemporaryDirectory() as d:
    store = S.Store(Path(d) / "store")
    report = RUN.Run(store, "r1").produce_round(records, diff=R.Diff.of([]), head=R.MappingHead(),
                                               language="Python")
    print(json.dumps({
        "records": store.round_record("r1")["records"],
        "export": [r["fingerprint"] for r in store.export_records("r1")],
        "render": report.render(),
    }, sort_keys=True))
"""


def _findings_run(seed: int) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": str(seed)}
    engine_src = os.environ.get("DX_FINDINGS_SRC") or str(Path(C.__file__).resolve().parents[2])
    env["PYTHONPATH"] = engine_src
    proc = subprocess.run([sys.executable, "-c", PROBE_SCRIPT], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=300)
    assert proc.returncode == 0, f"PYTHONHASHSEED={seed} failed:\n{proc.stderr[-2000:]}"
    return json.loads(proc.stdout)


def test_finding_ids_and_order_are_the_same_in_two_processes():
    """The same tree in two interpreters gives identical slice ids, finding ids and rendered rows."""
    first = _findings_run(0)
    assert first["records"] and first["export"] and first["render"]
    for seed in (1, 2):
        assert _findings_run(seed) == first, f"PYTHONHASHSEED={seed} changes the finding ids or their order"


# ------------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "finding-id-sorted-by-set-iteration": (
        "findings/report.py",
        '                            "records": sorted(by_fp)})\n',
        '                            "records": list(set(by_fp))})  # mutation: finding ids sorted by set iteration\n',
        "test_finding_ids_and_order_are_the_same_in_two_processes",
    ),
    "a-clock-read-into-the-record": (
        "findings/contract.py",
        '    record["fingerprint"] = finding_fingerprint(record)\n'
        '    record["shape"] = finding_shape(record)\n'
        '    return record\n',
        '    if isinstance(record.get("witness"), dict):  # mutation: a clock read into the record\n'
        '        import time\n'
        '        record["witness"] = dict(record["witness"], scope={**record["witness"].get("scope", {}),\n'
        '                                   "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})\n'
        '    record["fingerprint"] = finding_fingerprint(record)\n'
        '    record["shape"] = finding_shape(record)\n'
        '    return record\n',
        "test_no_host_path_and_no_clock",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"finding-id-sorted-by-set-iteration", "a-clock-read-into-the-record"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    env["DX_FINDINGS_SRC"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
