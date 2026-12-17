"""Branch notes and branch checks in static confirmation.

For each located step of a counterexample, the model's guard (the action's unprimed top-level conjuncts over modelled
variables, ``pc`` aside) is set beside the code's guards at the step's location (``CodeQueries.guards``). Where they
read different fields, a note says so. The notes report; they decide nothing: ``Confirmation.branch_notes`` is
outside the id hash and no verdict reads it. Shared by ``confirm`` (Python) and ``confirm_java``.
"""

from __future__ import annotations

import re

from .index.guards import _dotted as _ast_dotted
from .tla.text import top_level_conjuncts


def _field(name: str) -> str:
    """A read as a field's simple name: ``self.x``, ``this.x`` and ``x`` all name ``x``."""
    return name.rsplit(".", 1)[-1]


def _mapped_fields(mod, pc_var: str) -> dict[str, set[str]]:
    """Module variable -> its @code fields' simple names (non-ghost, tagged only)."""
    kinds = mod.variable_kinds()
    tags = mod.declaration_tags
    out: dict[str, set[str]] = {}
    for v in mod.variables:
        if v == pc_var or kinds.get(v) == ["ghost"]:
            continue
        refs = tags.get(v, (0, None))[1]
        names = {_field(r) for r in (refs.code if refs is not None else [])}
        if names:
            out[v] = names
    return out


def _mapped_owner(mod, pc_var: str) -> dict[str, list[str]]:
    """Field simple name -> module variables mapped to it (inverted ``_mapped_fields``)."""
    owner: dict[str, list[str]] = {}
    for v, fs in _mapped_fields(mod, pc_var).items():
        for f in fs:
            owner.setdefault(f, []).append(v)
    return owner


def _spec_constrained_fields(mod, action: str, pc_var: str) -> set[str]:
    """Fields an action's guard conjuncts constrain (model side)."""
    fields_of = _mapped_fields(mod, pc_var)
    out: set[str] = set()
    for _, vs in _model_guard(mod, action, pc_var):
        for v in vs:
            out |= fields_of.get(v, set())
    return out


def _model_guard(mod, action: str, pc_var: str) -> list[tuple[str, set[str]]]:
    """(conjunct, the module variables it reads) for each guard conjunct of ``action``: unprimed, no ``pc_var``."""
    d = mod.definitions.get(action)
    if d is None:
        return []
    out = []
    for part in top_level_conjuncts(d.body):
        if "'" in part or "UNCHANGED" in part or re.search(rf"\b{re.escape(pc_var)}\b", part):
            continue
        vs = {v for v in mod.variables if re.search(rf"\b{re.escape(v)}\b", part)}
        if vs:
            out.append((re.sub(r"\s+", " ", part).strip(), vs))
    return out


def branch_notes(q, mod, steps, located, *, pc_var: str = "pc") -> dict:
    """``{"notes": [...], "located": n, "unlocated": m}``: the module docstring's notes for ``steps`` (``confirm``'s
    ``_Step`` rows: ``k``, ``thread``, ``step``, ``action``), ``located(step) -> (file, line, function) | None``."""
    fields_of = _mapped_fields(mod, pc_var)
    modelled = set().union(*fields_of.values()) if fields_of else set()
    notes, n_located, n_unlocated = [], 0, 0
    seen = set()
    for st in steps:
        where = located(st.step)
        if where is None or not hasattr(q, "guards"):
            n_unlocated += 1
            continue
        n_located += 1
        _, line, fn = where
        try:
            code = q.guards(fn, line)
        except NotImplementedError:
            n_unlocated += 1
            continue
        code_fields = [(g, {_field(r) for r in g.reads} & modelled) for g in code]
        read_by_code = set().union(*(fs for _, fs in code_fields)) if code_fields else set()
        model = _model_guard(mod, st.action, pc_var)
        constrained = set()
        for conj, vs in model:
            for v in sorted(vs):
                fs = fields_of.get(v)
                if not fs:
                    continue
                constrained |= fs
                if not fs & read_by_code and (st.action, v, "model") not in seen:
                    seen.add((st.action, v, "model"))
                    notes.append({"step": st.k, "action": st.action, "status": "model-only", "variable": v,
                                  "fields": sorted(fs), "conjunct": conj})
        for g, fs in code_fields:
            extra = sorted(fs - constrained)
            if extra and (st.action, g.text, "code") not in seen:
                seen.add((st.action, g.text, "code"))
                notes.append({"step": st.k, "action": st.action, "status": "code-only", "guard": g.text,
                              "kind": g.kind, "fields": extra})
    return {"notes": notes, "located": n_located, "unlocated": n_unlocated}


# -- refuting a branch the code cannot take ---------------------------------------------------------------

def _bool_test(text: str, names: set[str]) -> bool | None:
    """The polarity of a Boolean test over one field: True when the test is the field itself (``x``, ``x == true``,
    ``x is True``, ``x != false``), False when it is its negation; None for any other form."""
    t = re.sub(r"\s+", " ", text.strip())
    while t.startswith("(") and t.endswith(")"):
        t = t[1:-1].strip()
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    m = re.fullmatch(rf"(!\s*|not\s+)?({alt})(?:\s*(==|!=|is not|is)\s*(true|false|True|False))?", t)
    if not m:
        return None
    pos = m.group(1) is None
    if m.group(3):
        lit = m.group(4).lower() == "true"
        same = m.group(3) in ("==", "is")
        pos = pos == (lit == same)
    return pos


# integer comparisons under a domain check

_OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
_FLIP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}


def _int_test(text: str, names: set[str]) -> tuple[str, int] | None:
    """``(op, c)`` for an integer comparison of one field with a literal, read as ``x op c`` (a reversed
    ``c op x`` is flipped); None for any other form."""
    t = re.sub(r"\s+", " ", text.strip())
    while t.startswith("(") and t.endswith(")"):
        t = t[1:-1].strip()
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    op = r"(==|!=|<=|>=|<|>)"
    m = re.fullmatch(rf"(?:{alt}) ?{op} ?(-?\d+)", t)
    if m:
        return m.group(1), int(m.group(2))
    m = re.fullmatch(rf"(-?\d+) ?{op} ?(?:{alt})", t)
    if m:
        return _FLIP[m.group(2)], int(m.group(1))
    return None


def _in_domain(spec_text: str, v: str, c: int) -> bool:
    """The integer comparison's domain check: the spec compares or sets ``v`` against the literal ``c``, either way round."""
    op = r"(?:=<|<=|>=|/=|\\leq|\\geq|[=#<>])"
    lit = re.escape(str(c))
    return re.search(rf"(?<![\w']){re.escape(v)}'?\s*{op}\s*{lit}(?![\w.])", spec_text) is not None or \
        re.search(rf"(?<![\w.]){lit}\s*{op}\s*{re.escape(v)}(?![\w])", spec_text) is not None


def _anchored(q, steps, located):
    """(step, here, there, fn, guards) for steps anchored at a test line whose thread's next located step
    is decided by guards: ``branch_checks``' shape, shared by the anchored checks without touching it."""
    for i, st in enumerate(steps):
        here = located(st.step)
        nxt = next((s for s in steps[i + 1:] if s.thread == st.thread), None)
        there = located(nxt.step) if nxt is not None else None
        if here is None or there is None or here[2] != there[2] or not hasattr(q, "guards"):
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, there[1])
        except NotImplementedError:
            continue
        yield st, here, there, fn, gs


