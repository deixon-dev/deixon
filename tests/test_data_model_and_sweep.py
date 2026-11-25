"""The data-model check (layer 2), the policy budget, the first-look report and the sweep."""

import datetime as dt
import json
from policy_helper import person_chose  # a weaker setting the person chose
import shutil
from pathlib import Path

import pytest

from deixon_engine.datamodel.model import check_data_model, generate
from deixon_engine.datamodel.schema import parse_ddl, read_schema
from deixon_engine.errors import Refusal
from deixon_engine.index.python import build_index
from deixon_engine.repro import FindingLog, Reproduction
from deixon_engine.survey.policy import Policy, PolicyError, load_policy
from deixon_engine.survey.report import first_look, next_sweep, record_examined

FIX = Path(__file__).resolve().parent / "fixtures"
HAND = json.loads((FIX / "shop" / "CENSUS_HAND_COUNT.json").read_text())["_data_model"]


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new))


# ---------------------------------------------------------------- data model

def test_schema_reader_reads_constraints_with_sources(shop):
    s = read_schema(build_index(shop))
    assert list(s.tables) == ["orders", "payments", "refunds", "stock"]
    assert s.tables["payments"].columns["order_id"].references == ("orders", "id")
    assert s.tables["orders"].columns["status"].check_in == ["new", "paid", "rejected", "reserved"]
    assert s.tables["refunds"].uniques == [("payment_id",)]
    assert s.resolve("shop/db.py#refunds.uq_payment_id") and s.resolve("shop/db.py#orders.status")
    assert not s.resolve("shop/db.py#refunds.uq_amount") and not s.resolve("elsewhere.py#refunds.payment_id")
    t = parse_ddl("CREATE TABLE a (id INT PRIMARY KEY, b_id INT, FOREIGN KEY (b_id) REFERENCES b(id) "
                  "ON DELETE CASCADE)", "x.sql")[0]
    assert t.columns["b_id"].references == ("b", "id") and t.columns["b_id"].on_delete == "cascade"


def test_data_model_finds_the_planted_defects_and_every_fact_cites_a_source(shop):
    r = check_data_model(build_index(shop))
    kinds = sorted(f.kind for f in r.findings)
    assert kinds == ["cardinality assumption", "dangling reference", "schema-code contradiction"]
    assert len(HAND["dangling_reference_candidates"]) == 1 and len(HAND["unenforced_lone_assumptions"]) == 1
    assert len(HAND["schema_code_contradictions"]) == 1
    assert r.facts == {"uq_refunds_payment_id": "shop/db.py#refunds.uq_payment_id"}
    assert r.unresolved_sources == []
    dangling = next(f for f in r.findings if f.kind == "dangling reference")
    assert "purge_payment" in dangling.detail and dangling.counterexample      # Alloy produced an instance


@pytest.mark.parametrize("fix, gone", [
    (("shop/db.py", "payment_id INTEGER NOT NULL, amount", "payment_id INTEGER NOT NULL REFERENCES payments(id) ON DELETE CASCADE, amount"),
     "dangling reference"),
    (("shop/db.py", "                       amount INTEGER NOT NULL);",
      "                       amount INTEGER NOT NULL, UNIQUE (order_id));"), "cardinality assumption"),
    (("shop/db.py", "order_id INTEGER NOT NULL REFERENCES orders(id)", "order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id)"),
     "cardinality assumption"),
    (("shop/db.py", "'rejected', 'paid')", "'rejected', 'paid', 'cancelled')"), "schema-code contradiction"),
])
def test_repairing_each_defect_removes_exactly_its_finding(shop, fix, gone):
    path, old, new = fix
    _edit(shop / path, old, new)
    kinds = sorted(f.kind for f in check_data_model(build_index(shop)).findings)
    assert gone not in kinds and len(kinds) == 2


def test_data_model_generation_is_deterministic_and_refuses_without_a_schema(shop, tmp_path):
    ix = build_index(shop)
    assert generate(ix).text == generate(build_index(shop)).text
    empty = tmp_path / "empty"
    (empty / "pkg").mkdir(parents=True)
    (empty / "pkg" / "__init__.py").write_text("X = 1\n")
    with pytest.raises(Refusal):
        generate(build_index(empty))


