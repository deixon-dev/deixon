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

**Two fact obligations could not fail, and one of them could not even be read.** ``async-transport`` required "no
blocking call after the registration", and the Java extractor records no blocking calls at all, so the set was empty
on every Java tree for a reason unconnected to the code: a publisher that awaited a future right after registering
passed. The obligation now reads the calls the publisher makes after the registration and refuses when it makes any
on a tree that records no blocking facts — an undecidable fact is a refusal, not a pass. ``publish-before-assign``
required "a state the sink's region reads, written at or before the registration", with no guard check and no
exclusion of the field being assigned, so a writer method declared above the registration "published" the very field
whose assignment is the window, and a tree with no state publication at all passed. It now requires a write the peer
path reads before the use, of a state that is not the field the fault line reads. ``WAITING`` and ``UNPUBLISHED``
are the two fixtures that passed before the repair and are refused after it, and ``FACT_MUTATIONS`` replays each
vacuous reading on every run.

**A line meant nothing across functions, and "before" was never line-tested for a caller.** ``publish-before-assign``
counted a write as "before the registration" when the *function holding it* was declared above the registration, so
the listener target — declared above the publisher, and run when the future completes — published the very state the
guard validates, while the same body declared below was refused and a helper declared below and called before the
registration was falsely refused. It also accepted any read of that state in the sink's region or in a caller, with
no line test, so a caller reading it only after ``decode()`` returned passed with evidence saying it read it first.
A write is placed at the line of the publisher's own call that reaches it now, the registration's own call row and
the argument it installs are out of the publisher's region, and a caller's read is tested against that caller's own call
toward the sink. ``async-transport``'s pass sentence claimed the listener "runs on a later event", which no fact here
decides, and a spin wait made no call and passed: the pass says only what the facts decide, and work on a state at or
after the registration is refused. ``FACT_MUTATIONS`` is one row per clause of the two obligations — fifteen of them,
the four added after review being the writer excluded outright, the "at or before" boundary, a write two calls deep,
and an access written on the registration's own line — and G2's pass sentence said "at or before the registration",
which was the check it named; the last two paragraphs say where that went.

**Four edges the first pass at that repair left open, and what each one answered then.** A publisher that calls the
writer on a line of its own before the registration publishes, in both registration forms: the stop set is the
registration's row and the argument it carries, never the function the argument names, so ``addListener(this::writer)``
and a lambda get one answer for what the publisher itself did before the window. An access and a write written on the
registration's own line counted as at that line, not after it in one case and before it in the other only because of
where a character fell. And a write two calls deep says which call its line is. A body handed to some *other* call
before the registration — an executor lambda — was placed at the publisher's call and so counted as before the window:
that pass's prose said the facts name a listener registration and **could not tell an executor from a helper that runs
its argument on the spot**, so refusing every such body would refuse work that really does happen inline. That blanket
claim was too broad and is withdrawn by this pass (below, and in ``facts.py``); it stood only while no hand-off fact was
read, and a fixture pinned it rather than leaving it to prose.

**What this pass changed about those four, and the three boundaries beside them.** The executor limit is closed: it
was the fail-open, and a body handed to another call is not counted at all now. The write on the registration's own
line is closed too. The access on that line stays as it was, narrowed from a state name to one row. The two-call
depth stays, and its sentence says "two". Beside them, the caller-read boundary and the two gates that could not fail
are pinned by fixtures that tell them apart. ``FACT_MUTATIONS`` grows by five rows, and two of its rows are re-aimed
rather than added: the registration's row clause now covers argument bodies, and the "at or before" boundary now
measures the closed reading.

**The five findings of the review of that pass.** A skipped argument body is not always deferred — ``opt.ifPresent(x
-> kexState.compareAndSet(..))`` before the registration runs on the spot and does publish — so the refusal that said
"nothing is published" while leaving that write out now names the body it did not count and says which of the two
cases it is in: a body ``Handoffs`` records is **deferred** by that fact, and a body with no hand-off entry is one
**the facts record no hand-off for** and so do not place. The earlier sentence here — that the facts could not tell an
inline carrier from a deferred one — is the withdrawn claim: the hand-off table does separate the two, and the
refusal says which case a reader is looking at rather than asserting a limit that is no longer true. The receiver
exclusion stops at a row that is the registration's own: a registration called on a **local** of the field's name
leaves no row of the field, and the first read of that name on the line is the spin beside it, which the exclusion used
to swallow. The bound on the guard the sink's body reaches is stated as what it is — three functions, not two — and
pinned at both edges by a four-deep chain. ``before``'s ``<`` in the refusal text is pinned by a write of the raced
field on the registration's line, where a ``<=`` prints the placement M2 decided not to claim. And three stale names
in prose are gone: the row the registrar test names, a vacuous disjunction, and the fixtures this file hands its
probes.

**The fixture count, and the shapes the shadow reader still misses.** This pass adds **fifteen** fixtures, eight tests
and nine rows. The "ten fixtures" this round first counted were the argument-body and carrier fixtures alone; the five
beside them are the shadow reader's — a declaration in a comment, one in a string, a local beside a ``this.kexFuture``
receiver, a ``var``, and a for-each variable — and a count that omits them understates the change it describes. Three
shapes remain unread, and each errs on a named side: a Java **text block** (three double quotes opening and closing)
is not blanked by ``_code_only``, so a declaration written inside one is read as code and refuses a tree that passes
(over-strict); a **multi-declarator** (``Object a = x, kexFuture = y;``) is not read as a shadow, so the tree stays
unshadowed (fail-open); and a **parenthesised lambda parameter** (``(kexFuture) -> ...``) is not matched by
``_LAMBDA_PARAM`` (fail-open). Each is stated here because it was measured, not because it is acceptable: none is
fixed in this pass.

One more, and it is a difference in what a gate *says* rather than in what it reads: G2's pass was one fixed sentence
— the four reachability facts, and nothing from the records that answered them — so it read the same for a slice whose
peer path ran over three calls at one set of lines and for one whose path ran over two at another, and a reader could
check no clause of it. The pass now quotes each fact in the record's own words, the unguarded use at ``file:line`` among
them, and a record that passes while quoting nothing is refused with the fact it silences.
``test_g2_quotes_the_facts_that_made_it_pass`` and ``test_g2_refuses_a_pass_that_quotes_no_evidence`` are the bites,
and both halves are replayed in ``MUTATIONS`` at the foot of the file. The pass's pairing is pinned there as well: each
fact is asserted *next to its own clause*, not merely somewhere in the reason, so a reason that printed one record's
evidence under another record's clause fails — a permutation of the four facts left every earlier assertion green.

**A body handed to a project carrier that provably runs it inline is placed.** The refusal's "no hand-off, so
unplaced" class had a proven exception all along — a project method whose own body invokes the parameter — and the
INLINE rule places it: single argument, a pinned JDK functional type for the site's true binding, the SAM invoked on
the receiving parameter in the carrier's own body, every dispatch target. Placement is recursive (a body placed inside
a placed body), each placed body its own depth-2 unit, and the sentence names every placement it counts — carrier,
line and body, one clause per placed body on the path. Under it sits the fallback repair that makes the rows sound or
absent: the extractor's solver-failure path proved nothing (first overload walked, no arity check), so a ``typed_args``
row is emitted only for a provable binding now. Nineteen fixtures pin the rule's clauses in both polarities on trees
that share no text with the pilot, each multi-segment tree carrying an ambiguous canary whose absent row proves the
fallback fired; every earlier fixture keeps its verdict and its sentence byte-identically.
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
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE, Control, Obligation, Profile, get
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

# The two limits whose wording is approved word for word, spelled out here as literals rather than read from the
# profile: a pin that took them from ``PROFILE_PEER_KEX_RACE.limits`` would agree with whatever the profile said,
# which is the shape G6 refuses a statement for. Editing either limit in ``security/profile.py`` fails these.
LIMIT_NO_ADMISSION_AUTHORITY = (
    "not a claim either way about authentication bypass, or about exposure of a secret or key: the admission "
    "neither asserts nor excludes either, and no admission gate tests for them")
LIMIT_CVE_NOT_ATTRIBUTED = (
    "no CVE identifier is claimed or checked either way: this pipeline links the defect to no CVE identifier "
    "and does not look one up, so it neither asserts nor denies that a CVE exists now or is issued later for "
    "the same defect")


#: A second, constructed profile — the gates must read the profile they are handed, not the shipped peer-kex one.
#: Every field that names the category differs: the CWE chain, the actions, the obligations (their ids and the
#: questions they ask), the controls (their change/expect/why and the temporal-only property), the claim and the six
#: limits. The control *ids* stay in the gate's own vocabulary (``causal``, ``synchronised``, ``sync-transport``,
#: ``patched``, ``temporal-only``, ``non-vacuous``) because that is the contract ``gates.gate_g4`` and
#: ``controls.OVERRIDES`` read; what generalizes is the profile's content. It is registered here, in the test, and
#: never in ``security.profile``: the shipped contract admits exactly one profile name and the docs say "carries one
#: profile", so a product profile would move the public claim (C-SEC-1) this change must not touch.
SECOND_PROFILE = Profile(
    name="peer-token-race",
    title="an inbound peer message racing a deferred completion listener, before the session token it drives is assigned",
    cwe="CWE-367",
    resultant="CWE-908",
    property="SafeRemoteToken",
    actions=("StartAuth", "ReceivePeerAuthMessage"),
    obligations=(
        Obligation("token-origin", "the message the slice races is the peer's", "facts.functions call graph"),
        Obligation("async-token", "the assignment runs later, on a completion callback", "facts"),
        Obligation("publish-token", "the state the reader validates is published before the token exists",
                   "facts accesses"),
        Obligation("unready-sink", "the read at the fault line is unguarded", "facts accesses"),
    ),
    abort=Obligation("abort-token-path", "the fault is not swallowed", "facts"),
    controls=(
        Control("causal", "the main model: ReceivePeerAuthMessage runs after StartAuth has set the slice's "
                "authentication state to READY and before the token is assigned", "violated",
                "the violation itself, confirmed against the code"),
        Control("synchronised", "the token is assigned in the same step that sets the authentication state to READY "
                "(Listener = serialized)", "clean", "removes the window"),
        Control("sync-transport", "the write completes inline, so the listener has already run before the message",
                "clean", "removes the window on the transport axis"),
        Control("patched", "the reader waits for a prepared token before using it", "clean",
                "the real fix must close the model's window"),
        Control("temporal-only", "a local caller drives the same path, with no remote actor", "violated",
                "the unready token still happens with a local caller, so the race is temporal on its own",
                property_name="NoUnreadyToken"),
        Control("non-vacuous", "the violation's trace must pass through both actors' actions", "violated",
                "the property must be false on a reachable run that uses the real actions"),
    ),
    claim=("On this pinned {tree} tree ({sha}), this temporal pipeline, extended with explicit remote-peer and "
           "readiness semantics, found a {cwe} token race to an unready session token ({resultant}), confirmed "
           "statically at {sink}."),
    limits=(
        "not a general CWE-367 detector: one tree, one slice, one property",
        "not a claim either way about authentication bypass, or about exposure of a secret or key",
        "not a verification of the protocol's security; token scheduling is not cryptographic proof",
        "no CVE identifier is claimed or checked either way: this pipeline links the defect to no CVE identifier",
        "no severity or CVSS is implied, and no exploit was run",
        "no generalisation claim: the tree's other modules were not examined for this category",
    ),
)

assert SECOND_PROFILE.name != PROFILE_PEER_KEX_RACE.name
assert SECOND_PROFILE.cwe != PROFILE_PEER_KEX_RACE.cwe
assert SECOND_PROFILE.resultant != PROFILE_PEER_KEX_RACE.resultant
assert {o.id for o in SECOND_PROFILE.obligations} != {o.id for o in PROFILE_PEER_KEX_RACE.obligations}
assert SECOND_PROFILE.claim != PROFILE_PEER_KEX_RACE.claim
assert SECOND_PROFILE.limits != PROFILE_PEER_KEX_RACE.limits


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
    assert "no call in doKexNegotiation registers performKexNegotiation as a completion listener" in got["async-transport"].missing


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
    for f in sorted(facts_mod._region(handler, functions, depth=2, bound=[])):
        for c in functions[f].get("calls", []):
            # the same boundary the fact reads: a word-char-prefixed ``close`` (``disclose(``, ``enclose(``) is
            # not a close, and ``closeNow(`` is one — spelled out here, not read from the fact, so the count
            # means the same before and after the repair
            if (c.get("method") == "close" or re.search(r"\bclose(?:Now)?\s*\(", c.get("text") or "")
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
    orders = _orders(sorted(facts_mod._region(handler, functions, depth=2, bound=[])))
    real_region = facts_mod._region
    facts = []
    try:
        for order in orders:
            facts_mod._region = lambda fn, fns, depth=4, bound=None, _o=order: _Pinned(_o)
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


# -- the pinned dispatch shapes: H1 kept, H2/H3 beside it --------------------------------------------
# Pilot #85 admitted 0/6 because the abort hand half recognises only an in-caller textual handoff while the
# real tree propagates via throws plus framework dispatch to an in-tree exceptionCaught that closes (design
# 0.8.0-abort-evidence-shapes, gap 3). H1 below is today's shape, unchanged; H2 (throws-propagation with
# pinned dispatch) and H3 (catch-and-rethrow, the named instance with at least one catch) read the caller's
# source region for no-swallow beside a manifest pin. Each test fails if its own clause is removed, and
# ABORT_MUTATIONS at the foot of this section replays each removal on every run.
#
# H1-preserved is the design's §5 item 3, and it needs no new test: the existing HANDLER fixture passes with
# no pin — test_a_handler_that_closes_the_session_answers_the_abort_fact above — and the pin-mandatory mutant
# (AB3) is measured against that test. A close inside a catch is likewise covered where it belongs: H1 already
# accepts ``close(`` beside the call, so a close-in-catch tree passes with no pin and cannot tell H3's removal
# apart — the close branch of the region reader is pinned at the unit level instead
# (test_a_catch_that_closes_or_rethrows_inside_nesting_is_read_for_itself).

DISPATCH_SESSION = """package fx;
public class KexSession {
    public void messageReceived(Object message) throws Exception {
        handle(message);
    }
    public void handle(Object message) {
    }
    public void shutdown(Object cause) {
        close(true);
    }
    public void exceptionCaught(Object cause) {
        close(true);
    }
    public void close(boolean now) {
    }
}
"""

DISPATCH_H2_HANDLER = """package fx;
public class KexHandler {
    public void messageReceived(Object ioSession, Object message) throws Exception {
        KexSession session = new KexSession();
        session.messageReceived(message);
    }
}
"""

DISPATCH_H3_HANDLER = """package fx;
public class KexHandler {
    public void messageReceived(Object ioSession, Object message) throws Exception {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Error e) {
            throw new RuntimeException(e);
        }
    }
}
"""

DISPATCH_SWALLOW_HANDLER = """package fx;
public class KexHandler {
    public void messageReceived(Object ioSession, Object message) throws Exception {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Exception e) {
            log(e);
        }
    }
    private void log(Object e) {
    }
}
"""

DISPATCH_COMMENT_THROW_HANDLER = """package fx;
public class KexHandler {
    public void messageReceived(Object ioSession, Object message) throws Exception {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Exception e) {
            // throw e;
            return;
        }
    }
}
"""

DISPATCH_PARTIAL_HANDLER = """package fx;
public class KexHandler {
    public void messageReceived(Object ioSession, Object message) throws Exception {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Error e) {
            throw new RuntimeException(e);
        } catch (Exception e) {
            log(e);
        }
    }
    private void log(Object e) {
    }
}
"""

DISPATCH_OTHER = """package fx;
public class Other {
    public void exceptionCaught(Object cause) {
        note(cause);
    }
    public void note(Object cause) {
    }
}
"""

DISPATCH_ALPHA = """package fx;
public class Alpha {
    public void exceptionCaught(Object cause) {
        close(true);
    }
    public void close(boolean now) {
    }
}
"""

DISPATCH_SIBLING = """package fx;
public class KexOther {
    public void ping(Object message) throws Exception {
        KexSession session = new KexSession();
        try {
            session.messageReceived(message);
        } catch (Exception e) {
            log(e);
        }
    }
    private void log(Object e) {
    }
}
"""

DISPATCH_MID = """package fx;
public class KexMid {
    public void relay(Object message) throws Exception {
        KexSession session = new KexSession();
        session.messageReceived(message);
    }
}
"""

DISPATCH_TOP = """package fx;
public class KexTop {
    public void run(Object message) throws Exception {
        KexMid mid = new KexMid();
        try {
            mid.relay(message);
        } catch (Exception e) {
            log(e);
        }
    }
    private void log(Object e) {
    }
}
"""

DISPATCH_ACTORS = {"entry": "fx.KexSession.messageReceived", "dispatch": "fx.KexSession.exceptionCaught"}


def _dispatch_tree(tmp_path: Path, handler: str, *extra: tuple[str, str]) -> Path:
    """A pinned-dispatch fixture tree: the session plus one handler, and any extra files by name."""
    root = tree(tmp_path, DISPATCH_SESSION)
    (root / "src/main/java/fx/KexHandler.java").write_text(handler)
    for name, source in extra:
        (root / "src/main/java/fx" / name).write_text(source)
    return root


def _abort(root: Path, actors: dict = DISPATCH_ACTORS):
    """The abort fact on a fixture tree, through the shipped ``read`` (root threaded as the product threads it)."""
    return {o.id: o for o in facts_mod.read(root, actors, sink_line=1)}["abort-path"]


@requires_java
def test_a_throws_caller_with_a_pin_hands_the_throwable_on_by_pinned_dispatch(tmp_path):
    """§5 item 1 (H2 positive): throws-propagation, no catch, pinned exceptionCaught reaching close — pass."""
    got = _abort(_dispatch_tree(tmp_path, DISPATCH_H2_HANDLER))
    assert got.passed is True, (got.evidence, got.missing)
    assert "(H2)" in got.evidence, got.evidence
    assert "KexHandler.java:5 (no catch in region)" in got.evidence, got.evidence
    assert "pinned KexSession.exceptionCaught reaches close in KexSession.exceptionCaught at line 12" \
        in got.evidence, got.evidence


@requires_java
def test_a_catch_and_rethrow_caller_with_a_pin_is_the_named_h3(tmp_path):
    """§5 item 2 (H3 positive): the real IoHandler shape, renamed — catch Error, wrap, rethrow, pin — pass.

    The ``(H3)`` tag is the point: ``throw new RuntimeException`` is not a call row (the extractor emits no
    row for a throw, confirmed on the pilot's own caller), so H1 cannot pass this tree and only H2's region
    rule with a catch present — the named H3 — can."""
    got = _abort(_dispatch_tree(tmp_path, DISPATCH_H3_HANDLER))
    assert got.passed is True, (got.evidence, got.missing)
    assert "(H3)" in got.evidence, got.evidence
    assert "1 catch (rethrow at line 8)" in got.evidence, got.evidence
    assert "pinned KexSession.exceptionCaught reaches close in KexSession.exceptionCaught at line 12" \
        in got.evidence, got.evidence


@requires_java
def test_a_caller_that_catches_and_returns_fails_even_with_a_valid_pin(tmp_path):
    """§5 item 4 (swallow negative): catch-log-return with a valid pin fails — and so does a rethrow that is
    only a comment, which pins the comment blanking beside the rule itself."""
    for name, handler in (("swallow", DISPATCH_SWALLOW_HANDLER),
                          ("comment-throw", DISPATCH_COMMENT_THROW_HANDLER)):
        got = _abort(_dispatch_tree(tmp_path / name, handler))
        assert got.passed is False, (name, got.evidence)
        assert "pinned dispatch refused" in got.missing, (name, got.missing)
        assert "KexHandler.messageReceived swallows the throwable (the catch at line 7 neither rethrows nor " \
            "closes)" in got.missing, (name, got.missing)


@requires_java
def test_an_h2_tree_without_a_pin_fails_the_hand(tmp_path):
    """§5 item 5 (missing-pin negative): the H2-shaped tree with no ``dispatch`` pin fails — and the refusal is
    byte-identical to today's, because H2 without a pin is unavailable rather than refused."""
    hand_missing = ("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or "
                    "close beside the call)")
    cases = {"absent": {"entry": DISPATCH_ACTORS["entry"]},
             "none": {**DISPATCH_ACTORS, "dispatch": None},
             "blank": {**DISPATCH_ACTORS, "dispatch": "   "},
             "non-string": {**DISPATCH_ACTORS, "dispatch": 123}}
    for name, actors in cases.items():
        got = _abort(_dispatch_tree(tmp_path / name.replace("-", ""), DISPATCH_H2_HANDLER), actors)
        assert got.passed is False, (name, got.evidence)
        assert got.missing == hand_missing, (name, got.missing)


@requires_java
def test_a_pin_that_reaches_no_close_is_misnamed_or_names_nothing_fails(tmp_path):
    """§5 item 6 (wrong-target negative), with the misnamed pin the design review asked to fold in: all three
    validation clauses refuse, each naming its clause. The handler half passes throughout (the session's own
    exceptionCaught closes), so the hand — the pin — is what fails."""
    root = _dispatch_tree(tmp_path, DISPATCH_H2_HANDLER, ("Other.java", DISPATCH_OTHER))
    cases = {"wrong-target": ("fx.Other.exceptionCaught", "the pinned dispatch fx.Other.exceptionCaught "
                                                            "reaches no close"),
             "misnamed": ("fx.KexSession.shutdown", "the pinned dispatch fx.KexSession.shutdown is not named "
                                                    "exceptionCaught"),
             "names-nothing": ("fx.Missing.exceptionCaught", "the pinned dispatch fx.Missing.exceptionCaught "
                                                             "names no function of this tree")}
    for name, (pin, clause) in cases.items():
        got = _abort(root, {**DISPATCH_ACTORS, "dispatch": pin})
        assert got.passed is False, (name, got.evidence)
        assert f"pinned dispatch refused: {clause}" in got.missing, (name, got.missing)


@requires_java
def test_a_second_catch_that_logs_fails_the_every_rethrow_rule(tmp_path):
    """§5 item 7 (partial-rethrow negative): one catch rethrows and a second logs and continues — every, not
    any, so the second catch fails the tree."""
    got = _abort(_dispatch_tree(tmp_path, DISPATCH_PARTIAL_HANDLER))
    assert got.passed is False, got.evidence
    assert "KexHandler.messageReceived swallows the throwable (the catch at line 9 neither rethrows nor " \
        "closes)" in got.missing, got.missing


@requires_java
def test_the_pinned_witness_is_stable_whatever_order_the_candidates_arrive_in(tmp_path):
    """§5 item 8 (witness stability): two exceptionCaught candidates reaching close, the pin naming the second
    by sort order — the cited site is the pinned one's, identically under every candidate order."""
    root = _dispatch_tree(tmp_path, DISPATCH_H2_HANDLER, ("Alpha.java", DISPATCH_ALPHA))
    from deixon_engine.index.java import java_inputs
    inputs = java_inputs(root)
    functions = inputs.facts.functions
    members = sorted(facts_mod._region(DISPATCH_ACTORS["dispatch"], functions, depth=2, bound=[]))
    assert len(members) >= 2, members                      # the pinned target's region really offers a choice
    orders = _orders(members)
    real_region = facts_mod._region
    witnesses = []
    try:
        for order in orders:
            facts_mod._region = lambda fn, fns, depth=4, bound=None, _o=order: _Pinned(_o)
            got = facts_mod.abort_path(inputs, DISPATCH_ACTORS, root=root)
            assert got.passed is True, (got.evidence, got.missing)
            witnesses.append(got.evidence)
    finally:
        facts_mod._region = real_region
    assert len(set(witnesses)) == 1, witnesses              # one pin, one site, whatever the order
    assert "pinned KexSession.exceptionCaught reaches close in KexSession.exceptionCaught at line 12" \
        in witnesses[0], witnesses[0]


@requires_java
def test_every_direct_caller_is_read_a_swallowing_sibling_refuses(tmp_path):
    """Every in-tree caller of the entry is read: a second caller that swallows refuses the tree even where the
    first is clean — the framework may take either path, and the facts cannot show which."""
    root = _dispatch_tree(tmp_path, DISPATCH_H2_HANDLER, ("KexOther.java", DISPATCH_SIBLING))
    got = _abort(root)
    assert got.passed is False, got.evidence
    assert "pinned dispatch refused: KexOther.ping swallows the throwable (the catch at line 7 neither " \
        "rethrows nor closes)" in got.missing, got.missing


@requires_java
def test_a_swallow_above_the_caller_is_outside_the_rule(tmp_path):
    """The disclosed residual, pinned where it cannot drift silently: a swallow one frame above the entry's
    caller passes with a valid pin, because the rule stops at the caller — and the stop is measured.

    On the pinned sshd tree the frame above the caller is the in-tree NIO2 transport, whose ``catch (Throwable
    exc) { completionHandler.failed(exc, attachment); }`` hands the fault to the completion handler that
    dispatches ``exceptionCaught``: the pinned dispatch itself, happening in-tree. Reading higher frames with
    the narrow throw-or-close text refuses that redispatch, and with it the evidenced tree. Higher frames are
    the framework's own code by the pin's assertion — the pin's trust, stated in the design — so an in-tree
    application swallow above the caller is the shape this rule does not see. If a later design covers higher
    frames, this test goes red and forces the revisit."""
    root = tree(tmp_path, DISPATCH_SESSION)
    (root / "src/main/java/fx/KexMid.java").write_text(DISPATCH_MID)
    (root / "src/main/java/fx/KexTop.java").write_text(DISPATCH_TOP)
    got = _abort(root)
    assert got.passed is True, (got.evidence, got.missing)
    assert "KexMid.relay hands the throwable" in got.evidence, got.evidence
    assert "KexTop" not in got.evidence, got.evidence


def _region_functions(rel: str, start: int) -> dict:
    return {"fx.KexHandler.messageReceived": {"file": rel, "line": start, "calls": []}}


def test_an_unreadable_caller_region_refuses(tmp_path):
    """Refusal on ambiguity, without the extractor: no source, no function end, a call outside the function's
    own lines, two catches sharing one line, and a catch with no block all refuse — never pass."""
    rel = "src/main/java/fx/KexHandler.java"
    fn = "fx.KexHandler.messageReceived"
    verdict, text, _n = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 5)
    assert (verdict, text) == ("ambiguous", f"the source of {rel} cannot be read"), (verdict, text)
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        f();\n")
    verdict, text, _n = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 4)
    assert verdict == "ambiguous" and "cannot be bounded past line 3" in text, (verdict, text)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        f();\n    }\n}\n")
    verdict, text, _n = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 1)
    assert verdict == "ambiguous" and "outside KexHandler.messageReceived's lines 3-5" in text, (verdict, text)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        try { f(); } catch (A a) { g(); } catch (B b) { h(); }\n    }\n}\n")
    verdict, text, _n = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 4)
    assert verdict == "ambiguous" and "has no block the reader can bound" in text, (verdict, text)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        f();\n        try {\n            g();\n        } catch (E e) \n    }\n}\n")
    verdict, text, _n = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 4)
    assert verdict == "ambiguous" and "has no block the reader can bound" in text, (verdict, text)


def test_a_catch_that_closes_or_rethrows_inside_nesting_is_read_for_itself(tmp_path):
    """The region reader's own edges: a catch that closes the session is clean, a rethrow inside a nested catch
    does not clear an outer block that only logs, and two rethrowing catches are both counted."""
    rel = "src/main/java/fx/KexHandler.java"
    fn = "fx.KexHandler.messageReceived"
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        try {\n            f();\n        } catch (E e) {\n"
                                "            session.close();\n        }\n    }\n}\n")
    verdict, text, found = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 5)
    assert (verdict, text, found) == ("clean", "1 catch (close at line 7)", 1), (verdict, text, found)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        f();\n        try {\n            g();\n        } catch (E e) {\n"
                                "            try {\n                h();\n            } catch (F f) {\n"
                                "                throw f;\n            }\n            log(e);\n        }\n    }\n}\n")
    verdict, text, found = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 4)
    assert verdict == "swallow" and "the catch at line 7 neither rethrows nor closes" in text, (verdict, text)
    assert found == 2, (verdict, text, found)
    (tmp_path / rel).write_text("package fx;\npublic class KexHandler {\n    public void messageReceived() {\n"
                                "        f();\n        try {\n            g();\n        } catch (E e) {\n"
                                "            try {\n                h();\n            } catch (F f) {\n"
                                "                throw f;\n            }\n            throw e;\n        }\n    }\n}\n")
    verdict, text, found = facts_mod._no_swallow(tmp_path, _region_functions(rel, 3), fn, 4)
    assert (verdict, found) == ("clean", 2), (verdict, text, found)
    assert "rethrow at line 11" in text and "rethrow at line 13" in text, text


def test_a_malformed_dispatch_is_refused_at_validation_and_absence_is_allowed(tmp_path):
    """The manifest half of the pin: absent it is unavailable (the control), well-formed it passes, and every
    malformed shape — including a present null — is refused with the field it came from."""
    m = _manifest(tmp_path)
    m.validate_pins()                                              # control: no dispatch pin at all
    good = dict(m.data["actors"])
    good["dispatch"] = "fx.KexSession.exceptionCaught"
    m.data["actors"] = good
    m.validate_pins()                                              # control: a well-formed pin passes
    for shape in (None, "", "   ", 123, True, ["fx.KexSession.exceptionCaught"],
                  {"q": "fx.KexSession.exceptionCaught"}):
        bad = dict(good)
        bad["dispatch"] = shape
        m.data["actors"] = bad
        with pytest.raises(ManifestError, match="actors.dispatch"):
            m.validate_pins()


def test_the_abort_evidence_sentence_names_the_pinned_shapes():
    """The profile half: the abort fact's question is verbatim, and its evidence source gains H2/H3."""
    abort = PROFILE_PEER_KEX_RACE.abort
    assert abort.question == ("the fault is not swallowed: the throwable leaves the message handler, an exception "
                              "handler takes it, and that handler closes the session")
    assert "H2/H3" in abort.source and "every catch in the entry's caller region rethrows or closes" in abort.source


# -- the removal replay for the pinned dispatch shapes ------------------------------------------------
# One row per clause the section above pins: the patch removes the clause, the probe is the named test's own
# assertion, and the row bites when the probe passes healthy and raises under the mutant.

def _mabort(module, root: Path, actors: dict = DISPATCH_ACTORS):
    """The abort fact through ``module`` — the shipped facts, or one mutant of them."""
    return {o.id: o for o in module.read(root, actors, sink_line=1)}["abort-path"]


def _probe_h2_hands_on_by_pinned_dispatch(module, context) -> None:
    """The named test's own assertion: the H2 tree passes and cites the pin and the close site."""
    got = _mabort(module, _dispatch_tree(context.root, DISPATCH_H2_HANDLER))
    assert got.passed is True, (got.evidence, got.missing)
    assert "(H2)" in got.evidence, got.evidence
    assert "pinned KexSession.exceptionCaught reaches close in KexSession.exceptionCaught at line 12" \
        in got.evidence, got.evidence


def _probe_h3_catch_and_rethrow_passes(module, context) -> None:
    """The named test's own assertion: the H3 tree passes as H3, with the rethrow line cited."""
    got = _mabort(module, _dispatch_tree(context.root, DISPATCH_H3_HANDLER))
    assert got.passed is True, (got.evidence, got.missing)
    assert "(H3)" in got.evidence, got.evidence
    assert "1 catch (rethrow at line 8)" in got.evidence, got.evidence


def _probe_h1_passes_with_no_pin(module, context) -> None:
    """The named test's own assertion: the HANDLER tree passes with the pinless actors."""
    root = tree(context.root)
    (root / "src/main/java/fx/KexHandler.java").write_text(HANDLER)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["abort-path"]
    assert "dispatch" not in ACTORS
    assert got.passed is True, (got.evidence, got.missing)


def _probe_swallow_fails_with_a_pin(module, context) -> None:
    """The named test's own assertion: catch-log-return with a valid pin fails, naming the catch."""
    got = _mabort(module, _dispatch_tree(context.root, DISPATCH_SWALLOW_HANDLER))
    assert got.passed is False, got.evidence
    assert "the catch at line 7 neither rethrows nor closes" in got.missing, got.missing


def _probe_h2_without_a_pin_fails(module, context) -> None:
    """The named test's own assertion: the H2 tree fails unpinned, byte-identical to today."""
    hand_missing = ("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or "
                    "close beside the call)")
    cases = {"absent": {"entry": DISPATCH_ACTORS["entry"]},
             "none": {**DISPATCH_ACTORS, "dispatch": None},
             "blank": {**DISPATCH_ACTORS, "dispatch": "   "},
             "nonstring": {**DISPATCH_ACTORS, "dispatch": 123}}
    for name, actors in cases.items():
        got = _mabort(module, _dispatch_tree(context.root / name, DISPATCH_H2_HANDLER), actors)
        assert got.passed is False, (name, got.evidence)
        assert got.missing == hand_missing, (name, got.missing)


def _probe_bad_pins_fail(module, context) -> None:
    """The named test's own assertion: a pin reaching no close, misnamed, or naming nothing fails per clause."""
    root = _dispatch_tree(context.root, DISPATCH_H2_HANDLER, ("Other.java", DISPATCH_OTHER))
    for pin, clause in (("fx.Other.exceptionCaught", "reaches no close"),
                        ("fx.KexSession.shutdown", "is not named exceptionCaught"),
                        ("fx.Missing.exceptionCaught", "names no function of this tree")):
        got = _mabort(module, root, {**DISPATCH_ACTORS, "dispatch": pin})
        assert got.passed is False, (pin, got.evidence)
        assert clause in got.missing, (pin, got.missing)


def _probe_partial_rethrow_fails(module, context) -> None:
    """The named test's own assertion: the second catch, logging, fails the every-rethrow rule."""
    got = _mabort(module, _dispatch_tree(context.root, DISPATCH_PARTIAL_HANDLER))
    assert got.passed is False, got.evidence
    assert "the catch at line 9 neither rethrows nor closes" in got.missing, got.missing


def _probe_pinned_witness_stable(module, context) -> None:
    """The named test's own assertion: the cited site is the pinned target's own close.

    A single read, not the test's order loop: the loop pins candidate orders to fixed sequences, which would
    hand the mutant the pinned region back for whatever target it looks up and hide the uncited pin."""
    root = _dispatch_tree(context.root, DISPATCH_H2_HANDLER, ("Alpha.java", DISPATCH_ALPHA))
    from deixon_engine.index.java import java_inputs
    got = module.abort_path(java_inputs(root), DISPATCH_ACTORS, root=root)
    assert got.passed is True, (got.evidence, got.missing)
    assert "pinned KexSession.exceptionCaught reaches close in KexSession.exceptionCaught at line 12" \
        in got.evidence, got.evidence


def _probe_sibling_swallow_refuses(module, context) -> None:
    """The named test's own assertion: the swallowing second caller refuses the tree."""
    root = _dispatch_tree(context.root, DISPATCH_H2_HANDLER, ("KexOther.java", DISPATCH_SIBLING))
    got = _mabort(module, root)
    assert got.passed is False, got.evidence
    assert "KexOther.ping swallows the throwable" in got.missing, got.missing


def _probe_comment_throw_is_a_swallow(module, context) -> None:
    """The named test's own assertion: a rethrow that is only a comment still swallows."""
    got = _mabort(module, _dispatch_tree(context.root, DISPATCH_COMMENT_THROW_HANDLER))
    assert got.passed is False, got.evidence
    assert "the catch at line 7 neither rethrows nor closes" in got.missing, got.missing


def _probe_the_contract_refuses_a_malformed_dispatch(module, context) -> None:
    """The named test's own assertion, against ``security.manifest``: absence and a well-formed pin pass, and
    every malformed shape is refused with the field it came from. Both ``ManifestError`` classes are accepted,
    the shipped one and the loaded module's own."""
    built = context.fixtures["manifest"](context.root)
    data = built.data
    module.Manifest(built.root, "kex", data).validate_pins()             # control: no dispatch pin at all
    good = dict(data["actors"])
    good["dispatch"] = "fx.KexSession.exceptionCaught"
    module.Manifest(built.root, "kex", {**data, "actors": good}).validate_pins()
    for shape in (None, "", "   ", 123, True, ["fx.KexSession.exceptionCaught"],
                  {"q": "fx.KexSession.exceptionCaught"}):
        bad = dict(good)
        bad["dispatch"] = shape
        try:
            module.Manifest(built.root, "kex", {**data, "actors": bad}).validate_pins()
        except (ManifestError, module.ManifestError) as refused:
            assert "actors.dispatch" in str(refused), str(refused)
        else:
            raise AssertionError(f"validate_pins accepted dispatch={shape!r}")


THE_PINNED_DISPATCH_SHAPE_REMOVED = Mutation(
    name="the pinned dispatch shape removed (H2/H3 never attempted)",
    target="facts",
    old='    pinned, pin_refusal = (None, "")\n'
        "    if not hand:\n"
        '        pinned, pin_refusal = _pinned_hand(entry, functions, actors.get("dispatch"), root)\n',
    new='    pinned, pin_refusal = (None, "")\n'
        "    if False:\n"
        '        pinned, pin_refusal = _pinned_hand(entry, functions, actors.get("dispatch"), root)\n',
    test="test_a_throws_caller_with_a_pin_hands_the_throwable_on_by_pinned_dispatch",
    probe=_probe_h2_hands_on_by_pinned_dispatch,
)

THE_CATCH_COUNTED_AS_A_SWALLOW = Mutation(
    name="any catch counted as a swallow (H3 never passes)",
    target="facts",
    old="    hits = [_catch_end(code, s, e, blocks) for (s, e) in blocks]\n"
        "    if not all(h is not None for h in hits):\n"
        "        bad = next(s for (s, _e), h in zip(blocks, hits) if h is None)\n"
        '        return ("swallow", f"the catch at line {bad} neither rethrows nor closes", len(blocks))\n',
    new="    hits = [_catch_end(code, s, e, blocks) for (s, e) in blocks]\n"
        '    return ("swallow", "the catch at line 0 neither rethrows nor closes", len(blocks))\n',
    test="test_a_catch_and_rethrow_caller_with_a_pin_is_the_named_h3",
    probe=_probe_h3_catch_and_rethrow_passes,
)

THE_PIN_MADE_MANDATORY = Mutation(
    name="the pin made mandatory (H1 passes only with a dispatch)",
    target="facts",
    old="    if hand and handler:\n",
    new='    if hand and handler and actors.get("dispatch"):\n',
    test="test_a_handler_that_closes_the_session_answers_the_abort_fact",
    probe=_probe_h1_passes_with_no_pin,
)

THE_REGION_RULE_DROPPED = Mutation(
    name="the region rule dropped (a swallow, or an unreadable region, read as clean)",
    target="facts",
    old='        if verdict == "swallow":\n'
        '            return (None, f"{_two(fn)} swallows the throwable ({text})" + note)\n'
        '        if verdict != "clean":\n'
        '            return (None, f"{_two(fn)} cannot be read ({text})" + note)\n',
    new='        if False:\n'
        '            return (None, f"{_two(fn)} swallows the throwable ({text})" + note)\n'
        '        if False:\n'
        '            return (None, f"{_two(fn)} cannot be read ({text})" + note)\n',
    test="test_a_caller_that_catches_and_returns_fails_even_with_a_valid_pin",
    probe=_probe_swallow_fails_with_a_pin,
)

THE_UNPINNED_DISPATCH_ALLOWED = Mutation(
    name="the dispatch allowed unpinned (the first same-named function silently taken)",
    target="facts",
    old="    if root is None or not isinstance(pin, str) or not pin.strip():\n"
        '        return (None, "")\n',
    new="    if root is None:\n"
        '        return (None, "")\n'
        "    if not isinstance(pin, str) or not pin.strip():\n"
        '        pin = sorted(n for n in functions if n.endswith(".exceptionCaught"))[0]\n',
    test="test_an_h2_tree_without_a_pin_fails_the_hand",
    probe=_probe_h2_without_a_pin_fails,
)

THE_PIN_VALIDATION_DROPPED = Mutation(
    name="pin validation dropped (a pin reaching no close, misnamed, or naming nothing still carries)",
    target="facts",
    old="    if pin not in functions:\n"
        '        return (None, f"the pinned dispatch {pin} names no function of this tree")\n'
        '    if not pin.endswith(".exceptionCaught"):\n'
        '        return (None, f"the pinned dispatch {pin} is not named exceptionCaught")\n'
        "    pin_cut: list = []\n"
        "    close = _close_call(pin, functions, bound=pin_cut)\n"
        "    if close is None:\n",
    new="    if pin not in functions:\n"
        '        pin = sorted(n for n in functions if n.endswith(".exceptionCaught"))[0]\n'
        "    pin_cut: list = []\n"
        "    close = _close_call(pin, functions, bound=pin_cut)\n"
        "    if close is None:\n"
        '        cands = sorted(n for n in functions if n.endswith(".exceptionCaught"))\n'
        "        pin = cands[0]\n"
        "        close = _close_call(pin, functions, bound=pin_cut)\n"
        "    if close is None:\n"
        '        return (None, f"the pinned dispatch {pin} reaches no close")\n',
    test="test_a_pin_that_reaches_no_close_is_misnamed_or_names_nothing_fails",
    probe=_probe_bad_pins_fail,
)

THE_ANY_RETHROW_ACCEPTED = Mutation(
    name="any-rethrow accepted instead of every-rethrow (one rethrow clears a logging second catch)",
    target="facts",
    old="    if not all(h is not None for h in hits):\n"
        "        bad = next(s for (s, _e), h in zip(blocks, hits) if h is None)\n"
        '        return ("swallow", f"the catch at line {bad} neither rethrows nor closes", len(blocks))\n',
    new="    if not any(h is not None for h in hits):\n"
        "        bad = next(s for (s, _e), h in zip(blocks, hits) if h is None)\n"
        '        return ("swallow", f"the catch at line {bad} neither rethrows nor closes", len(blocks))\n'
        "    hits = [h for h in hits if h is not None]\n",
    test="test_a_second_catch_that_logs_fails_the_every_rethrow_rule",
    probe=_probe_partial_rethrow_fails,
)

THE_PIN_TARGET_UNCITED = Mutation(
    name="the pinned target uncited (the first same-named function cited instead of the pin)",
    target="facts",
    old="    close = _close_call(pin, functions, bound=pin_cut)\n",
    new=('    close = _close_call(sorted(n for n in functions if n.endswith(".exceptionCaught"))[0], functions, '
         'bound=pin_cut)\n'),
    test="test_the_pinned_witness_is_stable_whatever_order_the_candidates_arrive_in",
    probe=_probe_pinned_witness_stable,
)

THE_SIBLING_CALLER_UNREAD = Mutation(
    name="only the first caller read (a swallowing second caller never seen)",
    target="facts",
    old="    for fn in callers:\n",
    new="    for fn in callers[:1]:\n",
    test="test_every_direct_caller_is_read_a_swallowing_sibling_refuses",
    probe=_probe_sibling_swallow_refuses,
)

THE_COMMENT_READ_AS_A_RETHROW = Mutation(
    name="the caller's raw lines read as code again (a commented rethrow clears its catch)",
    target="facts",
    old="    code = _code_only(lines, 1, len(lines))\n",
    new="    code = lines\n",
    test="test_a_caller_that_catches_and_returns_fails_even_with_a_valid_pin",
    probe=_probe_comment_throw_is_a_swallow,
)

THE_MALFORMED_DISPATCH_ACCEPTED = Mutation(
    name="the malformed dispatch accepted (presence checked, shape not)",
    target="manifest",
    old='        if isinstance(actors, dict) and "dispatch" in actors:\n'
        '            problem = _actor_problem("actors.dispatch", actors.get("dispatch"))\n'
        "            if problem:\n"
        "                problems.append(problem)\n",
    new="        if False:\n"
        '            problem = _actor_problem("actors.dispatch", actors.get("dispatch"))\n'
        "            if problem:\n"
        "                problems.append(problem)\n",
    test="test_a_malformed_dispatch_is_refused_at_validation_and_absence_is_allowed",
    probe=_probe_the_contract_refuses_a_malformed_dispatch,
)

# -- S0-b: no-swallow from facts, with the text rule as fallback (0.8.0) -----------------------------
# The `tries` handlers carry their caught types (qualified at emission) and `throw_lines` carry kinds
# (`new`/`param`/`other`); the three java_patterns readers migrate to the new shapes, ignoring the new
# fields. Beside H1/H2/H3, a facts-side check decides no-swallow from the rows where they are COMPLETE
# for the entry's caller region — and abstains everywhere else, leaving H2/H3's text rule to decide
# exactly as today. Migration-with-fallback, text wins ties: the verdict still follows text, and only a
# rows-decide/text-disagree pair with complete rows is recorded (a rows-FIX candidate for the §11.5 ruling).
#
# Pair contract: each pair below asserts the ROWS side (the check's decision, through `_s0b_rows`) and reads
# the text side off H2/H3 at the base without asserting it (the text rule's per-shape behaviour is specified
# elsewhere); the build record carries both sides. H1 preempts the pinned path wherever a `new XException`
# or `close(` sits beside a call, so the (+) and (−close) pairs pin the rows side directly and read an
# H1 verdict — the close branch was already pinned below H1's level before S0-b.

#: The project exception the S0-b pairs throw and catch (an extra compilation unit, so it resolves).
S0B_EXCEPTION = ("SshException.java",
                 "package fx;\n"
                 "public class SshException extends Exception {\n"
                 "}\n")


def _s0b_handler(after):
    """A DISPATCH-shaped caller: the entry call first, then the pair's try/catch after it."""
    return ("package fx;\n"
            "public class KexHandler {\n"
            "    public void messageReceived(Object ioSession, Object message) throws Exception {\n"
            "        KexSession session = new KexSession();\n"
            "        session.messageReceived(message);\n"
            + after +
            "    }\n"
            "    private void log(Object e) {\n"
            "    }\n"
            "}\n")


#: S0-b (+): the try throws new SshException; the handler logs and returns (no rethrow, no close).
S0B_POSITIVE = _s0b_handler("        try {\n"
                            "            throw new SshException();\n"
                            "        } catch (SshException e) {\n"
                            "            log(e);\n"
                            "            return;\n"
                            "        }\n")
assert "throw new SshException();" in S0B_POSITIVE

#: S0-b (−): the handler rethrows the caught parameter.
S0B_PARAM = _s0b_handler("        try {\n"
                         "            throw new SshException();\n"
                         "        } catch (SshException e) {\n"
                         "            throw e;\n"
                         "        }\n")
assert "throw e;" in S0B_PARAM

#: S0-b (−): the handler closes (a facts-close: the close call's method, in the handler's span).
S0B_CLOSE = _s0b_handler("        Object conn = new Object();\n"
                         "        try {\n"
                         "            throw new SshException();\n"
                         "        } catch (SshException e) {\n"
                         "            conn.close();\n"
                         "        }\n")
assert "conn.close();" in S0B_CLOSE

#: S0-b (−): the handler catches SshException but the try holds no throw (and no call).
S0B_DEAD_CATCH = _s0b_handler("        try {\n"
                              "            int x = 1 + 2;\n"
                              "        } catch (SshException e) {\n"
                              "            log(e);\n"
                              "        }\n")
assert "int x = 1 + 2;" in S0B_DEAD_CATCH

#: S0-b control: an `other` throw (a local, not the caught parameter) — the rows abstain.
S0B_OTHER_THROW = _s0b_handler("        try {\n"
                               "            Object e2 = null;\n"
                               "            throw e2;\n"
                               "        } catch (Exception e) {\n"
                               "            log(e);\n"
                               "        }\n")
assert "throw e2;" in S0B_OTHER_THROW

#: S0-b control: an unresolvable handler type — the rows abstain.
S0B_UNRESOLVED_HANDLER = _s0b_handler("        try {\n"
                                      "            throw new SshException();\n"
                                      "        } catch (Unresolvable e) {\n"
                                      "            log(e);\n"
                                      "        }\n")
assert "catch (Unresolvable e)" in S0B_UNRESOLVED_HANDLER


def _s0b_tree(root, handler):
    """The pair's tree: the dispatch session, the handler, and the project exception."""
    return _dispatch_tree(root, handler, S0B_EXCEPTION)


def _s0b_rows(root, caller="fx.KexHandler.messageReceived"):
    """The rows-side no-swallow decision for the pair's caller region."""
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    cline = facts_mod._call_line(functions, caller, DISPATCH_ACTORS["entry"])
    return facts_mod._rows_no_swallow(functions, caller, cline)


@requires_java
def test_s0b_a_logged_rethrowless_catch_is_a_rows_swallow_by_name(tmp_path):
    """S0-b (+): the typed catch with neither rethrow nor facts-close refuses, naming all three."""
    root = _s0b_tree(tmp_path, S0B_POSITIVE)
    verdict, detail = _s0b_rows(root)
    assert verdict == "swallow", (verdict, detail)
    assert f"line {_s0a_line(S0B_POSITIVE, 'catch (SshException e)')}" in detail, detail
    assert "fx.SshException" in detail, detail
    assert f"line {_s0a_line(S0B_POSITIVE, 'throw new SshException();')}" in detail, detail
    # the verdict follows text: H1 passes on the `new SshException` beside the call (read, not pinned here)
    got = _abort(root)
    assert got.passed is True, (got.evidence, got.missing)
    assert "hands the throwable" in got.evidence, got.evidence


@requires_java
def test_s0b_a_param_rethrow_is_rows_clean(tmp_path):
    """S0-b (−): the handler rethrows — rows-clean, agreeing with the H3 text pass, silently."""
    root = _s0b_tree(tmp_path, S0B_PARAM)
    verdict, detail = _s0b_rows(root)
    assert verdict == "clean", (verdict, detail)
    got = _abort(root)
    assert got.passed is True, (got.evidence, got.missing)
    assert "; rows:" not in got.evidence, got.evidence


@requires_java
def test_s0b_a_facts_close_is_rows_clean(tmp_path):
    """S0-b (−): the handler closes — rows-clean from the close call's method (no text read)."""
    root = _s0b_tree(tmp_path, S0B_CLOSE)
    verdict, detail = _s0b_rows(root)
    assert verdict == "clean", (verdict, detail)
    # the verdict follows text: H1 passes on the `close(` beside the call (read, not pinned here)
    got = _abort(root)
    assert got.passed is True, (got.evidence, got.missing)


@requires_java
def test_s0b_a_throw_free_try_is_a_rows_fix_candidate(tmp_path):
    """S0-b (−): a throw-free try — rows-clean where text refuses; the pair is recorded, text wins."""
    root = _s0b_tree(tmp_path, S0B_DEAD_CATCH)
    verdict, detail = _s0b_rows(root)
    assert verdict == "clean", (verdict, detail)
    got = _abort(root)
    assert got.passed is False, got.evidence
    assert "swallows the throwable" in got.evidence, got.evidence
    record = (f"; rows: the try at line {_s0a_line(S0B_DEAD_CATCH, 'try {')} holds no throw "
              f"the catch at line {_s0a_line(S0B_DEAD_CATCH, 'catch (SshException e)')} "
              "(fx.SshException) swallows (rows-FIX candidate: the verdict follows the text rule)")
    assert record in got.evidence, got.evidence


@requires_java
def test_s0b_other_throws_and_unresolved_handlers_abstain(tmp_path):
    """S0-b control: an `other` throw and an unresolvable handler abstain — no record, text decides."""
    # the `other` tree refuses on the pinned text path (abstaining silently); the unresolved tree's
    # `new SshException` passes it on H1 before the pinned path runs — either way text decides, unrecorded
    cases = (("other", S0B_OTHER_THROW, "is not kinded", False),
               ("unresolved", S0B_UNRESOLVED_HANDLER, "has no resolved caught type", True))
    for name, source, reason, passed in cases:
        root = _s0b_tree(tmp_path / name, source)
        verdict, detail = _s0b_rows(root)
        assert verdict == "abstain", (name, verdict, detail)
        assert reason in detail, (name, detail)
        got = _abort(root)
        assert got.passed is passed, (name, got.evidence, got.missing)
        assert "; rows:" not in got.evidence, (name, got.evidence)


def test_s0b_migrated_readers_parse_the_reshaped_rows():
    """The three migrated readers parse dict-shaped rows, ignoring the new fields (no jar needed)."""
    from types import SimpleNamespace

    from deixon_engine.facts import java_patterns as jpatterns

    throwing = {"file": "F", "acquires": [{"lock": "L", "line": 1, "end": 10}],
                "throw_lines": [{"line": 5, "kind": "new", "type": "E"}],
                "calls": [], "tries": [],
                "accesses": [{"rw": "write", "state": "S", "line": 2, "held": ["L"], "construction": False},
                             {"rw": "write", "state": "S", "line": 8, "held": ["L"], "construction": False}]}
    got = jpatterns.partial_updates(SimpleNamespace(r=SimpleNamespace(fns={"q": throwing})))
    assert len(got) == 1 and got[0].kind == "partial-update-on-throw" and got[0].line == 5, got
    handled = {"tries": [{"line": 1, "end": 10,
                           "catches": [{"line": 5, "end": 9, "type": "E", "resolved": True}],
                           "finally": None}]}
    assert jpatterns._handled(handled, 3, "S", 12, []) is True
    assert jpatterns._catch_spans(handled) == [(5, 9)]


def _probe_s0b_throw_points_read_lines(module, context) -> None:
    """partial_updates over dict-shaped throw_lines: healthy runs, int-iteration raises TypeError."""
    from types import SimpleNamespace

    g = {"file": "F", "acquires": [{"lock": "L", "line": 1, "end": 10}],
         "throw_lines": [{"line": 5, "kind": "new", "type": "E"}],
         "calls": [], "tries": [],
         "accesses": [{"rw": "write", "state": "S", "line": 2, "held": ["L"], "construction": False},
                      {"rw": "write", "state": "S", "line": 8, "held": ["L"], "construction": False}]}
    got = module.partial_updates(SimpleNamespace(r=SimpleNamespace(fns={"q": g})))
    assert len(got) == 1 and got[0].kind == "partial-update-on-throw" and got[0].line == 5, got


def _probe_s0b_handled_reads_spans(module, context) -> None:
    """_handled over dict-shaped catches: healthy runs, pair-unpacking raises ValueError."""
    g = {"tries": [{"line": 1, "end": 10,
                    "catches": [{"line": 5, "end": 9, "type": "E", "resolved": True}],
                    "finally": None}]}
    assert module._handled(g, 3, "S", 12, []) is True


def _probe_s0b_catch_spans_read_lines(module, context) -> None:
    """_catch_spans over dict-shaped catches: healthy runs, pair-unpacking raises ValueError."""
    g = {"tries": [{"line": 1, "end": 10,
                    "catches": [{"line": 5, "end": 9, "type": "E", "resolved": True}],
                    "finally": None}]}
    assert module._catch_spans(g) == [(5, 9)]


def _probe_s0b_positive_refuses_by_name(module, context) -> None:
    """The (+) pair's rows side: the typed catch with neither rethrow nor close is a named swallow."""
    root = _s0b_tree(context.root, S0B_POSITIVE)
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    cline = module._call_line(functions, "fx.KexHandler.messageReceived", DISPATCH_ACTORS["entry"])
    verdict, detail = module._rows_no_swallow(functions, "fx.KexHandler.messageReceived", cline)
    assert verdict == "swallow", (verdict, detail)
    assert "fx.SshException" in detail, detail


def _probe_s0b_param_rethrow_is_clean(module, context) -> None:
    """The (−param) pair's rows side: the rethrowing handler is clean."""
    root = _s0b_tree(context.root, S0B_PARAM)
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    cline = module._call_line(functions, "fx.KexHandler.messageReceived", DISPATCH_ACTORS["entry"])
    verdict, detail = module._rows_no_swallow(functions, "fx.KexHandler.messageReceived", cline)
    assert verdict == "clean", (verdict, detail)


def _probe_s0b_close_is_clean(module, context) -> None:
    """The (−close) pair's rows side: the closing handler is clean."""
    root = _s0b_tree(context.root, S0B_CLOSE)
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    cline = module._call_line(functions, "fx.KexHandler.messageReceived", DISPATCH_ACTORS["entry"])
    verdict, detail = module._rows_no_swallow(functions, "fx.KexHandler.messageReceived", cline)
    assert verdict == "clean", (verdict, detail)


def _probe_s0b_dead_catch_is_clean(module, context) -> None:
    """The (−dead) pair's rows side: the throw-free try is clean."""
    root = _s0b_tree(context.root, S0B_DEAD_CATCH)
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    cline = module._call_line(functions, "fx.KexHandler.messageReceived", DISPATCH_ACTORS["entry"])
    verdict, detail = module._rows_no_swallow(functions, "fx.KexHandler.messageReceived", cline)
    assert verdict == "clean", (verdict, detail)


S0B_POINTS_MIGRATION = Mutation(
    name="the throw-points reader reverted to int iteration (S0-b migration)",
    target="jpatterns",
    old='        points = [(t["line"], "throws") for t in g.get("throw_lines", [])]\n',
    new='        points = [(t, "throws") for t in g.get("throw_lines", [])]\n',
    test="test_s0b_migrated_readers_parse_the_reshaped_rows",
    probe=_probe_s0b_throw_points_read_lines,
    expect=(AssertionError, TypeError),
)

S0B_HANDLED_MIGRATION = Mutation(
    name="the handler reader reverted to pair iteration (S0-b migration)",
    target="jpatterns",
    old='        spans = [(h["line"], h["end"]) for h in tr["catches"]] + (\n'
        '            [tuple(tr["finally"])] if tr["finally"] else [])\n',
    new='        spans = list(tr["catches"]) + ([tr["finally"]] if tr["finally"] else [])\n',
    test="test_s0b_migrated_readers_parse_the_reshaped_rows",
    probe=_probe_s0b_handled_reads_spans,
    expect=(AssertionError, ValueError),
)

S0B_CATCH_SPANS_MIGRATION = Mutation(
    name="the catch-spans reader reverted to pair iteration (S0-b migration)",
    target="jpatterns",
    old='    return [(h["line"], h["end"]) for tr in g.get("tries", []) for h in tr.get("catches", [])]\n',
    new='    return [(s, e) for tr in g.get("tries", []) for s, e in tr.get("catches", [])]\n',
    test="test_s0b_migrated_readers_parse_the_reshaped_rows",
    probe=_probe_s0b_catch_spans_read_lines,
    expect=(AssertionError, ValueError),
)

_S0B_ABSTAIN_OLD = '    if "tries" not in g or "throw_lines" not in g:\n        return ("abstain", "no row data")\n'

S0B_POSITIVE_ROWS = Mutation(
    name="the rows check dropped (the S0-b positive undecided again)",
    target="facts",
    old=_S0B_ABSTAIN_OLD,
    new='    if True:\n        return ("abstain", "no row data")\n',
    test="test_s0b_a_logged_rethrowless_catch_is_a_rows_swallow_by_name",
    probe=_probe_s0b_positive_refuses_by_name,
)

S0B_PARAM_ROWS = Mutation(
    name="the rows check dropped (the S0-b param pair undecided again)",
    target="facts",
    old=_S0B_ABSTAIN_OLD,
    new='    if True:\n        return ("abstain", "no row data")\n',
    test="test_s0b_a_param_rethrow_is_rows_clean",
    probe=_probe_s0b_param_rethrow_is_clean,
)

S0B_CLOSE_ROWS = Mutation(
    name="the rows check dropped (the S0-b close pair undecided again)",
    target="facts",
    old=_S0B_ABSTAIN_OLD,
    new='    if True:\n        return ("abstain", "no row data")\n',
    test="test_s0b_a_facts_close_is_rows_clean",
    probe=_probe_s0b_close_is_clean,
)

S0B_DEAD_ROWS = Mutation(
    name="the rows check dropped (the S0-b dead-catch pair undecided again)",
    target="facts",
    old=_S0B_ABSTAIN_OLD,
    new='    if True:\n        return ("abstain", "no row data")\n',
    test="test_s0b_a_throw_free_try_is_a_rows_fix_candidate",
    probe=_probe_s0b_dead_catch_is_clean,
)


ABORT_MUTATIONS = [
    THE_PINNED_DISPATCH_SHAPE_REMOVED,
    THE_CATCH_COUNTED_AS_A_SWALLOW,
    THE_PIN_MADE_MANDATORY,
    THE_REGION_RULE_DROPPED,
    THE_UNPINNED_DISPATCH_ALLOWED,
    THE_PIN_VALIDATION_DROPPED,
    THE_ANY_RETHROW_ACCEPTED,
    THE_PIN_TARGET_UNCITED,
    THE_SIBLING_CALLER_UNREAD,
    THE_COMMENT_READ_AS_A_RETHROW,
    THE_MALFORMED_DISPATCH_ACCEPTED,
    S0B_POINTS_MIGRATION,
    S0B_HANDLED_MIGRATION,
    S0B_CATCH_SPANS_MIGRATION,
    S0B_POSITIVE_ROWS,
    S0B_PARAM_ROWS,
    S0B_CLOSE_ROWS,
    S0B_DEAD_ROWS,
]


@pytest.mark.parametrize("row", ABORT_MUTATIONS, ids=[row.name for row in ABORT_MUTATIONS])
def test_every_mutation_of_the_pinned_dispatch_fails_the_named_test(row, tmp_path):
    """Rule 12, for the pinned dispatch shapes: one clause removed, and the named test must go red under it.

    The probe is the named test's own assertion, and it runs twice: it must pass on the shipped module, so a probe
    that fails whatever the code says cannot stand in for a mutation, and it must raise under the mutant. ``measure``
    refuses a row whose patch no longer matches exactly once."""
    assert row.test in _definitions(_this_modules_source()), \
        f"{row.name} names no test in this module: {row.test}"
    verdict = measure(row, tmp_path / "mutation", {"manifest": _manifest})
    assert verdict.bit, verdict.detail


# -- a fact the tree cannot decide is a refusal, not a pass -----------------------------------------
# Two findings, both measured on this fixture tree before the repair and both of one class: an obligation whose
# evidence set was empty because nothing had been recorded, never because nothing was there — the same shape as the
# ``temporal-only`` control G4 used to pass on an override no transition read.
#
# 1. ``async-transport`` said "the publisher makes no blocking call after the registration". The Java extractor
#    records no blocking calls at all (``facts/raw``: ``blocking`` is empty for every Java tree), so the set that
#    sentence read was empty for a reason that has nothing to do with the code being read. A publisher that awaited
#    a future and slept straight after registering the listener answered "passes" on every Java tree there is. The
#    obligation now reads what the facts can decide — the calls the publisher makes once the registration is on
#    record — and refuses with "the extractor records no blocking facts" when it makes any. S0-a (2026-12-29)
#    re-derives the pin: the extractor now records the static ``Thread.sleep`` (typed), so ``WAITING`` and the
#    sleeps tree refuse on the waited rung instead of the silence rung — the verdict stands, decided rather than
#    undecided — and the silence bite moves to a project helper call, which still records nothing.
# 2. ``publish-before-assign`` accepted any state the sink's *region* read, written at or before the registration,
#    with no guard check and no exclusion of the field the fault line reads. A writer method merely sitting above
#    the registration in the file therefore "published" the very field whose assignment the window is: a tree with
#    no state publication at all — the readiness state the guard validates never written — passed. The check now
#    requires the publication the obligation describes (a state the path to the fault site reads before the use),
#    and refuses the field the fault line reads.
#
# Neither test below carries the JDK skip its neighbours above do, and neither does the replay at the foot of the
# file: the suite's prerequisite is Java 17+, and a check that can turn itself off is the defect this section is
# about — a missing JDK is a loud failure here, not a quiet pass.

#: ``SESSION`` with a wait after the registration: the publisher registers the listener and then awaits the same
#: deferred and sleeps. Valid Java (the deferred is a type of this fixture's own), and the registration is no longer
#: the last thing the registering function does.
WAITING = SESSION.replace("    private Object kexFuture = new Object();", """    private Deferred kexFuture = new Deferred();

    static final class Deferred {
        void addListener(Runnable r) {
        }

        void await() throws InterruptedException {
        }
    }""").replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        kexFuture.await();
        Thread.sleep(10);
    }""")
assert WAITING != SESSION and "kexFuture.await();" in WAITING

#: ``SESSION`` with one *static* call after the registration and nothing else: no receiver, so the extractor records
#: no state access on that line either. A call the tree cannot classify is the whole of what this check has to refuse
#: on — the fixture is what makes the refusal the only thing standing between this tree and a pass.
SLEEPS_AFTER_REGISTRATION = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        Thread.sleep(10);
    }""")
assert "Thread.sleep(10);" in SLEEPS_AFTER_REGISTRATION and "kexFuture.await" not in SLEEPS_AFTER_REGISTRATION

#: ``SESSION`` with one *project* call after the registration and nothing else: the call resolves into the
#: project, so S0-a records no blocking row for it (or anywhere else in the tree), and the silence rung still
#: fires here. This is the tree the re-aimed ``ASYNC_TRANSPORT_READS_THE_SILENCE`` probe shares.
HELPER_AFTER_REGISTRATION = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        helper();
    }

    private void helper() {
    }""")
assert "helper();" in HELPER_AFTER_REGISTRATION and "Thread.sleep" not in HELPER_AFTER_REGISTRATION

WRITER = """    protected void performKexNegotiation() {
        kex = new Object();
        kex.toString();
    }

"""
#: ``SESSION`` with no state publication at all: the ``compareAndSet`` that publishes RUN is gone, and the writer
#: is declared *above* the registration, so its assignment to ``kex`` is textually before the listener line. That
#: ordering is what the old check accepted: the field the fault line reads, written by a function the publisher's
#: region reaches, at a line below the registration — and the readiness state the guard validates never written.
UNPUBLISHED = SESSION.replace(WRITER, "").replace("""    public void doKexNegotiation() throws Exception {
        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", WRITER + """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert UNPUBLISHED != SESSION and "compareAndSet" not in UNPUBLISHED, "the publication is still in the fixture"
assert UNPUBLISHED.index("performKexNegotiation() {") < UNPUBLISHED.index("doKexNegotiation() throws")


def test_a_publisher_that_calls_after_the_registration_is_not_shown_not_to_wait(tmp_path):
    """The first finding's bite, re-derived for S0-a: the waits are recorded now, so the refusal moved rungs.

    Before S0-a the Java extractor named no blocking calls, and both trees below refused on the silence rung. S0-a
    records the static ``Thread.sleep`` (a typed row), so both now refuse on the waited rung instead — the verdict
    stands, decided rather than undecided. The project ``Deferred.await()`` in the first tree stays silent (a
    project type is affirmatively not a v0 wait), which the single blocking call pins. The silence rung itself
    still bites, on the helper tree below: a tree that records nothing still refuses."""
    root = tree(tmp_path, WAITING)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert "blocks after it (1 blocking call(s))" in got["async-transport"].evidence, \
        got["async-transport"].evidence
    assert got["async-transport"].missing == "the publisher waits, so the completion is not a later event", \
        got["async-transport"].missing
    # the rest of the tree is unchanged by the repair: the other three obligations still answer as they did
    assert [got[o].passed for o in ("peer-origin", "publish-before-assign", "null-sink")] == [True] * 3, \
        [(o, got[o].evidence) for o in ("peer-origin", "publish-before-assign", "null-sink")]

    slept = _obligations(tree(tmp_path / "sleeps", SLEEPS_AFTER_REGISTRATION))
    assert slept["async-transport"].passed is False, slept["async-transport"].evidence
    assert "blocks after it (1 blocking call(s))" in slept["async-transport"].evidence, \
        slept["async-transport"].evidence
    assert slept["async-transport"].missing == "the publisher waits, so the completion is not a later event", \
        slept["async-transport"].missing

    helped = _obligations(tree(tmp_path / "helped", HELPER_AFTER_REGISTRATION))
    assert helped["async-transport"].passed is False, helped["async-transport"].evidence
    assert "the extractor records no blocking facts" in helped["async-transport"].missing, \
        helped["async-transport"].missing


def test_a_tree_with_no_publication_is_not_a_publish_before_the_assign(tmp_path):
    """The second finding's bite: no state publication, and the raced field's own write is all the region has.

    The tree writes no readiness state at all. Its only write of ``kex`` is in the writer, and the publisher reaches it
    through the registration alone — the listener's body, which runs when the future completes. So the write is named
    as the callback's, and ``kex`` is the field the fault line reads besides: its assignment is the window itself. The
    refusal is the stop set's work (the registration's own body is not a call the publisher makes before it) carried by
    the raced-field clause, not the declaration order the old reading leaned on — the writer's line above the
    registration is not what refuses it. No ``FACT_MUTATIONS`` row names this tree; the two clauses it reads are pinned
    by the rows for the callback path and for the registration line."""
    root = tree(tmp_path, UNPUBLISHED)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "the callback its registration" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing
    assert "the field the fault line reads" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing
    assert "kex" in got["publish-before-assign"].missing, got["publish-before-assign"].missing
    # and the shape is not refused for some other reason: the transport fact still answers
    assert got["async-transport"].passed is True, got["async-transport"].evidence


#: The readable publisher file the blocking-decision tables below are read against: the fail-closed shadow
#: read refuses a publisher whose source cannot be read, so these tables — which pin the blocking branches,
#: not the shadow — carry a file whose lines hold the registration and declare no ``future``.
FX_PUBLISH_FILE = "fx/Publish.java"


def _fx_publish_source(line11: str, line13: str) -> str:
    """Fifteen lines of publisher source: the function at line 10, the registration at line 12."""
    pad = [f"    // pad line {i}" for i in range(4, 10)]
    return "\n".join(["public class Publish {",
                      "    private Worker worker;",
                      "    private Store store;",
                      *pad,
                      "    public void publish() {",
                      f"        {line11}",
                      "        future.addListener(f -> { assign(); });",
                      f"        {line13}",
                      "    }",
                      "}",
                      ""])


def test_async_transport_decides_the_question_where_the_facts_name_blocking_calls(tmp_path):
    """The other direction, on a fact-set that can decide it: the check is not "always refuse".

    ``from_inputs`` reads one ``functions`` table, so the three answers are put to it directly — with a publisher
    that calls something after the registration and a tree that records blocking calls, the obligation passes when
    none of them is a wait and fails when one is. This is the branch the Java extractor cannot reach yet; it is
    what the obligation will decide once it names blocking calls, and the test keeps the reading honest meanwhile.
    """
    from types import SimpleNamespace

    def tree_facts(*, blocking_after):
        """One publisher's rows: a wait before the registration, the registration, and one call after it.

        ``blocking`` is the extractor's own reading of which calls wait. A tree that records them at all puts the
        wait before the registration in the publisher's list; the question is only ever about what comes after the
        line."""
        publisher = {"line": 10, "file": FX_PUBLISH_FILE, "calls": [
            {"line": 11, "text": "worker.join()", "status": "ext"},
            {"line": 12, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
            {"line": 12, "text": "lambda", "status": "arg", "targets": ["Fx.publish$lambda@12:31"]},
            {"line": 13, "text": "log(\"registered\")", "status": "ext"},
        ], "blocking": [{"line": 11, "call": "join"}] + ([{"line": 13, "call": "log"}] if blocking_after else [])}
        return {"Fx.publish": publisher, "Fx.assign": {"line": 30, "calls": [], "accesses": []},
                "Fx.publish$lambda@12:31": {"line": 12, "calls": [
                    {"line": 12, "text": "assign()", "status": "proj", "targets": ["Fx.assign"]}], "accesses": []}}

    actors = {"publisher": "Fx.publish", "writer": "Fx.assign"}
    root = tmp_path / "decides"
    (root / "fx").mkdir(parents=True)
    (root / FX_PUBLISH_FILE).write_text(_fx_publish_source("worker.join();", 'log("registered");'))
    decided = facts_mod.from_inputs(SimpleNamespace(facts=SimpleNamespace(functions=tree_facts(blocking_after=False))),
                                    actors, root=root)
    got = {o.id: o for o in decided}["async-transport"]
    assert got.passed is True and "are none of them among the" in got.evidence, (got.evidence, got.missing)

    waited = facts_mod.from_inputs(SimpleNamespace(facts=SimpleNamespace(functions=tree_facts(blocking_after=True))),
                                   actors, root=root)
    got = {o.id: o for o in waited}["async-transport"]
    assert got.passed is False and "blocks after it" in got.evidence, (got.evidence, got.missing)


# -- S0-a: the Java extractor names blocking waits (0.8.0) ------------------------------------------
# The first ``blocking`` rows land: a typed wait from the JDK op table (``Future.get``, ``Thread.sleep``,
# ``Semaphore.acquire``, the ``Condition``/``Phaser``/``Exchanger``/``LockSupport``/``BlockingQueue`` waits,
# ``awaitTermination``), a verb-named call on an unresolvable receiver (``confidence: "name"``), and the lock
# verbs on the lockKey path. ``raw`` threads the rows into each Java function row and builds ``blocks_via``
# over one call edge; ``security`` is untouched — the obligation already reads both keys.
#
# Fixture contract (B7): the ``blocking_recorded`` gate is tree-wide, so every passing fixture below carries
# the pinning second function (``bg``, with its own typed wait) and asserts the tree-wide count — without the
# pin a pass is vacuous, since a log-only tree refuses as before — and every passing call uses a local
# receiver, so no access row trips the after-accesses rung.

_S0A_TAIL_ANCHOR = """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""

#: The pinning second function every S0-a fixture carries: a tree with no blocking row anywhere refuses via
#: the silence rung no matter what the publisher does. Fully qualified, so fixtures need no import for it.
_S0A_BG = """    public void bg() throws Exception {
        java.util.concurrent.CompletableFuture<String> g = new java.util.concurrent.CompletableFuture<>();
        g.get();
    }
"""


def _s0a(after, imports=(), bg=True):
    """SESSION with extra imports, extra lines after the registration, and the pinning second function."""
    assert SESSION.count(_S0A_TAIL_ANCHOR) == 1
    src = SESSION
    for imp in imports:
        anchor = "import java.util.concurrent.atomic.AtomicReference;"
        assert src.count(anchor) == 1
        src = src.replace(anchor, anchor + "\n" + imp)
    src = src.replace(_S0A_TAIL_ANCHOR, _S0A_TAIL_ANCHOR[:-len("    }")] + after + "\n    }")
    if bg:
        assert src.count("    public void close() {") == 1
        src = src.replace("    public void close() {", _S0A_BG + "\n    public void close() {")
    return src


def _s0a_line(source, fragment):
    """The 1-based line of a fixture fragment."""
    for i, line in enumerate(source.splitlines(), 1):
        if fragment in line:
            return i
    raise AssertionError(f"{fragment!r} is not in the fixture")


def _s0a_named_blocking(root):
    """The tree-wide blocking count the obligation gates decidability on, with the functions table."""
    from deixon_engine.index.java import java_inputs

    functions = java_inputs(root).facts.functions
    return (sum(len(f.get("blocking") or []) + len(f.get("blocks_via") or []) for f in functions.values()),
            functions)


#: S0-a (+): the publisher registers, then waits on a CompletableFuture (local receiver).
S0A_POSITIVE = _s0a("        CompletableFuture<String> fut = new CompletableFuture<>();\n        fut.get();",
                    ["import java.util.concurrent.CompletableFuture;"])
assert "fut.get();" in S0A_POSITIVE

#: S0-a (−): the publisher only logs after the registration (local receiver, non-verb name).
_S0A_LOG_AFTER = "        Logger log = Logger.getLogger(\"fx\");\n        log.info(\"registered\");"
_S0A_LOG_IMPORTS = ["import java.util.logging.Logger;"]
S0A_NEGATIVE_LOG = _s0a(_S0A_LOG_AFTER, _S0A_LOG_IMPORTS)
assert "log.info(\"registered\");" in S0A_NEGATIVE_LOG

#: S0-a (−) control: typed ``Map.get``/``Optional.get`` after the registration (outside the table).
S0A_NEGATIVE_MAP = _s0a("        Map<String, String> m = Map.of();\n        m.get(\"k\");\n"
                         "        Optional<String> o = Optional.of(\"v\");\n        o.get();",
                         ["import java.util.Map;", "import java.util.Optional;"])
assert "m.get(\"k\");" in S0A_NEGATIVE_MAP and "o.get();" in S0A_NEGATIVE_MAP

#: S0-a (−2): ``map.get(k)`` where ``map`` is untyped (no import: the receiver does not resolve).
S0A_FALLBACK_GET = _s0a("        Map map = null;\n        Object k = new Object();\n        map.get(k);")
assert "map.get(k);" in S0A_FALLBACK_GET and "import java.util.Map;" not in S0A_FALLBACK_GET

#: S0-a (+2): the publisher takes a lock after the registration (local ReentrantLock).
S0A_LOCK = _s0a("        ReentrantLock lk = new ReentrantLock();\n        lk.lock();",
                ["import java.util.concurrent.locks.ReentrantLock;"])
assert "lk.lock();" in S0A_LOCK

#: S0-a (+2) control: bare ``tryLock()`` is silent, timed ``tryLock`` waits.
S0A_LOCK_CONTROL = _s0a("        ReentrantLock lk = new ReentrantLock();\n"
                         "        boolean bare = lk.tryLock();\n"
                         "        boolean timed = lk.tryLock(1, TimeUnit.SECONDS);",
                         ["import java.util.concurrent.locks.ReentrantLock;",
                          "import java.util.concurrent.TimeUnit;"])
assert "lk.tryLock();" in S0A_LOCK_CONTROL and "lk.tryLock(1, TimeUnit.SECONDS);" in S0A_LOCK_CONTROL

#: S0-a (+3): a Condition await, a Semaphore acquire and a LockSupport park after the registration.
S0A_TABLE = _s0a("        ReentrantLock lk = new ReentrantLock();\n"
                 "        Condition cond = lk.newCondition();\n"
                 "        cond.await();\n"
                 "        Semaphore sem = new Semaphore(1);\n"
                 "        sem.acquire();\n"
                 "        LockSupport.park();",
                 ["import java.util.concurrent.locks.ReentrantLock;",
                  "import java.util.concurrent.locks.Condition;",
                  "import java.util.concurrent.Semaphore;",
                  "import java.util.concurrent.locks.LockSupport;"])
assert "cond.await();" in S0A_TABLE and "sem.acquire();" in S0A_TABLE and "LockSupport.park();" in S0A_TABLE

#: S0-a (+3) control: ``acquire`` is outside the verb list, so an untyped ``sem.acquire()`` stays silent.
_S0A_ACQUIRE_AFTER = "        Semaphore sem = null;\n        sem.acquire();"
S0A_ACQUIRE_CONTROL = _s0a(_S0A_ACQUIRE_AFTER)
assert "sem.acquire();" in S0A_ACQUIRE_CONTROL and "import java.util.concurrent.Semaphore;" \
    not in S0A_ACQUIRE_CONTROL


def test_s0a_a_typed_future_get_after_the_registration_is_a_named_wait(tmp_path):
    """S0-a (+): the publisher waits on a CompletableFuture after registering — refused, naming the wait."""
    root = tree(tmp_path, S0A_POSITIVE)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence
    assert got.missing == "the publisher waits, so the completion is not a later event", got.missing
    named, functions = _s0a_named_blocking(root)
    assert named == 2, named
    assert functions["fx.KexSession.doKexNegotiation"]["blocking"] == [{
        "line": _s0a_line(S0A_POSITIVE, "fut.get();"), "call": "fut.get()", "op": "get", "on": "Future",
        "timeout": False, "waits_on": [], "locks": [], "confidence": "type"}], \
        functions["fx.KexSession.doKexNegotiation"]["blocking"]


def test_s0a_logging_after_the_registration_passes_where_it_refused(tmp_path):
    """S0-a (−): the publisher only logs after registering — passes, where today it refuses."""
    root = tree(tmp_path, S0A_NEGATIVE_LOG)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "are none of them among the 1 blocking call(s)" in got.evidence, got.evidence
    named, _functions = _s0a_named_blocking(root)
    assert named == 1, named


def test_s0a_typed_map_and_optional_gets_are_not_waits(tmp_path):
    """S0-a (−) control: typed ``Map.get``/``Optional.get`` after the registration pass (outside the table)."""
    root = tree(tmp_path, S0A_NEGATIVE_MAP)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "are none of them among the 1 blocking call(s)" in got.evidence, got.evidence
    named, _functions = _s0a_named_blocking(root)
    assert named == 1, named


def test_s0a_an_untyped_get_refuses_on_the_name_fallback(tmp_path):
    """S0-a (−2): ``map.get(k)`` on an unresolvable receiver refuses, with ``confidence: "name"`` in the row."""
    root = tree(tmp_path, S0A_FALLBACK_GET)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence
    named, functions = _s0a_named_blocking(root)
    assert named == 2, named
    assert functions["fx.KexSession.doKexNegotiation"]["blocking"] == [{
        "line": _s0a_line(S0A_FALLBACK_GET, "map.get(k);"), "call": "map.get(k)", "op": "get", "on": "?",
        "timeout": False, "waits_on": [], "locks": [], "confidence": "name"}], \
        functions["fx.KexSession.doKexNegotiation"]["blocking"]


def test_s0a_a_lock_after_the_registration_is_a_named_wait(tmp_path):
    """S0-a (+2): the publisher takes a lock after registering — refuses, naming the ``lock`` wait."""
    root = tree(tmp_path, S0A_LOCK)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence
    named, functions = _s0a_named_blocking(root)
    assert named == 2, named
    assert functions["fx.KexSession.doKexNegotiation"]["blocking"] == [{
        "line": _s0a_line(S0A_LOCK, "lk.lock();"), "call": "lk.lock()", "op": "lock", "on": "Lock",
        "timeout": False, "waits_on": [], "locks": [], "confidence": "type"}], \
        functions["fx.KexSession.doKexNegotiation"]["blocking"]


def test_s0a_bare_trylock_is_silent_and_timed_trylock_waits(tmp_path):
    """S0-a (+2) control: bare ``tryLock()`` emits no row; timed ``tryLock`` emits with ``timeout: true``."""
    root = tree(tmp_path, S0A_LOCK_CONTROL)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence
    named, functions = _s0a_named_blocking(root)
    assert named == 2, named
    assert functions["fx.KexSession.doKexNegotiation"]["blocking"] == [{
        "line": _s0a_line(S0A_LOCK_CONTROL, "lk.tryLock(1, TimeUnit.SECONDS);"),
        "call": "lk.tryLock(1, TimeUnit.SECONDS)", "op": "tryLock", "on": "Lock",
        "timeout": True, "waits_on": [], "locks": [], "confidence": "type"}], \
        functions["fx.KexSession.doKexNegotiation"]["blocking"]


def test_s0a_the_table_names_awaits_acquires_and_parks(tmp_path):
    """S0-a (+3): a Condition await, a Semaphore acquire and a park after registering — refused, all named."""
    root = tree(tmp_path, S0A_TABLE)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (3 blocking call(s))" in got.evidence, got.evidence
    named, functions = _s0a_named_blocking(root)
    assert named == 4, named
    assert functions["fx.KexSession.doKexNegotiation"]["blocking"] == [
        {"line": _s0a_line(S0A_TABLE, "cond.await();"), "call": "cond.await()", "op": "await",
         "on": "Condition", "timeout": False, "waits_on": [], "locks": [], "confidence": "type"},
        {"line": _s0a_line(S0A_TABLE, "sem.acquire();"), "call": "sem.acquire()", "op": "acquire",
         "on": "Semaphore", "timeout": False, "waits_on": [], "locks": [], "confidence": "type"},
        {"line": _s0a_line(S0A_TABLE, "LockSupport.park();"), "call": "LockSupport.park()", "op": "park",
         "on": "LockSupport", "timeout": False, "waits_on": [], "locks": [], "confidence": "type"}], \
        functions["fx.KexSession.doKexNegotiation"]["blocking"]


def test_s0a_an_untyped_acquire_is_outside_the_verb_list(tmp_path):
    """S0-a (+3) control: ``acquire`` is outside the verb list, so the untyped call passes with the pin."""
    root = tree(tmp_path, S0A_ACQUIRE_CONTROL)
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "are none of them among the 1 blocking call(s)" in got.evidence, got.evidence
    named, _functions = _s0a_named_blocking(root)
    assert named == 1, named


def _s0a_answers(module, root):
    """The obligations through a (possibly mutant) ``raw`` module: extract, build inputs, decide."""
    from deixon_engine.index.java import JAR, extract

    inputs = module.inputs_from_raw(extract(root, JAR), root)
    return {o.id: o for o in facts_mod.from_inputs(inputs, ACTORS, root=root, sink_line=sink_line(root))}


def _probe_s0a_positive_names_the_wait(module, context) -> None:
    """The (+) test's own assertion: the typed wait refuses on the waited rung."""
    got = _s0a_answers(module, tree(context.root, S0A_POSITIVE))["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence


def _probe_s0a_lock_names_the_wait(module, context) -> None:
    """The (+2) test's own assertion: the lock wait refuses on the waited rung."""
    got = _s0a_answers(module, tree(context.root, S0A_LOCK))["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence


def _probe_s0a_table_names_the_waits(module, context) -> None:
    """The (+3) test's own assertion: the three table waits refuse on the waited rung."""
    got = _s0a_answers(module, tree(context.root, S0A_TABLE))["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (3 blocking call(s))" in got.evidence, got.evidence


def _probe_s0a_fallback_get_names_the_wait(module, context) -> None:
    """The (−2) test's own assertion: the name-fallback wait refuses on the waited rung."""
    got = _s0a_answers(module, tree(context.root, S0A_FALLBACK_GET))["async-transport"]
    assert got.passed is False, got.evidence
    assert "blocks after it (1 blocking call(s))" in got.evidence, got.evidence


def _probe_s0a_log_passes_without_the_pin(module, context) -> None:
    """The (−) test's pass without the pinning function: it must fail, so the pin is load-bearing."""
    root = tree(context.root, _s0a(_S0A_LOG_AFTER, _S0A_LOG_IMPORTS, bg=False))
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


def _probe_s0a_acquire_control_passes_without_the_pin(module, context) -> None:
    """The (+3) control's pass without the pinning function: it must fail, so the pin is load-bearing."""
    root = tree(context.root, _s0a(_S0A_ACQUIRE_AFTER, bg=False))
    got = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


_S0A_THREADING_OLD = "                      \"blocking\": [dict(x) for x in f.get(\"blocking\", [])],\n"

S0A_POSITIVE_THREADING = Mutation(
    name="the threaded blocking rows dropped (the S0-a positive undecided again)",
    target="raw",
    old=_S0A_THREADING_OLD,
    new="                      \"blocking\": [],\n",
    test="test_s0a_a_typed_future_get_after_the_registration_is_a_named_wait",
    probe=_probe_s0a_positive_names_the_wait,
)

S0A_LOCK_THREADING = Mutation(
    name="the threaded blocking rows dropped (the S0-a lock wait undecided again)",
    target="raw",
    old=_S0A_THREADING_OLD,
    new="                      \"blocking\": [],\n",
    test="test_s0a_a_lock_after_the_registration_is_a_named_wait",
    probe=_probe_s0a_lock_names_the_wait,
)

S0A_TABLE_THREADING = Mutation(
    name="the threaded blocking rows dropped (the S0-a table waits undecided again)",
    target="raw",
    old=_S0A_THREADING_OLD,
    new="                      \"blocking\": [],\n",
    test="test_s0a_the_table_names_awaits_acquires_and_parks",
    probe=_probe_s0a_table_names_the_waits,
)

S0A_FALLBACK_NAMING = Mutation(
    name="the name-confidence rows dropped (the S0-a fallback undecided again)",
    target="raw",
    old=_S0A_THREADING_OLD,
    new="                      \"blocking\": [dict(x) for x in f.get(\"blocking\", [])"
        " if x.get(\"confidence\") != \"name\"],\n",
    test="test_s0a_an_untyped_get_refuses_on_the_name_fallback",
    probe=_probe_s0a_fallback_get_names_the_wait,
)

S0A_LOG_PIN = Mutation(
    name="the log-only pass without the pinning function",
    target="raw",
    old="",
    new="",
    test="test_s0a_logging_after_the_registration_passes_where_it_refused",
    probe=_probe_s0a_log_passes_without_the_pin,
    kind="weakening",
)

S0A_ACQUIRE_PIN = Mutation(
    name="the untyped-acquire pass without the pinning function",
    target="raw",
    old="",
    new="",
    test="test_s0a_an_untyped_acquire_is_outside_the_verb_list",
    probe=_probe_s0a_acquire_control_passes_without_the_pin,
    kind="weakening",
)


# -- a line means nothing across functions ---------------------------------------------------------
# The repair this section bites: ``publish-before-assign`` compared line numbers *across functions*. A write counted
# as "before the registration" when the function holding it was *declared* above the registration, so the listener
# target — declared above the publisher and running after the window opens — published the very state the guard
# validates; the same body declared below was refused; a helper declared above and called after the registration
# passed; and one declared below and called before it was falsely refused. And "read before the use" was asked of no
# caller's line at all, so a caller reading the state only after ``decode()`` returned passed with evidence saying it
# read it first.
#
# What the check does now, and each fixture below is one clause of it: a write the publisher reaches through a
# callee is placed at the line of the **publisher's own call** that reaches it; a path through the registration is
# not a path before it, so the registration's own call row and the argument it installs are out of the publisher's
# region; and a caller's read is tested against the line of that caller's own call toward the sink.
#
# Four clauses are pinned beside those, each its own fixture: the writer called on the publisher's own line before the
# registration publishes in **both** registration forms (a lambda and a method reference — the registration's own row
# is what is excluded, never the function its argument names); a state access written on the registration's own line
# counts as after it, since a spin written there is the same spin as one written below; a write on that line is **not**
# "at or before" it — the facts carry no order within a line, so it counts closed and the refusal names it; and a write
# two calls deep keeps the publisher's call line, said in the sentence as the call it is. A body handed to another call
# before the registration is not a publication: that body was placed as before without the facts being able to say when
# it runs, which passed an executor, and the executor is the fail-open this reading refuses.

PUBLISHER = """    public void doKexNegotiation() throws Exception {
        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""
REGISTERS_ONLY = """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""
#: the writer method with the readiness write put inside it: the listener target publishes the state the guard
#: validates, and does it when the future completes, not when the registration returns.
WRITER_PUBLISHES = """    protected void performKexNegotiation() {
        kexState.compareAndSet("DONE", "RUN");
        kex = new Object();
    }

"""
#: declared *above* the publisher, reached only through the registration: the shape the old check passed.
LISTENER_PUBLISHES_THE_STATE = SESSION.replace(WRITER, "").replace(PUBLISHER, WRITER_PUBLISHES + REGISTERS_ONLY)
assert LISTENER_PUBLISHES_THE_STATE != SESSION
assert (LISTENER_PUBLISHES_THE_STATE.index("performKexNegotiation() {")
        < LISTENER_PUBLISHES_THE_STATE.index("doKexNegotiation() throws"))
assert ("compareAndSet" in LISTENER_PUBLISHES_THE_STATE.split("doKexNegotiation() throws")[0]), \
    "the readiness write is not in the writer, so the fixture is not the finding's shape"
#: the same body declared *below*: one file order later, the shape the old check refused.
WRITER_BELOW_PUBLISHES = (SESSION.replace(WRITER, "").replace(PUBLISHER, REGISTERS_ONLY)
                          .replace("    public void exceptionCaught", WRITER_PUBLISHES + "    public void exceptionCaught"))
assert (WRITER_BELOW_PUBLISHES.index("performKexNegotiation() {")
        > WRITER_BELOW_PUBLISHES.index("doKexNegotiation() throws"))

#: a helper that publishes the readiness state, and a publisher that calls it
HELPER = """    private void publishRunState() {
        kexState.compareAndSet("DONE", "RUN");
    }

"""
CALL_HELPER_THEN_REGISTER = """    public void doKexNegotiation() throws Exception {
        publishRunState();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""
REGISTER_THEN_CALL_HELPER = """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        publishRunState();
    }"""
#: called before the registration, declared above the publisher: published, and it always passed
HELPER_ABOVE_CALLED_BEFORE = SESSION.replace(PUBLISHER, HELPER + CALL_HELPER_THEN_REGISTER)
#: the same call, the helper declared below the publisher: the false refusal this repair removes
HELPER_BELOW_CALLED_BEFORE = SESSION.replace(PUBLISHER, CALL_HELPER_THEN_REGISTER + "\n" + HELPER)
assert (HELPER_BELOW_CALLED_BEFORE.index("publishRunState() {")
        > HELPER_BELOW_CALLED_BEFORE.index("doKexNegotiation() throws"))
#: called *after* the registration, the helper declared above it: the fail-open shape, one call later
HELPER_ABOVE_CALLED_AFTER = SESSION.replace(PUBLISHER, HELPER + REGISTER_THEN_CALL_HELPER)
assert HELPER_ABOVE_CALLED_AFTER.index("publishRunState();") > HELPER_ABOVE_CALLED_AFTER.index("addListener(f ->")

#: the publisher writes the very field the fault line reads, before the registration, and nothing else; the sink's
#: path reads that field above the use too, so the only thing that keeps it from being a "publication" is the
#: exclusion of the field the fault line reads
RACED_FIELD_PUBLISHED = (SESSION
                         .replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }""", """    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.toString();
        kex.hashCode();
    }""")
                         .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kex = new Object();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "kexState.compareAndSet" not in RACED_FIELD_PUBLISHED
assert RACED_FIELD_PUBLISHED.index("kex.toString();") < RACED_FIELD_PUBLISHED.index("kex.hashCode();")
#: the same raced field written on the registration's **own line**: ``kex = new Object(); kexFuture.addListener(..)``
#: is one line, and the facts give the write the registration's line with no order inside it. The refusal has to be
#: the "own line, no order against it" one; counting that line as before the registration prints "the only state
#: doKexNegotiation's region writes before the registration is kex", which is the placement M2 decided not to claim.
#: The sentence is the only observable — the verdict is the same either way — so this fixture is what pins ``before``'s
#: ``<`` at ``facts.py``'s refusal text.
WRITE_THE_RACED_FIELD_ON_THE_REGISTRATION_LINE = SESSION.replace("""        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        kex = new Object(); kexFuture.addListener(f -> {
            performKexNegotiation();
        });""")
assert "kex = new Object(); kexFuture.addListener" in WRITE_THE_RACED_FIELD_ON_THE_REGISTRATION_LINE
assert "compareAndSet" not in WRITE_THE_RACED_FIELD_ON_THE_REGISTRATION_LINE
#: a state written before the registration that nothing on the path to the use reads
UNREAD_STATE = (SESSION
                .replace("    private Object kexFuture = new Object();",
                         "    private int kexAttempts;\n    private Object kexFuture = new Object();")
                .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kexAttempts = 1;
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "kexAttempts = 1;" in UNREAD_STATE
#: the sink reads the guarded state only *after* the use: a read that is not the guard
READ_AFTER_THE_USE = SESSION.replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }""", """    protected void handleKexMessage() throws Exception {
        kex.hashCode();
        String later = kexState.get();
    }""")
assert "validateKexState();" not in READ_AFTER_THE_USE
#: the publisher is the constructor, so the only write at or before the registration is the field's initialiser
CONSTRUCTION_ONLY = (SESSION
                     .replace("    private Object kexFuture = new Object();\n", """    private Object kexFuture = new Object();

    public KexSession() {
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }
""").replace(PUBLISHER, REGISTERS_ONLY))
assert "public KexSession() {" in CONSTRUCTION_ONLY and "compareAndSet" not in CONSTRUCTION_ONLY
CONSTRUCTOR_ACTORS = dict(ACTORS, publisher="fx.KexSession.<init>")

#: the only read of the guarded state is a caller's, and the sink runs no guard: the read is after the call, then
#: before it
SINK_NO_GUARD = """    protected void handleKexMessage() throws Exception {
        kex.hashCode();
    }
"""
CALLER_READS_AFTER = """    public void messageReceived(Object buffer) throws Exception {
        decode();
        String seen = kexState.get();
    }
"""
CALLER_READS_BEFORE = """    public void messageReceived(Object buffer) throws Exception {
        String seen = kexState.get();
        decode();
    }
"""
CALLER_READ_AFTER_THE_CALL = (SESSION
                              .replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }""", SINK_NO_GUARD)
                              .replace("""    public void messageReceived(Object buffer) throws Exception {
        decode();
    }""", CALLER_READS_AFTER))
CALLER_READ_BEFORE_THE_CALL = (SESSION
                               .replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }""", SINK_NO_GUARD)
                               .replace("""    public void messageReceived(Object buffer) throws Exception {
        decode();
    }""", CALLER_READS_BEFORE))
assert CALLER_READ_AFTER_THE_CALL.index("decode();") < CALLER_READ_AFTER_THE_CALL.index("kexState.get();")
assert CALLER_READ_BEFORE_THE_CALL.index("kexState.get();") < CALLER_READ_BEFORE_THE_CALL.index("decode();")

#: the caller's read on the *call's own line* — after the call, and inside its argument. Both carry the line of the
#: caller's step toward the sink, so a "before the call" test written ``<=`` counts them as a guard and the shipped
#: ``<`` does not. The fixture above reads on a later line, which is refused either way and so cannot tell them apart;
#: these are the two that can, and neither can guard a call that has not returned.
SINK_NO_GUARD_AND_CALLER = (SESSION
                            .replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }""", SINK_NO_GUARD))
CALLER_READ_ON_THE_CALL_LINE = SINK_NO_GUARD_AND_CALLER.replace(
    """    public void messageReceived(Object buffer) throws Exception {
        decode();
    }""", """    public void messageReceived(Object buffer) throws Exception {
        decode(); String seen = kexState.get();
    }
""")
CALLER_READ_IN_THE_CALL_ARGUMENT = (SINK_NO_GUARD_AND_CALLER
                                    .replace("""    public void messageReceived(Object buffer) throws Exception {
        decode();
    }""", """    public void messageReceived(Object buffer) throws Exception {
        decode(kexState.get() == null);
    }
""")
                                    .replace("""    private void decode() throws Exception {
        handleKexMessage();
    }""", """    private void decode(boolean seen) throws Exception {
        handleKexMessage();
    }"""))
assert "decode(); String seen = kexState.get();" in CALLER_READ_ON_THE_CALL_LINE
assert "decode(kexState.get() == null);" in CALLER_READ_IN_THE_CALL_ARGUMENT
assert "decode(boolean seen)" in CALLER_READ_IN_THE_CALL_ARGUMENT

#: The bound on the guard the sink's body reaches, measured rather than stated: the sink's body calls ``probe1``, which
#: calls ``probe2``, and so on, and the guard read ``kexState.get()`` sits in one of them. ``_region(probe1, depth=2)``
#: holds ``probe1``, ``probe2`` and ``probe3`` — the function the body calls and two calls below it, three functions —
#: and stops there, so a guard in ``probe4`` is not found and the tree is refused. The sentence in
#: ``facts.reads_before_the_use`` said "two calls below the sink's body at most", which reads as two functions and is
#: true only of three; ``THE_GUARD_CHAIN_BOUND_NARROWED`` and ``..._WIDENED`` are the rows that measure the bound.
GUARD_CHAIN = """    protected void handleKexMessage() throws Exception {
        probe1();
        kex.hashCode();
    }

    private void probe1() {
%(1)s        probe2();
    }

    private void probe2() {
%(2)s        probe3();
    }

    private void probe3() {
%(3)s        probe4();
    }

    private void probe4() {
%(4)s    }
"""
GUARD_READ = "        String seen = kexState.get();\n"
#: ``SESSION``'s own guard function, which the chain replaces: left in, its read of the state would be a read of it that
#: nothing on the sink's path reaches, and the fixture would be measuring which function the *reader* found rather
#: than which one the bound covers.
NO_VALIDATE = """    protected void validateKexState() {
        String actual = kexState.get();
        if (!"RUN".equals(actual)) {
            throw new IllegalStateException("not in RUN");
        }
    }

"""


def guard_chain(depth: int) -> str:
    """``SESSION`` with the guard read in ``probe<depth>`` of the chain the sink's body starts by calling ``probe1``."""
    marks = {str(n): GUARD_READ if n == depth else "" for n in (1, 2, 3, 4)}
    return SESSION.replace(NO_VALIDATE, "").replace("""    protected void handleKexMessage() throws Exception {
        validateKexState();
        kex.hashCode();
    }
""", GUARD_CHAIN % marks)


assert guard_chain(1).count("String seen = kexState.get()") == 1, "the guard read is in exactly one probe"
assert "validateKexState" not in guard_chain(1), "the fixture reads the state nowhere but its probe"
assert "String seen" not in guard_chain(3).split("private void probe4")[1], "the fourth probe is past the bound"

#: a spin wait after the registration: no call, and a read of the raced field on every turn of the loop
SPIN_AFTER_REGISTRATION = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        while (kex == null) {
        }
    }""")
assert "while (kex == null)" in SPIN_AFTER_REGISTRATION

# -- the registration is its own call row, and a line compared inside the function -------------------
# Four shapes the reading has to answer the same way twice: a publisher's own call of the writer before the
# registration (whatever form of listener it installs), a state access written on the registration's own line, a
# publication written on it, and a write two calls deep.

#: the writer publishes the readiness state, and the publisher *calls* it on its own line before installing a lambda:
#: the write happens on the publisher's thread, before the window opens. The writer is declared above the registration,
#: which is the only reason the line test can see it at all — but the path to it is the publisher's own call.
SYNC_WRITER_CALLED = """    public void doKexNegotiation() throws Exception {
        performKexNegotiation();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""
CALLS_WRITER_THEN_LAMBDA = SESSION.replace(WRITER, "").replace(PUBLISHER, WRITER_PUBLISHES + SYNC_WRITER_CALLED)
assert CALLS_WRITER_THEN_LAMBDA != SESSION
assert (CALLS_WRITER_THEN_LAMBDA.index("performKexNegotiation();")
        < CALLS_WRITER_THEN_LAMBDA.index("addListener(f ->"))
assert (CALLS_WRITER_THEN_LAMBDA.index("performKexNegotiation() {")
        < CALLS_WRITER_THEN_LAMBDA.index("performKexNegotiation();"))

#: the same two statements with a method reference: here the writer *is* the registration's target, so the same
#: synchronous call is the only thing that puts the write before the window, and it has to count
METHOD_REFERENCE = """    public void doKexNegotiation() throws Exception {
        performKexNegotiation();
        kexFuture.addListener(this::performKexNegotiation);
    }"""
CALLS_WRITER_THEN_METHOD_REFERENCE = SESSION.replace(WRITER, "").replace(
    PUBLISHER, WRITER_PUBLISHES + METHOD_REFERENCE)
assert "addListener(this::performKexNegotiation)" in CALLS_WRITER_THEN_METHOD_REFERENCE
assert (CALLS_WRITER_THEN_METHOD_REFERENCE.index("performKexNegotiation();")
        < CALLS_WRITER_THEN_METHOD_REFERENCE.index("addListener(this::"))

#: the method reference alone: one call to the writer, and it is the registration the publisher hands over, so the
#: publish happens when the future completes — after the window opened
METHOD_REFERENCE_ONLY = SESSION.replace(WRITER, "").replace(PUBLISHER, WRITER_PUBLISHES + """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(this::performKexNegotiation);
    }""")
assert METHOD_REFERENCE_ONLY.count("performKexNegotiation()") == 1, "the sync call is still in the fixture"

#: the registration and the spin on one line: the access is written on the registration's own line, so a check that
#: reads "after" as a strictly greater line misses it, and the pass says the publisher "touches no state after it"
SPIN_ON_THE_REGISTRATION_LINE = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> performKexNegotiation()); while (kex == null) { }
    }""")
assert "addListener(f -> performKexNegotiation()); while (kex == null) { }" in SPIN_ON_THE_REGISTRATION_LINE

#: the spin is on the registration's *receiver*, on the registration's own line — twice over: read in a loop, and
#: assigned. The extractor emits two read rows of ``kexFuture`` on that line, and only the first is the registration,
#: so an exclusion written against the state's *name* drops the spin too and the pass says the publisher "touches no
#: state at or after it"; the same loop on the next line is refused. A write of the receiver on that line is refused
#: for the same reason: only a read row is ever the registration.
SPIN_ON_THE_REGISTRATION_LINE_ON_THE_RECEIVER = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> performKexNegotiation()); while (kexFuture == null) { }
    }""")
WRITE_THE_RECEIVER_ON_THE_REGISTRATION_LINE = SESSION.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.addListener(f -> performKexNegotiation()); kexFuture = null;
    }""")
assert "while (kexFuture == null) { }" in SPIN_ON_THE_REGISTRATION_LINE_ON_THE_RECEIVER
assert "kexFuture = null;" in WRITE_THE_RECEIVER_ON_THE_REGISTRATION_LINE

#: the same line with the receiver *shadowed*: the registration is called on a local of the field's own name, so the
#: extractor emits no read row of the field for it, and the one read row of the name on that line is the spin on
#: ``this.kexFuture``. Excluding "the first read of the receiver's name" therefore excluded the spin and passed the
#: tree — the one shape the first-row exclusion still let through. The declaration is the signal: a local of the
#: receiver's name at or before the registration means no row on that line is the registration's own.
SHADOWED_RECEIVER_ON_THE_REGISTRATION_LINE = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        Object kexFuture = new Object(); kexFuture.addListener(f -> performKexNegotiation()); while (this.kexFuture == null) { }
    }""")
assert "Object kexFuture = new Object(); kexFuture.addListener" in SHADOWED_RECEIVER_ON_THE_REGISTRATION_LINE

#: the reader above reads the publisher's **source**, so it errs in both directions when it reads the text rather than
#: the code. These five are the shapes the review measured: a comment and a string are not declarations, an unrelated
#: local does not shadow a receiver written ``this.kexFuture``, and ``var`` and a for-each variable are declarations
#: the first regex missed. A comment or a string read as a declaration stops the registration's own read from being
#: excluded, and a publisher that does nothing else is then refused — the tree is *not* a spin, and it passes.
COMMENTED_RECEIVER_DECLARATION = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        // Object kexFuture = null;
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
STRING_RECEIVER_DECLARATION = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        String note = "Object kexFuture = null;";
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
#: a local of the receiver's name, and a registration called on ``this.kexFuture``: the receiver is the field, so the
#: read row on that line is the registration's own and the tree does nothing else — it passes
THIS_QUALIFIED_REGISTRATION = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        Object kexFuture = null; this.kexFuture.addListener(f -> performKexNegotiation());
    }""")
#: ``var`` and a for-each variable of the receiver's name really do shadow it: the read row on the line is the spin on
#: ``this.kexFuture``, the registration leaves no row of its own, and the tree must be refused as a spin
VAR_RECEIVER_ON_THE_REGISTRATION_LINE = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        var kexFuture = new Object(); kexFuture.addListener(f -> performKexNegotiation()); while (this.kexFuture == null) { }
    }""")
FOR_EACH_RECEIVER_ON_THE_REGISTRATION_LINE = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        for (Object kexFuture : new Object[] { new Object() }) { kexFuture.addListener(f -> performKexNegotiation()); while (this.kexFuture == null) { } }
    }""")
assert "// Object kexFuture = null;" in COMMENTED_RECEIVER_DECLARATION
assert '"Object kexFuture = null;"' in STRING_RECEIVER_DECLARATION
assert "this.kexFuture.addListener" in THIS_QUALIFIED_REGISTRATION
assert "var kexFuture = new Object();" in VAR_RECEIVER_ON_THE_REGISTRATION_LINE
assert "for (Object kexFuture :" in FOR_EACH_RECEIVER_ON_THE_REGISTRATION_LINE

#: the publisher's write of the readiness state and the registration on one line: the facts give both the
#: registration's line and no order inside it, so the write is *not* before the registration and the tree is refused
PUBLISH_ON_THE_REGISTRATION_LINE = SESSION.replace("""        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexState.compareAndSet("DONE", "RUN"); kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert 'kexState.compareAndSet("DONE", "RUN"); kexFuture.addListener' in PUBLISH_ON_THE_REGISTRATION_LINE

#: the writer two calls deep: the publisher calls ``outer``, and ``outer`` calls the helper that writes. The line the
#: write is placed at is the publisher's call to ``outer``, and the sentence has to say so rather than call it a call
#: to the helper
OUTER = """    private void outer() {
        publishRunState();
    }

"""
HELPER_TWO_CALLS_DEEP = SESSION.replace(PUBLISHER, OUTER + HELPER + """    public void doKexNegotiation() throws Exception {
        outer();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert HELPER_TWO_CALLS_DEEP.count("publishRunState()") == 2, "the helper is declared and called once each"

#: bodies handed to *another* call before the registration, with the publisher's own publication taken out so the body
#: is the only place the state is written: an executor lambda, an executor's method reference, a second listener
#: registered before the real one, and an earlier ``whenComplete``. A real executor, ``runAsync`` or event loop runs
#: each of them after the registration returned, so the write lands after the window opened; the facts cannot tell
#: that from a helper that runs its argument on the spot, and the reading that counted them as before passed all four.
#: A body handed over as an argument is not a call the publisher makes, so none of them publishes now — and the helper
#: the publisher *calls* on its own line (``CALL_HELPER_THEN_REGISTER``) still does.
DEFERRED_BODY_BEFORE = SESSION.replace("""        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""", """        kexFuture.execute(() -> {
            kexState.compareAndSet("DONE", "RUN");
        });
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert "kexFuture.execute(() ->" in DEFERRED_BODY_BEFORE
assert "compareAndSet" in DEFERRED_BODY_BEFORE and "addListener" in DEFERRED_BODY_BEFORE
assert (DEFERRED_BODY_BEFORE.index('kexFuture.execute(() ->')
        < DEFERRED_BODY_BEFORE.index('kexState.compareAndSet("DONE", "RUN");\n        });'))
DEFERRED_METHOD_REFERENCE_BEFORE = (SESSION
                                    .replace("    public void exceptionCaught", HELPER + "    public void exceptionCaught")
                                    .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kexFuture.execute(this::publishRunState);
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "kexFuture.execute(this::publishRunState)" in DEFERRED_METHOD_REFERENCE_BEFORE
EARLIER_LISTENER_BEFORE = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(f -> {
            kexState.compareAndSet("DONE", "RUN");
        });
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
EARLIER_WHEN_COMPLETE_BEFORE = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kexFuture.whenComplete((a, b) -> {
            kexState.compareAndSet("DONE", "RUN");
        });
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert EARLIER_LISTENER_BEFORE.count("kexFuture.addListener") == 2
assert "whenComplete((a, b) ->" in EARLIER_WHEN_COMPLETE_BEFORE

#: the same write handed to a call that runs its argument **on the spot**: ``Optional.ifPresent`` runs the body before it
#: returns, so this tree has published the readiness state before the window opened and the obligation passes with the
#: placement naming it. The pinned ext row is what places it; ``kexFuture.execute(..)`` above is still refused with the
#: body named as unplaced. Same write, same line, the one call that differs.
INLINE_BODY_BEFORE = (SESSION
                      .replace("import java.util.concurrent.atomic.AtomicReference;",
                               "import java.util.Optional;\nimport java.util.concurrent.atomic.AtomicReference;")
                      .replace("    private Object kexFuture = new Object();",
                               "    private Object kexFuture = new Object();\n"
                               "    private Optional<Object> opt = Optional.of(new Object());")
                      .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "opt.ifPresent(x -> kexState.compareAndSet" in INLINE_BODY_BEFORE
assert DEFERRED_BODY_BEFORE.count('kexState.compareAndSet("DONE", "RUN")') == 1
assert INLINE_BODY_BEFORE.count('kexState.compareAndSet("DONE", "RUN")') == 1

#: the same write handed to a **recognised executor**: ``pool.execute`` is a hand-off in the facts, with its api and
#: the executor it was handed to, so the refusal can say the body is deferred rather than that nothing places it. The
#: extractor files it as a hand-off and puts no call row in the publisher's table at all, which is why only the
#: hand-off table can name it.
EXECUTOR_FIELD = ("    private Object kexFuture = new Object();\n"
                  "    private ExecutorService pool = Executors.newSingleThreadExecutor();")
EXECUTOR_IMPORTS = ("import java.util.concurrent.ExecutorService;\n"
                    "import java.util.concurrent.Executors;\n"
                    "import java.util.concurrent.atomic.AtomicReference;")
DEFERRED_TO_A_POOL = (SESSION
                      .replace("import java.util.concurrent.atomic.AtomicReference;", EXECUTOR_IMPORTS)
                      .replace("    private Object kexFuture = new Object();", EXECUTOR_FIELD)
                      .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        pool.execute(() -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
DEFERRED_TO_A_THREAD = (SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        new Thread(() -> kexState.compareAndSet("DONE", "RUN")).start();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "pool.execute(() ->" in DEFERRED_TO_A_POOL and "ExecutorService pool" in DEFERRED_TO_A_POOL
assert "new Thread(() ->" in DEFERRED_TO_A_THREAD

#: a call beside the registration on the registration's own line: ``noop()`` was handed nothing and the body belongs
#: to the registration, whose callback the refusal already names as what it installs. Pairing an argument with a call
#: by line number alone named ``noop()``.
CALL_BESIDE_THE_REGISTRATION = (SESSION
                                .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        noop(); kexFuture.addListener(f -> performKexNegotiation());
    }""")
                                .replace("    protected void performKexNegotiation()", """    private void noop() {
    }

    protected void performKexNegotiation()"""))
assert "noop(); kexFuture.addListener(f -> performKexNegotiation());" in CALL_BESIDE_THE_REGISTRATION

#: the body handed over *through* another call: ``wrap`` takes the lambda and the registration takes what ``wrap``
#: returns, so the call the body was handed to is ``wrap`` — and the body is also the registration's own callback, so
#: it is not a body the refusal names as dropped at all.
BODY_THROUGH_ANOTHER_CALL = (SESSION
                             .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        kexFuture.addListener(wrap(f -> {
            publishRunState();
            performKexNegotiation();
        }));
    }""")
                             .replace("    protected void performKexNegotiation()", HELPER + """    private Object wrap(Object o) {
        return o;
    }

    protected void performKexNegotiation()"""))
assert "addListener(wrap(f -> {" in BODY_THROUGH_ANOTHER_CALL

#: two carriers on one line, each with its own body: pairing them by line alone printed four clauses — each call
#: against each argument row — two of them naming the other call's body.
TWO_CARRIERS_ONE_LINE = (SESSION
                         .replace("import java.util.concurrent.atomic.AtomicReference;",
                                  "import java.util.Optional;\nimport java.util.concurrent.atomic.AtomicReference;")
                         .replace("    private Object kexFuture = new Object();",
                                  "    private Object kexFuture = new Object();\n"
                                  "    private Optional<Object> opt = Optional.of(new Object());")
                         .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN")); opt.ifPresent(y -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert TWO_CARRIERS_ONE_LINE.count("opt.ifPresent(") == 2

#: a carrier whose body is on the next line, and one whose call is a chain split over two: both are ordinary Java
#: formatting, and pairing by line number left the dropped body out of the refusal entirely.
BODY_SPLIT_OVER_LINES = INLINE_BODY_BEFORE.replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""",
                                                   """        opt.ifPresent(
            x -> kexState.compareAndSet("DONE", "RUN"));""")
CHAINED_BODY_BEFORE = INLINE_BODY_BEFORE.replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""",
                                                 """        opt
            .ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""")
assert "opt.ifPresent(\n            x ->" in BODY_SPLIT_OVER_LINES
assert "opt\n            .ifPresent(x ->" in CHAINED_BODY_BEFORE

#: the carrier the publisher calls *after* the registration: a call at line 35 cannot run its argument before a
#: registration at line 32, so the clause may not tell the reader it may run before it. The call is chained so the
#: ext arity join misses and the after leg still has an unplaced body to place.
CARRIER_AFTER_THE_REGISTRATION = INLINE_BODY_BEFORE.replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
        opt
            .ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""")
assert (CARRIER_AFTER_THE_REGISTRATION.index("addListener")
        < CARRIER_AFTER_THE_REGISTRATION.index(".ifPresent"))

#: the body handed over in a **callee** of the publisher: the walk from the publisher is what reaches it, so a
#: refusal that reads the publisher's own table alone leaves it out. The call is chained so the ext arity join misses
#: (a same-line pinned call would place now); the call's text reads the same.
BODY_IN_A_CALLEE = (INLINE_BODY_BEFORE
                    .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        negotiate();
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""")
                    .replace("    protected void performKexNegotiation()", """    private void negotiate() {
        opt
            .ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
    }

    protected void performKexNegotiation()"""))
assert "negotiate();" in BODY_IN_A_CALLEE and ".ifPresent(x -> kexState.compareAndSet" in BODY_IN_A_CALLEE

#: the body handed over writes nothing but a field's construction: the lambda builds a ``Holder`` and the write is the
#: holder's constructor's, which is the starting value of a field and publishes nothing — the same filter the
#: publisher's own region gets. The call is chained so the ext arity join misses and the body stays unplaced.
BODY_THAT_ONLY_CONSTRUCTS = (INLINE_BODY_BEFORE
                             .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""",
                                      """        opt
            .ifPresent(x -> new Holder());""")
                             .replace("    public void exceptionCaught", """    static final class Holder {
        private Object held;

        Holder() {
            held = new Object();
        }
    }

    public void exceptionCaught"""))
assert ".ifPresent(x -> new Holder());" in BODY_THAT_ONLY_CONSTRUCTS

#: the text of that carrier as a refusal quotes it: longer than the 50 characters it prints, so it is cut at a
#: boundary and marked as cut
INLINE_CALL_QUOTE = """'opt.ifPresent(x -> kexState.compareAndSet("DONE",' (the call's text cut at 50 characters)"""

#: calls nesting around one body, each able to take it: ``opt.ifPresent(wrap(x -> W))`` hands the lambda to ``wrap``
#: and only ``wrap``'s result to ``ifPresent``. The place in the source is inside both calls' spans, so the pairing
#: must take the **innermost** one; taking the outermost names ``opt.ifPresent(..)``, the call that was handed
#: ``wrap``'s result rather than the body. A row that flips ``>`` to ``<`` in the span test survives every other
#: fixture, because no other fixture has a call inside a call.
BODY_HANDED_TO_AN_INNER_CALL = (INLINE_BODY_BEFORE
                                .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""",
                                         """        opt.ifPresent(wrap(x -> kexState.set(null)));""")
                                .replace("    protected void performKexNegotiation()", """    private Object wrap(Object o) {
        return o;
    }

    protected void performKexNegotiation()"""))
assert "opt.ifPresent(wrap(x -> kexState.set(null)))" in BODY_HANDED_TO_AN_INNER_CALL
assert "private Object wrap(Object o)" in BODY_HANDED_TO_AN_INNER_CALL

#: the same nesting the other way round: ``noop(opt.map(x -> W))`` hands the body to ``opt.map`` and its result to
#: ``noop``. The innermost call is ``opt.map``; the outermost is ``noop``, which was handed nothing of the publisher's
#: writing. Both shapes are needed: one has a project call inside a library call, the other a library call inside a
#: project call, so a pairing that reads only one kind of row as a call cannot pass both by accident.
BODY_HANDED_TO_A_CHAINED_CALL = (INLINE_BODY_BEFORE
                                 .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));""",
                                          """        noop(opt.map(x -> kexState.set(null)));""")
                                 .replace("    protected void performKexNegotiation()", """    private void noop(Object o) {
    }

    protected void performKexNegotiation()"""))
assert "noop(opt.map(x -> kexState.set(null)))" in BODY_HANDED_TO_A_CHAINED_CALL
assert "private void noop(Object o)" in BODY_HANDED_TO_A_CHAINED_CALL

#: a declaration inside a **block comment** before the registration: ``_code_only`` blanks it, so it shadows nothing
#: and the publisher that only registers passes. Read as code it declares ``kexFuture``, the registration's own read
#: is taken for the spin's, and a tree that does nothing beside the registration is refused.
BLOCK_COMMENT_RECEIVER_DECLARATION = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        /* Object kexFuture = null; */
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert "/* Object kexFuture = null; */" in BLOCK_COMMENT_RECEIVER_DECLARATION

#: a **string** whose escaped quote would end it for a reader that does not skip the escape: the declaration text is
#: inside the literal, and a scanner that stops at ``\\"`` reads it as code, shadows the receiver and refuses a tree
#: that passes.
ESCAPED_QUOTE_RECEIVER_DECLARATION = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        String note = "a \\" Object kexFuture = null;";
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }""")
assert 'String note = "a \\" Object kexFuture = null;"' in ESCAPED_QUOTE_RECEIVER_DECLARATION

#: a **lambda parameter** of the receiver's name shadows the field inside the lambda, exactly as a local does. The
#: parameter is declared on the line above; the registration and the spin on ``this.kexFuture`` share the next line, so
#: with the parameter read as a shadow no row there is the registration's and the spin is refused, and without it the
#: one read row on the line is taken for the registration's own and the spin is swallowed.
LAMBDA_PARAMETER_RECEIVER = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        java.util.function.Consumer<Object> remember = kexFuture -> { };
        kexFuture.addListener(f -> performKexNegotiation()); while (this.kexFuture == null) { }
    }""")
assert "kexFuture -> { };" in LAMBDA_PARAMETER_RECEIVER

#: the carrier **on the registration's own line**: its call's line equals the registration's line, so "after the
#: registration" (`>` in ``_handed_clause``) is false and the clause may not tell the reader it is after. A `>=`
#: prints a placement the facts do not make: the two statements are on one line, with no order between them. The
#: carrier is ``kexFuture.execute``, unplaced — a same-line pinned call would place now, and only a one-line call
#: keeps the shape.
CARRIER_ON_THE_REGISTRATION_LINE = (INLINE_BODY_BEFORE
                                    .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        kexFuture.execute(() -> kexState.set(null)); kexFuture.addListener(f -> performKexNegotiation());"""))
assert "kexFuture.execute(() -> kexState.set(null)); kexFuture.addListener" in CARRIER_ON_THE_REGISTRATION_LINE

#: the carrier handed over inside a **callee declared below the registration**: the body's line is the callee's, not
#: the publisher's, and a line in another function means nothing against the registration's line. Dropping the
#: ``not h.get("callee")`` guard reads that line as the publisher's and tells a reader the body runs after the
#: registration, which nothing here says. The call is chained so the ext arity join misses and the body stays unplaced.
CARRIER_IN_A_CALLEE_BELOW = (INLINE_BODY_BEFORE
                             .replace("""        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", """        kexFuture.addListener(f -> performKexNegotiation());
        negotiate();
    }

    private void negotiate() {
        opt
            .ifPresent(x -> kexState.set(null));"""))
assert "negotiate();" in CARRIER_IN_A_CALLEE_BELOW
assert CARRIER_IN_A_CALLEE_BELOW.index("addListener") < CARRIER_IN_A_CALLEE_BELOW.index(".ifPresent")

#: the registration is the tree's own method: ``addListener`` is a project function that publishes and *then* installs
#: the listener, so its body is the installation. The registration's own call row is out of the publisher's region
#: whatever it resolves to, and the write inside it lands on the registration's own line — which is not before the
#: registration either — so the tree is refused. No verdict can tell the row clause from the same-line rule apart:
#: both refuse, and the clause is what keeps the registrar's write out of the sentence. That sentence is what the
#: fixture pins, since nothing else can.
PROJECT_REGISTRAR = SESSION.replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        addListener(f -> {
            performKexNegotiation();
        });
    }""").replace("    public void exceptionCaught", """    protected void addListener(Object listener) {
        kexState.compareAndSet("DONE", "RUN");
        kexFuture.addListener(listener);
    }

    public void exceptionCaught""")
assert "        addListener(f -> {" in PROJECT_REGISTRAR
assert "protected void addListener(Object listener)" in PROJECT_REGISTRAR
assert PROJECT_REGISTRAR.count("kexState.compareAndSet") == 1, "the publisher's own write is still in the fixture"


def _obligations(root, actors=ACTORS):
    return {o.id: o for o in facts_mod.read(root, actors, sink_line=sink_line(root))}


def test_a_write_reached_only_through_the_registration_is_not_a_publication(tmp_path):
    """F1, the fail-open half: the listener target writes the state the guard validates.

    The writer is declared above the publisher, so its line is textually before the registration, and the old check
    counted that as a publication — on a tree whose publisher publishes nothing. Declared below, the same body was
    refused. Both are refused now, for one reason: the publisher reaches the write through the registration, and a
    path through the registration is not a call it makes before the window opens.

    No single row flips this tree: its listener's writes land in the stop set either way, so the rows that pin
    the placement and the same-line rule are measured against the fixtures that can tell those apart."""
    for name, source in (("above", LISTENER_PUBLISHES_THE_STATE), ("below", WRITER_BELOW_PUBLISHES)):
        got = _obligations(tree(tmp_path / name, source))["publish-before-assign"]
        assert got.passed is False, (name, got.evidence)
        assert "the callback its registration" in got.missing, (name, got.missing)
        assert "performKexNegotiation" in got.missing, (name, got.missing)


def test_a_call_before_the_registration_publishes_whatever_the_order_in_the_file(tmp_path):
    """F1, the false refusal: a helper declared *below* the publisher and called before the registration.

    The write happens before the window opens and only its declaration comes later. Both orders pass, because the
    line that counts is the publisher's call and not the callee's declaration."""
    for name, source in (("above", HELPER_ABOVE_CALLED_BEFORE), ("below", HELPER_BELOW_CALLED_BEFORE)):
        got = _obligations(tree(tmp_path / name, source))["publish-before-assign"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert "publishRunState" in got.evidence, (name, got.evidence)
        assert "which doKexNegotiation calls at line" in got.evidence, (name, got.evidence)


def test_a_helper_declared_above_and_called_after_the_registration_publishes_nothing(tmp_path):
    """F1 again, one call later: the declaration is above the registration and the call is after it.

    This is the shape that says the check reads a call and not a file order: the same helper, the same declaration,
    and the call moved past the registration is not a publication before it."""
    got = _obligations(tree(tmp_path, HELPER_ABOVE_CALLED_AFTER))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "every one of those writes is after the registration at line" in got.missing, got.missing
    assert "publishRunState, which it calls at line" in got.missing, got.missing


def test_the_field_the_fault_line_reads_is_never_its_own_publication(tmp_path):
    """The raced-field exclusion, on its own: the publisher writes ``kex`` before the registration.

    The sink's region does read that field, which is all the old check asked, so this tree passed. The assignment to
    the field the fault line reads *is* the window; it cannot also be the state published before it."""
    got = _obligations(tree(tmp_path, RACED_FIELD_PUBLISHED))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the field the fault line reads" in got.missing, got.missing
    assert "the assignment is the window itself" in got.missing, got.missing


def test_a_state_nothing_on_the_path_reads_is_not_published(tmp_path):
    """The guard-read clause on its own: a write before the registration that nothing on the path reads.

    ``kexAttempts`` is written before the registration and read by no function between the entry and the use, so it
    is not the precondition the reader validates. A check that accepted any write would pass this tree."""
    got = _obligations(tree(tmp_path, UNREAD_STATE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "kexAttempts is written before the registration, but nothing on the path" in got.missing, got.missing


def test_a_read_after_the_use_is_not_the_guard(tmp_path):
    """The line test inside the sink's own body: the state is read, but below the fault line.

    The read cannot guard a use that has already happened, and the old region-wide reading (which this section's
    predecessor replaced with "before the use") accepted it."""
    got = _obligations(tree(tmp_path, READ_AFTER_THE_USE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "reads it before the fault line" in got.missing, got.missing


def test_a_field_initialiser_is_not_a_publication(tmp_path):
    """The construction filter: the publisher is the constructor, so its own writes are field initialisers.

    ``kexState`` is written at line 6 — by the initialiser, before the constructor body registers the listener — and
    the guard reads it. It is not a publication: no code ran to publish it, it is the field's starting value. The
    tree publishes nothing, and is refused."""
    got = _obligations(tree(tmp_path, CONSTRUCTION_ONLY), CONSTRUCTOR_ACTORS)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "kexState" not in got.missing, got.missing


def test_a_caller_that_reads_the_state_after_its_call_is_not_the_guard(tmp_path):
    """F2's bite: "read before the use" asked of the caller's own line.

    The sink runs no guard, so the only read of ``kexState`` on the path is the caller's — after ``decode()``
    returns it, in one fixture, and before the call in the other. The old check accepted both and said of the first
    that the caller "reads it before the fault line", which was false."""
    after = _obligations(tree(tmp_path / "after", CALLER_READ_AFTER_THE_CALL))["publish-before-assign"]
    assert after.passed is False, after.evidence
    assert "nothing on the path to handleKexMessage reads it before the fault line" in after.missing, after.missing

    before = _obligations(tree(tmp_path / "before", CALLER_READ_BEFORE_THE_CALL))["publish-before-assign"]
    assert before.passed is True, (before.evidence, before.missing)
    assert "messageReceived" in before.evidence, before.evidence


def test_a_caller_read_on_its_own_call_line_is_not_the_guard(tmp_path):
    """M3: the caller-read boundary at the call it is compared against, not merely below it.

    ``decode(); String seen = kexState.get();`` and ``decode(kexState.get() == null)`` both read the state on the
    line of the caller's own call toward the sink, and neither can guard a call that has not returned. The check
    reads "before that call" as a strictly earlier line, so both are refused. The fixture above reads on a *later*
    line, which is refused by a ``<`` and by a ``<=`` alike and so could not tell the two apart: this is the fixture
    that can, and ``THE_CALLER_READ_ON_THE_CALL_LINE_COUNTED`` is the row that widens ``<`` to ``<=`` on it."""
    for name, source in (("after the call", CALLER_READ_ON_THE_CALL_LINE),
                         ("in the call's argument", CALLER_READ_IN_THE_CALL_ARGUMENT)):
        got = _obligations(tree(tmp_path / name.replace(" ", "-"), source))["publish-before-assign"]
        assert got.passed is False, (name, got.evidence)
        assert "nothing on the path to handleKexMessage reads it before the fault line" in got.missing, \
            (name, got.missing)


def test_a_spin_wait_after_the_registration_is_not_shown_not_to_wait(tmp_path):
    """F4: the wait that is not a call. A loop on the raced field makes no call at all.

    ``while (kex == null) {}`` after the registration reads the field on every turn, which the facts see as an
    access on a later line than the registration — work the extractor cannot classify as waiting or not. It is
    refused, with that reason, rather than passed for having made no call."""
    got = _obligations(tree(tmp_path, SPIN_AFTER_REGISTRATION))
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert "then works on kex (read) at line" in got["async-transport"].evidence, got["async-transport"].evidence
    assert "the facts cannot say whether it waits" in got["async-transport"].missing, got["async-transport"].missing
    # the publication is still what it was: this tree publishes RUN before registering
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].evidence


def test_a_publisher_that_calls_the_writer_before_the_registration_publishes(tmp_path):
    """The shape the reading keeps passing, pinned: the publisher calls the writer on its own line first.

    The write of ``kexState`` happens on the publisher's thread, before the registration returns, and the guard
    validates it — so the obligation passes, and the sentence names the publisher's own call rather than the writer's
    declaration. A reading that excluded the writer wholesale (the alternative this section rejects) refuses this
    tree; ``THE_WRITER_EXCLUDED_OUTRIGHT`` is the row that measures it.

    Both registration forms answer the same, which is the decision this test pins: with a lambda the writer is only a
    body the registration installs, and with ``addListener(this::writer)`` it *is* the registration's target. What
    changes between the forms is what runs after the registration; what the publisher did before it is the same
    statement in both, and the facts count it the same way."""
    for name, source in (("lambda", CALLS_WRITER_THEN_LAMBDA),
                         ("method reference", CALLS_WRITER_THEN_METHOD_REFERENCE)):
        got = _obligations(tree(tmp_path / name, source))["publish-before-assign"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert "kexState is written in performKexNegotiation" in got.evidence, (name, got.evidence)
        assert "which doKexNegotiation calls at line" in got.evidence, (name, got.evidence)


def test_a_method_reference_on_its_own_installs_the_writer_and_publishes_nothing(tmp_path):
    """The other half of the same decision: the writer is the registration's own target and nothing calls it.

    One call to the writer in the publisher, and it is the registration. The write therefore happens when the future
    completes, after the window opened, and the refusal's sentence — "every one of those writes is after the
    registration" — is true here. It was false while a synchronous call was excluded for a method-reference
    registration and counted for a lambda."""
    got = _obligations(tree(tmp_path, METHOD_REFERENCE_ONLY))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the callback its registration" in got.missing, got.missing
    assert "every one of those writes is after the registration" in got.missing, got.missing


def test_an_access_on_the_registration_line_is_after_it(tmp_path):
    """The same-line spin: the registration and the loop are one line, so a strictly greater line misses it.

    ``kexFuture.addListener(f -> performKexNegotiation()); while (kex == null) { }`` is one line of Java and one line
    in the facts: the read of ``kex`` carries the registration's own line. It is work on a state at the registration,
    not before it, and it is refused — where a strictly greater test passed with "touches no state after it". The
    registration's own read of ``kexFuture`` is on that line too, and does not count: that access is the
    registration."""
    root = tree(tmp_path, SPIN_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = _obligations(root)
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert f"then works on kex (read) at line {registration}" in got["async-transport"].evidence, \
        (registration, got["async-transport"].evidence)
    # the other access written on that line is the registration's own read of its receiver, and the refusal does not
    # name it: that access is the registration, not work the publisher does beside it
    assert "kexFuture (read)" not in got["async-transport"].evidence, got["async-transport"].evidence


def test_a_guard_three_calls_below_the_sink_body_is_read_and_a_fourth_is_not(tmp_path):
    """L2: the bound the sentence states, measured at both of its edges.

    The sink's body calls ``probe1`` at a line above the fault line, and the chain runs on. ``_region(probe1,
    depth=2)`` holds ``probe1``, ``probe2`` and ``probe3``: the function the body calls and two calls below it — three
    functions — so a guard read in any of the three is the guard the obligation wants, and a read in ``probe4`` is not
    reached and the tree is refused. The sentence said "two calls below the sink's body at most", which is true of the
    three and reads as the two, and no test fixed either number: narrowing the bound to one call loses ``probe2`` and
    ``probe3``, widening it to three reaches ``probe4``, and this is the one fixture pair that sees both."""
    for depth in (1, 2, 3):
        got = _obligations(tree(tmp_path / f"probe{depth}", guard_chain(depth)))["publish-before-assign"]
        assert got.passed is True, (depth, got.evidence, got.missing)
        assert f"and probe{depth} on the path to handleKexMessage reads it" in got.evidence, (depth, got.evidence)
    fourth = _obligations(tree(tmp_path / "probe4", guard_chain(4)))["publish-before-assign"]
    assert fourth.passed is False, (fourth.evidence, fourth.missing)
    assert "nothing on the path to handleKexMessage reads it before the fault line" in fourth.missing, fourth.missing


def test_a_raced_write_on_the_registration_line_is_not_placed_before_it(tmp_path):
    """L3: the same-line write of the field the fault line reads, refused with the sentence that decides it.

    ``kex = new Object(); kexFuture.addListener(..)`` on one line writes the raced field on the registration's own
    line. The verdict is a refusal either way, so the sentence is the observable: counting the registration's line as
    *before* it prints "the only state doKexNegotiation's region writes before the registration is kex", which places
    a write M2 decided these facts cannot place. The shipped reading keeps it out of ``before`` and the refusal says
    the line has no order against the registration. ``THE_RACED_WRITE_ON_THE_LINE_PLACED_BEFORE`` widens that ``<``
    to ``<=`` and this assertion is what fails."""
    root = tree(tmp_path, WRITE_THE_RACED_FIELD_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> {")
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert f"kex in doKexNegotiation at line {registration}, on the registration's own line" in got.missing, \
        got.missing
    assert "no order" in got.missing, got.missing
    # not placed before it: the sentence that would say so is the one this pins against
    assert "writes before the registration is" not in got.missing, got.missing
    assert "not a state published before it" not in got.missing, got.missing


def test_a_write_on_the_registration_line_is_not_counted_before_it(tmp_path):
    """M2: the write on the registration's own line, decided closed rather than claimed before.

    The publisher's publication and the registration are one line, so the write's line *is* the registration's line,
    and the facts carry no column to say which of the two runs first. The earlier reading counted it as "at or
    before" and its docstring said the write was "made before the registration executes on that line" — which these
    facts do not know, and which is a fail-open read the other way round: ``addListener(..); kexState.set(..)`` on one
    line is a publication *after* the registration. It is refused now, by name: the refusal says the write sits on
    the registration's own line with no order against it. ``THE_SAME_LINE_PUBLISH_COUNTED`` is the row that opens it
    again."""
    root = tree(tmp_path, PUBLISH_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> {")
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert f"kexState in doKexNegotiation at line {registration}, on the registration's own line" in got.missing, \
        got.missing
    assert "no order" in got.missing, got.missing
    # and it is that refusal and not the "after the registration" one, whose sentence would place the write on the far
    # side of a line it shares: the two branches are chosen by ``ln == listener_line``, and this is what tells them
    assert "every one of those writes is after the registration" not in got.missing, got.missing


def test_a_write_two_calls_deep_says_which_call_its_line_is(tmp_path):
    """The evidence sentence: for a callee two calls deep, the line is the publisher's call to the intermediate.

    ``doKexNegotiation`` calls ``outer``, which calls ``publishRunState``, which writes. The write is placed at line of
    the publisher's call to ``outer`` — right for the decision, and a sentence calling that line a call to the writer
    would name the wrong function. So the sentence names the call the line belongs to."""
    got = _obligations(tree(tmp_path, HELPER_TWO_CALLS_DEEP))["publish-before-assign"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "kexState is written in publishRunState" in got.evidence, got.evidence
    assert "which doKexNegotiation reaches through outer at line" in got.evidence, got.evidence
    assert "which doKexNegotiation calls at line" not in got.evidence, got.evidence


def test_a_body_handed_to_another_call_is_not_a_publication(tmp_path):
    """M1, the fail-open: the only publication is inside a body some other call runs.

    ``kexFuture.execute(() -> { kexState.compareAndSet(..) })``, ``kexFuture.execute(this::publishRunState)``, a
    second listener registered before the real one, and an earlier ``whenComplete`` all hand the write to a call
    whose timing these facts do not record: a real executor, ``runAsync`` or event loop runs the body after the
    registration returned, so the write lands after the window opened. All four passed here, with the evidence
    saying ``kexState is written in doKexNegotiation$lambda@31:27, which doKexNegotiation calls at line 31``. A body
    handed over as an argument is not a call the publisher makes, so none of them publishes.

    The cost is measured beside it: a helper the publisher *calls* on its own line before the registration
    (``CALL_HELPER_THEN_REGISTER``) still passes, which is the inline work this reading keeps; what it refuses is a
    helper that runs the argument *it was handed*, whose body the facts cannot see into.

    And the cost is told in the refusal, which is the rest of this test. None of these four is a recognised hand-off
    — ``kexFuture`` is a plain ``Object``, so neither ``execute`` nor ``addListener`` on it resolves to an executor or
    a start — so the facts place none of them, and the sentence says exactly that: it names the body it dropped and
    the call it was handed to, and says these facts record no hand-off for it. ``opt.ifPresent(x -> kexState.cas(..))``
    is the same shape from the other side: it runs its body on the spot, before the registration, so that tree really
    has published — and the pinned ext row places it now, so it passes with the placement sentence below. The deferred
    bodies — a pool, a thread, ``runAsync`` — are the other
    column of the same table, and they are told apart now
    (``test_a_deferred_body_and_a_body_nothing_places_read_differently``); the verdict does not move either way."""
    # one read of the facts per tree, and the executor tree's answer kept rather than read again below
    fixtures = (("executor lambda", DEFERRED_BODY_BEFORE),
                ("executor method reference", DEFERRED_METHOD_REFERENCE_BEFORE),
                ("an earlier listener", EARLIER_LISTENER_BEFORE),
                ("an earlier whenComplete", EARLIER_WHEN_COMPLETE_BEFORE))
    refused = {name: _obligations(tree(tmp_path / name.replace(" ", "-"), source))["publish-before-assign"]
               for name, source in fixtures}
    for name, got in refused.items():
        assert got.passed is False, (name, got.evidence)
        assert "nothing is published before the registration" in got.missing, (name, got.missing)
        assert "the callback its registration" in got.missing, (name, got.missing)
        # the body it dropped is named, and the sentence says these facts record no hand-off for the call
        assert "the write of a body handed to" in got.missing, (name, got.missing)
        assert "these facts record no hand-off for that call" in got.missing, (name, got.missing)

    # the inline carrier: the same write, the call that runs its argument on the spot. Placed by the pinned ext
    # row, so this tree passes with the placement sentence naming the carrier, the line and the body.
    inline = _obligations(tree(tmp_path / "inline", INLINE_BODY_BEFORE))["publish-before-assign"]
    assert inline.passed is True, inline.evidence
    assert ("kexState is written in doKexNegotiation$lambda@33:23, "
            "which doKexNegotiation reaches through ifPresent at line 33, "
            "with the body at line 33 placed at Optional.ifPresent line 33, "
            "before the listener registration at line 34") in inline.evidence, inline.evidence
    # and the deferred body of the same table is *not* read as one of these: it names its own call and stays
    # refused, while the inline carrier above passes
    deferred = refused["executor lambda"]
    assert deferred.passed is False and inline.passed is True
    assert "kexFuture.execute" in deferred.missing, deferred.missing
    assert "deferred" not in deferred.missing, deferred.missing


#: the ``orElseGet`` row: absent, the call returns the supplier's result, produced on the spot — so the write
#: before the registration is published and the obligation passes with the placement sentence.
ORELSEGET_BODY_BEFORE = INLINE_BODY_BEFORE.replace(
    '        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));',
    '        opt.orElseGet(() -> { kexState.compareAndSet("DONE", "RUN"); return null; });')
assert "opt.orElseGet(() -> {" in ORELSEGET_BODY_BEFORE

#: the ``orElseThrow`` row: absent, the call throws the supplier's exception, produced on the spot.
ORELSETHROW_BODY_BEFORE = INLINE_BODY_BEFORE.replace(
    '        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));',
    '        opt.orElseThrow(() -> { kexState.compareAndSet("DONE", "RUN"); '
    'return new IllegalStateException("empty"); });')
assert "opt.orElseThrow(() -> {" in ORELSETHROW_BODY_BEFORE

#: the ``ifPresent`` row with a method reference: the rule binds bodies, not lambda spellings.
IFPRESENT_METHOD_REFERENCE_BEFORE = (INLINE_BODY_BEFORE
                                     .replace("    public void exceptionCaught",
                                              HELPER + "    public void exceptionCaught")
                                     .replace('        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));',
                                              "        opt.ifPresent(this::publishRunState);"))
assert "opt.ifPresent(this::publishRunState);" in IFPRESENT_METHOD_REFERENCE_BEFORE

#: the no-arg ``orElseThrow()`` overload beside an unrelated write: no body is handed over, so no pair and no
#: entry — the row's arity gate separates the overloads.
ORELSETHROW_NOARG_BESIDE_A_WRITE = INLINE_BODY_BEFORE.replace(
    '        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));\n'
    "        kexFuture.addListener(f -> {\n"
    "            performKexNegotiation();\n"
    "        });",
    "        opt.orElseThrow();\n"
    "        kexFuture.addListener(f -> {\n"
    "            performKexNegotiation();\n"
    "        });\n"
    '        kexState.set("RUN");')
assert "opt.orElseThrow();" in ORELSETHROW_NOARG_BESIDE_A_WRITE

#: the same-name call on another ``Optional`` shape: the row pins (``rtype``, ``method``), not the method name.
OPTIONALINT_BODY_BEFORE = (SESSION
                           .replace("import java.util.concurrent.atomic.AtomicReference;",
                                    "import java.util.OptionalInt;\n"
                                    "import java.util.concurrent.atomic.AtomicReference;")
                           .replace("    private Object kexFuture = new Object();",
                                    "    private Object kexFuture = new Object();\n"
                                    "    private OptionalInt optInt = OptionalInt.of(1);")
                           .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        optInt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "optInt.ifPresent(x -> kexState.compareAndSet" in OPTIONALINT_BODY_BEFORE

#: a parallel-capable iteration: sequential and parallel are indistinguishable in the rows, and parallel is
#: deferral — excluded, not deferred.
FOREACH_BODY_BEFORE = (SESSION
                       .replace("    private Object kexFuture = new Object();",
                                "    private Object kexFuture = new Object();\n"
                                "    private java.util.stream.Stream<Object> stream =\n"
                                "        java.util.stream.Stream.of(new Object());")
                       .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        stream.forEach(x -> kexState.compareAndSet("DONE", "RUN"));
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "stream.forEach(x -> kexState.compareAndSet" in FOREACH_BODY_BEFORE

#: an async library combinator: deferral-shaped by contract, refused with the no-hand-off clause.
THENAPPLY_BODY_BEFORE = (SESSION
                         .replace("import java.util.concurrent.atomic.AtomicReference;",
                                  "import java.util.concurrent.CompletableFuture;\n"
                                  "import java.util.concurrent.atomic.AtomicReference;")
                         .replace("    private Object kexFuture = new Object();",
                                  "    private Object kexFuture = new Object();\n"
                                  "    private CompletableFuture<Object> future = new CompletableFuture<>();")
                         .replace(PUBLISHER, """    public void doKexNegotiation() throws Exception {
        future.thenApply(x -> { kexState.compareAndSet("DONE", "RUN"); return null; });
        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
    }"""))
assert "future.thenApply(x -> {" in THENAPPLY_BODY_BEFORE

#: the two-body carrier: a write in each body, and no rule splits one knowledge row across two bodies.
IFPRESENTORELSE_BODIES_BEFORE = INLINE_BODY_BEFORE.replace(
    '        opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"));',
    '        opt.ifPresentOrElse(x -> kexState.compareAndSet("DONE", "RUN"), () -> kexState.set("EMPTY"));')
assert "opt.ifPresentOrElse(x -> " in IFPRESENTORELSE_BODIES_BEFORE

#: a project class with an ``ifPresent``-shaped method invoking its ``Consumer``: ``status`` routes it down the
#: project proof, never the ext table.
WIDGET_SVC = """package {pkg};
import java.util.function.Consumer;
public class Widget {
    public void ifPresent(Consumer<Object> action) {
        action.accept(new Object());
    }
}
"""


def test_an_orelseget_carrier_invoked_inline_is_published(tmp_path):
    """Tails A1: the ``orElseGet`` row places its supplier body — the obligation passes with the placement sentence."""
    got = _obligations(tree(tmp_path, ORELSEGET_BODY_BEFORE))["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through orElseGet at line 33, "
            "with the body at line 33 placed at Optional.orElseGet line 33, "
            "before the listener registration at line 34") in got.evidence, got.evidence


def test_an_orelsethrow_carrier_invoked_inline_is_published(tmp_path):
    """Tails A1: the ``orElseThrow`` row places its supplier body — once per row."""
    got = _obligations(tree(tmp_path, ORELSETHROW_BODY_BEFORE))["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through orElseThrow at line 33, "
            "with the body at line 33 placed at Optional.orElseThrow line 33, "
            "before the listener registration at line 34") in got.evidence, got.evidence


def test_an_ifpresent_method_reference_is_placed_like_a_lambda(tmp_path):
    """Tails A1: the ``ifPresent`` row with a method reference — the rule binds bodies, not lambda spellings."""
    got = _obligations(tree(tmp_path, IFPRESENT_METHOD_REFERENCE_BEFORE))["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in publishRunState, "
            "which doKexNegotiation reaches through ifPresent at line 33, "
            "with the body publishRunState placed at Optional.ifPresent line 33, "
            "before the listener registration at line 34") in got.evidence, got.evidence


def test_the_ifpresent_placement_entry_carries_the_row_shape(tmp_path):
    """Tails A1: direct ``placed_bodies()`` read-back — the carrier qualified, ``dispatch`` empty, ``sam``/``type``
    from the row."""
    from deixon_engine.facts import raw as raw_mod
    from deixon_engine.index.java import extract
    root = tree(tmp_path, INLINE_BODY_BEFORE)
    assert raw_mod._Raw(extract(root), root).placed_bodies() == [{
        "function": "fx.KexSession.doKexNegotiation", "line": 33,
        "body": "fx.KexSession.doKexNegotiation$lambda@33:23", "carrier_line": 33,
        "carrier": "java.util.Optional.ifPresent", "dispatch": [],
        "sam": "accept", "type": "java.util.function.Consumer"}]


def test_the_no_arg_orelsethrow_pairs_no_body(tmp_path):
    """Tails A1: the no-arg ``orElseThrow()`` overload beside an unrelated write — no body is handed over, so the
    row's arity gate never fires and the tree is refused exactly as today."""
    got = _obligations(tree(tmp_path, ORELSETHROW_NOARG_BESIDE_A_WRITE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the window opens" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_project_ifpresent_shaped_carrier_places_by_the_project_proof(tmp_path):
    """Tails A1: a project ``Widget.ifPresent`` invoking its ``Consumer`` — ``status`` routes it down the project
    proof, with today's project sentence, never the ext table."""
    body = ("        Widget widget = new Widget();\n"
            '        widget.ifPresent(x -> kexState.set("RUN"));\n' + REGISTER)
    root = ftree(tmp_path, {"KexSession.java": _handed_session(body), "Widget.java": WIDGET_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through ifPresent at line 36, "
            "with the body at line 36 placed at Widget.ifPresent line 36, "
            "before the listener registration at line 37") in got.evidence, got.evidence


def test_an_optionalint_ifpresent_places_nothing(tmp_path):
    """Tails A1: ``OptionalInt.ifPresent`` — the row pins (``rtype``, ``method``), not the method name."""
    got = _obligations(tree(tmp_path, OPTIONALINT_BODY_BEFORE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "optInt.ifPresent" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_stream_foreach_places_nothing(tmp_path):
    """Tails A1: ``stream.forEach`` — parallel-indistinguishable, refused as today."""
    got = _obligations(tree(tmp_path, FOREACH_BODY_BEFORE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "stream.forEach" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_thenapply_places_nothing(tmp_path):
    """Tails A1: ``future.thenApply`` — deferral-shaped, refused as today."""
    got = _obligations(tree(tmp_path, THENAPPLY_BODY_BEFORE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "future.thenApply" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_an_ifpresentorelse_places_nothing(tmp_path):
    """Tails A1: ``ifPresentOrElse`` with writes in both bodies — two bodies, no rule; any placement flips the
    verdict, so the verdict is the assertion."""
    got = _obligations(tree(tmp_path, IFPRESENTORELSE_BODIES_BEFORE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "opt.ifPresentOrElse" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_an_ext_call_split_across_lines_places_nothing(tmp_path):
    """Tails A1: a pinned-name ext call split so the join finds no entry — the call's line is the chain's first,
    the name's line is not, so the arity join misses and fails closed."""
    from deixon_engine.facts import raw as raw_mod
    from deixon_engine.index.java import extract
    root = tree(tmp_path, CHAINED_BODY_BEFORE)
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert raw_mod._Raw(extract(root), root).placed_bodies() == []


def test_two_ext_carriers_on_one_line_place_nothing(tmp_path):
    """Tails A1: two pinned-name ext calls on one line — the join finds two entries for one call, ambiguous, so
    both fail closed."""
    from deixon_engine.facts import raw as raw_mod
    from deixon_engine.index.java import extract
    root = tree(tmp_path, TWO_CARRIERS_ONE_LINE)
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing.count("these facts record no hand-off for that call") == 2, got.missing
    assert raw_mod._Raw(extract(root), root).placed_bodies() == []


def test_the_pinned_ext_rows_name_no_callback_or_fill_shape():
    """Tails A1 §10: no pinned carrier appears in ``CALLBACK_TYPES`` or the extractor's ``FILLS``."""
    from deixon_engine.facts.raw import CALLBACK_TYPES, PINNED_EXT_CARRIERS
    for rtype, _method in PINNED_EXT_CARRIERS:
        assert not any(rtype == k or (k.endswith(".") and rtype.startswith(k))
                       for k in CALLBACK_TYPES), rtype
    root = Path(__file__).resolve().parent.parent
    walker = (root / "extractors" / "java" / "src" / "main" / "java"
              / "dev" / "deixon" / "extract" / "Walker.java").read_text(encoding="utf-8")
    fills = walker.split("Map.Entry<Set<String>, Integer>> FILLS = Map.of(")[1].split("));")[0]
    assert '"getChars"' in fills and '"arraycopy"' in fills, "the FILLS block moved; re-aim this read"
    for _rtype, method in PINNED_EXT_CARRIERS:
        assert f'"{method}"' not in fills, method


def test_the_body_is_paired_with_its_own_call_not_with_its_line(tmp_path):
    """M1, the pairing: a call beside the registration on its line, a body handed through another call, two carriers.

    The review measured three false sentences on one clause. ``noop(); kexFuture.addListener(f -> ...)`` was refused
    with "the write of a body handed to ``'noop()'``" — a call that was handed nothing, while the body belonged to the
    registration, whose callback the refusal names anyway. Pairing an argument with a call by line number alone did
    that: every call row on the line was matched against every argument row on it. The pairing is by source span now
    (``_pairs_with_their_call``): the call whose own text holds the body's place, innermost where calls nest, and a
    body the registration installs is not another call's body at all.
    """
    # a call beside the registration: named for nothing, and no dropped body to name at all
    beside = _obligations(tree(tmp_path / "beside", CALL_BESIDE_THE_REGISTRATION))["publish-before-assign"]
    assert beside.passed is False, beside.evidence
    assert "noop()" not in beside.missing, beside.missing
    assert "a body handed to" not in beside.missing, beside.missing

    # the body handed over *through* ``wrap``: it is the registration's own callback, so it is not a dropped body —
    # naming ``wrap(..)`` for it is the same false sentence from the other side
    through = _obligations(tree(tmp_path / "through", BODY_THROUGH_ANOTHER_CALL))["publish-before-assign"]
    assert through.passed is False, through.evidence
    assert "a body handed to" not in through.missing, through.missing
    assert "wrap(" not in through.missing, through.missing

    # two carriers on one line: one clause each, each naming its own call — not the cross product of two calls and
    # two argument rows
    two = _obligations(tree(tmp_path / "two", TWO_CARRIERS_ONE_LINE))["publish-before-assign"]
    assert two.passed is False, two.evidence
    assert two.missing.count("the write of a body handed to") == 2, two.missing
    assert two.missing.count("'opt.ifPresent(x -> ") == 1, two.missing
    assert two.missing.count("'opt.ifPresent(y -> ") == 1, two.missing


def test_a_body_on_another_line_than_its_call_is_named(tmp_path):
    """M1, the dropped body: the call and its argument are on different lines, which is ordinary Java formatting.

    ``opt.ifPresent(`` ends one line and ``x -> ...`` starts the next; a chained ``opt`` then ``.ifPresent(x -> ..)``
    is the same shape one indent further. Pairing by line number found no argument on the call's line, so the body
    the region dropped was dropped from the sentence too, and the refusal said only "nothing is published". The split
    leg passes now — the name sits on the call's line, so the ext arity join hits and the placement names the body at
    its own line — while the chained leg is still refused, since the join misses across the chain's lines; both name
    the line the facts give the call, which for a chained call is the line the chain starts on."""
    for name, source, fragment, offset in (("split", BODY_SPLIT_OVER_LINES, "opt.ifPresent(", 0),
                                           ("chained", CHAINED_BODY_BEFORE, ".ifPresent(", -1)):
        root = tree(tmp_path / name, source)
        carrier = sink_line(root, fragment) + offset
        got = _obligations(root)["publish-before-assign"]
        if name == "split":
            assert got.passed is True, (name, got.evidence)
            assert ("kexState is written in doKexNegotiation$lambda@34:13, "
                    "which doKexNegotiation reaches through ifPresent at line 33, "
                    "with the body at line 34 placed at Optional.ifPresent line 33, "
                    "before the listener registration at line 35") in got.evidence, (name, got.evidence)
            continue
        assert got.passed is False, (name, got.evidence)
        assert f"the write of a body handed to {INLINE_CALL_QUOTE} at line {carrier}" in got.missing, \
            (name, got.missing)
        assert "it writes kexState" in got.missing, (name, got.missing)


def test_a_deferred_body_and_a_body_nothing_places_read_differently(tmp_path):
    """M2: ``handoffs`` records the deferred half, so the refusal says which half it is looking at.

    ``pool.execute(() -> W)`` and ``new Thread(() -> W).start()`` are hand-offs in the facts — api, kind and the
    executor are recorded — and the extractor puts no call row for them in the publisher's table at all. They are
    named from the hand-off table and called **deferred**: the fact says the body runs in another context after the
    call returns. A carrier with no hand-off entry (``opt.ifPresent``, ``kexFuture.execute`` on a plain ``Object``) is
    the class these facts do not place, and its clause says that instead. What no fact says, in either case, is that a
    body runs *on the spot*."""
    pool = _obligations(tree(tmp_path / "pool", DEFERRED_TO_A_POOL))["publish-before-assign"]
    assert pool.passed is False, pool.evidence
    assert "the write of a body handed to execute on pool at line" in pool.missing, pool.missing
    assert "these facts record the hand-off, so the body is deferred" in pool.missing, pool.missing
    assert "no hand-off for that call" not in pool.missing, pool.missing

    thread = _obligations(tree(tmp_path / "thread", DEFERRED_TO_A_THREAD))["publish-before-assign"]
    assert thread.passed is False, thread.evidence
    assert "the write of a body handed to Thread at line" in thread.missing, thread.missing
    assert "these facts record the hand-off, so the body is deferred" in thread.missing, thread.missing

    # the same write handed to a carrier no hand-off entry names: unplaced, and said so, not deferred
    unplaced = _obligations(tree(tmp_path / "unplaced", DEFERRED_BODY_BEFORE))["publish-before-assign"]
    assert unplaced.passed is False, unplaced.evidence
    assert "these facts record no hand-off for that call" in unplaced.missing, unplaced.missing
    assert "deferred" not in unplaced.missing, unplaced.missing


def test_a_body_handed_over_in_a_callee_is_named(tmp_path):
    """The walk: the publisher calls ``negotiate``, and the body is handed over inside it.

    ``_region_calls`` reads the publisher and the project functions its calls name, so the refusal's subject is that
    region; a body handed over one call in is in it, and is named with the function it is named in."""
    root = tree(tmp_path, BODY_IN_A_CALLEE)
    carrier = sink_line(root, ".ifPresent(x ->") - 1
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert f"the write of a body handed to {INLINE_CALL_QUOTE} at line {carrier} in negotiate" in got.missing, \
        got.missing
    assert "it writes kexState" in got.missing, got.missing


def test_a_body_that_only_constructs_a_field_names_no_write(tmp_path):
    """The construction filter, on the bodies the clause names: a field's starting value publishes nothing.

    ``opt.ifPresent(x -> new Holder())`` hands over a body whose only write is inside ``Holder``'s constructor — a
    field's construction, which is not a publication anywhere else in this module either. With it counted the clause
    would name ``held``; the refusal names no body at all, since the body writes no state."""
    got = _obligations(tree(tmp_path, BODY_THAT_ONLY_CONSTRUCTS))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "a body handed to" not in got.missing, got.missing
    assert "held" not in got.missing, got.missing


def test_a_carrier_after_the_registration_is_not_told_it_may_run_before_it(tmp_path):
    """L2: a call at a line *after* the registration cannot have run its argument before it.

    ``kexFuture.addListener(..)`` is above and ``opt.ifPresent(x -> kexState.cas(..))`` below it. The clause used to
    read "the body may run on the spot, before the registration, or after it" for both, which is noise about a call
    that is already on the far side of the registration. The verdict is unchanged — the tree publishes nothing before
    the window — and the clause now says where the call is against the registration."""
    root = tree(tmp_path, CARRIER_AFTER_THE_REGISTRATION)
    registration = sink_line(root, "kexFuture.addListener(f -> {")
    carrier = sink_line(root, ".ifPresent(x ->") - 1
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert f"the call is at line {carrier}, after the registration at line {registration}" in got.missing, \
        (carrier, registration, got.missing)
    assert "may run on the spot, before the registration" not in got.missing, got.missing


def test_a_call_text_the_sentence_cuts_says_it_was_cut(tmp_path):
    """L3: the quoted call stops at a token, and the sentence says the text was cut.

    ``opt.ifPresent(x -> kexState.compareAndSet("DONE", "RUN"))`` is longer than the 50 characters a refusal quotes,
    and the first version cut it mid-expression — ``'opt.ifPresent(x -> kexState.compareAndSet("DONE", '`` — which a
    reader cannot tell from a call that ends there. The fixture is the chained shape, whose call text reads the same
    and whose arity join misses, since the same-line carrier places now."""
    got = _obligations(tree(tmp_path, CHAINED_BODY_BEFORE))["publish-before-assign"]
    assert INLINE_CALL_QUOTE in got.missing, got.missing
    assert '(the call\'s text cut at 50 characters)' in got.missing, got.missing
    assert '"RUN"))' not in got.missing, got.missing      # the quote stops before the end of the call, and says so


def test_a_spin_on_the_receiver_on_the_registration_line_is_work_beside_it(tmp_path):
    """L1: the exclusion is the registration's own read row, not the receiver's name on that line.

    ``kexFuture.addListener(..); while (kexFuture == null) { }`` is one line of Java, and the extractor emits **two**
    read rows of ``kexFuture`` on it: one is the registration, the other is the spin. Excluding every access whose
    state is the receiver dropped both, and the pass said the publisher "makes no call and touches no state at or
    after it" — while the same loop on the next line was refused. A write of the receiver on that line went the same
    way. Only a read row can be the registration, and only the first of them, so both shapes are refused now.

    The third shape is the one that exclusion still let through: with the registration called on a **local** that
    shares the field's name, there is no row of the field for it at all, and the one read row on the line is the
    spin's. Excluding "the first read of that name" therefore excluded the spin, and the tree passed with the same
    sentence. A declaration of the receiver's name at or before the registration is what says the row is not the
    registration's (``_shadowed_receiver``), so it counts as work and the tree is refused. The same loop written a
    line lower is refused by any reading; what makes this shape different is that the whole of it is one line."""
    for name, source, work in (
            ("spin", SPIN_ON_THE_REGISTRATION_LINE_ON_THE_RECEIVER, "kexFuture (read) at line"),
            ("write", WRITE_THE_RECEIVER_ON_THE_REGISTRATION_LINE, "kexFuture (write) at line"),
            ("shadowed receiver", SHADOWED_RECEIVER_ON_THE_REGISTRATION_LINE, "kexFuture (read) at line")):
        root = tree(tmp_path / name.replace(" ", "-"), source)
        registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
        got = _obligations(root)["async-transport"]
        assert got.passed is False, (name, got.evidence)
        assert f"then works on {work} {registration}" in got.evidence, (name, got.evidence)
        assert "the facts cannot say whether it waits" in got.missing, (name, got.missing)


def test_the_shadow_reader_reads_code_and_only_where_a_declaration_is_written(tmp_path):
    """L1, the other direction: reading the source can refuse a tree that passes, and it missed ordinary declarations.

    A receiver declaration in a **comment** or in a **string** is not a declaration, and a local of the receiver's
    name does not shadow a registration called on ``this.kexFuture`` — the receiver there is the field. Read as
    shadows, each of the three stopped the registration's own read from being excluded, and a publisher that does
    nothing else was refused for work it does not do. And the shapes the first regex missed are real declarations:
    ``var kexFuture = ..`` and a for-each ``for (Object kexFuture : ..)`` both shadow the field, so the read row on
    the line is the spin on ``this.kexFuture`` and the tree must be refused. ``_code_only`` blanks the comments and
    literals, ``_THIS_RECEIVER`` sees the field-qualified receiver, and ``_DECLARATION`` reads ``var`` and the ``:``
    of a for-each; what it still does not read — a declaration split over lines, a lowercase type — is in its
    docstring, with the direction each errs in."""
    for name, source in (("a comment", COMMENTED_RECEIVER_DECLARATION),
                         ("a string", STRING_RECEIVER_DECLARATION),
                         ("this.kexFuture", THIS_QUALIFIED_REGISTRATION)):
        got = _obligations(tree(tmp_path / name.replace(" ", "-").replace(".", "-"), source))["async-transport"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert "touches no state at or after it" in got.evidence, (name, got.evidence)
    for name, source in (("var", VAR_RECEIVER_ON_THE_REGISTRATION_LINE),
                         ("for-each", FOR_EACH_RECEIVER_ON_THE_REGISTRATION_LINE)):
        root = tree(tmp_path / name, source)
        registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
        got = _obligations(root)["async-transport"]
        assert got.passed is False, (name, got.evidence)
        assert f"then works on kexFuture (read) at line {registration}" in got.evidence, (name, got.evidence)


def test_a_body_is_paired_with_the_innermost_call_that_holds_it(tmp_path):
    """The pairing rule's edge: where calls nest, the body was handed to the inner one.

    ``opt.ifPresent(wrap(x -> W))`` hands the lambda to ``wrap``, and ``noop(opt.map(x -> W))`` hands it to
    ``opt.map``. Both calls' spans of source hold the body's place, so the pairing has to take the **innermost** one.
    Taking the outermost — ``span[0] > spans[best][0]`` read as ``<`` — names ``opt.ifPresent(..)`` and ``noop(..)``,
    calls that were handed the inner call's *result*, not the publisher's body. Nothing else in this module nests one
    call inside another, so before this fixture the direction was unmeasured: the flip left 162 tests green."""
    root = tree(tmp_path / "inner", BODY_HANDED_TO_AN_INNER_CALL)
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the write of a body handed to 'wrap(x -> kexState.set(null))'" in got.missing, got.missing
    assert "'opt.ifPresent(" not in got.missing, got.missing
    root = tree(tmp_path / "chained", BODY_HANDED_TO_A_CHAINED_CALL)
    got = _obligations(root)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the write of a body handed to 'opt.map(x -> kexState.set(null))'" in got.missing, got.missing
    assert "'noop(" not in got.missing, got.missing


def test_the_shadow_reader_blanks_a_block_comment_and_survives_an_escaped_quote(tmp_path):
    """``_code_only``'s other two branches: a ``/* .. */`` declaration, and a string holding an escaped quote.

    A block comment is not code: read as code it declares the receiver and refuses a publisher that only registers.
    And a string is not code either, but its escape has to be read as an escape — a scanner that stops at ``\\"`` ends
    the literal early and reads the declaration text after it as code, which is the same over-refusal from the other
    side. Each branch has one fixture, because each fails one direction alone."""
    for name, source in (("block comment", BLOCK_COMMENT_RECEIVER_DECLARATION),
                         ("escaped quote", ESCAPED_QUOTE_RECEIVER_DECLARATION)):
        got = _obligations(tree(tmp_path / name.replace(" ", "-"), source))["async-transport"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert "touches no state at or after it" in got.evidence, (name, got.evidence)


def test_a_lambda_parameter_of_the_receivers_name_is_a_shadow(tmp_path):
    """The third declaration form ``_DECLARATION`` cannot see: a lambda parameter, read by ``_LAMBDA_PARAM``.

    ``kexFuture -> { }`` at or before the registration declares the name the registration is then called on, so no
    row on that line is the registration's own read and the spin on ``this.kexFuture`` beside it is work. Without the
    lambda-parameter read the parameter is no shadow, the one read row on the line is taken for the registration's
    own, and the tree passes on a spin."""
    root = tree(tmp_path, LAMBDA_PARAMETER_RECEIVER)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = _obligations(root)["async-transport"]
    assert got.passed is False, got.evidence
    assert f"then works on kexFuture (read) at line {registration}" in got.evidence, got.evidence


def test_a_carrier_on_the_registration_line_is_not_told_it_is_after_it(tmp_path):
    """``_handed_clause``'s post-registration edge: ``> listener_line``, not ``>=``.

    ``kexFuture.execute(..); kexFuture.addListener(..)`` is one line, so the carrier's line equals the
    registration's. The facts record no order within a line (the same rule the write check reads), so the clause may
    not tell a reader the call is *after* the registration: with ``>=`` it does, and prints a placement nothing here
    makes."""
    got = _obligations(tree(tmp_path, CARRIER_ON_THE_REGISTRATION_LINE))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing here says whether that body runs on the spot" in got.missing, got.missing
    assert "so nothing the body writes is a write before the window" not in got.missing, got.missing


def test_a_carrier_in_a_callee_is_not_placed_after_the_registration(tmp_path):
    """``_handed_clause``'s callee guard: a body in a callee is placed by no line of the publisher's.

    The carrier sits in ``negotiate()``, declared *below* the registration, so its line number is greater than the
    registration's — and a line in another function means nothing against it. Dropping ``not h.get("callee")`` reads
    that line as the publisher's own and says the body is after the registration, which nothing here decides."""
    got = _obligations(tree(tmp_path, CARRIER_IN_A_CALLEE_BELOW))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing here says whether that body runs on the spot" in got.missing, got.missing
    assert "so nothing the body writes is a write before the window" not in got.missing, got.missing


def test_a_registration_the_tree_defines_is_not_a_publication_before_itself(tmp_path):
    """L5: the registration's own call row is skipped even where it resolves to a project function.

    ``addListener`` here is the tree's method: it publishes the readiness state and *then* installs the listener, so
    its body is the installation itself and the write inside it happens at the registration, not before it. The row
    is out of the publisher's region, and the write's line is the registration's own line — which the check does not
    count as before either — so the tree is refused, fail-closed, and the sentence names no write of the registrar's.

    No verdict can distinguish that clause from the same-line rule, so this pins the sentence instead: with the
    clause dropped, the registrar's write enters the region and the refusal names it (``writes kexState in
    addListener``). ``THE_CALLBACK_PATH_COUNTED`` is the row."""
    got = _obligations(tree(tmp_path, PROJECT_REGISTRAR))["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "in addListener" not in got.missing, got.missing
    assert "writes kexState" not in got.missing, got.missing


# -- handed bodies a project carrier provably runs inline (0.8.0, gap 2) --------------------------------
# Fixtures §5.1-5.13 of the handed-body design: every placing clause pinned in both polarities on ``fx`` trees
# that share no text with sshd. Trees laid out under their package's directories bind through the solver. The
# fallback trees declare ``fx.sub`` but sit under ``src/main/java/fx/other`` (``MISMATCH_DIR``): a path that does not
# end in its package gives the extractor no source root (docs/developer/0.8.0-source-roots.md §2.1 rule 5, recorded
# as ``path-mismatch`` in the raw ``source_roots.unplaced``), so project types are unresolvable cross-file there for
# a stated reason. Every one of those carries an ambiguous canary site whose row must be absent: the canary proves
# the fallback fired, so a change that gave such files a root again fails these tests loudly instead of passing
# them vacuously. ``test_the_fallback_layout_places_no_file`` asserts the premise itself, and
# ``test_the_canary_binds_under_the_solver`` is its twin on a correctly laid out ``fx.sub`` tree.
MISMATCH_DIR = "fx/other"


def ftree(tmp_path: Path, files: dict[str, str], package: str = "fx", under: str | None = None) -> Path:
    """A maven-layout tree with the ``name -> source`` files under the package's dirs, or under ``src/main/java/
    {under}`` when ``under`` is given. ``{pkg}`` in a source is the package, so the ``fx`` and ``fx.sub`` variants
    of one fixture differ only in the package line, the directory (and the canary the fallback variant carries)."""
    root = tmp_path / "v0"
    pkgdir = root / "src" / "main" / "java" / Path(*(under or package.replace(".", "/")).split("/"))
    pkgdir.mkdir(parents=True, exist_ok=True)
    (root / "pom.xml").write_text("<project/>")
    for name, source in files.items():
        assert "{pkg}" in source, f"{name} names no package"
        (pkgdir / name).write_text(source.replace("{pkg}", package))
    return root


def _fsink_line(root: Path, package: str, fragment: str = SINK_FRAGMENT) -> int:
    (path,) = (root / "src" / "main" / "java").rglob("KexSession.java")
    for i, line in enumerate(path.read_text().splitlines(), 1):
        if fragment in line:
            return i
    raise AssertionError(f"{fragment!r} is not in the fixture")


def _fobligations(root: Path, package: str):
    actors = {k: f"{package}.KexSession.{v}" for k, v in
              (("entry", "messageReceived"), ("publisher", "doKexNegotiation"),
               ("writer", "performKexNegotiation"), ("sink", "handleKexMessage"))}
    return {o.id: o for o in facts_mod.read(root, actors, sink_line=_fsink_line(root, package))}


def _typed_at(root: Path, package: str, line: int) -> list:
    """The raw ``typed_args`` rows for one publisher call site: the canary's must be absent, the feature's present
    with the site's true binding. Read off the extractor's own output, not the verdict."""
    from deixon_engine.index.java import extract
    fn = f"{package}.KexSession.doKexNegotiation"
    return [t for t in extract(root)["typed_args"] if t["function"] == fn and t["line"] == line]


def _handed_session(body: str) -> str:
    """The ``KexSession`` every handed-body fixture shares: the ``SESSION`` shape with four carrier receivers and
    the publisher's body as ``body`` — whose first line is line 35, which the sentence pins below depend on."""
    return """package {pkg};

import java.util.concurrent.atomic.AtomicReference;

public class KexSession {
    private final AtomicReference<String> kexState = new AtomicReference<>("DONE");
    private Object kex;
    private Object kexFuture = new Object();
    private Svc svc = new Svc();
    private Canary canary = new Canary();
    private Holder holder = new Holder();
    private Mid mid = new Mid();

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
""" + body + """    }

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


assert _handed_session("X\n").splitlines()[34] == "X", "the publisher body starts at line 35"
assert "kex.hashCode();" in _handed_session("")

#: the registration every publisher body ends with (three lines, the listener on its first)
REGISTER = """        kexFuture.addListener(f -> {
            performKexNegotiation();
        });
"""

#: a Supplier-shaped project carrier invoked inline: the feature's carrier (§5.1)
SUPPLY_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object supply(Supplier<Object> update) {
        return update.get();
    }
}
"""

#: the ``updateState`` shape: merged two-overload carrier, the ``Runnable`` overload forwarding to the ``Supplier``
#: one (the line-140 shape), the ``Supplier`` one invoking (§5.2, §5.10)
UPDATESTATE_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public void updateState(Runnable update) {
        updateState(() -> { update.run(); return null; });
    }
    public <V> V updateState(Supplier<V> update) {
        return update.get();
    }
}
"""

#: the fail-open mirror: ``Runnable`` invoking declared first, ``Supplier`` storing (§5.9)
SERVE_MIRROR_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public void serve(Runnable update) {
        update.run();
    }
    public void serve(Supplier<Object> update) {
        held = update;
    }
}
"""

#: the per-site SAM match: ``Runnable`` storing, ``Supplier`` invoking (§5.3)
SERVE_STORE_RUN_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public void serve(Runnable update) {
        held = update;
    }
    public Object serve(Supplier<Object> update) {
        return update.get();
    }
}
"""

#: a single-overload carrier that never invokes: it forwards its parameter to a ``run`` on a plain ``Object`` —
#: conditions (1)+(2) hold and the invocation exists but nested, so the own-body boundary is what refuses it (§5.4)
HANDLE_FWD_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object runner = new Object();
    public void handle(Supplier<Object> update) {
        runner.run(() -> update.get());
    }
}
"""

#: a two-argument carrier invoking one parameter (§5.6)
HANDLE2_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object handle2(Supplier<Object> first, Object second) {
        return first.get();
    }
}
"""
#: a two-argument carrier invoking its second parameter (tails B1: the index-1 fix)
HANDLE2_SECOND_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object handle2b(Object first, Supplier<Object> second) {
        return second.get();
    }
}
"""
#: a two-argument carrier taking the SAM at both positions but invoking only the first (tails B1: the
#: precision control — the row at parameter 1 resolves, so only the invocation index refuses it)
HANDLE2_BOTH_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object handle2s(Supplier<Object> first, Supplier<Object> second) {
        return first.get();
    }
}
"""
#: a two-argument Runnable carrier invoking its second parameter (tails B1: the method-reference fix — a void
#: method reference binds Runnable, not Supplier)
HANDLE2_RUN_SVC = """package {pkg};
public class Svc {
    public void handle2r(Object first, Runnable second) {
        second.run();
    }
}
"""
#: a three-argument carrier invoking its middle parameter (tails B1: the index generalises past 2)
HANDLE3_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object handle3(Object first, Supplier<Object> second, Object third) {
        return second.get();
    }
}
"""
#: a two-body carrier invoking both parameters (tails B1: two independent proofs, one call)
BOTH_SVC = """package {pkg};
public class Svc {
    public void both(Runnable a, Runnable b) {
        a.run();
        b.run();
    }
}
"""
#: the same carrier invoking only its first parameter (tails B1: per-body keys — the second body stays unplaced)
BOTH_FIRST_SVC = """package {pkg};
public class Svc {
    public void both(Runnable a, Runnable b) {
        a.run();
    }
}
"""
#: the B1 overload carrier: overload I (``run2(Runnable, boolean)``) invokes its parameter, overload S
#: (``run2(Supplier, boolean)``) stores it — the multi-argument S0-d join (§5 fix)
RUN2_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public void run2(Runnable update, boolean flag) {
        update.run();
    }
    public void run2(Supplier<Object> sup, boolean flag) {
        held = sup;
    }
}
"""
#: the same SAM type under both overloads, one invoking and one storing (tails B1: the build-added
#: storing-overload twin under the solver layout, and the merged-only control under the mismatch layout)
RUN2_SAME_SVC = """package {pkg};
public class Svc {
    private Object held;
    public void run2(Runnable update, boolean flag) {
        update.run();
    }
    public void run2(Runnable other, Object box) {
        held = other;
    }
}
"""
#: the stack-fidelity carrier: an overloaded ``serve`` keeping A2's ``serve``/``Handler`` spelling — overload I
#: (``serve(Handler, boolean)``) invokes ``handle``, overload S (``serve(Supplier, boolean)``) stores (§5 stack fix)
SERVE_OV_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public void serve(Handler handler, boolean flag) {
        handler.handle("v");
    }
    public void serve(Supplier<Object> sup, boolean flag) {
        held = sup;
    }
}
"""
#: a varargs carrier invoking through its tail element (tails B1: the tail binds the array parameter, which
#: proves nothing — refused even though the carrier invokes through it)
SERVEALL_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    public Object serveAll(String head, Supplier<Object>... fns) {
        return fns[0].get();
    }
}
"""
#: a façade forwarding its parameter to an invoking leaf (tails B2: the §1.2 chain shape)
CHAIN_MID_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Inner inner = new Inner();
    public void mid(Consumer c) {
        inner.leaf(c);
    }
}
"""
#: the invoking leaf every B2 chain ends at (tails B2)
CHAIN_INNER = """package {pkg};
import java.util.function.Consumer;
public class Inner {
    public void leaf(Consumer c) {
        c.accept(new Object());
    }
}
"""
#: a façade of a façade: two hops to the invoking leaf (tails B2)
CHAIN_FACADE_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Inner inner = new Inner();
    public void facade(Consumer c) {
        mid(c);
    }
    public void mid(Consumer c) {
        inner.leaf(c);
    }
}
"""
#: a forwarder threading a project SAM pair into a serve/Handler terminal (tails B2: with HANDLER_IFACE, and
#: with HANDLER_DEFAULT_IFACE for the dispatch-argument control)
CHAIN_FWD_SVC = """package {pkg};
public class Svc {
    public void fwd(Handler h) {
        serve(h);
    }
    public void serve(Handler handler) {
        handler.handle("v");
    }
}
"""
#: a façade forwarding through a qtarget-bound multi-argument hop: overload I (``hop(Consumer, boolean)``)
#: invokes, overload S (``hop(Supplier, boolean)``) stores (tails B2: per-hop overload binding)
CHAIN_HOP_SVC = """package {pkg};
import java.util.function.Consumer;
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public void mid(Consumer c) {
        hop(c, true);
    }
    public void hop(Consumer c, boolean flag) {
        c.accept(new Object());
    }
    public void hop(Supplier s, boolean flag) {
        held = s;
    }
}
"""
#: a storing override beside the invoking leaf (tails B2: the chain dispatch veto — with CHAIN_MID_SVC)
CHAIN_SUB_STORES = """package {pkg};
import java.util.function.Consumer;
public class Sub extends Inner {
    private Object held;
    @Override
    public void leaf(Consumer c) {
        held = c;
    }
}
"""
#: a leaf that never invokes (tails B2: the classic, one hop down — with CHAIN_MID_DEAD_SVC)
CHAIN_DEAD = """package {pkg};
import java.util.function.Consumer;
public class Dead {
    private Object held;
    public void leaf(Consumer c) {
        held = c;
    }
}
"""
#: a façade forwarding to the never-invoking leaf (tails B2)
CHAIN_MID_DEAD_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Dead dead = new Dead();
    public void mid(Consumer c) {
        dead.leaf(c);
    }
}
"""
#: a façade forwarding a field instead of its parameter (tails B2: the link is the parameter itself or nothing)
CHAIN_MID_OTHER_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Inner inner = new Inner();
    private Consumer helper;
    public void mid(Consumer c) {
        inner.leaf(helper);
    }
}
"""
#: a self-forwarding carrier (tails B2: the cycle guard)
CHAIN_SELF_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    public void mid(Consumer c) {
        mid(c);
    }
}
"""
#: three proven hops to an invoking terminal (tails B2: the bound — with CHAIN_TERM)
CHAIN_THREE_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Term term = new Term();
    public void a(Consumer c) {
        b(c);
    }
    public void b(Consumer c) {
        c3(c);
    }
    public void c3(Consumer c) {
        term.d(c);
    }
}
"""
#: the invoking terminal of the three-hop chain (tails B2)
CHAIN_TERM = """package {pkg};
import java.util.function.Consumer;
public class Term {
    public void d(Consumer c) {
        c.accept(new Object());
    }
}
"""
#: a façade forwarding through a merged-only multi-overload multi-arg hop, both overloads invoking (tails B2:
#: §3.1's rule per hop — used under the mismatch layout, so the refusal is the gate's alone; the hop lives on a
#: second class, since a same-file hop binds even without a source root)
CHAIN_MHOP_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Helper helper = new Helper();
    public void fwd(Consumer c) {
        helper.hop(c, true);
    }
}
"""
CHAIN_MHOP_HELPER = """package {pkg};
import java.util.function.Consumer;
public class Helper {
    public void hop(Consumer c, boolean flag) {
        c.accept(new Object());
    }
    public void hop(Consumer c, Object box) {
        c.accept(new Object());
    }
}
"""
#: a façade handing its parameter to a recognised executor (tails B2: the hand-off ends the chain — the
#: handing records no start row and no call row)
CHAIN_EXEC_SVC = """package {pkg};
import java.util.concurrent.ExecutorService;
import java.util.function.Consumer;
public class Svc {
    private ExecutorService pool;
    public void mid(Consumer c) {
        pool.execute(c);
    }
}
"""
#: supply plus a mid→leaf chain for the nesting × chaining composition (tails B2: with CHAIN_INNER)
CHAIN_NEST_SVC = """package {pkg};
import java.util.function.Consumer;
import java.util.function.Supplier;
public class Svc {
    private Inner inner = new Inner();
    public Object supply(Supplier<Object> update) {
        return update.get();
    }
    public void mid(Consumer c) {
        inner.leaf(c);
    }
}
"""

#: a façade plus an invoking leaf on one carrier: ``mid`` forwards to ``Inner.leaf`` (the chain leg) while
#: ``leaf`` invokes its parameter itself (the direct leg) — the direct-stands-over-chain contest shape (tails B2
#: C1, review F1: with CHAIN_INNER, one line carrying both calls with the same method-ref body)
CHAIN_DIRECT_SVC = """package {pkg};
import java.util.function.Consumer;
public class Svc {
    private Inner inner = new Inner();
    public void mid(Consumer c) {
        inner.leaf(c);
    }
    public void leaf(Consumer c) {
        c.accept(new Object());
    }
}
"""
#: the one-argument writer the C1 contest tests hand to both legs as ``this::publishRun`` (``Consumer`` needs a
#: one-parameter target, where the B1 method-ref test's ``HELPER`` takes none)
CONSUMER_HELPER = """    private void publishRun(String s) {
        kexState.compareAndSet("DONE", "RUN");
    }

"""
#: a subclass override of the carrier that defers: the dispatch veto (§5.5)
SUB_DEFERS = """package {pkg};
import java.util.function.Supplier;
public class Sub extends Svc {
    private Object held;
    @Override
    public Object supply(Supplier<Object> update) {
        held = update;
        return null;
    }
}
"""

#: the ``long`` shape: first-walked overload at a different arity invoking, same-arity second overload storing (§5.11)
ARITY_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc {
    private Object held;
    public Object handle(Supplier<Object> first, Object second, Object third) {
        return first.get();
    }
    public void handle(Supplier<Object> update) {
        held = update;
    }
}
"""

#: a project base declaring another same-name overload: the fallback omits (§5.12)
INHERIT_BASE = """package {pkg};
public class Base {
    private Object held;
    public void handle(Runnable update) {
        held = update;
    }
}
"""
INHERIT_SVC = """package {pkg};
import java.util.function.Supplier;
public class Svc extends Base {
    public Object handle(Supplier<Object> update) {
        return update.get();
    }
}
"""

#: one placed inline carrier per pinned SAM but ``Supplier`` (whose placing fixture is §5.1): ``Runnable``,
#: ``Callable``, ``Consumer``, ``Function``, ``Predicate`` (§5.13, plus the ``Runnable`` placing polarity §5.2's
#: companion refuses)
PINNED_SAM_SVC = """package {pkg};
import java.util.concurrent.Callable;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.Predicate;
public class Svc {
    public void runIt(Runnable task) {
        task.run();
    }
    public Object callIt(Callable<Object> task) throws Exception {
        return task.call();
    }
    public void take(Consumer<Object> task) {
        task.accept("x");
    }
    public Object mapit(Function<Object, Object> task) {
        return task.apply("x");
    }
    public boolean check(Predicate<Object> task) {
        return task.test("x");
    }
}
"""

#: the ambiguous canary every multi-segment tree carries: an overloaded carrier whose ``Runnable`` overload invokes
#: and whose ``Supplier`` one ignores its parameter. A void lambda there omits under the fallback and binds (and
#: places) under the solver — so the row's absence proves the fallback fired. Under the fallback the ignored
#: parameter keeps the canary out of every refusal but its own unplaced clause: it writes nothing the region counts.
#: Under the solver it binds ``run2(Runnable)``, which invokes, so its body is placed and its ``kexState.set`` is a
#: publication: the canary belongs in fallback trees only, and in its solver twin, which asserts the row alone
CANARY = """package {pkg};
import java.util.function.Supplier;
public class Canary {
    public void run2(Runnable update) {
        update.run();
    }
    public void run2(Supplier<Object> update) {
    }
}
"""
#: JavaParser 3.28.2 fails overload resolution for a void-*expression* lambda against non-generic SAM
#: overloads (it binds void blocks and value lambdas there, and everything against a generic overload) — so the
#: canary is a void block: it binds ``run2(Runnable)`` iff the solver runs, which is exactly the path proof
CANARY_SITE = "        canary.run2(() -> { kexState.set(\"RUN\"); });\n"

#: a carrier that never invokes, for the body nested inside a placed body (§5.7)
HOLDER = """package {pkg};
public class Holder {
    public void hold(Runnable update) {
    }
}
"""

#: a second inline carrier, for the body placed inside a placed body (§5.8)
MID = """package {pkg};
import java.util.function.Supplier;
public class Mid {
    public Object process(Supplier<Object> update) {
        return update.get();
    }
}
"""

for _svc in (SUPPLY_SVC, UPDATESTATE_SVC, SERVE_MIRROR_SVC, SERVE_STORE_RUN_SVC, HANDLE_FWD_SVC, HANDLE2_SVC,
             SUB_DEFERS, ARITY_SVC, INHERIT_BASE, INHERIT_SVC, PINNED_SAM_SVC, CANARY, HOLDER, MID):
    assert "{pkg}" in _svc and "class " in _svc
assert UPDATESTATE_SVC.index("Runnable update") < UPDATESTATE_SVC.index("Supplier<V> update"), \
    "the Runnable overload is declared first, the pilot's order"
assert SERVE_MIRROR_SVC.index("serve(Runnable") < SERVE_MIRROR_SVC.index("serve(Supplier"), \
    "the invoking Runnable overload is declared first"
assert ARITY_SVC.index("first, Object second") < ARITY_SVC.index("handle(Supplier<Object> update)"), \
    "the different-arity overload is walked first"
assert "update.get()" in SUPPLY_SVC and "update.get()" in UPDATESTATE_SVC


def test_a_body_handed_to_an_inline_project_carrier_is_published(tmp_path):
    """§5.1, the test that fails if the feature is removed: a ``Supplier``-shaped project carrier invoked inline.

    The value-lambda site binds ``Supplier``, the lambda writes ``kexState``, the carrier call precedes the
    registration — ``publish-before-assign`` PASSES with the placement sentence. Delete the rule and it FAILs with
    the unplaced clause."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": SUPPLY_SVC})
    obs = _fobligations(root, "fx")
    got = obs["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation$lambda@35:20, "
            "which doKexNegotiation reaches through supply at line 35, "
            "with the body at line 35 placed at Svc.supply line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence
    assert obs["async-transport"].passed is True, obs["async-transport"].evidence


def test_a_body_handed_to_an_inline_project_carrier_is_published_under_the_fallback(tmp_path):
    """§5.1 under the fallback: the same tree in ``fx.sub``, where the row is the fallback's agreed type rather
    than the solver's. §5.10 pins the fallback's other branch (shape elimination); this pins agreement placing."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n"
        + CANARY_SITE + REGISTER),
        "Svc.java": SUPPLY_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    obs = _fobligations(root, "fx.sub")
    got = obs["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation$lambda@35:20, "
            "which doKexNegotiation reaches through supply at line 35, "
            "with the body at line 35 placed at Svc.supply line 35, "
            "before the listener registration at line 37") in got.evidence, got.evidence
    assert obs["async-transport"].passed is True, obs["async-transport"].evidence
    rows = _typed_at(root, "fx.sub", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"


def test_the_fallback_layout_places_no_file(tmp_path):
    """The fallback trees' premise, asserted directly: under ``MISMATCH_DIR`` every file is ``path-mismatch`` and the
    extractor hands the solver no source root, so the canary's row is absent for that stated reason."""
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _handed_session(CANARY_SITE + REGISTER), "Canary.java": CANARY},
                 package="fx.sub", under=MISMATCH_DIR)
    got = extract(root)["source_roots"]
    assert got["roots"] == [], got
    assert got["unplaced"] == [{"path": f"src/main/java/{MISMATCH_DIR}/{name}", "package": "fx.sub",
                                "reason": "path-mismatch"} for name in ("Canary.java", "KexSession.java")], got
    assert _typed_at(root, "fx.sub", 35) == [], "the canary proves the fallback fired"


def test_the_canary_binds_under_the_solver(tmp_path):
    """The canary's solver twin: the same ``fx.sub`` files laid out under their package's directories get the true
    root, and the canary's void block binds ``run2(Runnable)``. Only the row is asserted: under the solver the canary
    places (see ``CANARY``), so it is kept out of every solver tree's verdict."""
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _handed_session(CANARY_SITE + REGISTER), "Canary.java": CANARY},
                 package="fx.sub")
    got = extract(root)["source_roots"]
    assert got == {"roots": ["src/main/java"], "unplaced": []}, got
    rows = _typed_at(root, "fx.sub", 35)
    assert [t["type"] for t in rows] == ["java.lang.Runnable"], rows


def test_a_supplier_site_into_merged_overloads_is_placed(tmp_path):
    """§5.2: the ``updateState`` shape — merged two-overload carrier, the ``Runnable`` overload forwarding to the
    ``Supplier`` one — called with a value lambda. The ``Supplier``-typed site places; only it does."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.updateState(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": UPDATESTATE_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation$lambda@35:25, "
            "which doKexNegotiation reaches through updateState at line 35, "
            "with the body at line 35 placed at Svc.updateState line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_runnable_site_into_merged_overloads_is_not_placed(tmp_path):
    """§5.2's companion: the same carrier called with a void lambda — a ``Runnable``-typed site — is refused, since
    ``run()`` lives in the nested forwarding table, not the carrier's own. The transitivity boundary, correctly out
    of scope; a rule that read through the forward would pass here."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.updateState(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": UPDATESTATE_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "updateState" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.lang.Runnable"], rows


def test_merged_overloads_are_distinguished_per_site(tmp_path):
    """§5.3: a merged carrier where only the *other* overload invokes. The ``Runnable``-typed site must not place
    through the merged table's ``get()`` — delete the type check and it passes, fail-open."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.serve(() -> { kexState.set(\"RUN\"); });\n" + REGISTER),
        "Svc.java": SERVE_STORE_RUN_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.lang.Runnable"], rows


def test_a_carrier_that_never_invokes_places_nothing(tmp_path):
    """§5.4: a single-overload carrier that forwards its parameter to a ``run`` on a plain ``Object`` — conditions
    (1)+(2) hold and the invocation exists but nested. A broken own-body boundary places it, and trips falsifier #1."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": HANDLE_FWD_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "handle" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows


def test_a_subclass_override_that_defers_vetoes_placement(tmp_path):
    """§5.5: a subclass override of the carrier defers, so the all-targets rule vetoes placement — delete it and the
    test passes. The positive control beside this pure boundary is §5.1, the same carrier with no override."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": SUPPLY_SVC, "Sub.java": SUB_DEFERS})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "supply" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows


def test_a_multi_argument_carrier_invoking_the_bodys_parameter_places(tmp_path):
    """Tails B1 (§5): §5.6 flipped — the same two-argument tree, now placed through the indexed proof: the row
    binds the body to parameter 0 and the carrier invokes parameter 0."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle2(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; }, null);\n" + REGISTER),
        "Svc.java": HANDLE2_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Supplier", 0)], rows
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.handle2" and entry["carrier_line"] == 35, entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.handle2 line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def _b1_owner(root, package: str, line: int, method: str) -> dict:
    """The publisher's carrier call row at ``line`` invoking ``method``: the owner ``placed_bodies`` pairs."""
    from deixon_engine.index.java import extract
    fn = f"{package}.KexSession.doKexNegotiation"
    calls = [c for f in extract(root)["functions"] if f["q"] == fn for c in f["calls"]]
    owners = [c for c in calls if c.get("line") == line and c.get("status") == "proj"
              and c.get("method") == method]
    assert len(owners) == 1, [(c.get("line"), c.get("method"), c.get("status")) for c in calls]
    return owners[0]


def _b1_sigs(root, package: str, method: str, cls: str = "Svc") -> list:
    """The carrier's overload signatures as qualified keys, in side-table order."""
    from deixon_engine.index.java import extract
    return sorted(r["q"] for r in extract(root).get("overload_rows", [])
                  if r["q"].startswith(f"{package}.{cls}.{method}/"))


def test_a_body_at_index_1_is_placed_through_its_own_parameter(tmp_path):
    """Tails B1 (§5): the body passed as parameter 1 of a two-argument carrier invoking parameter 1 — the proof
    follows the body's own parameter, not parameter 0."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle2b(null, () -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": HANDLE2_SECOND_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Supplier", 1)], rows
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.handle2b" and entry["carrier_line"] == 35, entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.handle2b line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_three_argument_carrier_places_through_the_middle_parameter(tmp_path):
    """Tails B1 (§5): the index generalises past 2 — the body at index 1 of three, invoked."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle3(null, () -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; }, null);\n"
        + REGISTER), "Svc.java": HANDLE3_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Supplier", 1)], rows
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.handle3" and entry["carrier_line"] == 35, entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.handle3 line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_method_reference_at_index_1_is_placed_like_a_lambda(tmp_path):
    """Tails B1 (§5): references bind indexes like lambdas — ``this::publishRunState`` at parameter 1, invoked."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle2r(null, this::publishRunState);\n" + REGISTER).replace(
        "    public void close() {", HELPER + "    public void close() {"),
        "Svc.java": HANDLE2_RUN_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.lang.Runnable", 1)], rows
    (entry,) = _s0d_placed(root)
    assert entry["body"] == "fx.KexSession.publishRunState", entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in publishRunState, "
            "which doKexNegotiation reaches through handle2r at line 35, "
            "with the body publishRunState placed at Svc.handle2r line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_carrier_invoking_both_parameters_places_both_bodies(tmp_path):
    """Tails B1 (§5): two bodies at two indexes of one call are two independent proofs — the carrier invoking
    both places both."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.both(() -> kexState.set(\"RUN\"), () -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": BOTH_SVC})
    rows = _typed_at(root, "fx", 35)
    assert sorted((t["type"], t["index"]) for t in rows) == [
        ("java.lang.Runnable", 0), ("java.lang.Runnable", 1)], rows
    entries = _s0d_placed(root)
    assert len(entries) == 2, entries
    assert {e["body"] for e in entries} == {t for r in rows for t in r["targets"]}, entries
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert "with the body at line 35 placed at Svc.both line 35, " in got.evidence, got.evidence


def test_a_carrier_invoking_one_of_two_places_only_it(tmp_path):
    """Tails B1 (§5): per-body keys, no smearing — the carrier invoking ``a`` only places ``a``; ``b`` stays
    unplaced."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.both(() -> kexState.set(\"RUN\"), () -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": BOTH_FIRST_SVC})
    rows = _typed_at(root, "fx", 35)
    assert sorted((t["type"], t["index"]) for t in rows) == [
        ("java.lang.Runnable", 0), ("java.lang.Runnable", 1)], rows
    (entry,) = _s0d_placed(root)
    by_index = {t["index"]: t["targets"] for t in rows}
    assert entry["body"] in by_index[0] and entry["body"] not in by_index[1], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert "with the body at line 35 placed at Svc.both line 35, " in got.evidence, got.evidence


def test_a_body_at_index_1_with_invocation_at_index_0_is_unplaced(tmp_path):
    """Tails B1 (§5): the precision control — the body passed as parameter 1 to a carrier invoking parameter 0
    is refused: a carrier invoking parameter 0 never places a body passed as parameter 1. The carrier takes the
    SAM at both positions, so the row resolves and only the invocation index refuses it."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle2s(null, () -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": HANDLE2_BOTH_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Supplier", 1)], rows
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "handle2s" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_multi_argument_site_binding_the_invoking_overload_is_placed(tmp_path):
    """Tails B1 (§5): the S0-d join attributes — a two-argument site binding the invoking ``run2(Runnable,
    boolean)`` overload beside the storing ``run2(Supplier, boolean)`` one places. The body is a void block: a
    void-expression lambda does not bind here (the CANARY shape — the JavaParser gap CANARY_SITE records)."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run2(() -> { kexState.set(\"RUN\"); }, true);\n" + REGISTER),
        "Svc.java": RUN2_SVC})
    assert _b1_sigs(root, "fx", "run2") == ["fx.Svc.run2/2:java.lang.Runnable,boolean",
                                            "fx.Svc.run2/2:java.util.function.Supplier,boolean"]
    assert _b1_owner(root, "fx", 35, "run2")["qtarget"] == "fx.Svc.run2/2:java.lang.Runnable,boolean"
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.run2/2:java.lang.Runnable,boolean"], entry
    assert entry["carrier"] == "fx.Svc.run2", entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.run2 line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_project_sam_site_binding_the_invoking_overload_is_placed(tmp_path):
    """Tails B1 (§5 stack fix): A2's resolution flows through S0-d's qualified read — a project SAM body at a
    ``qtarget``-bound multi-argument site into the invoking ``serve(Handler, boolean)`` overload places."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"), true);\n' + REGISTER),
        "Svc.java": SERVE_OV_SVC, "Handler.java": HANDLER_IFACE})
    assert _b1_sigs(root, "fx", "serve") == ["fx.Svc.serve/2:fx.Handler,boolean",
                                             "fx.Svc.serve/2:java.util.function.Supplier,boolean"]
    assert _b1_owner(root, "fx", 35, "serve")["qtarget"] == "fx.Svc.serve/2:fx.Handler,boolean"
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.serve/2:fx.Handler,boolean"], entry
    assert (entry["sam"], entry["type"]) == ("handle", "fx.Handler"), entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.serve line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_multi_argument_site_binding_the_storing_overload_is_unplaced(tmp_path):
    """Tails B1 (§5, build-added for §6.1): the storing-overload twin — the same SAM type under both overloads,
    the site binding the storing ``run2(Runnable, Object)`` one, is refused; the S0-d-join-dropped mutant places
    it through the merged union."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.run2(() -> kexState.set("RUN"), "box");\n' + REGISTER),
        "Svc.java": RUN2_SAME_SVC})
    assert _b1_sigs(root, "fx", "run2") == ["fx.Svc.run2/2:java.lang.Runnable,boolean",
                                            "fx.Svc.run2/2:java.lang.Runnable,java.lang.Object"]
    assert _b1_owner(root, "fx", 35, "run2")["qtarget"] == "fx.Svc.run2/2:java.lang.Runnable,java.lang.Object"
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_merged_only_multi_argument_site_over_two_overloads_is_unplaced(tmp_path):
    """Tails B1 (§5): the union cannot attribute — under the mismatch layout the solver binds nothing (the
    canary's row is absent, proving it), the fallback proves the row, but two side-table rows share the key, so
    the merged-only site is refused."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run2(() -> { kexState.set(\"RUN\"); }, true);\n" + CANARY_SITE + REGISTER),
        "Svc.java": RUN2_SAME_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    assert _b1_owner(root, "fx.sub", 35, "run2")["qtarget"] is None
    rows = _typed_at(root, "fx.sub", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.lang.Runnable", 0)], rows
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"
    assert _b1_sigs(root, "fx.sub", "run2") == ["fx.sub.Svc.run2/2:java.lang.Runnable,boolean",
                                                "fx.sub.Svc.run2/2:java.lang.Runnable,java.lang.Object"]
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_body_in_the_varargs_tail_is_unplaced(tmp_path):
    """Tails B1 (§5): the tail binds the array parameter, which proves nothing — the body in the varargs tail is
    refused even though the carrier invokes through the tail element."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serveAll("h", () -> { kexState.compareAndSet("DONE", "RUN"); return null; });\n' + REGISTER),
        "Svc.java": SERVEALL_SVC})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Supplier", 1)], rows
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_every_typed_args_row_carries_its_parameter_index(tmp_path):
    """Tails B1 (§11.1): the row-shape assertion — every ``typed_args`` row the rebuilt jar emits carries an
    integer ``index``: merged and side-table copies, solver and fallback paths alike."""
    from deixon_engine.index.java import extract
    solver = ftree(tmp_path / "a", {"KexSession.java": _handed_session(
        "        svc.handle2(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; }, null);\n" + REGISTER),
        "Svc.java": HANDLE2_SVC})
    fallback = ftree(tmp_path / "b", {"KexSession.java": _handed_session(
        "        svc.run2(() -> { kexState.set(\"RUN\"); }, true);\n" + CANARY_SITE + REGISTER),
        "Svc.java": RUN2_SAME_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    for root in (solver, fallback):
        raw = extract(root)
        rows = list(raw["typed_args"]) + [t for r in raw.get("overload_rows", [])
                                          for t in r.get("typed_args", [])]
        assert rows, f"no typed_args rows under {root}"
        assert all(isinstance(t.get("index"), int) for t in rows), rows


def test_a_mid_chain_to_an_invoking_leaf_is_placed_at_the_origin(tmp_path):
    """Tails B2 (§5): the §1.2 chain shape — the body forwarded down ``mid`` → ``leaf`` is placed at the
    origin carrier, with the hops riding the debug field."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_MID_SVC, "Inner.java": CHAIN_INNER})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("java.util.function.Consumer", 0)], rows
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.mid" and entry["carrier_line"] == 35, entry
    assert entry["chain"] == ["fx.Inner.leaf"], entry
    assert entry["dispatch"] == ["fx.Inner.leaf/1:java.util.function.Consumer",
                                 "fx.Svc.mid/1:java.util.function.Consumer"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation$lambda@35:17, "
            "which doKexNegotiation reaches through mid at line 35, "
            "with the body at line 35 placed at Svc.mid line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_two_hop_chain_places_at_the_origin(tmp_path):
    """Tails B2 (§5): the bound admits 2 — ``facade`` → ``mid`` → ``leaf`` places at the facade."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.facade(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_FACADE_SVC, "Inner.java": CHAIN_INNER})
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.facade" and entry["carrier_line"] == 35, entry
    assert entry["chain"] == ["fx.Svc.mid", "fx.Inner.leaf"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.facade line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_chain_threading_a_project_sam_pair_is_placed(tmp_path):
    """Tails B2 (§5): the A2 composition — the resolved ``(Handler, handle)`` pair threads the chain to the
    invoking ``serve`` terminal."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.fwd(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_FWD_SVC, "Handler.java": HANDLER_IFACE})
    rows = _typed_at(root, "fx", 35)
    assert [(t["type"], t["index"]) for t in rows] == [("fx.Handler", 0)], rows
    (entry,) = _s0d_placed(root)
    assert (entry["sam"], entry["type"]) == ("handle", "fx.Handler"), entry
    assert entry["chain"] == ["fx.Svc.serve"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.fwd line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_chain_whose_hop_binds_the_invoking_overload_is_placed(tmp_path):
    """Tails B2 (§5): per-hop overload binding — the hop ``qtarget``-binds the invoking ``hop(Consumer,
    boolean)`` overload beside the storing one, and the chain places through it."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_HOP_SVC})
    assert _b1_sigs(root, "fx", "hop") == ["fx.Svc.hop/2:java.util.function.Consumer,boolean",
                                           "fx.Svc.hop/2:java.util.function.Supplier,boolean"]
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.hop/2:java.util.function.Consumer,boolean",
                                 "fx.Svc.mid/1:java.util.function.Consumer"], entry
    assert entry["chain"] == ["fx.Svc.hop"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.mid line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_chain_whose_hop_set_holds_a_storing_override_is_unplaced(tmp_path):
    """Tails B2 (§5): the chain dispatch veto — the hop target's dispatch set holds the storing ``Sub.leaf``
    override beside the invoking ``Inner.leaf``, so every member cannot prove and the chain is refused. The
    only delta from the placing mid→leaf tree is the subclass."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_MID_SVC, "Inner.java": CHAIN_INNER, "Sub.java": CHAIN_SUB_STORES})
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "mid" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_chain_whose_terminal_never_invokes_is_unplaced(tmp_path):
    """Tails B2 (§5): the classic, one hop down — the forwarded-to leaf never invokes, so the chain is refused."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_MID_DEAD_SVC, "Dead.java": CHAIN_DEAD})
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "mid" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_chain_forwarding_a_different_value_is_unplaced(tmp_path):
    """Tails B2 (§5): the link is the parameter itself or nothing — the façade forwards a field, so no hop
    links and the chain is refused."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_MID_OTHER_SVC, "Inner.java": CHAIN_INNER})
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "mid" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_self_forwarding_chain_is_unplaced(tmp_path):
    """Tails B2 (§5): the cycle guard — ``mid`` calling ``mid`` with its parameter repeats the target, so the
    chain is refused. Completing is the termination pin: no timeout."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_SELF_SVC})
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "mid" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_three_hop_chain_is_unplaced(tmp_path):
    """Tails B2 (§5): the bound, pinned as a number — three proven hops refuse where two place. The region
    bound cuts past the second hop, and the refusal names the cut."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.a(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_THREE_SVC, "Term.java": CHAIN_TERM})
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing these facts place within two calls of doKexNegotiation is published" in got.missing, got.missing
    assert "the calls past it are b's call to c3 at line 9" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_chain_through_a_merged_only_multi_arg_hop_is_unplaced(tmp_path):
    """Tails B2 (§5): §3.1's rule per hop — under the mismatch layout the hop binds nothing (the canary's row
    is absent, proving it) while two side-table rows share its key, so the hop gate refuses and the chain is
    refused. Both overloads invoke, so the refusal is the gate's alone."""
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.fwd(x -> kexState.set("RUN"));\n' + CANARY_SITE + REGISTER),
        "Svc.java": CHAIN_MHOP_SVC, "Helper.java": CHAIN_MHOP_HELPER, "Canary.java": CANARY},
        package="fx.sub", under=MISMATCH_DIR)
    hops = [c for f in extract(root)["functions"] if f["q"] == "fx.sub.Svc.fwd" for c in f["calls"]
            if c.get("method") == "hop"]
    assert len(hops) == 1 and hops[0]["qtarget"] is None, hops
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"
    assert _b1_sigs(root, "fx.sub", "hop", cls="Helper") == [
        "fx.sub.Helper.hop/2:java.util.function.Consumer,boolean",
        "fx.sub.Helper.hop/2:java.util.function.Consumer,java.lang.Object"]
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_chain_threading_a_default_carrying_sam_is_placed(tmp_path):
    """Tails B2 (§5): the dispatch-argument control — the project SAM carrying a default of another name still
    proves single, so the threaded terminal places."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.fwd(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_FWD_SVC, "Handler.java": HANDLER_DEFAULT_IFACE})
    (entry,) = _s0d_placed(root)
    assert (entry["sam"], entry["type"]) == ("handle", "fx.Handler"), entry
    assert entry["chain"] == ["fx.Svc.serve"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.fwd line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_chain_through_an_executor_handoff_is_unplaced_and_named(tmp_path):
    """Tails B2 (§5): the hand-off ends the chain — ``pool.execute(c)`` records no start row and no call row,
    no chain crosses it, and the unplaced clause names the body."""
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.mid(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": CHAIN_EXEC_SVC})
    assert extract(root).get("starts", []) == []
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "mid" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_chain_inside_a_placed_body_places_both(tmp_path):
    """Tails B2 (§5, Q4): nesting × chaining composed — the chain places the inner body, the nesting unit walks
    the outer one, and both placements read on the path."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> {\n"
        '            svc.mid(x -> kexState.set("RUN"));\n'
        "            return null;\n"
        "        });\n" + REGISTER),
        "Svc.java": CHAIN_NEST_SVC, "Inner.java": CHAIN_INNER})
    entries = _s0d_placed(root)
    assert len(entries) == 2, entries
    outer, inner = entries
    assert outer["carrier"] == "fx.Svc.supply" and "chain" not in outer, outer
    assert inner["carrier"] == "fx.Svc.mid" and inner["chain"] == ["fx.Inner.leaf"], inner
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.supply line 35, "
            "with the body at line 36 placed at Svc.mid line 36, "
            "before the listener registration at line 39") in got.evidence, got.evidence


def test_a_direct_entry_stands_over_a_chain_entry_when_direct_is_first(tmp_path):
    """Tails B2 C1 (review F1): ``leaf`` then ``mid`` on one line with the same method-ref body — the chain leg
    never unplaces the standing direct entry, so the body is placed once, at the leaf."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.leaf(this::publishRun); svc.mid(this::publishRun);\n" + REGISTER).replace(
        "    public void close() {", CONSUMER_HELPER + "    public void close() {"),
        "Svc.java": CHAIN_DIRECT_SVC, "Inner.java": CHAIN_INNER})
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.leaf" and entry["carrier_line"] == 35, entry
    assert entry["body"] == "fx.KexSession.publishRun" and "chain" not in entry, entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in publishRun, "
            "which doKexNegotiation reaches through leaf at line 35, "
            "with the body publishRun placed at Svc.leaf line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_direct_entry_stands_over_a_chain_entry_when_chain_is_first(tmp_path):
    """Tails B2 C1 (review F1): ``mid`` then ``leaf`` on one line with the same method-ref body — the standing
    chain entry yields to the direct entry (no contest to neither), so the body is placed once, at the leaf."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.mid(this::publishRun); svc.leaf(this::publishRun);\n" + REGISTER).replace(
        "    public void close() {", CONSUMER_HELPER + "    public void close() {"),
        "Svc.java": CHAIN_DIRECT_SVC, "Inner.java": CHAIN_INNER})
    (entry,) = _s0d_placed(root)
    assert entry["carrier"] == "fx.Svc.leaf" and entry["carrier_line"] == 35, entry
    assert entry["body"] == "fx.KexSession.publishRun" and "chain" not in entry, entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in publishRun, "
            "which doKexNegotiation reaches through leaf at line 35, "
            "with the body publishRun placed at Svc.leaf line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_body_nested_inside_a_placed_body_is_named_and_not_counted(tmp_path):
    """§5.7: a body handed over *inside* a placed body to a carrier that never invokes it, whose writes are uniquely
    needed for the verdict. Verdict-pinning, not sentence-pinning: a folding implementation counts the nested writes
    and passes (fail-open); delete the extended walk and the sentence loses it in silence."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> {\n"
        "            holder.hold(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); });\n"
        "            return null;\n"
        "        });\n" + REGISTER),
        "Svc.java": SUPPLY_SVC, "Holder.java": HOLDER})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "holder.hold" in got.missing and "it writes kexState" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_body_placed_inside_a_placed_body_is_transitively_placed(tmp_path):
    """§5.8, the 176-in-887 shape: a body satisfying INLINE itself, handed over inside a placed body, is
    transitively placed — with one placement clause per body on the path. A no-recursion implementation fails it."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.supply(() -> {\n"
        "            mid.process(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n"
        "            return null;\n"
        "        });\n" + REGISTER),
        "Svc.java": SUPPLY_SVC, "Mid.java": MID})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through process at line 35, "
            "with the body at line 35 placed at Svc.supply line 35, "
            "with the body at line 36 placed at Mid.process line 36, "
            "before the listener registration at line 39") in got.evidence, got.evidence


def test_the_fallback_mirror_refuses_on_both_paths(tmp_path):
    """§5.9, the fail-open mirror: overloads ``serve(Runnable)`` invoking declared first plus ``serve(Supplier)``
    storing, called with a value lambda. Both package variants refuse — the site binds the storer and the merged
    table holds no ``get()``. Delete the §3A.0 guard and the fallback variant passes (fail-open: a ``Runnable`` row
    plus the merged ``run()``)."""
    body = ("        svc.serve(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER)
    root = ftree(tmp_path / "solver", {"KexSession.java": _handed_session(body), "Svc.java": SERVE_MIRROR_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows
    body = ("        svc.serve(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n"
            + CANARY_SITE + REGISTER)
    root = ftree(tmp_path / "fallback",
                 {"KexSession.java": _handed_session(body),
                  "Svc.java": SERVE_MIRROR_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx.sub", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"


def test_the_887_shape_places_under_the_fallback(tmp_path):
    """§5.10: the ``updateState`` shape under the fallback — the value-lambda site's row resolves to ``Supplier``
    by shape elimination and the obligation PASSES. Delete shape elimination and the row omits and it FAILs. (The
    single-segment variant passes identically through the solver: the rule is path-agnostic.)"""
    body = ("        svc.updateState(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n"
            + CANARY_SITE + REGISTER)
    root = ftree(tmp_path / "fallback",
                 {"KexSession.java": _handed_session(body),
                  "Svc.java": UPDATESTATE_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through updateState at line 35, "
            "with the body at line 35 placed at Svc.updateState line 35, "
            "before the listener registration at line 37") in got.evidence, got.evidence
    rows = _typed_at(root, "fx.sub", 35)
    assert [t["type"] for t in rows] == ["java.util.function.Supplier"], rows
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"
    body = "        svc.updateState(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER
    root = ftree(tmp_path / "solver",
                 {"KexSession.java": _handed_session(body), "Svc.java": UPDATESTATE_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through updateState at line 35, "
            "with the body at line 35 placed at Svc.updateState line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_the_arity_split_omits_under_the_fallback(tmp_path):
    """§5.11, the ``long`` shape: the first-walked overload at a different arity invoking, the same-arity second
    overload storing. The row omits and the tree is refused. Delete the arity rule and it passes — fail-open through
    the merged invocation. No single-segment variant: there the solver binds the storer and the merged invocation
    places, the named residual no fixture blesses."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.handle(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n"
        + CANARY_SITE + REGISTER),
        "Svc.java": ARITY_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "handle" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    assert _typed_at(root, "fx.sub", 35) == [], "the arity split omits the row"
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"


def test_an_inherited_carrier_omits_on_both_paths(tmp_path):
    """§5.12: a project base declares another same-name overload, and the void-lambda site truly binds it (it
    stores). The fallback omits — delete the hierarchy guard and the fallback variant passes, fail-open on the
    target class's type alone — and the solver variant refuses through the storing binding."""
    body = ("        svc.handle(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); });\n" + CANARY_SITE + REGISTER)
    root = ftree(tmp_path / "fallback",
                 {"KexSession.java": _handed_session(body),
                  "Svc.java": INHERIT_SVC, "Base.java": INHERIT_BASE, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "handle" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    assert _typed_at(root, "fx.sub", 35) == [], "the hierarchy guard omits the row"
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"
    body = "        svc.handle(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); });\n" + REGISTER
    root = ftree(tmp_path / "solver",
                 {"KexSession.java": _handed_session(body),
                  "Svc.java": INHERIT_SVC, "Base.java": INHERIT_BASE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "handle" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing
    rows = _typed_at(root, "fx", 35)
    assert [t["type"] for t in rows] == ["java.lang.Runnable"], rows


def test_a_runnable_carrier_invoked_inline_is_published(tmp_path):
    """The ``Runnable`` placing polarity: a single-overload carrier invoking ``run`` places its void-lambda site.
    §5.2's companion pins this SAM's refusal; this pins its placing, so the table's ``Runnable`` row has both."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.runIt(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); });\n" + REGISTER),
        "Svc.java": PINNED_SAM_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through runIt at line 35, "
            "with the body at line 35 placed at Svc.runIt line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_callable_carrier_invoked_inline_is_published(tmp_path):
    """§5.13 (``Callable``): one placed inline carrier per remaining pinned SAM, each PASS with its SAM sentence."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.callIt(() -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": PINNED_SAM_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through callIt at line 35, "
            "with the body at line 35 placed at Svc.callIt line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_consumer_carrier_invoked_inline_is_published(tmp_path):
    """§5.13 (``Consumer``): one placed inline carrier per remaining pinned SAM, each PASS with its SAM sentence."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.take(x -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": PINNED_SAM_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through take at line 35, "
            "with the body at line 35 placed at Svc.take line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_function_carrier_invoked_inline_is_published(tmp_path):
    """§5.13 (``Function``): one placed inline carrier per remaining pinned SAM, each PASS with its SAM sentence."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.mapit(x -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return null; });\n" + REGISTER),
        "Svc.java": PINNED_SAM_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through mapit at line 35, "
            "with the body at line 35 placed at Svc.mapit line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_predicate_carrier_invoked_inline_is_published(tmp_path):
    """§5.13 (``Predicate``): one placed inline carrier per remaining pinned SAM, each PASS with its SAM sentence."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.check(x -> { kexState.compareAndSet(\"DONE\", \"RUN\"); return true; });\n" + REGISTER),
        "Svc.java": PINNED_SAM_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through check at line 35, "
            "with the body at line 35 placed at Svc.check line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


#: a project SAM carrier invoked inline: ``serve`` takes the project ``Handler`` and invokes ``handle`` (tails A2)
SERVE_SVC = """package {pkg};
public class Svc {
    public void serve(Handler handler) {
        handler.handle("v");
    }
}
"""
HANDLER_IFACE = """package {pkg};
public interface Handler {
    void handle(String value);
}
"""
#: the same SAM redeclaring ``toString``: ``Object`` signatures do not count toward the abstract total
HANDLER_TOSTRING_IFACE = """package {pkg};
public interface Handler {
    void handle(String value);
    String toString();
}
"""
#: the same SAM with a default beside it: the default's row falls outside the abstract span, so the join
#: attributes precisely
HANDLER_DEFAULT_IFACE = """package {pkg};
public interface Handler {
    void handle(String value);

    default void helper() {
    }
}
"""
#: two abstracts: ambiguity is not a proof
HANDLER_TWO_IFACE = """package {pkg};
public interface Handler {
    void handle(String value);
    void close();
}
"""
#: a project class with exactly one abstract method: rule 1 refuses it, and only rule 1
HANDLER_CLASS = """package {pkg};
public abstract class Handler {
    public abstract void handle(String value);
}
"""
#: one own abstract plus a non-pinned library ancestor: rule 4 refuses it, and only rule 4
HANDLER_LIBANCESTOR_IFACE = """package {pkg};
import java.util.Comparator;
public interface Handler extends Comparator<String> {
    void handle(String value);
}
"""
#: a carrier over a project interface with same-name overloads
RUN_SVC = """package {pkg};
public class Svc {
    public void run(R r) {
        r.run();
    }
}
"""
RUN_IFACE = """package {pkg};
public interface R {
    void run();
    void run(int x);
}
"""
#: the same overloads on one line: two rows, one line — name count 1, isolating rule 3
RUN_SAMELINE_IFACE = """package {pkg};
public interface R {
    void run(); void run(int x);
}
"""
#: a default declared between two overload lines: the merged span holds three rows and fails closed
OVER_SVC = """package {pkg};
public class Svc {
    public void over(H h) {
        h.run();
    }
}
"""
OVERSTRICT_IFACE = """package {pkg};
public interface H {
    void run();
    default void m() {
    }
    void run(int x);
}
"""
#: an empty project interface: zero members prove nothing
EMPTY_IFACE = """package {pkg};
public interface Empty {
}
"""
EMPTY_SVC = """package {pkg};
public class Svc {
    public void serve(Empty e) {
        e.toString();
    }
}
"""
#: a project interface declaring nothing and extending a pinned SAM: the lambda binds it with ``accept``
MYCONSUMER_IFACE = """package {pkg};
import java.util.function.Consumer;
public interface MyConsumer extends Consumer {
}
"""
TAKE_SVC = """package {pkg};
public class Svc {
    public void take(MyConsumer consumer) {
        consumer.accept(new Object());
    }
}
"""
#: a subinterface declaring nothing over a project interface with one abstract: the closure join, cross-file
A_IFACE = """package {pkg};
public interface A {
    void m(String value);
}
"""
B_IFACE = """package {pkg};
public interface B extends A {
}
"""
#: the same shape with the subinterface declaring a second abstract: two across the closure
B_WITH_N_IFACE = """package {pkg};
public interface B extends A {
    void n(String value);
}
"""
USE_SVC = """package {pkg};
public class Svc {
    public void use(B b) {
        b.m("v");
    }
}
"""
#: the same carrier invoking the subinterface's own method: the two-abstract control is refused by the count, and
#: §6.1's closure-dropped mutant places it only through this invocation
USE_N_SVC = """package {pkg};
public class Svc {
    public void use(B b) {
        b.n("v");
    }
}
"""


def test_a_body_handed_to_a_project_sam_carrier_is_published(tmp_path):
    """Tails A2: ``serve`` over the project ``Handler`` — the rows prove it single, so the obligation passes with
    the placement sentence naming the declared type, the carrier, the line and the body."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation$lambda@35:19, "
            "which doKexNegotiation reaches through serve at line 35, "
            "with the body at line 35 placed at Svc.serve line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_the_project_sam_placement_entry_names_the_declared_type(tmp_path):
    """Tails A2: direct ``placed_bodies()`` read-back — ``type`` is the qualified project type as the ``typed_args``
    row binds it."""
    from deixon_engine.facts import raw as raw_mod
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_IFACE})
    assert raw_mod._Raw(extract(root), root).placed_bodies() == [{
        "function": "fx.KexSession.doKexNegotiation", "line": 35,
        "body": "fx.KexSession.doKexNegotiation$lambda@35:19", "carrier_line": 35,
        "carrier": "fx.Svc.serve", "dispatch": ["fx.Svc.serve/1:fx.Handler"],
        "sam": "handle", "type": "fx.Handler"}]


def test_a_project_sam_redeclaring_tostring_is_published(tmp_path):
    """Tails A2: the ``Handler`` redeclaring ``toString`` beside ``handle`` — ``Object`` signatures do not count."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_TOSTRING_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.serve line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_project_sam_extending_a_pinned_sam_is_published(tmp_path):
    """Tails A2: ``MyConsumer`` extends ``Consumer`` declaring nothing — the pinned-ancestor rule places it with
    ``accept``."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.take(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": TAKE_SVC, "MyConsumer.java": MYCONSUMER_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through take at line 35, "
            "with the body at line 35 placed at Svc.take line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_project_sam_inherited_across_files_is_published(tmp_path):
    """Tails A2: ``B`` extends ``A`` declaring nothing — the closure join walks cross-file and places with the
    inherited method."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.use(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": USE_SVC, "A.java": A_IFACE, "B.java": B_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through use at line 35, "
            "with the body at line 35 placed at Svc.use line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_project_sam_with_a_default_beside_it_is_published(tmp_path):
    """Tails A2: the default method's row falls outside the abstract span — the join attributes precisely."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_DEFAULT_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.serve line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_a_project_sam_carrier_is_published_under_the_fallback(tmp_path):
    """Tails A2 under the fallback: the agreed project type places with no extractor change — the solver-blind twin
    of the first fix."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + CANARY_SITE + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_IFACE, "Canary.java": CANARY},
        package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through serve at line 35, "
            "with the body at line 35 placed at Svc.serve line 35, "
            "before the listener registration at line 37") in got.evidence, got.evidence
    rows = _typed_at(root, "fx.sub", 35)
    assert [t["type"] for t in rows] == ["fx.sub.Handler"], rows
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"


def test_a_project_interface_with_two_abstracts_places_nothing(tmp_path):
    """Tails A2: ``handle`` beside ``close`` — two abstracts, refused as today."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_TWO_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_project_interface_with_overloads_places_nothing(tmp_path):
    """Tails A2: ``run()`` beside ``run(int)`` — the ``params`` count is 2, not 1."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.run(() -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": RUN_SVC, "R.java": RUN_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "run" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_project_interface_with_same_line_overloads_places_nothing(tmp_path):
    """Tails A2: ``void run(); void run(int x);`` on one line — two rows, one line (name count 1, isolating rule 3)."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.run(() -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": RUN_SVC, "R.java": RUN_SAMELINE_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "run" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_default_between_overload_lines_places_nothing(tmp_path):
    """Tails A2: a default method declared between two overload lines — refused over-strict by design (fail-closed):
    the merged span holds a row attributing to no abstract member, so the count fails rather than guessing."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.over(() -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": OVER_SVC, "H.java": OVERSTRICT_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "over" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_project_class_with_one_abstract_places_nothing(tmp_path):
    """Tails A2: a project ``class`` declaring exactly one abstract method — refused by rule 1, and only rule 1."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_CLASS})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_an_empty_project_interface_places_nothing(tmp_path):
    """Tails A2: an empty project interface — zero members prove nothing (rule 2)."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(e -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": EMPTY_SVC, "Empty.java": EMPTY_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_project_sam_with_a_library_ancestor_places_nothing(tmp_path):
    """Tails A2: one own abstract plus a non-pinned library ancestor with abstracts — refused by rule 4, and only
    rule 4."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.serve(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": SERVE_SVC, "Handler.java": HANDLER_LIBANCESTOR_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "serve" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_a_subinterface_adding_an_abstract_places_nothing(tmp_path):
    """Tails A2: ``B`` extends ``A`` declaring ``m`` and declares ``n`` — two abstracts across the closure."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        '        svc.use(x -> kexState.set("RUN"));\n' + REGISTER),
        "Svc.java": USE_N_SVC, "A.java": A_IFACE, "B.java": B_WITH_N_IFACE})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing is published before the registration" in got.missing, got.missing
    assert "use" in got.missing and "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


# -- S0-d: per-overload rows, qualified end to end (0.8.0) -------------------------------------------
#: the S0-d carrier: overload I (``run(Runnable)``) invokes its parameter, overload S
#: (``run(Runnable, boolean)``) stores it. ``Runnable`` is ``java.lang``: no import, both qualify.
S0D_SVC = """package {pkg};
public class Svc {
    private Object held;
    public void run(Runnable update) {
        update.run();
    }
    public void run(Runnable update, boolean flag) {
        held = update;
    }
}
"""

#: C1 (no split): both overloads invoke — the site binds either, placement is the shared behaviour.
S0D_C1_SVC = """package {pkg};
public class Svc {
    public void run(Runnable update) {
        update.run();
    }
    public void run(Runnable update, boolean flag) {
        update.run();
    }
}
"""


def _s0d_unread_session(body: str) -> str:
    """The handed session with a second state nothing reads (C5): the field shifts the publisher body to 36."""
    out = _handed_session(body).replace(
        'private final AtomicReference<String> kexState = new AtomicReference<>("DONE");',
        'private final AtomicReference<String> kexState = new AtomicReference<>("DONE");\n'
        '    private final AtomicReference<String> unread = new AtomicReference<>("DONE");')
    assert out.splitlines()[35].strip() == body.splitlines()[0].strip(), "the C5 body starts at line 36"
    return out


def _s0d_owner(root, package: str, line: int) -> dict:
    """The publisher's carrier call row at ``line``: the owner ``placed_bodies`` pairs."""
    from deixon_engine.index.java import extract
    fn = f"{package}.KexSession.doKexNegotiation"
    calls = [c for f in extract(root)["functions"] if f["q"] == fn for c in f["calls"]]
    owners = [c for c in calls if c.get("line") == line and c.get("status") == "proj"
              and c.get("method") == "run"]
    assert len(owners) == 1, [(c.get("line"), c.get("method"), c.get("status")) for c in calls]
    return owners[0]


def _s0d_sigs(root, package: str) -> list:
    """The carrier's overload signatures as qualified keys, in side-table order."""
    from deixon_engine.index.java import extract
    return sorted(r["q"] for r in extract(root).get("overload_rows", [])
                  if r["q"].startswith(f"{package}.Svc.run/"))


def _s0d_row(root, key: str) -> dict:
    """One side-table row by qualified key."""
    from deixon_engine.index.java import extract
    (row,) = [r for r in extract(root).get("overload_rows", []) if r["q"] == key]
    return row


def _s0d_placed(root) -> list:
    """The ``placed_bodies`` entries, read off the extractor's output through the facts join."""
    from deixon_engine.index.java import extract
    from deixon_engine.facts import raw as raw_mod
    return raw_mod._Raw(extract(root), root).placed_bodies()


def _s0d_answers(module, root, package: str):
    """The obligations through a (possibly mutant) ``raw`` module: extract, build inputs, decide."""
    from deixon_engine.index.java import JAR, extract
    inputs = module.inputs_from_raw(extract(root, JAR), root)
    actors = {k: f"{package}.KexSession.{v}" for k, v in
              (("entry", "messageReceived"), ("publisher", "doKexNegotiation"),
               ("writer", "performKexNegotiation"), ("sink", "handleKexMessage"))}
    return {o.id: o for o in facts_mod.from_inputs(inputs, actors, root=root,
                                                   sink_line=_fsink_line(root, package))}


def test_s0d_a_site_binding_the_invoking_overload_is_placed(tmp_path):
    """S0-d (+): all five hold and the site binds overload I — placement follows the overload called.

    Records the two signatures, the site's ``qtarget``, the side-table row read (the entry's dispatch)
    and the verdict. The carrier sentence stays merged: the qualified bind is in the rows, not the words."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_SVC})
    assert _s0d_sigs(root, "fx") == ["fx.Svc.run/1:java.lang.Runnable",
                                     "fx.Svc.run/2:java.lang.Runnable,boolean"]
    assert _s0d_owner(root, "fx", 35)["qtarget"] == "fx.Svc.run/1:java.lang.Runnable"
    assert [c.get("method") for c in _s0d_row(root, "fx.Svc.run/1:java.lang.Runnable")["calls"]] == ["run"]
    assert _s0d_row(root, "fx.Svc.run/2:java.lang.Runnable,boolean")["calls"] == []
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.run/1:java.lang.Runnable"], entry
    assert entry["carrier"] == "fx.Svc.run", entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("which doKexNegotiation reaches through run at line 35, "
            "with the body at line 35 placed at Svc.run line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_s0d_a_site_binding_the_storing_overload_is_unplaced(tmp_path):
    """S0-d (−): all five hold and the site binds overload S — unplaced and refused.

    The two-argument site reaches the join under tails B1's condition (1) and is refused by the invocation
    proof (the S row holds the store and no invoke), where before B1 condition (1) refused it (as §5.6). The
    refusal names the call (the merged sentence, as §5.3) while the test names the overload through the
    ``qtarget``."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"), true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    assert _s0d_sigs(root, "fx") == ["fx.Svc.run/1:java.lang.Runnable",
                                     "fx.Svc.run/2:java.lang.Runnable,boolean"]
    assert _s0d_owner(root, "fx", 35)["qtarget"] == "fx.Svc.run/2:java.lang.Runnable,boolean"
    assert _s0d_row(root, "fx.Svc.run/2:java.lang.Runnable,boolean")["calls"] == []
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "the guard does not validate it" in got.missing, got.missing
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_s0d_c1_unanimous_overloads_place_through_the_bound_row(tmp_path):
    """C1 (no split): both overloads invoke — the site binds I and placement is the shared behaviour."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_C1_SVC})
    assert _s0d_sigs(root, "fx") == ["fx.Svc.run/1:java.lang.Runnable",
                                     "fx.Svc.run/2:java.lang.Runnable,boolean"]
    assert _s0d_owner(root, "fx", 35)["qtarget"] == "fx.Svc.run/1:java.lang.Runnable"
    assert [c.get("method") for c in _s0d_row(root, "fx.Svc.run/1:java.lang.Runnable")["calls"]] == ["run"]
    assert [c.get("method") for c in _s0d_row(root, "fx.Svc.run/2:java.lang.Runnable,boolean")["calls"]] == ["run"]
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.run/1:java.lang.Runnable"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("with the body at line 35 placed at Svc.run line 35, "
            "before the listener registration at line 36") in got.evidence, got.evidence


def test_s0d_c2_an_unproven_bind_reads_merged(tmp_path):
    """C2 (solver fails): the site's target overload is unproven — ``qtarget`` null, merged behaviour.

    Under the mismatch layout the solver fires nothing (the canary's row is absent, proving it); the split
    arities prove no fallback row either, so the merged path finds no type and refuses. The residual stays
    open for this site in the merged sense only — disclosed here, not closed."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + CANARY_SITE + REGISTER),
        "Svc.java": S0D_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    assert _s0d_owner(root, "fx.sub", 35)["qtarget"] is None
    assert _typed_at(root, "fx.sub", 35) == []
    assert _typed_at(root, "fx.sub", 36) == [], "the canary proves the fallback fired"
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def test_s0d_c3_binding_the_invoker_again_places(tmp_path):
    """C3 (site binds the invoker): the (+)-shaped control — the C3 negation IS the (+)-shape, kept so every
    conjunct has its skeleton. Same tree as (+), asserted through the bind it records."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_SVC})
    assert _s0d_owner(root, "fx", 35)["qtarget"] == "fx.Svc.run/1:java.lang.Runnable"
    (entry,) = _s0d_placed(root)
    assert entry["dispatch"] == ["fx.Svc.run/1:java.lang.Runnable"], entry
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence


def test_s0d_c4_a_body_publishing_nothing_passes_without_placement(tmp_path):
    """C4 (no publication): the body publishes nothing — the direct write passes, placement irrelevant."""
    root = ftree(tmp_path, {"KexSession.java": _handed_session(
        "        kexState.set(\"RUN\");\n"
        "        svc.run(() -> {}, true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    assert _s0d_owner(root, "fx", 36)["qtarget"] == "fx.Svc.run/2:java.lang.Runnable,boolean"
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert ("kexState is written in doKexNegotiation at line 35, "
            "before the listener registration at line 37") in got.evidence, got.evidence
    assert "placed at" not in got.evidence, got.evidence


def test_s0d_c5_an_unread_publication_is_unplaced(tmp_path):
    """C5 (read side misaligns): the body publishes a state nothing reads — unplaced and refused.

    The S-bind already unplaces the site (condition (1)), so the misaligned read cannot move the verdict;
    it is recorded structurally instead — nothing outside the publication line reads the state."""
    from deixon_engine.index.java import extract
    root = ftree(tmp_path, {"KexSession.java": _s0d_unread_session(
        "        svc.run(() -> unread.set(\"RUN\"), true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    assert _s0d_owner(root, "fx", 36)["qtarget"] == "fx.Svc.run/2:java.lang.Runnable,boolean"
    raw = extract(root)
    other_reads = [a["line"] for f in raw["functions"] for a in f["accesses"]
                   if a["rw"] == "read" and a["state"] == "fx.KexSession.unread" and a["line"] != 36]
    assert other_reads == [], other_reads
    assert _s0d_placed(root) == []
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record no hand-off for that call" in got.missing, got.missing
    assert "placed at" not in got.missing, got.missing


def _probe_s0d_positive_places_through_the_qualified_row(module, context) -> None:
    """The (+) test's own assertion: placed, through the I row, with the pass verdict."""
    from deixon_engine.index.java import JAR, extract
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_SVC})
    entries = module.inputs_from_raw(extract(root, JAR), root).facts._derived["placed_bodies"]
    assert len(entries) == 1, entries
    assert entries[0]["dispatch"] == ["fx.Svc.run/1:java.lang.Runnable"], entries[0]
    got = _s0d_answers(module, root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence


def _probe_s0d_negative_refuses_unbound(module, context) -> None:
    """The (−) verdict without the S-bind: it must fail, so the bind record is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"), true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert _s0d_owner(root, "fx", 35)["qtarget"] is None


def _probe_s0d_c1_places_unbound(module, context) -> None:
    """The C1 verdict without the I-bind: it must fail, so the bind record is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_C1_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert _s0d_owner(root, "fx", 35)["qtarget"] is None


def _probe_s0d_c2_refuses_bound(module, context) -> None:
    """The C2 verdict with a bound site: it must fail, so the null bind is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + CANARY_SITE + REGISTER),
        "Svc.java": S0D_SVC, "Canary.java": CANARY}, package="fx.sub", under=MISMATCH_DIR)
    got = _fobligations(root, "fx.sub")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert _s0d_owner(root, "fx.sub", 35)["qtarget"] is not None


def _probe_s0d_c3_places_unbound(module, context) -> None:
    """The C3 verdict without the I-bind: it must fail, so the bind record is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        svc.run(() -> kexState.set(\"RUN\"));\n" + REGISTER),
        "Svc.java": S0D_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert _s0d_owner(root, "fx", 35)["qtarget"] is None


def _probe_s0d_c4_passes_unbound(module, context) -> None:
    """The C4 verdict without the S-bind: it must fail, so the bind record is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _handed_session(
        "        kexState.set(\"RUN\");\n"
        "        svc.run(() -> {}, true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is True, got.evidence
    assert _s0d_owner(root, "fx", 36)["qtarget"] is None


def _probe_s0d_c5_refuses_unbound(module, context) -> None:
    """The C5 verdict without the S-bind: it must fail, so the bind record is load-bearing."""
    root = ftree(context.root, {"KexSession.java": _s0d_unread_session(
        "        svc.run(() -> unread.set(\"RUN\"), true);\n" + REGISTER),
        "Svc.java": S0D_SVC})
    got = _fobligations(root, "fx")["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert _s0d_owner(root, "fx", 36)["qtarget"] is None


S0D_QTARGET_IGNORED = Mutation(
    name="the qualified bind unread (the S0-d positive merged again)",
    target="raw",
    old='                qt = owner.get("qtarget")\n',
    new='                qt = None\n',
    test="test_s0d_a_site_binding_the_invoking_overload_is_placed",
    probe=_probe_s0d_positive_places_through_the_qualified_row,
)

S0D_DISPATCH_MERGED = Mutation(
    name="the qualified dispatch dropped (merged dispatch at a bound site)",
    target="raw",
    old='                    targets = self._dispatch_qualified(owner["targets"][0], qualifier)\n',
    new='                    targets = self.dispatch(owner["targets"])\n',
    test="test_s0d_a_site_binding_the_invoking_overload_is_placed",
    probe=_probe_s0d_positive_places_through_the_qualified_row,
)

S0D_SIDETABLE_TYPED_DROPPED = Mutation(
    name="the side-table typed rows dropped (the S0-d positive unplaced)",
    target="raw",
    old=('                    typed_here = [t for row in self.overload_rows.values()\n'
         '                                  for t in row.get("typed_args", [])]\n'),
    new='                    typed_here = []\n',
    test="test_s0d_a_site_binding_the_invoking_overload_is_placed",
    probe=_probe_s0d_positive_places_through_the_qualified_row,
)

S0D_NEGATIVE_BIND = Mutation(
    name="the storing bind unrecorded (the S0-d negative refuses unbound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_a_site_binding_the_storing_overload_is_unplaced",
    probe=_probe_s0d_negative_refuses_unbound,
    kind="weakening",
)

S0D_C1_BIND = Mutation(
    name="the invoking bind unrecorded (C1 places unbound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_c1_unanimous_overloads_place_through_the_bound_row",
    probe=_probe_s0d_c1_places_unbound,
    kind="weakening",
)

S0D_C2_BIND = Mutation(
    name="the unproven bind bound (C2 refuses bound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_c2_an_unproven_bind_reads_merged",
    probe=_probe_s0d_c2_refuses_bound,
    kind="weakening",
)

S0D_C3_BIND = Mutation(
    name="the invoking bind unrecorded (C3 places unbound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_c3_binding_the_invoker_again_places",
    probe=_probe_s0d_c3_places_unbound,
    kind="weakening",
)

S0D_C4_BIND = Mutation(
    name="the storing bind unrecorded (C4 passes unbound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_c4_a_body_publishing_nothing_passes_without_placement",
    probe=_probe_s0d_c4_passes_unbound,
    kind="weakening",
)

S0D_C5_BIND = Mutation(
    name="the storing bind unrecorded (C5 refuses unbound)",
    target="raw",
    old="",
    new="",
    test="test_s0d_c5_an_unread_publication_is_unplaced",
    probe=_probe_s0d_c5_refuses_unbound,
    kind="weakening",
)

S0D_MUTATIONS = [
    S0D_QTARGET_IGNORED,
    S0D_DISPATCH_MERGED,
    S0D_SIDETABLE_TYPED_DROPPED,
    S0D_NEGATIVE_BIND,
    S0D_C1_BIND,
    S0D_C2_BIND,
    S0D_C3_BIND,
    S0D_C4_BIND,
    S0D_C5_BIND,
]


@pytest.mark.parametrize("row", S0D_MUTATIONS, ids=[row.name for row in S0D_MUTATIONS])
def test_every_mutation_of_the_overload_rows_fails_the_named_test(row, tmp_path):
    """Rule 12, for the overload joins: one qualified read removed, and the named test must go red under it.

    The probe is the named test's own assertion, and it runs twice: it must pass on the shipped module, so a probe
    that fails whatever the code says cannot stand in for a mutation, and it must raise under the mutant. ``measure``
    refuses a row whose patch no longer matches exactly once."""
    assert row.test in _definitions(_this_modules_source()), \
        f"{row.name} names no test in this module: {row.test}"
    verdict = measure(row, tmp_path / "mutation", {})
    assert verdict.bit, verdict.detail


def test_async_transport_reads_a_call_into_a_callee_that_blocks(tmp_path):
    """F4: a wait reached through a helper is a wait the publisher makes.

    The Java extractor records no blocking row at all, so this branch is measured on the table it would read: a
    publisher whose call after the registration reaches a callee the tree records as blocking is refused, and the
    row that carries the callee's blocking is the publisher's own call, at its own line."""
    from types import SimpleNamespace

    def tree_facts(*, via):
        return {"Fx.publish": {"line": 10, "file": FX_PUBLISH_FILE, "calls": [
            {"line": 12, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
            {"line": 12, "text": "lambda", "status": "arg", "targets": ["Fx.publish$lambda@12:31"]},
            {"line": 13, "text": "helper()", "status": "proj", "targets": ["Fx.helper"]},
        ], "blocking": [], "blocks_via": ([{"line": 13, "callee": "Fx.helper", "ops": ["wait"]}] if via else [])},
            # the tree names a blocking call of its own elsewhere, so "not recorded as blocking" is a fact here and
            # not the extractor's silence
            "Fx.helper": {"line": 40, "calls": [], "accesses": [],
                          "blocking": [{"line": 41, "call": "latch.await()"}], "blocks_via": []},
            "Fx.assign": {"line": 30, "calls": [], "accesses": []},
            "Fx.publish$lambda@12:31": {"line": 12, "calls": [
                {"line": 12, "text": "assign()", "status": "proj", "targets": ["Fx.assign"]}], "accesses": []}}

    actors = {"publisher": "Fx.publish", "writer": "Fx.assign"}
    root = tmp_path / "via"
    (root / "fx").mkdir(parents=True)
    (root / FX_PUBLISH_FILE).write_text(_fx_publish_source("// settle the helper", "helper();"))
    quiet = facts_mod.from_inputs(SimpleNamespace(facts=SimpleNamespace(functions=tree_facts(via=False))),
                                  actors, root=root)
    got = {o.id: o for o in quiet}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)

    waits = facts_mod.from_inputs(SimpleNamespace(facts=SimpleNamespace(functions=tree_facts(via=True))),
                                 actors, root=root)
    got = {o.id: o for o in waits}["async-transport"]
    assert got.passed is False and "blocks after it" in got.evidence, (got.evidence, got.missing)


# -- the widened registration table, and the close( word boundary (0.8.0 D7) -------------------------
# D7 widens the async-transport registration table with the JDK completion-stage family — ``thenApply``,
# ``thenCombine``, ``thenCompose``, ``handle``, ``exceptionally``, ``exceptionallyCompose``, and the Async-twin
# rule — and unifies both close readers on the ``_CLOSE`` boundary the region reader already used. Each item
# below is numbered R1–R18 / C1–C6 after the design's §5; each fails if its own clause is removed. The
# registration items come in both polarities per verb: the positive proves the verb registers, the negative
# proves the arg conjunct still binds it. Nothing here is a real tree: every fixture derives ``SESSION`` (or
# ``CLOSING_SESSION``) by swapping one registration or close for the spelling under test.

def _d7_session(registration: str, *, fields: str = "", helpers: str = "") -> str:
    """``SESSION`` with its publisher's ``addListener`` registration swapped for ``registration`` (D7 §5).

    ``fields`` go beside ``kexFuture`` (R2's ``other``); ``helpers`` go above ``exceptionCaught`` (R15's
    project methods). The rest of the tree — the publication, the sink, the writer — is untouched, so the
    verdict below answers the registration alone."""
    src = SESSION
    if fields:
        src = src.replace("    private Object kexFuture = new Object();",
                          "    private Object kexFuture = new Object();\n" + fields)
    if helpers:
        src = src.replace("    public void exceptionCaught", helpers + "\n    public void exceptionCaught")
    return src.replace(PUBLISHER, PUBLISHER.replace("""        kexFuture.addListener(f -> {
            performKexNegotiation();
        });""", registration))


#: The refusal every D7 negative pins, spelled out here rather than read from the fact: a byte that moves in
#: either sentence fails these, which is what §8's "missing-string bytes stay byte-identical" means.
D7_NO_REGISTRATION_EVIDENCE = \
    "no registration of performKexNegotiation as a completion listener in doKexNegotiation"
#: The two cause-free miss sentences, one per miss mode (R4): no verb call at all (mode A), or a verb call that no
#: writer-reaching argument pairs with (mode B). A single sentence for both is false for N-A/N-B and the
#: closed-list case, so the refusal names only what was checked and never asserts an inline cause.
D7_NO_REGISTRATION_MISSING_NO_VERB = \
    "no call in doKexNegotiation registers performKexNegotiation as a completion listener"
D7_NO_REGISTRATION_MISSING_UNPAIRED = \
    "no completion-listener call in doKexNegotiation is paired with an argument that reaches " \
    "performKexNegotiation as its callback"

R1_THEN_APPLY = _d7_session("""        kexFuture.thenApply(v -> {
            performKexNegotiation();
            return null;
        });""")
assert "thenApply(v -> {" in R1_THEN_APPLY and "addListener" not in R1_THEN_APPLY

#: R2's two-arg shape, the callback second: the field ``other`` it reads sits on the registration's own line,
#: so this tree registers and then fails the no-wait-after conjunct — never "no registration" (§5 parenthetical).
R2_THEN_COMBINE = _d7_session("""        kexFuture.thenCombine(other, (a, b) -> {
            performKexNegotiation();
        });""", fields="    private Object other = new Object();\n")
assert "thenCombine(other, (a, b) -> {" in R2_THEN_COMBINE and "addListener" not in R2_THEN_COMBINE

R3_THEN_COMPOSE = _d7_session("""        kexFuture.thenCompose(v -> {
            performKexNegotiation();
            return other;
        });""", fields="    private Object other = new Object();\n")
assert "thenCompose(v -> {" in R3_THEN_COMPOSE and "addListener" not in R3_THEN_COMPOSE

R4_HANDLE = _d7_session("""        kexFuture.handle((v, ex) -> {
            performKexNegotiation();
            return null;
        });""")
assert ".handle((v, ex) -> {" in R4_HANDLE and "addListener" not in R4_HANDLE

#: R5's window is path-conditional — the writer runs only on exceptional completion — and the evidence quotes
#: the call text, so a reader of it sees which verb installed the callback.
R5_EXCEPTIONALLY = _d7_session("""        kexFuture.exceptionally(ex -> {
            performKexNegotiation();
            return d;
        });""", fields="    private Object d = new Object();\n")
assert "exceptionally(ex -> {" in R5_EXCEPTIONALLY and "addListener" not in R5_EXCEPTIONALLY

R6_EXCEPTIONALLY_COMPOSE = _d7_session("""        kexFuture.exceptionallyCompose(ex -> {
            performKexNegotiation();
            return other;
        });""", fields="    private Object other = new Object();\n")
assert "exceptionallyCompose(ex -> {" in R6_EXCEPTIONALLY_COMPOSE
assert "addListener" not in R6_EXCEPTIONALLY_COMPOSE

#: R7's twin rule, both halves the table covers singly: ``thenApplyAsync`` by its base verb, ``handleAsync``
#: listed outright (``handle``'s boundary would not catch it).
R7_THEN_APPLY_ASYNC = _d7_session("""        kexFuture.thenApplyAsync(v -> {
            performKexNegotiation();
            return null;
        });""")
R7_HANDLE_ASYNC = _d7_session("""        kexFuture.handleAsync((v, ex) -> {
            performKexNegotiation();
            return null;
        });""")
assert "thenApplyAsync(v -> {" in R7_THEN_APPLY_ASYNC and "addListener" not in R7_THEN_APPLY_ASYNC
assert "handleAsync((v, ex) -> {" in R7_HANDLE_ASYNC and "addListener" not in R7_HANDLE_ASYNC


@requires_java
def test_a_thenApply_callback_that_reaches_the_writer_registers(tmp_path):
    """R1: ``thenApply`` differs from the listed ``thenAccept`` only in returning a value, and the obligation
    asks when the writer runs, not what it returns. Fails "no registration" if the verb leaves the table."""
    got = _obligations(tree(tmp_path, R1_THEN_APPLY))["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "thenApply(" in got.evidence, got.evidence


@requires_java
def test_a_thenCombine_callback_in_second_position_registers(tmp_path):
    """R2: the bifunction runs when *both* futures complete, and the arg loop tries every arg — but the field
    ``other`` read on the registration line trips no-wait-after, so this tree registers and fails there, never
    on "no registration". Fails "no registration" if the verb (or multi-arg callbacks) goes unhandled."""
    got = _obligations(tree(tmp_path, R2_THEN_COMBINE))["async-transport"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "registers performKexNegotiation as a callback" in got.evidence, got.evidence
    assert "thenCombine(" in got.evidence, got.evidence
    assert "no registration" not in got.evidence, got.evidence
    assert "cannot say whether it waits" in got.missing, got.missing


@requires_java
def test_a_thenCompose_callback_registers(tmp_path):
    """R3: same deferral as ``thenApply``, composing shape. Fails "no registration" if the verb leaves the table."""
    got = _obligations(tree(tmp_path, R3_THEN_COMPOSE))["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "thenCompose(" in got.evidence, got.evidence


@requires_java
def test_a_handle_callback_registers(tmp_path):
    """R4: the bifunction runs on completion on both paths. Fails "no registration" if the verb leaves the table."""
    got = _obligations(tree(tmp_path, R4_HANDLE))["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert ".handle(" in got.evidence, got.evidence


@requires_java
def test_an_exceptionally_callback_registers(tmp_path):
    """R5: runs on exceptional completion only, and never inline in the publisher. Fails "no registration" if the
    verb leaves the table."""
    got = _obligations(tree(tmp_path, R5_EXCEPTIONALLY))["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "exceptionally(" in got.evidence, got.evidence


@requires_java
def test_an_exceptionallyCompose_callback_registers(tmp_path):
    """R6: ``exceptionally``'s composing twin. Fails "no registration" if the verb leaves the table."""
    got = _obligations(tree(tmp_path, R6_EXCEPTIONALLY_COMPOSE))["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "exceptionallyCompose(" in got.evidence, got.evidence


@requires_java
def test_an_async_twin_registers_by_the_twin_rule(tmp_path):
    """R7: each twin runs its callback at completion in a pool or executor — at least as deferred as its sync twin —
    so one rule covers all six. Fails "no registration" if the twin rule is dropped."""
    for name, source, verb in (("thenApplyAsync", R7_THEN_APPLY_ASYNC, "thenApplyAsync("),
                               ("handleAsync", R7_HANDLE_ASYNC, "handleAsync(")):
        got = _obligations(tree(tmp_path / name, source))["async-transport"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert verb in got.evidence, (name, got.evidence)


#: The R8–R14 shape: the writer called synchronously before, the callback reaching only ``validateKexState`` — a
#: real target that never reaches the writer, so the refusal proves the arg conjunct bound the verb rather than
#: the callback reaching nothing at all. Each passes wrongly if the verb alone sufficed.
R8_THEN_APPLY_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.thenApply(v -> {
            validateKexState();
            return null;
        });""")
assert "performKexNegotiation();\n        kexFuture.thenApply" in R8_THEN_APPLY_UNREACHED

R9_THEN_COMBINE_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.thenCombine(other, (a, b) -> {
            validateKexState();
        });""", fields="    private Object other = new Object();\n")
assert "thenCombine(other, (a, b) -> {" in R9_THEN_COMBINE_UNREACHED

R10_THEN_COMPOSE_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.thenCompose(v -> {
            validateKexState();
            return other;
        });""", fields="    private Object other = new Object();\n")
assert "thenCompose(v -> {" in R10_THEN_COMPOSE_UNREACHED

R11_HANDLE_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.handle((v, ex) -> {
            validateKexState();
            return null;
        });""")
assert ".handle((v, ex) -> {" in R11_HANDLE_UNREACHED

R12_EXCEPTIONALLY_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.exceptionally(ex -> {
            validateKexState();
            return d;
        });""", fields="    private Object d = new Object();\n")
assert "exceptionally(ex -> {" in R12_EXCEPTIONALLY_UNREACHED

R13_EXCEPTIONALLY_COMPOSE_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.exceptionallyCompose(ex -> {
            validateKexState();
            return other;
        });""", fields="    private Object other = new Object();\n")
assert "exceptionallyCompose(ex -> {" in R13_EXCEPTIONALLY_COMPOSE_UNREACHED

R14_HANDLE_ASYNC_UNREACHED = _d7_session("""        performKexNegotiation();
        kexFuture.handleAsync((v, ex) -> {
            validateKexState();
            return null;
        });""")
assert "handleAsync((v, ex) -> {" in R14_HANDLE_ASYNC_UNREACHED


def _d7_refused(source: str, tmp_path, missing) -> tuple:
    """The async-transport verdict on ``source``, which must be the byte-identical "no registration" refusal.

    ``missing`` is the miss-mode sentence this fixture expects (mode A for no verb call, mode B for an unpaired
    verb call); each caller names it, so the two modes never share a pin."""
    got = _obligations(tree(tmp_path, source))["async-transport"]
    assert got.passed is False, (got.evidence, got.missing)
    assert got.evidence == D7_NO_REGISTRATION_EVIDENCE, got.evidence
    assert got.missing == missing, got.missing
    return got


@requires_java
def test_a_thenApply_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R8: the verb alone never registers — the writer is called synchronously before, and the callback does
    unrelated work. Passes wrongly if the arg conjunct is dropped."""
    _d7_refused(R8_THEN_APPLY_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_thenCombine_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R9: the two-arg shape binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R9_THEN_COMBINE_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_thenCompose_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R10: the composing shape binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R10_THEN_COMPOSE_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_handle_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R11: the boundary-matched verb binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R11_HANDLE_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_an_exceptionally_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R12: the exceptional-path verb binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R12_EXCEPTIONALLY_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_an_exceptionallyCompose_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R13: the composing twin binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R13_EXCEPTIONALLY_COMPOSE_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_handleAsync_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """R14: the listed twin binds the conjunct too. Passes wrongly if the verb alone sufficed."""
    _d7_refused(R14_HANDLE_ASYNC_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


#: R15's adversarial spellings: project methods whose lambdas reach the writer, so only the ``\b…\(`` boundary
#: stands between them and a false registration. (The sink's own ``handleKexMessage`` is the same check in
#: every fixture already.)
R15_HANDLE_ADVERSARIAL = _d7_session("""        handleState(x -> {
            performKexNegotiation();
        });
        mishandle(x -> {
            performKexNegotiation();
        });""", helpers="""    private void handleState(Object x) {
    }

    private void mishandle(Object x) {
    }
""")
assert "handleState(x -> {" in R15_HANDLE_ADVERSARIAL
assert "mishandle(x -> {" in R15_HANDLE_ADVERSARIAL
assert R15_HANDLE_ADVERSARIAL.count("performKexNegotiation();") == 2, "both lambdas must reach the writer"

#: R16 pins the exclusion: a cold source runs synchronously on the subscribing thread, so bare ``subscribe``
#: stays a false-FAIL rather than becoming a false-PASS. Moves only under the subscribe+scheduler follow-up.
R16_SUBSCRIBE_EXCLUDED = _d7_session("""        mono.subscribe(v -> {
            performKexNegotiation();
        });""", fields="    private Object mono = new Object();\n")
assert "mono.subscribe(v -> {" in R16_SUBSCRIBE_EXCLUDED

#: R17's adversarial pin for that follow-up: ``unsubscribe(`` contains ``subscribe(``, so the follow-up's
#: boundary rule has a fixture waiting for it.
R17_UNSUBSCRIBE = _d7_session("""        sub.unsubscribe(listener);""",
                               fields="    private Object sub = new Object();\n"
                                      "    private Object listener = new Object();\n")
assert "sub.unsubscribe(listener);" in R17_UNSUBSCRIBE

#: R18's shape under its own design (R-02 Guava): the static combinator with the callback at its argument
#: position registers, so the fixture reads as a bare statement — the assigned form would publish ``kexFuture``
#: on the registration's own line — and the test below asserts the pass sentence.
R18_GUAVA_TRANSFORM = _d7_session("""        Futures.transform(f, v -> {
            performKexNegotiation();
        }, pool);""", fields="    private Object f = new Object();\n"
                                    "    private Object pool = new Object();\n")
assert "Futures.transform(f, v -> {" in R18_GUAVA_TRANSFORM
assert "kexFuture = Futures" not in R18_GUAVA_TRANSFORM


@requires_java
def test_handle_prefixed_project_methods_are_no_registration(tmp_path):
    """R15: ``handleState(`` and ``mishandle(`` with writer-reaching lambdas still refuse — the boundary holds.
    Passes wrongly (or refuses for another conjunct) if ``handle`` is matched by bare substring."""
    _d7_refused(R15_HANDLE_ADVERSARIAL, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_bare_subscribe_is_no_registration(tmp_path):
    """R16: cold-sync execution means bare ``subscribe`` is not deferral evidence. Passes wrongly if the verb is
    smuggled into the table without scheduler evidence."""
    _d7_refused(R16_SUBSCRIBE_EXCLUDED, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_unsubscribe_is_no_registration(tmp_path):
    """R17: the follow-up's boundary warning, pinned ahead of it."""
    _d7_refused(R17_UNSUBSCRIBE, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_guava_transform_registers_at_its_callback_position(tmp_path):
    """R18, moved under its own design (R-02 Guava): the static combinator with the callback at its argument
    position registers, and the subject reads are the registration's own. Refuses if the gate is dropped."""
    got = _obligations(tree(tmp_path, R18_GUAVA_TRANSFORM))
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert "registers performKexNegotiation as a callback at line 35" in at.evidence, at.evidence
    assert "Futures.transform(" in at.evidence, at.evidence
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener "
                           "registration at line 35, and validateKexState on the path to handleKexMessage "
                           "reads it before it reaches the fault line"), pb.evidence


# -- R-02 registration follow-ups: subscribe+scheduler, Guava statics, complete-before (0.8.0) --------
# The three items D7 left open (§3.2/§7), in the scope's listed order: a ``subscribe`` chained with a
# scheduler call registers (bare ``subscribe`` and ``unsubscribe`` stay out); the ``Futures.`` static
# combinators register with the callback at its argument position (R18 moves to the pass sentence above, the
# instance ``addCallback`` keeps its bytes); and a carrier completed before the registration refuses, naming
# the completion. Every fixture derives ``_d7_session`` the way R16–R18 do, so each verdict answers the
# registration alone; each test also pins publish-before-assign, which item 3 must not move and items 1–2 move
# only by the listener they newly find.

#: The three cause sentences the complete-before branch refuses with, spelled out here rather than read from
#: the fact: a byte that moves in any of them fails the rows that pin it.
R02_COMPLETE_MISSING_BEFORE = \
    "the carrier completes before the registration, so the completion is not a later event"
R02_COMPLETE_MISSING_MAY = \
    "the carrier may complete before the registration, so the completion may not be a later event"
R02_COMPLETE_MISSING_SAMELINE = \
    "the carrier is completed on the registration's own line, so the completion may not be a later event"


def _r02_no_registration(source: str, tmp_path, missing) -> None:
    """An R-02 negative's two pins: the byte-identical async-transport refusal, and publish-before-assign's
    no-registration refusal beside it."""
    _d7_refused(source, tmp_path, missing)
    pb = _obligations(tree(tmp_path / "pba", source))["publish-before-assign"]
    assert pb.passed is False, pb.evidence
    assert pb.evidence == PBA_NO_REGISTRATION_EVIDENCE, pb.evidence
    assert pb.missing == PBA_NO_REGISTRATION_MISSING, pb.missing


R02_SUB_FIELDS = "    private Object mono = new Object();\n    private Object sched = new Object();\n"

R02_SUB_CHAIN = _d7_session("""        mono.subscribeOn(sched).subscribe(v -> {
            performKexNegotiation();
        });""", fields=R02_SUB_FIELDS)
assert "mono.subscribeOn(sched).subscribe(v -> {" in R02_SUB_CHAIN

R02_SUB_CHAIN_SPLIT = _d7_session("""        mono.subscribeOn(sched)
            .subscribe(v -> {
                performKexNegotiation();
            });""", fields=R02_SUB_FIELDS)
assert "mono.subscribeOn(sched)\n            .subscribe(v -> {" in R02_SUB_CHAIN_SPLIT

R02_SUB_PUBLISHON = _d7_session("""        mono.publishOn(sched).subscribe(v -> {
            performKexNegotiation();
        });""", fields=R02_SUB_FIELDS)
assert "mono.publishOn(sched).subscribe(v -> {" in R02_SUB_PUBLISHON

R02_SUB_OBSERVEON = _d7_session("""        mono.observeOn(sched).subscribe(v -> {
            performKexNegotiation();
        });""", fields=R02_SUB_FIELDS)
assert "mono.observeOn(sched).subscribe(v -> {" in R02_SUB_OBSERVEON

#: The discarded operator: the twin's stream value is dropped, so the subscribed original is cold and the
#: refusal is the true answer, not a residual.
R02_SUB_SEPARATE = _d7_session("""        mono.subscribeOn(sched);
        mono.subscribe(v -> {
            performKexNegotiation();
        });""", fields=R02_SUB_FIELDS)
assert "mono.subscribeOn(sched);\n        mono.subscribe(v -> {" in R02_SUB_SEPARATE

#: The named residual: genuinely deferred, but tying the reassignment needs dataflow the facts do not carry.
R02_SUB_REASSIGNED = _d7_session("""        mono = mono.subscribeOn(sched);
        mono.subscribe(v -> {
            performKexNegotiation();
        });""", fields=R02_SUB_FIELDS)
assert "mono = mono.subscribeOn(sched);\n        mono.subscribe(v -> {" in R02_SUB_REASSIGNED

R02_SUB_UNREACHED = _d7_session("""        performKexNegotiation();
        mono.subscribeOn(sched).subscribe(v -> {
            validateKexState();
        });""", fields=R02_SUB_FIELDS)
assert "performKexNegotiation();\n        mono.subscribeOn(sched).subscribe(v -> {" in R02_SUB_UNREACHED

#: The trailing spin on the chain's own line: the second ``sched`` read is work beside the registration, which
#: only a first-only exclusion still counts.
R02_SUB_SPIN = _d7_session(
    "        mono.subscribeOn(sched).subscribe(v -> { performKexNegotiation(); }); while (sched.ready) { }",
    fields=R02_SUB_FIELDS)
assert "while (sched.ready) { }" in R02_SUB_SPIN

#: A preceding statement on the chain's line: the exclusion is root-scoped, so the write of ``x`` still counts.
R02_SUB_PRECEDING = _d7_session(
    "        x = 1; mono.subscribeOn(sched).subscribe(v -> { performKexNegotiation(); });",
    fields=R02_SUB_FIELDS + "    private int x = 0;\n")
assert "x = 1; mono.subscribeOn(sched).subscribe(v -> {" in R02_SUB_PRECEDING


@requires_java
def test_a_subscribe_chain_with_a_scheduler_registers(tmp_path):
    """R-02 subscribe: the chained shape is deferral evidence — one line or split, any of the three twins.
    Refuses if the twin conjunct leaves the verb (bare ``subscribe`` registers instead)."""
    for name, source, twin in (("subscribeOn", R02_SUB_CHAIN, "subscribeOn("),
                               ("split", R02_SUB_CHAIN_SPLIT, "subscribeOn("),
                               ("publishOn", R02_SUB_PUBLISHON, "publishOn("),
                               ("observeOn", R02_SUB_OBSERVEON, "observeOn(")):
        root = tree(tmp_path / name, source)
        got = _obligations(root)
        at = got["async-transport"]
        assert at.passed is True, (name, at.evidence, at.missing)
        assert "registers performKexNegotiation as a callback at line 35" in at.evidence, (name, at.evidence)
        assert twin in at.evidence and ".subscribe(" in at.evidence, (name, at.evidence)
        pb = got["publish-before-assign"]
        assert pb.passed is True, (name, pb.evidence)
        assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener "
                               "registration at line 35, and validateKexState on the path to handleKexMessage "
                               "reads it before it reaches the fault line"), (name, pb.evidence)


@requires_java
def test_a_discarded_scheduler_is_no_registration(tmp_path):
    """R-02 subscribe: the twin in a separate statement leaves the subscribed original cold. Registers wrongly
    if the twin is read across statements instead of in the carrier's own text."""
    _r02_no_registration(R02_SUB_SEPARATE, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_reassigned_stream_is_no_registration(tmp_path):
    """R-02 subscribe, the named residual: the reassigned stream is refused for want of dataflow, pinned with
    the note rather than left to prose."""
    _r02_no_registration(R02_SUB_REASSIGNED, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_subscribe_chain_whose_callback_reaches_nothing_is_no_registration(tmp_path):
    """R-02 subscribe: the twin alone never registers — mode B, the arg conjunct binds. Passes wrongly if the
    twin sufficed."""
    _r02_no_registration(R02_SUB_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_spin_on_the_chain_prefix_on_the_line_is_work_beside_it(tmp_path):
    """R-02 subscribe: the prefix exclusion is first-only — the spin's second ``sched`` read still counts.
    Passes wrongly if every prefix read is excluded."""
    got = _obligations(tree(tmp_path, R02_SUB_SPIN))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert "registers performKexNegotiation as a callback at line 35" in at.evidence, at.evidence
    assert "then works on sched (read) at line 35" in at.evidence, at.evidence
    assert "cannot say whether it waits" in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener "
                           "registration at line 35, and validateKexState on the path to handleKexMessage "
                           "reads it before it reaches the fault line"), pb.evidence


@requires_java
def test_a_statement_preceding_the_chain_on_its_line_is_work_beside_it(tmp_path):
    """R-02 subscribe: the prefix exclusion is root-scoped — the write of ``x`` still counts. Passes wrongly
    if the exclusion swallows the line it sits on."""
    got = _obligations(tree(tmp_path, R02_SUB_PRECEDING))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert "registers performKexNegotiation as a callback at line 36" in at.evidence, at.evidence
    assert "then works on x (write) at line 36" in at.evidence, at.evidence
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 35, before the listener "
                           "registration at line 36, and validateKexState on the path to handleKexMessage "
                           "reads it before it reaches the fault line"), pb.evidence


R02_GUAVA_F = "    private Object f = new Object();\n"
R02_GUAVA_FP = R02_GUAVA_F + "    private Object pool = new Object();\n"

R02_GUAVA_2ARG = _d7_session("""        Futures.transform(f, v -> {
            performKexNegotiation();
        });""", fields=R02_GUAVA_F)
assert "Futures.transform(f, v -> {" in R02_GUAVA_2ARG

R02_GUAVA_TRANSFORM_ASYNC = _d7_session("""        Futures.transformAsync(f, v -> {
            performKexNegotiation();
            return null;
        }, pool);""", fields=R02_GUAVA_FP)
assert "Futures.transformAsync(f, v -> {" in R02_GUAVA_TRANSFORM_ASYNC

R02_GUAVA_CATCHING_3 = _d7_session("""        Futures.catching(f, Exception.class, v -> {
            performKexNegotiation();
            return null;
        });""", fields=R02_GUAVA_F)
assert "Futures.catching(f, Exception.class, v -> {" in R02_GUAVA_CATCHING_3

R02_GUAVA_CATCHING_4 = _d7_session("""        Futures.catching(f, Exception.class, v -> {
            performKexNegotiation();
            return null;
        }, pool);""", fields=R02_GUAVA_FP)
assert "Futures.catching(f, Exception.class, v -> {" in R02_GUAVA_CATCHING_4

R02_GUAVA_CATCHING_ASYNC_4 = _d7_session("""        Futures.catchingAsync(f, Exception.class, v -> {
            performKexNegotiation();
            return null;
        }, pool);""", fields=R02_GUAVA_FP)
assert "Futures.catchingAsync(f, Exception.class, v -> {" in R02_GUAVA_CATCHING_ASYNC_4

R02_GUAVA_ADDCALLBACK_FIELDS = _d7_session("""        Futures.addCallback(f, v -> {
            performKexNegotiation();
        }, pool);""", fields=R02_GUAVA_FP)
assert "Futures.addCallback(f, v -> {" in R02_GUAVA_ADDCALLBACK_FIELDS

R02_GUAVA_ADDCALLBACK_LOCALS = _d7_session("""        Object f = new Object();
        Object pool = new Object();
        Futures.addCallback(f, v -> {
            performKexNegotiation();
        }, pool);""")
assert "Object pool = new Object();\n        Futures.addCallback(f, v -> {" in R02_GUAVA_ADDCALLBACK_LOCALS

#: The Spring shape, pinned byte for byte: an instance ``addCallback`` never enters the static gate.
R02_GUAVA_INSTANCE_ADDCALLBACK = _d7_session("""        kexFuture.addCallback(v -> {
            performKexNegotiation();
        });""")
assert "kexFuture.addCallback(v -> {" in R02_GUAVA_INSTANCE_ADDCALLBACK
assert "Futures." not in R02_GUAVA_INSTANCE_ADDCALLBACK

#: The R15-style adversarial twin: the verb without the ``Futures.`` receiver, callback at 1 — only the
#: receiver stands between it and a false registration.
R02_GUAVA_PROJECT_TWIN = _d7_session("""        Object x = new Object();
        Data.transform(x, v -> {
            performKexNegotiation();
        });""")
assert "Data.transform(x, v -> {" in R02_GUAVA_PROJECT_TWIN

R02_GUAVA_CALLBACK_AT_0 = _d7_session("""        Futures.transform(v -> {
            performKexNegotiation();
        }, f, pool);""", fields=R02_GUAVA_FP)
assert "Futures.transform(v -> {" in R02_GUAVA_CALLBACK_AT_0

R02_GUAVA_UNREACHED = _d7_session("""        performKexNegotiation();
        Futures.transform(f, v -> {
            validateKexState();
        });""", fields=R02_GUAVA_F)
assert "performKexNegotiation();\n        Futures.transform(f, v -> {" in R02_GUAVA_UNREACHED

R02_GUAVA_SPIN = _d7_session(
    "        Futures.transform(f, v -> { performKexNegotiation(); }, pool); while (pool.ready) { }",
    fields=R02_GUAVA_FP)
assert "while (pool.ready) { }" in R02_GUAVA_SPIN

#: The build-added rows the arity and narrowing mutations bite on: a callback at 1 with a fourth argument, and
#: a single-argument static ``addCallback`` — both mode A under the gate.
R02_GUAVA_DEGENERATE_ARITY = _d7_session("""        Futures.transform(f, v -> {
            performKexNegotiation();
        }, pool, extra);""", fields=R02_GUAVA_FP + "    private Object extra = new Object();\n")
assert "}, pool, extra);" in R02_GUAVA_DEGENERATE_ARITY

R02_GUAVA_ADDCALLBACK_1ARG = _d7_session("""        Futures.addCallback(v -> {
            performKexNegotiation();
        });""")
assert "Futures.addCallback(v -> {" in R02_GUAVA_ADDCALLBACK_1ARG


@requires_java
def test_guava_statics_register_at_their_callback_positions(tmp_path):
    """R-02 Guava: the five verbs register — the 2-arg direct form admitted, the catching callback at 2, the
    static ``addCallback`` fields or locals. Each refuses if its gate clause is dropped."""
    rows = (("2arg", R02_GUAVA_2ARG, 34, 33, "Futures.transform("),
            ("transformAsync", R02_GUAVA_TRANSFORM_ASYNC, 35, 34, "Futures.transformAsync("),
            ("catching3", R02_GUAVA_CATCHING_3, 34, 33, "Futures.catching("),
            ("catching4", R02_GUAVA_CATCHING_4, 35, 34, "Futures.catching("),
            ("catchingAsync4", R02_GUAVA_CATCHING_ASYNC_4, 35, 34, "Futures.catchingAsync("),
            ("addCallback-fields", R02_GUAVA_ADDCALLBACK_FIELDS, 35, 34, "Futures.addCallback("),
            ("addCallback-locals", R02_GUAVA_ADDCALLBACK_LOCALS, 34, 31, "Futures.addCallback("))
    for name, source, line, pub, verb in rows:
        root = tree(tmp_path / name, source)
        got = _obligations(root)
        at = got["async-transport"]
        assert at.passed is True, (name, at.evidence, at.missing)
        assert f"registers performKexNegotiation as a callback at line {line}" in at.evidence, \
            (name, at.evidence)
        assert verb in at.evidence, (name, at.evidence)
        pb = got["publish-before-assign"]
        assert pb.passed is True, (name, pb.evidence)
        assert pb.evidence == (f"kexState is written in doKexNegotiation at line {pub}, before the listener "
                               f"registration at line {line}, and validateKexState on the path to "
                               f"handleKexMessage reads it before it reaches the fault line"), (name, pb.evidence)


@requires_java
def test_an_instance_addCallback_keeps_its_verdict_byte_for_byte(tmp_path):
    """R-02 Guava, the Spring regression: the instance shape keeps today's rule byte for byte. Refuses if it is
    routed through the static gate."""
    got = _obligations(tree(tmp_path, R02_GUAVA_INSTANCE_ADDCALLBACK))
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert at.evidence == ("doKexNegotiation registers performKexNegotiation as a callback at line 32 "
                           "('kexFuture.addCallback(v -> { performKexNegotiation(); })') and makes no call and "
                           "touches no state at or after it, so nothing it does once the registration is on "
                           "record is recorded as waiting"), at.evidence
    assert at.missing == "", at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener registration "
                           "at line 32, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_project_transform_is_no_registration(tmp_path):
    """R-02 Guava: the verb without the receiver is not the combinator. Registers wrongly if the ``Futures.``
    receiver is dropped."""
    _r02_no_registration(R02_GUAVA_PROJECT_TWIN, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_callback_away_from_its_position_is_no_registration(tmp_path):
    """R-02 Guava: the callback at 0 is not at the verb's position. Registers wrongly if the position gate is
    dropped."""
    _r02_no_registration(R02_GUAVA_CALLBACK_AT_0, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_static_whose_callback_reaches_nothing_is_no_registration(tmp_path):
    """R-02 Guava: the gate alone never registers — mode B, the arg conjunct binds. Passes wrongly if the gate
    sufficed."""
    _r02_no_registration(R02_GUAVA_UNREACHED, tmp_path, D7_NO_REGISTRATION_MISSING_UNPAIRED)


@requires_java
def test_a_spin_on_the_static_subject_on_the_line_is_work_beside_it(tmp_path):
    """R-02 Guava: the subject exclusion is first-only — the spin's second ``pool`` read still counts. Passes
    wrongly if every subject read is excluded."""
    got = _obligations(tree(tmp_path, R02_GUAVA_SPIN))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert "registers performKexNegotiation as a callback at line 35" in at.evidence, at.evidence
    assert "then works on pool (read) at line 35" in at.evidence, at.evidence
    assert "cannot say whether it waits" in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener "
                           "registration at line 35, and validateKexState on the path to handleKexMessage "
                           "reads it before it reaches the fault line"), pb.evidence


@requires_java
def test_a_degenerate_arity_is_no_registration(tmp_path):
    """R-02 Guava, build-added: the callback at 1 with a fourth argument is not the verb's shape. Registers
    wrongly if the arity check is dropped."""
    _r02_no_registration(R02_GUAVA_DEGENERATE_ARITY, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_a_single_argument_static_addCallback_is_no_registration(tmp_path):
    """R-02 Guava, build-added: the single-argument static ``addCallback`` does not register — there is no
    fallback to the substring rule. Registers wrongly if the narrowing is dropped."""
    _r02_no_registration(R02_GUAVA_ADDCALLBACK_1ARG, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


R02_COMPLETE_ASYNC = _d7_session("""        kexFuture.completeAsync(null);
        kexFuture.thenApply(v -> {
            performKexNegotiation();
            return null;
        });""")
assert "kexFuture.completeAsync(null);" in R02_COMPLETE_ASYNC

R02_COMPLETE_SAMELINE = _d7_session(
    "        kexFuture.complete(null); kexFuture.thenApply(v -> { performKexNegotiation(); return null; });")
assert "kexFuture.complete(null); kexFuture.thenApply(v -> {" in R02_COMPLETE_SAMELINE

R02_COMPLETE_TWO = _d7_session("""        kexFuture.complete(null);
        kexFuture.completeExceptionally(ex);
        kexFuture.thenApply(v -> {
            performKexNegotiation();
            return null;
        });""", fields="    private Object ex = new Object();\n")
assert "kexFuture.completeExceptionally(ex);\n        kexFuture.thenApply" in R02_COMPLETE_TWO

R02_COMPLETE_CROSSITEM = _d7_session("""        f.complete(null);
        Futures.transform(f, v -> {
            performKexNegotiation();
        }, pool);""", fields=R02_GUAVA_FP)
assert "f.complete(null);\n        Futures.transform(f, v -> {" in R02_COMPLETE_CROSSITEM

R02_COMPLETE_AFTER = _d7_session("""        kexFuture.thenApply(v -> {
            performKexNegotiation();
            return null;
        });
        kexFuture.complete(null);""")
assert "});\n        kexFuture.complete(null);" in R02_COMPLETE_AFTER

R02_COMPLETE_MISMATCH = _d7_session("""        g.complete(null);
        f.thenApply(v -> {
            performKexNegotiation();
            return null;
        });""", fields="    private Object f = new Object();\n    private Object g = new Object();\n")
assert "g.complete(null);\n        f.thenApply(v -> {" in R02_COMPLETE_MISMATCH

R02_COMPLETE_NOREG = _d7_session("""        kexFuture.complete(null);
        performKexNegotiation();""")
assert "kexFuture.complete(null);\n        performKexNegotiation();" in R02_COMPLETE_NOREG

#: The deep chain an undecided registration's body reads to its bound without reaching the writer.
R02_COMPLETE_DEEP = """    private void deep1() {
        deep2();
    }

    private void deep2() {
        deep3();
    }

    private void deep3() {
        deep4();
    }

    private void deep4() {
        deep5();
    }

    private void deep5() {
        validateKexState();
    }
"""

R02_COMPLETE_UNDECIDED = _d7_session("""        kexFuture.addListener(f -> {
            deep1();
        });
        kexFuture.complete(null);
        kexFuture.thenApply(v -> {
            performKexNegotiation();
            return null;
        });""", helpers=R02_COMPLETE_DEEP)
assert "deep1();\n        });\n        kexFuture.complete(null);" in R02_COMPLETE_UNDECIDED


@requires_java
def test_a_carrier_completed_before_the_registration_refuses(tmp_path):
    """R-02 complete-before: the §1.3 false-pass closed — each sync family verb refuses with the
    before-sentence, byte-pinned. Passes wrongly if the completion branch is dropped."""
    rows = (("complete", "", "kexFuture.complete(null)", 32, 33, 31),
            ("completeExceptionally", "    private Object ex = new Object();\n",
             "kexFuture.completeExceptionally(ex)", 34, 35, 33),
            ("obtrudeValue", "    private Object v = new Object();\n",
             "kexFuture.obtrudeValue(v)", 34, 35, 33),
            ("obtrudeException", "    private Object ex = new Object();\n",
             "kexFuture.obtrudeException(ex)", 34, 35, 33),
            ("cancel", "", "kexFuture.cancel(true)", 32, 33, 31))
    for verb, fields, call, mline, nline, pline in rows:
        source = _d7_session(f"""        {call};
        kexFuture.thenApply(v -> {{
            performKexNegotiation();
            return null;
        }});""", fields=fields)
        root = tree(tmp_path / verb, source)
        got = _obligations(root)
        at = got["async-transport"]
        assert at.passed is False, (verb, at.evidence, at.missing)
        assert at.evidence == (
            f"doKexNegotiation registers performKexNegotiation as a callback at line {nline} "
            f"('kexFuture.thenApply(v -> {{ performKexNegotiation(); return null; }})') but the carrier "
            f"kexFuture was already completed at line {mline} ('{call}'), so the callback runs inside "
            f"the registration"), (verb, at.evidence)
        assert at.missing == R02_COMPLETE_MISSING_BEFORE, (verb, at.missing)
        pb = got["publish-before-assign"]
        assert pb.passed is True, (verb, pb.evidence)
        assert pb.evidence == (
            f"kexState is written in doKexNegotiation at line {pline}, before the listener registration at "
            f"line {nline}, and validateKexState on the path to handleKexMessage reads it before it reaches "
            f"the fault line"), (verb, pb.evidence)


@requires_java
def test_a_carrier_completed_asynchronously_refuses_with_the_may_sentence(tmp_path):
    """R-02 complete-before: ``completeAsync`` asserts only what was checked — the may-wording, byte-pinned.
    Fails if it is given the sync wording."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_ASYNC))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert at.evidence == ("doKexNegotiation registers performKexNegotiation as a callback at line 33 "
                           "('kexFuture.thenApply(v -> { performKexNegotiation(); return null; })') but the "
                           "carrier kexFuture is completed asynchronously at line 32 "
                           "('kexFuture.completeAsync(null)') and may already be completed, so the callback may "
                           "run inside the registration"), at.evidence
    assert at.missing == R02_COMPLETE_MISSING_MAY, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener registration "
                           "at line 33, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_completion_on_the_registration_line_refuses_with_the_shares_sentence(tmp_path):
    """R-02 complete-before: no span ordering is attempted within the line — the shares-the-line wording,
    byte-pinned. Fails if it reads the before-sentence."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_SAMELINE))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert at.evidence == ("doKexNegotiation registers performKexNegotiation as a callback at line 32 "
                           "('kexFuture.thenApply(v -> { performKexNegotiation(); return null; })') but the "
                           "carrier kexFuture is completed on the registration's own line 32 "
                           "('kexFuture.complete(null)'), so the callback may run inside the registration"), \
        at.evidence
    assert at.missing == R02_COMPLETE_MISSING_SAMELINE, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener registration "
                           "at line 32, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_two_completions_cite_the_earliest_line(tmp_path):
    """R-02 complete-before: several completions cite the earliest line."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_TWO))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert "was already completed at line 34 ('kexFuture.complete(null)')" in at.evidence, at.evidence
    assert at.missing == R02_COMPLETE_MISSING_BEFORE, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 33, before the listener registration "
                           "at line 36, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_completion_before_a_static_reads_the_static_carrier(tmp_path):
    """R-02 complete-before, cross-item: the static's carrier is its segment-0 root, so the completion on ``f``
    voids the ``Futures.transform`` registration."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_CROSSITEM))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert "but the carrier f was already completed at line 35 ('f.complete(null)')" in at.evidence, at.evidence
    assert at.missing == R02_COMPLETE_MISSING_BEFORE, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener registration "
                           "at line 36, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_completion_after_the_registration_keeps_the_old_sentence(tmp_path):
    """R-02 complete-before control: a later completion is still a call after the registration, byte-identical.
    Reads the completion sentence if the branch takes completions anywhere."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_AFTER))
    at = got["async-transport"]
    assert at.passed is False, (at.evidence, at.missing)
    assert at.evidence == ("doKexNegotiation registers performKexNegotiation as a callback at line 32 "
                           "('kexFuture.thenApply(v -> { performKexNegotiation(); return null; })') and then "
                           "calls 'kexFuture.complete(null)' at line 36"), at.evidence
    assert at.missing == ("the extractor records no blocking facts, so whether the publisher waits after the "
                          "registration cannot be decided from this tree's facts"), at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener registration "
                           "at line 32, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_completion_on_another_carrier_changes_nothing(tmp_path):
    """R-02 complete-before control: the same-carrier check binds — ``g``'s completion never voids ``f``'s
    registration. Refuses if any completion voids."""
    got = _obligations(tree(tmp_path, R02_COMPLETE_MISMATCH))
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert "registers performKexNegotiation as a callback at line 36" in at.evidence, at.evidence
    assert "makes no call and touches no state at or after it" in at.evidence, at.evidence
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 34, before the listener registration "
                           "at line 36, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_completion_with_no_registration_is_no_registration(tmp_path):
    """R-02 complete-before control: with no listener the branch never runs — mode A as today."""
    _r02_no_registration(R02_COMPLETE_NOREG, tmp_path, D7_NO_REGISTRATION_MISSING_NO_VERB)


@requires_java
def test_an_undecided_registration_predating_the_completion_keeps_its_sentence(tmp_path):
    """R-02 complete-before control, precedence: the undecided registration at line 32 predates the completion,
    so the undecided sentence holds byte-identical — the same bytes as the tree without the completion. Reads
    the completion sentence if precedence is dropped."""
    twin = R02_COMPLETE_UNDECIDED.replace("        kexFuture.complete(null);\n", "\n")
    assert twin != R02_COMPLETE_UNDECIDED
    alone = _obligations(tree(tmp_path / "alone", twin))["async-transport"]
    got = _obligations(tree(tmp_path / "with", R02_COMPLETE_UNDECIDED))
    at = got["async-transport"]
    assert (at.passed, at.evidence, at.missing) == (alone.passed, alone.evidence, alone.missing), \
        (at.evidence, at.missing)
    assert at.passed is False, (at.evidence, at.missing)
    assert at.evidence == ("doKexNegotiation registers performKexNegotiation as a callback at line 36 "
                           "('kexFuture.thenApply(v -> { performKexNegotiation(); return null; })'), and an "
                           "earlier registration may install it: the registration at line 32 "
                           "('kexFuture.addListener(f -> { deep1(); })') installs a body these facts read only "
                           "four calls deep, without reaching performKexNegotiation there, so whether it installs "
                           "performKexNegotiation is neither counted nor ruled out; the calls past that bound are "
                           "deep4's call to deep5 at line 60"), at.evidence
    assert at.missing == ("a registration before line 36 may be the one that installs performKexNegotiation, so "
                          "which registration opens the window is not decided by these facts: the registration at "
                          "line 32 ('kexFuture.addListener(f -> { deep1(); })') installs a body these facts read "
                          "only four calls deep, without reaching performKexNegotiation there, so whether it "
                          "installs performKexNegotiation is neither counted nor ruled out; the calls past that "
                          "bound are deep4's call to deep5 at line 60"), at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is True, pb.evidence
    assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener registration "
                           "at line 36, and validateKexState on the path to handleKexMessage reads it before it "
                           "reaches the fault line"), pb.evidence


@requires_java
def test_a_later_completion_is_not_an_already_complete_carrier(tmp_path):
    """R-02 complete-before control: ``orTimeout`` and ``completeOnTimeout`` complete strictly later, so both
    trees keep their pass — excluded by rule, not by oversight."""
    for name, call in (("orTimeout", "kexFuture.orTimeout(1, java.util.concurrent.TimeUnit.SECONDS);"),
                       ("completeOnTimeout",
                        "kexFuture.completeOnTimeout(null, 1, java.util.concurrent.TimeUnit.SECONDS);")):
        source = _d7_session(f"""        {call}
        kexFuture.thenApply(v -> {{
            performKexNegotiation();
            return null;
        }});""")
        root = tree(tmp_path / name, source)
        got = _obligations(root)
        at = got["async-transport"]
        assert at.passed is True, (name, at.evidence, at.missing)
        assert "registers performKexNegotiation as a callback at line 33" in at.evidence, (name, at.evidence)
        pb = got["publish-before-assign"]
        assert pb.passed is True, (name, pb.evidence)
        assert pb.evidence == ("kexState is written in doKexNegotiation at line 31, before the listener "
                               "registration at line 33, and validateKexState on the path to handleKexMessage "
                               "reads it before it reaches the fault line"), (name, pb.evidence)


# -- P2 span pairing: split-line registration arguments (0.8.0) --------------------------------------
# The same-line arg rule missed a registration whose callback sat on the line below the carrier, and it wrongly
# registered a same-line argument of a *different* call. Span pairing replaces it: an argument pairs with a carrier
# when the argument's place lies inside the carrier's span (containment, any depth), or, for a place-less argument
# (a method reference), when the table-order owner is the carrier. Every fixture below derives ``SESSION`` the way
# ``_d7_session`` does — swap only the publisher's registration — so the verdict answers the pairing alone.

#: The publish-before-assign miss the negatives share, spelled out here: the R1 reword, byte-pinned in the same
#: change that widens the async-transport miss into two modes.
PBA_NO_REGISTRATION_EVIDENCE = ("doKexNegotiation has no completion-listener registration of "
                                "performKexNegotiation, so there is no registration for a publication to precede")
PBA_NO_REGISTRATION_MISSING = "no completion-listener registration for a publication to precede"

P_A_SPLIT_LAMBDA = _d7_session("""        kexFuture.addListener(
            f -> {
                performKexNegotiation();
            });""")
assert "addListener(\n            f -> {" in P_A_SPLIT_LAMBDA

P_B_CHAINED = _d7_session("""        kexFuture
            .addListener(f -> {
                performKexNegotiation();
            });""")
assert "kexFuture\n            .addListener(f -> {" in P_B_CHAINED

P_C_SPLIT_METHOD_REF = _d7_session("""        kexFuture.addListener(
            this::performKexNegotiation);""")
assert "addListener(\n            this::performKexNegotiation);" in P_C_SPLIT_METHOD_REF

P_E_WRAPPED_SPLIT = _d7_session("""        kexFuture.addListener(wrap(
            f -> {
                performKexNegotiation();
            }));""", helpers="    private Object wrap(Object o) {\n        return o;\n    }\n")
assert "addListener(wrap(\n            f -> {" in P_E_WRAPPED_SPLIT

N_A_SAME_LINE_DIFFERENT_CALL = _d7_session(
    "        noop(f -> { performKexNegotiation(); }); kexFuture.addListener(f -> { validateKexState(); });",
    helpers="    private void noop(Object o) {\n    }\n")
assert ("noop(f -> { performKexNegotiation(); }); kexFuture.addListener(f -> { validateKexState(); });"
        in N_A_SAME_LINE_DIFFERENT_CALL)

N_B_SPLIT_DIFFERENT_CALL = _d7_session("""        noop(
            f -> { performKexNegotiation(); });
        kexFuture.addListener(
            f -> { validateKexState(); });""", helpers="    private void noop(Object o) {\n    }\n")
assert "noop(\n            f -> { performKexNegotiation(); });" in N_B_SPLIT_DIFFERENT_CALL

N_C_PAIRED_UNREACHING_SPLIT = _d7_session("""        performKexNegotiation();
        kexFuture.addListener(
            f -> {
                validateKexState();
            });""")
assert "performKexNegotiation();\n        kexFuture.addListener(" in N_C_PAIRED_UNREACHING_SPLIT

N_D_VERB_ABSENT_SPLIT = _d7_session("""        handleState(
            x -> { performKexNegotiation(); });""",
                                     helpers="    private void handleState(Object x) {\n    }\n")
assert "handleState(\n            x -> { performKexNegotiation(); });" in N_D_VERB_ABSENT_SPLIT

#: P-D: every verb in the table, split across lines, the callback reaching the writer. ``thenCombine``'s first
#: argument is ``null`` rather than a field so the tree registers and passes — a field there would trip the
#: no-wait-after conjunct (R2), which is orthogonal to the pairing this loop pins. ``thenApplyAsync`` is the
#: Async-twin representative (the substring rule covers its base verb).
P_D_SPLIT_VERBS = [
    ("addListener", """        kexFuture.addListener(
            f -> {
                performKexNegotiation();
            });"""),
    ("addCallback", """        kexFuture.addCallback(
            f -> {
                performKexNegotiation();
            });"""),
    ("onComplete", """        kexFuture.onComplete(
            f -> {
                performKexNegotiation();
            });"""),
    ("whenComplete", """        kexFuture.whenComplete(
            f -> {
                performKexNegotiation();
            });"""),
    ("addCompletionListener", """        kexFuture.addCompletionListener(
            f -> {
                performKexNegotiation();
            });"""),
    ("thenAccept", """        kexFuture.thenAccept(
            v -> {
                performKexNegotiation();
            });"""),
    ("thenRun", """        kexFuture.thenRun(
            () -> {
                performKexNegotiation();
            });"""),
    ("thenApply", """        kexFuture.thenApply(
            v -> {
                performKexNegotiation();
                return null;
            });"""),
    ("thenCombine", """        kexFuture.thenCombine(
            null, (a, b) -> {
                performKexNegotiation();
                return null;
            });"""),
    ("thenCompose", """        kexFuture.thenCompose(
            v -> {
                performKexNegotiation();
                return null;
            });"""),
    ("exceptionally", """        kexFuture.exceptionally(
            ex -> {
                performKexNegotiation();
                return null;
            });"""),
    ("exceptionallyCompose", """        kexFuture.exceptionallyCompose(
            ex -> {
                performKexNegotiation();
                return null;
            });"""),
    ("handle", """        kexFuture.handle(
            (v, ex) -> {
                performKexNegotiation();
                return null;
            });"""),
    ("handleAsync", """        kexFuture.handleAsync(
            (v, ex) -> {
                performKexNegotiation();
                return null;
            });"""),
    ("thenApplyAsync", """        kexFuture.thenApplyAsync(
            v -> {
                performKexNegotiation();
                return null;
            });"""),
]


@requires_java
def test_a_split_lambda_registers_by_span_not_by_line(tmp_path):
    """P-A: the callback's argument row sits a line below the carrier, and the verdict no longer misses it.

    At HEAD this tree produced the false double-FAIL — "no registration" plus the inline/window sentence — because
    the same-line rule never saw the argument. Span pairing finds the lambda's place inside the carrier's span, the
    async-transport obligation passes, and publish-before-assign keeps its SESSION pass."""
    root = tree(tmp_path, P_A_SPLIT_LAMBDA)
    registration = sink_line(root, "kexFuture.addListener(")
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert f"registers performKexNegotiation as a callback at line {registration}" in at.evidence, at.evidence
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].evidence


@requires_java
def test_a_chained_registration_registers_at_the_chain_root(tmp_path):
    """P-B: the carrier's begin line is the chain root's line, and the argument sits on the verb's line below it.

    Span pairing finds the argument inside the carrier's span; the registration line stays the carrier's begin (the
    chain root), not the verb's own line — the begin-line semantics the scan keeps (R6)."""
    root = tree(tmp_path, P_B_CHAINED)
    registration = sink_line(root, "        kexFuture")
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert f"registers performKexNegotiation as a callback at line {registration}" in at.evidence, at.evidence
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].evidence


@requires_java
def test_a_split_method_reference_registers_by_table_order(tmp_path):
    """P-C: the method reference carries no ``@place``, so the fallback owner — the next non-arg row, which is the
    carrier — is what pairs it. A span-only reader drops this tree (THE_REGISTRATION_FALLBACK_DROPPED)."""
    root = tree(tmp_path, P_C_SPLIT_METHOD_REF)
    registration = sink_line(root, "kexFuture.addListener(")
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is True, (at.evidence, at.missing)
    assert f"registers performKexNegotiation as a callback at line {registration}" in at.evidence, at.evidence
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].evidence


@requires_java
def test_every_verb_registers_a_split_callback_by_span(tmp_path):
    """P-D: the pairing sits below the verb table, so every verb the table admits pairs a split callback.

    The callback is split onto the line after the carrier's begin for each verb; ``thenCombine``'s callback is the
    second argument (its first is ``null``, so no field read trips the no-wait-after conjunct). Each passes — the
    point is that span pairing, not a per-verb rule, is what finds the listener — and the sentence quotes the
    carrier's begin line."""
    for name, registration in P_D_SPLIT_VERBS:
        root = tree(tmp_path / name, _d7_session(registration))
        registration_line = sink_line(root, f"kexFuture.{name}(")
        got = _obligations(root)["async-transport"]
        assert got.passed is True, (name, got.evidence, got.missing)
        assert f"registers performKexNegotiation as a callback at line {registration_line}" in got.evidence, \
            (name, got.evidence)
        assert f"{name}(" in got.evidence, (name, got.evidence)
        assert "no registration" not in got.evidence, (name, got.evidence)


@requires_java
def test_a_wrapped_split_callback_is_still_the_registrations_own(tmp_path):
    """P-E: containment, not innermost pairing, keeps ``addListener(wrap(λ))`` registering.

    The lambda pairs innermost with ``wrap``, so an innermost-only registration reader would flip this to "no
    registration". Containment finds the lambda inside ``addListener``'s span too, the listener is found, and
    publish-before-assign keeps its SESSION pass — the polarity BODY_THROUGH_ANOTHER_CALL already pins."""
    root = tree(tmp_path, P_E_WRAPPED_SPLIT)
    got = _obligations(root)
    at = got["async-transport"]
    assert "registers performKexNegotiation as a callback" in at.evidence, at.evidence
    assert "no registration" not in at.evidence, at.evidence
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].evidence


@requires_java
def test_a_same_line_argument_of_a_different_call_is_no_registration(tmp_path):
    """N-A: the writer-reaching lambda belongs to ``noop``, not ``addListener``, so the registration refuses.

    At HEAD the same-line rule wrongly registered this tree (publish-before-assign passed) and the async-transport
    obligation failed with a false after-call cause. The refusal must now be the cause-free mode-B sentence, and
    publish-before-assign must refuse too — a verdict-only assertion is masked by that after-call failure."""
    root = tree(tmp_path, N_A_SAME_LINE_DIFFERENT_CALL)
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is False, at.evidence
    assert at.evidence == D7_NO_REGISTRATION_EVIDENCE, at.evidence
    assert at.missing == D7_NO_REGISTRATION_MISSING_UNPAIRED, at.missing
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is False, pb.evidence
    assert pb.evidence == PBA_NO_REGISTRATION_EVIDENCE, pb.evidence
    assert pb.missing == PBA_NO_REGISTRATION_MISSING, pb.missing


@requires_java
def test_a_split_argument_of_a_different_call_is_no_registration(tmp_path):
    """N-B: N-A with both lambdas split; the writer-reaching lambda's place is inside ``noop``'s span and outside
    ``addListener``'s, so the same refusal holds."""
    root = tree(tmp_path, N_B_SPLIT_DIFFERENT_CALL)
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is False and at.evidence == D7_NO_REGISTRATION_EVIDENCE, (at.evidence, at.missing)
    assert at.missing == D7_NO_REGISTRATION_MISSING_UNPAIRED, at.missing
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is False and pb.evidence == PBA_NO_REGISTRATION_EVIDENCE, pb.evidence
    assert pb.missing == PBA_NO_REGISTRATION_MISSING, pb.missing


@requires_java
def test_a_split_callback_that_reaches_nothing_is_no_registration(tmp_path):
    """N-C: pairing holds but the reachability conjunct still binds — the split callback reaches only
    validateKexState, never the writer, so the registration refuses."""
    root = tree(tmp_path, N_C_PAIRED_UNREACHING_SPLIT)
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is False and at.evidence == D7_NO_REGISTRATION_EVIDENCE, (at.evidence, at.missing)
    assert at.missing == D7_NO_REGISTRATION_MISSING_UNPAIRED, at.missing
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is False and pb.evidence == PBA_NO_REGISTRATION_EVIDENCE, pb.evidence


@requires_java
def test_a_split_argument_of_a_non_verb_call_is_no_registration(tmp_path):
    """N-D: the verb table still binds before pairing is consulted — a split ``handleState`` lambda reaching the
    writer is no registration (mode A, no verb call present)."""
    root = tree(tmp_path, N_D_VERB_ABSENT_SPLIT)
    got = _obligations(root)
    at = got["async-transport"]
    assert at.passed is False and at.evidence == D7_NO_REGISTRATION_EVIDENCE, (at.evidence, at.missing)
    assert at.missing == D7_NO_REGISTRATION_MISSING_NO_VERB, at.missing
    assert "may be inline" not in at.missing and "window empty" not in at.missing, at.missing
    pb = got["publish-before-assign"]
    assert pb.passed is False and pb.evidence == PBA_NO_REGISTRATION_EVIDENCE, pb.evidence


def test_the_registration_pairing_is_inert_where_no_argument_place_exists():
    """The pairing predicate argues nothing span-based when an argument carries no ``@place`` (§10).

    A non-Java tree never reaches the scan — ``facts.read`` refuses it before the extractor runs (``not a Java tree``).
    A Java argument with no place (a method reference, an anonymous class) has ``_arg_place`` return ``None``, and
    ``_registration_pairs`` then falls back to the next non-argument row — it never invents a span claim."""
    calls = [
        {"status": "arg", "line": 33, "targets": ["fx.KexSession.performKexNegotiation"],
         "text": "this::performKexNegotiation"},
        {"status": "ext", "line": 32, "targets": [],
         "text": "kexFuture.addListener(this::performKexNegotiation)"},
    ]
    assert facts_mod._arg_place(calls[0]) is None
    assert facts_mod._registration_pairs(None, "", calls) == {(1, 0)}, facts_mod._registration_pairs(None, "", calls)


def _d7_closing(handler_body: str, *, fields: str = "", helpers: str = "") -> str:
    """``CLOSING_SESSION`` with its handler's ``close(true)`` swapped for ``handler_body`` (D7 C1–C4, C6).

    ``helpers`` are the project methods the adversarial handler reaches; the entry caller still hands the
    throwable on, so the verdict below answers the close half alone."""
    src = CLOSING_SESSION
    if fields:
        src = src.replace("    private Object kexFuture = new Object();",
                          "    private Object kexFuture = new Object();\n" + fields)
    src = src.replace("""    public void exceptionCaught(Throwable cause) {
        close(true);
    }""", "    public void exceptionCaught(Throwable cause) {\n" + handler_body + "\n    }")
    if helpers:
        src = src.replace("    public void exceptionCaught", helpers + "\n    public void exceptionCaught")
    return src


#: The abort refusal every D7 close negative pins, spelled out here: either byte-sequence moving fails these.
D7_NO_CLOSE = "no exceptionCaught handler reaches close: the fault would be logged, not ended"
D7_NO_HAND = ("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or "
              "close beside the call)")

C1_ENCLOSE = _d7_closing("        enclose(cause);", helpers="""    private void enclose(Object cause) {
    }
""")
assert "enclose(cause);" in C1_ENCLOSE and "close(true);" not in C1_ENCLOSE

C2_DISCLOSE = _d7_closing("        disclose(cause);", helpers="""    private void disclose(Object cause) {
    }
""")
assert "disclose(cause);" in C2_DISCLOSE and "close(true);" not in C2_DISCLOSE

#: C3's handler reaches three word-prefixed spellings and no real close.
C3_FORECLOSE_RECLOSE_UNCLOSE = _d7_closing("""        foreclose(cause);
        reclose(cause);
        unclose(cause);""", helpers="""    private void foreclose(Object cause) {
    }

    private void reclose(Object cause) {
    }

    private void unclose(Object cause) {
    }
""")
assert "foreclose(cause);" in C3_FORECLOSE_RECLOSE_UNCLOSE
assert "reclose(cause);" in C3_FORECLOSE_RECLOSE_UNCLOSE
assert "unclose(cause);" in C3_FORECLOSE_RECLOSE_UNCLOSE
assert "close(true);" not in C3_FORECLOSE_RECLOSE_UNCLOSE

#: C4's handler registers a listener and reads a getter: neither ever matched, and neither may start to.
C4_LISTENER_AND_GETTER = _d7_closing("""        onClose(helper);
        Object f = closeFuture();""",
                                      fields="    private Object helper = new Object();\n",
                                      helpers="""    private void onClose(Object h) {
    }

    private Object closeFuture() {
        return null;
    }
""")
assert "onClose(helper);" in C4_LISTENER_AND_GETTER and "closeFuture();" in C4_LISTENER_AND_GETTER
assert "close(true);" not in C4_LISTENER_AND_GETTER

#: C5's caller reaches the entry and discloses beside the call, but never hands the throwable on: the hand
#: half fails, killing the ``:1220`` false pass, while the session's own close keeps the handler half.
C5_DISCLOSE_BESIDE_THE_CALL = """package fx;

public class KexHandler {
    public void messageReceived(Object ioSession, Object message) {
        KexSession session = new KexSession();
        session.messageReceived(message);
        disclose(message);
    }

    private void disclose(Object message) {
    }
}
"""
assert "exceptionCaught" not in C5_DISCLOSE_BESIDE_THE_CALL

#: C6's spaced close: the extractor normalizes the space away, so this pins the ``\s*`` half on synthetic text.
C6_SPACED_CLOSE = _d7_closing("        close (true);")
assert "close (true);" in C6_SPACED_CLOSE

#: C6's ``closeNow`` alignment: a handoff the handler half would cite as a close reads as a close in the hand
#: half too, and the evidence quotes the call text so the reader sees the verb.
C6_CLOSE_NOW_SESSION = _d7_closing("        close(true);", helpers="""    public void closeNow() {
        close(true);
    }
""")
C6_CLOSE_NOW_ENTRY = """package fx;

public class KexHandler {
    public void messageReceived(Object ioSession, Object message) {
        KexSession session = new KexSession();
        session.messageReceived(message);
        session.closeNow();
    }
}
"""
assert "closeNow()" in C6_CLOSE_NOW_SESSION and "closeNow()" in C6_CLOSE_NOW_ENTRY
assert "exceptionCaught" not in C6_CLOSE_NOW_ENTRY


def _d7_abort(session: str, tmp_path, name: str, entry: str | None = None):
    """The abort-path verdict on the closing tree built from ``session`` (and ``entry`` for C5/C6)."""
    from deixon_engine.index.java import java_inputs
    root = _closing_tree(tmp_path / name, session)
    if entry is not None:
        (root / "src/main/java/fx/KexHandler.java").write_text(entry)
    return facts_mod.abort_path(java_inputs(root), ACTORS)


@requires_java
def test_a_handler_that_only_encloses_reaches_no_close(tmp_path):
    """C1: ``enclose(`` has no word boundary before ``close``. Passes wrongly if the substring stays."""
    got = _d7_abort(C1_ENCLOSE, tmp_path, "c1")
    assert got.passed is False, got.evidence
    assert got.evidence == D7_NO_CLOSE, got.evidence
    assert got.missing == D7_NO_CLOSE, got.missing


@requires_java
def test_a_handler_that_only_discloses_reaches_no_close(tmp_path):
    """C2: the reported false pass, killed at ``_close_calls``. Passes wrongly if the substring stays."""
    got = _d7_abort(C2_DISCLOSE, tmp_path, "c2")
    assert got.passed is False, got.evidence
    assert got.evidence == D7_NO_CLOSE, got.evidence
    assert got.missing == D7_NO_CLOSE, got.missing


@requires_java
def test_a_handler_that_only_forecloses_recloses_or_uncloses_reaches_no_close(tmp_path):
    """C3: three prefixed spellings, no real close. Passes wrongly if the substring stays."""
    got = _d7_abort(C3_FORECLOSE_RECLOSE_UNCLOSE, tmp_path, "c3")
    assert got.passed is False, got.evidence
    assert got.evidence == D7_NO_CLOSE, got.evidence
    assert got.missing == D7_NO_CLOSE, got.missing


@requires_java
def test_a_listener_registration_and_a_getter_are_no_close(tmp_path):
    """C4: ``onClose(`` registers a listener and ``closeFuture(`` reads a getter — neither is a close, and the
    boundary must not grow to catch them."""
    got = _d7_abort(C4_LISTENER_AND_GETTER, tmp_path, "c4")
    assert got.passed is False, got.evidence
    assert got.evidence == D7_NO_CLOSE, got.evidence
    assert got.missing == D7_NO_CLOSE, got.missing


@requires_java
def test_a_disclose_beside_the_call_hands_nothing_on(tmp_path):
    """C5: the H1-position negative — the entry caller's only close-adjacent text is ``disclose(``, so the hand
    half fails while the session's own close holds the handler half. Passes wrongly if the ``:1220`` substring
    stays."""
    got = _d7_abort(CLOSING_SESSION, tmp_path, "c5", entry=C5_DISCLOSE_BESIDE_THE_CALL)
    assert got.passed is False, got.evidence
    assert got.evidence == D7_NO_HAND, got.evidence
    assert got.missing == D7_NO_HAND, got.missing


@requires_java
def test_a_spaced_close_and_a_closeNow_hand_still_read_as_close(tmp_path):
    """C6: ``close (true)`` reaches close, and ``closeNow(`` beside the call hands on by H1. Each fails if the
    boundary overshoots into a plain ``close(`` equality or if H1's widening is dropped."""
    spaced = _d7_abort(C6_SPACED_CLOSE, tmp_path, "c6a")
    assert spaced.passed is True, (spaced.evidence, spaced.missing)
    hand = _d7_abort(C6_CLOSE_NOW_SESSION, tmp_path, "c6b", entry=C6_CLOSE_NOW_ENTRY)
    assert hand.passed is True, (hand.evidence, hand.missing)
    assert "closeNow(" in hand.evidence, hand.evidence


#: The two boundaries the review found surviving with no test: each a table the facts could decide, and each a gate
#: that could not fail. Both are measured on the table the extractor would hand over, since no Java fixture reaches
#: them — the Java extractor records no blocking row at all, and it always gives a resolved call its line.
STEP_NOT_KNOWN = {"Fx.entry": {"line": 10, "calls": [
    # the caller's step toward the sink has no line in the facts: nothing says where the read sits against it
    {"line": None, "text": "mid()", "status": "proj", "targets": ["Fx.mid"]}],
    "accesses": [{"line": 11, "rw": "read", "state": "Fx.kexState"}]},
    "Fx.mid": {"line": 20, "calls": [
        {"line": 21, "text": "sink()", "status": "proj", "targets": ["Fx.sink"]}], "accesses": []},
    "Fx.sink": {"line": 30, "calls": [], "accesses": [{"line": 31, "rw": "read", "state": "Fx.kex"}]},
    "Fx.publish": {"line": 40, "calls": [
        {"line": 41, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
        {"line": 41, "text": "lambda", "status": "arg", "targets": ["Fx.publish$lambda@41:31"]}],
        "accesses": [{"line": 39, "rw": "write", "state": "Fx.kexState"}]},
    "Fx.publish$lambda@41:31": {"line": 41, "calls": [
        {"line": 41, "text": "assign()", "status": "proj", "targets": ["Fx.assign"]}], "accesses": []},
    "Fx.assign": {"line": 50, "calls": [], "accesses": []}}
STEP_NOT_KNOWN_ACTORS = {"entry": "Fx.entry", "publisher": "Fx.publish", "writer": "Fx.assign", "sink": "Fx.sink"}

BLOCKING_ON_THE_REGISTRATION_LINE = {"Fx.publish": {"line": 10, "file": FX_PUBLISH_FILE, "calls": [
    {"line": 12, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
    {"line": 12, "text": "lambda", "status": "arg", "targets": ["Fx.publish$lambda@12:31"]}],
    # the wait is written on the registration's own line: the registration is one statement among others there
    "blocking": [{"line": 12, "call": "future.get()"}], "blocks_via": []},
    "Fx.assign": {"line": 30, "calls": [], "accesses": []},
    "Fx.publish$lambda@12:31": {"line": 12, "calls": [
        {"line": 12, "text": "assign()", "status": "proj", "targets": ["Fx.assign"]}], "accesses": []}}


def test_a_caller_whose_step_the_facts_do_not_place_counts_no_read():
    """Survivor 1: a chain hop with no call line, on the table the facts would hand over.

    ``Fx.entry`` reads ``kexState`` and steps to ``Fx.mid`` on a call row the extractor gave no line, so nothing says
    whether the read runs before the call it is compared against. The shipped reading leaves it out and refuses —
    "nothing on the path to sink reads it before the fault line" — which is the fail-closed answer. Reading ``step``
    ``None`` as a read of everything after it passes this tree: that is
    ``THE_UNPLACED_STEP_READ_AS_A_READ``, and it is the gate this test pins."""
    from types import SimpleNamespace

    got = {o.id: o for o in facts_mod.from_inputs(
        SimpleNamespace(facts=SimpleNamespace(functions=STEP_NOT_KNOWN)),
        STEP_NOT_KNOWN_ACTORS, root=".", sink_line=31)}["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "nothing on the path to sink reads it before the fault line" in got.missing, got.missing


def test_a_blocking_row_on_the_registration_line_is_a_wait(tmp_path):
    """Survivor 2: ``waited``'s ``>= registration``, on a table that puts the wait on the registration's own line.

    A publisher that writes ``future.get()`` and registers the listener on one line may wait after the registration
    (an already-complete future runs the callback inside ``addListener``), and the facts give that row the
    registration's own line. The obligation says "at or after", so the row counts and the tree is refused; reading
    the comparison as ``>`` drops it and passes a publisher that waits, which is
    ``THE_SAME_LINE_BLOCKING_READ_AS_AFTER``."""
    from types import SimpleNamespace

    root = tmp_path / "same-line"
    (root / "fx").mkdir(parents=True)
    (root / FX_PUBLISH_FILE).write_text(
        _fx_publish_source("// nothing before the registration", "// nothing after the registration"))
    got = {o.id: o for o in facts_mod.from_inputs(
        SimpleNamespace(facts=SimpleNamespace(functions=BLOCKING_ON_THE_REGISTRATION_LINE)),
        {"publisher": "Fx.publish", "writer": "Fx.assign"}, root=root)}["async-transport"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "blocks after it" in got.evidence, got.evidence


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


def test_g4_refuses_a_temporal_only_control_that_violates_the_security_predicate(tmp_path):
    """The local-actor variant must violate the temporal property only, never the security predicate.

    A record whose ``temporal-only`` entry names the security property is the shape G4's actor clause exists
    for: a variant that removed the remote actor yet still violated ``SafeRemoteKex`` shows the predicate
    does not distinguish a remote peer from a local caller."""
    s, c = tmp_path / "KexAssignWindow.tla", tmp_path / "KexAssignWindow.cfg"
    s.write_text(MODEL)
    c.write_text(CFG)
    runs = control_mod.run(s, c, PROFILE_PEER_KEX_RACE)
    m = _manifest(tmp_path, reviewer="reviewer")
    for r in runs:
        violated = "SafeRemoteKex" if r.id == "temporal-only" else r.violated
        m.record("control", "agent", id=r.id, outcome=r.outcome, expected=r.expected, ok=r.ok,
                 violated=violated, cfg=r.cfg, constant=r.constant, unread=r.unread)
    red = gate_mod.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert red.passed is False, red.reason
    assert "does not distinguish a remote peer from a local caller" in red.reason, red.reason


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


def _manifest_for_profile(tmp_path: Path, profile: Profile, *, name: str = "kex",
                          reviewer: str = "reviewer", owner: str = "owner", implementer: str = "implementer",
                          statement: bool = True, verdict_cwe: str | None = None) -> Manifest:
    """A synthetic manifest whose evidence matches ``profile`` — the second profile's own shape.

    The records (obligations, controls, confirmation, review, statement) are written by hand, exactly as
    ``_manifest`` writes them, because ``gates.admit`` is what is under test here: no Java facts or TLC run is
    needed to see whether the gates compose their verdict from the profile they are handed rather than from the
    shipped peer-kex profile. The manifest is created under ``peer-kex-race`` — the one name the shipped contract
    accepts — and its ``profile`` pin is then hand-written to ``profile.name``, which is the same hand-edit the
    other fixtures use for a value the contract check never sees: the gates read the profile object passed to
    ``admit``, not the pin.
    """
    root = tmp_path / "v0"
    root.mkdir(parents=True, exist_ok=True)
    m = Manifest.create(root, name, profile="peer-kex-race", owner=owner,
                        tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                              "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                        fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact",
                             "source": "upstream"},
                        sink={"file": "AbstractSession.java", "line": 771, "symbol": "handleKexMessage"},
                        actors={**ACTORS, "implementer": implementer},
                        model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})
    m.data["profile"] = profile.name          # hand-written after create: see the docstring
    temporal = next((c.property_name for c in profile.controls if c.id == "temporal-only"), None)
    for o in (*profile.obligations, profile.abort):
        m.record("obligation", "agent", id=o.id, passed=True, evidence="read off the fixture tree")
    for c in profile.controls:
        if c.expect == "clean":
            violated = None
        elif c.id == "temporal-only":
            violated = temporal or profile.property
        else:
            violated = profile.property
        m.record("control", "agent", id=c.id, outcome=c.expect, expected=c.expect, ok=True,
                 violated=violated, constant=next(iter(control_mod.OVERRIDES.get(c.id, {})), ""), unread="")
    m.record("confirmation", "agent", id="c0ffee", verdict="confirmed",
             at="AbstractSession.java:771", abort="the fault leaves messageReceived and exceptionCaught closes the "
                                                  "session")
    p = root / ".deixon" / "confirmations.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": "c0ffee", "subject": "KexAssignWindow", "verdict": "confirmed",
                             "locations": {"ReceivePeerKexMessage": {"file": "AbstractSession.java",
                                                                     "line": 771}}}) + "\n")
    m.record("reading", reviewer, model_sha256=sha256_text(MODEL),
             text="the message passes the guard and uses the field before the listener assigns it")
    m.record("verdict", reviewer, verdict="real", cwe=verdict_cwe or profile.cwe, blind=True,
             model_sha256=sha256_text(MODEL))
    if statement:
        m.record("statement", owner, text=profile.sentence(
            tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
            sink="AbstractSession.java:771"), limits=list(profile.limits))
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
    assert "CWE-362" in a.claim.sentence and LIMIT_CVE_NOT_ATTRIBUTED in a.statement


# -- G1: each branch of the frozen-input check, one corruption from the healthy 6/6 -----------------
# ``gate_g1`` reads five things and appends a named problem for each one that is not what it must be.
# These tests take the healthy 6/6 manifest and corrupt exactly one of them, so the admission refuses at
# G1 with that branch's own words. ``_assert_g1_refusal`` is shared with the mutation rows at the foot of
# the file, so the named test and the row that deletes its branch cannot drift onto two assertions.

def _assert_g1_refusal(gates_module, m, reason: str) -> None:
    a = gates_module.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and a.claim is None, a.statement
    g1 = next(g for g in a.gates if g.id == "G1")
    assert g1.passed is False, g1.reason
    assert reason in g1.reason, g1.reason
    assert "G1" in a.failed


def test_g1_refuses_a_tree_sha_that_is_not_40_hex(tmp_path):
    m = _manifest(tmp_path)
    m.data["tree"]["sha"] = "beef"
    _assert_g1_refusal(gate_mod, m, "tree.sha is not a 40-hex commit id")


def test_g1_refuses_a_snapshot_digest_that_is_not_64_hex(tmp_path):
    m = _manifest(tmp_path)
    m.data["tree"]["source_sha256"] = "beef"
    _assert_g1_refusal(gate_mod, m, "tree.source_sha256 is not the frozen snapshot's 64-hex digest")


def test_g1_refuses_a_tree_that_names_no_frozen_snapshot(tmp_path):
    m = _manifest(tmp_path)
    m.data["tree"]["snapshot"] = ""
    m.data["tree"]["url"] = None
    _assert_g1_refusal(gate_mod, m, "tree names no frozen snapshot (snapshot path or url)")


def test_g1_refuses_a_fix_sha_that_is_not_40_hex(tmp_path):
    m = _manifest(tmp_path)
    m.data["fix"]["sha"] = "beef"
    _assert_g1_refusal(gate_mod, m, "fix.sha is not a 40-hex commit id")


def test_g1_refuses_a_fix_match_that_is_not_exact(tmp_path):
    m = _manifest(tmp_path)
    m.data["fix"]["match"] = "partial"
    _assert_g1_refusal(gate_mod, m, "not exact")


# -- G3: each branch of the confirmation check, one corruption from the healthy 6/6 -----------------
# ``gate_g3`` reads the confirmation and the abort fact beside it. These tests corrupt one of its seven
# checks from the healthy manifest, so the admission refuses at G3 with that branch's words. The
# sink-location *matching* rule itself is already pinned above (``admission._is_the_location``); the
# branch here is ``gate_g3``'s comparison of the record's ``at`` to the manifest's sink.

def _assert_g3_refusal(gates_module, m, reason: str) -> None:
    a = gates_module.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert a.verdict == "temporal-only" and a.claim is None, a.statement
    g3 = next(g for g in a.gates if g.id == "G3")
    assert g3.passed is False, g3.reason
    assert reason in g3.reason, g3.reason
    assert "G3" in a.failed


def test_g3_refuses_a_manifest_that_records_no_confirmation(tmp_path):
    m = _manifest(tmp_path)
    m.data["records"] = [r for r in m.data["records"] if r["kind"] != "confirmation"]
    _assert_g3_refusal(gate_mod, m, "the manifest records no confirmation")


def test_g3_refuses_a_confirmation_without_the_abort_fact(tmp_path):
    m = _manifest(tmp_path)
    m.data["records"] = [r for r in m.data["records"]
                         if not (r["kind"] == "obligation" and r.get("id") == PROFILE_PEER_KEX_RACE.abort.id)]
    _assert_g3_refusal(gate_mod, m, "the abort path is not answered")


def test_g3_refuses_an_abort_fact_that_failed(tmp_path):
    m = _manifest(tmp_path)
    for r in m.of("obligation"):
        if r.get("id") == PROFILE_PEER_KEX_RACE.abort.id:
            r["passed"] = False
            r["missing"] = "the fault is swallowed"
    _assert_g3_refusal(gate_mod, m, "the abort path failed")


def test_g3_refuses_a_confirmation_whose_verdict_is_not_confirmed(tmp_path):
    m = _manifest(tmp_path)
    m.of("confirmation")[-1]["verdict"] = "rejected"
    _assert_g3_refusal(gate_mod, m, "not confirmed")


def test_g3_refuses_a_confirmation_at_a_different_site(tmp_path):
    m = _manifest(tmp_path)
    m.of("confirmation")[-1]["at"] = "Session.java:77"
    _assert_g3_refusal(gate_mod, m, "not at the manifest's sink")


def test_g3_refuses_a_confirmation_without_abort_semantics(tmp_path):
    m = _manifest(tmp_path)
    m.of("confirmation")[-1]["abort"] = ""
    for r in m.of("obligation"):
        if r.get("id") == PROFILE_PEER_KEX_RACE.abort.id:
            r["evidence"] = ""
    _assert_g3_refusal(gate_mod, m, "abort semantics")


def test_g3_refuses_a_confirmation_id_absent_from_the_log(tmp_path):
    m = _manifest(tmp_path)
    m.of("confirmation")[-1]["id"] = "deadbeef"
    _assert_g3_refusal(gate_mod, m, "not in this tree's confirmation log")


# -- G5's recorded run, held as a fixture an independent seat can re-sign ----------------------------
# The matrix's G5 cell needs an independent recorded run; the healthy manifest is that run, and the
# fixture below records its manifest paths, the reviewer's reading and verdict, and the expected pass,
# so the cell can be re-signed from the file rather than from this test's construction.
G5_RECORDED_RUN = Path(__file__).parent / "fixtures" / "security" / "g5_recorded_run.json"


def test_g5_recorded_run_matches_its_fixture_and_passes(tmp_path):
    recorded = json.loads(G5_RECORDED_RUN.read_text())
    m = _manifest(tmp_path)
    paths = recorded["manifest_paths"]
    assert m.data["actors"]["implementer"] == paths["actors.implementer"], m.data["actors"]
    assert m.data["model"]["spec_sha256"] == paths["model.spec_sha256"], m.data["model"]

    reading = m.of("reading")
    verdict = m.of("verdict")
    assert len(reading) == 1 and len(verdict) == 1, (reading, verdict)
    rd, vd = reading[0], verdict[0]
    for key, value in recorded["reading"].items():
        assert rd.get(key) == value, (key, rd)
    for key, value in recorded["verdict"].items():
        assert vd.get(key) == value, (key, vd)
    # the reviewer is somebody other than the implementer, and the reading was fixed before the verdict
    assert vd["actor"] != m.data["actors"]["implementer"]
    assert rd["actor"] == vd["actor"]
    assert rd["seq"] < vd["seq"], (rd["seq"], vd["seq"])
    # both name the manifest's model, so G5 compares the reading and the verdict to the same spec
    assert rd["model_sha256"] == m.data["model"]["spec_sha256"]
    assert vd["model_sha256"] == m.data["model"]["spec_sha256"]

    g5 = gate_mod.gate_g5(m, PROFILE_PEER_KEX_RACE)
    assert g5.passed is recorded["expected"]["passed"], g5.reason
    for want in recorded["expected"]["reason_contains"]:
        assert want in g5.reason, (want, g5.reason)


# -- a second profile: the gates read the profile they are handed, not the shipped peer-kex one -----------------
# The suite above exercises only PROFILE_PEER_KEX_RACE (CWE-362 -> CWE-476), so a gate that silently hardcoded
# "CWE-362" or the peer-kex sentence would pass every one of those tests and still refuse any other category. A
# second, constructed profile — a peer token race (CWE-367 -> CWE-908), with its own actions, obligations, controls,
# claim and limits — admits only at 6/6 and composes the *second* profile's sentence, and a verdict that accepts the
# shipped CWE refuses it, which is the other-CWE negative admission the single-profile suite could not exercise.

def test_a_second_profile_admits_only_at_six_of_six_with_its_own_claim(tmp_path):
    """6/6 yields the *second* profile's sentence, its CWE chain and its limits — not a peer-kex constant.

    The manifest's evidence matches the second profile's obligations, controls, abort fact, review CWE and limits.
    If any gate hardcoded CWE-362 or the peer-kex sentence, this slice would refuse or print the shipped claim."""
    m = _manifest_for_profile(tmp_path, SECOND_PROFILE)
    a = gate_mod.admit(m, SECOND_PROFILE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates if not g.passed]
    assert a.verdict == "security" and a.passed == 6
    assert a.claim.sentence == SECOND_PROFILE.sentence(tree="apache/mina-sshd",
                                                      sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
                                                      sink="AbstractSession.java:771")
    assert a.claim.limits == SECOND_PROFILE.limits
    assert SECOND_PROFILE.cwe in a.claim.sentence and SECOND_PROFILE.resultant in a.claim.sentence
    assert PROFILE_PEER_KEX_RACE.cwe not in a.claim.sentence
    # each profile-shaped gate read the second profile, not the shipped one
    g5 = next(g for g in a.gates if g.id == "G5")
    assert f"accepted {SECOND_PROFILE.cwe}" in g5.reason, g5.reason
    g2 = next(g for g in a.gates if g.id == "G2")
    for o in SECOND_PROFILE.obligations:
        assert o.id in g2.reason, (o.id, g2.reason)


def test_a_second_profile_refuses_a_verdict_that_accepts_the_other_cwe(tmp_path):
    """The negative admission on a non-362 CWE: a reviewer who accepted CWE-362 refuses the CWE-367 profile.

    G5 reads ``profile.cwe``, so a verdict recorded with the shipped profile's CWE is not this profile's review, and
    the slice is temporal-only — no CWE is attributed."""
    m = _manifest_for_profile(tmp_path, SECOND_PROFILE, verdict_cwe=PROFILE_PEER_KEX_RACE.cwe)
    a = gate_mod.admit(m, SECOND_PROFILE, root=m.root)
    assert a.verdict == "temporal-only" and a.passed == 5 and a.failed == ("G5",), \
        [(g.id, g.passed, g.reason) for g in a.gates]
    assert a.claim is None
    g5 = next(g for g in a.gates if g.id == "G5")
    assert f"accepted {PROFILE_PEER_KEX_RACE.cwe!r}, not {SECOND_PROFILE.cwe}" in g5.reason, g5.reason
    assert SECOND_PROFILE.cwe not in a.statement and "No CWE is attributed" in a.statement


# -- G2's pass says what it read, clause by clause -------------------------------------------------
# The gate's reason used to be one fixed sentence: the four reachability facts and nothing from the records that
# answered them. Two slices whose facts differed — a peer path over other callees, a listener at another line, a
# guard's state written elsewhere, a use at another file and line — got the same words, so the pass could not be
# checked against the record and could not change when the record did. The tests here are the two directions that
# makes a check: a reason that quotes each fact it read (with the site a reader can go to), and a refusal for a
# record that passes while quoting nothing, since that was the one shape the fixed sentence covered up.

#: The reason G2 returned for every all-pass, whichever facts made it pass. Kept here as the sentence the reason must
#: no longer be, so the tests below are checks on a difference rather than on a wording.
FACTS_G2_CONSTANT = ("the peer reaches the fault site over resolved calls; the writer runs on a completion listener, "
                     "and nothing the publisher does after the registration is recorded as a wait; a state the path "
                     "to the fault site reads before the use is written on a line before the registration, and is "
                     "not the field the fault line reads; the use is unguarded")

#: One slice's four facts, in the words ``security.facts`` answers them with — the shape ``admission.run`` records.
FACTS = {
    "peer-origin": "messageReceived (pinned entry) reaches handleKexMessage over resolved calls: "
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
    "peer-origin": "accept (pinned entry) reaches useKey over resolved calls: accept:7 -> dispatch:9 -> useKey:14",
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
    assert ("the writer runs on a completion listener, and nothing the publisher does after the registration is "
            "recorded as a wait") in g2.reason, g2.reason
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
    assert LIMIT_CVE_NOT_ATTRIBUTED in printed and "no severity or CVSS" in printed, printed
    assert printed == a.statement


def test_the_two_reworded_limits_are_the_approved_words(tmp_path):
    """The wording the owner approved is the profile's, word for word, and prints unchanged.

    Both limits used to be unpinnable: limit 4 was asserted by the substring "CVE not attributed", which the old
    sentence and the re-worded one both begin with, so no assertion could tell them apart, and limit 2 had no
    assertion at all. Both are pinned whole here."""
    m = _manifest(tmp_path)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    printed = str(a.claim)
    assert LIMIT_NO_ADMISSION_AUTHORITY in PROFILE_PEER_KEX_RACE.limits, PROFILE_PEER_KEX_RACE.limits
    assert LIMIT_CVE_NOT_ATTRIBUTED in PROFILE_PEER_KEX_RACE.limits, PROFILE_PEER_KEX_RACE.limits
    assert LIMIT_NO_ADMISSION_AUTHORITY in printed, printed
    assert printed.count(LIMIT_CVE_NOT_ATTRIBUTED) == 1, printed
    # the words each replaced are gone, so a revert of the wording fails here rather than passing quietly
    assert "not authentication bypass, and not secret or key exposure" not in printed, printed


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


def test_a_malformed_manifest_never_reaches_an_admit(tmp_path, monkeypatch):
    """The verdict path, not the parse path: ``admission.run`` validates the whole contract before it records
    or admits, so a manifest with a wrong ``schema`` is refused and cannot reach ``admit`` at all. The stubbed
    facts and controls keep the run cheap; the admission it would otherwise have scored is the point."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch)
    m.data["schema"] = "not-this-manifests-schema"
    m.save()
    records = len(m.data["records"])
    try:
        out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    except ManifestError as refused:
        assert "schema must be" in str(refused), str(refused)
    else:
        raise AssertionError(f"a malformed manifest reached an admit: {out.get('verdict')} "
                             f"{out.get('passed')} of 6")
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


def _probe_a_malformed_manifest_never_reaches_an_admit(module, context) -> None:
    """The named test's assertion, run against ``security.admission``: the real module, or a mutant of it.

    A manifest with a wrong ``schema`` is saved and driven through ``run``; the shipped module refuses it before
    any record or admit, while the mutant skips the contract check and returns a security verdict."""
    built = context.fixtures["manifest"](context.root)
    built.data["schema"] = "not-this-manifests-schema"
    built.save()
    spec = built.root / "KexAssignWindow.tla"
    cfg = built.root / "KexAssignWindow.cfg"
    spec.write_text(MODEL)
    cfg.write_text(CFG)
    saved_read = module._facts.read
    saved_run = module._controls.run
    module._facts.read = lambda *a, **k: []
    module._controls.run = lambda *a, **k: []
    try:
        try:
            out = module.run(built.root, "kex", spec=spec, cfg=cfg)
        except (ManifestError, module.ManifestError) as refused:
            assert "schema must be" in str(refused), str(refused)
            return
        raise AssertionError(f"a malformed manifest reached an admit: {out.get('verdict')} "
                             f"{out.get('passed')} of 6")
    finally:
        module._facts.read = saved_read
        module._controls.run = saved_run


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
    orders = _orders(sorted(module._region(CLOSING_HANDLER, functions, depth=2, bound=[])))
    real_region = module._region
    witnesses = []
    try:
        for order in orders:
            module._region = lambda fn, fns, depth=4, bound=None, _o=order: _Pinned(_o)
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
    old=("    calls = _close_calls(n, functions, bound=bound)\n"
         "    if not calls:\n"
         "        return None\n"
         "    own = [c for c in calls if c[1] == n]\n"
         "    return sorted(own or calls, key=lambda c: _close_order(c, functions))[0]\n"),
    new=("    for f in _region(n, functions, depth=2, bound=[]):\n"
         '        for c in functions[f].get("calls", []):\n'
         '            if (c.get("method") == "close" or _CLOSE.search(c.get("text") or "")\n'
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

# -- G1 and G3's branch checks, replayed the same way ----------------------------------------------
# One row per branch of the two gates: each deletes or weakens exactly the check that branch's test
# corrupts, then runs the named test's own assertion (``_assert_g1_refusal`` / ``_assert_g3_refusal``)
# against the mutant. A branch whose deletion leaves the corrupted manifest admitted is the fail-open
# the negative fixture exists to close.

def _probe_g1_tree_sha(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["tree"]["sha"] = "beef"
    _assert_g1_refusal(module, m, "tree.sha is not a 40-hex commit id")


def _probe_g1_source_sha256(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["tree"]["source_sha256"] = "beef"
    _assert_g1_refusal(module, m, "tree.source_sha256 is not the frozen snapshot's 64-hex digest")


def _probe_g1_snapshot(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["tree"]["snapshot"] = ""
    m.data["tree"]["url"] = None
    _assert_g1_refusal(module, m, "tree names no frozen snapshot (snapshot path or url)")


def _probe_g1_fix_sha(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["fix"]["sha"] = "beef"
    _assert_g1_refusal(module, m, "fix.sha is not a 40-hex commit id")


def _probe_g1_exact_match(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["fix"]["match"] = "partial"
    _assert_g1_refusal(module, m, "not exact")


def _probe_g3_no_confirmation(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["records"] = [r for r in m.data["records"] if r["kind"] != "confirmation"]
    _assert_g3_refusal(module, m, "the manifest records no confirmation")


def _probe_g3_unanswered_abort(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.data["records"] = [r for r in m.data["records"]
                         if not (r["kind"] == "obligation" and r.get("id") == PROFILE_PEER_KEX_RACE.abort.id)]
    _assert_g3_refusal(module, m, "the abort path is not answered")


def _probe_g3_failed_abort(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    for r in m.of("obligation"):
        if r.get("id") == PROFILE_PEER_KEX_RACE.abort.id:
            r["passed"] = False
            r["missing"] = "the fault is swallowed"
    _assert_g3_refusal(module, m, "the abort path failed")


def _probe_g3_verdict(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.of("confirmation")[-1]["verdict"] = "rejected"
    _assert_g3_refusal(module, m, "not confirmed")


def _probe_g3_location(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.of("confirmation")[-1]["at"] = "Session.java:77"
    _assert_g3_refusal(module, m, "not at the manifest's sink")


def _probe_g3_abort_semantics(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.of("confirmation")[-1]["abort"] = ""
    for r in m.of("obligation"):
        if r.get("id") == PROFILE_PEER_KEX_RACE.abort.id:
            r["evidence"] = ""
    _assert_g3_refusal(module, m, "abort semantics")


def _probe_g3_log(module, context) -> None:
    m = context.fixtures["manifest"](context.root)
    m.of("confirmation")[-1]["id"] = "deadbeef"
    _assert_g3_refusal(module, m, "not in this tree's confirmation log")


G1_TREE_SHA_NOT_40_HEX = Mutation(
    name="G1's tree.sha check deleted (a non-40-hex tree pin admits)",
    target="gates",
    old=('    if not _hex(tree.get("sha"), 40):\n'
         '        problems.append("tree.sha is not a 40-hex commit id")\n'),
    new="",
    test="test_g1_refuses_a_tree_sha_that_is_not_40_hex",
    probe=_probe_g1_tree_sha,
)

G1_SOURCE_SHA256_NOT_64_HEX = Mutation(
    name="G1's source_sha256 check deleted (a non-64-hex snapshot digest admits)",
    target="gates",
    old=('    if not _hex(tree.get("source_sha256"), 64):\n'
         '        problems.append("tree.source_sha256 is not the frozen snapshot\'s 64-hex digest")\n'),
    new="",
    test="test_g1_refuses_a_snapshot_digest_that_is_not_64_hex",
    probe=_probe_g1_source_sha256,
)

G1_NO_SNAPSHOT = Mutation(
    name="G1's snapshot/url check deleted (a tree naming no frozen snapshot admits)",
    target="gates",
    old=('    if not (tree.get("snapshot") or tree.get("url")):\n'
         '        problems.append("tree names no frozen snapshot (snapshot path or url)")\n'),
    new="",
    test="test_g1_refuses_a_tree_that_names_no_frozen_snapshot",
    probe=_probe_g1_snapshot,
)

G1_FIX_SHA_NOT_40_HEX = Mutation(
    name="G1's fix.sha check deleted (a non-40-hex fix pin admits)",
    target="gates",
    old=('    if not _hex(fix.get("sha"), 40):\n'
         '        problems.append("fix.sha is not a 40-hex commit id")\n'),
    new="",
    test="test_g1_refuses_a_fix_sha_that_is_not_40_hex",
    probe=_probe_g1_fix_sha,
)

G1_MATCH_NOT_EXACT = Mutation(
    name="G1's exact-match check deleted (a fix match other than exact admits)",
    target="gates",
    old=('    if fix.get("match") != "exact":\n'
         "        problems.append(f\"the external fix match is {fix.get('match')!r}, not exact\")\n"),
    new="",
    test="test_g1_refuses_a_fix_match_that_is_not_exact",
    probe=_probe_g1_exact_match,
)

G3_NO_CONFIRMATION = Mutation(
    name="G3's no-confirmation refusal deleted (a manifest with no confirmation admits)",
    target="gates",
    old=('    if conf is None:\n'
         '        return Gate("G3", GATE_NAMES["G3"], False, "the manifest records no confirmation")\n'),
    new=('    if conf is None:\n'
         '        conf = {}\n'),
    test="test_g3_refuses_a_manifest_that_records_no_confirmation",
    probe=_probe_g3_no_confirmation,
)

G3_UNANSWERED_ABORT = Mutation(
    name="G3's unanswered-abort refusal deleted (a confirmation without the abort fact admits)",
    target="gates",
    old=('    if abort_rec is None:\n'
         '        problems.append("the abort path is not answered (the fault must leave the handler and close '
         'the session)")\n'
         '    elif not abort_rec.get("passed"):\n'),
    new='    if abort_rec is not None and not abort_rec.get("passed"):\n',
    test="test_g3_refuses_a_confirmation_without_the_abort_fact",
    probe=_probe_g3_unanswered_abort,
)

G3_FAILED_ABORT = Mutation(
    name="G3's failed-abort refusal deleted (a failed abort fact admits)",
    target="gates",
    old='    elif not abort_rec.get("passed"):\n',
    new='    elif False:\n',
    test="test_g3_refuses_an_abort_fact_that_failed",
    probe=_probe_g3_failed_abort,
)

G3_VERDICT_NOT_CONFIRMED = Mutation(
    name="G3's verdict check deleted (a confirmation verdict other than confirmed admits)",
    target="gates",
    old='    if conf.get("verdict") != "confirmed":\n',
    new='    if False:\n',
    test="test_g3_refuses_a_confirmation_whose_verdict_is_not_confirmed",
    probe=_probe_g3_verdict,
)

G3_LOCATION_NOT_SINK = Mutation(
    name="G3's sink-location check deleted (a confirmation at another site admits)",
    target="gates",
    old='    if at != want:\n',
    new='    if False:\n',
    test="test_g3_refuses_a_confirmation_at_a_different_site",
    probe=_probe_g3_location,
)

G3_NO_ABORT_SEMANTICS = Mutation(
    name="G3's abort-semantics check deleted (a confirmation that says nothing about the abort admits)",
    target="gates",
    old='    if not abort:\n',
    new='    if not abort and False:\n',
    test="test_g3_refuses_a_confirmation_without_abort_semantics",
    probe=_probe_g3_abort_semantics,
)

G3_ID_NOT_IN_LOG = Mutation(
    name="G3's log check deleted (a confirmation id absent from the tree's log admits)",
    target="gates",
    old='        if FindingLog(root).confirmation(conf["id"]) is None:\n',
    new='        if False:\n',
    test="test_g3_refuses_a_confirmation_id_absent_from_the_log",
    probe=_probe_g3_log,
)

G1_BRANCH_MUTATIONS = [G1_TREE_SHA_NOT_40_HEX, G1_SOURCE_SHA256_NOT_64_HEX, G1_NO_SNAPSHOT,
                       G1_FIX_SHA_NOT_40_HEX, G1_MATCH_NOT_EXACT]
G3_BRANCH_MUTATIONS = [G3_NO_CONFIRMATION, G3_UNANSWERED_ABORT, G3_FAILED_ABORT, G3_VERDICT_NOT_CONFIRMED,
                       G3_LOCATION_NOT_SINK, G3_NO_ABORT_SEMANTICS, G3_ID_NOT_IN_LOG]

GATE_MUTATIONS = [G4_CAUSALITY_DROPPED, G5_PROBLEMS_DROPPED, G5_NO_WRITER_SENTENCE_REMOVED,
                  *G1_BRANCH_MUTATIONS, *G3_BRANCH_MUTATIONS]

# The two limits whose wording changed, one row each: the row puts the replaced words back in ``security/profile.py``
# and runs the pin's own assertion against the mutant profile. A pin that cannot be moved back is a pin that cannot
# be observed, which is the state the two assertions were in before — the substring "CVE not attributed" is carried
# by the old sentence and the re-worded one alike, and limit 2 had no assertion at all.

def _probe_limit_two_is_the_approved_words(module, context) -> None:
    """The named test's own assertion against ``security.profile``: the two-direction non-claim is in the set."""
    assert LIMIT_NO_ADMISSION_AUTHORITY in module.PROFILE_PEER_KEX_RACE.limits, \
        module.PROFILE_PEER_KEX_RACE.limits


def _probe_limit_four_is_the_approved_words(module, context) -> None:
    """The named test's own assertion against ``security.profile``: the CVE limit is in the set, whole."""
    assert LIMIT_CVE_NOT_ATTRIBUTED in module.PROFILE_PEER_KEX_RACE.limits, \
        module.PROFILE_PEER_KEX_RACE.limits


LIMIT_TWO_REVERTED = Mutation(
    name='limit 2 back to the words it replaced ("not authentication bypass, and not secret or key exposure")',
    target="profile",
    old='        "not a claim either way about authentication bypass, or about exposure of a secret or key: the admission "\n'
        '        "neither asserts nor excludes either, and no admission gate tests for them",\n',
    new='        "not authentication bypass, and not secret or key exposure",\n',
    test="test_the_two_reworded_limits_are_the_approved_words",
    probe=_probe_limit_two_is_the_approved_words,
)

LIMIT_FOUR_REVERTED = Mutation(
    name='limit 4 back to the words it replaced ("CVE not attributed")',
    target="profile",
    old='        "no CVE identifier is claimed or checked either way: this pipeline links the defect to no CVE identifier "\n'
        '        "and does not look one up, so it neither asserts nor denies that a CVE exists now or is issued later for "\n'
        '        "the same defect",\n',
    new='        "CVE not attributed",\n',
    test="test_the_two_reworded_limits_are_the_approved_words",
    probe=_probe_limit_four_is_the_approved_words,
)

WORDING_MUTATIONS = [LIMIT_TWO_REVERTED, LIMIT_FOUR_REVERTED]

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
    assert ("the writer runs on a completion listener, and nothing the publisher does after the registration is "
            "recorded as a wait") in g2.reason, g2.reason
    assert "passes and quotes no evidence" in g2.reason, g2.reason


G2_SAYS_THE_CONSTANT_AGAIN = Mutation(
    name="G2's pass the fixed sentence again (it cannot change when the records do)",
    target="gates",
    old=("    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"; \".join(f\"{_g2_clause(o.id)}: {quoted[o.id]}\" for o in profile.obligations))\n"),
    new=("    return Gate(\"G2\", GATE_NAMES[\"G2\"], True,\n"
         "                \"the peer reaches the fault site over resolved calls; the writer runs on a completion \"\n"
         "                \"listener, and nothing the publisher does after the registration is recorded as a wait; \"\n"
         "                \"a state the path to the fault site reads before the use is written on a line before the \"\n"
         "                \"registration, and is not the field the fault line reads; the use is unguarded\")\n"),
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

MALFORMED_INPUT_REACHES_AN_ADMIT = Mutation(
    name="malformed-input-reaches-an-admit",
    target="admission",
    old="    m = Manifest.load(root, name)\n    m.validate_pins()\n",
    new="    m = Manifest.load(root, name)   # mutation: the contract check is skipped, so a malformed manifest "
        "reaches admit\n",
    test="test_a_malformed_manifest_never_reaches_an_admit",
    probe=_probe_a_malformed_manifest_never_reaches_an_admit,
    note="a manifest with a wrong schema is recorded and admitted instead of being refused on the verdict path",
)

MALFORMED_INPUT_MUTATIONS = [MALFORMED_INPUT_REACHES_AN_ADMIT]

# -- the second profile: the gates must read the profile, not the shipped peer-kex one ------------------
# Two rows, one per hardcoded assumption a single-profile suite could not catch, plus the negative admission's own
# row. Each undoes one half of the generalization and runs the named second-profile test's own assertions against the
# mutant: G5 accepting only the shipped CWE, and G6 expecting the shipped peer-kex sentence. The third row is the same
# G5 patch measured against the negative test, where it *admits* a CWE-367 profile on a CWE-362 verdict — the
# other-CWE fail-open this test closes.

def _probe_the_second_profile_admits_its_own_claim(module, context) -> None:
    """The second-profile positive test's own assertions, against ``security.gates``."""
    m = context.fixtures["manifest_second"](context.root)
    a = module.admit(m, SECOND_PROFILE, root=m.root)
    assert a.verdict == "security", [(g.id, g.passed, g.reason) for g in a.gates]
    assert a.passed == 6 and a.failed == ()
    assert a.claim is not None
    assert a.claim.sentence == SECOND_PROFILE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    assert a.claim.limits == SECOND_PROFILE.limits
    assert SECOND_PROFILE.cwe in a.claim.sentence
    g5 = next(g for g in a.gates if g.id == "G5")
    assert f"accepted {SECOND_PROFILE.cwe}" in g5.reason, g5.reason


def _probe_the_second_profile_refuses_the_other_cwe(module, context) -> None:
    """The second-profile negative test's own assertions, against ``security.gates``."""
    m = context.fixtures["manifest_second_wrong_cwe"](context.root)
    a = module.admit(m, SECOND_PROFILE, root=m.root)
    assert a.verdict == "temporal-only", [(g.id, g.passed, g.reason) for g in a.gates]
    assert a.passed == 5 and a.failed == ("G5",)
    assert a.claim is None
    g5 = next(g for g in a.gates if g.id == "G5")
    assert f"accepted {PROFILE_PEER_KEX_RACE.cwe!r}, not {SECOND_PROFILE.cwe}" in g5.reason, g5.reason
    assert SECOND_PROFILE.cwe not in a.statement


G5_REQUIRES_THE_SHIPPED_CWE = Mutation(
    name="G5 accepts only the shipped CWE-362 (profile.cwe hardcoded)",
    target="gates",
    old='        if v.get("cwe") != profile.cwe:\n',
    new='        if v.get("cwe") != "CWE-362":\n',
    test="test_a_second_profile_admits_only_at_six_of_six_with_its_own_claim",
    probe=_probe_the_second_profile_admits_its_own_claim,
    needs=("manifest_second",),
)

G6_EXPECTS_THE_PEER_KEX_SENTENCE = Mutation(
    name="G6 expects the shipped peer-kex sentence (profile.sentence hardcoded)",
    target="gates",
    old='        want = profile.sentence(tree=tree.get("repo") or "repository", sha=tree.get("sha") or "",\n'
        '                                sink=f"{sink.get(\'file\')}:{sink.get(\'line\')}")\n',
    new='        want = PROFILE_PEER_KEX_RACE.sentence(tree=tree.get("repo") or "repository", '
        'sha=tree.get("sha") or "",\n'
        '                                sink=f"{sink.get(\'file\')}:{sink.get(\'line\')}")\n',
    test="test_a_second_profile_admits_only_at_six_of_six_with_its_own_claim",
    probe=_probe_the_second_profile_admits_its_own_claim,
    needs=("manifest_second",),
)

G5_ADMITS_THE_OTHER_CWE = Mutation(
    name="G5 hardcodes CWE-362, so the CWE-367 profile is admitted on a CWE-362 verdict (the negative admission)",
    target="gates",
    old='        if v.get("cwe") != profile.cwe:\n',
    new='        if v.get("cwe") != "CWE-362":\n',
    test="test_a_second_profile_refuses_a_verdict_that_accepts_the_other_cwe",
    probe=_probe_the_second_profile_refuses_the_other_cwe,
    needs=("manifest_second_wrong_cwe",),
)

SECOND_PROFILE_MUTATIONS = [G5_REQUIRES_THE_SHIPPED_CWE, G6_EXPECTS_THE_PEER_KEX_SENTENCE, G5_ADMITS_THE_OTHER_CWE]

MUTATIONS = [*IMPLEMENTER_MUTATIONS, *OWNER_MUTATIONS, *GATE_MUTATIONS, *STATEMENT_MUTATIONS, *G6_MUTATIONS,
             *WORDING_MUTATIONS, *G2_MUTATIONS, *WITNESS_MUTATIONS, *MALFORMED_INPUT_MUTATIONS,
             *SECOND_PROFILE_MUTATIONS]


def _definitions(source: str) -> set[str]:
    """Every function this module's source defines, read by parsing its ``def``s — never by looking for names in text.

    A grep for ``def <name>`` finds a name inside a deleted test's docstring, a comment or a string, which is exactly
    the state this check exists to catch: a row whose test was folded into another function still "exists" as text.
    The parse sees the module's own function definitions and nothing else.
    """
    import ast

    return {node.name for node in ast.walk(ast.parse(source))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _rows_naming_no_test(rows, source: str) -> list[tuple[str, str]]:
    """The rows whose ``test`` names no function this module defines, as ``(row name, missing test)``."""
    defined = _definitions(source)
    return [(row.name, row.test) for row in rows if row.test not in defined]


def _this_modules_source() -> str:
    return Path(__file__).read_text(encoding="utf-8")


def test_every_rows_named_test_is_a_function_this_module_defines():
    """Rule 12's other half: a row names a test, and the test has to be there when the replay looks for it.

    The replay below runs each row's probe and never asked whether the named test exists. A test folded into another
    function — its docstring and loop left behind under a different ``def`` — left two rows naming a function nothing
    defines: each ran its probe, printed **196 deselected**, and failed nothing. A row whose test is absent is a gate
    that cannot fail, and it counts as one, so the absence is a failure here rather than a silent pass there."""
    missing = _rows_naming_no_test([*MUTATIONS, *FACT_MUTATIONS, *ABORT_MUTATIONS], _this_modules_source())
    assert missing == [], "these rows name no test in this module: " + ", ".join(f"{r} -> {t}" for r, t in missing)


def test_renaming_a_named_test_makes_the_name_check_bite():
    """The mutation row for the check above: rename one test in this module's own source and the check must report it.

    The row is kept executable for the reason ``roles/README.md`` rule 12 gives — a table maintained by hand was
    falsified twice in one day. The rename is the same edit that deleted the spin test's ``def``: the docstring and the
    loop stayed behind under the cut-text test's name, so this is the exact shape the check to be able to see."""
    source = _this_modules_source()
    renamed = source.replace("def test_a_call_text_the_sentence_cuts_says_it_was_cut(tmp_path):",
                             "def test_the_cut_call_text_renamed(tmp_path):")
    assert renamed != source, "the row's patch no longer matches this module, so it measures nothing"
    reported = _rows_naming_no_test([*MUTATIONS, *FACT_MUTATIONS], renamed)
    assert [row for row, _test in reported] == [THE_CUT_CALL_TEXT_UNMARKED.name], reported
    assert reported[0][1] == "test_a_call_text_the_sentence_cuts_says_it_was_cut", reported


@pytest.mark.parametrize("row", MUTATIONS, ids=[row.name for row in MUTATIONS])
def test_every_mutation_of_the_actor_contract_fails_the_named_test(row, tmp_path):
    """Rule 12: a break-verification is executable, or it is a docstring.

    Each row patches one half of this repair, imports the mutant fresh under a name of its own, and runs the named
    test's own assertions against it: they pass on the healthy module and raise under the mutant, which is what makes
    "restoring ``str()`` fails test 1" a measurement rather than a claim."""
    assert row.test in _definitions(_this_modules_source()), \
        f"{row.name} names no test in this module: {row.test}"
    verdict = measure(row, tmp_path / "mutation",
                      {"manifest": _manifest,
                       "manifest_second": functools.partial(_manifest_for_profile, profile=SECOND_PROFILE),
                       "manifest_second_wrong_cwe": functools.partial(_manifest_for_profile, profile=SECOND_PROFILE,
                                                                      verdict_cwe=PROFILE_PEER_KEX_RACE.cwe)})
    assert verdict.bit, verdict.detail


# -- the sixth family: the two fact obligations, replayed the same way -------------------------------
# One row per clause of the two obligations, because a row that removes two clauses at once leaves each of them
# unobserved: the parent of this change shipped three clauses that no test bit (dropping any one of them left the
# named tests green), and the replay row that looked red had only stopped matching its patch text. Each row here
# removes **one** clause, and ``measure`` refuses the row unless its patch occurs exactly once in the module — a row
# whose patch matches 0 times is a failed row, never a pass.

def _probe_async_transport_refuses_an_undecidable_wait(module, context) -> None:
    """The named test's own assertion against ``security.facts``: the publisher that calls after is refused.

    The tree is the one project call (re-aimed for S0-a: the static sleep is recorded now, so the sleeps tree no
    longer reaches the silence rung): under the mutant that reading passes, which is what makes the row a gate."""
    root = tree(context.root, HELPER_AFTER_REGISTRATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert "the extractor records no blocking facts" in got["async-transport"].missing, \
        got["async-transport"].missing


def _probe_the_raced_fields_write_is_not_a_publication(module, context) -> None:
    """The named test's own assertion: the publisher's write of the fault field is refused, by name."""
    root = tree(context.root, RACED_FIELD_PUBLISHED)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "the assignment is the window itself" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_write_after_the_registration_publishes_nothing(module, context) -> None:
    """The named test's own assertion: the helper called *after* the registration is not a publication."""
    root = tree(context.root, HELPER_ABOVE_CALLED_AFTER)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "every one of those writes is after the registration at line" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_an_unread_state_is_not_published(module, context) -> None:
    """The named test's own assertion: a write nothing on the path reads is refused."""
    root = tree(context.root, UNREAD_STATE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing on the path to handleKexMessage reads it" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_read_below_the_use_is_not_the_guard(module, context) -> None:
    """The named test's own assertion: the state read only after the fault line does not guard it."""
    root = tree(context.root, READ_AFTER_THE_USE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "reads it before the fault line" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_field_initialiser_is_not_a_publication(module, context) -> None:
    """The named test's own assertion: a constructor's field initialiser publishes nothing."""
    root = tree(context.root, CONSTRUCTION_ONLY)
    got = {o.id: o for o in module.read(root, CONSTRUCTOR_ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing is published before the registration" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_caller_read_after_the_call_is_not_the_guard(module, context) -> None:
    """The named test's own assertion: the caller's read after its call toward the sink is refused."""
    root = tree(context.root, CALLER_READ_AFTER_THE_CALL)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing on the path to handleKexMessage reads it" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_spin_wait_is_not_shown_not_to_wait(module, context) -> None:
    """The named test's own assertion: work on a state after the registration is refused."""
    root = tree(context.root, SPIN_AFTER_REGISTRATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert "the facts cannot say whether it waits" in got["async-transport"].missing, \
        got["async-transport"].missing


def _probe_a_call_of_the_writer_before_the_registration_publishes(module, context) -> None:
    """The named test's own assertion: a publisher's own call of the writer before the registration publishes."""
    root = tree(context.root, CALLS_WRITER_THEN_LAMBDA)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is True, (got["publish-before-assign"].evidence,
                                                         got["publish-before-assign"].missing)
    assert "which doKexNegotiation calls at line" in got["publish-before-assign"].evidence, \
        got["publish-before-assign"].evidence


def _probe_a_write_on_the_registration_line_is_counted(module, context) -> None:
    """The named test's own assertion: a write on the registration's own line is **not** a publication before it.

    The fixture is the same one the open reading passed; the sentence it is refused with names the line and says the
    facts record no order there, which is the decision, and a ``<`` widened to ``<=`` passes it again."""
    root = tree(context.root, PUBLISH_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> {")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert f"kexState in doKexNegotiation at line {registration}, on the registration's own line" in \
        got["publish-before-assign"].missing, got["publish-before-assign"].missing
    assert "no order" in got["publish-before-assign"].missing, got["publish-before-assign"].missing


def _probe_a_write_two_calls_deep_is_placed_at_the_first_call(module, context) -> None:
    """The named test's own assertion: a write two calls deep is reached, at the publisher's call to the middle one."""
    root = tree(context.root, HELPER_TWO_CALLS_DEEP)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is True, (got["publish-before-assign"].evidence,
                                                         got["publish-before-assign"].missing)
    assert "which doKexNegotiation reaches through outer at line" in got["publish-before-assign"].evidence, \
        got["publish-before-assign"].evidence


def _probe_a_spin_on_the_registration_line_is_not_shown_not_to_wait(module, context) -> None:
    """The named test's own assertion: an access written on the registration's own line is work after it."""
    root = tree(context.root, SPIN_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert f"then works on kex (read) at line {registration}" in got["async-transport"].evidence, \
        got["async-transport"].evidence


def _probe_a_call_into_a_callee_that_blocks_is_a_wait(module, context) -> None:
    """The named test's own assertion, on the table a blocking-aware extractor would produce."""
    from types import SimpleNamespace

    functions = {"Fx.publish": {"line": 10, "file": FX_PUBLISH_FILE, "calls": [
        {"line": 12, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
        {"line": 12, "text": "lambda", "status": "arg", "targets": ["Fx.publish$lambda@12:31"]},
        {"line": 13, "text": "helper()", "status": "proj", "targets": ["Fx.helper"]},
    ], "blocking": [], "blocks_via": [{"line": 13, "callee": "Fx.helper", "ops": ["wait"]}]},
        "Fx.helper": {"line": 40, "calls": [], "accesses": [],
                      "blocking": [{"line": 41, "call": "latch.await()"}], "blocks_via": []},
        "Fx.assign": {"line": 30, "calls": [], "accesses": []},
        "Fx.publish$lambda@12:31": {"line": 12, "calls": [
            {"line": 12, "text": "assign()", "status": "proj", "targets": ["Fx.assign"]}], "accesses": []}}
    (context.root / "fx").mkdir(parents=True, exist_ok=True)
    (context.root / FX_PUBLISH_FILE).write_text(_fx_publish_source("// settle the helper", "helper();"))
    got = {o.id: o for o in module.from_inputs(
        SimpleNamespace(facts=SimpleNamespace(functions=functions)),
        {"publisher": "Fx.publish", "writer": "Fx.assign"}, root=context.root)}["async-transport"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "blocks after it" in got.evidence, got.evidence


def _probe_a_body_handed_over_is_not_a_publication(module, context) -> None:
    """The named test's own assertion: the executor lambda's write is not a publication (M1)."""
    root = tree(context.root, DEFERRED_BODY_BEFORE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing is published before the registration" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing


def _probe_a_skipped_body_is_named(module, context) -> None:
    """The named test's own assertion on the inline carrier: the body the region dropped is named in the refusal."""
    root = tree(context.root, CHAINED_BODY_BEFORE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    missing = got["publish-before-assign"].missing
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "opt.ifPresent" in missing, missing
    assert "it writes kexState, and these facts record no hand-off for that call" in missing, missing


def _probe_the_body_is_paired_with_its_own_call(module, context) -> None:
    """The named test's own assertion on the two-carrier fixture: one clause each, not the cross product."""
    root = tree(context.root, TWO_CARRIERS_ONE_LINE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing.count("the write of a body handed to") == 2, got.missing
    assert got.missing.count("'opt.ifPresent(x -> ") == 1, got.missing
    assert got.missing.count("'opt.ifPresent(y -> ") == 1, got.missing


def _probe_the_registrations_own_body_is_not_named(module, context) -> None:
    """The named test's own assertion on the body handed through ``wrap``: it is the registration's, not a drop."""
    root = tree(context.root, BODY_THROUGH_ANOTHER_CALL)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "a body handed to" not in got.missing, got.missing


def _probe_a_body_in_a_callee_is_named(module, context) -> None:
    """The named test's own assertion on the body handed over in the publisher's callee."""
    root = tree(context.root, BODY_IN_A_CALLEE)
    carrier = sink_line(root, ".ifPresent(x ->") - 1
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert f"the write of a body handed to {INLINE_CALL_QUOTE} at line {carrier} in negotiate" in got.missing, \
        got.missing


def _probe_a_body_that_only_constructs_names_no_write(module, context) -> None:
    """The named test's own assertion: a handed body whose only write is a field's construction names nothing."""
    root = tree(context.root, BODY_THAT_ONLY_CONSTRUCTS)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "a body handed to" not in got.missing, got.missing


def _probe_a_deferred_body_is_named_as_deferred(module, context) -> None:
    """The named test's own assertion on the pool: the hand-off is read, so the body is named as deferred."""
    root = tree(context.root, DEFERRED_TO_A_POOL)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "these facts record the hand-off, so the body is deferred" in got.missing, got.missing


def _probe_a_carrier_after_the_registration(module, context) -> None:
    """The named test's own assertion: a carrier below the registration is not told it may run before it."""
    root = tree(context.root, CARRIER_AFTER_THE_REGISTRATION)
    carrier = sink_line(root, ".ifPresent(x ->") - 1
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert f"the call is at line {carrier}, after the registration at line" in got.missing, got.missing


def _probe_a_cut_call_text_says_so(module, context) -> None:
    """The named test's own assertion: the quoted call says it was cut at 50 characters."""
    root = tree(context.root, CHAINED_BODY_BEFORE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert INLINE_CALL_QUOTE in got.missing, got.missing


def _probe_the_innermost_call_names_the_body(module, context) -> None:
    """The named test's own assertion, on both nested shapes: the inner call is the one the refusal names."""
    for name, source, wanted in (("inner", BODY_HANDED_TO_AN_INNER_CALL, "'wrap(x -> kexState.set(null))'"),
                                 ("chained", BODY_HANDED_TO_A_CHAINED_CALL, "'opt.map(x -> kexState.set(null))'")):
        root = tree(context.root / name, source)
        got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
        assert got.passed is False, got.evidence
        assert f"the write of a body handed to {wanted}" in got.missing, (name, got.missing)


def _probe_a_block_comment_is_not_a_declaration(module, context) -> None:
    """The named test's own assertion: a declaration inside ``/* .. */`` is blanked."""
    root = tree(context.root, BLOCK_COMMENT_RECEIVER_DECLARATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


def _probe_an_escaped_quote_does_not_end_the_string(module, context) -> None:
    """The named test's own assertion: the declaration after a ``\\"`` is still inside the literal."""
    root = tree(context.root, ESCAPED_QUOTE_RECEIVER_DECLARATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


def _probe_a_lambda_parameter_is_a_shadow(module, context) -> None:
    """The named test's own assertion: the spin beside a registration called on a lambda parameter is work."""
    root = tree(context.root, LAMBDA_PARAMETER_RECEIVER)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is False, got.evidence
    assert f"then works on kexFuture (read) at line {registration}" in got.evidence, got.evidence


def _probe_a_carrier_on_the_line_is_not_after_it(module, context) -> None:
    """The named test's own assertion: a carrier on the registration's line is not placed after it."""
    root = tree(context.root, CARRIER_ON_THE_REGISTRATION_LINE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing here says whether that body runs on the spot" in got.missing, got.missing
    assert "so nothing the body writes is a write before the window" not in got.missing, got.missing


def _probe_a_carrier_in_a_callee_is_not_placed(module, context) -> None:
    """The named test's own assertion: a body inside a callee is not placed by the callee's line."""
    root = tree(context.root, CARRIER_IN_A_CALLEE_BELOW)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert "nothing here says whether that body runs on the spot" in got.missing, got.missing
    assert "so nothing the body writes is a write before the window" not in got.missing, got.missing


def _probe_a_commented_declaration_is_not_a_shadow(module, context) -> None:
    """The named test's own assertion: a declaration in a comment shadows nothing."""
    root = tree(context.root, COMMENTED_RECEIVER_DECLARATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


def _probe_a_this_qualified_receiver_is_not_shadowed(module, context) -> None:
    """The named test's own assertion: a local does not shadow a receiver written ``this.kexFuture``."""
    root = tree(context.root, THIS_QUALIFIED_REGISTRATION)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["async-transport"]
    assert got.passed is True, (got.evidence, got.missing)


def _probe_a_shadowed_receiver_is_work(module, context) -> None:
    """The named test's own assertion: the spin beside a registration called on a local is work (L1)."""
    root = tree(context.root, SHADOWED_RECEIVER_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert f"then works on kexFuture (read) at line {registration}" in got["async-transport"].evidence, \
        got["async-transport"].evidence


def _probe_the_guard_chain_bound(module, context) -> None:
    """The named test's own assertion: a guard three functions below the sink's body is read, a fourth is not (L2)."""
    third = tree(context.root / "three", guard_chain(3))
    got = {o.id: o for o in module.read(third, ACTORS, sink_line=sink_line(third))}["publish-before-assign"]
    assert got.passed is True, (got.evidence, got.missing)
    assert "and probe3 on the path to handleKexMessage reads it" in got.evidence, got.evidence
    fourth = tree(context.root / "four", guard_chain(4))
    got = {o.id: o for o in module.read(fourth, ACTORS, sink_line=sink_line(fourth))}["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)


def _probe_a_raced_write_on_the_line_is_not_placed_before_it(module, context) -> None:
    """The named test's own assertion: the raced write on the registration's line keeps the "no order" sentence (L3)."""
    root = tree(context.root, WRITE_THE_RACED_FIELD_ON_THE_REGISTRATION_LINE)
    registration = sink_line(root, "kexFuture.addListener(f -> {")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert f"kex in doKexNegotiation at line {registration}, on the registration's own line" in got.missing, got.missing
    assert "writes before the registration is" not in got.missing, got.missing


def _probe_a_caller_read_on_its_own_call_line(module, context) -> None:
    """The named test's own assertion: a caller's read on its own call line is not a guard (M3)."""
    root = tree(context.root, CALLER_READ_ON_THE_CALL_LINE)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing on the path to handleKexMessage reads it before the fault line" in \
        got["publish-before-assign"].missing, got["publish-before-assign"].missing


def _probe_a_spin_on_the_receiver_is_work(module, context) -> None:
    """The named test's own assertion: the second read of the receiver on the registration line is work (L1)."""
    root = tree(context.root, SPIN_ON_THE_REGISTRATION_LINE_ON_THE_RECEIVER)
    registration = sink_line(root, "kexFuture.addListener(f -> performKexNegotiation());")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is False, got["async-transport"].evidence
    assert f"then works on kexFuture (read) at line {registration}" in got["async-transport"].evidence, \
        got["async-transport"].evidence


def _probe_a_registration_the_tree_defines(module, context) -> None:
    """The named test's own assertion: the tree's own registrar is not named as the writer (L5).

    No verdict can tell the row clause from the same-line rule, so this probe reads the refusal's sentence: with the
    clause dropped, the registrar's body is in the region and the sentence names ``kexState in addListener``."""
    root = tree(context.root, PROJECT_REGISTRAR)
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["publish-before-assign"].passed is False, got["publish-before-assign"].evidence
    assert "nothing is published before the registration" in got["publish-before-assign"].missing, \
        got["publish-before-assign"].missing
    assert "in addListener" not in got["publish-before-assign"].missing, got["publish-before-assign"].missing


def _probe_an_unplaced_step_counts_no_read(module, context) -> None:
    """The named test's own assertion, on the table whose caller step has no line (survivor 1)."""
    from types import SimpleNamespace

    got = {o.id: o for o in module.from_inputs(
        SimpleNamespace(facts=SimpleNamespace(functions=STEP_NOT_KNOWN)),
        STEP_NOT_KNOWN_ACTORS, root=".", sink_line=31)}["publish-before-assign"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "nothing on the path to sink reads it before the fault line" in got.missing, got.missing


def _probe_a_same_line_blocking_row_is_a_wait(module, context) -> None:
    """The named test's own assertion, on the table with the wait on the registration's own line (survivor 2)."""
    from types import SimpleNamespace

    (context.root / "fx").mkdir(parents=True, exist_ok=True)
    (context.root / FX_PUBLISH_FILE).write_text(
        _fx_publish_source("// nothing before the registration", "// nothing after the registration"))
    got = {o.id: o for o in module.from_inputs(
        SimpleNamespace(facts=SimpleNamespace(functions=BLOCKING_ON_THE_REGISTRATION_LINE)),
        {"publisher": "Fx.publish", "writer": "Fx.assign"}, root=context.root)}["async-transport"]
    assert got.passed is False, (got.evidence, got.missing)
    assert "blocks after it" in got.evidence, got.evidence


ASYNC_TRANSPORT_READS_THE_SILENCE = Mutation(
    name="the extractor's silence read as 'the publisher never waits' again (the finding's check)",
    target="facts",
    old="        elif after_calls and not blocking_recorded:\n",
    new="        elif False:                                     # the finding: an empty set read as a fact\n",
    test="test_a_publisher_that_calls_after_the_registration_is_not_shown_not_to_wait",
    probe=_probe_async_transport_refuses_an_undecidable_wait,
)

THE_RACED_FIELDS_OWN_WRITE_ACCEPTED = Mutation(
    name="the field the fault line reads accepted as its own publication",
    target="facts",
    old=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes\n"
         "                     if s and s != raced and ln < listener_line]\n"),
    new=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes\n"
         "                     if s and ln < listener_line]\n"),
    test="test_the_field_the_fault_line_reads_is_never_its_own_publication",
    probe=_probe_the_raced_fields_write_is_not_a_publication,
)

THE_REGISTRATION_LINE_TEST_DROPPED = Mutation(
    name="a write anywhere in the region called a publication (the line test dropped)",
    target="facts",
    old=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes\n"
         "                     if s and s != raced and ln < listener_line]\n"),
    new=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes if s and s != raced]\n"),
    test="test_a_helper_declared_above_and_called_after_the_registration_publishes_nothing",
    probe=_probe_a_write_after_the_registration_publishes_nothing,
)

THE_SAME_LINE_PUBLISH_COUNTED = Mutation(
    name="a write on the registration's own line counted as before it (the closed boundary opened)",
    target="facts",
    old=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes\n"
         "                     if s and s != raced and ln < listener_line]\n"),
    new=("        published = [(s, ln, hop, f) for (s, ln, hop, f) in writes\n"
         "                     if s and s != raced and ln <= listener_line]\n"),
    test="test_a_write_on_the_registration_line_is_not_counted_before_it",
    probe=_probe_a_write_on_the_registration_line_is_counted,
    note="the reading this pass closed: the facts carry no order within a line, so a write there may run after the "
         "registration, and counting it as before passed that shape",
)

THE_READER_TEST_DROPPED = Mutation(
    name="any write counted as published, read on the path or not (the guard-read test dropped)",
    target="facts",
    old="        readers = [(s, ln, hop, f, r) for (s, ln, hop, f) in published if (r := reads_before_the_use(s))]\n",
    new="        readers = [(s, ln, hop, f, s) for (s, ln, hop, f) in published]\n",
    test="test_a_state_nothing_on_the_path_reads_is_not_published",
    probe=_probe_an_unread_state_is_not_published,
)

THE_USE_LINE_TEST_DROPPED = Mutation(
    name="a state read below the use counted as the guard (the fault-line test dropped)",
    target="facts",
    old=("            if (a.get(\"rw\") == \"read\" and a.get(\"state\") == state and a.get(\"line\") is not None\n"
         "                    and (fault is None or a[\"line\"] < fault)):\n"),
    new=("            if (a.get(\"rw\") == \"read\" and a.get(\"state\") == state and a.get(\"line\") is not None):\n"),
    test="test_a_read_after_the_use_is_not_the_guard",
    probe=_probe_a_read_below_the_use_is_not_the_guard,
)

THE_CONSTRUCTION_FILTER_DROPPED = Mutation(
    name="a field's initialiser counted as a publication (the construction filter dropped)",
    target="facts",
    old=("              if a.get(\"rw\") == \"write\" and a.get(\"line\") is not None\n"
         "              and a.get(\"via\") != \"construction\"]\n"),
    new="              if a.get(\"rw\") == \"write\" and a.get(\"line\") is not None]\n",
    test="test_a_field_initialiser_is_not_a_publication",
    probe=_probe_a_field_initialiser_is_not_a_publication,
)

THE_CALLBACK_PATH_COUNTED = Mutation(
    name="the registration's own call row counted in the publisher's region",
    target="facts",
    old=("    reached, placed_path = _region_calls(publisher or \"\", functions, depth=2, through_registration=listener,\n"
         "                                         placed=placed, registration_bodies=through, bound=walked_cut)\n"),
    new=("    reached, placed_path = _region_calls(publisher or \"\", functions, depth=2,\n"
         "                                         placed=placed, registration_bodies=through, bound=walked_cut)\n"),
    test="test_a_registration_the_tree_defines_is_not_a_publication_before_itself",
    probe=_probe_a_registration_the_tree_defines,
    note="re-aimed at the tree's own registrar, the only shape where the row changes the answer: with the row in the "
         "region the registrar's write is counted and the refusal names it. The verdict is the same either way — a "
         "write on the registration's own line is not before it — so this row reads the sentence. Re-aimed again for "
         "the placed-bodies signature: the mutant drops the registration row and keeps the placement wiring.",
)

THE_ARGUMENT_BODY_COUNTED = Mutation(
    name="a body handed to another call counted as a call the publisher makes (the argument rows read again)",
    target="facts",
    old=("                    hit = (placed or {}).get((name, c.get(\"line\"), t))\n"
         "                    if hit is None:\n"
         "                        continue\n"
         "                    reached = (hit[\"carrier_line\"] or 0) if name == fn else top\n"
         "                    hop2, path2 = hit[\"carrier\"], path + ((t, hit[\"carrier\"], hit[\"carrier_line\"]),)\n"
         "                    if t not in at or reached < at[t][0]:\n"
         "                        at[t] = (reached, hop2)\n"
         "                        paths[t] = path2\n"
         "                    if fresh(t, reached, 0):\n"
         "                        queue.append((t, reached, hop2, 0, path2))\n"),
    new=("                    reached = (c.get(\"line\") or 0) if name == fn else top\n"
         "                    if t not in at or reached < at[t][0]:\n"
         "                        at[t] = (reached, t if name == fn else hop)\n"
         "                        paths[t] = path\n"
         "                    if fresh(t, reached, d + 1):\n"
         "                        queue.append((t, reached, t if name == fn else hop, d + 1, path))\n"),
    test="test_a_body_handed_to_another_call_is_not_a_publication",
    probe=_probe_a_body_handed_over_is_not_a_publication,
    note="the placed-only guard dropped: the executor body, the method reference and the second "
         "listener then publish again, which is the fail-open the review measured on the parent",
)

THE_SKIPPED_BODY_NOT_NAMED = Mutation(
    name="the body the region skipped left out of the refusal again (the sentence says nothing is published)",
    target="facts",
    old=("            if handed:\n"
         "                missing = f\"{missing}; and {_handed_clause(handed, listener_line)}\"\n"),
    new=("            if False:                      # the finding: the write the region dropped is not named\n"
         "                missing = f\"{missing}; and {_handed_clause(handed, listener_line)}\"\n"),
    test="test_a_body_handed_to_another_call_is_not_a_publication",
    probe=_probe_a_skipped_body_is_named,
    note="M1: the verdict is the same either way — the body is not counted — so the row reads the sentence, and the "
         "inline carrier (``opt.ifPresent``) is the fixture that shows why it has to name it",
)

THE_BODY_PAIRED_BY_LINE = Mutation(
    name="an argument row paired with every call on its line again (two carriers on one line print four clauses)",
    target="facts",
    old=("        owners = {id(arg): owner for arg, owner in _pairs_with_their_call(root, entry.get(\"file\") or \"\", "
         "calls)}\n"),
    new=("        owners = {id(a): c for c in calls if c.get(\"status\") != \"arg\"\n"
         "                  for a in calls if a.get(\"status\") == \"arg\" and a.get(\"line\") == c.get(\"line\")}\n"),
    test="test_the_body_is_paired_with_its_own_call_not_with_its_line",
    probe=_probe_the_body_is_paired_with_its_own_call,
    note="M1: the pairing this pass replaced. Two carriers on one line give the cross product of calls and argument "
         "rows — four clauses, two of them naming the other call's body — where the source span gives one each",
)

THE_REGISTRATIONS_OWN_BODY_NAMED = Mutation(
    name="a body the registration installs named as another call's again (the body that was passed through one)",
    target="facts",
    old=("            if name == fn and any(arg is r for r in registration_args):\n"
         "                continue        # the registration's own row: the callback it installs, named as that\n"),
    new=("            if False:\n"
         "                continue        # the registration's own row: the callback it installs, named as that\n"),
    test="test_the_body_is_paired_with_its_own_call_not_with_its_line",
    probe=_probe_the_registrations_own_body_is_not_named,
    note="M1: ``addListener(wrap(f -> ..))`` hands the body to ``wrap``, and the body is also the registration's own "
         "callback — so naming ``wrap(..)`` as the dropped body is the same false sentence from the other side",
)

THE_BODY_WALK_STOPPED = Mutation(
    name="the walk from the publisher stopped at its own table (a body handed over in a callee not named)",
    target="facts",
    old="    for name in region:\n",
    new="    for name in [fn]:\n",
    test="test_a_body_handed_over_in_a_callee_is_named",
    probe=_probe_a_body_in_a_callee_is_named,
    note="the walk the clause shares with ``_region_calls``: with it cut to no calls at all, a body handed over one "
         "call in is read by nothing, and the refusal does not name it",
)

THE_BODY_CONSTRUCTION_COUNTED = Mutation(
    name="a field's construction inside a handed body counted as its write (the filter on the bodies dropped)",
    target="facts",
    old=("            if a.get(\"rw\") == \"write\" and a.get(\"state\") and a.get(\"via\") != \"construction\"}\n"),
    new="            if a.get(\"rw\") == \"write\" and a.get(\"state\")}\n",
    test="test_a_body_that_only_constructs_a_field_names_no_write",
    probe=_probe_a_body_that_only_constructs_names_no_write,
    note="the same construction filter the publisher's own region gets, on the bodies the clause names: without it a "
         "``Holder``'s constructor assignment is named as a state the body publishes",
)

THE_HANDOFF_READ_AS_NO_HANDOFF = Mutation(
    name="the hand-off table not read, so a deferred body is described as one nothing places (M2)",
    target="facts",
    old="                            handoffs=getattr(getattr(inputs, \"facts\", None), \"handoffs\", None),\n",
    new="                            handoffs=None,\n",
    test="test_a_deferred_body_and_a_body_nothing_places_read_differently",
    probe=_probe_a_deferred_body_is_named_as_deferred,
    note="M2: with the hand-off table unread, ``pool.execute(..)`` has no call row and no hand-off entry either, so "
         "the deferred half of the table is dropped from the sentence — the half the facts do decide",
)

THE_AFTER_THE_REGISTRATION_CARRIER_BEFORE_IT = Mutation(
    name="a carrier after the registration told it may run before it (the line test on the clause dropped)",
    target="facts",
    old=("        after = (listener_line is not None and not h.get(\"callee\")\n"
         "                 and (h.get(\"line\") or 0) > listener_line)\n"),
    new=("        after = False\n"),
    test="test_a_carrier_after_the_registration_is_not_told_it_may_run_before_it",
    probe=_probe_a_carrier_after_the_registration,
    note="L2: a call at line 35 cannot run its argument before a registration at line 32, so the clause for it may not "
         "read like the one for a carrier above the registration",
)

THE_CUT_CALL_TEXT_UNMARKED = Mutation(
    name="the quoted call text cut without saying so (the 50 characters read as the end of the call)",
    target="facts",
    old=("    if len(text) <= limit:\n"
         "        return repr(text)\n"),
    new="    if True:\n        return repr(text[:limit])\n",
    test="test_a_call_text_the_sentence_cuts_says_it_was_cut",
    probe=_probe_a_cut_call_text_says_so,
    note="L3: the sentence a reader cannot tell was cut — ``'opt.ifPresent(x -> kexState.compareAndSet(\"DONE\", '``. "
         "The verdict is the same letter for letter either way, so the sentence is what the row reads",
)

THE_COMMENT_READ_AS_A_DECLARATION = Mutation(
    name="the publisher's raw lines read as code again (a comment or a string read as a shadowing declaration)",
    target="facts",
    old="    code = _code_only(lines, start, registration)\n",
    new="    code = lines[start - 1:registration]\n",
    test="test_the_shadow_reader_reads_code_and_only_where_a_declaration_is_written",
    probe=_probe_a_commented_declaration_is_not_a_shadow,
    note="L1: a comment or a string is not a declaration, and read as one it stops the registration's own read from "
         "being excluded — a publisher that does nothing else is then refused",
)

THE_THIS_QUALIFIED_RECEIVER_SHADOWED = Mutation(
    name="a receiver written ``this.kexFuture`` treated as shadowed by a local of the same name (L1)",
    target="facts",
    old=("    if _receiver_is_this(registration_text, receiver):\n"
         "        return False                    # ``this.kexFuture.addListener``: the receiver is the field, not a local\n"),
    new="    if False:\n        return False\n",
    test="test_the_shadow_reader_reads_code_and_only_where_a_declaration_is_written",
    probe=_probe_a_this_qualified_receiver_is_not_shadowed,
    note="L1: the receiver of ``this.kexFuture.addListener(..)`` is the field, whatever a local beside it is called, "
         "so the read row on that line is the registration's own",
)

THE_SHADOWED_RECEIVER_COUNTED = Mutation(
    name="the first read of the receiver's name on the registration's line excluded again (a shadowed receiver)",
    target="facts",
    old="            own_read = _registration_read(accesses, registration, receiver, shadowed=shadowed)\n",
    new="            own_read = _registration_read(accesses, registration, receiver)\n",
    test="test_a_spin_on_the_receiver_on_the_registration_line_is_work_beside_it",
    probe=_probe_a_shadowed_receiver_is_work,
    note="L1: a registration called on a local of the field's name leaves no row of the field, so the exclusion takes "
         "the spin's read and the pass says the publisher touches no state at or after the registration",
)

THE_OUTERMOST_CALL_NAMED_FOR_AN_INNER_ONE = Mutation(
    name="a body handed to an inner call named as the outer call's (``span[0] >`` read as ``<``)",
    target="facts",
    old="                if span and span[0] <= at < span[1] and (best is None or span[0] > spans[best][0]):\n",
    new="                if span and span[0] <= at < span[1] and (best is None or span[0] < spans[best][0]):\n",
    test="test_a_body_is_paired_with_the_innermost_call_that_holds_it",
    probe=_probe_the_innermost_call_names_the_body,
    note="the inner/outer edge the review found unmeasured: ``opt.ifPresent(wrap(x -> W))`` names ``wrap`` and "
         "``noop(opt.map(x -> W))`` names ``opt.map``; the reversal named ``opt.ifPresent`` and ``noop`` instead",
)

THE_BLOCK_COMMENT_READ_AS_CODE = Mutation(
    name="a block comment read as code (``/*`` no longer opens a comment in ``_code_only``)",
    target="facts",
    old=("            if text.startswith(\"/*\", j):\n"
         "                block = True\n"
         "                j += 2\n"
         "                continue\n"),
    new=("            if text.startswith(\"/*\", j) and False:\n"
         "                block = True\n"
         "                j += 2\n"
         "                continue\n"),
    test="test_the_shadow_reader_blanks_a_block_comment_and_survives_an_escaped_quote",
    probe=_probe_a_block_comment_is_not_a_declaration,
    note="the declaration written inside ``/* .. */`` is read as code, shadows the receiver and refuses a publisher "
         "that only registers — over-strict, one of the three branches the review found unpinned",
)

THE_STRING_ESCAPE_IGNORED = Mutation(
    name="a string's escape ignored (the quote inside ``\\\"`` closes the literal early)",
    target="facts",
    old=("            if quote:\n"
         "                if ch == \"\\\\\":\n"
         "                    j += 2\n"
         "                    continue\n"),
    new=("            if quote:\n"),
    test="test_the_shadow_reader_blanks_a_block_comment_and_survives_an_escaped_quote",
    probe=_probe_an_escaped_quote_does_not_end_the_string,
    note="the escape branch dropped: the literal ends at the escaped quote, the declaration text after it is read as "
         "code, and a tree that passes is refused",
)

THE_LAMBDA_PARAMETER_NOT_A_SHADOW = Mutation(
    name="a lambda parameter of the receiver's name not read as a shadow (``_LAMBDA_PARAM`` dropped)",
    target="facts",
    old=("        for m in _LAMBDA_PARAM.finditer(text):\n"
         "            if m.group(1) == receiver:\n"
         "                return True\n"),
    new=("        for m in []:\n"
         "            if m.group(1) == receiver:\n"
         "                return True\n"),
    test="test_a_lambda_parameter_of_the_receivers_name_is_a_shadow",
    probe=_probe_a_lambda_parameter_is_a_shadow,
    note="the third declaration form: without it the parameter is no shadow, the registration's own read is taken "
         "for the spin's, and the tree passes on a spin",
)

THE_CARRIER_ON_THE_LINE_PLACED_AFTER = Mutation(
    name="a carrier on the registration's own line told it is after it (``> listener_line`` read as ``>=``)",
    target="facts",
    old=("        after = (listener_line is not None and not h.get(\"callee\")\n"
         "                 and (h.get(\"line\") or 0) > listener_line)\n"),
    new=("        after = (listener_line is not None and not h.get(\"callee\")\n"
         "                 and (h.get(\"line\") or 0) >= listener_line)\n"),
    test="test_a_carrier_on_the_registration_line_is_not_told_it_is_after_it",
    probe=_probe_a_carrier_on_the_line_is_not_after_it,
    note="the post-registration edge the review found unpinned: a call and the registration on one line, where the "
         "facts record no order, is placed after the registration by ``>=`` and by nothing the facts say",
)

THE_CALLEE_GUARD_DROPPED = Mutation(
    name="a body in a callee placed by the callee's line (``not h.get(\"callee\")`` dropped)",
    target="facts",
    old=("        after = (listener_line is not None and not h.get(\"callee\")\n"
         "                 and (h.get(\"line\") or 0) > listener_line)\n"),
    new=("        after = (listener_line is not None\n"
         "                 and (h.get(\"line\") or 0) > listener_line)\n"),
    test="test_a_carrier_in_a_callee_is_not_placed_after_the_registration",
    probe=_probe_a_carrier_in_a_callee_is_not_placed,
    note="a carrier in a callee declared below the registration has a line greater than the registration's, and a "
         "line in another function means nothing against it; dropping the guard says it runs after the registration",
)

THE_GUARD_CHAIN_BOUND_NARROWED = Mutation(
    name="the guard's bound cut to one call below the sink's body (``_region(depth=3)`` read as one)",
    target="facts",
    old="                region = _region(t, functions, depth=2, bound=reader_cut)\n",
    new="                region = _region(t, functions, depth=1, bound=reader_cut)\n",
    test="test_a_guard_three_calls_below_the_sink_body_is_read_and_a_fourth_is_not",
    probe=_probe_the_guard_chain_bound,
    note="L2, the narrow edge: a guard in ``probe2`` or ``probe3`` — two and three functions below the sink's body — "
         "stops counting as the guard, and the tree is refused as unpublished",
)

THE_GUARD_CHAIN_BOUND_WIDENED = Mutation(
    name="the guard's bound opened to three calls below the sink's body (``_region(depth=2)`` read as three)",
    target="facts",
    old="                region = _region(t, functions, depth=2, bound=reader_cut)\n",
    new="                region = _region(t, functions, depth=3, bound=reader_cut)\n",
    test="test_a_guard_three_calls_below_the_sink_body_is_read_and_a_fourth_is_not",
    probe=_probe_the_guard_chain_bound,
    note="L2, the wide edge: a read in ``probe4``, four functions below the sink's body, is taken as the guard and the "
         "tree passes on a read the sentence says is not reached",
)

THE_RACED_WRITE_ON_THE_LINE_PLACED_BEFORE = Mutation(
    name="a write on the registration's own line counted as before it in the refusal (``before``'s ``<`` widened)",
    target="facts",
    old="            before = [(s, ln) for (s, ln, _hop, _f) in writes if ln < listener_line]\n",
    new="            before = [(s, ln) for (s, ln, _hop, _f) in writes if ln <= listener_line]\n",
    test="test_a_raced_write_on_the_registration_line_is_not_placed_before_it",
    probe=_probe_a_raced_write_on_the_line_is_not_placed_before_it,
    note="L3: the verdict does not move — the write is the raced field either way — so a fixture where the write is "
         "the raced field *and* on the registration's line is the only thing that can see the sentence",
)

THE_RECEIVER_EXCLUSION_WIDENED = Mutation(
    name="every access of the receiver on the registration's line excluded (the exclusion by state name)",
    target="facts",
    old=("            after_accesses = [a for i, a in enumerate(accesses)\n"
         "                              if i != own_read and _after_the_registration(a, registration)]\n"),
    new=("            after_accesses = [a for a in accesses\n"
         "                              if _after_the_registration(a, registration)\n"
         "                              and _short(a.get(\"state\") or \"\") != receiver]\n"),
    test="test_a_spin_on_the_receiver_on_the_registration_line_is_work_beside_it",
    probe=_probe_a_spin_on_the_receiver_is_work,
    note="the width the review found: by name, the spin on the receiver written on the registration's own line is "
         "dropped with the registration's own read of it, and the pass says the publisher touches no state there",
)

THE_CALLER_READ_ON_THE_CALL_LINE_COUNTED = Mutation(
    name="a caller's read on the line of its own call counted as before it (the caller's ``<`` widened to ``<=``)",
    target="facts",
    old=("            if any(a.get(\"rw\") == \"read\" and a.get(\"state\") == state and a.get(\"line\") is not None\n"
         "                   and a[\"line\"] < step\n"
         "                   for a in (functions.get(f) or {}).get(\"accesses\", [])):\n"),
    new=("            if any(a.get(\"rw\") == \"read\" and a.get(\"state\") == state and a.get(\"line\") is not None\n"
         "                   and a[\"line\"] <= step\n"
         "                   for a in (functions.get(f) or {}).get(\"accesses\", [])):\n"),
    test="test_a_caller_read_on_its_own_call_line_is_not_the_guard",
    probe=_probe_a_caller_read_on_its_own_call_line,
    note="the boundary the review found pinned by a text match and not by a fixture: the older fixture reads on a "
         "later line and is refused either way, so this row is measured on the read on the call's own line",
)

THE_UNPLACED_STEP_READ_AS_A_READ = Mutation(
    name="a caller step the facts do not place read as a read of everything after it (``step`` ``None`` -> a read)",
    target="facts",
    old=("            if step is None:                  # no known call line: the read's place against the use is "
         "not decided\n"
         "                continue\n"),
    new="            if step is None:\n                step = 10**9\n",
    test="test_a_caller_whose_step_the_facts_do_not_place_counts_no_read",
    probe=_probe_an_unplaced_step_counts_no_read,
    note="survivor 1 of the review: fail-open when mutated, and untested before this row",
)

THE_SAME_LINE_BLOCKING_READ_AS_AFTER = Mutation(
    name="a blocking row on the registration's own line dropped (``waited``'s ``>=`` read as ``>``)",
    target="facts",
    old=("                  if (b.get(\"line\") if isinstance(b, dict) else 0) >= registration]\n"),
    new=("                  if (b.get(\"line\") if isinstance(b, dict) else 0) > registration]\n"),
    test="test_a_blocking_row_on_the_registration_line_is_a_wait",
    probe=_probe_a_same_line_blocking_row_is_a_wait,
    note="survivor 2 of the review: a publisher that waits and registers on one line, which the profile's \"at or "
         "after ... recorded as a wait\" refuses and this mutation passes",
)

THE_WRITER_EXCLUDED_OUTRIGHT = Mutation(
    name="the writer excluded outright, so a publisher's own call of it before the registration publishes nothing",
    target="facts",
    old="              for f, (called_at, hop) in reached.items()\n",
    new="              for f, (called_at, hop) in reached.items() if f != writer\n",
    test="test_a_publisher_that_calls_the_writer_before_the_registration_publishes",
    probe=_probe_a_call_of_the_writer_before_the_registration_publishes,
    note="the alternative this section rejects: with the writer out of the region, a call the publisher makes on its "
         "own line before the registration stops counting, and the method-reference form refuses a tree the lambda "
         "form passes",
)

THE_CALLEES_OWN_LINE_INSTEAD_OF_THE_CALL = Mutation(
    name="a write in a callee placed at the callee's own line, not at the publisher's call",
    target="facts",
    old="    writes = [(a.get(\"state\"), a[\"line\"] if f == publisher else called_at, hop, f)\n",
    new="    writes = [(a.get(\"state\"), a[\"line\"], hop, f)\n",
    test="test_a_helper_declared_above_and_called_after_the_registration_publishes_nothing",
    probe=_probe_a_write_after_the_registration_publishes_nothing,
)

THE_SECOND_CALL_ON_THE_WAY_DROPPED = Mutation(
    name="a write two calls deep not reached at all (the region's depth cut to one call)",
    target="facts",
    old=("    reached, placed_path = _region_calls(publisher or \"\", functions, depth=2, through_registration=listener,\n"
         "                                         placed=placed, registration_bodies=through, bound=walked_cut)\n"),
    new=("    reached, placed_path = _region_calls(publisher or \"\", functions, depth=1, through_registration=listener,\n"
         "                                         placed=placed, registration_bodies=through, bound=walked_cut)\n"),
    test="test_a_write_two_calls_deep_says_which_call_its_line_is",
    probe=_probe_a_write_two_calls_deep_is_placed_at_the_first_call,
    note="re-aimed for the placed-bodies signature: the mutant cuts the depth and keeps the placement wiring.",
)

THE_CALLER_READ_LINE_TEST_DROPPED = Mutation(
    name="a caller's read counted wherever it sits (the caller's call line dropped)",
    target="facts",
    old=("            if any(a.get(\"rw\") == \"read\" and a.get(\"state\") == state and a.get(\"line\") is not None\n"
         "                   and a[\"line\"] < step\n"
         "                   for a in (functions.get(f) or {}).get(\"accesses\", [])):\n"),
    new=("            if any(a.get(\"rw\") == \"read\" and a.get(\"state\") == state\n"
         "                   for a in (functions.get(f) or {}).get(\"accesses\", [])):\n"),
    test="test_a_caller_that_reads_the_state_after_its_call_is_not_the_guard",
    probe=_probe_a_caller_read_after_the_call_is_not_the_guard,
)

THE_WORK_AFTER_THE_REGISTRATION_PASSED = Mutation(
    name="work on a state after the registration read as no work at all (the spin wait)",
    target="facts",
    old="        elif after_accesses:\n",
    new="        elif False:                    # the finding: a loop that waits is not a call, so nothing ran\n",
    test="test_a_spin_wait_after_the_registration_is_not_shown_not_to_wait",
    probe=_probe_a_spin_wait_is_not_shown_not_to_wait,
)

THE_SAME_LINE_ACCESS_DROPPED = Mutation(
    name="a state access on the registration's own line not counted as after it (the strictly-greater line)",
    target="facts",
    old="    return (access.get(\"line\") or 0) >= registration\n",
    new="    return (access.get(\"line\") or 0) > registration\n",
    test="test_an_access_on_the_registration_line_is_after_it",
    probe=_probe_a_spin_on_the_registration_line_is_not_shown_not_to_wait,
    note="the same-line clause is what makes the fixture's read visible: without it the access carries the "
         "registration's line and a strictly greater comparison drops it",
)

THE_CALLEES_BLOCKING_NOT_READ = Mutation(
    name="a call into a callee that blocks not read as a wait (``blocks_via`` dropped)",
    target="facts",
    old=("        waited = [b for b in list(publisher_fn.get(\"blocking\") or [])"
         " + list(publisher_fn.get(\"blocks_via\") or [])\n"),
    new="        waited = [b for b in list(publisher_fn.get(\"blocking\") or [])\n",
    test="test_async_transport_reads_a_call_into_a_callee_that_blocks",
    probe=_probe_a_call_into_a_callee_that_blocks_is_a_wait,
)

def _probe_split_registrations_pair_by_span(module, context) -> None:
    """P-A/P-C/P-D's own assertions: a split carrier registers under span pairing; a line pairing misses it."""
    then_apply_split = next(registration for name, registration in P_D_SPLIT_VERBS if name == "thenApply")
    for name, source, fragment in (("split-lambda", P_A_SPLIT_LAMBDA, "kexFuture.addListener("),
                                   ("split-method-ref", P_C_SPLIT_METHOD_REF, "kexFuture.addListener("),
                                   ("split-thenApply", _d7_session(then_apply_split), "kexFuture.thenApply(")):
        root = tree(context.root / name, source)
        registration = sink_line(root, fragment)
        got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
        assert got["async-transport"].passed is True, (name, got["async-transport"].evidence)
        assert f"registers performKexNegotiation as a callback at line {registration}" in \
            got["async-transport"].evidence, (name, got["async-transport"].evidence)


def _probe_an_unpaired_argument_does_not_register(module, context) -> None:
    """N-A/N-B's own assertions: a writer-reaching argument of a different call must not register."""
    for name, source in (("same-line", N_A_SAME_LINE_DIFFERENT_CALL), ("split", N_B_SPLIT_DIFFERENT_CALL)):
        root = tree(context.root / name, source)
        got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
        assert got["async-transport"].passed is False, (name, got["async-transport"].evidence)
        assert got["async-transport"].missing == D7_NO_REGISTRATION_MISSING_UNPAIRED, \
            (name, got["async-transport"].missing)
        assert got["publish-before-assign"].passed is False, (name, got["publish-before-assign"].evidence)


def _probe_a_split_method_reference_registers_by_table_order(module, context) -> None:
    """P-C's own assertion: the place-less method reference pairs with the carrier via table order."""
    root = tree(context.root, P_C_SPLIT_METHOD_REF)
    registration = sink_line(root, "kexFuture.addListener(")
    got = {o.id: o for o in module.read(root, ACTORS, sink_line=sink_line(root))}
    assert got["async-transport"].passed is True, got["async-transport"].evidence
    assert f"registers performKexNegotiation as a callback at line {registration}" in \
        got["async-transport"].evidence, got["async-transport"].evidence


THE_REGISTRATION_PAIRED_BY_LINE = Mutation(
    name="a split callback missed again (the registration paired by the argument's line, not its span)",
    target="facts",
    old="    paired = _registration_pairs(root, publisher_file, calls)\n",
    new=("    paired = {(ci, ai) for ci in range(len(calls)) for ai in range(len(calls))\n"
         "              if calls[ai].get(\"status\") == \"arg\" and calls[ai].get(\"line\") == calls[ci].get(\"line\")}\n"),
    test="test_a_split_lambda_registers_by_span_not_by_line",
    probe=_probe_split_registrations_pair_by_span,
    note="restores the same-line rule in the registration scan; the probe reads P-A, P-C and one P-D verb, all of "
         "which a line pairing drops",
)

THE_REGISTRATION_ARG_UNPAIRED = Mutation(
    name="any writer-reaching argument registers (the pairing test dropped)",
    target="facts",
    old="            if arg.get(\"status\") != \"arg\" or (ci, ai) not in paired:\n                continue\n",
    new="            if arg.get(\"status\") != \"arg\":\n                continue\n",
    test="test_a_same_line_argument_of_a_different_call_is_no_registration",
    probe=_probe_an_unpaired_argument_does_not_register,
    note="drops only the pairing conjunct, keeping the argument-status check; N-A and N-B then pass wrongly",
)

THE_REGISTRATION_FALLBACK_DROPPED = Mutation(
    name="a place-less argument never pairs (the table-order fallback dropped)",
    target="facts",
    old=("            oi = after[ai]\n"
         "            if (oi is None or calls[oi].get(\"line\") != arg.get(\"line\")) and before[ai] is not None \\\n"
         "                    and calls[before[ai]].get(\"line\") == arg.get(\"line\"):\n"
         "                oi = before[ai]\n"
         "            if oi is None:\n"
         "                continue\n"
         "            if oi == ci:\n"
         "                pairs.add((ci, ai))\n"
         "                continue\n"
         "            o_span = spans.get(oi)\n"
         "            if o_span is not None and c_span is not None and c_span[0] <= o_span[0] and o_span[1] <= c_span[1]:\n"
         "                pairs.add((ci, ai))\n"),
    new="            continue  # the finding: the table-order fallback is dropped, so span-only pairing\n",
    test="test_a_split_method_reference_registers_by_table_order",
    probe=_probe_a_split_method_reference_registers_by_table_order,
    note="the method reference carries no ``@place``, so without the fallback its owner never pairs",
)

# -- a sink pin that matches no read refuses: the fault line's read is the pinned one or none (0.8.0 P3) ---------
# When the pinned sink line matched no recorded read, ``from_inputs`` took the sink's last read in its place and said
# nothing: null-sink passed naming another line, and publish-before-assign took ``raced`` from another state. The fix
# refuses both, naming the pin and the lines the facts record reads at. Constructed table P3_TABLE (fx.Svc.* in
# fx/Svc.java) through from_inputs, no extractor: only the sink's reads, its calls and the pin vary.
P3_FILE = "fx/Svc.java"
P3_ACTORS = {"entry": "fx.Svc.entry", "publisher": "fx.Svc.publish", "writer": "fx.Svc.assign",
             "sink": "fx.Svc.sink"}
P3_PASS_SHAPE = "with no null test of it between"
P3_PUBLICATION_SHAPE = "kex is written in"


def _p3_read(state: str, line: int) -> dict:
    return {"rw": "read", "state": state, "line": line}


def _p3_functions(reads: list[dict], *, helper: bool = False) -> dict:
    """The P3 table: ``publish`` writes ``kex`` at 11 and registers the writer at 12; ``assign`` writes ``ready`` at 21.

    ``helper`` gives the sink no read of its own and a call at 39 to ``fx.Svc.helper``, which reads ``kex`` at 51.
    """
    functions = {
        "fx.Svc.entry": {"file": P3_FILE, "line": 2, "accesses": [],
                         "calls": [{"line": 3, "targets": ["fx.Svc.sink"], "text": "sink()"}]},
        "fx.Svc.sink": {"file": P3_FILE, "line": 38, "calls": [], "accesses": list(reads)},
        "fx.Svc.publish": {"file": P3_FILE, "line": 10, "calls": [
            {"line": 12, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
            {"line": 12, "text": "lambda", "status": "arg", "targets": ["fx.Svc.publish$lambda@12:31"]}],
            "accesses": [{"line": 11, "rw": "write", "state": "fx.Svc.kex"}]},
        "fx.Svc.publish$lambda@12:31": {"file": P3_FILE, "line": 12, "accesses": [], "calls": [
            {"line": 12, "text": "assign()", "status": "proj", "targets": ["fx.Svc.assign"]}]},
        "fx.Svc.assign": {"file": P3_FILE, "line": 20, "calls": [],
                          "accesses": [{"line": 21, "rw": "write", "state": "fx.Svc.ready"}]},
    }
    if helper:
        functions["fx.Svc.sink"]["calls"] = [{"line": 39, "targets": ["fx.Svc.helper"], "text": "helper()",
                                              "status": "proj"}]
        functions["fx.Svc.helper"] = {"file": P3_FILE, "line": 50, "calls": [],
                                      "accesses": [_p3_read("fx.Svc.kex", 51)]}
    return functions


def _p3_answer(module, root: Path, reads: list[dict], pin: int | None, *, helper: bool = False) -> dict:
    """Every obligation's answer on the P3 table, in a tree whose fx/Svc.java is readable (P1's branch is not taken)."""
    from types import SimpleNamespace

    (root / "fx").mkdir(parents=True, exist_ok=True)
    (root / P3_FILE).write_text("".join(f"    // line {i}\n" for i in range(1, 61)))
    inputs = SimpleNamespace(facts=SimpleNamespace(functions=_p3_functions(reads, helper=helper),
                                                   handoffs=lambda name: []))
    return {o.id: o for o in module.from_inputs(inputs, P3_ACTORS, root=root, sink_line=pin,
                                                profile=PROFILE_PEER_KEX_RACE)}


def _p3_reason(pin: int | None, lines: str) -> str:
    if pin is None:
        return f"no fault line is pinned for sink: the facts record its reads at line(s) {lines}, and none is taken in its place"
    return (f"the pinned fault line fx/Svc.java:{pin} is not a line where the facts record a read by sink: they record "
            f"its reads at line(s) {lines}, and none is taken in its place")


def _p3_pba_refusal(reason: str) -> str:
    return (f"{reason}, so the field the fault line reads is not known, and no write can be counted as published "
            f"before the window")


def _probe_p3_two_states_pin_matching_neither(module, context) -> None:
    """F3's own assertion: two reads of two states, the pin on neither — no ``raced`` taken from the wrong state."""
    got = _p3_answer(module, Path(context.root), [_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)], 40)
    pba = got["publish-before-assign"]
    assert pba.passed is False, pba.evidence
    assert P3_PUBLICATION_SHAPE not in pba.evidence, pba.evidence
    assert pba.evidence == _p3_pba_refusal(_p3_reason(40, "44, 45")), pba.evidence


def _probe_p3_no_sink_read_with_a_reading_helper(module, context) -> None:
    """F7b's own assertion: no sink read, a helper reads the published field — refused, by its text, not verdict only."""
    got = _p3_answer(module, Path(context.root), [], 40, helper=True)
    pba = got["publish-before-assign"]
    assert pba.passed is False, pba.evidence
    assert pba.evidence == _p3_pba_refusal("sink reads no field in the facts"), pba.evidence
    assert pba.missing == pba.evidence, pba.missing


THE_FAULT_READ_RETARGETED_TO_THE_LAST_READ = Mutation(
    name="the fault line's read re-targeted to the sink's last read (``reads[-1]`` restored)",
    target="facts",
    old=("    focal = next((a for a in reads if sink_line is not None and a.get(\"line\") == sink_line), None)\n"
         "    if focal is not None:\n"),
    new=("    focal = next((a for a in reads if sink_line is not None and a.get(\"line\") == sink_line), None)\n"
         "    if focal is None and reads:\n"
         "        focal = reads[-1]\n"
         "    if focal is not None:\n"),
    test="test_p3_two_states_with_the_pin_on_neither_takes_no_raced_field",
    probe=_probe_p3_two_states_pin_matching_neither,
    note="the shipped behaviour before P3: a missed pin passed both obligations on a read the manifest never pinned",
)

THE_NO_READ_RUN_ON_RESTORED = Mutation(
    name="publish-before-assign runs on with no fault-line read (the ``reads == []`` run-on restored)",
    target="facts",
    old="    elif focal is None:\n        # Without the fault line's read",
    new="    elif focal is None and reads:\n        # Without the fault line's read",
    test="test_p3_no_sink_read_with_a_reading_helper_refuses_publish_before_assign",
    probe=_probe_p3_no_sink_read_with_a_reading_helper,
    note="the fold-in's own bite: F7 refuses for another cause either way, so only F7b can show the run-on passing",
)


# -- the region's depth bound is named, with every call past it (0.8.0 P4) ------------------------------------
# publish-before-assign reads the publisher's writes two calls deep, and two calls into each placed body. A refusal
# whose walk stopped there used to speak as if it had read the whole region ("the only write these facts place is
# ..."). It now names the bound and every call the walk's own rule would have followed past it, re-entries at an
# earlier line included, and qualifies its "only" and "nothing" to the bound. Table P4: the P3 table with the
# publisher's own write of kex replaced by a call chain a1 (52) -> a2 (54) -> a3 (56) that carries it; the sink reads
# kex at 44 and ready at 45, pinned at 45, so ``raced`` is ready.
P4_BODY = "fx.Svc.publish$lambda@11:13"
P4_BOUND = ("these facts are read only two calls below publish, and two below each body they place, so a write past "
            "that bound is neither counted nor ruled out; the calls past it are ")
P4_ONLY_WINDOW = ("the one write placed there is ready, in assign, the callback its registration at line 12 installs, "
                  "and ready is the field the fault line reads, so its assignment is the window itself")
P4_DEEP_REFUSAL = ("nothing these facts place within two calls of publish is published before the registration at line "
                   f"12: {P4_ONLY_WINDOW}; and {P4_BOUND}")
P4_TODAY_ONLY_WRITE = ("nothing is published before the registration at line 12: the only write these facts place is "
                       "ready, in assign, the callback its registration at line 12 installs, and ready is the field "
                       "the fault line reads, so its assignment is the window itself")
P4_PASS_TAIL = ("before the listener registration at line 12, and sink on the path to sink reads it before it reaches "
                "the fault line")


def _p4_fn(line: int, calls: list | None = None, writes: list | None = None) -> dict:
    return {"file": P3_FILE, "line": line, "calls": list(calls) if calls else [],
            "accesses": [{"line": ln, "rw": "write", "state": "fx.Svc.kex"} for ln in (writes if writes else [])]}


def _p4_call(line: int, target: str, status: str = "proj") -> dict:
    return {"line": line, "targets": [target], "text": f"{target.rsplit('.', 1)[-1]}()", "status": status}


def _p4_functions(depth: int, *, placed: bool = False, write: bool = True) -> tuple[dict, list]:
    """The P4 table: a chain of ``depth`` functions from the publisher (or from a placed body), the last writing kex.

    Returns the functions and the ``placed_bodies`` rows. ``placed`` hands the chain's head to ``run(() -> ...)`` at
    line 11, a body the facts place at ``fx.Svc.run`` line 11, so the chain is that body's own depth-2 unit.
    """
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    names = [f"fx.Svc.a{i}" for i in range(1, depth + 1)]
    for i, name in enumerate(names):
        nxt = [_p4_call(53 + 2 * i, names[i + 1])] if i + 1 < len(names) else []
        last = i + 1 == len(names) and write
        functions[name] = _p4_fn(52 + 2 * i, nxt, [53 + 2 * i] if last else [])
    rows: list = []
    if placed:
        functions["fx.Svc.publish"]["calls"][:0] = [
            {"line": 11, "targets": ["fx.Svc.run"], "text": "run(() -> { a1(); })", "status": "proj"},
            {"line": 11, "targets": [P4_BODY], "text": "lambda", "status": "arg"}]
        functions["fx.Svc.run"] = _p4_fn(58)
        functions[P4_BODY] = _p4_fn(11, [_p4_call(11, names[0])])
        rows = [{"function": "fx.Svc.publish", "line": 11, "body": P4_BODY, "carrier": "fx.Svc.run",
                 "carrier_line": 11}]
    else:
        functions["fx.Svc.publish"]["calls"].insert(0, _p4_call(11, names[0]))
    return functions, rows


def _p4_answer(module, root: Path, functions: dict, placed_rows: list | None = None):
    """publish-before-assign on a P4 table, through ``from_inputs`` with the placed rows as ``_derived`` facts."""
    from types import SimpleNamespace

    (root / "fx").mkdir(parents=True, exist_ok=True)
    (root / P3_FILE).write_text("".join(f"    // line {i}\n" for i in range(1, 61)))
    facts = SimpleNamespace(functions=functions, handoffs=lambda name: [],
                            _derived={"placed_bodies": list(placed_rows) if placed_rows else []})
    got = {o.id: o for o in module.from_inputs(SimpleNamespace(facts=facts), P3_ACTORS, root=root, sink_line=45,
                                                profile=PROFILE_PEER_KEX_RACE)}
    return got["publish-before-assign"]


def _p4_reentry_table() -> dict:
    """G6: three calls down, and ``publish`` also calls ``a3`` directly at 13, after the registration."""
    functions, _ = _p4_functions(3)
    functions["fx.Svc.publish"]["calls"].append(_p4_call(13, "fx.Svc.a3"))
    return functions


def _probe_p4_three_calls_down_names_the_bound(module, context) -> None:
    """G2's own assertion: a publication three calls down — the bound and the cut call named, no "only write"."""
    got = _p4_answer(module, Path(context.root), _p4_functions(3)[0])
    assert got.passed is False, got.evidence
    assert got.missing == P4_DEEP_REFUSAL + "a2's call to a3 at line 55", got.missing
    assert "the only write" not in got.missing, got.missing


def _probe_p4_a_placed_unit_names_its_own_bound(module, context) -> None:
    """G4's own assertion: a placed body's deep write sits past its own unit — the cut is named inside it."""
    functions, rows = _p4_functions(3, placed=True)
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == (P4_DEEP_REFUSAL + "a2's call to a3 at line 55, inside the body at line 11 placed at "
                           "Svc.run line 11"), got.missing
    assert "the only write" not in got.missing, got.missing


def _probe_p4_a_reentry_at_an_earlier_line_is_cut(module, context) -> None:
    """G6's own assertion: the walk recorded a3 at 13; the cut call a2 -> a3 would re-enter it at 11 — named."""
    got = _p4_answer(module, Path(context.root), _p4_reentry_table())
    assert got.passed is False, got.evidence
    assert got.missing == (
        "publish writes kex in a3, which it calls at line 13; writes ready in assign, the callback its registration "
        "at line 12 installs, and ready is the field the fault line reads, so its assignment is the window itself: "
        "every one of those writes is after the registration at line 12, so nothing these facts place within two "
        f"calls of publish is published before the window opens; and {P4_BOUND}a2's call to a3 at line 55"), got.missing


def _p4_method_reference_table(*, depth: int = 3) -> dict:
    """G8: the registration installs ``this::assign``, so its body is the writer itself, and ``assign`` also writes kex
    at 22. The chain reaches ``assign`` with a plain call: from ``a2`` at 55 (three calls down) or ``a1`` at 53."""
    functions, _ = _p4_functions(2, write=False)
    calls = [c for c in functions["fx.Svc.publish"]["calls"] if c.get("status") != "arg"]
    calls[-1]["text"] = "future.addListener(this::assign)"
    calls.append({"line": 12, "text": "this::assign", "status": "arg", "targets": ["fx.Svc.assign"]})
    functions["fx.Svc.publish"]["calls"] = calls
    functions.pop("fx.Svc.publish$lambda@12:31")
    functions["fx.Svc.assign"]["accesses"].append({"line": 22, "rw": "write", "state": "fx.Svc.kex"})
    caller, at = ("fx.Svc.a2", 55) if depth == 3 else ("fx.Svc.a1", 53)
    functions[caller]["calls"] = [_p4_call(at, "fx.Svc.assign")]
    return functions


def _p4_raced_before_table() -> dict:
    """G9: ``publish`` writes ready (the raced field) itself at 11, and the kex write is three calls down."""
    functions, _ = _p4_functions(3)
    functions["fx.Svc.publish"]["accesses"] = [{"line": 11, "rw": "write", "state": "fx.Svc.ready"}]
    return functions


def _p4_no_placed_write_table() -> dict:
    """G10: ``assign``'s write of ready is the field's construction, so no write is placed, and kex is three down."""
    functions, _ = _p4_functions(3)
    functions["fx.Svc.assign"]["accesses"][0]["via"] = "construction"
    return functions


def _probe_p4_a_plain_call_to_the_installed_writer_is_cut(module, context) -> None:
    """G8's own assertion: a2's plain call to the method-reference writer is a call the walk follows — cut, named."""
    got = _p4_answer(module, Path(context.root), _p4_method_reference_table())
    assert got.passed is False, got.evidence
    assert got.missing == (
        "publish writes kex in assign, the callback its registration at line 12 installs; writes ready in assign, the "
        "callback its registration at line 12 installs, and ready is the field the fault line reads, so its "
        "assignment is the window itself: every one of those writes is after the registration at line 12, so nothing "
        f"these facts place within two calls of publish is published before the window opens; and {P4_BOUND}a2's call "
        "to assign at line 55"), got.missing


def _probe_p4_the_raced_field_before_is_qualified(module, context) -> None:
    """G9's own assertion: the raced field written before the registration, with a cut — "the one state"."""
    got = _p4_answer(module, Path(context.root), _p4_raced_before_table())
    assert got.passed is False, got.evidence
    assert got.missing == (
        "the one state written before the registration within two calls of publish is ready, the field the fault line "
        f"reads: the assignment is the window itself, not a state published before it; and {P4_BOUND}a2's call to a3 "
        "at line 55"), got.missing


def _probe_p4_no_placed_write_is_read_to_the_bound(module, context) -> None:
    """G10's own assertion: no placed write, with a cut — "read two calls deep", and "nothing" qualified."""
    got = _p4_answer(module, Path(context.root), _p4_no_placed_write_table())
    assert got.passed is False, got.evidence
    assert got.missing == (
        "publish's region, read two calls deep, writes no state these facts place before the listener registration, "
        "so nothing these facts place within two calls of publish is published for the reader's guard to validate; "
        f"and {P4_BOUND}a2's call to a3 at line 55"), got.missing


A_PLAIN_CALL_TO_AN_INSTALLED_BODY_NOT_CUT = Mutation(
    name="a plain call to a body the registration installs not cut (excluded on every row, not only as an argument)",
    target="facts",
    old=("                     and (c.get(\"status\") != \"arg\" or (t not in registration_bodies and placed is not None\n"
         "                                                       and (name, c.get(\"line\"), t) in placed))\n"
         "                     and (t not in at or at[name][0] < at[t][0]))\n"),
    new=("                     and t not in registration_bodies\n"
         "                     and (c.get(\"status\") != \"arg\" or (placed is not None and (name, c.get(\"line\"), t) in placed))\n"
         "                     and (t not in at or at[name][0] < at[t][0]))\n"),
    test="test_p4_a_plain_call_to_a_method_reference_writer_is_named",
    probe=_probe_p4_a_plain_call_to_the_installed_writer_is_cut,
    note="the walk excludes an installed body only as an argument; a cut that excludes it everywhere hides a call",
)

THE_RACED_FIELD_CLAIM_KEPT_PAST_THE_BOUND = Mutation(
    name="the only-state claim kept past the bound (the qualified raced-before branch dropped)",
    target="facts",
    old="            if raced and not published and any(s == raced for (s, _ln) in before) and cut:\n",
    new="            if False:\n",
    test="test_p4_the_raced_field_written_before_is_qualified",
    probe=_probe_p4_the_raced_field_before_is_qualified,
    note="a cut walk falls through to 'the only state ... region writes', which the appended clause contradicts",
)

THE_REGION_NOT_READ_TO_ITS_BOUND = Mutation(
    name="the region's no-write sentence unqualified past the bound (read_to dropped)",
    target="facts",
    old="            read_to = \", read two calls deep,\" if cut else \"\"\n",
    new="            read_to = \"\"\n",
    test="test_p4_no_placed_write_is_read_to_the_bound",
    probe=_probe_p4_no_placed_write_is_read_to_the_bound,
    note="'publish's region writes no state' beside 'neither counted nor ruled out' claims a whole region not read",
)


def _p4_on_the_registration_line_table(*, after: bool) -> dict:
    """G11/G12: ``publish`` writes kex on the registration's own line (12), and the chain is three deep with no write.

    ``after=False`` marks ``assign``'s write of ready as the field's construction, so the only placed write is on the
    registration's line (G11); ``after=True`` keeps it, so the callback's write is after the registration (G12)."""
    functions = _p4_raced_before_table() if after else _p4_no_placed_write_table()
    functions["fx.Svc.publish"]["accesses"] = [{"line": 12, "rw": "write", "state": "fx.Svc.kex"}]
    return functions


P4_ON_THE_LINE = ("publish writes kex in publish at line 12, on the registration's own line, where the facts record no "
                  "order against the registration")


def _probe_p4_on_the_registration_line_is_qualified(module, context) -> None:
    """G11's own assertion: the only placed write is on the registration's line, with a cut — "nothing" qualified."""
    got = _p4_answer(module, Path(context.root), _p4_on_the_registration_line_table(after=False))
    assert got.passed is False, got.evidence
    assert got.missing == (
        f"{P4_ON_THE_LINE}: a write on the registration's own line is not one these facts can place before it — they "
        "carry a line per access and no order within one — so nothing these facts place within two calls of publish "
        f"is published before the window opens; and {P4_BOUND}a2's call to a3 at line 55"), got.missing


def _probe_p4_after_or_on_the_line_is_qualified(module, context) -> None:
    """G12's own assertion: writes after the registration and on its line, with a cut — "nothing" qualified."""
    got = _p4_answer(module, Path(context.root), _p4_on_the_registration_line_table(after=True))
    assert got.passed is False, got.evidence
    assert got.missing == (
        f"{P4_ON_THE_LINE}; writes ready in assign, the callback its registration at line 12 installs, and ready is "
        "the field the fault line reads, so its assignment is the window itself: the writes there are after the "
        "registration at line 12 or on its own line, where the facts record no order against it, so nothing these "
        f"facts place within two calls of publish is published before the window opens; and {P4_BOUND}a2's call to "
        "a3 at line 55"), got.missing


NOTHING_ON_THE_LINE_UNQUALIFIED = Mutation(
    name="nothing is published, unqualified on the registration's line past the bound",
    target="facts",
    old=(
        "                           f\"line per access and no order within one — so "
        "{nothing} before the window opens\")\n"),
    new=(
        "                           f\"line per access and no order within one — so "
        "nothing is published before the window opens\")\n"),
    test="test_p4_a_write_on_the_registration_line_is_qualified",
    probe=_probe_p4_on_the_registration_line_is_qualified,
    note="the registration-line branch keeps a definite 'nothing is published' beside 'neither counted nor ruled out'",
)

NOTHING_AFTER_OR_ON_THE_LINE_UNQUALIFIED = Mutation(
    name="nothing is published, unqualified after or on the registration's line past the bound",
    target="facts",
    old=(
        "                           f\"where the facts record no order against it, so "
        "{nothing} before the window opens\")\n"),
    new=(
        "                           f\"where the facts record no order against it, so "
        "nothing is published before the window opens\")\n"),
    test="test_p4_writes_after_or_on_the_registration_line_are_qualified",
    probe=_probe_p4_after_or_on_the_line_is_qualified,
    note="the after-or-on-the-line branch keeps a definite 'nothing is published' beside the bound clause",
)


THE_DEPTH_BOUND_NAMED_NOWHERE = Mutation(
    name="the depth bound named nowhere (the bound clause dropped)",
    target="facts",
    old=("            if cut:\n"
         "                missing = f\"{missing}; and {_bound_clause(publisher, cut)}\"\n"),
    new="",
    test="test_p4_a_publication_three_calls_down_names_the_bound",
    probe=_probe_p4_three_calls_down_names_the_bound,
    note="today's silence: the refusal stops at two calls and says nothing about where it stopped",
)

THE_ONLY_WRITE_CLAIM_KEPT_PAST_THE_BOUND = Mutation(
    name="the only-write claim kept past the bound (the qualified branch dropped)",
    target="facts",
    old=("            elif after and not beside and not [s for s in after if s != raced] and cut:\n"
         "                missing = (f\"nothing these facts place within two calls of {_short(publisher)} is published "
         "before the \"\n"),
    new=("            elif False:\n"
         "                missing = (f\"nothing these facts place within two calls of {_short(publisher)} is published "
         "before the \"\n"),
    test="test_p4_a_placed_body_past_its_own_unit_is_named",
    probe=_probe_p4_a_placed_unit_names_its_own_bound,
    note="a cut walk falls through to 'the only write these facts place', which the appended clause contradicts",
)

A_REENTRY_AT_AN_EARLIER_LINE_NOT_CUT = Mutation(
    name="a re-entry at an earlier line not cut (the cut read as 'callee not reached')",
    target="facts",
    old="                     and (t not in at or at[name][0] < at[t][0]))\n",
    new="                     and t not in at)\n",
    test="test_p4_a_reentry_at_an_earlier_line_is_named",
    probe=_probe_p4_a_reentry_at_an_earlier_line_is_cut,
    note="the walk's own rule follows a call that reaches a callee earlier; a cut that forgets it hides a publication",
)

NOTHING_IS_PUBLISHED_UNQUALIFIED = Mutation(
    name="nothing is published, unqualified past the bound",
    target="facts",
    old=("            nothing = (f\"nothing these facts place within two calls of {_short(publisher)} is published\" "
         "if cut else\n"
         "                       \"nothing is published\")\n"),
    new="            nothing = \"nothing is published\"\n",
    test="test_p4_a_reentry_at_an_earlier_line_is_named",
    probe=_probe_p4_a_reentry_at_an_earlier_line_is_cut,
    note="a definite 'nothing is published' beside 'neither counted nor ruled out' contradicts itself",
)


# -- _region keeps the shallowest reach, so what lies within its bound does not depend on row order (0.8.0 R-06) ----
# ``_region`` walked a LIFO stack with a first-reach ``seen`` set: a function first popped at the bound by a long path
# was never walked again from a short one, so a function within the bound dropped out on one row order and not the
# other. Five readers take its set: the listener identification (default depth 4), the reader side, the callback's
# writes after the registration, a handed body's writes, and the close calls. The fix keeps each function's
# shallowest depth and walks it again when a later path reaches it shallower — ``_region_calls``'s own rule. Every
# table here is built in both row orders, and each order must give the same answer.
R06_ORDERS = (("y", "c"), ("c", "y"))


def _r06_fn(line: int, calls: list | None = None, accesses: list | None = None) -> dict:
    return {"file": P3_FILE, "line": line, "calls": list(calls) if calls else [],
            "accesses": list(accesses) if accesses else []}


def _r06_call(target: str, line: int) -> dict:
    return {"line": line, "targets": [target], "text": f"{target.rsplit('.', 1)[-1]}()", "status": "proj"}


def _r06_rows(order: tuple, y: dict, c: dict) -> list:
    return [{"y": y, "c": c}[k] for k in order]


def _r06_probe_e(order: tuple) -> dict:
    """G1: body B calls Y and C, C calls Y, and Y calls Wr, which writes state — Wr is two calls below B either way."""
    write = {"rw": "write", "state": "fx.Pub.state", "line": 8}
    return {"fx.Pub.B": _r06_fn(1, _r06_rows(order, _r06_call("fx.Pub.Y", 2), _r06_call("fx.Pub.C", 3))),
            "fx.Pub.C": _r06_fn(4, [_r06_call("fx.Pub.Y", 9)]),
            "fx.Pub.Y": _r06_fn(5, [_r06_call("fx.Pub.Wr", 8)]),
            "fx.Pub.Wr": _r06_fn(7, accesses=[write])}


def _r06_reader_table(order: tuple) -> dict:
    """G3, the reader side: the sink calls h at 39; h calls y and c, c calls y, y calls r, and r reads kex."""
    functions = _p3_functions([_p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.sink"]["calls"] = [_r06_call("fx.Svc.h", 39)]
    functions["fx.Svc.h"] = _r06_fn(52, _r06_rows(order, _r06_call("fx.Svc.y", 53), _r06_call("fx.Svc.c", 54)))
    functions["fx.Svc.c"] = _r06_fn(55, [_r06_call("fx.Svc.y", 56)])
    functions["fx.Svc.y"] = _r06_fn(57, [_r06_call("fx.Svc.r", 58)])
    functions["fx.Svc.r"] = _r06_fn(59, accesses=[_p3_read("fx.Svc.kex", 60)])
    return functions


def _r06_two_registrations_table(order: tuple) -> dict:
    """G4, the listener: the registration at 12 installs a body that reaches assign through y (two calls), and also
    through ca -> cb -> cc -> y (y at the bound of 4); a second registration at 14 installs assign directly, and
    publish writes kex at 13, between the two."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": 13, "rw": "write", "state": "fx.Svc.kex"}]
    functions["fx.Svc.publish$lambda@12:31"]["calls"] = _r06_rows(order, _r06_call("fx.Svc.y", 12),
                                                                  _r06_call("fx.Svc.ca", 12))
    functions["fx.Svc.ca"] = _r06_fn(30, [_r06_call("fx.Svc.cb", 31)])
    functions["fx.Svc.cb"] = _r06_fn(32, [_r06_call("fx.Svc.cc", 33)])
    functions["fx.Svc.cc"] = _r06_fn(34, [_r06_call("fx.Svc.y", 35)])
    functions["fx.Svc.y"] = _r06_fn(36, [_r06_call("fx.Svc.assign", 37)])
    functions["fx.Svc.publish"]["calls"] += [
        {"line": 14, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
        {"line": 14, "text": "lambda", "status": "arg", "targets": ["fx.Svc.publish$lambda@14:31"]}]
    functions["fx.Svc.publish$lambda@14:31"] = _r06_fn(14, [_r06_call("fx.Svc.assign", 14)])
    return functions


def _r06_callback_table(order: tuple) -> dict:
    """G5, the callback's writes: the registration's body calls y and c, c calls y, y calls assign; kex at 13."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": 13, "rw": "write", "state": "fx.Svc.kex"}]
    functions["fx.Svc.publish$lambda@12:31"]["calls"] = _r06_rows(order, _r06_call("fx.Svc.y", 12),
                                                                  _r06_call("fx.Svc.c", 12))
    functions["fx.Svc.c"] = _r06_fn(30, [_r06_call("fx.Svc.y", 31)])
    functions["fx.Svc.y"] = _r06_fn(36, [_r06_call("fx.Svc.assign", 37)])
    return functions


def _r06_handed_table(order: tuple) -> dict:
    """G6, a handed body: publish hands task to an executor at 11; task calls y and c, c calls y, y calls wr."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.task"] = _r06_fn(30, _r06_rows(order, _r06_call("fx.Svc.y", 31), _r06_call("fx.Svc.c", 32)))
    functions["fx.Svc.c"] = _r06_fn(33, [_r06_call("fx.Svc.y", 34)])
    functions["fx.Svc.y"] = _r06_fn(35, [_r06_call("fx.Svc.wr", 36)])
    functions["fx.Svc.wr"] = _r06_fn(37, accesses=[{"line": 38, "rw": "write", "state": "fx.Svc.kex"}])
    return functions


def _r06_close_table(order: tuple) -> dict:
    """G7, the close calls: the handler calls y and c, c calls y, y calls cl, and cl makes a close call."""
    return {"fx.H.exceptionCaught": {"line": 1, "calls": _r06_rows(
                order, {"line": 2, "targets": ["fx.H.y"], "text": "y()"}, {"line": 3, "targets": ["fx.H.c"], "text": "c()"})},
            "fx.H.c": {"line": 5, "calls": [{"line": 6, "targets": ["fx.H.y"], "text": "y()"}]},
            "fx.H.y": {"line": 7, "calls": [{"line": 8, "targets": ["fx.H.cl"], "text": "cl()"}]},
            "fx.H.cl": {"line": 9, "calls": [{"line": 10, "targets": [], "text": "session.close(true)"}]}}


def _r06_answers(module, root: Path, functions: dict, handoffs=None) -> dict:
    """Every obligation's answer on an R-06 table, through ``from_inputs``, in a tree whose fx/Svc.java is readable."""
    from types import SimpleNamespace

    (root / "fx").mkdir(parents=True, exist_ok=True)
    (root / P3_FILE).write_text("".join(f"    // line {i}\n" for i in range(1, 61)))
    facts = SimpleNamespace(functions=functions, handoffs=handoffs if handoffs else (lambda name: []),
                            _derived={"placed_bodies": []})
    return {o.id: o for o in module.from_inputs(SimpleNamespace(facts=facts), P3_ACTORS, root=root, sink_line=45,
                                                profile=PROFILE_PEER_KEX_RACE)}


R06_FIRST_REGISTRATION = (
    "publish writes kex in publish at line 13; writes ready in assign, the callback its registration at line 12 "
    "installs, and ready is the field the fault line reads, so its assignment is the window itself: every one of "
    "those writes is after the registration at line 12, so nothing is published before the window opens")
R06_NO_BLOCKING = ("the extractor records no blocking facts, so whether the publisher waits after the registration "
                   "cannot be decided from this tree's facts")


def _probe_r06_the_first_registration_is_found_in_both_orders(module, context) -> None:
    """G4's own assertion: in both row orders the registration at 12 is the listener, and nothing passes.

    R-09 re-aims the sentence at the ruled text: the second installation, the row at 14, is named with the
    placing the line order gives it. ``R06_FIRST_REGISTRATION`` stays the base substring it still is."""
    assert R06_FIRST_REGISTRATION in R09_G4_SENTENCE
    for i, order in enumerate(R06_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r06_two_registrations_table(order))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        assert got["publish-before-assign"].missing == R09_G4_SENTENCE, (
            order, got["publish-before-assign"].missing)
        assert got["async-transport"].passed is False, (order, got["async-transport"].evidence)
        assert got["async-transport"].missing == R06_NO_BLOCKING, (order, got["async-transport"].missing)


def _probe_r06_a_target_without_an_entry_is_left_out(module, context) -> None:
    """G9's own assertion: a call row whose target has no entry in the table adds nothing, at any depth."""
    functions = {"fx.Q.B": {"calls": [{"line": 1, "targets": ["fx.Q.Y"]}, {"line": 2, "targets": ["fx.Q.Gone"]}]},
                 "fx.Q.Y": {"calls": [{"line": 3, "targets": ["fx.Q.Gone"]}]}}
    for depth in (0, 1, 2):
        assert module._region("fx.Q.B", functions, depth=depth, bound=[]) == ({"fx.Q.B"} if depth == 0
                                                                   else {"fx.Q.B", "fx.Q.Y"}), depth
    assert module._region("fx.Q.Gone", functions, depth=2, bound=[]) == set()


THE_INDEX_GAP_WALKED_IN_REGION = Mutation(
    name="_region records a target with no entry (the index-gap guard dropped)",
    target="facts",
    old="        if name not in functions:\n            continue\n        if name in shallowest and shallowest[name] <= d:\n",
    new="        if name in shallowest and shallowest[name] <= d:\n",
    test="test_r06_a_target_without_an_entry_is_left_out",
    probe=_probe_r06_a_target_without_an_entry_is_left_out,
    note="a target the table has no entry for is recorded, and below the bound its calls are read from no entry",
    expect=(AssertionError, KeyError),
)


THE_FIRST_REACH_KEPT_IN_REGION = Mutation(
    name="_region keeps the first reach (the shallowest-reach rule dropped)",
    target="facts",
    old="        if name in shallowest and shallowest[name] <= d:\n",
    new="        if name in shallowest:\n",
    test="test_r06_the_first_registration_is_the_listener_in_both_orders",
    probe=_probe_r06_the_first_registration_is_found_in_both_orders,
    note="today's walk: the later row is popped first, and a function it meets at the bound is never walked again",
)


# -- Amendment A: each bounded walk names its own cut, recorded where it makes it (0.8.0) --------------------------
# Two walks whose cut a sentence reads, ``_region`` (the reader side) and ``_region_calls`` (the verdict walk), now
# record the entries they stop at in their own cutoff branch, and hand the calls past them to the sentence through
# ``bound``; the verdict walk's list is no longer recomputed after it by a second reading. A1 rides along: a call past the bound is
# "handed over" by its own row's status, not by whether its callee is a body some other row hands over.
AMA_BOUND_HEAD = ("nothing these facts place within two calls of publish is published before the registration at line "
                  f"12: {P4_ONLY_WINDOW}; and {P4_BOUND}")
AMA_READER_REFUSAL = ("kex is written before the registration, but nothing on the path to sink reads it before the "
                      "fault line: the guard does not validate it")
AMA_READER_CLAUSE = ("; and the calls sink makes before the fault line are read only two calls deep, so a read past "
                     "that bound is neither counted nor ruled out; the calls past it are ")


def _ama_plain_call_to_a_body_placed_elsewhere() -> tuple[dict, list]:
    """A1: a2, at the bound, calls helper plainly at 55; helper is handed over and placed only in ``other``, which
    nothing reaches. The call is a plain call, whatever another row does with its callee."""
    functions, _ = _p4_functions(2, write=False)
    functions["fx.Svc.helper"] = _p4_fn(40, writes=[41])
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.other"] = _p4_fn(30, [
        {"line": 31, "targets": ["fx.Svc.run"], "text": "run(this::helper)", "status": "proj"},
        {"line": 31, "targets": ["fx.Svc.helper"], "text": "this::helper", "status": "arg"}])
    functions["fx.Svc.a2"]["calls"] = [_p4_call(55, "fx.Svc.helper")]
    return functions, [{"function": "fx.Svc.other", "line": 31, "body": "fx.Svc.helper", "carrier": "fx.Svc.run",
                        "carrier_line": 31}]


def _ama_reader_chain(depth: int) -> dict:
    """The reader side: the sink calls h at 39, and a chain ``depth`` calls below h ends in the function that reads
    kex (h -> y -> z -> r at three). The publisher writes kex at 11, before the registration."""
    functions = _p3_functions([_p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.sink"]["calls"] = [_r06_call("fx.Svc.h", 39)]
    chain = ["fx.Svc.h", "fx.Svc.y", "fx.Svc.z", "fx.Svc.r"][: depth + 1]
    for i, name in enumerate(chain):
        nxt = [_r06_call(chain[i + 1], 53 + 2 * i)] if i + 1 < len(chain) else []
        reads = [_p3_read("fx.Svc.kex", 60)] if i + 1 == len(chain) else []
        functions[name] = _r06_fn(52 + 2 * i, nxt, reads)
    return functions


def _ama_reader_read_by_another_walk() -> dict:
    """The reader side, with a call another walk read: G3's chain, r reading nothing, z also calling q at 58, and the
    sink calling r directly at 40. z's call to r is past the bound of h's walk, but r was read by the walk from 40."""
    functions = _ama_reader_chain(3)
    functions["fx.Svc.r"]["accesses"] = []
    functions["fx.Svc.z"]["calls"].append(_r06_call("fx.Svc.q", 58))
    functions["fx.Svc.q"] = _r06_fn(61)
    functions["fx.Svc.sink"]["calls"].append(_r06_call("fx.Svc.r", 40))
    return functions


def _ama_region_with_a_handed_body() -> dict:
    """``_region``'s flag: a -> b -> c, and c, at the bound, hands a lambda over at 3 and calls d at 4."""
    return {"fx.L.a": {"calls": [{"line": 1, "targets": ["fx.L.b"]}]},
            "fx.L.b": {"calls": [{"line": 2, "targets": ["fx.L.c"]}]},
            "fx.L.c": {"calls": [{"line": 3, "targets": ["fx.L.a$lambda@3:9"], "status": "arg"},
                                 {"line": 4, "targets": ["fx.L.d"]}]},
            "fx.L.a$lambda@3:9": {"calls": []},
            "fx.L.d": {"calls": []}}


def _ama_publisher_back_at_the_bound() -> dict:
    """A cycle that brings the publisher back to the bound: p (declared at 10) calls q at 3 and r at 4, q calls p.
    The walk re-enters p through q at line 3, earlier than p's own line, and stops there, where its call to r, reached
    at 4, would be a re-entry at an earlier line; p's rows were read at depth 0, so none is past the bound."""
    return {"fx.Q.p": {"line": 10, "calls": [{"line": 3, "targets": ["fx.Q.q"], "status": "proj"},
                                             {"line": 4, "targets": ["fx.Q.r"], "status": "proj"}]},
            "fx.Q.q": {"line": 20, "calls": [{"line": 21, "targets": ["fx.Q.p"], "status": "proj"}]},
            "fx.Q.r": {"line": 30, "calls": []}}


def _probe_ama_a_plain_call_is_not_handed_over(module, context) -> None:
    """A1's own assertion: a plain call to a body placed elsewhere is named as the call it is."""
    functions, rows = _ama_plain_call_to_a_body_placed_elsewhere()
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == AMA_BOUND_HEAD + "a2's call to helper at line 55", got.missing


def _probe_ama_the_reader_side_names_its_cut(module, context) -> None:
    """The reader side's own assertion: a read three calls below h is past the bound, and the refusal says so."""
    got = _r06_answers(module, Path(context.root), _ama_reader_chain(3))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == AMA_READER_REFUSAL + AMA_READER_CLAUSE + "z's call to r at line 57", got.missing


def _probe_ama_a_call_another_reader_walk_read_is_not_listed(module, context) -> None:
    """F2's own assertion: the reader clause lists z's call to q, and not z's call to r, which another walk read."""
    got = _r06_answers(module, Path(context.root), _ama_reader_read_by_another_walk())["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == AMA_READER_REFUSAL + AMA_READER_CLAUSE + "z's call to q at line 58", got.missing


def _probe_ama_the_region_marks_a_handed_body(module, context) -> None:
    """``_region``'s own assertion: an argument row past the bound is recorded as handed over, by its row."""
    cut: list = []
    module._region("fx.L.a", _ama_region_with_a_handed_body(), depth=2, bound=cut)
    assert module._cut_list(module._past_the_bound(cut)) == (
        "the body at line 3, handed over by c at line 3; c's call to d at line 4"), cut


def _probe_ama_a_publisher_back_at_the_bound_cuts_nothing(module, context) -> None:
    """A publisher a cycle brings back to the bound adds no row: its own rows were read at depth 0."""
    cut: list = []
    module._region_calls("fx.Q.p", _ama_publisher_back_at_the_bound(), depth=2, placed={}, bound=cut)
    assert cut == [], cut


THE_REGION_CUT_NOT_RECORDED = Mutation(
    name="_region's cut not recorded where it stops (the reader side's bound named nowhere)",
    target="facts",
    old="            stopped.append(name)        # the cut, recorded where the walk makes it\n",
    new="            pass\n",
    test="test_ama_the_reader_side_names_the_calls_past_its_bound",
    probe=_probe_ama_the_reader_side_names_its_cut,
    note="the reader walk stops at z and records nothing, so a refusal that found no read says nothing of the bound",
)

THE_REGION_CALLS_CUT_NOT_RECORDED = Mutation(
    name="_region_calls's cut not recorded where it stops (the re-entry the bound alone stopped named nowhere)",
    target="facts",
    old="            stopped.append((name, top, path))       # the cut, recorded where the walk makes it\n",
    new="            pass\n",
    test="test_p4_a_reentry_at_an_earlier_line_is_named",
    probe=_probe_p4_a_reentry_at_an_earlier_line_is_cut,
    note="the verdict walk stops at a2 and records nothing, so the call that would re-enter a3 at 11 is not named",
)

A_PLAIN_CALL_HANDED_OVER_BY_ITS_CALLEE = Mutation(
    name="a call past the bound marked handed over by its callee, not its row (A1 restored)",
    target="facts",
    old=("        bound.extend((name, c.get(\"line\"), t, c.get(\"status\") == \"arg\", path)\n"
         "                     for name, top, path in stopped if name != fn and at[name][0] == top\n"),
    new=("        bound.extend((name, c.get(\"line\"), t, placed is not None and t in {k[2] for k in placed}, path)\n"
         "                     for name, top, path in stopped if name != fn and at[name][0] == top\n"),
    test="test_ama_a_plain_call_to_a_body_placed_elsewhere_is_a_call",
    probe=_probe_ama_a_plain_call_is_not_handed_over,
    note="today's reading: helper is a placed body somewhere, so a2's plain call to it reads as handed over by a2",
)

A_CALL_ANOTHER_READER_WALK_READ_LISTED = Mutation(
    name="the reader clause lists a call whose callee another reader walk read (the read filter dropped)",
    target="facts",
    old="        if t in read:\n            continue\n",
    new="        if False:\n            continue\n",
    test="test_ama_a_call_another_reader_walk_read_is_not_listed",
    probe=_probe_ama_a_call_another_reader_walk_read_is_not_listed,
    note="r was read through the sink's call at 40, so a read of kex there would have been counted; listing z's call "
         "to r says a read there is not ruled out",
)

A_HANDED_BODY_IN_THE_REGION_LISTED_AS_A_CALL = Mutation(
    name="_region's cut marks an argument row as a call (the row's own flag dropped)",
    target="facts",
    old="    bound.extend((n, c.get(\"line\"), t, c.get(\"status\") == \"arg\", ()) for n in stopped\n",
    new="    bound.extend((n, c.get(\"line\"), t, False, ()) for n in stopped\n",
    test="test_ama_the_region_marks_a_body_handed_over_past_its_bound",
    probe=_probe_ama_the_region_marks_a_handed_body,
    note="the lambda handed over at 3 reads as c's call to a lambda's internal name",
)

THE_READER_BOUND_UNSAID = Mutation(
    name="the reader side's refusal says nothing of its bound (the clause dropped)",
    target="facts",
    old="                if listed:\n",
    new="                if False:\n",
    test="test_ama_the_reader_side_names_the_calls_past_its_bound",
    probe=_probe_ama_the_reader_side_names_its_cut,
    note="the refusal reads as if nothing on the path reads kex, when a read past the bound is not ruled out",
)

A_PUBLISHER_BACK_AT_THE_BOUND_LISTED = Mutation(
    name="a publisher a cycle brings back to the bound listed past it (the publisher's exclusion dropped)",
    target="facts",
    old="                     for name, top, path in stopped if name != fn and at[name][0] == top\n",
    new="                     for name, top, path in stopped if at[name][0] == top\n",
    test="test_ama_a_publisher_back_at_the_bound_adds_no_row",
    probe=_probe_ama_a_publisher_back_at_the_bound_cuts_nothing,
    note="the old reading skipped the publisher's rows; without the exclusion its call to q is listed as cut",
)


# -- Tail 4: every handing of every body is named, whatever the row order (0.8.0) --------------------------------
# ``_handed_bodies`` reads the verdict walk's own region, every function of it, instead of a walk of its own that kept
# each function's first reach; it names each handing, not each body, so a second handing of one body is kept; a body
# read to its bound with no write found there is named, with the calls past that bound; and a call past the bound is
# marked handed over when any of its rows hands it over, in any row order.
T4_W = {"rw": "write", "state": "fx.Pub.state", "line": 9}


def _t4_fn(calls=(), accesses=(), line: int = 1) -> dict:
    return {"line": line, "file": "", "calls": list(calls), "accesses": list(accesses)}


def _t4_call(target, line: int, text: str = "c()") -> dict:
    return {"line": line, "targets": [target] if target else [], "text": text, "status": "proj" if target else "ext"}


def _t4_arg(target: str, line: int) -> dict:
    return {"line": line, "targets": [target], "status": "arg", "text": "lambda"}


def _t4_carrier_table(order: tuple) -> tuple[dict, dict]:
    """The carrier probe (A): run hands P over at 10 (placed at its carrier) and calls T at 11; P and T both call X,
    X calls Z, and Z hands B, which writes state, to an executor at 41. Z is in the verdict walk's region either way."""
    rows = {"P": [_t4_arg("fx.Pub.P", 10), _t4_call(None, 10, "carrier(p)")], "T": [_t4_call("fx.Pub.T", 11, "t()")]}
    functions = {"fx.Pub.run": _t4_fn(sum((rows[k] for k in order), [])),
                 "fx.Pub.P": _t4_fn([_t4_call("fx.Pub.X", 20, "x()")]),
                 "fx.Pub.T": _t4_fn([_t4_call("fx.Pub.X", 30, "x()")]),
                 "fx.Pub.X": _t4_fn([_t4_call("fx.Pub.Z", 40, "z()")]),
                 "fx.Pub.Z": _t4_fn(), "fx.Pub.B": _t4_fn([], [T4_W])}
    return functions, {("fx.Pub.run", 10, "fx.Pub.P"): {"carrier": "fx.Pub.carrier", "carrier_line": 10}}


def _t4_z_hands_b_off(name: str) -> list:
    return [{"targets": ["fx.Pub.B"], "api": "execute", "executor": "fx.Exec", "line": 41}] if name == "fx.Pub.Z" else []


def _probe_t4_a_body_past_a_carrier_is_named_in_both_orders(module, context) -> None:
    """(b)'s own assertion: Z's hand-off is named in both row orders, as the verdict walk reaches Z in both."""
    for order in (("P", "T"), ("T", "P")):
        functions, placed = _t4_carrier_table(order)
        got = module._handed_bodies("fx.Pub.run", functions, handoffs=_t4_z_hands_b_off, placed=placed)
        assert [(h["took"], sorted(h["states"]), h["deferred"]) for h in got] == [
            ("execute on Exec at line 41 in Z", ["fx.Pub.state"], True)], (order, got)


def _t4_deep_table(depth: int) -> dict:
    """(a): run hands a lambda to ``o.ifPresent`` at 5; the lambda calls a at 6, a calls b at 7, and from there a
    chain ``depth`` calls long ends in the write: the write is ``depth + 2`` calls below the body."""
    body = "fx.Pub.run$lambda@5:20"
    chain = ["fx.Pub.b", "fx.Pub.c", "fx.Pub.d"][:depth]
    functions = {"fx.Pub.run": _t4_fn([_t4_arg(body, 5), _t4_call(None, 5, "o.ifPresent(x -> a())")]),
                 body: _t4_fn([_t4_call("fx.Pub.a", 6, "a()")]), "fx.Pub.a": _t4_fn([_t4_call(chain[0], 7, "b()")])}
    for i, name in enumerate(chain):
        last = i == len(chain) - 1
        functions[name] = _t4_fn([] if last else [_t4_call(chain[i + 1], 8 + i)], [T4_W] if last else [])
    return functions


T4_DEEP = ("nothing here places any write of a body handed to 'o.ifPresent(x -> a())' at line 5: it writes no state "
           "within two calls of it, and these facts read it no further (past that bound: b's call to c at line 8), and "
           "these facts record no hand-off for that call, so nothing here says whether that body runs on the spot, "
           "before the registration, or in whatever runs it later")


def _probe_t4_a_body_written_past_its_bound_is_named(module, context) -> None:
    """(a)'s own assertion: the write two calls past the body's bound is not ruled out, so the handing is named with
    the call past that bound; a body whose whole region is read and writes nothing there is not named."""
    got = module._handed_bodies("fx.Pub.run", _t4_deep_table(2))
    assert [(h["took"], h["states"], h["deep"]) for h in got] == [
        ("'o.ifPresent(x -> a())' at line 5", set(), [("fx.Pub.b", 8, "fx.Pub.c", False, ())])], got
    assert module._handed_clause(got) == T4_DEEP, module._handed_clause(got)
    quiet = _t4_deep_table(2)
    quiet["fx.Pub.b"]["calls"] = []
    assert module._handed_bodies("fx.Pub.run", quiet) == [], "a body whose whole region writes nothing is named"


def _probe_t4_a_handed_off_body_written_past_its_bound_is_named(module, context) -> None:
    """(a), the hand-off source: the same body handed to an executor at 5 is named as deferred, with its cut."""
    functions = _t4_deep_table(2)
    functions["fx.Pub.run"]["calls"] = []
    off = (lambda name: [{"targets": ["fx.Pub.run$lambda@5:20"], "api": "execute", "executor": "fx.Exec", "line": 5}]
           if name == "fx.Pub.run" else [])
    got = module._handed_bodies("fx.Pub.run", functions, handoffs=off)
    assert [(h["took"], h["deferred"], h["deep"]) for h in got] == [
        ("execute on Exec at line 5", True, [("fx.Pub.b", 8, "fx.Pub.c", False, ())])], got


def _t4_twice_handed_table(publisher_hands: bool = True) -> dict:
    """(c), probe B: run calls X at 3, registers at 10, and hands W to ``a.ifPresent`` at 20; X
    hands the same W to ``b.ifPresent`` at 50. W writes state."""
    pub = [_t4_call("fx.Pub.X", 3, "x()"), _t4_call(None, 10, "f.addListener(l)")]
    if publisher_hands:
        pub += [_t4_arg("fx.Pub.W", 20), _t4_call(None, 20, "a.ifPresent(this::w)")]
    return {"fx.Pub.run": _t4_fn(pub),
            "fx.Pub.X": _t4_fn([_t4_arg("fx.Pub.W", 50), _t4_call(None, 50, "b.ifPresent(this::w)")]),
            "fx.Pub.W": _t4_fn([], [T4_W])}


def _probe_t4_every_handing_of_one_body_is_named(module, context) -> None:
    """(c)'s own assertion: W handed twice is named twice — after the registration at 20, and in X at 50, which may
    run before it — and W handed to an executor in run and to ``b.ifPresent`` in X is named for both (probe D)."""
    got = module._handed_bodies("fx.Pub.run", _t4_twice_handed_table())
    assert [(h["took"], h["callee"]) for h in got] == [
        ("'a.ifPresent(this::w)' at line 20", ""), ("'b.ifPresent(this::w)' at line 50 in X", "fx.Pub.X")], got
    off = (lambda name: [{"targets": ["fx.Pub.W"], "api": "execute", "executor": "fx.Exec", "line": 20}]
           if name == "fx.Pub.run" else [])
    got = module._handed_bodies("fx.Pub.run", _t4_twice_handed_table(publisher_hands=False), handoffs=off)
    assert [(h["took"], h["deferred"]) for h in got] == [
        ("execute on Exec at line 20", True), ("'b.ifPresent(this::w)' at line 50 in X", False)], got


def _probe_t4_the_registration_body_handed_elsewhere_is_named(module, context) -> None:
    """(c), the registration's body (probe C): W is what the registration at 10 installs, and is also handed to
    ``o.ifPresent`` at 5. The registration's own row is not named; the other handing is."""
    registration = {"line": 10, "targets": [], "text": "f.addListener(this::w)", "status": "ext"}
    functions = {"fx.Pub.run": _t4_fn([_t4_arg("fx.Pub.W", 5), _t4_call(None, 5, "o.ifPresent(this::w)"),
                                       _t4_arg("fx.Pub.W", 10), registration]),
                 "fx.Pub.W": _t4_fn([], [T4_W])}
    got = module._handed_bodies("fx.Pub.run", functions, through_registration=registration,
                                registration_bodies=frozenset({"fx.Pub.W"}))
    assert [h["took"] for h in got] == ["'o.ifPresent(this::w)' at line 5"], got


def _probe_t4_one_handing_recorded_twice_is_named_once(module, context) -> None:
    """One handing in both sources — a hand-off record and an argument row for the same body on the same line, as a
    hand-built table may give — is named once, as the deferred hand-off the record says it is."""
    functions = {"fx.Pub.run": _t4_fn([_t4_arg("fx.Pub.W", 5), _t4_call(None, 5, "pool.execute(this::w)")]),
                 "fx.Pub.W": _t4_fn([], [T4_W])}
    off = (lambda name: [{"targets": ["fx.Pub.W"], "api": "execute", "executor": "fx.Pool", "line": 5}]
           if name == "fx.Pub.run" else [])
    got = module._handed_bodies("fx.Pub.run", functions, handoffs=off)
    assert [(h["took"], h["deferred"]) for h in got] == [("execute on Pool at line 5", True)], got


def _probe_t4_hand_offs_come_first_in_a_function(module, context) -> None:
    """Within one function the hand-offs come before the argument rows, as the old walk listed them: an argument row
    at 3 and a hand-off at 5 are named hand-off first, so a refusal that named both keeps its bytes."""
    functions = {"fx.Pub.run": _t4_fn([_t4_arg("fx.Pub.V", 3), _t4_call(None, 3, "o.ifPresent(this::v)")]),
                 "fx.Pub.V": _t4_fn([], [T4_W]), "fx.Pub.W": _t4_fn([], [T4_W])}
    off = (lambda name: [{"targets": ["fx.Pub.W"], "api": "execute", "executor": "fx.Pool", "line": 5}]
           if name == "fx.Pub.run" else [])
    got = module._handed_bodies("fx.Pub.run", functions, handoffs=off)
    assert [(h["took"], h["deferred"]) for h in got] == [("execute on Pool at line 5", True),
                                                       ("'o.ifPresent(this::v)' at line 3", False)], got


def _t4_placed_registration_body_table() -> tuple[dict, list]:
    """R-06's G5 table, and publish also hands the registration's own body to ``run(r)`` at 10, a handing the facts
    place at run. The verdict walk does not count a placed body that is the registration's, so the handing at 10,
    before the registration at 12, is named."""
    functions = _r06_callback_table(R06_ORDERS[0])
    body = "fx.Svc.publish$lambda@12:31"
    functions["fx.Svc.publish"]["calls"][:0] = [
        {"line": 10, "targets": [body], "text": "lambda", "status": "arg"},
        {"line": 10, "targets": ["fx.Svc.run"], "text": "run(r)", "status": "proj"}]
    functions["fx.Svc.run"] = _r06_fn(58)
    return functions, [{"function": "fx.Svc.publish", "line": 10, "body": body, "carrier": "fx.Svc.run",
                        "carrier_line": 10}]


T4_PLACED_REGISTRATION_BODY = R06_FIRST_REGISTRATION + (
    "; and nothing here places the write of a body handed to 'run(r)' at line 10: it writes ready, and these facts "
    "record no hand-off for that call, so nothing here says whether that body runs on the spot, before the "
    "registration, or in whatever runs it later")


def _probe_t4_a_placed_registration_body_is_named(module, context) -> None:
    """(c)'s placed half: a placed body is skipped only where the verdict walk counts it, and it does not count one that
    is the registration's own body, so that handing is named with its write."""
    functions, rows = _t4_placed_registration_body_table()
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == T4_PLACED_REGISTRATION_BODY, got.missing


def _probe_t4_one_call_past_the_bound_reads_the_same_in_any_order(module, context) -> None:
    """(d)'s own assertion: a handing and a plain call of t on one line are one call, handed over, in both orders;
    two placement paths for one call keep the least, in both orders."""
    rows = [("fx.M.f", 1, "fx.M.t", True, ()), ("fx.M.f", 1, "fx.M.t", False, ())]
    for cut in (rows, rows[::-1]):
        assert module._past_the_bound(cut) == [("fx.M.f", 1, "fx.M.t", True, ())], cut
    paths = [("fx.M.f", 2, "fx.M.u", False, (("fx.M.b", "fx.M.c", 3),)),
             ("fx.M.f", 2, "fx.M.u", False, (("fx.M.a", "fx.M.c", None),))]
    for cut in (paths, paths[::-1]):
        assert module._past_the_bound(cut) == [("fx.M.f", 2, "fx.M.u", False, (("fx.M.a", "fx.M.c", None),))], cut


def _t4_random_table(rng) -> tuple[dict, dict, dict]:
    """A constructed table of handings in units: a plain call row, or an argument row followed by the call that took
    it (the extractor's own order), some placed at a carrier; some functions write state, some hand a body off."""
    names = [f"fx.R.f{i}" for i in range(rng.randint(2, 6))]
    units: dict = {}
    placed: dict = {}
    offs: dict = {}
    functions: dict = {}
    for i, name in enumerate(names):
        units[name] = []
        for k in range(rng.randint(0, 3)):
            target, line = rng.choice(names), rng.choice([2, 3, 5, 8])
            if rng.random() < 0.5:
                units[name].append([_t4_call(target, line, f"c{i}_{k}()")])
            else:
                units[name].append([_t4_arg(target, line), _t4_call(None, line, f"h{i}_{k}(x -> y())")])
                if rng.random() < 0.4:
                    placed[(name, line, target)] = {"carrier": rng.choice(names), "carrier_line": rng.choice([1, 4])}
        if rng.random() < 0.3:
            offs[name] = [{"targets": [rng.choice(names)], "api": "execute", "executor": "fx.Exec",
                           "line": rng.choice([2, 6])}]
        functions[name] = _t4_fn([], [T4_W] if rng.random() < 0.4 else [])
    return functions, units, (placed, offs)


def _t4_reference(fn: str, region, functions: dict, offs: dict, placed: dict) -> list:
    """Every handing in the region, read from the definition alone: each hand-off record and each argument row with
    the call row after it, in each function the region holds, whose body writes or is read to its bound."""
    def holds(bodies):
        deep: list = []
        return facts_mod._writes_inside(bodies, functions, bound=deep) or deep

    out = []
    for name in region:
        callee = "" if name == fn else name
        for h in offs.get(name, []):
            if holds([t for t in h["targets"] if t in functions]):
                out.append((callee, h["line"], "execute", True))
        calls = functions[name]["calls"]
        for i, row in enumerate(calls):
            if row.get("status") == "arg":
                bodies = [t for t in row["targets"] if t in functions and (name, row["line"], t) not in placed
                          and not any(h["line"] == row["line"] and t in h["targets"] for h in offs.get(name, []))]
                if holds(bodies):
                    out.append((callee, calls[i + 1]["line"], calls[i + 1]["text"], False))
    return sorted(out)


def _probe_t4_every_row_order_names_the_same_handings(module, context, tables: int = 160) -> None:
    """The order check: every permutation of each function's units (up to 24 per table), against the reference.
    Where a permutation's verdict region is the first's, the named handings are the same list; where the region
    itself moves (the depth re-entry, not this item's), each function it lost is named past the bound."""
    import itertools
    import random

    rng = random.Random(8044)
    for _ in range(tables):
        functions, units, (placed, offs) = _t4_random_table(rng)
        fn = next(iter(functions))
        orders = [list(itertools.permutations(range(len(units[n])))) for n in functions]
        base = None
        for pick in range(24):
            for n, perms in zip(functions, orders):
                order = perms[pick % len(perms)] if pick < len(perms) else rng.choice(perms)
                functions[n]["calls"] = [row for j in order for row in units[n][j]]
            cut: list = []
            region, _ = module._region_calls(fn, functions, depth=2, placed=placed, bound=cut)
            got = module._handed_bodies(fn, functions, handoffs=lambda n: offs.get(n, []), placed=placed,
                                        region=region)
            seen = sorted((h["callee"], h["line"], h["took"].split(" at line ")[0].strip("'").split(" on ")[0],
                           h["deferred"]) for h in got)
            assert seen == _t4_reference(fn, region, functions, offs, placed), (functions, placed, offs, got)
            if base is None:
                base = (set(region), got)
            elif set(region) == base[0]:
                assert got == base[1], (functions, placed, offs, got, base[1])
            else:
                behind = {t for _, _, t, _, _ in module._past_the_bound(cut)}
                todo = list(behind)
                while todo:             # what lies behind a call past the bound: a write there is not ruled out
                    for row in functions.get(todo.pop(), {}).get("calls", []):
                        for t in row.get("targets") or []:
                            if t in functions and t not in behind:
                                behind.add(t)
                                todo.append(t)
                assert base[0] - set(region) <= behind, (functions, placed, offs)


T4_THE_HANDED_WALK_KEEPS_THE_FIRST_REACH = Mutation(
    name="the handed-body walk keeps each function's first reach again (its own walk, not the verdict region)",
    target="facts",
    old="    for name in region:\n",
    new=("    seen, queue, walked = {fn}, [(fn, 0)], []\n"
         "    while queue:\n"
         "        n, d = queue.pop()\n"
         "        walked.append(n)\n"
         "        for c in ((functions.get(n) or {}).get(\"calls\", []) if d < depth else []):\n"
         "            for t in c.get(\"targets\") or []:\n"
         "                if t in functions and t not in seen and (c.get(\"status\") != \"arg\"\n"
         "                                                         or (n, c.get(\"line\"), t) in (placed or {})):\n"
         "                    seen.add(t)\n"
         "                    queue.append((t, 0 if c.get(\"status\") == \"arg\" else d + 1))\n"
         "    for name in walked:\n"),
    test="test_t4_a_body_past_a_carrier_is_named_in_both_orders",
    probe=_probe_t4_a_body_past_a_carrier_is_named_in_both_orders,
    note="today's walk: in [P, T] order T is popped first and meets X at the bound, so P's shallower reach of X is "
         "never walked and Z's hand-off is not named, though the verdict walk reaches Z",
)

T4_A_DEEP_WRITE_SKIPPED = Mutation(
    name="a handed body read to its bound with no write found there skipped again (the deep-write skip)",
    target="facts",
    old="            if not states and not deep:\n                continue        # counted by the verdict walk",
    new="            if not states:\n                continue        # counted by the verdict walk",
    test="test_t4_a_body_written_past_its_bound_is_named",
    probe=_probe_t4_a_body_written_past_its_bound_is_named,
    note="the write is two calls past the body's bound, so no state is found and the handing went unnamed",
)

T4_A_DEEP_HANDED_OFF_WRITE_SKIPPED = Mutation(
    name="a handed-off body read to its bound with no write found there skipped again (the hand-off source)",
    target="facts",
    old="            if not states and not deep:\n                continue        # no body of this tree",
    new="            if not states:\n                continue        # no body of this tree",
    test="test_t4_a_handed_off_body_written_past_its_bound_is_named",
    probe=_probe_t4_a_handed_off_body_written_past_its_bound_is_named,
    note="the same skip in the hand-off branch: the deferred body's write past its bound went unnamed",
)

T4_A_SECOND_HANDING_COLLAPSED = Mutation(
    name="a second handing of one body dropped again (the body-keyed collapse)",
    target="facts",
    old="            deep = []\n",
    new=("            if any(h0[\"states\"] == _writes_inside(bodies, functions, bound=[]) for h0 in out):\n"
         "                continue\n"
         "            deep = []\n"),
    test="test_t4_every_handing_of_one_body_is_named",
    probe=_probe_t4_every_handing_of_one_body_is_named,
    note="W handed after the registration at 20 and in X at 50: with the second dropped, the clause says only the "
         "harmless one, after the window",
)

T4_ONE_HANDING_NAMED_TWICE = Mutation(
    name="a handing recorded as a hand-off and as an argument row named twice (the same-handing check dropped)",
    target="facts",
    old="                      and (arg.get(\"line\") or 0, t) not in recorded]\n",
    new="                      ]\n",
    test="test_t4_one_handing_recorded_twice_is_named_once",
    probe=_probe_t4_one_handing_recorded_twice_is_named_once,
    note="one handing, read from both sources, said both deferred and placed by nothing",
)

T4_THE_REGISTRATION_BODY_SKIPPED_BY_BODY = Mutation(
    name="every handing of the registration's body skipped again (the body-keyed registration filter)",
    target="facts",
    old="            bodies = [t for t in arg.get(\"targets\") or [] if t in functions\n",
    new="            bodies = [t for t in arg.get(\"targets\") or [] if t in functions and t not in registration_bodies\n",
    test="test_t4_the_registration_body_handed_elsewhere_is_named",
    probe=_probe_t4_the_registration_body_handed_elsewhere_is_named,
    note="probe C: W is installed at 10 and handed to o.ifPresent at 5, before it; the handing at 5 went unnamed",
)

T4_THE_HANDED_FLAG_LAST_ROW_WINS = Mutation(
    name="one call past the bound says what its last row says (the flag merge dropped)",
    target="facts",
    old="            rows[k] = (was[0] or arg, min(was[1], path, key=place))     # the least path, in any row order\n",
    new="            rows[k] = (arg, min(was[1], path, key=place))     # the least path, in any row order\n",
    test="test_t4_one_call_past_the_bound_reads_the_same_in_any_order",
    probe=_probe_t4_one_call_past_the_bound_reads_the_same_in_any_order,
    note="the amendment A advisory: a plain row after a handing of the same callee on the same line drops "
         "\"handed over\", in one order only",
)

T4_THE_PATH_LAST_ROW_WINS = Mutation(
    name="one call past the bound keeps its last row's placement path (the least-path merge dropped)",
    target="facts",
    old="            rows[k] = (was[0] or arg, min(was[1], path, key=place))     # the least path, in any row order\n",
    new="            rows[k] = (was[0] or arg, path)     # the least path, in any row order\n",
    test="test_t4_one_call_past_the_bound_reads_the_same_in_any_order",
    probe=_probe_t4_one_call_past_the_bound_reads_the_same_in_any_order,
    note="two stopped entries record one call with two paths: the sentence named whichever was popped last",
)

T4_THE_HANDINGS_IN_WALK_ORDER = Mutation(
    name="the handings returned in the region's order (the sort dropped)",
    target="facts",
    old=("    return sorted(out, key=lambda h: (h[\"callee\"] != \"\", h[\"callee\"], not h[\"deferred\"], h[\"line\"], "
         "h[\"took\"],\n"),
    new=("    return out or sorted(out, key=lambda h: (h[\"callee\"] != \"\", h[\"callee\"], not h[\"deferred\"], "
         "h[\"line\"], h[\"took\"],\n"),
    test="test_t4_every_row_order_names_the_same_handings",
    probe=_probe_t4_every_row_order_names_the_same_handings,
    note="the region is a dict built in walk order, so with no sort the clause's order moves with the rows",
)


T4_THE_HAND_OFFS_AFTER_THE_ROWS = Mutation(
    name="the hand-offs of one function listed among its argument rows by line (the hand-offs-first key dropped)",
    target="facts",
    old="not h[\"deferred\"], h[\"line\"]",
    new="h[\"line\"]",
    test="test_t4_hand_offs_come_first_in_a_function",
    probe=_probe_t4_hand_offs_come_first_in_a_function,
    note="an argument row at 3 and a hand-off at 5: the hand-off moves behind the row, and the clause's bytes move",
)


T4_A_PLACED_REGISTRATION_BODY_SKIPPED = Mutation(
    name="a placed body skipped even where it is the registration's own (the counted-body test loses its second half)",
    target="facts",
    old="in (placed or {}) and t not in registration_bodies)\n",
    new="in (placed or {}))\n",
    test="test_t4_a_placed_registration_body_is_named",
    probe=_probe_t4_a_placed_registration_body_is_named,
    note="the registration's body handed to run(r) at 10 and placed there: the verdict walk does not count it, and "
         "the refusal stopped naming it",
)


# -- R-07: "the only state" is said only when no other state is written before the registration (0.8.0) -------------

R07_READY, R07_KEX = "fx.Svc.ready", "fx.Svc.kex"


def _r07_write(state: str, line: int) -> dict:
    return {"line": line, "rw": "write", "state": state}


def _r07_uncut_table(*writes: tuple) -> dict:
    """The P3 table with ``publish``'s own writes set to ``writes`` and a sink that reads only ready (the raced field)
    at 45, so a kex written before the registration is read by nothing on the way to the fault line."""
    functions = _p3_functions([_p3_read(R07_READY, 45)])
    functions["fx.Svc.publish"]["accesses"] = [_r07_write(s, ln) for s, ln in writes]
    return functions


def _r07_cut_table() -> dict:
    """Amendment A's G9 table (ready written by publish at 11, a kex write three calls down, so the walk is cut), with
    kex also written by publish at 11 and a sink that reads only ready."""
    functions = _p4_raced_before_table()
    functions["fx.Svc.publish"]["accesses"].append(_r07_write(R07_KEX, 11))
    functions["fx.Svc.sink"]["accesses"] = [_p3_read(R07_READY, 45)]
    return functions


R07_KEX_UNREAD = ("kex is written before the registration, but nothing on the path to sink reads it before the fault "
                  "line: the guard does not validate it")
R07_ONLY_READY = ("the only state publish's region writes before the registration is ready, the field the fault line "
                  "reads: the assignment is the window itself, not a state published before it")


def _probe_r07_the_raced_field_beside_another_is_not_the_only_state(module, context) -> None:
    """G1, no cut: publish writes kex and ready at 11, before the registration at 12, and nothing reads kex. The
    refusal names kex as written and unread; it does not say ready is the only state written before."""
    got = _p4_answer(module, Path(context.root), _r07_uncut_table((R07_KEX, 11), (R07_READY, 11)))
    assert got.passed is False, got.evidence
    assert got.missing == R07_KEX_UNREAD, got.missing


def _probe_r07_the_raced_field_beside_another_is_not_the_one_state(module, context) -> None:
    """G2, with a cut: the same two writes on Amendment A's G9 table. The refusal names kex, and keeps the bound."""
    got = _p4_answer(module, Path(context.root), _r07_cut_table())
    assert got.passed is False, got.evidence
    assert got.missing == f"{R07_KEX_UNREAD}; and {P4_BOUND}a2's call to a3 at line 55", got.missing


def _probe_r07_the_raced_field_alone_is_the_only_state(module, context) -> None:
    """G3, the control: publish writes only ready at 11. The sentence is true there, and is kept byte for byte."""
    got = _p4_answer(module, Path(context.root), _r07_uncut_table((R07_READY, 11)))
    assert got.passed is False, got.evidence
    assert got.missing == R07_ONLY_READY, got.missing


R07_THE_ONLY_STATE_BESIDE_ANOTHER = Mutation(
    name="'the only state' said with another state written before the registration (the uncut guard dropped)",
    target="facts",
    old="            elif raced and not published and any(s == raced for (s, _ln) in before):\n",
    new="            elif raced and any(s == raced for (s, _ln) in before):\n",
    test="test_r07_the_raced_field_beside_another_is_not_the_only_state",
    probe=_probe_r07_the_raced_field_beside_another_is_not_the_only_state,
    note="kex and ready both written at 11: the refusal said ready was the only state written before",
)

R07_THE_ONE_STATE_BESIDE_ANOTHER = Mutation(
    name="'the one state' said with another state written before the registration (the cut guard dropped)",
    target="facts",
    old="            if raced and not published and any(s == raced for (s, _ln) in before) and cut:\n",
    new="            if raced and any(s == raced for (s, _ln) in before) and cut:\n",
    test="test_r07_the_raced_field_beside_another_is_not_the_one_state",
    probe=_probe_r07_the_raced_field_beside_another_is_not_the_one_state,
    note="the same two writes with a cut: the refusal said ready was the one state written within the bound",
)

R07_THE_ONLY_STATE_NEVER_SAID = Mutation(
    name="'the only state' never said (the uncut raced-before branch dropped)",
    target="facts",
    old="            elif raced and not published and any(s == raced for (s, _ln) in before):\n",
    new="            elif False:\n",
    test="test_r07_the_raced_field_alone_is_the_only_state",
    probe=_probe_r07_the_raced_field_alone_is_the_only_state,
    note="ready alone written before: the true sentence is replaced by one that says nothing of the window",
)


def _r07_called_writer(functions: dict, line: int) -> dict:
    """``publish`` calls a1 at 11, before the registration at 12, and a1 writes kex at ``line``."""
    functions["fx.Svc.publish"]["calls"].insert(0, _p4_call(11, "fx.Svc.a1"))
    functions["fx.Svc.a1"] = _p4_fn(line - 1, writes=[line])
    return functions


def _r07_called_uncut_table() -> dict:
    """G5: publish writes ready itself at 11, and kex is written by a1, which publish calls at 11; nothing reads kex."""
    return _r07_called_writer(_r07_uncut_table((R07_READY, 11)), 53)


def _r07_called_cut_table() -> dict:
    """G6: Amendment A's G9 table (ready by publish at 11, the walk cut at a2's call to a3), with a1, which publish
    calls at 11, also writing kex, and a sink that reads only ready."""
    functions = _p4_raced_before_table()
    functions["fx.Svc.a1"]["accesses"].append(_r07_write(R07_KEX, 52))
    functions["fx.Svc.sink"]["accesses"] = [_p3_read(R07_READY, 45)]
    return functions


def _probe_r07_a_state_written_in_a_called_function_is_named(module, context) -> None:
    """G5, no cut: the other state is written in a function publish calls, not by publish: kex is still named."""
    got = _p4_answer(module, Path(context.root), _r07_called_uncut_table())
    assert got.passed is False, got.evidence
    assert got.missing == R07_KEX_UNREAD, got.missing


def _probe_r07_a_state_written_in_a_called_function_is_named_with_the_bound(module, context) -> None:
    """G6, with a cut: kex written by a1 within the bound is named, and the bound clause is kept."""
    got = _p4_answer(module, Path(context.root), _r07_called_cut_table())
    assert got.passed is False, got.evidence
    assert got.missing == f"{R07_KEX_UNREAD}; and {P4_BOUND}a2's call to a3 at line 55", got.missing


R07_THE_ONLY_STATE_COUNTS_ONLY_OWN_WRITES = Mutation(
    name="'the only state' said when the other state is written in a called function (the uncut guard narrowed)",
    target="facts",
    old="            elif raced and not published and any(s == raced for (s, _ln) in before):\n",
    new=("            elif raced and not [p for p in published if p[3] == publisher] "
         "and any(s == raced for (s, _ln) in before):\n"),
    test="test_r07_a_state_written_in_a_called_function_is_named",
    probe=_probe_r07_a_state_written_in_a_called_function_is_named,
    note="the guard counts only publish's own writes; kex written by a1 at the call on 11 no longer stops the claim",
)

R07_THE_ONE_STATE_COUNTS_ONLY_OWN_WRITES = Mutation(
    name="'the one state' said when the other state is written in a called function (the cut guard narrowed)",
    target="facts",
    old="            if raced and not published and any(s == raced for (s, _ln) in before) and cut:\n",
    new=("            if raced and not [p for p in published if p[3] == publisher] "
         "and any(s == raced for (s, _ln) in before) and cut:\n"),
    test="test_r07_a_state_written_in_a_called_function_is_named_with_the_bound",
    probe=_probe_r07_a_state_written_in_a_called_function_is_named_with_the_bound,
    note="the same narrowing with a cut: kex written by a1 within the bound no longer stops 'the one state'",
)


# -- R-08b: every caller of ``_region`` names its cut (fixtures, probes and rows; tests at the end of the file) ----

R08B_ORDERS = (("first", "second"), ("second", "first"))
R08B_UNDECIDED = (
    "the registration at line 12 ('future.addListener(f -> { assign(); })') installs a body these facts read only four "
    "calls deep, without reaching assign there, so whether it installs assign is neither counted nor ruled out; the "
    "calls past that bound are ")
R08B_PUBLISH_UNDECIDED = (
    "kex is written in publish at line 13, before the listener registration at line 14 but not before the registration "
    "at line 12, which may install assign first: " + R08B_UNDECIDED)
R08B_ASYNC_UNDECIDED = (
    "a registration before line 14 may be the one that installs assign, so which registration opens the window is not "
    "decided by these facts: " + R08B_UNDECIDED)
R08B_CALLBACK_CLAUSE = (
    "; and the bodies the registration at line 12 installs are read only two calls deep for the writes listed after "
    "it, so a write past that bound is neither listed nor ruled out; the calls past it are ")
R08B_FIRST_REGISTRATION_CALLBACK_CUT = R06_FIRST_REGISTRATION + R08B_CALLBACK_CLAUSE + "cb's call to cc at line 33"
R08B_NO_HAND = ("no caller of the entry hands the throwable on (no wrapping exception, exceptionCaught or close beside "
                "the call)")
R08B_CLOSE_BOUND = ("a close past that bound is neither counted nor ruled out; the calls past it are h1's call to cl at "
                    "line 6")


def _r08b_chain(functions: dict, start: str, names: list, last: str, line: int) -> None:
    """start calls names[0], each name calls the next, and the last name calls ``last``: a chain from ``line`` on."""
    seq = [*names, last]
    functions[start]["calls"] = [*functions[start].get("calls", []), _r06_call(f"fx.Svc.{seq[0]}", line)]
    for i, name in enumerate(names):
        functions[f"fx.Svc.{name}"] = _r06_fn(line + 2 * i + 1, [_r06_call(f"fx.Svc.{seq[i + 1]}", line + 2 * i + 2)])


def _r08b_two_registrations(depth: int, order: tuple, kex: int = 13) -> dict:
    """The fail-open: the registration at 12 installs a body that reaches assign ``depth`` calls down (k0 .. assign);
    a second registration at 14 installs assign directly; publish writes kex at ``kex``. ``order`` is the table's row
    order of the two registrations, so the earlier line is listed first or second."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": kex, "rw": "write", "state": "fx.Svc.kex"}]
    functions["fx.Svc.publish$lambda@12:31"]["calls"] = []
    _r08b_chain(functions, "fx.Svc.publish$lambda@12:31", [f"k{i}" for i in range(depth - 1)], "assign", 20)
    rows = {"first": functions["fx.Svc.publish"]["calls"],
            "second": [{"line": 14, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
                       {"line": 14, "text": "lambda", "status": "arg", "targets": ["fx.Svc.publish$lambda@14:31"]}]}
    functions["fx.Svc.publish$lambda@14:31"] = _r06_fn(14, [_r06_call("fx.Svc.assign", 14)])
    functions["fx.Svc.publish"]["calls"] = [row for key in order for row in rows[key]]
    return functions


def _r08b_close_table(depth: int) -> dict:
    """The handler reaches session.close(true) ``depth`` calls down: exceptionCaught -> h0 -> ... -> cl."""
    names = ["exceptionCaught", *[f"h{i}" for i in range(depth - 1)], "cl"]
    functions = {f"fx.H.{name}": {"line": 2 * i + 1, "calls": [
        {"line": 2 * i + 2, "targets": [f"fx.H.{names[i + 1]}"], "text": f"{names[i + 1]}()"}]}
        for i, name in enumerate(names[:-1])}
    functions["fx.H.cl"] = {"line": 30, "calls": [{"line": 31, "targets": [], "text": "session.close(true)"}]}
    return functions


def _r08b_abort(module, functions: dict):
    from types import SimpleNamespace

    return module.abort_path(SimpleNamespace(facts=SimpleNamespace(functions=functions)), {"entry": "fx.H.entry"})


def _r08b_callback_write_table(depth: int) -> dict:
    """The registration at 12 installs a body that calls assign and, ``depth`` calls down, wr, which writes kex."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": 13, "rw": "write", "state": "fx.Svc.kex"}]
    _r08b_chain(functions, "fx.Svc.publish$lambda@12:31", [f"w{i}" for i in range(depth - 1)], "wr", 30)
    functions["fx.Svc.wr"] = _r06_fn(40, accesses=[{"line": 41, "rw": "write", "state": "fx.Svc.kex"}])
    return functions


def _r08b_registrations(regs: list, kex: int) -> dict:
    """One registration per ``(line, depth)`` in ``regs``, each installing a body that reaches assign ``depth`` calls
    down through its own chain (``r<line>_0`` ..); publish writes kex at ``kex``. The table lists them as given."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": kex, "rw": "write", "state": "fx.Svc.kex"}]
    functions["fx.Svc.publish"]["calls"] = []
    del functions["fx.Svc.publish$lambda@12:31"]
    for line, depth in regs:
        lam = f"fx.Svc.publish$lambda@{line}:31"
        functions["fx.Svc.publish"]["calls"] += [
            {"line": line, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
            {"line": line, "text": "lambda", "status": "arg", "targets": [lam]}]
        functions[lam] = _r06_fn(line, [])
        _r08b_chain(functions, lam, [f"r{line}_{i}" for i in range(depth - 1)], "assign", 4 * line)
    return functions


def _probe_r08b_a_registration_past_the_bound_refuses_in_both_orders(module, context) -> None:
    """The fail-open: assign five calls down the registration at 12 and directly at 14, kex at 13, in both row orders:
    publish-before-assign and async-transport refuse, and each names the registration it could not decide."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r08b_two_registrations(5, order))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        assert got["publish-before-assign"].missing == R08B_PUBLISH_UNDECIDED + "k3's call to assign at line 28", (
            order, got["publish-before-assign"].missing)
        assert got["async-transport"].passed is False, (order, got["async-transport"].evidence)
        assert got["async-transport"].missing == R08B_ASYNC_UNDECIDED + "k3's call to assign at line 28", (
            order, got["async-transport"].missing)


def _probe_r08b_the_earliest_registration_by_line_is_the_listener(module, context) -> None:
    """Nothing cut: assign directly under both registrations, the one at 14 listed first. The listener is 12, the
    earlier line, as when 12 is listed first, so kex at 13 is after the window opens and nothing passes.

    R-09 owns this pin in both orders: in ``("first", "second")`` the line-14 rows are listed last, so the
    argument row at 14 is unpaired and named with the ruled sentence; in ``("second", "first")`` the row is
    paired, so the sentence keeps ``R06_FIRST_REGISTRATION`` unchanged."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r08b_two_registrations(1, order))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        expected = R09_EARLIEST_LISTENER_SENTENCE if order == ("first", "second") else R06_FIRST_REGISTRATION
        assert got["publish-before-assign"].missing == expected, (
            order, got["publish-before-assign"].missing)
        assert got["async-transport"].missing == R06_NO_BLOCKING, (order, got["async-transport"].missing)


def _probe_r08b_the_callback_write_past_the_bound_is_named(module, context) -> None:
    """kex written in wr, three calls down the registration's body: not listed, and the refusal says the bodies were
    read two calls deep and names w1's call to wr."""
    got = _r06_answers(module, Path(context.root), _r08b_callback_write_table(3))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION + R08B_CALLBACK_CLAUSE + "w1's call to wr at line 34", got.missing


def _probe_r08b_the_pinned_close_past_the_bound_is_named(module, context) -> None:
    """The pinned exceptionCaught reaches close three calls down: the refusal names the bound and h1's call to cl."""
    got = module._pinned_hand("fx.H.entry", _r08b_close_table(3), "fx.H.exceptionCaught", context.root)
    assert got == (None, "the pinned dispatch fx.H.exceptionCaught reaches no close within two calls: its calls are "
                         "read only two deep, so " + R08B_CLOSE_BOUND), got


def _probe_r08b_the_handler_close_past_the_bound_is_named(module, context) -> None:
    """No handler reaches close within two calls, the close is three down: abort-path names the bound."""
    got = _r08b_abort(module, _r08b_close_table(3))
    assert got.passed is False, got.evidence
    assert got.missing == (
        f"{R08B_NO_HAND}; no exceptionCaught handler reaches close within two calls, so the fault would be logged, not "
        "ended, as far as these facts read: a handler's calls are read only two deep, so " + R08B_CLOSE_BOUND), \
        got.missing


def _probe_r08b_a_publication_on_the_undecided_line_refuses(module, context) -> None:
    """kex written at 12, on the undecided registration's own line, assign five calls down it and direct at 14: the
    write is not before the registration that may open the window, so publish-before-assign refuses in both orders."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r08b_two_registrations(5, order, kex=12))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        assert got["publish-before-assign"].missing == R08B_PUBLISH_UNDECIDED.replace(
            "at line 13", "at line 12") + "k3's call to assign at line 28", (order, got["publish-before-assign"].missing)


R08B_TWO_UNDECIDED = (
    "the registrations at line 12 ('future.addListener(f -> { assign(); })') and line 14 ('future.addListener(f -> { "
    "assign(); })') install bodies these facts read only four calls deep, without reaching assign there, so whether one "
    "of them installs assign is neither counted nor ruled out; the calls past that bound are r12_3's call to r12_4 at "
    "line 56; r14_3's call to r14_4 at line 64")
R08B_THREE_REGISTRATIONS = (((12, 6), (14, 7), (15, 3)), ((15, 3), (14, 7), (12, 6)))


def _probe_r08b_the_earliest_undecided_registration_is_named(module, context) -> None:
    """Registrations at 12 (assign six down), 14 (seven down) and 15 (three down), kex at 13, in both table orders: 15
    is the listener, 12 and 14 are undecided before it, and kex at 13 is not before 12, the earlier of the two, so
    publish-before-assign refuses naming line 12, and both sentences carry the plural clause."""
    for i, regs in enumerate(R08B_THREE_REGISTRATIONS):
        got = _r06_answers(module, Path(context.root) / str(i), _r08b_registrations(list(regs), 13))
        assert got["publish-before-assign"].passed is False, (regs, got["publish-before-assign"].evidence)
        assert got["publish-before-assign"].missing == (
            "kex is written in publish at line 13, before the listener registration at line 15 but not before the "
            "registration at line 12, which may install assign first: " + R08B_TWO_UNDECIDED), (
            regs, got["publish-before-assign"].missing)
        assert got["async-transport"].passed is False, (regs, got["async-transport"].evidence)
        assert got["async-transport"].missing == (
            "a registration before line 15 may be the one that installs assign, so which registration opens the "
            "window is not decided by these facts: " + R08B_TWO_UNDECIDED), (regs, got["async-transport"].missing)


def _probe_r08b_the_no_listener_evidence_names_the_undecided_registration(module, context) -> None:
    """The registration at 12 alone, assign five calls down: publish-before-assign's evidence, not only its missing
    text, carries the undecided clause."""
    got = _r06_answers(module, Path(context.root), _r08b_two_registrations(5, ("first",)))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.evidence == (
        "publish has no completion-listener registration of assign, so there is no registration for a publication to "
        "precede; and " + R08B_UNDECIDED + "k3's call to assign at line 28"), got.evidence


R08B_THE_LISTENER_TAKEN_BY_ROW_ORDER = Mutation(
    name="the listener taken by row order again (a later registration listed first opens the window)",
    target="facts",
    old='        elif listener is None or (c.get("line") or 0) < (listener.get("line") or 0):\n',
    new="        elif listener is None:\n",
    test="test_r08b_the_earliest_registration_by_line_is_the_listener",
    probe=_probe_r08b_the_earliest_registration_by_line_is_the_listener,
    note="the registration at 14, listed first, is taken, and kex at 13 passes as published before it",
)

R08B_THE_UNDECIDED_REGISTRATION_DROPPED = Mutation(
    name="a registration read to the bound without the writer not held (the fail-open restored)",
    target="facts",
    old="            if cut_here:\n                undecided.append(",
    new="            if False:\n                undecided.append(",
    test="test_r08b_a_registration_past_the_bound_refuses_in_both_orders",
    probe=_probe_r08b_a_registration_past_the_bound_refuses_in_both_orders,
    note="the registration at 12 is not held, so the one at 14 opens the window and kex at 13 passes",
)

R08B_THE_UNDECIDED_LINE_PLACED_BEFORE = Mutation(
    name="a publication on the undecided registration's own line placed before it",
    target="facts",
    old="                (sorted(readers, key=lambda h: h[1] or 0)[0][1] or 0) >= first_blocking:\n",
    new="                (sorted(readers, key=lambda h: h[1] or 0)[0][1] or 0) > first_blocking:\n",
    test="test_r08b_a_publication_on_the_undecided_line_refuses",
    probe=_probe_r08b_a_publication_on_the_undecided_line_refuses,
    note="kex at 12, on the line of the registration that may install assign, passes as published before the window",
)

R08B_THE_LATEST_UNDECIDED_LINE_TAKEN = Mutation(
    name="the latest undecided registration before the listener taken as the one the publication must precede",
    target="facts",
    old="        first_blocking = min(blocking) if blocking else None\n",
    new="        first_blocking = max(blocking) if blocking else None\n",
    test="test_r08b_the_earliest_undecided_registration_is_named",
    probe=_probe_r08b_the_earliest_undecided_registration_is_named,
    note="kex at 13 is before 14, the later undecided registration, and passes though 12 may open the window first",
)

R08B_THE_NO_LISTENER_EVIDENCE_UNQUALIFIED = Mutation(
    name="the no-listener publish-before-assign evidence without the undecided clause",
    target="facts",
    old='            f"{none_found}; and {undecided_clause}" if undecided_clause else none_found,\n',
    new="            none_found,\n",
    test="test_r08b_the_no_listener_evidence_names_the_undecided_registration",
    probe=_probe_r08b_the_no_listener_evidence_names_the_undecided_registration,
    note="the evidence says only that no registration was found, as if every registration had been read whole",
)

R08B_THE_ASYNC_UNDECIDED_BRANCH_DROPPED = Mutation(
    name="async-transport read off the later registration while an earlier one is undecided",
    target="facts",
    old="            if undecided_clause:\n                add(\"async-transport\", False,\n",
    new="            if False:\n                add(\"async-transport\", False,\n",
    test="test_r08b_a_registration_past_the_bound_refuses_in_both_orders",
    probe=_probe_r08b_a_registration_past_the_bound_refuses_in_both_orders,
    note="the registration at 14 makes nothing after it, so async-transport passes on it",
)

R08B_THE_CALLBACK_CUT_UNSAID = Mutation(
    name="the callback bodies' bound unsaid in the writes listed after the registration",
    target="facts",
    old="            callback_listed = _past_the_bound(callback_cut)\n",
    new="            callback_listed = []\n",
    test="test_r08b_the_callback_write_past_the_bound_is_named",
    probe=_probe_r08b_the_callback_write_past_the_bound_is_named,
    note="kex written three calls down the callback is left out of the list and the list reads as whole",
)

R08B_THE_PINNED_CLOSE_CUT_UNSAID = Mutation(
    name="the pinned dispatch's close bound unsaid",
    target="facts",
    old="        listed = _past_the_bound(pin_cut)\n",
    new="        listed = []\n",
    test="test_r08b_the_pinned_close_past_the_bound_is_named",
    probe=_probe_r08b_the_pinned_close_past_the_bound_is_named,
    note="a close three calls down the pin reads as no close at all",
)

R08B_THE_HANDLER_CLOSE_CUT_UNSAID = Mutation(
    name="the handler's close bound unsaid",
    target="facts",
    old="        listed = _past_the_bound(handler_cut)\n",
    new="        listed = []\n",
    test="test_r08b_the_handler_close_past_the_bound_is_named",
    probe=_probe_r08b_the_handler_close_past_the_bound_is_named,
    note="a close three calls down the handler reads as no close at all",
)


# -- R-08a: the verdict walk re-enters at a shallower reach (fixtures, probes and rows; tests before R-08b's) ----

R08_ORDERS = (("a", "b"), ("b", "a"))
R08_PASS_TAIL = ("before the listener registration at line 12, and sink on the path to sink reads it before it "
                 "reaches the fault line")
R08_G1_PASS = ("kex is written in w, which publish reaches through run at line 11, with the body m placed at "
               f"Svc.run line 11, {R08_PASS_TAIL}")
R08_UNPAIRED_PREFIX = ("kex is written in w, which publish reaches through run at line 11, with the body m placed at "
                       "Svc.run line 11, before the listener registration at line 12 but not before the registration "
                       "at line 9, which may install assign first: ")
R08_G7_CLAUSE = ("the registration at line 9 ('future.addListener(f -> { assign(); })') is paired with no argument "
                 "these facts record, so its callback is not read, and whether it installs assign is neither counted "
                 "nor ruled out")
R08_G8_CLAUSE = ("the registration at line 9 ('future.addListener(f -> { assign(); })') shares its line with another "
                 "call, and these facts pair its argument by row order alone, so its callback is not known, and "
                 "whether it installs assign is neither counted nor ruled out")
R08_G9_TAIL = ("the registration at line 9 ('future.addListener(f -> { assign(); })') installs a body these facts "
               "read only four calls deep, without reaching assign there, so whether it installs assign is neither "
               "counted nor ruled out; the calls past that bound are u3's call to assign at line 68")


def _r08_rows(order: tuple, a: list, b: list) -> list:
    """The two rows of a G1-shaped table, in the given order."""
    rows: list = []
    for key in order:
        rows.extend(a if key == "a" else b)
    return rows


def _r08_chain(functions: dict, start: str, hop: str, last: str, line: int) -> None:
    """``start`` calls ``hop``, which calls ``last``: a two-hop chain that reaches ``last`` two calls down."""
    functions[start]["calls"] = [*functions[start].get("calls", []), _p4_call(line, f"fx.Svc.{hop}")]
    functions[f"fx.Svc.{hop}"] = _p4_fn(line + 1, [_p4_call(line + 2, f"fx.Svc.{last}")])


def _r08_g1_table(order: tuple) -> tuple[dict, list]:
    """G1: a calls m at 10; b hands m to run at 11, placed; m -> k -> w; w writes kex at 55."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = _r08_rows(
        order, [_p4_call(10, "fx.Svc.m")],
        [{"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::m)", "status": "proj"},
         {"line": 11, "targets": ["fx.Svc.m"], "text": "this::m", "status": "arg"}])
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(51, "fx.Svc.k")])
    functions["fx.Svc.k"] = _p4_fn(52, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    rows = [{"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.m", "carrier": "fx.Svc.run",
             "carrier_line": 11}]
    return functions, rows


def _r08_g2_table(order: tuple) -> tuple[dict, list]:
    """G2: a calls q at 10, q -> m; b hands p to run at 11, placed; p -> m; m -> w; w writes kex."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = _r08_rows(
        order, [_p4_call(10, "fx.Svc.q")],
        [{"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::p)", "status": "proj"},
         {"line": 11, "targets": ["fx.Svc.p"], "text": "this::p", "status": "arg"}])
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.q"] = _p4_fn(50, [_p4_call(51, "fx.Svc.m")])
    functions["fx.Svc.p"] = _p4_fn(50, [_p4_call(51, "fx.Svc.m")])
    functions["fx.Svc.m"] = _p4_fn(52, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    rows = [{"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.p", "carrier": "fx.Svc.run",
             "carrier_line": 11}]
    return functions, rows


def _r08_g3_table(order: tuple) -> tuple[dict, list]:
    """G3: a calls m at 10; b hands m to run at 13, placed after the registration; m -> w; w writes kex."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = _r08_rows(
        order, [_p4_call(10, "fx.Svc.m")],
        [{"line": 13, "targets": ["fx.Svc.run"], "text": "run(this::m)", "status": "proj"},
         {"line": 13, "targets": ["fx.Svc.m"], "text": "this::m", "status": "arg"}])
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    rows = [{"function": "fx.Svc.publish", "line": 13, "body": "fx.Svc.m", "carrier": "fx.Svc.run",
             "carrier_line": 13}]
    return functions, rows


def _r08_g4_table(order: tuple) -> dict:
    """G4: a calls m at 10; b calls n at 11; m -> [n, m], n -> [m, n, w]; w writes kex. A cycle that ends."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = _r08_rows(order, [_p4_call(10, "fx.Svc.m")], [_p4_call(11, "fx.Svc.n")])
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(51, "fx.Svc.n"), _p4_call(52, "fx.Svc.m")])
    functions["fx.Svc.n"] = _p4_fn(53, [_p4_call(54, "fx.Svc.m"), _p4_call(55, "fx.Svc.n"), _p4_call(56, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(57, writes=[58])
    return functions


def _r08_reference(fn: str, functions: dict, *, through_registration: dict | None = None,
                   placed: dict | None = None, registration_bodies: frozenset | set = frozenset()
                   ) -> dict[str, tuple[int, str]]:
    """Option D, the no-pruning oracle: every (function, attributed line, depth) state within the bound, expanded
    once each, so a covered reach is never skipped."""
    at: dict[str, tuple[int, str]] = {}
    if fn not in functions:
        return at
    start = functions[fn].get("line") or 0
    at[fn] = (start, fn)
    seen: set[tuple[str, int, int]] = set()
    queue = [(fn, start, fn, 0)]
    while queue:
        name, top, hop, d = queue.pop()
        if d >= 2:
            continue
        for c in functions[name].get("calls", []):
            if c is through_registration:
                continue
            if c.get("status") == "arg":
                for t in c.get("targets") or []:
                    if t in registration_bodies or t not in functions:
                        continue
                    hit = (placed or {}).get((name, c.get("line"), t))
                    if hit is None:
                        continue
                    reached = (hit["carrier_line"] or 0) if name == fn else top
                    if t not in at or reached < at[t][0]:
                        at[t] = (reached, hit["carrier"])
                    state = (t, reached, 0)
                    if state not in seen:
                        seen.add(state)
                        queue.append((t, reached, hit["carrier"], 0))
                continue
            reached = (c.get("line") or 0) if name == fn else top
            for t in c.get("targets") or []:
                if t not in functions:
                    continue
                if t not in at or reached < at[t][0]:
                    at[t] = (reached, t if name == fn else hop)
                state = (t, reached, d + 1)
                if state not in seen:
                    seen.add(state)
                    queue.append((t, reached, t if name == fn else hop, d + 1))
    return at


def _r08_line9(prefix: list, suffix: list) -> list:
    """Line 9's rows, carrier first: ``prefix``, the registration, its body, then ``suffix``."""
    lam = "fx.Svc.publish$lambda@9:31"
    return [*prefix,
            {"line": 9, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
            {"line": 9, "text": "lambda", "status": "arg", "targets": [lam]},
            *suffix]


def _r08_fold_table(order: tuple, line9_rows: list, lam: str) -> tuple[dict, list]:
    """G7/G8/G9's frame: line 9's rows first, then G1's m/run rows, the listener at 12, and m -> k -> w."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = line9_rows
    functions[lam] = _r06_fn(9, [])
    _r08b_chain(functions, lam, ["u0", "u1", "u2", "u3"], "assign", 60)
    functions["fx.Svc.publish"]["calls"] += [
        {"line": 10, "targets": ["fx.Svc.m"], "text": "m()", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::m)", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.m"], "text": "this::m", "status": "arg"}]
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(51, "fx.Svc.k")])
    functions["fx.Svc.k"] = _p4_fn(52, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    rows = [{"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.m", "carrier": "fx.Svc.run",
             "carrier_line": 11}]
    return functions, rows


def _r08_g7_table() -> tuple[dict, list]:
    """G7: line 9 holds the registration, its body (assign five down) and log(), carrier first."""
    lam = "fx.Svc.publish$lambda@9:31"
    return _r08_fold_table(("a",), _r08_line9([], [{"line": 9, "targets": [], "text": "log()", "status": "proj"}]), lam)


def _r08_g8_table() -> tuple[dict, list]:
    """G8: line 9 holds run(() -> x1()) and its placed body, the registration and its body, then log()."""
    x1 = "fx.Svc.publish$lambda@9:13"
    lam = "fx.Svc.publish$lambda@9:40"
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = [
        {"line": 9, "targets": ["fx.Svc.run"], "text": "run(() -> x1())", "status": "proj"},
        {"line": 9, "targets": [x1], "text": "lambda", "status": "arg"},
        {"line": 9, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
        {"line": 9, "text": "lambda", "status": "arg", "targets": [lam]},
        {"line": 9, "targets": [], "text": "log()", "status": "proj"}]
    functions["fx.Svc.run"] = _p4_fn(58)
    functions[x1] = _r06_fn(9, [])
    functions[lam] = _r06_fn(9, [])
    _r08b_chain(functions, lam, ["u0", "u1", "u2", "u3"], "assign", 60)
    functions["fx.Svc.publish"]["calls"] += [
        {"line": 10, "targets": ["fx.Svc.m"], "text": "m()", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::m)", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.m"], "text": "this::m", "status": "arg"}]
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(51, "fx.Svc.k")])
    functions["fx.Svc.k"] = _p4_fn(52, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    placed = [{"function": "fx.Svc.publish", "line": 9, "body": x1, "carrier": "fx.Svc.run", "carrier_line": 9},
              {"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.m", "carrier": "fx.Svc.run",
               "carrier_line": 11}]
    return functions, placed


def _r08_g9_tables() -> list[tuple[dict, list]]:
    """G9's controls: four correctly-paired tables, each with the registration's own body paired with it."""
    lam = "fx.Svc.publish$lambda@9:31"
    body = {"line": 9, "text": "lambda", "status": "arg", "targets": [lam]}
    reg = {"line": 9, "text": "future.addListener(f -> { assign(); })", "status": "ext"}
    log = {"line": 9, "targets": [], "text": "log()", "status": "proj"}
    tables = [
        _r08_fold_table(("a",), [reg, body], lam),                                  # no log, carrier first
        _r08_fold_table(("a",), [body, reg], lam),                                  # no log, argument first
        _r08_fold_table(("a",), [body, reg, log], lam),                             # log, argument first
    ]
    x1 = "fx.Svc.publish$lambda@9:13"
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    functions["fx.Svc.publish"]["calls"][:0] = [
        {"line": 9, "targets": [x1], "text": "lambda", "status": "arg"},
        {"line": 9, "targets": ["fx.Svc.run"], "text": "run(() -> x1())", "status": "proj"},
        {"line": 9, "text": "lambda", "status": "arg", "targets": [lam]},
        {"line": 9, "text": "future.addListener(f -> { assign(); })", "status": "ext"},
        {"line": 9, "targets": [], "text": "log()", "status": "proj"}]
    functions["fx.Svc.run"] = _p4_fn(58)
    functions[x1] = _r06_fn(9, [])
    functions[lam] = _r06_fn(9, [])
    _r08b_chain(functions, lam, ["u0", "u1", "u2", "u3"], "assign", 60)
    functions["fx.Svc.publish"]["calls"] += [
        {"line": 10, "targets": ["fx.Svc.m"], "text": "m()", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::m)", "status": "proj"},
        {"line": 11, "targets": ["fx.Svc.m"], "text": "this::m", "status": "arg"}]
    functions["fx.Svc.m"] = _p4_fn(50, [_p4_call(51, "fx.Svc.k")])
    functions["fx.Svc.k"] = _p4_fn(52, [_p4_call(53, "fx.Svc.w")])
    functions["fx.Svc.w"] = _p4_fn(54, writes=[55])
    placed = [{"function": "fx.Svc.publish", "line": 9, "body": x1, "carrier": "fx.Svc.run", "carrier_line": 9},
              {"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.m", "carrier": "fx.Svc.run",
               "carrier_line": 11}]
    tables.append((functions, placed))
    return tables


def _r08_g10_table() -> tuple[dict, list]:
    """G10: a4 two down from a call to a2 at 11, and from a body placed at run at 9, which dates it at line 9."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    body = "fx.Svc.publish$lambda@9:13"
    functions["fx.Svc.publish"]["calls"][:0] = [
        {"line": 9, "targets": ["fx.Svc.run"], "text": "run(() -> x())", "status": "proj"},
        {"line": 9, "targets": [body], "text": "lambda", "status": "arg"},
        _p4_call(11, "fx.Svc.a2")]
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.a2"] = _p4_fn(40, [_p4_call(42, "fx.Svc.a4")])
    functions[body] = _p4_fn(9, [_p4_call(9, "fx.Svc.a3")])
    functions["fx.Svc.a3"] = _p4_fn(41, [_p4_call(9, "fx.Svc.a4")])
    functions["fx.Svc.a4"] = _p4_fn(43, [_p4_call(43, "fx.Svc.a1")])
    functions["fx.Svc.a1"] = _p4_fn(60)
    rows = [{"function": "fx.Svc.publish", "line": 9, "body": body, "carrier": "fx.Svc.run", "carrier_line": 9}]
    return functions, rows


def _probe_r08_the_placed_restart_is_walked(module, context) -> None:
    """G1's own assertion: the placed restart at 11 is walked at a later line than the plain call at 10, and w is
    reached two below it, so publish-before-assign passes with the exact sentence, in both orders."""
    for i, order in enumerate(R08_ORDERS):
        functions, rows = _r08_g1_table(order)
        got = _p4_answer(module, Path(context.root) / str(i), functions, rows)
        assert got.passed is True, (order, got.missing)
        assert got.evidence == R08_G1_PASS, (order, got.evidence)


def _probe_r08_a_call_below_a_restart_is_walked(module, context) -> None:
    """G2's own assertion: the restart at 11 is walked in both orders, so the verdict is order-independent."""
    for i, order in enumerate(R08_ORDERS):
        functions, rows = _r08_g2_table(order)
        got = _p4_answer(module, Path(context.root) / str(i), functions, rows)
        assert got.passed is True, (order, got.missing)
        assert got.evidence == ("kex is written in w, which publish reaches through run at line 11, with the body p "
                                f"placed at Svc.run line 11, {R08_PASS_TAIL}"), (order, got.evidence)


def _probe_r08_the_earlier_deeper_reach_dates_the_write(module, context) -> None:
    """G3's own assertion: the later restart at 13 does not move the write dated by the plain call at 10."""
    for i, order in enumerate(R08_ORDERS):
        functions, rows = _r08_g3_table(order)
        got = _p4_answer(module, Path(context.root) / str(i), functions, rows)
        assert got.passed is True, (order, got.missing)
        assert got.evidence == f"kex is written in w, which publish reaches through m at line 10, {R08_PASS_TAIL}", (
            order, got.evidence)


def _probe_r08_a_cycle_ends(module, context) -> None:
    """G4's own assertion: the cycle m <-> n ends, and w is reached through n at line 11."""
    for i, order in enumerate(R08_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r08_g4_table(order))["publish-before-assign"]
        assert got.passed is True, (order, got.missing)
        assert got.evidence == f"kex is written in w, which publish reaches through n at line 11, {R08_PASS_TAIL}", (
            order, got.evidence)


def _probe_r08_the_region_matches_the_no_pruning_reference(module, context, tables: int = 160) -> None:
    """G5's own assertion: on tail 4's random tables, every row order's region and lines equal the no-pruning walk."""
    import itertools
    import random

    rng = random.Random(8042)
    for _ in range(tables):
        functions, units, (placed, offs) = _t4_random_table(rng)
        fn = next(iter(functions))
        orders = [list(itertools.permutations(range(len(units[n])))) for n in functions]
        for pick in range(24):
            for n, perms in zip(functions, orders):
                order = perms[pick % len(perms)] if pick < len(perms) else rng.choice(perms)
                functions[n]["calls"] = [row for j in order for row in units[n][j]]
            cut: list = []
            reached, _paths = module._region_calls(fn, functions, depth=2, placed=placed, bound=cut)
            reference = _r08_reference(fn, functions, placed=placed)
            assert set(reached) == set(reference), (functions, placed, offs)
            assert {k: v[0] for k, v in reached.items() if k in reference} == \
                   {k: reference[k][0] for k in reference}, (functions, placed, offs)


def _probe_r08_the_lost_handing_is_named(module, context) -> None:
    """G6's own assertion: tail 4's lost handing is now named, and b0's call to b2 stays named past the bound."""
    functions, rows = _t4_lost_reach_table()
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == (
        "nothing these facts place within two calls of publish is published before the registration at line 12: the "
        "one write placed there is ready, in assign, the callback its registration at line 12 installs, and ready is "
        "the field the fault line reads, so its assignment is the window itself; and nothing here places the write of "
        "a body handed to 'o.ifPresent(x -> w())' at line 56 in b2: it writes kex, and these facts record no hand-off "
        "for that call, so nothing here says whether that body runs on the spot, before the registration, or in "
        "whatever runs it later; and these facts are read only two calls below publish, and two below each body they "
        "place, so a write past that bound is neither counted nor ruled out; the calls past it are b0's call to b2 at "
        "line 53"), got.missing


def _probe_r08_an_unpaired_registration_dates_the_publication(module, context) -> None:
    """G7's own assertion: the registration at 9 is paired with no argument, so the publication is not before it."""
    functions, rows = _r08_g7_table()
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == R08_UNPAIRED_PREFIX + R08_G7_CLAUSE, got.missing


def _probe_r08_a_shared_line_registration_dates_the_publication(module, context) -> None:
    """G8's own assertion: the registration at 9 shares its line and is paired by row order alone."""
    functions, rows = _r08_g8_table()
    got = _p4_answer(module, Path(context.root), functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == R08_UNPAIRED_PREFIX + R08_G8_CLAUSE, got.missing


def _probe_r08_a_paired_registration_stays_undecided(module, context) -> None:
    """G9's own assertion: a correctly paired registration reads R-08b's undecided sentence, unchanged."""
    for i, (functions, rows) in enumerate(_r08_g9_tables()):
        got = _p4_answer(module, Path(context.root) / str(i), functions, rows)
        assert got.passed is False, (i, got.evidence)
        assert got.missing == R08_UNPAIRED_PREFIX + R08_G9_TAIL, (i, got.missing)


def _probe_r08_the_cut_keeps_the_dated_stop(module, context) -> None:
    """G10's own assertion: the stop dated by the placed body at line 9 is the one the cut reads, in both orders."""
    functions, rows = _r08_g10_table()
    placed = {("fx.Svc.publish", r["line"], r["body"]): r for r in rows}
    for order in R08_ORDERS:
        functions["fx.Svc.publish"]["calls"][:0] = _r08_rows(order, [functions["fx.Svc.publish"]["calls"].pop(0)],
                                                               [functions["fx.Svc.publish"]["calls"].pop(0)])
        cut: list = []
        module._region_calls("fx.Svc.publish", functions, depth=2, placed=placed, bound=cut)
        assert module._past_the_bound(cut) == [
            ("fx.Svc.a4", 43, "fx.Svc.a1", False, (("fx.Svc.publish$lambda@9:13", "fx.Svc.run", 9),))], cut


def _r08_source(line9: str, line8: str = "", line10: str = "") -> str:
    """fx/Svc.java with line 9 (and, optionally, lines 8 and 10) carrying the registration's source."""
    lines = [f"// line {i}" for i in range(1, 61)]
    if line8:
        lines[7] = line8
    lines[8] = line9
    if line10:
        lines[9] = line10
    return "\n".join(lines) + "\n"


def _r08_source_answer(module, root: Path, functions: dict, source: str, placed_rows: list | None = None):
    """publish-before-assign through ``from_inputs`` on a tree whose fx/Svc.java reads ``source``."""
    from types import SimpleNamespace

    (root / "fx").mkdir(parents=True, exist_ok=True)
    (root / P3_FILE).write_text(source)
    facts = SimpleNamespace(functions=functions, handoffs=lambda name: [],
                            _derived={"placed_bodies": list(placed_rows) if placed_rows else []})
    got = {o.id: o for o in module.from_inputs(SimpleNamespace(facts=facts), P3_ACTORS, root=root, sink_line=45,
                                                profile=PROFILE_PEER_KEX_RACE)}
    return got["publish-before-assign"]


def _r08_source_base(line9_rows: list) -> tuple[dict, list]:
    """G1's frame, with ``line9_rows`` prepended to the publisher's own rows."""
    functions, rows = _r08_g1_table(("a", "b"))
    functions["fx.Svc.publish"]["calls"][:0] = line9_rows
    return functions, rows


def _r08_g11_tables() -> list[tuple[dict, str, list]]:
    """G11: three tables whose registration's own argument is held by the source."""
    out: list[tuple[dict, str, list]] = []
    functions, rows = _r08_source_base([
        {"line": 9, "text": "this::log", "status": "arg", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": "make().thenAccept(this::log)", "status": "ext", "targets": []}])
    functions["fx.Svc.log"] = _r06_fn(70, [])
    out.append((functions, _r08_source("make().thenAccept(this::log);"), rows))
    functions, rows = _r08_source_base([
        {"line": 9, "text": "new Done() { log(); }", "status": "arg", "targets": ["fx.Svc.Done"]},
        {"line": 9, "text": "make().whenComplete(new Done() { log(); })", "status": "ext", "targets": []}])
    functions["fx.Svc.Done"] = _r06_fn(70, [])
    out.append((functions, _r08_source("make().whenComplete(new Done() { log(); });"), rows))
    functions, rows = _r08_source_base([
        {"line": 9, "text": "this::log", "status": "arg", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": "make().thenAccept(this::log)", "status": "ext", "targets": []},
        {"line": 9, "text": "this::logAll", "status": "arg", "targets": ["fx.Svc.logAll"]},
        {"line": 9, "text": "keep(this::logAll)", "status": "proj", "targets": ["fx.Svc.keep"]}])
    functions["fx.Svc.log"] = _r06_fn(70, [])
    functions["fx.Svc.logAll"] = _r06_fn(70, [])
    functions["fx.Svc.keep"] = _r06_fn(70, [])
    out.append((functions, _r08_source("make().thenAccept(this::log); keep(this::logAll);"), rows))
    return out


def _r08_g12_table() -> tuple[dict, str, list]:
    """G12: submit(this::work).thenAccept(listener) — this::work is submit's, inside an inner call's span."""
    functions, rows = _r08_source_base([
        {"line": 9, "text": "submit(this::work)", "status": "proj", "targets": ["fx.Svc.submit"]},
        {"line": 9, "text": "this::work", "status": "arg", "targets": ["fx.Svc.work"]},
        {"line": 9, "text": "submit(this::work).thenAccept(listener)", "status": "ext", "targets": []}])
    functions["fx.Svc.submit"] = _r06_fn(70, [])
    functions["fx.Svc.work"] = _r06_fn(70, [])
    return functions, _r08_source("submit(this::work).thenAccept(listener);"), rows


def _r08_g13_table() -> tuple[dict, str, list]:
    """G13: handle(req), resolved to the project's own fx.Svc.handle — not a registration."""
    functions, rows = _r08_source_base([
        {"line": 9, "text": "handle(req)", "status": "proj", "targets": ["fx.Svc.handle"]}])
    functions["fx.Svc.handle"] = _r06_fn(70, [])
    return functions, _r08_source("handle(req);"), rows


def _r08_g14_tables() -> list[tuple[dict, str, list]]:
    """G14: a text that names two places — two same-type classes, or this::n beside this::nu."""
    nop = "new Listener() { n(); }"
    u = "new Listener() { u0(); }"
    out: list[tuple[dict, str, list]] = []
    functions, rows = _r08_source_base([
        {"line": 9, "text": f"log({nop})", "status": "proj", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": nop, "status": "arg", "targets": ["fx.Svc.nop"]},
        {"line": 9, "text": f"future.addListener({u})", "status": "ext", "targets": []},
        {"line": 9, "text": u, "status": "arg", "targets": ["fx.Svc.Listener"]},
        {"line": 9, "text": "y()", "status": "proj", "targets": ["fx.Svc.y"]}])
    _r08_g14_extra(functions)
    out.append((functions, _r08_source(f"log({nop}); future.addListener({u}); y();"), rows))
    functions, rows = _r08_source_base([
        {"line": 9, "text": f"log({nop})", "status": "proj", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": nop, "status": "arg", "targets": ["fx.Svc.nop"]},
        {"line": 9, "text": f"future.addListener({u})", "status": "ext", "targets": []},
        {"line": 9, "text": u, "status": "arg", "targets": ["fx.Svc.Listener"]},
        {"line": 9, "text": "z()", "status": "proj", "targets": ["fx.Svc.z"]}])
    _r08_g14_extra(functions)
    out.append((functions, _r08_source(f"future.addListener({u}); log({nop}); z();"), rows))
    functions, rows = _r08_source_base([
        {"line": 9, "text": "log(this::n)", "status": "proj", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": "this::n", "status": "arg", "targets": ["fx.Svc.n"]},
        {"line": 9, "text": "future.addListener(this::nu)", "status": "ext", "targets": []},
        {"line": 9, "text": "this::nu", "status": "arg", "targets": ["fx.Svc.nu"]},
        {"line": 9, "text": "y()", "status": "proj", "targets": ["fx.Svc.y"]}])
    _r08_g14_extra(functions)
    out.append((functions, _r08_source("log(this::n); future.addListener(this::nu); y();"), rows))
    return out


def _r08_g14_extra(functions: dict) -> None:
    """The G14 functions: the registration's own callback reaches assign five calls down; the others install nothing."""
    functions["fx.Svc.nop"] = _r06_fn(70, [])
    functions["fx.Svc.n"] = _r06_fn(70, [])
    functions["fx.Svc.nu"] = _r06_fn(70, [])
    functions["fx.Svc.log"] = _r06_fn(70, [])
    functions["fx.Svc.y"] = _r06_fn(70, [])
    functions["fx.Svc.z"] = _r06_fn(70, [])
    functions["fx.Svc.Listener"] = _r06_fn(9, [])
    _r08b_chain(functions, "fx.Svc.Listener", ["u0", "u1", "u2", "u3"], "assign", 60)


def _r08_g15_row(text: str, status: str, targets: list, line: int = 9) -> dict:
    return {"line": line, "text": text, "status": status, "targets": targets}


def _r08_g15_layouts() -> list[dict]:
    """G15's eight layouts, each a dict of (head rows, source lines) read in all 120 row orders."""
    nop = "new Listener() { n(); }"
    u = "new Listener() { u0(); }"
    other = "new Listener() { m(); }"
    callback = "new Callback() { m(); }"
    layouts = []

    def anon(log_arg: str = nop, log_line: int = 9) -> list:
        return [
            _r08_g15_row(f"log({log_arg})", "proj", ["fx.Svc.log"], log_line),
            _r08_g15_row(log_arg, "arg", ["fx.Svc.nop"], log_line),
            _r08_g15_row(f"future.addListener({u})", "ext", []),
            _r08_g15_row(u, "arg", ["fx.Svc.Listener"]),
            _r08_g15_row("y()", "proj", ["fx.Svc.y"])]

    layouts.append({"label": "one line", "rows": anon(), "line8": "",
                    "line9": f"log({nop}); future.addListener({u}); y();", "line10": ""})
    layouts.append({"label": "other class on line 8", "rows": anon(log_arg=other, log_line=8),
                    "line8": f"log({other});", "line9": f"future.addListener({u}); y();", "line10": ""})
    layouts.append({"label": "other type on line 8", "rows": anon(log_arg=callback, log_line=8),
                    "line8": f"log({callback});", "line9": f"future.addListener({u}); y();", "line10": ""})
    layouts.append({"label": "key in a trailing comment", "rows": anon(), "line8": "",
                    "line9": f"future.addListener({u}); // {nop}", "line10": ""})
    layouts.append({"label": "key in a string", "rows": anon(), "line8": "",
                    "line9": f'future.addListener(new Listener() {{ String s = "{nop}"; u0(); }}); y();',
                    "line10": ""})
    layouts.append({"label": "key in a nested class", "rows": anon(), "line8": "",
                    "line9": f"future.addListener(new Listener() {{ new Listener() {{ m(); }}.go(); u0(); }}); "
                             f"y();",
                    "line10": ""})
    layouts.append({"label": "registration over two lines", "rows": anon(), "line8": "",
                    "line9": f"y(); future.addListener({u}", "line10": f"log({other});"})
    prefix = [
        _r08_g15_row("log(this::n)", "proj", ["fx.Svc.log"]),
        _r08_g15_row("this::n", "arg", ["fx.Svc.n"]),
        _r08_g15_row("future.addListener(this::nu)", "ext", []),
        _r08_g15_row("this::nu", "arg", ["fx.Svc.Listener"]),
        _r08_g15_row("y()", "proj", ["fx.Svc.y"])]
    layouts.append({"label": "prefix names on one line", "rows": prefix, "line8": "",
                    "line9": "log(this::n); future.addListener(this::nu); y();", "line10": ""})
    return layouts


def _r08_g15_table(layout: dict) -> tuple[dict, str, list]:
    """G15's frame: five rows on line 9 — log(N), N, the registration, its own U and y()."""
    functions, rows = _r08_source_base(layout["rows"])
    for name in ("fx.Svc.log", "fx.Svc.nop", "fx.Svc.n", "fx.Svc.nu", "fx.Svc.y"):
        functions[name] = _r06_fn(70, [])
    functions["fx.Svc.Listener"] = _r06_fn(9, [])
    _r08b_chain(functions, "fx.Svc.Listener", ["u0", "u1", "u2", "u3"], "assign", 60)
    return functions, _r08_source(layout["line9"], layout["line8"], layout["line10"]), rows


def _r08_g16_table() -> tuple[dict, str, list]:
    """G16: Foo::bar appears only as the end of XFoo::bar, the registration's own."""
    functions, rows = _r08_source_base([
        {"line": 9, "text": "log(Foo::bar)", "status": "proj", "targets": ["fx.Svc.log"]},
        {"line": 9, "text": "Foo::bar", "status": "arg", "targets": ["fx.Svc.Foo"]},
        {"line": 9, "text": "future.addListener(XFoo::bar)", "status": "ext", "targets": []},
        {"line": 9, "text": "XFoo::bar", "status": "arg", "targets": ["fx.Svc.XFoo"]},
        {"line": 9, "text": "y()", "status": "proj", "targets": ["fx.Svc.y"]}])
    functions["fx.Svc.log"] = _r06_fn(70, [])
    functions["fx.Svc.Foo"] = _r06_fn(70, [])
    functions["fx.Svc.XFoo"] = _r06_fn(70, [])
    functions["fx.Svc.y"] = _r06_fn(70, [])
    return functions, _r08_source("future.addListener(XFoo::bar); y();"), rows


def _r08_g17_table() -> tuple[dict, str, list]:
    """G17: the registration's own method reference carries no ``line``, so it is not held and the registration is
    not known, in the order y(), the argument, then the registration — y() sharing line 9."""
    functions, rows = _r08_source_base([
        {"line": 9, "text": "y()", "status": "proj", "targets": ["fx.Svc.y"]},
        {"text": "this::u", "status": "arg", "targets": ["fx.Svc.u"]},
        {"line": 9, "text": "future.addListener(this::u)", "status": "ext", "targets": []}])
    functions["fx.Svc.y"] = _r06_fn(70, [])
    functions["fx.Svc.u"] = _r06_fn(70, [])
    return functions, _r08_source("future.addListener(this::u); y();"), rows


def _probe_r08_a_method_reference_is_held_by_its_text(module, context) -> None:
    """G11's own assertion: a registration's own method reference or anonymous class is held, so it is decided."""
    for i, (functions, source, rows) in enumerate(_r08_g11_tables()):
        got = _r08_source_answer(module, Path(context.root) / str(i), functions, source, rows)
        assert got.passed is True, (i, got.missing)
        assert got.evidence == R08_G1_PASS, (i, got.evidence)


def _probe_r08_an_inner_calls_argument_is_not_held(module, context) -> None:
    """G12's own assertion: this::work sits inside submit(this::work), so the registration is not known."""
    functions, source, rows = _r08_g12_table()
    got = _r08_source_answer(module, Path(context.root), functions, source, rows)
    assert got.passed is False, got.evidence
    assert got.missing == R08_UNPAIRED_PREFIX + (
        "the registration at line 9 ('submit(this::work).thenAccept(listener)') shares its line with another call, "
        "and these facts pair its argument by row order alone, so its callback is not known, and whether it installs "
        "assign is neither counted nor ruled out"), got.missing


def _probe_r08_a_project_handle_is_not_a_registration(module, context) -> None:
    """G13's own assertion: the project's own handle is read as a call, not as an unpaired registration."""
    functions, source, rows = _r08_g13_table()
    got = _r08_source_answer(module, Path(context.root), functions, source, rows)
    assert got.passed is True, got.missing
    assert got.evidence == R08_G1_PASS, got.evidence


def _probe_r08_a_text_that_names_two_places_is_not_held(module, context) -> None:
    """G14's own assertion: a text that names two places is not held, in both orders of G1's rows."""
    for i, (functions, source, rows) in enumerate(_r08_g14_tables()):
        for j, order in enumerate(R08_ORDERS):
            ordered = dict(functions)
            ordered["fx.Svc.publish"] = dict(functions["fx.Svc.publish"])
            ordered["fx.Svc.publish"]["calls"] = [row for row in functions["fx.Svc.publish"]["calls"]]
            got = _r08_source_answer(module, Path(context.root) / str(i) / str(j), ordered, source, rows)
            assert got.passed is False, (i, j, got.evidence)
            assert "shares its line with another call" in got.missing, (i, j, got.missing)


def _probe_r08_every_row_order_of_a_layout_refuses(module, context) -> None:
    """G15's own assertion: every one of the 120 orders of line 9's five rows refuses, in every layout."""
    import itertools

    for i, layout in enumerate(_r08_g15_layouts()):
        functions, source, rows = _r08_g15_table(layout)
        head = functions["fx.Svc.publish"]["calls"][:5]
        tail = functions["fx.Svc.publish"]["calls"][5:]
        for perm in itertools.permutations(range(5)):
            functions["fx.Svc.publish"]["calls"] = [head[k] for k in perm] + tail
            got = _r08_source_answer(module, Path(context.root) / str(i) / str(perm), functions, source, rows)
            assert got.passed is False, (i, layout["label"], perm, got.evidence)


def _probe_r08_a_name_that_ends_another_is_not_held(module, context) -> None:
    """G16's own assertion: Foo::bar as the end of XFoo::bar is not held, in both orders of G1's rows."""
    functions, source, rows = _r08_g16_table()
    for j, order in enumerate(R08_ORDERS):
        ordered = dict(functions)
        ordered["fx.Svc.publish"] = dict(functions["fx.Svc.publish"])
        ordered["fx.Svc.publish"]["calls"] = [row for row in functions["fx.Svc.publish"]["calls"]]
        got = _r08_source_answer(module, Path(context.root) / str(j), ordered, source, rows)
        assert got.passed is False, (j, got.evidence)
        assert "shares its line with another call" in got.missing, (j, got.missing)


def _probe_r08_a_line_less_argument_is_not_held(module, context) -> None:
    """G17's own assertion: a method-reference argument with no line is not held, so its registration is not known."""
    functions, source, rows = _r08_g17_table()
    got = _r08_source_answer(module, Path(context.root), functions, source, rows)
    assert got.passed is False, got.evidence
    assert "shares its line with another call" in got.missing, got.missing
    assert "callback is not known" in got.missing, got.missing
    assert "future.addListener(this::u)" in got.missing, got.missing


R08_THE_PLACED_ARM_REENTRY_PUT_BACK = Mutation(
    name="a placed restart walked only at an earlier line (the placed arm's re-entry put back)",
    target="facts",
    old="                    if t not in at or reached < at[t][0]:\n"
        "                        at[t] = (reached, hop2)\n"
        "                        paths[t] = path2\n"
        "                    if fresh(t, reached, 0):\n"
        "                        queue.append((t, reached, hop2, 0, path2))\n",
    new="                    if t not in at or reached < at[t][0]:\n"
        "                        at[t] = (reached, hop2)\n"
        "                        paths[t] = path2\n"
        "                        queue.append((t, reached, hop2, 0, path2))\n",
    test="test_r08_a_placed_restart_is_walked_in_both_orders",
    probe=_probe_r08_the_placed_restart_is_walked,
    note="the placed arm's push falls back under the re-entry test, so the restart at 11 is not walked",
)

R08_THE_CALL_ARM_REENTRY_PUT_BACK = Mutation(
    name="a call walked only at an earlier line (the call arm's re-entry put back)",
    target="facts",
    old="                if t not in at or reached < at[t][0]:\n"
        "                    at[t] = (reached, t if name == fn else hop)\n"
        "                    paths[t] = path\n"
        "                if fresh(t, reached, d + 1):\n"
        "                    queue.append((t, reached, t if name == fn else hop, d + 1, path))\n",
    new="                if t not in at or reached < at[t][0]:\n"
        "                    at[t] = (reached, t if name == fn else hop)\n"
        "                    paths[t] = path\n"
        "                    queue.append((t, reached, t if name == fn else hop, d + 1, path))\n",
    test="test_r08_a_call_below_a_restart_is_walked_in_both_orders",
    probe=_probe_r08_a_call_below_a_restart_is_walked,
    note="the call arm's push falls back under the re-entry test, so the later restart is not walked",
)

R08_THE_DEPTH_TERM_DROPPED = Mutation(
    name="a reach walked only at an earlier line, whatever its depth (the depth term dropped)",
    target="facts",
    old="        if any(seen_line <= line and seen_d <= d for seen_line, seen_d in walked.get(t, ())):\n",
    new="        if any(seen_line <= line for seen_line, _seen_d in walked.get(t, ())):\n",
    test="test_r08_a_call_below_a_restart_is_walked_in_both_orders",
    probe=_probe_r08_a_call_below_a_restart_is_walked,
    note="fresh tests the line alone, so the shallower restart is dropped and the verdict moves with row order",
)

R08_THE_LINE_TERM_DROPPED = Mutation(
    name="a reach walked only when shallower, whatever its line (the line term dropped)",
    target="facts",
    old="        if any(seen_line <= line and seen_d <= d for seen_line, seen_d in walked.get(t, ())):\n",
    new="        if any(seen_d <= d for _seen_line, seen_d in walked.get(t, ())):\n",
    test="test_r08_the_earlier_deeper_reach_dates_the_write",
    probe=_probe_r08_the_earlier_deeper_reach_dates_the_write,
    note="fresh tests the depth alone (option B), so w is dated 13, after the registration",
)

R08_THE_UNPAIRED_RECORD_DROPPED = Mutation(
    name="a registration paired with no argument not recorded (its callback taken as not installing the writer)",
    target="facts",
    old="                if not args:\n"
        "                    not_known.append((c.get(\"line\") or 0, c, \"no argument\"))\n",
    new="                if False:\n"
        "                    not_known.append((c.get(\"line\") or 0, c, \"no argument\"))\n",
    test="test_r08_an_unpaired_registration_dates_the_publication",
    probe=_probe_r08_an_unpaired_registration_dates_the_publication,
    note="the registration at 9 is not recorded, so the publication passes through R-08b's silent no",
)

R08_THE_SHARED_LINE_ARM_DROPPED = Mutation(
    name="a registration paired by row order on a shared line taken as read (its argument may be another call's)",
    target="facts",
    old="                elif _shares_its_line(c, calls) and not any(\n"
        "                        _held_by_span(root, publisher_file, calls, c, arg) for arg in args):\n"
        "                    not_known.append((c.get(\"line\") or 0, c, \"row order\"))\n",
    new="                elif False:\n"
        "                    not_known.append((c.get(\"line\") or 0, c, \"row order\"))\n",
    test="test_r08_a_shared_line_registration_dates_the_publication",
    probe=_probe_r08_a_shared_line_registration_dates_the_publication,
    note="the shared-line arm is dropped, so the wrongly paired registration reads as decided no and passes",
)

R08_THE_UNPAIRED_TERM_DROPPED = Mutation(
    name="the publication dated only against undecided registrations, not an unpaired one",
    target="facts",
    old="        blocking = [u[0] for u in earlier] + [u[0] for u in unpaired]\n",
    new="        blocking = [u[0] for u in earlier]\n",
    test="test_r08_an_unpaired_registration_dates_the_publication",
    probe=_probe_r08_an_unpaired_registration_dates_the_publication,
    note="the publication is not dated against the unpaired registration, so it passes",
)

R08_THE_CUT_FILTER_DROPPED = Mutation(
    name="the cut recorded from every stop, not only the one that dates the function",
    target="facts",
    old="        bound.extend((name, c.get(\"line\"), t, c.get(\"status\") == \"arg\", path)\n"
        "                     for name, top, path in stopped if name != fn and at[name][0] == top\n",
    new="        bound.extend((name, c.get(\"line\"), t, c.get(\"status\") == \"arg\", path)\n"
        "                     for name, top, path in stopped if name != fn\n",
    test="test_r08_the_cut_keeps_the_dated_stop",
    probe=_probe_r08_the_cut_keeps_the_dated_stop,
    note="a stale stop's empty placement path stands in for the fresh one's",
)

R08_THE_INNER_SPAN_TEST_DROPPED = Mutation(
    name="an argument inside an inner call's span taken as the registration's own",
    target="facts",
    old="\n    return c_span[0] <= at < c_span[1] and not any(s[0] <= at < s[1] for s in inner)\n",
    new="\n    return c_span[0] <= at < c_span[1]\n",
    test="test_r08_an_inner_calls_argument_is_not_held",
    probe=_probe_r08_an_inner_calls_argument_is_not_held,
    note="this::work sits inside submit(this::work), so the registration reads as its own and passes",
)

R08_THE_METHOD_REFERENCE_ARM_DROPPED = Mutation(
    name="a method-reference argument not looked for in the registration's span",
    target="facts",
    old="    if \"::\" in text:\n"
        "        return text\n",
    new="    if False:\n"
        "        return text\n",
    test="test_r08_a_method_reference_is_held_by_its_text",
    probe=_probe_r08_a_method_reference_is_held_by_its_text,
    note="the method reference is never held, so its registration reads as not known",
)

R08_THE_PROJECT_HANDLE_TERM_DROPPED = Mutation(
    name="a call to the project's own handle taken as a registration with no argument",
    target="facts",
    old="            elif not _a_project_handle(functions, c):\n",
    new="            elif True:\n",
    test="test_r08_a_project_handle_is_not_a_registration",
    probe=_probe_r08_a_project_handle_is_not_a_registration,
    note="handle(req) is recorded as not known, so the publication refuses where the walk reads it as a call",
)

R08_THE_TEXT_SEARCH_PUT_BACK = Mutation(
    name="an argument's text looked for in the registration's span alone, not as one whole name on its line",
    target="facts",
    old="    start = bisect_left(places, (lo_line, 0))\n"
        "    end = bisect_left(places, (hi_line + 1, 0))\n"
        "    one, at = _the_one_place(key, blob, start)\n"
        "    if not one or at >= end:\n"
        "        return False\n",
    new="    at = blob.find(key, c_span[0])\n"
        "    if at < 0:\n"
        "        return False\n",
    test="test_r08_a_text_that_names_two_places_is_not_held",
    probe=_probe_r08_a_text_that_names_two_places_is_not_held,
    note="the whole-name rule is dropped, so new Listener( names two places and is taken at the first",
)

R08_THE_ONE_PLACE_TEST_DROPPED = Mutation(
    name="an argument's text that names two places on its line taken at the first",
    target="facts",
    old="        if not _name_char(before) and not _name_char(after):\n"
        "            count += 1\n"
        "            found = pos\n"
        "        pos = blob.find(key, pos + len(key))\n"
        "    return count == 1, found\n",
    new="        if not _name_char(before) and not _name_char(after):\n"
        "            count += 1\n"
        "            if found < 0:\n"
        "                found = pos\n"
        "        pos = blob.find(key, pos + len(key))\n"
        "    return count >= 1, found\n",
    test="test_r08_a_text_that_names_two_places_is_not_held",
    probe=_probe_r08_a_text_that_names_two_places_is_not_held,
    note="every run counts, so new Listener( holds at the first place and the registration passes",
)

R08_THE_RIGHT_WHOLE_NAME_TEST_DROPPED = Mutation(
    name="a longer name counted as another place of an argument's text",
    target="facts",
    old="        if not _name_char(before) and not _name_char(after):\n",
    new="        if not _name_char(before):\n",
    test="test_r08_a_method_reference_is_held_by_its_text",
    probe=_probe_r08_a_method_reference_is_held_by_its_text,
    note="this::log inside this::logAll is a second place, so the registration reads as not known",
)

R08_THE_NARROW_COUNT_PUT_BACK = Mutation(
    name="an argument's text counted on the registration's line and span only, not on the argument's own line",
    target="facts",
    old="    reg_line = c.get(\"line\") or arg.get(\"line\") or 0\n"
        "    arg_line = arg.get(\"line\") or 0\n"
        "    lo_line = min(reg_line, places[c_span[0]][0], arg_line)\n"
        "    hi_line = max(places[c_span[1] - 1][0], arg_line)\n",
    new="    reg_line = c.get(\"line\") or 0\n"
        "    lo_line = min(reg_line, places[c_span[0]][0])\n"
        "    hi_line = places[c_span[1] - 1][0]\n",
    test="test_r08_every_row_order_of_a_layout_refuses",
    probe=_probe_r08_every_row_order_of_a_layout_refuses,
    note="the other class on line 8 is not counted, so the wrong pairing holds in some orders",
)

R08_THE_LEFT_WHOLE_NAME_TEST_DROPPED = Mutation(
    name="a run of an argument's text that ends a longer name taken as a whole name",
    target="facts",
    old="        if not _name_char(before) and not _name_char(after):\n",
    new="        if not _name_char(after):\n",
    test="test_r08_a_name_that_ends_another_is_not_held",
    probe=_probe_r08_a_name_that_ends_another_is_not_held,
    note="Foo::bar inside XFoo::bar holds, so the wrong pairing passes",
)

R08_THE_NO_LINE_GUARD_DROPPED = Mutation(
    name="an argument row with no line held by its text (the no-line guard dropped)",
    target="facts",
    old="    if not key or not blob or not places:\n"
        "        return False\n"
        "    if not arg.get(\"line\"):\n"
        "        return False\n"
        "    reg_line = c.get(\"line\") or arg.get(\"line\") or 0\n",
    new="    if not key or not blob or not places:\n"
        "        return False\n"
        "    reg_line = c.get(\"line\") or arg.get(\"line\") or 0\n",
    test="test_r08_a_line_less_argument_is_not_held",
    probe=_probe_r08_a_line_less_argument_is_not_held,
    note="the line-less method reference is held by its text, so the registration reads as decided and passes",
)


FACT_MUTATIONS = [
    ASYNC_TRANSPORT_READS_THE_SILENCE,
    THE_RACED_FIELDS_OWN_WRITE_ACCEPTED,
    THE_REGISTRATION_LINE_TEST_DROPPED,
    THE_READER_TEST_DROPPED,
    THE_USE_LINE_TEST_DROPPED,
    THE_CONSTRUCTION_FILTER_DROPPED,
    THE_CALLBACK_PATH_COUNTED,
    THE_CALLEES_OWN_LINE_INSTEAD_OF_THE_CALL,
    THE_CALLER_READ_LINE_TEST_DROPPED,
    THE_WORK_AFTER_THE_REGISTRATION_PASSED,
    THE_CALLEES_BLOCKING_NOT_READ,
    THE_WRITER_EXCLUDED_OUTRIGHT,
    THE_SAME_LINE_PUBLISH_COUNTED,
    THE_SECOND_CALL_ON_THE_WAY_DROPPED,
    THE_SAME_LINE_ACCESS_DROPPED,
    THE_ARGUMENT_BODY_COUNTED,
    THE_SKIPPED_BODY_NOT_NAMED,
    THE_BODY_PAIRED_BY_LINE,
    THE_REGISTRATIONS_OWN_BODY_NAMED,
    THE_BODY_WALK_STOPPED,
    THE_BODY_CONSTRUCTION_COUNTED,
    THE_HANDOFF_READ_AS_NO_HANDOFF,
    THE_AFTER_THE_REGISTRATION_CARRIER_BEFORE_IT,
    THE_CUT_CALL_TEXT_UNMARKED,
    THE_COMMENT_READ_AS_A_DECLARATION,
    THE_THIS_QUALIFIED_RECEIVER_SHADOWED,
    THE_RECEIVER_EXCLUSION_WIDENED,
    THE_SHADOWED_RECEIVER_COUNTED,
    THE_OUTERMOST_CALL_NAMED_FOR_AN_INNER_ONE,
    THE_BLOCK_COMMENT_READ_AS_CODE,
    THE_STRING_ESCAPE_IGNORED,
    THE_LAMBDA_PARAMETER_NOT_A_SHADOW,
    THE_CARRIER_ON_THE_LINE_PLACED_AFTER,
    THE_CALLEE_GUARD_DROPPED,
    THE_CALLER_READ_ON_THE_CALL_LINE_COUNTED,
    THE_UNPLACED_STEP_READ_AS_A_READ,
    THE_SAME_LINE_BLOCKING_READ_AS_AFTER,
    THE_GUARD_CHAIN_BOUND_NARROWED,
    THE_GUARD_CHAIN_BOUND_WIDENED,
    THE_RACED_WRITE_ON_THE_LINE_PLACED_BEFORE,
    THE_REGISTRATION_PAIRED_BY_LINE,
    THE_REGISTRATION_ARG_UNPAIRED,
    THE_REGISTRATION_FALLBACK_DROPPED,
    THE_FAULT_READ_RETARGETED_TO_THE_LAST_READ,
    THE_NO_READ_RUN_ON_RESTORED,
    THE_DEPTH_BOUND_NAMED_NOWHERE,
    THE_ONLY_WRITE_CLAIM_KEPT_PAST_THE_BOUND,
    A_REENTRY_AT_AN_EARLIER_LINE_NOT_CUT,
    NOTHING_IS_PUBLISHED_UNQUALIFIED,
    A_PLAIN_CALL_TO_AN_INSTALLED_BODY_NOT_CUT,
    THE_RACED_FIELD_CLAIM_KEPT_PAST_THE_BOUND,
    THE_REGION_NOT_READ_TO_ITS_BOUND,
    NOTHING_ON_THE_LINE_UNQUALIFIED,
    NOTHING_AFTER_OR_ON_THE_LINE_UNQUALIFIED,
    THE_FIRST_REACH_KEPT_IN_REGION,
    THE_INDEX_GAP_WALKED_IN_REGION,
    THE_REGION_CUT_NOT_RECORDED,
    THE_REGION_CALLS_CUT_NOT_RECORDED,
    A_PLAIN_CALL_HANDED_OVER_BY_ITS_CALLEE,
    THE_READER_BOUND_UNSAID,
    A_PUBLISHER_BACK_AT_THE_BOUND_LISTED,
    A_CALL_ANOTHER_READER_WALK_READ_LISTED,
    A_HANDED_BODY_IN_THE_REGION_LISTED_AS_A_CALL,
    T4_THE_HANDED_WALK_KEEPS_THE_FIRST_REACH,
    T4_A_DEEP_WRITE_SKIPPED,
    T4_A_DEEP_HANDED_OFF_WRITE_SKIPPED,
    T4_A_SECOND_HANDING_COLLAPSED,
    T4_ONE_HANDING_NAMED_TWICE,
    T4_THE_REGISTRATION_BODY_SKIPPED_BY_BODY,
    T4_THE_HANDED_FLAG_LAST_ROW_WINS,
    T4_THE_PATH_LAST_ROW_WINS,
    T4_THE_HANDINGS_IN_WALK_ORDER,
    T4_THE_HAND_OFFS_AFTER_THE_ROWS,
    T4_A_PLACED_REGISTRATION_BODY_SKIPPED,
    R07_THE_ONLY_STATE_BESIDE_ANOTHER,
    R07_THE_ONE_STATE_BESIDE_ANOTHER,
    R07_THE_ONLY_STATE_NEVER_SAID,
    R07_THE_ONLY_STATE_COUNTS_ONLY_OWN_WRITES,
    R07_THE_ONE_STATE_COUNTS_ONLY_OWN_WRITES,
    R08B_THE_LISTENER_TAKEN_BY_ROW_ORDER,
    R08B_THE_UNDECIDED_REGISTRATION_DROPPED,
    R08B_THE_UNDECIDED_LINE_PLACED_BEFORE,
    R08B_THE_LATEST_UNDECIDED_LINE_TAKEN,
    R08B_THE_NO_LISTENER_EVIDENCE_UNQUALIFIED,
    R08B_THE_ASYNC_UNDECIDED_BRANCH_DROPPED,
    R08B_THE_CALLBACK_CUT_UNSAID,
    R08B_THE_PINNED_CLOSE_CUT_UNSAID,
    R08B_THE_HANDLER_CLOSE_CUT_UNSAID,
    R08_THE_PLACED_ARM_REENTRY_PUT_BACK,
    R08_THE_CALL_ARM_REENTRY_PUT_BACK,
    R08_THE_DEPTH_TERM_DROPPED,
    R08_THE_LINE_TERM_DROPPED,
    R08_THE_UNPAIRED_RECORD_DROPPED,
    R08_THE_SHARED_LINE_ARM_DROPPED,
    R08_THE_UNPAIRED_TERM_DROPPED,
    R08_THE_CUT_FILTER_DROPPED,
    R08_THE_INNER_SPAN_TEST_DROPPED,
    R08_THE_METHOD_REFERENCE_ARM_DROPPED,
    R08_THE_PROJECT_HANDLE_TERM_DROPPED,
    R08_THE_TEXT_SEARCH_PUT_BACK,
    R08_THE_ONE_PLACE_TEST_DROPPED,
    R08_THE_RIGHT_WHOLE_NAME_TEST_DROPPED,
    R08_THE_NARROW_COUNT_PUT_BACK,
    R08_THE_LEFT_WHOLE_NAME_TEST_DROPPED,
    R08_THE_NO_LINE_GUARD_DROPPED,
    S0A_POSITIVE_THREADING,
    S0A_LOCK_THREADING,
    S0A_TABLE_THREADING,
    S0A_FALLBACK_NAMING,
    S0A_LOG_PIN,
    S0A_ACQUIRE_PIN,
]


@pytest.mark.parametrize("row", FACT_MUTATIONS, ids=[row.name for row in FACT_MUTATIONS])
def test_every_mutation_of_a_fact_obligation_fails_the_named_test(row, tmp_path):
    """Rule 12, for the two obligations: one clause removed, and the named test must go red under it.

    The probe is the named test's own assertion, and it runs twice: it must pass on the shipped module, so a probe
    that fails whatever the code says cannot stand in for a mutation, and it must raise under the mutant. ``measure``
    refuses a row whose patch no longer matches exactly once, which is how this family stops the parent's failure
    mode — a replay row that looked red only because its patch text had been edited away."""
    assert row.test in _definitions(_this_modules_source()), \
        f"{row.name} names no test in this module: {row.test}"
    verdict = measure(row, tmp_path / "mutation", {})
    assert verdict.bit, verdict.detail


# -- R-09: an argument row the pairing finds no call for is named (fixtures, probes and rows; tests at the end of the file) ----
# The two sentences as the FM ruled them pre-settle (2026-12-28), byte-exact: the second installation, the
# row at 14, is named with the placing the line order gives it, instead of dying in silence.
R09_G4_SENTENCE = (
    "publish writes kex in publish at line 13; writes ready in assign, the callback its registration at "
    "line 12 installs, and ready is the field the fault line reads, so its assignment is the window "
    "itself: every one of those writes is after the registration at line 12, so nothing is published "
    "before the window opens; and nothing here places the write of a body handed to no call these facts "
    "pair with its argument row at line 14: it writes ready, and these facts pair that argument row with "
    "no call, and the row is at line 14, after the registration at line 12, so nothing the body writes is "
    "a write before the window; and the bodies the registration at line 12 installs are read only two "
    "calls deep for the writes listed after it, so a write past that bound is neither listed nor ruled "
    "out; the calls past it are cb's call to cc at line 33"
)
R09_EARLIEST_LISTENER_SENTENCE = (
    "publish writes kex in publish at line 13; writes ready in assign, the callback its registration at "
    "line 12 installs, and ready is the field the fault line reads, so its assignment is the window "
    "itself: every one of those writes is after the registration at line 12, so nothing is published "
    "before the window opens; and nothing here places the write of a body handed to no call these facts "
    "pair with its argument row at line 14: it writes ready, and these facts pair that argument row with "
    "no call, and the row is at line 14, after the registration at line 12, so nothing the body writes is "
    "a write before the window"
)
# The two further movers per the FM mover ruling (2026-12-29), byte-exact:
# M1 is the undecided-after-the-listener sentence, M2 the at-the-bound first-second sentence.
R09_M1_SENTENCE = (
    "publish writes kex in publish at line 13; writes ready in assign, the callback its registration at "
    "line 12 installs, and ready is the field the fault line reads, so its assignment is the window "
    "itself: every one of those writes is after the registration at line 12, so nothing is published "
    "before the window opens; and nothing here places any write of a body handed to no call these facts "
    "pair with its argument row at line 14: it writes no state within two calls of it, and these facts "
    "read it no further (past that bound: m1's call to m2 at line 54), and these facts pair that argument "
    "row with no call, and the row is at line 14, after the registration at line 12, so nothing the body "
    "writes is a write before the window"
)
R09_M2_SENTENCE = (
    "publish writes kex in publish at line 13: every one of those writes is after the registration at line "
    "12, so nothing is published before the window opens; and nothing here places the write of a body handed "
    "to no call these facts pair with its argument row at line 14: it writes ready, and these facts pair that "
    "argument row with no call, and the row is at line 14, after the registration at line 12, so nothing the "
    "body writes is a write before the window; and the bodies the registration at line 12 installs are read "
    "only two calls deep for the writes listed after it, so a write past that bound is neither listed nor "
    "ruled out; the calls past it are k1's call to k2 at line 24"
)
# M2's test in order ("second","first") does not move: the row pairs there, so the sentence stays the 376-char
# text the R-08b table gave, pinned here so the ruling's "second-first stays 376" is load-bearing.
R09_M2_UNMOVED_SENTENCE = (
    "publish writes kex in publish at line 13: every one of those writes is after the registration at line "
    "12, so nothing is published before the window opens; and the bodies the registration at line 12 installs "
    "are read only two calls deep for the writes listed after it, so a write past that bound is neither listed "
    "nor ruled out; the calls past it are k1's call to k2 at line 24"
)
R09_ZZZ_AFTER_CLAUSE = (
    "nothing here places the write of a body handed to no call these facts pair with its argument row at "
    "line 14: it writes zzz, and these facts pair that argument row with no call, and the row is at line "
    "14, after the registration at line 12, so nothing the body writes is a write before the window")
R09_CALLEE_CLAUSE = (
    "nothing here places the write of a body handed to no call these facts pair with its argument row at "
    "line 22 in X: it writes zzz, and these facts pair that argument row with no call, so nothing here "
    "says which call it was handed to, or whether that body runs on the spot, before the registration, or "
    "in whatever runs it later")
R09_NOLINE_CLAUSE = (
    "nothing here places the write of a body handed to no call these facts pair with its argument row at "
    "no line these facts record: it writes zzz, and these facts pair that argument row with no call, so "
    "nothing here says which call it was handed to, or whether that body runs on the spot, before the "
    "registration, or in whatever runs it later")
R09_BOUND_CLAUSE = (
    "nothing here places any write of a body handed to no call these facts pair with its argument row at "
    "line 14: it writes no state within two calls of it, and these facts read it no further (past that "
    "bound: b's call to c at line 53), and these facts pair that argument row with no call, and the row is "
    "at line 14, after the registration at line 12, so nothing the body writes is a write before the window")
R09_DEFERRED_CLAUSE = (
    "nothing here places the write of a body handed to execute on Pool at line 5: it writes state, and "
    "these facts record the hand-off, so the body is deferred — it runs in another context after the call "
    "returns, not on the spot in the publisher's own body")


def _r09_zzz_table(order: tuple) -> dict:
    """F2: G4's table with the line-14 carrier removed and the orphaned row's body writing ``zzz``, a state
    nothing else writes. Both argument rows are unpaired; the listener's own is its callback, the row at 14
    is named through the after leg."""
    functions = _r06_two_registrations_table(order)
    functions["fx.Svc.publish"]["calls"] = [
        c for c in functions["fx.Svc.publish"]["calls"]
        if not (c.get("line") == 14 and c.get("status") == "ext")]
    functions["fx.Svc.publish$lambda@14:31"] = _r06_fn(14, [_r06_call("fx.Svc.assignZ", 14)])
    functions["fx.Svc.assignZ"] = _r06_fn(40, accesses=[{"line": 41, "rw": "write", "state": "fx.Svc.zzz"}])
    return functions


def _r09_callee_table() -> dict:
    """F3: the R-08b table in ``("second", "first")`` — its own rows paired and quiet — and publish also calls
    X at 15; X calls Y at 21 and hands W, which writes ``zzz``, to a trailing argument row at 22. The callee's
    row is named through the unplaced leg, with the callee's name."""
    functions = _r08b_two_registrations(1, ("second", "first"))
    functions["fx.Svc.publish"]["calls"] += [_r06_call("fx.Svc.X", 15)]
    functions["fx.Svc.X"] = _r06_fn(20, [_r06_call("fx.Svc.Y", 21),
                                         {"line": 22, "targets": ["fx.Svc.W"], "status": "arg", "text": "lambda"}])
    functions["fx.Svc.Y"] = _r06_fn(30)
    functions["fx.Svc.W"] = _r06_fn(40, accesses=[{"line": 41, "rw": "write", "state": "fx.Svc.zzz"}])
    return functions


def _r09_lineless_table() -> dict:
    """F4: the R-08b table in ``("second", "first")``, and a line-less argument row with a place-less target
    trailing publish's rows. Its body writes ``zzz``; the placing is the unplaced leg, never "line 0"."""
    functions = _r08b_two_registrations(1, ("second", "first"))
    functions["fx.Svc.publish"]["calls"] += [{"targets": ["fx.Svc.W"], "status": "arg", "text": "lambda"}]
    functions["fx.Svc.W"] = _r06_fn(40, accesses=[{"line": 41, "rw": "write", "state": "fx.Svc.zzz"}])
    return functions


def _r09_bound_table(order: tuple) -> dict:
    """F5: G4's table with the line-14 carrier removed and the orphaned row's body calling a at 14, a calling b
    at 51, b calling c at 53, and c writing ``zzz`` at 55: the write is past the body's bound, so the row is
    named with the cut, through the after leg."""
    functions = _r06_two_registrations_table(order)
    functions["fx.Svc.publish"]["calls"] = [
        c for c in functions["fx.Svc.publish"]["calls"]
        if not (c.get("line") == 14 and c.get("status") == "ext")]
    functions["fx.Svc.publish$lambda@14:31"] = _r06_fn(14, [_r06_call("fx.Svc.a", 14)])
    functions["fx.Svc.a"] = _r06_fn(50, [_r06_call("fx.Svc.b", 51)])
    functions["fx.Svc.b"] = _r06_fn(52, [_r06_call("fx.Svc.c", 53)])
    functions["fx.Svc.c"] = _r06_fn(54, accesses=[{"line": 55, "rw": "write", "state": "fx.Svc.zzz"}])
    return functions


def _r09_last_row_table() -> dict:
    """C2: the registration as the publisher's last row — carrier at 12, its argument row at 12, nothing after
    it. The listener's own row is unpaired, and it skips as the callback the registration installs: no handed
    clause, and the sentence is the R-06 base."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = [{"line": 13, "rw": "write", "state": "fx.Svc.kex"}]
    return functions


def _probe_r09_a_trailing_write_is_named_through_the_after_leg(module, context) -> None:
    """F2's own assertion: in both row orders the refusal names ``zzz`` through the after leg, and refuses."""
    for i, order in enumerate(R06_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r09_zzz_table(order))["publish-before-assign"]
        assert got.passed is False, (order, got.evidence)
        assert got.missing == R06_FIRST_REGISTRATION + "; and " + R09_ZZZ_AFTER_CLAUSE + R08B_CALLBACK_CLAUSE + \
            "cb's call to cc at line 33", (order, got.missing)


def _probe_r09_a_callee_row_is_named_through_the_unplaced_leg(module, context) -> None:
    """F3's own assertion: the callee's trailing row names its write through the unplaced leg, with the callee."""
    got = _r06_answers(module, Path(context.root), _r09_callee_table())["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION + "; and " + R09_CALLEE_CLAUSE, got.missing


def _probe_r09_a_lineless_row_is_named_without_a_line(module, context) -> None:
    """F4's own assertion: the line-less row takes the no-line ``took`` and the unplaced leg, never "line 0"."""
    got = _r06_answers(module, Path(context.root), _r09_lineless_table())["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION + "; and " + R09_NOLINE_CLAUSE, got.missing
    assert "line 0" not in got.missing, got.missing


def _probe_r09_a_row_read_to_its_bound_is_named_with_its_cut(module, context) -> None:
    """F5's own assertion: in both row orders the bound-cut row reads the past-bound leg, with the cut named."""
    for i, order in enumerate(R06_ORDERS):
        got = _r06_answers(module, Path(context.root) / str(i), _r09_bound_table(order))["publish-before-assign"]
        assert got.passed is False, (order, got.evidence)
        assert got.missing == R06_FIRST_REGISTRATION + "; and " + R09_BOUND_CLAUSE + R08B_CALLBACK_CLAUSE + \
            "cb's call to cc at line 33", (order, got.missing)


def _probe_r09_the_last_row_registration_names_no_handing(module, context) -> None:
    """C2's own assertion: the listener's own unpaired row is its callback, so no handed clause is named."""
    got = _r06_answers(module, Path(context.root), _r09_last_row_table())["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION, got.missing


def _probe_r09_paired_handings_read_as_before(module, context) -> None:
    """C3's own assertion: tail-4's probe-C/D paired handings re-run byte-identical — ``took``/``states``/``deep``."""
    _probe_t4_the_registration_body_handed_elsewhere_is_named(module, context)
    _probe_t4_every_handing_of_one_body_is_named(module, context)
    got = module._handed_bodies("fx.Pub.run", _t4_twice_handed_table())
    assert [(h["took"], sorted(h["states"]), h["deep"]) for h in got] == [
        ("'a.ifPresent(this::w)' at line 20", ["fx.Pub.state"], []),
        ("'b.ifPresent(this::w)' at line 50 in X", ["fx.Pub.state"], [])], got


def _probe_r09_rows_with_nothing_to_name_are_dropped(module, context) -> None:
    """C4's own assertion: an unpaired row with no body in the tree, and one whose whole region reads quiet,
    are both dropped — the nothing-to-name drop holds on the unpaired path."""
    functions = {"fx.Pub.run": _t4_fn([_t4_arg("fx.Nope.gone", 5), _t4_arg("fx.Pub.Q", 6)]),
                 "fx.Pub.Q": _t4_fn()}
    assert module._handed_bodies("fx.Pub.run", functions) == []


def _probe_r09_a_recorded_handing_is_named_once_as_deferred(module, context) -> None:
    """C5's own assertion: a hand-off record plus an unpaired argument row for the same body on the same line
    is named once, as the deferred hand-off — and the entry reads through the clause."""
    functions = {"fx.Pub.run": _t4_fn([_t4_arg("fx.Pub.W", 5)]), "fx.Pub.W": _t4_fn([], [T4_W])}
    off = (lambda name: [{"targets": ["fx.Pub.W"], "api": "execute", "executor": "fx.Pool", "line": 5}]
           if name == "fx.Pub.run" else [])
    got = module._handed_bodies("fx.Pub.run", functions, handoffs=off)
    assert [(h["took"], h["deferred"]) for h in got] == [("execute on Pool at line 5", True)], got
    assert module._handed_clause(got) == R09_DEFERRED_CLAUSE, module._handed_clause(got)


# -- an unreadable sink source refuses: the null-sink fail-open (0.8.0 P1) --------------------------------
# ``_lines`` answers [] on OSError, and the null-sink call site joined that into "" and scanned it for guard
# tests — over an empty string none is found, so a missing sink file passed byte-identical to a verified
# unguarded read. The fix refuses at the call site when the whole file cannot be read, mirroring _no_swallow;
# _lines itself is untouched, so the other callers (_pairs_with_their_call, _shadowed_receiver) read as before.
#
# Own tree, own names (hv.Latch.* in hv/Latch.java), distinct from the researcher's, the fleet's and the
# review's probes. Constructed inputs through from_inputs, no extractor and no JDK, so the pins run everywhere.
NULLSINK_FILE = "hv/Latch.java"
NULLSINK_PASS_SHAPE = "with no null test of it between"
#: The refusal both unreadable shapes carry: the file named in both strings, no pass-shaped clause in either.
NULLSINK_REFUSAL_EVIDENCE = ("drainSlot reads slot at hv/Latch.java:19: the source of hv/Latch.java "
                             "cannot be read, so no guard scan ran")
NULLSINK_REFUSAL_MISSING = ("the source of hv/Latch.java cannot be read, so the unguarded read "
                            "cannot be established")


def _nullsink_functions() -> dict:
    return {
        "hv.Latch.onIngress": {
            "file": NULLSINK_FILE, "line": 4,
            "calls": [{"line": 8, "targets": ["hv.Latch.drainSlot"], "text": "drainSlot(pkt)"}],
            "accesses": [],
        },
        "hv.Latch.drainSlot": {
            "file": NULLSINK_FILE, "line": 14, "calls": [],
            "accesses": [{"rw": "read", "state": "hv.Latch.slot", "line": 19}],
        },
        "hv.Latch.armRun": {
            "file": NULLSINK_FILE, "line": 30,
            "calls": [{"line": 34, "targets": ["hv.Latch.persistSlot"],
                       "text": "pool.thenAccept(v -> persist(v))"}],
            "accesses": [],
        },
        "hv.Latch.persistSlot": {
            "file": NULLSINK_FILE, "line": 50, "calls": [],
            "accesses": [{"rw": "write", "state": "hv.Latch.slot", "line": 51}],
        },
    }


NULLSINK_ACTORS = {"entry": "hv.Latch.onIngress", "publisher": "hv.Latch.armRun",
                   "writer": "hv.Latch.persistSlot", "sink": "hv.Latch.drainSlot"}


def _nullsink_tree(tmp_path: Path, source: str | None) -> Path:
    """A tree whose sink file holds ``source`` — or is never created when it is None."""
    root = tmp_path / "nullsink"
    (root / "hv").mkdir(parents=True, exist_ok=True)
    if source is not None:
        (root / NULLSINK_FILE).write_text(source)
    return root


def _nullsink_source(*, guard: bool = False) -> str:
    lines = ["public class Latch {\n"] + [f"    // pad line {i}\n" for i in range(2, 31)]
    if guard:
        lines[15] = "    if (slot == null) return;\n"  # file line 16: inside the window 14..19
    return "".join(lines)


def _nullsink_answer(root: Path):
    from types import SimpleNamespace
    inputs = SimpleNamespace(facts=SimpleNamespace(functions=_nullsink_functions(),
                                                   handoffs=lambda name: []))
    got = {o.id: o for o in facts_mod.from_inputs(inputs, NULLSINK_ACTORS, root=root,
                                                  sink_line=19, profile=PROFILE_PEER_KEX_RACE)}
    return got["null-sink"]


def test_a_sink_whose_source_is_missing_refuses_naming_the_file(tmp_path):
    """F1: the file is never created, so no guard scan can run — refuse, naming the rel path twice."""
    got = _nullsink_answer(_nullsink_tree(tmp_path, None))
    assert got.passed is False, got.evidence
    assert got.evidence == NULLSINK_REFUSAL_EVIDENCE, got.evidence
    assert got.missing == NULLSINK_REFUSAL_MISSING, got.missing
    assert NULLSINK_FILE in got.evidence and NULLSINK_FILE in got.missing
    assert NULLSINK_PASS_SHAPE not in got.evidence and NULLSINK_PASS_SHAPE not in got.missing


def test_an_unguarded_sink_in_a_readable_file_passes_byte_identical(tmp_path):
    """F2: the polarity the fix must not move — the pass sentence, pinned to the byte."""
    got = _nullsink_answer(_nullsink_tree(tmp_path, _nullsink_source()))
    assert got.passed is True, (got.evidence, got.missing)
    assert got.evidence == ("drainSlot reads slot at hv/Latch.java:19 with no null test of it "
                            "between line 14 and the use"), got.evidence
    assert got.missing == "", got.missing


def test_a_guarded_sink_in_a_readable_file_fails_byte_identical(tmp_path):
    """F3: the other polarity — the existing guarded fail, pinned to the byte."""
    got = _nullsink_answer(_nullsink_tree(tmp_path, _nullsink_source(guard=True)))
    assert got.passed is False, got.evidence
    assert got.evidence == "drainSlot tests slot before the use (slot == null): the use is guarded", got.evidence
    assert got.missing == "a null test precedes the use, so the fault is not the unguarded read", got.missing


def test_a_sink_in_an_empty_file_refuses_like_a_missing_one(tmp_path):
    """F4: present but empty is incoherent facts for a sink with declared lines — fail closed, same strings."""
    got = _nullsink_answer(_nullsink_tree(tmp_path, ""))
    assert got.passed is False, got.evidence
    assert got.evidence == NULLSINK_REFUSAL_EVIDENCE, got.evidence
    assert got.missing == NULLSINK_REFUSAL_MISSING, got.missing


# -- an unreadable publisher source refuses, and every in-range declaration line counts (0.8.0 R-05) --
# ``_shadowed_receiver`` read an unreadable publisher file (or a registration past its end) as unshadowed, so
# the spin beside the registration was excluded as the registration's own and the tree passed; and its block
# guard skipped a same-name local in an enclosing block, which JLS scope says shadows the receiver. The fix
# refuses the unreadable shapes naming the file (the P1 mirror) and reads every declaration-like line from the
# function's first line to the registration's, so an enclosing-block shadow refuses — and a closed sibling
# block's local refuses too, fail-closed, pinned here as the documented cost.
#
# Own tree, own names (fx.Relay.* in fx/Relay.java), distinct from the researcher's, the fleet's and the
# review's probes. Constructed inputs through from_inputs, no extractor and no JDK, so the pins run everywhere.
R05_FILE = "fx/Relay.java"
R05_PUBLISHER = "fx.Relay.arm"
R05_WRITER = "fx.Relay.flush"
R05_LAMBDA = "fx.Relay.arm$lambda"
R05_TRACK = "relay.addListener(f -> flush())"
#: The two pass-shaped clauses the refusal must never carry, from the branches it replaces.
R05_PASS_SHAPES = ("makes no call", "none of them among")
#: The refusal every unreadable shape carries: the file named in both strings, no pass-shaped clause in either.
R05_REFUSAL_EVIDENCE = ("arm registers flush as a callback at line 6 ('relay.addListener(f -> flush())'): "
                        "the source of fx/Relay.java cannot be read, so the registration's own read cannot be "
                        "told from work beside it")
R05_REFUSAL_MISSING = ("the source of fx/Relay.java cannot be read, so whether the publisher waits after the "
                       "registration cannot be decided from this tree's facts")
#: The empty-``file``-key twin names ``?`` where the path would stand, as P1's does.
R05_REFUSAL_EVIDENCE_UNKNOWN = ("arm registers flush as a callback at line 6 ('relay.addListener(f -> flush())'): "
                                "the source of ? cannot be read, so the registration's own read cannot be told "
                                "from work beside it")
R05_REFUSAL_MISSING_UNKNOWN = ("the source of ? cannot be read, so whether the publisher waits after the "
                               "registration cannot be decided from this tree's facts")
#: The after-accesses refusal the newly-read shadows pin: the spin's read, quoted as work.
R05_SPIN_EVIDENCE = ("arm registers flush as a callback at line 6 ('relay.addListener(f -> flush())') and then "
                     "works on relay (read) at line 6: work after the registration that is not a call")
R05_SIBLING_EVIDENCE = ("arm registers flush as a callback at line 8 ('relay.addListener(f -> flush())') and then "
                        "works on relay (read) at line 8: work after the registration that is not a call")
R05_SPIN_MISSING = ("a loop or a wait that is not a call is recorded as a state access, and the facts cannot say "
                    "whether it waits: refusing rather than passing on work they cannot classify")

#: F4: a method-level local (line 4, indent 8) in scope at the nested registration (line 6, indent 12).
R05_ENCLOSING = """public class Relay {
    private boolean ready;
    public void arm() {
        Object relay;
        if (ready) {
            relay.addListener(f -> flush());
        }
    }
}
"""

#: F5: a closed sibling block's local, out of scope at the registration but read as a shadow — fail-closed,
#: the direction this reading is allowed to err in. Deliberately shallower than the registration, so the pin
#: bites the guard deletion rather than the indent it sits at.
R05_CLOSED_SIBLING = """public class Relay {
    private boolean ready;
    public void arm() {
        {
        Object relay = open();
        }
        if (ready) {
            relay.addListener(f -> flush());
        }
    }
}
"""

#: C1: no same-name local anywhere in range; the registration at line 5 stands nested but unshadowed.
R05_UNSHADOWED = """public class Relay {
    private boolean ready;
    public void arm() {
        if (ready) {
            relay.addListener(f -> flush());
        }
    }
}
"""

#: C2: a same-block local (line 5, indent 12) shadows the registration (line 6, indent 12), as before.
R05_SAME_BLOCK = """public class Relay {
    private boolean ready;
    public void arm() {
        if (ready) {
            Object relay;
            relay.addListener(f -> flush());
        }
    }
}
"""

#: C3: an enclosing same-name local beside a ``this``-qualified receiver — the field, not the local.
R05_THIS_QUALIFIED = """public class Relay {
    private boolean ready;
    public void arm() {
        Object relay;
        if (ready) {
            this.relay.addListener(f -> flush());
        }
    }
}
"""

#: F3: three lines, so the registration at line 6 falls outside the file.
R05_SHORT = """public class Relay {
    private boolean ready;
}
"""


def _r05_functions(*, file=R05_FILE, start=3, registration=6, tracked=R05_TRACK, accesses=None):
    """The publisher's table: the registration plus its argument on one line, reaching the writer."""
    calls = [
        {"line": registration, "text": tracked, "status": "ext"},
        {"line": registration, "text": "lambda", "status": "arg", "targets": [R05_LAMBDA]},
    ]
    publisher = {"line": start, "calls": calls, "accesses": accesses or []}
    if file is not None:
        publisher["file"] = file
    return {
        R05_PUBLISHER: publisher,
        R05_LAMBDA: {"line": registration, "calls": [
            {"line": registration, "text": "flush()", "status": "proj", "targets": [R05_WRITER]}],
            "accesses": []},
        R05_WRITER: {"line": 30, "calls": [], "accesses": []},
    }


def _r05_tree(tmp_path: Path, source: str | None) -> Path:
    """A tree whose publisher file holds ``source`` — or is never created when it is None."""
    root = tmp_path / "shadowed"
    (root / "fx").mkdir(parents=True, exist_ok=True)
    if source is not None:
        (root / R05_FILE).write_text(source)
    return root


def _r05_answer(root: Path, functions: dict):
    from types import SimpleNamespace
    inputs = SimpleNamespace(facts=SimpleNamespace(functions=functions, handoffs=lambda name: []))
    got = {o.id: o for o in facts_mod.from_inputs(
        inputs, {"publisher": R05_PUBLISHER, "writer": R05_WRITER}, root=root)}
    return got["async-transport"]


def _r05_spin(line: int) -> list[dict]:
    """The spin beside the registration: one read of the receiver's field on that line."""
    return [{"rw": "read", "state": "fx.Relay.relay", "line": line}]


def test_a_publisher_whose_source_is_missing_refuses_naming_the_file(tmp_path):
    """F1: the file is never created, so the registration's own read cannot be told from the spin — refuse."""
    got = _r05_answer(_r05_tree(tmp_path, None), _r05_functions(accesses=_r05_spin(6)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_REFUSAL_EVIDENCE, got.evidence
    assert got.missing == R05_REFUSAL_MISSING, got.missing
    assert R05_FILE in got.evidence and R05_FILE in got.missing
    for shape in R05_PASS_SHAPES:
        assert shape not in got.evidence and shape not in got.missing, shape
    # the empty-``file``-key twin: no path to name, so the refusal names ``?`` in both strings.
    twin = _r05_answer(_r05_tree(tmp_path, None), _r05_functions(file="", accesses=_r05_spin(6)))
    assert twin.passed is False, twin.evidence
    assert twin.evidence == R05_REFUSAL_EVIDENCE_UNKNOWN, twin.evidence
    assert twin.missing == R05_REFUSAL_MISSING_UNKNOWN, twin.missing


def test_a_publisher_in_an_empty_file_refuses_like_a_missing_one(tmp_path):
    """F2: present but empty is incoherent facts for a publisher with declared lines — fail closed, same strings."""
    got = _r05_answer(_r05_tree(tmp_path, ""), _r05_functions(accesses=_r05_spin(6)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_REFUSAL_EVIDENCE, got.evidence
    assert got.missing == R05_REFUSAL_MISSING, got.missing


def test_a_registration_line_past_the_files_end_refuses(tmp_path):
    """F3: line facts newer than the checkout — the registration falls outside the file, fail closed."""
    got = _r05_answer(_r05_tree(tmp_path, R05_SHORT), _r05_functions(accesses=_r05_spin(6)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_REFUSAL_EVIDENCE, got.evidence
    assert got.missing == R05_REFUSAL_MISSING, got.missing


def test_a_shadow_in_an_enclosing_block_is_read_and_refuses(tmp_path):
    """F4: a method-level local shadows the field at a nested registration (JLS scope), so the read is the spin's."""
    got = _r05_answer(_r05_tree(tmp_path, R05_ENCLOSING), _r05_functions(accesses=_r05_spin(6)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_SPIN_EVIDENCE, got.evidence
    assert got.missing == R05_SPIN_MISSING, got.missing


def test_a_closed_sibling_block_shadowing_refuses_fail_closed(tmp_path):
    """F5: a closed block's local is out of scope at the registration, but read as a shadow — the allowed cost."""
    got = _r05_answer(_r05_tree(tmp_path, R05_CLOSED_SIBLING),
                      _r05_functions(registration=8, accesses=_r05_spin(8)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_SIBLING_EVIDENCE, got.evidence
    assert got.missing == R05_SPIN_MISSING, got.missing


def test_an_unshadowed_registration_in_a_readable_file_passes_byte_identical(tmp_path):
    """C1: no same-name local and no work beside — the pass sentence, pinned to the byte."""
    got = _r05_answer(_r05_tree(tmp_path, R05_UNSHADOWED), _r05_functions(registration=5))
    assert got.passed is True, (got.evidence, got.missing)
    assert got.evidence == ("arm registers flush as a callback at line 5 ('relay.addListener(f -> flush())') and "
                            "makes no call and touches no state at or after it, so nothing it does once the "
                            "registration is on record is recorded as waiting"), got.evidence
    assert got.missing == "", got.missing


def test_a_shadowed_registration_in_a_readable_file_refuses_byte_identical(tmp_path):
    """C2: a same-block local shadows as before — the existing refusal, pinned to the byte."""
    got = _r05_answer(_r05_tree(tmp_path, R05_SAME_BLOCK), _r05_functions(accesses=_r05_spin(6)))
    assert got.passed is False, got.evidence
    assert got.evidence == R05_SPIN_EVIDENCE, got.evidence
    assert got.missing == R05_SPIN_MISSING, got.missing


def test_a_this_qualified_receiver_with_an_enclosing_local_passes(tmp_path):
    """C3: ``this.relay`` names the field whatever a local is called — the early-out, untouched."""
    got = _r05_answer(_r05_tree(tmp_path, R05_THIS_QUALIFIED),
                      _r05_functions(tracked="this.relay.addListener(f -> flush())", accesses=_r05_spin(6)))
    assert got.passed is True, (got.evidence, got.missing)
    assert got.evidence == ("arm registers flush as a callback at line 6 ('this.relay.addListener(f -> flush())') "
                            "and makes no call and touches no state at or after it, so nothing it does once the "
                            "registration is on record is recorded as waiting"), got.evidence
    assert got.missing == "", got.missing


# -- P3 fixtures (the table and the two mutation rows sit above ``FACT_MUTATIONS``) ------------------------------
def test_p3_a_pin_on_its_read_passes_byte_identical(tmp_path):
    """F1 (+): the pin hits the read — the null-sink pass sentence, pinned to the byte."""
    got = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", 40)], 40)["null-sink"]
    assert got.passed is True, (got.evidence, got.missing)
    assert got.evidence == "sink reads kex at fx/Svc.java:40 with no null test of it between line 38 and the use"
    assert got.missing == "", got.missing


def test_p3_a_pin_matching_no_read_refuses_naming_the_pin_and_the_reads(tmp_path):
    """F2 (−): pin 40, the only read at 45 — both obligations refuse, and neither names the :45 site."""
    got = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", 45)], 40)
    reason = _p3_reason(40, "45")
    ns, pba = got["null-sink"], got["publish-before-assign"]
    assert ns.passed is False and pba.passed is False, (ns.evidence, pba.evidence)
    assert ns.evidence == f"{reason}, so no guard scan ran", ns.evidence
    assert ns.missing == f"{reason}: no read at the fault line to test for a guard", ns.missing
    assert pba.evidence == pba.missing == _p3_pba_refusal(reason), pba.evidence
    for text in (ns.evidence, ns.missing, pba.evidence, pba.missing):
        assert "fx/Svc.java:40" in text and "45" in text, text
        assert "fx/Svc.java:45" not in text and P3_PASS_SHAPE not in text, text


def test_p3_two_states_with_the_pin_on_neither_takes_no_raced_field(tmp_path):
    """F3 (−2): reads of kex at 44 and ready at 45, pin 40 — no publication counted, null-sink refused too."""
    class _Context:
        root = tmp_path
    _probe_p3_two_states_pin_matching_neither(facts_mod, _Context)
    ns = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)], 40)["null-sink"]
    assert ns.passed is False and ns.evidence == f"{_p3_reason(40, '44, 45')}, so no guard scan ran", ns.evidence


def test_p3_two_states_with_the_pin_on_the_second_pass_byte_identical(tmp_path):
    """F4 (control): the same two reads, pin 45 — both pass exactly as before the fix."""
    got = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)], 45)
    assert got["publish-before-assign"].passed is True, got["publish-before-assign"].missing
    assert got["publish-before-assign"].evidence == (
        "kex is written in publish at line 11, before the listener registration at line 12, and sink on the path to "
        "sink reads it before it reaches the fault line"), got["publish-before-assign"].evidence
    assert got["null-sink"].passed is True
    assert got["null-sink"].evidence == ("sink reads ready at fx/Svc.java:45 with no null test of it between line 38 "
                                         "and the use"), got["null-sink"].evidence


def test_p3_no_pin_refuses_naming_the_reads(tmp_path):
    """F5 (−, unpinned): no pin is not a licence to choose — both refuse."""
    got = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)], None)
    reason = _p3_reason(None, "44, 45")
    assert got["null-sink"].passed is False and got["null-sink"].evidence == f"{reason}, so no guard scan ran"
    assert got["publish-before-assign"].passed is False
    assert got["publish-before-assign"].evidence == _p3_pba_refusal(reason), got["publish-before-assign"].evidence


def test_p3_the_read_line_list_carries_its_count(tmp_path):
    """F6 (counter): eight read lines, six listed, the rest counted — the cap is never silent."""
    got = _p3_answer(facts_mod, tmp_path, [_p3_read("fx.Svc.kex", n) for n in range(41, 49)], 60)["null-sink"]
    assert got.passed is False, got.evidence
    assert got.evidence == f"{_p3_reason(60, '41, 42, 43, 44, 45, 46 and 2 more')}, so no guard scan ran", got.evidence


def test_p3_a_sink_with_no_read_keeps_its_null_sink_refusal(tmp_path):
    """F7 (control): no read at all — null-sink byte-identical; publish-before-assign refuses with the fold-in."""
    got = _p3_answer(facts_mod, tmp_path, [], 40)
    assert got["null-sink"].passed is False
    assert got["null-sink"].evidence == "sink reads no field in the facts", got["null-sink"].evidence
    assert got["null-sink"].missing == "no guarded read to test", got["null-sink"].missing
    assert got["publish-before-assign"].passed is False
    assert got["publish-before-assign"].evidence == _p3_pba_refusal("sink reads no field in the facts")


def test_p3_no_sink_read_with_a_reading_helper_refuses_publish_before_assign(tmp_path):
    """F7b (fold-in bite): the sink reads nothing, a helper reads kex — publish-before-assign passed before the fix."""
    class _Context:
        root = tmp_path
    _probe_p3_no_sink_read_with_a_reading_helper(facts_mod, _Context)
    ns = _p3_answer(facts_mod, tmp_path, [], 40, helper=True)["null-sink"]
    assert ns.passed is False and ns.evidence == "sink reads no field in the facts", ns.evidence


# -- P4 fixtures (the table, the probes and the four mutation rows sit above ``FACT_MUTATIONS``) -----------------
class _P4Context:
    def __init__(self, root: Path):
        self.root = root


def test_p4_a_publication_two_calls_down_passes_byte_identical(tmp_path):
    """G1 (+): the chain a1 -> a2, a2 writes kex — placed, and the pass sentence unchanged."""
    got = _p4_answer(facts_mod, tmp_path, _p4_functions(2)[0])
    assert got.passed is True, got.missing
    assert got.evidence == f"kex is written in a2, which publish reaches through a1 at line 11, {P4_PASS_TAIL}"


def test_p4_a_publication_three_calls_down_names_the_bound(tmp_path):
    """G2 (−): a3 writes kex three calls down — the bound and a2's call to a3 named, never "the only write"."""
    _probe_p4_three_calls_down_names_the_bound(facts_mod, _P4Context(tmp_path))


def test_p4_a_placed_body_two_calls_deep_passes_byte_identical(tmp_path):
    """G3 (+, unit): a placed body is its own depth-2 unit, so a2 inside it is placed and the pass is unchanged."""
    functions, rows = _p4_functions(2, placed=True)
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is True, got.missing
    assert got.evidence == ("kex is written in a2, which publish reaches through run at line 11, with the body at "
                            f"line 11 placed at Svc.run line 11, {P4_PASS_TAIL}")


def test_p4_a_placed_body_past_its_own_unit_is_named(tmp_path):
    """G4 (−2, unit): the placed body's chain is three deep — the cut is named, inside the body that holds it."""
    _probe_p4_a_placed_unit_names_its_own_bound(facts_mod, _P4Context(tmp_path))


def test_p4_a_placed_body_at_the_bound_is_listed_itself(tmp_path):
    """G5: a2, at the bound, hands a placed body to run() — that body's unit was never entered, so it is listed."""
    functions, _ = _p4_functions(2, write=False)
    body = "fx.Svc.a2$lambda@55:9"
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.a2"]["calls"] = [
        {"line": 55, "targets": ["fx.Svc.run"], "text": "run(() -> { kex = k; })", "status": "proj"},
        {"line": 55, "targets": [body], "text": "lambda", "status": "arg"}]
    functions[body] = _p4_fn(55, writes=[55])
    rows = [{"function": "fx.Svc.a2", "line": 55, "body": body, "carrier": "fx.Svc.run", "carrier_line": 55}]
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == (P4_DEEP_REFUSAL + "the body at line 55, handed over by a2 at line 55; a2's call to run at "
                           "line 55"), got.missing


def test_p4_a_reentry_at_an_earlier_line_is_named(tmp_path):
    """G6 (−, re-entry): a3 is reached at 13; the cut a2 -> a3 would re-enter it at 11 — named, and qualified."""
    _probe_p4_a_reentry_at_an_earlier_line_is_cut(facts_mod, _P4Context(tmp_path))


def test_p4_a_callee_reached_at_the_same_line_is_not_cut_and_passes(tmp_path):
    """G6b (control): publish also calls a3 at 11, beside a1 — reached at 11, nothing cut, the pass unchanged."""
    functions, _ = _p4_functions(3)
    functions["fx.Svc.publish"]["calls"].insert(1, _p4_call(11, "fx.Svc.a3"))
    got = _p4_answer(facts_mod, tmp_path, functions)
    assert got.passed is True, got.missing
    assert got.evidence == f"kex is written in a3, which publish calls at line 11, {P4_PASS_TAIL}"


def test_p4_a_callee_reached_at_the_same_line_keeps_its_refusal(tmp_path):
    """G6c (control): G6b with no write — a refusal with nothing cut, byte-identical to before P4."""
    functions, _ = _p4_functions(3, write=False)
    functions["fx.Svc.publish"]["calls"].insert(1, _p4_call(11, "fx.Svc.a3"))
    got = _p4_answer(facts_mod, tmp_path, functions)
    assert got.passed is False, got.evidence
    assert got.missing == P4_TODAY_ONLY_WRITE, got.missing


def test_p4_the_calls_past_the_bound_carry_their_count(tmp_path):
    """G7 (counter): a2 makes eight calls past the bound — six listed, the rest counted."""
    functions, _ = _p4_functions(2, write=False)
    for i in range(8):
        functions[f"fx.Svc.d{i}"] = _p4_fn(30 + i)
        functions["fx.Svc.a2"]["calls"].append(_p4_call(55 + i, f"fx.Svc.d{i}"))
    got = _p4_answer(facts_mod, tmp_path, functions)
    assert got.passed is False, got.evidence
    listed = "; ".join(f"a2's call to d{i} at line {55 + i}" for i in range(6))
    assert got.missing == f"{P4_DEEP_REFUSAL}{listed} and 2 more", got.missing


def test_p4_a_plain_call_to_a_method_reference_writer_is_named(tmp_path):
    """G8 (−, method reference): the writer the registration installs, called plainly three calls down — named."""
    _probe_p4_a_plain_call_to_the_installed_writer_is_cut(facts_mod, _P4Context(tmp_path))


def test_p4_a_plain_call_to_a_method_reference_writer_two_down_passes(tmp_path):
    """G8b (control): the same call made by a1, two calls down — followed by the walk, and the pass is unchanged."""
    got = _p4_answer(facts_mod, tmp_path, _p4_method_reference_table(depth=2))
    assert got.passed is True, got.missing
    assert got.evidence == f"kex is written in assign, which publish reaches through a1 at line 11, {P4_PASS_TAIL}"


def test_p4_the_raced_field_written_before_is_qualified(tmp_path):
    """G9 (−): publish writes the raced field before the registration, and kex is three down — "the one state"."""
    _probe_p4_the_raced_field_before_is_qualified(facts_mod, _P4Context(tmp_path))


def test_p4_no_placed_write_is_read_to_the_bound(tmp_path):
    """G10 (−): no write placed, kex three down — "read two calls deep", and the "nothing" qualified."""
    _probe_p4_no_placed_write_is_read_to_the_bound(facts_mod, _P4Context(tmp_path))


def test_p4_a_write_on_the_registration_line_is_qualified(tmp_path):
    """G11 (−): the only placed write is on the registration's own line, and the chain is cut — qualified."""
    _probe_p4_on_the_registration_line_is_qualified(facts_mod, _P4Context(tmp_path))


def test_p4_writes_after_or_on_the_registration_line_are_qualified(tmp_path):
    """G12 (−): a write on the registration's line and the callback's after it, with a cut — qualified."""
    _probe_p4_after_or_on_the_line_is_qualified(facts_mod, _P4Context(tmp_path))


# -- R-06 fixtures (the tables, the probe and the mutation row sit above ``FACT_MUTATIONS``) ---------------------
@pytest.mark.parametrize("order", R06_ORDERS)
def test_r06_probe_e_reaches_the_write_in_both_orders(order):
    """G1 (probe E): Wr is two calls below B by the row to Y, so it is in the depth-2 region whichever row comes first."""
    functions = _r06_probe_e(order)
    assert facts_mod._region("fx.Pub.B", functions, depth=2, bound=[]) == {"fx.Pub.B", "fx.Pub.C", "fx.Pub.Y", "fx.Pub.Wr"}
    assert facts_mod._writes_inside(["fx.Pub.B"], functions, bound=[]) == {"fx.Pub.state"}


def _r06_reference_region(fn: str, functions: dict, depth: int) -> set[str]:
    """Every function within ``depth`` calls of ``fn`` by its shortest path: a breadth-first reading, row order free."""
    level, out = {fn} & set(functions), set()
    for _ in range(depth + 1):
        out |= level
        level = {t for f in level for c in functions[f].get("calls", []) for t in c.get("targets") or []
                 if t in functions} - out
    return out


def test_r06_the_region_is_the_same_under_every_row_order():
    """G2 (order independence): a diamond with a back edge, every permutation of every function's rows, depths 1-4 —
    the region always equals the shortest-path reading."""
    import itertools

    graph = {"B": ["Y", "C", "D"], "C": ["Y"], "D": ["C", "B"], "Y": ["W"], "W": ["Z"], "Z": []}
    names = sorted(graph)
    for perms in itertools.product(*(itertools.permutations(graph[n]) for n in names)):
        functions = {f"fx.G.{n}": {"calls": [{"line": 1, "targets": [f"fx.G.{t}"]} for t in rows]}
                     for n, rows in zip(names, perms)}
        for depth in (1, 2, 3, 4):
            want = _r06_reference_region("fx.G.B", functions, depth)
            assert facts_mod._region("fx.G.B", functions, depth=depth, bound=[]) == want, (perms, depth)


@pytest.mark.parametrize("order", R06_ORDERS)
def test_r06_the_reader_side_finds_the_read_in_both_orders(order, tmp_path):
    """G3 (+, the reader side): r reads kex two calls below h, so the pass holds whichever row comes first."""
    got = _r06_answers(facts_mod, tmp_path, _r06_reader_table(order))["publish-before-assign"]
    assert got.passed is True, got.missing
    assert got.evidence == ("kex is written in publish at line 11, before the listener registration at line 12, and r "
                            "on the path to sink reads it before it reaches the fault line")


def test_r06_the_first_registration_is_the_listener_in_both_orders(tmp_path):
    """G4 (−, the fail-open): the registration at 12 reaches assign; kex at 13 is after it, in both row orders."""
    _probe_r06_the_first_registration_is_found_in_both_orders(facts_mod, _P4Context(tmp_path))


@pytest.mark.parametrize("order", R06_ORDERS)
def test_r06_the_callback_writes_are_read_in_both_orders(order, tmp_path):
    """G5 (−, the callback's writes): assign's write of ready is named after the registration in both orders."""
    got = _r06_answers(facts_mod, tmp_path, _r06_callback_table(order))["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION, got.missing


@pytest.mark.parametrize("order", R06_ORDERS)
def test_r06_a_handed_body_write_is_named_in_both_orders(order, tmp_path):
    """G6 (−, a handed body): task's write of kex, two calls down, is named in the hand-off clause in both orders."""
    handoffs = (lambda name: [{"targets": ["fx.Svc.task"], "api": "execute", "executor": "fx.Exec", "line": 11}]
                if name == "fx.Svc.publish" else [])
    got = _r06_answers(facts_mod, tmp_path, _r06_handed_table(order), handoffs)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == (
        "nothing is published before the registration at line 12: the only write these facts place is ready, in "
        "assign, the callback its registration at line 12 installs, and ready is the field the fault line reads, so "
        "its assignment is the window itself; and nothing here places the write of a body handed to execute on Exec "
        "at line 11: it writes kex, and these facts record the hand-off, so the body is deferred — it runs in another "
        "context after the call returns, not on the spot in the publisher's own body"), got.missing


@pytest.mark.parametrize("order", R06_ORDERS)
def test_r06_the_close_call_is_found_in_both_orders(order):
    """G7 (the close calls): cl's close is two calls below the handler, so it is the candidate in both orders."""
    assert facts_mod._close_call("fx.H.exceptionCaught", _r06_close_table(order), bound=[]) == (
        "fx.H.exceptionCaught", "fx.H.cl", 10, "session.close(true)")


def test_r06_a_cycle_ends_and_keeps_the_shallowest_reach():
    """G8 (termination): a cycle a -> b -> a with a shortcut; the walk ends, and c is in at its shallow depth."""
    functions = {"fx.K.a": {"calls": [{"line": 1, "targets": ["fx.K.b"]}, {"line": 2, "targets": ["fx.K.c"]}]},
                 "fx.K.b": {"calls": [{"line": 3, "targets": ["fx.K.a"]}, {"line": 4, "targets": ["fx.K.c"]}]},
                 "fx.K.c": {"calls": [{"line": 5, "targets": ["fx.K.d"]}]},
                 "fx.K.d": {"calls": [{"line": 6, "targets": ["fx.K.a"]}]}}
    assert facts_mod._region("fx.K.a", functions, depth=2, bound=[]) == {"fx.K.a", "fx.K.b", "fx.K.c", "fx.K.d"}
    assert facts_mod._region("fx.K.a", functions, depth=1, bound=[]) == {"fx.K.a", "fx.K.b", "fx.K.c"}


def test_r06_a_target_without_an_entry_is_left_out():
    """G9 (the index gap): a target the table has no entry for is not in the region, and is not walked."""
    _probe_r06_a_target_without_an_entry_is_left_out(facts_mod, None)


# -- Amendment A fixtures (the tables, the probes and the mutation rows sit above ``FACT_MUTATIONS``) -------------
def _ama_reference_cut(publisher: str, reached: dict, functions: dict, registration_bodies, placed: dict) -> list:
    """The verdict walk's cut as 0.8.0 read it before Amendment A: recomputed after the walk from what it reached.
    Kept here only as the reference the walk's own record is held to."""
    def line(n):
        return n if n is not None else 0

    return sorted({(name, line(c.get("line")), t)
                   for name in reached if name != publisher
                   for c in functions[name].get("calls", [])
                   if c.get("targets")
                   for t in c["targets"]
                   if t in functions
                   and (c.get("status") != "arg" or (t not in registration_bodies
                                                     and (name, c.get("line"), t) in placed))
                   and (t not in reached or reached[name][0] < reached[t][0])})


def _ama_random_table(rng) -> tuple[dict, dict, frozenset]:
    names = [f"fx.G.f{i}" for i in range(rng.randint(2, 7))]
    functions, placed = {}, {}
    for name in names:
        calls = []
        for _ in range(rng.randint(0, 3)):
            t, ln, status = rng.choice(names + ["fx.G.gone"]), rng.choice([None, 1, 2, 3, 5, 8]), \
                rng.choice(["proj", "proj", "arg"])
            calls.append({"line": ln, "targets": [t], "status": status, "text": "x()"})
            if status == "arg" and rng.random() < 0.6:
                placed[(name, ln, t)] = {"carrier": rng.choice(names), "carrier_line": rng.choice([None, 1, 4, 9])}
        functions[name] = {"line": rng.choice([None, 1, 2]), "calls": calls}
    return functions, placed, frozenset(rng.sample(names, rng.randint(0, 1)))


def test_ama_the_walks_own_record_is_the_cut_the_old_reading_found():
    """Byte identity at the source: on 3000 constructed tables (cycles, re-entries, placed and unplaced bodies, rows
    with no line, a body the registration installs), the calls the verdict walk records where it stops are the calls
    the old after-the-walk reading listed, each with the placement path the walk holds for its caller."""
    import random

    rng = random.Random(80)
    for _ in range(3000):
        functions, placed, installed = _ama_random_table(rng)
        cut: list = []
        reached, paths = facts_mod._region_calls("fx.G.f0", functions, depth=2, placed=placed,
                                                 registration_bodies=installed, bound=cut)
        got = facts_mod._past_the_bound(cut)
        assert [(f, ln, t) for f, ln, t, _arg, _p in got] == _ama_reference_cut(
            "fx.G.f0", reached, functions, installed, placed), (functions, placed, installed)
        assert all(path == paths[f] for f, _ln, _t, _arg, path in got), (functions, placed)


def test_ama_a_plain_call_to_a_body_placed_elsewhere_is_a_call(tmp_path):
    """A1 (−): a2's plain call to helper, a body another function hands over, is a2's call to helper — not "the body
    helper, handed over by a2"."""
    _probe_ama_a_plain_call_is_not_handed_over(facts_mod, _P4Context(tmp_path))


def test_ama_a_body_handed_over_at_the_bound_is_still_handed_over(tmp_path):
    """A1 (control): a2 hands helper to run itself, placed there — still "handed over by a2", byte-identical."""
    functions, _ = _p4_functions(2, write=False)
    functions["fx.Svc.helper"] = _p4_fn(40, writes=[41])
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.a2"]["calls"] = [
        {"line": 55, "targets": ["fx.Svc.run"], "text": "run(this::helper)", "status": "proj"},
        {"line": 55, "targets": ["fx.Svc.helper"], "text": "this::helper", "status": "arg"}]
    rows = [{"function": "fx.Svc.a2", "line": 55, "body": "fx.Svc.helper", "carrier": "fx.Svc.run",
             "carrier_line": 55}]
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == (AMA_BOUND_HEAD + "the body helper, handed over by a2 at line 55; a2's call to run at "
                           "line 55"), got.missing


def test_ama_the_reader_side_names_the_calls_past_its_bound(tmp_path):
    """Reader side (−): r reads kex three calls below h — past the bound, so the refusal names z's call to r."""
    _probe_ama_the_reader_side_names_its_cut(facts_mod, _P4Context(tmp_path))


def test_ama_a_read_two_calls_below_passes_byte_identical(tmp_path):
    """Reader side (+, control): the read two calls below h is within the bound — the pass sentence unchanged."""
    got = _r06_answers(facts_mod, tmp_path, _ama_reader_chain(2))["publish-before-assign"]
    assert got.passed is True, got.missing
    assert got.evidence == ("kex is written in publish at line 11, before the listener registration at line 12, and z "
                            "on the path to sink reads it before it reaches the fault line")


def test_ama_a_reader_refusal_with_nothing_cut_is_byte_identical(tmp_path):
    """Reader side (control): the sink's helper reads nothing and calls nothing — the refusal, with no clause."""
    functions = _p3_functions([_p3_read("fx.Svc.ready", 45)], helper=True)
    functions["fx.Svc.helper"]["accesses"] = []
    got = _r06_answers(facts_mod, tmp_path, functions)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == AMA_READER_REFUSAL, got.missing


def test_ama_a_call_another_reader_walk_read_is_not_listed(tmp_path):
    """Reader side (−, F2): r is read through the sink's own call at 40, so only z's call to q is past the bound."""
    _probe_ama_a_call_another_reader_walk_read_is_not_listed(facts_mod, _P4Context(tmp_path))


def test_ama_the_region_marks_a_body_handed_over_past_its_bound():
    """``_region``'s flag: c, at the bound, hands a lambda over and calls d — the body form, and the call form."""
    _probe_ama_the_region_marks_a_handed_body(facts_mod, None)


def test_ama_the_cut_is_listed_once_sorted_and_without_what_was_read():
    """The list: a call recorded twice is listed once; line ``None`` reads as 0; a call into a function another walk
    read is dropped; the list is sorted."""
    cut = [("fx.M.b", None, "fx.M.c", False, ()), ("fx.M.b", 0, "fx.M.c", False, ()),
           ("fx.M.a", 4, "fx.M.r", False, ()), ("fx.M.a", 2, "fx.M.z", True, ())]
    assert facts_mod._past_the_bound(cut, {"fx.M.r"}) == [
        ("fx.M.a", 2, "fx.M.z", True, ()), ("fx.M.b", 0, "fx.M.c", False, ())]
    assert facts_mod._past_the_bound(cut) == [
        ("fx.M.a", 2, "fx.M.z", True, ()), ("fx.M.a", 4, "fx.M.r", False, ()), ("fx.M.b", 0, "fx.M.c", False, ())]


def test_ama_the_region_records_its_cut_and_a_shallower_reentry_cuts_nothing():
    """``_region``'s record: B -> C -> Y and B -> Y; Y is met at the bound by C and walked from B — the stale stop at
    Y adds nothing, and the cut is Wr's call to X, in both row orders."""
    for order in R06_ORDERS:
        functions = _r06_probe_e(order)
        functions["fx.Pub.Wr"]["calls"] = [_r06_call("fx.Pub.X", 9)]
        functions["fx.Pub.X"] = _r06_fn(10)
        cut: list = []
        assert facts_mod._region("fx.Pub.B", functions, depth=2, bound=cut) == {
            "fx.Pub.B", "fx.Pub.C", "fx.Pub.Y", "fx.Pub.Wr"}
        assert cut == [("fx.Pub.Wr", 9, "fx.Pub.X", False, ())], (order, cut)


def test_ama_a_publisher_back_at_the_bound_adds_no_row():
    """A publisher a cycle brings back to the bound adds no row: the old reading skipped its rows, and so does this."""
    _probe_ama_a_publisher_back_at_the_bound_cuts_nothing(facts_mod, None)


def test_t4_a_body_past_a_carrier_is_named_in_both_orders():
    """(b): Z, reached through the placed P and through T, hands B off; it is named in both row orders."""
    _probe_t4_a_body_past_a_carrier_is_named_in_both_orders(facts_mod, None)


def test_t4_a_body_written_past_its_bound_is_named():
    """(a): a body whose write lies past its bound is named, with the call past it; one that writes nothing is not."""
    _probe_t4_a_body_written_past_its_bound_is_named(facts_mod, None)


def test_t4_a_handed_off_body_written_past_its_bound_is_named():
    """(a), the hand-off source: the same, for a body handed to an executor."""
    _probe_t4_a_handed_off_body_written_past_its_bound_is_named(facts_mod, None)


def test_t4_every_handing_of_one_body_is_named():
    """(c): one body handed twice is two handings, from either source."""
    _probe_t4_every_handing_of_one_body_is_named(facts_mod, None)


def test_t4_the_registration_body_handed_elsewhere_is_named():
    """(c): the registration's own row is not named; the same body handed to another call is."""
    _probe_t4_the_registration_body_handed_elsewhere_is_named(facts_mod, None)


def test_t4_one_handing_recorded_twice_is_named_once():
    """A hand-off record and an argument row for one handing are one entry, deferred."""
    _probe_t4_one_handing_recorded_twice_is_named_once(facts_mod, None)


def test_t4_one_call_past_the_bound_reads_the_same_in_any_order():
    """(d): the merge of one call's rows does not depend on their order."""
    _probe_t4_one_call_past_the_bound_reads_the_same_in_any_order(facts_mod, None)


def test_t4_every_row_order_names_the_same_handings():
    """Every permutation of the units of 400 constructed tables, against the reference."""
    _probe_t4_every_row_order_names_the_same_handings(facts_mod, None, tables=400)


def test_t4_the_clause_names_a_body_written_past_its_bound_through_from_inputs(tmp_path):
    """(a), end to end: G5's table, and the publisher also hands a body to ``o.ifPresent`` at 10, before the
    registration at 12. The body's write is past its bound, so the refusal names it rather than leaving it out."""
    functions = _r06_callback_table(R06_ORDERS[0])
    body = "fx.Svc.publish$lambda@10:20"
    functions["fx.Svc.publish"]["calls"] = [
        {"line": 10, "targets": [body], "status": "arg", "text": "lambda"},
        {"line": 10, "targets": [], "status": "ext", "text": "o.ifPresent(x -> a())"},
        *functions["fx.Svc.publish"]["calls"]]
    functions[body] = _r06_fn(10, [_r06_call("fx.Svc.a", 10)])
    functions["fx.Svc.a"] = _r06_fn(50, [_r06_call("fx.Svc.b", 51)])
    functions["fx.Svc.b"] = _r06_fn(52, [_r06_call("fx.Svc.d", 53)])
    functions["fx.Svc.d"] = _r06_fn(54, accesses=[{"line": 55, "rw": "write", "state": "fx.Svc.kex"}])
    got = _r06_answers(facts_mod, tmp_path, functions)["publish-before-assign"]
    assert got.passed is False, got.evidence
    assert got.missing == R06_FIRST_REGISTRATION + (
        "; and nothing here places any write of a body handed to 'o.ifPresent(x -> a())' at line 10: it writes no "
        "state within two calls of it, and these facts read it no further (past that bound: b's call to d at line "
        "53), and these facts record no hand-off for that call, so nothing here says whether that body runs on the "
        "spot, before the registration, or in whatever runs it later"), got.missing


def test_t4_hand_offs_come_first_in_a_function():
    """Hand-offs before argument rows within a function, the old walk's order, so named clauses keep their bytes."""
    _probe_t4_hand_offs_come_first_in_a_function(facts_mod, None)


def _t4_lost_reach_table() -> tuple[dict, list]:
    """publish hands b1 over at 11, placed at run, and calls b1 plainly at 10; b1 calls b0, b0 calls b2, and b2 hands
    a writing body to ``o.ifPresent`` at 56. The verdict walk keeps b1 at its earliest line, 10, one call down, and
    re-enters a function only at an earlier line, so b0 is at the bound and b2 is not in the region."""
    functions = _p3_functions([_p3_read("fx.Svc.kex", 44), _p3_read("fx.Svc.ready", 45)])
    functions["fx.Svc.publish"]["accesses"] = []
    body = "fx.Svc.b2$lambda@56:20"
    functions["fx.Svc.publish"]["calls"][:0] = [
        {"line": 11, "targets": ["fx.Svc.b1"], "text": "this::b1", "status": "arg"},
        {"line": 11, "targets": ["fx.Svc.run"], "text": "run(this::b1)", "status": "proj"},
        _p4_call(10, "fx.Svc.b1")]
    functions["fx.Svc.run"] = _p4_fn(58)
    functions["fx.Svc.b1"] = _p4_fn(50, [_p4_call(51, "fx.Svc.b0")])
    functions["fx.Svc.b0"] = _p4_fn(52, [_p4_call(53, "fx.Svc.b2")])
    functions["fx.Svc.b2"] = _p4_fn(54, [{"line": 56, "targets": [body], "text": "lambda", "status": "arg"},
                                         {"line": 56, "targets": [], "text": "o.ifPresent(x -> w())", "status": "ext"}])
    functions[body] = _p4_fn(56, [], [57])
    return functions, [{"function": "fx.Svc.publish", "line": 11, "body": "fx.Svc.b1", "carrier": "fx.Svc.run",
                        "carrier_line": 11}]


def test_r08_a_handing_behind_an_earlier_deeper_reach_is_named(tmp_path):
    """G6: a handing in a function the verdict region reaches by the shallower restart is now named in the handed
    clause, while b0's call to b2 stays named past the bound."""
    _probe_r08_the_lost_handing_is_named(facts_mod, _P4Context(tmp_path))


def test_t4_a_placed_registration_body_is_named(tmp_path):
    """The registration's own body, handed to run(r) at 10 and placed there, is named: the verdict walk does not count
    a placed body that is the registration's."""
    functions, rows = _t4_placed_registration_body_table()
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is False, got.evidence
    assert got.missing == T4_PLACED_REGISTRATION_BODY, got.missing


def test_r07_the_raced_field_beside_another_is_not_the_only_state(tmp_path):
    """kex and ready written before the registration, kex read by nothing: kex is named, ready is not 'the only'."""
    _probe_r07_the_raced_field_beside_another_is_not_the_only_state(facts_mod, _P4Context(tmp_path))


def test_r07_the_raced_field_beside_another_is_not_the_one_state(tmp_path):
    """The same two writes with a cut: kex is named, with the bound, and ready is not 'the one state'."""
    _probe_r07_the_raced_field_beside_another_is_not_the_one_state(facts_mod, _P4Context(tmp_path))


def test_r07_the_raced_field_alone_is_the_only_state(tmp_path):
    """Only ready written before the registration: 'the only state' is true, and kept byte for byte."""
    _probe_r07_the_raced_field_alone_is_the_only_state(facts_mod, _P4Context(tmp_path))


def test_r07_the_raced_field_before_and_another_after_is_the_only_state(tmp_path):
    """ready at 11 and kex at 13, after the registration at 12: ready is the only state written before, and the
    sentence says so byte for byte; a later write of another state does not make it false."""
    got = _p4_answer(facts_mod, tmp_path, _r07_uncut_table((R07_READY, 11), (R07_KEX, 13)))
    assert got.passed is False, got.evidence
    assert got.missing == R07_ONLY_READY, got.missing


def test_r07_a_state_written_in_a_called_function_is_named(tmp_path):
    """ready by publish at 11, kex by a1, which publish calls at 11: kex is named, and ready is not 'the only'."""
    _probe_r07_a_state_written_in_a_called_function_is_named(facts_mod, _P4Context(tmp_path))


def test_r07_a_state_written_in_a_called_function_is_named_with_the_bound(tmp_path):
    """The same shape with a cut: kex is named with the bound, and ready is not 'the one state'."""
    _probe_r07_a_state_written_in_a_called_function_is_named_with_the_bound(facts_mod, _P4Context(tmp_path))


def test_r07_the_fall_through_keeps_the_reader_cut_clause(tmp_path):
    """ready and kex written before the registration, kex read only past the reader side's bound: the refusal now
    reached names kex and appends the reader-cut clause, naming z's call to r; with kex written by publish itself and
    with kex written by a1, which publish calls at 11, the sentence is the same, byte for byte."""
    own = _ama_reader_chain(3)
    own["fx.Svc.publish"]["accesses"].append(_r07_write(R07_READY, 11))
    called = _r07_called_writer(_ama_reader_chain(3), 31)
    called["fx.Svc.publish"]["accesses"] = [_r07_write(R07_READY, 11)]
    for functions in (own, called):
        got = _r06_answers(facts_mod, tmp_path, functions)["publish-before-assign"]
        assert got.passed is False, got.evidence
        assert got.missing == R07_KEX_UNREAD + AMA_READER_CLAUSE + "z's call to r at line 57", got.missing


def test_r07_the_raced_field_before_and_another_after_is_the_one_state(tmp_path):
    """G4's twin with a cut: Amendment A's G9 table, with kex also written by publish at 13, after the registration at
    12. ready is the one state written before it within the bound, and the sentence says so byte for byte, the bound
    clause kept; a later write of another state does not make it false."""
    functions = _p4_raced_before_table()
    functions["fx.Svc.publish"]["accesses"].append(_r07_write(R07_KEX, 13))
    functions["fx.Svc.sink"]["accesses"] = [_p3_read(R07_READY, 45)]
    got = _p4_answer(facts_mod, tmp_path, functions)
    assert got.passed is False, got.evidence
    assert got.missing == (
        "the one state written before the registration within two calls of publish is ready, the field the fault line "
        f"reads: the assignment is the window itself, not a state published before it; and {P4_BOUND}a2's call to a3 "
        "at line 55"), got.missing


# -- R-08a tests: the fixtures, the controls, and the probes the rows above replay ----------------------------------

@pytest.mark.parametrize("order", R08_ORDERS)
def test_r08_a_placed_restart_is_walked_in_both_orders(order, tmp_path):
    """G1: the placed restart at 11 is walked though the plain call at 10 met the same function first."""
    functions, rows = _r08_g1_table(order)
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is True, got.missing
    assert got.evidence == R08_G1_PASS, got.evidence


@pytest.mark.parametrize("order", R08_ORDERS)
def test_r08_a_call_below_a_restart_is_walked_in_both_orders(order, tmp_path):
    """G2: a call below a restart is walked in both orders, so the verdict no longer moves with row order."""
    functions, rows = _r08_g2_table(order)
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is True, got.missing
    assert got.evidence == ("kex is written in w, which publish reaches through run at line 11, with the body p "
                            f"placed at Svc.run line 11, {R08_PASS_TAIL}"), got.evidence


@pytest.mark.parametrize("order", R08_ORDERS)
def test_r08_the_earlier_deeper_reach_dates_the_write(order, tmp_path):
    """G3 (control): the later restart at 13 does not move the write dated by the plain call at 10."""
    functions, rows = _r08_g3_table(order)
    got = _p4_answer(facts_mod, tmp_path, functions, rows)
    assert got.passed is True, got.missing
    assert got.evidence == f"kex is written in w, which publish reaches through m at line 10, {R08_PASS_TAIL}", \
        got.evidence


@pytest.mark.parametrize("order", R08_ORDERS)
def test_r08_a_cycle_ends(order, tmp_path):
    """G4 (control): the cycle m <-> n ends, and w is reached through n at line 11."""
    got = _r06_answers(facts_mod, tmp_path, _r08_g4_table(order))["publish-before-assign"]
    assert got.passed is True, got.missing
    assert got.evidence == f"kex is written in w, which publish reaches through n at line 11, {R08_PASS_TAIL}", \
        got.evidence


def test_r08_the_region_matches_the_no_pruning_reference():
    """G5: on tail 4's random tables, every row order's region and lines equal the no-pruning walk."""
    _probe_r08_the_region_matches_the_no_pruning_reference(facts_mod, _P4Context(Path(".")))


def test_r08_an_unpaired_registration_dates_the_publication(tmp_path):
    """G7: the registration at 9 is paired with no argument, so the publication is not before it."""
    _probe_r08_an_unpaired_registration_dates_the_publication(facts_mod, _P4Context(tmp_path))


def test_r08_a_shared_line_registration_dates_the_publication(tmp_path):
    """G8: the registration at 9 shares its line and is paired by row order alone, so it is not known."""
    _probe_r08_a_shared_line_registration_dates_the_publication(facts_mod, _P4Context(tmp_path))


def test_r08_a_paired_registration_stays_undecided(tmp_path):
    """G9 (controls): a correctly paired registration reads R-08b's undecided sentence, unchanged."""
    _probe_r08_a_paired_registration_stays_undecided(facts_mod, _P4Context(tmp_path))


def test_r08_the_cut_keeps_the_dated_stop(tmp_path):
    """G10: the stop dated by the placed body at line 9 is the one the cut reads, in both orders."""
    _probe_r08_the_cut_keeps_the_dated_stop(facts_mod, _P4Context(tmp_path))


def test_r08_a_method_reference_is_held_by_its_text(tmp_path):
    """G11: a registration's own method reference or anonymous class is held, so it is decided as today."""
    _probe_r08_a_method_reference_is_held_by_its_text(facts_mod, _P4Context(tmp_path))


def test_r08_an_inner_calls_argument_is_not_held(tmp_path):
    """G12: this::work sits inside submit(this::work), so the registration is not known."""
    _probe_r08_an_inner_calls_argument_is_not_held(facts_mod, _P4Context(tmp_path))


def test_r08_a_project_handle_is_not_a_registration(tmp_path):
    """G13: the project's own handle is read as a call, not as an unpaired registration."""
    _probe_r08_a_project_handle_is_not_a_registration(facts_mod, _P4Context(tmp_path))


def test_r08_a_text_that_names_two_places_is_not_held(tmp_path):
    """G14: a text that names two places is not held, in both orders of G1's rows."""
    _probe_r08_a_text_that_names_two_places_is_not_held(facts_mod, _P4Context(tmp_path))


def test_r08_every_row_order_of_a_layout_refuses(tmp_path):
    """G15: every one of the 120 orders of line 9's five rows refuses, in every layout."""
    _probe_r08_every_row_order_of_a_layout_refuses(facts_mod, _P4Context(tmp_path))


def test_r08_a_name_that_ends_another_is_not_held(tmp_path):
    """G16: Foo::bar as the end of XFoo::bar is not held, in both orders of G1's rows."""
    _probe_r08_a_name_that_ends_another_is_not_held(facts_mod, _P4Context(tmp_path))


def test_r08_a_line_less_argument_is_not_held(tmp_path):
    """G17: a method-reference argument with no line is not held, so its registration is not known."""
    _probe_r08_a_line_less_argument_is_not_held(facts_mod, _P4Context(tmp_path))


# -- R-08b tests: the fixtures, the controls, and the probes the rows above replay ---------------------------------

def test_r08b_a_registration_past_the_bound_refuses_in_both_orders(tmp_path):
    """assign five calls down the registration at 12, directly under the one at 14, kex at 13: both refuse."""
    _probe_r08b_a_registration_past_the_bound_refuses_in_both_orders(facts_mod, _P4Context(tmp_path))


def test_r08b_a_registration_six_calls_down_refuses_in_both_orders(tmp_path):
    """The same at six calls: the sentence names k3's call to k4, the call past the bound."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(facts_mod, tmp_path / str(i), _r08b_two_registrations(6, order))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        assert got["publish-before-assign"].missing == R08B_PUBLISH_UNDECIDED + "k3's call to k4 at line 28", (
            order, got["publish-before-assign"].missing)
        assert got["async-transport"].missing == R08B_ASYNC_UNDECIDED + "k3's call to k4 at line 28", (
            order, got["async-transport"].missing)


def test_r08b_the_earliest_registration_by_line_is_the_listener(tmp_path):
    """Nothing cut, the registration at 14 listed first: the listener is 12 in both orders."""
    _probe_r08b_the_earliest_registration_by_line_is_the_listener(facts_mod, _P4Context(tmp_path))


def test_r08b_a_publication_on_the_undecided_line_refuses(tmp_path):
    """kex on the undecided registration's own line: not before it, so the refusal names it, in both orders."""
    _probe_r08b_a_publication_on_the_undecided_line_refuses(facts_mod, _P4Context(tmp_path))


def test_r08b_a_pass_names_the_earliest_registration(tmp_path):
    """Nothing cut, assign direct at 12 and at 14, kex at 11, before both: publish-before-assign passes in both orders,
    and its sentence names the registration at 12, the earlier line, whichever row the table lists first. With 14
    listed first the verdict is the one it had, and the sentence now names 12 where it named 14."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(facts_mod, tmp_path / str(i), _r08b_two_registrations(1, order, kex=11))
        assert got["publish-before-assign"].passed is True, (order, got["publish-before-assign"].missing)
        assert got["publish-before-assign"].evidence == (
            "kex is written in publish at line 11, before the listener registration at line 12, and sink on the path "
            "to sink reads it before it reaches the fault line"), (order, got["publish-before-assign"].evidence)


def test_r08b_a_registration_at_the_bound_is_the_listener(tmp_path):
    """Assign four calls down the registration at 12, at the bound and so read: 12 is the listener in both orders,
    as at one call, and nothing is undecided. In order ("first","second") the trailing row is unpaired and the
    sentence is the FM's ruled M2 text (2026-12-29), byte for byte; in ("second","first") it pairs and the
    sentence stays the R-08b text, byte for byte."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(facts_mod, tmp_path / str(i), _r08b_two_registrations(4, order))
        assert got["publish-before-assign"].passed is False, (order, got["publish-before-assign"].evidence)
        if order == ("first", "second"):
            assert got["publish-before-assign"].missing == R09_M2_SENTENCE, got["publish-before-assign"].missing
        else:
            assert got["publish-before-assign"].missing == R09_M2_UNMOVED_SENTENCE, got["publish-before-assign"].missing
        assert got["async-transport"].missing == R06_NO_BLOCKING, (order, got["async-transport"].missing)


def test_r08b_a_publication_before_every_registration_still_passes(tmp_path):
    """Control: kex written at 11, before both registrations, assign five calls down the one at 12: the publication
    precedes every registration, so publish-before-assign passes, byte for byte as before. async-transport refuses,
    because the registration at 12 may be the listener, and publish calls on at 14 after it."""
    for i, order in enumerate(R08B_ORDERS):
        got = _r06_answers(facts_mod, tmp_path / str(i), _r08b_two_registrations(5, order, kex=11))
        assert got["publish-before-assign"].passed is True, (order, got["publish-before-assign"].missing)
        assert got["publish-before-assign"].evidence == (
            "kex is written in publish at line 11, before the listener registration at line 14, and sink on the path "
            "to sink reads it before it reaches the fault line"), got["publish-before-assign"].evidence
        assert got["async-transport"].passed is False, (order, got["async-transport"].evidence)
        assert got["async-transport"].missing == R08B_ASYNC_UNDECIDED + "k3's call to assign at line 28", (
            order, got["async-transport"].missing)


def test_r08b_an_undecided_registration_alone_is_named(tmp_path):
    """The registration at 12 is the only one and reaches assign only five calls down: no listener is found, and both
    refusals say the search went four calls deep and name the registration."""
    functions = _r08b_two_registrations(5, ("first",))
    got = _r06_answers(facts_mod, tmp_path, functions)
    assert got["publish-before-assign"].passed is False
    assert got["publish-before-assign"].missing == (
        "no completion-listener registration for a publication to precede that installs the writer within four calls "
        "of its body; and " + R08B_UNDECIDED + "k3's call to assign at line 28"), got["publish-before-assign"].missing
    assert got["async-transport"].passed is False
    assert got["async-transport"].missing.endswith(
        " within four calls of the body it installs; and " + R08B_UNDECIDED + "k3's call to assign at line 28"), \
        got["async-transport"].missing


def test_r08b_the_earliest_undecided_registration_is_named(tmp_path):
    """Two undecided registrations before the listener, in both table orders: the earlier, 12, is the line the
    publication must precede, and the clause names both."""
    _probe_r08b_the_earliest_undecided_registration_is_named(facts_mod, _P4Context(tmp_path))


def test_r08b_the_no_listener_evidence_names_the_undecided_registration(tmp_path):
    """No listener, the registration at 12 undecided: the evidence carries the clause."""
    _probe_r08b_the_no_listener_evidence_names_the_undecided_registration(facts_mod, _P4Context(tmp_path))


def test_r08b_an_undecided_registration_after_the_listener_changes_nothing(tmp_path):
    """The registration at 14 is the undecided one and 12 installs assign directly: the listener is 12, and the
    publish-before-assign sentence is the FM's ruled M1 text (2026-12-29), byte for byte: the trailing row is
    unpaired, its body read to its bound, and nothing it writes is a write before the window."""
    functions = _r08b_two_registrations(1, ("first",))
    functions["fx.Svc.publish"]["calls"] += [
        {"line": 14, "text": "future.addListener(f -> { later(); })", "status": "ext"},
        {"line": 14, "text": "lambda", "status": "arg", "targets": ["fx.Svc.publish$lambda@14:31"]}]
    functions["fx.Svc.publish$lambda@14:31"] = _r06_fn(14, [])
    _r08b_chain(functions, "fx.Svc.publish$lambda@14:31", ["m0", "m1", "m2", "m3"], "assign", 50)
    got = _r06_answers(facts_mod, tmp_path, functions)
    assert got["publish-before-assign"].missing == R09_M1_SENTENCE, got["publish-before-assign"].missing
    assert got["async-transport"].missing == R06_NO_BLOCKING, got["async-transport"].missing


def test_r08b_the_callback_write_past_the_bound_is_named(tmp_path):
    """kex three calls down the callback: the writes listed after the registration name the bound."""
    _probe_r08b_the_callback_write_past_the_bound_is_named(facts_mod, _P4Context(tmp_path))


def test_r08b_a_callback_write_at_the_bound_is_listed(tmp_path):
    """Control: kex two calls down the callback is listed, and nothing is said of a bound."""
    got = _r06_answers(facts_mod, tmp_path, _r08b_callback_write_table(2))["publish-before-assign"]
    assert got.missing == (
        "publish writes kex in publish at line 13 or in wr, the callback its registration at line 12 installs; writes "
        "ready in assign, the callback its registration at line 12 installs, and ready is the field the fault line "
        "reads, so its assignment is the window itself: every one of those writes is after the registration at line "
        "12, so nothing is published before the window opens"), got.missing


def test_r08b_the_pinned_close_past_the_bound_is_named(tmp_path):
    """The pinned exceptionCaught's close three calls down: the refusal names the bound."""
    _probe_r08b_the_pinned_close_past_the_bound_is_named(facts_mod, _P4Context(tmp_path))


def test_r08b_the_handler_close_past_the_bound_is_named(tmp_path):
    """The handler's close three calls down: abort-path names the bound."""
    _probe_r08b_the_handler_close_past_the_bound_is_named(facts_mod, _P4Context(tmp_path))


def test_r08b_a_close_at_the_bound_is_found(tmp_path):
    """Control: the close two calls down is found by the pin and by the handler read, and the sentences are as
    before: the pin goes on to the entry's callers, and abort-path refuses only on the hand."""
    got = facts_mod._pinned_hand("fx.H.entry", _r08b_close_table(2), "fx.H.exceptionCaught", tmp_path)
    assert got == (None, "no caller of the entry is in the tree, so no caller region can show the throwable leaving")
    fact = _r08b_abort(facts_mod, _r08b_close_table(2))
    assert fact.missing == R08B_NO_HAND, fact.missing


def test_r08b_every_region_read_names_its_cut():
    """``_region`` takes ``bound`` as a required keyword, and so do the three readers built on it."""
    import inspect

    for fn in (facts_mod._region, facts_mod._writes_inside, facts_mod._close_calls, facts_mod._close_call):
        param = inspect.signature(fn).parameters["bound"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty, fn


# -- R-09 tests: the row the pairing finds no call for is named, never dropped -----------------------------------
# F1 is the re-aimed G4 probe (``test_r06_the_first_registration_is_the_listener_in_both_orders``) and F1b the
# re-aimed earliest-listener probe (``test_r08b_the_earliest_registration_by_line_is_the_listener``), each in both
# orders. C1 is the rest of this file, byte-identical: any sentence move outside {F1, F1b, M1, M2} goes red there.


def test_r09_a_trailing_write_is_named_through_the_after_leg(tmp_path):
    """F2: the orphaned row's ``zzz`` is named through the after leg, in both row orders, and refuses."""
    _probe_r09_a_trailing_write_is_named_through_the_after_leg(facts_mod, _P4Context(tmp_path))


def test_r09_a_callee_row_is_named_through_the_unplaced_leg(tmp_path):
    """F3: the callee's trailing row names its write through the unplaced leg, with the callee's name."""
    _probe_r09_a_callee_row_is_named_through_the_unplaced_leg(facts_mod, _P4Context(tmp_path))


def test_r09_a_lineless_row_is_named_without_a_line(tmp_path):
    """F4: the line-less row takes the no-line ``took`` and the unplaced leg, never "line 0"."""
    _probe_r09_a_lineless_row_is_named_without_a_line(facts_mod, _P4Context(tmp_path))


def test_r09_a_row_read_to_its_bound_is_named_with_its_cut(tmp_path):
    """F5: the bound-cut row reads the past-bound leg with the unpaired placing, the cut named."""
    _probe_r09_a_row_read_to_its_bound_is_named_with_its_cut(facts_mod, _P4Context(tmp_path))


def test_r09_the_last_row_registration_names_no_handing(tmp_path):
    """C2: the listener's own unpaired row is its callback — no handed clause for it."""
    _probe_r09_the_last_row_registration_names_no_handing(facts_mod, _P4Context(tmp_path))


def test_r09_paired_handings_read_as_before():
    """C3: tail-4's probe-C/D paired handings re-run byte-identical."""
    _probe_r09_paired_handings_read_as_before(facts_mod, None)


def test_r09_rows_with_nothing_to_name_are_dropped():
    """C4: an unpaired row with no body in the tree, and one read quiet, are both dropped."""
    _probe_r09_rows_with_nothing_to_name_are_dropped(facts_mod, None)


def test_r09_a_recorded_handing_is_named_once_as_deferred():
    """C5: a hand-off record plus an unpaired row for one handing is named once, deferred."""
    _probe_r09_a_recorded_handing_is_named_once_as_deferred(facts_mod, None)


def test_r09_fix_tables_refuse_as_before(tmp_path):
    """C6: every fix table refuses, exactly as on the base — R-09 moves no verdict."""
    tables = [("g4", _r06_two_registrations_table(order)) for order in R06_ORDERS]
    tables += [(f"r08b-{''.join(order)}", _r08b_two_registrations(1, order)) for order in R08B_ORDERS]
    tables += [(f"f2-{''.join(order)}", _r09_zzz_table(order)) for order in R06_ORDERS]
    tables += [("f3", _r09_callee_table()), ("f4", _r09_lineless_table())]
    tables += [(f"f5-{''.join(order)}", _r09_bound_table(order)) for order in R06_ORDERS]
    for name, functions in tables:
        got = _r06_answers(facts_mod, tmp_path / name, functions)["publish-before-assign"]
        assert got.passed is False, (name, got.evidence)
