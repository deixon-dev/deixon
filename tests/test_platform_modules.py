"""The platform-module library — each module admits the failure it models, its stronger
sibling excludes it, and every module states what it trusts."""

import pytest

import deixon_engine.platform_library as pl
from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.errors import Refusal
from deixon_engine.layout import platform_dir
from deixon_engine.platform_library import Entry, entries, trust_statement, verify_entry, verify_library


def test_every_module_admits_its_failure_and_its_sibling_excludes_it():
    results = verify_library()
    assert len(results) == len(entries()) == 8
    for r in results:
        assert r.ok, (r.entry, r.lint_findings, r.weak_outcome, r.weak_violated, r.strong_outcome)


def test_every_platform_module_is_in_the_library_with_a_trust_statement():
    modules = {p.stem for p in platform_dir().glob("*.tla")}
    listed = {e.module for e in entries()} | {e.stronger for e in entries()}
    assert modules == listed
    for m in sorted(modules):
        assert len(trust_statement(m)) > 40, m


def test_verification_fails_when_the_sibling_is_no_stronger():
    e = next(e for e in entries() if e.module == "Db_ReadCommitted")
    same = Entry(e.module, e.module, e.failure, e.probe, e.invariant)
    r = verify_entry(same)
    assert not r.ok and r.strong_outcome == "invariant"


def test_verification_fails_when_the_module_does_not_admit_its_failure(tmp_path, monkeypatch):
    """A 'read committed' module that secretly checks reads like serializable is lint-clean and its
    probe holds, so the entry must fail: the module no longer shows the failure it claims to model."""
    import shutil
    lib = tmp_path / "platform"
    shutil.copytree(platform_dir(), lib)
    rc = lib / "Db_ReadCommitted.tla"
    rc.write_text(rc.read_text().replace("DbCanWrite(t, k) == rowlock[k] \\in {NoTxn, t}",
                                         "DbCanWrite(t, k) == rowlock[k] \\in {NoTxn, t} /\\ valid[t][k]"))
    monkeypatch.setattr(pl, "platform_dir", lambda: lib)
    r = verify_entry(next(e for e in entries() if e.module == "Db_ReadCommitted"))
    assert r.lint_findings == [] and r.weak_outcome == "clean" and not r.ok


def test_verification_refuses_a_probe_that_does_not_use_the_module_or_a_module_without_trust(tmp_path, monkeypatch):
    e = next(e for e in entries() if e.module == "Db_ReadCommitted")
    with pytest.raises(Refusal):
        verify_entry(Entry("Cache_TTL_NoCAS", "Cache_CAS", e.failure, e.probe, e.invariant))
    (tmp_path / "Bare.tla").write_text("---- MODULE Bare ----\n\\* Platform module without the statement.\nEXTENDS Naturals\n====\n")
    monkeypatch.setattr(pl, "platform_dir", lambda: tmp_path)
    with pytest.raises(Refusal):
        trust_statement("Bare")


@pytest.mark.parametrize("dim, answer, module", [
    ("messaging", "at-least-once, ordered per partition", {"Queue_AtLeastOnce", "Queue_OrderedPerPartition"}),
    ("messaging", "at-most-once, no ordering", {"Queue_AtMostOnce", "Queue_Unordered"}),
    ("sessions", "sticky sessions at the load balancer", {"Session_Sticky"}),
    ("sessions", "in local memory", {"Session_LocalMemory"}),
    ("cache", "Redis with WATCH/MULTI compare-and-set", {"Cache_CAS"}),
    ("cache", "Redis, plain SET, TTL 60s", {"Cache_TTL_NoCAS"}),
    ("db_replica_reads", "async replica serves reads", {"Db_AsyncReplicaRead"}),
    ("rollout", "recreate", {"Deploy_Recreate"}),
])
def test_deployment_answers_name_library_modules(dim, answer, module):
    m = DeploymentModel("svc", "prod")
    m.values[dim] = Value(answer, "answered by a person", "answered")
    assert module <= set(m.platform_modules())
    assert set(m.platform_modules()) <= {e.module for e in entries()} | {e.stronger for e in entries()}


# --------------------------------------------- skeleton instantiation: queues and replicas

