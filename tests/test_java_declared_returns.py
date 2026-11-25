"""When the type solver cannot type a call's receiver (here, an argument of a type no source declares), the
project method's declared return type does. Small trees are written here."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.index.java import JAR, extract
from deixon_engine.queries import JavaQueries

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

FILES = {
    "Store.java": "package r;\n\npublic interface Store {\n    void started();\n}\n",
    "MemStore.java": "package r;\n\npublic class MemStore implements Store {\n    int n;\n\n"
                     "    public void started() {\n        n = 1;\n    }\n}\n",
    "Sched.java": """package r;

import com.missing.Resources;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class Sched {
    private final Resources res;
    private Store store;
    private Holder holder;
    private static final Logger LOG = LoggerFactory.getLogger(Sched.class);

    public Sched(Resources res) {
        this.res = res;
    }

    Store getStore(Resources r) {
        return store;
    }

    Logger getLog(Resources r) {
        return LOG;
    }

    Store pick(Resources r) {
        return store;
    }

    MemStore pick(Resources r, int i) {
        return null;
    }

    public void start() {
        getStore(res).started();
        getLog(res).info("started");
        holder.bump(res);
        pick(res).started();
    }
}
""",
    "Holder.java": "package r;\n\nimport com.missing.Resources;\n\nclass Holder {\n    int k;\n\n"
                   "    void bump(Resources r) {\n        k = k + 1;\n    }\n}\n",
}


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("cj1") / "tree"
    src = root / "src" / "main" / "java" / "r"
    src.mkdir(parents=True)
    for name, text in FILES.items():
        (src / name).write_text(text)
    return root


def _calls(tree):
    f = next(f for f in extract(tree)["functions"] if f["q"] == "r.Sched.start")
    return [(c["method"], c["status"], tuple(c.get("targets") or ())) for c in f["calls"]]


def test_a_call_on_a_declared_project_return_type_resolves_and_dispatches(tree):
    assert ("started", "proj", ("r.Store.started",)) in _calls(tree)
    assert "r.MemStore.started" in JavaQueries(tree).region("r.Sched.start")


def test_a_call_on_a_declared_library_return_type_is_a_library_call(tree):
    assert [s for m, s, _ in _calls(tree) if m == "info"] == ["ext"]


def test_a_call_on_a_project_field_resolves(tree):
    assert ("bump", "proj", ("r.Holder.bump",)) in _calls(tree)


def test_overloads_that_disagree_give_no_type(tree):
    started = [(s, t) for m, s, t in _calls(tree) if m == "started"]
    assert started[1] == ("unresolved", ())
