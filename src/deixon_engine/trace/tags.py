"""Traceability tags carried in spec comments.

    @req R1 R4            requirement IDs this element carries
    @code Symbol ...      code symbols this element models (never a line number)
    @bound Max var ...    a constant that keeps the model finite, and the variables it bounds
    @saturation           this action is the stutter at the bound (TLA+ authoring rule 5)
    @not-checked reason   an obligation deliberately left out of the cfg, with the reason
    @question text        (Alloy run) a situation to show a person: "is this allowed?"
    @origin generated|agent   who produced this element: the skeleton generator or the agent
    @ghost [v ...]        variables that exist only for checking: kept out of scenarios and model tests.
                          With no names, on a VARIABLES declaration, it marks the variable it annotates
    @external call ...    (on a VARIABLES declaration) the variable models state held in another
                          system (a ZooKeeper node, a database row, a file); the names are the client
                          calls that change it, qualified: kazoo.client.KazooClient.create (a project
                          symbol) or redis.Redis.set (a library call). Read by confirm.py's effects check
    @assume callee: spec   (on an action; spec is a TLA+ interface module beside this one, in the
                          form Init /\\ [][Next]_v like a published interface) the statement
                          this element assumes about the callee at its source anchor. The anchor is
                          ``file: fragment [within Qual.name] [occurrence N]`` like ``@at``, and it
                          resolves to exactly the named symbol's line or the lint refuses the tag.
                          ``compose/assumptions.py`` checks an in-tree callee against the named spec
                          within stated bounds; a callee not in the tree stays person-declared and
                          is reported unchecked, never as checked. A review flags (never refuses) a
                          change that touches the anchored callee.
    @at file: fragment [within Qual.name] [occurrence N]
                          (on an action) where its step happens in the code: the line of ``file``
                          (relative to the repository root) containing ``fragment``, searched within
                          one function or class when ``within`` is given; ``occurrence`` picks the n-th
                          match. Quote the fragment ("...") to keep leading spaces. Read statically by
                          confirm.py; the lint refuses one that does not resolve to exactly one line.
    @input name: words    (requirements mode, on an action) the step depends on an outcome from outside
                          the system that may be unavailable (a database, a service, a lookup, a payment);
                          ``words`` say what, in the person's words. analyse_behaviour asks the person what
                          happens when it is unavailable (``unknown-input``)
    @actor who            (requirements mode, on an action) an outside party starts the step, but nothing
                          about the outcome comes from outside. One confirmation covers every actor step;
                          the lint suggests it when an ``@input``'s words are initiation verbs
    @unknown name         (on an action) the step that models ``@input name`` being unavailable, as the
                          person answered: stop or wait
    @inputs none: why     (requirements mode, on Next) no step depends on an outcome from outside the
                          system; ``why`` says why, in the person's words. Without it or an ``@input``, the
                          gate refuses (``inputs-undeclared``)
    @seeded-for Assert    (Alloy, on a check) the check seeds ``Assert``: it covers the facts-removed
                          test for ``Assert`` and for itself only when its command is ``Assert``'s own
                          formula by construction -- the assert's body with the one transform call
                          renamed to ``Seeded<F>T[h, h2]``, that predicate ``some h1: History |
                          T[h, h1] and Break<F>[h1, h2]``, and ``Break<F>`` the engine's edit for a
                          family the conclusion uses (``alloy/seeded.py``, checked by
                          ``lints.alloy.seed_reasons``) -- and it is measured to find its
                          counterexample. The check, ``Assert`` and its own assert share one model
                          file (``ALS-SEEDED-ARRANGEMENT``, ``ALS-SEEDED-NO-TRANSFORM``,
                          ``ALS-SEEDED-NO-COUNTEREXAMPLE``)
    @local: why           (requirements mode, on a Next action carrying @req) this step uses nothing from
                          outside the system; ``why`` says why, in the person's words. Every @req step on Next
                          carries @input, @unknown or @local (``inputs-undeclared``)
    @choice name: words   (requirements mode, on a @req element) a modelling choice the element makes that no
                          requirement states (a type, range, bound or default); ``words`` say what was chosen,
                          in the person's words. The done-gates hold until the person confirms each one
                          (``choices-unconfirmed``)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_TAG = re.compile(r"@(req|code|bound|saturation|not-checked|question|origin|ghost|grounded|at|external|assume|input|inputs|unknown|local|carried-from|unclassifiable|actor|seeded-for|choice)\b"
                  r"([^@\n]*)")
_TAG_NAMES = r"@(?:req|code|bound|saturation|not-checked|question|origin|ghost|grounded|at|external|assume|input|inputs|unknown|local|carried-from|unclassifiable|actor|seeded-for|choice)\b"
# a symbol, sql:table.col, or path:line (refused later); ``$`` for a Java synthetic method, cited as
# ``Class.method$lambda#56:24`` (an ``@`` would end the tag); parens for extractor state keys such as
# a Lean ref's ``VAR(r)`` (a ``(comment`` still ends the tag: it cannot start one)
_CODE_REF = re.compile(r"[A-Za-z_](?:[\w./:#$()\-]*[\w)])?")
_IDENT = re.compile(r"[A-Za-z_]\w*")


def _leads_line(comment: str, at: int) -> bool:
    """A tag leads its comment line (after the TLA+ or Alloy comment marker), or follows another
    tag on it; anywhere else it is prose that mentions a tag."""
    prefix = comment[comment.rfind("\n", 0, at) + 1:at]
    prefix = re.sub(r"^[\s\\*(/-]*", "", prefix)
    return not prefix or bool(re.search(_TAG_NAMES, prefix))
_LINE_REF = re.compile(r"(?:[:#]L?\d+\b|\bline\s+\d+)")


@dataclass
class Tags:
    req: list[str] = field(default_factory=list)
    code: list[str] = field(default_factory=list)
    bound: list[tuple[str, list[str]]] = field(default_factory=list)
    saturation: bool = False
    not_checked: str | None = None
    question: str | None = None
    origin: str | None = None
    ghost: list[str] = field(default_factory=list)
    ghost_bare: bool = False          # an @ghost naming no variable: it marks the declaration it annotates
    at: list["At"] = field(default_factory=list)
    external: list[list[str]] = field(default_factory=list)   # one list of call names per @external tag
    assume: list["Assume"] = field(default_factory=list)      # one Assume per @assume tag
    input: list[tuple[str, str]] = field(default_factory=list)  # (name, words) per @input tag
    unknown: list[str] = field(default_factory=list)             # the @input names an @unknown step models
    inputs: list[tuple[str, str]] = field(default_factory=list)  # (word, why) per @inputs tag; "none" is valid
    local: list[str] = field(default_factory=list)               # the why of each @local tag
    unclassifiable: list[str] = field(default_factory=list)    # the why of each @unclassifiable tag
    carried_from: list[str] = field(default_factory=list)        # specs-R elements this def carries (S5)
    grounded: list[str] = field(default_factory=list)            # grounding targets: Interface:op or golden:prop
    actor: list[str] = field(default_factory=list)               # who starts the step, per @actor tag
    seeded_for: list[str] = field(default_factory=list)          # asserts a @seeded-for check seeds (Alloy part B)
    choice: list[tuple[str, str]] = field(default_factory=list)  # (name, words) per @choice tag

    def empty(self) -> bool:
        """No tag that says what the annotated element is. ``@unclassifiable`` counts: it says the element's kind is
        deliberately undecided. ``@origin``, ``@ghost`` and ``@actor`` are read beside this question by the
        declaration path (``tla/text.py``)."""
        return not (self.req or self.code or self.bound or self.saturation or self.not_checked or self.question
                    or self.at or self.external or self.assume or self.input or self.unknown
                    or self.inputs or self.local or self.carried_from or self.seeded_for or self.unclassifiable
                    or self.choice)

    def external_calls(self) -> list[str]:
        return [c for tag in self.external for c in tag]

    def merged(self, other: "Tags") -> "Tags":
        """Both comments' tags: several comment lines may annotate one declaration."""
        return Tags(req=self.req + other.req, code=self.code + other.code, bound=self.bound + other.bound,
                    saturation=self.saturation or other.saturation,
                    not_checked=self.not_checked or other.not_checked,
                    question=self.question or other.question, origin=self.origin or other.origin,
                    ghost=self.ghost + other.ghost, ghost_bare=self.ghost_bare or other.ghost_bare,
                    at=self.at + other.at, external=self.external + other.external, assume=self.assume + other.assume,
                    input=self.input + other.input, unknown=self.unknown + other.unknown,
                    inputs=self.inputs + other.inputs, local=self.local + other.local,
                    unclassifiable=self.unclassifiable + other.unclassifiable,
                    carried_from=self.carried_from + other.carried_from,
                    grounded=self.grounded + other.grounded, actor=self.actor + other.actor,
                    seeded_for=self.seeded_for + other.seeded_for,
                    choice=self.choice + other.choice)


