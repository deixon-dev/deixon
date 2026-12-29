"""The one MCP hook of the security admission, tested where it lives: the tool ``build_server`` serves.

``confirm_counterexample``'s Java arm returns a slice's six-gate admission under ``admission``, beside the
temporal confirmation rather than instead of it (``mcp/server.py``, ``_with_admission``). The slice's own
suite (``tests/test_security_admission.py``) exercises the gates directly and never builds a server, so the
one hook between the gates and a person could disappear without a red test. These are the tests that notice.

The Java tree, the model and the cfg are that suite's fixtures — they are the slice's own, and this file is
about the one call that turns them into an answer. What is stubbed is the checker, never the hook:
``check_module_spec`` (TLC's verdict) and the per-language confirmation, both tested in their own files.
Everything the hook decides with runs for real: the tree's Java facts, the profile's controls under TLC, the
manifest, and the six gates.

Three things are pinned here. **Where the hook lives**: the profile's obligations are read from Java facts
only (``security/facts.py``), so the Java arm is the arm every admitted tree takes, and a tree of another
language whose spec a manifest names is refused as ``SecurityProfileJavaOnly`` (without a manifest it confirms
as before). **What it adds**: the admission beside the temporal verdict, a
refusal reported without costing the verdict, and nothing at all when no manifest names the spec. And **that
it is load-bearing**: ``HOOK_DELETED`` applies the wrapper's deletion to ``mcp/server.py``'s source, imports
the mutant fresh and runs the first test's own assertion against it, so the claim that deleting the hook goes
red is measured on every run rather than written down.

Nothing here is skipped for a missing JDK, deliberately: the suite's prerequisite is Java 17+ (``README``),
and a hook whose test can turn itself off is the gap this file exists to close.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

from deixon_engine.confirm import Confirmation, ConfirmRefused
from deixon_engine.integrations.record import set_choice
from deixon_engine.mcp import server as srv
from deixon_engine.refine.begin import note_stateless
from deixon_engine.security.controls import OVERRIDES
from deixon_engine.security.manifest import Manifest, sha256_text
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE
from deixon_engine.verdict import Verdict
from thread_mutations import Mutation, measure

HERE = Path(__file__).resolve().parent
REPO = "example/fixture"
SHA = "4" * 40


def _slice():
    """The slice's own fixtures, loaded by path: the Java tree, the model and its cfg."""
    spec = importlib.util.spec_from_file_location("_admission_hook_slice", HERE / "test_security_admission.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SLICE = _slice()

# the slice's model, with the ``@code`` tags a spec must carry before any tool will check it. Comments only:
# the transitions the controls distinguish are the slice's own.
MODEL = (SLICE.MODEL
         .replace("StartKex(t) ==", "\\* @code fx.KexSession.doKexNegotiation\nStartKex(t) ==")
         .replace("RunKexInitListener(t) ==",
                  "\\* @code fx.KexSession.performKexNegotiation\nRunKexInitListener(t) ==")
         .replace("ReceivePeerKexMessage(t) ==",
                  "\\* @code fx.KexSession.handleKexMessage\nReceivePeerKexMessage(t) ==")
         .replace("LocalKexCall(t) ==",
                  "\\* @code fx.KexSession.handleKexMessage\nLocalKexCall(t) =="))
assert MODEL != SLICE.MODEL and MODEL.count("@code") == 4


def _confirmation() -> Confirmation:
    """What a language's checker returns: every attribute ``_confirmation`` reads, and a confirmed verdict.

    Its ``locations`` are empty on purpose: the admission does not read this object, it re-reads the tree's
    own confirmation log (that is the product's rule — an id that was never confirmed cannot be pasted in),
    so the fixture writes the log entry the manifest names and this stands for the arm's own return."""
    return Confirmation(id="c0ffee", subject="KexAssignWindow", violated="NoNullExchange", outcome="violated",
                        runtime="none", verdict="confirmed",
                        reasons=["the peer message uses the field before the listener assigns it"],
                        schedule=[], locations={}, preemptions=[], effects=[], variables=[], assumptions=[],
                        uncertain=[], depends_on=[], by_runtime={}, not_checked=[],
                        evidence="statically confirmed: each step's writes checked against the code", kind="race")


@pytest.fixture(autouse=True)
def checkers(monkeypatch):
    """TLC's verdict and each language's confirmation, stubbed: the neighbours this file does not re-test."""
    verdict = Verdict(tool="tlc", outcome="violated", subject="KexAssignWindow", bounds={}, profile="none",
                      neighbours={})
    monkeypatch.setattr(srv, "check_module_spec", lambda *a, **k: (verdict, None, []))
    import deixon_engine.confirm as python_arm
    import deixon_engine.confirm_go as go_arm
    import deixon_engine.confirm_java as java_arm
    import deixon_engine.confirm_lean as lean_arm
    import deixon_engine.confirm_node as node_arm
    for mod in (python_arm, java_arm, go_arm, node_arm, lean_arm):
        monkeypatch.setattr(mod, "confirm_counterexample", lambda *a, **k: _confirmation())


def _tree(tmp_path) -> tuple[Path, int]:
    """The slice's Java tree — with the handler that closes the session — and the spec beside it."""
    root = SLICE.tree(tmp_path)
    (root / "src/main/java/fx/KexHandler.java").write_text(SLICE.HANDLER)
    line = SLICE.sink_line(root)
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "KexAssignWindow.tla").write_text(MODEL)
    (root / ".deixon" / "KexAssignWindow.cfg").write_text(SLICE.CFG)
    return root, line


