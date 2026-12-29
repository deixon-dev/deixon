"""The skeleton placeholders ceiling (0.8.0, docs/developer/0.8.0-placeholders-ceiling.md).

A census of the actions still ``FALSE`` is on the skeleton header, the ``generate_skeleton`` reply and every TLA+
verdict. A clean verdict on a spec that descends from a skeleton and in which no action is the agent's is refused
(``PlaceholderRefused``) on five surfaces: ``module_check``, review diff, interface recheck,
``verify_external_finding`` and ``verify_fix``; ``tla_check`` and the other callers of ``check_tla`` only carry
the census. ``scope_gap`` stops counting a placeholder's ``@code`` as modelling. S3d split steps carry their
source's origin.

Every fixture is the constructed ``pkg.jobs.Job`` package (or the repository's own oversell fixture for splits),
built inside the test. ``MUTATIONS`` replays the bite table: each row breaks one mechanism in-process and its
probe must fail.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import types
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from deixon_engine import gates
from deixon_engine import provenance as P
from deixon_engine.compose import interfaces as IF
from deixon_engine.datamodel import model as dm_model
from deixon_engine.errors import PromotionBlocked
from deixon_engine.index.python import build_index
from deixon_engine.lints import tla as tla_lints
from deixon_engine.mcp import server as srv
from deixon_engine.refine.begin import note_stateless
from deixon_engine.review import bothsides, diff
from deixon_engine.skeleton import alloy as sk_alloy
from deixon_engine.skeleton import tla as sk_tla
from deixon_engine.survey import coverage as cov
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import read_module
from deixon_engine.verdict import Verdict
from deixon_engine.workflow import split as split_mod

JOBS = '''import threading


class Job:
    def __init__(self):
        self.status = "new"
        self.count = 0
        self._lock = threading.Lock()

    def start(self):
        if self.status == "new":
            self.status = "running"

    def bump(self):
        with self._lock:
            self.count += 1

    def reset(self):
        self.count = 0

    def finish(self):
        self.status = "done"
'''

CFG = ("SPECIFICATION Spec\nINVARIANT TypeOK\nCONSTANTS\n    Threads = {t1}\n    Instances = 1\n"
       "    JobIds = {j1, j2}\n")
SLICE_FUNCTIONS = ["pkg.jobs.Job.bump", "pkg.jobs.Job.reset"]
WORKER_KILL = {"failure:worker_kill": {"answer": "yes", "elicitation": {"request_id": "el-test"}}}


# ---------------------------------------------------------------- fixtures


def job_tree(root: Path):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "jobs.py").write_text(JOBS)
    return build_index(root)


def bundle_text(index, **kw) -> str:
    return sk_tla.generate(index, index.bundles[0], **kw).text


def slice_text(index, slice_id: str | None = "sl-job1") -> str:
    return sk_tla.generate(index, index.bundles[0], functions=SLICE_FUNCTIONS, module="JobSlice",
                           slice_id=slice_id).text


def _chunks(text: str) -> list[str]:
    return text.split("\n\n")


def drop_definitions(text: str, names) -> str:
    """The text without the definition blocks of ``names`` (the generator writes one block per definition)."""
    pat = re.compile(rf"^({'|'.join(map(re.escape, names))})(\([^)]*\))? ==", re.M)
    return "\n\n".join(c for c in _chunks(text) if not pat.search(c))


def write_action(text: str, name: str, body: str, origin: str = "agent") -> str:
    """Replace the placeholder ``name`` with a written action: its @code kept, origin set, not-checked gone."""
    out = []
    for c in _chunks(text):
        m = re.search(rf"^{re.escape(name)}(\([^)]*\))? == FALSE$", c, re.M)
        if m:
            codes = [ln for ln in c.splitlines() if ln.startswith("\\* @code ")]
            c = "\n".join([f"\\* @origin {origin}", *codes, f"{name}{m.group(1) or ''} == {body}"])
        out.append(c)
    return "\n\n".join(out)


def checkable(text: str) -> str:
    """The bundle skeleton with only ``Init`` (and ``TypeOK`` and a guarded ``Done``) written: the generated
    ``StartRunning`` transition is its only live action, and the unused lock and pc variables are deleted so
    TLC can step it."""
    text = re.sub(r"    \\\* @origin generated\n    \\\* @code pkg.jobs.Job._lock\n    \\\* [^\n]*\n    Job_lock,\n",
                  "", text)
    text = re.sub(r",\n    \\\* @origin generated\n    \\\* per-thread program counter\n    pc\n", "\n", text)
    text = text.replace("vars == <<Job_lock, Job_status, pc>>", "vars == <<Job_status>>")
    text = text.replace("Init == FALSE", 'Init == Job_status = [e \\in JobIds |-> "new"]')
    text = text.replace("TypeOK == TRUE", "TypeOK == Job_status \\in [JobIds -> PkgJobsJobStatusValues]")
    text = text.replace("Next == \\/ \\E e \\in JobIds : StartRunning(e)",
                        'Done == /\\ \\A e \\in JobIds : Job_status[e] \\in {"running", "done"}\n'
                        "        /\\ UNCHANGED vars\n\n"
                        "\\* @origin generated\nNext == \\/ \\E e \\in JobIds : StartRunning(e)\n        \\/ Done")
    assert "Done ==" in text and "Job_lock" not in text
    return text


def written(text: str) -> str:
    """``checkable`` with two operations written and retagged agent (K = 2), both in Next."""
    text = checkable(text)
    text = write_action(text, "Finish", '\\E e \\in JobIds : /\\ Job_status[e] = "running"\n'
                                        '                            /\\ Job_status\' = [Job_status EXCEPT ![e] = "done"]')
    text = write_action(text, "Start", '\\E e \\in JobIds : /\\ Job_status[e] = "new"\n'
                                       '                           /\\ Job_status\' = [Job_status EXCEPT ![e] = "running"]')
    return text.replace("        \\/ Done", "        \\/ \\E t \\in Threads : Finish(t)\n"
                                           "        \\/ \\E t \\in Threads : Start(t)\n        \\/ Done")


HAND = """---- MODULE Hand ----
EXTENDS Naturals
VARIABLES
    \\* @code pkg.jobs.Job.count
    x
Init == x = 0
\\* @code pkg.jobs.Job.bump
Next == x' = x + 1
====
"""


def spec_dir(root: Path) -> Path:
    d = root / "pkg" / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    return d


def put_spec(root: Path, name: str, text: str, cfg: str = CFG) -> tuple[Path, Path]:
    d = spec_dir(root)
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(cfg)
    return d / f"{name}.tla", d / f"{name}.cfg"


def slice_record(root: Path, slice_id="sl-job1"):
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{slice_id}.yaml").write_text(yaml.safe_dump(
        {"id": slice_id, "functions": SLICE_FUNCTIONS, "writers": {"pkg.jobs.Job.count": SLICE_FUNCTIONS}}))


BAG = '''class Bag:
    def __init__(self):
        self.items = []
        self.n = 0

    def add(self, x):
        self.items.append(x)
        self.n += 1

    def clear(self):
        self.items.clear()
        self.n = 0
'''

SCHEMA_SQL = ("CREATE TABLE jobs (id INT PRIMARY KEY, code VARCHAR(8) UNIQUE);\n"
              "CREATE TABLE runs (id INT PRIMARY KEY, job_id INT REFERENCES jobs(id));\n")


def bag_tree(root: Path):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(BAG)
    return build_index(root)


def datamodel_tree(root: Path):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "jobs.py").write_text(JOBS)
    (root / "schema.sql").write_text(SCHEMA_SQL)
    return build_index(root)


def datamodel_text(root: Path) -> str:
    """A wholly generated datamodel `.als`, from the real arm (tags, sigs, a fact, a run)."""
    return dm_model.generate(datamodel_tree(root)).text


def skeleton_text(root: Path) -> str:
    """A freshly generated structural skeleton `.als` (the tagged arm)."""
    return sk_alloy.generate(bag_tree(root), "pkg.m.Bag", pattern="consistency-coherence").text


def put_als(root: Path, name: str, text: str) -> Path:
    p = root / f"{name}.als"
    p.write_text(text)
    return p


#: a pre-tagging structural skeleton: the header line and TODOs, no `@origin` tags (the shape the generator
#: wrote before per-element tagging; the predicate's header rule reads it)
PRETAGGING = """module BagStruct
-- Structural skeleton for pkg.m.Bag (pattern: consistency-coherence -- references resolve).
-- Generated by deixon_engine.skeleton.alloy. Complete the TODOs:
-- operation semantics in each Op_ predicate, and the assert body.

