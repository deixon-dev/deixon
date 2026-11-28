"""Django ORM in the Python index, the data model and deployment inference. The fixture
``tests/fixtures/django_orm`` carries the planted defects S1-S5 and the controls C1-C4."""

import shutil
from pathlib import Path

import pytest

from deixon_engine.datamodel.model import check_data_model
from deixon_engine.datamodel.schema import read_schema
from deixon_engine.deploy.infer import propose
from deixon_engine.index.patterns import KINDS, PROPERTY, bug_patterns
from deixon_engine.index.python import build_index

FIXTURE = Path(__file__).parent / "fixtures" / "django_orm"


@pytest.fixture(scope="module")
def index():
    return build_index(FIXTURE)


def sites(index, kind, function=None):
    return sorted((s.target, s.note) for s in index.of(kind)
                  if function is None or s.function == function)


# ----------------------------------------------------------------------------- registry

def test_models_are_registered_with_table_columns_and_references(index):
    m = index.django_models
    assert sorted(q for q, x in m.items() if not x.abstract) == [
        "billing.models.Order", "tickets.models.Customer", "tickets.models.Seat", "tickets.models.Ticket"]
    t = m["tickets.models.Ticket"]
    assert t.table == "tickets_ticket"
    assert t.fields["customer"].column == "customer_id"
    assert t.fields["customer"].ref == "tickets.models.Customer" and t.fields["customer"].on_delete == "cascade"
    assert t.fields["seat"].ref == "tickets.models.Seat" and t.fields["seat"].null    # "app.Model" string target
    assert t.fields["code"].unique and not m["tickets.models.Customer"].fields["email"].unique
    assert t.uniques == [("customer_id", "seat_id")]
    assert m["billing.models.Order"].fields["status"].choices == ("new", "paid")
    assert m["billing.models.Order"].fields["ticket"].unique                          # OneToOneField


def test_c4_an_abstract_base_has_no_table_and_its_fields_are_inherited(index):
    m = index.django_models
    assert m["tickets.models.Timestamped"].abstract
    assert "created" in m["tickets.models.Seat"].fields and "created" in m["tickets.models.Customer"].fields
    assert "tickets_timestamped" not in read_schema(index).tables


def test_a_tree_without_django_has_no_models_and_no_orm_sites():
    i = build_index(Path(__file__).parent / "fixtures" / "pgqueue")
    assert i.django_models == {}
    assert not i.of("db-rmw") and not i.of("queue-config")
    assert not [s for s in i.of("consumer") if s.note == "celery task"]


# ----------------------------------------------------------------------------- ORM sites

def test_s1_a_read_then_save_gives_sql_read_and_write_sites(index):
    f = "tickets.services.reserve"
    assert sites(index, "sql-read", f) == [("tickets_seat", "")]
    assert sites(index, "sql-write", f) == [("tickets_seat.free", "update")]
    assert sites(index, "lone-read", f) == [("tickets_seat", "label")]


def test_c1_select_for_update_is_a_database_lock_and_a_locked_read(index):
    f = "tickets.services.reserve_locked"
    assert sites(index, "lock", f) == [("sql", "database")]
    assert sites(index, "sql-read", f) == [("tickets_seat", "for update")]
    assert not sites(index, "lock", "tickets.services.reserve")


def test_c2_an_f_expression_update_is_marked(index):
    assert sites(index, "sql-write", "tickets.services.bump") == [("tickets_ticket.count", "update f()")]


def test_inserts_deletes_and_unknown_instances(index):
    assert sites(index, "sql-write", "tickets.services.issue") == [
        ("tickets_ticket.code", "insert"), ("tickets_ticket.customer_id", "insert"), ("tickets_ticket.seat_id", "insert")]
    assert sites(index, "sql-write", "tickets.services.drop_customer") == [("tickets_customer.*", "delete")]
    # an unannotated parameter's model is unknown: the write is still a database write
    assert sites(index, "sql-write", "billing.services.mark_paid") == [("?.*", "save")]


def test_annotated_parameters_bind_their_model(index):
    assert sites(index, "sql-write", "tickets.services.hold") == [("tickets_seat.free", "update")]


def test_s2_c3_single_row_reads(index):
    assert sites(index, "lone-read", "tickets.services.customer_by_email") == [("tickets_customer", "email")]
    assert sites(index, "lone-read", "tickets.services.ticket_by_code") == [("tickets_ticket", "code")]


def test_s3_a_literal_status_update_is_a_status_write(index):
    assert sites(index, "status-write", "billing.services.mark_lost") == [("billing_order.status", "lost")]


def test_a_manager_named_objects_outside_django_code_is_not_orm(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "bag.py").write_text(
        "class Bag:\n    def __init__(self):\n        self.objects = []\n\n"
        "    def add(self, x):\n        self.objects.append(x)\n        return self.objects.count(x)\n")
    i = build_index(tmp_path)
    assert not i.of("sql-read") and not i.of("sql-write")


def test_a_manager_chain_on_a_model_the_project_does_not_define_is_still_sql(tmp_path):
    (tmp_path / "acct").mkdir()
    (tmp_path / "acct" / "__init__.py").write_text("")
    (tmp_path / "acct" / "views.py").write_text(
        "from django.contrib.auth.models import User\n\n\ndef who(pk):\n    return User.objects.get(pk=pk)\n")
    i = build_index(tmp_path)
    assert sites(i, "sql-read") == [("?", "")] and sites(i, "lone-read") == [("?", "pk")]


# ----------------------------------------------------------------------------- db-read-modify-write

