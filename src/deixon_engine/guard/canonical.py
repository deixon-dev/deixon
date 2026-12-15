"""Golden guard: canonical form for proposal diffing.

A proposal's raw identity (dotted function names) changes under renames and
extract-method refactors even when the guarded behaviour is untouched, so the
plain proposal diff would report cosmetic PRs as changes. The canonical form replaces
every function name with the hash of its alpha-normalized body:

- local names (arguments, variables, nested defs) are renamed v0, v1, ... in
  first-use order; attribute names and literals are kept (they are semantics);
- docstrings are dropped; the def's own name is not part of the id.

Two functions with the same body under different names share an id (rename /
move invariance). Extract-method is handled one level up, in
``attribute_extractions``: a new function whose normalized statement multiset
is contained in a parent function inherits that function's id, so splitting a
body does not mint a new writer. This is an approximation: a body edited while
extracted still changes the parent's own id (correctly reported as changed),
and containment is statement-multiset based, not control-flow aware.
"""

from __future__ import annotations

import ast
import hashlib
from collections import Counter
from pathlib import Path

from . import go_canonical as gc
from . import java_canonical as jc
from . import node_canonical as nc


class _Alpha(ast.NodeTransformer):
    """Alpha-renaming. Local names, keyword names and — unless listed in
    ``keep_attrs`` — attribute names are presentation; the guarded state's own
    attribute names are semantics and are kept."""

    def __init__(self, keep_attrs: set | None = None):
        self.names: dict[str, str] = {}
        self.keep_attrs = keep_attrs

    def fresh(self, name: str) -> str:
        if name not in self.names:
            self.names[name] = f"v{len(self.names)}"
        return self.names[name]

    def visit_Name(self, node):
        node.id = self.fresh(node.id)
        return node

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if self.keep_attrs is not None and node.attr not in self.keep_attrs:
            node.attr = self.fresh("@" + node.attr)
        return node

    def visit_arg(self, node):
        node.arg = self.fresh(node.arg)
        return self.generic_visit(node)

    def visit_keyword(self, node):
        if node.arg is not None:  # a renamed parameter renames its call sites too
            node.arg = self.fresh(node.arg)
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):
        node.name = "fn"
        if (node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)):
            node.body = node.body[1:] or [ast.Pass()]
        return self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef


class _Shape(ast.NodeTransformer):
    """Leaf literals are not slice identity: strings/bytes/numbers become LIT
    (bools and None keep their value — they steer control flow)."""

    def visit_Constant(self, node):
        if isinstance(node.value, (str, bytes, int, float, complex)) and not isinstance(node.value, bool):
            node.value = "LIT"
        return node


def _norm_dump(node: ast.AST, shape: bool = False, keep_attrs: set | None = None) -> str:
    import copy
    tree = copy.deepcopy(node)
    # The strict form (``shape=False``) keeps literals and every attribute name
    # while locals, arguments and keyword names are still alpha-renamed: only the
    # guarded state's own names are semantics under the shape id, while any
    # attribute rename is a real change the strict id must see.
    _Alpha(None if not shape else keep_attrs).visit(tree)
    if shape:
        _Shape().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.dump(tree, annotate_fields=False, include_attributes=False)


def canon_id(node: ast.AST, shape: bool = True, keep_attrs: set | None = None) -> str:
    """Rename/move-invariant id of one function body. ``shape`` (the default for
    slice identity) also erases leaf literals and non-guarded attribute names;
    the strict form (``shape=False``) is what body-drift reporting compares: in
    Python it keeps literals and every attribute name while locals, arguments
    and keyword names are still alpha-renamed; a Java, Go or Node body uses its
    token form, whose strict id keeps literals and every identifier verbatim."""
    if isinstance(node, jc.JavaBody):
        return jc.canon_id(node, shape=shape, keep_attrs=keep_attrs)
    if isinstance(node, gc.GoBody):
        return gc.canon_id(node, shape=shape, keep_attrs=keep_attrs)
    if isinstance(node, nc.NodeBody):
        return nc.canon_id(node, shape=shape, keep_attrs=keep_attrs)
    return hashlib.sha256(_norm_dump(node, shape=shape, keep_attrs=keep_attrs).encode()).hexdigest()[:16]


def strict_id(node: ast.AST, keep_attrs: set | None = None) -> str:
    """Strict identity of one function body, kept beside the shape id in every
    canonical entry. Python keeps literals and every attribute name (locals,
    arguments and keyword names are still alpha-renamed); Java/Go/Node token
    strict ids keep literals and every identifier verbatim."""
    return canon_id(node, shape=False, keep_attrs=keep_attrs)