open util/ordering[State]

sig Thread {}
sig Elem {}

sig State {
  items: set Elem,
  n: Int
}

pred init[s: State] {
  no s.items
  s.n = 0
}

-- TODO semantics: Bag.add (frame: name every field this op does NOT change)
pred Op_add[s, s2: State, t: Thread] {
  -- TODO: preconditions and effects on the fields above
  s2.items = s.items and s2.n = s.n
}

pred step[s, s2: State] {
  some t: Thread | Op_add[s, s2, t]
}

-- @code pkg.m.Bag.add
-- the state changes only through Bag's operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 5 State, 2 Thread, 3 Elem

-- TODO claim: <one English sentence stating what must hold, in the reader's terms>
assert NoDangling {
  all s: State | s = s  -- TODO: the structural claim over the fields above
}
check NoDangling for 5 State, 2 Thread, 3 Elem
"""

#: a hand-written model: no generator marking at all (`@code` cites the code, as the skill requires, but no
#: `@code` is descent)
HAND_ALS = """module Hand
open util/ordering[State]

sig State { x: Int }

pred init[s: State] { s.x = 0 }

-- @code pkg.m.Bag.add
fact Bounded { all s: State | s.x >= 0 }

assert NeverNegative { all s: State | s.x >= 0 }
check NeverNegative for 3

