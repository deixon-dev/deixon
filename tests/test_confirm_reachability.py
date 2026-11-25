"""Reachability + consequence gates in confirmation.

Fixtures: ``tests/fixtures/python/reachability/``. Each test runs real TLC and
confirms the counterexample (the pattern in ``test_confirm_one_actor.py``).

- a: attribute set only under a branch in __init__, read by an
  implicated step -> uncertain (a crash when a feature is disabled).
- b: implicated private function with no production callers ->
  uncertain; public / callback / thread-target exempt.
- c: dropped-value consequence bundle in diagnostics, no verdict
  effect (memoized, side-effect-free, unobserved).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "python" / "reachability"

SINGLE = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @code vc.cond.Plain.state
    s,
    \* @ghost
    bad,
    \* @ghost
    pc

vars == <<s, bad, pc>>

Init == s = {{}} /\ bad = FALSE /\ pc = "g0"

\* @code {code}
\* @at {at}
Go == pc = "g0" /\ bad' = TRUE /\ pc' = "done" /\ UNCHANGED s

Next == Go

Spec == Init /\ [][Next]_vars

NoBad == pc = "done" => ~bad
====
"""

RACE = r"""---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \* @code vc.cond.Plain.state
    s,
    \* @ghost
    val,
    \* @ghost
    tmp,
    \* per-thread program counter
    pc

Threads == {{"a", "b"}}

vars == <<s, val, tmp, pc>>

Init == /\ s = {{}}
        /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "read"]

\* @code {code}
\* @at {at}
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = val]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ UNCHANGED <<s, val>>

\* @code {code}
\* @at {at}
Write(t) == /\ pc[t] = "write"
            /\ val' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED <<s, tmp>>

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\/ \E t \in Threads : Read(t) \/ Write(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoLostGet == (\A t \in Threads : pc[t] = "done") => val = 2
====
"""

SETUP_GO = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @ghost
    bad,
    \* @ghost
    pc

vars == <<bad, pc>>

Init == bad = FALSE /\ pc = "setup"

\* @code {setup_code}
\* @at {setup_at}
Setup == pc = "setup" /\ pc' = "run" /\ UNCHANGED bad

\* @code {code}
\* @at {at}
Go == pc = "run" /\ bad' = TRUE /\ pc' = "done"

Next == Setup \/ Go

Spec == Init /\ [][Next]_vars

NoBad == pc = "done" => ~bad
====
"""

COUNTER = r"""---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \* @code vc.drop.WC.val
    val,
    \* @code vc.drop.WC.incr.v
    tmp,
    \* per-thread program counter
    pc

Threads == {{"a", "b"}}

vars == <<val, tmp, pc>>

TypeOK == /\ val \in 0..2
          /\ tmp \in [Threads -> 0..2]
          /\ pc \in [Threads -> {{"read", "write", "done"}}]

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "read"]

\* @code vc.drop.WC.incr
\* @at vc/drop.py: "v = self.val" within vc.drop.WC.incr
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = val]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ UNCHANGED val

\* @code vc.drop.WC.incr
\* @at vc/drop.py: "self.val = v + 1" within vc.drop.WC.incr
Write(t) == /\ pc[t] = "write"
            /\ val' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\/ \E t \in Threads : Read(t) \/ Write(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoLostUpdate == (\A t \in Threads : pc[t] = "done") => val = 2
