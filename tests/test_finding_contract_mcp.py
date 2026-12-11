"""The finding contract on the MCP surface: a finding the tool reports is the contract's record, and a ruling
is the contract's disposition line.

The engine enforces the contract in ``findings/``: §2.1's record, §2.2's eight clauses, §2.3's matrix and
locator vocabulary, §2.5's store and append-only disposition log, §2.7's report and its six equations. A
contract wired into the module that *writes* findings and not into the tools users call is a contract no user
meets, so every test here drives the tool and asserts the refusal is the contract's own sentence.

Both directions, per Rule 2 and design §5: each fault is planted and refused, and then removed and the same
call accepted — a refusal nobody saw fire, and a gate nobody saw open, are both assumed.
"""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.findings import contract as C
from deixon_engine.mcp import server as SY
from deixon_engine.refine.begin import note_stateless

#: A unit with a clause header and two statements: sites 1 (the ``with`` header), 2 and 3.
SOURCE = '''import threading

LOCK = threading.Lock()
BALANCE = {"amount": 0}


def withdraw(amount):
    with LOCK:
        BALANCE["amount"] += amount
        print(BALANCE["amount"])
'''

KIND = "db-read-modify-write"
WITNESS = {"artifact": "witness/w.bin", "digest": "a" * 64, "scope": "threads=2"}
CONFIRM = {"checker": "confirm_counterexample", "scope": "threads=2", "tree": "head"}


@pytest.fixture(scope="module")
def tools():
    return SY.build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "tree"
    (root / "witness").mkdir(parents=True)
    (root / "shop.py").write_text(SOURCE)
    note_stateless(root, "the contract tests file findings outside a run")
    return root


def _encoding(root: Path):
    return C.encode((root / "shop.py").read_text(), "withdraw")


def _locator(root: Path, ordinals=(2, 3), probes=None) -> dict:
    enc = _encoding(root)
    return {"kind": "sites", "path": list(ordinals),
            "span_digest": C.span_digest(enc, list(ordinals)),
            "probes": enc.probes if probes is None else probes}


def _report(tools, root: Path, **overrides) -> dict:
    """One code-mode contract finding, with only the named field changed by the caller."""
    arguments = dict(root=str(root), mode="code", unit={"path": "shop.py", "function": "withdraw"},
                     basis="confirmed", catalogue=KIND, locator=_locator(root), witness=WITNESS,
                     confirm_ref=CONFIRM, title="a lost update in withdraw", round="r1")
    arguments.update(overrides)
    return tools["report_finding"].fn(**arguments)


# --------------------------------------------------------------- a finding that meets the contract


def test_a_finding_that_meets_the_contract_is_accepted(tools, tree):
    out = _report(tools, tree)
    assert "refused" not in out, out
    record = out["record"]
    assert out["contract"] == C.SCHEMA == record["schema"]
    # the identity is the contract's function's, recomputed from the record and not trusted from the reply
    assert record["fingerprint"] == C.finding_fingerprint(record)
    assert record["shape"] == C.finding_shape(record)
    assert record["unit"]["text_digest"] == C.text_digest(SOURCE, "withdraw")
    # the store holds it, keyed by that fingerprint, with one sighting
    entry = json.loads((tree / ".deixon" / "findings" / "entries" /
                        f"{record['fingerprint']}.json").read_text())
    assert entry["record"] == record
    assert len(entry["sightings"]) == 1
    assert out["sighting"]["round"] == "r1"
    # a filing is not a report over a change: a subject that resolves is `outside`, never `unknown`
    assert out["sighting"]["relation"] == "outside"
    assert out["sighting"]["address"] == "site"


def test_the_title_is_a_rendering_input_and_never_enters_the_record(tools, tree):
    out = _report(tools, tree, title="a lost update in withdraw")
    assert out["title"] == "a lost update in withdraw"
    assert "title" not in out["record"], "§2.6 refuses a title in the record; it stays a rendering input"
    # and a record that carries one is refused, which is the mechanism behind that sentence
    planted = dict(out["record"], title="planted")
    assert [r.field for r in C.validate(planted)] == ["title"]


