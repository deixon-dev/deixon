"""The finding contract (design 0.7.0-finding-contract.md, pin 41dc09a9, revision 6).

§2.1's two records, §2.4's two functions, §2.3's matrix, §2.2's eight clauses — one
implementation each, and nothing else in the tree constructs a finding record or computes a
site ordinal.

Where a rule is a sentence on the page, the function below carries the section number it
encodes and its test in ``tests/test_finding_contract.py`` names the same clause. The pins
§8 asks for — paths, separators, the token normalisation, ``text_digest``'s assembler line —
are the module constants ``PIN_*`` and each has a test that fails if it moves.

Two readings were fixed here because the page leaves the bytes to the build (§8 pins the
list to the byte):

``PIN_TOKEN_SUFFIX``
    §2.3b: "each remaining token's exact source text is emitted followed by one space, in
    order, with a single final newline".  Read literally: a group's stream is
    ``"".join(token + " ")`` — so it ends in a space — groups are joined by one newline and
    the assembly ends with exactly one newline.  ``a b \nc d \n``.
``PIN_SEPARATOR``
    §2.4 asks for "one separator" between the tuple's components; it does not name the
    byte.  It is U+001F (unit separator), which cannot occur in a path, a kind, or a
    direction, so the tuple cannot be forged by a value containing the separator.

§9's four gaps are implemented here and in ``store.py``; each carries the test §9 names
(``test_a_refused_predecessor_says_so``, ``test_a_nested_def_is_one_population``,
``test_a_first_sighting_write_is_its_own_pass``,
``test_a_slice_over_the_probe_budget_is_refused_not_truncated``).
"""

from __future__ import annotations

import ast
import bisect
import hashlib
import io
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .. import impact as I
from .. import provenance as P
from ..index.patterns import KINDS as CODE_KINDS
from ..refine.analysis import QUESTION_KINDS

# --- the closed vocabularies (§2.1, §2.3, §2.6) -------------------------------------------------------------

SCHEMA = "2.2"
SCHEMA_MAJORS = (1, 2)

#: §2.1b introduced the required provenance record at 2.1.  A finding persisted at schema 1.x or
#: 2.0 before that carries no ``evidence``; it is migrated to a conservative default (never a fresh
#: confirmation) rather than refused.  New records — schema 2.1 and later — still require the field.
EVIDENCE_MINOR = 1

#: §2.1c introduced the required reported-impact record at 2.2.  A finding persisted at schema
#: 2.1 or earlier carries no ``impact``; it is migrated to the not-established form (never a
#: fabricated consequence) rather than refused.  New records — schema 2.2 and later — require it.
IMPACT_MINOR = 2
MODES = ("code", "requirements")
DIRECTIONS = ("weaker", "stronger", "both", "none")
BASES = ("confirmed", "proposed", "read")
LOCATOR_KINDS = ("sites", "no-single-site", "none")
NONE_REASONS = ("no-single-encoding", "read", "vocabulary-not-filled", "unconfirmed", "pre-contract")

#: §2.3 sent these five keys; §2.2 clause 3 refuses a reason from another cell, so the list
#: is closed and each cell names one of them.
CELL_REASONS = frozenset(NONE_REASONS)

#: §2.3's language rows of §6.  Code rows are inferred from the unit's path; a requirements
#: row is the run's, because a requirement document has no language-bearing extension.
CODE_LANGUAGES = ("Python", "Java", "Go", "Node", "Lean")
REQUIREMENTS_LANGUAGES = ("Alloy", "TLA+")
LANGUAGES = CODE_LANGUAGES + REQUIREMENTS_LANGUAGES

CODE_KIND_CLASSES = ("catalogue",)
REQUIREMENTS_KIND_CLASSES = ("spec-unfaithful", "reading-differs", "other")

#: §2.1: the kind that owns a direction is the only kind that carries one, and the test is
#: the kind and not the record's wish (§2.2 clause 2).
DIRECTION_KINDS = frozenset({"spec-unfaithful"})

#: §2.1's closed field set, and §2.6's five refused names.
FIELDS = ("schema", "mode", "kind", "unit", "direction", "witness", "locator", "basis",
          "confirm_ref", "fingerprint", "shape", "evidence", "impact")
CONDITIONAL_FIELDS = {"confirm_ref": "confirmed"}          # present iff basis == confirmed
REFUSED_FIELDS = ("severity", "confidence", "priority", "message", "title")

UNIT_KEYS = {"code": ("path", "function", "text_digest"), "requirements": ("req", "text_digest")}

PIN_SEPARATOR = "\x1f"
UNIT_KEY_SEPARATOR = "::"
PIN_LINE_SEPARATOR = "\n"
PIN_TOKEN_SUFFIX = " "
PIN_FINAL_NEWLINE = "\n"
#: §2.4's third serialisation is the locator's, not the token stream's; it enters ``shape`` the
#: same way the two above do, so its bytes are pinned beside them.  A ``sites`` member is
#: ``sites:<o1,o2,…>:<span_digest>``, a ``none`` member is ``none:<reason>``.
PIN_SITES_PREFIX = "sites:"
PIN_SITES_ORDINAL_SEPARATOR = ","
PIN_SITES_DIGEST_SEPARATOR = ":"
PIN_NONE_PREFIX = "none:"

PATH_SUFFIXES = {".py": "Python", ".java": "Java", ".go": "Go", ".js": "Node", ".jsx": "Node",
                 ".ts": "Node", ".tsx": "Node", ".mjs": "Node", ".cjs": "Node", ".lean": "Lean"}


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def schema_version(record: Mapping[str, Any]) -> tuple[int, int] | None:
    """The record's ``(major, minor)``, or ``None`` where the schema field does not parse to one."""
    schema = record.get("schema")
    if not isinstance(schema, str) or "." not in schema:
        return None
    try:
        major, minor = schema.split(".", 1)
        return int(major), int(minor)
    except ValueError:
        return None


def is_legacy_without_evidence(record: Mapping[str, Any]) -> bool:
    """Whether a record predates the provenance field and is migrated, not refused (§2.1b).

    A pre-T4 finding carries no ``evidence``; its schema is 1.x or 2.0.  A schema-2.1 (or later)
    record that omits ``evidence`` is refused — the field is required on new records.
    """
    if "evidence" in record:
        return False
    version = schema_version(record)
    if version is None:
        return False
    major, minor = version
    return major in SCHEMA_MAJORS and (major == 1 or (major == 2 and minor < EVIDENCE_MINOR))


