"""Guard-aware confirmation checks, in the Boolean-guard pattern.

Tiny specs written here, checked by real TLC, confirmed against the Node fixture
``tests/fixtures/node/gc1`` (G1/G1b/G2) and the Go select fixture (G1-select).
Each check has a positive (uncertain + reason match) and a negative twin
(confirmed, no guard checks). Abort calls on chained receivers are not covered:
they are invisible to the extractor.
"""

from __future__ import annotations

from pathlib import Path

import pytest

NFIX = Path(__file__).parent / "fixtures" / "node" / "gc1"
GFIX = Path(__file__).parent / "fixtures" / "go" / "select"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    monkeypatch.setenv("DX_GO_CACHE", "0")


@pytest.fixture(scope="module")
def nq():
    from deixon_engine.queries import NodeQueries
    return NodeQueries(NFIX)


@pytest.fixture(scope="module")
def gq():
    from deixon_engine.queries import GoQueries
    return GoQueries(GFIX)


def _confirm(q, tmp_path, name, text, invariants, confirm):
    from deixon_engine.checker.tlc import run_tlc
    spec, cfg = tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\n" + "".join(f"INVARIANT {v}\n" for v in invariants))
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm(q, run, spec, cfg)


def _node_confirm(q, run, spec, cfg):
    from deixon_engine.confirm_node import confirm_counterexample
    return confirm_counterexample(q, run, spec, cfg)


def _go_confirm(q, run, spec, cfg):
    from deixon_engine.confirm_go import confirm_counterexample
    return confirm_counterexample(q, run, spec, cfg)


def _guard_checks(c):
    return [e for e in c.effects if e.kind == "guard" and e.status == "uncertain"]


G1 = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code gc1.Sender.closed
    closed,
    \* @code gc1.Sender.sent
    sent,
    \* @ghost
    pc
vars == <<closed, sent, pc>>
Init == closed = {init} /\ sent = 0 /\ pc = "send"
\* @code gc1.Sender.send
\* @at gc1.js: "this.sent = m;" within gc1.Sender.send
Send == pc = "send" /\ sent' = 1 /\ pc' = "done" /\ UNCHANGED closed
Done == pc = "done" /\ UNCHANGED vars
Next == Send \/ Done
TypeOK == closed \in BOOLEAN /\ sent \in 0..1
NoSend == sent = 0
====
"""


def test_g1_step_contradicting_its_guard_in_trace_is_uncertain(nq, tmp_path):
    c = _confirm(nq, tmp_path, "Gc1G1", G1.format(name="Gc1G1", init="TRUE"),
                 ["TypeOK", "NoSend"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("reaches only when" in e.reason and e.detail.get("variable") == "closed"
               for e in _guard_checks(c))


def test_g1_trace_agreeing_guard_stays_confirmed(nq, tmp_path):
    c = _confirm(nq, tmp_path, "Gc1G1twin", G1.format(name="Gc1G1twin", init="FALSE"),
                 ["TypeOK", "NoSend"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


G1PRE = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code gc1.Sealer.closed
    closed,
    \* @code gc1.Sealer.sent
    sent,
    \* @ghost
    pc
vars == <<closed, sent, pc>>
Init == closed = FALSE /\ sent = 0 /\ pc = "seal"
\* @code gc1.Sealer.seal
\* @at gc1.js: "this.closed = true;" within gc1.Sealer.seal
Seal == pc = "seal" /\ closed' = TRUE /\ sent' = 1 /\ pc' = "done"
Done == pc = "done" /\ UNCHANGED vars
Next == Seal \/ Done
TypeOK == closed \in BOOLEAN /\ sent \in 0..1
NoSend == sent = 0
====
"""


