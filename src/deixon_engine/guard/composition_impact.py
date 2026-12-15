"""Which composition specs a code change reaches, and whether their check changed.

A composition spec is a TLA+ module whose ``INSTANCE`` lines name published interfaces
(``compose.composition`` checks exactly that: published interfaces and platform modules only).
This module maps a ``base..head`` change through **declared links only**:

1. changed functions and states in the code index (base..head diff);
2. module specs citing them through ``@code`` or ``@at`` tags;
3. the published interface projecting that module (same bundle, path component, or shared
   ``@code`` symbol);
4. composition specs whose ``INSTANCE`` lines name that interface.

Every hop is named in the result: structured ``links`` entries and one rendered line per
link. Each affected composition spec is checked at base and at head with
``check_composition`` when its cfg and the TLC toolchain allow it. A check that cannot run
is reported as ``not modelled`` with its reason -- never as a pass. Slices that need a
composition spec (``needs_composition``) and are touched by the change, but have no
composition spec covering them, are listed under ``owed``.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from ..compose.composition import _interface_dirs, check_composition
from ..compose.interfaces import instances
from ..errors import Refusal
from ..gitexport import extract_tree
from ..index.python import bundle_name
from ..index.tree import tree_index
from ..layout import STATE, state_dir, tree_state_path
from ..survey.coverage import module_specs, spec_code_refs
from ..tla.text import load_module, read_module
from ..trace.points import resolve_point

#: Every list in the result is capped; the counts that did not fit are under ``truncated``.
MAX_ITEMS = 100
MAX_LINKS = 100
MAX_LINES = 200

FAILED_OUTCOMES = ("violated", "deadlock")
KNOWN_OUTCOMES = ("clean", "violated", "deadlock")
_SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "target", "build", "dist"})


# -- small helpers ---------------------------------------------------------------------------

def _cap(items: list, limit: int) -> tuple[list, int]:
    return items[:limit], max(0, len(items) - limit)


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _skip_path(rel: Path) -> bool:
    if any(part in _SKIP_DIRS for part in rel.parts):
        return True
    parts = rel.parts
    for i, part in enumerate(parts[:-1]):
        if part == STATE and parts[i + 1] in ("interfaces", "assumed"):
            return True
    return False


def _git_export(repo: str | Path, ref: str, dst: Path) -> str | None:
    """Export one ref into ``dst``; return the failure text, or None on success."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref],
                           capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"git archive {ref} failed: {type(exc).__name__}: {exc}"
    if r.returncode != 0:
        return f"git archive {ref} failed: {r.stderr.decode(errors='replace').strip()[:300]}"
    try:
        extract_tree(r.stdout, dst)
    except Exception as exc:                       # noqa: BLE001 - report an unusable export, never crash halfway
        return f"git archive {ref} could not be unpacked: {type(exc).__name__}: {exc}"
    return None


def _root_candidates(tree_root: Path, pkg: str) -> list[Path]:
    raw = (pkg or "").strip("/")
    out = []
    if raw and raw != ".":
        out.append(tree_root / raw)
    out.append(tree_root)
    return out


def _check_root(tree_root: Path, pkg: str) -> Path:
    """The tree root ``check_composition`` reads published interfaces under."""
    for candidate in _root_candidates(tree_root, pkg):
        if tree_state_path(candidate, "interfaces").is_dir():
            return candidate
    for candidate in _root_candidates(tree_root, pkg):
        if state_dir(candidate).is_dir():
            return candidate
    return tree_root


def _in_pkg(symbol, pkg: str) -> bool:
    raw = (pkg or "").strip("/")
    if not raw or raw == ".":
        return True
    dotted = raw.replace("/", ".")
    return (symbol.file == raw or symbol.file.startswith(raw + "/")
            or symbol.name == dotted or symbol.name.startswith(dotted + "."))


# -- published interfaces and discovery ------------------------------------------------------