run Witness { some s: State } for 3
"""


@contextlib.contextmanager
def _stubbed_check_alloy(counterexample: bool = False):
    """``check_alloy`` stubbed: no counterexample (or one, when asked) — the Alloy route's tests never run a
    solver. A manual swap (probes take no ``monkeypatch``); restored even when the probe fails."""
    real = srv.check_alloy
    cmds = [types.SimpleNamespace(counterexample={"NoDangling": ["an instance"]})] if counterexample else []
    srv.check_alloy = lambda *a, **k: (None, cmds)
    try:
        yield
    finally:
        srv.check_alloy = real


def k1(text: str) -> str:
    """The per-slice skeleton with ``Init`` and ``Bump`` written (Bump the agent's and in Next), Reset FALSE."""
    text = text.replace("Init == FALSE", "Init == count = 0")
    text = write_action(text, "Bump", "count' = count + 1 /\\ UNCHANGED <<Job_lock, pc>>")
    return text.replace("Next == FALSE", "Next == \\E t \\in Threads : Bump(t)")


def tools():
    return srv.build_server(prerequisite_problems=[])._tool_manager._tools


def _clean(name="S"):
    return Verdict(tool="tlc", outcome="clean", subject=name, bounds={}, profile="none", neighbours={})


# ---------------------------------------------------------------- probes (shared with MUTATIONS)


def probe_slice_census(tmp: Path):
    """Per-slice skeleton as generated: all placeholders, 2 of 2, on the header and in the reply."""
    ix = job_tree(tmp)
    text = slice_text(ix)
    c = cov.placeholder_census(text)
    assert (c.count, c.of, c.placeholders) == (2, 2, ("Bump", "Reset")), c
    assert cov.census_line(text) == (2, 2)
    assert "\\* placeholders when last generated or merged: 2 of 2 actions are FALSE, not in Next, not checked: " \
           "Bump, Reset" in text.splitlines()
    assert text.splitlines()[text.splitlines().index("EXTENDS Integers, FiniteSets") - 1].startswith(
        "\\* placeholders when last generated or merged: 2 of 2")


def probe_bundle_census(tmp: Path):
    """Bundle skeleton: 4 of 5; the value set is not counted; StartRunning is written but not the agent's."""
    ix = job_tree(tmp)
    c = cov.placeholder_census(bundle_text(ix))
    assert (c.count, c.of) == (4, 5), c
    assert c.placeholders == ("Bump", "Finish", "Reset", "Start")
    assert c.agent_actions == 0 and c.generated


def probe_f5_census(tmp: Path):
    """F5 worker kill, all four operations written and agent: 1 of 6, WorkerCrash named; not refused."""
    ix = job_tree(tmp)
    text = written(bundle_text(ix, temporal=WORKER_KILL))
    for op in ("Bump", "Reset"):
        text = write_action(text, op, "UNCHANGED vars")
    c = cov.placeholder_census(text)
    assert (c.count, c.of, c.placeholders) == (1, 6, ("WorkerCrash",)), c
    assert c.agent_actions == 2           # Finish and Start; Bump and Reset are written but Next never takes them
    path, _ = put_spec(tmp, "Pkg", text)
    assert sk_tla.require_agent_action(path, "clean") is None


def probe_merge_line(tmp: Path):
    """K = 1: after merge() the header reads 1 of 2."""
    ix = job_tree(tmp)
    gen = slice_text(ix)
    edited = k1(gen)
    assert cov.census_line(edited) == (2, 2)           # the line as generated, now stale
    merged = sk_tla.merge(edited, gen, ix).text
    assert cov.census_line(merged) == (1, 2), [ln for ln in merged.splitlines() if "placeholders" in ln]
    c = cov.placeholder_census(merged)
    assert (c.count, c.of, c.placeholders) == (1, 2, ("Reset",))


def probe_stale_line(tmp: Path):
    """K = 1 edited without regenerating: PLACEHOLDER-LINE-STALE names 2 of 2 against 1 of 2; gone after merge."""
    ix = job_tree(tmp)
    gen = slice_text(ix)
    edited = k1(gen)
    (tmp / "S.cfg").write_text("SPECIFICATION Spec\n")
    cfg = load_cfg(tmp / "S.cfg")
    w = [str(f) for f in tla_lints.run_warnings(None, read_module(edited), cfg)]
    assert any("PLACEHOLDER-LINE-STALE" in x and "the header says 2 of 2; the spec now has 1 of 2 (Reset)" in x
               for x in w), w
    merged = sk_tla.merge(edited, gen, ix).text
    assert tla_lints.run_warnings(None, read_module(merged), cfg) == []


DELETED_SENTENCE = "a placeholder your spec no longer defines (deleted); not added back"


def probe_merge_keeps_deletion(tmp: Path):
    """Reset deleted, Bump the agent's, regen with the last-gen record: Reset stays gone, skipped names it, and
    the header census counts it nowhere."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix)
    edited = drop_definitions(write_action(fresh, "Bump", "UNCHANGED vars"), ["Reset"])
    assert "Reset" not in read_module(edited).definitions
    res = sk_tla.merge(edited, fresh, ix, last_gen=fresh)
    assert "Reset" not in read_module(res.text).definitions, res.text
    assert res.skipped == [f"Reset: {DELETED_SENTENCE}"], res.skipped
    c = cov.placeholder_census(res.text)
    assert "Reset" not in c.placeholders
    assert cov.census_line(res.text) == (c.count, c.of)


def probe_merge_twice_regen(tmp: Path):
    """Through generate_skeleton twice: the deletion survives the second regen (the record holds generated bytes;
    merged bytes would re-plant on the second pass)."""
    job_tree(tmp)
    note_stateless(str(tmp), "placeholders ceiling test")
    gen = tools()["generate_skeleton"].fn
    first = gen(root=str(tmp), bundle="pkg", write=True)
    path = Path(first["spec_dir"]) / f"{first['module']}.tla"
    path.write_text(drop_definitions(write_action(path.read_text(), "Bump", "UNCHANGED vars"), ["Reset"]))
    for _ in ("second", "third"):
        out = gen(root=str(tmp), bundle="pkg", write=True)
        assert f"Reset: {DELETED_SENTENCE}" in out["skipped"], out
        assert "Reset" not in read_module(path.read_text()).definitions


def probe_merge_plants_new(tmp: Path):
    """A placeholder absent from the record (here Start, the record predating it, as a new function would): planted."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix)
    edited = drop_definitions(write_action(fresh, "Bump", "UNCHANGED vars"), ["Start"])
    res = sk_tla.merge(edited, fresh, ix, last_gen=drop_definitions(fresh, ["Start"]))
    assert "Start" in read_module(res.text).definitions
    assert [s for s in res.skipped if s.startswith("Start:")] == []


def probe_merge_no_record(tmp: Path):
    """No last-gen record: today's behaviour — Reset comes back (grandfathered)."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix)
    edited = drop_definitions(write_action(fresh, "Bump", "UNCHANGED vars"), ["Reset"])
    res = sk_tla.merge(edited, fresh, ix)
    assert "Reset" in read_module(res.text).definitions
    assert [s for s in res.skipped if s.startswith("Reset:")] == []


def probe_merge_empty_spec(tmp: Path):
    """No agent elements yet: every placeholder is planted (the agent-elements condition)."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix)
    res = sk_tla.merge(drop_definitions(fresh, ["Reset"]), fresh, ix, last_gen=fresh)
    assert "Reset" in read_module(res.text).definitions
    assert [s for s in res.skipped if s.startswith("Reset:")] == []


def probe_merge_modelled_precedence(tmp: Path):
    """Reset deleted AND Bump modelling reset: the modelled rule owns it with its sentence — never double-reported."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix)
    chunks = []
    for c in write_action(fresh, "Bump", "UNCHANGED vars").split("\n\n"):
        if re.search(r"^Bump(\([^)]*\))? ==", c, re.M):
            lines = c.splitlines()
            at = next(i for i, ln in enumerate(lines) if ln.startswith("\\* @code "))
            lines.insert(at + 1, "\\* @code pkg.jobs.Job.reset")
            c = "\n".join(lines)
        chunks.append(c)
    edited = drop_definitions("\n\n".join(chunks), ["Reset"])
    res = sk_tla.merge(edited, fresh, ix, last_gen=fresh)
    assert "Reset" not in read_module(res.text).definitions
    assert [s for s in res.skipped if s.startswith("Reset:")] == [
        "Reset: a placeholder for pkg.jobs.Job.reset, which an agent definition already models"], res.skipped


def probe_merge_f5(tmp: Path):
    """An F5 placeholder deleted (codeless, `@not-checked`): stays gone, named in skipped."""
    ix = job_tree(tmp)
    fresh = bundle_text(ix, temporal=WORKER_KILL)
    edited = drop_definitions(write_action(fresh, "Bump", "UNCHANGED vars"), ["WorkerCrash"])
    res = sk_tla.merge(edited, fresh, ix, last_gen=fresh)
    assert "WorkerCrash" not in read_module(res.text).definitions
    assert f"WorkerCrash: {DELETED_SENTENCE}" in res.skipped, res.skipped


def probe_scope_k1(tmp: Path):
    """K = 1, slice-linked, clean: ScopeRefused names pkg.jobs.Job.reset (its placeholder's @code models nothing)."""
    ix = job_tree(tmp)
    slice_record(tmp)
    path, _ = put_spec(tmp, "JobSlice", k1(slice_text(ix)))
    assert sk_tla.scope_gap(tmp, path, ix)["unmodelled"] == ["pkg.jobs.Job.reset"]
    with pytest.raises(sk_tla.ScopeRefused, match="pkg.jobs.Job.reset"):
        sk_tla.require_scope_covered(tmp, path, ix, "clean")


def probe_only_init_refused(tmp: Path):
    """Bundle, only Init written; and every placeholder deleted, only Init written: refused on a clean verdict,
    listed under skeletons; a violation flows."""
    ix = job_tree(tmp)
    only = checkable(bundle_text(ix))
    gone = drop_definitions(only, ["Bump", "Finish", "Reset", "Start"])
    c = cov.placeholder_census(gone)
    assert (c.count, c.of, c.agent_actions) == (0, 1, 0), c
    for name, text in (("Pkg", only), ("PkgGone", gone)):
        path, _ = put_spec(tmp, name, text)
        assert cov.is_unwritten(text)
        with pytest.raises(sk_tla.PlaceholderRefused, match="no action in it is the agent's"):
            sk_tla.require_agent_action(path, "clean")
        assert sk_tla.require_agent_action(path, "violated") is None
    row = next(r for r in cov.coverage_map(build_index(tmp)) if r.bundle == "pkg")
    assert sorted(Path(p).name for p in row.skeletons) == ["Pkg.tla", "PkgGone.tla"], row.skeletons
    assert row.specs == []
    assert row.placeholders["pkg/.deixon/PkgGone.tla"]["of"] == 1


def probe_hand_written(tmp: Path):
    """A hand-written spec with no @origin tags: not refused, not a skeleton."""
    job_tree(tmp)
    path, _ = put_spec(tmp, "Hand", HAND)
    assert not cov.is_unwritten(HAND)
    assert sk_tla.require_agent_action(path, "clean") is None
    row = next(r for r in cov.coverage_map(build_index(tmp)) if r.bundle == "pkg")
    assert row.skeletons == [] and [Path(p).name for p in row.specs] == ["Hand.tla"]


def _apalache_clean(grade):
    def run(module, mod, conf, neighbours, profile, library, length, timeout):
        return Verdict(tool="apalache", outcome="clean", subject=mod.name, bounds=dict(conf.constants),
                       profile=profile, neighbours=dict(neighbours), grade=grade), None
    return run


def probe_apalache(tmp: Path, monkeypatch):
    """module_check(backend="apalache"), both Apalache clean exits stubbed: refused on each (N1)."""
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", checkable(bundle_text(ix)))
    note_stateless(str(tmp), "placeholders ceiling test")
    monkeypatch.setattr(gates, "_apalache_eligible", lambda mod, conf: None)
    t = tools()
    for grade in ("inductive", "bounded hold"):
        monkeypatch.setattr(gates, "_run_apalache_path", _apalache_clean(grade))
        out = t["module_check"].fn(root=str(tmp), bundle="pkg", module=str(path), cfg=str(cfg), backend="apalache")
        assert out.get("refused") == "PlaceholderRefused", out


def probe_external_confirm_route(tmp: Path):
    """The bundle route of _run_external_check: a clean confirm outcome on an unwritten skeleton is refused."""
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", checkable(bundle_text(ix)))
    clean_confirm = lambda **kw: {"verdict": {"outcome": "clean"}, "confirmation": {}}  # noqa: E731
    with pytest.raises(sk_tla.PlaceholderRefused):
        srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [], clean_confirm,
                                require_written=True)
    out = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [], clean_confirm)
    assert out["verdict"] == "refuted"                 # the default stays off: a caller opts in by name


def _confirm_for(outcome, confirmation):
    def confirm(**kw):
        return {"verdict": ({"outcome": outcome} if outcome is not None else {}),
                "confirmation": dict(confirmation)}
    return confirm


def probe_bundle_names_outcomes(tmp: Path):
    """The bundle route names a non-clean confirm outcome — timeout, error, mismatch, and unknown when there is
    none — never "refuted"; the evidence stays uncertain and the reasons are carried."""
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", checkable(bundle_text(ix)))
    for outcome, reasons in (("timeout", ["the run timed out"]), ("error", ["the run errored"]),
                             ("mismatch", ["the trace does not match"]), (None, [])):
        out = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [],
                                      _confirm_for(outcome, {"reasons": list(reasons)}), require_written=True)
        assert out["verdict"] == (outcome or "unknown"), (outcome, out)
        assert out["evidence"]["level"] == "uncertain"
        assert out["reasons"] == reasons
        assert out["confirmation"] == {"reasons": list(reasons)}