def legacy_evidence(basis: str) -> dict:
    """The conservative provenance a pre-T4 record is migrated to.

    Nothing is re-claimed: the level is the weakest its basis still admits — ``model-level`` for a
    confirmed record, never ``statically-confirmed`` — and the limits name the record as a
    legacy/pre-T4 one, so a reader never takes the default for a fresh confirmation.
    """
    level = "model-level" if basis == "confirmed" else P.default_level(basis)
    return P.evidence(
        level=level,
        basis=basis,
        limits={
            "assumptions": ["legacy/pre-T4 record: provenance was not recorded at first sighting"],
            "unchecked": ["pre-T4 record: not re-checked under the provenance contract"],
            "not_run": ["nothing was run"],
        },
    )


def is_legacy_without_impact(record: Mapping[str, Any]) -> bool:
    """Whether a record predates the impact field and is migrated, not refused (§2.1c).

    A pre-T6 finding carries no ``impact``; its schema is 1.x, 2.0 or 2.1.  A schema-2.2 (or
    later) record that omits ``impact`` is refused — the field is required on new records.
    """
    if "impact" in record:
        return False
    version = schema_version(record)
    if version is None:
        return False
    major, minor = version
    return major in SCHEMA_MAJORS and (major == 1 or (major == 2 and minor < IMPACT_MINOR))


def legacy_impact() -> dict:
    """The honest impact a pre-T6 record is migrated to.

    Nothing is invented: the block is the not-established form, and the reason says why —
    consequence, triggers and reachability were not recorded at first sighting.
    """
    return {"not_established": "impact not established: legacy/pre-T6 record; consequence, "
                               "triggers, reachability and counter-case were not recorded"}


# --- §2.4 identity: the two functions, and the unit key ------------------------------------------------------


def normalise_path(path: str) -> str:
    """§2.4: repository-relative, forward slashes, no leading ``./``, no host path, no symlink resolution."""
    p = str(path).replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def is_host_path(path: str) -> bool:
    p = str(path).replace("\\", "/")
    return p.startswith("/") or bool(re.match(r"^[A-Za-z]:/", p)) or p.startswith("~")


def unit_key(record: Mapping[str, Any]) -> str:
    """§2.4/§6: ``path`` + ``function`` for code, the ``@req`` identifier for requirements.

    The decorator list is not in the unit key, in any mode and for any reading (§2.4).
    """
    unit = record["unit"]
    if record["mode"] == "code":
        return normalise_path(unit["path"]) + UNIT_KEY_SEPARATOR + unit["function"]
    return str(unit["req"])


def locator_component(locator: Any) -> str:
    """§2.4: ``sites`` contributes its path and digest, ``no-single-site`` its serialisation, ``none`` its reason."""
    kind = locator["kind"]
    if kind == "sites":
        ordinals = PIN_SITES_ORDINAL_SEPARATOR.join(str(o) for o in locator["path"])
        return PIN_SITES_PREFIX + ordinals + PIN_SITES_DIGEST_SEPARATOR + locator["span_digest"]
    if kind == "no-single-site":
        return "no-single-site:" + str(locator["probes"])
    return PIN_NONE_PREFIX + str(locator.get("reason"))


def finding_fingerprint(record: Mapping[str, Any]) -> str:
    """§2.4: sha256 over mode, kind, the unit key and direction, in that order, one separator."""
    return sha256_hex(PIN_SEPARATOR.join([record["mode"], record["kind"], unit_key(record),
                                          record["direction"]]))


def finding_shape(record: Mapping[str, Any], *, text_digest: str | None = None,
                  locator: Any = None) -> str:
    """§2.4: the same tuple plus the unit's ``text_digest`` and the locator, by its member.

    ``text_digest`` and ``locator`` default to the record's own; a migrated record's second
    shape is computed from the *sighting* that computed it (§2.0, §2.2 clause 5), which is
    why both are parameters rather than reads.
    """
    td = record["unit"]["text_digest"] if text_digest is None else text_digest
    loc = record["locator"] if locator is None else locator
    return sha256_hex(PIN_SEPARATOR.join([record["mode"], record["kind"], unit_key(record),
                                          record["direction"], td, locator_component(loc)]))


# --- §2.3b the code-mode encoding: nodes, canonical order, spans, the two digests -----------------------------

_DROPPED_TOKEN_TYPES = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                                  tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING})

#: node types whose clause lists open a header that is a site of its own (§2.3b rule 2)
_BRACKETS_OPEN = "([{"
_BRACKETS_CLOSE = ")]}"


@dataclass(frozen=True)
class Site:
    """One site of §2.3b's walk: a statement (rule 1) or a clause header (rule 2)."""

    ordinal: int
    kind: str          # "stmt" | "clause"
    keyword: str       # the source word at the site: if/elif/else/try/except/finally/case/def/…
    node_type: str     # the ast node the site was minted from
    line: int
    col: int
    first_token: int
    last_token: int


@dataclass
class Encoding:
    """One unit's encoding: the slice's sites in canonical order, and the unit's decorator lists."""

    unit: str
    source: str
    token_texts: list[str]
    site_tokens: list[list[str]]
    sites: list[Site]
    decorator_groups: list[list[str]]

    @property
    def probes(self) -> int:
        return len(self.sites)

    def ordinals(self) -> list[int]:
        return [s.ordinal for s in self.sites]