def test_a_requirements_finding_carries_its_predicate_and_the_one_cell_that_needs_the_flag(tools, tree):
    out = _report(tools, tree, mode="requirements", unit={"req": "REQ-1"}, catalogue="",
                  kind="spec-unfaithful", basis="proposed", direction="weaker",
                  predicate="qty >= 0 and sold >= 0", confirm_ref=None, witness=None,
                  locator={"kind": "sites", "path": [1], "span_digest": "b" * 64, "probes": 2,
                           "sites-comparable": "length-equal"})
    assert "refused" not in out, out
    assert out["record"]["unit"]["text_digest"] == C.requirements_text_digest("qty >= 0 and sold >= 0")
    # the same record without the flag is refused: that is the one cell that requires sites-comparable
    again = _report(tools, tree, mode="requirements", unit={"req": "REQ-2"}, catalogue="",
                    kind="spec-unfaithful", basis="proposed", direction="weaker",
                    predicate="qty >= 0", confirm_ref=None, witness=None,
                    locator={"kind": "sites", "path": [1], "span_digest": "b" * 64, "probes": 2})
    assert "this is the one cell that requires sites-comparable" in again["reason"]


def test_the_legacy_record_path_still_writes_the_0_6_0_record(tools, tree):
    """No contract field: the call is the 0.6.0 one, unchanged, and its reply says it is not the contract's."""
    out = tools["report_finding"].fn(root=str(tree), title="older", status="model-level finding",
                                     subject="S", property="P", catalogue="data-consistency")
    assert "index" in out and "contract" not in out, out
    assert (tree / ".deixon" / "findings.jsonl").exists()
    assert not (tree / ".deixon" / "findings").exists(), "the 0.6.0 path must not create the contract's store"


# --------------------------------------------------------------- the sealed pre-run record


def test_a_finding_without_the_sealed_pre_run_record_is_refused(tools, tree, monkeypatch):
    def missing():
        raise FileNotFoundError("probe-budget.yaml")
    monkeypatch.setattr(SY.FC, "sealed_probe_budget", missing)
    out = _report(tools, tree)
    assert out["refused"] == "FindingContractRefused"
    assert "sealed pre-run record" in out["reason"] and "refuses rather than truncates" in out["reason"]
    assert not (tree / ".deixon" / "findings" / "entries").exists(), "nothing is recorded without the record"
    # the reversal: the record present again, the same call accepted
    monkeypatch.undo()
    assert "refused" not in _report(tools, tree)


# --------------------------------------------------------------- a wrong subject


def test_a_locator_whose_ordinal_does_not_resolve_is_refused_with_the_contracts_reason(tools, tree):
    out = _report(tools, tree, locator={**_locator(tree, ordinals=(2, 3)), "path": [99]})
    assert out["refused"] == "FindingContractRefused"
    assert "a locator whose ordinal does not resolve: [99]" in out["reason"]
    assert "field=locator" in out["reason"], "the refusal line carries the field that failed (§2.2)"
    # the reversal: the real ordinals accepted
    assert "refused" not in _report(tools, tree, locator=_locator(tree, ordinals=(2, 3)))


def test_a_locator_whose_span_digest_is_another_spans_is_refused(tools, tree):
    other = _locator(tree, ordinals=(2,))
    out = _report(tools, tree, locator={**_locator(tree, ordinals=(2, 3)), "span_digest": other["span_digest"]})
    assert "a locator whose span digest does not match the span it names" in out["reason"]
    assert "refused" not in _report(tools, tree, locator=_locator(tree, ordinals=(2, 3)))


def test_a_unit_that_is_not_in_the_tree_is_refused(tools, tree):
    out = _report(tools, tree, unit={"path": "shop.py", "function": "deposit"})
    assert out["refused"] == "FindingContractRefused"
    assert "the unit is not in this tree's source" in out["reason"]
    missing_file = _report(tools, tree, unit={"path": "gone.py", "function": "withdraw"})
    assert "the unit's source cannot be read" in missing_file["reason"]


def test_a_language_with_no_matrix_row_is_refused_not_crashed(tools, tree):
    """§2.3's matrix is a function of five keys; a path outside §6's rows has no cell, and a crash is not a refusal."""
    (tree / "app.rb").write_text("def withdraw(amount):\n    first = amount\n    second = first\n")
    out = _report(tools, tree, unit={"path": "app.rb", "function": "withdraw"}, basis="proposed",
                  witness=None, confirm_ref=None, locator={"kind": "none", "reason": "unconfirmed"})
    assert out["refused"] == "FindingContractRefused"
    assert "no §6 language row" in out["reason"]
    # the reversal: a path §6 has a row for is accepted with the same record shape
    accepted = _report(tools, tree, basis="proposed", witness=None, confirm_ref=None,
                       locator={"kind": "none", "reason": "unconfirmed"})
    assert "refused" not in accepted, accepted


# --------------------------------------------------------------- a count without its denominator