def _manifest(root: Path, line: int, *, module: str = "KexAssignWindow", spec: str = MODEL,
              sink_file: str = "KexSession.java", symbol: str = "handleKexMessage") -> Manifest:
    """A manifest naming ``module``, with the evidence an admission reads: the slice's own shape."""
    m = Manifest.create(root, "kex", profile="peer-kex-race", owner="owner",
                        tree={"repo": REPO, "sha": SHA, "source_sha256": "a" * 64, "snapshot": "fixture.tar.gz"},
                        fix={"sha": "7" * 40, "match": "exact", "source": "upstream"},
                        sink={"file": sink_file, "line": line, "symbol": symbol},
                        actors={**SLICE.ACTORS, "implementer": "implementer"},
                        model={"module": module, "spec_sha256": sha256_text(spec)})
    for o in (*PROFILE_PEER_KEX_RACE.obligations, PROFILE_PEER_KEX_RACE.abort):
        m.record("obligation", "agent", id=o.id, passed=True, evidence="read off the fixture tree")
    for c in PROFILE_PEER_KEX_RACE.controls:
        m.record("control", "agent", id=c.id, outcome=c.expect, expected=c.expect, ok=True,
                 violated=(None if c.expect == "clean" else
                           ("NoNullExchange" if c.id == "temporal-only" else "SafeRemoteKex")),
                 constant=next(iter(OVERRIDES.get(c.id, {})), ""), unread="")
    m.record("confirmation", "agent", id="c0ffee", verdict="confirmed", at=f"{sink_file}:{line}",
             abort="the NPE leaves messageReceived and exceptionCaught closes the session")
    (root / ".deixon" / "confirmations.jsonl").write_text(json.dumps(
        {"id": "c0ffee", "subject": module, "verdict": "confirmed",
         "locations": {"step": {"file": sink_file, "line": line}}}) + "\n")
    m.record("reading", "reviewer", model_sha256=sha256_text(spec),
             text="the message passes the guard and uses the field before the listener assigns it")
    m.record("verdict", "reviewer", verdict="real", cwe="CWE-362", blind=True, model_sha256=sha256_text(spec))
    m.record("statement", "owner", text=PROFILE_PEER_KEX_RACE.sentence(tree=REPO, sha=SHA,
                                                                     sink=f"{sink_file}:{line}"),
             limits=list(PROFILE_PEER_KEX_RACE.limits))
    m.save()
    return m


def _confirm(root: Path, *, module: str | None = None, cfg: str | None = None, server=None) -> dict:
    """The tool as ``server`` (the real one, or a mutant of it) serves it, on ``root``."""
    server = server if server is not None else srv
    note_stateless(str(root), "the admission hook runs outside a run in this test")
    inputs, _ = server._inputs_for(str(root))
    bundle = "+".join(inputs.index.bundles[0])
    d = root / ".deixon"
    return server.build_server(prerequisite_problems=[])._tool_manager._tools["confirm_counterexample"].fn(
        root=str(root), bundle=bundle, module=str(module or d / "KexAssignWindow.tla"),
        cfg=str(cfg or d / "KexAssignWindow.cfg"))


