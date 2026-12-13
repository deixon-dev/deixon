"""The security admission: six gates, five controls, and the refusal that keeps a category honest.

The slice under test is the shape the design names: an inbound peer message racing a deferred completion
listener before the field it uses is assigned. Nothing here runs the analysed code: the obligations are
read from the Java facts, the controls are TLC checks of the slice's own spec under variant constants, and
the confirmation is a record the tree's log holds.

Two of these tests are the bite. ``test_a_control_that_stops_distinguishing_fails_g4`` reverses one
control (the upstream fix's readiness check back to the unguarded read) and shows G4 red; the module-level
run in the round record shows the same reversal in the control's own outcome. And
``test_six_of_six_needs_a_reviewer_who_did_not_implement_it`` shows the gate the implementer cannot
satisfy alone: the same manifest that admits at 6/6 is refused as temporal-only when the reviewer is the
implementer.

The actor table is a contract about *names*, not about presence: every ``actors.*`` value and the implementer
are non-empty strings, and a shape that is not one is refused at the accessor, at ``validate_pins`` and at both
independence gates. The **owner** is the same kind of field and once was not: ``gates.owner_problem`` tested
truthiness, and every non-string shape is truthy, so a manifest whose owner was a dict, a list, a number, ``True``
or a run of spaces passed ``create``, passed G6, and reached ``admission.run`` at six of six with the printed
claim. ``test_a_malformed_owner_is_refused_at_create`` and ``test_a_malformed_owner_is_refused_at_validation`` are
the bites for that finding (one case per shape), ``test_a_malformed_owner_never_passes_g6`` shows the gate half,
and ``MUTATIONS`` at the foot of the file replays each half of the repair so the claim that these tests bite is
measured on every run rather than written down.

Three more findings, one per section, each with its own bite. A confirmation's location was matched **as a
substring** of the manifest's ``file:line`` sink, so a longer line number or a longer file name stood in for the
sink; it is matched at its tail now. G6 read a statement ``admission.run`` appended itself, so its wording half
was satisfied by construction and its pass counted nothing a second party had supplied; the run appends no
statement, and G6 requires the manifest's owner to have appended it. And ``Admission.claim`` held the sentence
alone, so a caller could print the category claim without the six limits the owner's rule requires beside it; the
claim is the pair (``gates.ClaimWithLimits``), and the tool's ``claim`` field renders both.

Three more, all of them this gate's, and each the distance between a rule G6's own words stated and the rule it
read. The appender check resolved the record's actor through the manifest's actor table and the ``owner`` field
as written, so a role-key owner was refused unconditionally; both sides are resolved now. The attribution rule
was asked of the newest statement record alone, so a run's sentence could be appended and superseded and never
looked at; it is asked of every statement record now, which is what ``manifest.py``'s "and by nobody else" and
this gate's name said all along. And the limits check was a subset test while the pass said the exact set; it is
symmetric now, the profile's set with nothing missing and nothing added.

One more, and it is a difference in what a gate *says* rather than in what it reads: G2's pass was one fixed sentence
— the four reachability facts, and nothing from the records that answered them — so it read the same for a slice whose
peer path ran over three calls at one set of lines and for one whose path ran over two at another, and a reader could
check no clause of it. The pass now quotes each fact in the record's own words, the unguarded use at ``file:line`` among
them, and a record that passes while quoting nothing is refused with the fact it silences.
``test_g2_quotes_the_facts_that_made_it_pass`` and ``test_g2_refuses_a_pass_that_quotes_no_evidence`` are the bites,
and both halves are replayed in ``MUTATIONS`` at the foot of the file. The pass's pairing is pinned there as well: each
fact is asserted *next to its own clause*, not merely somewhere in the reason, so a reason that printed one record's
evidence under another record's clause fails — a permutation of the four facts left every earlier assertion green.
"""
from __future__ import annotations

import functools
import json
import re
import shutil
from pathlib import Path

import pytest

from deixon_engine.security import admission as admission_mod
from deixon_engine.security import controls as control_mod
from deixon_engine.security import facts as facts_mod
from deixon_engine.security import gates as gate_mod
from deixon_engine.security.manifest import (Manifest, ManifestError, implementer_of,
                                             sha256_text)
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE, get
from thread_mutations import Mutation, measure

JAVA = shutil.which("java") is not None
#: The one spelling of "this test reads the Java extractor's facts" in this file.
requires_java = pytest.mark.skipif(not JAVA, reason="the Java extractor needs a JDK")

# -- the Java fixture: one session, an inbound entry, a deferred completion listener -----------------
# messageReceived -> decode -> handleKexMessage (the sink reads kex); doKexNegotiation publishes RUN and
# registers performKexNegotiation as a future listener, which assigns kex.
SESSION = """package fx;

import java.util.concurrent.atomic.AtomicReference;

public class KexSession {
    private final AtomicReference<String> kexState = new AtomicReference<>("DONE");
    private Object kex;
    private Object kexFuture = new Object();

    public void messageReceived(Object buffer) throws Exception {
        decode();
    }

    private void decode() throws Exception {
        handleKexMessage();
    }

    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }

    protected void validateKexState() {
        String actual = kexState.get();
        if (!"RUN".equals(actual)) {
            throw new IllegalStateException("not in RUN");
        }
    }

    public void doKexNegotiation() throws Exception {
        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }

    protected void performKexNegotiation() {
        kex = new Object();
        kex.toString();
    }

    public void exceptionCaught(Throwable cause) {
        close();
    }

    public void close() {
    }
}
"""
ACTORS = {"entry": "fx.KexSession.messageReceived", "publisher": "fx.KexSession.doKexNegotiation",
          "writer": "fx.KexSession.performKexNegotiation", "sink": "fx.KexSession.handleKexMessage"}
SINK_FRAGMENT = "kex.hashCode();"


def tree(tmp_path: Path, source: str = SESSION, name: str = "KexSession.java") -> Path:
    root = tmp_path / "v0"
    (root / "src" / "main" / "java" / "fx").mkdir(parents=True, exist_ok=True)
    (root / "pom.xml").write_text("<project/>")
    (root / "src" / "main" / "java" / "fx" / name).write_text(source)
    return root


def sink_line(root: Path, fragment: str = SINK_FRAGMENT) -> int:
    for i, line in enumerate((root / "src/main/java/fx/KexSession.java").read_text().splitlines(), 1):
        if fragment in line:
            return i
    raise AssertionError(f"{fragment!r} is not in the fixture")


#: The same session with one blank line added and its private hop renamed: every line below the declaration moves down
#: one and the callee chain names another function, so the facts differ at the source — another chain, other lines, the
#: use at another ``file:line`` — rather than in a record somebody wrote to look different.
SHIFTED_SESSION = (SESSION.replace("public class KexSession {\n", "public class KexSession {\n\n")
                   .replace("decode", "decodeBuffer"))
assert SHIFTED_SESSION != SESSION and "decodeBuffer" in SHIFTED_SESSION and SHIFTED_SESSION.count("decode") == 2


# -- the model: the same spec shape the round checked on the real tree --------------------------------
MODEL = """---- MODULE KexAssignWindow ----
EXTENDS Integers, FiniteSets, TLC

CONSTANTS Threads, Transport, Listener, Readiness, Peer

VARIABLES kex, kexState, sink, outcome, pc

TypeOK ==
    /\\ kex \\in {"null", "exchange"}
    /\\ kexState \\in {"DONE", "RUN"}
    /\\ sink \\in {"none", "null-next", "ok"}
    /\\ outcome \\in {"idle", "kexStarted", "abortedHandshake", "kexProgressed"}
    /\\ pc \\in [Threads -> {"idle", "receiving", "done"}]

Init ==
    /\\ kex = "null"
    /\\ kexState = "DONE"
    /\\ sink = "none"
    /\\ outcome = "idle"
    /\\ pc = [t \\in Threads |-> "idle"]

StartKex(t) ==
    /\\ t = "decode"
    /\\ pc[t] = "idle"
    /\\ kexState = "DONE"
    /\\ kexState' = "RUN"
    /\\ kex' = IF Transport = "sync" \\/ Listener = "serialized" THEN "exchange" ELSE "null"
    /\\ pc' = [pc EXCEPT ![t] = "receiving"]
    /\\ sink' = "none"
    /\\ outcome' = "kexStarted"

RunKexInitListener(t) ==
    /\\ t = "completion"
    /\\ pc[t] = "idle"
    /\\ kexState = "RUN"
    /\\ kex' = "exchange"
    /\\ pc' = [pc EXCEPT ![t] = "done"]
    /\\ UNCHANGED <<kexState, sink, outcome>>

ReceivePeerKexMessage(t) ==
    /\\ t = "decode"
    /\\ pc[t] = "receiving"
    /\\ kexState = "RUN"
    \\* The message is the remote peer's: the guard is what the temporal-only control reads.
    /\\ Peer = "remote"
    /\\ (Readiness = "checked") => kex = "exchange"
    /\\ sink' = IF kex = "exchange" THEN "ok" ELSE "null-next"
    /\\ outcome' = IF kex = "exchange" THEN "kexProgressed" ELSE "abortedHandshake"
    /\\ pc' = [pc EXCEPT ![t] = "done"]
    /\\ UNCHANGED <<kex, kexState>>

\\* A local caller drives the same path: no remote actor, the same window, the same null exchange. This is the
\\* action the temporal-only control exercises at the other value, so overriding the constant selects an actor
\\* rather than a constant no step reads.
LocalKexCall(t) ==
    /\\ t = "decode"
    /\\ pc[t] = "receiving"
    /\\ kexState = "RUN"
    /\\ Peer = "local"
    /\\ (Readiness = "checked") => kex = "exchange"
    /\\ sink' = IF kex = "exchange" THEN "ok" ELSE "null-next"
    /\\ outcome' = IF kex = "exchange" THEN "kexProgressed" ELSE "abortedHandshake"
    /\\ pc' = [pc EXCEPT ![t] = "done"]
    /\\ UNCHANGED <<kex, kexState>>

Done == \\A t \\in Threads: pc[t] = "done" /\\ UNCHANGED <<kex, kexState, sink, outcome, pc>>

Next == \\E t \\in Threads: StartKex(t) \\/ RunKexInitListener(t) \\/ ReceivePeerKexMessage(t) \\/ LocalKexCall(t)
                            \\/ Done

\\* The remote peer cannot drive the session into the null exchange.
SafeRemoteKex == (sink = "null-next") => (Peer = "local")

\\* No inbound KEX message drives a null exchange, whoever sends it.
NoNullExchange == sink /= "null-next"

====
"""
CFG = """INIT Init
NEXT Next
INVARIANT TypeOK
INVARIANT SafeRemoteKex
CONSTANT Threads = {"decode", "completion"}
CONSTANT Transport = "async"
CONSTANT Listener = "racing"
CONSTANT Readiness = "unchecked"
CONSTANT Peer = "remote"
"""

#: The model with both ``Peer`` guards deleted, which is the shipped control's shape before the guard: ``Peer``
#: then occurs only as a CONSTANT and in ``SafeRemoteKex``, so no transition reads it, and a variant that
#: overrides it runs the main model under another value. The temporal-only control "violated" on that model
#: without proving anything about the actor, which is the defect G4 now refuses.
VACUOUS_MODEL = MODEL.replace('    /\\ Peer = "remote"\n', "").replace('    /\\ Peer = "local"\n', "")
assert VACUOUS_MODEL != MODEL and len(re.findall(r"\bPeer\b", VACUOUS_MODEL)) == 2, \
    len(re.findall(r"\bPeer\b", VACUOUS_MODEL))


@pytest.fixture(scope="module")
def spec(tmp_path_factory) -> tuple[Path, Path]:
    d = tmp_path_factory.mktemp("spec")
    s, c = d / "KexAssignWindow.tla", d / "KexAssignWindow.cfg"
    s.write_text(MODEL)
    c.write_text(CFG)
    return s, c


@pytest.fixture(scope="module")
def runs(spec) -> list:
    return control_mod.run(*spec, PROFILE_PEER_KEX_RACE)


# -- the obligations, from the facts ---------------------------------------------------------------
HANDLER = """package fx;

public class KexHandler {
    public void messageReceived(Object ioSession, Object message) {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Throwable e) {
            session.exceptionCaught(e);
        }
    }
}
"""


@requires_java
def test_the_fixture_answers_the_reachability_obligations(tmp_path):
    root = tree(tmp_path)
    got = facts_mod.read(root, ACTORS, sink_line=sink_line(root))
    by_id = {o.id: o for o in got}
    assert {o.id: by_id[o.id].passed for o in PROFILE_PEER_KEX_RACE.obligations} == \
        {o.id: True for o in PROFILE_PEER_KEX_RACE.obligations}, [(o.id, o.evidence, o.missing) for o in got]
    assert "doKexNegotiation" in by_id["async-transport"].evidence
    assert "before" in by_id["publish-before-assign"].evidence
    # the bare fixture has no handler, so the fault is not shown to end the session: the abort fact is false
    assert by_id["abort-path"].passed is False


@requires_java
def test_a_handler_that_closes_the_session_answers_the_abort_fact(tmp_path):
    root = tree(tmp_path)
    (root / "src/main/java/fx/KexHandler.java").write_text(HANDLER)
    by_id = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert by_id["abort-path"].passed is True, by_id["abort-path"].evidence
    assert "exceptionCaught" in by_id["abort-path"].evidence


@requires_java
def test_an_inline_assignment_has_no_async_transport(tmp_path):
    """Reverse the transport fact: assign in the publisher, not on a listener."""
    reversed_ = SESSION.replace("""        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        kexState.compareAndSet("DONE", "RUN");
        performKexNegotiation();""")
    root = tree(tmp_path, reversed_)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False
    assert "not reached as a listener callback" in got["async-transport"].missing


