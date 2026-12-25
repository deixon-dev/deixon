"""The refusal boundary: every tool answers a refusal as a body, and the four mechanisms it rests on hold.

A refusal is a ``{"refused": ...}`` **body** (``GOVERNANCE.md``; ``errors.Refusal``), never a transport error:
a caller's branch can read a body, and cannot read a tool that raised. ``mcp/server.that_refuses`` is the one
place an exception becomes a tool's answer, installed once at the registrar (``_refusing_tools``) so every
``@server.tool()`` registered after it is covered by construction rather than by a list of names kept current.

**The property, not the list.** ``test_every_registered_tool_answers_a_refusal_with_a_body`` is parametrised
over ``server._tool_manager._tools`` — the tools the server actually serves — and drives each one against one
shared malformed fixture. A tool added later joins the parametrisation without an edit here. The fixture's
``.deixon/`` (and ``app/.deixon/``) carry the state a refusal is read from: an unreadable ``golden.json``, an
unparseable ``Spec.tla``/``Spec.cfg``, a malformed ``Model.als``, a bad line in ``questions.jsonl``, malformed
``answers.yaml``, a bad line in ``sim-log.jsonl`` (no driven tool's refusal comes from it here: ``sim_compact`` and
``golden_review`` refuse at ``questions.jsonl`` first, and ``sim_compact``'s own read refusals are pinned in
``test_sim_compact.py``), and a registry whose
``golden/app__golden/LATEST`` is ``notanumber``. ``note_stateless`` is
recorded on both roots, so the run gate does not turn every call away before the fixture is read.

Each tool is driven by **signature**: ``view`` gets ``"bogus"`` (``propose_slices`` refuses an unknown view
before it reads anything); a tool taking ``repo``/``pkg``/``store`` gets the golden fixture; ``root`` and
``base_root`` get the tree; a tool taking ``module``/``cfg`` gets the malformed spec; anything else is filled
with its type's empty value. ``read_skill`` needs its own name (``"no-such-skill"``), and is the one override.

**Two tools cannot refuse** and are allow-listed: ``prerequisites`` and ``driver_envelope_info`` read no state
that can fail. ``test_the_allow_list_holds_only_tools_that_never_refuse`` drives them and requires no refusal
body, so a later tool that *does* refuse here fails the test and must be deleted from the list (or fixed) —
the list cannot quietly grow into the place the property stopped reaching.

**The mechanisms, tested where they live.** ``approve`` reads the registry and the store before its first
write, so a malformed registry refuses with no store rewritten and no ``<store>.history``. ``_with_admission``
reads the admission before recording the confirmation, and records the exact record the person is shown.
``that_refuses`` turns an ``OSError`` into ``OperationRefused`` naming the file's place in the project, never
the machine's absolute path.

**Break-verification, executable.** ``MUTATIONS`` is replayed by subprocesses: each row patches one file in a
private copy of ``src/``, and the probe that names its test must pass on the healthy tree and fail on the
mutant. The subprocess is deliberate — pytest's ``pythonpath = ["src"]`` would otherwise import the real tree
and the mutant would measure nothing.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.errors import GoldenStoreRefused, Refusal
from deixon_engine.guard import jit
from deixon_engine.mcp import server as srv
from deixon_engine.refine.begin import note_stateless
from deixon_engine.registry.folder import create_registry

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

#: The server the wheel serves, built once: the property test's denominator is what it registers.
SERVER = srv.build_server(prerequisite_problems=[])
TOOLS = SERVER._tool_manager._tools

#: The two tools that read no state a refusal can come from. Driven by the allow-list test, never by the
#: property test; a name here that starts refusing fails that test and must be deleted.
ALLOWED = frozenset({"prerequisites", "driver_envelope_info"})

#: The property test's parameters: every registered tool the allow-list does not cover.
DRIVEN = tuple(sorted(name for name in TOOLS if name not in ALLOWED))


# =====================================================================================================================
# One malformed fixture, shared by the property test.
# =====================================================================================================================

def _malformed_tree(root: Path) -> None:
    """The state a refusal is read from, under one tree's ``.deixon/``."""
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "golden.json").write_text("{not json at all\n")
    (d / "Spec.tla").write_text("---- MODULE Spec ----\nthis is not tla {{{ broken\n")
    (d / "Spec.cfg").write_text("INIT !!! broken cfg\n")
    (d / "Model.als").write_text("module Model { this is not alloy\n")
    (d / "questions.jsonl").write_text('{"id": "q1"}\nnot json\n')
    (d / "answers.yaml").write_text("a: [unclosed\n  b: :\n")
    (d / "sim-log.jsonl").write_text("{not json}\n")