# -- the hook, on the tree it was built for ---------------------------------------------------------

def test_a_manifest_naming_the_slice_puts_the_admission_beside_the_temporal_verdict(tmp_path):
    """The bite: the tool's answer is the temporal confirmation *and*, beside it, the gates' own admission.

    Delete the ``_with_admission`` wrapper at ``mcp/server.py``'s Java arm and this test is the one that goes
    red, because the answer loses ``admission`` and nothing else in the suite builds a server."""
    root, line = _tree(tmp_path)
    _manifest(root, line)

    out = _confirm(root)

    # the temporal verdict is still the tool's own answer, unchanged
    assert out["confirmation"]["id"] == "c0ffee" and out["confirmation"]["verdict"] == "confirmed"
    assert out["verdict"]["subject"] == "KexAssignWindow" and out["verdict"]["outcome"] == "violated"
    assert out["evidence"].startswith("statically confirmed")
    # ... and the admission is beside it, not instead of it
    a = out["admission"]
    assert [g["id"] for g in a["gates"]] == ["G1", "G2", "G3", "G4", "G5", "G6"], a["gates"]
    assert (a["verdict"], a["passed"], a["of"], a["failed"]) == ("security", 6, 6, []), \
        [(g["id"], g["reason"]) for g in a["gates"] if not g["passed"]]
    sentence = PROFILE_PEER_KEX_RACE.sentence(tree=REPO, sha=SHA, sink=f"KexSession.java:{line}")
    # the claim is the sentence *and* its six limits in one field: there is no field a caller can print that
    # carries the sentence alone (``gates.ClaimWithLimits``, and ``admission._as_dict`` renders both halves).
    assert a["claim"] == f"{sentence} Not a general claim: " + "; ".join(PROFILE_PEER_KEX_RACE.limits) + "."
    assert "CWE-362" in a["claim"] and all(x in a["claim"] for x in PROFILE_PEER_KEX_RACE.limits)
    assert "CWE-362" in a["claim"] and all(x in a["statement"] for x in PROFILE_PEER_KEX_RACE.limits)
    assert a["manifest"].endswith("kex.json") and "Six of six" in a["next_step"]
    assert sorted(out) == ["admission", "branch_conditions", "confirmation", "evidence", "verdict"]
    # G2 says what it read, on this path too: the run appends the tree's own facts and the gate quotes them, the
    # unguarded use at the file and line the extractor read it on. A fixed sentence could carry neither.
    g2 = next(g for g in a["gates"] if g["id"] == "G2")
    site = f"src/main/java/fx/KexSession.java:{line}"
    assert g2["passed"] is True, g2
    assert site in g2["reason"], g2["reason"]
    assert "over resolved calls: messageReceived:" in g2["reason"], g2["reason"]
    assert " -> decode:" in g2["reason"] and " -> handleKexMessage:" in g2["reason"], g2["reason"]


def test_without_a_manifest_that_names_the_slice_there_is_no_admission_key(tmp_path):
    """The control: the hook adds a block only when a manifest names this spec — never one of its own."""
    root, line = _tree(tmp_path)
    out = _confirm(root)
    assert "admission" not in out
    assert sorted(out) == ["branch_conditions", "confirmation", "evidence", "verdict"]

    _manifest(root, line, module="AnotherModule")          # a manifest, but for a different spec
    assert "admission" not in _confirm(root)


def test_a_manifest_that_cannot_run_is_refused_without_costing_the_verdict(tmp_path):
    """A slice whose spec moved after its manifest pinned it: reported, and the confirmation still stands."""
    root, line = _tree(tmp_path)
    _manifest(root, line)
    spec = root / ".deixon" / "KexAssignWindow.tla"
    spec.write_text(MODEL.replace("====\n", "\\* edited after the manifest pinned the model\n====\n"))

    out = _confirm(root)

    assert out["admission"]["refused"] == "SecurityManifestRefused", out["admission"]
    assert "not the one the manifest pinned" in out["admission"]["reason"]
    assert out["confirmation"]["id"] == "c0ffee" and out["verdict"]["subject"] == "KexAssignWindow"
    assert out["evidence"].startswith("statically confirmed")


# -- the break-verification, executable: deleting the wrapper must fail the named test ----------------

