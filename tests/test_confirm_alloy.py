"""Static confirmation of an Alloy code-model counterexample.

F1-F6: each fixture below carries its predicted verdict, fixed before the mechanism ran.
"""
import sys
import subprocess
import os

import shutil
import textwrap
from pathlib import Path

import pytest

from deixon_engine.confirm_alloy import ConfirmAlloyRefused, confirm_alloy_instance
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

BAG_CODE = '''\
class Bag:
    def __init__(self):
        self.items = []
        self.n = 0

    def add(self, x):
        self.items.append(x)

    def fill(self, x):
        self.add(x)
'''

BAG_MODEL = '''\
module BagStruct
open util/ordering[State]
sig Elem {}
sig State { items: set Elem, n: Int }
pred init[s: State] { no s.items and s.n = 0 }
-- @code pkg.m.Bag.add
pred Op_add[s, s2: State] {
  some e: Elem - s.items | s2.items = s.items + e
  s2.n = s.n
}
-- @code pkg.m.Bag.add
fact Trace {
  init[first]
  all s: State - last | Op_add[s, s.next]
}
run Witness { some s: State | some s.items } for 3 State, 3 Elem, 4 Int
assert NMatches { all s: State | #(s.items) = s.n }
check NMatches for 3 State, 3 Elem, 4 Int
'''

GHOST_MODEL = BAG_MODEL.replace(
    "sig State { items: set Elem, n: Int }",
    "sig State { items: set Elem, n: Int, ghost: set Elem }").replace(
    "pred init[s: State] { no s.items and s.n = 0 }",
    "pred init[s: State] { no s.items and s.n = 0 and no s.ghost }").replace(
    "  s2.n = s.n\n}",
    "  s2.n = s.n and s2.ghost = s.ghost\n}")

RESET_CODE = BAG_CODE + '''\
    def _reset(self):
        self.items = []
        self.n = -1
'''

RESET_MODEL = '''\
module BagStruct
open util/ordering[State]
sig Elem {}
sig State { items: set Elem, n: Int }
pred init[s: State] { no s.items and s.n = 0 }
-- @code pkg.m.Bag.add
pred Op_add[s, s2: State] {
  some e: Elem - s.items | s2.items = s.items + e
  s2.n = s.n
}
-- @code pkg.m.Bag._reset
pred Op__reset[s, s2: State] {
  no s2.items and s2.n = minus[0, 1]
}
-- @code pkg.m.Bag.add pkg.m.Bag._reset
fact Trace {
  init[first]
  all s: State - last | Op_add[s, s.next] or Op__reset[s, s.next]
}
run Witness { some s: State | s.n < 0 } for 3 State, 3 Elem, 4 Int
assert NonNeg { all s: State | s.n >= 0 }
check NonNeg for 3 State, 3 Elem, 4 Int
'''

PRIME_CODE = BAG_CODE + '''\
    def prime(self):
        return self.cache
'''

PRIME_MODEL = '''\
module BagStruct
open util/ordering[State]
sig Elem {}
sig State { items: set Elem, n: Int, cache: set Elem }
pred init[s: State] { no s.items and s.n = 0 and no s.cache }
-- @code pkg.m.Bag.add
pred Op_add[s, s2: State] {
  some e: Elem - s.items | s2.items = s.items + e
  s2.n = s.n and s2.cache = s.cache
}
-- @code pkg.m.Bag.prime
pred Op_prime[s, s2: State] {
  some e: Elem - s.cache | s2.cache = s.cache + e
  s2.items = s.items and s2.n = s.n
}
-- @code pkg.m.Bag.add pkg.m.Bag.prime
fact Trace {
  init[first]
  all s: State - last | Op_add[s, s.next] or Op_prime[s, s.next]
}
run Witness { some s: State | some s.cache } for 3 State, 3 Elem, 4 Int
assert CacheEmpty { all s: State | no s.cache }
check CacheEmpty for 3 State, 3 Elem, 4 Int
'''