def test_d3_read_modify_write_sites_and_their_negatives(index):
    rmw = sorted((s.function, s.target) for s in index.of("db-rmw"))
    assert rmw == [("tickets.services.hold", "tickets.models.Seat.free"),
                   ("tickets.services.release", "tickets.models.Seat.free"),
                   ("tickets.services.reserve", "tickets.models.Seat.free")]
    # C1 (select_for_update) and C2 (F()) are not read-modify-writes


def test_d3_the_pattern_kind_and_its_property(index):
    assert "db-read-modify-write" in KINDS and PROPERTY["db-read-modify-write"] == "lost update"
    pats = [p for p in bug_patterns(index) if p.kind == "db-read-modify-write"]
    assert sorted(p.function for p in pats) == ["tickets.services.hold", "tickets.services.release",
                                                "tickets.services.reserve"]
    p = next(p for p in pats if p.function == "tickets.services.reserve")
    assert p.state == "tickets.models.Seat.free" and "select_for_update" in p.evidence
    assert set(p.functions) == {"tickets.services.hold", "tickets.services.release"}


def test_d3_a_self_save_in_a_model_method_is_a_read_modify_write(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "t")
    models = tmp_path / "t" / "tickets" / "models.py"
    models.write_text(models.read_text().replace(
        "    free = models.IntegerField(default=1)\n",
        "    free = models.IntegerField(default=1)\n\n    def take(self):\n        self.free -= 1\n"
        "        self.save()\n"))
    i = build_index(tmp_path / "t")
    assert ("tickets.models.Seat.take", "tickets.models.Seat.free") in {(s.function, s.target)
                                                                        for s in i.of("db-rmw")}


# ----------------------------------------------------------------------------- data model

def test_d4_django_tables_and_the_seeded_data_model_verdicts(index, tmp_path):
    schema = read_schema(index)
    assert sorted(schema.tables) == ["billing_order", "tickets_customer", "tickets_seat", "tickets_ticket"]
    t = schema.tables["tickets_ticket"]
    assert t.columns["customer_id"].references == ("tickets_customer", "id") and t.columns["code"].unique
    assert t.columns["code"].not_null and not t.columns["seat_id"].not_null
    assert schema.tables["billing_order"].columns["status"].choices_only
    report = check_data_model(index, out_dir=tmp_path)
    assert report.verdict["violated"] == "LoneTicketsCustomerPerEmail"              # S2
    assert "LoneTicketsTicketPerCode" in report.verdict["bounds"]                   # C3 checked ...
    card = [f.detail for f in report.findings if f.kind == "cardinality assumption"]
    assert len(card) == 1 and "per email" in card[0]                                # ... and only S2 fails
    s3 = [f for f in report.findings if f.kind == "schema-code contradiction"]
    assert len(s3) == 1 and "Django does not enforce choices" in s3[0].detail and "'lost'" in s3[0].detail


# ----------------------------------------------------------------------------- deployment

def test_d5_dockerfile_workers_valkey_and_acks_late(index, tmp_path):
    root = tmp_path / "t"
    shutil.copytree(FIXTURE, root)
    m = propose(root, "django_orm", index=index)["default"]
    assert m.get("processes") == "3" and "Dockerfile#CMD" in m.values["processes"].source      # S4
    assert m.get("cache") == "present"                                                           # S4 valkey
    assert m.get("messaging") == "at-least-once" and "config/settings.py:4" in m.values["messaging"].source
    assert m.platform_modules() == ["Cache_TTL_NoCAS", "Db_ReadCommitted", "Queue_AtLeastOnce", "Queue_Unordered"]


def test_d5_a_compose_command_outranks_the_dockerfile_cmd(index, tmp_path):
    root = tmp_path / "t"
    shutil.copytree(FIXTURE, root)
    compose = root / "docker-compose.yml"
    compose.write_text(compose.read_text().replace("    build: .\n", "    build: .\n    command: gunicorn x --workers 5\n"))
    m = propose(root, "django_orm", index=index)["default"]
    assert m.get("processes") == "5" and "docker-compose.yml" in m.values["processes"].source


def test_s5_a_celery_task_is_a_consumer_and_tasks_are_not(index, tmp_path):
    assert sites(index, "consumer") == [("tickets.tasks.reserve_async", "celery task")]
    (tmp_path / "q").mkdir()
    (tmp_path / "q" / "__init__.py").write_text("")
    (tmp_path / "q" / "jobs.py").write_text("from huey import RedisHuey\nhuey = RedisHuey()\n\n\n"
                                            "@huey.task()\ndef job():\n    return 1\n")
    assert not build_index(tmp_path).of("consumer")


def test_without_acks_late_delivery_stays_unknown(tmp_path):
    root = tmp_path / "t"
    shutil.copytree(FIXTURE, root)
    (root / "config" / "settings.py").write_text('INSTALLED_APPS = ["tickets", "billing"]\n')
    m = propose(root, "django_orm", index=build_index(root))["default"]
    assert m.values["messaging"].status == "unknown" and "Queue_AtLeastOnce" not in m.platform_modules()


def test_s1_the_lost_update_slice_skeleton_instantiates_the_database_platform(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    root = tmp_path / "t"
    shutil.copytree(FIXTURE, root)
    note_stateless(str(root), "django tests run outside a run")
    tools["propose_deployment_model"].fn(root=str(root), service="django_orm", questions=False)
    sk = tools["generate_skeleton"].fn(root=str(root), bundle="tickets", service="django_orm", profile="default",
                                       functions=["tickets.services.reserve", "tickets.services.hold"])
    assert "Db == INSTANCE Db_ReadCommitted" in sk["text"]
    # without ORM support the index had no SQL site here, so no slice of a Django tree got the platform (the
    # skeleton's own tests cover the rule: a slice whose code runs no SQL gets none)
