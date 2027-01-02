"""The public MCP tool contract: every registered tool described, typed, callable and refusing through the protocol.

C7.6 asks for every tool's *pass* and *refusal* through the protocol, not an existence check over
a hand-kept list.  The existing files own the parts this one does not repeat:

* ``tests/test_rules.py::test_every_refusal_has_a_negative_test`` maps every function in ``src/``
  that raises a ``Refusal`` to a test that drives it inside ``pytest.raises``;
* ``tests/test_tool_refusal_boundary.py`` parametrises the server's registry and proves each tool
  answers a malformed fixture with a ``{"refused": ...}`` **body** in-process;
* ``tests/test_mcp_stdio.py`` and ``tests/test_mcp_capabilities.py`` exercise a handful of tools
  over a real stdio session, and ``tests/test_tool_next_count.py`` pins the registration count.

What is missing, and what this file adds:

1. **The contract the protocol actually serves.**  Every tool in
   ``build_server(prerequisite_problems=[])._tool_manager._tools`` is counted and inspected:
   its name, non-empty description, input schema type, property names, required list and
   schema-versus-signature match.  The counts are measured from the live registry here rather
   than copied from prose: **123 tools, 504 parameter slots (288 required), 53 distinct
   structured parameter names over 60 tool x parameter slots** (27 array / 14 object / 12
   integer, taking a parameter's JSON type, or the first non-null branch of its ``anyOf``).
   ``slice`` (``str | dict``) resolves to its first branch (string) and is not structured by
   that rule; ``record_reading.reading`` (``dict | str``) resolves to object; ``screen_slices``
   (``int | str``) resolves to integer.  The shortest shipped tool description is 63 characters;
   the check requires at least 40, so an emptied description is red.
2. **A per-tool minimal valid call through the protocol.**  One real stdio server session lists
   the tools and calls each of the 123 registered tools with a schema-valid argument set built
   from a constructed fixture tree.  Each reply must be a JSON object in the tool's own shape:
   either a result object or the documented ``{"refused": <class>, "reason": <text>}`` body —
   never a schema/transport error and never a raw traceback.  The tools are parametrised by
   name over ``_tool_manager._tools`` so a tool added later joins the matrix without an edit.
3. **A per-tool refusal through the protocol.**  A second stdio session calls every tool against
   one constructed malformed tree; every tool outside the two-name allow-list must answer with
   the refusal body.  The two allow-listed tools are driven separately and must not refuse.  This
   is the protocol half of the property ``test_tool_refusal_boundary.py`` owns in-process.
4. **The refusal mapper, driven by a planted unmapped tool.**  The
   ``untested_refusals`` mapper from ``test_rules`` is fed a copy of the shipped server source
   with one planted ``@server.tool()`` function that raises a ``Refusal`` and has no negative
   test.  The mapper must report that tool, and the unmodified source must report none.

Rule 12 is executable below as ``MUTATIONS``: six textual patches over shipped source, each
applied to a private copy of the module and measured by the same probe the named test uses.
``MUTATIONS["tool-registered-with-no-refusal"]`` is the row the audit names for rank 16; the
other rows keep the schema/description, count, reply-shape and refusal-floor checks honest.
Every row asserts the anchor matches the shipped source exactly once, the probe passes on the
healthy copy and fails on the mutant copy, and the named test is a function in this module.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import inspect
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
FIX = TESTS / "fixtures"
SERVER_MODULE_NAME = "deixon_engine.mcp.server"

from deixon_engine.mcp import server as SERVER_MODULE  # noqa: E402
from deixon_engine.refine.begin import note_stateless  # noqa: E402

#: The server the wheel serves, built once: the contract denominator is what it registers.
SERVER = SERVER_MODULE.build_server(prerequisite_problems=[])
TOOLS = SERVER._tool_manager._tools

#: Measured from the live registry (asserted below, not copied blindly): see the module docstring.
TOOL_COUNT = 123
PARAM_SLOTS = 504
REQUIRED_SLOTS = 288
STRUCTURED_SLOTS = 60
STRUCTURED_NAMES = 53
STRUCTURED_BY_TYPE = {"array": 27, "object": 14, "integer": 12}
MIN_DESCRIPTION = 40

#: The two tools that read no state a refusal can come from, so they answer a pass on the
#: malformed fixture too.  Same pair as ``tests/test_tool_refusal_boundary.py``; the protocol
#: test below fails if a later tool joins them without being removed here.
ALLOWED_NO_REFUSAL = frozenset({"prerequisites", "driver_envelope_info"})

#: The run pool every server child and every in-process run-opening probe in this file uses:
#: hermetic under the calling test's tmp dir, so the admission never reads the host's volume or
#: another process's ledger.  The product's own floor is 17,860 MiB free (see
#: ``conftest.admitting_pool``); on a host below it every gated tool call waits out ``DX_POOL_WAIT``
#: and then refuses ``VolumeTooFull`` — 108 of the 123 tools open a run, so one matrix burns
#: 108 x 60 s and the gate dies.  These knobs admit at 617 MiB free (charge 296 + kept 320 +
#: reserve 1) with the slot count and entry budget at their product values; the matrix's measured
#: peak is 38 KiB in 60 entries, so no tool body can cross a quota here.  ``DX_POOL_WAIT`` is 0 as
#: in ``admitting_pool``: the hermetic pool is uncontended by construction (one sequential session),
#: so any wait would be this setup's own bug and must fail fast, not burn the gate.
POOL_ENV = {
    "DX_POOL_SLOTS": "6",
    "DX_RUN_TMP_MB": "256",
    "DX_RUN_TMP_ENTRIES": "200000",
    "DX_RUN_TMP_TICK": "5",
    "DX_TMP_RATE_MBPS": "8",
    "DX_KEPT_MB": "320",
    "DX_HOST_RESERVE_MB": "1",
    "DX_TMP_POOL_GB": "2",
    "DX_POOL_WAIT": "0",
}


def _pool_env(home: Path) -> dict[str, str]:
    """The hermetic pool rooted at ``home``: its pool, ledger and locks, nothing of the host's."""
    return {"DX_HOME": str(home), "DEIXON_RUN_POOL": str(home / "tmp"), **POOL_ENV}


