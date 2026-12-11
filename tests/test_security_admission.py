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
    /\\ (Readiness = "checked") => kex = "exchange"
    /\\ sink' = IF kex = "exchange" THEN "ok" ELSE "null-next"
    /\\ outcome' = IF kex = "exchange" THEN "kexProgressed" ELSE "abortedHandshake"
    /\\ pc' = [pc EXCEPT ![t] = "done"]
    /\\ UNCHANGED <<kex, kexState>>

Done == \\A t \\in Threads: pc[t] = "done" /\\ UNCHANGED <<kex, kexState, sink, outcome, pc>>

Next == \\E t \\in Threads: StartKex(t) \\/ RunKexInitListener(t) \\/ ReceivePeerKexMessage(t) \\/ Done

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


@pytest.mark.skipif(not JAVA, reason="the Java extractor needs a JDK")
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


@pytest.mark.skipif(not JAVA, reason="the Java extractor needs a JDK")
def test_a_handler_that_closes_the_session_answers_the_abort_fact(tmp_path):
    root = tree(tmp_path)
    (root / "src/main/java/fx/KexHandler.java").write_text(HANDLER)
    by_id = {o.id: o for o in facts_mod.read(root, ACTORS, sink_line=sink_line(root))}
    assert by_id["abort-path"].passed is True, by_id["abort-path"].evidence
    assert "exceptionCaught" in by_id["abort-path"].evidence


@pytest.mark.skipif(not JAVA, reason="the Java extractor needs a JDK")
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


@pytest.mark.skipif(not JAVA, reason="the Java extractor needs a JDK")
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
                 violated=r.violated, cfg=r.cfg)
    red = gate_mod.gate_g4(m, PROFILE_PEER_KEX_RACE)
    assert red.passed is False and "patched" in red.reason and "expected 'clean'" in red.reason


# -- the six gates ---------------------------------------------------------------------------------
def _manifest(tmp_path: Path, *, reviewer: str = "reviewer", reading_seq: int | None = None,
              reading_sha: str | None = None, owner: str = "owner", implementer: str = "implementer",
              statement: bool = True) -> Manifest:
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
                           ("NoNullExchange" if c.id == "temporal-only" else "SafeRemoteKex")))
    m.record("confirmation", "agent", id="c0ffee", verdict="confirmed",
             at="AbstractSession.java:771", abort="the NPE leaves messageReceived and exceptionCaught closes the "
                                                  "session")
    p = root / ".deixon" / "confirmations.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": "c0ffee", "subject": "KexAssignWindow", "verdict": "confirmed",
                             "locations": {"ReceivePeerKexMessage": {"file": "AbstractSession.java",
                                                                    "line": 771}}}) + "\n")
    if reading_seq is None:
        m.record("reading", reviewer, model_sha256=reading_sha or sha256_text(MODEL),
                 text="the message passes the RUN guard and uses kex before the listener assigns it")
        m.record("verdict", reviewer, verdict="real", cwe="CWE-362", blind=True,
                 model_sha256=sha256_text(MODEL))
    else:
        m.record("verdict", reviewer, verdict="real", cwe="CWE-362", blind=True,
                 model_sha256=sha256_text(MODEL))
    if statement:
        m.record("statement", "owner", text=PROFILE_PEER_KEX_RACE.sentence(
            tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
            sink="AbstractSession.java:771"), limits=list(PROFILE_PEER_KEX_RACE.limits))
    m.save()
    return m


def test_six_of_six_admits_the_one_sentence(tmp_path):
    m = _manifest(tmp_path)
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates]
    assert a.verdict == "security" and a.passed == 6
    assert a.claim == PROFILE_PEER_KEX_RACE.sentence(tree="apache/mina-sshd",
                                                    sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
                                                    sink="AbstractSession.java:771")
    assert "CWE-362" in a.claim and "CVE not attributed" in a.statement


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


def test_g6_refuses_an_owner_that_is_the_role_another_manifest_key_names(tmp_path):
    """A role key in the manifest's own actor table resolves to the person it names."""
    m = _manifest(tmp_path, owner="seat", implementer="security-slice-seat")
    m.pin("seat", actors={**ACTORS, "implementer": "security-slice-seat", "seat": "security-slice-seat"})
    g6 = gate_mod.gate_g6(m, PROFILE_PEER_KEX_RACE)
    assert g6.passed is False and "owner is the implementer" in g6.reason


# -- the statement is written by the run, and G6 is not the gate it waits on -----------------------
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