QBIZ = '''
"""Event-bus notices, consumed from the bus."""

import sqlite3


seen = []


def on_order_paid(event):
    seen.append(event["id"])


class Notifier:
    def __init__(self):
        self.queued = []
        self.inflight = []
        self.oq = []

    def start(self, bus):
        bus.subscribe("order-paid", on_order_paid)
        self.queued.append("order-paid")
        self.inflight.append("order-paid")
        self.oq.append("order-paid")


class Plain:
    def work(self, x):
        return x + 1


class Ledger:
    def __init__(self, filename):
        self.conn = sqlite3.connect(filename)
        self.primary = {}
        self.replica = {}

    def record(self, key, value):
        self.conn.execute("INSERT INTO kv (key, value) VALUES (?, ?)", (key, value))
        self.primary[key] = value
        self.replica[key] = value

    def fetch(self, key):
        row = self.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row
'''


QBIZ_GLOBALS = '''
"""Same consumers without instance state, plus module globals."""

import sqlite3


queued = []
inflight = []
oq = []
primary = {}
replica = {}


def on_order_paid(event):
    pass


class Notifier:
    def start(self, bus):
        bus.subscribe("order-paid", on_order_paid)


class Ledger:
    def __init__(self, filename):
        self.conn = sqlite3.connect(filename)

    def record(self, key, value):
        self.conn.execute("INSERT INTO kv (key, value) VALUES (?, ?)", (key, value))
'''


QBIZ_PREFIXED = '''
"""State already wearing a platform prefix: the backstop must refuse loudly."""

seen = []


def on_order_paid(event):
    seen.append(event["id"])


class Notifier:
    def __init__(self):
        self.Queue_queued = []

    def start(self, bus):
        bus.subscribe("order-paid", on_order_paid)
        self.Queue_queued.append("order-paid")
'''


def _tree_with(tmp_path, text):
    from deixon_engine.index.python import build_index  # noqa: PLC0415 (fixture-local, like siblings)

    root = tmp_path / "qb"
    (root / "qpkg").mkdir(parents=True)
    (root / "qpkg" / "__init__.py").write_text("")
    (root / "qpkg" / "biz.py").write_text(text)
    return root, build_index(str(root))


@pytest.fixture
def qbiz(tmp_path):
    return _tree_with(tmp_path, QBIZ)


def _model(**dims):
    m = DeploymentModel("qpkg", "default")
    for d, v in dims.items():
        m.values[d] = Value(v, "a test", "answered")
    return m


def _sk(index, root, model, module, functions):
    from deixon_engine.skeleton.tla import generate

    return generate(index, ("qpkg",), model, module=module,
                  functions=[f"qpkg.biz.{f}" for f in functions]).text


def test_consumer_slice_instantiates_the_named_queue_modules(qbiz):
    root, index = qbiz
    m = _model(messaging="at-least-once, ordered per partition")
    sk = _sk(index, root, m, "Ntf", ["Notifier.start", "on_order_paid"])
    assert "Queue == INSTANCE Queue_AtLeastOnce WITH Msgs <- QMsgs, queued <- Queue_queued, " \
        "inflight <- Queue_inflight" in sk
    assert "OQueue == INSTANCE Queue_OrderedPerPartition WITH OMsgs <- QMsgs, MaxLen <- QMaxLen, " \
        "oq <- Queue_oq" in sk
    for v in ("Queue_queued", "Queue_inflight", "Queue_oq", "QMsgs", "QMaxLen"):
        assert v in sk, v


def test_non_consumer_slice_keeps_the_queue_comment(qbiz):
    root, index = qbiz
    m = _model(messaging="at-least-once, ordered per partition")
    sk = _sk(index, root, m, "Pln", ["Plain.work"])
    assert "INSTANCE Queue_" not in sk and "    Queue_queued" not in sk
    assert "platform: Queue_AtLeastOnce is implied by deployment default" in sk


def test_consumer_slice_without_a_messaging_answer_names_no_queue_module(qbiz):
    root, index = qbiz
    sk = _sk(index, root, DeploymentModel("qpkg", "default"), "Ntf",
            ["Notifier.start", "on_order_paid"])
    assert "Queue_AtLeastOnce" not in sk and "INSTANCE Queue_" not in sk


