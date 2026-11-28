"""The TLA+ skeleton generator against the defects its users reported.

One test (or more) per defect class: S1 a per-slice skeleton declares the slice's racing state, not everything
its functions write; S2 the slice's own state is declared (a proposal's state items, and state one listed
function writes and another reads); S3 locks come from the concurrency facts' acquisitions, tagged with the
attribute the code takes; S4 only bound constants the slice reads; S5 bundle mode says it is not the default;
S6 a merge keeps the agent's spec intact; S7 no standard-module operator names, EXTENDS Integers; S8 the
proposer's ``#line`` suffix is accepted, library-held state is never a refused tag; S9 the CLI does not fail
when its reader stops early; S10 a helper only listed functions call is inlined. Each has a refuting control.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_sany
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.layout import module_spec_dir
from deixon_engine.lints.tla import lint_tags
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import generate, merge, slice_state
from deixon_engine.tla.cfg import read_cfg
from deixon_engine.tla.text import read_module

POOL = '''import threading

MAX_WORKERS = 4
FRAME_MAX_SIZE = 131072


class Pool:
    def __init__(self, server):
        self.server = server
        self.ascii = False
        self.unit = "it"
        self.ncols = 80
        self.desc = ""
        self._lock = threading.Lock()
        self._confirmation_lock = threading.Lock()
        self._running = False
        self._workers = []
        self.bytes_read = 0
        self.stats = {}

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._workers.append(threading.Thread(target=self._run))
            self.stats = {"started": 1}
            self.desc = "running"

    def stop(self):
        with self._lock:
            self._running = False
            self._cleanup()
        self.bytes_read = 0

    def _cleanup(self):
        self._workers.clear()

    def _run(self):
        while self._running:
            self.bytes_read += 1

    def confirm(self):
        with self._confirmation_lock:
            self.unit = "x"

    def append(self, x):
        self._workers.append(x)

    def head(self):
        return self._workers[0]

    def drain(self):
        self._cleanup()

    def resize(self, n):
        return min(n, MAX_WORKERS)


class Bar:
    _lock = None

    @classmethod
    def get_lock(cls):
        if cls._lock is None:
            cls._lock = threading.RLock()
        return cls._lock

    def __init__(self):
        self.n = 0
        self.last = 0

    def refresh(self):
        with self._lock:
            self.last = self.n

    def update(self, k):
        self.n += k
'''

QUEUE = '''import queue


class QueueWithShutdown(queue.Queue):
    def __init__(self):
        super().__init__()
        self._shutdown = False

    def shutdown(self):
        with self.mutex:
            self._shutdown = True
            self.queue.clear()

    def get(self):
        if self._shutdown:
            raise RuntimeError("shut down")
        return super().get()
'''


@pytest.fixture
def pkg(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "r10"
    (root / "wpkg").mkdir(parents=True)
    note_stateless(str(root), "skeleton tests run outside a run")
    (root / "wpkg" / "__init__.py").write_text("")
    (root / "wpkg" / "pool.py").write_text(POOL)
    (root / "wpkg" / "server.py").write_text(QUEUE)
    return root


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _tags(text: str) -> dict[str, list[str]]:
    mod = read_module(text)
    return {v: list(t.code) for v, (_, t) in mod.declaration_tags.items() if v in mod.variables}


SLICE = ["wpkg.pool.Pool.start", "wpkg.pool.Pool.stop", "wpkg.pool.Pool._run"]


# ---------------------------------------------------------------- S1, S2: the slice's racing state

def test_s1_a_slice_skeleton_declares_racing_state_and_names_the_rest(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    tags = _tags(sk.text)
    declared = {t for ts in tags.values() for t in ts}
    # _running: start and stop write it, _run reads it; bytes_read: _run writes it, stop writes it
    assert {"wpkg.pool.Pool._running", "wpkg.pool.Pool.bytes_read"} <= declared
    # written by one listed function only, or only in __init__: not declared, but named for the agent
    for attr in ("stats", "desc", "ascii", "unit", "ncols", "server"):
        assert f"wpkg.pool.Pool.{attr}" not in declared, attr
    assert "\\* not declared: wpkg.pool.Pool.stats (written by Pool.start)" in sk.text
    assert "wpkg.pool.Pool.stats" in sk.slice["not_declared"]
    assert set(sk.slice["declared"]) & {"wpkg.pool.Pool.stats", "wpkg.pool.Pool.desc"} == set()


def test_s2_the_proposals_state_is_declared_even_with_one_writer(pkg):
    index = build_index(pkg)
    # control: without the slice's state, stats (one writer) is not declared
    plain = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.start"], module="One")
    assert "wpkg.pool.Pool.stats" not in {t for ts in _tags(plain.text).values() for t in ts}
    sk = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.start"], module="One", state=["wpkg.pool.Pool.stats"])
    assert ["wpkg.pool.Pool.stats"] in _tags(sk.text).values()
    assert "the slice's state" in sk.slice["declared"]["wpkg.pool.Pool.stats"]


def test_s2_the_tool_reads_the_slice_record(pkg):
    d = pkg / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "sl-0123456789.yaml").write_text(
        "id: sl-0123456789\nstate:\n- wpkg.pool.Pool._workers\nfunctions:\n- wpkg.pool.Pool.start\n"
        "writers:\n  wpkg.pool.Pool._workers:\n  - wpkg.pool.Pool.start\n  - wpkg.pool.Pool._cleanup#41\n")
    out = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", slice="sl-0123456789", write=True)
    assert out["module"] == "PoolWorkers" and out["path"].endswith("PoolWorkers.tla")
    assert Path(out["path"]).parent == Path(out["spec_dir"])
    assert "wpkg.pool.Pool._workers" in out["declared"] and out["state_from"] == "facts"
    assert ["wpkg.pool.Pool._workers"] in _tags(Path(out["path"]).read_text()).values()
    refused = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", slice="sl-nope")
    assert refused["refused"] == "Refusal"


# ---------------------------------------------------------------- locks from the facts

def test_s3_the_lock_variable_is_the_attribute_the_listed_functions_acquire(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    tags = _tags(sk.text)
    assert tags.get("Pool_lock") == ["wpkg.pool.Pool._lock"]
    # the class's other lock, which no listed function takes, is not declared
    assert all("wpkg.pool.Pool._confirmation_lock" not in ts for ts in tags.values())
    # control: the function that takes it gets it
    conf = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.confirm"], module="Conf")
    assert ["wpkg.pool.Pool._confirmation_lock"] in _tags(conf.text).values()


def test_s3_a_class_attribute_lock_set_outside_init_is_tagged_not_left_to_classify(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=["wpkg.pool.Bar.refresh", "wpkg.pool.Bar.update"], module="BarSlice")
    tags = _tags(sk.text)
    assert ["wpkg.pool.Bar._lock"] in tags.values()
    assert "lock attribute could not be read" not in sk.text
    assert "wpkg.pool.Bar.n" in {t for ts in tags.values() for t in ts}       # refresh reads, update writes


# ---------------------------------------------------------------- bounds the slice reads

def test_s4_only_constants_a_listed_function_reads_are_bounds(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    assert "MaxWorkers" not in read_module(sk.text).constants and "FrameMaxSize" not in sk.text
    rs = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.resize"], module="Resize")
    assert "MaxWorkers" in read_module(rs.text).constants


# ---------------------------------------------------------------- bundle mode

def test_s5_bundle_mode_says_per_slice_is_the_default(pkg):
    out = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg")
    assert "one spec per slice" in out["note"] and "declared" not in out
    assert "Bundle skeleton: one placeholder per exported operation" in out["text"]
    per = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", functions=SLICE, module="PoolSlice")
    assert "note" not in per and "Bundle skeleton" not in per["text"]


# ---------------------------------------------------------------- merge onto the agent's spec

AGENT = '''---- MODULE PoolSlice ----
\\* The agent's pool model: the loop thread and one caller.
EXTENDS Integers, FiniteSets

CONSTANTS
    \\* @origin agent
    Loop

VARIABLES
    \\* @origin agent
    \\* @code wpkg.pool.Pool._running
    running_flag,
    \\* @origin agent
    pc

\\* @origin agent
Caller == 2

\\* @origin agent
Threads == {Loop, Caller}

\\* @origin agent
vars == <<running_flag, pc>>

\\* @origin agent
Init == running_flag = FALSE /\\ pc = [t \\in Threads |-> "start"]

\\* @origin agent
\\* @code wpkg.pool.Pool.stop
StopIt(t) == /\\ t = Caller /\\ pc[t] = "start" /\\ running_flag' = FALSE /\\ pc' = [pc EXCEPT ![t] = "done"]

\\* @origin agent
Next == \\E t \\in Threads : StopIt(t)

\\* @origin agent
Spec == Init /\\ [][Next]_vars
====
'''


def test_s6_merge_keeps_the_agents_spec_and_adds_no_variable_it_did_not_declare(pkg, tmp_path):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    gen = read_module(sk.text)
    assert "running" in gen.variables and "Threads" in gen.constants      # what the merge must leave out
    res = merge(AGENT, sk.text, index)
    mod = read_module(res.text)
    assert "The agent's pool model" in res.text and "header" in res.kept
    assert "Threads" not in mod.constants and mod.definitions["Threads"].tags.origin == "agent"
    # running models Pool._running, which the agent's running_flag already models
    assert "running" not in mod.variables
    assert any(s.startswith("VARIABLE running: your variable running_flag") for s in res.skipped)
    # declarations the agent's spec lacks (deleted, or never there) are not added back
    assert set(mod.variables) == {"running_flag", "pc"}
    assert "Instances" not in mod.constants
    assert any(s.startswith("CONSTANT Instances: not in your spec") for s in res.skipped)
    # the agent's definitions all survive, Caller before its use, and SANY accepts the result
    assert {"Caller", "Threads", "vars", "Init", "StopIt", "Next", "Spec"} <= set(mod.definitions)
    out = tmp_path / "m" / "PoolSlice.tla"
    out.parent.mkdir()
    out.write_text(res.text)
    assert run_sany(out).ok, run_sany(out).errors
    assert merge(res.text, sk.text, index).text == res.text


def test_s6_control_a_generated_skeleton_with_no_agent_elements_is_replaced_whole(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    res = merge(sk.text, sk.text, index)
    assert res.text == sk.text and res.skipped == []


def test_s6_merge_with_every_generated_variable_skipped_does_not_crash(pkg):
    # every generated variable dropped left _keep_declarations calling next(None, None): a TypeError
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.confirm"], module="Conf")
    agent = ("---- MODULE Conf ----\nEXTENDS Integers\n\\* @origin agent\nVARIABLES x\n\n"
             "\\* @origin agent\nInit == x = 0\n\\* @origin agent\nNext == x' = x\n====\n")
    res = merge(agent, sk.text, index)
    assert "x" in read_module(res.text).variables


def test_s6_the_tool_merges_through_aliases_of_one_object(pkg):
    index = build_index(pkg)
    d = module_spec_dir(index, ("wpkg",))
    d.mkdir(parents=True)
    (d / "PoolSlice.tla").write_text(AGENT)
    out = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", functions=SLICE, module="PoolSlice", write=True)
    text = Path(out["path"]).read_text()
    assert "The agent's pool model" in text and "running_flag" in read_module(text).variables
    assert "running" not in read_module(text).variables and out["skipped"]


# ---------------------------------------------------------------- names

def test_s7_no_action_takes_a_standard_operator_name_and_integers_is_extended(pkg, tmp_path):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.append", "wpkg.pool.Pool.head"], module="Ops")
    mod = read_module(sk.text)
    assert {"AppendOp", "HeadOp"} <= set(mod.definitions) and not {"Append", "Head"} & set(mod.definitions)
    assert mod.definitions["AppendOp"].tags.code == ["wpkg.pool.Pool.append"]
    assert mod.extends[0] == "Integers"
    p = tmp_path / "Ops.tla"
    p.write_text(sk.text.replace("EXTENDS Integers, FiniteSets", "EXTENDS Integers, FiniteSets, Sequences"))
    assert run_sany(p).ok, run_sany(p).errors           # Sequences can be added: no clash
    p.write_text(p.read_text().replace("AppendOp", "Append"))
    assert not run_sany(p).ok                            # the old name: Append defined twice


# ---------------------------------------------------------------- names the tool used to refuse

def test_s8_a_proposer_site_suffix_is_accepted_and_stripped(pkg):
    out = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", functions=["wpkg.pool.Pool.stop#33"],
                                     module="Stop")
    assert "refused" not in out, out
    assert read_module(out["text"]).definitions["Stop"].tags.code == ["wpkg.pool.Pool.stop"]
    bad = _tool("generate_skeleton")(root=str(pkg), bundle="wpkg", functions=["wpkg.pool.Pool.nope#3"])
    assert bad["refused"] == "Refusal"                   # control: a name the index lacks is still refused


def test_s8_state_inside_a_library_base_class_is_never_a_refused_tag(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=["wpkg.server.QueueWithShutdown.shutdown",
                                               "wpkg.server.QueueWithShutdown.get"], module="Shut")
    mod = read_module(sk.text)
    refs = {r for ts in _tags(sk.text).values() for r in ts}
    assert "wpkg.server.QueueWithShutdown._shutdown" in refs   # the racing flag is declared
    assert all(index.resolve(r) is not None for r in refs)
    cited = {r for d in mod.definitions.values() for r in d.tags.code} | refs
    assert all(index.resolve(r) is not None for r in cited)
    assert lint_tags(mod, read_cfg(""), code_symbols=cited) == []


# ---------------------------------------------------------------- the CLI's exit status

def test_s9_the_cli_exits_0_when_its_reader_stops_early(pkg, monkeypatch):
    from deixon_engine.mcp import cli
    r, w = os.pipe()
    os.close(r)                                          # the reader is gone, as after `| head`
    out = os.fdopen(w, "w")
    monkeypatch.setattr(sys, "stdout", out)
    args = '{"root": "%s", "bundle": "wpkg", "functions": ["wpkg.pool.Pool.stop"], "module": "Stop", ' \
           '"write": true}' % pkg
    code = cli.main(["generate_skeleton", args])
    assert code == 0
    assert (module_spec_dir(build_index(pkg), ("wpkg",)) / "Stop.tla").exists()
    monkeypatch.undo()
    try:
        out.close()
    except OSError:
        pass


# ---------------------------------------------------------------- helpers

def test_s10_a_helper_only_listed_functions_call_is_inlined_into_their_actions(pkg):
    index = build_index(pkg)
    fns = ["wpkg.pool.Pool.start", "wpkg.pool.Pool.stop", "wpkg.pool.Pool._cleanup"]
    sk = generate(index, ("wpkg",), functions=fns, module="Inl")
    # _cleanup is also called by drain(), which is not listed: it keeps its own action (the control)
    assert "Cleanup" in read_module(sk.text).definitions and sk.slice["inlined"] == {}
    st = slice_state(index, ["wpkg.pool.Pool.stop", "wpkg.pool.Pool._cleanup", "wpkg.pool.Pool.drain"],
                     facts=concurrency_facts(index))
    assert st.inlined == {"wpkg.pool.Pool._cleanup": ["wpkg.pool.Pool.drain", "wpkg.pool.Pool.stop"]}
    sk = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.stop", "wpkg.pool.Pool._cleanup",
                                               "wpkg.pool.Pool.drain"], module="Inl")
    mod = read_module(sk.text)
    # the inlined helper keeps a placeholder of its own, marked "inlined into" its hosts (users often split
    # inlined helpers back out); its hosts' actions still cite it
    assert mod.definitions["Cleanup"].tags.code == ["wpkg.pool.Pool._cleanup"] and "inlined into Drain, Stop" in sk.text
    assert mod.definitions["Stop"].tags.code == ["wpkg.pool.Pool.stop", "wpkg.pool.Pool._cleanup"]
    assert mod.definitions["Drain"].tags.code == ["wpkg.pool.Pool.drain", "wpkg.pool.Pool._cleanup"]
    assert "\\* inlined helper: wpkg.pool.Pool._cleanup has no step of its own" in sk.text


def test_s6_a_generated_variable_the_agent_built_on_survives_a_narrower_regeneration(pkg, tmp_path):
    index = build_index(pkg)
    first = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    assert "running" in read_module(first.text).variables
    existing = first.text.replace("\n====\n", "\n\\* @origin agent\nIdle == running = FALSE\n\n"
                                  "\\* @origin agent\nAnyStart == \\E t \\in 1..Threads : Start(t)\n\n====\n")
    narrower = generate(index, ("wpkg",), functions=["wpkg.pool.Pool.confirm"], module="PoolSlice")
    assert "running" not in read_module(narrower.text).variables
    res = merge(existing, narrower.text, index)
    mod = read_module(res.text)
    assert "running" in mod.variables and "Idle" in mod.definitions
    assert "Start" in mod.definitions and "Start" in res.kept       # a generated placeholder the agent uses
    assert "running" in mod.definitions["vars"].body
    out = tmp_path / "c" / "PoolSlice.tla"
    out.parent.mkdir()
    out.write_text(res.text)
    assert run_sany(out).ok, run_sany(out).errors
    # control: without the agent's use, the variable the generation dropped is gone
    plain = merge(first.text, narrower.text, index)
    assert "running" not in read_module(plain.text).variables


def test_s2_a_generated_value_set_is_not_an_orphan_until_typeok_is_written(tmp_path):
    import shutil
    from deixon_engine.lints.tla import lint_orphan_definitions
    root = tmp_path / "courierroot"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "defects_skeleton", root)
    sk = generate(build_index(root), ("courier",))
    cfg = read_cfg("INIT Init\nNEXT Next\n")
    values = [n for n in read_module(sk.text).definitions if n.endswith("Values")]
    assert values
    assert [f for f in lint_orphan_definitions(read_module(sk.text), cfg) if f.message.split()[0] in values] == []
    bare = "\n".join(ln for ln in sk.text.splitlines() if "@not-checked a value set" not in ln)
    assert [f.message.split()[0] for f in lint_orphan_definitions(read_module(bare), cfg)
            if f.message.split()[0] in values] == values          # control: the tag is what exempts it


ORDERED = '''---- MODULE PoolSlice ----
EXTENDS Integers, FiniteSets

\\* @origin agent
VARIABLES running_flag, pc

\\* @origin agent
Caller == 2
\\* @origin agent
Run == 1

\\* @origin agent
RECURSIVE Count(_)
Count(n) == IF n = 0 THEN 0 ELSE 1 + Count(n - 1)

\\* @origin agent
RunStep(t) == /\\ t = Run /\\ running_flag' = (Count(2) > 0) /\\ UNCHANGED pc

\\* @origin agent
Init == running_flag = FALSE /\\ pc = [t \\in {Caller, Run} |-> "start"]

\\* @origin agent
Next == RunStep(Run)
====
'''


def test_s6_merge_keeps_recursive_declarations_and_defines_before_use(pkg, tmp_path):
    # Run == 1 takes the place of the generated placeholder Run(t) for Pool._run, below the actions that use it;
    # Count's RECURSIVE line used to stay behind when Count moved
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    assert "Run" in read_module(sk.text).definitions
    res = merge(ORDERED, sk.text, index)
    assert res.text.count("RECURSIVE Count(_)") == 1
    out = tmp_path / "o" / "PoolSlice.tla"
    out.parent.mkdir()
    out.write_text(res.text)
    assert run_sany(out).ok, run_sany(out).errors
    mod = read_module(res.text)
    assert mod.definitions["Run"].tags.origin == "agent" and mod.definitions["Run"].body.strip() == "1"


def test_s5_a_bundle_with_no_state_and_no_operations_still_parses(tmp_path):
    root = tmp_path / "empty"
    (root / "epkg").mkdir(parents=True)
    (root / "epkg" / "__init__.py").write_text("")
    (root / "epkg" / "_util.py").write_text("def _helper(x):\n    return x + 1\n")
    sk = generate(build_index(root), ("epkg",))
    assert read_module(sk.text).variables == [] and "VARIABLES" not in sk.text
    p = tmp_path / f"{sk.name}.tla"
    p.write_text(sk.text)
    assert run_sany(p).ok, run_sany(p).errors


def test_s6_an_untagged_definition_the_generator_never_writes_is_kept(pkg):
    index = build_index(pkg)
    sk = generate(index, ("wpkg",), functions=SLICE, module="PoolSlice")
    existing = AGENT.replace("\\* @origin agent\nNext ==",
                             "\\* @origin agent\nQuiet == running_flag = FALSE\nNoLost == Quiet => pc = pc\n\n"
                             "\\* @origin agent\nNext ==")
    assert read_module(existing).definitions["NoLost"].tags.origin is None
    res = merge(existing, sk.text, index)
    assert "NoLost" in read_module(res.text).definitions and "NoLost" not in res.removed
    # control: an untagged definition under a generated name is still the generator's to rewrite
    clash = existing.replace("NoLost == Quiet => pc = pc", "TypeOK == Quiet")
    assert read_module(merge(clash, sk.text, index).text).definitions["TypeOK"].body.strip() == "TRUE"


def test_s2_slice_record_refuses_an_unknown_slice(pkg):
    from deixon_engine.errors import Refusal
    from deixon_engine.mcp.server import _slice_record
    with pytest.raises(Refusal, match="no slice 'sl-missing'"):
        _slice_record(str(pkg), "sl-missing")
