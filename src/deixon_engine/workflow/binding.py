"""The S3a binding check : specs-R's ``@code``/``@at`` tags against the code.

An action of the next-state relation that carries ``@req`` must say where the code
implements it: ``@code`` (which symbols) and ``@at`` (which lines; several per action
are allowed, so a read step and a write step locate apart). Variables bind to the state
they model (``@code module.Class.attr``, ``@code sql:table.col``). Unresolvable tags
are refused, as the lints refuse them for code-mode specs; an action with no binding
is reported as a not-implemented candidate, and functions no tag covers are reported
as unbound code for S3e.

Who writes the binding (deixon's agent from the code, never taken from the coding
agent) is a skill rule the server cannot prove; it lives in the workflow
skill, not here.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import Refusal

_SQL_REF = re.compile(r"sql:[A-Za-z_]\w*(\.[A-Za-z_]\w*)+")


class BindingRefused(Refusal):
    """A binding tag does not resolve, or an input is missing."""


def language_of(root: str | Path) -> str:
    """``java``/``go``/``node``/``lean``/``python``, in the engine's precedence (Java first)."""
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.lean import is_lean_tree
    from ..index.node import is_node_tree
    if is_java_tree(root):
        return "java"
    if is_go_tree(root):
        return "go"
    if is_node_tree(root):
        return "node"
    if is_lean_tree(root):
        return "lean"
    return "python"


class _Code:
    """What the binding needs of the code: resolving ``@code`` refs, listing functions,
    and mapping a located line to its function. Python reads the code index; the others
    read the extractor's raw layer through their query objects (no concurrency facts:
    the binding check stays light)."""

    def __init__(self, root: str | Path):
        from ..index.python import build_index
        self.root = Path(root).resolve()
        self.language = language_of(root)
        self.index = build_index(root) if self.language == "python" else None
        self.queries = None
        if self.language == "java":
            from ..queries import JavaQueries
            self.queries = JavaQueries(root)
        elif self.language == "go":
            from ..queries import GoQueries
            self.queries = GoQueries(root)
        elif self.language == "node":
            from ..queries import NodeQueries
            self.queries = NodeQueries(root)
        elif self.language == "lean":
            from ..queries import LeanQueries
            self.queries = LeanQueries(root)

    def resolves(self, ref: str) -> bool:
        """A ``@code`` ref names something in the code (``sql:`` refs name database state
        by form; the schema cross-check is owed, not hidden)."""
        if _SQL_REF.fullmatch(ref):
            return True
        if self.language == "python":
            from ..skeleton.tagged_forms import names_code
            return names_code(self.index, ref)
        if self.queries.is_function(ref):
            return True
        rows = self.queries.r.fns.values()
        if any(a.get("state") == ref for f in rows for a in f.get("accesses", [])):
            return True
        return ref in getattr(self.queries.r, "classes", {})

    def is_function(self, ref: str) -> bool:
        if self.language == "python":
            s = self.index.symbols.get(ref)
            return s is not None and s.kind in ("function", "method")
        return self.queries.is_function(ref)

    def functions(self) -> dict[str, tuple[str, int]]:
        """function -> (file, first line), every project function in the tree. Synthetic
        entries (``<init>``, ``<clinit>``) are skipped: no ``@code`` ref can name them
        (the tag grammar has no angle brackets), so they would be unbound forever."""
        if self.language == "python":
            return {q: (s.file, s.start) for q, s in self.index.symbols.items()
                    if s.kind in ("function", "method") and "<" not in q}
        out = {}
        for q, f in self.queries.r.fns.items():
            if "<" not in q:
                out[q] = (f.get("file", ""), f.get("start", 0))
        return out

    def function_at(self, file: str, line: int) -> str | None:
        if self.language != "python":
            return self.queries.function_at(file, line)
        best, span = None, None
        for q, s in self.index.symbols.items():
            if s.kind not in ("function", "method") or s.file != file:
                continue
            if s.start <= line <= (s.end or s.start):
                width = (s.end or s.start) - s.start
                if span is None or width < span:
                    best, span = q, width
        return best


def next_steps(mod, cfg) -> list[str]:
    """The next-state relation's direct steps: the definitions its expression names, in
    sorted order. One level of naming is expanded (``[][Next]_vars`` reads Next's body)."""
    from ..lints.tla import next_expression
    from ..tla.text import identifiers
    expr = next_expression(mod, cfg).strip()
    if expr in mod.definitions:
        expr = mod.definitions[expr].body
    return sorted(n for n in identifiers(expr) if n in mod.definitions)


def _resolve_at(code: _Code, at) -> tuple[str, int, str | None] | str:
    """(file, line, function) for an ``@at`` tag, or the reason it does not resolve."""
    from ..trace.points import resolve_point
    if at.error:
        return at.error
    try:
        line = resolve_point(code.root, at.file, at.fragment, within=at.within,
                             occurrence=at.occurrence)
    except Refusal as exc:
        return str(exc)
    return at.file, line, code.function_at(at.file, line)