def _probe_the_admission_is_beside_the_verdict(server_module, context) -> None:
    """The named test's own assertion, run against ``server_module``: the real module, or a mutant of it."""
    root, line = _tree(context.root)
    _manifest(root, line)
    server_module.check_module_spec = srv.check_module_spec      # the same stub the other tests run with
    out = _confirm(root, server=server_module)
    assert "admission" in out, sorted(out)


HOOK_DELETED = Mutation(
    name="the admission hook deleted from the Java arm",
    target="server",
    old="                return _with_admission(_confirmation(conf, v), root, module, cfg)",
    new="                return _confirmation(conf, v)",
    test="test_a_manifest_naming_the_slice_puts_the_admission_beside_the_temporal_verdict",
    probe=_probe_the_admission_is_beside_the_verdict)


def test_deleting_the_wrapper_fails_the_test_that_names_it(tmp_path):
    """Rule: a break-verification is executable, or it is a docstring.

    The row applies the deletion to ``mcp/server.py``'s source, imports the mutant fresh under a name of its own,
    and runs the named test's assertion against it: the probe passes on the healthy module and raises under the
    mutant, which is what makes "deleting the wrapper goes red" a measurement rather than a claim."""
    verdict = measure(HOOK_DELETED, tmp_path / "mutation", {})
    assert verdict.bit, verdict.detail


# -- the arm the hook sits in, against the arms it does not ------------------------------------------

PYTHON_TREE = {
    "pkg/__init__.py": "",
    "pkg/race.py": "import threading\n\nSTATE = [None]\n\n\ndef read():\n    return STATE[0].upper()\n\n\n"
                   "def write():\n    threading.Thread(target=read).start()\n    STATE[0] = 'x'\n",
}
GO_TREE = {
    "go.mod": "module example.com/fx\n\ngo 1.22\n",
    "fx/session.go": "package fx\n\ntype Session struct{ kex any }\n\nfunc (s *Session) Handle() { _ = s.kex }\n\n"
                     "func (s *Session) Publish() { go s.Handle() }\n",
}
NODE_TREE = {
    "package.json": '{"name": "fx", "version": "1.0.0"}',
    "index.js": "class Session {\n  handle() { return this.kex.x; }\n"
                "  publish() { setImmediate(() => { this.kex = {}; }); }\n}\nmodule.exports = { Session };\n",
}
LEAN_TREE = {
    "lakefile.lean": "import Lake\nopen Lake DSL\npackage fx\n",
    "lean-toolchain": "leanprover/lean4:v4.9.0\n",
    "Fx/Session.lean": "namespace Fx\n\nstructure Session where\n  kex : Option Nat\n\n"
                       "def handle (s : Session) : Nat := s.kex.getD 0\n\nend Fx\n",
}
TLA = """---- MODULE Slice ----
EXTENDS Naturals

VARIABLE x

\\* @code pkg.race.read
Init == x = 0

\\* @code pkg.race.write
Next == x' = x + 1
====
"""


SINK_FILE = {"python": "race.py", "go": "session.go", "node": "index.js", "lean": "Session.lean"}


def _other_tree(tmp_path: Path, lang: str, files: dict) -> Path:
    """A tree of another language, with a spec of its own and a manifest that names that spec."""
    root = tmp_path / "other"
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "Slice.tla").write_text(TLA)
    (root / ".deixon" / "Slice.cfg").write_text("INIT Init\nNEXT Next\n")
    _manifest(root, 1, module="Slice", spec=TLA, sink_file=SINK_FILE[lang], symbol="read")
    return root


OTHER_ARMS = [("python", PYTHON_TREE), ("go", GO_TREE), ("node", NODE_TREE)]


def _other_confirm(root: Path, server=None) -> dict:
    return _confirm(root, module=str(root / ".deixon" / "Slice.tla"), cfg=str(root / ".deixon" / "Slice.cfg"),
                    server=server)