@contextlib.contextmanager
def _hermetic_pool(home: Path):
    """Run one in-process probe against the hermetic pool, restoring the host's knobs afterwards."""
    saved = {key: os.environ.get(key) for key in ("DX_HOME", "DEIXON_RUN_POOL", *POOL_ENV)}
    os.environ.update(_pool_env(home))
    try:
        yield home
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1",
                                reason="opt-out for constrained runners")


# =====================================================================================================================
# Schema helpers and the contract checks
# =====================================================================================================================

def _tools(module) -> dict:
    """The tool registry a (possibly mutated) server module builds, with no prerequisite checkers."""
    return module.build_server(prerequisite_problems=[])._tool_manager._tools


def _schema_kind(schema: dict) -> str | None:
    """The JSON type a parameter's schema states: ``type``, or the first non-null ``anyOf`` branch."""
    if isinstance(schema.get("type"), str):
        return schema["type"]
    for branch in schema.get("anyOf", []):
        if branch.get("type") != "null":
            return branch.get("type")
    return None


def _structured_slots(tools: dict) -> dict[str, list[tuple[str, str]]]:
    """Structured parameters by name: the count the audit quotes as 51 names over 58 slots."""
    slots: dict[str, list[tuple[str, str]]] = {}
    for tool_name, tool in sorted(tools.items()):
        for param, schema in (tool.parameters.get("properties") or {}).items():
            kind = _schema_kind(schema)
            if kind in ("array", "object", "integer"):
                slots.setdefault(param, []).append((tool_name, kind))
    return slots


def schema_problems(tools: dict) -> list[str]:
    """Every problem with one tool's public schema, description and signature; empty when sound."""
    problems: list[str] = []
    for name, tool in sorted(tools.items()):
        where = f"tool {name!r}"
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            problems.append(f"{where}: name is not lower snake case")
        description = tool.description if isinstance(tool.description, str) else ""
        if len(description.strip()) < MIN_DESCRIPTION:
            problems.append(f"{where}: description is missing or shorter than {MIN_DESCRIPTION} characters")
        doc = inspect.getdoc(tool.fn) or ""
        if description.strip() != doc.strip():
            problems.append(f"{where}: served description differs from the function's docstring")
        schema = tool.parameters
        if not isinstance(schema, dict) or schema.get("type") != "object":
            problems.append(f"{where}: input schema is not an object schema")
            continue
        props = schema.get("properties")
        if not isinstance(props, dict):
            problems.append(f"{where}: input schema has no properties object")
            continue
        required = schema.get("required", [])
        if not isinstance(required, list) or len(required) != len(set(required)):
            problems.append(f"{where}: required list is not a unique list")
        if not set(required) <= set(props):
            problems.append(f"{where}: required names absent from properties: {sorted(set(required) - set(props))}")
        sig = inspect.signature(tool.fn)
        signature_params = {p for p in sig.parameters if p != "ctx"}
        if set(props) != signature_params:
            problems.append(f"{where}: schema properties {sorted(props)} != signature {sorted(signature_params)}")
        expected_required = {
            p for p, par in sig.parameters.items()
            if p != "ctx" and par.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            and par.default is inspect.Parameter.empty
        }
        if set(required) != expected_required:
            problems.append(f"{where}: required {sorted(required)} != signature-required {sorted(expected_required)}")
        for param, prop in props.items():
            if not isinstance(prop, dict) or _schema_kind(prop) not in (
                    "string", "integer", "number", "boolean", "array", "object"):
                problems.append(f"{where}: parameter {param!r} has no usable JSON type")
    return problems