@pytest.fixture(scope="module")
def boundary(tmp_path_factory) -> dict:
    """The one shared fixture: a repository, its ``app/`` package, and a registry with a bad pointer."""
    base = tmp_path_factory.mktemp("refusal-boundary")
    repo = base / "repo"
    app = repo / "app"
    _malformed_tree(repo)
    _malformed_tree(app)
    registry = base / "reg"
    create_registry(registry)
    pointer = registry / "golden" / "app__golden"
    pointer.mkdir(parents=True, exist_ok=True)
    (pointer / "LATEST").write_text("notanumber\n")
    (repo / ".deixon" / "policy.yaml").write_text(f"registry: {registry}\n")
    note_stateless(str(repo), "the refusal boundary test drives one call per tool")
    note_stateless(str(app), "the refusal boundary test drives one call per tool")
    return {"repo": repo, "app": app, "registry": registry}


# -- the signature-driven call -------------------------------------------------------------------------------------

def _value(name: str, prop: dict, fx: dict):
    """One required argument, by name where the fixture has it, else the type's empty value."""
    if name == "view":
        return "bogus"
    if name == "repo":
        return str(fx["repo"])
    if name == "pkg":
        return "app"
    if name == "store":
        return str(fx["app"] / ".deixon" / "golden.json")
    if name in ("root", "base_root", "head_root", "specs_i_root"):
        return str(fx["repo"])
    if name in ("module", "spec", "base_spec", "specs_r_module"):
        return str(fx["repo"] / ".deixon" / "Spec.tla")
    if name in ("cfg", "specs_r_cfg"):
        return str(fx["repo"] / ".deixon" / "Spec.cfg")
    if name in ("model", "base_model", "head_model"):
        return str(fx["repo"] / ".deixon" / "Model.als")
    kind = prop.get("type")
    if kind == "array" or (kind is None and any(x.get("type") == "array" for x in prop.get("anyOf", []))):
        return []
    if kind in ("integer", "number"):
        return 0
    if kind == "boolean":
        return False
    if kind == "object" or (kind is None and any(x.get("type") == "object" for x in prop.get("anyOf", []))):
        return {}
    return ""


def _arguments(tool, fx: dict) -> dict:
    """Every required argument of ``tool``, filled by signature and type."""
    props = tool.parameters.get("properties", {})
    return {name: _value(name, props.get(name, {}), fx) for name in tool.parameters.get("required", [])}


def _body(result) -> dict:
    """The tool's answer as JSON: the MCP layer serves a dict as one text content item."""
    text = result.content[0].text if result.content else ""
    try:
        return json.loads(text)
    except ValueError:
        return {"text": text}


def _drive(name: str, fx: dict) -> tuple[dict, dict]:
    """Call one registered tool against the fixture; return its arguments and its parsed answer."""
    args = {"name": "no-such-skill"} if name == "read_skill" else _arguments(TOOLS[name], fx)
    try:
        result = asyncio.run(SERVER.call_tool(name, args))
    except BaseException as exc:              # noqa: BLE001 - an escape is the failure this file measures
        raise AssertionError(f"{name} let a refusal escape as {type(exc).__name__}: {exc}") from exc
    assert not result.is_error, f"{name} answered a transport error: {_body(result)}"
    return args, _body(result)


# -- the property: every tool the server registers answers a refusal with a body ------------------------------------