@requires_java
def test_a_null_checked_sink_is_not_the_unguarded_read(tmp_path):
    """Reverse the guard fact: a null test before the use means the use is not the fault."""
    guarded = SESSION.replace("""        validateKexState();
        kex.hashCode();""", """        validateKexState();
        if (kex != null) {
            kex.hashCode();
        }""")
    root = tree(tmp_path, guarded)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["null-sink"].passed is False
    assert "null test" in got["null-sink"].missing


# -- the abort fact's witness: one site on every run, and the session's own close when the facts hold it --------
# The finding this section answers: G3's pass reason printed a *different* site on different runs while the
# gate's pass/fail held still — one tree, one fact, three sites across three runs (an override of ``close`` in
# one class, another override in the next, the handler's own ``close(true)`` when the hash order happened to
# reach it). The record's own README names the truer site: the session's own handler closing on the fault path,
# which the facts did contain. A witness that moves is not evidence: a reader cannot look up a location the
# interpreter picks, and a fact whose reason names three places has named none.
#
# The cause was one line: ``facts.abort_path`` read its candidate close calls straight out of ``_region``, which
# returns a *set*. A tree like this one offers several — the handler's own close, and the ``close`` overrides
# that call resolves to, each of whose bodies makes a close call of its own — so the site was whichever
# candidate Python's hash order met first, and the order changes with the process.
#
# The fixture below is that shape, in names of my own: ``KexSession.exceptionCaught`` closes the session with
# ``close(true)``; ``close`` is defined in ``SessionBase`` (its body calls ``doClose``) and overridden by two
# forwarders in the same package, each of whose bodies calls ``close`` again. Nothing here is the shipped
# slice's tree; only its shape is.

CLOSING_BASE = """package fx;

public abstract class SessionBase {
    public void close(boolean immediately) {
        doClose(immediately);
    }

    protected void doClose(boolean immediately) {
    }
}
"""

CLOSING_FORWARD = """package fx;

public class @NAME@ extends SessionBase {
    @Override
    public void close(boolean immediately) {
        super.close(immediately);
    }
}
"""

CLOSING_SESSION = """package fx;

public class KexSession extends SessionBase {
    private Object kex;
    private Object kexFuture = new Object();

    public void messageReceived(Object buffer) throws Exception {
        decode();
    }

    private void decode() throws Exception {
        handleKexMessage();
    }

    protected void handleKexMessage() throws Exception {
        kex.hashCode();
    }

    public void exceptionCaught(Throwable cause) {
        close(true);
    }
}
"""

#: The same session, with the close handed on: the handler's own body makes no close call, so the fallback rule
#: (the smallest ``file:line``) is the one that has to decide.
CLOSING_SESSION_HANDOFF = CLOSING_SESSION.replace("""    public void exceptionCaught(Throwable cause) {
        close(true);
    }""", """    public void exceptionCaught(Throwable cause) {
        closeThroughHelper(cause);
    }

    private void closeThroughHelper(Throwable cause) {
        close(true);
    }""")
assert CLOSING_SESSION_HANDOFF != CLOSING_SESSION

CLOSING_ENTRY = """package fx;

public class KexHandler {
    public void messageReceived(Object ioSession, Object message) {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Throwable e) {
            session.exceptionCaught(e);
        }
    }
}
"""

CLOSING_HANDLER = "fx.KexSession.exceptionCaught"


def _closing_tree(tmp_path: Path, session: str = CLOSING_SESSION) -> Path:
    """The witness fixture: one handler that closes, and three close calls its region can reach."""
    root = tmp_path / "closing"
    d = root / "src/main/java/fx"
    d.mkdir(parents=True, exist_ok=True)
    (root / "pom.xml").write_text("<project/>")
    (d / "SessionBase.java").write_text(CLOSING_BASE)
    (d / "KexForwardSupport.java").write_text(CLOSING_FORWARD.replace("@NAME@", "KexForwardSupport"))
    (d / "AgentForwardSupport.java").write_text(CLOSING_FORWARD.replace("@NAME@", "AgentForwardSupport"))
    (d / "KexSession.java").write_text(session)
    (d / "KexHandler.java").write_text(CLOSING_ENTRY)
    return root


class _Pinned(set):
    """A set whose iteration follows a pinned order: membership as the other obligations read it, order ours.

    ``_region`` returns a real set, so its iteration order is the hash order the defect lived in. Handing the
    same members back in a pinned order is the whole of what the shipped read depended on, made visible.
    """

    def __init__(self, order):
        super().__init__(order)
        self._order = tuple(order)

    def __iter__(self):
        return iter(self._order)


def _close_sites(handler: str, functions: dict) -> list[tuple]:
    """The close calls the handler's region offers, spelled out here rather than read from the fact's own helper.

    The fixture's own check: the tree really does offer more than one site, and the handler's is or is not one
    of them. Written against the region directly so the count means the same before and after the repair.
    """
    out = []
    for f in sorted(facts_mod._region(handler, functions, depth=2)):
        for c in functions[f].get("calls", []):
            if (c.get("method") == "close" or "close(" in (c.get("text") or "")
                    or c.get("method") == "closeNow"):
                out.append((f, c.get("line")))
    return out


def _orders(members: list) -> list[list]:
    """Every order these members can arrive in that puts a different one first: each rotation, and the reverse."""
    return [members[at:] + members[:at] for at in range(len(members))] + [list(reversed(members))]


def _abort_over_orders(root: Path, handler: str = CLOSING_HANDLER) -> list:
    """The abort fact, read once per pinned order of the members its candidate read iterates."""
    from deixon_engine.index.java import java_inputs
    inputs = java_inputs(root)
    functions = inputs.facts.functions
    orders = _orders(sorted(facts_mod._region(handler, functions, depth=2)))
    real_region = facts_mod._region
    facts = []
    try:
        for order in orders:
            facts_mod._region = lambda fn, fns, depth=4, _o=order: _Pinned(_o)
            facts.append(facts_mod.abort_path(inputs, ACTORS))
    finally:
        facts_mod._region = real_region
    assert len(facts) == len(orders) and len(orders) >= 4, (len(facts), len(orders))
    return facts


@requires_java
def test_the_abort_witness_is_the_sessions_own_close_whatever_order_the_candidates_arrive_in(tmp_path):
    """The bite: the same facts read under every candidate order, and one witness — the handler's own close.

    This is the finding's own measurement, made inside one process. The tree offers three candidate close calls
    (the handler's ``close(true)`` and the two overrides it resolves to), and the shipped read returned whichever
    the region's set met first: rotating the members is exactly that choice made by hand. A read that answers
    with the set's order fails here — on the rotations whose first member is a forwarder's body, it names
    ``KexForwardSupport.close`` or ``AgentForwardSupport.close`` instead of the session's own close.
    """
    root = _closing_tree(tmp_path)
    from deixon_engine.index.java import java_inputs
    candidates = _close_sites(CLOSING_HANDLER, java_inputs(root).facts.functions)
    assert len(candidates) == 3, candidates                    # the tree really does offer more than one site
    assert any(f == CLOSING_HANDLER for f, _line in candidates), candidates   # ... and one is the session's own

    facts = _abort_over_orders(root)

    assert all(f.passed is True for f in facts), [(f.passed, f.evidence) for f in facts]
    witnesses = [f.evidence for f in facts]
    assert len(set(witnesses)) == 1, witnesses                 # one fact, one site, whatever the order
    assert "reaches close in KexSession.exceptionCaught at line" in witnesses[0], witnesses[0]
    assert "'close(true)'" in witnesses[0], witnesses[0]
    assert "KexHandler.messageReceived hands the throwable" in witnesses[0], witnesses[0]


@requires_java
def test_the_witness_is_the_smallest_file_line_when_the_handler_has_no_close_of_its_own(tmp_path):
    """The other half of the rule, so the preference cannot become a licence to cite anything at hand.

    The same tree with the close handed on to a helper: the handler's own body makes no close call, so the
    preference has nothing to prefer and the fallback decides — the smallest ``file:line`` of the candidates
    that are left, which is ``AgentForwardSupport.java:6``. Not the handler's file, and not the first candidate
    the region lists: a rule that cannot be read off the arrival order is what this half pins.
    """
    root = _closing_tree(tmp_path, CLOSING_SESSION_HANDOFF)
    from deixon_engine.index.java import java_inputs
    functions = java_inputs(root).facts.functions
    candidates = _close_sites(CLOSING_HANDLER, functions)
    assert len(candidates) == 3, candidates
    assert not [f for f, _line in candidates if f == CLOSING_HANDLER], candidates   # nothing of its own to prefer

    facts = _abort_over_orders(root)

    assert all(f.passed is True for f in facts), [(f.passed, f.evidence) for f in facts]
    witnesses = [f.evidence for f in facts]
    assert len(set(witnesses)) == 1, witnesses
    assert "reaches close in AgentForwardSupport.close at line 6" in witnesses[0], witnesses[0]
    assert "'super.close(immediately)'" in witnesses[0], witnesses[0]


# -- the controls ----------------------------------------------------------------------------------
def test_every_control_holds_its_polarity(runs):
    got = {r.id: r for r in runs}
    assert all(r.ok for r in runs), [(r.id, r.outcome, r.expected, r.detail) for r in runs]
    assert got["causal"].outcome == "violated" and got["causal"].violated == "SafeRemoteKex"
    for clean in ("synchronised", "sync-transport", "patched"):
        assert got[clean].outcome == "clean", (clean, got[clean].detail)
    assert got["temporal-only"].violated == "NoNullExchange"
    assert got["non-vacuous"].ok, got["non-vacuous"].detail


def test_a_control_that_stops_distinguishing_fails_g4(tmp_path):
    """The bite: reverse the fix in the model, and the control that is supposed to remove the window no longer does.

    ``patched`` models the upstream fix (the reader waits for a prepared exchange). Its model conjunct is
    deleted here and nothing else changes: the variant now violates exactly like the main model, so it is no
    longer a control, and G4 goes red naming it."""
    broken = MODEL.replace('    /\\ (Readiness = "checked") => kex = "exchange"\n', "")
    assert broken != MODEL, "the readiness guard is not in the model any more"
    s, c = tmp_path / "KexAssignWindow.tla", tmp_path / "KexAssignWindow.cfg"
    s.write_text(broken)
    c.write_text(CFG)
    runs = control_mod.run(s, c, PROFILE_PEER_KEX_RACE)
    patched = next(r for r in runs if r.id == "patched")
    assert patched.outcome == "violated" and patched.ok is False, patched
    m = _manifest(tmp_path, reviewer="reviewer")
    for r in runs:                       # the reversed runs, recorded as they came out
        m.record("control", "agent", id=r.id, outcome=r.outcome, expected=r.expected, ok=r.ok,
                 violated=r.violated, cfg=r.cfg, constant=r.constant, unread=r.unread)
    red = gate_mod.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert red.passed is False and "patched" in red.reason and "expected 'clean'" in red.reason


# -- the control's constant must be read by a transition -------------------------------------------
# The finding this section answers: the ``temporal-only`` control overrode ``Peer``, which occurred only as a
# CONSTANT and in ``SafeRemoteKex``, and the variant's cfg renamed that invariant away to check
# ``NoNullExchange`` instead. No step read ``Peer``, so the variant proved nothing about the actor — and G4
# read only the outcome strings, so it could not see it. The check is the linter's own
# (``TLA-PHANTOM-CAUSALITY``, the constant half), recorded by ``controls.write_variants`` and refused by G4.

def _phantom(tmp_path: Path, text: str) -> str:
    """``TLA-PHANTOM-CAUSALITY``'s reading of ``Peer`` in ``text``: "" when a transition reads it."""
    from deixon_engine.lints.tla import phantom_constant
    from deixon_engine.tla.cfg import load_cfg
    from deixon_engine.tla.text import read_module
    s, c = tmp_path / "Read.tla", tmp_path / "Read.cfg"
    s.write_text(text)
    c.write_text(CFG)
    return phantom_constant(read_module(text, s), load_cfg(c), "Peer")


def test_the_shipped_slice_reads_the_constant_its_temporal_control_overrides(tmp_path):
    """The guard change, read where the run reads it: ``Peer`` guards both peer actions, so overriding it selects
    an actor; the shipped shape before the guard — the constant in the invariant only — is what is refused."""
    assert _phantom(tmp_path, MODEL) == ""
    refused = _phantom(tmp_path, VACUOUS_MODEL)
    assert "TLA-PHANTOM-CAUSALITY" in refused and "Peer is read by no transition" in refused, refused
    assert "SafeRemoteKex" in refused, refused


def test_a_variant_whose_constant_no_transition_reads_is_refused_by_g4(tmp_path):
    """The bite for the held six-of-six admission.

    The shipped model with its two ``Peer`` guards deleted still "violates" ``NoNullExchange`` under the
    temporal-only variant — the outcome string G4 used to read is unchanged — and G4 refuses the variant anyway,
    because no transition reads the constant it overrides."""
    s, c = tmp_path / "KexAssignWindow.tla", tmp_path / "KexAssignWindow.cfg"
    s.write_text(VACUOUS_MODEL)
    c.write_text(CFG)
    runs = control_mod.run(s, c, PROFILE_PEER_KEX_RACE)
    temporal = next(r for r in runs if r.id == "temporal-only")
    assert (temporal.outcome, temporal.ok) == ("violated", True), temporal        # the outcome string alone passes
    assert "TLA-PHANTOM-CAUSALITY" in temporal.unread, temporal
    assert [r.id for r in runs if r.unread] == ["temporal-only"], [(r.id, r.unread) for r in runs]

    m = _manifest(tmp_path)
    for r in runs:                              # recorded exactly as ``admission.run`` records them
        m.record("control", "agent", id=r.id, outcome=r.outcome, expected=r.expected, ok=r.ok,
                 violated=r.violated, cfg=r.cfg, constant=r.constant, unread=r.unread)
    red = gate_mod.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert red.passed is False and "temporal-only" in red.reason, red.reason
    assert "TLA-PHANTOM-CAUSALITY" in red.reason and "read by no transition" in red.reason, red.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and "G4" in a.failed and a.claim is None


