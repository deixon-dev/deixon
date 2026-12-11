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
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.security import controls as control_mod
from deixon_engine.security import facts as facts_mod
from deixon_engine.security import gates as gate_mod
from deixon_engine.security.manifest import Manifest, ManifestError, sha256_text
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE, get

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
              reading_sha: str | None = None) -> Manifest:
    root = tmp_path / "v0"
    root.mkdir(parents=True, exist_ok=True)
    m = Manifest.create(root, "kex", profile="peer-kex-race", owner="owner",
                        tree={"repo": "apache/mina-sshd", "sha": "4f92e0d3bcba1614b227cf93bed3178213641b56",
                              "source_sha256": "a" * 64, "snapshot": "mina-src.tar.gz"},
                        fix={"sha": "7849e4875d85dced5f26d4b95a09a7f488474692", "match": "exact",
                             "source": "upstream"},
                        sink={"file": "AbstractSession.java", "line": 771, "symbol": "handleKexMessage"},
                        actors=ACTORS,
                        model={"module": "KexAssignWindow", "spec_sha256": sha256_text(MODEL)})
    m.data["implementer"] = "implementer"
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