def count_problems(tools: dict) -> list[str]:
    """Exact counts measured from this tree; a change in any one is a contract change to record."""
    problems: list[str] = []
    if len(tools) != TOOL_COUNT:
        problems.append(f"tool count is {len(tools)}, pinned {TOOL_COUNT}")
    props = sum(len(t.parameters.get("properties") or {}) for t in tools.values())
    required = sum(len(t.parameters.get("required") or []) for t in tools.values())
    if props != PARAM_SLOTS:
        problems.append(f"parameter slots is {props}, pinned {PARAM_SLOTS}")
    if required != REQUIRED_SLOTS:
        problems.append(f"required parameter slots is {required}, pinned {REQUIRED_SLOTS}")
    slots = _structured_slots(tools)
    total_slots = sum(len(v) for v in slots.values())
    if total_slots != STRUCTURED_SLOTS:
        problems.append(f"structured parameter slots is {total_slots}, pinned {STRUCTURED_SLOTS}")
    if len(slots) != STRUCTURED_NAMES:
        problems.append(f"distinct structured parameter names is {len(slots)}, pinned {STRUCTURED_NAMES}")
    by_type: dict[str, set[str]] = {}
    for param, entries in slots.items():
        for _tool, kind in entries:
            by_type.setdefault(kind, set()).add(param)
    got = {kind: len(names) for kind, names in sorted(by_type.items())}
    if got != STRUCTURED_BY_TYPE:
        problems.append(f"structured names by type is {got}, pinned {STRUCTURED_BY_TYPE}")
    return problems


def contract_problems(tools: dict) -> list[str]:
    return schema_problems(tools) + count_problems(tools)


def test_every_registered_tool_exposes_a_usable_schema_and_description():
    problems = schema_problems(TOOLS)
    assert not problems, "\n".join(problems)


def test_the_tool_parameter_and_structured_counts_match_the_shipped_schemas():
    problems = count_problems(TOOLS)
    assert not problems, "\n".join(problems)


# =====================================================================================================================
# The constructed fixture for the protocol calls
# =====================================================================================================================

def _contract_fixture(base: Path) -> dict:
    """A constructed project with code, git history, TLA+/Alloy files, specs-R/I and state.

    The minimal valid calls below name these paths; a tool that needs a file finds one here, and
    one that still refuses says so in the documented refusal body rather than a schema error.
    """
    tree = base / "shop"
    shutil.copytree(FIX / "shop", tree)

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=str(tree), check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-qm", "contract fixture")

    specs = tree / "specs"
    specs.mkdir()
    shutil.copy(FIX / "clean" / "Reservation.tla", specs / "Reservation.tla")
    shutil.copy(FIX / "clean" / "Reservation.cfg", specs / "Reservation.cfg")
    shutil.copy(FIX / "clean" / "shipping.als", specs / "shipping.als")
    (tree / "requirements.md").write_text("R1. Employees submit expenses.\nR2. Managers approve expenses.\n")
    shutil.copytree(FIX / "workflow_scenarios" / "vacuous-carry" / "specs-r", tree / "specs-r")
    shutil.copytree(FIX / "workflow_scenarios" / "vacuous-carry" / "specs-i", tree / "specs-i")
    (tree / "refine").mkdir()
    for name in ("library.als", "library.md"):
        shutil.copy(FIX / "refine" / name, tree / "refine" / name)
    (tree / "thread.md").write_text("# A conversation\n\n## 2026-01-01 reply one\nhello there\n")
    (tree / "egm.md").write_text("# EGM\n## Step\n- requirement one\n")
    (tree / "intent.json").write_text(json.dumps({"kind": "feature", "prose": "add a feature", "items": []}))
    (tree / "change.diff").write_text("--- a/shop/notify/sender.py\n+++ b/shop/notify/sender.py\n@@ -1,1 +1,1 @@\n")
    (tree / "harness.py").write_text("def setup(copies):\n    return {}\n")
    (tree / ".deixon").mkdir(exist_ok=True)
    (tree / ".deixon" / "Spec.tla").write_text((specs / "Reservation.tla").read_text())
    (tree / ".deixon" / "Spec.cfg").write_text((specs / "Reservation.cfg").read_text())
    (tree / ".deixon" / "Model.als").write_text((specs / "shipping.als").read_text())

    from deixon_engine.compose.interfaces import bind_client, publish_interface
    from deixon_engine.index.python import build_index
    from deixon_engine.workflow.active import record_active

    module = tree / "shop" / "inventory" / ".deixon" / "Inventory.tla"
    cfg = tree / "shop" / "inventory" / ".deixon" / "Inventory.cfg"
    interface = tree / ".deixon" / "interfaces" / "shop.inventory" / "Inventory_Iface.tla"
    publish_interface(build_index(tree), ("shop.inventory",), interface, module_spec=module)
    bind_client(tree, "shop.inventory", "shop.notify")
    record_active(tree, module=str(tree / "specs-r" / "Vault.tla"),
                  cfg=str(tree / "specs-r" / "Vault.cfg"),
                  requirements=str(tree / "specs-r" / "requirements.md"))
    note_stateless(str(tree), "the MCP tool contract test drives one minimal valid call per tool")
    return {
        "base": base,
        "tree": tree,
        "repo": tree,
        "module": module,
        "cfg": cfg,
        "model": specs / "shipping.als",
        "interface": interface,
        "specs_r_module": tree / "specs-r" / "Vault.tla",
        "specs_r_cfg": tree / "specs-r" / "Vault.cfg",
        "specs_i_root": tree / "specs-i",
        "requirements": tree / "requirements.md",
        "store": tree / "golden.json",
        "issue_bundle": tree / ".deixon" / "issue-bundle",
        "intent_path": tree / "intent.json",
        "diff_path": tree / "change.diff",
    }