def test_a_control_record_without_the_causality_reading_is_refused_by_g4(tmp_path):
    """Closed where the manifest is read: a record that does not carry the reading is refused, so a hand-written
    manifest cannot omit the one field that tells a control from an override nobody read."""
    m = _manifest(tmp_path)
    for r in m.of("control"):
        r.pop("unread", None)
    g4 = gate_mod.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert g4.passed is False and "does not say whether the overridden constant Peer" in g4.reason, g4.reason
    assert gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root).verdict == "temporal-only"


# -- the confirmation must be at the sink line, not merely contain it -------------------------------
# The finding this section answers: ``_sink_location`` compared with ``want in item``, a substring test on a
# ``file:line`` string. Both halves of a location extend each other — file names share suffixes, line numbers share
# prefixes — so a sink at ``AbstractSession.java:77`` matched a record at ``AbstractSession.java:771`` (another
# line) and a sink at ``Session.java:771`` matched one inside ``AbstractSession.java:771`` (another file). A
# confirmation is evidence about one line of one file; a record that is only a suffix of that location is not that
# line, and G3 would have printed the confirmed fault site while pointing at another.

def _log(root: Path, *locations: str, subject: str = "AbstractSession") -> None:
    """A tree's confirmation log, in ``FindingLog``'s shape, with one record per ``file:line`` location."""
    p = root / ".deixon" / "confirmations.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    out = []
    for i, loc in enumerate(locations):
        file, _colon, line = loc.rpartition(":")
        out.append(json.dumps({"id": f"c{i}", "subject": subject, "verdict": "confirmed",
                               "locations": {"step": {"file": file, "line": int(line)}}}))
    p.write_text("\n".join(out) + "\n")


SINK_AT = {"file": "AbstractSession.java", "line": 771}


def test_a_location_that_is_a_suffix_of_another_is_not_the_sink(tmp_path):
    """The bite: neither a longer line number nor a longer file name may stand in for the sink.

    Both are the sink's own characters continued, which is exactly what a substring test cannot tell apart."""
    root = tmp_path / "v0"
    root.mkdir()
    _log(root, "AbstractSession.java:7711")                       # the sink's digits, one longer
    assert admission_mod.confirmation_for(root, "AbstractSession", SINK_AT) is None, \
        "a line number the sink is a prefix of was accepted as the sink"
    _log(root, "BigAbstractSession.java:771")                     # the sink's file name, one longer
    assert admission_mod.confirmation_for(root, "AbstractSession", SINK_AT) is None, \
        "a file name the sink is a suffix of was accepted as the sink"
    _log(root, "Session.java:771")                                # the sink's file name, shortened
    assert admission_mod.confirmation_for(root, "AbstractSession", SINK_AT) is None, \
        "a suffix of the sink's file name was accepted as the sink"


def test_the_shipped_location_still_admits_and_a_path_prefixed_tail_does_too(tmp_path):
    """The other direction, so the refusal is not a refusal of everything: the exact ``file:line`` a manifest's
    sink names is found, and so is the same tail behind a path — the boundary in front of it is a separator."""
    root = tmp_path / "v0"
    root.mkdir()
    _log(root, "AbstractSession.java:771")
    found = admission_mod.confirmation_for(root, "AbstractSession", SINK_AT)
    assert found is not None and found["at"] == "AbstractSession.java:771", found
    assert (found["id"], found["verdict"]) == ("c0", "confirmed")
    _log(root, "src/main/java/org/apache/sshd/AbstractSession.java:771")
    found = admission_mod.confirmation_for(root, "AbstractSession", SINK_AT)
    assert found is not None and found["at"] == "AbstractSession.java:771", found
    # a sink one digit shorter is still not a match for the longer line: the tail is matched whole
    assert admission_mod.confirmation_for(root, "AbstractSession",
                                          {"file": "AbstractSession.java", "line": 77}) is None


# -- the six gates ---------------------------------------------------------------------------------
def _manifest(tmp_path: Path, *, reviewer: str = "reviewer", reading_seq: int | None = None,
              reading_sha: str | None = None, owner: str = "owner", implementer: str = "implementer",
              statement: bool = True, evidence: bool = True) -> Manifest:
    root = tmp_path / "v0"
    root.mkdir(parents=True, exist_ok=True)
    m = Manifest.create(root, "kex", profile="peer-kex-race", owner=owner,
                        tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                              "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                        fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact",
                             "source": "upstream"},
                        sink={"file": "AbstractSession.java", "line": 771, "symbol": "handleKexMessage"},
                        actors={**ACTORS, "implementer": implementer},
                        model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})
    for o in (*PROFILE_PEER_KEX_RACE.obligations, PROFILE_PEER_KEX_RACE.abort):
        m.record("obligation", "agent", id=o.id, passed=True, evidence="read off the fixture tree")
    for c in PROFILE_PEER_KEX_RACE.controls:
        m.record("control", "agent", id=c.id, outcome=c.expect, expected=c.expect, ok=True,
                 violated=(None if c.expect == "clean" else
                           ("NoNullExchange" if c.id == "temporal-only" else "SafeRemoteKex")),
                 constant=next(iter(control_mod.OVERRIDES.get(c.id, {})), ""), unread="")
    m.record("confirmation", "agent", id="c0ffee", verdict="confirmed",
             at="AbstractSession.java:771", abort="the NPE leaves messageReceived and exceptionCaught closes the "
                                                  "session")
    p = root / ".deixon" / "confirmations.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": "c0ffee", "subject": "KexAssignWindow", "verdict": "confirmed",
                             "locations": {"ReceivePeerKexMessage": {"file": "AbstractSession.java",
                                                                    "line": 771}}}) + "\n")
    if not evidence:
        pass                                             # a manifest with no review on record at all
    elif reading_seq is None:
        m.record("reading", reviewer, model_sha256=reading_sha or sha256_text(MODEL),
                 text="the message passes the RUN guard and uses kex before the listener assigns it")
        m.record("verdict", reviewer, verdict="real", cwe="CWE-362", blind=True,
                 model_sha256=sha256_text(MODEL))
    else:
        m.record("verdict", reviewer, verdict="real", cwe="CWE-362", blind=True,
                 model_sha256=sha256_text(MODEL))
    if statement:
        m.record("statement", owner, text=PROFILE_PEER_KEX_RACE.sentence(
            tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
            sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    m.save()
    return m


def test_six_of_six_admits_the_one_sentence(tmp_path):
    m = _manifest(tmp_path)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates]
    assert a.verdict == "security" and a.passed == 6
    assert a.claim.sentence == PROFILE_PEER_KEX_RACE.sentence(tree="apache/mina-sshd",
                                                             sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
                                                             sink="AbstractSession.java:771")
    assert a.claim.limits == PROFILE_PEER_KEX_RACE.limits
    assert "CWE-362" in a.claim.sentence and "CVE not attributed" in a.statement


# -- G2's pass says what it read, clause by clause -------------------------------------------------
# The gate's reason used to be one fixed sentence: the four reachability facts and nothing from the records that
# answered them. Two slices whose facts differed — a peer path over other callees, a listener at another line, a
# guard's state written elsewhere, a use at another file and line — got the same words, so the pass could not be
# checked against the record and could not change when the record did. The tests here are the two directions that
# makes a check: a reason that quotes each fact it read (with the site a reader can go to), and a refusal for a
# record that passes while quoting nothing, since that was the one shape the fixed sentence covered up.

#: The reason G2 returned for every all-pass, whichever facts made it pass. Kept here as the sentence the reason must
#: no longer be, so the tests below are checks on a difference rather than on a wording.
FACTS_G2_CONSTANT = ("the peer reaches the fault site over resolved calls; the writer runs on a completion listener "
                     "the publisher does not wait for; the guard's state is published first; the use is unguarded")

#: One slice's four facts, in the words ``security.facts`` answers them with — the shape ``admission.run`` records.
FACTS = {
    "peer-origin": "messageReceived (inbound entry) reaches handleKexMessage over resolved calls: "
                   "messageReceived:10 -> decode:11 -> handleKexMessage:15",
    "async-transport": "doKexNegotiation registers performKexNegotiation as a callback at line 32 "
                       "('kexFuture.addListener(f -> { performKexNegotiation(); })') and returns without waiting",
    "publish-before-assign": "kexState is written in doKexNegotiation at line 31, before doKexNegotiation registers "
                             "the listener at line 32, and handleKexMessage's region reads it",
    "null-sink": "handleKexMessage reads kex at src/main/java/fx/KexSession.java:20 with no null test of it between "
                 "line 18 and the use",
}

#: A second slice, of the same shape and none of the same facts: other callees, another registration line, another
#: state, another use, in another file. Constructed, so that "the facts differ" is a difference a reader can see.
FACTS_ELSEWHERE = {
    "peer-origin": "accept (inbound entry) reaches useKey over resolved calls: accept:7 -> dispatch:9 -> useKey:14",
    "async-transport": "start registers assignKey as a callback at line 21 ('keys.onComplete(assignKey)') and "
                       "returns without waiting",
    "publish-before-assign": "phase is written in start at line 19, before start registers the listener at line 21, "
                             "and useKey's region reads it",
    "null-sink": "useKey reads key at src/main/java/fx/OtherSession.java:57 with no null test of it between line 51 "
                 "and the use",
}

#: The site each fixture's unguarded use is at: what a reader is given, and what a line number alone cannot be.
SITE, SITE_ELSEWHERE = "src/main/java/fx/KexSession.java:20", "src/main/java/fx/OtherSession.java:57"


def _say(m, facts: dict) -> None:
    """Supersede the manifest's obligation records with ``facts``, as a second run over the same slice would.

    G2 reads the newest record per obligation id, so appending is how the suite writes facts it means: nothing in
    the manifest is edited in place, and the gate's reading is measured on records the product would also accept."""
    for oid, text in facts.items():
        m.record("obligation", "agent", id=oid, passed=True, evidence=text)


def test_g2_quotes_the_facts_that_made_it_pass(tmp_path):
    """The bite: two slices whose facts differ get two reasons, each quoting its own facts and its own site.

    The old sentence could not do this — it was a constant, so both slices read identically and neither reader could
    check a clause. The assertions are therefore that every recorded fact appears in the reason verbatim (the gate
    quotes the record, it does not paraphrase it), that each fact sits beside the clause naming it (adjacency, not
    presence: a reason pairing one record's words with another's clause carried every fact and said nothing), and that
    each reason names the file and line its use is at and not the other slice's."""
    first, second = _manifest(tmp_path / "a"), _manifest(tmp_path / "b")
    _say(first, FACTS)
    _say(second, FACTS_ELSEWHERE)

    one, two = (gate_mod.gate_g2(m, PROFILE_PEER_KEX_RACE) for m in (first, second))
    assert one.passed is True, one.reason
    assert two.passed is True, two.reason
    assert one.reason != two.reason, "two slices with different facts printed one reason"
    for fact in FACTS.values():
        assert fact in one.reason, (fact, one.reason)
    for fact in FACTS_ELSEWHERE.values():
        assert fact in two.reason, (fact, two.reason)
    # the facts a reader needs by name: the callee chain with the line each call is on, the listener the writer runs
    # on and the absence of a wait after it, the guard's state, and the unguarded use at file:line
    assert "over resolved calls: messageReceived:10 -> decode:11 -> handleKexMessage:15" in one.reason, one.reason
    assert "'kexFuture.addListener" in one.reason and "returns without waiting" in one.reason, one.reason
    assert "kexState is written in doKexNegotiation at line 31" in one.reason, one.reason
    assert SITE in one.reason and SITE not in two.reason, (SITE, one.reason, two.reason)
    assert SITE_ELSEWHERE in two.reason and SITE_ELSEWHERE not in one.reason, (SITE_ELSEWHERE, one.reason, two.reason)
    # and each fact sits beside the clause that names it, in the gate's own shape: clause, ": ", the record's words.
    # Presence above is not the claim — a reason printing kexState's line under "the use is unguarded" carries all
    # four facts and checks none of them, and that mutation left every assertion before this one green.
    for o in PROFILE_PEER_KEX_RACE.obligations:
        assert f"{gate_mod.G2_FACT_CLAUSES[o.id]}: {FACTS[o.id]}" in one.reason, (o.id, one.reason)
        assert f"{gate_mod.G2_FACT_CLAUSES[o.id]}: {FACTS_ELSEWHERE[o.id]}" in two.reason, (o.id, two.reason)
    # and the fixed sentence it replaced is not what either reason says
    assert FACTS_G2_CONSTANT not in one.reason and FACTS_G2_CONSTANT not in two.reason, one.reason


def test_g2_refuses_a_pass_that_quotes_no_evidence(tmp_path):
    """The other direction: a record that passes and quotes nothing is refused, naming the fact it silences.

    This is the shape the fixed sentence could not see — the gate said the fact held and had nothing to show for it.
    The slice is otherwise 6/6's own, so the refusal is this record and not a broken manifest beside it."""
    m = _manifest(tmp_path)
    _say(m, FACTS)
    m.record("obligation", "agent", id="async-transport", passed=True, evidence="   ")   # a pass with nothing behind it

    g2 = gate_mod.gate_g2(m, PROFILE_PEER_KEX_RACE)
    assert g2.passed is False, g2.reason
    assert "the writer runs on a completion listener the publisher does not wait for" in g2.reason, g2.reason
    assert "passes and quotes no evidence" in g2.reason, g2.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.failed) == ("temporal-only", ("G2",)), (a.verdict, a.failed)
    assert a.claim is None


