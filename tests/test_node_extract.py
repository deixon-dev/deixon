"""The Node extractor (tree-sitter, in-process) emits raw v2 and resolves loads/calls."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.index.node_extract import extract_tree

FIX = Path(__file__).parent / "fixtures" / "node"


@pytest.fixture(scope="module")
def access():
    return extract_tree(FIX / "access")


@pytest.fixture(scope="module")
def classes():
    return extract_tree(FIX / "classes")


@pytest.fixture(scope="module")
def package():
    return extract_tree(FIX / "package")


def by_q(raw):
    return {f["q"]: f for f in raw["functions"]}


def rows(fn, line):
    return [(a["rw"], a["state"], a["via"]) for a in fn["accesses"] if a["line"] == line]


def test_nested_subscript_reads_base_and_one_item_per_level(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 8) == [("read", "loads.m", "attribute"), ("read", "loads.m", "item"),
                           ("read", "loads.m", "item")]


def test_member_object_subscript_reads_once_without_duplicates(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 9) == [("read", "loads.users", "attribute"), ("read", "loads.users", "item")]


def test_subscript_call_head_loads_the_entry_and_stays_unresolved(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 10) == [("read", "loads.callbacks", "attribute"),
                            ("read", "loads.callbacks", "item")]
    assert [c for c in fn["calls"] if c["line"] == 10] == []
    assert access["calls"]["unresolved"] == 1


def test_dotted_module_member_reads_base_and_member(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 11) == [("read", "loads.cache", "attribute"),
                            ("read", "loads.cache.limit", "attribute")]


def test_subscript_index_expression_loads(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 12) == [("read", "loads.key", "attribute"), ("read", "loads.m.k", "attribute"),
                            ("read", "loads.m.k", "item")]


def test_optional_chains_resolve_like_plain_access(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 13) == [("read", "loads.cache", "attribute"),
                            ("read", "loads.cache.limit", "attribute")]
    assert rows(fn, 14) == [("read", "loads.m", "attribute"), ("read", "loads.m", "item")]


def test_size_and_length_read_the_container(access):
    fn = by_q(access)["loads.readAll"]
    assert rows(fn, 15) == [("read", "loads.cache", "attribute")]
    assert rows(fn, 16) == [("read", "loads.users", "attribute")]


def test_member_base_subscript_store_and_load(access):
    fns = by_q(access)
    assert rows(fns["loads.Slots.put"], 21) == [("read", "loads.Slots.slots", "attribute"),
                                               ("write", "loads.Slots.slots", "item")]
    assert rows(fns["loads.Slots.get"], 22) == [("read", "loads.Slots.slots", "attribute"),
                                               ("read", "loads.Slots.slots", "item")]


@pytest.fixture(scope="module")
def dispatcher():
    return extract_tree(FIX / "dispatcher")


@pytest.fixture(scope="module")
def computed_equiv():
    return extract_tree(FIX / "computed-equiv")


def test_computed_key_writes_record_write_on_the_resolved_state(dispatcher):
    fns = by_q(dispatcher)
    assert rows(fns["pool.Pool.constructor"], 4) == [("write", "pool.Pool.symbol:bare:kOpen", "attribute"),
                                                     ("write", "pool.Pool.symbol:bare:kQueue", "attribute"),
                                                     ("read", "pool.kOpen", "attribute"),
                                                     ("read", "pool.kQueue", "attribute")]
    assert ("write", "pool.Pool.symbol:bare:kOpen", "attribute") in rows(fns["pool.Pool.acquire"], 5)
    assert ("write", "plain.Plain.key", "attribute") in rows(fns["plain.Plain.incComputed"], 5)


def test_symbol_methods_get_distinct_q_names(dispatcher):
    names = {f["q"] for f in dispatcher["functions"]}
    assert {"pool.Pool.symbol:for:dispatch", "pool.Pool.symbol:for:flush"} <= names
    assert not [q for q in names if "<anon>" in q]


def test_literal_and_computed_spellings_share_one_slot(computed_equiv):
    fns = by_q(computed_equiv)
    for m in ("store.Store.a", "store.Store.b", "store.Store.c"):
        got = [(a["rw"], a["state"], a["via"]) for a in fns[m]["accesses"]]
        assert ("write", "store.Store.items", "attribute") in got


def test_computed_ctor_assigns_declare_fields(dispatcher):
    fields = {c["name"]: [f["name"] for f in c["fields"]] for c in dispatcher["classes"]}
    assert fields["pool.Pool"] == ["symbol:bare:kOpen", "symbol:bare:kQueue"]
    assert fields["plain.Plain"] == ["count", "key"]


def test_shadowed_symbol_never_folds_to_the_registry(dispatcher):
    fns = by_q(dispatcher)
    assert fns["followups.C.m"]["accesses"] == []
    assert [a["state"] for a in fns["symshadow.S.readIt"]["accesses"]] == ["symshadow.kS"]


def test_unshadowed_inline_symbol_for_still_folds(dispatcher):
    got = rows(by_q(dispatcher)["followups.F.readInline"], 32)
    assert ("read", "followups.F.symbol:for:live", "attribute") in got


def test_symbol_namespace_literals_escape_instead_of_merging(dispatcher):
    got = rows(by_q(dispatcher)["followups.D.readBoth"], 13)
    assert ("read", "followups.D.symbol:bare:kOpen", "attribute") in got
    assert ("read", "followups.D.str:symbol:bare:kOpen", "attribute") in got


def test_ctor_body_locals_shadow_like_accesses_do(dispatcher):
    fields = {c["name"]: [f["name"] for f in c["fields"]] for c in dispatcher["classes"]}
    assert fields["followups.B"] == []
    assert by_q(dispatcher)["followups.B.constructor"]["accesses"] == []


def test_export_const_keys_fold(dispatcher):
    got = rows(by_q(dispatcher)["followups.E.readExported"], 26)
    assert ("read", "followups.E.ex", "attribute") in got


def test_subscript_through_item_falls_back_to_the_container(dispatcher):
    got = rows(by_q(dispatcher)["followups.readK"], 39)
    assert ("read", "followups.m", "item") in got
    assert not [r for r in got if r[1] == "followups.m.k"]


def test_class_bases_recorded_in_both_grammars(classes):
    bases = {c["name"]: c["bases"] for c in classes["classes"]}
    assert bases["counter.NamedCounter"] == ["Counter"]
    assert bases["super_sub.Sub"] == ["Base"]
    assert bases["super_bare.Bare"] == ["Missing"]
    assert bases["listener.Handler"] == ["lib.Listener"]


def test_super_resolves_through_an_imported_base(classes):
    fn = by_q(classes)["super_sub.Sub.run"]
    assert [(c["method"], c["recv"], c["status"], c["targets"]) for c in fn["calls"]] == \
        [("method", "super", "proj", ["super_base.Base.method"])]


def test_typed_params_resolve_shadowed_ones_stay_silent(classes):
    fns = {f["q"]: f for f in classes["functions"]}
    check = [(c["method"], c["status"], c["targets"]) for c in fns["typed.check"]["calls"]]
    assert check == [("usage", "proj", ["typed.Widget.usage"])]
    shadowed = [(c["method"], c["status"], c["targets"]) for c in fns["typed.shadowed"]["calls"]]
    assert shadowed == [("usage", "proj", ["typed.Widget.usage"])]
    assert fns["typed.untyped"]["calls"] == []


def test_super_through_an_unknown_base_is_filtered_out(classes):
    fns = by_q(classes)
    assert fns["super_bare.Bare.run"]["calls"] == []
    assert fns["super_bare.Bare.set"]["accesses"] == []  # super.x: unresolved (Python parity)
    assert classes["calls"] == {"resolved": 5, "external": 1, "unresolved": 3}


def test_ts_require_clause_is_a_whole_module_import(package):
    assert package["imports"]["src/ts_imports.ts"] == ["./dep"]


def test_ts_export_equals_marks_the_target_public(package):
    assert by_q(package)["src.ts_imports.handler"]["public"] is True


def test_import_member_and_alias_uses_emit_no_state(package):
    fns = by_q(package)
    assert fns["src.ts_imports.handler"]["accesses"] == []
    assert [(a["rw"], a["state"]) for a in fns["src.ts_imports.$init"]["accesses"]] == \
        [("read", "src.ts_imports.Ns")]


def test_reexports_are_dependency_edges_that_bind_nothing(package):
    assert package["imports"]["src/reexp.mjs"] == ["./dep2.mjs", "./dep3.mjs"]
    assert [(a["rw"], a["state"]) for a in by_q(package)["src.reexp.$init"]["accesses"]] == \
        [("read", "src.reexp.val")]


def test_extraction_is_byte_identical_across_runs():
    first = json.dumps(extract_tree(FIX / "access"), sort_keys=True)
    second = json.dumps(extract_tree(FIX / "access"), sort_keys=True)
    assert first == second


def test_extraction_is_identical_across_processes(tmp_path):
    code = ("import json, sys; from deixon_engine.index.node_extract import extract_tree; "
            "sys.stdout.write(json.dumps(extract_tree(sys.argv[1])))")
    outs = []
    for seed in ("0", "1"):
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH="src")
        r = subprocess.run([sys.executable, "-c", code, str(FIX / "classes")], capture_output=True, text=True,
                           env=env, cwd=Path(__file__).parent.parent, timeout=300)
        assert r.returncode == 0, r.stderr
        outs.append(r.stdout)
    assert outs[0] == outs[1]


def test_row_lists_come_out_sorted():
    raw = extract_tree(FIX / "access")
    assert [f["q"] for f in raw["functions"]] == sorted(f["q"] for f in raw["functions"])
    for f in raw["functions"]:
        assert [(c["line"], c["method"], c["text"]) for c in f["calls"]] == \
            sorted((c["line"], c["method"], c["text"]) for c in f["calls"])
        assert [(a["line"], a["state"], a["rw"]) for a in f["accesses"]] == \
            sorted((a["line"], a["state"], a["rw"]) for a in f["accesses"])


def test_node_modules_is_never_extracted():
    raw = extract_tree(FIX / "package")
    assert all("node_modules" not in f["path"] for f in raw["files"])
    assert all("node_modules" not in f["file"] for f in raw["functions"])


@pytest.fixture(scope="module")
def cjs():
    return extract_tree(FIX / "commonjs")


def test_assigned_classes_register_with_clean_qs(cjs):
    classes = {c["name"] for c in cjs["classes"]}
    assert {"assigned.Pool", "assigned.Helper", "assigned.Store", "store.Store"} <= classes
    fns = {f["q"]: f for f in cjs["functions"]}
    assert fns["assigned.Pool.take"]["class"] == "assigned.Pool"
    assert fns["assigned.Helper.run"]["public"] is True
    assert fns["assigned.Pool.take"]["public"] is False
    assert fns["store.Store.put"]["public"] is True
    assert fns["store.Store.put"]["class"] == "store.Store"


def test_module_vars_emit_rows_that_code_resolves(cjs, tmp_path, monkeypatch):
    assert [(v["name"], v["line"]) for v in cjs["vars"] if v["file"] == "index.js"] == \
        [("index.add", 1), ("index.count", 4), ("index.fs", 2)]
    import shutil
    from deixon_engine.index.node import node_inputs
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "commonjs"
    shutil.copytree(FIX / "commonjs", root)
    sym = node_inputs(root).index.resolve("index.count")
    assert sym is not None and sym.kind == "global" and (sym.start, sym.file) == (4, "index.js")


def test_assigned_class_this_accesses(cjs):
    fns = {f["q"]: f for f in cjs["functions"]}
    take = [(a["rw"], a["state"], a["via"]) for a in fns["assigned.Pool.take"]["accesses"]]
    assert ("read", "assigned.Pool.free", "attribute") in take
    put = [(a["rw"], a["state"], a["via"]) for a in fns["store.Store.put"]["accesses"]]
    assert ("read", "store.Store.items", "attribute") in put
    get = fns["assigned.Store.get"]["accesses"]
    assert get == []                        # this[k]: dynamic subscript, unresolvable


@pytest.fixture(scope="module")
def flows():
    return extract_tree(FIX / "workers")


def _ops(raw, file):
    return sorted(((o["op"], o.get("sab"), o["line"]) for o in raw["shared"]["ops"] if o["file"] == file),
                  key=lambda t: (t[0], t[2]))


def _msgs(raw, file, kind):
    key = {"send": "sends", "handler": "handlers", "channel": "channels"}[kind]
    return sorted((m["line"], m.get("via")) for m in raw["messages"][key] if m["file"] == file)


def test_mutating_calls_write_their_receiver(flows):
    fns = {f["q"]: f for f in flows["functions"]}
    submit = [(a["rw"], a["state"], a["via"]) for a in fns["timers.submit"]["accesses"]]
    assert ("write", "timers.workers", "attribute") in submit
    assert ("read", "timers.workers", "attribute") in submit


def test_field_held_sab_resolves_through_the_view(flows):
    ops = _ops(flows, "sab_flow.js")
    assert [o[0] for o in ops] == ["add", "load", "load"]
    assert ops[0][1] == ops[1][1] and ops[0][1] is not None
    assert ops[0][1].startswith("sab_flow.sab.")
    assert ops[2][1] is None                    # this.plain is a number, not shared


def test_field_held_worker_sends(flows):
    assert _msgs(flows, "sab_flow.js", "send") == [(12, "worker")]
    starts = [s for s in flows["starts"] if s["file"] == "sab_flow.js"]
    assert [(s["kind"], s["targets"]) for s in starts] == [("thread", ["sab_flow.$init"])]


def test_non_null_and_cast_receivers_send_and_handle(flows):
    assert _msgs(flows, "nonnull.ts", "send") == [(3, "parent"), (5, "parent")]
    assert _msgs(flows, "nonnull.ts", "handler") == [(4, "parent")]


def test_threaded_port_param_sends_but_unthreaded_stays_silent(flows):
    assert _msgs(flows, "params.js", "send") == [(3, "port"), (5, "port"), (6, "port")]
    assert _msgs(flows, "params.js", "handler") == [(11, "port")]
    assert _msgs(flows, "xemit.js", "send") == [(3, "port")]