def _published_interfaces(check_root: Path, tree_root: Path) -> tuple[list[dict], list[str]]:
    """The interfaces ``check_composition`` itself would search for, with their ``@code`` refs."""
    out: list[dict] = []
    notes: list[str] = []
    seen: set[tuple[str, str]] = set()
    for directory in _interface_dirs(check_root, None):
        if not directory.is_dir():
            continue
        bundle = directory.parent.name if directory.parent.parent.name == "interfaces" else directory.name
        files = sorted(directory.glob("*.tla"))
        if len(files) > 1:
            notes.append(f"interface dir {bundle} holds several specs ({', '.join(p.name for p in files)}); "
                         "reading each by name")
        record = None
        rec_path = directory / "interface.json"
        if rec_path.is_file():
            try:
                data = json.loads(rec_path.read_text())
                record = data if isinstance(data, dict) else None
            except (OSError, ValueError):
                notes.append(f"interface record {rec_path.name} under {bundle} is unreadable")
        for path in files:
            try:
                mod = load_module(path)
            except Exception as exc:               # noqa: BLE001 - report an unreadable interface by name
                notes.append(f"interface {path.name} under {bundle} is unreadable: {type(exc).__name__}: {exc}")
                continue
            key = (bundle, mod.name)
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "path": path,
                "path_rel": _rel(tree_root, path),
                "bundle": bundle,
                "module": mod.name,
                "refs": sorted(set(spec_code_refs(path))),
                "definitions": sorted(mod.definitions),
                "record": record,
            })
    out.sort(key=lambda i: (i["path_rel"], i["module"], i["bundle"]))
    return out, notes


def _module_spec_bundles(index) -> dict[Path, str]:
    out: dict[Path, str] = {}
    if index is None:
        return out
    for bundle in getattr(index, "bundles", []):
        try:
            specs = module_specs(index, bundle)
        except Exception:                          # noqa: BLE001 - an index without usable spec dirs maps nothing
            continue
        for spec in specs:
            out[spec.resolve()] = bundle_name(bundle)
    return out


def _discover_compositions(tree_root: Path, check_root: Path, index,
                           interfaces: list[dict]) -> list[dict]:
    """The locating rule ``check_composition`` enforces: a TLA+ module whose INSTANCE lines
    name published interfaces (and platform modules), with its cfg beside it when one exists."""
    published = {i["module"] for i in interfaces}
    module_files = set(_module_spec_bundles(index))
    interface_dirs = [tree_state_path(check_root, "interfaces")]
    if check_root != tree_root:
        interface_dirs.append(tree_state_path(tree_root, "interfaces"))
    out = []
    for path in sorted(tree_root.rglob("*.tla"), key=lambda p: p.as_posix()):
        rel = path.relative_to(tree_root)
        if _skip_path(rel):
            continue
        if path.resolve() in module_files:
            continue
        if any(_is_under(path, d) for d in interface_dirs):
            continue
        parts = rel.parts
        if STATE in parts[:-1] and "compositions" not in parts and "features" not in parts:
            continue
        try:
            mod = read_module(path.read_text(errors="replace"), path)
        except Exception:                          # noqa: BLE001 - an unparsable file is not a discovered spec
            continue
        inst = instances(mod)
        if not inst or not any(name in published for name in inst.values()):
            continue
        cfg = path.with_suffix(".cfg")
        out.append({
            "spec": rel.as_posix(),
            "cfg": _rel(tree_root, cfg) if cfg.is_file() else None,
            "path": path,
            "cfg_path": cfg if cfg.is_file() else None,
            "module": mod.name,
            "instances": dict(sorted(inst.items())),
        })
    out.sort(key=lambda c: c["spec"])
    return out


def _module_spec_candidates(tree_root: Path, check_root: Path, index,
                            compositions: list[dict], interfaces: list[dict]) -> dict[str, Path]:
    """Module specs, from the index's bundle spec dirs when it has them, and from cfg-bearing
    non-composition TLA+ files when the fixture carries no code index."""
    out: dict[str, Path] = {}
    if index is not None:
        for bundle in getattr(index, "bundles", []):
            try:
                for spec in module_specs(index, bundle):
                    if spec.suffix == ".tla":
                        out[_rel(tree_root, spec)] = spec
            except Exception:                      # noqa: BLE001 - fall through to the path scan
                continue
    comp_paths = {c["path"].resolve() for c in compositions}
    interface_paths = {i["path"].resolve() for i in interfaces}
    interface_dirs = [tree_state_path(check_root, "interfaces")]
    if check_root != tree_root:
        interface_dirs.append(tree_state_path(tree_root, "interfaces"))
    for path in sorted(tree_root.rglob("*.tla"), key=lambda p: p.as_posix()):
        rel = path.relative_to(tree_root)
        if _skip_path(rel) or path.resolve() in comp_paths or path.resolve() in interface_paths:
            continue
        if any(_is_under(path, d) for d in interface_dirs):
            continue
        if STATE in rel.parts[:-1]:
            continue
        if not path.with_suffix(".cfg").is_file():
            continue
        out.setdefault(rel.as_posix(), path)
    return dict(sorted(out.items()))