@dataclass(frozen=True)
class At:
    """An ``@at`` tag: where an action's step happens in the code (a source line found by fragment)."""
    file: str
    fragment: str
    within: str | None = None
    occurrence: int | None = None
    error: str | None = None          # the tag could not be read; the lint reports it


_AT = re.compile(r"^\s*(?P<file>[^\s:][^:]*?)\s*:\s*(?P<rest>.*)$")
_AT_TAIL = re.compile(r"\s+(?:within\s+(?P<within>[A-Za-z_][\w.]*)|occurrence\s+(?P<occ>\d+))\s*$")


def parse_at(text: str) -> At:
    """``file: fragment [within Qual.name] [occurrence N]``; the fragment may be quoted (\"...\")."""
    m = _AT.match(text)
    if not m or not m.group("rest").strip():
        return At("", "", error=f"expected '@at <file>: <source fragment>', got {text.strip()!r}")
    rest, within, occ = m.group("rest").rstrip(), None, None
    while True:
        t = _AT_TAIL.search(rest)
        if not t:
            break
        if t.group("within"):
            within = within or t.group("within")
        else:
            occ = occ or int(t.group("occ"))
        rest = rest[:t.start()].rstrip()
    frag = rest.strip()
    if len(frag) >= 2 and frag[0] == frag[-1] == '"':
        frag = rest.strip()[1:-1]
    if not frag.strip():
        return At(m.group("file"), "", within, occ, error="the @at tag names no source fragment")
    return At(m.group("file"), frag, within, occ)