def test_run_writes_the_statement_so_the_wording_gate_can_pass(tmp_path, monkeypatch):
    """The statement is written once the five evidence gates hold, and then checked like any other statement.
    Written only at 6/6 it would be written only after G6 had passed, which needs the statement."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch)
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert out["verdict"] == "security" and out["passed"] == 6, \
        [(g["id"], g["reason"]) for g in out["gates"] if not g["passed"]]
    assert out["claim"] == PROFILE_PEER_KEX_RACE.sentence(
        tree="apache/mina-sshd", sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
        sink="AbstractSession.java:771")
    stmts = Manifest.load(m.root, "kex").of("statement")
    assert len(stmts) == 1, stmts
    assert stmts[0]["text"] == out["claim"] and stmts[0]["limits"] == list(PROFILE_PEER_KEX_RACE.limits)
    again = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert again["verdict"] == "security" and len(Manifest.load(m.root, "kex").of("statement")) == 1


def test_run_writes_no_statement_while_the_reviewer_is_refused(tmp_path, monkeypatch):
    """The other direction: with G5 red the run writes no statement, so the wording is not produced to get past
    the gate that checks it."""
    m, spec, cfg = _runnable(tmp_path, monkeypatch, reviewer="implementer")
    out = admission_mod.run(m.root, "kex", spec=spec, cfg=cfg)
    assert "G5" in out["failed"] and out["verdict"] == "temporal-only" and out["claim"] is None
    assert Manifest.load(m.root, "kex").of("statement") == []


def test_run_writes_no_statement_when_the_owner_is_the_implementer(tmp_path, monkeypatch):
    """And with the owner's independence refused: the claim is not the implementer's to make, so the run writes
    no statement for it."""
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

    Six of six, the one sentence, and G6's own pass reason unchanged — the check reads the type, so spacing and
    case reach the gate exactly as they did before."""
    m = _manifest(tmp_path, owner=owner)
    m.validate_pins()
    a = gate_mod.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
    assert [g.id for g in a.gates if not g.passed] == [], [(g.id, g.reason) for g in a.gates if not g.passed]
    assert (a.verdict, a.passed) == ("security", 6) and a.claim is not None
    assert a.claim == PROFILE_PEER_KEX_RACE.sentence(tree="apache/mina-sshd",
                                                    sha="4f92e0d3bcba1614b227cf93bed3178213641b56",
                                                    sink="AbstractSession.java:771")
    g6 = next(g for g in a.gates if g.id == "G6")
    assert g6.reason == (f"the exact allowed sentence, all {len(PROFILE_PEER_KEX_RACE.limits)} limits, "
                         f"owner {owner!r} (not the implementer)")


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


def _probe_g6_refuses_a_malformed_owner(module, context, shapes) -> None:
    """The gate's half, against ``security.gates``: G6 red, and no six of six, for each shape."""
    m = context.fixtures["manifest"](context.root)
    for shape in shapes:
        m.data["owner"] = shape
        g6 = module.gate_g6(m, PROFILE_PEER_KEX_RACE)
        assert g6.passed is False, (shape, g6.passed, g6.reason)
        assert "owner" in g6.reason, (shape, g6.reason)
        a = module.admit(m, PROFILE_PEER_KEX_RACE, root=m.root)
        assert a.passed < 6 and a.claim is None, (shape, a.passed, a.verdict, a.claim)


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
    probe=functools.partial(_probe_g6_refuses_a_malformed_owner, shapes=NON_STRING_OWNER_VALUES),
)

G6_OWNER_FIELD_CHECK_REMOVED = Mutation(
    name="G6's owner field check deleted (absence and type both, a manifest with no owner may claim)",
    target="gates",
    old="    problem = owner_field_problem(m.data, missing=GATE_NO_OWNER)\n",
    new='    problem = ""\n',
    test="test_a_malformed_owner_never_passes_g6",
    probe=functools.partial(_probe_g6_refuses_a_malformed_owner, shapes=(None, "   ")),
)

OWNER_MUTATIONS = [OWNER_TYPE_CHECK_REMOVED, OWNER_BLANK_CHECK_REMOVED, OWNER_ABSENCE_CHECK_REMOVED,
                   G6_OWNER_TYPE_CHECK_REMOVED, G6_OWNER_FIELD_CHECK_REMOVED]
MUTATIONS = [*IMPLEMENTER_MUTATIONS, *OWNER_MUTATIONS]


@pytest.mark.parametrize("row", MUTATIONS, ids=[row.name for row in MUTATIONS])
def test_every_mutation_of_the_actor_contract_fails_the_named_test(row, tmp_path):
    """Rule 12: a break-verification is executable, or it is a docstring.

    Each row patches one half of this repair, imports the mutant fresh under a name of its own, and runs the named
    test's own assertions against it: they pass on the healthy module and raise under the mutant, which is what makes
    "restoring ``str()`` fails test 1" a measurement rather than a claim."""
    verdict = measure(row, tmp_path / "mutation", {"manifest": _manifest})
    assert verdict.bit, verdict.detail