def test_g1_reads_the_pre_state_not_the_post_state(nq, tmp_path):
    c = _confirm(nq, tmp_path, "Gc1G1pre", G1PRE.format(name="Gc1G1pre"),
                 ["TypeOK", "NoSend"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


G1LOC = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code {flagstate}
    flag,
    \* @code gc1.Locals.out
    out,
    \* @ghost
    pc
vars == <<flag, out, pc>>
Init == flag = FALSE /\ out = 0 /\ pc = "go"
\* @code {fn}
\* @at gc1.js: "{frag}" within {fn}
Fire == pc = "go" /\ out' = {val} /\ pc' = "done" /\ UNCHANGED flag
Done == pc = "done" /\ UNCHANGED vars
Next == Fire \/ Done
TypeOK == flag \in BOOLEAN /\ out \in 0..2
Still == out = 0
====
"""


def test_g1_local_shadowing_the_field_stays_silent(nq, tmp_path):
    kw = dict(flagstate="gc1.Locals.flag", fn="gc1.Locals.go", frag="this.out = 1;", val=1)
    c = _confirm(nq, tmp_path, "Gc1G1loc", G1LOC.format(name="Gc1G1loc", **kw),
                 ["TypeOK", "Still"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


def test_g1_module_state_guard_contradiction_is_uncertain(nq, tmp_path):
    kw = dict(flagstate="gc1.shared", fn="gc1.Locals.useShared", frag="this.out = 2;", val=2)
    c = _confirm(nq, tmp_path, "Gc1G1mod", G1LOC.format(name="Gc1G1mod", **kw),
                 ["TypeOK", "Still"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("reaches only when" in e.reason and e.detail.get("variable") == "flag"
               for e in _guard_checks(c))


def test_gc1_lang_gate_binds_java_python():
    """The (node, go) gate returns [] before touching mod/queries.

    The fakes carry every query attr so an ungated run proceeds into mod and
    crashes (red); Java/Python also lack the GC queries structurally, so the
    gate is belt-and-braces — the differential (iii) re-runs prove the no-op.
    """
    from types import SimpleNamespace

    from deixon_engine.branches import g1_checks, g1_select_checks, g1b_checks, g2_checks
    from deixon_engine.confirm import _Step
    from deixon_engine.index.guards import Guard

    qs = {lang: SimpleNamespace(language=lang, guards=lambda f, ln: [], write_sites=lambda s: [],
                                callers=lambda f: [], source_line=lambda f, ln: "",
                                deferred_edges=lambda: [], chanops=lambda f: [],
                                select_arms=lambda f, g: [], r=SimpleNamespace(fns={}))
          for lang in ("java", "python")}
    for q in qs.values():
        assert g1_checks(q, None, [], lambda s: None, []) == []
        assert g1b_checks(q, None, [], lambda s: None, []) == []
        assert g2_checks(q, None, [], lambda s: None, []) == []
    sel = SimpleNamespace(
        language="java",
        guards=lambda f, ln: [Guard(f, ln, ln, "select-default", True, "default:", [], [], 7, "")],
        select_arms=lambda f, g: (_ for _ in ()).throw(ValueError("ungated")),
        chanops=lambda f: [], r=SimpleNamespace(fns={}))
    steps = [_Step(0, "t", "take", "Take", [], [], 2, [])]
    assert g1_select_checks(sel, None, steps, lambda s: ("f", 1, "fn"), []) == []


# pad exists only so TLC prints /\-form states: with a single variable TLC prints
# `pc = ...` bare, which the trace parser does not read (filed follow-up).
G1SEL = r"""---- MODULE {name} ----
VARIABLES
    pc,
    \* @ghost
    pad
vars == <<pc, pad>>
Init == pc = [t \in {{"t"}} |-> {init}] /\ pad = 0
\* @code Broker.Close
\* @at sel.go: "close(bp.stopper)"
Shut == pc["t"] = "close" /\ pc' = [pc EXCEPT !["t"] = "take"] /\ UNCHANGED pad
\* @code Broker.Close
\* @at sel.go: "<-bp.done"
Take == pc["t"] = "take" /\ pc' = [pc EXCEPT !["t"] = "done"] /\ UNCHANGED pad
Done == pc["t"] = "done" /\ UNCHANGED vars
Next == Shut \/ Take \/ Done
NotDone == pc["t"] /= "done"
====
"""


def test_g1select_default_arm_after_close_is_uncertain(gq, tmp_path):
    c = _confirm(gq, tmp_path, "Gc1Sel", G1SEL.format(name="Gc1Sel", init='"close"'),
                 ["NotDone"], _go_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("beats default" in e.reason and e.detail.get("channel") == "stopper"
               for e in _guard_checks(c))


def test_g1select_take_without_close_stays_confirmed(gq, tmp_path):
    c = _confirm(gq, tmp_path, "Gc1Seltwin", G1SEL.format(name="Gc1Seltwin", init='"take"'),
                 ["NotDone"], _go_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


G1B = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code gc1.Svc.ready
    ready,
    \* @code gc1.Svc.count
    count,
    \* @ghost
    pc
vars == <<ready, count, pc>>
Init == ready = TRUE /\ count = 0 /\ pc = [t \in {threads} |-> "run"]
{acta}
{actb}
Done == \A t \in {threads} : pc[t] /= "run" /\ UNCHANGED vars
Next == {next} \/ Done
TypeOK == ready \in BOOLEAN /\ count \in 0..2
Small == count < 2
Done1 == pc["a"] = "run"
====
"""
ACT = """\\* @code gc1.Svc.run
\\* @at gc1.js: "this.count = this.count + 1;" within gc1.Svc.run
Act{who} == pc["{t}"] = "run" /\\ ready = TRUE /\\ count' = count + 1 /\\
    pc' = [pc EXCEPT !["{t}"] = "done"] /\\ UNCHANGED ready
"""


def test_g1b_divergent_call_path_is_uncertain(nq, tmp_path):
    text = G1B.format(name="Gc1G1b", threads='{"a", "b"}', next="ActA \\/ ActB",
                      acta=ACT.format(who="A", t="a"), actb=ACT.format(who="B", t="b"))
    c = _confirm(nq, tmp_path, "Gc1G1b", text, ["TypeOK", "Small"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("divergent callers" in e.reason and e.detail.get("caller") == "gc1.Svc.pathB"
               for e in _guard_checks(c))


def test_g1b_single_thread_stays_confirmed(nq, tmp_path):
    text = G1B.format(name="Gc1G1btwin", threads='{"a"}', next="ActA",
                      acta=ACT.format(who="A", t="a"), actb="")
    c = _confirm(nq, tmp_path, "Gc1G1btwin", text, ["TypeOK", "Done1"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


G1BE = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code gc1.Svc2.#mode
    mode,
    \* @code gc1.Svc2.n
    n,
    \* @ghost
    pc
vars == <<mode, n, pc>>
Init == mode = 0 /\ n = 0 /\ pc = [t \in {threads} |-> "run"]
{acta}
{actb}
Done == \A t \in {threads} : pc[t] /= "run" /\ UNCHANGED vars
Next == {next} \/ Done
TypeOK == mode \in 0..2 /\ n \in 0..2
Small == n < 2
Done1 == pc["a"] = "run"
====
"""
ACTE = """\\* @code gc1.Svc2.run
\\* @at gc1.js: "this.n = this.n + 1;" within gc1.Svc2.run
Act{who} == pc["{t}"] = "run" /\\ mode = 0 /\\ n' = n + 1 /\\
    pc' = [pc EXCEPT !["{t}"] = "done"] /\\ UNCHANGED mode
"""


def test_g1b_enum_guard_transitive_divert_is_uncertain(nq, tmp_path):
    text = G1BE.format(name="Gc1G1be", threads='{"a", "b"}', next="ActA \\/ ActB",
                       acta=ACTE.format(who="A", t="a"), actb=ACTE.format(who="B", t="b"))
    c = _confirm(nq, tmp_path, "Gc1G1be", text, ["TypeOK", "Small"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("divergent callers" in e.reason and "shut" in e.reason
               for e in _guard_checks(c))


def test_g1b_enum_guard_single_thread_stays_confirmed(nq, tmp_path):
    text = G1BE.format(name="Gc1G1betwin", threads='{"a"}', next="ActA",
                       acta=ACTE.format(who="A", t="a"), actb="")
    c = _confirm(nq, tmp_path, "Gc1G1betwin", text, ["TypeOK", "Done1"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []


G2 = r"""---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code {flagstate}
    flag,
    \* @code {outstate}
    out,
    \* @ghost
    pc
vars == <<flag, out, pc>>
Init == flag = TRUE /\ out = 0 /\ pc = "go"
\* @code {fn}
{maybe_at}
Fire == pc = "go" /\ out' = 1 /\ pc' = "done" /\ UNCHANGED flag
Done == pc = "done" /\ UNCHANGED vars
Next == Fire \/ Done
TypeOK == flag \in BOOLEAN /\ out \in 0..1
Still == out = 0
====
"""
POOL = dict(flagstate="gc1.Pool.secure", outstate="gc1.Pool.sock", fn="gc1.Pool.open",
            maybe_at='\\* @at gc1.js: "this.sock = 1;" within gc1.Pool.open')
POOL2 = dict(flagstate="gc1.Pool2.flag", outstate="gc1.Pool2.out", fn="gc1.Pool2.go",
             maybe_at='\\* @at gc1.js: "this.out = 1;" within gc1.Pool2.go')


def test_g2_located_flag_contradiction_is_uncertain(nq, tmp_path):
    c = _confirm(nq, tmp_path, "Gc1G2", G2.format(name="Gc1G2", **POOL),
                 ["TypeOK", "Still"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("written once" in e.reason and e.detail.get("flag") == "secure"
               for e in _guard_checks(c))


def test_g2_unlocated_fire_scans_code_functions(nq, tmp_path):
    kw = dict(POOL, maybe_at="\\* no location: Fire is not @at-tagged")
    c = _confirm(nq, tmp_path, "Gc1G2u", G2.format(name="Gc1G2u", **kw),
                 ["TypeOK", "Still"], _node_confirm)
    assert c.verdict == "uncertain", c.reasons
    assert any("written once" in e.reason for e in _guard_checks(c))


def test_g2_agreeing_caller_stays_confirmed(nq, tmp_path):
    c = _confirm(nq, tmp_path, "Gc1G2twin", G2.format(name="Gc1G2twin", **POOL2),
                 ["TypeOK", "Still"], _node_confirm)
    assert c.verdict == "confirmed", c.reasons
    assert _guard_checks(c) == []
