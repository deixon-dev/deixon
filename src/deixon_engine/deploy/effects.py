"""Answers that change what the engine produces: answered option values and the deployment's scope.

Without this module, an ``options:`` answer would reach only the F1 checklist, and nothing could say "this transport
is never used". Two typed answers act on the facts:

**Option values** (``option:<name>``, F1). An answered value (or "default", the code default) is substituted into
every branch test that reads the option (``deploy/options.py`` finds them: the option's name, the attributes it is
stored into, a parameter it is handed to, a local bound from it, a one-line getter, a settings attribute reached
through a chain such as ``self.adj.X``). A test is evaluated three-valued (``_Eval``): ``and``/``or``/``not``,
comparisons with literals (``X > 0``, ``X is None``, ``mode == "redis"``, ``X in (...)``) and the option's
truthiness; any other operand is unknown, so ``X and other`` with X true decides nothing. A definite result makes
the branch the code cannot take **inactive under the deployment**:

- ``if``: a false test makes the body inactive; a true one the ``else`` part; a true test whose body always leaves
  (ends with ``return``/``raise``) makes the statements after the ``if`` in its block inactive too;
- ``while``: a false test makes the body inactive;
- a private function every reference to which (its calls, and any other use of its name in the package) sits in an
  inactive region is inactive as a whole (``callee``), to a fixpoint of three rounds; a public one never is (a user
  may call it). A thread target referenced only there is never started, so it is inactive too;
- a class the package does not export (``usage._exported``) whose name is used only inside its own body, in
  import lines and in inactive regions is never constructed: its body is inactive (``class``; e.g. a ``Monitor`` built only when
  ``monitor_interval`` is set). This assumes no user builds the class itself; a ``scope: used`` entry naming it
  (or a module holding it) says otherwise and keeps it active.

**Unambiguous only** (otherwise the region is ``ambiguous``: recorded, never acted on, and a confirmation step in it
is ``uncertain`` with a dependency): the option's name is distinctive (``_distinctive``) or every definition shares
one default; every attribute token is assigned nowhere else in the package but from the option (or, for a settings
attribute, its literal default); a parameter token is never rebound in its function; and the answered value parses.

**Unlisted options** (``options: {_unlisted: default}`` in the answers file, ``answers.unlisted_default``):
every option the file (or an elicited answer) does not name is answered "default". Such an implicit answer acts only
where it is unambiguous: the option's definitions share one literal code default and the guard's evaluation meets no
ambiguity; anything else is skipped silently (no ``ambiguous`` record, no confirmation dependency), because the
person never named that option: it stays "not stated". Its regions carry ``"unlisted": True`` and the label
"answered by <client> (options._unlisted: default)"; ``deployment.options_unlisted`` lists the options acted on and
those left unanswered as ambiguous. A guard that is a predicate's ``return``, or a test another operand (run-time
state, ``len(q) > cfg.X``) decides, is never a region: the answered value is recorded with the guard
(``options_unlisted.undecided``) and named in the skeleton header of a slice listing that function.

**Scope** (``scope:<dotted>``: "used" / "unused"; the answers file's ``scope:`` section). A function, state item,
class or module is in unused scope when its most specific matching entry (a dotted prefix on a name boundary) says
"unused". Unused code leaves the sharing questions (``facts.questions``), F2's families and derived sharing, the
slice proposals, and confirmations (a step there is refuted).

**Ruled-out code** (``_scope_dead``, ``scope.dead``): an answer also rules out code no entry names but which runs only for unused
code: a private base used only through subclasses that are all unused (or, with one in use, the base methods no
subclass in use dispatches to), and a private function only unused code names. The census reads the same records
(``survey/census.py``, scope "deployment"); a candidate whose sampled pairs all need such code but whose accesses
hold a live conflicting pair is demoted, not dropped (``_live_pair``).

The facts carry the result in ``ConcurrencyFacts.deployment`` (absent from JSON when empty, so with no such answer
every output keeps its bytes): ``answers`` (subject, answer, answered by), ``inactive`` and ``ambiguous`` regions
(option, value, by, function, file, lines, test, why), ``scope`` (entries, by, unmatched, questions removed) and
``candidates`` / ``loop_candidates`` (per state item: conflicting pairs, pairs needing inactive or unused code, why).
"""

from __future__ import annotations

import ast
import re

_UNKNOWN = object()
_CONVERT = {"bool": bool, "int": int, "float": float, "str": str}


# ----------------------------------------------------------------------------- answers

def _by(rec: dict) -> str:
    from .answers import answered_by
    return answered_by(rec)


def option_answers(answers: dict) -> dict[str, dict]:
    return {k[len("option:"):]: v for k, v in sorted(answers.items()) if k.startswith("option:")}


def scope_answers(answers: dict) -> dict[str, dict]:
    """{dotted name: record} with record["answer"] "used" or "unused"."""
    return {k[len("scope:"):]: v for k, v in sorted(answers.items())
            if k.startswith("scope:") and (v or {}).get("answer") in ("used", "unused")}


def scope_of(name: str, scope: dict[str, dict]) -> tuple[str, str, dict] | None:
    """(status, entry, record) of the most specific scope entry ``name`` falls under (``pkg.mod`` covers
    ``pkg.mod.Class.method`` and ``pkg.mod``, not ``pkg.module``), or None."""
    best = None
    for entry, rec in scope.items():
        if name == entry or name.startswith(entry + "."):
            if best is None or len(entry) > len(best[1]):
                best = (rec["answer"], entry, rec)
    return best


def unused(name: str, scope: dict[str, dict]) -> tuple[str, dict] | None:
    """(entry, record) when ``name`` is in unused scope, else None."""
    s = scope_of(name, scope) if name and scope else None
    return (s[1], s[2]) if s is not None and s[0] == "unused" else None


# ----------------------------------------------------------------------------- the value

