"""The skills policy's tool sentence is counted from the source, not hand-written.

``docs/developer/skills-policy.md`` says how many tools hand the agent a ``next`` step. Both numbers
are read off the source here, because a hand-written total beside named sources drifts the first time
a tool is added (the tool count has already moved from 113 to 114 with the thread digest, then 115 with
``record_disposition``, then 116 with ``read_lean_source``, then 117 with ``instruction_slices``, then 118 with ``propose_contracts``, then 119 with ``refine_intent``).

What the two counts mean, so each is decidable without running a tool:

* a **tool** is a function ``build_server`` registers with ``@server.tool()``. The registration table
  *is* the decorator list, and it holds the same set the MCP tool manager serves.
* a **response builder** is a function whose own body (a nested def is its own scope) builds a
  top-level ``"next"`` key — a dict literal's key, or a ``reply["next"] = ...`` — so a reply that
  carries that dict carries the next step at its top level.
* a tool **returns ``next``** when its own body hands a response builder's dict back whole
  (``return builder(...)``) or merges it at the reply's top level (``**builder(...)`` in a reply dict,
  or as ``**`` kwargs to a helper that spreads them into the reply, as ``set_scan_policy`` does).

A call-graph reachability count was rejected as the definition: it credits ``run_fresh_readers``,
whose reader's builder dict lands under ``restated`` rather than at the top level of the reply, and it
credits every tool that *dispatches* to ``_judge_setup_status`` by tool name, which none of those
tools returns. Both lists below are pinned, so a tool that starts (or stops) carrying ``next`` fails
with the tool named, next to the sentence that has to change with it.

The counts on the landed tree are 123 tools and 36 that return ``next``. The thread digest (E7) moved
both: ``read_thread_source`` is one more registration, and it returns its builder whole — its reply is
``{"path": rel, "changed": None, **body}`` where ``body`` is ``thread_index``'s dict (or the slice
read's), whose ``next`` is a key of that dict, so it lands at the top level of the reply rather than
under a sub-key. ``thread_index`` is a new builder beside it (the six became eight). E7's own
sentence said ``7 of 114``: the 114 was right, the 7 counted a *builder* as a tool, which is the
conflation this test exists to end.
"""

import ast
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PACKAGE = SRC / "deixon_engine"
POLICY = ROOT / "docs" / "developer" / "skills-policy.md"
SERVER = "deixon_engine.mcp.server"
FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)

#: The response builders: (module, function) whose own body builds a top-level ``"next"``.
NEXT_BUILDERS = frozenset({
    ("deixon_engine.integrations.egm", "export_for_egm"),
    ("deixon_engine.integrations.egm", "read_egm_source"),
    ("deixon_engine.integrations.lean", "read_lean_source"),
    ("deixon_engine.integrations.thread", "read_thread_source"),
    ("deixon_engine.integrations.thread", "thread_index"),
    ("deixon_engine.mcp.server", "_judge_setup_status"),
    ("deixon_engine.mcp.server", "_paused_for_discussion"),
    ("deixon_engine.mcp.server", "census_report"),
    ("deixon_engine.mcp.server", "choose_slices"),
    ("deixon_engine.mcp.server", "coverage"),
    ("deixon_engine.mcp.server", "generate_skeleton"),
    ("deixon_engine.mcp.server", "lazy_check"),
    ("deixon_engine.mcp.server", "open_questions"),
    ("deixon_engine.mcp.server", "propose_deployment_model"),
    ("deixon_engine.mcp.server", "propose_slices"),
    ("deixon_engine.mcp.server", "refine_done"),
    ("deixon_engine.refine.readings", "record_reading"),
    ("deixon_engine.review.diff", "review"),
    ("deixon_engine.survey.firstlook", "status"),
})

#: The tools whose reply can carry one: 20 spread ``_paused_for_discussion`` into the reply dict,
#: ``set_scan_policy`` passes it to its ``written`` helper as ``**`` kwargs, ``lazy_check``,
#: ``propose_slices``, ``generate_skeleton``, ``propose_deployment_model``, ``census_report``,
#: ``choose_slices``, ``coverage``, ``refine_done`` and ``open_questions`` build their own, and five return an import whole
#: (``read_egm_source``, ``export_for_egm``, ``read_thread_source``, ``record_reading``,
#: ``first_look_status``). The thread
#: reader's response is ``{"path": rel, "changed": None, **body}`` and ``body`` (``thread_index`` or the
#: slice read) carries ``next`` as its own key, so the next step lands at the top level of the reply.
NEXT_TOOLS = frozenset({
    "accept_intent_item", "accept_recovered", "answer_question", "answer_sharing_question",
    "ask_deployment_question", "ask_user", "assume_worst_case", "census_report", "choose_evidence_policy",
    "choose_judge", "choose_slices", "confirm_deployment_model", "coverage", "drop_recovered",
    "export_for_egm", "file_issue", "first_look_status", "generate_skeleton", "golden_approve",
    "golden_review", "judge_setup", "lazy_check", "open_questions", "override_block", "override_regen",
    "promote_interface", "propose_deployment_model", "propose_slices", "read_egm_source", "read_lean_source",
    "read_thread_source", "record_reading", "refine_done", "set_scan_policy", "waive_property",
    "withdraw_finding",
})

#: Stickiness S1: the floor under the pinned set. The pin above fails when a tool stops carrying
#: ``next`` without its row being touched; this fails when the set itself is bargained down.
NEXT_FLOOR = 27

TOOL_COUNT = 123


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _own_body(function: ast.AST):
    """Every node in the function's own body; a nested def is kept out (its body is its own scope)."""
    out, stack = [], list(function.body)
    while stack:
        node = stack.pop()
        out.append(node)
        if not isinstance(node, FUNC):
            stack.extend(ast.iter_child_nodes(node))
    return out