def _minimal_value(tool: str, name: str, prop: dict, fx: dict):
    """One required argument, filled with a schema-valid value from the constructed fixture."""
    tree = fx["tree"]
    if name in ("root", "base_root", "head_root"):
        return str(tree)
    if name == "specs_i_root":
        return str(fx["specs_i_root"])
    if name == "repo":
        return str(fx["repo"])
    if name == "pkg":
        return "shop"
    if name == "specs_r_module":
        return str(fx["specs_r_module"])
    if name == "specs_r_cfg":
        return str(fx["specs_r_cfg"])
    if name in ("module", "spec", "base_spec"):
        return str(fx["module"])
    if name in ("cfg", "specs_r_cfg"):
        return str(fx["cfg"])
    if name in ("model", "base_model", "head_model"):
        return str(fx["model"])
    if name == "alloy_model":
        return str(fx["model"])
    if name == "requirements":
        return str(fx["requirements"])
    if name == "interface":
        return str(fx["interface"])
    if name == "module_spec":
        return str(fx["module"])
    if name == "store":
        if tool in ("golden_approve", "golden_review", "golden_run"):
            return str(fx["store"])
        return str(tree / "store.json")
    if name == "bundle":
        if tool in ("redact_issue_bundle", "review_issue_bundle", "file_issue", "verify_issue_repro"):
            return str(fx["issue_bundle"])
        return "shop.inventory"
    if name == "out_dir":
        return str(tree / "out")
    if name == "path":
        if tool == "read_thread_source":
            return "thread.md"
        return str(tree / "specs" / "Reservation.tla")
    if name == "intent_path":
        return str(fx["intent_path"])
    if name == "diff_path":
        return str(fx["diff_path"])
    if name in ("base", "ref", "head", "base_ref", "head_ref"):
        return "HEAD"
    if name == "provider":
        return "shop.inventory"
    if name == "version":
        return "1.0"
    if name == "client":
        return "shop.notify"
    if name == "feature":
        return "feat-one"
    if name == "split_module":
        return str(tree / "specs" / "ReservationSplit.tla")
    if name == "service":
        return "shop"
    if name == "profile":
        return "dev"
    if name == "dimension":
        return "python_runtime"
    if name == "kind":
        if tool == "ask_user":
            return "custom"
        if tool == "reader_brief":
            return "restate"
        if tool == "read_sdd_source":
            return "spec-kit"
        return "review"
    if name == "text":
        return "a report draft without solver syntax"
    if name == "tool":
        return "tla_check"
    if name == "error":
        return "a failure"
    if name == "question":
        return "Is the pool shared?"
    if name == "fingerprint":
        return "f" * 64
    if name == "disposition":
        return "fixed"
    if name == "who":
        return "a person"
    if name == "round":
        return "r1"
    if name == "reason":
        return "a reason"
    if name == "finding":
        return "1"
    if name == "entry":
        return "E0" if tool == "archive_specs_r" else "run.py"
    if name == "harness":
        return "harness.py"
    if name == "stub":
        return "1"
    if name == "item":
        return "I1"
    if name == "wording":
        return "one requirement"
    if name == "class_ref":
        return "shop.notify.Sender"
    if name == "pattern":
        return "access-control"
    if name == "name":
        return "thread"
    if name == "enabled":
        return True
    if name == "view":
        return "evidence"
    if name == "adapter":
        return str(tree / "harness.py")
    if name == "action":
        return "status" if tool == "judge_setup" else "Read"
    if name == "assumed" or name == "published":
        return str(tree / "specs" / "Reservation.tla")
    if name == "intent":
        return "add a feature"
    if name == "baseline":
        return "b" * 64
    if name == "proposal":
        return "P1"
    if name == "chosen":
        return []
    if name == "requirement_ids":
        return ["R1"]
    if name == "readings":
        return []
    if name == "readers":
        return 1
    if name == "constants":
        return {"MaxStock": "3"}
    if name == "report":
        return {}
    if name == "reading":
        return {}
    if name == "location" or name == "module_name":
        return "x"
    if name == "title":
        return "a title"
    if name == "top":
        return 10
    if name == "top_idioms":
        return 25
    if name == "limit":
        return 20
    if name == "budget":
        return 3
    if name == "page":
        return 1
    if name == "max_commits":
        return 50
    if name == "screen_slices":
        return 5
    if name == "depth_fraction":
        return 0.15
    if name == "depth_max":
        return 10
    if name == "reserved_severity_slot":
        return True
    kind = _schema_kind(prop)
    return {"string": "", "integer": 0, "number": 0.0, "boolean": False,
            "array": [], "object": {}}.get(kind, "")