# -- changed functions and states ------------------------------------------------------------

def _symbol_map(index) -> dict:
    table: dict = {}
    if index is None:
        return table
    for name, sym in sorted(index.symbols.items()):
        if sym.kind != "module":
            table[name] = sym
    try:
        members = index.members()
    except Exception:                              # noqa: BLE001 - a tree the member reader cannot parse
        members = {}
    for name, sym in sorted(members.items()):
        table.setdefault(name, sym)
    return table


def _sql_states(index) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if index is None:
        return out
    groups: dict[str, list[tuple]] = {}
    first: dict[str, object] = {}
    for site in index.sites:
        if site.kind not in ("sql-write", "sql-read"):
            continue
        target = site.target
        groups.setdefault(target, []).append((site.kind, site.function, site.target, site.note))
        first.setdefault(target, site)
    for target, entries in sorted(groups.items()):
        digest = hashlib.sha256(repr(sorted(entries)).encode()).hexdigest()[:16]
        site = first[target]
        out[f"sql:{target}"] = {"digest": digest, "file": site.file, "module": site.module}
    return out


def _changed_symbols(base_index, head_index, pkg: str) -> tuple[list[dict], list[dict], dict[str, dict]]:
    base_table, head_table = _symbol_map(base_index), _symbol_map(head_index)
    functions: list[dict] = []
    states: list[dict] = []
    by_name: dict[str, dict] = {}
    for name in sorted(set(base_table) | set(head_table)):
        b, h = base_table.get(name), head_table.get(name)
        sym = h or b
        kind = sym.kind
        if kind in ("module", "class"):
            continue
        if b is not None and h is not None and b.digest == h.digest:
            continue
        if not _in_pkg(sym, pkg):
            continue
        change = "added" if b is None else ("removed" if h is None else "changed")
        entry = {"name": name, "kind": kind, "file": sym.file, "change": change}
        if kind in ("function", "method"):
            functions.append(entry)
        else:
            states.append(entry)
        by_name[name] = entry
    base_sql, head_sql = _sql_states(base_index), _sql_states(head_index)
    for name in sorted(set(base_sql) | set(head_sql)):
        b, h = base_sql.get(name), head_sql.get(name)
        if b is not None and h is not None and b["digest"] == h["digest"]:
            continue
        file = (h or b)["file"]
        pseudo = type("PseudoSymbol", (), {"file": file, "name": name})()
        if not _in_pkg(pseudo, pkg):
            continue
        change = "added" if b is None else ("removed" if h is None else "changed")
        entry = {"name": name, "kind": "sql", "file": file, "change": change}
        states.append(entry)
        by_name[name] = entry
    functions.sort(key=lambda e: (e["name"], e["file"]))
    states.sort(key=lambda e: (e["name"], e["file"]))
    return functions, states, by_name


# -- declared links: module spec -> interface -> composition --------------------------------

def _resolved_names(index, ref: str) -> set[str]:
    if index is None or not ref:
        return set()
    try:
        sym = index.resolve(ref)
    except Exception:                              # noqa: BLE001 - an unresolvable tag is no link
        return set()
    return {sym.name} if sym is not None else set()


def _direct_matches(changed_names: set[str], ref: str) -> set[str]:
    return {name for name in changed_names if name == ref or name.endswith("." + ref)}


def _at_changed(root: Path, index, other_root: Path | None, other_index,
                at, changed_names: set[str]) -> list[tuple[str, str]]:
    if getattr(at, "error", None):
        return []
    for candidate in ((root, index), (other_root, other_index)):
        candidate_root, candidate_index = candidate
        if candidate_root is None or candidate_index is None:
            continue
        try:
            line = resolve_point(candidate_root, at.file, at.fragment, within=at.within,
                                 occurrence=at.occurrence)
        except Exception:                          # noqa: BLE001 - a tag that does not resolve is no link
            continue
        table = _symbol_map(candidate_index)
        hits = []
        for name, sym in table.items():
            if sym.file != at.file or sym.kind in ("module", "class"):
                continue
            if sym.start <= line <= sym.end:
                if name in changed_names:
                    hits.append(name)
                elif changed_names:
                    hits += sorted(n for n in changed_names if n.endswith("." + name))
        if hits:
            return [(f"{at.file}: {at.fragment}", name) for name in sorted(set(hits))]
    return []