def probe_bundle_named_controls(tmp: Path):
    """confirmed / violated / deadlock / clean-on-written read byte-identical (only the fall-through narrowed)."""
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", written(bundle_text(ix)))
    conf = {"verdict": "confirmed", "reasons": ["each step's writes match the code"]}
    out = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [],
                                  _confirm_for("violated", conf), require_written=True)
    assert out == {"evidence": P.evidence(level="statically-confirmed"), "verdict": "confirmed",
                   "confirmation": conf, "reasons": conf["reasons"]}
    for outcome in ("violated", "deadlock"):
        conf = {"reasons": [f"TLC {outcome}: a counterexample exists"]}
        out = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [],
                                      _confirm_for(outcome, conf), require_written=True)
        assert out == {"evidence": P.evidence(level="model-level"), "verdict": outcome,
                       "confirmation": conf, "reasons": conf["reasons"]}
    out = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [],
                                  _confirm_for("clean", {"reasons": ["the model held"]}), require_written=True)
    assert out == {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
                   "confirmation": {"reasons": ["the model held"]}, "reasons": ["the model held"]}


def probe_fix_timeout_stays_uncertain(tmp: Path):
    """A bundle-route timeout through verify_fix: uncertain with the true note, resolution open, and nothing in
    the fix log reads fixed-confirmed."""
    from deixon_engine import verify_fix as VF
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", written(bundle_text(ix)))
    rec = srv._run_external_check(str(tmp), str(path), str(cfg), None, "pkg", [],
                                  _confirm_for("timeout", {"reasons": ["the run timed out"]}),
                                  require_written=True)
    v = VF.verify(VF.FixRequest(root=str(tmp), spec=str(path), cfg=str(cfg), bundle="pkg"),
                  check=lambda: rec, log=VF.FixLog(tmp))
    assert v.verdict == "uncertain", v
    assert "could not confirm or refute" in v.note
    assert v.resolution == "open"
    assert [ln for ln in VF.FixLog(tmp).lines() if ln.get("verdict") == "fixed-confirmed"] == []


def probe_alloy_fix(tmp: Path):
    """Both refuting surfaces refuse an unwritten Alloy model: the datamodel arm, the tagged structural arm, and
    a pre-tagging skeleton (header line, no tags) — never "refuted", never fixed-confirmed, nothing recorded."""
    from deixon_engine import verify_fix as VF
    (tmp / "dm").mkdir()
    (tmp / "sk").mkdir()
    dm, sk = datamodel_text(tmp / "dm"), skeleton_text(tmp / "sk")
    assert cov.is_unwritten_alloy(dm) and cov.is_unwritten_alloy(sk) and cov.is_unwritten_alloy(PRETAGGING)
    assert "@origin" not in PRETAGGING
    note_stateless(str(tmp), "placeholders ceiling test")
    t = tools()
    vef, vf = t["verify_external_finding"].fn, t["verify_fix"].fn
    with _stubbed_check_alloy():
        dm_path = put_als(tmp, "Dm", dm)
        out = vef(root=str(tmp), text="a constructed claim: two reads race", model=str(dm_path))
        assert out.get("refused") == "PlaceholderRefused", out
        assert "Dm.als" in out.get("reason", "") and "refuted" not in str(out)
        out = vf(root=str(tmp), model=str(dm_path))
        assert out.get("refused") == "PlaceholderRefused", out
        assert "fixed-confirmed" not in str(out)
        sk_path = put_als(tmp, "Sk", sk)
        out = vef(root=str(tmp), text="a constructed claim: two reads race", model=str(sk_path))
        assert out.get("refused") == "PlaceholderRefused", out
        pre_path = put_als(tmp, "Pre", PRETAGGING)
        out = vef(root=str(tmp), text="a constructed claim: two reads race", model=str(pre_path))
        assert out.get("refused") == "PlaceholderRefused", out
    assert VF.FixLog(tmp).lines() == []


def probe_alloy_handwritten(tmp: Path):
    """A hand-written `.als` (no generator marking) is exempt: "refuted" as today, with the true note."""
    note_stateless(str(tmp), "placeholders ceiling test")
    assert not cov.is_unwritten_alloy(HAND_ALS)
    path = put_als(tmp, "Hand", HAND_ALS)
    with _stubbed_check_alloy():
        out = tools()["verify_external_finding"].fn(root=str(tmp), text="a constructed claim", model=str(path))
    assert out.get("refused") is None, out
    assert out["verdict"] == "refuted" and out["outcome"] == "uncertain", out
    assert "found no counterexample" in out["note"], out


def probe_alloy_added_assert(tmp: Path):
    """One hand-added untagged assert (+check) in a generated model counts as the agent's: "refuted"."""
    (tmp / "dm").mkdir()
    # blank-separated, so no tag governs it: adjacency under govern-until-blank would misattribute it
    text = datamodel_text(tmp / "dm").rstrip("\n") + "\n\nassert HandAdded { all x: Jobs | some x }\ncheck HandAdded for 3\n"
    assert not cov.is_unwritten_alloy(text)
    note_stateless(str(tmp), "placeholders ceiling test")
    path = put_als(tmp, "Dm", text)
    with _stubbed_check_alloy():
        out = tools()["verify_external_finding"].fn(root=str(tmp), text="a constructed claim", model=str(path))
    assert out.get("refused") is None, out
    assert out["verdict"] == "refuted", out


def probe_alloy_tagged_skeleton(tmp: Path):
    """The tagged structural arm alone: refused (the tagging-dropped mutation's probe)."""
    (tmp / "sk").mkdir()
    sk = skeleton_text(tmp / "sk")
    assert cov.is_unwritten_alloy(sk)
    note_stateless(str(tmp), "placeholders ceiling test")
    path = put_als(tmp, "Sk", sk)
    with _stubbed_check_alloy():
        out = tools()["verify_external_finding"].fn(root=str(tmp), text="a constructed claim", model=str(path))
    assert out.get("refused") == "PlaceholderRefused", out


def probe_alloy_flow(tmp: Path):
    """A generated `.als` WITH a counterexample reports violated; without require_written the refusal stays off."""
    (tmp / "dm").mkdir()
    path = put_als(tmp, "Dm", datamodel_text(tmp / "dm"))
    with _stubbed_check_alloy(counterexample=True):
        out = srv._run_external_check(str(tmp), None, None, str(path), None, [], None, require_written=True)
    assert out["verdict"] == "violated", out
    assert out["evidence"]["level"] == "model-level"
    with _stubbed_check_alloy():
        out = srv._run_external_check(str(tmp), None, None, str(path), None, [], None)
    assert out["verdict"] == "refuted", out


def probe_tla_check_out(tmp: Path):
    """tla_check is OUT: the unwritten skeleton is clean, not refused, and carries the census and states."""
    ix = job_tree(tmp)
    path, cfg = put_spec(tmp, "Pkg", checkable(bundle_text(ix)))
    out = tools()["tla_check"].fn(module=str(path), cfg=str(cfg))
    assert out.get("outcome") == "clean", out
    assert (out["placeholders"]["count"], out["placeholders"]["of"]) == (4, 5)
    assert out["distinct_states"] and out["distinct_states"] > 1


TERM_JOBS = '''class Job:
    def __init__(self):
        self.status = "new"
        self.count = 0

    def end(self):
        self.status = "ended"

    def exit(self):
        self.status = "exited"

    def bump(self):
        self.count += 1
'''
TERM_FUNCTIONS = ["pkg.jobs.Job.end", "pkg.jobs.Job.exit"]


def term_slice(tmp: Path) -> str:
    """A per-slice skeleton for two methods whose names are terminal program-counter words (End, Exit)."""
    (tmp / "pkg").mkdir(parents=True, exist_ok=True)
    (tmp / "pkg" / "__init__.py").write_text("")
    (tmp / "pkg" / "jobs.py").write_text(TERM_JOBS)
    ix = build_index(tmp)
    return sk_tla.generate(ix, ix.bundles[0], functions=TERM_FUNCTIONS, module="JobEnd", slice_id="sl-end").text