def _minimal_arguments(tool, fx: dict) -> dict:
    props = tool.parameters.get("properties") or {}
    return {name: _minimal_value(tool.name, name, props.get(name, {}), fx)
            for name in tool.parameters.get("required", [])}


def _reply_problems(name: str, reply: dict) -> list[str]:
    """A protocol reply must be the tool's own JSON shape: result object or refusal body."""
    problems = []
    if "exception" in reply:
        return [f"{name}: protocol call raised {reply['exception']}"]
    if reply.get("is_error"):
        return [f"{name}: protocol call answered an error result: {reply.get('text', '')[:300]}"]
    body = reply.get("body")
    if not isinstance(body, dict):
        return [f"{name}: protocol reply is not a JSON object: {reply.get('text', '')[:300]}"]
    if "refused" in body:
        if not isinstance(body.get("refused"), str) or not body["refused"]:
            problems.append(f"{name}: refusal body has no refused name: {body}")
        reason = body.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            problems.append(f"{name}: refusal body has no reason: {body}")
        elif "Traceback (most recent call last)" in reason:
            problems.append(f"{name}: refusal body leaked a traceback: {body}")
    return problems


def _refusal_problems(name: str, reply: dict) -> list[str]:
    problems = _reply_problems(name, reply)
    if problems:
        return problems
    body = reply["body"]
    if "refused" not in body:
        return [f"{name}: did not answer a refusal body: {body}"]
    return []


# =====================================================================================================================
# Protocol fixtures: one real stdio session each, results read per tool below
# =====================================================================================================================

def _server_parameters(src: Path | None = None, *, home: Path):
    from mcp.client.stdio import StdioServerParameters
    return StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                 env={**os.environ, "PYTHONPATH": str(src or SRC), "DX_MEM_LIMIT_MB": "0",
                                      **_pool_env(home)},
                                 cwd=str(ROOT))


def _malformed_tree(root: Path) -> None:
    d = root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "golden.json").write_text("{not json at all\n")
    (d / "sim-log.jsonl").write_text("{not json}\n")
    (d / "Spec.tla").write_text("---- MODULE Spec ----\nthis is not tla {{{ broken\n")
    (d / "Spec.cfg").write_text("INIT !!! broken cfg\n")
    (d / "Model.als").write_text("module Model { this is not alloy\n")
    (d / "questions.jsonl").write_text('{"id": "q1"}\nnot json\n')
    (d / "answers.yaml").write_text("a: [unclosed\n  b: :\n")


def _refusal_fixture(base: Path) -> dict:
    """The malformed fixture ``test_tool_refusal_boundary.py`` uses, rebuilt for the protocol call."""
    from deixon_engine.registry.folder import create_registry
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
    note_stateless(str(repo), "the MCP tool contract test drives one refusal call per tool")
    note_stateless(str(app), "the MCP tool contract test drives one refusal call per tool")
    return {"repo": repo, "app": app, "registry": registry}


def _refusal_arguments(tool, fx: dict) -> dict:
    if tool.name == "read_skill":
        return {"name": "no-such-skill"}

    def value(name: str, prop: dict):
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
        kind = _schema_kind(prop)
        return {"string": "", "integer": 0, "number": 0.0, "boolean": False,
                "array": [], "object": {}}.get(kind, "")

    props = tool.parameters.get("properties") or {}
    return {name: value(name, props.get(name, {})) for name in tool.parameters.get("required", [])}


async def _call_matrix(fx: dict, arguments_for, *, person: bool, home: Path) -> dict:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import stdio_client

    async def answer(_ctx, _params):
        import mcp.types as mt
        return mt.ElicitResult(action="accept", content={"answer": "yes"})

    out = {"listed": [], "replies": {}}
    async with stdio_client(_server_parameters(home=home)) as (read, write):
        callbacks = {"elicitation_callback": answer} if person else {}
        async with ClientSession(read, write, **callbacks) as session:
            await session.initialize()
            out["listed"] = (await session.list_tools()).tools
            for name in sorted(TOOLS):
                tool = TOOLS[name]
                args = arguments_for(tool, fx)
                try:
                    result = await session.call_tool(name, args)
                except BaseException as exc:  # noqa: BLE001 - an escape is the failure this file measures
                    out["replies"][name] = {"exception": f"{type(exc).__name__}: {exc}", "args": args}
                    continue
                text = "".join(getattr(block, "text", "") for block in (result.content or []))
                try:
                    body = json.loads(text)
                except ValueError:
                    body = None
                out["replies"][name] = {"is_error": bool(result.is_error), "text": text,
                                        "body": body, "args": args}
    return out