def test_sql_slice_with_replica_reads_instantiates_the_replica_module(qbiz):
    root, index = qbiz
    m = _model(db_isolation="read_committed", db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Ldg", ["Ledger.record", "Ledger.fetch"])
    assert "Db == INSTANCE Db_ReadCommitted" in sk
    assert "Repl == INSTANCE Db_AsyncReplicaRead WITH Keys <- DbKeys, Vals <- DbVals, " \
        "primary <- Repl_primary, replica <- Repl_replica" in sk
    for v in ("Repl_primary", "Repl_replica"):
        assert f"    {v}" in sk, v


def test_sql_slice_without_replica_reads_gets_no_replica(qbiz):
    root, index = qbiz
    m = _model(db_isolation="read_committed", db_replica_reads="no")
    sk = _sk(index, root, m, "Ldg", ["Ledger.record", "Ledger.fetch"])
    assert "Db == INSTANCE Db_ReadCommitted" in sk
    assert "INSTANCE Db_AsyncReplicaRead" not in sk and "    Repl_primary" not in sk


def test_in_memory_slice_with_a_replica_answer_gets_no_replica(qbiz):
    root, index = qbiz
    m = _model(db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Pln", ["Plain.work"])
    assert "INSTANCE Db_AsyncReplicaRead" not in sk and "    Repl_primary" not in sk


# --------------------------------------------- prefixed names survive collisions


@pytest.mark.parametrize("name", ["queued", "inflight", "oq"])
def test_platform_names_survive_colliding_consumer_state(qbiz, name):
    root, index = qbiz
    m = _model(messaging="at-least-once, ordered per partition")
    sk = _sk(index, root, m, "Ntf", ["Notifier.start", "on_order_paid"])
    assert f"    {name}" in sk and f"    Queue_{name}" in sk


@pytest.mark.parametrize("name", ["primary", "replica"])
def test_platform_names_survive_colliding_ledger_state(qbiz, name):
    root, index = qbiz
    m = _model(db_isolation="read_committed", db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Ldg", ["Ledger.record", "Ledger.fetch"])
    assert f"    {name}" in sk and f"    Repl_{name}" in sk


@pytest.mark.parametrize("name", ["queued", "inflight", "oq", "primary", "replica"])
def test_module_globals_never_collide_with_platform_names(tmp_path, name):
    root, index = _tree_with(tmp_path, QBIZ_GLOBALS)
    m = _model(messaging="at-least-once, ordered per partition",
               db_isolation="read_committed", db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Ntf", ["Notifier.start", "on_order_paid"])
    assert "Queue == INSTANCE" in sk
    sk = _sk(index, root, m, "Ldg", ["Ledger.record"])
    assert "Repl == INSTANCE" in sk


def test_prefixed_state_gets_a_loud_refusal_not_a_silent_merge(tmp_path):
    root, index = _tree_with(tmp_path, QBIZ_PREFIXED)
    m = _model(messaging="at-least-once")
    with pytest.raises(Refusal, match="Queue_queued"):
        _sk(index, root, m, "Ntf", ["Notifier.start", "on_order_paid"])


def test_paired_lenses_say_they_are_independent(qbiz):
    root, index = qbiz
    m = _model(messaging="at-least-once, ordered per partition",
               db_isolation="read_committed", db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Both", ["Notifier.start", "Ledger.record"])
    assert "Repl and Db model the store independently" in sk
    assert "Queue and OQueue model delivery and ordering independently" in sk
    assert "can hold trivially" in sk


def test_single_axis_platform_says_nothing_about_pairing(qbiz):
    root, index = qbiz
    m = _model(messaging="kafka")
    sk = _sk(index, root, m, "Ntf", ["Notifier.start", "on_order_paid"])
    assert "OQueue == INSTANCE Queue_Unordered" in sk
    assert "model delivery and ordering independently" not in sk
    m2 = _model(db_isolation="read_committed")
    sk2 = _sk(index, root, m2, "Ldg", ["Ledger.record"])
    assert "Db == INSTANCE Db_ReadCommitted" in sk2 and "model the store independently" not in sk2


def test_generated_all_platform_skeleton_parses_clean(tmp_path):
    from deixon_engine.checker.tlc import run_sany  # noqa: PLC0415 (needs Java at run time, like siblings)

    root, index = _tree_with(tmp_path, QBIZ)
    m = _model(messaging="at-least-once, ordered per partition",
               db_isolation="read_committed", db_replica_reads="async replica serves reads")
    sk = _sk(index, root, m, "Plat", ["Notifier.start", "Ledger.record", "Ledger.fetch"])
    assert "Queue == INSTANCE" in sk and "Repl == INSTANCE" in sk
    mod = root / "Plat.tla"
    mod.write_text(sk)
    res = run_sany(mod, library=[platform_dir()])
    assert res.ok, res.errors[:3]