def branch_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """A refuted ``branch`` check for each step anchored at a Boolean guard's test line, whose thread's next
    located step lies in the guarded lines, taken from a state where the test fails. It also takes an
    integer comparison with a literal the spec itself compares or sets the variable against. Nothing otherwise:
    every other case is left to the other checks."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    out = []
    for i, st in enumerate(steps):
        here = located(st.step)
        nxt = next((s for s in steps[i + 1:] if s.thread == st.thread), None)
        there = located(nxt.step) if nxt is not None else None
        if here is None or there is None or here[2] != there[2] or not hasattr(q, "guards"):
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, there[1])
        except NotImplementedError:
            continue
        for g in gs:
            # a read that is only another read's receiver (``self`` of ``self.closed``) is not a second name
            reads = [r for r in g.reads if not any(o.startswith(r + ".") for o in g.reads)]
            if g.line != line or g.calls or len(reads) != 1:
                continue
            fld = _field(reads[0])
            vs = owner.get(fld, [])
            if len(vs) != 1:
                continue
            spellings = {reads[0], fld, f"this.{fld}", f"self.{fld}"}
            want = _bool_test(g.text, spellings)
            cmp = _int_test(g.text, spellings) if want is None else None
            if want is None and (cmp is None or not _in_domain(mod.code, vs[0], cmp[1])):
                continue
            # the state the step is taken from (its PRE-state; ``st.state`` numbers the state after it)
            pre = _trace_value(trace, st)
            if vs[0] not in pre:
                continue
            val = str(pre[vs[0]]).strip()
            if want is not None:
                if val not in ("TRUE", "FALSE"):
                    continue
                holds = (val == "TRUE") == want            # the test's value in that state
            else:
                if not re.fullmatch(r"-?\d+", val):
                    continue
                holds = _OPS[cmp[0]](int(val), cmp[1])      # the comparison's value in that state
            if holds != g.polarity:
                out.append(Check("branch", "refuted",
                                 f"step {st.k} ({st.thread} {st.action}) runs the test `{g.text}` at {here[0]}:{line} "
                                 f"and goes on to {there[0]}:{there[1]}, which the code reaches only when the test is "
                                 f"{g.polarity}; in the state the step is taken from, {vs[0]} = {val}, so it is "
                                 f"{holds}: the code cannot take this step in this state",
                                 {"step": st.k, "variable": vs[0], "guard": g.text}))
    return out


# -- anchored multi-name tests (refuting, branch_checks' standard) ------------------------------------

def _strip_bool_wrapping(text: str) -> tuple[int, str]:
    """Strip outer parens and leading ``not``/``!`` (counted): (negations, core)."""
    t = text.strip()
    while t.startswith("(") and t.endswith(")"):
        t = t[1:-1].strip()
    negs = 0
    while True:
        m = re.match(r"(?:not(?=[\s(])|!)\s*", t)
        if not m:
            break
        negs += 1
        t = t[m.end():].strip()
        while t.startswith("(") and t.endswith(")"):
            t = t[1:-1].strip()
    return negs, t


def _split_top_and(text: str) -> tuple[int, list[str]] | None:
    """Top-level ``and``/``&&`` split: (negations, parts), or None when a top-level ``or``/``||``
    appears (disjunctions are out of scope: abstain). Quote- and paren-aware."""
    negs, t = _strip_bool_wrapping(text)
    parts, depth, cur, quote = [], 0, "", None
    i = 0
    while i < len(t):
        ch = t[i]
        if quote is not None:
            cur += ch
            if ch == quote and t[i - 1] != "\\":
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote, cur, i = ch, cur + ch, i + 1
            continue
        if ch in "([{":
            depth, cur, i = depth + 1, cur + ch, i + 1
            continue
        if ch in ")]}":
            depth, cur, i = depth - 1, cur + ch, i + 1
            continue
        if depth == 0:
            m = re.match(r"(&&|\band\b)", t[i:])
            if m:
                parts.append(cur)
                cur, i = "", i + m.end()
                continue
            if re.match(r"(\|\||\bor\b)", t[i:]):
                return None
        cur += ch
        i += 1
    parts.append(cur)
    return negs, [p.strip() for p in parts]


def _mapped_vars(q, fn: str, g, owner: dict) -> list:
    """(read, field, var) for the guard's reads that resolve to state mapped 1:1. Locals,
    parameters and unmapped names drop out here (never bare-matched to fields: a bare
    `status` parameter is not the `status` field)."""
    out = []
    for r in _mapped_reads(q, fn, g, set(owner)):
        vs = owner.get(_field(r), [])
        if len(vs) == 1:
            out.append((r, _field(r), vs[0]))
    return out


def _conjunct_value(part: str, mapped: list, mod, pre: dict):
    """(field, var, value) for one conjunct that is a decidable one-field test over the
    mapped reads, else None. The field must be the only one whose spellings parse the part
    (ambiguity abstains)."""
    hits = []
    for read, fld, var in mapped:
        spellings = {read, f"this.{fld}", f"self.{fld}"}
        want = _bool_test(part, spellings)
        cmp = _int_test(part, spellings) if want is None else None
        if want is None and (cmp is None or not _in_domain(mod.code, var, cmp[1])):
            continue
        if var not in pre:
            return None                        # mapped but unvalued: the whole test abstains
        val = str(pre[var]).strip()
        if want is not None:
            if val not in ("TRUE", "FALSE"):
                return None
            hits.append((fld, var, (val == "TRUE") == want))
        else:
            if not re.fullmatch(r"-?\d+", val):
                return None
            hits.append((fld, var, _OPS[cmp[0]](int(val), cmp[1])))
    return hits[0] if len(hits) == 1 else None


def conjunct_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """Like ``branch_checks``, but the anchored test is a top-level conjunction over two or more
    mapped fields. Every conjunct must be a decidable one-field test; one false conjunct decides
    False. Disjunctions, nested conjunctions and calls abstain."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    out = []
    for st, here, there, fn, gs in _anchored(q, steps, located):
        _, line, _ = here
        for g in gs:
            reads = [r for r in g.reads if not any(o.startswith(r + ".") for o in g.reads)]
            if g.line != line or g.calls or len(reads) < 2:
                continue
            split = _split_top_and(g.text)
            if split is None:
                continue
            negs, parts = split
            if len(parts) < 2:
                continue
            pre = _trace_value(trace, st)
            mapped = _mapped_vars(q, fn, g, owner)
            vals = []
            for part in parts:
                hit = _conjunct_value(part, mapped, mod, pre)
                if hit is None:
                    break
                vals.append(hit)
            else:
                value = all(v for _, _, v in vals)
                if negs % 2:
                    value = not value
                if value != g.polarity:
                    bad = next((p, f, x) for p, (f, x, v) in zip(parts, vals) if not v) \
                        if not value else None
                    why = f"conjunct `{bad[0]}` fails ({bad[1]} = {pre[bad[2]]})" if bad \
                        else f"all {len(parts)} conjuncts hold"
                    out.append(Check("branch", "refuted",
                                     f"step {st.k} ({st.thread} {st.action}) runs the test `{g.text}` at "
                                     f"{here[0]}:{line} and goes on to {there[0]}:{there[1]}, which the code "
                                     f"reaches only when the test is {g.polarity}; {why} in the state the step "
                                     f"is taken from: the code cannot take this step in this state",
                                     {"step": st.k, "guard": g.text}))
                continue
    return out


_NUMERIC = re.compile(r"-?\d+(?:\.\d+)?")


def _comparison_value(left: str, op: str, right: str) -> bool | None:
    """Two trace values compared: numeric pairs by value (``0`` equals ``0.0``), anything else by
    spelling. None when either side is missing (the caller checks presence)."""
    if _NUMERIC.fullmatch(left) and _NUMERIC.fullmatch(right):
        eq = float(left) == float(right)
    else:
        eq = left == right
    return eq if op == "==" else not eq


def _split_top_comparison(text: str):
    """(negations, left, op, right) for a test with exactly one top-level ``==``/``!=``, else None."""
    negs, t = _strip_bool_wrapping(text)
    hits, depth, quote, i = [], 0, None, 0
    while i < len(t):
        ch = t[i]
        if quote is not None:
            if ch == quote and t[i - 1] != "\\":
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            continue
        if ch in "([{":
            depth += 1
            i += 1
            continue
        if ch in ")]}":
            depth -= 1
            i += 1
            continue
        if depth == 0:
            m = re.match(r"(==|!=)", t[i:])
            if m:
                hits.append((i, m.group(1)))
                i += 2
                continue
        i += 1
    if len(hits) != 1:
        return None
    at, op = hits[0]
    left, right = t[:at].strip(), t[at + 2:].strip()
    if not left or not right:
        return None
    return negs, left, op, right


def _resolve_field(side: str, mapped: list):
    """(field, var) when the side names exactly one mapped read, else None."""
    hits = [(fld, var) for read, fld, var in mapped if side == read]
    return hits[0] if len(hits) == 1 else None