@pytest.fixture(scope="module")
def protocol_contract(tmp_path_factory) -> dict:
    """One session lists all tools and makes one minimal valid call to each of the 123."""
    base = tmp_path_factory.mktemp("mcp-tool-contract")
    fx = _contract_fixture(base)
    home = base / "pool-home"
    out = asyncio.run(_call_matrix(fx, _minimal_arguments, person=True, home=home))
    assert (home / "tmp" / ".pool").is_file(), "the protocol server did not use the hermetic pool"
    return out


@pytest.fixture(scope="module")
def protocol_refusals(tmp_path_factory) -> dict:
    """One session calls all 123 tools against one malformed fixture."""
    base = tmp_path_factory.mktemp("mcp-tool-refusal")
    fx = _refusal_fixture(base)
    home = base / "pool-home"
    out = asyncio.run(_call_matrix(fx, _refusal_arguments, person=True, home=home))
    assert (home / "tmp" / ".pool").is_file(), "the protocol server did not use the hermetic pool"
    return out


# =====================================================================================================================
# Protocol tests (per-tool parametrisation over the registry)
# =====================================================================================================================

def test_tools_list_over_the_protocol_serves_the_same_contract(protocol_contract):
    listed = protocol_contract["listed"]
    by_name = {tool.name: tool for tool in listed}
    assert len(listed) == TOOL_COUNT, f"tools/list served {len(listed)} tools, pinned {TOOL_COUNT}"
    assert set(by_name) == set(TOOLS)
    for name, tool in sorted(TOOLS.items()):
        served = by_name[name]
        assert served.description == tool.description, name
        assert served.input_schema == tool.parameters, name


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_every_registered_tool_accepts_a_minimal_valid_call_and_replies_in_its_own_shape(
        name, protocol_contract):
    """A schema-valid minimal call through the protocol answers a JSON result or refusal body."""
    reply = protocol_contract["replies"].get(name)
    assert reply is not None, f"{name} was never called through the protocol"
    assert reply["args"].keys() == set(TOOLS[name].parameters.get("required", [])), name
    problems = _reply_problems(name, reply)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("name", sorted(ALLOWED_NO_REFUSAL))
def test_the_allow_listed_tools_do_not_refuse_through_the_protocol(name, protocol_refusals):
    reply = protocol_refusals["replies"].get(name)
    assert reply is not None, f"{name} was never called through the protocol"
    problems = _reply_problems(name, reply)
    assert not problems, "\n".join(problems)
    assert "refused" not in reply["body"], f"{name} refused; remove it from ALLOWED_NO_REFUSAL"


def test_the_protocol_matrices_cover_every_registered_tool(protocol_contract, protocol_refusals):
    assert set(protocol_contract["replies"]) == set(TOOLS)
    assert set(protocol_refusals["replies"]) == set(TOOLS)
    assert ALLOWED_NO_REFUSAL <= set(TOOLS)


# The refusal test is parametrised over the driven set explicitly, not every tool; pytest fixes
# parameters at collection time, so the driven set is derived once here from the registration.
DRIVEN = tuple(sorted(set(TOOLS) - ALLOWED_NO_REFUSAL))


@pytest.mark.parametrize("name", DRIVEN)
def test_every_driven_tool_answers_a_refusal_through_the_protocol(name, protocol_refusals):
    """Every tool outside the allow-list answers a malformed fixture with ``{"refused": ...}``."""
    reply = protocol_refusals["replies"].get(name)
    assert reply is not None, f"{name} was never called through the protocol"
    problems = _refusal_problems(name, reply)
    assert not problems, "\n".join(problems)


# =====================================================================================================================
# The refusal mapper, driven by a planted unmapped tool
# =====================================================================================================================

#: The insertion point and planted tool text shared by the mapper test and the mutation row: a
#: registered tool that raises a Refusal and has no negative test anywhere under tests/.
PLANT_ANCHOR = "    @server.tool()\n    def prerequisites() -> dict:"
PLANT_TOOL = (
    "    @server.tool()\n"
    "    def planted_contract_tool(root: str) -> dict:\n"
    "        \"\"\"A planted tool registered with no refusal negative test.\"\"\"\n"
    "        raise OperationRefused('planted: this tool refuses and no test drives it')\n"
    "\n"
)


def refusal_mapper_gaps(server_source: str, test_sources: list[str]) -> set[str]:
    from test_rules import untested_refusals
    return untested_refusals([server_source], test_sources)


def _test_sources() -> list[str]:
    return [p.read_text(errors="replace") for p in sorted(TESTS.rglob("test_*.py"))]