@dataclass(frozen=True)
class Assume:
    """An ``@assume`` tag: a callee (qualified name before the colon) and the name of a TLA+
    interface module beside the spec stating what behaviour is assumed of it. The anchor after
    the callee is read like ``@at``'s (``file: fragment [within Qual.name] [occurrence N]``)."""
    callee: str
    spec: str
    at: At | None = None
    error: str | None = None          # the tag could not be read; the lint reports it


def parse_assume(text: str) -> Assume:
    """``callee: spec @ <file>: <fragment> [within Qual.name] [occurrence N]``.

    The ``@`` separating the anchor is required: without a source anchor the assumption is
    not audited and the lint refuses it. The callee part is everything before that ``@``;
    its last colon separates the spec name."""
    head, sep, anchor = text.partition("@")
    if not sep:
        return Assume(head.strip(), "", None,
                      error=f"expected '@assume <callee>: <interface module> @ <file>: <source fragment>', got {text.strip()!r}")
    callee, colon, spec = head.rpartition(":")
    callee, spec = callee.strip(), spec.strip()
    if not colon or not callee or not spec or " " in spec:
        return Assume(callee, spec, None,
                      error=f"expected '@assume <callee>: <interface module> @ <file>: <source fragment>', got {text.strip()!r}")
    at = parse_at(anchor.strip())
    if at.error:
        return Assume(callee, spec, at, error=at.error)
    return Assume(callee, spec, at)


