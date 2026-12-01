"""Prefixed Db/Pod platform names survive user state with the bare names.

The skeleton declares `Db_db`, `Db_valid`, `Db_rowlock`, `Pod_up`, `Pod_crashes`,
mapped in the WITH clause, so user state named `db`, `valid`, `rowlock`, `up` or
`crashes` coexists instead of refusing. Lives apart from `test_platform_modules.py`
so the two collision suites rebase without touching.
"""

from __future__ import annotations

import pytest

from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.errors import Refusal
from deixon_engine.layout import platform_dir

DBIZ = '''
"""Store + worker with platform-colliding state."""

db = {}
valid = []
rowlock = None
up = 0
crashes = []


class Ledger:
    def __init__(self, filename):
        import sqlite3
        self.conn = sqlite3.connect(filename)
        self.db = {}
        self.valid = []
        self.rowlock = []

    def record(self, key, value):
        self.conn.execute("INSERT INTO kv (key, value) VALUES (?, ?)", (key, value))
        self.db[key] = value
        self.valid.append(key)
        self.rowlock.append(key)


class Worker:
    def __init__(self):
        self.up = {}
        self.crashes = []

    def run(self, job):
        self.up[job.name] = job.enabled
        self.crashes.append(job.name)
'''


def _tree_with(tmp_path, text):
    from deixon_engine.index.python import build_index  # noqa: PLC0415 (fixture-local, like siblings)

    root = tmp_path / "db"
    (root / "dpkg").mkdir(parents=True)
    (root / "dpkg" / "__init__.py").write_text("")
    (root / "dpkg" / "biz.py").write_text(text)
    return root, build_index(str(root))


def _model(**dims):
    m = DeploymentModel("dpkg", "default")
    for d, v in dims.items():
        m.values[d] = Value(v, "a test", "answered")
    return m


def _sk(index, root, model, module, functions):
    from deixon_engine.skeleton.tla import generate

    return generate(index, ("dpkg",), model, module=module,
                  functions=[f"dpkg.biz.{f}" for f in functions]).text


@pytest.mark.parametrize("name", ["db", "valid", "rowlock"])
def test_db_names_survive_colliding_state(tmp_path, name):
    root, index = _tree_with(tmp_path, DBIZ)
    m = _model(db_isolation="read_committed")
    sk = _sk(index, root, m, "Ldg", ["Ledger.record"])
    assert f"    {name}" in sk and f"    Db_{name}" in sk
    assert "Db == INSTANCE Db_ReadCommitted WITH Keys <- DbKeys, Vals <- DbVals, Txns <- 1..Threads, " in sk


@pytest.mark.parametrize("name", ["up", "crashes"])
def test_pod_names_survive_colliding_state(tmp_path, name):
    root, index = _tree_with(tmp_path, DBIZ)
    m = _model(failure="pod-kill during deploy")
    sk = _sk(index, root, m, "Wrk", ["Worker.run"])
    assert f"    {name}" in sk and f"    Pod_{name}" in sk
    assert "Pod == INSTANCE Pod_CrashRestart WITH Instances <- 1..Instances, " in sk


def test_prefixed_state_gets_a_loud_refusal_not_a_silent_merge(tmp_path):
    root, index = _tree_with(tmp_path, DBIZ.replace("self.db = {}", "self.Db_db = {}")
                             .replace("self.db[key] = value", "self.Db_db[key] = value"))
    m = _model(db_isolation="read_committed")
    with pytest.raises(Refusal, match="Db_db"):
        _sk(index, root, m, "Ldg", ["Ledger.record"])


def test_generated_db_pod_skeleton_parses_clean(tmp_path):
    from deixon_engine.checker.tlc import run_sany  # noqa: PLC0415 (needs Java at run time, like siblings)

    root, index = _tree_with(tmp_path, DBIZ)
    m = _model(db_isolation="read_committed", failure="pod-kill during deploy")
    sk = _sk(index, root, m, "Plat", ["Ledger.record", "Worker.run"])
    assert "Db == INSTANCE" in sk and "Pod == INSTANCE" in sk
    mod = root / "Plat.tla"
    mod.write_text(sk)
    res = run_sany(mod, library=[platform_dir()])
    assert res.ok, res.errors[:3]