class Tokens:
    """The unit's token stream, tokenised once, with the lookups the walk needs.

    §2.3b: "the unit is tokenised **once**, and a site's or a span's tokens are the ranges the
    nodes of the walk span — a fragment is never tokenised on its own, because a fragment that
    begins inside an indented block would need an indentation invented for it and would then
    have a digest no other reader could reproduce."
    """

    __slots__ = ("items", "text", "_index", "_starts")

    def __init__(self, source: str) -> None:
        self.items = [t for t in tokenize.generate_tokens(io.StringIO(source).readline)
                      if t.type not in _DROPPED_TOKEN_TYPES and t.type != tokenize.ENDMARKER]
        self.text = [t.string for t in self.items]
        self._starts = [t.start for t in self.items]
        self._index = {t.start: i for i, t in enumerate(self.items)}

    def __len__(self) -> int:
        return len(self.items)

    def at(self, pos: tuple[int, int]) -> int:
        i = self._index.get(pos)
        if i is not None:
            return i
        return min(bisect.bisect_left(self._starts, pos), len(self.items) - 1)

    def last_before(self, start: int, end: tuple[int, int]) -> int:
        return max(start, bisect.bisect_left(self._starts, end) - 1)

    def colon(self, start: int) -> int:
        """The ``:`` that ends a clause header: the first colon at bracket depth zero."""
        depth = 0
        for i in range(start, len(self.items)):
            s = self.text[i]
            if s in _BRACKETS_OPEN:
                depth += 1
            elif s in _BRACKETS_CLOSE:
                depth -= 1
            elif s == ":" and depth == 0 and self.items[i].type == tokenize.OP:
                return i
        return start

    def keyword(self, start: int, word: str, col: int) -> int | None:
        """The next ``word`` at column ``col`` — a clause header that has no node of its own."""
        for i in range(start, len(self.items)):
            if self.text[i] == word and self._starts[i][1] == col:
                return i
        return None

    def decorator(self, dec: ast.AST) -> int:
        """A decorator's span starts at its ``@``: the node's own ``lineno`` points at the expression."""
        start = None
        for i, t in enumerate(self.items):
            if t.string == "@" and t.start[0] == dec.lineno and t.start[1] < dec.col_offset:
                start = i
        return self.at((dec.lineno, dec.col_offset)) if start is None else start


def tokenise(source: str) -> Tokens:
    return Tokens(source)


@dataclass(frozen=True)
class _Anchor:
    pos: tuple[int, int]
    kind: str
    keyword: str
    node_type: str
    first_token: int
    last_token: int


_COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.TryStar,
             ast.Match, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _anchor_stmt(tokens: Tokens, node: ast.stmt) -> _Anchor:
    """Rule 1 at an elementary statement, rule 2 at a compound one: a site is a statement or a header.

    A compound statement is one site and its span is its **header** — the node's own header is
    rule 2's first clause, and its body is enumerated in place by the same walk, so a site
    never swallows the sites inside it.
    """
    start = tokens.at((node.lineno, node.col_offset))
    end = tokens.colon(start) if isinstance(node, _COMPOUND) else tokens.last_before(
        start, (node.end_lineno, node.end_col_offset))
    return _Anchor((node.lineno, node.col_offset), "stmt", tokens.text[start], type(node).__name__, start, end)


def _anchor_clause(tokens: Tokens, start: int, keyword: str, node_type: str) -> _Anchor:
    return _Anchor(tokens.items[start].start, "clause", keyword, node_type, start, tokens.colon(start))


def anchors(tokens: Tokens, stmts: Sequence[ast.stmt]) -> list[_Anchor]:
    """§2.3b's walk: one anchor per site, and the sort by source position *is* the canonical order.

    Every anchor sits at a distinct token, and pre-order over the normalised statements lays
    the clause headers and bodies out in source order — so sorting the anchors by position and
    walking a tree to the same effect cannot disagree, which is the property 2.3b asks for
    ("there is no second sort key to disagree with the first").
    """
    out: list[_Anchor] = []

    def visit(body: Sequence[ast.stmt]) -> None:
        for s in body:
            out.append(_anchor_stmt(tokens, s))
            col = s.col_offset
            after = out[-1].last_token + 1
            if isinstance(s, ast.If):
                if s.orelse and not (len(s.orelse) == 1 and isinstance(s.orelse[0], ast.If)):
                    i = tokens.keyword(after, "else", col)
                    if i is not None:
                        out.append(_anchor_clause(tokens, i, "else", "If"))
                visit(s.body)
                visit(s.orelse)
            elif isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
                if s.orelse:
                    i = tokens.keyword(after, "else", col)
                    if i is not None:
                        out.append(_anchor_clause(tokens, i, "else", type(s).__name__))
                visit(s.body)
                visit(s.orelse)
            elif isinstance(s, (ast.Try, ast.TryStar)):
                visit(s.body)
                for handler in s.handlers:
                    hs = tokens.at((handler.lineno, handler.col_offset))
                    out.append(_anchor_clause(tokens, hs, tokens.text[hs], type(handler).__name__))
                    visit(handler.body)
                if s.orelse:
                    i = tokens.keyword(after, "else", col)
                    if i is not None:
                        out.append(_anchor_clause(tokens, i, "else", type(s).__name__))
                    visit(s.orelse)
                if s.finalbody:
                    i = tokens.keyword(after, "finally", col)
                    if i is not None:
                        out.append(_anchor_clause(tokens, i, "finally", type(s).__name__))
                    visit(s.finalbody)
            elif isinstance(s, ast.Match):
                cursor = after
                for case in s.cases:
                    i = tokens.keyword(cursor, "case", col)
                    if i is not None:
                        out.append(_anchor_clause(tokens, i, "case", "match_case"))
                        cursor = i + 1
                    visit(case.body)
            elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(s.body)
            else:
                for name in ("body", "orelse", "finalbody"):
                    nested = getattr(s, name, None)
                    if isinstance(nested, list) and nested and isinstance(nested[0], ast.stmt):
                        visit(nested)

    visit(stmts)
    return out


_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _find_unit_node(tree: ast.Module, unit: str) -> ast.AST:
    """The unit's node: ``f``, ``Class.method``, or a nested ``outer.inner`` — a dotted path of definitions."""
    current: Any = tree
    node: ast.AST | None = None
    for part in [p for p in unit.split(".") if p]:
        found = None
        for child in ast.iter_child_nodes(current):
            if isinstance(child, _DEFINITIONS) and child.name == part:
                found = child
                break
        if found is None:
            raise KeyError(f"unit not in this source: {unit!r}")
        node, current = found, found
    assert node is not None
    return node


def _decorator_groups(tokens: Tokens, node: ast.AST) -> list[list[str]]:
    """Every decorator list in the unit: the unit's own and every ``def``/``class`` inside its body (§2.3b).

    Source order, and every list — a nested ``def``'s decorators are neither a site (rule 3 puts
    every decorator outside the encoding) nor, before revision 5, inside the unit's text
    identity, so they are here and nowhere else.
    """
    nodes = [n for n in ast.walk(node) if isinstance(n, _DEFINITIONS)]   # ast.walk yields the node itself
    nodes.sort(key=lambda n: (n.lineno, n.col_offset))
    groups: list[list[str]] = []
    for n in nodes:
        for dec in getattr(n, "decorator_list", []):
            start = tokens.decorator(dec)
            end = tokens.last_before(start, (dec.end_lineno, dec.end_col_offset))
            groups.append(tokens.text[start:end + 1])
    return groups


