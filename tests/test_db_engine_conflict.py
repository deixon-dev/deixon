"""Several database engines in one layer become a question."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.deploy.infer import propose

TWO = "services:\n  mysql:\n    image: mysql:9.7\n  postgres:\n    image: postgres:18.4\n"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def test_two_compose_databases_are_a_question_naming_both(tmp_path):
    m = propose(_tree(tmp_path, {"docker-compose.yml": TWO}), "svc")["default"]
    v = m.values["db_engine"]
    assert v.status == "unknown" and v.value == ""
    assert "mysql (docker-compose.yml#services.mysql.image)" in v.source
    assert "postgresql (docker-compose.yml#services.postgres.image)" in v.source
    assert m.values["db_isolation"].status == "unknown"            # no engine, so no engine default


def test_two_facts_naming_one_engine_are_that_engine(tmp_path):
    root = _tree(tmp_path, {"docker-compose.yml": "services:\n  db:\n    image: postgres:16\n",
                            "config.yaml": "database:\n  url: postgresql://db/app\n"})
    m = propose(root, "svc")["default"]
    assert m.get("db_engine") == "postgresql" and m.values["db_engine"].status == "inferred"
    assert m.get("db_isolation") == "read_committed"


def test_a_profiles_one_engine_overrides_a_profile_less_conflict(tmp_path):
    root = _tree(tmp_path, {"docker-compose.yml": TWO, "deploy/prod/config.yaml": "db:\n  url: mysql://db/app\n"})
    m = propose(root, "svc")["prod"]
    assert m.get("db_engine") == "mysql" and m.values["db_engine"].status == "inferred"
    assert m.get("db_isolation") == "repeatable_read"


def test_a_profiles_own_two_engines_are_a_question(tmp_path):
    m = propose(_tree(tmp_path, {"deploy/prod/docker-compose.yml": TWO}), "svc")["prod"]
    assert m.values["db_engine"].status == "unknown" and "2 database engines" in m.values["db_engine"].source


def test_a_stated_isolation_stays_when_the_engine_is_a_question(tmp_path):
    root = _tree(tmp_path, {"docker-compose.yml": TWO, "config.yaml": "db:\n  isolation_level: serializable\n"})
    m = propose(root, "svc")["default"]
    assert m.values["db_engine"].status == "unknown"
    assert m.get("db_isolation") == "serializable" and m.values["db_isolation"].status == "inferred"


def test_a_java_tree_reads_the_same(tmp_path):
    root = _tree(tmp_path, {"pom.xml": "<project><artifactId>a</artifactId></project>\n",
                            "src/main/java/a/A.java": "package a;\npublic class A {\n    int n;\n}\n",
                            "docker-compose.yml": TWO})
    m = propose(root, "svc")["default"]
    assert m.language == "java" and m.values["db_engine"].status == "unknown"