@pytest.mark.parametrize("name", DRIVEN)
def test_every_registered_tool_answers_a_refusal_with_a_body(name, boundary):
    """A probe drives each registered tool to a refusal; a raise or ``is_error`` fails, a body passes.

    Parametrised over ``_tool_manager._tools``, so a tool added to ``build_server`` is covered by
    construction. ``where`` in the message is the argument that reached the fixture.

    **What the number is, and what it is not.** The parametrisation is 121 of the server's 123 tools; the two it
    leaves out are allow-listed below. This is one boundary property -- no tool turns a refusal into a raise --
    and not 121 independent refusals: 107 of those 121 stop at the same shared fixture, the malformed line in
    ``.deixon/questions.jsonl``, and answer one ``QuestionRefused`` reason between them. The dedicated tests in
    this module, and the per-tool tests beside it, are what exercise the audited tools against the state they
    really read; read the count as "every tool answers a body", never as "every tool was shown refusing what it
    refuses"."""
    args, body = _drive(name, boundary)
    assert isinstance(body, dict) and body.get("refused"), (
        f"{name} did not answer a refusal body for {args}: {body}")


# -- the allow-list, and its shrink test ---------------------------------------------------------------------------

def test_the_allow_list_holds_only_tools_that_never_refuse(boundary):
    """``prerequisites`` and ``driver_envelope_info`` read no state that can fail: no drive may refuse.

    If one of them starts answering a refusal body this test fails, and the tool must be deleted from
    ``ALLOWED`` so the property test drives it — the list may not become the place a drivable tool hides.
    """
    for name in sorted(ALLOWED):
        args, body = _drive(name, boundary)
        assert "refused" not in body, (
            f"{name} now refuses for {args} ({body.get('refused')}: {body.get('reason')}); "
            "delete it from ALLOWED so the property test drives it")


def test_every_registered_tool_is_driven_or_allow_listed():
    """The denominator is the server's registration: nothing sits on both sides, and nothing is on neither."""
    assert ALLOWED <= set(TOOLS), f"stale allow-list names: {sorted(ALLOWED - set(TOOLS))}"
    assert not set(DRIVEN) & ALLOWED, f"driven and allow-listed: {sorted(set(DRIVEN) & ALLOWED)}"
    assert set(DRIVEN) | ALLOWED == set(TOOLS)
    assert len(DRIVEN) + len(ALLOWED) == len(TOOLS)


def test_the_allow_list_and_the_driven_set_hold_no_stale_names():
    """A removed tool leaves neither side; the driven set is exactly the registration minus the allow-list."""
    assert DRIVEN == tuple(sorted(set(TOOLS) - ALLOWED))
    assert set(DRIVEN) == set(TOOLS) - set(ALLOWED)


# =====================================================================================================================
# The three mechanisms, tested where they live.
# =====================================================================================================================

def test_an_unreadable_golden_store_is_the_stores_own_refusal(tmp_path):
    """``read_store`` turns bad bytes into ``GoldenStoreRefused``, not a ``JSONDecodeError`` at the boundary."""
    store = tmp_path / ".deixon" / "golden.json"
    store.parent.mkdir()
    store.write_text("{not json")
    with pytest.raises(GoldenStoreRefused) as raised:
        jit.read_store(store)
    assert "golden.json" in str(raised.value) and "JSONDecodeError" in str(raised.value)


def test_approve_reads_the_registry_and_store_before_it_writes(tmp_path):
    """A ``LATEST`` that is not a number refuses with the store's bytes and history untouched."""
    repo = tmp_path / "repo"
    app = repo / "app"
    (app / ".deixon").mkdir(parents=True)
    registry = create_registry(tmp_path / "reg")
    pointer = registry.root / "golden" / "app__golden"
    pointer.mkdir(parents=True)
    (pointer / "LATEST").write_text("notanumber\n")
    (repo / ".deixon").mkdir()
    (repo / ".deixon" / "policy.yaml").write_text(f"registry: {registry.root}\n")
    store = app / ".deixon" / "golden.json"
    before = '{"version": 1, "marker": "not rewritten"}\n'
    store.write_text(before)

    with pytest.raises(jit.RegistryFormatRefused, match="LATEST is not a number"):
        jit.approve(str(repo), "HEAD", "app", store)

    assert store.read_text() == before
    assert not (store.parent / (store.name + ".history")).exists()