GUARD_CODE = '''\
class Ctr:
    def __init__(self):
        self.n = 0

    def dec(self):
        if self.n == 0:
            return
        self.n -= 1

    def tick(self):
        self.dec()
'''

GUARD_MODEL = '''\
module CtrStruct
open util/ordering[State]
sig State { n: Int }
pred init[s: State] { s.n = 0 }
-- @code pkg.m.Ctr.dec
pred Op_dec[s, s2: State] {
  s2.n = minus[s.n, 1]
}
-- @code pkg.m.Ctr.dec
fact Trace {
  init[first]
  all s: State - last | Op_dec[s, s.next]
}
run Witness { some s: State | s.n < 0 } for 3 State, 4 Int
assert NonNeg { all s: State | s.n >= 0 }
check NonNeg for 3 State, 4 Int
'''

HOLDS_MODEL = BAG_MODEL.replace(
    "assert NMatches { all s: State | #(s.items) = s.n }",
    "assert NStaysZero { all s: State | s.n = 0 }").replace(
    "check NMatches for 3 State, 3 Elem, 4 Int",
    "check NStaysZero for 3 State, 3 Elem, 4 Int")

ROOT = Path(__file__).resolve().parents[1]


def _tree(tmp_path: Path, code: str, model: str, name: str = "M"):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(code))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    als = d / f"{name}.als"
    als.write_text(textwrap.dedent(model))
    index = build_index(str(tmp_path))
    return index, concurrency_facts(index), als


def _confirm(tmp_path: Path, code: str, model: str, label: str, name: str = "M"):
    index, facts, als = _tree(tmp_path, code, model, name)
    return confirm_alloy_instance(index, facts, als, label, timeout=120)


def test_f1_mapped_reachable_violation_confirms(tmp_path):
    c = _confirm(tmp_path, BAG_CODE, BAG_MODEL, "NMatches")
    assert c.verdict == "confirmed", [e.reason for e in c.effects]
    assert c.evidence == "statically confirmed"
    assert c.kind == "structural"
    assert c.by_runtime == {}
    assert "3 State" in c.reasons[0]


def test_f2_unmapped_atom_is_uncertain(tmp_path):
    c = _confirm(tmp_path, BAG_CODE, GHOST_MODEL, "NMatches")
    assert c.verdict == "uncertain", c.verdict
    assert any("ghost" in r for r in c.reasons), c.reasons


def test_f3_private_uncalled_op_is_uncertain(tmp_path):
    c = _confirm(tmp_path, RESET_CODE, RESET_MODEL, "NonNeg")
    assert c.verdict == "uncertain", c.verdict
    assert any("_reset" in r and "never called" in r for r in c.reasons), c.reasons


def test_f4_never_written_field_refutes(tmp_path):
    c = _confirm(tmp_path, PRIME_CODE, PRIME_MODEL, "CacheEmpty")
    assert c.verdict == "refuted", [e.reason for e in c.effects]
    assert any("closed-world" in r for r in c.reasons), c.reasons


def test_f5_impossible_guard_refutes(tmp_path):
    c = _confirm(tmp_path, GUARD_CODE, GUARD_MODEL, "NonNeg")
    assert c.verdict == "refuted", [e.reason for e in c.effects]
    assert any("returns early" in r for r in c.reasons), c.reasons


def test_f6_holding_assert_refuses(tmp_path):
    index, facts, als = _tree(tmp_path, BAG_CODE, HOLDS_MODEL)
    with pytest.raises(ConfirmAlloyRefused, match="nothing to confirm"):
        confirm_alloy_instance(index, facts, als, "NStaysZero", timeout=120)


def test_unknown_label_refuses(tmp_path):
    index, facts, als = _tree(tmp_path, BAG_CODE, BAG_MODEL)
    with pytest.raises(ConfirmAlloyRefused, match="no check named"):
        confirm_alloy_instance(index, facts, als, "NoSuchCheck", timeout=120)


def test_scope_omits_int_without_a_bitwidth():
    from deixon_engine.confirm_alloy import _scope_of
    assert _scope_of("check X for 3 State, 2 Elem", -1) == "3 State, 2 Elem"
    assert _scope_of("check X for 3 State, 4 Int", 4) == "3 State, 4 Int; 4 Int"