def encode(source: str, unit: str) -> Encoding:
    """§2.3b: the unit's sliced body, as an ordered list of sites, tokenised once.

    The unit's own header and its own decorators are outside the walk: the walk is over the
    unit's *body*, which is why a ``with`` header can be ordinal 1.  Nothing is descended into
    except the clause bodies rule 2 names, so a comprehension is one site and a nested
    ``def``'s body is enumerated in place, with the ordinals continuing.
    """
    node = _find_unit_node(ast.parse(source), unit)
    tokens = Tokens(source)
    anchors_ = sorted(anchors(tokens, node.body), key=lambda a: a.pos)
    seen: set[tuple[int, int]] = set()
    sites: list[Site] = []
    for a in anchors_:
        if a.pos in seen:                      # a site is one position, and a position is one site
            continue
        seen.add(a.pos)
        sites.append(Site(len(sites) + 1, a.kind, a.keyword, a.node_type, a.pos[0], a.pos[1],
                          a.first_token, a.last_token))
    return Encoding(unit=unit, source=source, token_texts=tokens.text,
                    site_tokens=[tokens.text[s.first_token:s.last_token + 1] for s in sites],
                    sites=sites, decorator_groups=_decorator_groups(tokens, node))


def _stream(token_texts: Iterable[str]) -> str:
    return "".join(text + PIN_TOKEN_SUFFIX for text in token_texts)


def _assemble(groups: Sequence[Sequence[str]]) -> str:
    """§2.3b's assembler line: one space after each token, one newline between groups, one final newline."""
    return PIN_LINE_SEPARATOR.join(_stream(g) for g in groups) + PIN_FINAL_NEWLINE


def span_text(enc: Encoding, ordinals: Sequence[int]) -> str:
    """The normalised token stream of the sites a path names, in ordinal order, one newline between."""
    by_ordinal = {s.ordinal: i for i, s in enumerate(enc.sites)}
    return _assemble([enc.site_tokens[by_ordinal[o]] for o in ordinals])


def span_digest(enc: Encoding, ordinals: Sequence[int]) -> str:
    """The digest of those sites' normalised text: the same function a single site's digest uses."""
    return sha256_hex(span_text(enc, ordinals))


def site_digest(enc: Encoding, ordinal: int) -> str:
    return sha256_hex(span_text(enc, [ordinal]))


def unit_text(enc: Encoding) -> str:
    """§2.3b's ``text_digest`` population: every site of the unit's walk, then every decorator list.

    The population is the **unit** and never a confirmation's slice, which is why two
    confirmations on one unit that kept different slices still carry one ``text_digest``.
    """
    return _assemble(list(enc.site_tokens) + enc.decorator_groups)


def text_digest(source: str, unit: str) -> str:
    return sha256_hex(unit_text(encode(source, unit)))


# --- §2.3a requirements mode: conjunct sites, and the comparability flag -------------------------------------

_REQ_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|[^\sA-Za-z_0-9]")


def requirements_tokens(text: str) -> list[str]:
    return _REQ_TOKEN.findall(text)


def conjunct_spans(predicate: str) -> list[tuple[int, str]]:
    """The conjunct sites of a predicate, in canonical order: leftmost token, ordinal increasing.

    Split on the top-level ``and``/``&&`` operator only — a conjunct that is itself a
    disjunction stays one site, because the mutator's enumeration addresses the obligation
    and not the formula (§2.3a).
    """
    tokens = requirements_tokens(predicate)
    spans: list[tuple[int, str]] = []
    current: list[str] = []
    start = 0
    depth = 0
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in "([{":
            depth += 1
        elif tok in ")]}":
            depth -= 1
        is_and = depth == 0 and (tok == "and" or (tok == "&" and i + 1 < len(tokens) and tokens[i + 1] == "&"))
        if is_and:
            if current:
                spans.append((start, " ".join(current)))
                current = []
            i += 2 if tok == "&" else 1
            start = i
            continue
        current.append(tok)
        i += 1
    if current:
        spans.append((start, " ".join(current)))
    return [(n, text) for n, (_, text) in enumerate(spans, start=1)]


def requirements_text_digest(predicate: str) -> str:
    """The unit digest on the requirements row: the same assembler over the predicate's tokens."""
    return sha256_hex(_assemble([requirements_tokens(predicate)]))


def sites_comparable(model_predicate: str, reference_predicate: str) -> str:
    """§2.3: named for the computation — two enumeration lengths, and nothing more."""
    return "length-equal" if len(conjunct_spans(model_predicate)) == len(conjunct_spans(reference_predicate)) \
        else "length-differs"


# --- §2.3 the matrix: a function of five keys -----------------------------------------------------------------


@dataclass(frozen=True)
class MatrixRow:
    name: str
    schema_major: int | None          # None: any
    mode: str
    basis: tuple[str, ...]
    kind_classes: tuple[str, ...]
    languages: tuple[str, ...]
    outcome: str                       # "required" | "refused" | a reason from NONE_REASONS