def comparison_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """Like ``branch_checks``, but the anchored test compares two mapped fields (``x == y``).
    Decided only when the trace values both sides (numeric pairs by value, else by spelling).
    Literals stay ``branch_checks``'; ordering comparisons are out of scope."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    out = []
    for st, here, there, fn, gs in _anchored(q, steps, located):
        _, line, _ = here
        for g in gs:
            if g.line != line or g.calls:
                continue
            split = _split_top_comparison(g.text)
            if split is None:
                continue
            negs, left, op, right = split
            mapped = _mapped_vars(q, fn, g, owner)
            a, b = _resolve_field(left, mapped), _resolve_field(right, mapped)
            if a is None or b is None:
                continue
            pre = _trace_value(trace, st)
            if a[1] not in pre or b[1] not in pre:
                continue
            value = _comparison_value(str(pre[a[1]]).strip(), op, str(pre[b[1]]).strip())
            if negs % 2:
                value = not value
            if value != g.polarity:
                out.append(Check("branch", "refuted",
                                 f"step {st.k} ({st.thread} {st.action}) runs the comparison `{g.text}` at "
                                 f"{here[0]}:{line} and goes on to {there[0]}:{there[1]}, which the code "
                                 f"reaches only when the test is {g.polarity}; {a[0]} = {pre[a[1]]} and "
                                 f"{b[0]} = {pre[b[1]]} in the state the step is taken from: the code cannot "
                                 f"take this step in this state",
                                 {"step": st.k, "guard": g.text}))
    return out


# -- call tests, callee guards, loop entries (uncertain-only) ----------------------------------------

def _resolve_callee(q, fn: str, spelling: str):
    """Dotted callees that exist as function/method defs (ambiguity returns several, so the
    caller abstains). ``self.m`` resolves in the current class only; a bare name in the
    enclosing scope, falling back to module scope from a method; other dotted receivers
    are unresolvable (their type is unknown)."""
    simple = spelling.rsplit(".", 1)[-1]
    parent = fn.rsplit(".", 1)[0] if "." in fn else ""
    index = getattr(getattr(q, "code", None), "index", None)
    if index is None or not simple or not parent:
        return []
    cands = []
    if spelling.startswith("self."):
        sym = index.symbols.get(parent)
        if sym is not None and sym.kind == "class":
            cands = [f"{parent}.{simple}"]
    elif "." in spelling:
        return []
    else:
        cands = [f"{parent}.{simple}"]
        psym = index.symbols.get(parent)
        if psym is not None and psym.kind == "class" and "." in parent:
            cands.append(f"{parent.rsplit('.', 1)[0]}.{simple}")
    return [c for c in cands if (s := index.symbols.get(c)) is not None
            and s.kind in ("function", "method")]


def _pure_predicate(node):
    """(test source, params) for a single-``return`` def with no decorators, no defaults and no
    star/kwonly args (methods drop the receiver), else None."""
    import ast
    if node is None or getattr(node, "decorator_list", None):
        return None
    if len(node.body) != 1 or not isinstance(node.body[0], ast.Return) or node.body[0].value is None:
        return None
    args = node.args
    if args.vararg is not None or args.kwarg is not None or args.kwonlyargs or args.defaults:
        return None
    params = [a.arg for a in (*args.posonlyargs, *args.args)]
    return ast.unparse(node.body[0].value), params


def _call_args(test_src: str, spelling: str):
    """Positional arg spellings of the test's one call, or None (several calls, keywords,
    starred or non-name args, unparseable)."""
    import ast
    try:
        tree = ast.parse(test_src, mode="eval")
    except SyntaxError:
        return None
    found = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        dotted = _ast_dotted(n.func)
        if dotted is None:
            return None
        found.append((dotted, n))
    if len(found) != 1 or found[0][0] != spelling:
        return None
    call = found[0][1]
    if call.keywords or any(isinstance(a, ast.Starred) for a in call.args):
        return None
    out = []
    for a in call.args:
        d = _ast_dotted(a)
        if d is None:
            return None
        out.append(d)
    return out


def call_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """An anchored test calling a pure predicate is evaluated by substitution; a
    failing one is an uncertain ``guard`` check, never a refute (dynamic dispatch: a subclass
    may override the body we read). Anything unmodelled — several calls, unresolvable or
    ambiguous callee, impure body, bad arguments, multi-field body, unvalued fields — stays
    silent: doubt needs a proven failure, and unmodelled calls (len(), is_alive(), ...) would
    otherwise demote every stdlib-guarded confirmation."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    index = getattr(getattr(q, "code", None), "index", None)
    out = []
    for st, here, there, fn, gs in _anchored(q, steps, located):
        _, line, _ = here
        for g in gs:
            if g.line != line or not g.calls or g.kind not in ("if", "else", "exit", "ternary"):
                continue                      # tests only: a for-iterable with calls is not decided here
            if len(g.calls) != 1:
                continue
            spelling = g.calls[0]
            cands = _resolve_callee(q, fn, spelling)
            if len(cands) != 1 or index is None:
                continue
            node = q._fn_node(cands[0]) if hasattr(q, "_fn_node") else None
            node = node[0] if node else None
            pure = _pure_predicate(node)
            callee_parent = cands[0].rsplit(".", 1)[0]
            psym = index.symbols.get(callee_parent) if index else None
            if pure is None:
                continue
            test_src, params = pure
            if psym is not None and psym.kind == "class" and params:
                params = params[1:]
            args = _call_args(g.text, spelling)
            if args is None or len(args) != len(params):
                continue
            mapped = _mapped_vars(q, fn, g, owner)
            if any(not any(a == r for r, _, _ in mapped) for a in args):
                continue                              # an argument is no mapped read: silent
            else:
                sub = test_src
                for p, a in sorted(zip(params, args), key=lambda t: -len(t[0])):
                    sub = re.sub(rf"\b{re.escape(p)}\b", a, sub)
                hit = _conjunct_value(sub, mapped, mod, _trace_value(trace, st))
                if hit is not None:
                    _, var, value = hit
                    if value != g.polarity:
                        pre = _trace_value(trace, st)
                        out.append(Check("guard", "uncertain",
                                         f"step {st.k} ({st.thread} {st.action}) runs the test `{g.text}` at "
                                         f"{here[0]}:{line}, calling pure {spelling}, which fails in the state "
                                         f"the step is taken from ({var} = {pre[var]}); calls are never refuted",
                                         {"step": st.k, "guard": g.text}))
    return out


