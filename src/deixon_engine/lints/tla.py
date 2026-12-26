"""Lints for agent-written TLA+ specs.

Static lints read the module and cfg; run lints read a TLC result. Each returns a list
of findings; ``lint_static`` and ``lint_run`` collect them all. A spec with any finding
produces no verdict (``gates.check_tla``).

Markers that change a lint (the spec's own tags are in ``trace/tags.py``):

- ``\\* @assume <callee>: <interface module> @ <file>: <fragment> [...]`` on a definition: the
  anchor must resolve to exactly one line of the named callee (``TAG-ASSUME-*`` findings, like
  ``@at``); an ``@assume`` on a VARIABLES/CONSTANTS declaration is misplaced.

- ``\\* @not-checked <reason>`` on a definition: an obligation (or an unwritten action) left
  out of the cfg on purpose, an explicit opt-out; TLA-ORPHAN does not report it (and a
  property no cfg declares is otherwise refused as an orphan).
- ``\\* @bound Name [var ...]`` on a constant: TLA-BOUND-UNGUARDED requires it in a guard.
- ``\\* @control <reason>`` anywhere in a **.cfg** (not the module): the cfg is a control or
  isolation config that switches actions off on purpose (a constant set to 0, a fixed variant).
  For that cfg only, TLA-DEAD-ACTION and TLA-DEADLOCK-OFF (``CHECK_DEADLOCK FALSE``) are warnings
  (``run_warnings``), not refusals. The reason
  is required: a bare ``@control`` downgrades nothing, and the refusal says so. Under a control
  cfg (or for a module whose cfgs are all control cfgs: a control copy of a spec), TLA-ORPHAN
  accepts an obligation that any cfg beside the module declares.
- ``\\* @spec <Module>`` anywhere in a **.cfg**: the cfg belongs to that module whatever it is
  called (``tla.cfg.cfg_owner``); otherwise ``<Module>.cfg`` or ``<Module>_<suffix>.cfg``.
"""

from __future__ import annotations

import ast
import builtins
import re
from pathlib import Path

from ..checker.tlc import TLCRun
from ..errors import Refusal
from ..tla.cfg import TlcConfig
from ..tla.text import (Definition, TlaModule, identifiers, primed_variables, tla_tags,
                        top_level_conjuncts, top_level_disjuncts)
from ..trace.tags import code_ref_uses_line_number
from .findings import Finding

_STUTTER_PART = re.compile(r"^(UNCHANGED\b.*|TRUE|~\s*ENABLED\b.*|\\lnot\s*ENABLED\b.*)$", re.S)
_UNBOUNDED_TYPE = re.compile(r"\\in\s*(Nat|Int|Real|STRING)\b|\bSeq\s*\(|SUBSET\s+(Nat|Int)\b")


def _box_action(body: str) -> str | None:
    """The expression E in ``[][E]_v`` (brackets balanced), or None."""
    m = re.search(r"\[\]\s*\[", body)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(body) and depth:
        depth += {"[": 1, "]": -1}.get(body[i], 0)
        i += 1
    return body[m.end():i - 1] if depth == 0 else None


def next_expression(mod: TlaModule, cfg: TlcConfig) -> str:
    """The next-state relation as text: the cfg's NEXT, the E of SPECIFICATION's [][E]_v, or Next."""
    if cfg.next and (d := mod.definition(cfg.next)):
        return cfg.next
    if cfg.specification and (spec := mod.definition(cfg.specification)):
        expr = _box_action(spec.body)
        if expr is not None:
            return expr.strip()
    return "Next"


def next_holder(mod: TlaModule, cfg: TlcConfig) -> str | None:
    """The definition whose comment speaks for the whole next-state relation: Next (or the cfg's NEXT) when the
    relation is a name, else the SPECIFICATION definition that writes it inline."""
    expr = next_expression(mod, cfg)
    if re.fullmatch(r"\w+", expr) and mod.definition(expr):
        return expr
    if cfg.specification and mod.definition(cfg.specification):
        return cfg.specification
    return None


def next_actions(mod: TlaModule, cfg: TlcConfig) -> list[str]:
    """The top-level disjuncts of the next-state relation (names or inline formulas)."""
    expr = next_expression(mod, cfg)
    if re.fullmatch(r"\w+", expr):
        d = mod.definition(expr)
        if not d:
            return []
        expr = d.body
    return [p.strip() for p in top_level_disjuncts(expr)]


def next_relation_definitions(mod: TlaModule, cfg: TlcConfig) -> set[str]:
    """Every definition the next-state relation reaches, the relation itself included."""
    return reachable_definitions(mod, sorted(identifiers(next_expression(mod, cfg))))


def next_relation_text(mod: TlaModule, cfg: TlcConfig) -> str:
    """All formula text the next-state relation can execute, inline parts included."""
    defs = next_relation_definitions(mod, cfg)
    return "\n".join([next_expression(mod, cfg)] + [mod.definitions[n].body for n in sorted(defs)])


def reachable_definitions(mod: TlaModule, roots: list[str]) -> set[str]:
    seen: set[str] = set()
    stack = [r for r in roots if r in mod.definitions]
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        for ident in identifiers(mod.definitions[n].body):
            if ident in mod.definitions and ident not in seen:
                stack.append(ident)
    return seen


