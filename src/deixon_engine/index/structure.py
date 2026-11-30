"""The structural track's candidates: classes whose fields hold a
structure an Alloy model can check. Three rules:

- **co-write**: one method writes two or more of the class's container fields outside construction. The state is the
  group (overlapping groups merged). Pattern ``consistency-coherence``. The methods that write part of a group but
  not all of it are named (``partial``): the reason to look.
- **parent link**: a field typed as its own class, or a map whose key and value types are equal and are the element
  type of a set or list field of the class (the members the map links) (narrowed so a ``Map<String,String>`` alone is tags, not a tree).
  Pattern ``hierarchy-containment``.
- **invariant doc**: the class's Javadoc or docstring reads as an invariant (``INV``). Pattern from its words
  (tree, parent, hierarchy: ``hierarchy-containment``; otherwise ``consistency-coherence``). The state is the class's
  container fields, or all its instance fields when it has none.

A class matching several rules is one candidate naming every rule. Order: parent link, co-write, invariant doc (the
first rule a candidate matches), then more writers first, then the class name. Each is a location and a property,
never a verdict.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

INV = re.compile(r"\b(always|never|invariant|every|each .* (?:has|is|belongs)|form[s]? a (?:tree|forest|dag|hierarchy)|"
                 r"in sync|consistent|at most one|exactly one|unique|no two|must (?:always|never))\b", re.I)
HIER = re.compile(r"\b(tree|forest|parent|child|children|hierarch|ancestor|root)\w*", re.I)
RULES = ("parent link", "co-write", "invariant doc")
PATTERN_OF = {"parent link": "hierarchy-containment", "co-write": "consistency-coherence"}

_JAVA_MAPS = {"Map", "HashMap", "TreeMap", "LinkedHashMap", "ConcurrentMap", "ConcurrentHashMap", "SortedMap",
              "NavigableMap", "ConcurrentSkipListMap", "WeakHashMap", "IdentityHashMap", "EnumMap"}
_JAVA_COLLS = _JAVA_MAPS | {"Set", "HashSet", "TreeSet", "LinkedHashSet", "List", "ArrayList", "LinkedList",
                            "Collection", "Queue", "Deque", "ArrayDeque", "CopyOnWriteArrayList", "CopyOnWriteArraySet",
                            "SortedSet", "NavigableSet", "ConcurrentSkipListSet", "BlockingQueue",
                            "LinkedBlockingQueue", "ConcurrentLinkedQueue", "ConcurrentLinkedDeque",
                            "LinkedBlockingDeque", "ArrayBlockingQueue", "PriorityQueue", "PriorityBlockingQueue",
                            "EnumSet", "Multimap"}
_DOC = re.compile(r"/\*\*(.*?)\*/", re.S)


def _first_sentences(text: str) -> str:
    return re.split(r"\s@\w+", " ".join(text.split()), maxsplit=1)[0]


def _invariant(doc: str) -> str:
    """The first sentence of ``doc`` that reads as an invariant, or ""."""
    for sent in re.split(r"(?<=[.!?])\s+", _first_sentences(doc)):
        if INV.search(sent):
            return sent[:240]
    return ""


def _candidate(cls: str, file: str, line: int, fields: dict, writes: dict, parents: list, doc: str) -> dict | None:
    """``fields``: name -> container? ; ``writes``: method q -> set of field names written outside construction."""
    q = lambda f: f"{cls}.{f}"                                               # noqa: E731
    cont = {f for f, c in fields.items() if c}
    groups: list[set] = []
    for w in writes.values():
        cw = w & cont
        if len(cw) < 2:
            continue
        merged = set(cw)
        for g in [g for g in groups if g & merged]:
            merged |= g
            groups.remove(g)
        groups.append(merged)
    # a group is joint when one method writes ALL of it; the union-find
    # above also merges pairs that never meet in one method (linked, not joint)
    joint = [any(g <= (w & cont) for w in writes.values()) for g in groups]
    inv = _invariant(doc)
    rules = [r for r, hit in zip(RULES, (bool(parents), bool(groups), bool(inv))) if hit]
    if not rules:
        return None
    state = set().union(*groups) if groups else set()
    state |= set(parents)
    if not state:
        state = cont or set(fields)
    partial = sorted(m for m, w in writes.items() for g in groups if w & g and not g <= w)
    writers = {q(f): sorted(m for m, w in writes.items() if f in w) for f in sorted(state)}
    pattern = PATTERN_OF.get(rules[0]) or ("hierarchy-containment" if HIER.search(inv) else "consistency-coherence")
    writers_of = {m for m, w in writes.items() if any(w & g for g in groups)}
    fenced = []
    if groups and not any(joint):
        fenced.append("merged-only: no one method writes all of any group")
    if groups and len(writers_of) == 1 and not partial:
        fenced.append("single-writer-no-partial: one method writes every group whole")
    if not groups:
        fenced.append("property-less: doc/shape with no co-write group")
    why = []
    if parents:
        why.append(f"{', '.join(sorted(parents))}: a parent link (a field of the class's own type, or a map from "
                   f"a member to a member)")
    for g, j in zip(groups, joint):
        head = f"one method writes {', '.join(sorted(g))} together" if j else \
            f"{', '.join(sorted(g))} linked across methods, never all written together"
        why.append(head
                   + (f"; {', '.join(m.rsplit('.', 1)[-1] for m in partial)} write{'s' if len(partial) == 1 else ''}"
                      f" only part of them" if partial else ""))
    if inv:
        why.append(f"its doc states: \"{inv}\"")
    if fenced:
        why.append("fenced (" + "; ".join(fenced) + ")")
    return {"rules": rules, "rule": rules[0], "class": cls, "pattern": pattern, "fields": sorted(state),
            "state": [q(f) for f in sorted(state)], "writers": writers, "partial": partial,
            "functions": sorted({m for ms in writers.values() for m in ms}), "invariant": inv,
            "file": file, "line": line, "evidence": "; ".join(why), "fenced": fenced}


def _order(out: list) -> list:
    return sorted(out, key=lambda x: (RULES.index(x["rule"]), -len(x["functions"]), x["class"]))


# ---------------------------------------------------------------- Java (the extractor's raw rows and type_args)

def _java_docs(root: Path, rel: str, cache: dict) -> dict[int, str]:
    if rel not in cache:
        try:
            text = (root / rel).read_text(errors="replace")
        except OSError:
            text = ""
        d = {}
        for m in _DOC.finditer(text):
            end = text.count("\n", 0, m.end()) + 1
            d[end] = " ".join(ln.strip().lstrip("*").strip() for ln in m.group(1).splitlines())
        cache[rel] = d
    return cache[rel]


def _doc_at(docs: dict[int, str], start: int) -> str:
    for back in range(0, 8):                         # annotations may sit between the block and the declaration
        if start - back in docs:
            return docs[start - back]
    return ""


def java_structural(raw: dict, root: str | Path) -> list[dict]:
    root = Path(root)
    cache: dict = {}
    by_class: dict[str, dict[str, set]] = {}
    for fn in raw.get("functions", []):
        cls = fn.get("class")
        if not cls or fn["q"].endswith(".<init>") or fn.get("static"):
            continue
        w = {a["state"].rsplit(".", 1)[-1] for a in fn.get("accesses", ())
             if a["rw"] == "write" and not a["construction"] and a["state"].rsplit(".", 1)[0] == cls}
        if w:
            by_class.setdefault(cls, {})[fn["q"]] = w
    out = []
    for c in raw.get("classes", []):
        cls = c["name"]
        fs = [f for f in c.get("fields", []) if not f.get("static")]
        simple = lambda t: (t or "").rsplit(".", 1)[-1]                       # noqa: E731
        fields = {f["name"]: simple(f.get("type")) in _JAVA_COLLS or (f.get("type") or "").endswith("[]") for f in fs}
        elem = {a for f in fs if simple(f.get("type")) in _JAVA_COLLS - _JAVA_MAPS for a in f.get("type_args") or ()}
        parents = [f["name"] for f in fs if f.get("type") == cls
                   or (simple(f.get("type")) in _JAVA_MAPS and len(f.get("type_args") or ()) == 2
                       and f["type_args"][0] == f["type_args"][1] and f["type_args"][0] in elem)]
        doc = _doc_at(_java_docs(root, c["file"], cache), c["start"])
        x = _candidate(cls, c["file"], c["start"], fields, by_class.get(cls, {}), parents, doc)
        if x:
            out.append(x)
    return _order(out)


# ---------------------------------------------------------------- Go (the extractor's raw rows)

def _go_docs(root: Path, rel: str, cache: dict) -> dict[int, str]:
    """End line -> text of each ``//`` comment block (a doc comment ends the line before a declaration)."""
    if rel not in cache:
        try:
            lines = (root / rel).read_text(errors="replace").splitlines()
        except OSError:
            lines = []
        d, buf = {}, []
        for i, ln in enumerate(lines, 1):
            s = ln.strip()
            if s.startswith("//"):
                buf.append(s[2:].strip())
            else:
                if buf and s:
                    d[i - 1] = " ".join(buf)      # a blank line ends the block with no declaration
                buf = []
        cache[rel] = d
    return cache[rel]