def test_a_refused_admission_leaves_no_confirmation_behind(tmp_path, monkeypatch):
    """The admission is read before the confirmation is recorded: the refused call wrote no confirmation."""
    import deixon_engine.security.admission as admission

    root = tmp_path / "tree"
    (root / ".deixon").mkdir(parents=True)

    def refusing(*args, **kwargs):
        raise Refusal("the manifest refuses this spec")

    monkeypatch.setattr(admission, "for_module", refusing)
    out = {"confirmation": {"id": "c1", "subject": "Spec", "verdict": "confirmed"}}

    with pytest.raises(Refusal, match="manifest refuses this spec"):
        srv._with_admission(out, str(root), "Spec", "Spec.cfg")

    assert not (root / ".deixon" / "confirmations.jsonl").exists()
    assert "admission" not in out


def test_a_successful_admission_still_records_the_confirmation_it_was_handed(tmp_path, monkeypatch):
    """The gates are handed the record the person is shown, and that same record is what the log holds."""
    import deixon_engine.security.admission as admission

    root = tmp_path / "tree"
    (root / ".deixon").mkdir(parents=True)
    record = {"id": "c1", "subject": "Spec", "verdict": "confirmed", "kind": "race"}
    seen = {}

    def admitting(*args, **kwargs):
        seen.update(kwargs)
        return {"verdict": "security", "passed": 6, "of": 6, "failed": []}

    monkeypatch.setattr(admission, "for_module", admitting)

    out = srv._with_admission({"confirmation": record}, str(root), "Spec", "Spec.cfg")

    assert seen["confirmation"] == record
    assert out["admission"]["passed"] == 6
    lines = (root / ".deixon" / "confirmations.jsonl").read_text().splitlines()
    assert [json.loads(line) for line in lines] == [record]


def test_an_oserror_at_the_boundary_is_a_typed_refusal_without_the_absolute_path(tmp_path):
    """``that_refuses`` turns an ``OSError`` into ``OperationRefused`` naming the file's place, not the machine's."""
    root = tmp_path / "tree"
    state = root / ".deixon" / "stateless.json"
    state.parent.mkdir(parents=True)
    state.symlink_to(root / "no-such-dir" / "target")   # writing the bypass now raises FileNotFoundError

    result = asyncio.run(SERVER.call_tool("note_stateless", {"root": str(root), "reason": "driven"}))
    body = _body(result)

    assert not result.is_error
    assert body["refused"] == "OperationRefused" and "note_stateless" in body["reason"]
    assert str(root) not in body["reason"]


# =====================================================================================================================
# The break-verification rows: a private copy of src/, one patch, one probe, replayed by subprocess.
# =====================================================================================================================

