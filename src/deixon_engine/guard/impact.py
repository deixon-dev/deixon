"""Guard impact: what a base..head change touches, and what declared links reach it.

Two coverage blind spots are answered here, both from the engine's own lookups and with no new
heuristics:

1. **Coverage of the change.** Every function whose body differs between ``base`` and ``head``
   (strict, literal-sensitive canonical ids over ``canonical.function_bodies``) is intersected
   with the candidate slices proposed on the head tree (``guard.jit._propose``). A changed
   function found in no candidate slice is reported explicitly as ``changed function X is in no
   candidate slice``; absence is never silent.

2. **Impact of changed slices through declared links only.** The changed slices are the
   candidate slices containing at least one changed function. For each one, the result lists
   only links the engine already declares:
     * readers of the slice's states (proposal ``readers`` map and head concurrency facts);
     * direct callers of the slice's functions (head call facts);
     * specs binding a state or function through ``@code`` tags (``survey.coverage.spec_code_refs``);
     * curated golden properties resting on it, when a store is given (store properties and their
       spec's ``@code`` tags);
     * published interfaces and their dependants when a function is exported (``@code`` tags in
       the published interface spec and ``compose.interfaces.dependants``);
     * ``needs_composition`` across bundles and companion groups (the engine's own companion link
       rule, ``survey.slices._companion_link``).
   Every line names the link that produced it. Lists are sorted deterministically and capped with
   a trailing ``"(N more)"`` entry. A link that cannot be computed is named in ``unavailable``.

``impact(repo, base, head, pkg, *, store=None, cap=CAP)`` returns a JSON-serializable dict::

    {"base": ..., "head": ..., "pkg": ...,
     "coverage": {"changed_functions": [{"function", "change"}],
                  "candidate_slices": [{"id", "track", "state", "functions", "changed_functions"}],
                  "uncovered": ["changed function X is in no candidate slice", ...]},
     "impact": {"slices": [{"id", "lines": [...]}], "lines": [...], "unavailable": [...]},
     "unavailable": [...]}
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .canonical import canon_id, function_bodies
from .jit import _export, _propose, read_store
from ..compose.composition import _interface_dirs
from ..compose.interfaces import dependants
from ..index.concurrency import concurrency_facts
from ..index.python import build_index
from ..layout import state_dir
from ..review.preconditions import call_facts
from ..survey.coverage import module_specs, spec_code_refs
from ..survey.slices import _companion_link

#: default maximum length of a reported list before the trailing "(N more)" entry
CAP = 40


def _capped(items, cap: int):
    """``items`` in order, truncated to ``cap`` with a trailing ``"(N more)"`` entry when longer."""
    items = list(items)
    if cap is not None and len(items) > cap:
        return items[:max(cap, 0)] + [f"({len(items) - max(cap, 0)} more)"]
    return items


def _pkg_root(tree: Path, pkg: str) -> Path:
    p = pkg.strip("/")
    return tree if p in ("", ".") else tree / p


def _rel(path: Path, root: Path) -> str:
    """A deterministic, repository-relative name (never an absolute temporary path)."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return f"{path.parent.name}/{path.name}"


def _scrub(exc: BaseException, roots: list[tuple[str, Path]]) -> str:
    text = f"{type(exc).__name__}: {exc}"
    for label, root in roots:
        for form in (str(root), str(Path(root).resolve())):
            text = text.replace(form, f"<{label}>")
    return text


def _slice_functions(p: dict) -> set[str]:
    """The functions a candidate slice declares, in the same fields ``review.touched`` reads."""
    out = set(p.get("functions") or ())
    for field in ("writers", "container_callers", "readers"):
        for values in (p.get(field) or {}).values():
            out.update(values or ())
    return out


def _line(slice_id: str, link: str, text: str) -> str:
    return f"slice {slice_id}: {text} (link: {link})"


def _empty(base: str, head: str, pkg: str, unavailable: list[str], cap: int) -> dict:
    un = _capped(sorted(set(unavailable)), cap)
    return {"base": base, "head": head, "pkg": pkg,
            "coverage": {"changed_functions": [], "candidate_slices": [], "uncovered": []},
            "impact": {"slices": [], "lines": [], "unavailable": un},
            "unavailable": un}