OMIT_CODE = '''\
class C:
    def __init__(self):
        self.items = []
        self.n = 0

    def tick(self):
        pass

    def bump(self):
        self.items.append(1)
'''

OMIT_MODEL = '''\
module CStruct
open util/ordering[State]
sig Elem {}
sig State { items: set Elem, n: Int }
pred init[s: State] { no s.items and s.n = 0 }
-- @code pkg.m.C.tick
pred Op_tick[s, s2: State] {
  s2.items = s.items and s2.n = s.n
}
-- @code pkg.m.C.tick
fact Trace {
  init[first]
  all s: State - last | Op_tick[s, s.next]
}
run Witness { some s: State | s != first } for 3 State, 3 Elem, 4 Int
assert Moves { all s: State - last | s.items != s.next.items }
check Moves for 3 State, 3 Elem, 4 Int
'''

UNDER_MODEL = OMIT_MODEL.replace("-- @code pkg.m.C.tick", "-- @code pkg.m.C.bump")


def test_stutter_attributes_to_the_one_all_frame_op(tmp_path):
    c = _confirm(tmp_path, OMIT_CODE, OMIT_MODEL, "Moves")
    assert c.verdict == "confirmed", [e.reason for e in c.effects]
    assert any("omission as coded" in e.reason for e in c.effects)


def test_framed_field_the_method_writes_is_uncertain(tmp_path):
    c = _confirm(tmp_path, OMIT_CODE, UNDER_MODEL.replace("Op_tick", "Op_bump")
                 .replace("-- @code pkg.m.C.bump", "-- @code pkg.m.C.bump"), "Moves")
    assert c.verdict == "uncertain", c.verdict
    assert any("frames what the code changes" in r for r in c.reasons), c.reasons


def test_variant_op_resolves_its_stem(tmp_path):
    model = BAG_MODEL.replace("pred Op_add[", "pred Op_add_throw[").replace(
        "Op_add[s, s.next]", "Op_add_throw[s, s.next]")
    c = _confirm(tmp_path, BAG_CODE, model, "NMatches")
    assert c.verdict == "confirmed", [e.reason for e in c.effects]
    assert any("throw-path variant" in e.reason for e in c.effects)


def test_non_vocab_variant_resolves_nothing(tmp_path):
    model = BAG_MODEL.replace("pred Op_add[", "pred Op_add_all[").replace(
        "Op_add[s, s.next]", "Op_add_all[s, s.next]")
    c = _confirm(tmp_path, BAG_CODE, model, "NMatches")
    assert c.verdict == "uncertain", c.verdict
    assert any("names no method" in r for r in c.reasons), c.reasons


ASYNC_CODE = '''\
class R:
    def __init__(self):
        self.tags = {}
        self.routes = {}

    async def unregister(self, f):
        del self.tags[f]
        await self.cancel(f)
        del self.routes[f]

    async def cancel(self, f):
        pass

    def register(self, f, t):
        self.tags[f] = t
        self.routes[f] = t
'''

ASYNC_MODEL = '''\
module RStruct
open util/ordering[State]
sig Elem {}
sig State { tags: Elem -> lone Elem, routes: Elem -> lone Elem }
pred init[s: State] { no s.tags and no s.routes }
-- @code pkg.m.R.unregister
pred Op_unregister[s, s2: State, f: Elem] {
  s2.tags = s.tags - (f <: s.tags)
  s2.routes = s.routes
}
-- @code pkg.m.R.register
pred Op_register[s, s2: State, f: Elem, t: Elem] {
  s2.tags = s.tags ++ f -> t
  s2.routes = s.routes ++ f -> t
}
-- @code pkg.m.R.register pkg.m.R.unregister
fact Trace {
  init[first]
  all s: State - last | (some f: Elem, t: Elem | Op_register[s, s.next, f, t])
    or (some f: Elem | Op_unregister[s, s.next, f])
}
run Witness { some s: State | some s.routes } for 3 State, 3 Elem
assert TagsCover { all s: State | s.routes.Elem in s.tags.Elem }
check TagsCover for 3 State, 3 Elem
'''