def _citations(spec_path: Path, tree_root: Path, index, other_root: Path | None, other_index,
               changed_names: set[str]) -> list[dict]:
    try:
        mod = load_module(spec_path)
    except Exception:                              # noqa: BLE001 - an unreadable spec cites nothing
        return []
    out: list[dict] = []

    def add(definition: str, tag: str, ref: str, changed: str) -> None:
        out.append({"definition": definition, "tag": tag, "ref": ref, "changed": changed})

    def check_code(definition: str, ref: str) -> None:
        matched = set()
        for ix in (index, other_index):
            matched |= _resolved_names(ix, ref) & changed_names
        if not matched:
            matched |= _direct_matches(changed_names, ref)
        for name in sorted(matched):
            add(definition, "@code", ref, name)

    for name, definition in sorted(mod.definitions.items()):
        for ref in definition.tags.code:
            check_code(name, ref)
        for at in definition.tags.at:
            for ref, changed in _at_changed(tree_root, index, other_root, other_index, at, changed_names):
                add(name, "@at", ref, changed)
    for var, (_, tags) in sorted(mod.declaration_tags.items()):
        for ref in tags.code:
            check_code(var, ref)
    # de-duplicate, deterministic
    seen = set()
    uniq = []
    for item in sorted(out, key=lambda x: (x["changed"], x["definition"], x["tag"], x["ref"])):
        key = (item["changed"], item["definition"], item["tag"], item["ref"])
        if key not in seen:
            seen.add(key)
            uniq.append(item)
    return uniq


def _interfaces_for_spec(spec_rel: str, spec_path: Path, index, interfaces: list[dict],
                         spec_bundles: dict[Path, str]) -> list[tuple[dict, list[str]]]:
    try:
        mod = load_module(spec_path)
    except Exception:                              # noqa: BLE001
        return []
    raw_refs = set(spec_code_refs(spec_path))
    for definition in mod.definitions.values():
        raw_refs.update(definition.tags.code)
    for _, (_, tags) in mod.declaration_tags.items():
        raw_refs.update(tags.code)
    resolved_refs = set()
    for ref in raw_refs:
        resolved_refs |= _resolved_names(index, ref)
    bundle = spec_bundles.get(spec_path.resolve())
    path_parts = set(Path(spec_rel).parts[:-1])
    out = []
    for iface in interfaces:
        reasons = []
        if bundle and iface["bundle"] == bundle:
            reasons.append(f"bundle {bundle}")
        ib = iface["bundle"]
        if ib in path_parts or ib.replace("+", ".").split(".")[-1] in path_parts:
            reasons.append(f"path component {ib}")
        overlap = sorted(raw_refs & set(iface["refs"]))
        iface_resolved = set()
        for ref in iface["refs"]:
            iface_resolved |= _resolved_names(index, ref)
        if overlap:
            reasons.append(f"@code {overlap[0]}")
        elif resolved_refs & iface_resolved:
            common = sorted(resolved_refs & iface_resolved)
            reasons.append(f"@code {common[0]}")
        if reasons:
            out.append((iface, sorted(set(reasons))))
    out.sort(key=lambda pair: (pair[0]["path_rel"], pair[0]["module"], pair[0]["bundle"]))
    return out


def _side_links(side: str, tree_root: Path, check_root: Path, index, other_root: Path | None,
                other_index, changed_by_name: dict[str, dict], interfaces: list[dict],
                compositions: list[dict]) -> list[dict]:
    module_paths = _module_spec_candidates(tree_root, check_root, index, compositions, interfaces)
    spec_bundles = _module_spec_bundles(index)
    links: list[dict] = []
    changed_names = set(changed_by_name)
    for spec_rel, spec_path in sorted(module_paths.items()):
        citations = _citations(spec_path, tree_root, index, other_root, other_index, changed_names)
        if not citations:
            continue
        iface_links = _interfaces_for_spec(spec_rel, spec_path, index, interfaces, spec_bundles)
        if not iface_links:
            continue
        for citation in citations:
            changed = changed_by_name.get(citation["changed"])
            if changed is None:
                continue
            for iface, reasons in iface_links:
                links.append({
                    "changed": dict(changed),
                    "module_spec": {
                        "path": spec_rel,
                        "definition": citation["definition"],
                        "tag": citation["tag"],
                        "ref": citation["ref"],
                    },
                    "interface": {
                        "path": iface["path_rel"],
                        "module": iface["module"],
                        "bundle": iface["bundle"],
                        "via": reasons,
                    },
                    "_side": side,
                })
    return links


