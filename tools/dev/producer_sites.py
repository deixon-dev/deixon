"""List every producer site in the scoped functions, mechanically.

A site is a ``raise``, a ``return`` of a dict literal with a ``"refused"`` key, or an ``.append(...)`` /
``+=`` on a local list, inside one of SCOPE's functions (nested functions included). Usage:
    python3 tools/dev/producer_sites.py [--json]
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "deixon_engine"

#: (file, function or Class.method): the functions whose producer sites tests/test_code_mode_hatches.py audits
SCOPE = [
    ("repro.py", "FindingLog.report"),
    ("repro.py", "FindingLog.withdraw"),
    ("repro.py", "FindingLog._resolve"),
    ("survey/report.py", "first_look"),
    ("survey/report.py", "_explained"),
    ("survey/report.py", "_approvals_open"),
    ("survey/slices.py", "choose_slices"),
    ("mcp/server.py", "set_scan_policy"),
    ("mcp/server.py", "gate_change"),
    ("mcp/server.py", "golden_approve"),
    ("mcp/server.py", "lazy_check"),
    ("review/diff.py", "review"),
    ("guard/jit.py", "approve"),
]


def _find(tree: ast.AST, dotted: str):
    parts = dotted.split(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and len(parts) == 2 and node.name == parts[0]:
            for b in node.body:
                if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)) and b.name == parts[1]:
                    return b
        if len(parts) == 1 and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == parts[0]:
            return node
    return None


def _is_refusal_dict(node) -> bool:
    return isinstance(node, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "refused" for k in node.keys)


def sites() -> list[dict]:
    out = []
    for rel, fn in SCOPE:
        path = SRC / rel
        tree = ast.parse(path.read_text())
        node = _find(tree, fn)
        if node is None:
            out.append({"file": rel, "function": fn, "line": None, "kind": "MISSING", "text": ""})
            continue
        lines = path.read_text().splitlines()
        for n in ast.walk(node):
            kind = None
            if isinstance(n, ast.Raise):
                kind = "raise"
            elif isinstance(n, ast.Return) and _is_refusal_dict(n.value):
                kind = "refusal-return"
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "append"
                  and isinstance(n.func.value, ast.Name)):
                kind = f"append:{n.func.value.id}"
            elif isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) and isinstance(n.target, ast.Name):
                kind = f"extend:{n.target.id}"
            if kind:
                out.append({"file": rel, "function": fn, "line": n.lineno, "kind": kind,
                            "text": lines[n.lineno - 1].strip()[:110]})
    return sorted(out, key=lambda s: (s["file"], s["function"], s["line"] or 0))


if __name__ == "__main__":
    s = sites()
    if "--json" in sys.argv:
        print(json.dumps(s, indent=1))
    else:
        for x in s:
            print(f"{x['file']}:{x['line']}  {x['function']}  {x['kind']}  {x['text']}")
        print(len(s), "sites")
