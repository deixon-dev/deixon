"""Dud-family markers (survey/markers.py): dead setters, setup-only writers,
over-merged deadlock claims, role-confined classes. Synthetic facts: no extractor."""

from types import SimpleNamespace

from deixon_engine.survey.markers import apply_markers, caller_map, mark


def _p(**kw):
    d = dict(properties=[], state=[], functions=[], writers={}, contexts=["caller"],
             markers=[], screen_assist=[], demotion="", score=4.0)
    d.update(kw)
    return SimpleNamespace(**d)


def _calls(**targets):
    return {q: {"calls": [{"targets": t} for t in ts]} for q, ts in targets.items()}


def test_dead_setter_marks_and_demotes():
    p = _p(state=["fx.Cfg.port"], functions=["fx.Cfg.getPort", "fx.Cfg.setPort"],
           writers={"fx.Cfg.port": ["fx.Cfg.setPort"]})
    fns = _calls(**{"fx.Cfg.setPort": [], "fx.Cfg.getPort": []})
    m, a = mark(p, fns, caller_map(fns))
    assert m == ["DEAD-SETTER"] and a
    apply_markers([p], SimpleNamespace(functions=fns))
    assert p.score == 1.0 and p.demotion.startswith("x0.25")


def test_live_setter_is_not_dead():
    p = _p(state=["fx.Cfg.port"], functions=["fx.Cfg.setPort"],
           writers={"fx.Cfg.port": ["fx.Cfg.setPort"]})
    fns = _calls(**{"fx.Cfg.setPort": [], "fx.App.reconfigure": [["fx.Cfg.setPort"]]})
    assert mark(p, fns, caller_map(fns))[0] == []


def test_test_only_caller_still_counts_as_dead():
    p = _p(state=["fx.Cfg.port"], functions=["fx.Cfg.setPort"],
           writers={"fx.Cfg.port": ["fx.Cfg.setPort"]})
    fns = _calls(**{"fx.Cfg.setPort": [], "fx.PortTest.check": [["fx.Cfg.setPort"]]})
    assert mark(p, fns, caller_map(fns))[0] == ["DEAD-SETTER"]


def test_unknown_writer_stays_silent():
    p = _p(state=["fx.Cfg.port"], functions=["fx.Cfg.setPort"],
           writers={"fx.Cfg.port": ["fx.Cfg.setPort"]})
    assert mark(p, {}, {})[0] == []


def test_setup_only_setter_marks():
    p = _p(state=["fx.S.port"], functions=["fx.S.setPort"],
           writers={"fx.S.port": ["fx.S.setPort"]})
    fns = _calls(**{"fx.S.setPort": [], "fx.B.build": [["fx.S.setPort"]]})
    m, _ = mark(p, fns, caller_map(fns))
    assert m == ["SETUP-ONLY"]


def test_plain_store_config_never_marks_r206():
    # caller-only plain stores read by the worker are labelled, not demoted.
    # The racy writer is reached from a mid-life path (start), never setup-only.
    p = _p(state=["fx.E.host"], functions=["fx.E.starter"],
           writers={"fx.E.host": ["fx.E.starter"]}, contexts=["caller", "worker"])
    fns = _calls(**{"fx.E.starter": [], "fx.E.start": [["fx.E.starter"]]})
    m, _ = mark(p, fns, caller_map(fns))
    assert m == []


def test_ctor_called_writer_marks_r2a():
    p = _p(state=["fx.S.n"], functions=["fx.S.refresh"],
           writers={"fx.S.n": ["fx.S.refresh"]})
    fns = _calls(**{"fx.S.refresh": [], "fx.S.<init>": [["fx.S.refresh"]]})
    m, _ = mark(p, fns, caller_map(fns))
    assert m == ["SETUP-ONLY"]