def _attach_compositions(side: str, links: list[dict], compositions: list[dict]) -> list[dict]:
    chains = []
    for link in links:
        interface_name = link["interface"]["module"]
        for composition in compositions:
            for alias, inst in sorted(composition["instances"].items()):
                if inst != interface_name:
                    continue
                chains.append({
                    **{k: v for k, v in link.items() if k != "_side"},
                    "composition": {
                        "spec": composition["spec"],
                        "cfg": composition["cfg"],
                        "alias": alias,
                        "instance": inst,
                    },
                    "_side": side,
                })
    return chains


def _chain_key(chain: dict) -> tuple:
    c = chain["changed"]
    m = chain["module_spec"]
    i = chain["interface"]
    p = chain["composition"]
    return (c["name"], c["kind"], m["path"], m["definition"], m["tag"], m["ref"],
            i["path"], i["module"], i["bundle"], p["spec"], p["alias"], p["instance"])


def _merge_chains(chains: list[dict]) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for chain in chains:
        key = _chain_key(chain)
        if key not in merged:
            item = {k: v for k, v in chain.items() if k != "_side"}
            item["sides"] = [chain["_side"]]
            merged[key] = item
        elif chain["_side"] not in merged[key]["sides"]:
            merged[key]["sides"] = sorted(set(merged[key]["sides"]) | {chain["_side"]})
    out = list(merged.values())
    for item in out:
        item["sides"] = sorted(set(item["sides"]))
    out.sort(key=_chain_key)
    return out


# -- checking and comparison -----------------------------------------------------------------

def _toolchain_problem() -> str | None:
    """Why TLC cannot run here, or None when Java and the pinned jar are both present."""
    from ..checker.process import java
    from ..tools.fetch import resolve_jar
    try:
        jar = resolve_jar("tla2tools.jar", fetch=False)
    except Refusal as exc:
        return f"TLC toolchain unavailable: {exc}"
    if jar is None:
        return "TLC toolchain unavailable: tla2tools.jar is not installed (tools are not fetched here)"
    try:
        java()
    except Refusal as exc:
        return f"TLC toolchain unavailable: {exc}"
    return None


def _run_check(spec: Path | None, cfg: Path | None, root: Path, *, side: str, timeout: float,
               falsify: bool) -> dict:
    if spec is None or cfg is None:
        missing = "spec" if spec is None else "cfg"
        return {"state": "not modelled",
                "reason": f"composition {missing} is missing at {side}"}
    if not spec.is_file() or not cfg.is_file():
        return {"state": "not modelled",
                "reason": f"composition spec or cfg is missing at {side}"}
    problem = _toolchain_problem()
    if problem is not None:
        return {"state": "not modelled", "reason": problem}
    try:
        verdict, _run = check_composition(spec, cfg, root=root, timeout=timeout, falsify=falsify)
    except Refusal as exc:
        return {"state": "not modelled", "reason": f"{type(exc).__name__}: {exc}"}
    except OSError as exc:
        return {"state": "not modelled", "reason": f"{type(exc).__name__}: {exc}"}
    result = {
        "state": "checked",
        "tool": verdict.tool,
        "outcome": verdict.outcome,
        "violated": verdict.violated,
        "detail": verdict.detail,
        "bounds": dict(sorted(verdict.bounds.items())),
        "neighbours": dict(sorted(verdict.neighbours.items())),
        "distinct_states": verdict.distinct_states,
    }
    if verdict.outcome not in KNOWN_OUTCOMES:
        result["reason"] = f"{side} check ended {verdict.outcome}: {verdict.detail or 'no detail'}"
    return result


def _not_modelled_reason(base_res: dict, head_res: dict) -> str:
    for side, res in (("base", base_res), ("head", head_res)):
        if res.get("state") != "checked":
            return f"{side} {res.get('state', 'not modelled')}: {res.get('reason') or 'no reason'}"
        if res.get("outcome") not in KNOWN_OUTCOMES:
            return f"{side} check did not settle: {res.get('outcome')} ({res.get('reason') or 'no reason'})"
    return "one side could not be compared"