_ROWS: tuple[MatrixRow, ...] = (
    # §2.1's migration path: one record written once, at first sighting, already carrying its reason.
    MatrixRow("pre-contract", 1, "code", BASES, CODE_KIND_CLASSES, CODE_LANGUAGES, "pre-contract"),
    MatrixRow("pre-contract", 1, "requirements", BASES, REQUIREMENTS_KIND_CLASSES,
              REQUIREMENTS_LANGUAGES, "pre-contract"),
    # code mode, schema 2
    MatrixRow("code-confirmed-python", 2, "code", ("confirmed",), CODE_KIND_CLASSES, ("Python",), "required"),
    MatrixRow("code-confirmed-unfilled", 2, "code", ("confirmed",), CODE_KIND_CLASSES,
              ("Java", "Go", "Node"), "vocabulary-not-filled"),
    MatrixRow("code-confirmed-lean-refused", 2, "code", ("confirmed",), CODE_KIND_CLASSES, ("Lean",), "refused"),
    MatrixRow("code-proposed", 2, "code", ("proposed",), CODE_KIND_CLASSES,
              ("Python", "Java", "Go", "Node", "Lean"), "unconfirmed"),
    MatrixRow("code-read", 2, "code", ("read",), CODE_KIND_CLASSES, CODE_LANGUAGES, "read"),
    # requirements mode, schema 2 — the six (language, kind class) pairs partition
    MatrixRow("req-spec-unfaithful-alloy", 2, "requirements", ("confirmed", "proposed"),
              ("spec-unfaithful",), ("Alloy",), "required"),
    MatrixRow("req-read", 2, "requirements", ("read",), REQUIREMENTS_KIND_CLASSES,
              REQUIREMENTS_LANGUAGES, "read"),
    MatrixRow("req-reading-differs", 2, "requirements", ("confirmed", "proposed"),
              ("reading-differs",), REQUIREMENTS_LANGUAGES, "no-single-encoding"),
    MatrixRow("req-other-alloy-unfilled", 2, "requirements", ("confirmed", "proposed"),
              ("other",), ("Alloy",), "vocabulary-not-filled"),
    # 2.3: "TLA+ x {spec-unfaithful, the other kinds} as one cell" — the TLA+ row enumerates no
    # conjunct sites for this page, so both of its kind classes take the same printed reason.
    MatrixRow("req-tla-unfilled", 2, "requirements", ("confirmed", "proposed"),
              ("spec-unfaithful", "other"), ("TLA+",), "vocabulary-not-filled"),
)


def kind_class(mode: str, kind: str) -> str | None:
    if mode == "code":
        return "catalogue" if kind in CODE_KINDS else None
    if kind == "spec-unfaithful":
        return "spec-unfaithful"
    if kind == "reading-differs":
        return "reading-differs"
    return "other" if kind in QUESTION_KINDS else None


def language_of(record: Mapping[str, Any], language: str | None = None) -> str:
    if language is not None:
        return language
    if record["mode"] == "requirements":
        return "Alloy"
    return PATH_SUFFIXES.get(Path(str(record["unit"]["path"])).suffix.lower(), "unknown")


def rows_matching(schema_major: int, mode: str, basis: str, kind_cls: str,
                  language: str) -> list[MatrixRow]:
    """Every row that matches one tuple — the exhaustive test asserts this list has length one."""
    out = []
    for row in _ROWS:
        if row.schema_major is not None and row.schema_major != schema_major:
            continue
        if row.schema_major is None:
            continue
        if row.mode != mode or basis not in row.basis:
            continue
        if kind_cls not in row.kind_classes or language not in row.languages:
            continue
        out.append(row)
    return out


def matrix_cell(schema_major: int, mode: str, basis: str, kind: str | None,
                language: str) -> str:
    """§2.3's cell for one tuple: ``required``, ``refused``, or one of the five ``none`` reasons."""
    kind_cls = kind_class(mode, kind) if kind is not None else None
    if kind_cls is None:
        return "refused"                      # clause 1's enum owns this, and the matrix is not asked twice
    rows = rows_matching(schema_major, mode, basis, kind_cls, language)
    if len(rows) != 1:
        raise LookupError(f"matrix is not a function: {len(rows)} rows for "
                          f"({schema_major}, {mode}, {basis}, {kind_cls}, {language})")
    return rows[0].outcome


# --- the locator's members, and §8's resolver over all three -------------------------------------------------


def sites_locator(path: str, ordinals: Sequence[int], span: str, probes: int,
                  comparable: str | None = None) -> dict:
    """``path`` is the unit's file (kept for the caller's readability); the member's own ``path`` is the ordinals."""
    """The ``sites`` member; ``sites-comparable`` is present iff the cell is the one that requires it."""
    loc: dict[str, Any] = {"kind": "sites", "path": [int(o) for o in ordinals],
                           "span_digest": span, "probes": int(probes)}
    if comparable is not None:
        loc["sites-comparable"] = comparable
    return loc


def no_single_site_locator(probes: int) -> dict:
    return {"kind": "no-single-site", "probes": int(probes)}


def no_locator(reason: str) -> dict:
    return {"kind": "none", "reason": reason}


LOCATOR_MEMBER_KEYS = {"sites": frozenset({"kind", "path", "span_digest", "probes", "sites-comparable"}),
                       "no-single-site": frozenset({"kind", "probes"}),
                       "none": frozenset({"kind", "reason"})}


@dataclass(frozen=True)
class Resolved:
    """§2.7's ladder: rung 1 the locator's span, rung 2 the unit, rung 3 neither."""

    rung: int
    address: str                       # "site" | "unit" | "unit (no-single-site)" | "unresolved"
    failure: str | None = None


def resolve_locator(record: Mapping[str, Any], head: Any) -> Resolved:
    """Resolve the locator's member against the head tree — all three members, or the resolver is not one.

    ``head`` is anything with ``has_unit(record) -> bool``, ``has_sites(record) -> bool`` and,
    for a described failure, ``why(record) -> str``.
    """
    loc = record["locator"]
    kind = loc["kind"]
    if kind == "sites":
        if head.has_sites(record):
            return Resolved(1, "site")
        if head.has_unit(record):
            return Resolved(2, "unit")
        return Resolved(3, "unresolved", head.why(record))
    if kind == "no-single-site":
        return Resolved(2, "unit (no-single-site)") if head.has_unit(record) \
            else Resolved(3, "unresolved", head.why(record))
    return Resolved(2, "unit") if head.has_unit(record) else Resolved(3, "unresolved", head.why(record))


# --- LOCATOR_PROBE_BUDGET, read from the sealed pre-run record that sets it (§2.3b, §8, §9 item 4) ----------------

_BUDGET_FILE = Path(__file__).with_name("probe-budget.yaml")


def _load_budget(path: Path = _BUDGET_FILE) -> dict:
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8"))


PROBE_BUDGET_RECORD = _load_budget()

#: §2.3b: a recorded constant that **refuses rather than truncates**.  It is read from the
#: the sealed pre-run record, not written here, because §9's item 4 makes the value the recording's
#: and the test's expectation the recording's too — 24 is the provisional figure the page
#: states, and the recording carries both.
LOCATOR_PROBE_BUDGET: int = int(PROBE_BUDGET_RECORD["value"])
PROVISIONAL_PROBE_BUDGET: int = int(PROBE_BUDGET_RECORD["provisional"])