def go_structural(raw: dict, root: str | Path) -> list[dict]:
    """Structural candidates from Go struct rows (``java_structural``'s division). Writes group per
    method; containers are maps/slices; parents are not linked in v0 (embedding noted, not followed)."""
    from .go_types import is_map, is_slice
    root = Path(root)
    cache: dict = {}
    by_class: dict[str, dict[str, set]] = {}
    for fn in raw.get("functions", []):
        cls = fn.get("class")
        if not cls or fn.get("kind") != "method" or fn.get("static"):
            continue
        w = {a["state"].rsplit(".", 1)[-1] for a in fn.get("accesses", ())
             if a["rw"] == "write" and not a["construction"] and a["state"].rsplit(".", 1)[0] == cls}
        if w:
            by_class.setdefault(cls, {})[fn["q"]] = w
    out = []
    for c in raw.get("classes", []):
        cls = c["name"]
        fields = {f["name"]: (is_map(f.get("type") or "") or is_slice(f.get("type") or ""))
                  for f in c.get("fields", [])}
        doc = _doc_at(_go_docs(root, c["file"], cache), c["start"])
        x = _candidate(cls, c["file"], c["start"], fields, by_class.get(cls, {}), [], doc)
        if x:
            out.append(x)
    return _order(out)


# ---------------------------------------------------------------- Lean (structure rows; v0: no co-write)