def test_g2_quotes_the_site_the_extractor_read_from_the_tree(tmp_path):
    """The product's path end to end: what ``facts.from_inputs`` answers is what G2 prints, site and all.

    Not skipped for a missing JDK, deliberately, as the hook's test is not: Java 17+ is the suite's prerequisite, and
    this is the one test that says the site a reader is given came off the tree rather than out of a record somebody
    wrote — a claim that must not be able to turn itself off.

    The two trees are the fixture and the same fixture with one blank line and one renamed callee, so the facts
    genuinely differ at the source rather than in a hand-written record: different chain, different lines, different
    file-and-line for the use. A reason quoting a line number the extractor did not read, or one site for both
    trees, fails here."""
    plain, shifted = tree(tmp_path / "a"), tree(tmp_path / "b", SHIFTED_SESSION)
    facts = {}
    for label, root in (("plain", plain), ("shifted", shifted)):
        got = facts_mod.read(root, ACTORS, sink_line=sink_line(root))
        m = _manifest(tmp_path / label)
        for o in got:
            m.record("obligation", "agent", id=o.id, passed=o.passed, evidence=o.evidence, missing=o.missing)
        facts[label] = (root, got, gate_mod.gate_g2(m, PROFILE_PEER_KEX_RACE))

    (root_a, got_a, g2_a), (root_b, got_b, g2_b) = facts["plain"], facts["shifted"]
    assert g2_a.passed is True, g2_a.reason
    assert g2_b.passed is True, g2_b.reason
    site_a = f"src/main/java/fx/KexSession.java:{sink_line(root_a)}"
    site_b = f"src/main/java/fx/KexSession.java:{sink_line(root_b)}"
    assert site_a != site_b, (site_a, site_b)
    null_a = next(o for o in got_a if o.id == "null-sink")
    assert site_a in null_a.evidence, null_a.evidence            # the fact itself carries the location
    assert site_a in g2_a.reason and site_b in g2_b.reason, (g2_a.reason, g2_b.reason)
    assert site_b not in g2_a.reason and site_a not in g2_b.reason, (g2_a.reason, g2_b.reason)
    assert g2_a.reason != g2_b.reason
    assert "decodeBuffer" in g2_b.reason and "decodeBuffer" not in g2_a.reason, (g2_a.reason, g2_b.reason)
    for o in got_a:
        if o.id in FACTS:                                    # the four facts G2 reads; the abort path is G3's
            # beside its own clause, on the product's path too: the words come from the extractor here, and a reason
            # that carried them under another record's clause would still contain every one of them
            assert f"{gate_mod.G2_FACT_CLAUSES[o.id]}: {o.evidence}" in g2_a.reason, (o.id, o.evidence, g2_a.reason)


# -- the claim is the sentence *and* its limits; there is no value a caller can print alone --------------
# The owner's rule: the narrowness travels beside the claim at every restatement. ``Admission.claim`` used to be the
# sentence as a plain string, so the only way to hold it was to hold it without the six limits — the restatement a
# rule like this exists to prevent, available by accident from the value the gates hand back.

def test_the_claim_is_the_sentence_and_its_six_limits_together(tmp_path):
    """The bite: the claim is one value holding both halves, and printing it prints every limit."""
    m = _manifest(tmp_path)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    claim = a.claim
    assert isinstance(claim, gate_mod.ClaimWithLimits), claim
    assert claim.sentence == PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    assert claim.limits == PROFILE_PEER_KEX_RACE.limits and len(claim.limits) == 6, claim.limits
    printed = str(claim)                                   # what a caller who prints the claim gets
    assert printed.startswith(claim.sentence + " "), printed
    assert all(limit in printed for limit in claim.limits), printed
    assert "CVE not attributed" in printed and "no severity or CVSS" in printed, printed
    assert printed == a.statement


def test_there_is_no_claim_without_the_limits(tmp_path):
    """The other half of the shape: a slice that is not 6/6 carries no claim at all, never a bare sentence."""
    a = gate_mod.admit(_manifest(tmp_path, reviewer="implementer"), PROFILE_PEER_KEX_RACE, root=tmp_path / "v0")
    assert (a.verdict, a.passed, a.claim) == ("temporal-only", 5, None)
    assert PROFILE_PEER_KEX_RACE.cwe not in a.statement


def test_the_tool_output_prints_the_claim_with_its_limits(tmp_path):
    """And where a person reads it: ``admission._as_dict``'s ``claim`` field is the pair, not the sentence.

    This is the field an agent restates; if it held the sentence alone, following the rule would depend on the
    agent also reading ``statement`` and knowing to put the two together."""
    m = _manifest(tmp_path)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    out = admission_mod._as_dict(a, m)
    assert out["claim"] == f"{a.claim.sentence} Not a general claim: " + \
        "; ".join(PROFILE_PEER_KEX_RACE.limits) + ".", out["claim"]
    assert all(limit in out["claim"] for limit in PROFILE_PEER_KEX_RACE.limits), out["claim"]
    other = _manifest(tmp_path / "b", reviewer="implementer")
    refused = admission_mod._as_dict(gate_mod.admit(other, PROFILE_PEER_KEX_RACE, root=other.root), other)
    assert refused["claim"] is None


def test_six_of_six_needs_a_reviewer_who_did_not_implement_it(tmp_path):
    """The same manifest, reviewed by its implementer: five of six, temporal-only, no CWE in the verdict."""
    m = _manifest(tmp_path, reviewer="implementer")
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and a.passed == 5 and a.failed == ("G5",)
    assert a.claim is None and "no security category is claimed" in a.statement
    assert "No CWE is attributed" in a.statement
    assert PROFILE_PEER_KEX_RACE.cwe not in a.statement


def test_a_verdict_with_no_reading_fails_g5(tmp_path):
    m = _manifest(tmp_path, reading_seq=0)          # a verdict recorded, no reading at all
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.failed == ("G5",) and a.verdict == "temporal-only"
    g5 = next(g for g in a.gates if g.id == "G5")
    assert "no reviewer's reading is recorded" in g5.reason


def test_a_reading_after_the_verdict_fails_g5(tmp_path):
    """Move the reading's seq past the verdict's: the reading is no longer fixed before the verdict."""
    m = _manifest(tmp_path)
    rd = next(r for r in m.data["records"] if r["kind"] == "reading")
    vd = next(r for r in m.data["records"] if r["kind"] == "verdict")
    rd["seq"], vd["seq"] = vd["seq"] + 10, rd["seq"]
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "no reading written before it" in g5.reason


def test_a_reading_of_another_model_fails_g5(tmp_path):
    m = _manifest(tmp_path, reading_sha="b" * 64)
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "different model" in g5.reason


# -- G5 keeps every problem it recorded, and says where its evidence comes from ---------------------
# Two findings, one gate. ``gate_g5`` appended "the implementer reviewed its own change" to ``problems`` and then
# returned the pass for the *other* verdict, dropping the list with it: a manifest carrying a recorded self-review
# beside an independent one was accepted. And nothing in the product writes a ``reading`` or a ``verdict``, so the
# record the gate reads exists only because somebody typed it into the manifest; the refusal now says so instead
# of implying an independent reviewer was asked and did not answer.

def test_a_self_review_beside_an_independent_verdict_is_refused_by_g5(tmp_path):
    """The bite: the self-review is the only problem on record, and it is the refusal."""
    m = _manifest(tmp_path)                    # the independent reading and verdict, by "reviewer"
    assert gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE).passed is True          # the control
    m.record("reading", "implementer", model_sha256=sha256_text(MODEL),
             text="the message uses kex before the listener assigns it")
    m.record("verdict", "implementer", verdict="real", cwe="CWE-362", blind=True,
             model_sha256=sha256_text(MODEL))
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False, g5.reason
    assert "implementer: the implementer reviewed its own change" in g5.reason, g5.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G5",), None), \
        [(g.id, g.passed, g.reason) for g in a.gates]


def test_g5_says_its_review_record_has_no_writer(tmp_path):
    """The provenance, said where there is no evidence: no tool appends a reading or a verdict, so the record is
    hand-written into the manifest — both branches of "no evidence" carry the sentence."""
    writer = "no writer exists for this record: no tool in deixon appends a reviewer's reading"
    assert writer in gate_mod.NO_EVIDENCE_WRITER, gate_mod.NO_EVIDENCE_WRITER

    m = _manifest(tmp_path, evidence=False)                 # no reading and no verdict at all
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "no reviewer's reading is recorded" in g5.reason, g5.reason
    assert writer in g5.reason, g5.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and "G5" in a.failed and a.claim is None

    m = _manifest(tmp_path / "b")                           # the reading on record, no verdict after it
    m.data["records"] = [r for r in m.data["records"] if r["kind"] != "verdict"]
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "no verdict follows it" in g5.reason, g5.reason
    assert writer in g5.reason, g5.reason


def test_the_pins_belong_to_the_owner(tmp_path):
    m = _manifest(tmp_path)
    with pytest.raises(ManifestError, match="only the manifest owner"):
        m.pin("implementer", tree={"repo": "elsewhere", "sha": "0" * 40})
    with pytest.raises(ManifestError, match="is not a pin"):
        m.pin("owner", colour="blue")
    m.pin("owner", fix={"sha": "1" * 40, "match": "exact"})
    m.record("obligation", "implementer", id="extra", passed=True, evidence="evidence may be appended by anyone")
    assert m.data["fix"]["sha"] == "1" * 40 and m.of("pin")[-1]["fields"] == ["fix"]


def test_a_statement_that_is_not_the_sentence_fails_g6(tmp_path):
    m = _manifest(tmp_path)
    m.record("statement", "owner", text="we support CWE-362 now", limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "not the allowed sentence" in g6.reason


def test_an_unknown_profile_is_refused():
    with pytest.raises(KeyError, match="unknown security profile"):
        get("cwe-everything")


# -- an implementer who cannot be named is a refusal, never a pass ----------------------------------
def test_g5_refuses_when_the_manifest_names_no_implementer(tmp_path):
    """With nobody named as the implementer the gate cannot show that the reviewer was somebody else, so it
    refuses. Passing here is what a single self-declared reading would need to carry a category alone."""
    m = _manifest(tmp_path)
    m.data["actors"].pop("implementer")            # a copy edited by hand: the contract check never saw it
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False
    assert "names no implementer" in g5.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and "G5" in a.failed and a.claim is None


def test_a_manifest_cannot_be_created_without_an_implementer(tmp_path):
    """The contract names the implementer, so a slice with none on record is refused where the manifest is
    written, not only where it is read."""
    with pytest.raises(ManifestError, match="no implementer"):
        Manifest.create(tmp_path / "v0", "kex", profile="peer-kex-race", owner="owner",
                        tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                              "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                        fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact"},
                        sink={"file": "AbstractSession.java", "line": 771},
                        actors=ACTORS,                     # the four functions, and no implementer
                        model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})


def test_the_owner_pins_the_implementer_and_nobody_else_does(tmp_path):
    """Who implemented the slice is an input, pinned with the actors: the owner moves it and the move is
    recorded, a reader cannot append a different one, and it is not a pin of its own."""
    m = _manifest(tmp_path)
    with pytest.raises(ManifestError, match="only the manifest owner"):
        m.pin("implementer", actors={**ACTORS, "implementer": "somebody"})
    with pytest.raises(ManifestError, match="is not a pin"):
        m.pin("owner", implementer="somebody")
    m.pin("owner", actors={**ACTORS, "implementer": "somebody"})
    assert m.data["actors"]["implementer"] == "somebody"
    assert m.of("pin")[-1]["fields"] == ["actors"]
    assert gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE).passed is True


def test_the_implementer_is_read_where_the_manifest_records_it(tmp_path):
    """An exported slice carries the implementer at the top level, older than ``actors.implementer``; one
    accessor reads either, so the gate cannot check a field the manifest is not naming."""
    m = _manifest(tmp_path)
    m.data["actors"].pop("implementer")
    m.data["implementer"] = "implementer"
    m.save()
    assert gate_mod.gate_g5(Manifest.load(m.root, "kex"), PROFILE_PEER_KEX_RACE).passed is True
    m.data["implementer"] = "reviewer"                # the same field, and the implementer is refused
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "reviewed its own change" in g5.reason


@pytest.mark.parametrize("as_written", ["implementer", "Implementer", " implementer ", "IMPLEMENTER"])
def test_a_reviewer_who_is_the_implementer_is_refused_under_any_spelling(tmp_path, as_written):
    m = _manifest(tmp_path, reviewer=as_written)
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "reviewed its own change" in g5.reason


# -- the owner's independence is an identity, not a string comparison -------------------------------
@pytest.mark.parametrize("owner", ["implementer", "Implementer", " implementer ", "IMPLEMENTER",
                                   "security-slice-seat", "Security-Slice-Seat", "security-slice-seat "])
def test_g6_refuses_an_owner_that_is_the_implementer_under_any_spelling(tmp_path, owner):
    """The owner names who may move the pins. The role word the manifest records the implementer under is not
    somebody else, and neither is the implementer's own name written another way."""
    m = _manifest(tmp_path, owner=owner, implementer="security-slice-seat")
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "owner is the implementer" in g6.reason
    assert gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root).verdict == "temporal-only"


def test_g6_passes_an_owner_who_is_somebody_else(tmp_path):
    m = _manifest(tmp_path, owner="release-owner", implementer="security-slice-seat")
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is True and "not the implementer" in g6.reason
    assert "appended by the manifest's owner 'release-owner'" in g6.reason, g6.reason


def test_g6_refuses_an_owner_that_is_the_role_another_manifest_key_names(tmp_path):
    """A role key in the manifest's own actor table resolves to the person it names."""
    m = _manifest(tmp_path, owner="seat", implementer="security-slice-seat")
    m.pin("seat", actors={**ACTORS, "implementer": "security-slice-seat", "seat": "security-slice-seat"})
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "owner is the implementer" in g6.reason