def probe_terminal_placeholders(tmp: Path):
    """End and Exit as generated are FALSE placeholders: counted by their content, not skipped by their name."""
    text = term_slice(tmp)
    c = cov.placeholder_census(text)
    assert (c.count, c.of, c.placeholders) == (2, 2, ("End", "Exit")), c
    assert cov.census_line(text) == (2, 2)
    path, _ = put_spec(tmp, "JobEnd", text.replace("Init == FALSE", "Init == TRUE"))
    with pytest.raises(sk_tla.PlaceholderRefused, match="2 of 2"):
        sk_tla.require_agent_action(path, "clean")


def probe_terminal_written(tmp: Path):
    """End and Exit written by the agent (their @code kept) and in Next: two agent actions, not refused."""
    text = term_slice(tmp).replace("Init == FALSE", "Init == TRUE")
    for op in ("End", "Exit"):
        text = write_action(text, op, "UNCHANGED vars")
    assert "Next == FALSE" in text
    text = text.replace("Next == FALSE", "Next == \\E t \\in Threads : End(t) \\/ Exit(t)")
    c = cov.placeholder_census(text)
    assert (c.count, c.of, c.agent_actions) == (0, 2, 2), c
    path, _ = put_spec(tmp, "JobEnd", text)
    assert sk_tla.require_agent_action(path, "clean") is None


def probe_unreached_stub(tmp: Path):
    """An agent definition Next never takes lifts nothing; the same definition in Next does."""
    text = checkable(bundle_text(job_tree(tmp)))
    stub = "Stutter == UNCHANGED vars\n\n\\* @origin generated\nNext =="
    text = text.replace("\\* @origin generated\nNext ==", stub)
    assert "Stutter ==" in text
    assert cov.placeholder_census(text).agent_actions == 0
    path, _ = put_spec(tmp, "Pkg", text)
    with pytest.raises(sk_tla.PlaceholderRefused):
        sk_tla.require_agent_action(path, "clean")
    taken = text.replace("        \\/ Done", "        \\/ Stutter\n        \\/ Done")
    assert cov.placeholder_census(taken).agent_actions == 1


def probe_string_prime(tmp: Path):
    """An apostrophe in a string literal or a comment is no prime; a real prime still is."""
    assert not cov._is_written_action('"job\'s state"')
    assert not cov._is_written_action('x = "a" \\* x\' later')
    assert cov._is_written_action("x' = 1 \\* it's")
    assert cov._is_written_action('x\' = "job\'s"')


def probe_split_line(tmp: Path):
    """A split of a spec whose header carries the census line leaves the line true, so no stale warning."""
    spec, cfg = _oversell(tmp, None)
    text = spec.read_text()
    stale = "\\* placeholders when last generated or merged: 0 of 9 actions are FALSE, not in Next, not checked"
    spec.write_text(text.replace("EXTENDS Integers", stale + "\nEXTENDS Integers", 1))
    out = split_mod.split_skeleton(tmp, spec, cfg, "Reserve")
    after = Path(out["module"]).read_text()
    c = cov.placeholder_census(after)
    assert cov.census_line(after) == (c.count, c.of), [ln for ln in after.splitlines() if "placeholders" in ln]
    assert tla_lints.placeholder_line_stale(read_module(after)) == []


def probe_coverage_block(tmp: Path):
    """The coverage reply's paste-ready block carries each spec's census, so the first-look byte-match covers
    it: the faithful block passes, the block with one census figure edited is refused."""
    from deixon_engine.mcp.server import coverage_report
    from deixon_engine.review.prose import CoverageRefused, require_coverage_block
    ix = job_tree(tmp)
    put_spec(tmp, "Pkg", bundle_text(ix))
    out = coverage_report(str(tmp))
    rows = [r for r in out["modules"] if r["placeholders"]]
    assert rows and rows[0]["placeholders"]["pkg/.deixon/Pkg.tla"]["count"] == 4, out["modules"]
    block = out["report_block"]
    assert '"placeholders"' in block and '"count": 4' in block, block
    require_coverage_block(tmp, "Bugs: none found.\n\n" + block)
    with pytest.raises(CoverageRefused, match="byte-match"):
        require_coverage_block(tmp, "Bugs: none found.\n\n" + block.replace('"count": 4', '"count": 3', 1))


def _oversell(tmp: Path, origin: str | None) -> tuple[Path, Path]:
    src = Path(__file__).parent / "fixtures" / "workflow_scenarios" / "oversell"
    for f in ("requirements.md", "Stock.tla", "Stock.cfg", "shop.py"):
        shutil.copy(src / f, tmp / f)
    text = (tmp / "Stock.tla").read_text()
    # Query is the generator's; Reserve is the agent's (no tag) or the generator's
    text = text.replace("\\* @req R3\n\\* @local: a query", "\\* @origin generated\n\\* @req R3\n\\* @local: a query")
    if origin:
        text = text.replace("\\* @req R1\n\\* @local: a reserve", f"\\* @origin {origin}\n\\* @req R1\n"
                                                                 "\\* @local: a reserve")
    (tmp / "Stock.tla").write_text(text)
    return tmp / "Stock.tla", tmp / "Stock.cfg"


def probe_split_of_agent_action(tmp: Path):
    """A split of an agent action: the steps carry `source origin agent`, count as the agent's, not refused."""
    spec, cfg = _oversell(tmp, None)
    out = split_mod.split_skeleton(tmp, spec, cfg, "Reserve")
    text = Path(out["module"]).read_text()
    assert text.count("Mechanical split of Reserve (S3d), source origin agent.") == 2
    c = cov.placeholder_census(text)
    assert c.agent_actions == 2 and c.generated, c
    assert sk_tla.require_agent_action(out["module"], "clean") is None


def probe_split_of_generated(tmp: Path):
    """A split of a generated transition: the steps carry `source origin generated`, 0 agent actions, refused."""
    spec, cfg = _oversell(tmp, "generated")
    out = split_mod.split_skeleton(tmp, spec, cfg, "Reserve")
    text = Path(out["module"]).read_text()
    assert text.count("Mechanical split of Reserve (S3d), source origin generated.") == 2
    assert cov.placeholder_census(text).agent_actions == 0
    with pytest.raises(sk_tla.PlaceholderRefused):
        sk_tla.require_agent_action(out["module"], "clean")


def _verify_tool(tmp: Path, tool: str, text: str, **kw):
    note_stateless(str(tmp), "placeholders ceiling test")
    path, cfg = put_spec(tmp, "Pkg", text)
    args = dict(root=str(tmp), spec=str(path), cfg=str(cfg), **kw)
    if tool == "verify_external_finding":
        args["text"] = "a constructed claim: two starts race"
    return tools()[tool].fn(**args)


def probe_vef_refused(tmp: Path):
    """verify_external_finding on the unwritten skeleton, clean: refused, never "refuted" (both routes)."""
    ix = job_tree(tmp)
    text = checkable(bundle_text(ix))
    for kw in ({}, {"bundle": "pkg"}):
        out = _verify_tool(tmp, "verify_external_finding", text, **kw)
        assert out.get("refused") == "PlaceholderRefused", out
        assert "refuted" not in str(out)


def probe_verify_fix_refused(tmp: Path):
    """verify_fix on the unwritten skeleton, clean: refused, never fixed-confirmed, nothing in the fix log."""
    from deixon_engine import verify_fix as VF
    ix = job_tree(tmp)
    text = checkable(bundle_text(ix))
    for kw in ({}, {"bundle": "pkg"}):
        out = _verify_tool(tmp, "verify_fix", text, **kw)
        assert out.get("refused") == "PlaceholderRefused", out
        assert "fixed-confirmed" not in str(out)
    assert VF.FixLog(tmp).lines() == []


# ---------------------------------------------------------------- tests


