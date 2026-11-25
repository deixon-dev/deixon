"""Fact defects: weakref and constructor-typed receivers, script files decided by structure, direct calls linking
companions, and pattern detail kept whole. Fixtures are synthetic and read statically, never run."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.index.concurrency import concurrency_facts, script_files
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import (SCRIPT_LABEL, SliceChoiceRefused, choose_slices, propose_slices,
                                            write_proposals)

FIX = Path(__file__).resolve().parent / "fixtures"


def _facts(name):
    idx = build_index(FIX / name)
    return idx, concurrency_facts(idx)


def _reach(facts, ctx_id):
    return set(facts._engine.closures[ctx_id][0])


# ----------------------------------------------------------------------------------------------
def test_weakref_proxy_receiver_is_typed_as_its_referent():
    """``HeartbeatThread(weakref.proxy(self))`` stored as ``self.coordinator``: calls and the lock through it
    resolve to the coordinator's class (a client's heartbeat thread once reached only 3 functions)."""
    _, f = _facts("facts_weakref")
    hb = "thread:wr.coord.HeartbeatThread.run"
    assert "wr.coord.Client.poll" in _reach(f, hb)
    [acq] = f.functions["wr.coord.HeartbeatThread.run"]["acquires"]
    assert acq["lock"] == "wr.coord.Coordinator._lock"           # was ?self.coordinator._lock@...
    [c] = [c for c in f.candidates if c.state == "wr.coord.Client.inflight"]
    assert hb in c.contexts


def test_weakref_ref_called_gives_its_referent():
    """``self._ref = weakref.ref(coordinator)``; ``self._ref()`` is the coordinator."""
    _, f = _facts("facts_weakref")
    assert "wr.coord.Client.send" in _reach(f, "thread:wr.coord.Watcher.run")
    calls = f.functions["wr.coord.Watcher.run"]["calls"]
    deref = [x for x in calls if x["text"] == "self._coordinator_ref"]
    assert deref and all(x["status"] == "ext" for x in deref)     # dereferencing runs no project code


def test_constructor_argument_types_the_attribute_it_is_stored_in():
    """``Coordinator(Client())`` stores ``client`` as ``self.client``; ``connect()`` is the only call site."""
    _, f = _facts("facts_weakref")
    e = f._engine.e
    assert "wr.coord.Client" in e.attr_types[("wr.coord.Coordinator", "client")]
    assert "wr.coord.Coordinator" in e.attr_types[("wr.coord.HeartbeatThread", "coordinator")]


# ----------------------------------------------------------------------------------------------
def test_script_files_are_decided_by_structure():
    idx, f = _facts("facts_scripts")
    # bench/run_bench.py: a lone file nothing imports; vendored.py: a lone file the package imports (control)
    assert script_files(idx) == {"bench/run_bench.py"}
    assert f.script_files == ["bench/run_bench.py"]
    origin = {c.id: c.origin for c in f.contexts}
    assert origin["thread:bench.run_bench.Worker.run"] == "script"
    assert origin["thread:vendored.Pump.run"] == ""
    assert origin["thread:lib.core.Sender.run"] == "" and origin["caller"] == ""


def test_script_thread_is_not_the_second_context_when_package_contexts_conflict():
    _, f = _facts("facts_scripts")
    by = {c.state: c for c in f.candidates}
    pending = by["lib.core.Client.pending"]
    assert pending.contexts == ["caller", "thread:lib.core.Sender.run"]
    assert pending.script_contexts == ["thread:bench.run_bench.Worker.run"] and not pending.script_only
    assert all(a.context != "thread:bench.run_bench.Worker.run" for p in pending.pairs for a in p)
    count = by["lib.core.Stats.count"]                  # only the script's thread conflicts with the caller
    assert count.script_only and count.depends_on_sharing
    assert any(n.startswith("script thread:") for n in count.notes)


def test_script_thread_signals_are_labelled_and_ranked_below_package_ones():
    idx, f = _facts("facts_scripts")
    res = propose_slices(idx, root=idx.root, patterns=None, history_root=None, facts=f)
    by = {p.state[0]: p for p in res}
    count = by["lib.core.Stats.count"]
    [race] = [s for s in count.signals if s.kind == "race"]
    assert SCRIPT_LABEL in race.label.split("; ") and "script thread: every second context" in race.detail
    assert all(count.rank > p.rank for p in res if p is not count)
    assert "thread:bench.run_bench.Worker.run" not in by["lib.core.Client.pending"].contexts


def test_a_pattern_in_a_script_file_is_labelled_script_code():
    idx, f = _facts("facts_scripts")
    pats = [SimpleNamespace(kind="stop-without-join", function="bench.run_bench.Worker.run", state=None,
                            evidence="the thread is started and nothing joins it", file="bench/run_bench.py", line=8),
            SimpleNamespace(kind="stop-without-join", function="lib.core.Client.close", state=None,
                            evidence="the sender thread is stopped and nothing joins it", file="lib/core.py", line=19)]
    res = propose_slices(idx, root=idx.root, patterns=lambda i: pats, history_root=None, facts=f)
    sig = {s.detail.split(" in ")[1].split(":")[0]: s for p in res for s in p.signals if s.kind == "pattern"}
    assert sig["bench.run_bench.Worker.run"].label.startswith("script code")
    assert sig["bench.run_bench.Worker.run"].contribution < sig["lib.core.Client.close"].contribution
    assert sig["lib.core.Client.close"].label == ""


# ----------------------------------------------------------------------------------------------
def _companions(tmp_path):
    root = tmp_path / "cc"
    shutil.copytree(FIX / "facts_companions", root)
    res = propose_slices(build_index(root), root=root, patterns=None, history_root=None)
    write_proposals(root, res)
    return root, res, {p.state[0].rsplit(".", 1)[-1]: p for p in res}


def test_a_direct_call_links_companions(tmp_path):
    root, res, by = _companions(tmp_path)
    conn, proto, other = by["state"], by["sent"], by["ticks"]
    inv = lambda p: set(p.functions) | {x for ws in p.writers.values() for x in ws}  # noqa: E731
    assert not inv(conn) & inv(proto)                        # nothing shared: only the call links them
    assert not (set(conn.relations["accesses"]) | set(conn.state)) & \
        (set(proto.relations["accesses"]) | set(proto.state))
    assert ["cc.net.Connection._send", "cc.net.Protocol.send_request", 30] in conn.relations["calls"]
    rest = [{"id": p.id, "reason": "x"} for p in res   # every eligible non-member needs a reason
            if p.id not in (conn.id, proto.id)]
    screen = [{"id": p.id, "verdict": "survivor", "reason": "read it"} for p in res]
    out = choose_slices(root, [conn.id], rest, companions=[[conn.id, proto.id]], screened=screen)
    [link] = out["record"]["companion_links"]
    assert link["how"] == (f"call: cc.net.Connection._send (of {conn.id}) calls cc.net.Protocol.send_request "
                           f"(of {proto.id}) at line 30")
    # control: no call, no shared item: still refused
    above = [{"id": p.id, "reason": "x"} for p in res if p.rank < max(conn.rank, other.rank)
             and p.id not in (conn.id, other.id)]
    with pytest.raises(SliceChoiceRefused, match="not linked"):
        choose_slices(root, [conn.id], above, companions=[[conn.id, other.id]], screened=screen)


# ----------------------------------------------------------------------------------------------
def test_pattern_detail_is_kept_whole():
    idx, f = _facts("facts_scripts")
    ev = " ".join(f"KafkaClient._lock taken in a cycle step {i} while holding BaseCoordinator._lock" for i in range(12))
    pats = [SimpleNamespace(kind="lock-order", function="lib.core.Client.send", state=None, evidence=ev,
                            file="lib/core.py", line=16)]
    res = propose_slices(idx, root=idx.root, patterns=lambda i: pats, history_root=None, facts=f)
    [sig] = [s for p in res for s in p.signals if s.kind == "pattern"]
    assert len(ev) > 400 and sig.detail == f"lock-order in lib.core.Client.send: {ev}"


def test_a_long_claim_is_cut_at_a_word_with_the_full_text_kept():
    idx, f = _facts("facts_companions")
    res = propose_slices(idx, root=idx.root, patterns=None, history_root=None, facts=f)
    [proto] = [p for p in res if p.state == ["cc.net.Protocol.sent"]]
    [hint] = proto.hints
    assert len(hint["full"]) > 240 and hint["full"].endswith("which matters.")
    assert hint["text"].endswith("…") and len(hint["text"]) <= 241
    body = hint["text"][:-1]
    assert hint["full"].startswith(body) and hint["full"][len(body)] == " "     # cut at a word boundary
    [claim] = [s for s in proto.signals if s.kind == "claim"]
    assert claim.detail == hint["text"]
