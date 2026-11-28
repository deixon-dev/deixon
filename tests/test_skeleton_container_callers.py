"""A per-slice skeleton models a project container's methods inside their listed outside callers, cited in prose,
never by @code. Fixture: ``tests/fixtures/java/container``."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).parent / "fixtures" / "java" / "container"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
SLICE = ["ct.Bag.push", "ct.Bag.remove", "ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track",
         "ct.Holder.untrack"]


@pytest.fixture(scope="module")
def tools():
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _skel(tools, fns):
    import tempfile

    from deixon_engine.refine.begin import note_stateless
    work = Path(tempfile.mkdtemp(prefix="ct-")) / "container"
    shutil.copytree(ROOT, work)
    note_stateless(str(work), "container tests run outside a run")
    return tools["generate_skeleton"].fn(root=str(work), bundle="ct", functions=fns)


def _actions(text: str) -> dict[str, list[str]]:
    """action name -> its comment lines (the tags and notes above its definition)."""
    out, block = {}, []
    for ln in text.splitlines():
        if ln.startswith("\\*"):
            block.append(ln)
            continue
        m = re.match(r"(\w+)\(t\) ==", ln)
        if m:
            out[m.group(1)] = block
        block = []
    return out


def test_container_methods_are_their_outside_callers_steps(tools):
    r = _skel(tools, SLICE)
    assert r.get("container_inlined") == {"ct.Bag.push": ["ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track"],
                                               "ct.Bag.remove": ["ct.Holder.untrack"]}


def test_hosts_name_them_in_prose_never_by_code(tools):
    acts = _actions(_skel(tools, SLICE)["text"])
    for host, helper in (("Track", "Bag.push"), ("Scan", "Bag.push"), ("StackIt", "Bag.push"),
                         ("Untrack", "Bag.remove")):
        notes = "\n".join(acts[host])
        assert f"inlines {helper} through " in notes and "(a container method" in notes    # the holder between
        assert "@code ct.Bag." not in notes
    assert any("inlined into Untrack: a container method" in x for x in acts["Remove"])


def test_without_a_listed_outside_caller_a_container_method_keeps_its_step(tools):
    acts = _actions(_skel(tools, ["ct.Bag.push", "ct.Bag.remove"])["text"])
    assert not any("inlined into" in x for x in acts["Push"] + acts["Remove"])


def test_a_class_that_is_no_container_keeps_its_step(tools):
    r = _skel(tools, ["ct.Counter.bump", "ct.Holder.count"])
    assert "container_inlined" not in r
    assert not any("inlined into" in x for x in _actions(r["text"])["Bump"])


def test_a_listed_family_caller_is_climbed_through_not_a_host(tools):
    r = _skel(tools, SLICE + ["ct.Bag.add"])
    ci = r.get("container_inlined")
    assert ci["ct.Bag.push"] == ["ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track"]
    assert ci["ct.Bag.add"] == ["ct.Holder.stackIt", "ct.Holder.track"]


def test_o1a_hosts_name_the_holder_they_go_through(tools):
    r = _skel(tools, SLICE)
    assert r["container_holders"]["ct.Holder.track"] == ["items"]
    acts = _actions(r["text"])
    assert any("inlines Bag.push through items (a container method" in x for x in acts["Track"])
    assert any("inlines Bag.push through stack (a container method" in x for x in acts["StackIt"])