def _proposal_kinds(p: dict) -> list[str]:
    """The proposal's kind/track: saved proposals name it ``track`` (older files
    may say ``kind``); ``canonical_proposals`` reads this axis for the delta."""
    kind = p.get("kind") or p.get("track")
    return [kind] if kind is not None else []


def state_attrs(props: list[dict]) -> set:
    """Attribute names that are guarded state in these proposals (kept literal)."""
    out = set()
    for p in props:
        for s in p.get("state") or ():
            out.add(s.rsplit(".", 1)[-1])
    return out


def statement_multiset(node: ast.AST, keep_attrs: set | None = None) -> Counter:
    """Shape-normalized dump of each top-level statement of a function body."""
    if isinstance(node, jc.JavaBody):
        return jc.statement_multiset(node, keep_attrs)
    if isinstance(node, gc.GoBody):
        return gc.statement_multiset(node, keep_attrs)
    if isinstance(node, nc.NodeBody):
        return nc.statement_multiset(node, keep_attrs)
    return Counter(_norm_dump(s, shape=True, keep_attrs=keep_attrs) for s in getattr(node, "body", []))


def statement_signature_multiset(node: ast.AST, keep_attrs: set | None = None) -> Counter:
    """Per-statement (kind, attributes read, attributes stored) — robust to
    locals being re-plumbed into parameters during extraction."""
    if isinstance(node, jc.JavaBody):
        return jc.statement_signature_multiset(node, keep_attrs)
    if isinstance(node, gc.GoBody):
        return gc.statement_signature_multiset(node, keep_attrs)
    if isinstance(node, nc.NodeBody):
        return nc.statement_signature_multiset(node, keep_attrs)
    out = Counter()
    for stmt in getattr(node, "body", []):
        reads, writes = set(), set()
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Attribute):
                name = sub.attr if (keep_attrs is None or sub.attr in keep_attrs) else "*"
                (writes if isinstance(sub.ctx, ast.Store) else reads).add(name)
        out[(type(stmt).__name__, tuple(sorted(reads)), tuple(sorted(writes)))] += 1
    return out


def _overlap(a: Counter, b: Counter) -> float:
    """Multiset Jaccard: |a∩b| / max(|a|, |b|)."""
    if not a and not b:
        return 1.0
    inter = sum((a & b).values())
    return inter / max(sum(a.values()), sum(b.values()), 1)


def _callees(node: ast.AST, known: set) -> set:
    """Dotted names this function calls that resolve to a known local function
    (matched by the call's trailing attribute path)."""
    if isinstance(node, jc.JavaBody):
        return jc.callees(node, known)
    if isinstance(node, gc.GoBody):
        return gc.callees(node, known)
    if isinstance(node, nc.NodeBody):
        return nc.callees(node, known)
    out = set()
    by_tail: dict[str, list[str]] = {}
    for name in known:
        by_tail.setdefault(name.rsplit(".", 1)[-1], []).append(name)
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            f = sub.func
            tail = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
            if tail and len(by_tail.get(tail, ())) == 1:
                out.add(by_tail[tail][0])
    return out


MERGE_THRESHOLD = 0.75


class _ParentCache:
    """Per-keep-set lazy canonical facts about parent bodies."""

    def __init__(self, parent_bodies: dict[str, ast.AST]):
        self.parent_bodies = parent_bodies
        self.ids: dict = {}
        self.ms: dict = {}
        self.sig: dict = {}

    def pid(self, name, keep):
        key = (name, keep)
        if key not in self.ids:
            self.ids[key] = canon_id(self.parent_bodies[name], keep_attrs=set(keep))
        return self.ids[key]

    def pms(self, name, keep):
        key = (name, keep)
        if key not in self.ms:
            self.ms[key] = statement_multiset(self.parent_bodies[name], set(keep))
        return self.ms[key]

    def psig(self, name, keep):
        key = (name, keep)
        if key not in self.sig:
            self.sig[key] = statement_signature_multiset(self.parent_bodies[name], set(keep))
        return self.sig[key]