def test_the_refusal_mapper_reports_a_planted_unmapped_tool():
    source = (SRC / "deixon_engine/mcp/server.py").read_text(encoding="utf-8")
    tests = _test_sources()
    assert refusal_mapper_gaps(source, tests) == set(), \
        "a refusal-raising function in the shipped server has no negative test"
    assert source.count(PLANT_ANCHOR) == 1
    planted = source.replace(PLANT_ANCHOR, PLANT_TOOL + PLANT_ANCHOR, 1)
    assert planted != source
    gaps = refusal_mapper_gaps(planted, tests)
    # ``build_server`` encloses every decorated handler in this module; the mapper reports it too
    # because the planted handler's raise is in its AST subtree.  The planted tool itself is the
    # regression this check exists to catch.
    assert "planted_contract_tool" in gaps, f"the planted unmapped tool was not reported: {sorted(gaps)}"


# =====================================================================================================================
# The MCP blend pole refusal carries the measured composition inside the refusal body
# =====================================================================================================================

def _pole_tree(base: Path, *, instruction_only: bool = False) -> Path:
    """A review-root at a pole: code-only (0% instructions) by default, or instruction-only (100%)."""
    tree = base / ("pole-instruction-only" if instruction_only else "pole-code-only")
    tree.mkdir(parents=True, exist_ok=True)
    if instruction_only:
        (tree / "AGENTS.md").write_text("### Thing\n\n- `root` must be a path.\n")
    else:
        (tree / "package.json").write_text('{"name": "pole", "main": "index.js"}\n')
        (tree / "index.js").write_text("module.exports = () => 1;\n")
    return tree


def _pole_refusal_body(server_module, tree: Path) -> dict:
    note_stateless(str(tree), "the pole refusal test drives instruction_slices after a note_stateless")
    with _hermetic_pool(tree.parent / "pool-home"):
        server = server_module.build_server(prerequisite_problems=[])
        result = asyncio.run(server.call_tool("instruction_slices", {"root": str(tree)}))
    assert not result.is_error, f"instruction_slices answered a transport error: {result}"
    text = "".join(getattr(block, "text", "") for block in (result.content or []))
    return json.loads(text)


@pytest.mark.parametrize(("instruction_only", "refusal_name", "percentage"), [
    (False, "no-instruction-half", 0),
    (True, "no-code-half", 100),
])
def test_instruction_slices_pole_refusal_carries_the_measured_composition(
        tmp_path, instruction_only, refusal_name, percentage):
    """A direct call at a pole returns the refusal body with the measured composition inside it.

    The explicit pole branch in ``server.instruction_slices`` is the only path that carries the
    composition; without it the ``BlendRefused`` the slice raises is mapped by the refusal floor to
    a body with no composition."""
    body = _pole_refusal_body(SERVER_MODULE, _pole_tree(tmp_path, instruction_only=instruction_only))
    assert body.get("refused") == "BlendRefused", body
    assert isinstance(body.get("reason"), str) and body["reason"].strip(), body
    composition = body.get("composition")
    assert isinstance(composition, dict), f"the pole refusal body dropped the composition: {body}"
    assert composition.get("verdict") == "REFUSED", composition
    assert composition.get("refusal") == refusal_name, composition
    assert composition.get("blend_percentage") == percentage, composition


# =====================================================================================================================
# Break-verification: each row applied to a private copy of its module, probed both ways
# =====================================================================================================================

_SERIAL = itertools.count()


def _load_mutant(source_text: str, workspace: Path):
    """Import ``source_text`` as a private sibling of the server module under a unique name."""
    unique = f"deixon_engine.mcp._contract_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def _unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


def _probe_schema(row: dict, source_text: str, workspace: Path) -> None:
    module = _load_mutant(source_text, workspace)
    try:
        problems = contract_problems(_tools(module))
        assert not problems, f"{row['test']} stayed green: {problems[:3]}"
    finally:
        _unload(module)


def _probe_mapper(row: dict, source_text: str, workspace: Path) -> None:
    gaps = refusal_mapper_gaps(source_text, _test_sources())
    assert not gaps, f"{row['test']} stayed green: unmapped refusal tools {sorted(gaps)}"


def _probe_reply_shape(row: dict, source_text: str, workspace: Path) -> None:
    module = _load_mutant(source_text, workspace)
    try:
        server = module.build_server(prerequisite_problems=[])
        result = asyncio.run(server.call_tool("prerequisites", {}))
        text = "".join(getattr(block, "text", "") for block in (result.content or []))
        try:
            body = json.loads(text)
        except ValueError:
            body = None
        reply = {"is_error": bool(result.is_error), "text": text, "body": body}
        problems = _reply_problems("prerequisites", reply)
        assert not problems, f"{row['test']} stayed green: {problems}"
    finally:
        _unload(module)