def test_partial_async_path_records_its_premise(tmp_path):
    c = _confirm(tmp_path, ASYNC_CODE, ASYNC_MODEL, "TagsCover")
    assert c.verdict == "confirmed", [e.reason for e in c.effects]
    assert any("throw-path" in a for a in c.assumptions), c.assumptions


def test_class_states_collect_by_owner_not_location():
    from types import SimpleNamespace

    from deixon_engine.confirm_alloy import _class_states
    facts = SimpleNamespace(functions={
        "pkg.m.Sub.reset": {"accesses": [{"state": "pkg.m.Base.a", "rw": "write", "line": 9}]},
        "pkg.m.driver": {"accesses": [{"state": "pkg.m.Base.b", "rw": "read", "line": 3}]},
        "pkg.m.Other.m": {"accesses": [{"state": "pkg.m.Other.z", "rw": "write", "line": 5}]},
    })
    assert _class_states(facts, "pkg.m.Base") == {"a": {"pkg.m.Base.a"}, "b": {"pkg.m.Base.b"}}


@pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")
def test_go_f1_parity_confirms(tmp_path):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.index.go import extract
    (tmp_path / "go.mod").write_text("module example.com/bag\n\ngo 1.21\n")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "bag.go").write_text(textwrap.dedent("""\
        package pkg

        type Bag struct {
            items []string
            n     int
        }

        func (b *Bag) Add(x string) {
            b.items = append(b.items, x)
        }

        func (b *Bag) Fill(x string) {
            b.Add(x)
        }

        func (b *Bag) Size() int {
            return b.n
        }
        """))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    als = d / "Bag.als"
    als.write_text(textwrap.dedent("""\
        module BagStruct
        open util/ordering[State]
        sig Elem {}
        sig State { items: set Elem, n: Int }
        pred init[s: State] { no s.items and s.n = 0 }
        -- @code pkg.Bag.Add
        pred Op_Add[s, s2: State] {
          some e: Elem - s.items | s2.items = s.items + e
          s2.n = s.n
        }
        -- @code pkg.Bag.Add
        fact Trace {
          init[first]
          all s: State - last | Op_Add[s, s.next]
        }
        run Witness { some s: State | some s.items } for 3 State, 3 Elem, 4 Int
        assert NMatches { all s: State | #(s.items) = s.n }
        check NMatches for 3 State, 3 Elem, 4 Int
        """))
    raw = extract(str(tmp_path))
    inp = inputs_from_raw(raw, str(tmp_path))
    c = confirm_alloy_instance(inp.index, inp.facts, als, "NMatches", timeout=180)
    assert c.verdict == "confirmed", [e.reason for e in c.effects]


def _logged(tmp_path, record):
    from deixon_engine.repro import FindingLog
    log = FindingLog(tmp_path)
    log._append("confirmations.jsonl", record)
    return log


def test_structural_defect_files_on_a_confirmed_structural_confirmation(tmp_path):
    log = _logged(tmp_path, {"id": "s1", "verdict": "confirmed", "kind": "structural",
                             "kind_reason": "a field configuration", "schedule": []})
    f = log.report(title="count drifts from collection", status="structural defect", subject="Bag",
                   property="NMatches", catalogue="relational-properties", confirmation_id="s1")
    assert f["kind"] == "structural" and f["evidence"] == "statically confirmed"
    assert f["gil_reachable"] == "n/a" and "structural defect" in f["kind_label"]


def test_f1_end_to_end_confirms_and_files(tmp_path):
    from deixon_engine.repro import FindingLog
    c = _confirm(tmp_path, BAG_CODE, BAG_MODEL, "NMatches")
    assert c.verdict == "confirmed"
    log = FindingLog(tmp_path)
    log.record_confirmation(c)
    f = log.report(title="count drifts from collection", status="structural defect", subject="Bag",
                   property="NMatches", catalogue="relational-properties", confirmation_id=c.id)
    assert f["kind"] == "structural" and f["confirmation_verdict"] == "confirmed"