def _comparison(base_res: dict, head_res: dict) -> tuple[str, str]:
    """The four-vocabulary comparison of a composition spec's base and head checks."""
    if base_res.get("state") != "checked" or head_res.get("state") != "checked":
        return "not modelled", _not_modelled_reason(base_res, head_res)
    bo, ho = base_res.get("outcome"), head_res.get("outcome")
    if bo not in KNOWN_OUTCOMES or ho not in KNOWN_OUTCOMES:
        return "not modelled", _not_modelled_reason(base_res, head_res)
    bv, hv = base_res.get("violated"), head_res.get("violated")
    if bo == "clean" and ho in FAILED_OUTCOMES:
        return "held before, fails now", f"base clean -> head {ho}" + (f" ({hv})" if hv else "")
    if bo in FAILED_OUTCOMES and ho == "clean":
        return "restores", f"base {bo}" + (f" ({bv})" if bv else "") + " -> head clean"
    if bo == ho and bv == hv:
        return "unchanged", f"base and head both {bo}" + (f" ({bv})" if bv else "")
    if bo in FAILED_OUTCOMES and ho in FAILED_OUTCOMES:
        return "unchanged", (f"fails before and after: base {bo} ({bv}) -> head {ho} ({hv})")
    return "unchanged", f"base {bo} -> head {ho}"


def _check_summary(res: dict) -> str:
    if res.get("state") != "checked":
        return f"not modelled ({res.get('reason') or 'no reason'})"
    outcome = res.get("outcome")
    violated = res.get("violated")
    return outcome + (f" {violated}" if violated else "") + (
        "" if outcome in KNOWN_OUTCOMES else f" ({res.get('reason') or 'no reason'})")


# -- composition owed ------------------------------------------------------------------------

def _head_proposals(head_root: Path, head_index) -> tuple[list[dict] | None, str | None]:
    try:
        from ..survey.slices import propose_slices, scored_of
        proposals = propose_slices(head_index, root=str(head_root), limit=None, patterns=None,
                                   history_root=None)
        data = proposals.to_dict(limit=None)
        return (scored_of(data) + data.get("pattern_proposals", [])
                + list(data.get("sequential_proposals", []))
                + list(data.get("structural_proposals", []))), None
    except Exception as exc:                       # noqa: BLE001 - report why composition need was not computed
        return None, f"composition need not computed: {type(exc).__name__}: {exc}"


def _composition_bundles(composition: dict, interfaces: list[dict], index,
                         module_paths: dict[str, Path]) -> set[str]:
    inst_names = set(composition["instances"].values())
    bundles: set[str] = set()
    spec_bundles = _module_spec_bundles(index)
    for iface in interfaces:
        if iface["module"] not in inst_names:
            continue
        bundles.update(iface["bundle"].split("+"))
        bundles.add(iface["bundle"])
    for spec_rel, spec_path in module_paths.items():
        for iface, _reasons in _interfaces_for_spec(spec_rel, spec_path, index, interfaces, spec_bundles):
            if iface["module"] in inst_names:
                bundle = spec_bundles.get(spec_path.resolve())
                if bundle:
                    bundles.update(bundle.split("+"))
                    bundles.add(bundle)
    return bundles


def _owed(base_root: Path, head_root: Path, head_index, head_compositions: list[dict],
          head_interfaces: list[dict], check_root: Path, changed_names: set[str]) -> tuple[list[dict], list[str], str | None]:
    proposals, problem = _head_proposals(head_root, head_index)
    if problem is not None:
        return [], [], problem
    module_paths = _module_spec_candidates(head_root, check_root, head_index, head_compositions,
                                           head_interfaces)
    coverage: dict[str, set[str]] = {}
    for composition in head_compositions:
        coverage[composition["spec"]] = _composition_bundles(composition, head_interfaces,
                                                             head_index, module_paths)
    owed = []
    for proposal in proposals:
        if not proposal.get("needs_composition"):
            continue
        functions = set(proposal.get("functions") or ())
        writers = {w for ws in (proposal.get("writers") or {}).values() for w in ws}
        states = set(proposal.get("state") or ())
        touched_by = sorted(changed_names & (functions | writers | states))
        if not touched_by:
            continue
        modules = sorted(proposal.get("modules") or ())
        covering = sorted(spec for spec, bundles in coverage.items() if set(modules) <= bundles)
        if covering:
            continue
        owed.append({
            "slice": proposal.get("id"),
            "modules": modules,
            "needs_composition": True,
            "state": sorted(states)[:MAX_ITEMS],
            "functions": sorted(functions)[:MAX_ITEMS],
            "touched_by": touched_by[:MAX_ITEMS],
            "covered_by": [],
            "reason": "needs_composition without a composition spec covering the changed slice",
        })
    owed.sort(key=lambda o: (o["slice"] or "", o["modules"]))
    return owed, [], None


# -- rendering -------------------------------------------------------------------------------