def lint_constraints(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    found = []
    for c in cfg.constraints:
        found.append(Finding("TLA-CONSTRAINT", f"cfg declares CONSTRAINT {c}; bound with action guards "
                             "and a declared type invariant instead (TLA+ authoring rule 5)", "cfg"))
    for c in cfg.action_constraints:
        found.append(Finding("TLA-CONSTRAINT", f"cfg declares ACTION_CONSTRAINT {c}; generated specs use "
                             "no state or action constraints", "cfg"))
    return found


_DEADLOCK_OFF = ("CHECK_DEADLOCK FALSE silences deadlock detection everywhere; use a guarded Done step at the "
                 "legitimate end state")


def lint_deadlock_check(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """``CHECK_DEADLOCK FALSE`` is refused, except in a cfg marked ``\\* @control <reason>`` (a control or
    isolation run, e.g. one that models a blocking call with no completing step), where ``run_warnings``
    reports it instead. A bare ``@control`` downgrades nothing."""
    if cfg.check_deadlock is not False:
        return []
    control = getattr(cfg, "control", None)
    if control:
        return []
    hint = ("; this cfg's @control marker gives no reason, so it does not count as a control: write "
            "'\\* @control <why deadlock checking is off>'" if control == "" else
            "; a control or isolation cfg may switch it off when marked '\\* @control <reason>'")
    return [Finding("TLA-DEADLOCK-OFF", _DEADLOCK_OFF + hint, "cfg")]


def lint_declares_obligation(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    if not cfg.invariants and not cfg.properties:
        return [Finding("TLA-NO-OBLIGATION", "cfg declares no INVARIANT and no PROPERTY, so TLC checks "
                        "none of the spec's obligations", "cfg")]
    return []


def _is_unguarded_stutter(body: str) -> bool:
    parts = top_level_conjuncts(body)
    return bool(parts) and all(_STUTTER_PART.match(p.strip()) for p in parts) and \
        any(p.strip().startswith("UNCHANGED") for p in parts)


def lint_unguarded_stutter(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    found = []
    for disjunct in next_actions(mod, cfg):
        name = disjunct.split("(")[0].strip()
        d = mod.definition(name)
        body = d.body if d else disjunct
        if _is_unguarded_stutter(body):
            found.append(Finding("TLA-UNGUARDED-STUTTER", f"next-state disjunct {name!r} stutters with no state "
                                 "guard, which hides every deadlock; guard it with a concrete completion "
                                 "condition (TLA+ authoring rule 1)", f"line {d.line}" if d else "Next"))
    return found


def _referenced_anywhere(mod: TlaModule, name: str) -> bool:
    # a subscript ([][Next]_v, WF_v(A), SF_v(A)) is a use: '_' is a word character, so allow it there
    pat = re.compile(rf"(?:(?<![\w])|(?<=\]_)|(?<=\b[WS]F_)){re.escape(name)}(?![\w])")
    return any(pat.search(d.body) for n, d in mod.definitions.items() if n != name)


def _dir_cfgs(directory) -> dict:
    """Every cfg in ``directory`` that can be read, by file.

    A file that is not a TLC cfg -- another tool's own ``setup.cfg`` beside a spec, a cfg the reader
    refuses -- is skipped here, as an unreadable one is: this walk reads whatever sits in the folder,
    and the person who put it there did not ask for it to be checked. A cfg the caller **names** is
    still refused (``load_cfg`` names the file and the line), so the skip stops nothing that was
    asked for."""
    from ..tla.cfg import load_cfg
    out = {}
    for p in sorted(directory.glob("*.cfg")):
        try:
            out[p] = load_cfg(p)
        except (OSError, ValueError, UnicodeDecodeError, Refusal):
            continue
    return out


def sibling_cfgs(mod: TlaModule) -> dict[str, TlcConfig]:
    """The other cfgs of this module beside it: one cfg per property is normal, as TLC stops at
    the first violation.

    A cfg belongs to the module its ``\\* @spec <Module>`` marker names, else to the module with the
    longest name ``M`` such that the cfg is ``M.cfg`` or ``M_<suffix>.cfg`` (``tla.cfg.cfg_owner``:
    never a bare prefix, so ``RecipeIface.cfg`` is RecipeIface's, not Recipe's). A cfg no module owns
    by name is this module's when its SPECIFICATION (or INIT) and every obligation it declares are
    defined here and in no other module beside it. Its SPECIFICATION (or INIT) must be defined in the
    module either way.
    """
    from ..tla.cfg import cfg_owner
    if mod.path is None or not mod.path.parent.is_dir():
        return {}
    modules = [p.stem for p in mod.path.parent.glob("*.tla")]
    others = None
    out = {}
    for p, c in _dir_cfgs(mod.path.parent).items():
        if (c.specification or c.init) not in mod.definitions:
            continue
        owner = cfg_owner(p.name, modules, c.spec)
        if owner is None and not c.spec:
            names = {n for n in [c.specification, c.init, c.next] + c.declared() if n}
            if not names <= set(mod.definitions):
                continue
            if others is None:
                from ..tla.text import load_module
                others = {}
                for q in mod.path.parent.glob("*.tla"):
                    if q.stem != mod.name:
                        try:
                            others[q.stem] = set(load_module(q).definitions)
                        except (OSError, UnicodeDecodeError, ValueError):
                            others[q.stem] = set()
            if not any(names <= defs for defs in others.values()):
                owner = mod.name
        if owner == mod.name:
            out[p.name] = c
    return out


def lint_orphan_definitions(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """A definition nothing uses is dead code or an undeclared obligation.

    An obligation declared by another cfg of the same module is not an orphan. Under a control cfg
    (``\\* @control <reason>``), or for a module whose cfgs are all control cfgs (a control copy of a
    spec), an obligation declared by any cfg beside the module is not an orphan either: a control
    checks one property of a spec whose other properties its sibling cfgs check. A definition tagged
    ``\\* @not-checked <reason>`` is an explicit opt-out.
    """
    siblings = sibling_cfgs(mod)
    used = set(cfg.declared()) | {cfg.specification, cfg.init, cfg.next, cfg.symmetry} | set(cfg.constraints)
    used |= {n for c in siblings.values() for n in c.declared()}
    control = bool(getattr(cfg, "control", None)) or \
        (bool(siblings) and all(getattr(c, "control", None) for c in siblings.values()))
    if control and mod.path is not None and mod.path.parent.is_dir():
        used |= {n for c in _dir_cfgs(mod.path.parent).values() for n in c.declared()}
    where = f"this cfg or any other cfg of {mod.name} ({', '.join(siblings)})" if siblings else "the cfg"
    if control:
        where = f"any cfg beside {mod.name} (this is a control cfg)"
    hint = ("; this cfg's @control marker gives no reason, so it does not count as a control: write "
            "'\\* @control <why>'" if getattr(cfg, "control", None) == "" else "")
    found = []
    for name, d in mod.definitions.items():
        if name in used or d.tags.not_checked is not None or name == "vars":
            continue
        if not _referenced_anywhere(mod, name):
            found.append(Finding("TLA-ORPHAN", f"{name} is defined but neither declared in {where} nor used; "
                                 "declare it, tag it '@not-checked <reason>', or delete it" + hint,
                                 f"line {d.line}"))
    return found


def _is_instance(d: Definition) -> bool:
    return d.body.startswith("INSTANCE")


def instances(mod: TlaModule, text: str, library: list | None = None):
    """Per ``Alias == INSTANCE M [WITH p <- e, ...]`` that ``text`` calls as ``Alias!Op``: the
    instantiated module, the substitutions (parameter -> expression text) and the definitions
    of M those calls reach. Modules not found on the search path are skipped."""
    from pathlib import Path
    from ..tla.text import load_module
    dirs = ([mod.path.parent] if mod.path else []) + [Path(d) for d in (library or [])]
    for alias, d in mod.definitions.items():
        m = re.match(r"INSTANCE\s+(\w+)(?:\s+WITH\s+(.*))?$", d.body, re.S)
        if not m:
            continue
        ops = sorted(set(re.findall(rf"\b{re.escape(alias)}!(\w+)", text)))
        path = next((p / f"{m.group(1)}.tla" for p in dirs if (p / f"{m.group(1)}.tla").exists()), None)
        if not ops or path is None:
            continue
        other = load_module(path)
        subs = {s.group(1): s.group(2).strip()
                for part in re.split(r",(?![^(\[{<]*[)\]}>])", m.group(2) or "")
                if (s := re.match(r"\s*(\w+)\s*<-\s*(.*)$", part, re.S))}
        yield other, subs, sorted(reachable_definitions(other, ops))


def instance_text(mod: TlaModule, text: str, library: list | None = None) -> str:
    """Bodies of the instantiated modules' operators that ``text`` calls as ``Alias!Op``.

    Variables substituted by name (the default) keep their names; ``WITH v <- w`` renames
    are applied. Modules not found on the search path contribute nothing.
    """
    out = []
    for other, subs, names in instances(mod, text, library):
        for name in names:
            body = other.definitions[name].body
            for a, b in subs.items():
                if re.fullmatch(r"\w+", b):
                    body = re.sub(rf"\b{a}'", f"{b}'", body)
            out.append(body)
    return "\n".join(out)


def instance_guards(mod: TlaModule, text: str, const: str, library: list | None = None) -> list[str]:
    """Guards on ``const`` inside the instantiated operators ``text`` calls, where ``const`` is
    passed into the instance (by name, or within a ``WITH p <- e`` expression)."""
    out = []
    for other, subs, names in instances(mod, text, library):
        params = {c for c in other.constants if const in identifiers(subs.get(c, c))}
        for name in names:
            d = other.definitions[name]
            if _is_instance(d):
                continue
            out += [p for p in top_level_conjuncts(d.body) if params & identifiers(p) and "'" not in p]
    return out


def lint_frozen_variables(mod: TlaModule, cfg: TlcConfig, library: list | None = None) -> list[Finding]:
    text = next_relation_text(mod, cfg)
    text += "\n" + instance_text(mod, text, library)
    written = primed_variables(re.sub(r"UNCHANGED\s*(<<[^>]*>>|\w+)", "", text))
    found = []
    for inv in cfg.invariants:
        d = mod.definition(inv)
        if not d:
            continue
        refs = identifiers(d.body) & set(mod.variables)
        frozen = sorted(v for v in refs if v not in written)
        if refs and len(frozen) == len(refs):
            found.append(Finding("TLA-FROZEN", f"invariant {inv} reads only {', '.join(frozen)}, which no action "
                                 "writes, so it cannot be violated by any step", f"line {d.line}"))
    return found


def _bound_constants(mod: TlaModule) -> dict[str, tuple[Definition | None, list[str]]]:
    out: dict[str, tuple[Definition | None, list[str]]] = {}
    for d in mod.definitions.values():
        for const, vars_ in d.tags.bound:
            out[const] = (d, vars_)
    for _, _, comment in mod.comments:
        for const, vars_ in tla_tags(comment).bound:
            out.setdefault(const, (None, vars_))
    return out


_IF_CONDITION = re.compile(r"\bIF\b(.*?)\bTHEN\b", re.S)


def _if_conditions(mod: TlaModule, name: str) -> list[str]:
    """The conditions of the IFs in a definition's body: each ``IF`` up to its ``THEN``.
    Nested IFs yield each condition in turn; a condition holding a nested IF's ``THEN`` is still scanned,
    since only the identifiers (unprimed) matter."""
    return [m.group(1) for m in _IF_CONDITION.finditer(mod.definitions[name].body or "")]


def lint_bounds(mod: TlaModule, cfg: TlcConfig, library: list | None = None) -> list[Finding]:
    """Every variable is bounded by a declared type invariant; every @bound constant guards something."""
    found = []
    # a type invariant constrains variables directly, or through an instantiated module's own
    # type invariant (O!OTypeOK in a composition spec)
    type_invs = [n for n in cfg.invariants if (d := mod.definition(n)) and
                 ((set(mod.variables) & identifiers(d.body) and "\\in" in d.body)
                  or re.search(r"\b\w+!\w*TypeOK\w*\b", d.body))]
    if mod.variables and not type_invs:
        found.append(Finding("TLA-NO-TYPE-INVARIANT", "no declared invariant constrains the variables' types, "
                             "so a broken bound would go unreported (TLA+ authoring rule 3)", "cfg"))
    for n in type_invs:
        d = mod.definition(n)
        for part in top_level_conjuncts(d.body):
            if _UNBOUNDED_TYPE.search(part):
                var = next(iter(identifiers(part) & set(mod.variables)), "?")
                lenbound = re.search(rf"Len\(\s*{re.escape(var)}\s*\)\s*(<=|<|\\leq)", d.body)
                if not lenbound:
                    found.append(Finding("TLA-UNBOUNDED", f"{n} lets {var} range over an unbounded set ({part.strip()}); "
                                         "bound it with an @bound constant", f"line {d.line}"))
    actions = next_relation_definitions(mod, cfg)
    for const, (d, _vars) in _bound_constants(mod).items():
        if const not in cfg.constants:
            found.append(Finding("TLA-BOUND-UNSET", f"@bound constant {const} has no value in the cfg", "cfg"))
        guards = [p for n in actions if not _is_instance(mod.definitions[n])
                  for p in top_level_conjuncts(mod.definitions[n].body) if const in identifiers(p) and "'" not in p]
        if not guards:
            # an IF condition bounding a branch: the constant guards the branch even though
            # the IF sits nested with primed branches, so top-level conjuncts miss it
            guards = [c for n in actions if not _is_instance(mod.definitions[n]) for c in _if_conditions(mod, n)
                      if const in identifiers(c) and "'" not in c]
        if not guards:
            # a guard inside an instantiated operator (H!CompleteAll) the constant is passed into
            guards = instance_guards(mod, next_relation_text(mod, cfg), const, library)
        if not guards:
            line = d.line if d else mod.declaration_tags.get(const, (None,))[0]
            found.append(Finding("TLA-BOUND-UNGUARDED", f"@bound constant {const} appears in no action guard, so "
                                 "it bounds nothing", f"line {line}" if line else ""))
    return found


def lint_init_only_liveness(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    found = []
    for p in cfg.properties:
        d = mod.definition(p)
        if not d:
            continue
        body = d.body.strip()
        if body.startswith("[]") or body.startswith("\\A") or body.startswith("\\E"):
            continue
        if re.search(r"=>\s*(<>|\[\])", body) and "~>" not in body:
            found.append(Finding("TLA-INIT-ONLY", f"property {p} has the form P => <>Q (or P => []Q) outside []; "
                                 "TLC evaluates it only in the initial state; write [](P => <>Q) or P ~> Q",
                                 f"line {d.line}"))
    return found


def lint_tags(mod: TlaModule, cfg: TlcConfig, *, requirement_ids: set[str] | None = None,
              code_symbols: set[str] | None = None) -> list[Finding]:
    found = []
    # An @req sits on a declared obligation, or on an action of the next-state relation: the
    # behaviour that carries the requirement (scenarios are exported per such action).
    declared = set(cfg.declared()) | next_relation_definitions(mod, cfg)
    for name, d in mod.definitions.items():
        seen_req: list[str] = []
        for req in d.tags.req:
            if req in seen_req:
                found.append(Finding("TAG-REQ-DUPLICATE", f"{name} carries @req {req} more than once; one "
                                     "requirement id on one element, once", f"line {d.line}"))
            else:
                seen_req.append(req)
            if requirement_ids is not None and req not in requirement_ids:
                found.append(Finding("TAG-REQ-UNKNOWN", f"{name} carries @req {req}, which the requirements "
                                     "document does not define", f"line {d.line}"))
            if name not in declared:
                found.append(Finding("TAG-REQ-UNDECLARED", f"{name} carries @req {req} but is neither declared in "
                                     "the cfg nor an action of the next-state relation, so nothing checks it",
                                     f"line {d.line}"))
    # @code on definitions, and on the variables and constants a declaration-block comment annotates
    cited = [(name, d.line, d.tags.code) for name, d in mod.definitions.items()]
    cited += [(name, line, tags.code) for name, (line, tags) in mod.declaration_tags.items()]
    for name, line, refs in cited:
        for ref in refs:
            if code_ref_uses_line_number(ref):
                found.append(Finding("TAG-CODE-LINE", f"{name} cites code by line ({ref}); cite the symbol",
                                     f"line {line}"))
            elif code_symbols is not None and ref not in code_symbols:
                found.append(Finding("TAG-CODE-UNKNOWN", f"{name} cites {ref}, which the code index does not "
                                     "contain; the model may be stale", f"line {line}"))
    return found


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def lint_copied_sentences(mod: TlaModule, cfg: TlcConfig, *, sentences: dict[str, str] | None = None,
                          window: int = 8) -> list[Finding]:
    """A comment repeating a requirement's sentence is a second copy that will drift."""
    if not sentences:
        return []
    found = []
    comment_words = [" ".join(_words(c[2])) for c in mod.comments]
    for rid, sentence in sentences.items():
        w = _words(sentence)
        if len(w) < window:
            continue
        grams = {" ".join(w[i:i + window]) for i in range(len(w) - window + 1)}
        if any(g in cw for cw in comment_words for g in grams):
            found.append(Finding("TAG-COPIED-SENTENCE", f"a comment copies requirement {rid}'s sentence; tag the "
                                 f"element '@req {rid}' instead"))
    return found


def lint_claims(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """A checked property's English claim must clear the quality floor (``claim_quality``):
    one plain sentence stating what must hold, in the reader's terms, not boilerplate and
    not a restatement of the formula. A missing claim is the claim gate's refusal
    (``skeleton/tla.py``), never this lint's: blank reads clean here."""
    from .claim_quality import claim_above, vague_reasons
    found = []
    lines = mod.text.splitlines()
    for name in cfg.declared():
        if name == "TypeOK":
            continue
        d = mod.definition(name)
        if d is None:
            continue
        claim = claim_above(lines, d.line - 1, "\\*")
        if not claim:
            continue
        reasons = vague_reasons(claim, d.body, name)
        if reasons:
            found.append(Finding("CLAIM-VAGUE", f"property {name}'s English claim "
                                 f"{'; '.join(reasons)}: {claim[:100]!r}; state what must hold in "
                                 "the reader's terms, not the formula", f"line {d.line}"))
    return found


_ASSUME_CALLEE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")


def lint_assume_tags(mod: TlaModule, cfg: TlcConfig, *, code_root=None, code_index=None) -> list[Finding]:
    """An ``@assume`` tag names a callee and an interface module beside the spec, anchored to the
    callee's source like ``@at`` (``trace/points.py``). With the code at hand (``code_root`` or
    ``code_index``) the anchor must resolve to exactly one line inside the named callee's own
    lines, and the callee must be a dotted name; with no code at hand only the tag's shape is
    checked, as ``lint_at_tags`` does for ``@at``. An ``@assume`` in the VARIABLES/CONSTANTS block
    is misplaced: it annotates a step, not a variable."""
    found = [Finding("TAG-ASSUME-MISPLACED", f"an @assume tag sits in the VARIABLES/CONSTANTS block (on {name}); it "
                     "annotates a step's assumed callee, so put it directly above the action",
                     f"line {line}")
             for name, (line, tags) in mod.declaration_tags.items() if tags.assume]
    root = code_root if code_root is not None else (code_index.root if code_index is not None else None)
    for name, d in mod.definitions.items():
        for a in d.tags.assume:
            if a.error:
                found.append(Finding("TAG-ASSUME-FORM", f"{name}: {a.error}", f"line {d.line}"))
                continue
            if not _ASSUME_CALLEE.fullmatch(a.callee):
                found.append(Finding("TAG-ASSUME-CALLEE", f"{name}'s @assume names {a.callee!r}, which is not a "
                                     "dotted callee name (package.module.Class.method)", f"line {d.line}"))
                continue
            if root is None:
                continue
            from ..trace.points import PointError, resolve_point
            assert a.at is not None
            try:
                line = resolve_point(root, a.at.file, a.at.fragment, within=a.at.within,
                                     occurrence=a.at.occurrence)
            except PointError as exc:
                found.append(Finding("TAG-ASSUME-UNRESOLVED", f"{name}'s @assume anchor does not name one line: {exc}",
                                     f"line {d.line}"))
                continue
            if code_index is not None:
                sym = code_index.resolve(a.callee)
                if sym is not None and sym.kind in ("function", "method"):
                    if not (sym.start <= line <= sym.end and Path(a.at.file) == Path(sym.file)):
                        found.append(Finding("TAG-ASSUME-WRONG-CALLEE",
                                             f"{name}'s @assume anchor {a.at.file}:{line} is not inside {a.callee} "
                                             f"({sym.file}:{sym.start}-{sym.end}); the anchor must name the callee's "
                                             "own line", f"line {d.line}"))
    return found


def lint_at_tags(mod: TlaModule, cfg: TlcConfig, *, code_root=None) -> list[Finding]:
    """An ``@at`` tag must name exactly one line of the code (``trace/points.py``), and an action carries at
    most one. Checked only when the code is at hand (``code_root``); a spec checked alone is not linted
    for it. A step location that drifts away from its line is caught here, not in a later confirmation."""
    if code_root is None:
        return []
    from ..trace.points import PointError, resolve_point
    found = [Finding("TAG-AT-MISPLACED", f"an @at tag sits in the VARIABLES/CONSTANTS block (on {name}); it locates "
                     "an action's step, so put it directly above the action", f"line {line}")
             for name, (line, tags) in mod.declaration_tags.items() if tags.at]
    for name, d in mod.definitions.items():
        if len(d.tags.at) > 1:
            found.append(Finding("TAG-AT-MULTIPLE", f"{name} carries {len(d.tags.at)} @at tags; a step has one "
                                 "location", f"line {d.line}"))
        for at in d.tags.at:
            if at.error:
                found.append(Finding("TAG-AT-UNRESOLVED", f"{name}: {at.error}", f"line {d.line}"))
                continue
            try:
                resolve_point(code_root, at.file, at.fragment, within=at.within, occurrence=at.occurrence)
            except PointError as exc:
                found.append(Finding("TAG-AT-UNRESOLVED", f"{name}'s @at does not name one line: {exc}",
                                     f"line {d.line}"))
    return found


_GROUNDED_IDENT = re.compile(r"[A-Za-z_]\w*")


def lint_grounded_tags(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """An ``@grounded`` target names ``Interface:op`` (a published module interface's
    operation) or ``golden:property`` (an accepted golden property). Anything else is a
    shape the grounding check cannot resolve."""
    found = []
    for name, d in mod.definitions.items():
        for target in d.tags.grounded:
            head, sep, tail = target.partition(":")
            ok = bool(sep) and (head == "golden" or _GROUNDED_IDENT.fullmatch(head or "") is not None)
            ok = ok and _GROUNDED_IDENT.fullmatch(tail or "") is not None
            if not ok:
                found.append(Finding("TAG-GROUNDED-FORM",
                                     f"{name}'s @grounded {target!r} names neither Interface:op nor "
                                     f"golden:property", f"line {d.line}"))
    return found


_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")

_CDLL = ("CDLL", "PyDLL", "WinDLL", "OleDLL", "LoadLibrary")
_FUNCTYPE = ("CFUNCTYPE", "PYFUNCTYPE", "WINFUNCTYPE")


def _callee_name(e) -> str:
    """The last name of a call's function (``ctypes.CDLL`` -> ``CDLL``), or ""."""
    import ast
    return e.attr if isinstance(e, ast.Attribute) else e.id if isinstance(e, ast.Name) else ""


def _module_ctypes_globals(tree, module: str) -> set[str]:
    """``module.name`` for each module-level name (in the module body, or in module-level ``if``/``try``/``with``
    blocks) bound to a ctypes foreign function: ``ctypes.CDLL(...).name``, ``CFUNCTYPE(...)((name, lib))``, or
    ``lib.name`` where ``lib`` is a module-level name bound to ``ctypes.CDLL(...)`` (``ctypes.cdll.x`` too)."""
    import ast

    def is_lib(e, libs) -> bool:
        if isinstance(e, ast.Call):
            return _callee_name(e.func) in _CDLL
        if isinstance(e, ast.Name):
            return e.id in libs
        # ctypes.cdll.LoadLibrary is a call; ctypes.cdll.libc / cdll.libc an attribute of the loader
        return isinstance(e, ast.Attribute) and _callee_name(e.value) in ("cdll", "windll", "oledll", "pydll")

    def foreign(v, libs) -> bool:
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Call) and _callee_name(v.func.func) in _FUNCTYPE:
            return True                                     # CFUNCTYPE(restype, ...)((name, lib))
        return isinstance(v, ast.Attribute) and is_lib(v.value, libs)    # CDLL(...).name, lib.name

    libs: set[str] = set()
    out: set[str] = set()

    def walk(body) -> None:
        for st in body:
            if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None:
                names = [t.id for t in (st.targets if isinstance(st, ast.Assign) else [st.target])
                         if isinstance(t, ast.Name)]
                if is_lib(st.value, libs) and not isinstance(st.value, ast.Name):
                    libs.update(names)
                elif foreign(st.value, libs):
                    out.update(f"{module}.{n}" for n in names)
            elif isinstance(st, ast.If):
                walk(st.body)
                walk(st.orelse)
            elif isinstance(st, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                walk(st.body)
                for h in st.handlers:
                    walk(h.body)
                walk(st.orelse)
                walk(st.finalbody)
            elif isinstance(st, (ast.With,)):
                walk(st.body)
    walk(tree.body)
    return out


def is_ctypes_target(code_index, name: str) -> bool:
    """Does ``name`` (``<module>.<global>``) name a ctypes foreign function bound to a module global? The code
    index's own reading (``CodeIndex.ctypes_target``) when it has one; otherwise, or when it does not know the
    name, the module's source read here (``_module_ctypes_globals``)."""
    known = getattr(code_index, "ctypes_target", None)
    if callable(known):
        try:
            if known(name):
                return True
        except Exception:              # noqa: BLE001 — the index's reader failing leaves the source reading
            pass
    return name in _cached_ctypes(code_index, name.rsplit(".", 1)[0])


def _cached_ctypes(code_index, module: str) -> set[str]:
    import ast
    cache = code_index.__dict__.setdefault("_ctypes_globals", {})
    if module not in cache:
        sym = code_index.symbols.get(module)
        mod = code_index.modules.get(module)
        rel = sym.file if sym is not None and sym.kind == "module" else None
        if rel is None and mod is not None and str(mod.path).endswith(".py"):
            rel = mod.path
        if rel is None and mod is not None:
            init = f"{mod.path}/__init__.py"
            rel = init if (code_index.root / init).exists() else None
        try:
            tree = code_index.source_ast(rel) if rel else None     # Python 2 files: the index's rewrite
        except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
            tree = None
        cache[module] = _module_ctypes_globals(tree, module) if tree is not None else set()
    return cache[module]


def lint_variable_kinds(mod: TlaModule, cfg: TlcConfig, *, code_index=None) -> list[Finding]:
    """Each VARIABLE is one kind at most (deixon_engine/skills/model-slice.md, "Classifying variables"): Python state
    (``@code``), external state (``@external <call> ...``), ghost (``@ghost``) or ``@unclassifiable: <why>``. An ``@external`` names at
    least one call, each a dotted identifier; with the code at hand (``code_index``), a name under a project
    package must resolve to a project function or method, or be ``<module>.<global>`` naming a ctypes foreign
    function that module binds at module level (``is_ctypes_target``: ``CFUNCTYPE(...)((name, lib))``,
    ``ctypes.CDLL(...).name`` or ``lib.name``, in module-level ``if``/``try`` blocks too); any other name is
    accepted as a library call. An unclassified variable is not refused here: it leaves a static confirmation uncertain."""
    found = []
    for name, d in mod.definitions.items():
        if d.tags.external:
            found.append(Finding("TAG-EXTERNAL-MISPLACED", f"{name} carries @external, which classifies a VARIABLE; "
                                 "put it in the VARIABLES block on the variable whose state it names",
                                 f"line {d.line}"))
    for name, (line, tags) in mod.declaration_tags.items():
        if tags.external and name not in mod.variables:
            found.append(Finding("TAG-EXTERNAL-MISPLACED", f"constant {name} carries @external, which classifies a "
                                 "VARIABLE", f"line {line}"))
    for v, kinds in mod.variable_kinds().items():
        line, tags = mod.declaration_tags.get(v, (None, None))
        where = f"line {line}" if line else ""
        if len(kinds) > 1:
            tag = {"python-state": "@code", "external": "@external", "ghost": "@ghost",
                   "unclassifiable": "@unclassifiable"}
            found.append(Finding("TAG-KIND-CONFLICT", f"variable {v} is classified twice ({' and '.join(tag[k] for k in kinds)}); "
                                 "a variable is exactly one of Python state (@code), external state (@external), "
                                 "checker-only bookkeeping (@ghost) or an @unclassifiable excuse", where))
        if tags is None:
            continue
        if any(not why.strip() for why in tags.unclassifiable):
            found.append(Finding("TAG-UNCLASSIFIABLE-EMPTY", f"variable {v}'s @unclassifiable gives no reason; say why "
                                 "no tag form reaches its state, or classify it", where))
        for calls in tags.external:
            if not calls:
                found.append(Finding("TAG-EXTERNAL-EMPTY", f"variable {v}'s @external names no call; name the client "
                                     "calls that change its state, e.g. '@external redis.Redis.set'", where))
            for c in calls:
                if not _DOTTED.fullmatch(c):
                    # a builtin (``open``, ``print``) is named by its module: ``builtins.open``
                    hint = (f"; a builtin is named by its module: '@external builtins.{c}'"
                            if re.fullmatch(r"[A-Za-z_]\w*", c) and hasattr(builtins, c) else "")
                    found.append(Finding("TAG-EXTERNAL-NAME", f"variable {v}'s @external names {c!r}, which is not a "
                                         "dotted identifier (Class.method or package.module.Class.method)" + hint,
                                         where))
                    continue
                if code_index is None:
                    continue
                kind, sym = code_index.external_call(c)
                if kind == "unresolved" and is_ctypes_target(code_index, c):
                    continue           # a ctypes foreign function bound to a module global: a call into C
                if kind == "unresolved":
                    found.append(Finding("TAG-EXTERNAL-UNRESOLVED", f"variable {v}'s @external names {c}, a project name "
                                         + (f"that is a {sym.kind}, not a function or method" if sym else
                                            "the code index does not resolve")
                                         + "; the model may be stale", where))
                elif kind == "unqualified":
                    found.append(Finding("TAG-EXTERNAL-UNQUALIFIED", f"variable {v}'s @external names {c}, which is the "
                                         f"project's {sym.name}; cite a project call by its qualified name", where))
    return found


# An earlier TLA-PHANTOM-RESET lint here (a handler action resetting a counter needs a var-var
# causality guard) refused correct specs: pc-flow-grounded drains, v>0-guarded drains, empty-poll schedules,
# async-signal handlers and string-lifecycle transitions were all false positives. TLA-PHANTOM-CAUSALITY
# below keeps the coverage with kind and flow gates for those shapes: numeric-only resets, var-const lower
# bounds, pc-flow through an incrementing action, and signal-driven handlers stay silent.


_HANDLER_CODE = re.compile(r"handl|callback", re.IGNORECASE)
_CAUSAL_RESET = re.compile(r"^([A-Za-z_]\w*)'\s*=\s*(\d+|TRUE|FALSE|\{\}|\"[^\"]*\")$")
_CAUSAL_CMP = re.compile(r"^([A-Za-z_]\w*)\s*(<|>|<=|>=|=|#|/=)\s*([A-Za-z_]\w*|\d+)$")
_CAUSAL_REV = re.compile(r"^(\d+)\s*(<|>|<=|>=|=|#|/=)\s*([A-Za-z_]\w*)$")
_CAUSAL_PC = re.compile(r"^pc(?:\[t\])?\s*=\s*\"([^\"]+)\"$")
_CAUSAL_PC_NEXT = re.compile(r"^pc'\s*=\s*(.+)$")
_CAUSAL_UPD = re.compile(r"^([A-Za-z_]\w*)'\s*=\s*(.+)$")


def _causal_lower_bound(var: str, conj: str) -> bool:
    """A top-level conjunct forcing ``var`` positive (``v > 0``, ``v >= 1``, ``v /= 0``, ``0 < v``)."""
    m = _CAUSAL_CMP.match(conj)
    if m and m.group(1) == var and m.group(3).isdigit():
        return (m.group(2), int(m.group(3))) in {(">", 0), (">=", 1), ("/=", 0), ("#", 0)}
    m = _CAUSAL_REV.match(conj)
    if m and m.group(3) == var:
        return (m.group(2), int(m.group(1))) in {("<", 0), ("<=", 1), ("/=", 0), ("#", 0)}
    return False


def _causal_entries(mod: TlaModule, cfg: TlcConfig, label: str) -> list[str]:
    """Next-state disjuncts whose pc assignment can yield ``label`` (plain, EXCEPT, or IF form)."""
    out = []
    for disjunct in next_actions(mod, cfg):
        name = disjunct.split("(")[0].strip()
        d = mod.definition(name)
        if d is None:
            continue
        for conj in top_level_conjuncts(d.body):
            m = _CAUSAL_PC_NEXT.match(conj)
            if m and f'"{label}"' in m.group(1):
                out.append(name)
                break
    return out


def _causal_increments(mod: TlaModule, name: str, var: str) -> bool:
    """Whether the action assigns the variable an expression that adds (a send happened on entry)."""
    d = mod.definition(name)
    if d is None:
        return False
    for conj in top_level_conjuncts(d.body):
        m = _CAUSAL_UPD.match(conj)
        if m and m.group(1) == var and "+" in m.group(2):
            return True
    return False


def _causal_init_labels(mod: TlaModule) -> set[str]:
    """pc labels Init can start in (comments blanked; an init label fires with zero prior sends)."""
    d = mod.definition("Init")
    if d is None:
        return set()
    body = re.sub(r"\\\*.*", "", d.body)
    body = re.sub(r"\(\*.*?\*\)", "", body, flags=re.S)
    return set(re.findall(r"\bpc(?:\[t\])?\s*=\s*(\"[^\"]+\"|\[[^\]]+\])", body))


def _signal_driven(code_root, codes: list[str]) -> bool:
    """Whether any @code names a handler the OS can invoke: installed by ``signal.signal`` directly,
    or a handle-named method of a class that installs signals and dispatches them dynamically
    (``getattr(self, "handle_%s" ...)``). Signal handlers fire spontaneously by OS design, so a
    reset in one answers no query and needs no causal grounding (e.g. a SIGWINCH handler).
    """
    root = Path(code_root)
    for qual in codes:
        parts = qual.split(".")
        module = None
        for k in range(len(parts) - 1, 0, -1):
            cand = root.joinpath(*parts[:k]).with_suffix(".py")
            if cand.is_file():
                module = (cand, parts[k:])
                break
        if module is None:
            continue
        path, rest = module
        if len(rest) == 2:
            cls, fn = rest
        elif len(rest) == 1:
            cls, fn = None, rest[0]
        else:
            continue
        try:
            tree = ast.parse(path.read_text())
        except (OSError, SyntaxError):
            continue
        installed: list[str | None] = []

        def handler_of(call: ast.Call, enclosing: str | None) -> str | None:
            if not (isinstance(call.func, ast.Attribute) and call.func.attr == "signal" and
                    isinstance(call.func.value, ast.Name) and call.func.value.id == "signal"):
                return None
            if len(call.args) < 2:
                return None
            h = call.args[1]
            if isinstance(h, ast.Name):
                return h.id
            if isinstance(h, ast.Attribute) and isinstance(h.value, ast.Name) and \
                    h.value.id in ("self", "cls") and enclosing is not None:
                return f"{enclosing}.{h.attr}"
            return None

        dispatches = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.Module)):
                enclosing = node.name if isinstance(node, ast.ClassDef) else None
                for child in ast.walk(node):
                    if not isinstance(child, ast.Call):
                        continue
                    h = handler_of(child, enclosing)
                    if h is not None and (enclosing == cls or (enclosing is None and cls is None)):
                        installed.append(h)
                    if isinstance(child.func, ast.Name) and child.func.id == "getattr" and \
                            len(child.args) >= 2 and isinstance(child.args[0], ast.Name) and \
                            child.args[0].id in ("self", "cls") and enclosing == cls:
                        try:
                            seg = ast.get_source_segment(path.read_text(), child.args[1]) or ""
                        except (OSError, SyntaxError):
                            seg = ""
                        if "handle" in seg:
                            dispatches = True
        want = f"{cls}.{fn}" if cls else fn
        if want in installed:
            return True
        if cls is not None and installed and dispatches and "handle" in fn.lower():
            return True
    return False


def lint_phantom_causality(mod: TlaModule, cfg: TlcConfig, *, code_root=None) -> list[Finding]:
    """A message handler resetting a counter must show the response answers a sent query.

    ``HandleAvg`` resetting ``queries_pending`` with no ``answered < sent``-style guard fires on zero
    prior sends in-model: it handles a phantom response, and whatever it then proves is vacuous. So a next-state action whose ``@code`` names a handler and that resets a counter — sets
    to a numeric constant a variable updated elsewhere from a spec variable — must carry causal
    grounding, one of: a top-level guard comparing two spec variables; a top-level positive lower
    bound on the counter (``v > 0``); a pc label entered only by actions that increment the counter
    (never an Init label, never re-entered by the action itself); or signal-driven firing (shown from
    the code). Non-numeric resets (booleans, strings, set drains) are not counters and stay silent, as
    do non-pc actions. With no code the signal gate cannot run, so the model-shape rules decide alone.
    On ambiguity the lint stays silent: a missed phantom costs precision, a false refusal costs recall.
    """
    found = []
    variables = set(mod.variables)
    updates: dict[str, list[str]] = {}
    for other in mod.definitions.values():
        for conj in top_level_conjuncts(other.body):
            m = _CAUSAL_UPD.match(conj)
            if m:
                updates.setdefault(m.group(1), []).append(m.group(2))

    def is_counter(v: str) -> bool:
        return any(rhs.strip() != v and bool(identifiers(rhs) & variables)
                   for rhs in updates.get(v, []))

    for disjunct in next_actions(mod, cfg):
        name = disjunct.split("(")[0].strip()
        d = mod.definition(name)
        if d is None or name in ("Init", "Next", "Spec"):
            continue
        if not any(_HANDLER_CODE.search(ref.rsplit(".", 1)[-1]) for ref in d.tags.code):
            continue
        resets = set()
        for conj in top_level_conjuncts(d.body):
            m = _CAUSAL_RESET.match(conj)
            if m and m.group(2).isdigit():
                resets.add(m.group(1))
        resets = {v for v in resets if is_counter(v)}
        if not resets:
            continue
        v = sorted(resets)[0]
        conjuncts = top_level_conjuncts(d.body)
        guarded = False
        for conj in conjuncts:
            bare = conj.strip()
            while len(bare) >= 2 and bare.startswith("(") and bare.endswith(")"):
                bare = bare[1:-1].strip()
            m = _CAUSAL_CMP.match(bare)
            if m and m.group(1) in variables and m.group(3) in variables:
                guarded = True
                break
            if _causal_lower_bound(v, bare):
                guarded = True
                break
        if guarded:
            continue
        labels = set()
        for conj in conjuncts:
            m = _CAUSAL_PC.match(conj.strip())
            if m:
                labels.add(m.group(1))
        if not labels:
            continue
        flowed = True
        if len(labels) != 1:
            flowed = False
        else:
            label = next(iter(labels))
            entries = [e for e in _causal_entries(mod, cfg, label)]
            if any(f'"{label}"' in c for c in _causal_init_labels(mod)):
                flowed = False
            elif not entries:
                flowed = True
            elif not all(_causal_increments(mod, e, v) for e in entries):
                flowed = False
            else:
                for conj in conjuncts:
                    m = _CAUSAL_PC_NEXT.match(conj)
                    if m and f'"{label}"' in m.group(1):
                        flowed = False
                        break
        if flowed:
            continue
        if code_root is not None and _signal_driven(code_root, list(d.tags.code)):
            continue
        found.append(Finding("TLA-PHANTOM-CAUSALITY",
                             f"{name} resets counter {v} with no causal grounding: a message handler must show "
                             f"its response answers a sent query (a guard comparing two spec variables, {v} > 0, "
                             f"a pc label entered only by an incrementing action, or signal-driven firing), or it "
                             f"fires on zero prior sends and proves a phantom",
                             f"line {d.line}"))
    return found


def phantom_constant(mod: TlaModule, cfg: TlcConfig, name: str) -> str:
    """Why overriding constant ``name`` proves nothing, or ``""`` when a transition reads it.

    The constant half of ``TLA-PHANTOM-CAUSALITY`` (``lint_phantom_causality`` above): that check refuses an action
    whose proof rests on something nothing executes; this one refuses a *variant* whose proof rests on a constant
    nothing executes. Both are one question — does the run read the thing the claim is about — answered here over
    ``next_relation_text``, the one place that says what the next-state relation can execute, so the two cannot
    drift into two scanners with two opinions about what a transition reads.

    A constant read only in an INVARIANT or a PROPERTY is read by no transition. Those definitions are what the run
    *checks*, not what a step executes, so overriding such a constant changes no step and the variant reports the
    main model's outcome under another name: an invariant that turns the security predicate into a tautology at the
    other value is exactly the shape this refuses.
    """
    if name in identifiers(next_relation_text(mod, cfg)):
        return ""
    readers = sorted(n for n, d in mod.definitions.items() if n != name and name in identifiers(d.body))
    where = (f"it appears only in {', '.join(readers)}, which no step executes," if readers
             else "it appears in no definition at all,")
    return (f"TLA-PHANTOM-CAUSALITY: constant {name} is read by no transition: {where} so overriding it changes no "
            f"step and whatever the variant reports is the main model's outcome under another name — the variant "
            f"is not a control")


_INPUT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

_INITIATION_VERBS = frozenset({"start", "starts", "request", "requests", "choose", "chooses",
                               "arrive", "arrives", "leave", "leaves"})
_OUTCOME_WORDS = frozenset({"fail", "fails", "failing", "failure", "corrupt", "corrupted", "corruption",
                             "wrong", "invalid", "missing", "lost", "error", "errors", "sometimes",
                             "often", "rarely", "usually", "always", "never", "may", "might",
                             "possibly", "percent"})
_OUTCOME_PHRASES = ("half the time",)


def _initiation_verb(words: str) -> str | None:
    """The first initiation verb in ``@input`` words without outcome language, else None. A choice verb with a
    direct object ("operator chooses retry count") names its outcome — the thing chosen — so only a bare choice
    ("chooses to retry", or nothing chosen yet) still reads as an initiation."""
    low = f" {words.casefold()} "
    if "%" in low or any(f" {p} " in low for p in _OUTCOME_PHRASES):
        return None
    toks = re.findall(r"[a-z]+", low)
    if any(t in _OUTCOME_WORDS for t in toks):
        return None
    for i, t in enumerate(toks):
        if t not in _INITIATION_VERBS:
            continue
        if t in ("choose", "chooses"):
            rest = toks[i + 1:]
            if rest and rest[0] != "to":
                return None                       # the object is the outcome; the words name what varies
        return t
    return None


def lint_input_tags(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """``@input name: words`` goes on an action carrying ``@req``, with a one-word name unique in the module and
    the person's words (no spec syntax, at most ``DESCRIPTION_LIMIT`` characters, so the question's form fits); an
    ``@unknown name`` goes on a Next action carrying ``@req`` and names an ``@input`` of the module; ``@local: why``
    (step 5) goes on a Next action carrying ``@req`` and no ``@input``, with its own why in the person's words;
    ``@actor who`` goes on an action carrying ``@req``, one word per who. An ``@input`` whose words are an
    initiation with no outcome language is refused with a suggestion to tag ``@actor`` instead (or say how the
    outcome varies, which clears the rule)."""
    from ..refine.inputs import DESCRIPTION_LIMIT
    from ..refine.questions import spec_syntax
    found, seen = [], {}
    actions = {i for a in next_actions(mod, cfg) for i in identifiers(a) if i in mod.definitions}
    for name, d in mod.definitions.items():
        where = f"line {d.line}"
        for n, words in d.tags.input:
            if not _INPUT_NAME.fullmatch(n):
                found.append(Finding("TAG-INPUT-NAME", f"{name}'s @input names {n!r}: write '@input <one-word name>: "
                                     "<what comes from outside, in the person's words>'", where))
                continue
            if n in seen and seen[n][1] != words:
                found.append(Finding("TAG-INPUT-DUPLICATE", f"@input {n} on {seen[n][0]} and {name} says different "
                                     "things; one input has one description (the same words on every step it "
                                     "guards), or give each input its own name", where))
            seen.setdefault(n, (name, words))
            if not d.tags.req:
                found.append(Finding("TAG-INPUT-NO-REQ", f"{name} carries @input {n} but no @req: tag the "
                                     "requirement the step carries", where))
            if not words:
                found.append(Finding("TAG-INPUT-WORDS", f"@input {n} on {name} says nothing: write what comes from "
                                     "outside after the colon, e.g. '@input dbconnect: opening a new database "
                                     "connection'", where))
            elif len(words) > DESCRIPTION_LIMIT or spec_syntax(words):
                found.append(Finding("TAG-INPUT-WORDS", f"@input {n}'s words must be the person's words in at most "
                                     f"{DESCRIPTION_LIMIT} characters, with no spec syntax: {words!r}", where))
            elif (verb := _initiation_verb(words)):
                found.append(Finding("TAG-INPUT-ACTOR", f"@input {n} on {name} reads like an initiation "
                                     f"({verb!r}): if an outside party only starts {name}, tag '@actor <who>' "
                                     "instead; if the outcome can vary from outside, say how in these words", where))
    for name, d in mod.definitions.items():
        for n in d.tags.unknown:
            if n not in seen:
                found.append(Finding("TAG-UNKNOWN-NO-INPUT", f"{name}'s @unknown {n} names no @input of this module",
                                     f"line {d.line}"))
        if d.tags.unknown and (not d.tags.req or name not in actions):
            found.append(Finding("TAG-UNKNOWN-PLACE", f"{name} carries @unknown but is not a Next action carrying "
                                 "@req: put it on the step that models the input being unavailable",
                                 f"line {d.line}"))
    for name, d in mod.definitions.items():
        if not d.tags.actor:
            continue
        where = f"line {d.line}"
        if not d.tags.req:
            found.append(Finding("TAG-ACTOR-NO-REQ", f"{name} carries @actor but no @req: tag the "
                                 "requirement the step carries", where))
        for w in d.tags.actor:
            if not _INPUT_NAME.fullmatch(w):
                found.append(Finding("TAG-ACTOR-NAME", f"{name}'s @actor names {w!r}: write '@actor "
                                     "<one-word who>'", where))
    holder = next_holder(mod, cfg)
    for name, d in mod.definitions.items():
        for word, why in d.tags.inputs:
            where = f"line {d.line}"
            if word != "none":
                found.append(Finding("TAG-INPUTS-WORD", f"{name}'s @inputs says {word!r}: the only form is "
                                     "'@inputs none: <why>'; tag a step that does depend on one with @input", where))
                continue
            if name != holder:
                found.append(Finding("TAG-INPUTS-PLACE", f"@inputs none is on {name}: put it on "
                                     f"{holder or 'Next'}, the definition that lists the steps it covers", where))
            if not why:
                found.append(Finding("TAG-INPUTS-WHY", f"@inputs none on {name} gives no reason: write why no step "
                                     "depends on anything outside the system, e.g. '@inputs none: every step works "
                                     "on state the system holds itself'", where))
            elif len(why) > DESCRIPTION_LIMIT or spec_syntax(why):
                found.append(Finding("TAG-INPUTS-WHY", f"@inputs none's reason must be the person's words in at most "
                                     f"{DESCRIPTION_LIMIT} characters, with no spec syntax: {why!r}", where))
            actor_whos = sorted({w for d2 in mod.definitions.values() for w in d2.tags.actor})
            if seen or actor_whos:
                says = [f"@input {n}" for n in seen] + [f"@actor {w}" for w in actor_whos]
                found.append(Finding("TAG-INPUTS-CONTRADICTS", f"@inputs none on {name}, but "
                                     f"{', '.join(says)} says a step does depend on one: "
                                     "remove one of them", where))
    whys: dict[str, str] = {}
    for name, d in mod.definitions.items():
        if not d.tags.local:
            continue
        where = f"line {d.line}"
        if not d.tags.req or name not in actions:
            found.append(Finding("TAG-LOCAL-PLACE", f"{name} carries @local but is not a Next action carrying @req: "
                                 "put '@local: <why>' on each step it speaks for", where))
        used = [f"@input {n}" for n, _ in d.tags.input] + [f"@actor {w}" for w in d.tags.actor]
        if used:
            found.append(Finding("TAG-LOCAL-CONTRADICTS", f"{name} carries both @local and "
                                 f"{', '.join(used)}: a step either uses something "
                                 "from outside or it does not; remove one of them", where))
        for why in d.tags.local:
            if not why:
                found.append(Finding("TAG-LOCAL-WHY", f"@local on {name} gives no reason: write why this step uses "
                                     "nothing from outside, e.g. '@local: the employee fills in the form'", where))
            elif len(why) > DESCRIPTION_LIMIT or spec_syntax(why):
                found.append(Finding("TAG-LOCAL-WHY", f"@local's reason on {name} must be the person's words in at "
                                     f"most {DESCRIPTION_LIMIT} characters, with no spec syntax: {why!r}", where))
            elif why.lower() in whys and whys[why.lower()] != name:
                found.append(Finding("TAG-LOCAL-SAME", f"@local on {name} gives the same reason as on "
                                     f"{whys[why.lower()]} ({why!r}): say why this step, on its own, uses nothing "
                                     "from outside", where))
            else:
                whys.setdefault(why.lower(), name)
    return found


def lint_choice_tags(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """``@choice name: words`` goes on a definition carrying ``@req``, with a one-word name unique in the module
    and the choice it settles in the person's words (no spec syntax, at most ``DESCRIPTION_LIMIT`` characters, so
    the question's form fits). One choice named on several definitions carries the same words on each."""
    from ..refine.inputs import DESCRIPTION_LIMIT
    from ..refine.questions import spec_syntax
    found, seen = [], {}
    for name, d in mod.definitions.items():
        where = f"line {d.line}"
        for n, words in d.tags.choice:
            if not _INPUT_NAME.fullmatch(n):
                found.append(Finding("TAG-CHOICE-NAME", f"{name}'s @choice names {n!r}: write '@choice <one-word "
                                     "name>: <what the model settles that no requirement states, in the person's "
                                     "words>'", where))
                continue
            if n in seen and seen[n][1] != words:
                found.append(Finding("TAG-CHOICE-DUPLICATE", f"@choice {n} on {seen[n][0]} and {name} says different "
                                     "things; one choice has one description (the same words on every element it "
                                     "is named on), or give each choice its own name", where))
            seen.setdefault(n, (name, words))
            if not d.tags.req:
                found.append(Finding("TAG-CHOICE-NO-REQ", f"{name} carries @choice {n} but no @req: tag the "
                                     "requirement the choice sits beside", where))
            if not words:
                found.append(Finding("TAG-CHOICE-WORDS", f"@choice {n} on {name} says nothing: write what the model "
                                     "settles after the colon, e.g. '@choice retries: the desk retries twice'",
                                     where))
            elif len(words) > DESCRIPTION_LIMIT or spec_syntax(words):
                found.append(Finding("TAG-CHOICE-WORDS", f"@choice {n}'s words must be the person's words in at most "
                                     f"{DESCRIPTION_LIMIT} characters, with no spec syntax: {words!r}", where))
    return found


def lint_duplicate_definitions(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """A definition written twice is refused, never last-wins.

    ``tla/text.py`` keeps the first definition and records the name in ``duplicate_definitions``; a module that
    redefines a property, an invariant or an operator would otherwise read as whichever body came last, and a
    gate checking the earlier body would never know. This mirrors ``DuplicateRequirement`` (requirements ids
    refuse loudly rather than last-wins)."""
    found = []
    for name, lines in mod.duplicate_definitions:
        where = f"lines {', '.join(str(l) for l in lines)}"
        found.append(Finding("TLA-DUPLICATE-DEF", f"{name} is defined more than once in {mod.name}; rename one — "
                             "a property, invariant or operator read twice by last-wins is a second source that "
                             "will drift", where))
    return found


STATIC_LINTS = (lint_constraints, lint_deadlock_check, lint_declares_obligation, lint_unguarded_stutter,
                lint_orphan_definitions, lint_frozen_variables, lint_bounds, lint_init_only_liveness,
                lint_duplicate_definitions, lint_input_tags, lint_choice_tags, lint_claims)


def lint_static(mod: TlaModule, cfg: TlcConfig, *, requirement_ids=None, code_symbols=None,
                sentences=None, library=None, code_root=None, code_index=None) -> list[Finding]:
    found: list[Finding] = []
    for lint in STATIC_LINTS:
        found += lint(mod, cfg, library) if lint in (lint_frozen_variables, lint_bounds) else lint(mod, cfg)
    found += lint_tags(mod, cfg, requirement_ids=requirement_ids, code_symbols=code_symbols)
    found += lint_at_tags(mod, cfg, code_root=code_root)
    found += lint_assume_tags(mod, cfg, code_root=code_root, code_index=code_index)
    found += lint_grounded_tags(mod, cfg)
    found += lint_phantom_causality(mod, cfg, code_root=code_root)
    found += lint_variable_kinds(mod, cfg, code_index=code_index)
    found += lint_copied_sentences(mod, cfg, sentences=sentences)
    return found


def lint_one_state(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    if run.distinct_states is not None and run.distinct_states <= 1:
        return [Finding("TLA-ONE-STATE", f"the run reached {run.distinct_states} distinct state(s); the model "
                        "has no behaviour for an obligation to hold across (does Init enable an action?)")]
    return []


def _dead_actions(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    if not run.complete:
        return []
    found = []
    for disjunct in next_actions(mod, cfg):
        name = disjunct.split("(")[0].strip()
        cov = run.coverage.get(name)
        if cov is not None and cov[1] == 0:
            d = mod.definition(name)
            found.append(Finding("TLA-DEAD-ACTION", f"action {name} never fired in any reachable state; its "
                                 "behaviour is unverified (a constant may be too small for its guard)",
                                 f"line {d.line}" if d else ""))
    return found


def lint_dead_actions(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """Every next-state disjunct must fire in some reachable state, unless the cfg is marked
    ``\\* @control <reason>`` (then ``run_warnings`` reports the dead actions instead)."""
    found = _dead_actions(run, mod, cfg)
    control = getattr(cfg, "control", None)
    if control:
        return []
    if control == "" and found:
        return [Finding(f.code, f.message + "; this cfg's @control marker gives no reason, so it does not "
                        "downgrade the lint: write '\\* @control <why these actions are off>'", f.where)
                for f in found]
    return found


def placeholder_line_stale(mod: TlaModule) -> list[Finding]:
    """``PLACEHOLDER-LINE-STALE``: the skeleton header's census line (taken when the spec was last generated or
    merged) disagrees with a fresh census of the spec as it stands. A warning, never a refusal: the verdict
    carries the fresh figure."""
    from ..survey.coverage import census_line, placeholder_census
    said = census_line(mod.text or "")
    if said is None:
        return []
    now = placeholder_census(mod.text)
    if said == (now.count, now.of):
        return []
    names = f" ({', '.join(now.placeholders)})" if now.placeholders else ""
    return [Finding("PLACEHOLDER-LINE-STALE",
                    f"the header says {said[0]} of {said[1]}; the spec now has {now.count} of {now.of}{names}: "
                    "the line was taken when the skeleton was last generated or merged, and a merge "
                    "(generate_skeleton write=True) rewrites it", mod.name)]


def run_warnings(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    """What a marker downgraded from a refusal: the dead actions of a cfg marked ``@control <reason>``, and its
    ``CHECK_DEADLOCK FALSE``; and a skeleton header's stale census line (``placeholder_line_stale``)."""
    stale = placeholder_line_stale(mod)
    control = getattr(cfg, "control", None)
    if not control:
        return stale
    off = [Finding("TLA-DEADLOCK-OFF", "CHECK_DEADLOCK FALSE: TLC did not look for deadlocks in this run, so it "
                   "says nothing about one", "cfg")] if cfg.check_deadlock is False else []
    return [Finding(f.code, f"warning (control cfg: {control}): {f.message}", f.where)
            for f in off + _dead_actions(run, mod, cfg)] + stale


def is_box_action(body: str) -> bool:
    """Whether a definition body is one ``[][A]_v`` term and nothing else. TLC checks such a property
    as an implied action during the safety search ("Action property ... is violated") and prints no
    implied-temporal line for it."""
    s = body.strip()
    if not s.startswith("[]"):
        return False
    s = s[2:].lstrip()
    if not s.startswith("["):
        return False
    depth = 0
    for i, ch in enumerate(s):
        depth += {"[": 1, "]": -1}.get(ch, 0)
        if depth == 0:
            break
    else:
        return False
    return re.fullmatch(r"_\s*(\w+|<<[^<>]*>>)", s[i + 1:].strip()) is not None


def lint_temporal_checked(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    if not cfg.properties or run.outcome not in ("clean",) or run.implied_temporal_checked:
        return []
    unchecked = [p for p in cfg.properties
                 if not ((d := mod.definition(p)) is not None and is_box_action(d.body))]
    if unchecked:
        return [Finding("TLA-TEMPORAL-UNCHECKED", f"the cfg declares properties {', '.join(unchecked)} but TLC "
                        "reported no implied-temporal checking, so the clean result says nothing about them")]
    return []


RUN_LINTS = (lint_one_state, lint_dead_actions, lint_temporal_checked)


def lint_run(run: TLCRun, mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    found: list[Finding] = []
    for lint in RUN_LINTS:
        found += lint(run, mod, cfg)
    return found