def test_structural_defect_without_a_confirmation_is_refused(tmp_path):
    from deixon_engine.repro import FindingLog, FindingRefused
    with pytest.raises(FindingRefused, match="must cite a confirmed structural confirmation"):
        FindingLog(tmp_path).report(title="t", status="structural defect", subject="S", property="P",
                                    catalogue="relational-properties")


def test_structural_defect_on_an_unconfirmed_confirmation_is_refused(tmp_path):
    from deixon_engine.repro import FindingRefused
    log = _logged(tmp_path, {"id": "s2", "verdict": "uncertain", "kind": "structural",
                             "reasons": ["ghost unmapped"], "schedule": []})
    with pytest.raises(FindingRefused, match="not confirmed"):
        log.report(title="t", status="structural defect", subject="S", property="P",
                   catalogue="relational-properties", confirmation_id="s2")


def test_structural_defect_citing_a_temporal_confirmation_is_refused(tmp_path):
    from deixon_engine.repro import FindingRefused
    log = _logged(tmp_path, {"id": "t9", "verdict": "confirmed", "kind": "race",
                             "schedule": [["a", "x"], ["b", "y"]]})
    with pytest.raises(FindingRefused, match="is temporal"):
        log.report(title="t", status="structural defect", subject="S", property="P",
                   catalogue="relational-properties", confirmation_id="t9")


def test_structural_defect_citing_a_reproduction_is_refused(tmp_path):
    from deixon_engine.repro import FindingLog, FindingRefused
    log = FindingLog(tmp_path)
    log._append("reproductions.jsonl", {"id": "r1", "subject": "S", "violated": "P", "schedule": [],
                                        "copies": 1, "runs": 1, "failures": ["x"], "control": None,
                                        "error": None, "control_inconclusive": None, "reproduced": True})
    with pytest.raises(FindingRefused, match="not a reproduction run"):
        log.report(title="t", status="structural defect", subject="S", property="P",
                   catalogue="relational-properties", reproduction_id="r1")


def test_bug_citing_a_structural_confirmation_is_refused(tmp_path):
    from deixon_engine.repro import FindingRefused
    log = _logged(tmp_path, {"id": "s1", "verdict": "confirmed", "kind": "structural", "schedule": []})
    with pytest.raises(FindingRefused, match="structural defect"):
        log.report(title="t", status="bug", subject="S", property="P",
                   catalogue="relational-properties", confirmation_id="s1")


def test_a_timed_out_alloy_run_is_spec_error_not_a_verdict(monkeypatch, tmp_path):
    """A timed-out Alloy run is a SpecError, never a verdict or a confirmation."""
    import deixon_engine.gates as gates
    from deixon_engine.checker.alloy import AlloyRun
    from deixon_engine.errors import SpecError
    index, facts, als = _tree(tmp_path, BAG_CODE, BAG_MODEL)
    monkeypatch.setattr(gates, "run_alloy", lambda *a, **k: AlloyRun((), True, ""))
    with pytest.raises(SpecError, match="Alloy timed out on"):
        gates.check_alloy(als, profile="none", neighbours={}, mode="code", timeout=60, falsify=False)
    with pytest.raises(SpecError, match="Alloy timed out on"):
        confirm_alloy_instance(index, facts, als, "NMatches", timeout=60)


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "timeout-promoted-to-a-verdict": (
        "gates.py",
        '    run = run_alloy(model, timeout=timeout)\n    if run.timed_out:\n        raise SpecError(f"Alloy timed out on {m.path}")\n',
        '    run = run_alloy(model, timeout=timeout)\n    if False:   # mutation: a timed-out Alloy run is promoted to a verdict\n        raise SpecError(f"Alloy timed out on {m.path}")\n',
        "test_a_timed_out_alloy_run_is_spec_error_not_a_verdict",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"timeout-promoted-to-a-verdict"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
