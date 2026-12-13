"""The code half, read statically: the located sites that consume a named subject, and the guards on them.

What this reader answers, and nothing more:

* **declarations** — which production file declares a class/function by an exact name (the allow-listed
  exact-name lookup the design's subject resolution uses, with no synonym guessing);
* **consumes** — where a named subject is *used as an input*: a call/new site whose callee or arguments name
  it. A value in an options/defaults table is not a consume;
* **guards** — the ``if`` conditions and ``raise``/``throw`` sites enclosing a consume, by span, which is the
  only thing "has a guard on the path" can mean without reading semantics;
* **an absence** — a subject with at least one consume and **no** enclosing guard. That is a candidate, printed
  with its site and with every guard the reader did find, never a verdict that the code is wrong.

The reader does not run the code, does not evaluate a condition, and does not decide whether a guard is
*adequate*: an enclosing ``if`` counts as enforcement, which is the conservative direction (it loses findings
and never invents them). Node is parsed with the engine's own pinned tree-sitter grammars
(``index.node_extract``), Python with :mod:`ast`; a file the reader cannot parse is reported as unparsed and
its subjects are refused as ``unparsed-or-out-of-scope`` rather than read as absent.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

#: Files this reader will parse for one tree before it stops and says so. A slice is one review-root, not a
#: scan; the cap keeps an analysis of a monorepo from turning into a batch job.
MAX_FILES = 400

_JS_FUNCTIONS = frozenset({"function_declaration", "function_expression", "arrow_function", "method_definition",
                          "generator_function", "generator_function_declaration"})
_JS_CLASSES = frozenset({"class_declaration", "class"})
_JS_IDENT = frozenset({"identifier", "property_identifier", "shorthand_property_identifier", "shorthand_property_identifier_pattern", "type_identifier"})
_JS_CALLS = frozenset({"call_expression", "new_expression"})


@dataclass(frozen=True)
class Site:
    """One located code site: what kind, where, the source text, and the guards enclosing it."""

    kind: str                      # consume | guard | raise | decl
    file: str
    line: int
    text: str
    names: frozenset[str]          # identifiers named at the site
    guards: tuple[str, ...]        # enclosing guard conditions, outermost first
    guard_names: frozenset[str]    # identifiers those guards mention
    callee: str = ""
    func: tuple[int, int] | None = None   # the enclosing function's span, for "a guard on the same path"
    option_reads: frozenset[str] = frozenset()   # subjects read as a stored option/field at this site
    is_new: bool = False                         # a constructor call (``new``), never a call through a value

    def to_dict(self) -> dict:
        return {"kind": self.kind, "at": f"{self.file}:{self.line}", "text": self.text, "callee": self.callee,
                "guards": list(self.guards)}


@dataclass(frozen=True)
class Declaration:
    name: str
    file: str
    line: int
    kind: str                      # class | function


@dataclass
class Reader:
    """The code half of one tree, read lazily and cached per file."""

    root: Path
    language: str
    production_files: list[str]
    unparsed: list[str] = field(default_factory=list)
    capped: bool = False
    _sites: dict[str, list[Site]] = field(default_factory=dict, repr=False)
    _decls: list[Declaration] | None = field(default=None, repr=False)

    def sites(self, rel: str) -> list[Site]:
        if rel not in self._sites:
            path = self.root / rel
            try:
                text = path.read_text(errors="replace")
            except OSError:
                self._sites[rel] = []
                self.unparsed.append(rel)
                return []
            try:
                parsed = (_node_sites if self.language == "node" else _py_sites)(rel, text)
            except Exception:                      # an unparsable file is counted, never read as absent
                self.unparsed.append(rel)
                self._sites[rel] = []
                return []
            self._sites[rel] = parsed
        return self._sites[rel]

    def all_sites(self) -> list[Site]:
        out: list[Site] = []
        for rel in self.production_files:
            out.extend(self.sites(rel))
        return out

    def declarations(self) -> list[Declaration]:
        if self._decls is None:
            out: list[Declaration] = []
            for rel in self.production_files:
                for site in self.sites(rel):
                    if site.kind == "decl" and site.text:
                        out.append(Declaration(site.text, site.file, site.line, "declaration"))
            self._decls = out
        return self._decls

    def find_declarations(self, name: str) -> list[Declaration]:
        """Every declaration of ``name``, exactly as written: no case folding, no synonyms, no fuzzy match."""
        return [d for d in self.declarations() if d.name == name]

    def consumes(self, subject: str) -> list[Site]:
        """The consume sites that name ``subject``."""
        return [s for s in self.all_sites() if s.kind == "consume" and subject in s.names]

    def guarded_sites(self, subject: str) -> list[Site]:
        """The raise/throw sites whose text names ``subject``: the enforcing action, where there is one."""
        return [s for s in self.all_sites() if s.kind == "raise" and subject in s.names]


def reader_for(boundary) -> Reader:
    """The reader of a boundary, capped at :data:`MAX_FILES` production files with the cap reported."""
    files = list(boundary.production_files)
    capped = len(files) > MAX_FILES
    return Reader(root=boundary.root, language=boundary.language, production_files=files[:MAX_FILES],
                  capped=capped)


# ----------------------------------------------------------------------------------------------------------
# Node: the engine's pinned tree-sitter grammars (no toolchain, no network)


#: Receivers whose member is a *stored option or field of the entry*: an obligation about an input option is only
#: attributable where the code reads that option off one of these. ``Object.defineProperty(WebSocket, ...)`` is not
#: an option read, and treating it as one would attribute a browser-page instruction to the class.
OPTION_RECEIVERS = frozenset({"this", "self", "options", "opts", "this.options", "self.options", "this.opts",
                              "that.options", "config", "this.config", "self.config"})

#: A site's printed text is capped: a located call site is a line and a callee, not a transcription of a file.
MAX_SITE_TEXT = 160


def _node_text(node, src: bytes, limit: int = MAX_SITE_TEXT) -> str:
    text = " ".join(src[node.start_byte:node.end_byte].decode("utf-8", "replace").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _node_line(node) -> int:
    return node.start_point[0] + 1


def _node_idents(node, src: bytes, *, skip_functions: bool = False) -> frozenset[str]:
    """The identifiers of a subtree. ``skip_functions`` keeps a callback body out of its enclosing call: the body
    is its own path, and its sites are recorded as their own."""
    if node is None:
        return frozenset()
    out: set[str] = set()
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type in _JS_IDENT:
            out.add(cur.text.decode("utf-8", "replace"))
        if skip_functions and cur is not node and cur.type in _JS_FUNCTIONS:
            continue
        stack.extend(cur.children)
    return frozenset(out)


def _node_option_reads(node, src: bytes) -> frozenset[str]:
    """The option/field names this subtree reads off an option receiver, callback bodies excluded."""
    if node is None or node.type in _JS_FUNCTIONS:
        return frozenset()
    out: set[str] = set()
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type == "member_expression":
            obj = cur.child_by_field_name("object")
            prop = cur.child_by_field_name("property")
            if obj is not None and prop is not None:
                receiver = _node_text(obj, src, limit=200)
                if receiver in OPTION_RECEIVERS:
                    out.add(prop.text.decode("utf-8", "replace"))
        if cur is not node and cur.type in _JS_FUNCTIONS:
            continue
        stack.extend(cur.children)
    return frozenset(out)


def _node_decl_name(node, src: bytes) -> str:
    for field in ("name", "key"):
        child = node.child_by_field_name(field)
        if child is not None:
            return child.text.decode("utf-8", "replace")
    return ""


def _node_sites(rel: str, text: str) -> list[Site]:
    from ..index.node_extract import _parsers_for
    parser = _parsers_for(Path(rel).suffix)
    src = text.encode()
    tree = parser.parse(src)
    #: ``(node, enclosing guards, enclosing function span)``
    stack: list[tuple[object, tuple[tuple[str, frozenset[str]], ...], tuple[int, int] | None]] = [
        (tree.root_node, (), None)]
    out: list[Site] = []
    while stack:
        node, guards, func = stack.pop()
        kind = node.type
        names = lambda n: _node_idents(n, src)  # noqa: E731 - local shorthand, no state
        mentioned = frozenset().union(*[n for _, n in guards]) if guards else frozenset()
        if kind in _JS_FUNCTIONS or kind in _JS_CLASSES:
            span = (_node_line(node), node.end_point[0] + 1)
            out.append(Site("decl", rel, _node_line(node), _node_decl_name(node, src), frozenset(), (),
                            frozenset(), "", span))
            func = span
        if kind in _JS_CALLS:
            callee_node = node.child_by_field_name("function") or node.child_by_field_name("constructor")
            out.append(Site("consume", rel, _node_line(node), _node_text(node, src),
                            _node_idents(node, src, skip_functions=True),
                            tuple(g for g, _ in guards), mentioned,
                            _node_text(callee_node, src) if callee_node is not None else "", func,
                            _node_option_reads(node, src), kind == "new_expression"))
        elif kind == "throw_statement":
            out.append(Site("raise", rel, _node_line(node), _node_text(node, src), names(node),
                            tuple(g for g, _ in guards), mentioned, "", func))
        elif kind == "if_statement":
            cond = node.child_by_field_name("condition")
            condition = _node_text(cond, src) if cond is not None else ""
            cond_names = names(cond)
            out.append(Site("guard", rel, _node_line(cond) if cond is not None else _node_line(node), condition,
                            cond_names, tuple(g for g, _ in guards), mentioned, "", func))
            deeper = guards + ((condition, cond_names),)
            for child in node.children:
                if cond is not None and child.start_byte == cond.start_byte and child.end_byte == cond.end_byte:
                    continue
                stack.append((child, deeper, func))
            continue
        for child in node.children:
            stack.append((child, guards, func))
    return out


# ----------------------------------------------------------------------------------------------------------
# Python: :mod:`ast`, so a guard is a real condition and a call a real call


def _py_names(node) -> frozenset[str]:
    if node is None:
        return frozenset()
    out: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            out.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            out.add(sub.attr)
    return frozenset(out)


def _py_dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        outer = _py_dotted(node.value)
        return f"{outer}.{node.attr}" if outer else node.attr
    return ""


def _py_option_reads(node) -> frozenset[str]:
    """The option/field names read off an option receiver in this expression, ``self``/``options`` style."""
    out: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and _py_dotted(sub.value) in OPTION_RECEIVERS:
            out.add(sub.attr)
    return frozenset(out)


def _py_text(node) -> str:
    try:
        return " ".join(ast.unparse(node).split())
    except Exception:                                # pragma: no cover - unparse is total on parsed trees
        return type(node).__name__


def _py_sites(rel: str, text: str) -> list[Site]:
    tree = ast.parse(text)
    out: list[Site] = []

    def visit(node, guards: tuple[tuple[str, frozenset[str]], ...], func: tuple[int, int] | None) -> None:
        mentioned = frozenset().union(*[n for _, n in guards]) if guards else frozenset()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            span = (node.lineno, getattr(node, "end_lineno", node.lineno) or node.lineno)
            out.append(Site("decl", rel, node.lineno, node.name, frozenset(), (), frozenset(), "", span))
            func = span
        elif isinstance(node, ast.Call):
            out.append(Site("consume", rel, node.lineno, _py_text(node), _py_names(node),
                            tuple(g for g, _ in guards), mentioned, _py_dotted(node.func), func,
                            _py_option_reads(node)))
        elif isinstance(node, ast.Raise):
            out.append(Site("raise", rel, node.lineno, _py_text(node), _py_names(node),
                            tuple(g for g, _ in guards), mentioned, "", func))
        if isinstance(node, ast.If):
            condition, cond_names = _py_text(node.test), _py_names(node.test)
            out.append(Site("guard", rel, node.lineno, condition, cond_names, tuple(g for g, _ in guards),
                            mentioned, "", func))
            visit(node.test, guards, func)
            for child in node.body + node.orelse:
                visit(child, guards + ((condition, cond_names),), func)
            return
        if isinstance(node, ast.Assert):
            condition, cond_names = _py_text(node.test), _py_names(node.test)
            out.append(Site("guard", rel, node.lineno, condition, cond_names, tuple(g for g, _ in guards),
                            mentioned, "", func))
            for child in ast.iter_child_nodes(node.test):
                visit(child, guards + ((condition, cond_names),), func)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, guards, func)

    visit(tree, (), None)
    return out