def test_same_class_caller_is_not_dead_a11():
    # A1.1: a setter the constructor calls is setup-only, not dead.
    p = _p(state=["fx.S.port"], functions=["fx.S.setPort"],
           writers={"fx.S.port": ["fx.S.setPort"]})
    fns = _calls(**{"fx.S.setPort": [], "fx.S.<init>": [["fx.S.setPort"]]})
    m, _ = mark(p, fns, caller_map(fns))
    assert m == ["SETUP-ONLY"]


def test_over_merged_deadlock_annotates_without_demoting_a21():
    fns = [f"fx.A.m{i}" for i in range(10)]
    p = _p(properties=["deadlock freedom"], state=["monitor:fx.A"], functions=fns)
    m, a = mark(p, _calls(), {})
    assert m == ["OVER-MERGED"] and any("cycle" in x for x in a)
    apply_markers([p], SimpleNamespace(functions={}))
    assert p.score == 4.0 and p.demotion == "" and p.markers == ["OVER-MERGED"]
    small = _p(properties=["deadlock freedom"], state=["monitor:fx.A"], functions=fns[:3])
    m2, a2 = mark(small, _calls(), {})
    assert m2 == [] and any("cycle" in x for x in a2)


def test_role_confined_builder_marks_a12():
    # A1.2: by name; contexts are non-discriminative so they no longer spare.
    p = _p(state=["fx.ClientBuilder.port"], functions=["fx.ClientBuilder.build"],
           writers={"fx.ClientBuilder.port": ["fx.ClientBuilder.build"]},
           contexts=["caller", "worker"])
    assert mark(p, _calls(), {})[0] == ["ROLE-CONFINED"]
    service = _p(state=["fx.AgentImpl.keys"], functions=["fx.AgentImpl.add"],
                 writers={"fx.AgentImpl.keys": ["fx.AgentImpl.add"]},
                 contexts=["caller", "agent-thread"])
    assert mark(service, _calls(), {})[0] == []


def test_builder_impl_marks_fm81():
    # some projects name builders *BuilderImpl; the end-anchored Builder
    # alternative misses them. Impl alone (AgentImpl, pinned above) stays out.
    p = _p(state=["fx.ExistsBuilderImpl.backgrounding"],
           functions=["fx.ExistsBuilderImpl.forPath"],
           writers={"fx.ExistsBuilderImpl.backgrounding": ["fx.ExistsBuilderImpl.forPath"]})
    assert mark(p, _calls(), {})[0] == ["ROLE-CONFINED"]


def test_pool_entry_is_not_role_confined_fm83():
    # Entry conflates pairs with shared slots; PoolEntry.lastAccessed
    # is a true race window and must never demote.
    p = _p(state=["fx.PoolEntry.lastAccessed"],
           functions=["fx.HikariPool.getConnection", "fx.PoolEntry.recycle"],
           writers={"fx.PoolEntry.lastAccessed": ["fx.PoolEntry.recycle"]})
    assert mark(p, _calls(), {})[0] == []


def test_buffered_stream_is_not_role_confined_fm83():
    # per-channel streams are shared (session/user threads); a stale-install
    # window sits on one and must never demote.
    p = _p(state=["fx.BufferedIoOutputStream.currentWrite"],
           functions=["fx.BufferedIoOutputStream.startWriting"],
           writers={"fx.BufferedIoOutputStream.currentWrite":
                    ["fx.BufferedIoOutputStream.startWriting"]})
    assert mark(p, _calls(), {})[0] == []


def test_client_prefix_is_not_a_cli_role_a12fix():
    # A1.2-fix: Cli would substring-match Client*, the commonest library prefix.
    p = _p(state=["fx.ClientSession.auth"], functions=["fx.ClientSession.auth"],
           writers={"fx.ClientSession.auth": ["fx.ClientSession.auth"]})
    assert mark(p, _calls(), {})[0] == []


def test_readonly_framing_annotates_without_demoting():
    p = _p(state=["fx.A.n"], functions=["fx.A.getN", "fx.A.toString"])
    m, a = mark(p, _calls(), {})
    assert m == [] and any("read-only" in x for x in a)
    apply_markers([p], SimpleNamespace(functions={}))
    assert p.score == 4.0 and p.screen_assist == a