@pytest.mark.parametrize("lang,files", OTHER_ARMS)
def test_another_language_with_a_manifest_is_refused_as_java_only(lang, files, tmp_path):
    """The bite: a manifest names the spec, the arm is not Java, so the answer is the named refusal -- never
    a confirmation that reads as "no security admission". Every profile's obligations are read from Java facts
    only, so the refusal names the manifest, the spec, the profile and the arm, and says the scope is Java-only
    with no bypass; and it comes before the confirmation is recorded, so the refused call left none behind."""
    root = _other_tree(tmp_path, lang, files)
    log = root / ".deixon" / "confirmations.jsonl"
    before = log.read_text()

    out = _other_confirm(root)

    assert out["refused"] == "SecurityProfileJavaOnly", out
    assert "'peer-kex-race'" in out["reason"] and "Java-only" in out["reason"], out["reason"]
    assert f"the {lang} arm" in out["reason"] and "There is no bypass flag" in out["reason"], out["reason"]
    assert ".deixon/security/kex.json" in out["reason"] and "Slice" in out["reason"], out["reason"]
    assert "admission" not in out and "confirmation" not in out, out
    assert log.read_text() == before, "a refused call recorded a confirmation"


@pytest.mark.parametrize("lang,files", OTHER_ARMS)
def test_another_language_without_a_manifest_naming_its_spec_confirms_as_before(lang, files, tmp_path):
    """The control: with no manifest naming the spec, the non-Java arm answers exactly as it always did."""
    root = _other_tree(tmp_path, lang, files)
    for p in (root / ".deixon" / "security").glob("*.json"):
        p.unlink()
    _manifest(root, 1, module="AnotherModule", spec=TLA, sink_file=SINK_FILE[lang], symbol="read")

    out = _other_confirm(root)

    assert "refused" not in out and "admission" not in out, out
    assert sorted(out) == ["branch_conditions", "confirmation", "evidence", "verdict"]
    assert out["confirmation"]["verdict"] == "confirmed"


def test_refuse_non_java_is_the_raising_function(tmp_path):
    """Rule 2: the function that refuses is called inside ``pytest.raises``; with no manifest it returns."""
    from deixon_engine.security.admission import SecurityProfileJavaOnly, refuse_non_java
    root = _other_tree(tmp_path, "go", GO_TREE)
    with pytest.raises(SecurityProfileJavaOnly, match="security profile 'peer-kex-race'.*Java-only"):
        refuse_non_java(root, root / ".deixon" / "Slice.tla", "go")
    assert refuse_non_java(root, root / ".deixon" / "Unnamed.tla", "go") is None


def test_an_unreadable_manifest_is_refused_on_a_non_java_arm_even_unpinned(tmp_path):
    """The shared reader's rule, on the arm: a manifest that is not JSON refuses the call -- even for a spec
    no manifest pins -- and the refusal names the file. The direct ``_manifests`` probe is Rule 2's."""
    from deixon_engine.errors import Refusal
    from deixon_engine.security.admission import _manifests
    root = _other_tree(tmp_path, "go", GO_TREE)
    for p in (root / ".deixon" / "security").glob("*.json"):
        p.unlink()
    _manifest(root, 1, module="AnotherModule", spec=TLA, sink_file="session.go", symbol="read")
    (root / ".deixon" / "security" / "broken.json").write_text("{not json")
    log = root / ".deixon" / "confirmations.jsonl"
    before = log.read_text()

    out = _other_confirm(root)

    assert out["refused"] == "Refusal", out
    assert "broken.json" in out["reason"] and "is not JSON" in out["reason"], out["reason"]
    assert log.read_text() == before, "a refused call recorded a confirmation"
    with pytest.raises(Refusal, match="broken.json is not JSON"):
        _manifests(root)


def test_a_profile_less_manifest_naming_the_spec_refuses_without_naming_a_profile(tmp_path):
    """The match keys on the module pin, never on the profile field: a manifest carrying no profile refuses
    cleanly, naming the manifest, the spec and the arm -- and never prints ``None``."""
    root = _other_tree(tmp_path, "go", GO_TREE)
    p = root / ".deixon" / "security" / "kex.json"
    data = json.loads(p.read_text())
    del data["profile"]
    p.write_text(json.dumps(data))
    log = root / ".deixon" / "confirmations.jsonl"
    before = log.read_text()

    out = _other_confirm(root)

    assert out["refused"] == "SecurityProfileJavaOnly", out
    assert ".deixon/security/kex.json" in out["reason"], out["reason"]
    assert "Slice" in out["reason"] and "the go arm" in out["reason"], out["reason"]
    assert "None" not in out["reason"], out["reason"]
    assert "admission" not in out and "confirmation" not in out, out
    assert log.read_text() == before, "a refused call recorded a confirmation"