def check_binding(root: str | Path, module: str | Path, cfg: str | Path,
                  alloy_model: str | Path | None = None) -> dict:
    """Check specs-R's binding against the code under ``root``. Refuses on any tag that
    does not resolve; reports bound and unbound actions, per-action coverage, unbound
    code, and the Alloy model's tags when ``alloy_model`` is given."""
    from ..alloy.text import load_model as load_alloy
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module
    root = Path(root)
    for label, p in (("specs-R module", Path(module)), ("specs-R cfg", Path(cfg))):
        if not p.is_file():
            raise BindingRefused(f"{label} is not a file: {p}")
    if alloy_model is not None and not Path(alloy_model).is_file():
        raise BindingRefused(f"specs-R Alloy model is not a file: {alloy_model}")
    mod, conf = load_module(module), load_cfg(cfg)
    code = _Code(root)
    bad: list[str] = []
    actions = []
    for name in next_steps(mod, conf):
        d = mod.definitions[name]
        if not d.tags.req:
            continue
        for ref in d.tags.code:
            if not code.resolves(ref):
                bad.append(f"{name} cites {ref}, which names nothing in the code")
        ats = []
        for at in d.tags.at:
            got = _resolve_at(code, at)
            if isinstance(got, str):
                bad.append(f"@at on {name} ({at.file}): {got}")
            else:
                f, line, fn = got
                ats.append({"file": f, "line": line, "function": fn, "fragment": at.fragment,
                            "within": at.within})
        # tag order kept: with several @at, the first is read as the read step and the
        # last as the write step (S3c). Tag order is deterministic.
        actions.append({"action": name, "req": list(d.tags.req), "code": list(d.tags.code),
                        "at": ats})
    untagged = [n for n in next_steps(mod, conf) if not mod.definitions[n].tags.req]
    variables = {}
    for var, (_, tags) in mod.declaration_tags.items():
        if not tags.code:
            continue
        for ref in tags.code:
            if not code.resolves(ref):
                bad.append(f"variable {var} cites {ref}, which names nothing in the code")
        variables[var] = list(tags.code)
    for name, d in mod.definitions.items():
        if name in {a["action"] for a in actions}:
            continue
        for ref in d.tags.code:
            if not code.resolves(ref):
                bad.append(f"{name} cites {ref}, which names nothing in the code")
    alloy = None
    if alloy_model is not None:
        amod = load_alloy(alloy_model)
        elements, unbound_elements = [], []
        for p in amod.paragraphs:
            if p.tags.at:
                bad.append(f"Alloy {p.kind} {p.name} carries @at: @at locates TLA+ action "
                           f"steps; Alloy paragraphs take @code only")
            if not p.tags.code:
                if p.tags.req:
                    unbound_elements.append({"paragraph": p.name, "kind": p.kind,
                                             "req": list(p.tags.req), "line": p.line})
                continue
            for ref in p.tags.code:
                if not code.resolves(ref):
                    bad.append(f"Alloy {p.kind} {p.name} cites {ref}, which names nothing "
                               f"in the code")
            elements.append({"paragraph": p.name, "kind": p.kind, "code": list(p.tags.code)})
        elements.sort(key=lambda e: (e["kind"], e["paragraph"]))
        unbound_elements.sort(key=lambda e: (e["kind"], e["paragraph"]))
        alloy = {"elements": elements, "unbound_elements": unbound_elements}
    if bad:
        raise BindingRefused("the binding does not resolve ({}):\n{}".format(
            len(bad), "\n".join(f"  - {b}" for b in sorted(set(bad)))))
    bound, unbound, coverage = [], [], {}
    for a in actions:
        fns = {r for r in a["code"] if code.is_function(r)}
        fns |= {t["function"] for t in a["at"] if t["function"]}
        coverage[a["action"]] = {"functions": sorted(fns),
                                 "lines": [{"file": t["file"], "line": t["line"]} for t in a["at"]]}
        (bound if a["code"] or a["at"] else unbound).append(a["action"])
    covered = {f for c in coverage.values() for f in c["functions"]}
    covered |= {r for _, (_, tags) in mod.declaration_tags.items() for r in tags.code
                if code.is_function(r)}
    fns = code.functions()
    unbound_code = [{"function": q, "file": f, "line": ln} for q, (f, ln) in sorted(fns.items())
                    if q not in covered]
    if alloy_model is not None:
        from .active import load_active, path as active_path
        import json
        if (rec := load_active(root)) is not None:
            rec["alloy"] = str(Path(alloy_model).resolve())
            active_path(root).write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return {"actions": actions, "bound": bound,
            "unbound_actions": [{"action": a, "req": next(x["req"] for x in actions if x["action"] == a)}
                                for a in unbound],
            "untagged": untagged, "variables": variables, "coverage": coverage,
            "unbound_code": unbound_code, "alloy": alloy}
