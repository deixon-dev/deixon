"""Engine defects spec authors hit in the skeleton generator, the coverage map and the census.

The fixture ``fixtures/defects_skeleton/courier`` is a hand-written client package that reproduces each shape; every test runs on a copy in ``tmp_path``.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_sany
from deixon_engine.index.python import build_index
from deixon_engine.layout import module_spec_dir, platform_dir
from deixon_engine.lints.tla import lint_orphan_definitions, lint_tags, next_actions
from deixon_engine.skeleton.tla import generate, merge
from deixon_engine.survey.coverage import coverage_map, spec_code_refs
from deixon_engine.tla.cfg import read_cfg
from deixon_engine.tla.text import identifiers, read_module
from deixon_engine.trace.tags import parse_tags

FIX = Path(__file__).resolve().parent / "fixtures" / "defects_skeleton"
BUNDLE = ("courier",)


@pytest.fixture
def root(tmp_path) -> Path:
    dst = tmp_path / "courierroot"
    shutil.copytree(FIX, dst)
    return dst


def _skeleton(root: Path):
    index = build_index(root)
    return index, generate(index, BUNDLE)


# ---------------------------------------------------------------- 1: unparsable files

def test_d1_skeleton_skips_a_file_python_cannot_parse_and_says_so(root):
    # a file no rewrite can read (a broken parameter list)
    (root / "courier" / "partitioner.py").write_text("def acquire(lock, timeout:\n"
                                                "    return lock.acquire(timeout=timeout)\n")
    # older client code passes ``async=`` as a keyword argument, which Python 3.7+ cannot parse as it is: the
    # Python 2 rewrite (index/py2.py) reads it now, so it is indexed and not skipped
    (root / "courier" / "legacy.py").write_text("def acquire(lock, timeout):\n"
                                           "    return lock.acquire(async=True, timeout=timeout)\n")
    index, sk = _skeleton(root)                  # used to raise SyntaxError on partitioner.py
    assert sk.skipped == ["courier/partitioner.py"]
    assert "courier/partitioner.py" in sk.text and "cannot parse" in sk.text
    assert "MODULE Courier" in sk.text
    assert "async-await-names" in index.py2_files["courier/legacy.py"]["rewrites"]
    assert "courier.legacy.acquire" in index.symbols
    assert "courier/legacy.py" not in sk.text


# ---------------------------------------------------------------- 2: tags the lints reject

def test_d2_fresh_skeleton_passes_the_tag_lints(root, tmp_path):
    index, sk = _skeleton(root)
    path = tmp_path / f"{sk.name}.tla"
    path.write_text(sk.text)
    refs = spec_code_refs(path)
    # every @code tag resolves in the code index, so code_symbols is everything the spec cites
    unresolved = sorted(r for r in refs if index.resolve(r) is None)
    assert unresolved == []
    findings = lint_tags(read_module(sk.text), read_cfg(""), code_symbols=set(refs))
    assert [f.kind for f in findings] == []


def test_d2_prose_stays_off_tag_lines_and_only_sizes_are_bounds(root):
    index, sk = _skeleton(root)
    for line in sk.text.splitlines():
        if "@code" in line or "@bound" in line:
            # the only words after a tag are its arguments
            tags = parse_tags(line)
            assert all(index.resolve(r) is not None for r in tags.code), line
            assert all(not v for _, v in tags.bound), line
    bounds = {c for line in sk.text.splitlines() for c, _ in parse_tags(line).bound}
    assert bounds == {"MaxRetries"}                     # BLATHER is a log level, not a size
    assert "code value 3" in sk.text and "the raised-bound probe checks 4" in sk.text


# ---------------------------------------------------------------- 3 + 4: FALSE stubs

def test_d3_unwritten_operation_stubs_trip_neither_orphan_nor_dead_action(root):
    _, sk = _skeleton(root)
    mod = read_module(sk.text)
    cfg = read_cfg("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    stubs = {n for n, d in mod.definitions.items() if d.body.strip() == "FALSE" and d.params}
    assert stubs == {"Get", "Stop"}
    # TLA-DEAD-ACTION is reported per next-state disjunct: an unwritten stub is not one
    assert not {a.split("(")[0].strip() for a in next_actions(mod, cfg)} & stubs
    assert not identifiers(mod.definitions["Next"].body) & stubs
    assert [f.message for f in lint_orphan_definitions(mod, cfg) if f.message.split()[0] in stubs] == []


def _write_spec(index, text: str, name: str) -> Path:
    d = module_spec_dir(index, BUNDLE)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.tla"
    p.write_text(text)
    return p


def test_d4_coverage_counts_only_operations_with_a_written_action(root):
    index, sk = _skeleton(root)
    _write_spec(index, sk.text, sk.name)
    row = next(r for r in coverage_map(build_index(root)) if r.bundle == "courier")
    assert row.exported == 2
    assert row.modelled == []                                # stubs are not models
    assert row.unmodelled == ["courier.client.Client.get", "courier.client.Client.stop"]
    refined = sk.text.replace("\\* @origin generated\n\\* @code courier.client.Client.get",
                              "\\* @origin agent\n\\* @code courier.client.Client.get") \
        .replace("Get(t) == FALSE", "Get(t) == pc[t] = \"idle\" /\\ UNCHANGED vars")
    # a body written but still tagged @not-checked is a placeholder too (the skeleton's TODO says to delete it)
    _write_spec(index, refined, sk.name)
    row = next(r for r in coverage_map(build_index(root)) if r.bundle == "courier")
    assert row.modelled == []
    refined = refined.replace("\\* @not-checked not modelled yet: the body is a placeholder\nGet(t)", "Get(t)")
    _write_spec(index, refined, sk.name)
    row = next(r for r in coverage_map(build_index(root)) if r.bundle == "courier")
    assert row.modelled == ["courier.client.Client.get"]
    assert row.unmodelled == ["courier.client.Client.stop"]


# ---------------------------------------------------------------- 5: merge keeps agent declarations

def test_d5_merge_keeps_agent_variables_constants_and_extends(root, tmp_path):
    index, sk = _skeleton(root)
    # the skeleton EXTENDS Integers, so a negative sentinel parses
    existing = sk.text.replace("EXTENDS Integers, FiniteSets", "EXTENDS Integers, FiniteSets, Sequences") \
        .replace("CONSTANTS\n", "CONSTANTS\n    \\* @origin agent  @bound MaxCompletions\n    MaxCompletions,\n", 1) \
        .replace("VARIABLES\n", "VARIABLES\n    \\* @origin agent  requests in the queue\n    queue,\n", 1)
    existing = existing.replace("\n====\n", "\n\\* @origin agent\nVARIABLES lost, seen\n\n====\n")
    assert {"queue", "lost", "seen"} <= set(read_module(existing).variables)
    res = merge(existing, sk.text, index)
    mod = read_module(res.text)
    assert {"queue", "lost", "seen"} <= set(mod.variables)
    assert "MaxCompletions" in mod.constants and "Sequences" in mod.extends
    assert "\\* @origin agent  @bound MaxCompletions" in res.text    # its comment comes with it
    assert {"VARIABLE queue", "VARIABLE lost", "VARIABLE seen", "CONSTANT MaxCompletions",
            "EXTENDS Sequences"} <= set(res.kept)
    # still one module SANY accepts, and merging again changes nothing
    path = tmp_path / f"{sk.name}.tla"
    path.write_text(res.text)
    sany = run_sany(path, library=[platform_dir()])
    assert sany.ok, sany
    assert merge(res.text, sk.text, index).text == res.text
    # a generated declaration is not duplicated, and a plain regeneration keeps nothing extra
    assert mod.variables.count("pc") == 1
    plain = merge(sk.text, sk.text, index)
    assert plain.text == sk.text and plain.kept == []      # the header's prose marks no element the agent's


# ---------------------------------------------------------------- 22: check-then-act on attributes

def test_d22_census_finds_an_attribute_check_then_act_without_a_lock(root):
    index = build_index(root)
    sites = [s for s in index.of("check-then-act") if s.module == "courier"]
    assert [(s.function, s.note) for s in sites] == [("courier.client.Client._call", "none")]
    assert sites[0].target == "courier.client.Client._state -> courier.client.Client._queue"


def test_d22_negatives_lock_held_or_attribute_never_written(root):
    index = build_index(root)
    funcs = {s.function for s in index.of("check-then-act")}
    assert "courier.client.Client._call_locked" not in funcs     # same shape under with self._lock
    assert "courier.client.Client._call_debug" not in funcs      # self.debug is set only in __init__
    assert "courier.client.Client._make_state_change" not in funcs  # checks and writes the same attribute


# ---------------------------------------------------------------- 23: values written through a parameter

def test_d23_state_values_include_literals_passed_to_the_writing_method(root):
    _, sk = _skeleton(root)
    line = next(l for l in sk.text.splitlines() if l.startswith("CourierClientClientStateValues =="))
    assert line == 'CourierClientClientStateValues == {"MISSED", "PAUSED", "UP"}'
    block = sk.text.split("CourierClientClientStateValues ==")[0].split("\n\n")[-1]
    assert "@origin generated" in block and "partial" not in block


def test_d23_a_value_the_index_cannot_read_makes_the_set_say_partial(root):
    p = root / "courier" / "client.py"
    p.write_text(p.read_text().replace("    def stop(self):\n",
                                       "    def restore(self, saved):\n        self._make_state_change(saved)\n\n"
                                       "    def stop(self):\n"))
    _, sk = _skeleton(root)
    block = sk.text.split("CourierClientClientStateValues ==")[0].split("\n\n")[-1]
    assert "partial" in block
    assert 'CourierClientClientStateValues == {"MISSED", "PAUSED", "UP"}' in sk.text