def test_a_manifest_named_spec_whose_own_confirm_refuses_keeps_its_own_refusal(tmp_path, monkeypatch):
    """The precedence control: the gate sits after the arm's confirm, so a manifest-named tree that is itself
    broken reports its own breakage -- the Java-only refusal never masks the arm's verdict."""
    import deixon_engine.confirm_go as go_arm
    root = _other_tree(tmp_path, "go", GO_TREE)

    def _broken(*a, **k):
        raise ConfirmRefused("the arm's own breakage")
    monkeypatch.setattr(go_arm, "confirm_counterexample", _broken)

    out = _other_confirm(root)

    assert out["refused"] == "ConfirmRefused", out
    assert "the arm's own breakage" in out["reason"], out["reason"]


LEAN_FIX = HERE / "fixtures" / "lean" / "confirm"


def _elaborated_lean_tree(tmp_path: Path, monkeypatch) -> Path:
    """The committed elaborated-Lean fixture as a served tree: sources copied, the export named, the spec and
    a manifest naming it beside them -- the ``DX_LEAN_EXTRACT`` served path ``test_lean_requirements_mcp`` drives."""
    root = tmp_path / "leanfx"
    shutil.copytree(LEAN_FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    export = tmp_path / "facts.json"
    shutil.copy(LEAN_FIX / "facts.json", export)
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(export))
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    set_choice(root, "lean", True)
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "Slice.tla").write_text(TLA)
    (root / ".deixon" / "Slice.cfg").write_text("INIT Init\nNEXT Next\n")
    _manifest(root, 1, module="Slice", spec=TLA, sink_file="Session.lean", symbol="read")
    return root


def test_an_elaborated_lean_tree_with_a_manifest_is_refused_as_java_only(tmp_path, monkeypatch):
    """The Lean fix row, through the served path: an elaborated tree passes the weak-tree gate, so without the
    arm's gate it would confirm with no admission -- the same fail-open as the other three arms."""
    root = _elaborated_lean_tree(tmp_path, monkeypatch)
    log = root / ".deixon" / "confirmations.jsonl"
    before = log.read_text()

    out = _other_confirm(root)

    assert out["refused"] == "SecurityProfileJavaOnly", out
    assert "'peer-kex-race'" in out["reason"] and "the lean arm" in out["reason"], out["reason"]
    assert "admission" not in out and "confirmation" not in out, out
    assert log.read_text() == before, "a refused call recorded a confirmation"


def test_an_elaborated_lean_tree_without_a_manifest_confirms_as_before(tmp_path, monkeypatch):
    """The Lean control: elaborated facts, no manifest naming the spec -- the arm answers as it always did."""
    root = _elaborated_lean_tree(tmp_path, monkeypatch)
    for p in (root / ".deixon" / "security").glob("*.json"):
        p.unlink()
    _manifest(root, 1, module="AnotherModule", spec=TLA, sink_file="Session.lean", symbol="read")

    out = _other_confirm(root)

    assert "refused" not in out and "admission" not in out, out
    assert sorted(out) == ["branch_conditions", "confirmation", "evidence", "verdict"]
    assert out["confirmation"]["verdict"] == "confirmed"


def _probe_the_non_java_arm_is_refused(server_module, context, lang, files) -> None:
    """A fix row's own assertion, run against ``server_module``: the real module, or a mutant of it."""
    root = _other_tree(context.root, lang, files)
    server_module.check_module_spec = srv.check_module_spec      # the same stub the other tests run with
    out = _other_confirm(root, server=server_module)
    assert out.get("refused") == "SecurityProfileJavaOnly", sorted(out)


def _arm_probe(lang, files):
    def probe(server_module, context):
        _probe_the_non_java_arm_is_refused(server_module, context, lang, files)
    probe.__name__ = f"_probe_the_{lang}_arm_is_refused"
    return probe