def _absorb_one(name, node, bodies, cache: _ParentCache, keep, known) -> str:
    """Canon id of one after-function under ``keep``, with extract-method
    absorption against the parent bodies in ``cache``.

    A same-named function keeps its parent's id when its own statements plus
    the statements of the local helpers it calls overlap the parent body by
    >= MERGE_THRESHOLD (the extraction moved code, it did not change it). A new
    function whose statements are >= MERGE_THRESHOLD contained in one parent
    function is absorbed into that parent's id."""
    parent_bodies = cache.parent_bodies
    keep_set = set(keep)
    if name in parent_bodies and canon_id(node, keep_attrs=keep_set) == cache.pid(name, keep):
        return cache.pid(name, keep)
    mine = statement_multiset(node, keep_set)
    if name in parent_bodies:
        expanded = mine + Counter()
        for callee in _callees(node, known):
            if callee in bodies and callee != name:
                expanded += statement_multiset(bodies[callee], keep_set)
        before = cache.pms(name, keep)
        kept = sum((before & expanded).values()) / max(sum(before.values()), 1)
        if kept >= MERGE_THRESHOLD:
            return cache.pid(name, keep)
    else:
        best, best_frac = None, 0.0
        for pname in parent_bodies:
            if not mine:
                break
            pset = cache.pms(pname, keep)
            frac = sum((mine & pset).values()) / max(sum(mine.values()), 1)
            if frac > best_frac:
                best, best_frac = pname, frac
        if best is None or best_frac < MERGE_THRESHOLD:
            # re-plumbed extraction: exact dumps diverge; fall back to the
            # statement signature (kind + attribute footprint)
            sig = statement_signature_multiset(node, keep_set)
            for pname in parent_bodies:
                psig = cache.psig(pname, keep)
                frac = sum((sig & psig).values()) / max(sum(sig.values()), 1) if sig else 0.0
                if frac > best_frac:
                    best, best_frac = pname, frac
        if best is not None and best_frac >= MERGE_THRESHOLD:
            return cache.pid(best, keep)
    return canon_id(node, keep_attrs=keep_set)


def _id_map(bodies: dict[str, ast.AST], parent_bodies: dict[str, ast.AST],
            keep_attrs: set | None = None) -> dict[str, str]:
    """Canon id for every after-function, with extract-method absorption."""
    cache = _ParentCache(parent_bodies)
    keep = frozenset(keep_attrs or ())
    known = set(bodies) | set(parent_bodies)
    return {name: _absorb_one(name, node, bodies, cache, keep, known)
            for name, node in bodies.items()}


def function_bodies(root: Path, index) -> dict[str, ast.AST]:
    """dotted function name -> its def node, for every indexed file under root (a Java index: each method's
    token body)."""
    if getattr(index, "language", "python") == "java":
        return jc.function_bodies(root, index)
    if getattr(index, "language", "python") == "go":
        return gc.function_bodies(root, index)
    if getattr(index, "language", "python") == "node":
        return nc.function_bodies(root, index)
    out: dict[str, ast.AST] = {}
    for rel, dotted in sorted(index.dotted.items()):
        tree = index.source_ast(rel)

        def walk(node, prefix):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = f"{prefix}.{child.name}" if prefix else child.name
                    out[name] = child
                    walk(child, name)
                elif isinstance(child, ast.ClassDef):
                    walk(child, f"{prefix}.{child.name}" if prefix else child.name)
        walk(tree, dotted)
    return out


def entry_identity(entry: dict) -> dict:
    """The hashed/compared part of a canonical entry: everything except the
    display-only ``names`` map, so a pure function rename stays invariant."""
    if not isinstance(entry, dict):
        return entry
    return {k: v for k, v in entry.items() if k != "names"}


