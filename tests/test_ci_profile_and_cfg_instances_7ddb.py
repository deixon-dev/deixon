"""A library got a Postgres deployment profile from its CI.

1. ``propose_deployment_model`` read ``.github/workflows/tests.yaml`` (``HUEY_PG_DSN: postgresql://...`` for the test
   job) and proposed a ``default`` profile, postgresql read committed. CI configuration is a test environment, not a
   deployment: it never decides a profile; it is listed under ``noted``.
2. ``generate_skeleton`` then gave the MemoryStorage slice (pure in-memory state) ``Db_ReadCommitted`` and its
   ``db``/``rowlock``/``valid`` variables, because another class of the module runs SQL. A slice gets the database
   platform only when its own code (a listed function, or a bundle function it calls) runs SQL.
3. ``module_check`` checked ``Instances = 2`` from the unconfirmed profile although the cfg said ``Instances = 1``,
   said only inside the profile line. When the profile states no instance count (its 2 is a worst-case default),
   the cfg's declared value is checked; when it does (a manifest's replicas), the profile's count is still checked,
   so a multi-instance bug stays found. Either way a difference is reported (``profile_difference``). Each with a
   refuting control.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.infer import no_deployment, propose
from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import generate

FIX = Path(__file__).parent / "fixtures"

WORKFLOW = """name: tests
on: [push]
jobs:
  tests:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
    steps:
      - uses: actions/checkout@v4
      - name: run tests
        env:
          HUEY_PG_DSN: postgresql://postgres:postgres@localhost:5432/huey
        run: python runtests.py