def test_g6_resolves_a_role_key_owner_and_its_statement_by_the_same_rule(tmp_path):
    """A role-key owner is not refused unconditionally: both sides of the appender check use one rule.

    ``owner: "seat"`` is a name the manifest's own actor table gives a holder for, and ``gates.owner_problem``
    already read the owner through that table when it asked whether the owner is the implementer. The appender
    check resolved the *record's* actor through the table and compared the result against the owner as it was
    written, so the two sides could never meet: the owner's own statement resolved to ``release-owner`` while the
    owner stayed ``seat``, and the manifest was refused whatever it carried. Both sides go through
    ``named_by_actors`` now, so one name's two spellings are one name — and the statement is the owner's either
    way, because the table says the key and the name are the same holder."""
    m = _manifest(tmp_path, owner="seat", implementer="implementer")
    m.pin("seat", actors={**ACTORS, "implementer": "implementer", "seat": "release-owner"})
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is True, g6.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed) == ("security", 6), [(g.id, g.reason) for g in a.gates if not g.passed]

    # and the person the key names may append the sentence too: the check resolves a name, not a spelling
    other = _manifest(tmp_path / "b", owner="seat", implementer="implementer", statement=False)
    other.pin("seat", actors={**ACTORS, "implementer": "implementer", "seat": "release-owner"})
    other.record("statement", "release-owner", text=PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = gate_mod.gate_g6(other, PROFILE_PEER_KEX_RACE)
    assert g6.passed is True, g6.reason

    # the refusal is not gone, only made: an appender the table does not name the owner for is still refused
    stranger = _manifest(tmp_path / "c", owner="seat", implementer="implementer", statement=False)
    stranger.pin("seat", actors={**ACTORS, "implementer": "implementer", "seat": "release-owner"})
    stranger.record("statement", "agent", text=PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    refused = gate_mod.gate_g6(stranger, PROFILE_PEER_KEX_RACE)
    assert refused.passed is False, refused.reason
    assert "appended by 'agent', not by the manifest's owner ('seat')" in refused.reason, refused.reason


# -- the run writes evidence and never the sentence; G6 reads the owner's statement -------------------
# The finding this section answers: ``admission.run`` appended the statement itself, once every gate but G6 had
# passed and the owner was not the implementer, and G6 then checked it. So the wording half of the gate was
# satisfied by construction on the product's own path — the run wrote the only record the gate read, and wrote it
# on a condition that had already found the other five green — and its pass counted nothing a second party had
# supplied. The run now appends evidence only, and G6 requires the manifest's **owner** to have appended the
# sentence: a run's own sentence is not evidence that somebody may make the claim.
def _runnable(tmp_path, monkeypatch, **kw) -> tuple[Manifest, Path, Path]:
    """A manifest whose evidence is complete, the model it pinned on disk, and the facts and controls stubbed:
    the run is then only the record and the admission."""
    m = _manifest(tmp_path, **{"statement": False, **kw})
    spec, cfg = m.root / "KexAssignWindow.tla", m.root / "KexAssignWindow.cfg"
    spec.write_text(MODEL)
    cfg.write_text(CFG)
    monkeypatch.setattr(admission_mod._facts, "read", lambda *a, **k: [])
    monkeypatch.setattr(admission_mod._controls, "run", lambda *a, **k: [])
    return m, spec, cfg


def test_the_run_writes_no_statement_and_the_slice_stays_five_of_six(tmp_path, monkeypatch):
    """``admission.run`` appends its evidence and nothing else: no statement, so G6 refuses and the slice is 5/6.

    The old shape wrote the sentence here and then admitted 6/6 on it. Now the run's own pass stops at the wording
    gate, and the only way past it is a statement the manifest's owner appended — which the second half of this
    test does by hand, exactly as a person would."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch)
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert out["verdict"] == "temporal-only" and out["passed"] == 5 and out["failed"] == ["G6"], \
        [(g["id"], g["reason"]) for g in out["gates"] if not g["passed"]]
    assert out["claim"] is None
    assert Manifest.load(m.root, "kex").of("statement") == [], "the run wrote a statement"

    # the owner appends the sentence: the same evidence now admits the category, with the limits beside it
    after = Manifest.load(m.root, "kex")
    after.record("statement", "owner", text=PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    after.save()
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert out["verdict"] == "security" and out["passed"] == 6, \
        [(g["id"], g["reason"]) for g in out["gates"] if not g["passed"]]
    assert out["claim"] == out["statement"]
    assert all(x in out["claim"] for x in PROFILE_PEER_KEX_RACE.limits)
    assert len(Manifest.load(m.root, "kex").of("statement")) == 1


def test_g6_refuses_a_statement_the_run_itself_appended(tmp_path):
    """The bite: the exact record the old run wrote, under the exact actor the run records its evidence as.

    ``"agent"`` is ``admission.run``'s own default actor, and it is what used to append the statement. G6 refuses
    it: the sentence is the manifest's owner's to append, and a gate that accepted the run's own output counted a
    gate the product could never fail."""
    m = _manifest(tmp_path, statement=False)
    m.record("statement", "agent", text=PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "appended by 'agent', not by the manifest's owner ('owner')" in g6.reason, g6.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G6",), None), \
        [(g.id, g.passed, g.reason) for g in a.gates]


def test_a_statement_appended_by_another_actor_that_is_not_the_owner_is_refused(tmp_path):
    """Nor by any other label: the implementer, the reviewer, or a name the manifest does not own.

    A statement is a claim, and exactly one party is named with authority to make it."""
    for actor in ("implementer", "reviewer", "security-slice-seat"):
        m = _manifest(tmp_path / actor, statement=False, implementer="security-slice-seat")
        m.record("statement", actor, text=PROFILE_PEER_KEX_RACE.sentence(
            tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
            sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
        g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
        assert g6.passed is False, (actor, g6.reason)
        assert f"appended by {actor!r}, not by the manifest's owner" in g6.reason, (actor, g6.reason)


def test_g6_asks_who_appended_every_statement_record_not_only_the_newest(tmp_path):
    """A run's sentence appended and then superseded is still a statement nobody else may have appended.

    The gate read the newest record alone, so the contract's "appended by the manifest's owner, and by nobody
    else" covered exactly one record: a run could append the sentence and the owner append it again above it, and
    G6 saw only the owner's — the run's own sentence stood in the manifest, unexamined, while the prose and the
    gate's own name described a rule over every record. It is asked of every statement record now. The wording and
    the limits stay the newest record's, because that is the sentence and the narrowness the claim is made in."""
    sentence = PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    m = _manifest(tmp_path, statement=False)
    m.record("statement", "agent", text=sentence, limits=list(PROFILE_PEER_KEX_RACE.limits))
    m.record("statement", "owner", text=sentence, limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "appended by 'agent', not by the manifest's owner ('owner')" in g6.reason, g6.reason
    assert "not the allowed sentence" not in g6.reason, g6.reason   # the newest is the owner's, and it is right
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G6",), None), \
        [(g.id, g.passed, g.reason) for g in a.gates]


def test_g6_refuses_a_statement_carrying_a_limit_the_profile_does_not(tmp_path):
    """The limits check is symmetric: the profile's set, with nothing added as well as nothing missing.

    It read the profile's six into the record's list — a subset test — so a statement carrying all six *and* a
    hedge of its own passed, while the pass reason said the exact set: a record could narrow the claim further
    than the profile allows and be admitted. ``sorted(limits) == sorted(profile.limits)`` refuses the extra, and
    the order the limits are written in still does not matter."""
    text = PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    m = _manifest(tmp_path, statement=False)
    m.record("statement", "owner", text=text,
             limits=[*PROFILE_PEER_KEX_RACE.limits, "and no other slice was examined"])
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "limits not in the profile: and no other slice was examined" in g6.reason, g6.reason
    assert "limits not carried" not in g6.reason, g6.reason        # the six are carried; the extra is the refusal
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G6",), None), \
        [(g.id, g.passed, g.reason) for g in a.gates]

    # the control: the profile's own six are the set, whatever order they are written in
    exact = _manifest(tmp_path / "b", statement=False)
    exact.record("statement", "owner", text=text, limits=list(reversed(PROFILE_PEER_KEX_RACE.limits)))
    g6 = gate_mod.gate_g6(exact, PROFILE_PEER_KEX_RACE)
    assert g6.passed is True, g6.reason
    assert "appended by the manifest's owner 'owner'" in g6.reason, g6.reason


def test_a_missing_statement_says_the_record_has_no_writer(tmp_path):
    """G6's provenance, said where there is no statement: nothing in deixon appends one any more, so the record
    the gate reads is hand-written into the manifest by its owner."""
    writer = "no tool in deixon appends a statement"
    assert writer in gate_mod.NO_STATEMENT_WRITER, gate_mod.NO_STATEMENT_WRITER
    m = _manifest(tmp_path, statement=False)
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "no statement is recorded" in g6.reason, g6.reason
    assert writer in g6.reason, g6.reason


def test_run_writes_no_statement_while_the_reviewer_is_refused(tmp_path, monkeypatch):
    """The other direction: with G5 red the run appends no statement either — and never did, now that it appends
    none on any path."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch, reviewer="implementer")
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert "G5" in out["failed"] and out["verdict"] == "temporal-only" and out["claim"] is None
    assert Manifest.load(m.root, "kex").of("statement") == []


def test_run_writes_no_statement_when_the_owner_is_the_implementer(tmp_path, monkeypatch):
    """And with the owner's independence refused: the claim is not the implementer's to make."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch, owner="implementer", implementer="security-slice-seat")
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert "G6" in out["failed"] and out["verdict"] == "temporal-only" and out["claim"] is None
    assert Manifest.load(m.root, "kex").of("statement") == []


# -- a malformed actor is refused closed, never coerced into a name ---------------------------------
# The finding this section answers: ``implementer_of`` coerced with ``str()``, so a dict under
# ``actors.implementer`` became a truthy bogus name and the "an implementer is named" check passed; ``validate_pins``
# checked that the actors were *present* and not that they were strings; and a hand-edited manifest whose
# ``actors.implementer`` was a dict reached ``admit`` and scored 6/6. Every test below fails closed: a shape that is
# not a non-empty string is a refusal, at the accessor, at the contract check, and at both independence gates.
# ``MUTATIONS`` at the foot of the file replays each half of the repair, so the claim that these tests bite is a
# measurement (``roles/README.md`` rule 12).

def _create(tmp_path: Path, **actors) -> Manifest:
    """Create a manifest with the suite's pins, overriding one entry of the actor table at a time.

    The write path is the point: ``Manifest.create`` runs ``validate_pins``, so a malformed actor is refused where
    the manifest is written, not only where it is read."""
    return Manifest.create(tmp_path / "v0", "kex", profile="peer-kex-race", owner="owner",
                           tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                                 "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                           fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact"},
                           sink={"file": "AbstractSession.java", "line": 771},
                           actors={**ACTORS, "implementer": "implementer", **actors},
                           model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})


def test_a_dict_implementer_is_refused_at_validation_and_never_reaches_six_of_six(tmp_path):
    """The finding itself: a dict under ``actors.implementer``.

    ``str({"seat": "implementer"})`` is a truthy string naming nobody, so the old accessor satisfied "an implementer
    is named" and the owner was trivially somebody else — six of six on a manifest with no implementer at all. Now
    the accessor reads no name, the contract check refuses the shape, and both independence gates refuse: four of
    six, temporal-only, no category."""
    m = _manifest(tmp_path)
    assert gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root).passed == 6      # the control
    m.data["actors"]["implementer"] = {"seat": "implementer"}     # hand-edited: the contract check never saw it

    assert implementer_of(m.data) == "", "the accessor coerced a dict into a name"
    with pytest.raises(ManifestError, match=r"actors\.implementer is not a name but a dict"):
        m.validate_pins()

    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed) == ("temporal-only", 4, ("G5", "G6")), \
        [(g.id, g.passed, g.reason) for g in a.gates]
    assert a.claim is None and PROFILE_PEER_KEX_RACE.cwe not in a.statement
    for gate_id in ("G5", "G6"):
        reason = next(g for g in a.gates if g.id == gate_id).reason
        assert "actors.implementer is not a name but a dict" in reason, (gate_id, reason)