def sealed_probe_budget(path: Path | None = None) -> dict:
    """The sealed pre-run record that sets the budget, **read at the call** (§2.3b, §8, §9 item 4).

    ``LOCATOR_PROBE_BUDGET`` is the value this module loaded at import; a caller that must refuse when
    the record is absent asks here, so "the budget is a recorded constant" is a check at the call and
    not only a fact about an import that has already succeeded.
    """
    return _load_budget(_BUDGET_FILE if path is None else path)


def probe_cause(probes: int, budget: int) -> str:
    """The one sentence an over-budget locator is refused with (§2.3b): the budget, and what it really is."""
    return (f"probe budget: {probes} sites > {budget}; the budget is a ceiling on unit size, "
            f"not a solver cost")


def probe_budget_refusal(record: Mapping[str, Any], probes: int, budget: int | None = None) -> Refusal | None:
    """§2.3b: over the budget the finding is **refused, never truncated**, and the cause is the budget's.

    One implementation of the sentence, called by ``drop_probe`` and by every caller that checks a
    locator it did not probe itself — a count (``probes``) is refused against the denominator that
    bounds it instead of being printed beside it.
    """
    limit = LOCATOR_PROBE_BUDGET if budget is None else int(budget)
    if int(probes) <= limit:
        return None
    return _refuse(record, "locator", probe_cause(int(probes), limit))


# --- §2.1 the record writer: one shape, and the two digests minted by the one pair of functions ---------------


def mint_record(*, mode: str, kind: str, unit: Mapping[str, Any], basis: str,
                direction: str = "none", witness: Any = "none", locator: Mapping[str, Any] | None = None,
                confirm_ref: Mapping[str, Any] | None = None, schema: str = SCHEMA,
                evidence: Mapping[str, Any] | None = None,
                impact: Mapping[str, Any] | None = None) -> dict:
    """§2.1's record, with ``fingerprint`` and ``shape`` computed and never supplied.

    This is the only constructor of a finding record ("nothing else in the tree may construct a
    finding record"), so a caller cannot hand in a fingerprint that does not recompute — and
    §2.2 clause 5 fails the caller that tries.  ``evidence`` is the provenance record (§2.1b):
    when a caller passes none, the honest default for the stated ``basis`` is minted — an
    external observation is never a default and must be passed, labelled ``external-unverified``.
    ``impact`` is the reported-impact record (§2.1c): when a caller passes none, the honest
    not-established form is minted — a consequence is never fabricated.
    """
    if mode == "code":
        unit = {"path": normalise_path(unit["path"]), "function": unit["function"],
                "text_digest": unit["text_digest"]}
    else:
        unit = {"req": unit["req"], "text_digest": unit["text_digest"]}
    record: dict[str, Any] = {"schema": schema, "mode": mode, "kind": kind, "unit": unit,
                              "direction": direction, "witness": witness,
                              "locator": dict(locator) if locator is not None else no_locator("read"),
                              "basis": basis,
                              "evidence": dict(evidence) if evidence is not None else P.evidence(basis=basis),
                              "impact": dict(impact) if impact is not None else I.not_established_default()}
    if confirm_ref is not None:
        record["confirm_ref"] = dict(confirm_ref)
    record["fingerprint"] = finding_fingerprint(record)
    record["shape"] = finding_shape(record)
    return record


# --- §2.2 the eight clauses, one validator --------------------------------------------------------------------


@dataclass(frozen=True)
class Refusal:
    """§2.2's refusal line: five keys, and the cause the report prints beside them.

    A refusal is not a record — a refusal that carried a record would be a finding the
    contract had already accepted — so it has no fingerprint, no shape and no store entry.
    """

    mode: str
    kind: str
    unit_key: str
    direction: str
    field: str
    cause: str = ""

    FIELDS = ("mode", "kind", "unit_key", "direction", "field")

    def line(self) -> str:
        """The five keys, in one line, and the cause in parentheses where there is one."""
        head = "refused: " + " ".join(f"{k}={getattr(self, k)}" for k in self.FIELDS)
        return head + (f" ({self.cause})" if self.cause else "")


def _refuse(record: Mapping[str, Any], field_name: str, cause: str) -> Refusal:
    unit = record.get("unit") or {}
    key = unit.get("req") if record.get("mode") == "requirements" else (
        (normalise_path(unit["path"]) + UNIT_KEY_SEPARATOR + unit["function"]) if unit.get("path") else "unknown")
    return Refusal(str(record.get("mode", "unknown")), str(record.get("kind", "unknown")),
                   key or "unknown", str(record.get("direction", "none")), field_name, cause)


def _recompute_mismatch(record: Mapping[str, Any], sighting: Mapping[str, Any] | None) -> str | None:
    """§2.2 clause 5: both digests recompute, byte for byte, from the record and from the sighting."""
    try:
        if finding_fingerprint(record) != record.get("fingerprint"):
            return "fingerprint does not recompute"
        if finding_shape(record) != record.get("shape"):
            return "shape does not recompute"
    except (KeyError, TypeError):
        return "fingerprint or shape is not recomputable from the record"
    if sighting and sighting.get("shape"):
        try:
            if finding_shape(record, text_digest=sighting["text_digest"], locator=sighting["locator"]) != sighting["shape"]:
                return "the sighting's shape does not recompute from its own text digest and locator"
        except (KeyError, TypeError):
            return "the sighting carries a shape it cannot recompute"
    return None


def _named_encoding(record: Mapping[str, Any], *, source: str | None,
                    encoding: Encoding | None) -> tuple[Encoding | None, str | None]:
    """The encoding a code record's locator claims to address, or why it cannot be obtained.

    §2.2 clause 3: "its ordinals address real sites in the encoding the record names — code mode's
    sites are ``encode_slice``'s".  A requirements-mode ``sites`` locator addresses conjunct sites,
    whose text is not in the record, so the resolution half is code mode's and this returns ``None``
    for it.  A caller with no source and no encoding cannot check resolution and is not refused for
    the absence of evidence; a source that does not encode the unit *is* evidence against it.
    """
    if encoding is not None:
        return encoding, None
    if source is None or record.get("mode") != "code":
        return None, None
    try:
        return encode(source, record["unit"]["function"]), None
    except (KeyError, SyntaxError):
        return None, "a locator for a unit this source cannot encode"