def canonical_proposals(props: list[dict], bodies: dict[str, ast.AST],
                        parent_bodies: dict[str, ast.AST] | None = None,
                        keep_attrs: set | None = None) -> dict:
    """{state-key: {writers, functions, kinds, strict_*}}.

    Shape ids (``writers``/``functions``) are rename/move-invariant (see
    ``canon_id``); every function also records its strict id beside them, so a
    literal change or a non-guarded attribute rename moves the entry (and its
    code hash) while the shape id stays put. With ``parent_bodies`` given,
    extract-method absorption (``_id_map``) maps moved code to its parent shape id."""
    # Attribute names are kept literal only for the guarded state of the
    # proposal being identified: the same spelling (e.g. ``config``) can be
    # state for one slice and a helper-object field for another, so the keep
    # set is per-proposal, never global. An explicit ``keep_attrs`` overrides.
    cache = _ParentCache(parent_bodies) if parent_bodies is not None else None
    known = set(bodies) | set(parent_bodies or ())
    memo: dict = {}

    def cid(name: str, keep) -> str:
        key = (name, keep)
        if key in memo:
            return memo[key]
        node = bodies.get(name)
        if node is None:
            out_id = f"ext:{name}"
        elif cache is None:
            out_id = canon_id(node, keep_attrs=set(keep))
        else:
            out_id = _absorb_one(name, node, bodies, cache, keep, known)
        memo[key] = out_id
        return out_id

    def qid(name: str, keep) -> str:
        key = ("strict", name, keep)
        if key in memo:
            return memo[key]
        node = bodies.get(name)
        out_id = f"ext:{name}" if node is None else strict_id(node, keep_attrs=set(keep))
        memo[key] = out_id
        return out_id

    out = {}
    for p in props:
        k = tuple(sorted(p.get("state") or ()))
        keep = frozenset(keep_attrs) if keep_attrs is not None else frozenset(
            s.rsplit(".", 1)[-1] for s in k)
        entry = out.setdefault(k, {
            "writers": {}, "functions": set(), "kinds": set(),
            "strict_functions": set(), "strict_writers": {},
            "strict_by_shape": {}, "names": {}})

        def pair(name: str) -> tuple[str, str]:
            sid, q = cid(name, keep), qid(name, keep)
            entry["strict_by_shape"].setdefault(sid, set()).add(q)
            entry["names"].setdefault(sid, set()).add(name)
            return sid, q

        entry["kinds"].update(_proposal_kinds(p))
        for f in p.get("functions") or ():
            sid, q = pair(f)
            entry["functions"].add(sid)
            entry["strict_functions"].add(q)
        for state, ws in (p.get("writers") or {}).items():
            for w in ws:
                sid, q = pair(w)
                entry["writers"].setdefault(state, set()).add(sid)
                entry["strict_writers"].setdefault(state, set()).add(q)
    return {k: {"writers": {s: sorted(v) for s, v in e["writers"].items()},
                "functions": sorted(e["functions"]),
                "kinds": sorted(e["kinds"]),
                "strict_functions": sorted(e["strict_functions"]),
                "strict_writers": {s: sorted(v) for s, v in e["strict_writers"].items()},
                "strict_by_shape": {s: sorted(v) for s, v in sorted(e["strict_by_shape"].items())},
                "names": {s: sorted(v) for s, v in sorted(e["names"].items())}}
            for k, e in out.items()}


def _shape_side(entry: dict) -> dict:
    return {"writers": {s: sorted(v or ()) for s, v in (entry.get("writers") or {}).items()},
            "functions": sorted(entry.get("functions") or ())}


def _changed_detail(old: dict, new: dict) -> str:
    """How one changed slice-key differs: shape change, strict-only drift, or kinds."""
    old_shape, new_shape = _shape_side(old), _shape_side(new)
    old_kinds, new_kinds = set(old.get("kinds") or ()), set(new.get("kinds") or ())
    added, gone = sorted(new_kinds - old_kinds), sorted(old_kinds - new_kinds)
    strict_ids: list[str] = []
    strict_changed = False
    if old_shape == new_shape:
        old_map, new_map = old.get("strict_by_shape"), new.get("strict_by_shape")
        if isinstance(old_map, dict) or isinstance(new_map, dict):
            old_map, new_map = old_map or {}, new_map or {}
            strict_ids = [sid for sid in sorted(set(old_map) | set(new_map))
                          if sorted(old_map.get(sid, ())) != sorted(new_map.get(sid, ()))]
            strict_changed = bool(strict_ids)
        else:
            strict_changed = (sorted(old.get("strict_functions") or ()) !=
                              sorted(new.get("strict_functions") or ()) or
                              old.get("strict_writers") != new.get("strict_writers"))
    parts: list[str] = []
    if old_shape != new_shape:
        parts.append("shape changed: modelled behaviour drifted (writers/readers changed shape)")
    elif strict_changed:
        names: list[str] = []
        for sid in strict_ids:
            names += list((new.get("names") or {}).get(sid) or (old.get("names") or {}).get(sid) or ())
        label = ", ".join(sorted(set(names))) or ", ".join(strict_ids) or "unknown"
        parts.append(f"shape unchanged, literal/identifier changed in function {label}")
    parts += [f"kind added: {k}" for k in added]
    parts += [f"kind vanished: {k}" for k in gone]
    return "; ".join(parts) or "modelled behaviour drifted (writers/readers changed shape)"


def canonical_diff(parent: dict, fix: dict) -> dict:
    """Diff two canonical proposal sets; same item vocabulary as the plain proposal diff,
    plus ``changed_details`` naming shape drift versus strict literal/attribute-rename drift
    in Python (any identifier in Java/Go/Node) and kinds."""
    new = sorted(set(fix) - set(parent))
    vanished = sorted(set(parent) - set(fix))
    changed = [k for k in sorted(set(parent) & set(fix))
               if entry_identity(parent[k]) != entry_identity(fix[k])]
    details = {"|".join(k): _changed_detail(parent[k], fix[k]) for k in changed}
    return {"new": len(new), "vanished": len(vanished), "changed": len(changed),
            "blocking": 0, "fyi": len(new) + len(vanished) + len(changed),
            "new_keys": [list(k) for k in new], "changed_keys": [list(k) for k in changed],
            "changed_details": details}