# ---------------------------------------------------------------- policy

def test_policy_defaults_and_refusals(shop):
    assert load_policy(shop) == Policy()
    p = shop / ".deixon" / "policy.yaml"
    p.write_text("first_look:\n  depth_slices: 1\n  checker_seconds: 60\nsweep:\n  every_days: 7\n")
    person_chose(shop)
    assert load_policy(shop) == Policy(depth_slices=1, checker_seconds=60, every_days=7)
    p.write_text("first_look:\n  depth_slice: 1\n")
    with pytest.raises(PolicyError):
        load_policy(shop)
    p.write_text("first_look:\n  depth_slices: lots\n")
    with pytest.raises(PolicyError):
        load_policy(shop)
    p.write_text("budget:\n  x: 1\n")
    with pytest.raises(PolicyError):
        load_policy(shop)


# ---------------------------------------------------------------- first look

def test_first_look_has_four_sections_in_order_within_its_budget(shop):
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    assert list(r["sections"]) == ["1_bugs", "2_model_level_findings", "3_structural_weaknesses", "4_coverage_map",
                                   "4_coverage_summary"]
    assert r["sections"]["4_coverage_summary"]["unparsed"] == 0 == r["depth"]["parse"]["unparsed"]
    checked = r["depth"]["checked"]
    assert [c["bundle"] for c in checked] == [["shop.inventory"]]            # one slice, as budgeted
    assert r["depth"]["not_reached_within_budget"]                          # and it says what it skipped
    assert any(o["module"] == "shop.payments" for o in r["depth"]["owed"])  # top-ranked, but no spec yet
    ml = r["sections"]["2_model_level_findings"]
    assert len(ml) == 1 and ml[0]["violated"] == "NoOversell" and "abstraction artefact" in ml[0]["label"]
    assert r["sections"]["1_bugs"] == []
    weak = r["sections"]["3_structural_weaknesses"]
    assert weak["census"]["counts"]["import_cycles"] == 1 and len(weak["data_model"]["findings"]) == 3
    cov = r["sections"]["4_coverage_map"]
    present = [m for row in cov if row["state"] != "not in this clone" for m in row["members"]]
    assert sorted(present) == sorted(build_index(shop).modules) and len(present) == len(set(present))
    assert "deployment model prod is unconfirmed" in r["approvals_open"]


def test_first_look_with_no_checker_budget_checks_nothing(shop):
    r = first_look(shop, "shop", policy=Policy(depth_slices=3, checker_seconds=0))
    assert all("refused" not in c for c in r["depth"]["checked"]) and not r["depth"]["checked"]
    assert any("budget spent" in n for n in r["depth"]["not_reached_within_budget"])


def test_a_reproduced_bug_moves_from_model_level_to_bugs(shop):
    log = FindingLog(shop)
    log.record_reproduction(Reproduction("r1", "Inventory", "NoOversell", [], 2, 5, ["x"] * 5, None, True))
    log.report(title="oversell with two copies", status="bug", subject="Inventory", property="NoOversell",
               catalogue="lost update", reproduction_id="r1")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1))
    assert [b["title"] for b in r["sections"]["1_bugs"]] == ["oversell with two copies"]
    assert r["sections"]["2_model_level_findings"] == []



def test_a_deterministic_defect_also_leaves_model_level_and_is_listed_with_the_bugs(shop):
    log = FindingLog(shop)
    log.record_reproduction(Reproduction("d1", "Inventory", "NoOversell", [], 2, 5, ["x"] * 5, "fails serially too",
                                         False, deterministic=True))
    log.report(title="oversell in every order", status="deterministic defect", subject="Inventory",
               property="NoOversell", catalogue="lost update", reproduction_id="d1")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1))
    assert [(b["title"], b["label"]) for b in r["sections"]["1_bugs"]] == [
        ("oversell in every order", "deterministic defect: fails without any interleaving")]
    assert r["sections"]["2_model_level_findings"] == []


