"""Python -> dxfacts_raw v2 emitter.

``emit(root)`` runs the native Python machinery (``build_index`` +
``concurrency_facts``) and transcribes its outputs as raw rows, so the
raw consumer (``facts/raw.py`` Python arms) can rebuild byte-identical
``Inputs``. Reuse, not reimplementation: every judgment below is still
computed by native code; the emitter only changes its address from
in-memory objects to v2 rows. What the differential therefore proves is
completeness of carriage (every field the native path has, the rows
carry) plus placement fidelity -- not independent recomputation, which
belongs to the later convergence phase.

Recompute-vs-place split (recorded decision): placed verbatim as v2
rows are the index structure, contexts, candidates, questions and
every judgment field of ``ConcurrencyFacts``; formatted from rows is
the per-function detail (the row-completeness check); shared by import
(not duplicated) are ``LIMITS``, ``ASSUMPTION``, the interpreter
string, the switch-analysis text and the runtime detection.
"""

from __future__ import annotations

import ast
from pathlib import Path

from ..index.concurrency import concurrency_facts
from ..index.python import build_index
from .contract import Inputs, _enc, from_python


def _class_bases(index, root: Path) -> dict[str, list[str]]:
    """Dotted bases per project class, read from the AST (primitive row data)."""
    out: dict[str, list[str]] = {}
    for name, sym in index.symbols.items():
        if sym.kind != "class":
            continue
        try:
            tree = ast.parse((root / sym.file).read_text(errors="replace"), filename=sym.file)
        except (OSError, SyntaxError, ValueError):
            out[name] = []
            continue
        node = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
                     and n.name == name.rsplit(".", 1)[-1] and n.lineno == sym.start), None)
        bases = []
        for b in (node.bases if node is not None else []):
            if isinstance(b, ast.Name):
                bases.append(b.id)
            elif isinstance(b, ast.Attribute):
                parts, cur = [], b
                while isinstance(cur, ast.Attribute):
                    parts.append(cur.attr)
                    cur = cur.value
                if isinstance(cur, ast.Name):
                    parts.append(cur.id)
                    bases.append(".".join(reversed(parts)))
        out[name] = bases
    return out


def inputs(root: str | Path) -> Inputs:
    """The ``Inputs`` of the Python tree at ``root``, built through raw v2 rows.

    Byte-identical (modulo wall time) to the native path; the default
    (``DEIXON_NATIVE_PYTHON`` restores the direct pipeline).
    """
    from .raw import inputs_from_raw

    return inputs_from_raw(emit(root), root)


def emit(root: str | Path) -> dict:
    """The raw v2 document of the Python tree at ``root``."""
    root = Path(root).resolve()
    index = build_index(root)
    facts = concurrency_facts(index)
    # Full native pipeline, as the harness reference runs it: patterns, risk
    # and derived are transcribed (not recomputed), and every lazy-cache side
    # effect (census populating _members, ...) matches by construction.
    native = from_python(index, facts)
    caller = next((c for c in facts.contexts if c.kind == "caller"), None)
    caller_entries = set(caller.entries) if caller is not None else set()
    bases = _class_bases(index, root)
    fns = facts.functions
    functions = []
    for q in sorted(fns):
        d = fns[q]
        sym = index.symbols.get(q)
        calls = []
        for c in d["calls"]:
            calls.append({"line": c["line"], "targets": list(c["targets"]), "status": c["status"],
                          "text": c["text"], "held": list(c["locks"]), "recv": "", "method": "", "rtype": ""})
        accesses = []
        for a in d["accesses"]:
            accesses.append({"state": a["state"], "rw": a["rw"], "line": a["line"],
                             "held": list(a["locks"]), "locks_with_entry": list(a["locks_with_entry"]),
                             "via": a["via"], "construction": a["via"] == "construction", "recv": "",
                             "name": a.get("name", "")})
        functions.append({"q": q, "file": d["file"], "start": d["line"],
                          "end": sym.end if sym is not None else d["line"],
                          "digest": sym.digest if sym is not None else "",
                          "public": q in caller_entries,
                          "kind": sym.kind if sym is not None else "function", "class": "",
                          "async": d["async"], "entry_locks": list(d["entry_locks"]),
                          "calls": calls, "accesses": accesses, "acquires": [dict(x) for x in d["acquires"]],
                          "switch_points": [list(x) for x in d["switch_points"]],
                          "handoffs": [dict(x) for x in d["handoffs"]],
                          "blocking": [dict(x) for x in d["blocking"]],
                          "blocks_via": list(d["blocks_via"]),
                          "start_shared": [dict(x) for x in d.get("start_shared", [])],
                          "process_shared": [dict(x) for x in d.get("process_shared", [])]})
    classes = []
    for name in sorted(index.symbols):
        s = index.symbols[name]
        if s.kind != "class":
            continue
        classes.append({"name": name, "bases": bases.get(name, []), "file": s.file, "start": s.start,
                        "end": s.end, "public": not name.rsplit(".", 1)[-1].startswith("_"),
                        "digest": s.digest})
    files = [{"path": rel, "package": index.dotted.get(rel, "")} for rel in sorted(index.dotted)]
    placed = {k: _enc(getattr(facts, k)) for k in (
        "contexts", "candidates", "questions", "calls", "unresolved_accesses", "state_aliases",
        "may_aliases", "ctypes_targets", "script_files", "asyncio_only", "project_loops",
        "loop_candidates", "process_contexts", "process_facts", "signal_facts", "deployment",
        "processes")}
    placed["question_subjects"] = _enc(getattr(facts, "_question_subjects", {}))
    placed["derived"] = _enc(native.facts._derived)
    placed["patterns"] = _enc(list(native.patterns))
    placed["risk"] = _enc(list(native.census_risk))
    return {"dxfacts_raw": 2, "language": "python",
            "env": {"interpreter": facts.interpreter, "switch_analysis": facts.switch_analysis,
                    "runtime": facts.runtime},
            "index": _enc({"modules": index.modules, "symbols": index.symbols, "sites": index.sites,
                           "imports": index.imports, "bundles": index.bundles, "external": index.external,
                           "dotted": index.dotted, "absolute_import": index.absolute_import,
                           "py2_files": index.py2_files, "py2_texts": index.__dict__.get("_py2_texts", {}),
                           "members": index.members() if "_members" in index.__dict__ else None,
                           "django_models": index.django_models,
                           "sqla_models": index.sqla_models}),
            "files": files, "functions": functions, "classes": classes,
            "imports": {}, "calls": dict(facts.calls), "starts": [], "typed_args": [],
            "placed": placed}