def _link_line(chain: dict) -> str:
    changed = chain["changed"]
    module_spec = chain["module_spec"]
    iface = chain["interface"]
    comp = chain["composition"]
    via = ", ".join(iface["via"])
    return (f"changed {changed['kind']} {changed['name']} ({changed['file']}) -> "
            f"module spec {module_spec['path']} ({module_spec['tag']} {module_spec['ref']} on "
            f"{module_spec['definition']}) -> interface {iface['path']} ({iface['module']}, "
            f"bundle {iface['bundle']}; via {via}) -> composition {comp['spec']} "
            f"(alias {comp['alias']} == INSTANCE {comp['instance']})")


def _read_bytes(path: Path | None) -> bytes | None:
    if path is None:
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


# -- public API ------------------------------------------------------------------------------

def composition_impact(repo: str | Path, base: str, head: str, pkg: str, *,
                       timeout: float = 300, falsify: bool = False) -> dict:
    """Which composition specs are affected by a code change base..head, and did their check change?

    ``repo`` is a git repository; ``base`` and ``head`` are revisions; ``pkg`` scopes the code
    change to a package path (``""`` or ``"."`` for the whole tree). Each affected composition
    spec reports whether its own text changed, its composition check at base and at head when
    cfg and toolchain allow (otherwise ``not modelled`` with the reason), and the comparison:
    ``held before, fails now`` / ``restores`` / ``unchanged`` / ``not modelled``. Slices with
    ``needs_composition`` touched by the change and not covered by any composition spec are
    reported under ``owed``. All lists are sorted and capped.
    """
    repo = Path(repo)
    with tempfile.TemporaryDirectory(prefix="dxe-review-") as workspace:
        base_root = Path(workspace) / "base"
        head_root = Path(workspace) / "head"
        for label, ref, dest in (("base", base, base_root), ("head", head, head_root)):
            failure = _git_export(repo, ref, dest)
            if failure is not None:
                raise Refusal(f"cannot export {label} revision {ref}: {failure}")

        base_check_root = _check_root(base_root, pkg)
        head_check_root = _check_root(head_root, pkg)
        try:
            base_index = tree_index(base_root)
        except Exception:                          # noqa: BLE001 - a tree with no indexable code still maps specs
            base_index = None
        try:
            head_index = tree_index(head_root)
        except Exception:                          # noqa: BLE001
            head_index = None

        notes: list[str] = []
        base_interfaces, base_iface_notes = _published_interfaces(base_check_root, base_root)
        head_interfaces, head_iface_notes = _published_interfaces(head_check_root, head_root)
        notes.extend(f"base: {n}" for n in base_iface_notes)
        notes.extend(f"head: {n}" for n in head_iface_notes)

        base_comps = _discover_compositions(base_root, base_check_root, base_index, base_interfaces)
        head_comps = _discover_compositions(head_root, head_check_root, head_index, head_interfaces)
        base_comp_map = {c["spec"]: c for c in base_comps}
        head_comp_map = {c["spec"]: c for c in head_comps}

        changed_functions, changed_states, changed_by_name = _changed_symbols(base_index, head_index, pkg)
        changed_names = set(changed_by_name)

        base_links = _side_links("base", base_root, base_check_root, base_index,
                                 head_root, head_index, changed_by_name,
                                 base_interfaces, base_comps)
        head_links = _side_links("head", head_root, head_check_root, head_index,
                                 base_root, base_index, changed_by_name,
                                 head_interfaces, head_comps)
        base_chains = _attach_compositions("base", base_links, base_comps)
        head_chains = _attach_compositions("head", head_links, head_comps)
        all_chains = _merge_chains(base_chains + head_chains)
        chains_by_spec: dict[str, list[dict]] = {}
        for chain in all_chains:
            chains_by_spec.setdefault(chain["composition"]["spec"], []).append(chain)

        affected_specs = sorted(set(chains_by_spec) | {
            rel for rel in set(base_comp_map) | set(head_comp_map)
            if _read_bytes(base_root / rel) != _read_bytes(head_root / rel)
            or _read_bytes((base_root / rel).with_suffix(".cfg"))
            != _read_bytes((head_root / rel).with_suffix(".cfg"))
        })

        truncated: dict[str, int] = {}
        functions_shown, cut = _cap(changed_functions, MAX_ITEMS)
        if cut:
            truncated["changed_functions"] = cut
        states_shown, cut = _cap(changed_states, MAX_ITEMS)
        if cut:
            truncated["changed_states"] = cut

        compositions_out = []
        lines: list[str] = []
        affected_shown, cut = _cap(affected_specs, MAX_ITEMS)
        if cut:
            truncated["compositions"] = cut
        for rel in affected_shown:
            base_comp, head_comp = base_comp_map.get(rel), head_comp_map.get(rel)
            spec_base_path = (base_root / rel) if (base_root / rel).is_file() else None
            spec_head_path = (head_root / rel) if (head_root / rel).is_file() else None
            cfg_rel = (head_comp or base_comp or {}).get("cfg")
            if cfg_rel is None:
                cfg_rel = Path(rel).with_suffix(".cfg").as_posix() if (
                    (base_root / rel).with_suffix(".cfg").is_file()
                    or (head_root / rel).with_suffix(".cfg").is_file()) else None
            cfg_base_path = (base_root / cfg_rel) if cfg_rel and (base_root / cfg_rel).is_file() else None
            cfg_head_path = (head_root / cfg_rel) if cfg_rel and (head_root / cfg_rel).is_file() else None
            spec_changed = _read_bytes(spec_base_path) != _read_bytes(spec_head_path)
            cfg_changed = _read_bytes(cfg_base_path) != _read_bytes(cfg_head_path)
            own_changed = spec_changed or cfg_changed
            changed_files = sorted((["spec"] if spec_changed else []) + (["cfg"] if cfg_changed else []))

            chains = sorted(chains_by_spec.get(rel, []), key=_chain_key)
            shown_chains, cut = _cap(chains, MAX_LINKS)
            if cut:
                truncated[f"links:{rel}"] = cut
            base_res = _run_check(
                base_comp["path"] if base_comp is not None else None,
                base_comp["cfg_path"] if base_comp is not None else None,
                base_check_root, side="base", timeout=timeout, falsify=falsify)
            head_res = _run_check(
                head_comp["path"] if head_comp is not None else None,
                head_comp["cfg_path"] if head_comp is not None else None,
                head_check_root, side="head", timeout=timeout, falsify=falsify)
            comparison, detail = _comparison(base_res, head_res)
            entry_lines = [_link_line(chain) for chain in shown_chains]
            entry_lines.append(
                f"composition {rel}: check base {_check_summary(base_res)}; head {_check_summary(head_res)}; "
                f"own text changed {'yes' if own_changed else 'no'}")
            entry_lines.append(f"composition {rel}: comparison {comparison} ({detail})")
            compositions_out.append({
                "spec": rel,
                "cfg": cfg_rel,
                "own_text_changed": own_changed,
                "text": {"spec_changed": spec_changed, "cfg_changed": cfg_changed,
                         "files": changed_files},
                "links": shown_chains,
                "check": {"base": base_res, "head": head_res},
                "comparison": comparison,
                "comparison_detail": detail,
                "lines": entry_lines,
            })
            lines.extend(entry_lines)

        owed_all, _unused, owed_problem = _owed(
            base_root, head_root, head_index, head_comps, head_interfaces, head_check_root, changed_names)
        if owed_problem is not None:
            notes.append(owed_problem)
        owed_shown, cut = _cap(owed_all, MAX_ITEMS)
        if cut:
            truncated["owed"] = cut
        for item in owed_shown:
            lines.append(
                f"owed: slice {item['slice']} needs composition across modules "
                f"{', '.join(item['modules'])}; no composition spec covers the changed slice; "
                f"touched by {', '.join(item['touched_by'])}")

        discovered_all = [{
            "spec": c["spec"],
            "cfg": c["cfg"],
            "module": c["module"],
            "instances": dict(sorted(c["instances"].items())),
        } for c in head_comps]
        discovered_shown, cut = _cap(discovered_all, MAX_ITEMS)
        if cut:
            truncated["discovered"] = cut

        lines_shown, cut = _cap(lines, MAX_LINES)
        if cut:
            truncated["lines"] = cut
        notes_shown, cut = _cap(sorted(notes), MAX_ITEMS)
        if cut:
            truncated["notes"] = cut

        return {
            "base": base,
            "head": head,
            "pkg": pkg,
            "changed": {"functions": functions_shown, "states": states_shown},
            "discovered": discovered_shown,
            "compositions": compositions_out,
            "owed": owed_shown,
            "lines": lines_shown,
            "notes": notes_shown,
            "truncated": dict(sorted(truncated.items())),
            "summary": {
                "changed_functions": len(changed_functions),
                "changed_states": len(changed_states),
                "discovered": len(discovered_all),
                "affected": len(affected_specs),
                "owed": len(owed_all),
            },
        }