PROBES = {
    "registrar": """
        import asyncio, json, os, tempfile
        from pathlib import Path
        from deixon_engine.mcp import server as srv

        # An OSError no handler funnels: note_stateless's handler catches Refusal only, so the
        # FileNotFoundError from writing through a dangling symlink reaches the caller through the
        # floor's _os_refusal arm alone. (A directory here would now be refused in-handler as a
        # StateTreeRefused, which cannot measure the registrar.) A Refusal probe cannot measure the
        # registrar here either: propose_slices and golden_review/golden_approve funnel in-handler
        # (below the floor), so removing the floor still answers their refusals as bodies, and the
        # floor's own _refusal re-reads the same run_dir those funnels add -- neither discriminates.
        # Un-decorated, this OSError is a transport error (ToolError), which is what the mutant must
        # produce.
        root = Path(tempfile.mkdtemp(dir=os.environ["PROBE_WORK"]))
        state = root / ".deixon" / "stateless.json"
        state.parent.mkdir()
        state.symlink_to(root / "no-such-dir" / "target")
        server = srv.build_server(prerequisite_problems=[])
        result = asyncio.run(server.call_tool("note_stateless", {"root": str(root), "reason": "driven"}))
        assert not result.is_error, "a refusal reached the caller as a transport error"
        body = json.loads(result.content[0].text)
        assert body.get("refused") == "OperationRefused", body
        assert str(root) not in body["reason"], body["reason"]
    """,
    "os_error": """
        import asyncio, json, os, tempfile
        from pathlib import Path
        from deixon_engine.mcp import server as srv

        root = Path(tempfile.mkdtemp(dir=os.environ["PROBE_WORK"]))
        state = root / ".deixon" / "stateless.json"
        state.parent.mkdir()
        state.symlink_to(root / "no-such-dir" / "target")
        server = srv.build_server(prerequisite_problems=[])
        result = asyncio.run(server.call_tool("note_stateless", {"root": str(root), "reason": "driven"}))
        assert not result.is_error, "an OSError reached the caller as a transport error"
        body = json.loads(result.content[0].text)
        assert body.get("refused") == "OperationRefused", body
        assert str(root) not in body["reason"], body["reason"]
    """,
    "approve_order": """
        import os, subprocess, tempfile
        from pathlib import Path
        from deixon_engine.errors import RegistryFormatRefused
        from deixon_engine.guard import jit
        from deixon_engine.registry.folder import create_registry

        base = Path(tempfile.mkdtemp(dir=os.environ["PROBE_WORK"]))
        repo = base / "repo"
        (repo / "app").mkdir(parents=True)
        (repo / "app" / "x.py").write_text("def f():\\n    return 1\\n")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)
        registry = create_registry(base / "reg")
        pointer = registry.root / "golden" / "app__golden"
        pointer.mkdir(parents=True)
        (pointer / "LATEST").write_text("notanumber\\n")
        (repo / ".deixon").mkdir()
        (repo / ".deixon" / "policy.yaml").write_text(f"registry: {registry.root}\\n")
        store = repo / "app" / ".deixon" / "golden.json"
        store.parent.mkdir(parents=True)
        before = '{"version": 1, "marker": "not rewritten"}\\n'
        store.write_text(before)

        try:
            jit.approve(str(repo), "HEAD", "app", store)
        except RegistryFormatRefused:
            pass
        else:
            raise AssertionError("approve did not refuse a LATEST that is not a number")
        assert store.read_text() == before, "approve wrote the store before the registry refused"
        assert not (store.parent / (store.name + ".history")).exists(), "approve wrote history before the refusal"
    """,
    "admission_order": """
        import os, tempfile
        from pathlib import Path
        from deixon_engine.errors import Refusal
        from deixon_engine.mcp import server
        from deixon_engine.security import admission

        root = Path(tempfile.mkdtemp(dir=os.environ["PROBE_WORK"]))
        (root / ".deixon").mkdir()

        def refusing(*args, **kwargs):
            raise Refusal("the manifest refuses this spec")

        admission.for_module = refusing
        try:
            server._with_admission({"confirmation": {"id": "c1", "subject": "Spec", "verdict": "confirmed"}},
                                   str(root), "Spec", "Spec.cfg")
        except Refusal:
            pass
        else:
            raise AssertionError("the refusal was swallowed")
        assert not (root / ".deixon" / "confirmations.jsonl").exists(), (
            "a refused admission recorded a confirmation")
    """,
}


