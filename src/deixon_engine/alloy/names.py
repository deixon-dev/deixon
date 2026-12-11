"""Alloy's reserved words, and what to do when a name is one of them.

Alloy decides what a model means, but its lexer decides what a name *is*: a keyword cannot
be a signature, a field or an argument, and a model that tries gets a parse error pointing at
the `}` after the name ("There are 1 possible tokens that can appear here: }") rather than at
the name. That message names no cause, so this module finds the cause first, from the text.

Two callers, two answers:

- a model deixon **reads** (a person's or an agent's file) is refused, with the name, its line
  and what to do: rewriting somebody's field and every use of it is a change to the model they
  wrote, and a spec that was edited under its author is not the spec they can see;
- a model deixon **writes** (the data model generated from a schema) has its name escaped, with
  a trailing ``_``: deixon chose the name from a database column and can make it safe, so a usable
  model is better than none.

The word list is measured, not remembered: each word below was used as a field
(``sig P {} sig S { <word>: lone P }`` with a trivial run) on Alloy 6.2.0 and Alloy rejected
every one. Re-probe the list when Alloy is upgraded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Words Alloy 6.2.0 rejects as a field name, probed one by one (see the module docstring).
RESERVED = frozenset("""abstract after all always and as assert before but check disj else enum eventually
exactly expect extends fact for fun historically iden iff implies in Int int let lone module no none not once one
open or pred private releases run seq set sig since some steps String sum this triggered univ until var""".split())

#: What Alloy accepts as an identifier. A name outside this is refused for the same reason.
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")


#: A name as Alloy writes one. The model reader is not a parser, so a paragraph it over-matches can
#: carry words that are no name at all (`r.sig or ...`); those are skipped rather than reported.
_NAMED = re.compile(r"[A-Za-z_][\w$]*$")


@dataclass(frozen=True)
class Site:
    """One reserved word used as a name: ``kind`` is field/sig/pred/fun/param/fact/assert/run/check,
    ``owner`` the signature or predicate it belongs to ("" for a top-level name)."""

    kind: str
    owner: str
    name: str
    line: int


def is_reserved(name: str) -> bool:
    return name in RESERVED


def escape(name: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
    """A name Alloy accepts: the name itself, or the name with trailing ``_`` (repeated until it is
    neither reserved nor already ``taken`` in the same signature). A name outside Alloy's grammar is
    made into one first. Deterministic, so a regenerated model is byte-identical."""
    out = name
    if not IDENTIFIER.fullmatch(out):                 # not a name Alloy reads: make one, losing nothing else
        out = re.sub(r"\W+", "_", out).strip("_") or "x"
        if not (out[0].isalpha() or out[0] == "_"):
            out = "x_" + out
    while is_reserved(out) or out in taken:
        out += "_"
    return out


#: Words that sit in front of a name rather than being one.
_MODIFIERS = ("var", "disj", "private")


def _fields(model, p) -> list[tuple[str, int]]:
    """(name, line) for every field name declared in one signature's body.

    A declaration is a list of names, a colon, then the type; a body separates declarations by commas.
    So a comma-separated piece with no colon is more names for the declaration that follows it
    (`no, some: lone S`), and `var`/`disj` in front of a name are modifiers, not names.
    """
    body_at = p.start + model.code[p.start:p.end].find("{") + 1
    body = model.code[body_at:p.end - 1]
    out: list[tuple[str, int]] = []
    names: list[tuple[str, int]] = []

    def words(piece: str, offset: int) -> list[tuple[str, int]]:
        """The names in one piece: a modifier in front of the last word is a modifier, never a name."""
        words = piece.split()
        if len(words) > 1:
            words = [w for w in words[:-1] if w not in _MODIFIERS] + words[-1:]
        return [(w, model.code.count("\n", 0, body_at + offset + piece.find(w)) + 1) for w in words]

    offset = 0
    for piece in body.split(","):
        if ":" in piece:
            names += words(piece.split(":", 1)[0], offset)
            out += names
            names = []
        else:
            names += words(piece, offset)
        offset += len(piece) + 1
    return out


def _params(model, p) -> list[tuple[str, int]]:
    """(name, line) for every parameter in a predicate's or function's ``[...]`` list. Only the head of
    the paragraph is read (up to its body), so a box join in the body (`s.f[none]`) is not a parameter
    list, and a leading `disj` or `private` is a modifier rather than an argument name."""
    whole = model.code[p.start:p.end]
    head = whole[:whole.find("{")] if "{" in whole else whole
    opened = head.find("[")
    if opened < 0:
        return []
    closed = head.find("]", opened)
    if closed < 0:
        return []
    out = []
    offset = opened + 1
    for decl in head[opened + 1:closed].split(","):
        m = re.match(r"\s*(?:(?:disj|private)\s+)?([A-Za-z_][\w$]*)", decl)
        if m:
            line = model.code.count("\n", 0, p.start + offset + m.start(1)) + 1
            out.append((m.group(1), line))
        offset += len(decl) + 1
    return out


#: A quantifier or ``let`` that binds names: `all n: S`, `some disj a, b: S`, `let n = ...`.
#: `one sig S` is not one (the name after the quantifier there is Alloy's own `sig`), so a colon or
#: an equals sign must follow the names.
_BINDING = re.compile(r"\b(?:all|some|lone|one|no|sum|exactly|let)\s+(?:disj\s+)?"
                      r"([A-Za-z_][\w$]*(?:\s*,\s*(?:disj\s+)?[A-Za-z_][\w$]*)*)\s*[:=]")

#: An enum declaration and its members: `enum Colour { red, no }`.
_ENUM = re.compile(r"\benum\s+([A-Za-z_][\w$]*)\s*\{([^}]*)\}")

#: A set comprehension, which binds names the same way a quantifier does: `{no: S | ...}`.
_COMPREHEND = re.compile(r"\{\s*([A-Za-z_][\w$]*(?:\s*,\s*[A-Za-z_][\w$]*)*)\s*:\s*[^{}|]*\|")

#: A module declaration: its name, which is the last word before the end of the line.
_MODULE = re.compile(r"^\s*module\s+(\S+)\s*$", re.M)


def _after_colon(code: str, at: int) -> bool:
    """Whether the text before ``at`` ends in a colon: then the word after it is a type's multiplicity
    (`a: one Int`), not a quantifier binding anything."""
    before = code[:at].rstrip()
    return before.endswith(":")


def _bindings(model) -> list[tuple[str, int]]:
    """(name, line) for every name a quantifier, a ``let`` or an enum declaration binds.

    Signature bodies are skipped: a field's multiplicity (`pre: one Int, post: one Int`) reads like a
    quantifier binding to a scan, and a field is found by ``_fields`` anyway."""
    spans = [(p.start, p.end) for p in model.paragraphs if p.kind == "sig"]
    inside = lambda i: any(a <= i < b for a, b in spans)
    out: list[tuple[str, int]] = []
    for m in _BINDING.finditer(model.code):
        if inside(m.start()) or _after_colon(model.code, m.start()):
            continue                # a sig body, or a type position (`a: one Int, b: ...` is a declaration)
        for word in m.group(1).split(","):
            out.append((word.strip().removeprefix("disj "), model.code.count("\n", 0, m.start(1)) + 1))
    for m in _ENUM.finditer(model.code):
        line = model.code.count("\n", 0, m.start(1)) + 1
        out.append((m.group(1), line))
        for word in m.group(2).split(","):
            if word.strip():
                out.append((word.strip(), line))
    for m in _COMPREHEND.finditer(model.code):
        for word in m.group(1).split(","):
            out.append((word.strip(), model.code.count("\n", 0, m.start(1)) + 1))
    return out


def sites(text: str) -> list[Site]:
    """Every place ``text`` uses an Alloy keyword as a name, in file order.

    Read with the model reader, not a parser: the point is to find the name Alloy will refuse,
    before Alloy is asked and reports a brace instead. The names read are the ones a model declares:
    the module's, a signature's (and, in its body, its fields), a predicate's or function's and its
    arguments, a fact's, assert's, run's or check's, and the names a quantifier, a ``let`` or an
    enum binds. A keyword anywhere else is Alloy's own word, not a name."""
    from .text import read_model

    model = read_model(text)
    found: list[Site] = []
    for p in model.paragraphs:
        if p.kind == "sig":
            head = model.code[p.start:p.start + model.code[p.start:p.end].find("{")]
            names = [n.strip() for n in p.name.split(",")]
            # The reader is not a parser: a keyword used as a field (`r.sig`) makes it over-match a
            # paragraph, and a paragraph whose names are not all names declares nothing.
            if not all(_NAMED.fullmatch(n) for n in names):
                continue
            for name in names:
                if name and is_reserved(name):
                    at = re.search(rf"\b{re.escape(name)}\b", head)
                    line = model.code.count("\n", 0, p.start + at.start()) + 1 if at else p.line
                    found.append(Site("sig", "", name, line))
            owner = ", ".join(names)
            for name, line in _fields(model, p):
                if is_reserved(name):
                    found.append(Site("field", owner, name, line))
        elif p.kind in ("pred", "fun"):
            if p.name and is_reserved(p.name):
                found.append(Site(p.kind, "", p.name, p.line))
            for name, line in _params(model, p):
                if is_reserved(name):
                    found.append(Site("param", p.name, name, line))
        elif p.kind in ("fact", "assert", "run", "check") and p.name and is_reserved(p.name):
            found.append(Site(p.kind, "", p.name, p.line))
    for name, line in _bindings(model):
        if is_reserved(name):
            found.append(Site("variable", "", name, line))
    for m in _MODULE.finditer(model.code):
        name = m.group(1).rsplit("/", 1)[-1]
        if is_reserved(name):
            found.append(Site("module", "", name, model.code.count("\n", 0, m.start(1)) + 1))
    found.sort(key=lambda s: s.line)
    return found


def _describe(site: Site) -> str:
    where = {"field": f"a field of signature `{site.owner}`", "param": f"an argument of `{site.owner}`",
             "sig": "a signature name", "pred": "a predicate name", "fun": "a function name",
             "fact": "a fact name", "assert": "an assert name", "run": "a run's name",
             "check": "a check's name",
             "variable": "a name a quantifier, a `let` or a comprehension binds",
             "module": "the model's module name"}.get(
                 site.kind, f"a {site.kind} name")
    return f"`{site.name}` (line {site.line}) is {where}"


def refusal_message(sites: list[Site], name: str = "the model") -> str:
    """The refusal sentence: what Alloy cannot parse, which name caused it, and what to do."""
    shown = "; ".join(_describe(s) for s in sites[:4])
    more = f"; and {len(sites) - 4} more" if len(sites) > 4 else ""
    first = sites[0].name
    return (f"{name} uses an Alloy keyword as a name, so Alloy cannot parse it: {shown}{more}. "
            f"Rename each one (for example `{first}` to `{first}_`) and every use of it in the "
            "model: a keyword is never a legal identifier, and deixon does not rename names in a "
            "model it did not write.")