def source_for(record: Mapping[str, Any], sources: Mapping[str, str] | None) -> str | None:
    """The unit's text, from the sources the round itself holds, or ``None`` where it holds none.

    ``sources`` maps a repository-relative path to the text the round read it from — which is the
    **encoding the record's locator claims to address** (§2.2 clause 3).  This is the one function
    that picks it out, so every caller on the writing path (the producer, the renderer, the store
    and the export) hands the validator the same evidence in the same way, and a round that holds
    a unit's text cannot accept a locator that does not resolve in it.
    """
    if not sources or record.get("mode") != "code":
        return None
    unit = record.get("unit") or {}
    path = unit.get("path")
    if not isinstance(path, str) or not path:
        return None
    return sources.get(normalise_path(path))


def validate(record: Mapping[str, Any], *, language: str | None = None,
             artefacts: Iterable[str] | None = None,
             sighting: Mapping[str, Any] | None = None,
             source: str | None = None,
             encoding: Encoding | None = None) -> list[Refusal]:
    """§2.2, all eight clauses.  The four callers — producer, renderer, store, export — use this and none re-implements it.

    ``source`` (or ``encoding``) is the text the record's code unit was read from, when the caller has
    it: clause 3's resolution half then recomputes the span digest from the encoding the record names
    and refuses an ordinal that resolves to no site or a digest of a different span.  Without either,
    the record is checked for everything a record alone can prove; a caller holding the tree supplies
    it, which is what makes the rule a check rather than a sentence.
    """
    out: list[Refusal] = []

    # clause 6 first: the field set is closed in both directions, so a forbidden field is named as such
    for name in REFUSED_FIELDS:
        if name in record:
            out.append(_refuse(record, name, "a field section 2.6 refuses; weight is the report's and severity is the person's"))
    # a forbidden field is also outside the closed set; it is one refusal and one line, not two, because a
    # field counted twice inflates E4's line count for one defect
    unknown = sorted(set(record) - set(FIELDS) - set(REFUSED_FIELDS))
    for name in unknown:
        out.append(_refuse(record, name, "a field outside the closed set"))
    if out:
        return out

    # clause 1: presence, typing, closed enums, and a kind from this mode and not the other
    missing = [f for f in FIELDS if f not in record and f not in CONDITIONAL_FIELDS]
    if is_legacy_without_evidence(record):
        missing = [f for f in missing if f != "evidence"]
    if is_legacy_without_impact(record):
        missing = [f for f in missing if f != "impact"]
    for f in missing:
        out.append(_refuse(record, f, "required field absent"))
    if out:
        return out
    mode = record["mode"]
    if mode not in MODES:
        return [_refuse(record, "mode", "not a mode of section 2.1")]
    if not isinstance(record["schema"], str) or "." not in record["schema"]:
        return [_refuse(record, "schema", "schema is major.minor")]
    try:
        major = int(str(record["schema"]).split(".")[0])
    except ValueError:
        return [_refuse(record, "schema", "unknown schema major")]
    if major not in SCHEMA_MAJORS:
        return [_refuse(record, "schema", f"unknown schema major {major}")]
    if record["basis"] not in BASES:
        return [_refuse(record, "basis", "not a basis of section 2.1")]
    if record["direction"] not in DIRECTIONS:
        return [_refuse(record, "direction", "not a direction of section 2.1")]
    if kind_class(mode, record["kind"]) is None:
        return [_refuse(record, "kind", f"not a kind of mode {mode}")]
    unit = record["unit"]
    if not isinstance(unit, dict) or set(unit) != set(UNIT_KEYS[mode]):
        return [_refuse(record, "unit", f"a {mode} unit has exactly {UNIT_KEYS[mode]}")]
    if mode == "code" and is_host_path(unit["path"]):
        return [_refuse(record, "unit.path", "a host path; paths are repository-relative")]

    # clause 2: direction is present exactly where it applies
    owns_direction = record["kind"] in DIRECTION_KINDS
    if owns_direction and record["direction"] == "none":
        out.append(_refuse(record, "direction", "this kind owns a direction and this record carries none"))
    if not owns_direction and record["direction"] != "none":
        out.append(_refuse(record, "direction", "a direction on a kind that has none"))
    if out:
        return out

    # clause 3: the locator is exactly where 2.3's matrix puts it, and a sites member resolves
    cell = matrix_cell(major, mode, record["basis"], record["kind"], language_of(record, language))
    loc = record["locator"]
    if not isinstance(loc, dict) or loc.get("kind") not in LOCATOR_KINDS:
        return [_refuse(record, "locator", "not a member of the locator's union")]
    extra = set(loc) - set(LOCATOR_MEMBER_KEYS[loc["kind"]])
    if extra:
        return [_refuse(record, "locator", f"keys outside this member's set: {sorted(extra)}")]
    if cell == "refused":
        return [_refuse(record, "locator", "the matrix refuses this record outright")]
    if cell == "required":
        if loc["kind"] == "none":
            out.append(_refuse(record, "locator", "the matrix requires a locator here and this record carries none"))
        elif loc["kind"] == "sites":
            # 2.3b: the locator's `path` is the set of ordinals whose removal removes the difference,
            # so it is a non-empty list of integers and the file it addresses is the unit's own.
            if not isinstance(loc.get("path"), list) or not loc["path"] \
                    or not all(isinstance(o, int) for o in loc["path"]):
                out.append(_refuse(record, "locator", "a sites locator carries path (ordinals), span_digest and probes"))
            elif not check_hex64(loc.get("span_digest")) or loc.get("probes") is None:
                out.append(_refuse(record, "locator", "a sites locator carries path (ordinals), span_digest and probes"))
            else:
                # the resolution half: the ordinals address real sites in the encoding the record
                # names, and the digest is the normalised text of *those* sites — recomputed here,
                # never read from the locator it is checking
                named, failure = _named_encoding(record, source=source, encoding=encoding)
                if failure:
                    out.append(_refuse(record, "locator", failure))
                elif named is not None:
                    ordinals = loc["path"]
                    real = {site.ordinal for site in named.sites}
                    unresolved = [o for o in ordinals if o not in real]
                    if unresolved:
                        out.append(_refuse(record, "locator",
                                           f"a locator whose ordinal does not resolve: {unresolved}"))
                    elif span_digest(named, ordinals) != loc["span_digest"]:
                        out.append(_refuse(record, "locator",
                                           "a locator whose span digest does not match the span it names"))
        if "sites-comparable" in loc and not (mode == "requirements" and record["kind"] == "spec-unfaithful"):
            out.append(_refuse(record, "locator", "sites-comparable on a locator the matrix does not send to that cell"))
        if mode == "requirements" and record["kind"] == "spec-unfaithful" and loc["kind"] == "sites" \
                and "sites-comparable" not in loc:
            out.append(_refuse(record, "locator", "this is the one cell that requires sites-comparable"))
    else:                                    # a `none` cell: the object is refused and the reason must be the cell's
        if loc["kind"] != "none":
            out.append(_refuse(record, "locator", f"the matrix forbids a locator object here ({cell})"))
        elif loc.get("reason") not in CELL_REASONS:
            out.append(_refuse(record, "locator", "a none locator carries a reason from the closed list"))
        elif loc["reason"] != cell:
            out.append(_refuse(record, "locator", f"a reason from another cell: this cell's is {cell}"))
    if record["basis"] == "read" and loc["kind"] != "none":
        out.append(_refuse(record, "locator", "a reading has no structural address"))
    if out:
        return out

    # clause 4: the witness is an instance the round holds, and its digest recomputes
    witness = record["witness"]
    if isinstance(witness, str) and witness != "none":
        return [_refuse(record, "witness", "prose in the witness; a witness is an instance")]
    if isinstance(witness, dict):
        if set(witness) != {"artifact", "digest", "scope"}:
            return [_refuse(record, "witness", "a witness carries artifact, digest and scope and nothing else")]
        if is_host_path(witness["artifact"]):
            return [_refuse(record, "witness.artifact", "a host path; artefacts are repository-relative")]
        if artefacts is not None and witness["digest"] not in set(artefacts):
            return [_refuse(record, "witness", "a witness digest this round's artefacts do not contain")]
    if record["basis"] == "confirmed" and not isinstance(witness, dict):
        return [_refuse(record, "witness", "a confirmed finding carries the instance it rests on")]

    # clause 1, second half: confirm_ref is present iff basis is confirmed
    if record["basis"] == "confirmed" and "confirm_ref" not in record:
        return [_refuse(record, "confirm_ref", "a confirmed finding names its confirming record")]
    if record["basis"] != "confirmed" and "confirm_ref" in record:
        return [_refuse(record, "confirm_ref", "present on a record that is not confirmed")]

    # clause 5: fingerprint and shape recompute, from the record and from the sighting
    mismatch = _recompute_mismatch(record, sighting)
    if mismatch:
        return [_refuse(record, "fingerprint" if "fingerprint" in mismatch else "shape", mismatch)]

    # the provenance record (§2.1b): one validator, and the caller names the field it failed on.
    # An external observation that would serialize as a deixon-confirmed result is refused here,
    # never silently upgraded.  A pre-T4 record carries no evidence and is migrated to the
    # conservative default rather than refused.
    evidence = record.get("evidence")
    if evidence is None and is_legacy_without_evidence(record):
        evidence = legacy_evidence(record["basis"])
    for cause in P.validate(evidence, basis=record["basis"]):
        out.append(_refuse(record, "evidence", cause))
    if out:
        return out

    # the reported impact (§2.1c): one validator, and the caller names the field it failed on.
    # A vague consequence ("may cause issues") is refused here, never rendered.  A pre-T6 record
    # carries no impact and is migrated to the not-established form rather than refused.
    impact = record.get("impact")
    if impact is None and is_legacy_without_impact(record):
        impact = legacy_impact()
    for cause in I.validate(impact):
        out.append(_refuse(record, "impact", cause))
    if out:
        return out

    # clause 7: no clock; a round label is allowed and a timestamp is not, wherever it is planted
    for name, value in _walk_strings(record):
        if re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value):
            return [_refuse(record, name, "a wall-clock time; a round label is allowed and a timestamp is not")]
    return out


