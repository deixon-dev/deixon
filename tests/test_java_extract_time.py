"""The extractor types a call's receiver once, so a long chain of
calls the type solver cannot type costs linear time, not 2^n (long builder chains could run for hours). Small trees are
written here."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.index.java import JAR, extract

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

DEPTH = 40

FILES = {
    "Unknown.java": f"""package x;

import com.missing.Config;

public class Unknown {{
    public void build() {{
        Config.newBuilder(){".set(1)" * DEPTH}.done();
    }}
}}
""",
    "Builder.java": f"""package x;

import com.missing.Resources;

public class Builder {{
    int n;

    Builder add(Resources r) {{
        return this;
    }}

    void done() {{
        n = 1;
    }}

    public void build(Resources res) {{
        new Builder(){".add(res)" * DEPTH}.done();
    }}
}}
""",
}


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    root = tmp_path_factory.mktemp("xt1") / "tree"
    src = root / "src" / "main" / "java" / "x"
    src.mkdir(parents=True)
    for name, text in FILES.items():
        (src / name).write_text(text)
    return extract(root, timeout=120)


def _fn(raw, q):
    return next(f for f in raw["functions"] if f["q"] == q)


def test_a_long_chain_the_solver_cannot_type_extracts_in_time(raw):
    assert len(_fn(raw, "x.Unknown.build")["calls"]) >= DEPTH


def test_a_long_chain_of_declared_project_returns_still_resolves(raw):
    calls = _fn(raw, "x.Builder.build")["calls"]
    assert ("done", "proj", ("x.Builder.done",)) in [(c.get("method"), c["status"], tuple(c.get("targets") or ()))
                                                      for c in calls]