"""


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _library(root: Path) -> Path:
    (root / "hpkg").mkdir(parents=True)
    (root / "hpkg" / "__init__.py").write_text("")
    (root / "setup.py").write_text("from setuptools import setup\nsetup(name='hpkg', entry_points={'console_scripts': "
                                   "['hpkg_consumer = hpkg.bin:main']})\n")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "tests.yaml").write_text(WORKFLOW)
    return root


# ---------------------------------------------------------------- 1: CI configuration is not a deployment

def test_ci_workflow_database_does_not_make_a_deployment_profile(tmp_path):
    root = _library(tmp_path / "lib")
    assert propose(root, "hpkg") == {}                              # unfixed: {"default": postgresql read committed}
    res = no_deployment(root, "hpkg")
    assert any(n.startswith(".github/workflows/tests.yaml (CI configuration: the test environment") for n in
               res["noted"]), res["noted"]
    assert "nor CI configuration" in res["note"]


@pytest.mark.parametrize("ci", [".gitlab-ci.yml", ".travis.yml", "ci/env.yaml"])
def test_other_ci_files_do_not_decide_a_profile_either(tmp_path, ci):
    root = tmp_path / "svc"
    (root / Path(ci).parent).mkdir(parents=True, exist_ok=True)
    (root / ci).write_text("variables:\n  DATABASE_URL: postgresql://u:p@db/x\n")
    assert propose(root, "svc") == {}


def test_control_a_projects_own_configuration_still_decides(tmp_path):
    root = _library(tmp_path / "lib")
    (root / "config").mkdir()
    (root / "config" / "settings.yaml").write_text("database:\n  url: postgresql://app@db/app\n")
    models = propose(root, "hpkg")
    assert models["default"].get("db_engine") == "postgresql"
    assert "config/settings.yaml" in models["default"].values["db_engine"].source


# ---------------------------------------------------------------- 2: a slice gets the database only if its code runs SQL

STORAGE = '''import sqlite3
import threading


class MemoryStorage:
    def __init__(self):
        self._lock = threading.Lock()
        self._results = {}
        self._expires = {}

    def put_data(self, key, value):
        self._results[key] = value
        self._expires.pop(key, None)

    def pop_data(self, key):
        with self._lock:
            self._expires.pop(key, None)
            return self._results.pop(key, None)


class SqliteStorage:
    def __init__(self, filename):
        self.conn = sqlite3.connect(filename)

    def put_data(self, key, value):
        self.conn.execute("INSERT INTO kv (key, value) VALUES (?, ?)", (key, value))

    def pop_data(self, key):
        row = self.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        self.conn.execute("DELETE FROM kv WHERE key = ?", (key,))
        return row
'''


@pytest.fixture
def storage(tmp_path) -> Path:
    root = tmp_path / "st"
    (root / "spkg").mkdir(parents=True)
    (root / "spkg" / "__init__.py").write_text("")
    (root / "spkg" / "storage.py").write_text(STORAGE)
    return root


def _postgres_model() -> DeploymentModel:
    m = DeploymentModel("spkg", "default")
    m.values["db_engine"] = Value("postgresql", "a CI workflow", "inferred")
    m.values["db_isolation"] = Value("read_committed", "PostgreSQL default isolation", "inferred")
    return m


def test_an_in_memory_slice_gets_no_database_platform(storage):
    sk = generate(build_index(storage), ("spkg",), _postgres_model(), module="Mem",
                  functions=["spkg.storage.MemoryStorage.put_data", "spkg.storage.MemoryStorage.pop_data"])
    assert "Db_ReadCommitted" not in sk.text and "INSTANCE Db_" not in sk.text      # unfixed: Db == INSTANCE ...
    for v in ("Db_db", "Db_rowlock", "Db_valid", "DbKeys", "DbVals"):
        assert f"    {v}," not in sk.text and f"    {v}\n" not in sk.text, v


def test_control_a_slice_whose_code_runs_sql_gets_the_database_platform(storage):
    sk = generate(build_index(storage), ("spkg",), _postgres_model(), module="Sql",
                  functions=["spkg.storage.SqliteStorage.put_data", "spkg.storage.SqliteStorage.pop_data"])
    assert "Db == INSTANCE Db_ReadCommitted" in sk.text
    assert "    Db_rowlock" in sk.text


# ---------------------------------------------------------------- 3: module_check checks the cfg's Instances

@pytest.fixture
def counterapp(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "counterapp"
    shutil.copytree(FIX / "defects_compose" / "counterapp", dest)
    note_stateless(str(dest), "ci-profile tests run outside a run")
    spec = dest / "counterapp" / ".deixon" / "Counter.tla"
    spec.write_text(spec.read_text().replace("VARIABLES val, pc", "CONSTANT Instances\n\nVARIABLES val, pc"))
    # an unconfirmed default profile: instances unknown, so the profile alone would check 2 copies
    DeploymentStore(dest).save_proposal(DeploymentModel("counterapp", "default"))
    return dest


def _check(root: Path, cfg_text: str) -> dict:
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "ci-profile tests run outside a run")
    d = root / "counterapp" / ".deixon"
    (d / "Counter.cfg").write_text(cfg_text)
    return _tool("module_check")(root=str(root), bundle="counterapp", module=str(d / "Counter.tla"),
                                 cfg=str(d / "Counter.cfg"), service="counterapp", profile="default")


def test_module_check_checks_the_cfgs_instances_and_reports_the_profiles(counterapp):
    out = _check(counterapp, "SPECIFICATION Spec\nCONSTANT Instances = 1\nINVARIANT TypeOK\n")
    assert out.get("outcome") == "clean", out
    assert out["bounds"]["Instances"] == "1", out["bounds"]          # unfixed: "2", from the profile
    assert out["profile_difference"] == (
        "the cfg declares Instances = 1, but profile default would check 2 (instances unknown: checked with 2 "
        "(worst case of 1 or more)); checked with the cfg's 1, since the profile states no instance count: the "
        "verdict covers 1 in-process copy, not the profile's 2")
    assert out["notes"][0] == out["profile_difference"]
    assert "checked with 1 in-process copies" in out["profile"]


def test_a_profile_that_states_its_instances_still_raises_the_cfg_and_says_so(counterapp):
    # a manifest's replicas are a deployment fact: the profile's 2 copies are checked (a multi-instance bug the
    # cfg's single copy would hide stays found), and the raise is reported, not left inside the profile line
    m = DeploymentModel("counterapp", "prod")
    m.values["instances"] = Value("3", "deploy/k8s.yaml#Deployment.spec.replicas", "inferred")
    DeploymentStore(counterapp).save_proposal(m)
    d = counterapp / "counterapp" / ".deixon"
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nCONSTANT Instances = 1\nINVARIANT TypeOK\n")
    out = _tool("module_check")(root=str(counterapp), bundle="counterapp", module=str(d / "Counter.tla"),
                                cfg=str(d / "Counter.cfg"), service="counterapp", profile="prod")
    assert out["bounds"]["Instances"] == "2", out
    assert out["profile_difference"] == (                          # unfixed: no profile_difference at all
        "the cfg declares Instances = 1, but profile prod states 3–3 copies of in-process state (checked with 2) "
        "(deploy/k8s.yaml#Deployment.spec.replicas); checked with the profile's 2, not the cfg's 1")


def test_module_check_refuses_todo_marked_unclassified(counterapp):
    d = counterapp / "counterapp" / ".deixon"
    p = d / "Counter.tla"
    text = p.read_text()
    anchor = next(ln for ln in text.splitlines() if ln.startswith("VARIABLE"))
    p.write_text(text.replace(anchor, "\\* TODO(agent): classify this variable\n" + anchor, 1))
    out = _tool("module_check")(root=str(counterapp), bundle="counterapp", module=str(d / "Counter.tla"),
                                cfg=str(d / "Counter.cfg"))
    assert out["refused"] == "ClassificationRefused" and "TODO-marked" in out["reason"], out


def test_control_a_cfg_without_instances_or_agreeing_takes_the_profiles_count_silently(counterapp):
    out = _check(counterapp, "SPECIFICATION Spec\nINVARIANT TypeOK\n")
    assert out.get("outcome") == "clean", out
    assert out["bounds"]["Instances"] == "2" and "profile_difference" not in out
    out = _check(counterapp, "SPECIFICATION Spec\nCONSTANT Instances = 2\nINVARIANT TypeOK\n")
    assert out["bounds"]["Instances"] == "2" and "profile_difference" not in out


def test_apply_profile_binds_the_cfgs_instances_for_every_caller():
    # first_look_report and review call check_module_spec directly, never the MCP tools'
    # _cfg_bound; apply_profile now binds the cfg's Instances itself, and says so
    from deixon_engine.compose.interfaces import apply_profile
    from deixon_engine.tla.cfg import TlcConfig
    text = "---- MODULE M ----\nCONSTANT Instances\nVARIABLE x\nInit == x = 0\nNext == x' = x\n====\n"
    cfg = TlcConfig()
    cfg.constants["Instances"] = "1"
    _, out, notes = apply_profile(text, cfg, DeploymentModel("app", "default"))
    assert out.constants["Instances"] == "1", (out.constants, notes)
    assert any("the cfg declares Instances = 1" in n for n in notes), notes
    # control: a cfg without Instances takes the profile's count (2 for instances unknown)
    _, out, _ = apply_profile(text, TlcConfig(), DeploymentModel("app", "default"))
    assert out.constants["Instances"] == "2", out.constants