def callee_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """A step in a called (non-entry) function, inside an if/else/exit/ternary
    guard whose decidable test fails in the pre-state while its reads are unrefreshed. Entry
    functions are ``g1_window_checks``' territory and stay out (where that check covers them, this
    one's overlap ends: retire or narrow it then). Uncertain-only, never refuted."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    lang = getattr(q, "language", "python")
    entry = {}
    for st in steps:
        loc = located(st.step)
        if loc is not None and loc[2] and st.thread not in entry:
            entry[st.thread] = loc[2]
    out = []
    for st in steps:
        here = located(st.step)
        if here is None or not hasattr(q, "guards"):
            continue
        _, line, fn = here
        if not fn or entry.get(st.thread) == fn:
            continue
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        for g in gs:
            if g.line == line or g.kind not in ("if", "else", "exit", "ternary"):
                continue
            m = _single_read_mapped(q, fn, g, owner)
            if m is None:
                continue
            fld, var = m
            pre = _trace_value(trace, st)
            if var not in pre:
                continue
            if _window_refreshed(q, fn, [fld], g.line, line):
                continue                              # stale reads decide nothing
            holds = _guard_holds(g, var, pre, mod, lang, strict_null=True)
            if holds is not None and holds != g.polarity:
                out.append(Check("guard", "uncertain",
                                 f"step {st.k} ({st.thread} {st.action}) runs in called {fn} under callee guard "
                                 f"`{g.text}` at {here[0]}:{g.line}, which fails in the pre-state ({var} = "
                                 f"{pre[var]}); callee guards are never refuted",
                                 {"step": st.k, "guard": g.text}))
    return out


_MODEL_EMPTY = ("<<>>", "{}", '""', "''")


def loop_entry_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """A step inside a loop body the pre-state rules out — a ``for`` over an empty
    mapped field, or a ``while`` whose decidable test is false — while the deciding reads are
    unrefreshed. First-iteration shape only (never-entered); post-loop exit reasoning and
    trip counts are out. Uncertain-only, never refuted."""
    from .confirm import Check
    owner = _mapped_owner(mod, pc_var)
    lang = getattr(q, "language", "python")
    out = []
    for st in steps:
        here = located(st.step)
        if here is None or not hasattr(q, "guards"):
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        for g in gs:
            if g.kind not in ("for", "while"):
                continue
            m = _single_read_mapped(q, fn, g, owner)
            if m is None:
                continue
            fld, var = m
            pre = _trace_value(trace, st)
            if var not in pre:
                continue
            val = str(pre[var]).strip()
            if g.kind == "for":
                if val not in _MODEL_EMPTY:
                    continue
                if _window_refreshed(q, fn, [fld], g.line, line):
                    continue
                out.append(Check("guard", "uncertain",
                                 f"step {st.k} ({st.thread} {st.action}) runs in a loop over {fld}, empty "
                                 f"({val}) in the pre-state, so the loop may never be entered; loop entries "
                                 f"are never refuted",
                                 {"step": st.k, "guard": g.text}))
            elif g.polarity is True:
                holds = _guard_holds(g, var, pre, mod, lang, strict_null=True)
                if holds is None or _window_refreshed(q, fn, [fld], g.line, line):
                    continue
                if holds is False:
                    out.append(Check("guard", "uncertain",
                                     f"step {st.k} ({st.thread} {st.action}) runs in a while body whose test "
                                     f"`{g.text}` is false in the pre-state ({var} = {val}), so the loop may "
                                     f"never be entered; loop entries are never refuted",
                                     {"step": st.k, "guard": g.text}))
    return out


# -- literal test parsing (g1, g1b and g2 checks) ----------------------------------------------------

_NULL_CLASS = {"null", "none", "nil", "undefined"}
_FALSY = {
    "node": {"false", "null", "undefined", "0", "0.0", "", "nan"},
    "python": {"false", "none", "0", "0.0", ""},
    "go": {"false"},
    "java": {"false"},
}
_LIT = r"(?:true|false|True|False|null|None|undefined|nil|NaN|-?\d+(?:\.\d+)?|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|[A-Za-z_$#][\w$#]*(?:\.[A-Za-z_$#][\w$#]*)*)"
_NAME_LIT_KEYWORDS = {"true", "false", "null", "none", "nil", "undefined", "nan"}


def _lit_test(text: str, names: set[str]) -> tuple[str, str | None] | None:
    """(op, literal) for a one-field test: bare/negated field (``truthy``/``falsy``), or
    ``==``/``!=``/``===``/``!==`` (also Python ``is``/``is-not``-None) against a literal, either
    way round (Yoda included; equality is symmetric). None otherwise."""
    t = re.sub(r"\s+", " ", text.strip())
    while t.startswith("(") and t.endswith(")"):
        t = t[1:-1].strip()
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    op = r"(===|!==|==|!=|is\s+not|is)"
    m = re.fullmatch(rf"((?:!\s*)*)(not\s+)?({alt})(?:\s*{op}\s*({_LIT}))?\s*", t)
    m = m or re.fullmatch(rf"({_LIT})\s*{op}\s*({alt})\s*", t)
    if not m:
        return None
    if len(m.groups()) == 5:                        # name-first (possibly bare)
        negs = m.group(1).count("!") + (1 if m.group(2) else 0)
        if m.group(4) is None:
            return ("falsy", None) if negs % 2 else ("truthy", None)
        oper, lit = m.group(4), m.group(5)
    else:                                           # Yoda: literal first (symmetric by definition)
        oper, lit = m.group(2), m.group(1)
        negs = 0
    if oper in ("is", "is not"):
        if lit not in ("None", "null"):
            return None                             # identity is only None-sound
        oper = "!=" if oper == "is not" else "=="
    if lit.lower() == "nan":
        return None                                 # NaN never equals, not even itself
    if negs % 2:
        oper = {"==": "!=", "!=": "==", "===": "!==", "!==": "==="}[oper]
    return (oper, lit)


def _norm_lit(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("\"", "'"):
        s = s[1:-1]
    low = s.lower()
    if low in ("true", "false"):
        return low
    if low in _NULL_CLASS:
        return "null"
    return s


def _holds_lit(parsed: tuple[str, str | None], value: str, lang: str, strict_null: bool = False) -> bool | None:
    """A parsed literal test's value for a trace value (None when undecidable). ``strict_null`` (the
    window check only): a null-class test is decided only on a null-literal value, truthiness only on a Boolean."""
    op, lit = parsed
    v = _norm_lit(value.strip())
    if op in ("truthy", "falsy"):
        if strict_null and v not in ("true", "false"):
            return None                             # strict: no truthiness on a model's encoding
        if lang in ("go", "java") and v not in ("true", "false"):
            return None                             # no implicit truthiness: bool or undecidable
        falsy = _FALSY.get(lang)
        if falsy is None:
            return None
        if v.startswith(("[", "{", "(")):
            return None                             # containers: emptiness undecidable here
        if re.fullmatch(r"-?\d+(?:\.\d+)?", v):
            try:
                is_falsy = float(v) == 0.0
            except ValueError:
                return None
        else:
            is_falsy = v in falsy
        return (not is_falsy) if op == "truthy" else is_falsy
    assert lit is not None
    if _is_name(lit) and lit.lower() not in _NAME_LIT_KEYWORDS:
        return None                                 # a name literal (enum): code-vs-code only, never trace-decided
    strict, nl = op in ("===", "!=="), _norm_lit(lit)
    if re.fullmatch(r"[A-Za-z_][\w$]*", v) and v.lower() not in (
            "true", "false", "null", "none", "nil", "undefined", "nan"):
        return None                                 # uninterpreted model value: undecided
    if strict_null and nl == "null" and v != "null":
        return None                                 # strict: a null test needs a null-literal value
    if nl == "null" or v == "null":
        holds = (nl == "null") == (v == "null")     # null-class (loose and strict agree)
    elif strict and _typeof(nl) != _typeof(v):
        holds = False                               # strict: different types never equal
    elif not strict and _typeof(nl) != _typeof(v):
        return None                                 # loose mixed-type coercion: unmodeled
    elif nl in ("true", "false") or v in ("true", "false"):
        holds = nl == v
    elif re.fullmatch(r"-?\d+(?:\.\d+)?", nl) and re.fullmatch(r"-?\d+(?:\.\d+)?", v):
        try:
            holds = float(nl) == float(v)
        except ValueError:
            return None
    else:
        holds = nl == v
    return (not holds) if op in ("!=", "!==") else holds


def _typeof(s: str) -> str:
    if s in ("true", "false"):
        return "bool"
    if s == "null":
        return "null"
    if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        return "num"
    return "str"


# -- governed steps contradicted in-trace (uncertain) ----------------------------------------------------

def _trace_value(trace, st) -> dict:
    """The PRE-state's values: ``st.state`` is the post-step state's number (1-based)."""
    idx = getattr(st, "state", None)
    if idx is None or idx - 2 < 0 or idx - 2 >= len(trace):
        return {}
    return trace[idx - 2].values


def _bare_is_state(q, fn: str, name: str) -> bool:
    """A bare guard read names module state (a top-level ``let``/``var``/``const``), not a local
    or parameter (EtcdLease: a ``let leaseBeat`` snapshot must never match the ``this.leaseBeat``
    field's mapping). Unreadable files and parameters never match (silence is sound)."""
    r = getattr(q, "r", None)
    row = (getattr(r, "fns", {}) or {}).get(fn, {}) if r is not None else {}
    for p in row.get("params", []) or []:
        if (p if isinstance(p, str) else p.get("name", "")) == name:
            return False
    try:
        text = (q.root / row.get("file", "")).read_text()
    except (OSError, AttributeError, TypeError):
        return False
    return re.search(rf"^(?:export\s+)?(?:var|let|const)\s+{re.escape(name)}\b", text, re.M) is not None


def _guard_reads(q, fn: str, g) -> list[str]:
    """A guard's pruned reads that resolve to code state (locals drop out)."""
    pruned = [r for r in g.reads if not any(o.startswith(r + ".") for o in g.reads)]
    return [r for r in pruned if "." in r or r.startswith("#") or _bare_is_state(q, fn, _field(r))]


def _mapped_reads(q, fn: str, g, mapped: set[str]) -> list[str]:
    """A guard's state-resolving reads that name mapped fields (enum/name literals drop out)."""
    return [r for r in _guard_reads(q, fn, g) if _field(r) in mapped]


def _single_read_mapped(q, fn: str, g, owner: dict) -> tuple[str, str] | None:
    """(field, var) for a guard with exactly one mapped read and no calls, else None."""
    reads = _mapped_reads(q, fn, g, set(owner))
    if g.calls or len(reads) != 1:
        return None
    fld = _field(reads[0])
    vs = owner.get(fld, [])
    if len(vs) != 1:
        return None
    return fld, vs[0]


def _guard_spellings(g) -> set[str]:
    out = set()
    for r in g.reads:
        out |= {r, _field(r), f"this.{_field(r)}", f"self.{_field(r)}"}
    return out


def _parse_guard_test(g, mod, var) -> tuple | None:
    """(``lit``, parsed) or (``int``, cmp) for a decidable guard test, else None."""
    spellings = _guard_spellings(g)
    lt = _lit_test(g.text, spellings)
    if lt is not None:
        return ("lit", lt)
    cmp = _int_test(g.text, spellings)
    if cmp is not None and _in_domain(mod.code, var, cmp[1]):
        return ("int", cmp)
    return None


def _guard_holds(g, var: str, pre: dict, mod, lang: str, strict_null: bool = False) -> bool | None:
    """A Boolean/integer/literal guard's value in a trace state (None when undecidable). ``strict_null``
    (the window check only) passes through to ``_holds_lit``; integer tests are unchanged."""
    parsed = _parse_guard_test(g, mod, var)
    if parsed is None:
        return None
    val = str(pre.get(var, "")).strip()
    if parsed[0] == "lit":
        return _holds_lit(parsed[1], val, lang, strict_null=strict_null)
    if not re.fullmatch(r"-?\d+", val):
        return None
    return _OPS[parsed[1][0]](int(val), parsed[1][1])


def _caller_only(q, fn: str) -> bool:
    try:
        return set(q.contexts(fn)) <= {"caller"}
    except (NotImplementedError, AttributeError, KeyError):
        return False


def g1_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """An uncertain check for each located step governed by a guard on a mapped field
    whose test fails in the step's trace state (fresh: no same-function write, await, or
    unknown-callee call between test and step; caller-only functions, so no worker preemption
    can refresh the value). Disjoint from ``branch_checks`` by construction (govs exclude test lines)."""
    from .confirm import Check
    if getattr(q, "language", "") not in ("node", "go") or not hasattr(q, "guards"):
        return []
    if not hasattr(q, "write_sites"):
        return []
    owner = _mapped_owner(mod, pc_var)
    out = []
    for i, st in enumerate(steps):
        here = located(st.step)
        if here is None:
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        pre = _trace_value(trace, st)
        if not pre:
            continue
        for g in gs:
            if g.kind in ("select", "select-default"):
                continue                              # g1_select_checks handles select arms
            m = _single_read_mapped(q, fn, g, owner)
            if m is None:
                continue
            fld, var = m
            holds = _guard_holds(g, var, pre, mod, q.language)
            if holds is None or holds == g.polarity:
                continue
            if not _caller_only(q, fn):
                continue
            states = _var_states(mod, var)
            if _refreshed(q, fn, states, g.line, line):
                continue
            out.append(Check("guard", "uncertain",
                             f"step {st.k} ({st.thread} {st.action}) runs at {here[0]}:{line}, which "
                             f"the code reaches only when `{g.text}` is {g.polarity}; in the state the step "
                             f"is taken from, {var} = {pre.get(var, '')}, so it is {holds} (no write, "
                             f"await, or unknown call refreshes {fld} between test and step)",
                             {"step": st.k, "variable": var, "guard": g.text}))
    return out


# -- the g1 check for Python, judged on the trace's own window (uncertain) ------------------------------

def _window_refreshed(q, fn: str, states: list[str], test_line: int, step_line: int) -> bool:
    """Anything in ``fn`` between the test and the step that could change the tested field (conservative): a write
    to it in ``fn`` or a function it calls, or any call at all (a callee the facts do not see may write it)."""
    for state in states:
        for s in q.writes(fn, state):
            if s.function == fn and test_line < s.line < step_line:
                return True
    if q.language == "python":
        import ast
        found = q._fn_node(fn)
        if found is None:
            return True
        return any(isinstance(n, ast.Call) and test_line < n.lineno < step_line for n in ast.walk(found[0]))
    row = q.r.fns.get(fn) if hasattr(q, "r") else None
    if row is None:
        return True
    return any(test_line < c.get("line", 0) < step_line for c in row.get("calls", []))


def _window_mapped(q, fn: str, g, owner: dict) -> tuple[str, str] | None:
    """(field, var) for a guard with exactly one read of a mapped field and no calls, else None. A dotted read
    (``self.closed``, ``this.closed``) names a field. In Java a bare read names one when the method's own access rows
    read that field on the test's line (an implicit ``this``); a Python bare name is a local."""
    if g.calls:
        return None
    pruned = [r for r in g.reads if not any(o.startswith(r + ".") for o in g.reads)]
    found = []
    for r in pruned:
        if "." not in r:
            if getattr(q, "language", "") != "java":
                continue
            row = q.r.fns.get(fn, {}) if hasattr(q, "r") else {}
            if not any(_field(a.get("state", "")) == r and a.get("line") == g.line and a.get("rw") in ("read", "rw")
                       for a in row.get("accesses", [])):
                continue
        if _field(r) in owner:
            found.append(r)
    if len(found) != 1:
        return None
    vs = owner.get(_field(found[0]), [])
    return (_field(found[0]), vs[0]) if len(vs) == 1 else None


#: The window check was held off while it read a model's encoding of "absent" as non-null; with the strict
#: null/truthiness decisions it re-calibrated clean (its demotions were all correct), so it is on.
WINDOW_CHECK_ON = True


def g1_window_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """An uncertain ``guard`` check for a located step inside a Python or Java ``if`` whose test, on one
    mapped field, fails throughout the window in which the test ran.

    Node and Go's ``g1_checks`` asks that the function run only in the caller's context. Threads preempt, so that rule
    never fires on a thread race; this one reads the trace instead. The test runs after the thread's last step that
    sits before the test line (or Init) and before its first step past the test line. If the field holds the same value
    in every trace state of that window, the test saw that value. If it fails, the code does not reach the step. A
    value that changes inside the window (a check-then-act race) is never flagged. Nothing in the code between test
    and step may refresh the field (``_window_refreshed``). An unlocated step of the thread at the window's edge
    leaves the window unknown: nothing is flagged. Uncertain, not refuted: a writer the model does not cite could
    still change it. The window ends before the thread's first step past the test line (the test ran before it),
    and only ``if``/``else`` count: a ``while`` re-tests on every pass."""
    from .confirm import Check
    if not WINDOW_CHECK_ON:
        return []
    lang = getattr(q, "language", "")
    if lang not in ("python", "java") or not hasattr(q, "guards"):
        return []
    owner = _mapped_owner(mod, pc_var)
    out = []
    for i, st in enumerate(steps):
        here = located(st.step)
        if here is None or getattr(st, "state", None) is None:
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        mine = [s for s in steps[:i] if s.thread == st.thread]
        for g in gs:
            if g.kind not in ("if", "else") or g.line == line:
                continue                              # branch_checks owns a step on the test line; a while re-tests each pass
            m = _window_mapped(q, fn, g, owner)
            if m is None:
                continue
            fld, var = m
            # the thread's first step past the test: walk back over its steps in fn after the test line
            first, j = st, len(mine) - 1
            while j >= 0 and (loc := located(mine[j].step)) is not None and loc[2] == fn and loc[1] > g.line:
                first, j = mine[j], j - 1
            prev = mine[j] if j >= 0 else None
            if prev is not None and located(prev.step) is None:
                continue                              # an unlocated step may be the test or past it: no window
            if getattr(first, "state", None) is None:
                continue
            lo = (prev.state - 1) if prev is not None else 0         # 0-based: the state after prev (or Init)
            hi = first.state - 2                                     # the state the first step past the test leaves
            if lo < 0 or hi < lo or hi >= len(trace):
                continue
            vals = {str(trace[k].values.get(var, "")).strip() for k in range(lo, hi + 1)}
            if len(vals) != 1 or vals == {""}:
                continue                                             # it changes in the window: the trace may pass
            holds = _guard_holds(g, var, trace[hi].values, mod, lang, strict_null=True)
            if holds is None or holds == g.polarity:
                continue
            first_line = located(first.step)[1]
            if _window_refreshed(q, fn, _var_states(mod, var), g.line, first_line):
                continue
            out.append(Check("guard", "uncertain",
                             f"step {st.k} ({st.thread} {st.action}) runs at {here[0]}:{line}, which the code reaches "
                             f"only when `{g.text}` (line {g.line}) is {g.polarity}; {var} = {next(iter(vals))} "
                             f"throughout the window in which that test ran, so it is {holds} (nothing in the code "
                             f"between test and step refreshes {fld}; a writer the model does not cite could)",
                             {"step": st.k, "variable": var, "guard": g.text}))
    return out


def _var_states(mod, var: str) -> list[str]:
    """A mapped variable's @code state strings."""
    refs = mod.declaration_tags.get(var, (0, None))[1]
    return list(refs.code) if refs is not None else []


def _refreshed(q, fn: str, states: list[str], test_line: int, step_line: int) -> bool:
    """Anything that could refresh the guarded value between test and step (conservative)."""
    fns = getattr(getattr(q, "r", None), "fns", None)
    fnrow = fns.get(fn) if isinstance(fns, dict) else None
    if fnrow is not None and any(test_line < a < step_line for a in fnrow.get("awaits", [])):
        return True                                 # a loop gap: microtasks may run
    sset = set(states)
    for state in states:
        for s in q.write_sites(state):
            if s.function == fn and test_line < s.line < step_line:
                return True                         # a direct write between test and step
    if fnrow is None:
        return False
    for c in fnrow.get("calls", []):
        if not (test_line < c.get("line", 0) < step_line):
            continue
        try:
            tgts = q.r.call_targets(c)
        except (NotImplementedError, AttributeError, KeyError):
            return True
        if not tgts:
            return True                             # unknown callee: may write anything
        for t in tgts:
            g = fns.get(t, {})
            if g.get("awaits"):
                return True                         # async callee: resumption lands later
            if any(a["state"] in sset and a["rw"] in ("write", "rw") for a in g.get("accesses", [])):
                return True                         # a sync callee writes the field
    return False


# -- Go default arms dead after close (uncertain) ------------------------------------------------------

def g1_select_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """A step in a select-default arm while a sibling recv-case's channel was
    closed by an earlier trace step located AT the close (trace-continued, so executed).
    A closed channel's recv-case is always ready and beats default (Go spec)."""
    from .confirm import Check
    if getattr(q, "language", "") not in ("node", "go") or not hasattr(q, "guards"):
        return []
    if not hasattr(q, "chanops"):
        return []
    out = []
    threads_after: dict[int, bool] = {}
    for i, st in enumerate(steps):
        threads_after[i] = any(s.thread == st.thread for s in steps[i + 1:])
    for i, st in enumerate(steps):
        here = located(st.step)
        if here is None:
            continue
        _, line, fn = here
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        for g in [x for x in gs if x.kind == "select-default"]:
            if g.group is None or not hasattr(q, "select_arms"):
                continue
            try:
                siblings = q.select_arms(fn, g.group)
            except NotImplementedError:
                continue
            recvs = set()
            for h in siblings:
                if h.kind == "select" and h.comm == "recv":
                    recvs.update(_field(r) for r in h.reads)
            if not recvs:
                continue
            for j in range(i):
                pj = located(steps[j].step)
                if pj is None or not threads_after[j]:
                    continue
                _, pline, pfn = pj
                try:
                    ops = q.chanops(pfn)
                except (NotImplementedError, AttributeError):
                    continue
                hit = [o for o in ops if o.get("kind") == "close" and o.get("line") == pline
                       and _field(str(o.get("value", ""))) in recvs]
                if not hit:
                    continue
                ch = _field(str(hit[0].get("value", "")))
                out.append(Check("guard", "uncertain",
                                 f"step {st.k} ({st.thread} {st.action}) runs a select-default arm at "
                                 f"{here[0]}:{line}, but step {steps[j].k} closed channel {ch}, whose "
                                 f"recv-case is ready and beats default (Go select semantics)",
                                 {"step": st.k, "channel": ch, "closed_by": steps[j].k,
                                  "depends": "both closes act on one channel instance"}))
    return out


# -- divergent call paths ruling out a shared step (uncertain, calibration-gated) -----------------------

def g1b_checks(q, mod, steps, located, trace, *, pc_var: str = "pc") -> list:
    """≥2 threads share one located step whose function has ≥2 call sites, the spec
    constrains the guarded field, and some call-site path establishes the guard's divert-value
    (right-hand-side matched). Call/write conditions are may-analyzed (uncertain absorbs it).
    It ships only while calibration stays quiet."""
    from .confirm import Check
    if getattr(q, "language", "") not in ("node", "go"):
        return []
    for meth in ("guards", "callers", "write_sites", "source_line"):
        if not hasattr(q, meth):
            return []
    owner = _mapped_owner(mod, pc_var)
    by_loc: dict[tuple, list] = {}
    for i, st in enumerate(steps):
        here = located(st.step)
        if here is None:
            continue
        by_loc.setdefault((here[2], here[1]), []).append((i, st))
    out = []
    seen = set()
    for (fn, line), occ in by_loc.items():
        if len({st.thread for _, st in occ}) < 2:
            continue
        try:
            sites = q.callers(fn)
        except NotImplementedError:
            continue
        if len({(s.function, s.line) for s in sites}) < 2:
            continue
        try:
            gs = q.guards(fn, line)
        except NotImplementedError:
            continue
        for i, st in occ:
            constrained = _spec_constrained_fields(mod, st.action, pc_var)
            if not constrained:
                continue
            for g in gs:
                if g.kind in ("select", "select-default"):
                    continue
                reads = _mapped_reads(q, fn, g, set(owner))
                if g.calls or len(reads) != 1:
                    continue
                fld = _field(reads[0])
                if fld not in constrained:
                    continue
                vs = owner.get(fld, [])
                if len(vs) != 1:
                    continue
                hit = _divergent_path(q, sites, vs[0], g, mod, q.language)
                if hit is None or (st.k, g.text) in seen:
                    continue
                seen.add((st.k, g.text))
                caller, wit = hit
                out.append(Check("guard", "uncertain",
                                 f"step {st.k} ({st.thread} {st.action}) shares {fn}:{line} with "
                                 f"another thread while {fn} has divergent callers; the path via "
                                 f"{caller} {wit}, satisfying `{g.text}` to divert, so the step may "
                                 f"not run there as specified",
                                 {"step": st.k, "variable": vs[0], "guard": g.text,
                                  "caller": caller}))
    return out


def _divergent_path(q, sites, var, g, mod, lang):
    """(caller, witness) for a call-site path establishing the guard's divert-value, else None.

    May-analysis, uniform: direct writes textually before the call, or one-level transitive
    callee writes (any line), count when their right-hand side satisfies the divert. Call and
    write conditions are not checked (uncertain absorbs it)."""
    want_divert = not g.polarity
    fns = getattr(getattr(q, "r", None), "fns", None)
    if not isinstance(fns, dict) or not hasattr(q, "source_line"):
        return None
    parsed = _parse_guard_test(g, mod, var)
    if parsed is None:
        return None
    states = _var_states(mod, var)
    for s in sites:
        caller = fns.get(s.function)
        if caller is None:
            continue
        for state in states:
            for w in q.write_sites(state):
                if w.function != s.function or not (w.line < s.line):
                    continue
                if _rhs_diverts(parsed, q.source_line(w.function, w.line), var, lang) is want_divert:
                    return s.function, f"writes {var} at line {w.line}"
        for c in caller.get("calls", []):
            if not (c.get("line", 0) < s.line):
                continue
            try:
                tgts = q.r.call_targets(c)
            except (NotImplementedError, AttributeError, KeyError):
                continue
            for t in tgts:
                g2 = fns.get(t, {})
                for a in g2.get("accesses", []):
                    if a["state"] not in states or a["rw"] not in ("write", "rw"):
                        continue
                    if _rhs_diverts(parsed, q.source_line(t, a["line"]), var, lang) is want_divert:
                        return s.function, f"calls {t} writing {var} at line {a['line']}"
    return None


def _rhs_diverts(parsed: tuple, line_text: str, var: str, lang: str) -> bool | None:
    """A write's right-hand side satisfies a parsed guard test (names match textually)."""
    short = var.rsplit(".", 1)[-1]
    rhs = _split_assign(line_text, short)
    if rhs is None:
        return None
    if parsed[0] == "lit":
        return _holds_rhs(parsed[1], rhs, lang)
    if not re.fullmatch(r"-?\d+", rhs.strip()):
        return None
    return _OPS[parsed[1][0]](int(rhs.strip()), parsed[1][1])


def _split_assign(line_text: str, short: str) -> str | None:
    """Right-hand side of a plain `X = rhs` write to short-named X on one line, else None."""
    if not line_text or "=>" in line_text:
        return None
    idx = None
    for m in re.finditer(r"=", line_text):
        i = m.start()
        prev = line_text[i - 1] if i > 0 else ""
        nxt = line_text[i + 1] if i + 1 < len(line_text) else ""
        if prev in "=!<>+-*/%&|^" or nxt in "=>":
            continue
        idx = i
        break
    if idx is None:
        return None
    lhs, rhs = line_text[:idx], line_text[idx + 1:]
    if not re.search(r"(^|[\s.(#])" + re.escape(short) + r"\s*$", lhs):
        return None
    rhs = re.sub(r"/\*.*?\*/", "", rhs)
    out, in_str, quote, esc = [], False, "", False
    for ch in rhs:
        if esc:
            out.append(ch)
            esc = False
        elif ch == "\\" and in_str:
            out.append(ch)
            esc = True
        elif ch in ("\"", "'", "`") and (not in_str or ch == quote):
            in_str, quote = not in_str, ch if not in_str else ""
            out.append(ch)
        elif ch == "/" and not in_str and out and out[-1] == "/":
            out.pop()
            break
        else:
            out.append(ch)
    rhs = "".join(out).strip().rstrip(";").strip()
    if not re.fullmatch(r"[A-Za-z_$#][\w$#]*(?:\.[A-Za-z_$#][\w$#]*)*|-?\d+(?:\.\d+)?|"
                        r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`", rhs):
        return None
    return rhs


def _value_satisfies(g, rhs: str, lang: str) -> bool | None:
    """A right-hand side satisfies a guard's test (names match textually)."""
    spellings = set()
    for r in g.reads:
        spellings |= {r, _field(r), f"this.{_field(r)}", f"self.{_field(r)}"}
    lt = _lit_test(g.text, spellings)
    if lt is not None:
        return _holds_rhs(lt, rhs, lang)
    cmp = _int_test(g.text, spellings)
    if cmp is not None and re.fullmatch(r"-?\d+", rhs.strip()):
        return _OPS[cmp[0]](int(rhs.strip()), cmp[1])
    return None


def _holds_rhs(parsed: tuple[str, str | None], rhs: str, lang: str) -> bool | None:
    """A guard test evaluated with a right-hand side spelling (aliases undecided)."""
    op, lit = parsed
    r = rhs.strip()
    if op in ("truthy", "falsy"):
        if re.fullmatch(r"[A-Za-z_][\w$]*", r) and r.lower() not in (
                "true", "false", "null", "none", "nil", "undefined"):
            return None                             # a name's truthiness is unknown
        return _holds_lit(parsed, r, lang)
    assert lit is not None
    if _is_name(r) or _is_name(lit):
        if _is_name(r) and _is_name(lit) and _simple_match(r, lit):
            return op in ("==", "===")
        return None                                 # aliases possible: undecided
    return _holds_lit((op, lit), r, lang)


def _is_name(s: str) -> bool:
    return re.fullmatch(r"[A-Za-z_$#][\w$#]*(?:\.[A-Za-z_$#][\w$#]*)*", s) is not None


def _simple_match(a: str, b: str) -> bool:
    """Same spelling, or one side bare matching the other's simple name (enum-style)."""
    if a == b:
        return True
    sa, sb = a.rsplit(".", 1)[-1], b.rsplit(".", 1)[-1]
    return sa == sb and ("." not in a or "." not in b)


# -- single-write flags with contradictory requirements (uncertain) ----------------------------------------

_BRANCH_GOV_KINDS = {"if", "else", "match", "ternary", "exit"}
_LOOP_GOV_KINDS = {"while", "for"}


def g2_checks(q, mod, steps, located, trace, *, pc_var="pc", fns=None) -> list:
    """A step's write sits under a branch requiring F==V while an established
    counter-requirement (deferred-installation or direct callers) needs F==¬V, with F
    written exactly once (per-instance constant). Unlocated steps scan @code functions
    plus lexical descendants; located steps scan their segment."""
    from .confirm import Check
    if getattr(q, "language", "") not in ("node", "go"):
        return []
    for meth in ("guards", "write_sites", "callers", "source_line", "deferred_edges"):
        if not hasattr(q, meth):
            return []
    fns = fns if fns is not None else {}
    out = []
    for i, st in enumerate(steps):
        changed = [v for v in (getattr(st, "changed", None) or [])
                   if v in _mapped_fields(mod, pc_var)]
        if not changed:
            continue
        sites = _g2_write_sites(q, mod, st, steps, i, located, fns, changed)
        for wfn, wline, var in sites:
            try:
                gs = q.guards(wfn, wline)
            except NotImplementedError:
                continue
            for g in gs:
                for fld, parsed, pol in _requirements(q, wfn, g, mod):
                    const = _flag_constancy(q, mod, fld, wfn)
                    if const is None:
                        continue
                    req = (parsed, pol)
                    contra = _counter_requirement(q, mod, wfn, fld, req)
                    if contra is None:
                        continue
                    out.append(Check("guard", "uncertain",
                                     f"step {st.k} ({st.thread} {st.action}) writes {var} at "
                                     f"{wfn}:{wline} under `{g.text}` requiring {fld} {_req_text(req)}, but "
                                     f"{contra} requires it otherwise, and {fld} is written once "
                                     f"({const}; aliasing or computed writes would void this)",
                                     {"step": st.k, "variable": var, "guard": g.text,
                                      "flag": fld}))
    return out


def _g2_write_sites(q, mod, st, steps, i, located, fns, changed):
    """(fn, line, var) writes of the step's mapped vars in its scope (segment or @code+nested)."""
    here = located(st.step)
    states = {}
    for v in changed:
        for s in _var_states(mod, v):
            states.setdefault(s, v)
    if here is not None:
        _, line, fn = here
        nxt = next((s for s in steps[i + 1:] if s.thread == st.thread), None)
        there = located(nxt.step) if nxt is not None else None
        segs = [(fn, line, there[1] if there is not None and there[2] == fn and there[1] > line
                 else None)]
        if there is not None and (there[2] != fn or there[1] <= line):
            try:
                end = q.span(fn)[1] + 1
            except (NotImplementedError, AttributeError, TypeError):
                end = None
            segs = [(fn, line, end)]
            try:
                fstart = q.span(there[2])[0]
            except (NotImplementedError, AttributeError, TypeError):
                fstart = None
            if fstart is not None:
                segs.append((there[2], fstart, there[1]))
        out = []
        for fn2, lo, hi in segs:
            for state, v in states.items():
                try:
                    rows = q.write_sites(state)
                except NotImplementedError:
                    continue
                out += [(fn2, s.line, v) for s in rows if s.function == fn2 and s.line >= lo
                        and (hi is None or s.line < hi)]
        return out
    codefns = set(fns.get(st.action, []))
    r = getattr(q, "r", None)
    allfns = list(getattr(r, "fns", {}).keys()) if r is not None else []
    nested = {g for g in allfns for f in list(codefns)
              if g.startswith(f + ".") or g.startswith(f + "$")}
    scope = codefns | nested
    out = []
    for state, v in states.items():
        try:
            rows = q.write_sites(state)
        except NotImplementedError:
            continue
        out += [(s.function, s.line, v) for s in rows if s.function in scope]
    return out


def _split_conjuncts(text: str) -> list[str] | None:
    """Top-level && conjuncts, or None when a top-level || appears (disjunction unpinned)."""
    if _has_toplevel_op(text, "||"):
        return None
    return [p.strip() for p in _split_toplevel(text, "&&") if p.strip()]


def _has_toplevel_op(text: str, op: str) -> bool:
    depth, in_str, quote, esc, i = 0, False, "", False, 0
    while i < len(text):
        ch = text[i]
        if esc:
            esc = False
        elif ch == "\\" and in_str:
            esc = True
        elif ch in ("\"", "'", "`") and (not in_str or ch == quote):
            in_str, quote = (not in_str, ch if not in_str else "")
        elif not in_str and ch in "([":
            depth += 1
        elif not in_str and ch in ")]":
            depth = max(0, depth - 1)
        elif not in_str and depth == 0 and text.startswith(op, i):
            if op in ("&&", "||") or True:
                return True
        i += 1
    return False


def _split_toplevel(text: str, op: str) -> list[str]:
    parts, depth, in_str, quote, esc, cur, i = [], 0, False, "", False, [], 0
    while i < len(text):
        ch = text[i]
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\" and in_str:
            cur.append(ch)
            esc = True
        elif ch in ("\"", "'", "`") and (not in_str or ch == quote):
            in_str, quote = (not in_str, ch if not in_str else "")
            cur.append(ch)
        elif not in_str and ch in "([":
            depth += 1
            cur.append(ch)
        elif not in_str and ch in ")]":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif not in_str and depth == 0 and text.startswith(op, i):
            parts.append("".join(cur))
            cur = []
            i += len(op)
            continue
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return parts


def _requirements(q, fn: str, g, mod) -> list:
    """(field, parsed-test) a guard establishes when taken (conjunction-aware)."""
    reqs = []
    if g.kind in ("select", "select-default"):
        return reqs
    conjuncts = _split_conjuncts(g.text)
    if conjuncts is None:
        if g.polarity:
            return reqs                             # disjunction may hold either way
        parts = _split_toplevel(g.text, "||")       # De Morgan: else of || pins each false
        return [r for c in parts if (r := _conjunct_req(q, fn, g, c, False)) is not None]
    if len(conjuncts) <= 1:
        conjuncts = [g.text]
    for c in conjuncts:
        r = _conjunct_req(q, fn, g, c, g.polarity)
        if r is not None:
            reqs.append(r)
    return reqs


def _conjunct_req(q, fn: str, g, text, polarity):
    """(field, parsed, required-holds) for one conjunct naming exactly one guard read."""
    reads = [r for r in _guard_reads(q, fn, g)
             if re.search(rf"(?<![\w$#]){re.escape(r)}(?![\w$#])", text)]
    if len(reads) != 1:
        return None
    fld = _field(reads[0])
    spellings = {reads[0], fld, f"this.{fld}", f"self.{fld}"}
    lt = _lit_test(text, spellings)
    if lt is not None:
        return (fld, ("lit", lt), polarity)
    cmp = _int_test(text, spellings)
    if cmp is not None:
        return (fld, ("int", cmp), polarity)
    return None


def _flag_constancy(q, mod, fld: str, fn: str):
    """Why flag F is per-instance constant (single unconditional write), else None."""
    r = getattr(q, "r", None)
    fns = getattr(r, "fns", None)
    if not isinstance(fns, dict):
        return None
    sites = []
    for fq, g in fns.items():
        for a in g.get("accesses", []):
            if a["state"].rsplit(".", 1)[-1] != fld or a["rw"] not in ("write", "rw"):
                continue
            sites.append((fq, a["line"]))
    if len(sites) != 1:
        return None
    wfn, wline = sites[0]
    try:
        govs = q.guards(wfn, wline)
    except NotImplementedError:
        return None
    if any(g.kind in _BRANCH_GOV_KINDS for g in govs):
        return None
    if any(g.kind in _LOOP_GOV_KINDS for g in govs):
        if not hasattr(q, "source_line"):
            return None
        rhs = _split_assign(q.source_line(wfn, wline), fld)
        if rhs is None or not re.fullmatch(r"true|false|None|null|nil|undefined|-?\d+(?:\.\d+)?|"
                                           r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'", rhs.strip()):
            return None                             # loop-varying dynamic value
        return f"one write at {wfn}:{wline} (loop-constant {rhs})"
    g = fns.get(wfn, {})
    if g.get("kind") != "constructor" and g.get("name") != "$init":
        calls = []
        if hasattr(q, "callers"):
            try:
                calls = q.callers(wfn)
            except NotImplementedError:
                calls = []
        if len(calls) != 1 or calls[0].function == wfn:
            return None                             # repeatedly-called initializer
        try:
            cgovs = q.guards(calls[0].function, calls[0].line)
        except NotImplementedError:
            cgovs = []
        if any(c.kind in _LOOP_GOV_KINDS for c in cgovs):
            return None                             # called from a loop
    setter = fld.lstrip("#").lower()
    for g in fns.values():
        for c in g.get("calls", []):
            if (c.get("method") or "").lower() in ("set" + setter, "set_" + setter):
                return None                         # a setter may rewrite it
    return f"one write at {wfn}:{wline}"


def _counter_requirement(q, mod, st_fn: str, fld: str, req):
    """An established counter-requirement on F (installation/direct callers), else None."""
    cands: list[tuple] = []
    try:
        edges = q.deferred_edges() if hasattr(q, "deferred_edges") else []
    except NotImplementedError:
        edges = []
    for e in edges:
        cb = e.get("callback", "")
        if st_fn != cb and not st_fn.startswith(cb + ".") and not st_fn.startswith(cb + "$"):
            continue
        sched = e.get("scheduler", "")
        try:
            callers = q.callers(sched) if hasattr(q, "callers") else []
        except NotImplementedError:
            callers = []
        for s in callers:
            cands.append((s.function, s.line, f"installation via {sched} called at {s.function}:{s.line}"))
    try:
        direct = q.callers(st_fn) if hasattr(q, "callers") else []
    except NotImplementedError:
        direct = []
    for s in direct:
        cands.append((s.function, s.line, f"caller {s.function}:{s.line}"))
    for fn2, ln2, why in cands:
        try:
            gs = q.guards(fn2, ln2)
        except NotImplementedError:
            continue
        for g in gs:
            for f2, parsed2, pol2 in _requirements(q, fn2, g, mod):
                if f2 != fld:
                    continue
                if _reqs_contradict(req[0], req[1], parsed2, pol2):
                    return f"{why} (`{g.text}`)"
    return None


def _req_text(req) -> str:
    """A (parsed, polarity) requirement as prose (``falsy``, ``== 3``)."""
    c = _constraint(req[0], req[1])
    if c is None:
        return "?"
    if c[0] == "lit":
        op, lit = c[1]
        return {"truthy": "truthy", "falsy": "falsy"}.get(op, f"{op} {lit}")
    return f"{c[1][0]} {c[1][1]}"


def _reqs_contradict(a, pa, b, pb) -> bool:
    """Two (parsed, required-holds) requirements on one field are jointly unsatisfiable."""
    ca, cb = _constraint(a, pa), _constraint(b, pb)
    if ca is None or cb is None:
        return False
    return _disjoint(ca, cb)


def _constraint(parsed, polarity: bool):
    """A requirement as (kind, payload), polarity applied; None when unknowable."""
    kind, p = parsed
    if kind == "lit":
        op, lit = p
        if not polarity:
            op = {"==": "!=", "!=": "==", "===": "!==", "!==": "===",
                  "truthy": "falsy", "falsy": "truthy"}[op]
        return ("lit", (op, lit))
    op, c = p
    if not polarity:
        op = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}[op]
    return ("int", (op, c))


def _disjoint(a, b) -> bool:
    ka, pa = a
    kb, pb = b
    if ka == "lit" and kb == "lit":
        return _lits_disjoint(pa, pb)
    if ka == "int" and kb == "int":
        return _intervals_disjoint(pa, pb)
    la, ia = (pa, pb) if ka == "lit" else (pb, pa)
    return _lit_int_disjoint(la, ia)


def _lits_disjoint(a, b) -> bool:
    (oa, la), (ob, lb) = a, b
    ta = (oa == "truthy") if oa in ("truthy", "falsy") else None
    tb = (ob == "truthy") if ob in ("truthy", "falsy") else None
    if ta is not None and tb is not None:
        return ta != tb
    if ta is not None or tb is not None:
        want_true = ta if ta is not None else tb
        other = lb if ta is not None else la
        return _lit_truthy(other) is (not want_true)
    na = _is_name(la or "") and (la or "").lower() not in (
        "true", "false", "null", "none", "nil", "undefined")
    nb = _is_name(lb or "") and (lb or "").lower() not in (
        "true", "false", "null", "none", "nil", "undefined")
    if na or nb:
        if na and nb and _simple_match(la, lb):
            return (oa in ("==", "===")) != (ob in ("==", "==="))
        return False                                # aliases possible: undecided
    va, vb = _lit_value(la), _lit_value(lb)
    if va is None or vb is None:
        return False
    if oa in ("==", "===") and ob in ("==", "==="):
        return va != vb
    if oa in ("!=", "!==") and ob in ("!=", "!=="):
        return False                                # complements overlap
    eq, ne = (va, vb) if oa in ("==", "===") else (vb, va)
    return eq == ne


def _lit_value(lit):
    """A literal's abstract value: number, string, bool, null, or None when unknowable."""
    if lit is None:
        return None
    s = lit.strip()
    if re.fullmatch(r"[A-Za-z_][\w$]*", s) and s.lower() not in (
            "true", "false", "null", "none", "nil", "undefined"):
        if "." in lit:
            return lit                              # dotted path: spelling identity only
        return None
    return _norm_lit(s)


def _lit_truthy(v) -> bool | None:
    if v is None:
        return None
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("\"", "'"):
        v = v[1:-1]
    if v in ("true",):
        return True
    if v in ("false", "null", ""):
        return False
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", v):
        try:
            return int(v, 16) != 0
        except ValueError:
            return None
    if re.fullmatch(r"-?\d+(?:\.\d+)?", v):
        try:
            return float(v) != 0.0
        except ValueError:
            return None
    if v.startswith(("[", "{", "(")):
        return None
    if re.fullmatch(r"[A-Za-z_][\w$]*", v):
        return None
    return True


def _lit_int_disjoint(lit, iv) -> bool:
    op, c = iv
    if lit[0] in ("truthy", "falsy"):
        if lit[0] == "truthy":
            return False                            # some truthy number always fits
        return not _in_interval("0", iv)
    v = _lit_value(lit[1])
    if v is None or not re.fullmatch(r"-?\d+(?:\.\d+)?", v):
        return False
    if lit[0] in ("==", "==="):
        return not _in_interval(v, iv)
    return False                                    # != ranges always overlap something


def _in_interval(lit: str, iv) -> bool | None:
    op, c = iv
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", lit):
        return None
    return _OPS[op](float(lit), c)


def _intervals_disjoint(a, b) -> bool:
    (oa, ca), (ob, cb) = a, b
    if oa == "ne" or ob == "ne":
        return False                                # complements always overlap something
    lo_a, hi_a = _bounds(oa, ca)
    lo_b, hi_b = _bounds(ob, cb)
    if lo_a is None or lo_b is None:
        return False
    return lo_a[0] > hi_b[0] or (lo_a[0] == hi_b[0] and not (lo_a[1] and hi_b[1])) or \
        lo_b[0] > hi_a[0] or (lo_b[0] == hi_a[0] and not (lo_b[1] and hi_a[1]))


def _bounds(op: str, c: int):
    inf = float("inf")
    if op == "==":
        return ((c, True), (c, True))
    if op == "<":
        return ((-inf, False), (c, False))
    if op == "<=":
        return ((-inf, False), (c, True))
    if op == ">":
        return ((c, False), (inf, False))
    if op == ">=":
        return ((c, True), (inf, False))
    return (None, None)


# -- read-modify-write flow ----------------------------------------------------------------------------------

def _primes(mod, action: str) -> dict[str, str]:
    """variable -> the right-hand side of its prime, for each ``v' = rhs`` top-level conjunct of ``action``."""
    d = mod.definitions.get(action)
    out = {}
    if d is None:
        return out
    for part in top_level_conjuncts(d.body):
        m = re.match(r"\s*(\w+)'\s*=\s*(.+?)\s*$", part, re.S)
        if m and m.group(1) in mod.variables:
            out[m.group(1)] = m.group(2)
    return out


def _names(text: str, v: str) -> bool:
    return re.search(rf"(?<![\w']){re.escape(v)}(?![\w'])", text) is not None


def flow_checks(q, mod, steps, located, *, pc_var: str = "pc", notes: list | None = None) -> list:
    """For each read-then-write pair the spec declares, the code's ``flows`` between the two
    steps' locations. ``yes`` gives a passing ``flow`` check. ``no`` gives no check, only a note in ``notes``: a write
    that does not use the read can still lose updates (read-then-clear, ``self.buf = []``), so it must not move a
    verdict. ``unknown`` gives nothing."""
    from .confirm import Check
    from .queries import Site
    tags = mod.declaration_tags
    kinds = mod.variable_kinds()

    def fields(v):
        refs = tags.get(v, (0, None))[1]
        return [r for r in (refs.code if refs is not None else [])]
    modelled = {v for v in mod.variables if v != pc_var and kinds.get(v) == ["python-state"] and fields(v)}
    local = {v for v in mod.variables if v != pc_var and v not in modelled}
    out = []
    for i, a in enumerate(steps):
        pa = _primes(mod, a.action)
        holds = {u: v for u, rhs in pa.items() if u in local for v in modelled if _names(rhs, v)}
        if not holds:
            continue
        for b in steps[i + 1:]:
            if b.thread != a.thread:
                continue
            pb = _primes(mod, b.action)
            pair = next(((u, v) for u, v in holds.items() if v in pb and _names(pb[v], u)), None)
            if pair is None:
                continue
            u, v = pair
            la, lb = located(a.step), located(b.step)
            if la is None or lb is None or not hasattr(q, "flows"):      # two functions are asked too
                break
            try:
                fl = q.flows(Site(la[2], la[0], la[1]), Site(lb[2], lb[0], lb[1]))
            except NotImplementedError:
                break
            head = (f"step {b.k} ({b.thread} {b.action}) writes {v} from {u}, which step {a.k} ({a.action}) read from "
                    f"{v}")
            detail = {"read": a.k, "write": b.k, "variable": v, "flow": fl.answer}
            if fl.answer == "yes":
                out.append(Check("flow", "pass", f"{head}: the code's write at {lb[0]}:{lb[1]} uses the value read at "
                                                 f"{la[0]}:{la[1]}" + (f" (via {' -> '.join(fl.via)})" if fl.via
                                                                       else ""), detail))
            elif fl.answer == "no" and notes is not None:
                notes.append({"step": b.k, "action": b.action, "status": "flow-not-used", "variable": v,
                              "read_step": a.k, "why": f"{head}, but the code's write at {lb[0]}:{lb[1]} does not use "
                                                       f"the value read at {la[0]}:{la[1]} ({fl.why})"})
            # an undecided flow adds no check: a spec may anchor its read and write steps where the code's lines do
            # not show them (two steps on one line, a write located off the write's line), and only a
            # decided answer may move a verdict, as in branch_checks
            break
    return out


# -- condition shapes for branch properties (survey/branch_properties.py) --------------------------------
#
# The condition facts below are the same readings ``branch_checks`` and ``conjunct_checks`` decide: a
# Boolean test over one mapped field, an integer comparison of one mapped field against a literal the
# spec itself compares or sets it against, and a top-level conjunction of those. Nothing is re-read
# here: ``survey.branch_properties`` consumes these shapes and never calls the trace checks above, so
# a condition this reader cannot decide is absent from any model built on it, and the model's
# ``@code`` anchors say which conditions it does carry.

def condition_shape(text: str, spellings: set[str], in_domain=lambda c: True) -> tuple | None:
    """One conjunct's shape: ``("bool", polarity)`` or ``("cmp", op, c)``, read as the test ``field op c``
    being true; None for any other form. ``in_domain(c)`` is the spec-domain check (``_in_domain``): a
    comparison the spec never names is an abstraction the spec did not state, so it abstains."""
    want = _bool_test(text, spellings)
    if want is not None:
        return ("bool", want)
    cmp = _int_test(text, spellings)
    if cmp is not None and in_domain(cmp[1]):
        return ("cmp", cmp[0], cmp[1])
    return None


def conjunction_shapes(text: str, per_field: list) -> list | None:
    """The shapes of a top-level conjunction: ``per_field`` is ``[(field, spellings, in_domain), ...]`` and
    the result is ``[(field, shape), ...]`` in conjunct order, or None when any conjunct abstains
    (a disjunction, a nested conjunction, a call, or a conjunct no single field decides). A leading
    negation flips every shape's polarity, as ``conjunct_checks`` reads it."""
    split = _split_top_and(text)
    if split is None:
        return None
    negs, parts = split
    out = []
    for part in parts:
        hits = []
        for fld, spellings, in_domain in per_field:
            shape = condition_shape(part, spellings, in_domain)
            if shape is not None:
                hits.append((fld, shape))
        if len(hits) != 1:
            return None
        out.append(hits[0])
    if negs % 2:
        flipped = []
        for fld, shape in out:
            if shape[0] == "bool":
                flipped.append((fld, ("bool", not shape[1])))
            else:
                flipped.append((fld, ("cmp", {"==": "!=", "!=": "==", "<": ">=", "<=": ">",
                                               ">": "<=", ">=": "<"}[shape[1]], shape[2])))
        out = flipped
    return out