# ---------------------------------------------------------------- sweep

def test_sweep_walks_down_the_ranking_and_skips_recent_modules(shop):
    day = dt.date(2026, 10, 4)
    pol = Policy(every_days=14, modules_per_sweep=2)
    first = next_sweep(shop, today=day, policy=pol)
    assert len(first) == 2 and all(d["why"] == "never examined" for d in first)
    record_examined(shop, [d["module"] for d in first], on=day)
    second = next_sweep(shop, today=day + dt.timedelta(days=1), policy=pol)
    assert not {d["module"] for d in second} & {d["module"] for d in first}
    record_examined(shop, [m for m in build_index(shop).modules], on=day)
    assert next_sweep(shop, today=day + dt.timedelta(days=13), policy=pol) == []
    due = next_sweep(shop, today=day + dt.timedelta(days=14), policy=pol)
    assert [d["module"] for d in due] == [d["module"] for d in first] and due[0]["why"] == "14 days ago"


def test_an_enforced_reference_without_on_delete_refuses_the_code_delete_path(shop):
    """REFERENCES with no ON DELETE: refunds no longer dangle, but purge_payment is refused."""
    _edit(shop / "shop/db.py", "payment_id INTEGER NOT NULL, amount", "payment_id INTEGER NOT NULL REFERENCES payments(id), amount")
    fs = check_data_model(build_index(shop)).findings
    refused = [f for f in fs if f.kind == "delete refused by a reference"]
    assert len(refused) == 1 and "purge_payment" in refused[0].detail
    assert "dangling reference" not in {f.kind for f in fs}


def test_a_delete_trigger_counts_as_an_on_delete_rule(shop):
    """A BEFORE DELETE trigger nulls the referencing column."""
    _edit(shop / "shop/db.py", "payment_id INTEGER NOT NULL, amount", "payment_id INTEGER REFERENCES payments(id), amount")
    (shop / "schema_extra.sql").write_text(
        "CREATE FUNCTION unlink_refunds() RETURNS trigger LANGUAGE plpgsql AS $$\nBEGIN\n"
        "    UPDATE refunds SET payment_id = NULL WHERE payment_id = OLD.id;\n    RETURN OLD;\nEND;\n$$;\n"
        "CREATE TRIGGER unlink_refunds_on_delete BEFORE DELETE ON payments\n"
        "    FOR EACH ROW EXECUTE PROCEDURE unlink_refunds();\n")
    s = read_schema(build_index(shop))
    assert s.tables["refunds"].columns["payment_id"].on_delete == "set null (trigger unlink_refunds_on_delete)"
    assert "delete refused by a reference" not in {f.kind for f in check_data_model(build_index(shop)).findings}


# ---------------------------------------------------------------- PostgreSQL-shaped schemas

@pytest.fixture
def pgq(tmp_path) -> Path:
    dest = tmp_path / "pgqueue"
    shutil.copytree(FIX / "pgqueue", dest)
    return dest


def test_postgres_schema_features_are_read(pgq):
    s = read_schema(build_index(pgq))
    assert list(s.tables) == ["q_audit", "q_events", "q_jobs", "q_schedules"]   # the dropped legacy table is gone
    assert s.tables["q_jobs"].source == "q/sql/schema.sql"                    # the schema wins over the migration
    assert s.tables["q_jobs"].columns["status"].check_in == ["doing", "done", "todo"]    # the enum type
    assert s.tables["q_jobs"].partial_uniques == [("q_jobs_queueing_lock_idx", ("queueing_lock",), "status = 'todo'")]
    assert s.tables["q_events"].columns["job_id"].references == ("q_jobs", "id")        # REFERENCES with no column
    assert s.tables["q_schedules"].uniques == [("job_id",)]                   # CONSTRAINT name UNIQUE (...)
    assert s.tables["q_schedules"].columns["job_id"].on_delete == "set null (trigger q_unlink_schedules_on_delete)"