def test_a_count_over_its_denominator_is_refused_with_the_budgets_own_sentence(tools, tree):
    budget = C.LOCATOR_PROBE_BUDGET
    out = _report(tools, tree, locator=_locator(tree, probes=budget + 1))
    assert out["refused"] == "FindingContractRefused"
    assert C.probe_cause(budget + 1, budget) in out["reason"]
    # the reversal: a count at its ceiling is a legal count, and the same call is accepted
    assert "refused" not in _report(tools, tree, locator=_locator(tree, probes=budget))


def test_a_confirmed_finding_without_a_locator_is_refused_and_a_reading_carries_none(tools, tree):
    out = _report(tools, tree, locator=None)
    assert out["refused"] == "FindingContractRefused"
    assert "the locator is missing" in out["reason"] and "'required' cell" in out["reason"]
    # the reversal: §2.3 gives a reading none (read), and that cell accepts it
    reading = _report(tools, tree, basis="read", locator=None, witness=None, confirm_ref=None, round="r2")
    assert "refused" not in reading, reading
    assert reading["record"]["locator"] == {"kind": "none", "reason": "read"}


def test_the_contract_helpers_refuse_their_own_faults(tools, tree, monkeypatch):
    """GOVERNANCE.md Rule 2: each helper's refusal is driven by a test, not only reached through the tool."""
    def missing():
        raise FileNotFoundError("probe-budget.yaml")
    monkeypatch.setattr(SY.FC, "sealed_probe_budget", missing)
    with pytest.raises(SY.FindingContractRefused):
        SY._sealed_probe_budget()
    monkeypatch.undo()
    with pytest.raises(SY.FindingContractRefused):
        SY._require_contract_arguments("code", {"path": "shop.py", "function": "withdraw"}, None)
    with pytest.raises(SY.FindingContractRefused):
        SY._contract_unit(tree, "code", {"path": "shop.py", "function": "deposit"}, None)
    with pytest.raises(SY.FindingContractRefused):
        SY._contract_record(tree, mode="code", kind="", unit={"path": "shop.py", "function": "withdraw"},
                            basis="read", predicate=None, direction="none", witness=None, locator=None,
                            confirm_ref=None)
    empty = SY._contract_review_block(str(tree), str(tree))
    assert empty["stored"] is False and empty["note"], "no store is an empty block, never a claim that it is clean"
    store = SY._contract_store(tree)
    store.record_round({"round": "r1"})                       # a round with no handed-in count
    assert "refused" not in _report(tools, tree, round="r1")
    with pytest.raises(SY.FindingContractRefused):
        SY._contract_review_block(str(tree), str(tree))


# --------------------------------------------------------------- the disposition log


def _filed(tools, tree, **overrides) -> dict:
    out = _report(tools, tree, **overrides)
    assert "refused" not in out, out
    return out


def test_record_disposition_writes_one_append_only_line(tools, tree):
    filed = _filed(tools, tree)
    out = tools["record_disposition"].fn(root=str(tree), fingerprint=filed["fingerprint"],
                                         disposition="fixed", who="Robin", round="r2",
                                         reason="the lock now covers both statements")
    assert out["status"] == "recorded", out
    assert out["line"]["schema"] == C.SCHEMA and out["line"]["fingerprint"] == filed["fingerprint"]
    assert out["effective"]["disposition"] == "fixed"
    lines = (tree / ".deixon" / "findings" / "dispositions.jsonl").read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["who"] == "Robin"


def test_record_disposition_refuses_a_machine_writer_a_second_line_and_an_unknown_fingerprint(tools, tree):
    filed = _filed(tools, tree)
    first = tools["record_disposition"].fn(root=str(tree), fingerprint=filed["fingerprint"],
                                           disposition="fixed", who="Robin", round="r2", reason="fixed")
    assert first["status"] == "recorded"
    machine = tools["record_disposition"].fn(root=str(tree), fingerprint=filed["fingerprint"],
                                             disposition="fixed", who="producer", round="r2", reason="x")
    assert machine["refused"] == "DispositionRefused" and "is not one" in machine["reason"]
    second = tools["record_disposition"].fn(root=str(tree), fingerprint=filed["fingerprint"],
                                            disposition="owner-ruled", who="Robin", round="r3", reason="changed")
    assert second["refused"] == "DispositionRefused" and "without supersedes" in second["reason"]
    unknown = tools["record_disposition"].fn(root=str(tree), fingerprint="0" * 64, disposition="fixed",
                                             who="Robin", round="r2", reason="x")
    assert unknown["refused"] == "DispositionRefused"
    assert "no recorded finding has fingerprint" in unknown["reason"]
    # the reversal: a second line that names the line it replaces is the append-only way to change one's mind
    third = tools["record_disposition"].fn(root=str(tree), fingerprint=filed["fingerprint"],
                                           disposition="owner-ruled", who="Robin", round="r3",
                                           reason="changed", supersedes=first["line"]["id"])
    assert third["status"] == "recorded"
    assert third["effective"]["disposition"] == "owner-ruled"
    # exactly two lines are on disk: the refused writes left nothing behind
    assert len((tree / ".deixon" / "findings" / "dispositions.jsonl").read_text().splitlines()) == 2