def impact(repo: str, base: str, head: str, pkg: str, *, store: str | Path | None = None,
           cap: int = CAP) -> dict:
    """Coverage and declared-link impact of ``base..head`` for ``pkg`` (module docstring)."""
    unavailable: list[str] = []
    with tempfile.TemporaryDirectory(prefix="dxe-impact-") as tmp:
        base_root = Path(tmp).resolve() / "base"
        head_root = Path(tmp).resolve() / "head"
        roots = [("base", base_root), ("head", head_root)]
        try:
            _export(str(repo), base, base_root)
            _export(str(repo), head, head_root)
        except Exception as exc:                               # refusal is a result, not a crash
            unavailable.append(f"export of {base}..{head}: could not be computed: "
                               f"{_scrub(exc, roots)}")
            return _empty(base, head, pkg, unavailable, cap)

        base_pkg = _pkg_root(base_root, pkg)
        head_pkg = _pkg_root(head_root, pkg)

        # -- the engine's own proposals and indexes for both sides ---------------------------
        bprops = hprops = bidx = hidx = None
        try:
            bprops, _, bidx = _propose(base_pkg)
        except Exception as exc:
            unavailable.append(f"base candidate slices: could not be computed: {_scrub(exc, roots)}")
        try:
            hprops, _, hidx = _propose(head_pkg)
        except Exception as exc:
            unavailable.append(f"head candidate slices: could not be computed: {_scrub(exc, roots)}")
        if bidx is None:
            try:
                bidx = build_index(base_pkg)
            except Exception as exc:
                unavailable.append(f"base index: could not be built: {_scrub(exc, roots)}")
        if hidx is None:
            try:
                hidx = build_index(head_pkg)
            except Exception as exc:
                unavailable.append(f"head index: could not be built: {_scrub(exc, roots)}")

        # -- 1. coverage: changed functions intersected with head candidate slices -----------
        changed = []

        def _ids(index, pkg_root: Path, label: str) -> dict[str, str] | None:
            if index is None:
                return None
            try:
                return {name: canon_id(node, shape=False)
                        for name, node in function_bodies(pkg_root, index).items()}
            except Exception as exc:
                unavailable.append(f"{label} function bodies: could not be computed: "
                                   f"{_scrub(exc, roots)}")
                return None

        base_ids = _ids(bidx, base_pkg, "base")
        head_ids = _ids(hidx, head_pkg, "head")
        if base_ids is not None and head_ids is not None:
            for name in sorted(set(base_ids) | set(head_ids)):
                if name not in base_ids:
                    change = "added"
                elif name not in head_ids:
                    change = "removed"
                elif base_ids[name] != head_ids[name]:
                    change = "changed"
                else:
                    continue
                changed.append({"function": name, "change": change})
        changed_names = {c["function"] for c in changed}

        by_id: dict[str, dict] = {}
        candidate_slices = []
        uncovered = []
        if hprops is not None:
            by_id = {p["id"]: p for p in hprops if p.get("id")}
            for sid in sorted(by_id):
                p = by_id[sid]
                hit = sorted(changed_names & _slice_functions(p))
                if hit:
                    candidate_slices.append({
                        "id": sid, "track": p.get("track"), "state": sorted(p.get("state") or []),
                        "functions": sorted(_slice_functions(p)), "changed_functions": hit})
            covered = {f for s in candidate_slices for f in s["changed_functions"]}
            uncovered = [f"changed function {c['function']} is in no candidate slice"
                         for c in changed if c["function"] not in covered]

        # -- lookups shared by the changed slices --------------------------------------------
        head_functions = None
        head_facts = None
        if hidx is not None and candidate_slices:
            fact_errors = []
            language = getattr(hidx, "language", "python")
            if language == "python":
                try:
                    head_facts = concurrency_facts(hidx)
                    head_functions = head_facts.functions
                except Exception as exc:
                    fact_errors.append(_scrub(exc, roots))
            if head_functions is None:
                try:
                    head_functions, _ = call_facts(head_pkg, hidx)
                except Exception as exc:
                    fact_errors.append(_scrub(exc, roots))
            if head_functions is None:
                unavailable.append("call facts and head concurrency facts: could not be computed: "
                                   + "; ".join(sorted(set(fact_errors))))
            elif language != "python" and head_facts is None:
                unavailable.append(f"readers of state: concurrency facts are not available for "
                                   f"{language} trees; only the slice readers map was read")

        whole_idx = None
        whole_failed = False

        def resolve_ref(ref: str) -> str | None:
            """A @code ref's symbol name in the head package index (falling back to the whole tree,
            mapped back by file+start when the package index is rooted below the repository)."""
            nonlocal whole_idx, whole_failed
            if hidx is None:
                return None
            sym = hidx.resolve(ref)
            if sym is not None:
                return sym.name
            if head_pkg == head_root or whole_failed:
                return None
            if whole_idx is None:
                try:
                    whole_idx = build_index(head_root)
                except Exception as exc:
                    whole_failed = True
                    unavailable.append("whole-tree spec resolution: could not be built: "
                                       f"{_scrub(exc, roots)}")
                    return None
            ws = whole_idx.resolve(ref)
            if ws is None:
                return None
            prefix = head_pkg.relative_to(head_root).as_posix()
            rel_file = ws.file[len(prefix) + 1:] if ws.file.startswith(prefix + "/") else ws.file
            for name, sym in hidx.symbols.items():
                if sym.file == rel_file and sym.start == ws.start and sym.kind == ws.kind:
                    return name
            return None

        spec_map = None

        def spec_bindings() -> list[tuple[str, str, str]]:
            nonlocal spec_map
            if spec_map is not None:
                return spec_map
            out = []
            files: set[Path] = set()
            if hidx is not None:
                try:
                    for b in hidx.bundles:
                        files.update(module_specs(hidx, b))
                except Exception as exc:
                    unavailable.append(f"specs: could not be listed: {_scrub(exc, roots)}")
                sd = state_dir(head_pkg)
                if sd.is_dir():
                    files.update(p for p in sd.iterdir()
                                 if p.is_file() and p.suffix in (".tla", ".als"))
            for path in sorted(files):
                rel = _rel(path, head_pkg)
                try:
                    refs = spec_code_refs(path)
                except Exception as exc:
                    unavailable.append(f"spec {rel}: could not be read: {_scrub(exc, roots)}")
                    continue
                for ref in refs:
                    name = resolve_ref(ref)
                    if name is not None:
                        out.append((rel, ref, name))
            spec_map = sorted(set(out))
            return spec_map

        prop_map = None

        def property_bindings() -> list[dict]:
            nonlocal prop_map
            if prop_map is not None:
                return prop_map
            if store is None:
                prop_map = []
                return prop_map
            try:
                data = read_store(Path(store))
            except Exception as exc:
                unavailable.append("curated golden properties: store could not be read: "
                                   f"{_scrub(exc, roots)}")
                prop_map = []
                return prop_map
            out = []
            props = sorted(data.get("properties") or [],
                           key=lambda p: (str(p.get("spec", "")), str(p.get("cfg", "")),
                                          str(p.get("lang", "tla"))))
            for prop in props:
                spec = prop.get("spec")
                cfg = prop.get("cfg")
                if not spec:
                    continue
                path = state_dir(head_pkg) / spec
                if not path.is_file():
                    unavailable.append(f"curated golden property {spec}:{cfg}: spec file {spec} is not "
                                       f"in the head tree; its bindings were not computed")
                    continue
                try:
                    refs = spec_code_refs(path)
                except Exception as exc:
                    unavailable.append(f"curated golden property {spec}:{cfg}: could not be read: "
                                       f"{_scrub(exc, roots)}")
                    continue
                for ref in refs:
                    name = resolve_ref(ref)
                    if name is not None:
                        out.append({"spec": spec, "cfg": cfg, "ref": ref, "name": name,
                                    "verdict": prop.get("verdict_at_approve")})
            prop_map = out
            return prop_map

        interfaces = None

        def published_interfaces() -> list[dict]:
            nonlocal interfaces
            if interfaces is not None:
                return interfaces
            entries = []
            seen = set()
            scan_roots = [head_root] + ([head_pkg] if head_pkg != head_root else [])
            for root in scan_roots:
                try:
                    dirs = _interface_dirs(root)
                except Exception as exc:
                    unavailable.append(f"published interfaces under {_rel(root, head_root)}: could not "
                                       f"be listed: {_scrub(exc, roots)}")
                    continue
                for d in dirs:
                    if not d.is_dir():
                        continue
                    provider = d.parent.name if d.parent.parent.name == "interfaces" else d.name
                    for tla in sorted(d.glob("*.tla")):
                        rel = _rel(tla, head_root)
                        key = (provider, rel)
                        if key in seen:
                            continue
                        seen.add(key)
                        try:
                            refs = spec_code_refs(tla)
                        except Exception as exc:
                            unavailable.append(f"published interface {rel}: could not be read: "
                                               f"{_scrub(exc, roots)}")
                            continue
                        bindings = []
                        for ref in refs:
                            name = resolve_ref(ref)
                            if name is not None:
                                bindings.append((ref, name))
                        entries.append({"provider": provider, "rel": rel, "path": tla,
                                        "bindings": sorted(set(bindings))})
            interfaces = sorted(entries, key=lambda e: (e["provider"], e["rel"]))
            return interfaces

        deps_cache: dict[str, list[dict]] = {}

        def interface_dependants(provider: str) -> list[dict]:
            if provider in deps_cache:
                return deps_cache[provider]
            try:
                out = dependants(head_root, provider)
            except Exception as exc:
                unavailable.append(f"dependants of {provider}: could not be computed: "
                                   f"{_scrub(exc, roots)}")
                out = []
            deps_cache[provider] = sorted(out, key=lambda d: str(d.get("client", "")))
            return deps_cache[provider]

        edges_cache = None

        def companion_edges() -> list[tuple[str, str, str]]:
            nonlocal edges_cache
            if edges_cache is not None:
                return edges_cache
            edges = []
            if hprops is None:
                edges_cache = edges
                return edges
            proposals = sorted(by_id.values(), key=lambda p: p["id"])
            try:
                for i, a in enumerate(proposals):
                    for b in proposals[i + 1:]:
                        why = _companion_link(a, b)
                        if why:
                            edges.append((a["id"], b["id"], why))
            except Exception as exc:
                unavailable.append(f"companion links: could not be computed: {_scrub(exc, roots)}")
            edges_cache = edges
            return edges

        def component_of(start: str) -> list[str]:
            adjacency: dict[str, set[str]] = {}
            for a, b, _ in companion_edges():
                adjacency.setdefault(a, set()).add(b)
                adjacency.setdefault(b, set()).add(a)
            seen = {start}
            stack = [start]
            while stack:
                x = stack.pop()
                for y in adjacency.get(x, ()):
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
            return sorted(seen)

        # -- 2. impact of changed slices, declared links only --------------------------------
        all_lines: list[str] = []
        slice_rows = []
        for entry in candidate_slices:
            sid = entry["id"]
            p = by_id[sid]
            states = sorted(set(p.get("state") or []))
            funcs = sorted(_slice_functions(p))
            states_set, funcs_set = set(states), set(funcs)
            lines: list[str] = []

            # readers of the slice's states
            for st in states:
                readers: set[str] = set()
                sources = []
                prop_readers = (p.get("readers") or {}).get(st) or []
                if prop_readers:
                    readers.update(prop_readers)
                    sources.append("slice readers map")
                if head_facts is not None:
                    try:
                        accesses = head_facts.accesses(st)
                    except Exception as exc:
                        unavailable.append(f"readers of state {st}: could not be computed: "
                                           f"{_scrub(exc, roots)}")
                        accesses = []
                    fact_readers = {a.function for a in accesses if a.rw == "read"}
                    if fact_readers:
                        readers.update(fact_readers)
                        sources.append("head concurrency facts")
                if readers:
                    via = " and ".join(sorted(sources))
                    for r in sorted(readers):
                        lines.append(_line(sid, f"readers of state {st} via {via or 'slice'}",
                                           f"state {st} is read by {r}"))

            # direct callers of the slice's functions
            if head_functions is not None:
                for f in funcs:
                    hits = set()
                    for q, d in sorted(head_functions.items()):
                        for call in d.get("calls", ()) or ():
                            if f in (call.get("targets") or ()):
                                hits.add((q, call.get("line")))
                    for q, line in sorted(hits, key=lambda x: (x[0], x[1] if x[1] is not None else -1)):
                        at = f" at line {line}" if line is not None else ""
                        lines.append(_line(sid, "direct caller in head call facts",
                                           f"function {f} is called directly by {q}{at}"))

            # specs binding a state or function via @code tags
            for rel, ref, name in spec_bindings():
                if name in states_set:
                    lines.append(_line(sid, f"@code tag in {rel}",
                                       f"spec {rel} binds state {name} via @code {ref}"))
                if name in funcs_set:
                    lines.append(_line(sid, f"@code tag in {rel}",
                                       f"spec {rel} binds function {name} via @code {ref}"))

            # curated golden properties resting on a state or function
            for b in property_bindings():
                if b["name"] in states_set:
                    lines.append(_line(
                        sid, f"curated golden property {b['spec']}:{b['cfg']} @code {b['ref']}",
                        f"curated property {b['spec']}:{b['cfg']} rests on state {b['name']} "
                        f"via @code {b['ref']} (verdict at approval: {b['verdict']})"))
                if b["name"] in funcs_set:
                    lines.append(_line(
                        sid, f"curated golden property {b['spec']}:{b['cfg']} @code {b['ref']}",
                        f"curated property {b['spec']}:{b['cfg']} rests on function {b['name']} "
                        f"via @code {b['ref']} (verdict at approval: {b['verdict']})"))

            # published interfaces and dependants when a slice function is exported
            if hidx is not None and funcs:
                entries = published_interfaces()
                for f in funcs:
                    sym = hidx.symbols.get(f)
                    mod = hidx.modules.get(sym.module) if sym is not None else None
                    exported = bool(mod is not None and f in mod.exported)
                    if not exported:
                        continue
                    matched = False
                    for e in entries:
                        refs = sorted({ref for ref, name in e["bindings"] if name == f})
                        if not refs:
                            continue
                        matched = True
                        lines.append(_line(
                            sid, f"exported function + published interface @code tag ({e['provider']})",
                            f"exported function {f} is bound by published interface {e['provider']} "
                            f"({e['rel']}) via @code {', '.join(refs)}"))
                        deps = interface_dependants(e["provider"])
                        if deps:
                            for dep in deps:
                                lines.append(_line(
                                    sid, f"dependants record of interface {e['provider']}",
                                    f"interface {e['provider']} has dependant {dep.get('client')} "
                                    f"pinning {dep.get('version')}"))
                        else:
                            lines.append(_line(
                                sid, f"dependants record of interface {e['provider']}",
                                f"interface {e['provider']} has no recorded dependants"))
                    if not matched:
                        lines.append(_line(
                            sid, "exported function, published interface lookup",
                            f"exported function {f} is bound by no published interface"))

            # needs_composition and companion groups
            if p.get("needs_composition"):
                mods = sorted(p.get("modules") or [])
                lines.append(_line(
                    sid, "proposal needs_composition flag",
                    f"slice needs_composition across modules {', '.join(mods) or '(none named)'}"))
            comp = component_of(sid)
            if len(comp) > 1:
                others = [x for x in comp if x != sid]
                lines.append(_line(
                    sid, "proposal companion link graph",
                    f"slice is in companion group with {', '.join(others)}"))
                reasons: dict[str, set[str]] = {}
                for a, b, why in companion_edges():
                    if a == sid and b in comp:
                        reasons.setdefault(b, set()).add(why)
                    elif b == sid and a in comp:
                        reasons.setdefault(a, set()).add(why)
                for other in sorted(reasons):
                    for why in sorted(reasons[other]):
                        lines.append(_line(
                            sid, f"companion link {sid} <-> {other}: {why}",
                            f"slice is linked to companion {other}: {why}"))

            ordered = sorted(set(lines))
            slice_rows.append({"id": sid, "lines": _capped(ordered, cap)})
            all_lines.extend(ordered)

        un = _capped(sorted(set(unavailable)), cap)
        return {
            "base": base,
            "head": head,
            "pkg": pkg,
            "coverage": {
                "changed_functions": changed,
                "candidate_slices": candidate_slices,
                "uncovered": _capped(sorted(uncovered), cap),
            },
            "impact": {
                "slices": slice_rows,
                "lines": _capped(sorted(set(all_lines)), cap),
                "unavailable": un,
            },
            "unavailable": un,
        }