def parse_tags(comment: str) -> Tags:
    t = Tags()
    for m in _TAG.finditer(comment):
        kind, rest = m.group(1), m.group(2)
        words = rest.replace(",", " ").split()
        if kind == "req":
            t.req.extend(words)
        elif kind in ("code", "bound"):
            # names only, up to the first token that is not one, and only where the tag leads its
            # line: "@code X  (code value 5)" cites X, and "the old @code tag" cites nothing
            if not _leads_line(comment, m.start()):
                continue
            pattern = _CODE_REF if kind == "code" else _IDENT
            names = []
            for w in words:
                if not pattern.fullmatch(w):
                    break
                names.append(w)
            if kind == "code":
                t.code.extend(names)
            elif names:
                t.bound.append((names[0], names[1:]))
        elif kind == "saturation":
            t.saturation = True
        elif kind == "not-checked":
            t.not_checked = rest.strip() or "(no reason given)"
        elif kind == "question":
            t.question = rest.strip()
        elif kind == "ghost":
            t.ghost.extend(words)
            t.ghost_bare = t.ghost_bare or not words
        elif kind == "external":
            # every word is a call name (the lint refuses one that is not a dotted identifier), and only
            # where the tag leads its line: "the old @external tag" names nothing
            if _leads_line(comment, m.start()):
                t.external.append(words)
        elif kind == "origin":
            t.origin = words[0] if words else None
        elif kind == "at":
            if _leads_line(comment, m.start()):
                t.at.append(parse_at(rest))
        elif kind == "assume":
            # "@assume callee: spec @ file: fragment ...", only where the tag leads its line;
            # the rest runs to the end of the line (the anchor itself contains '@' separators
            # only in quoted fragments, which the lint's resolver then cannot match one line)
            if _leads_line(comment, m.start()):
                # the anchor separator '@' ends the _TAG capture, so read to the end of the line
                line_end = comment.find("\n", m.start())
                full = comment[m.start():line_end if line_end >= 0 else len(comment)]
                t.assume.append(parse_assume(full[len("@assume"):].strip()))
        elif kind == "input":
            # "@input name: words", only where the tag leads its line; the lint refuses a bad name or no words
            if _leads_line(comment, m.start()):
                name, _, words_ = rest.partition(":")
                t.input.append((name.strip(), " ".join(words_.split())))
        elif kind == "unknown":
            if _leads_line(comment, m.start()):
                t.unknown.extend(words)
        elif kind == "inputs":
            # "@inputs none: why", only where the tag leads its line; the lint refuses any word but "none"
            if _leads_line(comment, m.start()):
                word, _, why = rest.partition(":")
                t.inputs.append((word.strip(), " ".join(why.split())))
        elif kind == "local":
            # "@local: why", only where the tag leads its line; the lint refuses an empty or long why
            if _leads_line(comment, m.start()):
                t.local.append(" ".join(rest.strip().removeprefix(":").split()))
        elif kind == "unclassifiable":
            # "@unclassifiable: why", only where the tag leads its line; the confirm guard
            # excuses TODO-marked variables carrying one with a non-empty why
            if _leads_line(comment, m.start()):
                t.unclassifiable.append(" ".join(rest.strip().removeprefix(":").split()))
        elif kind == "carried-from":
            if _leads_line(comment, m.start()):
                t.carried_from.extend(words)
        elif kind == "grounded":
            # "@grounded Interface:op" or "@grounded golden:property", only where the tag
            # leads its line; the lint refuses any other shape
            if _leads_line(comment, m.start()):
                t.grounded.extend(words)
        elif kind == "seeded-for":
            # it must lead its comment line, like @actor and @grounded: prose can mention it
            if _leads_line(comment, m.start()):
                t.seeded_for.extend(words)
        elif kind == "actor":
            # "@actor who", only where the tag leads its line; the lint refuses anything
            # but one word
            if _leads_line(comment, m.start()):
                t.actor.extend(words)
        elif kind == "choice":
            # "@choice name: words", only where the tag leads its line; the lint refuses a bad name or no words
            if _leads_line(comment, m.start()):
                name, _, words_ = rest.partition(":")
                t.choice.append((name.strip(), " ".join(words_.split())))
    return t


def code_ref_uses_line_number(ref: str) -> bool:
    """True when a @code reference cites a line, which goes stale with every edit."""
    if re.search(r"\$(lambda|anon)#\d+:\d+(\.\w+)?$", ref):
        return False                  # a Java synthetic method's name (``start$lambda#56:24``), not a line
    return bool(_LINE_REF.search(ref))