def test_record_disposition_refuses_where_no_store_holds_the_finding(tools, tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    note_stateless(root, "no finding is filed here")
    out = tools["record_disposition"].fn(root=str(root), fingerprint="a" * 64, disposition="fixed",
                                         who="Robin", round="r1", reason="x")
    assert out["refused"] == "DispositionRefused" and "no finding contract store is here" in out["reason"]


# --------------------------------------------------------------- review_diff's report block


def _base_of(tree: Path, tmp_path: Path) -> Path:
    """The tree as it stood before this round's change: the same files, none of the state."""
    base = tmp_path / "base"
    if not base.exists():
        shutil.copytree(tree, base, ignore=shutil.ignore_patterns(".deixon"))
    return base


def test_review_diff_renders_the_six_equations_for_a_stored_round(tools, tree, tmp_path):
    base = _base_of(tree, tmp_path)
    _filed(tools, tree)                                      # one finding at r1, under the head tree
    block = SY._contract_review_block(str(base), str(tree))
    assert block["stored"] is True and block["round"] == "r1"
    assert [e["name"] for e in block["equations"]] == ["E1", "E1b", "E2", "E3", "E3b", "E4"]
    assert all(e["ok"] for e in block["equations"]), block["equations"]
    assert block["previous_handed_in"] == 0
    # the renderer records the denominator it printed, so the next round has one to read
    recorded = json.loads((tree / ".deixon" / "findings" / "rounds" / "r1.json").read_text())
    assert recorded["handed_in"] == 1 and len(recorded["records"]) == 1


def test_review_diff_refuses_a_round_that_carries_no_denominator(tools, tree, tmp_path):
    base = _base_of(tree, tmp_path)
    _filed(tools, tree)
    rounds = tree / ".deixon" / "findings" / "rounds"
    rounds.mkdir(parents=True, exist_ok=True)
    (rounds / "r1.json").write_text(json.dumps({"round": "r1"}))     # the count without its denominator
    with pytest.raises(SY.FindingContractRefused) as refused:
        SY._contract_review_block(str(base), str(tree))
    assert "no handed-in count" in str(refused.value) and "E2's denominator" in str(refused.value)
    # the reversal: the same round with its count renders and closes
    (rounds / "r1.json").write_text(json.dumps({"round": "r1", "handed_in": 1, "records": []}))
    block = SY._contract_review_block(str(base), str(tree))
    assert block["stored"] is True and all(e["ok"] for e in block["equations"])


def test_review_diff_attaches_the_block_and_passes_its_refusal_through(tools, tree, tmp_path, monkeypatch):
    """The tool's own path: the review's checkers are stubbed, its findings block is not."""
    base = _base_of(tree, tmp_path)
    note_stateless(base, "the review tests stub the checkers")
    monkeypatch.setattr("deixon_engine.review.diff.review",
                        lambda *a, **k: {"touched": {"symbols": []}, "restores": [], "breaks": [],
                                         "modules": [], "clients": []})
    monkeypatch.setattr("deixon_engine.review.report.record_review", lambda root, out: {"id": "review-1"})
    out = tools["review_diff"].fn(base_root=str(base), head_root=str(tree), service="shop")
    assert out["findings"]["stored"] is False, "no finding was filed in this tree"
    assert "not a claim that the change is clean" in out["findings"]["note"]
    # a round without its denominator refuses the whole call: the report it would carry cannot balance
    rounds = tree / ".deixon" / "findings" / "rounds"
    rounds.mkdir(parents=True, exist_ok=True)
    (rounds / "r1.json").write_text(json.dumps({"round": "r1"}))
    _filed(tools, tree)
    refused = tools["review_diff"].fn(base_root=str(base), head_root=str(tree), service="shop")
    assert refused["refused"] == "FindingContractRefused" and "no handed-in count" in refused["reason"]