def test_per_slice_skeleton_census_and_reply(tmp_path):
    probe_slice_census(tmp_path)
    note_stateless(str(tmp_path), "placeholders ceiling test")
    out = tools()["generate_skeleton"].fn(root=str(tmp_path), bundle="pkg", functions=SLICE_FUNCTIONS,
                                          module="JobSlice")
    assert {k: out["placeholders"][k] for k in ("count", "of")} == {"count": 2, "of": 2}, out.get("placeholders")
    path, _ = put_spec(tmp_path, "JobSlice", out["text"])
    row = next(r for r in cov.coverage_map(build_index(tmp_path)) if r.bundle == "pkg")
    assert [Path(p).name for p in row.skeletons] == ["JobSlice.tla"]


def test_bundle_skeleton_census(tmp_path):
    probe_bundle_census(tmp_path)


def test_f5_failure_placeholder_counted(tmp_path):
    probe_f5_census(tmp_path)


def test_k1_census_and_merge_rewrites_the_line(tmp_path):
    probe_merge_line(tmp_path)


def test_k1_stale_line_warns_until_merged(tmp_path):
    probe_stale_line(tmp_path)


def test_merge_keeps_a_deleted_placeholder_with_its_sentence(tmp_path):
    probe_merge_keeps_deletion(tmp_path)


def test_merge_twice_regen_keeps_the_deletion(tmp_path, admitting_pool):
    probe_merge_twice_regen(tmp_path)


def test_merge_plants_a_placeholder_new_to_the_record(tmp_path):
    probe_merge_plants_new(tmp_path)


def test_merge_without_a_record_re_adds_today(tmp_path):
    probe_merge_no_record(tmp_path)


def test_merge_without_agent_elements_plants_everything(tmp_path):
    probe_merge_empty_spec(tmp_path)


def test_merge_modelled_rule_owns_a_modelled_deletion(tmp_path):
    probe_merge_modelled_precedence(tmp_path)


def test_merge_keeps_a_deleted_f5_placeholder(tmp_path):
    probe_merge_f5(tmp_path)


def test_k1_linked_clean_is_scope_refused(tmp_path):
    probe_scope_k1(tmp_path)


def test_k1_linked_narrow_scope_control(tmp_path):
    ix = job_tree(tmp_path)
    slice_record(tmp_path)
    text = k1(slice_text(ix)).replace("\\* slice: sl-job1", "\\* slice: sl-job1\n\\* narrow-scope: reset is not raced")
    path, _ = put_spec(tmp_path, "JobSlice", text)
    gap = sk_tla.require_scope_covered(tmp_path, path, ix, "clean")
    assert gap["narrow"] is True and gap["unmodelled"] == ["pkg.jobs.Job.reset"]
    assert sk_tla.require_agent_action(path, "clean") is None
    c = cov.placeholder_census(text)
    assert (c.count, c.of) == (1, 2)


def test_k2_control(tmp_path):
    ix = job_tree(tmp_path)
    slice_record(tmp_path)
    text = write_action(k1(slice_text(ix)), "Reset", "count' = 0 /\\ UNCHANGED <<Job_lock, pc>>")
    text = text.replace("Next == \\E t \\in Threads : Bump(t)", "Next == \\E t \\in Threads : Bump(t) \\/ Reset(t)")
    assert "Bump(t) \\/ Reset(t)" in text
    path, _ = put_spec(tmp_path, "JobSlice", text)
    c = cov.placeholder_census(text)
    assert (c.count, c.of, c.agent_actions) == (0, 2, 2)
    assert sk_tla.require_scope_covered(tmp_path, path, ix, "clean")["unmodelled"] == []
    assert sk_tla.require_agent_action(path, "clean") is None


def test_only_init_written_is_refused_and_a_skeleton(tmp_path):
    probe_only_init_refused(tmp_path)


def test_hand_written_spec_is_exempt(tmp_path):
    probe_hand_written(tmp_path)


def test_apalache_clean_exits_are_refused(tmp_path, monkeypatch):
    probe_apalache(tmp_path, monkeypatch)


