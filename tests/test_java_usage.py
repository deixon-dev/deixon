"""F2's usage questions on Java, grouped by the public object a user
holds, and the sharing answers derived from them. A small tree is written here."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.deploy.java_usage import java_families
from deixon_engine.deploy.usage import derived_sharing, usage_questions
from deixon_engine.index.java import JAR, java_inputs

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

FILES = {
    "u/Pool.java": """package u;

public class Pool {
    private final Store store = new Store();

    public void put(int v) {
        store.add(v);
    }

    public void close() {
        store.clear();
    }
}
""",
    "u/Store.java": """package u;

class Store {
    int n;

    void add(int v) {
        n += v;
    }

    void clear() {
        n = 0;
    }
}
""",
    "u/examples/Demo.java": """package u.examples;

public class Demo {
    public void run() {
        new u.Pool().put(1);
    }
}
""",
    "u/PoolTest.java": """package u;

public class PoolTest {
    public void check() {
        new Pool().put(2);
    }
}
""",
}


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("f2j") / "tree"
    for rel, text in FILES.items():
        p = root / "src" / "main" / "java" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    i = java_inputs(root)
    return root, i, java_families(root, facts=i.facts)


def test_the_store_question_is_asked_of_the_pool(tree):
    _, i, fams = tree
    out = usage_questions(i.facts, fams)
    objs = {o["object"]: o for o in out["objects"]}
    assert "u.Pool" in objs and not out["residual"]
    owners = {q.id: q.about for q in i.facts.questions}
    assert "u.Store" in {owners[x] for x in objs["u.Pool"]["covers"]}
    kinds = [q["kind"] for q in objs["u.Pool"]["questions"]]
    assert kinds == ["usage", "lifecycle"]


def test_test_and_example_classes_are_no_public_objects(tree):
    _, _, fams = tree
    assert "u.examples.Demo" not in fams and "u.PoolTest" not in fams
    assert "u.Store" not in fams                  # package-private


def test_a_threads_answer_derives_the_store_shared_and_none_derives_it_not(tree):
    _, i, fams = tree
    yes = derived_sharing(i.facts, {"usage:u.Pool": {"answer": "threads"}}, fams)
    assert yes["u.Store"]["shared"] is True and yes["u.Store"]["threads"] == "user"
    assert set(yes["u.Store"]["via_methods"]) <= {"u.Pool.put", "u.Pool.close"}
    no = derived_sharing(i.facts, {"usage:u.Pool": {"answer": "none"}}, fams)
    assert no["u.Store"]["shared"] is False