MUTATIONS = (
    {
        "name": "the registrar returns the handler un-decorated",
        "test": "test_every_registered_tool_answers_a_refusal_with_a_body",
        "edits": (("deixon_engine/mcp/server.py",
                   "            return register(*args, **kwargs)(that_refuses(handler))",
                   "            return register(*args, **kwargs)(handler)"),),
        "probe": "registrar",
        "fails_with": "ToolError",
    },
    {
        "name": "_os_refusal raises instead of answering",
        "test": "test_an_oserror_at_the_boundary_is_a_typed_refusal_without_the_absolute_path",
        "edits": (("deixon_engine/mcp/server.py",
                   '    return _refusal(OperationRefused(f"{operation}: {what}{where}"))',
                   "    raise exc"),),
        "probe": "os_error",
        "fails_with": "ToolError",
    },
    {
        "name": "approve's registry reads moved back after the write",
        "test": "test_approve_reads_the_registry_and_store_before_it_writes",
        "edits": (("deixon_engine/guard/jit.py",
                   "    reg = registry_for(repo)\n"
                   "    old = read_store(store)\n"
                   "    if reg is not None:\n"
                   "        # read for its refusal and nothing else: approve baselines the store file the caller named, but a\n"
                   "        # LATEST pointing at a missing snapshot must refuse here rather than after the store is rewritten\n"
                   "        read_registry_store(reg, pkg, store)\n"
                   "    # only a property ``review`` accepted may become a baseline; the\n",
                   "    old = read_store(store)\n"
                   "    # only a property ``review`` accepted may become a baseline; the\n"),
                  ("deixon_engine/guard/jit.py",
                   '    store.write_text(json.dumps(data, indent=1) + "\\n")\n'
                   "    snapshot_file_history(store, data)\n"
                   "    if reg is not None:\n",
                   '    store.write_text(json.dumps(data, indent=1) + "\\n")\n'
                   "    snapshot_file_history(store, data)\n"
                   "    reg = registry_for(repo)\n"
                   "    if reg is not None:\n"
                   "        read_registry_store(reg, pkg, store)\n")),
        "probe": "approve_order",
        "fails_with": "AssertionError",
    },
    {
        "name": "_with_admission records the confirmation before it reads the admission",
        "test": "test_a_refused_admission_leaves_no_confirmation_behind",
        "edits": (("deixon_engine/mcp/server.py",
                   '    record = out.get("confirmation") or {}\n'
                   "    try:\n"
                   "        from ..security.admission import for_module\n",
                   '    record = out.get("confirmation") or {}\n'
                   "    if record:\n"
                   "        from ..repro import FindingLog\n"
                   "        FindingLog(root).record_confirmation_record(record)\n"
                   "    try:\n"
                   "        from ..security.admission import for_module\n"),),
        "probe": "admission_order",
        "fails_with": "AssertionError",
    },
)


def _mutant_source(tmp_path: Path, row: dict) -> Path:
    """A private copy of ``src/`` with the row's edits applied; the real tree is never written."""
    mutant = tmp_path / "src"
    shutil.copytree(SRC, mutant, ignore=shutil.ignore_patterns("__pycache__"))
    for rel, old, new in row["edits"]:
        path = mutant / rel
        text = path.read_text()
        assert text.count(old) == 1, (
            f"{row['name']}: the patch matches {rel} {text.count(old)} times, not once: the row no longer "
            "describes this build")
        path.write_text(text.replace(old, new))
    return mutant


def _run_probe(row: dict, work: Path, src: Path) -> subprocess.CompletedProcess:
    """Run the row's probe against ``src`` in a subprocess, so pytest's ``pythonpath`` cannot win."""
    work.mkdir(parents=True, exist_ok=True)
    probe = work / "probe.py"
    probe.write_text(textwrap.dedent(PROBES[row["probe"]]))
    env = {**os.environ,
           "PYTHONPATH": os.pathsep.join([str(src), str(REPO / "shims" / "python")]),
           "PROBE_WORK": str(work)}
    return subprocess.run([sys.executable, "-B", str(probe)], cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)


@pytest.mark.parametrize("row", MUTATIONS, ids=[row["name"] for row in MUTATIONS])
def test_each_row_flips_its_probe(row, tmp_path):
    """The proof the row is a gate: the probe passes on the healthy tree and fails on the row's mutant."""
    healthy = _run_probe(row, tmp_path / "healthy", SRC)
    assert healthy.returncode == 0, (
        f"{row['test']}: the probe fails on the healthy build, so the row measures nothing: "
        f"{healthy.stderr[-1200:]}")

    mutant_src = _mutant_source(tmp_path / "mutant", row)
    mutant = _run_probe(row, tmp_path / "mutant" / "run", mutant_src)
    assert mutant.returncode != 0, (
        f"{row['test']}: the probe still passes under '{row['name']}', so the row is not a gate")
    assert row["fails_with"] in mutant.stderr, (
        f"{row['test']}: the probe failed under '{row['name']}' with something other than "
        f"{row['fails_with']}: {mutant.stderr[-1200:]}")