_LEAN_DOC = re.compile(r"/--(.*?)-/", re.S)


def _lean_docs(root: Path, rel: str, cache: dict) -> dict[int, str]:
    """End line -> text of each ``/--`` doc block (a doc ends at or just before its declaration)."""
    if rel not in cache:
        try:
            text = (root / rel).read_text(errors="replace")
        except OSError:
            text = ""
        d = {}
        for m in _LEAN_DOC.finditer(text):
            end = text.count("\n", 0, m.end()) + 1
            d[end] = " ".join(m.group(1).split())
        cache[rel] = d
    return cache[rel]


def lean_structural(raw: dict, root: str | Path) -> list[dict]:
    """Structural candidates from Lean structure rows (``java_structural``'s division minus
    co-write: v0 has no function-to-field write attribution, so only parent-link (a field of the
    structure's own type, bare or Option-wrapped) and invariant-doc fire. Inductives are not
    candidates in v0 (their Alloy shape is algebraic, not State-fields); co-write needs update
    attribution."""
    from .lean_types import is_map, is_rel, is_self_link
    root = Path(root)
    cache: dict = {}
    used: set[tuple[str, int]] = set()
    out = []
    structs = sorted((c for c in raw.get("classes", []) if c.get("kind") == "struct"),
                     key=lambda c: (c["file"], c["start"]))
    for c in structs:
        cls = c["name"]
        fields = {f["name"]: (is_map(f.get("type") or "") or is_rel(f.get("type") or ""))
                  for f in c.get("fields", [])}
        parents = [f["name"] for f in c.get("fields", [])
                   if is_self_link(f.get("type") or "", cls)]
        # back-4, not the shared 8, and each doc block documents one
        # declaration: Lean declarations pack tighter than Java classes, and
        # a bare window attributes one struct's doc to the next
        docs = _lean_docs(root, c["file"], cache)
        doc, at = "", None
        for back in range(0, 4):
            if c["start"] - back in docs and (c["file"], c["start"] - back) not in used:
                at = c["start"] - back
                doc = docs[at]
                break
        if at is not None:
            used.add((c["file"], at))
        x = _candidate(cls, c["file"], c["start"], fields, {}, parents, doc)
        if x:
            out.append(x)
    return _order(out)


# ---------------------------------------------------------------- Python (the class's AST)

_PY_CONT_CALLS = {"dict", "list", "set", "defaultdict", "OrderedDict", "deque", "Counter", "frozenset",
                  "WeakValueDictionary", "WeakKeyDictionary", "WeakSet", "ChainMap"}
_PY_CONT_ANN = {"dict", "list", "set", "Dict", "List", "Set", "DefaultDict", "OrderedDict", "Deque", "Counter",
                "MutableMapping", "Mapping", "MutableSet", "Sequence", "MutableSequence", "deque", "defaultdict"}
_PY_MEMBERS = {"list", "set", "List", "Set", "Deque", "deque", "MutableSet", "Sequence", "MutableSequence",
               "FrozenSet", "frozenset"}
_PY_MUTATORS = {"append", "add", "update", "pop", "remove", "discard", "clear", "extend", "insert", "setdefault",
                "popitem", "appendleft", "popleft", "extendleft", "rotate", "sort", "reverse"}


def _ann_name(a: ast.expr | None) -> str:
    if a is None:
        return ""
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return a.value.split("[", 1)[0].rsplit(".", 1)[-1]
    if isinstance(a, ast.Subscript):
        return _ann_name(a.value)
    if isinstance(a, ast.Attribute):
        return a.attr
    if isinstance(a, ast.Name):
        return a.id
    return ""


