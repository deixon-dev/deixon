"""A snapshot reader called twice on one argument (a logging library's renderers: ``throwable.getStackTrace()`` read to measure, then again to render) is an ``argument-reread`` pattern that
names the argument's state."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.catalogue import signal_vocabulary
from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import propose_slices

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

SRC = """package sa;

import java.util.List;
import java.util.Vector;
import java.util.concurrent.ConcurrentLinkedQueue;

public class Renderer {
    private int count;

    public void render(StringBuilder out, Throwable throwable) {
        int length = measure(throwable);
        StackTraceElement[] trace = throwable.getStackTrace();
        for (int i = 0; i < length; i++) {
            out.append(trace[i]);
        }
    }

    int measure(Throwable throwable) {
        return throwable.getStackTrace().length;
    }

    public void suppressed(StringBuilder out, Throwable t) {
        for (Throwable s : t.getSuppressed()) {
            out.append(s);
        }
        out.append(t.getSuppressed().length);
    }

    public void two(Throwable parent, Throwable child) {
        count = parent.getStackTrace().length;
        count += child.getStackTrace().length;
    }

    public void once(Throwable error) {
        count = error.getStackTrace().length;
    }

    public void messages(Throwable cause) {
        count = cause.getMessage().length() + cause.getMessage().hashCode();
    }

    public void queue(ConcurrentLinkedQueue<String> q) {
        if (!q.isEmpty()) {
            count = q.size();
        }
        count += q.size();
    }

    public void arrays(ConcurrentLinkedQueue<String> r) {
        count = r.toArray(new String[0]).length;
        count += r.toArray(new String[1]).length;
    }

    public void local() {
        Throwable mine = new Throwable();
        count = mine.getStackTrace().length;
        count += mine.getStackTrace().length;
    }

    public void lists(List<String> xs, Vector<String> v) {
        count = xs.size() + xs.size() + v.get(0).length() + v.get(1).length();
    }
}
"""


@pytest.fixture(scope="module")
def sa(tmp_path_factory):
    root = tmp_path_factory.mktemp("sa1") / "tree"
    (root / "src" / "main" / "java" / "sa").mkdir(parents=True)
    (root / "src" / "main" / "java" / "sa" / "Renderer.java").write_text(SRC)
    return java_inputs(root)


def _found(inputs):
    return {(p.function.rsplit(".", 1)[-1], p.state, p.functions) for p in inputs.patterns
            if p.kind == "argument-reread"}


def test_a_reader_called_again_on_one_argument_across_methods(sa):
    assert ("render", "java.lang.Throwable.stackTrace", ("sa.Renderer.measure",)) in _found(sa)


def test_a_reader_called_twice_in_one_method(sa):
    assert ("suppressed", "java.lang.Throwable.suppressed", ()) in _found(sa)


def test_a_concurrent_collection_read_twice(sa):
    assert ("queue", "java.util.concurrent.ConcurrentLinkedQueue.elements", ()) in _found(sa)


def test_two_arguments_one_read_locals_reads_with_arguments_and_other_readers_are_none(sa):
    assert {f for f, _, _ in _found(sa)} == {"render", "suppressed", "queue"}


def test_the_evidence_names_both_reads_and_the_argument(sa):
    p = next(p for p in sa.patterns if p.kind == "argument-reread" and p.function.endswith(".render"))
    assert "throwable.getStackTrace()" in p.evidence and "line 12" in p.evidence and "line 19" in p.evidence
    assert p.property == "lost update"


def test_the_reread_is_a_pattern_proposal_naming_the_arguments_state(sa):
    props = propose_slices(sa.index, facts=sa.facts, patterns=lambda ix: sa.patterns, census_risk=sa.census_risk,
                           history_root=None)
    hits = [p for p in props if p.track == "pattern"
            and any(s.kind == "pattern" and "argument-reread" in s.source for s in p.signals)]
    assert hits and any("java.lang.Throwable.stackTrace" in str(p.state) for p in hits)
    assert all("atomicity" in p.meta_patterns for p in hits)
    assert any("sa.Renderer.measure" in p.functions or "sa.Renderer.render" in p.functions for p in hits)


def test_the_kind_is_in_the_catalogues_vocabulary():
    assert "pattern:argument-reread" in signal_vocabulary()