def _probe_the_lean_arm_is_refused(server_module, context) -> None:
    """The Lean fix row's assertion against the real module or a mutant: the elaborated tree through the served
    path, with the committed export named for the probe's duration."""
    root = context.root / "leanfx"
    shutil.copytree(LEAN_FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    set_choice(root, "lean", True)
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "Slice.tla").write_text(TLA)
    (root / ".deixon" / "Slice.cfg").write_text("INIT Init\nNEXT Next\n")
    _manifest(root, 1, module="Slice", spec=TLA, sink_file="Session.lean", symbol="read")
    server_module.check_module_spec = srv.check_module_spec      # the same stub the other tests run with
    old_extract, old_cache = os.environ.get("DX_LEAN_EXTRACT"), os.environ.get("DX_LEAN_CACHE")
    os.environ["DX_LEAN_EXTRACT"] = str(LEAN_FIX / "facts.json")
    os.environ["DX_LEAN_CACHE"] = "0"
    try:
        out = _other_confirm(root, server=server_module)
    finally:
        for var, old in (("DX_LEAN_EXTRACT", old_extract), ("DX_LEAN_CACHE", old_cache)):
            if old is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = old
    assert out.get("refused") == "SecurityProfileJavaOnly", sorted(out)


def _probe_refuse_non_java_raises(admission_module, context) -> None:
    """``test_refuse_non_java_is_the_raising_function``'s assertion, against the real module or a mutant."""
    root = _other_tree(context.root, "go", GO_TREE)
    try:
        admission_module.refuse_non_java(root, root / ".deixon" / "Slice.tla", "go")
    except admission_module.SecurityProfileJavaOnly:
        return
    raise AssertionError("refuse_non_java returned for a spec a manifest names")


MUTATIONS = {
    # in-process: removes the raise itself, so it bites without a run-pool slot
    "the-java-only-refusal-removed-from-refuse_non_java": Mutation(
        name="the Java-only refusal removed from refuse_non_java",
        target="admission",
        old="        raise SecurityProfileJavaOnly(\n",
        new="        return None and SecurityProfileJavaOnly(\n",
        test="test_refuse_non_java_is_the_raising_function",
        probe=_probe_refuse_non_java_raises),
    "the-java-only-refusal-removed-from-the-go-arm": Mutation(
        name="the Java-only refusal removed from the Go arm",
        target="server",
        old='                refuse_non_java(root, module, "go")        # a manifest naming this spec: Java-only\n',
        new="",
        test="test_another_language_with_a_manifest_is_refused_as_java_only",
        probe=_arm_probe("go", GO_TREE)),
    "the-java-only-refusal-removed-from-the-node-arm": Mutation(
        name="the Java-only refusal removed from the Node arm",
        target="server",
        old='                refuse_non_java(root, module, "node")      # a manifest naming this spec: Java-only\n',
        new="",
        test="test_another_language_with_a_manifest_is_refused_as_java_only",
        probe=_arm_probe("node", NODE_TREE)),
    "the-java-only-refusal-removed-from-the-python-arm": Mutation(
        name="the Java-only refusal removed from the Python arm",
        target="server",
        old='            refuse_non_java(root, module, "python")     # a manifest naming this spec: Java-only\n',
        new="",
        test="test_another_language_with_a_manifest_is_refused_as_java_only",
        probe=_arm_probe("python", PYTHON_TREE)),
    "the-java-only-refusal-removed-from-the-lean-arm": Mutation(
        name="the Java-only refusal removed from the Lean arm",
        target="server",
        old='                refuse_non_java(root, module, "lean")      # a manifest naming this spec: Java-only\n',
        new="",
        test="test_an_elaborated_lean_tree_with_a_manifest_is_refused_as_java_only",
        probe=_probe_the_lean_arm_is_refused),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_each_mutation_reddens_the_test_it_names(name, tmp_path):
    """Removing the refusal must fail the named test's assertion; measured on every run, not written down."""
    verdict = measure(MUTATIONS[name], tmp_path / "mutation", {})
    assert verdict.bit, verdict.detail


def test_a_lean_tree_is_refused_before_any_arm_so_no_admission_can_attach(tmp_path):
    """A Lean tree that reads as text has no elaborated facts to confirm against: it is refused ahead of the
    language arms, so the Java arm's hook cannot be reached there at all — said here, not left implied."""
    root = _other_tree(tmp_path, "lean", LEAN_TREE)

    out = _confirm(root, module=str(root / ".deixon" / "Slice.tla"),
                   cfg=str(root / ".deixon" / "Slice.cfg"))

    assert out["refused"] == "ConfirmRefused" and "elaborated facts" in out["reason"]
    assert "admission" not in out