def _builds_next(function: ast.AST) -> bool:
    for node in _own_body(function):
        if isinstance(node, FUNC):
            continue
        if isinstance(node, ast.Dict) and any(isinstance(key, ast.Constant) and key.value == "next"
                                              for key in node.keys):
            return True
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AugAssign):
            targets = [node.target]
        else:
            targets = []
        for target in targets:
            if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) \
                    and target.slice.value == "next":
                return True
    return False


def _handed_back(function: ast.AST):
    """(kind, call) for the builders' results this function's own body hands back or merges whole."""
    out = []
    for node in _own_body(function):
        if isinstance(node, FUNC):
            continue
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
            out.append(("return", node.value))
        if isinstance(node, ast.Dict):
            out += [("spread", value) for key, value in zip(node.keys, node.values)
                    if key is None and isinstance(value, ast.Call)]
        if isinstance(node, ast.Call):
            out += [("kwargs", keyword.value) for keyword in node.keywords
                    if keyword.arg is None and isinstance(keyword.value, ast.Call)]
    return out


@lru_cache(maxsize=1)
def _package() -> tuple[dict[str, dict[str, ast.AST]], dict[str, dict[str, list[tuple[str, str]]]]]:
    """Every module's own functions by name, and the names each module imports from where."""
    functions: dict[str, dict[str, ast.AST]] = {}
    imports: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        module = _module_name(path)
        package = module.rsplit(".", 1)[0] if "." in module else ""
        functions[module], imports[module] = {}, {}
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, FUNC):
                functions[module].setdefault(node.name, node)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".") if package else []
                    base = ".".join(parts[:len(parts) - node.level + 1] + ([base] if base else []))
                for alias in node.names:
                    imports[module].setdefault(alias.asname or alias.name, []).append((base, alias.name))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports[module].setdefault(alias.asname or alias.name.split(".")[0], []) \
                        .append((alias.name, ""))
    return functions, imports


@lru_cache(maxsize=1)
def registered_tools() -> dict[str, ast.AST]:
    """The registration table: every function ``build_server`` decorates with ``@server.tool()``."""
    path = PACKAGE / "mcp" / "server.py"
    tools = {}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, FUNC):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute) \
                        and decorator.func.attr == "tool":
                    tools[node.name] = node
    return tools


@lru_cache(maxsize=1)
def next_builders() -> frozenset[tuple[str, str]]:
    functions, _ = _package()
    return frozenset((module, name) for module, names in functions.items()
                     for name, function in names.items() if _builds_next(function))


def _targets(module: str, call: ast.Call) -> list[tuple[str, str]]:
    """(module, function) the call names, resolved through this module's own defs and its imports."""
    functions, imports = _package()
    if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
        for imported_module, name in imports[module].get(call.func.value.id, []):
            whole = imported_module + ("." + name if name else "")
            if call.func.attr in functions.get(whole, {}):
                return [(whole, call.func.attr)]
        return []
    if not isinstance(call.func, ast.Name):
        return []
    if call.func.id in functions[module]:
        return [(module, call.func.id)]
    return [(imported_module, name) for imported_module, name in imports[module].get(call.func.id, [])
            if name in functions.get(imported_module, {})]


@lru_cache(maxsize=1)
def tools_returning_next() -> frozenset[str]:
    builders = next_builders()
    out = set()
    for name, function in registered_tools().items():
        handed_back = [target for _, call in _handed_back(function) for target in _targets(SERVER, call)]
        if (SERVER, name) in builders or any(target in builders for target in handed_back):
            out.add(name)
    return frozenset(out)


def policy_counts() -> tuple[int, int, int]:
    """The ``next`` count, the tool count and the builder count the policy's sentence claims."""
    text = POLICY.read_text(encoding="utf-8")
    sentence = re.search(r"(\d+) of (\d+) tools return `next`", text)
    assert sentence, "the policy no longer states a '<count> of <total> tools return `next`' sentence"
    builders = re.search(r"the (\d+) response builders", text)
    assert builders, "the policy no longer names a '<count> response builders' sentence"
    return int(sentence.group(1)), int(sentence.group(2)), int(builders.group(1))


def test_the_registration_table_holds_the_documented_tool_count():
    from deixon_engine.mcp.server import build_server
    served = build_server(prerequisite_problems=[])._tool_manager._tools
    assert len(registered_tools()) == TOOL_COUNT
    assert set(served) == set(registered_tools()), "the decorator table and the served tools disagree"
    assert policy_counts()[1] == TOOL_COUNT, "the policy's tool count is not the registration table's"


def test_the_response_builders_that_carry_next_are_the_pinned_ones():
    got = next_builders()
    assert got == NEXT_BUILDERS, \
        f"builders added {sorted(got - NEXT_BUILDERS)}, gone {sorted(NEXT_BUILDERS - got)}"
    assert policy_counts()[2] == len(NEXT_BUILDERS), "the policy's builder count is not the counted builder set"


def test_the_tools_that_return_next_are_the_pinned_ones():
    got = tools_returning_next()
    assert got == NEXT_TOOLS, \
        f"tools added {sorted(got - NEXT_TOOLS)}, gone {sorted(NEXT_TOOLS - got)} — update the sentence with them"
    assert policy_counts()[0] == len(NEXT_TOOLS), "the policy's `next` count is not the counted tool set"


def test_the_next_count_never_falls_below_its_floor():
    assert len(tools_returning_next()) >= NEXT_FLOOR, \
        f"only {len(tools_returning_next())} tools return `next`, below the floor {NEXT_FLOOR}"