def test_a_malformed_manifest_on_disk_is_refused_before_the_six_are_read(tmp_path, monkeypatch):
    """The run path: ``admission.run`` validates before it records or admits, so the manifest that would have scored
    6/6 appends nothing and reaches no admission at all."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch)
    m.data["actors"]["implementer"] = {"seat": "implementer"}
    m.save()
    records = len(m.data["records"])

    with pytest.raises(ManifestError, match="not a name but a dict"):
        admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)

    after = Manifest.load(m.root, "kex")
    assert len(after.data["records"]) == records, "the refused run appended to the manifest"
    assert after.of("statement") == []


MALFORMED_IMPLEMENTERS = [
    {"seat": "implementer"},
    ["implementer"],
    {"implementer"},
    7,
    True,
]


@pytest.mark.parametrize("as_written", MALFORMED_IMPLEMENTERS,
                         ids=["dict", "list", "set", "int", "bool"])
def test_a_malformed_implementer_is_refused_at_the_accessor_and_at_both_gates(tmp_path, as_written):
    """Every non-string shape, from the accessor down to the gates: no name, no admission."""
    assert implementer_of({"actors": {"implementer": as_written}}) == ""
    m = _manifest(tmp_path)
    m.data["actors"]["implementer"] = as_written
    with pytest.raises(ManifestError, match=r"actors\.implementer is not a name but a"):
        m.validate_pins()
    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "not a name but a" in g5.reason, g5.reason
    assert g6.passed is False and "not a name but a" in g6.reason, g6.reason
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.passed < 6 and a.verdict == "temporal-only" and a.claim is None


@pytest.mark.parametrize("role,value,expected", [
    ("entry", 1, r"actors\.entry is not a name but a int \(1\)"),
    ("publisher", ["fx.KexSession.doKexNegotiation"], r"actors\.publisher is not a name but a list"),
    ("writer", None, r"actors\.writer is missing"),
    ("sink", {"fn": "fx.KexSession.handleKexMessage"}, r"actors\.sink is not a name but a dict"),
])
def test_an_actor_that_is_not_a_string_is_refused_at_validation(tmp_path, role, value, expected):
    """The contract's other half: presence was checked, type was not. An int, a list, a dict and a missing key are
    each refused, by name."""
    with pytest.raises(ManifestError, match=expected):
        _create(tmp_path, **{role: value})


@pytest.mark.parametrize("role", ["entry", "publisher", "writer", "sink", "implementer"])
@pytest.mark.parametrize("blank", ["", "   "], ids=["empty", "spaces"])
def test_an_actor_that_is_an_empty_string_is_refused(tmp_path, role, blank):
    """An empty (or blank) name names nobody, so it is refused like a missing one rather than read as one."""
    with pytest.raises(ManifestError, match=rf"actors\.{role} is an empty string"):
        _create(tmp_path, **{role: blank})


@pytest.mark.parametrize("implementer", ["implementer", " security-slice-seat ", "security-slice-seat"])
def test_a_well_formed_implementer_still_admits_six_of_six(tmp_path, implementer):
    """The control: a name is still a name, with its surrounding space set aside as before, and the manifest still
    admits exactly as it did — six of six and the one sentence."""
    m = _manifest(tmp_path, implementer=implementer)
    m.validate_pins()
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates if not g.passed]
    assert (a.verdict, a.passed) == ("security", 6) and a.claim is not None


def test_the_temporal_only_fallback_is_unchanged_for_an_implementer_that_is_named(tmp_path):
    """And the other unchanged path: a named implementer who reviewed its own change is still five of six, refused
    on G5's own rule rather than on the contract's."""
    m = _manifest(tmp_path, implementer="security-slice-seat", reviewer="security-slice-seat")
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G5",), None)
    assert "reviewed its own change" in next(g for g in a.gates if g.id == "G5").reason


# -- the owner is a name too: a shape that is not one is refused at both ends ------------------------
# The finding this section answers: ``gates.owner_problem`` asked ``if not owner`` and ``validate_pins`` asked
# ``if not d.get("owner")``, so the *type* was never read. A dict, a list, a number, ``True`` and a run of spaces
# are all truthy, so each passed ``create``, each passed G6 — the independence test read the shape as nobody, and
# nobody is trivially somebody other than the implementer — and the run reached ``admission.run`` at six of six
# with the printed claim. One check, in one place (``manifest.owner_problem``), refuses all of them: a non-empty
# string or a refusal that names the field and the type. Absence keeps its wording; only a malformed type gains one.

#: every shape the finding names, with the wording its refusal must carry. ``none`` and the two blank spellings
#: are the *absence* branch — they name nobody — so they keep each site's existing sentence rather than gain a new
#: one, which is why the contract's wording and G6's differ: each site's absence wording is preserved as it was.
NO_OWNER = r"no owner: a manifest nobody may change its pins is not admissible"
GATE_NO_OWNER = r"the manifest names no owner"
MALFORMED_OWNERS = [
    ({"seat": "owner"}, dict, r"owner is not a name but a dict", r"owner is not a name but a dict"),
    (["owner"], list, r"owner is not a name but a list", r"owner is not a name but a list"),
    (7, int, r"owner is not a name but a int \(7\)", r"owner is not a name but a int \(7\)"),
    (True, bool, r"owner is not a name but a bool \(True\)", r"owner is not a name but a bool \(True\)"),
    (None, type(None), NO_OWNER, GATE_NO_OWNER),
    ("   ", str, NO_OWNER, GATE_NO_OWNER),
    ("", str, NO_OWNER, GATE_NO_OWNER),
]
MALFORMED_OWNER_IDS = ["dict", "list", "int", "bool", "none", "blank", "empty"]
MALFORMED_OWNER_VALUES = [case[0] for case in MALFORMED_OWNERS]
NON_STRING_OWNER_VALUES = ({"seat": "owner"}, ["owner"], 7, True)
BLANK_OWNER_VALUES = ("   ", "", "\t\n")


def _create_with_owner(tmp_path: Path, owner) -> Manifest:
    """``Manifest.create`` with the suite's pins and the owner under test: the write path, which validates."""
    return Manifest.create(tmp_path / "v0", "kex", profile="peer-kex-race", owner=owner,
                           tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                                 "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                           fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact"},
                           sink={"file": "AbstractSession.java", "line": 771},
                           actors={**ACTORS, "implementer": "implementer"},
                           model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})


@pytest.mark.parametrize("owner,_shape,contract_expected,gate_expected", MALFORMED_OWNERS,
                         ids=MALFORMED_OWNER_IDS)
def test_a_malformed_owner_is_refused_at_create(tmp_path, owner, _shape, contract_expected, gate_expected):
    """Each shape, refused where the manifest is *written*: ``create`` validates before it saves.

    The finding's first half. ``owner`` was a ``str`` hint and nothing more, so ``create`` accepted every truthy
    shape and wrote the manifest — the file a later run then admitted at six of six."""
    with pytest.raises(ManifestError, match=contract_expected):
        _create_with_owner(tmp_path, owner)
    assert not (tmp_path / "v0" / ".deixon" / "security" / "kex.json").exists(), \
        "a manifest was written for an owner that was refused"


@pytest.mark.parametrize("owner,_shape,contract_expected,gate_expected", MALFORMED_OWNERS,
                         ids=MALFORMED_OWNER_IDS)
def test_a_malformed_owner_is_refused_at_validation(tmp_path, owner, _shape, contract_expected,
                                                     gate_expected):
    """And where the manifest is *read*: the same check at ``validate_pins``, for a hand-edited file the write
    path never saw. ``admission.run`` calls it before it records or admits anything."""
    m = _manifest(tmp_path)
    m.validate_pins()                                    # the control: the well-formed owner passes
    m.data["owner"] = owner                              # hand-edited, exactly as the finding measured
    with pytest.raises(ManifestError, match=contract_expected):
        m.validate_pins()


@pytest.mark.parametrize("owner,_shape,contract_expected,gate_expected", MALFORMED_OWNERS,
                         ids=MALFORMED_OWNER_IDS)
def test_a_malformed_owner_never_passes_g6(tmp_path, owner, _shape, contract_expected, gate_expected):
    """The gate half: with a malformed owner on the manifest, G6 refuses and the verdict is temporal-only.

    Truthiness let every one of these through: the name was compared as nobody, and nobody is somebody other
    than the implementer, so the claim was printed on a manifest with no owner at all."""
    m = _manifest(tmp_path)
    assert gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root).verdict == "security"     # the control
    m.data["owner"] = owner
    assert gate_mod.owner_problem(m) != ""
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, (owner, g6.reason)
    assert re.search(gate_expected, g6.reason), (owner, g6.reason)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and "G6" in a.failed and a.claim is None, \
        [(g.id, g.passed, g.reason) for g in a.gates]
    assert PROFILE_PEER_KEX_RACE.cwe not in a.statement


@pytest.mark.parametrize("owner,_shape,contract_expected,gate_expected", MALFORMED_OWNERS,
                         ids=MALFORMED_OWNER_IDS)
def test_a_malformed_owner_in_the_file_stops_the_run(tmp_path, monkeypatch, owner, _shape,
                                                      contract_expected, gate_expected):
    """The product's path: ``admission.run`` validates first, so the manifest that would have scored six of six
    appends no record, writes no statement and reaches no admission."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch)
    m.data["owner"] = owner
    m.save()
    records = len(m.data["records"])
    with pytest.raises(ManifestError, match=contract_expected):
        admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    after = Manifest.load(m.root, "kex")
    assert len(after.data["records"]) == records, "the refused run appended to the manifest"
    assert after.of("statement") == []


@pytest.mark.parametrize("owner", ["owner", "owner ", " owner", "Owner", "release-owner"])
def test_a_well_formed_owner_still_admits_six_of_six(tmp_path, owner):
    """The control the finding must not move: a name is still a name, and the well-formed path is byte-identical.

    Six of six, the one sentence, and G6's own pass reason names the owner who appended it — the check reads the
    type, so spacing and case reach the gate exactly as they did before."""
    m = _manifest(tmp_path, owner=owner)
    m.validate_pins()
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates if not g.passed]
    assert (a.verdict, a.passed) == ("security", 6) and a.claim is not None
    assert a.claim.sentence == PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    assert a.claim.limits == PROFILE_PEER_KEX_RACE.limits
    g6 = next(g for g in a.gates if g.id == "G6")
    assert g6.reason == (f"the exact allowed sentence, exactly the {len(PROFILE_PEER_KEX_RACE.limits)} limits, "
                         f"appended by the manifest's owner {owner!r} (not the implementer)")


def test_a_well_formed_owner_still_admits_five_of_six_when_the_implementer_reviewed_it(tmp_path):
    """And the other unchanged path: the run's statement and the temporal-only fallback are the same sentences.

    A named owner whose reviewer is the implementer is five of six on G5's own rule, with the same statement
    text; nothing this repair touches appears in either."""
    m = _manifest(tmp_path, owner="release-owner", reviewer="implementer")
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert (a.verdict, a.passed, a.failed, a.claim) == ("temporal-only", 5, ("G5",), None)
    assert "reviewed its own change" in next(g for g in a.gates if g.id == "G5").reason
    assert next(g for g in a.gates if g.id == "G6").passed is True


# -- the break-verification, executable: each half of the repair is replayed -------------------------

def _probe_the_accessor_refuses_a_malformed_implementer(module, context) -> None:
    """The named test's assertions, run against ``security.manifest``: the real module, or a mutant of it.

    The manifest's *data* is the suite's own factory's, but the object is ``module.Manifest``: the contract check
    the probe measures has to be the mutant's, or a patch to it would be invisible here (and a row that cannot be
    observed is worse than no row). Both ``ManifestError`` classes are accepted, the shipped one and the loaded
    module's own, so the row measures the refusal and not which class object raised it."""
    malformed = {"seat": "implementer"}
    assert module.implementer_of({"actors": {"implementer": malformed}}) == "", \
        "the accessor coerced a dict into a name"
    built = context.fixtures["manifest"](context.root)
    data = {**built.data, "actors": {**built.data["actors"], "implementer": malformed}}
    m = module.Manifest(built.root, "kex", data)
    try:
        m.validate_pins()
    except (ManifestError, module.ManifestError) as refused:
        assert "not a name but a dict" in str(refused), str(refused)
    else:
        raise AssertionError("a dict implementer passed validate_pins")


def _probe_both_independence_gates_refuse_a_malformed_implementer(module, context) -> None:
    """The gates' half, run against ``security.gates``: the real module, or a mutant of it."""
    m = context.fixtures["manifest"](context.root)
    m.data["actors"]["implementer"] = {"seat": "implementer"}
    g5 = module.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False and "not a name but a dict" in g5.reason, (g5.passed, g5.reason)
    g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "not a name but a dict" in g6.reason, (g6.passed, g6.reason)


ACCESSOR_COERCES = Mutation(
    name="implementer_of coerces with str() again (the finding's accessor)",
    target="manifest",
    old='    return value.strip() if isinstance(value, str) else ""\n',
    new='    return str(value or "").strip()\n',
    test="test_a_dict_implementer_is_refused_at_validation_and_never_reaches_six_of_six",
    probe=_probe_the_accessor_refuses_a_malformed_implementer,
)

TYPE_CHECK_REMOVED = Mutation(
    name="the non-string refusal deleted (presence checked, type not — the finding's contract check)",
    target="manifest",
    old="    # A name is a string. Anything else reaches here and is refused with the type it actually was; the branch is\n"
        "    # the refusal itself, so a manifest carrying a dict cannot fall through to \"an actor is named\".\n"
        '    return (f"{where} is not a name but a {type(value).__name__} ({value!r}): an actor must be a non-empty string")\n',
    new="",
    test="test_a_dict_implementer_is_refused_at_validation_and_never_reaches_six_of_six",
    probe=_probe_the_accessor_refuses_a_malformed_implementer,
)

G5_IGNORES_THE_IMPLEMENTER = Mutation(
    name="G5's implementer reading dropped",
    target="gates",
    old="    problem = implementer_problem(m.data, missing=GATE_NO_IMPLEMENTER)\n    if problem:\n",
    new='    problem = ""\n    if problem:\n',
    test="test_a_dict_implementer_is_refused_at_validation_and_never_reaches_six_of_six",
    probe=_probe_both_independence_gates_refuse_a_malformed_implementer,
)

G6_IGNORES_THE_IMPLEMENTER = Mutation(
    name="G6's owner-independence reading dropped",
    target="gates",
    old="    problem = implementer_problem(m.data, missing=OWNER_GATE_NO_IMPLEMENTER)\n    if problem:\n",
    new='    problem = ""\n    if problem:\n',
    test="test_a_dict_implementer_is_refused_at_validation_and_never_reaches_six_of_six",
    probe=_probe_both_independence_gates_refuse_a_malformed_implementer,
)

IMPLEMENTER_MUTATIONS = [ACCESSOR_COERCES, TYPE_CHECK_REMOVED, G5_IGNORES_THE_IMPLEMENTER,
                         G6_IGNORES_THE_IMPLEMENTER]


# -- the owner's half of the same replay: the write path, the read path and the gate -----------------