====
"""

CASES = {
    # name: (template, code, at)
    "Vc1aCond": (SETUP_GO, "vc.cond.Widget.work",
                 'vc/cond.py: "return len(self.state)" within vc.cond.Widget.work'),
    "Vc1aPlain": (SETUP_GO, "vc.cond.Plain.work",
                  'vc/cond.py: "return len(self.state)" within vc.cond.Plain.work'),
    "Vc1aOwn": (SETUP_GO, "vc.cond.Widget.rebuild",
                'vc/cond.py: "return len(self.state)" within vc.cond.Widget.rebuild'),
    "Vc1bOrphan": (SINGLE, "vc.callers._orphan",
                   'vc/callers.py: "return 1" within vc.callers._orphan'),
    "Vc1bPublic": (SINGLE, "vc.callers.public",
                   'vc/callers.py: "return 2" within vc.callers.public'),
    "Vc1bCb": (SINGLE, "vc.callers._cb",
               'vc/callers.py: "return 3" within vc.callers._cb'),
    "Vc1bRunner": (SINGLE, "vc.callers._runner",
                   'vc/callers.py: "return 4" within vc.callers._runner'),
    "Vc1bDead": (SINGLE, "vc.callers._dead",
                 'vc/callers.py: "return 0" within vc.callers._dead'),
    "Vc1bHelped": (SINGLE, "vc.callers._help",
                   'vc/callers.py: "return 5" within vc.callers._help'),
    "Vc1cDrop": (RACE, "vc.drop.Holder.lazy",
                 'vc/drop.py: "self.pool = POOLS[conn]" within vc.drop.Holder.lazy'),
    "Vc1cLeak": (RACE, "vc.drop.Leaker.grab",
                 'vc/drop.py: "self.fd = open(" within vc.drop.Leaker.grab'),
    "Vc1cEscape": (RACE, "vc.drop.Escaper.make",
                   'vc/drop.py: "self.cur = obj" within vc.drop.Escaper.make'),
    "Vc1cOpaque": (RACE, "vc.drop.Opaque.run",
                   'vc/drop.py: "self.flag = compute()" within vc.drop.Opaque.run'),
    "Vc2cCounter": (COUNTER, "vc.drop.WC.incr", None),
}


SETUPS = {
    # name: (setup_code, setup_at) for the SETUP_GO template
    "Vc1aCond": ("vc.cond.Widget.__init__",
                 'vc/cond.py: "self.state = {}" within vc.cond.Widget.__init__'),
    "Vc1aPlain": ("vc.cond.Plain.__init__",
                  'vc/cond.py: "self.state = {}" within vc.cond.Plain.__init__'),
    "Vc1aOwn": ("vc.cond.Widget.__init__",
                'vc/cond.py: "self.state = {}" within vc.cond.Widget.__init__'),
}


@pytest.fixture(scope="module")
def specs(tmp_path_factory):
    d = tmp_path_factory.mktemp("vc1specs")
    out = {}
    for name, (tmpl, code, at) in CASES.items():
        if tmpl is SETUP_GO:
            setup_code, setup_at = SETUPS[name]
            text = tmpl.format(name=name, code=code, at=at,
                               setup_code=setup_code, setup_at=setup_at)
        else:
            text = tmpl.format(name=name, code=code, at=at)
        (d / f"{name}.tla").write_text(text)
        if tmpl is RACE:
            cfg = "SPECIFICATION Spec\nINVARIANT NoLostGet\n"
        elif tmpl is COUNTER:
            cfg = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n"
        else:
            cfg = "SPECIFICATION Spec\nINVARIANT NoBad\n"
        (d / f"{name}.cfg").write_text(cfg)
        out[name] = (d / f"{name}.tla", d / f"{name}.cfg")
    return out


@pytest.fixture(scope="module")
def index():
    return build_index(str(FIX))


def _confirm(name, specs, index):
    run = run_tlc(*specs[name])
    assert run.outcome == "invariant", (run.outcome, run.message)
    return confirm_counterexample(index, run, *specs[name])


def _reasons(c):
    return list(c.reasons) + [u for u in (c.uncertain or [])]


# a: conditional setup

def test_conditional_setup_is_uncertain(specs, index):
    c = _confirm("Vc1aCond", specs, index)
    assert c.verdict == "uncertain", (c.verdict, _reasons(c))
    assert any("Widget.state" in r and "only under" in r for r in _reasons(c)), _reasons(c)


def test_unconditional_setup_stays_confirmed(specs, index):
    c = _confirm("Vc1aPlain", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


def test_own_setup_before_use_stays_confirmed(specs, index):
    c = _confirm("Vc1aOwn", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


# b: no static caller

def test_orphan_private_is_uncertain(specs, index):
    c = _confirm("Vc1bOrphan", specs, index)
    assert c.verdict == "uncertain", (c.verdict, _reasons(c))
    assert any("_orphan" in r and "unreachable from any execution context" in r
               for r in _reasons(c)), _reasons(c)


def test_dead_chain_is_uncertain(specs, index):
    c = _confirm("Vc1bDead", specs, index)
    assert c.verdict == "uncertain", (c.verdict, _reasons(c))
    assert any("_dead" in r and "unreachable from any execution context" in r
               for r in _reasons(c)), _reasons(c)


def test_chain_to_entry_stays_confirmed(specs, index):
    c = _confirm("Vc1bHelped", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


def test_public_callerless_stays_confirmed(specs, index):
    c = _confirm("Vc1bPublic", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


def test_callback_private_stays_confirmed(specs, index):
    c = _confirm("Vc1bCb", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


def test_thread_target_stays_confirmed(specs, index):
    c = _confirm("Vc1bRunner", specs, index)
    assert c.verdict == "confirmed", (c.verdict, _reasons(c))


# b units: test-file callers do not count (production edges only)

def _fake_code(caller_rel):
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1b_checks  # noqa: F401
    return SimpleNamespace(
        fns={'m._priv': {'calls': []},
             'm.user': {'calls': [{'line': 1, 'targets': ['m._priv'], 'status': 'ok'}]}},
        facts=SimpleNamespace(contexts=[SimpleNamespace(entries=['m.user'])]),
        eng=SimpleNamespace(e=SimpleNamespace(fns={
            'm._priv': SimpleNamespace(f=SimpleNamespace(rel='m/mod.py')),
            'm.user': SimpleNamespace(f=SimpleNamespace(rel=caller_rel)),
        })),
    )


def _fake_places():
    from types import SimpleNamespace
    locs = {'S': SimpleNamespace(func='m._priv', line=1)}
    steps = [SimpleNamespace(step='S', thread='t')]
    return locs, steps


def test_test_file_caller_still_uncertain():
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _fake_places()
    out = _vc1b_checks(_fake_code('m/test_mod.py'), locs, steps)
    assert len(out) == 1 and 'unreachable from any execution context' in out[0].reason


def test_production_caller_exempts():
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _fake_places()
    assert _vc1b_checks(_fake_code('m/mod.py'), locs, steps) == []


def test_public_exempt_without_contexts():
    # the stub-facts path (no contexts at all): publicity alone exempts.
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1b_checks
    code = SimpleNamespace(
        fns={'m.pub': {'calls': []}},
        facts=SimpleNamespace(contexts=[]),
        eng=SimpleNamespace(e=SimpleNamespace(fns={})),
    )
    locs = {'S': SimpleNamespace(func='m.pub', line=1)}
    steps = [SimpleNamespace(step='S', thread='t')]
    assert _vc1b_checks(code, locs, steps) == []


# gate repairs 1-6 (helper-level on real fixture facts, no TLC needed)

@pytest.fixture(scope="module")
def vccode(index):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    return _Code(index, concurrency_facts(index))


def _locs(*pairs):
    from types import SimpleNamespace
    locs, steps = {}, []
    for i, (func, line) in enumerate(pairs):
        name = f"S{i}"
        locs[name] = SimpleNamespace(step=name, func=func, line=line,
                                     file="vc/repair.py", source="t")
        steps.append(SimpleNamespace(step=name, thread="t", k=i))
    return locs, steps


def test_exhaustive_setup_silent(vccode):
    from deixon_engine.confirm import _vc1a_checks
    locs, steps = _locs(("vc.repair.Toggle.read", 14), ("vc.repair.Toggle.__init__", 9))
    assert _vc1a_checks(vccode, locs, steps) == []


def test_self_sufficient_use_silent(vccode):
    from deixon_engine.confirm import _vc1a_checks
    locs, steps = _locs(("vc.repair.SelfFix.run", 27), ("vc.repair.SelfFix.__init__", 22))
    assert _vc1a_checks(vccode, locs, steps) == []


def test_dispatch_table_silent(vccode):
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _locs(("vc.repair.Dispatch._on_close", 41))
    assert _vc1b_checks(vccode, locs, steps) == []


def test_chain_under_callback_root_silent(vccode):
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _locs(("vc.repair.Chain._finish", 99))
    assert _vc1b_checks(vccode, locs, steps) == []


def test_override_of_live_base_silent(vccode):
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _locs(("vc.repair.Sub._handle", 56))
    assert _vc1b_checks(vccode, locs, steps) == []


def test_override_seeding_unit():
    # the walk seeds base-class same-named methods: Sub2._h2 has no callers
    # and no references, but Base2._h2 is called from a live entry.
    import ast
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1b_checks
    tree = ast.parse("class Sub2(Base2):\n    pass\n")
    code = SimpleNamespace(
        fns={'m.mod.Sub2._h2': {'calls': []},
             'm.mod.Base2._h2': {'calls': []},
             'm.mod.entry': {'calls': [{'line': 1, 'targets': ['m.mod.Base2._h2'], 'status': 'ok'}]}},
        facts=SimpleNamespace(contexts=[SimpleNamespace(entries=['m.mod.entry'])]),
        eng=SimpleNamespace(e=SimpleNamespace(
            fns={'m.mod.Sub2._h2': SimpleNamespace(cls='m.mod.Sub2', node=None,
                                                   f=SimpleNamespace(rel='m/mod.py')),
                 'm.mod.Base2._h2': SimpleNamespace(cls='m.mod.Base2', node=None,
                                                    f=SimpleNamespace(rel='m/mod.py')),
                 'm.mod.entry': SimpleNamespace(cls=None, node=None,
                                                f=SimpleNamespace(rel='m/mod.py'))},
            dotted_rel={'m.mod': 'm/mod.py'},
            files={'m/mod.py': SimpleNamespace(tree=tree)},
        )),
    )
    locs = {'S': SimpleNamespace(step='S', func='m.mod.Sub2._h2', line=1,
                                 file='m/mod.py', source='t')}
    steps = [SimpleNamespace(step='S', thread='t', k=0)]
    assert _vc1b_checks(code, locs, steps) == []


def test_decorated_handler_silent(vccode):
    from deixon_engine.confirm import _vc1b_checks
    locs, steps = _locs(("vc.repair.Events._on_fire", 70))
    assert _vc1b_checks(vccode, locs, steps) == []


# c: consequence bundle, diagnostic only

def _bundle(c):
    return [d for d in (c.diagnostics or []) if d.get("shape") == "consequence"]


def test_dropped_memoized_value_flagged_benign_pattern(specs, index):
    c = _confirm("Vc1cDrop", specs, index)
    bundles = [b for b in _bundle(c) if b.get("state", "").endswith("Holder.pool")]
    assert len(bundles) == 1, c.diagnostics
    b = bundles[0]
    assert b["escapes"] is False, b
    assert b["creation_effects"] == [], b
    assert b["memoize"] is True, b
    assert b["benign_pattern"] is True, b
    # ghost-modeled race: no code-bound raced variable, so no witness.
    assert b["witness"] is None, b


def test_effecting_creation_not_benign(specs, index):
    c = _confirm("Vc1cLeak", specs, index)
    bundles = [b for b in _bundle(c) if b.get("state", "").endswith("Leaker.fd")]
    assert len(bundles) == 1, c.diagnostics
    b = bundles[0]
    assert b["creation_effects"] != [], b
    assert b["benign_pattern"] is False, b


def test_escaping_value_not_benign(specs, index):
    c = _confirm("Vc1cEscape", specs, index)
    bundles = [b for b in _bundle(c) if b.get("state", "").endswith("Escaper.cur")]
    assert len(bundles) == 1, c.diagnostics
    b = bundles[0]
    assert b["escapes"] is True, b
    assert b["benign_pattern"] is False, b


def test_multitarget_escape_not_benign(vccode):
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1_consequence
    locs = {n: SimpleNamespace(step=n, func="vc.drop.Dual.bind", line=69,
                               file="vc/drop.py", source="t") for n in ("S0", "S1")}
    steps = [SimpleNamespace(step=n, thread=t, k=i)
             for i, (n, t) in enumerate((("S0", "a"), ("S1", "b")))]
    bundles = [b for b in _vc1_consequence(vccode, locs, steps)
               if b.get("state", "").endswith("Dual.sock")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["escapes"] is True, bundles[0]
    assert bundles[0]["benign_pattern"] is False, bundles[0]


def test_schedule_prim_is_effecting(vccode):
    from deixon_engine.confirm import _vc1_effecting
    assert _vc1_effecting(vccode, "m.Timer.call_repeatedly") != []
    assert _vc1_effecting(vccode, "m.Timer.delay") != []


def test_nonfresh_value_never_benign(vccode):
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1_consequence
    locs = {n: SimpleNamespace(step=n, func="vc.drop.Flag.enable", line=59,
                               file="vc/drop.py", source="t") for n in ("S0", "S1")}
    steps = [SimpleNamespace(step=n, thread=t, k=i)
             for i, (n, t) in enumerate((("S0", "a"), ("S1", "b")))]
    bundles = [b for b in _vc1_consequence(vccode, locs, steps)
               if b.get("state", "").endswith("Flag.on")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["fresh_value"] is False, bundles[0]
    assert bundles[0]["benign_pattern"] is False, bundles[0]


def _bundles_for(vccode, func, line):
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1_consequence
    locs = {n: SimpleNamespace(step=n, func=func, line=line,
                               file="vc/drop.py", source="t") for n in ("S0", "S1")}
    steps = [SimpleNamespace(step=n, thread=t, k=i)
             for i, (n, t) in enumerate((("S0", "a"), ("S1", "b")))]
    return _vc1_consequence(vccode, locs, steps)


def test_lock_drop_is_harm(vccode):
    bundles = [b for b in _bundles_for(vccode, "vc.drop.SplitBrain.get_lock", 82)
               if b.get("state", "").endswith("SplitBrain._lock")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["harm"] == ["split-brain-lock"], bundles[0]
    assert bundles[0]["benign_pattern"] is False, bundles[0]


def test_rebind_wipe_is_harm(vccode):
    bundles = [b for b in _bundles_for(vccode, "vc.drop.Wipe.clear", 96)
               if b.get("state", "").endswith("Wipe.saved")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["harm"] == ["overwrite-wipe"], bundles[0]
    assert bundles[0]["wipe_evidence"] == "static-exprs-differ", bundles[0]
    assert bundles[0]["benign_pattern"] is False, bundles[0]


def test_rebind_call_wipe_is_harm(vccode):
    bundles = [b for b in _bundles_for(vccode, "vc.drop.Wipe.clear2", 99)
               if b.get("state", "").endswith("Wipe.saved")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["harm"] == ["overwrite-wipe"], bundles[0]
    assert bundles[0]["benign_pattern"] is False, bundles[0]


def test_no_accumulation_no_harm(vccode):
    bundles = [b for b in _bundles_for(vccode, "vc.drop.Fresh.reset", 109)
               if b.get("state", "").endswith("Fresh.box")]
    assert len(bundles) == 1, bundles
    assert bundles[0]["harm"] == [], bundles[0]


def _fake_run():
    from types import SimpleNamespace
    return SimpleNamespace(
        violated="NoLost",
        trace=[SimpleNamespace(values={"val": "0"}),
               SimpleNamespace(values={"val": "1"})],
    )


def _wsteps(*specs):
    from types import SimpleNamespace
    return [SimpleNamespace(step=f"S{i}", thread=t, k=i, changed=list(vs))
            for i, (t, vs) in enumerate(specs)]


def test_witness_reports_raced_values():
    from deixon_engine.confirm import _vc2_witness
    w = _vc2_witness(_wsteps(("a", ["val"]), ("b", ["val"])), _fake_run())
    assert w == {"property": "NoLost", "end_values": {"val": "1"}}, w


def test_witness_none_single_thread():
    from deixon_engine.confirm import _vc2_witness
    assert _vc2_witness(_wsteps(("a", ["val"])), _fake_run()) is None


def test_witness_end_to_end(specs, index):
    c = _confirm("Vc2cCounter", specs, index)
    bundles = [b for b in _bundle(c) if b.get("state", "").endswith("WC.val")]
    assert len(bundles) == 1, c.diagnostics
    w = bundles[0]["witness"]
    assert w is not None and w["property"] == "NoLostUpdate", bundles[0]
    assert w["end_values"].get("val") == "1", w


def _fake_installed_pkg(tmp_path, monkeypatch):
    pkg = tmp_path / "fakepool"
    pkg.mkdir(exist_ok=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "pools.py").write_text(
        "class PoolGroup(dict):\n"
        "    def __missing__(self, key):\n"
        "        v = self[key] = []\n"
        "        return v\n"
        "\n"
        "producers = PoolGroup()\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return pkg


def test_vc2d_external_memoize_found(tmp_path, monkeypatch):
    import ast
    from types import SimpleNamespace
    from deixon_engine.confirm import _vc1_memoize
    _fake_installed_pkg(tmp_path, monkeypatch)
    code = SimpleNamespace(eng=None, fns={})
    fn = SimpleNamespace(imports={"pools": ("from", ("fakepool", "pools"))},
                         f=SimpleNamespace(tree=None, dotted="m.mod"),
                         node=ast.parse("x = 1"))
    val = ast.parse("pools.producers[conn]", mode="eval").body
    found, how = _vc1_memoize(code, fn, val)
    assert found is True, how
    assert "fakepool.pools.Producers" in how or "PoolGroup" in how, how
    assert "external source" in how, how


def test_vc2d_external_memoize_missing():
    from deixon_engine.confirm import _vc2_external_module
    assert _vc2_external_module(("from", ("no_such_pkg_xyz", "mod")), ["mod", "x"]) is None
    assert _vc2_external_module(None, ["a", "b"]) is None
    assert _vc2_external_module(("from", ("a", "b")), ["solo"]) is None


def test_witness_none_without_run():
    from deixon_engine.confirm import _vc2_witness
    assert _vc2_witness(_wsteps(("a", ["val"]), ("b", ["val"])), None) is None


def test_annotation_counts():
    import ast
    from deixon_engine.confirm import _vc2_is_lock_ctor
    mod = ast.parse("self.g: threading.Lock = make()\n")
    stmt = mod.body[0]
    assert _vc2_is_lock_ctor(stmt.value, stmt) is True
    mod2 = ast.parse("self.g = make()\n")
    stmt2 = mod2.body[0]
    assert _vc2_is_lock_ctor(stmt2.value, stmt2) is False


def test_prefixed_lock_counts():
    import ast
    from deixon_engine.confirm import _vc2_is_lock_ctor
    mod = ast.parse("self.g = TqdmDefaultWriteLock()\n")
    stmt = mod.body[0]
    assert _vc2_is_lock_ctor(stmt.value, stmt) is True
    mod2 = ast.parse("self.g = Flock()\n")
    stmt2 = mod2.body[0]
    assert _vc2_is_lock_ctor(stmt2.value, stmt2) is False


def test_unknown_other_effect_vetoes_benign(specs, index):
    c = _confirm("Vc1cOpaque", specs, index)
    bundles = [b for b in _bundle(c) if b.get("state", "").endswith("Opaque.flag")]
    assert len(bundles) == 1, c.diagnostics
    b = bundles[0]
    assert b["escapes"] is False, b
    assert b["creation_effects"] == [], b
    assert b["creation_unknown"] != [], b
    assert b["unknown_effects"] != [], b
    assert b["benign_pattern"] is False, b