def test_named_queries_reach_the_code_index(pgq):
    ix = build_index(pgq)
    assert ("q_jobs.*", "delete") in {(s.target, s.note) for s in ix.of("sql-write")}
    assert sorted((s.target, s.note) for s in ix.of("lone-read")) == [
        ("q_jobs", "id"), ("q_jobs", "queueing_lock|status=todo")]


def test_a_read_the_partial_index_enforces_holds_and_one_it_does_not_is_found(pgq):
    r = check_data_model(build_index(pgq))
    assert r.findings == [] and r.unresolved_sources == []
    assert "uq_q_jobs_q_jobs_queueing_lock_idx" in r.facts
    # the same read without the status condition is not enforced by a partial index
    _edit(pgq / "q/sql/queries.sql", "WHERE queueing_lock = %(lock)s AND status = 'todo';", "WHERE queueing_lock = %(lock)s;")
    ix = build_index(pgq)
    found = check_data_model(ix).findings
    assert [f.kind for f in found] == ["cardinality assumption"] and "get_waiting_job_by_lock" in found[0].detail
    # cites the column and the code that reads one row, and both resolve
    assert found[0].sources[0] == "q/sql/schema.sql#q_jobs.queueing_lock" and read_schema(ix).resolve(found[0].sources[0])
    line = (pgq / "q/manager.py").read_text().splitlines().index(
        '        return self.connector.execute_query_one(query=sql.queries["get_waiting_job_by_lock"], lock=lock)') + 1
    assert found[0].sources[1] == f"q/manager.py:{line}"
    # the counterexample shows only the rows the assert is about: two jobs, one lock
    cex = found[0].counterexample
    assert cex and all(l.startswith(("QJobs:", "QJobs.")) for l in cex)
    assert any(l.startswith("QJobs.queueing_lock:") and l.count("->") == 2 for l in cex)


def test_a_prefixed_table_is_matched_by_name_for_a_dangling_reference(pgq):
    _edit(pgq / "q/sql/schema.sql", "job_id bigint NOT NULL REFERENCES q_jobs ON DELETE CASCADE", "job_id bigint NOT NULL")
    found = check_data_model(build_index(pgq)).findings
    assert [f.kind for f in found] == ["dangling reference"] and "q_events.job_id names q_jobs" in found[0].detail


def test_without_the_trigger_the_delete_path_is_refused(pgq):
    s = pgq / "q/sql/schema.sql"
    s.write_text(s.read_text()[:s.read_text().index("CREATE FUNCTION")])
    found = check_data_model(build_index(pgq)).findings
    assert [f.kind for f in found] == ["delete refused by a reference"] and "q_schedules.job_id" in found[0].detail


def test_a_table_read_from_migrations_is_warned_about(pgq, shop):
    s = read_schema(build_index(pgq))
    assert s.warnings == ["q_audit: schema read from migration q/sql/migrations/0003_add_audit.sql as first created; "
                          "migrations are not replayed, so changes in 1 later migration(s) are missing "
                          "(q/sql/migrations/0004_audit_note.sql)"]
    assert "note" not in s.tables["q_audit"].columns          # the warning describes what actually happened
    # q_jobs is also created by a migration, but the schema file defines it: no warning
    assert not any(w.startswith("q_jobs") for w in s.warnings)
    # the warning reaches the data-model report; a schema with no migrations has none
    assert check_data_model(build_index(pgq)).warnings == s.warnings
    assert check_data_model(build_index(shop)).warnings == []
    # and the first look's structural section carries it
    fl = first_look(pgq, "pgqueue", policy=Policy(depth_slices=1, checker_seconds=600))
    assert fl["sections"]["3_structural_weaknesses"]["data_model"]["warnings"] == s.warnings
    # without the later ALTER the warning still says the migrations were not replayed
    (pgq / "q/sql/migrations/0004_audit_note.sql").unlink()
    assert read_schema(build_index(pgq)).warnings == [
        "q_audit: schema read from migration q/sql/migrations/0003_add_audit.sql as first created; "
        "migrations are not replayed"]