def parse_value(raw: str, defaults: list[str]):
    """The answered value as a Python value (``ast.literal_eval``), "default" as the code default, yes/no as a bool
    when the default is a bool; a bare word stays a string. ``_UNKNOWN`` when "default" names no literal."""
    from .answers import yes_no
    text = str(raw).strip()
    if text.lower() == "default":
        if len(set(defaults)) != 1:
            return _UNKNOWN
        try:
            return ast.literal_eval(defaults[0])
        except (ValueError, SyntaxError):
            return _UNKNOWN
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        pass
    bools = []
    for d in defaults:
        try:
            bools.append(isinstance(ast.literal_eval(d), bool))
        except (ValueError, SyntaxError):
            bools.append(False)
    if any(bools) and yes_no(text) is not None:
        return yes_no(text)
    return text


# ----------------------------------------------------------------------------- the evaluator

def _stores(fn_node) -> dict[str, list]:
    """Name -> the statements binding it in this function (not nested ones); parameters are not included."""
    from .options import _own
    out: dict[str, list] = {}
    for n in _own(fn_node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.setdefault(n.id, []).append(n)
    return out


class _Eval:
    """Three-valued evaluation of a branch test with one option's tokens replaced by its value. ``clean`` stays
    True only while every token met is unambiguous (``ambiguity`` says why when not)."""

    def __init__(self, ctx: "_Option", fn, value):
        self.ctx, self.fn, self.value = ctx, fn, value
        self.stores = _stores(fn.node)
        self.ambiguity: list[str] = []
        self.hit = False

    def truth(self, node, depth: int = 0):
        """True / False / None (unknown)."""
        if depth > 12:
            return None
        if isinstance(node, ast.BoolOp):
            vals = [self.truth(v, depth + 1) for v in node.values]
            if isinstance(node.op, ast.And):
                return False if False in vals else True if all(v is True for v in vals) else None
            return True if True in vals else False if all(v is False for v in vals) else None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            v = self.truth(node.operand, depth + 1)
            return None if v is None else not v
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            a, b = self.val(node.left, depth + 1), self.val(node.comparators[0], depth + 1)
            if a is _UNKNOWN or b is _UNKNOWN:
                return None
            op = node.ops[0]
            try:
                if isinstance(op, ast.Is):
                    return a is b if b is None or a is None else None
                if isinstance(op, ast.IsNot):
                    return a is not b if b is None or a is None else None
                return {ast.Eq: lambda: a == b, ast.NotEq: lambda: a != b, ast.Lt: lambda: a < b,
                        ast.LtE: lambda: a <= b, ast.Gt: lambda: a > b, ast.GtE: lambda: a >= b,
                        ast.In: lambda: a in b, ast.NotIn: lambda: a not in b}[type(op)]()
            except (TypeError, KeyError):
                return None
        v = self.val(node, depth + 1)
        if v is _UNKNOWN:
            return None
        try:
            return bool(v)
        except Exception:                              # noqa: BLE001
            return None

    def val(self, node, depth: int = 0):
        if depth > 12:
            return _UNKNOWN
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            vals = [self.val(x, depth + 1) for x in node.elts]
            return _UNKNOWN if any(v is _UNKNOWN for v in vals) else tuple(vals)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            v = self.val(node.operand, depth + 1)
            return -v if isinstance(v, (int, float)) and not isinstance(v, bool) else _UNKNOWN
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            t = self.truth(node.operand, depth + 1)
            return _UNKNOWN if t is None else not t
        if isinstance(node, (ast.BoolOp, ast.Compare)):
            t = self.truth(node, depth + 1)
            return _UNKNOWN if t is None else t
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _CONVERT \
                and len(node.args) == 1 and not node.keywords:
            v = self.val(node.args[0], depth + 1)
            try:
                return _UNKNOWN if v is _UNKNOWN else _CONVERT[node.func.id](v)
            except (TypeError, ValueError):
                return _UNKNOWN
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.args and \
                not node.keywords and node.func.attr in self.ctx.getters:
            return self.token_attr(self.ctx.getters[node.func.attr])        # ``should_catch()``
        if isinstance(node, ast.Attribute):
            if node.attr in self.ctx.o.attrs:
                return self.token_attr(node.attr)
            from .options import _ARGS
            if node.attr in self.ctx.o.args_attrs and isinstance(node.value, ast.Name) and node.value.id in _ARGS:
                self.hit = True
                return self.value
            return _UNKNOWN
        if isinstance(node, ast.Name):
            return self.name(node.id, depth)
        return _UNKNOWN

    def token_attr(self, attr: str):
        self.hit = True
        how = self.ctx.attr_value(attr)
        if how is None:
            self.ambiguity.append(self.ctx.attr_why.get(attr, f"attribute {attr} is not only the option's value"))
            how = ("x", None)                                         # evaluated as if it were, marked ambiguous
        expr, param = how
        if expr == "x":
            return self.value
        sub = _Subst(param, self.value)
        return sub.val(expr)

    def name(self, nm: str, depth: int):
        o, q = self.ctx.o, self.fn.q
        token = nm in o.local.get(q, ()) or (nm in self.fn.params and nm in o.param_names) or \
            (nm in o.param_names and re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", nm) and nm not in self.fn.locals)
        if token:
            self.hit = True
            if nm in self.stores and nm in self.fn.params:
                self.ambiguity.append(f"{nm} is rebound in {self.fn.q}")
            return self.value
        binds = self.stores.get(nm) or []
        if nm in self.fn.params or len(binds) != 1:
            return _UNKNOWN
        st = next((n for n in ast.walk(self.fn.node) if isinstance(n, ast.Assign) and len(n.targets) == 1
                   and n.targets[0] is binds[0]), None)
        if st is None:
            return _UNKNOWN
        return self.val(st.value, depth + 1)


class _Subst:
    """Evaluate a stored transform (``not x``, ``bool(x)``, ``x``) with its one name replaced by the value."""

    def __init__(self, param, value):
        self.param, self.value = param, value

    def val(self, node):
        if isinstance(node, ast.Name) and node.id == self.param:
            return self.value
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            v = self.val(node.operand)
            return _UNKNOWN if v is _UNKNOWN else not v
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _CONVERT \
                and len(node.args) == 1 and not node.keywords:
            v = self.val(node.args[0])
            try:
                return _UNKNOWN if v is _UNKNOWN else _CONVERT[node.func.id](v)
            except (TypeError, ValueError):
                return _UNKNOWN
        if isinstance(node, ast.BoolOp):
            vals = [self.val(v) for v in node.values]
            if any(v is _UNKNOWN for v in vals):
                return _UNKNOWN
            out = vals[0]
            for v in vals[1:]:
                out = (out and v) if isinstance(node.op, ast.And) else (out or v)
            return out
        return _UNKNOWN


class _Option:
    """One answered option: its tokens (``options._Opt``), how each attribute token holds the value, its getters."""

    def __init__(self, x, o, raw: str, rec: dict):
        self.x, self.o, self.raw, self.rec = x, o, raw, rec
        self.e = x.e
        defaults = [d["default"] for d in o.defs]
        self.value = parse_value(raw, defaults)
        from .options import _distinctive
        self.why_ambiguous = []
        if not (_distinctive(o.name) or len(set(defaults)) == 1):
            self.why_ambiguous.append(f"{len(o.defs)} definitions of {o.name!r} with different defaults "
                                      f"({', '.join(sorted(set(defaults))[:4])}); the answer may mean one of them")
        self.attr_why: dict[str, str] = {}
        self._attr: dict[str, tuple | None] = {}
        self.getters: dict[str, str] = {}
        for q, fn in x.fns.items():
            b = fn.node.body
            b = b[1:] if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) else b
            if fn.self_name and len(b) == 1 and isinstance(b[0], ast.Return) and \
                    isinstance(b[0].value, ast.Attribute) and b[0].value.attr in o.attrs and \
                    isinstance(b[0].value.value, ast.Name) and b[0].value.value.id == fn.self_name and \
                    fn.node.name in o.attrs:
                self.getters[fn.node.name] = b[0].value.attr

    def attr_value(self, attr: str):
        """("x", None) when the attribute holds the option's value itself, (expr, param) for a stored transform,
        None when something else is assigned to an attribute of that name too (ambiguous)."""
        if attr in self._attr:
            return self._attr[attr]
        o, how, why = self.o, set(), ""
        config = {d["entry"].rsplit(".", 1)[-1] for d in o.defs if d["kind"] == "config"}
        for q, fn, n, val in _attr_assigns(self.x).get(attr, ()):
            params = [p for p in o.local.get(q, ()) if val is not None and
                      any(isinstance(m, ast.Name) and m.id == p for m in ast.walk(val))]
            from .options import _carries, _literal
            if len(params) == 1 and isinstance(val, ast.Name):
                how.add(("x", None))                       # ``self._enqueue = enqueue``
            elif len(params) == 1 and _carries(val, params[0]):
                how.add((ast.dump(val), params[0]))
                self._expr = getattr(self, "_expr", {})
                self._expr[(ast.dump(val), params[0])] = val
            elif attr in config and val is not None and _literal(val):
                how.add(("x", None))                       # a settings attribute's literal default
            else:
                why = (f"attribute {attr} is also assigned "
                       f"`{ast.unparse(n)[:60]}` in {q} ({fn.f.rel}:{n.lineno})")
        if attr == o.name or attr in config:
            how.add(("x", None))
        if why or len(how) > 1:
            self.attr_why[attr] = why or f"attribute {attr} is stored from the option in {len(how)} different ways"
            self._attr[attr] = None
        elif not how:
            self._attr[attr] = ("x", None)                         # a token by name only (``params.task_limit``)
        else:
            h = next(iter(how))
            self._attr[attr] = h if h[0] == "x" else (self._expr[h], h[1])
        return self._attr[attr]


def _attr_assigns(x) -> dict[str, list]:
    """attribute name -> every (function, fn, statement, value) assigning ``<obj>.<name>`` in the package's functions,
    in the order ``attr_value`` used to walk them; built once per extractor (an unlisted-default answer evaluates every
    option)."""
    idx = getattr(x, "_attr_assign_index", None)
    if idx is not None:
        return idx
    idx = {}
    for q, fn in x.fns.items():
        for n in ast.walk(fn.node):
            tgts, val = [], None
            if isinstance(n, ast.Assign):
                tgts, val = n.targets, n.value
            elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.value is not None:
                tgts, val = [n.target], (None if isinstance(n, ast.AugAssign) else n.value)
            for t in tgts:
                if isinstance(t, ast.Attribute):
                    idx.setdefault(t.attr, []).append((q, fn, n, val))
    x._attr_assign_index = idx
    return idx


def _ends(body) -> bool:
    return bool(body) and isinstance(body[-1], (ast.Return, ast.Raise))


def _span(stmts) -> tuple[int, int] | None:
    if not stmts:
        return None
    return stmts[0].lineno, max(getattr(s, "end_lineno", s.lineno) or s.lineno for s in stmts)


def _siblings_after(fn_node, node) -> list:
    """The statements after ``node`` in the block that holds it (inside ``fn_node``, not nested functions)."""
    stack = [fn_node]
    while stack:
        n = stack.pop()
        for field in ("body", "orelse", "finalbody", "handlers"):
            block = getattr(n, field, None)
            if not isinstance(block, list):
                continue
            for i, st in enumerate(block):
                if st is node:
                    return block[i + 1:]
                if not isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    stack.append(st)
    return []


def _regions(facts, opts: dict[str, dict], scope: dict | None = None,
             unlisted: dict | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """(inactive, ambiguous, read): the code regions answered option values exclude (module docstring). With
    ``unlisted`` (the answers file's ``options: {_unlisted: default}`` record), every other option is evaluated at its
    code default where that is unambiguous; ``read`` then ends with a ``{"unlisted": ...}`` summary."""
    from .options import _Extractor, _own
    x = _Extractor(facts)
    x.keywords()
    x.cli_and_env()
    x.settings_classes()
    x.getters()
    x.guards()
    inactive, ambiguous, read = [], [], []
    for name, rec in opts.items():
        o = x.opts.get(name)
        raw = str(rec.get("answer"))
        if o is None or not o.defs:
            read.append({"option": name, "value": raw, "by": _by(rec), "guards": 0,
                         "note": "no option of this name guards a branch in the package"})
            continue
        opt = _Option(x, o, raw, rec)
        n_regions = 0
        for g in o.guards:
            if g["kind"] != "branch":
                continue
            fn = x.fns.get(g["function"])
            lo, hi = g["lines"]
            node = next((n for n in _own(fn.node) if isinstance(n, (ast.If, ast.While)) and n.lineno == lo
                         and (n.end_lineno or lo) == hi), None) if fn is not None else None
            if node is None:
                continue
            if opt.value is _UNKNOWN:
                ambiguous.append({"option": name, "value": raw, "by": _by(rec), "function": fn.q, "file": fn.f.rel,
                                  "at": g["at"], "test": g["test"], "lines": [lo, hi],
                                  "why": "the answer 'default' names no literal code default"})
                continue
            ev = _Eval(opt, fn, opt.value)
            t = ev.truth(node.test)
            if t is None or not ev.hit:
                continue
            spans = []
            if isinstance(node, ast.While):
                if t is False:
                    spans.append(("while body", _span(node.body)))
            else:
                if t is False:
                    spans.append(("if body", _span(node.body)))
                    if _ends(node.orelse):
                        spans.append(("after the if (its else part always leaves)", _span(_siblings_after(fn.node, node))))
                else:
                    if node.orelse:
                        spans.append(("else part", _span(node.orelse)))
                    if _ends(node.body):
                        spans.append(("after the if (its body always leaves)", _span(_siblings_after(fn.node, node))))
            why_amb = opt.why_ambiguous + ev.ambiguity
            for part, sp in spans:
                if sp is None:
                    continue
                r = {"option": name, "value": raw, "by": _by(rec), "function": fn.q, "file": fn.f.rel,
                     "lines": [sp[0], sp[1]], "test": g["test"], "at": g["at"], "kind": part,
                     "evaluates": t}
                if why_amb:
                    ambiguous.append({**r, "why": "; ".join(dict.fromkeys(why_amb))})
                else:
                    r["why"] = (f"`{g['test']}` is {t} with {name} = {raw} ({_by(rec)}): the {part} "
                                f"({fn.f.rel}:{sp[0]}-{sp[1]}) does not run")
                    inactive.append(r)
                    n_regions += 1
        read.append({"option": name, "value": raw, "by": _by(rec), "guards": len(o.guards), "inactive": n_regions})
    if unlisted is not None:
        inactive += _unlisted_regions(x, opts, unlisted, read)
    inactive += _dead_callees(facts, x, inactive, scope)
    return inactive, ambiguous, read


def _unlisted_regions(x, opts: dict, rec: dict, read: list) -> list[dict]:
    """The regions options nobody named exclude at their code defaults (``options: {_unlisted: default}``): only an
    unambiguous default and an unambiguous guard act; everything else stays unanswered (module docstring)."""
    from .answers import unlisted_by
    from .options import _own
    by = unlisted_by(rec)
    out, acted, ambiguous_left, not_setting, considered = [], [], [], [], 0
    undecided: dict[str, dict] = {}
    for name, o in sorted(x.opts.items()):
        if name in opts or not o.defs or not any(g["kind"] == "branch" for g in o.guards):
            continue
        considered += 1
        why_not = _not_a_setting(x, o)
        if why_not:
            not_setting.append({"option": name, "why": why_not})
            continue
        opt = _Option(x, o, "default", rec)
        defaults = sorted({d["default"] for d in o.defs})
        if opt.value is _UNKNOWN or len(defaults) != 1:
            ambiguous_left.append(name)
            continue
        n_regions = 0
        for g in o.guards:
            if g["kind"] != "branch":
                continue
            fn = x.fns.get(g["function"])
            lo, hi = g["lines"]
            node = next((n for n in _own(fn.node) if isinstance(n, (ast.If, ast.While)) and n.lineno == lo
                         and (n.end_lineno or lo) == hi), None) if fn is not None else None
            ev = _Eval(opt, fn, opt.value) if fn is not None else None
            t = ev.truth(node.test) if node is not None else None
            if node is None or t is None or not ev.hit or ev.ambiguity:
                # a predicate's return, an IfExp, or a test another operand decides: no region, but
                # the answered value is recorded with the guard, for the spec author (skeleton_notes)
                if fn is not None and not (ev is not None and ev.ambiguity):
                    u = undecided.setdefault(name, {"option": name, "code_default": defaults[0], "by": by,
                                                    "guards": []})
                    u["guards"].append({"function": fn.q, "at": g["at"], "test": g["test"]})
                continue
            spans = []
            if isinstance(node, ast.While):
                if t is False:
                    spans.append(("while body", _span(node.body)))
            elif t is False:
                spans.append(("if body", _span(node.body)))
                if _ends(node.orelse):
                    spans.append(("after the if (its else part always leaves)", _span(_siblings_after(fn.node, node))))
            else:
                if node.orelse:
                    spans.append(("else part", _span(node.orelse)))
                if _ends(node.body):
                    spans.append(("after the if (its body always leaves)", _span(_siblings_after(fn.node, node))))
            for part, sp in spans:
                if sp is None:
                    continue
                out.append({"option": name, "value": "default", "by": by, "function": fn.q, "file": fn.f.rel,
                            "lines": [sp[0], sp[1]], "test": g["test"], "at": g["at"], "kind": part, "evaluates": t,
                            "unlisted": True,
                            "why": (f"`{g['test']}` is {t} with {name} = default ({defaults[0]}, its code default; "
                                    f"{by}): the {part} ({fn.f.rel}:{sp[0]}-{sp[1]}) does not run")})
                n_regions += 1
        if n_regions:
            acted.append(name)
            read.append({"option": name, "value": "default", "by": by, "guards": len(o.guards),
                         "inactive": n_regions, "unlisted": True, "code_default": defaults[0]})
    read.append({"unlisted": {"answer": "default", "by": by, "options_considered": considered, "acted_on": acted,
                              "undecided": [undecided[k] for k in sorted(undecided)],
                              "ambiguous_not_answered": ambiguous_left, "not_settings": not_setting}})
    return out


_SETTING_KINDS = {"config", "env", "cli"}


def _not_a_setting(x, o) -> str | None:
    """Why an option is not read at its code default when nobody named it (``_unlisted: default``), or None.

    - a keyword default (``kind: keyword``) holds only when no caller passes the argument, and the package's own
      callers pass many of them (``dispatcher.__init__(self, sock, map)``): never evaluated implicitly;
    - an attribute token written anywhere but from the option's own value, or in the constructor of the settings
      class that defines it, is runtime state (``self.closing = True`` in a method), not a setting;
    - a module constant rebound in a function (``global X``) likewise."""
    kinds = {d["kind"] for d in o.defs}
    if not kinds <= _SETTING_KINDS:
        return (f"defined as {', '.join(sorted(kinds - _SETTING_KINDS))}: a keyword default holds only when no "
                f"caller passes it")
    owners = tuple(d["entry"].rsplit(".", 1)[0] + "." for d in o.defs if d["kind"] == "config" and "." in d["entry"])
    from .options import _carries
    for attr in sorted(o.attrs):
        for q, fn, n, val in _attr_assigns(x).get(attr, ()):
            if owners and q.startswith(owners) and q.rsplit(".", 1)[-1] in ("__init__", "__post_init__") and \
                    q.rsplit(".", 1)[0] + "." in owners:
                continue                               # the settings class's constructor setting its own defaults
            params = [p for p in o.local.get(q, ()) if val is not None and
                      any(isinstance(m, ast.Name) and m.id == p for m in ast.walk(val))]
            if len(params) == 1 and (isinstance(val, ast.Name) or _carries(val, params[0])):
                continue                               # stored from the option's own value
            return f"attribute {attr} is written in {q} ({fn.f.rel}:{n.lineno}): runtime state, not a setting"
    for q, fn in x.fns.items():
        for n in ast.walk(fn.node):
            if isinstance(n, ast.Global) and o.name in n.names:
                return f"{o.name} is rebound in {q} (global): not only its code default"
    return None


def _dead_callees(facts, x, inactive: list[dict], scope: dict | None = None) -> list[dict]:
    """Private functions and unexported classes every use of whose name sits in an inactive region (module
    docstring), to a fixpoint of three rounds."""
    out: list[dict] = []
    if not inactive:
        return out
    from .usage import _exported
    classes = {}
    for cq, c in x.e.classes.items():
        if x._package(c.f) and not _exported(x.e, cq) and not ((scope_of(cq, scope or {}) or ("",))[0] == "used"):
            classes.setdefault(cq.rsplit(".", 1)[-1], []).append((cq, c))
    classes = {k: v[0] for k, v in classes.items() if len(v) == 1}       # a short name two classes share: neither
    private = {fn.node.name for fn in x.fns.values() if fn.node.name.startswith("_")
               and not fn.node.name.startswith("__")} | set(classes)
    uses_of: dict[str, list[tuple[str, int]]] = {}         # a private function's name -> every line naming it
    ident = re.compile(r"[A-Za-z_]\w*")
    importing = re.compile(r"^\s*(from\s+\S+\s+)?import\s")       # an import names, never constructs or calls
    for f in x.e.files.values():
        if x._package(f):
            for i, ln in enumerate(f.source.splitlines(), 1):
                if importing.match(ln):
                    continue
                for nm in set(ident.findall(ln)) & private:
                    uses_of.setdefault(nm, []).append((f.rel, i))
    regions = list(inactive)
    for _ in range(3):
        cover: dict[str, list[tuple[int, int, dict]]] = {}
        for r in regions + out:
            cover.setdefault(r["file"], []).append((r["lines"][0], r["lines"][1], r))
        new = []
        for q, fn in sorted(x.fns.items()):
            nm = fn.node.name
            if not nm.startswith("_") or nm.startswith("__") or any(o["function"] == q and o["kind"] == "callee"
                                                                    for o in out):
                continue
            uses, via, ok = 0, None, True
            for rel, i in uses_of.get(nm, ()):
                if rel == fn.f.rel and i == fn.node.lineno:
                    continue
                uses += 1
                hit = next((r for lo, hi, r in cover.get(rel, ()) if lo <= i <= hi), None)
                if hit is None:
                    ok = False
                    break
                via = via or hit
            if ok and uses and via is not None:
                new.append({"option": via["option"], "value": via["value"], "by": via["by"], "function": q,
                            "file": fn.f.rel, "lines": [fn.first_line, fn.node.end_lineno or fn.node.lineno],
                            "test": via["test"], "at": via["at"], "kind": "callee", "evaluates": via["evaluates"],
                            "why": f"{q} is used only inside code inactive under {via['option']} = {via['value']} "
                                   f"({via['by']}; {via['file']}:{via['lines'][0]}-{via['lines'][1]})"})
        for nm, (cq, c) in sorted(classes.items()):
            if any(o["function"] == cq for o in out):
                continue
            lo, hi = c.node.lineno, c.node.end_lineno or c.node.lineno
            uses, via, ok = 0, None, True
            for rel, i in uses_of.get(nm, ()):
                if rel == c.f.rel and lo <= i <= hi:
                    continue                                  # the class's own body naming itself
                uses += 1
                hit = next((r for a, b, r in cover.get(rel, ()) if a <= i <= b), None)
                if hit is None:
                    ok = False
                    break
                via = via or hit
            if ok and uses and via is not None:
                new.append({"option": via["option"], "value": via["value"], "by": via["by"], "function": cq,
                            "file": c.f.rel, "lines": [min([d.lineno for d in c.node.decorator_list] + [lo]), hi],
                            "test": via["test"], "at": via["at"], "kind": "class", "evaluates": via["evaluates"],
                            "why": f"{cq} is constructed only inside code inactive under {via['option']} = "
                                   f"{via['value']} ({via['by']}; {via['file']}:{via['lines'][0]}-{via['lines'][1]}): "
                                   f"no instance exists, so its methods do not run"})
        if not new:
            break
        out += new
    return out


# ----------------------------------------------------------------------------- scope reaching shared code

_CLASS_HEADER = re.compile(r"^\s*class\s+\w+\s*\(")


def _line_owner(x, f, line: int) -> str:
    """The innermost class or function of ``f`` holding ``line`` (its dotted name), or the file's module."""
    best = None
    for q, c in x.e.classes.items():
        if c.f is f:
            lo, hi = c.node.lineno, c.node.end_lineno or c.node.lineno
            if lo <= line <= hi and (best is None or hi - lo < best[0]):
                best = (hi - lo, q)
    for q, fn in x.fns.items():
        if fn.f is f and "#" not in q:
            lo, hi = fn.first_line, fn.node.end_lineno or fn.node.lineno
            if lo <= line <= hi and (best is None or hi - lo < best[0]):
                best = (hi - lo, q)
    return best[1] if best else f.dotted


def _scope_dead(facts, scope: dict) -> list[dict]:
    """Code a ``scope:`` answer rules out (a private ``_SpawnerBase`` of unused subclasses, unused transports)
    although no entry names it. Each record: ``function`` (a function or class), ``file``, ``lines``, ``kind``
    ("base-class" | "base-method" | "callee"), ``entries`` (the scope entries it rests on) and ``why``.

    - **A private base used only through its subclasses** (its short name appears, outside its own body and import
      lines, only in ``class X(...)`` headers): when the answers place some subclass in scope (used or unused), the
      base runs only as part of its subclasses that are not in unused scope (*live*). With none live, the whole class
      is ruled out ("base-class"). Otherwise each of its methods that no live subclass dispatches to (``lookup``),
      and that no ``super().m`` / ``Base.m`` call names, is ruled out ("base-method"): proposals on the base's state
      keep the used subclass's reachable methods only.
    - **A private function used only from code in unused scope** (every line naming it, outside import lines and
      any ``def`` of that name, lies in unused scope or in code ruled out above): "callee", to a fixpoint of three
      rounds. A public function never is: a user may call it.

    Only with some ``unused`` entry. Records the module docstring's ``scope.dead``; ``dead_reason`` /
    ``scope_reason`` read them, so candidates, proposals, the skeleton header, confirm and the census follow."""
    if not any(v["answer"] == "unused" for v in scope.values()):
        return []
    from .options import _Extractor
    x = _Extractor(facts)
    e = x.e
    out: list[dict] = []
    ident = re.compile(r"[A-Za-z_]\w*")
    importing = re.compile(r"^\s*(from\s+\S+\s+)?import\s")
    defining = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)")
    files = [f for f in e.files.values() if x._package(f)]
    lines_of = {f.rel: f.source.splitlines() for f in files}
    shorts: dict[str, list[tuple[str, int]]] = {}
    for f in files:
        for i, ln in enumerate(lines_of[f.rel], 1):
            if importing.match(ln):
                continue
            names = set(ident.findall(ln))
            d = defining.match(ln)
            if d:
                names.discard(d.group(1))         # a definition of that name is no use of another
            for nm in names:
                if nm.startswith("_") and not nm.startswith("__"):
                    shorts.setdefault(nm, []).append((f.rel, i))

    def entries_of(names) -> list[str]:
        return sorted({s[1] for n in names for s in [scope_of(n, scope)] if s is not None})

    def live(d: str) -> bool:
        return not unused(d, scope) and not any(o["kind"] == "base-class" and o["function"] == d for o in out)
    # private bases used only as bases
    by_short: dict[str, list[str]] = {}
    for cq in e.classes:
        by_short.setdefault(cq.rsplit(".", 1)[-1], []).append(cq)
    for cq in sorted(e.classes, key=lambda q: (-len(e.mro(q)), q)):       # deepest first: a base of a base later
        c = e.classes[cq]
        short = cq.rsplit(".", 1)[-1]
        if not x._package(c.f) or not short.startswith("_") or short.startswith("__") or len(by_short[short]) > 1:
            continue
        if unused(cq, scope):
            continue
        lo, hi = c.node.lineno, c.node.end_lineno or c.node.lineno
        uses = [(rel, i) for rel, i in shorts.get(short, ()) if not (rel == c.f.rel and lo <= i <= hi)]
        if not uses or not all(_CLASS_HEADER.match(lines_of[rel][i - 1]) for rel, i in uses):
            continue                              # constructed, called or passed somewhere: not a base only
        subs = sorted(e.subclasses(cq))
        if not subs or not any(scope_of(d, scope) for d in subs):
            continue                              # no answer about its subclasses
        alive = [d for d in subs if live(d)]
        ents = entries_of(subs)
        how = ", ".join(f"{d} ({'unused' if unused(d, scope) else 'in use'})" for d in subs)
        if not alive:
            out.append({"function": cq, "file": c.f.rel, "lines": [min([d.lineno for d in c.node.decorator_list]
                                                                         + [lo]), hi],
                        "kind": "base-class", "entries": ents,
                        "why": f"{cq} is used only as the base of {how}: every subclass is in unused scope "
                               f"({', '.join(ents)}), so its code does not run"})
            continue
        named = set()                             # super().m / Base.m calls name a base method explicitly
        for fn in x.fns.values():
            for n in ast.walk(fn.node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and (
                        (isinstance(n.func.value, ast.Call) and getattr(n.func.value.func, "id", "") == "super")
                        or (isinstance(n.func.value, ast.Name) and n.func.value.id == short)):
                    named.add(n.func.attr)
        for name, q in sorted(c.methods.items()):
            fn = e.fns.get(q)
            if fn is None or name in named or any(e.lookup(d, name) == q for d in alive):
                continue
            out.append({"function": q, "file": fn.f.rel, "lines": [fn.first_line, fn.node.end_lineno or fn.node.lineno],
                        "kind": "base-method", "entries": ents,
                        "why": f"{q} runs only on objects of {cq}'s subclasses ({how}), and every one not in "
                               f"unused scope ({', '.join(alive)}) overrides it"})
    # private functions used only from unused code
    by_rel = {f.rel: f for f in files}

    def covered(rel: str, i: int) -> list[str] | None:
        for o in out:
            if o["file"] == rel and o["lines"][0] <= i <= o["lines"][1]:
                return o["entries"]
        u = unused(_line_owner(x, by_rel[rel], i), scope)
        return [u[0]] if u else None
    for _ in range(3):
        new = []
        for q, fn in sorted(x.fns.items()):
            nm = fn.node.name
            if not nm.startswith("_") or nm.startswith("__") or "#" in q or unused(q, scope) \
                    or any(o["function"] == q for o in out) or (fn.cls and not live(fn.cls) and unused(fn.cls, scope)):
                continue
            lo, hi = fn.first_line, fn.node.end_lineno or fn.node.lineno
            if any(o["file"] == fn.f.rel and o["lines"][0] <= lo and hi <= o["lines"][1] for o in out):
                continue                          # inside code already ruled out
            uses = [(rel, i) for rel, i in shorts.get(nm, ()) if not (rel == fn.f.rel and i == fn.node.lineno)]
            ents: list[str] = []
            ok = bool(uses)
            for rel, i in uses:
                hit = covered(rel, i)
                if hit is None:
                    ok = False
                    break
                ents += hit
            if ok:
                ents = sorted(set(ents))
                new.append({"function": q, "file": fn.f.rel, "lines": [lo, hi], "kind": "callee", "entries": ents,
                            "why": f"{q} is used only from code in unused scope ({', '.join(ents)}) or ruled out by "
                                   f"it"})
        if not new:
            break
        out += new
    by = {k: _by(v) for k, v in scope.items()}
    for o in out:
        o["by"] = "; ".join(dict.fromkeys(by[k] for k in o["entries"] if k in by))
        o["why"] += f" ({o['by']})"
    return out


# ----------------------------------------------------------------------------- the facts' record

def dead_reason(dep: dict, function: str | None, file: str | None, line: int | None) -> str | None:
    """Why code at ``function`` / ``file``:``line`` does not run under the deployment answers, or None."""
    if not dep:
        return None
    r = scope_reason(dep, function, file, line)
    if r:
        return r
    if file and line is not None:
        for r in dep.get("inactive") or ():
            if r["file"] == file and r["lines"][0] <= line <= r["lines"][1]:
                return r["why"]
    return None


def scope_reason(dep: dict, function: str | None, file: str | None, line: int | None,
                 module: str | None = None) -> str | None:
    """The scope part of ``dead_reason``: why code at ``function`` / ``file``:``line`` (or in ``module``, a dotted
    module) is in unused scope or ruled out by it (``scope.dead``), or None. Option regions are not read."""
    if not dep:
        return None
    sc = _scope_map(dep)
    if module and sc:
        u = unused(module, sc)
        if u is not None:
            return f"{module} is in unused scope {u[0]} ({_by(u[1])})"
    if function and sc:
        u = unused(function, sc)
        if u is not None:
            return f"{function} is in unused scope {u[0]} ({_by(u[1])})"
    dead = (dep.get("scope") or {}).get("dead") or ()
    if function:
        for r in dead:
            if r["function"] == function or (r["kind"] == "base-class" and function.startswith(r["function"] + ".")):
                return r["why"]
    if file and line is not None:
        for r in dead:
            if r["file"] == file and r["lines"][0] <= line <= r["lines"][1]:
                return r["why"]
    return None


def ambiguous_at(dep: dict, file: str | None, line: int | None) -> dict | None:
    for r in (dep or {}).get("ambiguous") or ():
        if file and line is not None and r["file"] == file and r["lines"][0] <= line <= r["lines"][1]:
            return r
    return None


def _scope_map(dep: dict) -> dict[str, dict]:
    sc = dep.get("scope") or {}
    return {e["entry"]: {"answer": e["status"], "elicitation": e["elicitation"]} for e in sc.get("entries", ())}


def _pairs(c) -> list:
    return [p for p in list(c.pairs) + list(getattr(c, "caller_pairs", []) or []) if len(p) == 2]


def _candidate_effect(dep: dict, c) -> dict | None:
    sc = _scope_map(dep)
    u = unused(c.state, sc) if sc else None
    pairs = _pairs(c)
    if u is not None:
        return {"pairs": len(pairs), "inactive_pairs": len(pairs), "why": [f"{c.state} is in unused scope {u[0]} "
                                                                           f"({_by(u[1])})"]}
    owner = next((r for r in (dep.get("scope") or {}).get("dead") or ()
                  if r["kind"] == "base-class" and c.state.startswith(r["function"] + ".")), None)
    if owner is not None:
        return {"pairs": len(pairs), "inactive_pairs": len(pairs), "why": [owner["why"]]}
    dead, why = 0, []
    for a, b in pairs:
        r = dead_reason(dep, a.function, a.file, a.line) or dead_reason(dep, b.function, b.file, b.line)
        if r:
            dead += 1
            if r not in why:
                why.append(r)
    if not dead:
        return None
    if dead >= len(pairs) and _live_pair(dep, c):
        # the pairs are a sample: a live conflicting pair among the item's accesses keeps the candidate (demoted)
        dead = len(pairs) - 1
        why.append("a conflicting pair among its accesses needs none of that code (the pairs listed are a sample)")
    return {"pairs": len(pairs), "inactive_pairs": dead, "why": why[:4]}


def _live_pair(dep: dict, c) -> bool:
    """Two of the candidate's accesses (``Candidate.accesses``, a sample too) that run under the answers, one a write,
    in two contexts (both the caller's for a caller-only candidate) and with no lock in common."""
    live = [a for a in getattr(c, "accesses", None) or () if not dead_reason(dep, a.function, a.file, a.line)]
    caller_only = c.kind != "cross-context"
    for i, x in enumerate(live):
        for y in live[i:]:
            if "write" not in (x.rw, y.rw) or (x is y and not caller_only):
                continue
            if set(x.locks) & set(y.locks):
                continue
            if (x.context != y.context) or (caller_only and x.context == y.context == "caller"):
                return True
    return False


def deployment_record(facts, answers: dict, unlisted: dict | None = None) -> dict:
    """``ConcurrencyFacts.deployment`` (module docstring); {} when no option or scope answer exists and the answers
    file does not say ``options: {_unlisted: default}`` (``unlisted``)."""
    opts, scope = option_answers(answers), scope_answers(answers)
    if not opts and not scope and unlisted is None:
        return {}
    dep: dict = {"answers": [{"subject": k, "answer": v.get("answer"), "by": _by(v)} for k, v in sorted(answers.items())
                             if k.startswith(("option:", "scope:"))]}
    if unlisted is not None:
        from .answers import UNLISTED
        dep["answers"].append({"subject": f"option:{UNLISTED}", "answer": "default", "by": _by(unlisted)})
    if scope:
        eng = facts._engine
        names = set(eng.e.fns) | set(eng.e.classes) | {f.dotted for f in eng.e.files.values()}
        dep["scope"] = {
            # the provenance fields the "answered by" label needs, no timestamp: the facts stay deterministic
            "entries": [{"entry": k, "status": v["answer"], "by": _by(v),
                         "elicitation": {f: (v.get("elicitation") or {}).get(f) for f in ("action", "via", "client",
                                                                                           "request_id")}}
                        for k, v in sorted(scope.items())],
            "unmatched": sorted(k for k in scope if not any(n == k or n.startswith(k + ".") for n in names)),
            "functions_unused": sum(1 for q in eng.e.fns if unused(q, scope))}
        dead = _scope_dead(facts, scope)
        if dead:
            dep["scope"]["dead"] = dead
    if opts or unlisted is not None:
        inactive, ambiguous, read = _regions(facts, opts, scope, unlisted)
        if unlisted is not None:
            dep["options_unlisted"] = read.pop()["unlisted"]
        dep.update(options=read, inactive=inactive, ambiguous=ambiguous)
    if scope:
        removed = [q for q in facts.questions if re.fullmatch(r"Q\d+", q.id) and unused(q.about, scope)]
        dep["scope"]["questions_removed"] = [{"id": q.id, "about": q.about,
                                              "why": f"{q.about} is in unused scope {unused(q.about, scope)[0]}"}
                                             for q in removed]
        facts.questions = [q for q in facts.questions if q not in removed]
    cands = {}
    for c in facts.candidates:
        eff = _candidate_effect(dep, c)
        if eff is not None:
            cands[c.state] = eff
    loops = {}
    for c in getattr(facts, "loop_candidates", None) or []:
        eff = _candidate_effect(dep, c)
        if eff is not None:
            loops[c.state] = eff
    dep["candidates"], dep["loop_candidates"] = cands, loops
    return dep


def apply_deployment(facts, root) -> None:
    """Set ``facts.deployment`` from the person's option and scope answers (none: nothing changes), and the loop
    threads (``_Analysis._apply_loop_threads``: who runs an object's loop) under ``loop_threads``."""
    from .answers import facts_answers, unlisted_default
    loops = list(getattr(getattr(facts, "_engine", None), "loop_thread_record", None) or [])
    answers = {k: v for k, v in facts_answers(root).items() if k.startswith(("option:", "scope:"))}
    unlisted = unlisted_default(root) if root is not None else None
    if not answers and unlisted is None:
        if loops:
            facts.deployment = {"answers": [], "loop_threads": loops}
        return
    facts.deployment = deployment_record(facts, answers, unlisted)
    if loops:
        facts.deployment["loop_threads"] = loops


def step_check(dep: dict, func: str | None, file: str | None, line: int | None) -> tuple[str, str, dict] | None:
    """For a confirmation step at ``func``/``file``:``line``: ("refuted", why, detail) when the code there does not
    run under the answers; ("uncertain", why, detail) when it sits in an ambiguous region; None otherwise."""
    why = dead_reason(dep, func, file, line)
    if why:
        sc = _scope_map(dep)
        u = unused(func, sc) if func and sc else None
        sd = next((r for r in (dep.get("scope") or {}).get("dead") or () if r["why"] == why), None)
        return "refuted", why, ({"scope": u[0]} if u else {"scope": ", ".join(sd["entries"]), "derived": sd["kind"]}
                                if sd is not None else {"option": next(
                                    r["option"] for r in dep.get("inactive") or () if r["why"] == why)})
    amb = ambiguous_at(dep, file, line)
    if amb is not None:
        return "uncertain", (f"the step at {file}:{line} is in the {amb.get('kind', 'branch')} of `{amb['test']}` "
                             f"({amb['at']}), which {amb['option']} = {amb['value']} ({amb['by']}) would exclude, but "
                             f"the guard's evaluation is ambiguous: {amb['why']}"), \
            {"option": amb["option"], "ambiguous": True}
    return None


def skeleton_notes(dep: dict, chosen: list[str]) -> list[str]:
    """Header lines for a per-slice skeleton: listed functions in unused scope, and inactive regions inside them."""
    if not dep:
        return []
    out = []
    sc = _scope_map(dep)
    for q in chosen:
        u = unused(q, sc) if sc else None
        if u is not None:
            out.append(f"{q} is in unused scope {u[0]} ({_by(u[1])}): its steps do not run in this deployment")
            continue
        sd = next((r for r in (dep.get("scope") or {}).get("dead") or ()
                   if r["function"] == q or (r["kind"] == "base-class" and q.startswith(r["function"] + "."))), None)
        if sd is not None:
            out.append(f"{q} does not run in this deployment: {sd['why']}")
            continue
        for r in dep.get("inactive") or ():
            if r["function"] == q or (r["kind"] == "class" and q.startswith(r["function"] + ".")):
                what = f"{q} {r['file']}:{r['lines'][0]}-{r['lines'][1]} ({r['kind']})" if r["function"] == q else \
                    f"{q} (in class {r['function']}, {r['file']}:{r['lines'][0]}-{r['lines'][1]}, never constructed)"
                out.append(f"{what} does not run under {r['option']} = {r['value']} ({r['by']}): `{r['test']}`")
        for r in dep.get("ambiguous") or ():
            if r["function"] == q:
                out.append(f"{q} {r['file']}:{r['lines'][0]}-{r['lines'][1]} may not run under {r['option']} = "
                           f"{r['value']} ({r['by']}), ambiguous: {r['why']}")
        for row in dep.get("loop_threads") or ():
            if row.get("library_contexts") and q in (row.get("loop_methods") or ()):
                out.append(f"{q} runs on " + (f"the application's own thread ({row['replaced_by']}), not on "
                                              f"{', '.join(row['library_contexts'])}" if row["replaced_by"] else
                                              "the caller's thread (the caller context), not on "
                                              f"{', '.join(row['library_contexts'])}")
                           + f": {row['by']}")
        for u in (dep.get("options_unlisted") or {}).get("undecided") or ():
            for g in u["guards"]:
                if g["function"] == q:
                    out.append(f"{q} reads {u['option']} = default ({u['code_default']}, {u['by']}) in `{g['test']}` "
                               f"({g['at']}): not decided statically; model it at that value")
    return list(dict.fromkeys(out))