def test_auto_escalation_never_clean_so_no_refusal(tmp_path, monkeypatch):
    """backend="auto", TLC timing out, Apalache clean: the outcome is timeout, never clean, so no refusal."""
    ix = job_tree(tmp_path)
    path, cfg = put_spec(tmp_path, "Pkg", checkable(bundle_text(ix)))
    note_stateless(str(tmp_path), "placeholders ceiling test")
    real = gates.run_tlc

    def timing_out(*a, **kw):
        run = real(*a, **kw)
        return replace(run, outcome="timeout", message="TLC timed out (stubbed)")
    monkeypatch.setattr(gates, "run_tlc", timing_out)
    monkeypatch.setattr(gates.apalache_checker, "has_apalache_annotations", lambda text: True)
    monkeypatch.setattr(gates, "_apalache_eligible", lambda mod, conf: None)
    monkeypatch.setattr(gates, "_run_apalache_path", _apalache_clean("bounded hold"))
    out = tools()["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("outcome") == "timeout", out
    assert "refused" not in out


def test_module_check_refuses_the_unwritten_skeleton_and_passes_the_written(tmp_path):
    ix = job_tree(tmp_path)
    note_stateless(str(tmp_path), "placeholders ceiling test")
    path, cfg = put_spec(tmp_path, "Pkg", checkable(bundle_text(ix)))
    t = tools()
    out = t["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("refused") == "PlaceholderRefused", out
    path.write_text(written(bundle_text(ix)))
    out = t["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("outcome") == "clean", out
    assert (out["placeholders"]["count"], out["placeholders"]["agent_actions"]) == (2, 2)


def test_violated_refused_case_still_flows(tmp_path):
    ix = job_tree(tmp_path)
    note_stateless(str(tmp_path), "placeholders ceiling test")
    text = checkable(bundle_text(ix)).replace("\\* @origin generated\nSpec ==", "\\* No job ever leaves the new state.\n"
                                                        "NeverRunning == \\A e \\in JobIds : Job_status[e] = \"new\"\n\n"
                                                        "\\* @origin generated\nSpec ==")
    path, cfg = put_spec(tmp_path, "Pkg", text, CFG + "INVARIANT NeverRunning\n")
    out = tools()["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("outcome") == "violated", out


def test_tla_check_is_out_and_carries_the_census(tmp_path):
    probe_tla_check_out(tmp_path)


def test_verify_external_finding_refuses_the_unwritten_skeleton(tmp_path):
    probe_vef_refused(tmp_path)


def test_verify_external_finding_confirm_route_clean_is_refused(tmp_path):
    probe_external_confirm_route(tmp_path)


def test_bundle_route_names_non_clean_outcomes(tmp_path):
    probe_bundle_names_outcomes(tmp_path)


def test_bundle_route_clean_and_decided_controls(tmp_path):
    probe_bundle_named_controls(tmp_path)


def test_bundle_timeout_through_verify_fix_stays_uncertain(tmp_path):
    probe_fix_timeout_stays_uncertain(tmp_path)


def test_alloy_unwritten_models_are_refused_on_both_surfaces(tmp_path, admitting_pool):
    probe_alloy_fix(tmp_path)


def test_alloy_hand_written_model_is_exempt(tmp_path, admitting_pool):
    probe_alloy_handwritten(tmp_path)


def test_alloy_hand_added_assert_lifts_the_refusal(tmp_path, admitting_pool):
    probe_alloy_added_assert(tmp_path)


def test_alloy_tagged_structural_arm_is_refused(tmp_path, admitting_pool):
    probe_alloy_tagged_skeleton(tmp_path)


def test_alloy_counterexample_flows_and_default_stays_off(tmp_path):
    probe_alloy_flow(tmp_path)


def test_verify_external_finding_written_control(tmp_path):
    ix = job_tree(tmp_path)
    out = _verify_tool(tmp_path, "verify_external_finding", written(bundle_text(ix)))
    assert "refused" not in out, out
    assert "refuted" in str(out) and "uncertain" in str(out), out


def test_verify_fix_refuses_the_unwritten_skeleton(tmp_path):
    probe_verify_fix_refused(tmp_path)


def test_verify_fix_written_control_and_model_changed(tmp_path):
    ix = job_tree(tmp_path)
    text = written(bundle_text(ix))
    out = _verify_tool(tmp_path, "verify_fix", text)
    assert out.get("verdict") == "fixed-confirmed", out
    out = _verify_tool(tmp_path, "verify_fix", checkable(bundle_text(ix)), original_spec_text=text)
    assert out.get("verdict") == "model-changed", out


def test_review_side_with_no_agent_action_is_refused(tmp_path):
    ix = job_tree(tmp_path)
    path, _ = put_spec(tmp_path, "Pkg", checkable(bundle_text(ix)))
    head = diff._check(ix, ix.bundles[0], path, None)
    assert "no action in it is the agent's" in head.get("refused", ""), head
    path.write_text(written(bundle_text(ix)))
    base = diff._check(build_index(tmp_path), ix.bundles[0], path, None)
    assert base.get("outcome") == "clean", base
    assert bothsides._direction(head, base) == "unknown"


def test_interface_recheck_client_with_no_agent_action_blocks(tmp_path, monkeypatch):
    client = tmp_path / "client"
    ix = job_tree(client)
    path, cfg = put_spec(client, "Pkg", checkable(bundle_text(ix)))
    reg = types.SimpleNamespace(root=tmp_path / "reg", put_mutable=lambda key, data: None)
    (reg.root / "interfaces" / "prov" / "v2").mkdir(parents=True)
    waivers: list[dict] = []
    monkeypatch.setattr(IF, "registry_for", lambda root: reg)
    monkeypatch.setattr(IF, "stale_dependants", lambda root, p, v: [{"client": "pkg", "client_root_id": "c1"}])
    monkeypatch.setattr(IF, "recheck_plan", lambda tree, p, v: {"checks": [
        {"tool": "module_check", "module": str(path), "cfg": str(cfg)}]})
    import deixon_engine.compose.check as CK
    import deixon_engine.workflow.active as WA
    monkeypatch.setattr(CK, "check_module_spec", lambda *a, **kw: (_clean("Pkg"), None, []))
    monkeypatch.setattr(WA, "read_waivers", lambda tree: waivers)
    with pytest.raises(PromotionBlocked, match="pkg: inconclusive"):
        IF.promote(tmp_path, "prov", "v2", {"c1": client})
    waivers.append({"subject": "recheck", "provider": "prov", "version": "v2"})
    out = IF.promote(tmp_path, "prov", "v2", {"c1": client})
    assert out["waived"] == ["pkg"]
    waivers.clear()
    path.write_text(written(bundle_text(ix)))
    out = IF.promote(tmp_path, "prov", "v2", {"c1": client})
    assert out["rechecked"]["pkg"]["verdict"] == "pass"


def test_terminal_named_placeholders_are_counted(tmp_path):
    probe_terminal_placeholders(tmp_path)


def test_terminal_named_agent_actions_lift_the_refusal(tmp_path):
    probe_terminal_written(tmp_path)


def test_a_definition_next_never_takes_lifts_nothing(tmp_path):
    probe_unreached_stub(tmp_path)


def test_a_quoted_apostrophe_is_no_prime(tmp_path):
    probe_string_prime(tmp_path)


def test_split_refreshes_the_census_line(tmp_path):
    probe_split_line(tmp_path)


def test_the_coverage_byte_match_covers_the_census(tmp_path):
    probe_coverage_block(tmp_path)


def test_split_of_an_agent_action_counts_as_the_agents(tmp_path):
    probe_split_of_agent_action(tmp_path)


def test_split_of_a_generated_transition_is_refused(tmp_path):
    probe_split_of_generated(tmp_path)


def test_split_step_without_the_suffix_counts_as_generated(tmp_path):
    spec, cfg = _oversell(tmp_path, None)
    out = split_mod.split_skeleton(tmp_path, spec, cfg, "Reserve")
    p = Path(out["module"])
    p.write_text(p.read_text().replace(", source origin agent.", "."))
    assert cov.placeholder_census(p.read_text()).agent_actions == 0
    with pytest.raises(sk_tla.PlaceholderRefused):
        sk_tla.require_agent_action(p, "clean")


# ---------------------------------------------------------------- bite proof: MUTATIONS replay

CENSUS = "deixon_engine.survey.coverage"
SKEL = "deixon_engine.skeleton.tla"
SERVER = "deixon_engine.mcp.server"
GATES = "deixon_engine.gates"
LINTS = "deixon_engine.lints.tla"
SPLIT = "deixon_engine.workflow.split"
VF = "deixon_engine.verify_fix"
SKEL_ALLOY = "deixon_engine.skeleton.alloy"

MUTATIONS = {
    "coverage-row-drops-the-census": {
        "edits": [(CENSUS, "        rows[-1].placeholders = {p.relative_to", "        rows[-1].placeholders = {} if True else {p.relative_to")],
        "probe": probe_coverage_block},
    "terminal-name-skips-placeholders": {
        "edits": [(CENSUS, "        if name in CENSUS_STRUCTURAL:\n            continue\n",
                   "        if name in CENSUS_STRUCTURAL or name.lower() in TERMINAL_PCS:\n            continue\n")],
        "probe": probe_terminal_placeholders},
    "terminal-name-skips-agent-actions": {
        "edits": [(CENSUS, "        if name.lower() in TERMINAL_PCS and not tags.code:\n",
                   "        if name.lower() in TERMINAL_PCS:\n")],
        "probe": probe_terminal_written},
    "unreached-definitions-count": {
        "edits": [(CENSUS, "        if reached is not None and name not in reached:\n", "        if False:\n")],
        "probe": probe_unreached_stub},
    "string-literals-kept": {
        "edits": [(CENSUS, "    code = _TAIL_COMMENT.sub(\"\", _STRING.sub('\"\"', body))\n", "    code = body\n")],
        "probe": probe_string_prime},
    "split-leaves-the-line-stale": {
        "edits": [(SPLIT, "    if CENSUS_LINE.search(text):\n", "    if False:\n")],
        "probe": probe_split_line},
    "census-counts-every-code-definition": {
        "edits": [(CENSUS, "        if not _is_written_action(body):\n            continue\n",
                   "        if not _is_written_action(body) and not tags.code:\n            continue\n")],
        "probe": probe_bundle_census},
    "census-counts-only-code-actions": {
        "edits": [(CENSUS, "            if tags.not_checked is not None:\n",
                   "            if tags.not_checked is not None and tags.code:\n")],
        "probe": probe_f5_census},
    "census-ignores-false": {
        "edits": [(CENSUS, "                of += 1\n                holders.append(name)\n", "                pass\n")],
        "probe": probe_slice_census},
    "merge-leaves-the-line-alone": {
        "edits": [(SKEL, "    text = with_census_line(text)\n    return MergeResult(", "    return MergeResult(")],
        "probe": probe_merge_line},
    "staleness-warning-removed": {
        "edits": [(LINTS, "    stale = placeholder_line_stale(mod)\n", "    stale = []\n")],
        "probe": probe_stale_line},
    "scope-gap-filter-removed": {
        "edits": [(SKEL, "        if is_placeholder(d.body or \"\", d.tags):", "        if False:")],
        "probe": probe_scope_k1},
    "generated-transitions-counted-as-agent-actions": {
        "edits": [(CENSUS, "        if tags.origin != \"generated\":\n            agent += 1\n",
                   "        if True:\n            agent += 1\n")],
        "probe": probe_only_init_refused},
    "coverage-keeps-its-own-second-half": {
        "edits": [(CENSUS, "    return is_unwritten(path.read_text())\n",
                   "    occ = definition_occurrences(path.read_text())\n"
                   "    init = [body for name, body, _ in occ if name == \"Init\"]\n"
                   "    if not init or any(b.strip() == \"FALSE\" for b in init):\n        return True\n"
                   "    tagged = [(body, tags) for name, body, tags in occ if tags.code and name not in "
                   "(\"Init\", \"Next\", \"Spec\")]\n"
                   "    return bool(tagged) and all(is_placeholder(b, t) for b, t in tagged)\n")],
        "probe": probe_only_init_refused},
    "generated-condition-dropped": {
        "edits": [(CENSUS, "    return c.generated and c.agent_actions == 0\n", "    return c.agent_actions == 0\n")],
        "probe": probe_hand_written},
    "check-before-the-tlc-exit-only": {
        "edits": [(SERVER, "            require_agent_action(module, v.outcome)      # every backend's exit, Apalache's "
                           "included\n", ""),
                  (GATES, "                      artefacts=(artefact,) if artefact else (), falsified=falsified, "
                          "unrefuted=unrefuted)\n    return verdict, run\n",
                   "                      artefacts=(artefact,) if artefact else (), falsified=falsified, "
                   "unrefuted=unrefuted)\n    from .skeleton.tla import require_agent_action\n"
                   "    require_agent_action(module, outcome)\n    return verdict, run\n")],
        "probe": "apalache"},
    "bundle-route-check-dropped": {
        "edits": [(SERVER, "                if require_written and verdict == \"clean\":\n",
                   "                if False:\n")],
        "probe": probe_external_confirm_route},
    "blanket-check-in-the-check-tla-wrapper": {
        "edits": [(GATES, "    return replace(verdict, placeholders=census), run\n",
                   "    from .skeleton.tla import require_agent_action\n"
                   "    require_agent_action(module, verdict.outcome)\n"
                   "    return replace(verdict, placeholders=census), run\n")],
        "probe": probe_tla_check_out},
    "any-split-step-counts-as-the-agents": {
        "edits": [(CENSUS, "        if src is not None and src.group(1) != \"generated\":\n",
                   "        if \"Mechanical split of\" in above:\n")],
        "probe": probe_split_of_generated},
    "split-does-not-carry-the-source-origin": {
        "edits": [(SPLIT, "(S3d), source origin {source_origin}.", "(S3d).")],
        "probe": probe_split_of_agent_action},
    "require-written-dropped-from-verify-fix": {
        "edits": [(SERVER, "lambda **kw: confirm_counterexample(**kw), require_written=True)",
                   "lambda **kw: confirm_counterexample(**kw))")],
        "probe": probe_verify_fix_refused},
    "require-written-dropped-from-verify-external-finding": {
        "edits": [(SERVER, "_confirm,\n                                           require_written=True)", "_confirm)")],
        "probe": probe_vef_refused},
    "bundle-fall-through-restored": {
        "edits": [(SERVER, '                if verdict == "clean":\n                    return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",\n                            "confirmation": conf, "reasons": conf.get("reasons") or []}\n                return {"evidence": P.evidence(level="uncertain"), "verdict": verdict or "unknown",\n                        "confirmation": conf, "reasons": conf.get("reasons") or []}\n',
                   '                return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",\n                        "confirmation": conf, "reasons": conf.get("reasons") or []}\n')],
        "probe": probe_bundle_names_outcomes},
    "verify-fix-timeout-confirms": {
        "edits": [(VF, '    if verdict == "refuted":\n        return "fixed-confirmed"\n',
                   '    if verdict in ("refuted", "timeout", "error", "unknown", "mismatch"):\n        return "fixed-confirmed"\n')],
        "probe": probe_fix_timeout_stays_uncertain},
    "alloy-branch-removed": {
        "edits": [(SKEL, '    if Path(module).suffix == ".als":\n',
                   "    if False:  # mutant: the Alloy branch never runs\n")],
        "probe": probe_alloy_fix},
    "alloy-descent-dropped": {
        "edits": [(CENSUS, "    if generated_tag:\n"
                           '        return not any(o is None or o == "agent" for o in origins)\n'
                           "    return header and not tagged\n",
                   "    return True\n")],
        "probe": probe_alloy_handwritten},
    "alloy-untagged-rule-dropped": {
        "edits": [(CENSUS, '        return not any(o is None or o == "agent" for o in origins)\n',
                   '        return not any(o == "agent" for o in origins)\n')],
        "probe": probe_alloy_added_assert},
    "skeleton-arm-tagging-dropped": {
        "edits": [(SKEL_ALLOY, '    return "-- @origin generated" + (f"  @code {code}" if code else "")\n',
                   '    return ""\n'),
                  (CENSUS, "    return header and not tagged\n", "    return False\n")],
        "probe": probe_alloy_tagged_skeleton},
    "last-gen-ignored": {
        "edits": [(SKEL, "    if last_gen is not None and (agent_defs or agent_decls):\n", "    if False:\n")],
        "probe": probe_merge_keeps_deletion},
    "record-holds-merged-bytes": {
        "edits": [(SERVER, "                    write_snapshot(root, path, res.text)\n"
                           "                    write_last_gen(root, path, sk.text)\n",
                   "                    write_snapshot(root, path, res.text)\n"
                   "                    write_last_gen(root, path, res.text)\n")],
        "probe": probe_merge_twice_regen},
    "agent-elements-condition-dropped": {
        "edits": [(SKEL, "    if last_gen is not None and (agent_defs or agent_decls):\n",
                   "    if last_gen is not None:\n")],
        "probe": probe_merge_empty_spec},
    "skipped-naming-dropped": {
        "edits": [(SKEL, '                skipped.append(f"{n}: a placeholder your spec no longer defines (deleted); not added back")\n',
                   "                pass\n")],
        "probe": probe_merge_keeps_deletion},
}


def _mutate(edits):
    """Compile each named module's source with its edits and swap the code of every module-level function it
    changes into the live function object, so every holder of the function (``from x import f`` included)
    runs the mutant. Returns the restorers."""
    import importlib
    saved = []
    by_module: dict[str, list] = {}
    for qual, old, new in edits:
        by_module.setdefault(qual, []).append((old, new))
    for qual, pairs in by_module.items():
        mod = importlib.import_module(qual)
        src = Path(mod.__file__).read_text(encoding="utf-8")
        for old, new in pairs:
            assert src.count(old) == 1, f"{qual}: the row patches {src.count(old)} places, not one: {old!r}"
            src = src.replace(old, new, 1)
        fresh = {"__name__": qual, "__package__": mod.__package__, "__file__": mod.__file__}
        exec(compile(src, mod.__file__, "exec"), fresh)
        swapped = 0
        for name, live in list(vars(mod).items()):
            new = fresh.get(name)
            if isinstance(live, types.FunctionType) and isinstance(new, types.FunctionType) \
                    and live.__module__ == qual and live.__code__ != new.__code__:
                saved.append((live, live.__code__))
                live.__code__ = new.__code__
                swapped += 1
        assert swapped, f"{qual}: the edits changed no module-level function"
    return saved


def _restore(saved):
    for live, code in reversed(saved):
        live.__code__ = code


def _run_probe(row, tmp: Path, monkeypatch):
    tmp.mkdir(parents=True)
    if row["probe"] == "apalache":
        with monkeypatch.context() as mp:
            probe_apalache(tmp, mp)
    else:
        row["probe"](tmp)


def test_every_mutation_row_bites(tmp_path, monkeypatch, admitting_pool):
    assert len(MUTATIONS) == 32
    for name, row in MUTATIONS.items():
        _run_probe(row, tmp_path / name / "healthy", monkeypatch)
        saved = _mutate(row["edits"])
        try:
            with pytest.raises((AssertionError, pytest.fail.Exception)):
                _run_probe(row, tmp_path / name / "mutant", monkeypatch)
        finally:
            _restore(saved)


def test_the_unwrapped_check_still_refuses_what_a_static_lint_rejects(fix):
    """``check_tla`` became a census wrapper; the body it wraps keeps the refusals it always raised."""
    from deixon_engine.errors import LintRejected
    d = fix / "corpus" / "TLA-CONSTRAINT"
    with pytest.raises(LintRejected) as e:
        gates._check_tla(d / "spec.tla", d / "spec.cfg", profile="none", neighbours={})
    assert "TLA-CONSTRAINT" in {f.code for f in e.value.findings}
    with pytest.raises(LintRejected):
        gates.check_tla(d / "spec.tla", d / "spec.cfg", profile="none", neighbours={})