def _probe_the_contract_refuses_a_malformed_owner(module, context, shapes) -> None:
    """The named owner tests' assertions, against ``security.manifest``: the real module, or a mutant of it.

    Both ends are measured — ``Manifest.create``, which validates before it saves, and ``validate_pins`` on a
    hand-edited data dict — because the finding had two: the write path accepted every truthy shape and the read
    path accepted them again. The manifest's data is the suite's factory's; the object is ``module.Manifest``, so
    a patch to the check is observable. Both ``ManifestError`` classes are accepted, the shipped one and the
    loaded module's own."""
    built = context.fixtures["manifest"](context.root)
    data = built.data
    for shape in shapes:
        try:
            module.Manifest.create(built.root, "kex-owner", profile=data["profile"], owner=shape,
                                   tree=data["tree"], fix=data["fix"], sink=data["sink"],
                                   actors=data["actors"], model=data["model"])
        except (ManifestError, module.ManifestError):
            pass
        else:
            raise AssertionError(f"Manifest.create accepted owner={shape!r}")
        m = module.Manifest(built.root, "kex", {**data, "owner": shape})
        try:
            m.validate_pins()
        except (ManifestError, module.ManifestError):
            pass
        else:
            raise AssertionError(f"validate_pins accepted owner={shape!r}")


def _probe_g6_refuses_a_malformed_owner(module, context, cases) -> None:
    """The gate's half, against ``security.gates``: G6 red, and no six of six, for each shape — with the wording
    the row's own check produces.

    ``cases`` is ``(value, regex)`` pairs, and the wording is the point. With the owner's type check deleted G6
    still refuses this fixture, because the statement is then "appended by 'owner', not by the manifest's owner
    ({...})": a probe that read only "G6 is red" would score a deleted check as one it could not observe, which is
    the shape of row ``roles/README.md`` rule 12 calls worse than no gate."""
    m = context.fixtures["manifest"](context.root)
    for shape, wording in cases:
        m.data["owner"] = shape
        g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
        assert g6.passed is False, (shape, g6.passed, g6.reason)
        assert re.search(wording, g6.reason), (shape, g6.reason)
        a = module.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
        assert a.passed < 6 and a.claim is None, (shape, a.passed, a.verdict, a.claim)


#: The malformed shapes with the wording G6's own check gives each one: the type check's four, and the absence
#: branch's three (``""`` and ``"   "`` read as absent, not as malformed).
NON_STRING_OWNER_CASES = tuple((case[0], case[3]) for case in MALFORMED_OWNERS
                               if isinstance(case[0], (dict, list, int, bool)))
BLANK_OWNER_CASES = ((None, GATE_NO_OWNER), ("   ", GATE_NO_OWNER), ("", GATE_NO_OWNER))


OWNER_TYPE_CHECK_REMOVED = Mutation(
    name="the owner's type check deleted (truthiness only — the finding's create/validate_pins half)",
    target="manifest",
    old='    return (f"owner is not a name but a {type(value).__name__} ({value!r}): '
        'the owner must be a non-empty string")\n',
    new="",
    test="test_a_malformed_owner_is_refused_at_validation",
    probe=functools.partial(_probe_the_contract_refuses_a_malformed_owner, shapes=NON_STRING_OWNER_VALUES),
)

OWNER_BLANK_CHECK_REMOVED = Mutation(
    name="the owner's blank check deleted (a run of spaces read as a name)",
    target="manifest",
    old='        return "" if value.strip() else missing\n',
    new='        return ""\n',
    test="test_a_malformed_owner_is_refused_at_validation",
    probe=functools.partial(_probe_the_contract_refuses_a_malformed_owner, shapes=BLANK_OWNER_VALUES),
)

OWNER_ABSENCE_CHECK_REMOVED = Mutation(
    name="the owner's absence check deleted (a manifest with no owner passes the contract)",
    target="manifest",
    old="    if value is None:\n        return missing\n",
    new='    if value is None:\n        return ""\n',
    test="test_a_malformed_owner_is_refused_at_create",
    probe=functools.partial(_probe_the_contract_refuses_a_malformed_owner, shapes=(None,)),
)

G6_OWNER_TYPE_CHECK_REMOVED = Mutation(
    name="G6's owner type check reduced to truthiness (the finding's gate half)",
    target="gates",
    old="    problem = owner_field_problem(m.data, missing=GATE_NO_OWNER)\n",
    new='    problem = "" if m.data.get("owner") else GATE_NO_OWNER\n',
    test="test_a_malformed_owner_never_passes_g6",
    probe=functools.partial(_probe_g6_refuses_a_malformed_owner, cases=NON_STRING_OWNER_CASES),
)

G6_OWNER_FIELD_CHECK_REMOVED = Mutation(
    name="G6's owner field check deleted (absence and type both, a manifest with no owner may claim)",
    target="gates",
    old="    problem = owner_field_problem(m.data, missing=GATE_NO_OWNER)\n",
    new='    problem = ""\n',
    test="test_a_malformed_owner_never_passes_g6",
    probe=functools.partial(_probe_g6_refuses_a_malformed_owner, cases=BLANK_OWNER_CASES),
)

OWNER_MUTATIONS = [OWNER_TYPE_CHECK_REMOVED, OWNER_BLANK_CHECK_REMOVED, OWNER_ABSENCE_CHECK_REMOVED,
                   G6_OWNER_TYPE_CHECK_REMOVED, G6_OWNER_FIELD_CHECK_REMOVED]


# -- the third family: the causality refusal and G5's two repairs, replayed the same way ------------
# Each row patches one half of these repairs and runs the named test's own assertions against the mutant, so
# "G4 refuses a variant no transition reads" and "G5 keeps the self-review it recorded" are measurements.

def _probe_g4_refuses_a_vacuous_variant(module, context) -> None:
    """The named test's own assertion, against ``security.gates``: the vacuous variant is refused with the reason.

    The controls are the product's, not the mutant's — the mutation is in the gate — and the records are written
    exactly as ``admission.run`` writes them, so the row measures the gate's reading rather than a hand-made dict.
    """
    model, cfg = VACUOUS_MODEL, CFG
    s, c = context.root / "KexAssignWindow.tla", context.root / "KexAssignWindow.cfg"
    s.write_text(model)
    c.write_text(cfg)
    runs = control_mod.run(s, c, PROFILE_PEER_KEX_RACE)
    m = context.fixtures["manifest"](context.root)
    for r in runs:
        m.record("control", "agent", id=r.id, outcome=r.outcome, expected=r.expected, ok=r.ok,
                 violated=r.violated, cfg=r.cfg, constant=r.constant, unread=r.unread)
    g4 = module.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert g4.passed is False, g4.reason
    assert "TLA-PHANTOM-CAUSALITY" in g4.reason and "read by no transition" in g4.reason, g4.reason


def _probe_g5_refuses_a_recorded_self_review(module, context) -> None:
    """The named test's own assertion, against ``security.gates``: the self-review is the refusal."""
    m = context.fixtures["manifest"](context.root)
    m.record("reading", "implementer", model_sha256=sha256_text(MODEL),
             text="the message uses kex before the listener assigns it")
    m.record("verdict", "implementer", verdict="real", cwe="CWE-362", blind=True,
             model_sha256=sha256_text(MODEL))
    g5 = module.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False, g5.reason
    assert "implementer: the implementer reviewed its own change" in g5.reason, g5.reason


def _probe_g5_says_its_record_has_no_writer(module, context) -> None:
    """The named test's own assertion, against ``security.gates``: the provenance sentence is in the refusal."""
    m = context.fixtures["manifest"](context.root, evidence=False)
    g5 = module.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is False, g5.reason
    assert "no tool in deixon appends a reviewer's reading" in g5.reason, g5.reason


G4_CAUSALITY_DROPPED = Mutation(
    name="G4's causality check deleted (a variant no transition reads passes on its outcome string)",
    target="gates",
    old=("        if c.id in OVERRIDES:\n"
         "            unread = _causality_problem(c, r)\n"
         "            if unread:\n"
         "                problems.append(unread)\n"),
    new="",
    test="test_a_variant_whose_constant_no_transition_reads_is_refused_by_g4",
    probe=_probe_g4_refuses_a_vacuous_variant,
)

G5_PROBLEMS_DROPPED = Mutation(
    name="G5 returns the pass and drops its problems (the recorded self-review discarded)",
    target="gates",
    old="    if accepted is not None and not problems:\n",
    new="    if accepted is not None:\n",
    test="test_a_self_review_beside_an_independent_verdict_is_refused_by_g5",
    probe=_probe_g5_refuses_a_recorded_self_review,
)

G5_NO_WRITER_SENTENCE_REMOVED = Mutation(
    name="G5's provenance sentence blanked (the refusal implies a reviewer was asked)",
    target="gates",
    old=('NO_EVIDENCE_WRITER = ("no writer exists for this record: no tool in deixon appends a reviewer\'s reading or a "\n'
         '                      "reviewer\'s verdict, so the record G5 reads is written by hand into the manifest")\n'),
    new='NO_EVIDENCE_WRITER = ""\n',
    test="test_g5_says_its_review_record_has_no_writer",
    probe=_probe_g5_says_its_record_has_no_writer,
)

# -- the fourth family: the sink's location, G6's appender, and the claim's limits, replayed the same way --
# Three findings, three rows. ``_sink_location`` matched a ``file:line`` by substring; ``admission.run`` wrote the
# statement G6 read; ``Admission.claim`` held the sentence without the limits. Each row patches one half and runs
# the named test's own assertion against the mutant, so "restoring the substring match fails the test" is measured.

def _probe_the_sink_location_is_matched_at_its_tail(module, context) -> None:
    """The named test's own assertion against ``security.admission``: a longer location is not the sink."""
    _log(context.root, "AbstractSession.java:7711")
    assert module.confirmation_for(context.root, "AbstractSession", SINK_AT) is None, \
        "a line number the sink is a prefix of was accepted as the sink"
    _log(context.root, "AbstractSession.java:771")
    found = module.confirmation_for(context.root, "AbstractSession", SINK_AT)
    assert found is not None and found["at"] == "AbstractSession.java:771", found


def _probe_the_run_writes_no_statement(module, context) -> None:
    """The named test's own assertion against ``security.admission``: the run appends evidence and no sentence.

    The facts and the controls are replaced with stubs on the module under test, as the named test stubs them on
    the real module: the row measures the run's own record, not the checker's verdict."""
    class Stub:
        read = staticmethod(lambda *a, **k: [])
        run = staticmethod(lambda *a, **k: [])

    m = context.fixtures["manifest"](context.root, statement=False)
    spec, cfg = m.root / "KexAssignWindow.tla", m.root / "KexAssignWindow.cfg"
    spec.write_text(MODEL)
    cfg.write_text(CFG)
    module._facts, module._controls = Stub(), Stub()
    out = module.run(m.root, "kex", spec=spec, cfg=cfg)
    assert out["passed"] == 5 and out["failed"] == ["G6"], \
        [(g["id"], g["reason"]) for g in out["gates"] if not g["passed"]]
    stored = Manifest.load(m.root, "kex").of("statement")
    assert stored == [], f"the run wrote a statement: {stored}"