def _probe_refusal_floor(row: dict, source_text: str, workspace: Path) -> None:
    module = _load_mutant(source_text, workspace)
    try:
        root = workspace / "tree"
        state = root / ".deixon" / "stateless.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.symlink_to(root / "no-such-dir" / "target")  # writing the bypass raises FileNotFoundError
        with _hermetic_pool(workspace / "pool-home"):
            server = module.build_server(prerequisite_problems=[])
            try:
                result = asyncio.run(server.call_tool("note_stateless",
                                                       {"root": str(root), "reason": "floor probe"}))
            except BaseException as exc:  # noqa: BLE001
                raise AssertionError(f"{row['test']} stayed green: refusal escaped as {type(exc).__name__}: {exc}")
        text = "".join(getattr(block, "text", "") for block in (result.content or []))
        body = json.loads(text)
        assert body.get("refused"), f"{row['test']} stayed green: no refusal body: {body}"
    finally:
        _unload(module)


def _probe_pole_refusal_composition(row: dict, source_text: str, workspace: Path) -> None:
    module = _load_mutant(source_text, workspace)
    try:
        body = _pole_refusal_body(module, _pole_tree(workspace))
        composition = body.get("composition")
        assert body.get("refused") == "BlendRefused" and isinstance(composition, dict), (
            f"{row['test']} stayed green: the pole refusal body dropped the composition: {body}")
    finally:
        _unload(module)


#: name -> the row the audit site names and the rows that keep every other check able to fail.
MUTATIONS = {
    "tool-registered-with-no-refusal": {
        "file": "deixon_engine/mcp/server.py",
        "old": PLANT_ANCHOR,
        "new": PLANT_TOOL + PLANT_ANCHOR,
        "test": "test_the_refusal_mapper_reports_a_planted_unmapped_tool",
        "probe": _probe_mapper,
        "note": "a registered tool that raises a Refusal and has no negative test is reported by the mapper",
    },
    "tool-description-shortened": {
        "file": "deixon_engine/mcp/server.py",
        "old": '        """What this clone holds and lacks: absent imports, shallow/sparse/partial clone, the denominator."""',
        "new": '        """x"""',
        "test": "test_every_registered_tool_exposes_a_usable_schema_and_description",
        "probe": _probe_schema,
        "note": "a tool's served description drops below the contract's minimum length",
    },
    "tool-parameter-added": {
        "file": "deixon_engine/mcp/server.py",
        "old": "    def check_pins(root: str) -> dict:",
        "new": "    def check_pins(root: str, extra: str = \"x\") -> dict:",
        "test": "test_the_tool_parameter_and_structured_counts_match_the_shipped_schemas",
        "probe": _probe_schema,
        "note": "the parameter slot count moves without the pinned count being updated",
    },
    "tool-replies-not-json": {
        "file": "deixon_engine/mcp/server.py",
        "old": '        return {"ok": not problems, "problems": problems}',
        "new": '        return "not a JSON object"',
        "test": "test_every_registered_tool_accepts_a_minimal_valid_call_and_replies_in_its_own_shape",
        "probe": _probe_reply_shape,
        "note": "a tool's reply stops being a JSON object, which the minimal-call probe refuses",
    },
    "refusal-floor-dropped": {
        "file": "deixon_engine/mcp/server.py",
        "old": "    server.tool = _refusing_tools(server.tool)\n",
        "new": "    server.tool = server.tool     # mutation: tools are registered with no refusal floor\n",
        "test": "test_every_driven_tool_answers_a_refusal_through_the_protocol",
        "probe": _probe_refusal_floor,
        "note": "a raised OSError reaches the caller as an execution error instead of a refusal body",
    },
    "pole-refusal-drops-composition": {
        "file": "deixon_engine/mcp/server.py",
        "old": '            if measured["verdict"] == "REFUSED":\n',
        "new": "            if False:   # mutation: the pole refusal drops the composition\n",
        "test": "test_instruction_slices_pole_refusal_carries_the_measured_composition",
        "probe": _probe_pole_refusal_composition,
        "note": "a pole refusal falls through to the BlendRefused floor body with no composition inside it",
    },
}


def _this_modules_source() -> str:
    return Path(__file__).read_text(encoding="utf-8")


def test_every_mutation_names_a_test_this_module_defines():
    source = _this_modules_source()
    missing = sorted({row["test"] for row in MUTATIONS.values()
                      if f"def {row['test']}(" not in source})
    assert not missing, f"MUTATIONS name tests not defined here: {missing}"


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_every_mutation_row_bites(name, tmp_path):
    """Each row's old text matches once, and its probe passes on healthy source and fails on the copy."""
    row = MUTATIONS[name]
    source = (SRC / row["file"]).read_text(encoding="utf-8")
    assert source.count(row["old"]) == 1, (
        f"{name}: old text matches {source.count(row['old'])} times, not once: the row no longer describes "
        "this build")
    patched = source.replace(row["old"], row["new"], 1)
    assert patched != source

    healthy_workspace = tmp_path / "healthy"
    healthy_workspace.mkdir()
    row["probe"](row, source, healthy_workspace)

    mutant_workspace = tmp_path / "mutant"
    mutant_workspace.mkdir()
    with pytest.raises(AssertionError):
        row["probe"](row, patched, mutant_workspace)
