"""A Kubernetes workload that runs a database is a backing service, not the service."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.deploy.infer import propose


def _workload(kind: str, name: str, replicas: int, *images: str) -> str:
    cs = "".join(f"        - name: c{i}\n          image: {im}\n" for i, im in enumerate(images))
    return (f"apiVersion: apps/v1\nkind: {kind}\nmetadata:\n  name: {name}\nspec:\n  replicas: {replicas}\n"
            f"  template:\n    spec:\n      containers:\n{cs}")


APP = _workload("Deployment", "app", 3, "app:1")


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def test_a_database_statefulset_gives_the_engine_not_the_instances(tmp_path):
    root = _tree(tmp_path, {"k8s/app.yaml": APP, "k8s/zdb.yaml": _workload("StatefulSet", "db", 1, "postgres:16")})
    m = propose(root, "app")["default"]
    assert m.get("instances") == "3" and m.values["instances"].source == "k8s/app.yaml#Deployment.spec.replicas"
    assert m.get("db_engine") == "postgresql"
    assert m.values["db_engine"].source == "k8s/zdb.yaml#StatefulSet db container c0.image"


def test_the_order_of_the_files_does_not_matter(tmp_path):
    root = _tree(tmp_path, {"k8s/zapp.yaml": APP, "k8s/db.yaml": _workload("StatefulSet", "db", 1, "postgres:16")})
    assert propose(root, "app")["default"].get("instances") == "3"


def test_a_cache_deployment_is_a_cache(tmp_path):
    root = _tree(tmp_path, {"k8s/app.yaml": APP, "k8s/zcache.yaml": _workload("Deployment", "cache", 2, "redis:7")})
    m = propose(root, "app")["default"]
    assert m.get("cache") == "present" and m.get("instances") == "3"


def test_an_app_with_a_database_sidecar_is_not_backing(tmp_path):
    root = _tree(tmp_path, {"k8s/app.yaml": _workload("Deployment", "app", 4, "app:1", "postgres:16")})
    m = propose(root, "app")["default"]
    assert m.get("instances") == "4" and m.values["db_engine"].status == "unknown"


def test_a_k8s_engine_and_a_compose_engine_are_a_question(tmp_path):
    root = _tree(tmp_path, {"k8s/app.yaml": APP, "k8s/db.yaml": _workload("StatefulSet", "db", 1, "mysql:8"),
                            "docker-compose.yml": "services:\n  db:\n    image: postgres:16\n"})
    v = propose(root, "app")["default"].values["db_engine"]
    assert v.status == "unknown" and "mysql (k8s/db.yaml#StatefulSet db container c0.image)" in v.source
