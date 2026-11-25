"""A library call that fills an array argument writes the field passed there (``sbuf.getChars(…, lastTimeString,
0)``, say), and ``synchronized (c)`` on a local of a project type answers to ``monitor:<Type>`` when a spec's tag is
matched (as in a ``Category.callAppenders``)."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.index.java import JAR, extract
from deixon_engine.queries import JMM, JavaQueries

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

SRC = """package tg;

import java.util.Arrays;

public class Cache {
    private static final char[] text = new char[20];
    private final int[] counts = new int[4];
    private int[] other = new int[4];
    private Cache parent;

    public void fill(StringBuffer sbuf) {
        sbuf.getChars(0, sbuf.length(), text, 0);
    }

    public void copy(int[] src) {
        System.arraycopy(src, 0, counts, 0, 4);
    }

    public void reset() {
        Arrays.fill(other, 0);
    }

    public String read() {
        return String.valueOf(text);
    }

    public void local(StringBuffer sbuf) {
        char[] mine = new char[20];
        sbuf.getChars(0, sbuf.length(), mine, 0);
    }

    public void walk() {
        for (Cache c = this; c != null; c = c.parent) {
            synchronized (c) {
                c.other = null;
            }
        }
    }

    public void plain(Object o) {
        synchronized (o) {
            other = null;
        }
    }

    private java.nio.ByteBuffer bb;

    public void channel(java.nio.channels.FileChannel ch) throws java.io.IOException {
        ch.read(bb);
    }
}
"""


@pytest.fixture(scope="module")
def tg(tmp_path_factory):
    root = tmp_path_factory.mktemp("tg1") / "tree"
    (root / "src" / "main" / "java" / "tg").mkdir(parents=True)
    (root / "src" / "main" / "java" / "tg" / "Cache.java").write_text(SRC)
    raw = extract(root)
    return raw, JavaQueries(root, raw)


def _writes(raw, fn: str) -> set[tuple[str, int, str]]:
    f = next(f for f in raw["functions"] if f["q"] == f"tg.Cache.{fn}")
    return {(a["state"], a["line"], a["via"]) for a in f["accesses"] if a["rw"] == "write"}


def test_a_jdk_fill_writes_the_field_passed_as_its_destination(tg):
    raw, _ = tg
    assert ("tg.Cache.text", 12, "item") in _writes(raw, "fill")
    assert ("tg.Cache.counts", 16, "item") in _writes(raw, "copy")
    assert ("tg.Cache.other", 20, "item") in _writes(raw, "reset")


def test_other_calls_and_locals_write_no_field(tg):
    raw, _ = tg
    assert not _writes(raw, "read")
    assert not _writes(raw, "channel")                                    # read, but not a listed type
    assert not {w for w in _writes(raw, "local") if w[0].startswith("tg.Cache.")}


def test_the_fill_is_seen_where_a_step_is_located(tg):
    _, q = tg
    assert q.window([("tg.Cache.fill", 12, 13)])["writes"].get("tg.Cache.text")
    assert q.writes("tg.Cache.fill", "tg.Cache.text")


def test_a_monitor_on_a_local_of_a_project_type_answers_to_its_type(tg):
    _, q = tg
    assert q.is_lock("monitor:tg.Cache")
    assert "monitor:tg.Cache" in q.region_locks("tg.Cache.walk")
    assert "monitor:tg.Cache" in q.window([("tg.Cache.walk", 34, 36)])["locks"]
    assert "monitor:c" in q.region_locks("tg.Cache.walk")                    # its own key is kept


def test_a_monitor_on_a_local_of_a_library_type_does_not(tg):
    _, q = tg
    assert q.region_locks("tg.Cache.plain") == {"monitor:o"}


def test_the_assumption_no_longer_says_at_is_not_read():
    assert "no @at for Java" not in JMM and "@at" in JMM
