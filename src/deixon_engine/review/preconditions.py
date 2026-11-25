"""A precondition flag of its own.

A method whose doc states a precondition: its first such sentence (Java public methods by their Javadoc, Python public
functions and methods by their docstring). The review lists, as ``precondition_calls``, every call edge the change
adds from a function it touched to such a method, with or without a proposal. Each is labelled ``lifecycle`` (the
sentence names a call or an order) or ``argument``; both are flagged. A flag is not a finding: whether the caller
ensures the condition is the agent's judgement.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

PRE = re.compile(r"\b(must(?: not)?|must be|requires?|required|only (?:if|when|after|before)|should not|may not|"
                 r"cannot be|precondition|it is an error|undefined if|caller must)\b", re.I)
LIFECYCLE = re.compile(r"\b(call(?:ed)?|invoke[ds]?|start(?:ed)?|before|after|clos(?:e|ed)|open(?:ed)?|"
                       r"initiali[sz]e[ds]?|stop(?:ped)?)\b", re.I)
_DOC = re.compile(r"/\*\*(.*?)\*/", re.S)


def _sentence(doc: str) -> str:
    first = re.split(r"\s@\w+", " ".join(doc.split()), maxsplit=1)[0]
    for sent in re.split(r"(?<=[.!?])\s+", first):
        if PRE.search(sent):
            return sent[:240]
    return ""


def _entry(sent: str) -> dict:
    return {"precondition": sent, "kind": "lifecycle" if LIFECYCLE.search(sent) else "argument"}


def java_preconditions(raw: dict, root) -> dict[str, dict]:
    root, cache, out = Path(root), {}, {}
    for fn in raw.get("functions", []):
        if not fn.get("public") or fn["q"].endswith(".<init>"):
            continue
        rel = fn["file"]
        if rel not in cache:
            try:
                text = (root / rel).read_text(errors="replace")
            except OSError:
                text = ""
            cache[rel] = {text.count("\n", 0, m.end()) + 1: " ".join(ln.strip().lstrip("*").strip()
                                                                    for ln in m.group(1).splitlines())
                          for m in _DOC.finditer(text)}
        docs = cache[rel]
        doc = next((docs[fn["start"] - b] for b in range(8) if fn["start"] - b in docs), "")
        if (sent := _sentence(doc)):
            out[fn["q"]] = _entry(sent)
    return out


def python_preconditions(index) -> dict[str, dict]:
    out = {}
    for sym in index.symbols.values():
        if sym.kind not in ("function", "method") or sym.name.rsplit(".", 1)[-1].startswith("_"):
            continue
        try:
            tree = index.source_ast(sym.file)
        except (SyntaxError, ValueError, OSError):
            continue
        node = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.lineno == sym.start), None)
        if node is not None and (sent := _sentence(ast.get_docstring(node) or "")):
            out[sym.name] = _entry(sent)
    return out


def edges(functions: dict) -> set[tuple[str, str]]:
    return {(q, t) for q, d in functions.items() for c in d.get("calls", ()) for t in c.get("targets", ())}


def new_precondition_calls(base_edges: set, head_edges: set, touched: set, pre: dict) -> list[dict]:
    """A call the change adds from a function it touched to a method whose doc states a precondition (not its own)."""
    out = []
    for caller, callee in sorted(head_edges - base_edges):
        if caller in touched and callee in pre and caller != callee:
            out.append({"caller": caller, "callee": callee, **pre[callee]})
    return out


def call_facts(root: str | Path, index) -> tuple[dict, dict]:
    """A tree's function rows (Java: the facts' rows; Python: the index's facts) and its methods with a stated
    precondition. The stale-model flag reads the same rows, so the review builds the head tree's once."""
    if getattr(index, "language", "python") == "java":
        from ..index.java import java_inputs
        facts = java_inputs(Path(root)).facts
        return facts.functions, dict((getattr(facts, "_derived", None) or {}).get("preconditions") or {})
    from ..index.concurrency import concurrency_facts
    return concurrency_facts(index).functions, python_preconditions(index)


def precondition_calls(base_root: str | Path, head_root: str | Path, base_index, head_index, touched,
                       head: tuple[dict, dict] | None = None) -> dict:
    """``{"calls": [...], "note": str}``: the call edges the change adds into methods with a stated precondition.
    ``head``: the head tree's ``call_facts``, when the caller already has them."""
    if not touched:
        return {"calls": [], "note": "the change touches no symbol"}
    try:
        hf, hp = head if head is not None else call_facts(head_root, head_index)
        be, he = edges(call_facts(base_root, base_index)[0]), edges(hf)
    except Exception as e:                      # the review goes on without the flag, and says why
        return {"calls": [], "note": f"call graph unavailable: {type(e).__name__}: {e}"}
    calls = new_precondition_calls(be, he, set(touched), hp)
    return {"calls": calls, "note": f"{len(calls)} new call(s) into a method whose doc states a precondition; "
                                    f"{len(hp)} such method(s) on the head tree"}