def _walk_strings(value: Any, prefix: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(value, str):
        yield prefix, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _walk_strings(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk_strings(v, f"{prefix}[{i}]")


class RunRefused(Exception):
    """§2.2 clause 8 and §2.4: a run holds at most one finding per fingerprint, across its passes."""


def check_one_per_fingerprint(records: Sequence[Mapping[str, Any]]) -> list[Refusal]:
    """§2.2 clause 8: two findings of one identity in one run is a refusal, not a merge."""
    seen: dict[str, int] = {}
    for r in records:
        seen[r["fingerprint"]] = seen.get(r["fingerprint"], 0) + 1
    return [_refuse(r, "fingerprint", "two findings of one fingerprint in one run")
            for r in records if seen[r["fingerprint"]] > 1]


# --- the probe: a static single-site drop, and the budget that refuses rather than truncates ------------------


@dataclass
class Probe:
    """§2.3b: one static re-check per site, and the budget that stops the run instead of trimming the path."""

    path: list[int]
    probes: int
    refused: Refusal | None = None

    @property
    def locator(self) -> dict:
        if self.path:
            return {"kind": "sites", "path": self.path, "span_digest": "", "probes": self.probes}
        return no_single_site_locator(self.probes)


def drop_probe(enc: Encoding, still_reachable: Callable[[Sequence[int]], bool],
               *, record: Mapping[str, Any] | None = None,
               budget: int | None = None) -> Probe:
    """For each site, remove it from the encoding and ask the confirmer whether the witness survives.

    ``path`` is the set of sites whose removal removes the witness.  If no single site's
    removal does, the member is ``no-single-site``.  Over the budget the finding is
    **refused**, never truncated (§2.3b, §2.5's probe row).
    """
    limit = LOCATOR_PROBE_BUDGET if budget is None else budget
    ordinals = [s.ordinal for s in enc.sites]
    if len(ordinals) > limit:
        ref = None if record is None else probe_budget_refusal(record, len(ordinals), limit)
        return Probe(path=[], probes=len(ordinals), refused=ref or Refusal(
            "unknown", "unknown", "unknown", "none", "locator", probe_cause(len(ordinals), limit)))
    path = [o for o in ordinals if not still_reachable([x for x in ordinals if x != o])]
    return Probe(path=path, probes=len(ordinals))