def _probe_g6_refuses_the_runs_own_statement(module, context) -> None:
    """The named test's own assertion against ``security.gates``: G6 refuses the run's own statement record."""
    m = context.fixtures["manifest"](context.root, statement=False)
    m.record("statement", "agent", text=PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "not by the manifest's owner ('owner')" in g6.reason, g6.reason


def _probe_the_claim_carries_its_limits(module, context) -> None:
    """The named test's own assertion against ``security.gates``: the claim holds the profile's six limits."""
    m = context.fixtures["manifest"](context.root)
    a = module.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.claim is not None, a.verdict
    assert a.claim.limits == PROFILE_PEER_KEX_RACE.limits, a.claim.limits
    printed = str(a.claim)
    assert all(limit in printed for limit in PROFILE_PEER_KEX_RACE.limits), printed


def _probe_the_output_renders_the_limits(module, context) -> None:
    """The named test's own assertion against ``security.admission``: the tool's ``claim`` field is the pair."""
    m = context.fixtures["manifest"](context.root)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    out = module._as_dict(a, m)
    assert all(limit in out["claim"] for limit in PROFILE_PEER_KEX_RACE.limits), out["claim"]


SINK_LOCATION_BY_SUBSTRING = Mutation(
    name="the sink location matched as a substring again (a longer line number or file name is accepted)",
    target="admission",
    old="        if _is_the_location(item, want):\n",
    new="        if want in item:\n",
    test="test_a_location_that_is_a_suffix_of_another_is_not_the_sink",
    probe=_probe_the_sink_location_is_matched_at_its_tail,
)

THE_RUN_WRITES_THE_STATEMENT = Mutation(
    name="the run appends the statement again (the writer G6 used to be satisfied by)",
    target="admission",
    old=("    m.save()\n"
         "    return _as_dict(admit(m, profile, root=root, confirmation=conf), m)\n"),
    new=("    m.save()\n"
         "    if not m.of(\"statement\"):\n"
         "        tree = m.data.get(\"tree\") or {}\n"
         "        m.record(\"statement\", actor, text=profile.sentence(\n"
         "            tree=tree.get(\"repo\") or \"repository\", sha=tree.get(\"sha\") or \"\",\n"
         "            sink=f\"{sink.get('file')}:{sink.get('line')}\"), limits=list(profile.limits))\n"
         "        m.save()\n"
         "    return _as_dict(admit(m, profile, root=root, confirmation=conf), m)\n"),
    test="test_the_run_writes_no_statement_and_the_slice_stays_five_of_six",
    probe=_probe_the_run_writes_no_statement,
)

G6_ACCEPTS_THE_RUNS_OWN_STATEMENT = Mutation(
    name="G6's appender check deleted (a statement the run wrote counts toward 6/6 again)",
    target="gates",
    old="        problems += [p for p in (_appender_problem(r, owner, owner_name, m) for r in ordered) if p]\n",
    new="",
    test="test_g6_refuses_a_statement_the_run_itself_appended",
    probe=_probe_g6_refuses_the_runs_own_statement,
)

# -- the fifth family: G6's three narrowings, replayed the same way ---------------------------------
# One row per finding, each undoing exactly one half of the repair and running the named test's own assertion
# against the mutant: the owner side of the appender comparison left unresolved, the attribution rule asked of the
# newest record alone, and the limits check back to a subset test.

def _probe_g6_resolves_both_sides_of_the_appender_check(module, context) -> None:
    """The named test's own assertion against ``security.gates``: a role-key owner's statement is not refused."""
    m = context.fixtures["manifest"](context.root, owner="seat", implementer="implementer")
    m.pin("seat", actors={**ACTORS, "implementer": "implementer", "seat": "release-owner"})
    g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is True, g6.reason


def _probe_g6_asks_who_appended_every_statement(module, context) -> None:
    """The named test's own assertion against ``security.gates``: a superseded run statement is still refused."""
    sentence = PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    m = context.fixtures["manifest"](context.root, statement=False)
    m.record("statement", "agent", text=sentence, limits=list(PROFILE_PEER_KEX_RACE.limits))
    m.record("statement", "owner", text=sentence, limits=list(PROFILE_PEER_KEX_RACE.limits))
    g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "appended by 'agent', not by the manifest's owner ('owner')" in g6.reason, g6.reason


def _probe_g6_refuses_a_limit_the_profile_does_not(module, context) -> None:
    """The named test's own assertion against ``security.gates``: an added non-claim is refused."""
    text = PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    m = context.fixtures["manifest"](context.root, statement=False)
    m.record("statement", "owner", text=text,
             limits=[*PROFILE_PEER_KEX_RACE.limits, "and no other slice was examined"])
    g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False, g6.reason
    assert "limits not in the profile: and no other slice was examined" in g6.reason, g6.reason


G6_RESOLVES_ONE_SIDE_OF_THE_APPENDER = Mutation(
    name="the appender comparison resolves the record's actor and leaves the owner unresolved again",
    target="gates",
    old="    if _identity(named_by_actors(appended_by, m)) != owner_name:\n",
    new="    if _identity(named_by_actors(appended_by, m)) != _identity(owner):\n",
    test="test_g6_resolves_a_role_key_owner_and_its_statement_by_the_same_rule",
    probe=_probe_g6_resolves_both_sides_of_the_appender_check,
)

G6_ATTRIBUTES_ONLY_THE_NEWEST_STATEMENT = Mutation(
    name="who appended the statement asked of the newest record alone",
    target="gates",
    old="        problems += [p for p in (_appender_problem(r, owner, owner_name, m) for r in ordered) if p]\n",
    new="        problems += [p for p in (_appender_problem(ordered[-1], owner, owner_name, m),) if p]\n",
    test="test_g6_asks_who_appended_every_statement_record_not_only_the_newest",
    probe=_probe_g6_asks_who_appended_every_statement,
)

G6_LIMITS_A_SUBSET_TEST = Mutation(
    name="the limits check a subset test again (an added non-claim passes)",
    target="gates",
    old="    if sorted(limits) == sorted(profile.limits):\n        return []\n",
    new="    if not [x for x in profile.limits if x not in limits]:\n        return []\n",
    test="test_g6_refuses_a_statement_carrying_a_limit_the_profile_does_not",
    probe=_probe_g6_refuses_a_limit_the_profile_does_not,
)

G6_MUTATIONS = [G6_RESOLVES_ONE_SIDE_OF_THE_APPENDER, G6_ATTRIBUTES_ONLY_THE_NEWEST_STATEMENT,
                G6_LIMITS_A_SUBSET_TEST]

CLAIM_DROPS_THE_LIMITS = Mutation(
    name="the claim's limits dropped (a caller is handed the sentence alone)",
    target="gates",
    old="        claim = ClaimWithLimits(sentence, tuple(profile.limits))\n",
    new="        claim = ClaimWithLimits(sentence, ())\n",
    test="test_the_claim_is_the_sentence_and_its_six_limits_together",
    probe=_probe_the_claim_carries_its_limits,
)

THE_TOOL_PRINTS_THE_SENTENCE_ALONE = Mutation(
    name="the tool's claim field reduced to the sentence (the limits left in another field)",
    target="admission",
    old='        "claim": None if a.claim is None else str(a.claim),\n',
    new='        "claim": None if a.claim is None else a.claim.sentence,\n',
    test="test_the_tool_output_prints_the_claim_with_its_limits",
    probe=_probe_the_output_renders_the_limits,
)

STATEMENT_MUTATIONS = [SINK_LOCATION_BY_SUBSTRING, THE_RUN_WRITES_THE_STATEMENT,
                       G6_ACCEPTS_THE_RUNS_OWN_STATEMENT, CLAIM_DROPS_THE_LIMITS,
                       THE_TOOL_PRINTS_THE_SENTENCE_ALONE]

# -- the sixth family: the abort witness's choice, replayed the same way ---------------------------
# Two rows, one per half of the repair: the candidate read off the region's set again (the finding itself — a
# different site per run), and the session's own close not preferred (a stable choice that is not the truer
# site). The probe is the named test's own assertions against ``security.facts``, candidate orders and all, so
# "the witness is read off a set again" is measured rather than written down.

def _probe_the_abort_witness_does_not_move(module, context) -> None:
    """The named test's own assertions against ``security.facts``: one witness under every candidate order.

    The region's *members* are the module's own read of the fixture tree, unpatched; only the order they arrive
    in is pinned, which is the whole of what the shipped candidate read depended on."""
    from deixon_engine.index.java import java_inputs
    root = _closing_tree(context.root)
    inputs = java_inputs(root)
    functions = inputs.facts.functions
    orders = _orders(sorted(module._region(CLOSING_HANDLER, functions, depth=2)))
    real_region = module._region
    witnesses = []
    try:
        for order in orders:
            module._region = lambda fn, fns, depth=4, _o=order: _Pinned(_o)
            fact = module.abort_path(inputs, ACTORS)
            assert fact.passed is True, fact.evidence
            witnesses.append(fact.evidence)
    finally:
        module._region = real_region
    assert len(set(witnesses)) == 1, witnesses
    assert "reaches close in KexSession.exceptionCaught at line" in witnesses[0], witnesses[0]
    assert "'close(true)'" in witnesses[0], witnesses[0]


THE_WITNESS_READ_OFF_A_SET = Mutation(
    name="the abort witness taken from the region's set again (a different site per run — the finding)",
    target="facts",
    old=("    calls = _close_calls(n, functions)\n"
         "    if not calls:\n"
         "        return None\n"
         "    own = [c for c in calls if c[1] == n]\n"
         "    return sorted(own or calls, key=lambda c: _close_order(c, functions))[0]\n"),
    new=("    for f in _region(n, functions, depth=2):\n"
         '        for c in functions[f].get("calls", []):\n'
         '            if (c.get("method") == "close" or "close(" in (c.get("text") or "")\n'
         '                    or c.get("method") == "closeNow"):\n'
         '                return (n, f, c.get("line"), (c.get("text") or "").strip()[:50])\n'
         "    return None\n"),
    test="test_the_abort_witness_is_the_sessions_own_close_whatever_order_the_candidates_arrive_in",
    probe=_probe_the_abort_witness_does_not_move,
)

THE_SESSIONS_OWN_CLOSE_NOT_PREFERRED = Mutation(
    name="a stable choice that is not the session's own close (the handler's own site not preferred)",
    target="facts",
    old=("    own = [c for c in calls if c[1] == n]\n"
         "    return sorted(own or calls, key=lambda c: _close_order(c, functions))[0]\n"),
    new="    return sorted(calls, key=lambda c: _close_order(c, functions))[0]\n",
    test="test_the_abort_witness_is_the_sessions_own_close_whatever_order_the_candidates_arrive_in",
    probe=_probe_the_abort_witness_does_not_move,
)

WITNESS_MUTATIONS = [THE_WITNESS_READ_OFF_A_SET, THE_SESSIONS_OWN_CLOSE_NOT_PREFERRED]

GATE_MUTATIONS = [G4_CAUSALITY_DROPPED, G5_PROBLEMS_DROPPED, G5_NO_WRITER_SENTENCE_REMOVED]

# -- the seventh family: G2's reason, replayed the same way ------------------------------------------
# Three rows, one per half of the repair plus the pairing: the fixed sentence restored in place of the quoted facts,
# the refusal for a record that passes while quoting nothing deleted, and the facts permuted so each is printed under
# another record's clause. Each runs the named test's own assertions against the mutant, so "restoring the constant
# fails the test that names it" is measured rather than written down — and so is "a mis-pairing fails it", which the
# first two rows and the presence assertions did not reach.

def _probe_g2_quotes_the_facts(module, context) -> None:
    """The named test's own assertions, against ``security.gates``: two slices, two reasons, each quoting its facts."""
    first = context.fixtures["manifest"](context.root / "a")
    second = context.fixtures["manifest"](context.root / "b")
    _say(first, FACTS)
    _say(second, FACTS_ELSEWHERE)
    one, two = (module.gate_g2(m, PROFILE_PEER_KEX_RACE) for m in (first, second))
    assert one.passed is True and two.passed is True, (one.reason, two.reason)
    for fact in FACTS.values():
        assert fact in one.reason, (fact, one.reason)
    for fact in FACTS_ELSEWHERE.values():
        assert fact in two.reason, (fact, two.reason)
    assert one.reason != two.reason, "two slices with different facts printed one reason"
    assert SITE in one.reason and SITE not in two.reason, (SITE, one.reason, two.reason)
    for o in PROFILE_PEER_KEX_RACE.obligations:
        assert f"{module.G2_FACT_CLAUSES[o.id]}: {FACTS[o.id]}" in one.reason, (o.id, one.reason)
        assert f"{module.G2_FACT_CLAUSES[o.id]}: {FACTS_ELSEWHERE[o.id]}" in two.reason, (o.id, two.reason)
    assert FACTS_G2_CONSTANT not in one.reason and FACTS_G2_CONSTANT not in two.reason, one.reason


def _probe_g2_refuses_a_pass_that_quotes_no_evidence(module, context) -> None:
    """The named test's own assertion, against ``security.gates``: a pass with nothing behind it is refused."""
    m = context.fixtures["manifest"](context.root)
    _say(m, FACTS)
    m.record("obligation", "agent", id="async-transport", passed=True, evidence="   ")
    g2 = module.gate_g2(m, PROFILE_PEER_KEX_RACE)
    assert g2.passed is False, g2.reason
    assert "the writer runs on a completion listener the publisher does not wait for" in g2.reason, g2.reason
    assert "passes and quotes no evidence" in g2.reason, g2.reason


G2_SAYS_THE_CONSTANT_AGAIN = Mutation(
    name="G2's pass the fixed sentence again (it cannot change when the records do)",
    target="gates",
    old=("    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"; \".join(f\"{_g2_clause(o.id)}: {quoted[o.id]}\" for o in profile.obligations))\n"),
    new=("    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"the peer reaches the fault site over resolved calls; the writer runs on a completion \"\n"
         "                \"listener the publisher does not wait for; the guard's state is published first; the use \"\n"
         "                \"is unguarded\")\n"),
    test="test_g2_quotes_the_facts_that_made_it_pass",
    probe=_probe_g2_quotes_the_facts,
)

G2_ACCEPTS_A_PASS_THAT_QUOTES_NOTHING = Mutation(
    name="G2's empty-evidence refusal deleted (a record that passes and quotes nothing passes)",
    target="gates",
    old=("    silent = [o.id for o in profile.obligations\n"
         "              if o.id in latest and latest[o.id].get(\"passed\") and not quoted[o.id]]\n"
         "    if missing or failed or silent:\n"),
    new=("    silent = []\n"
         "    if missing or failed or silent:\n"),
    test="test_g2_refuses_a_pass_that_quotes_no_evidence",
    probe=_probe_g2_refuses_a_pass_that_quotes_no_evidence,
)

G2_PAIRS_A_FACT_WITH_ANOTHER_CLAUSE = Mutation(
    name="G2's facts permuted across clauses (each record's words printed under another record's clause)",
    target="gates",
    old=("    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"; \".join(f\"{_g2_clause(o.id)}: {quoted[o.id]}\" for o in profile.obligations))\n"),
    new=("    order = [o.id for o in profile.obligations]\n"
         "    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"; \".join(f\"{_g2_clause(order[i])}: {quoted[order[i - 1]]}\"\n"
         "                          for i in range(len(order))))\n"),
    test="test_g2_quotes_the_facts_that_made_it_pass",
    probe=_probe_g2_quotes_the_facts,
)

G2_MUTATIONS = [G2_SAYS_THE_CONSTANT_AGAIN, G2_ACCEPTS_A_PASS_THAT_QUOTES_NOTHING,
                G2_PAIRS_A_FACT_WITH_ANOTHER_CLAUSE]

MUTATIONS = [*IMPLEMENTER_MUTATIONS, *OWNER_MUTATIONS, *GATE_MUTATIONS, *STATEMENT_MUTATIONS, *G6_MUTATIONS,
             *G2_MUTATIONS, *WITNESS_MUTATIONS]


@pytest.mark.parametrize("row", MUTATIONS, ids=[row.name for row in MUTATIONS])
def test_every_mutation_of_the_actor_contract_fails_the_named_test(row, tmp_path):
    """Rule 12: a break-verification is executable, or it is a docstring.

    Each row patches one half of this repair, imports the mutant fresh under a name of its own, and runs the named
    test's own assertions against it: they pass on the healthy module and raise under the mutant, which is what makes
    "restoring ``str()`` fails test 1" a measurement rather than a claim."""
    verdict = measure(row, tmp_path / "mutation", {"manifest": _manifest})
    assert verdict.bit, verdict.detail