def _ann_args(a: ast.expr | None) -> list[str]:
    if isinstance(a, ast.Subscript):
        s = a.slice
        items = s.elts if isinstance(s, ast.Tuple) else [s]
        return [_ann_name(x) for x in items]
    return []


def _optional_of(a: ast.expr | None) -> str:
    """``Optional[X]`` / ``X | None`` / ``"X"``: X."""
    if isinstance(a, ast.Subscript) and _ann_name(a.value) == "Optional":
        return _ann_name(a.slice)
    if isinstance(a, ast.BinOp) and isinstance(a.op, ast.BitOr):
        for side in (a.left, a.right):
            if not (isinstance(side, ast.Constant) and side.value is None):
                return _ann_name(side)
    return _ann_name(a)


def _self_attr(t: ast.expr) -> str | None:
    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
        return t.attr
    return None


def python_structural(index) -> list[dict]:
    if getattr(index, "language", "python") != "python":
        return []
    out = []
    for sym in sorted((s for s in index.symbols.values() if s.kind == "class"), key=lambda s: s.name):
        try:
            tree = index.source_ast(sym.file)
        except (SyntaxError, ValueError, OSError):
            continue
        node = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.lineno == sym.start), None)
        if node is None:
            continue
        own = node.name
        fields: dict[str, bool] = {}
        anns: dict[str, ast.expr] = {}
        for st in node.body:                                                   # class-level annotations
            if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                anns[st.target.id] = st.annotation
                fields.setdefault(st.target.id, _ann_name(st.annotation) in _PY_CONT_ANN)
        methods = [m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
        # same-file subclass methods writing inherited fields (a subclass's ``next``
        # writes its base's ``_next_fire_times``). Cross-file inheritance is out:
        # short names cannot resolve it soundly.
        subs = {}
        for sub in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n is not node):
            bases = set()
            for b in sub.bases:
                while isinstance(b, ast.Subscript):
                    b = b.value
                if isinstance(b, ast.Name):
                    bases.add(b.id)
                elif isinstance(b, ast.Attribute):
                    bases.add(b.attr)
            if node.name in bases:
                subs[sub.name] = sub
        writes: dict[str, set] = {}
        all_methods = [(m, sym.name) for m in methods]
        for sub_name, sub in subs.items():
            sub_q = next((s.name for s in index.symbols.values()
                          if s.kind == "class" and s.file == sym.file
                          and s.name.rsplit(".", 1)[-1] == sub_name), None)
            if sub_q is None:
                continue
            all_methods += [(m, sub_q) for m in sub.body
                            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for m, owner in all_methods:
            w = set()
            for n in ast.walk(m):
                tgts = []
                if isinstance(n, ast.Assign):
                    tgts = n.targets
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign)):
                    tgts = [n.target]
                elif isinstance(n, ast.Delete):
                    tgts = n.targets
                for t in tgts:
                    if (a := _self_attr(t)) is not None:
                        if m.name == "__init__" and owner == sym.name:
                            v = getattr(n, "value", None)
                            cont = isinstance(v, (ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp,
                                                  ast.SetComp)) or (isinstance(v, ast.Call)
                                                                    and _ann_name(v.func) in _PY_CONT_CALLS)
                            if isinstance(n, ast.AnnAssign):
                                anns[a] = n.annotation
                                cont = cont or _ann_name(n.annotation) in _PY_CONT_ANN
                            fields[a] = fields.get(a, False) or cont
                        w.add(a)
                    elif isinstance(t, ast.Subscript) and (a := _self_attr(t.value)) is not None:
                        w.add(a)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _PY_MUTATORS:
                    if (a := _self_attr(n.func.value)) is not None:
                        w.add(a)
            if m.name not in ("__init__", "__new__") and w:          # construction is not a co-write
                writes[f"{owner}.{m.name}"] = {a for a in w}
        for m in writes:
            writes[m] &= set(fields)
        writes = {m: w for m, w in writes.items() if w}
        elem = {f: _ann_args(a)[0] for f, a in anns.items() if _ann_name(a) in _PY_MEMBERS and _ann_args(a)}
        parents = [f for f, a in anns.items() if _optional_of(a) == own
                   or (_ann_name(a) in _PY_CONT_ANN and len(_ann_args(a)) == 2 and _ann_args(a)[0] == _ann_args(a)[1]
                       and _ann_args(a)[0] in {k for g, k in elem.items() if g != f})]
        x = _candidate(sym.name, sym.file, sym.start, fields, writes, parents, ast.get_docstring(node) or "")
        if x:
            out.append(x)
    return _order(out)
