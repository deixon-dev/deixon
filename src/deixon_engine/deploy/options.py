"""F1, the options checklist: behaviour-changing options of the code, with their code defaults and what they guard.

Many claims about concurrent code rest on an option the person sets or leaves at its default
(``NS_AUTOCLEAN``, ``--journal``, ``enable_cleanup_closed``, ``channel_request_lookahead``, ``enqueue``/``catch``,
``task_limit`` ...), which spec authors otherwise write into cfg constants by hand. This module lists them, read statically (nothing is imported or run), so the first look can ask once:
"which of these do you set to non-default values?".

**What counts as an option** (each with its code default and ``file:line``):

- **keyword**: a parameter with a default of a public function or method (``__init__`` included) of a public class or
  module (no ``_`` part, no test/example/docs part);
- **cli**: an ``argparse`` ``add_argument("--flag", ...)`` (its ``dest``) or a ``click.option("--flag")``;
- **env**: ``os.environ.get("NAME", d)``, ``os.getenv("NAME", d)``, ``os.environ["NAME"]``, or a project helper
  called with an upper-case name first (``env("LOGURU_ENQUEUE", bool, False)``); bound to a module constant, the
  constant is the option's token;
- **config**: a module-level upper-case constant bound to a literal, and an attribute given a literal default in a
  settings class (a class named ``*Config*``, ``*Settings*``, ``*Adjustments*``, ``*Options*``: class-body literals,
  dataclass fields, ``self.X = <literal>`` in its methods).

**What it guards.** An option counts only when a branch test reads it: an ``if``/``while``/``assert`` test or a
conditional expression in a project function. It is read through its *tokens*:

- an attribute named as the option or as an attribute it is stored into (``self._cleanup_closed_disabled = not
  enable_cleanup_closed``);
- in the defining function, its own name; in other functions, a parameter of the same name (``task_limit`` handed on
  to ``worker_get_next_task``), and a constructor keyword of a project class it is passed to (``Handler(enqueue=
  enqueue)``: that ``__init__``'s parameter and what it stores);
- a local bound from an expression reading a token (``handler_cancellation = self._manager.handler_cancellation``).

Name matching over-approximates on purpose: a guard is evidence, not proof. But a keyword-only option is *listed*
only on a guard that reads it where it is configured: a flag, environment variable or
settings constant lists on any guard; a keyword lists only when some guard reads it in a defining constructor
(``__init__``, or an ``init`` method: a common constructor idiom), through a same-name call chain into another
function, as its own object's stored attribute (``self.X`` in a defining class, outside the defining functions),
or by a distinctive name (a name specific enough to match by name alone, including a ``getattr`` literal). A
guard that only matches another object's attribute (``response.headers``), another function's same-named
parameter, or a per-call parameter tested where it is defined (``close(sock=None)`` with ``if sock is None``)
does not list the option, and neither does a guard in a pure observer (``__eq__``, ``__repr__`` and friends):
those stay in the option's guards as evidence when a precise guard lists it.

**Reach** (``reach``): the concurrency facts' race-candidate items accessed inside a guarded block (the ``if`` /
``while`` statement's lines) or by a project function called there (one level), and the guarded functions. An option
with reach guards modelled code; the F1 question lists those first.
"""

from __future__ import annotations

import ast
import re

from ..layout import STATE
from .usage import _exported, _not_test

_SETTINGS = re.compile(r"(config|settings|adjustments|options|conf$|params|preferences)", re.I)
_UPPER = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")
_LITERAL = (ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set)
_TIMING = {"join", "wait", "sleep", "call_later", "call_at", "settimeout", "select", "poll", "acquire", "wait_for",
           "result", "Timer", "enter", "enterabs", "timeout", "create_connection", "alarm", "setitimer"}
_TIMING_KW = re.compile(r"(timeout|interval|delay|linger|deadline|ttl)", re.I)
_ARGS = {"args", "opts", "options", "ns", "namespace", "config", "cfg", "conf", "parsed", "arguments", "settings"}
_SKIP_PARAMS = {"self", "cls", "args", "kwargs", "loop", "name", "args_", "kw"}
_OBSERVER_DUNDER = {"__eq__", "__ne__", "__hash__", "__repr__", "__str__", "__format__"}


def _own(node):
    stack = list(ast.iter_child_nodes(node))
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield n
        stack.extend(ast.iter_child_nodes(n))


def _literal(v) -> bool:
    if isinstance(v, ast.UnaryOp) and isinstance(v.operand, ast.Constant):
        return True
    if isinstance(v, ast.BinOp):
        return _literal(v.left) and _literal(v.right)
    return isinstance(v, _LITERAL) and all(_literal(x) for x in ast.iter_child_nodes(v)
                                           if isinstance(x, ast.expr) and not isinstance(x, ast.Load))


def _names(expr) -> tuple[set[str], set[str]]:
    """(Name ids, Attribute attrs) read in ``expr``."""
    names, attrs = set(), set()
    for n in ast.walk(expr):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            attrs.add(n.attr)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and \
                len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str):
            attrs.add(n.args[1].value)              # ``getattr(self, "poll_timeout", None)``
    return names, attrs


def _attr_reads(test, self_name: str | None) -> dict[str, set[str]]:
    """How ``test`` reads each attribute it (or ``_names``) reports: ``"self"`` when the receiver is the
    function's own receiver (``self.X``; a ``getattr(self, "x")`` counts as a self read of ``x``), else
    ``"other"`` (``response.headers``, ``self.response.headers``: anything but the receiver itself)."""
    reads: dict[str, set[str]] = {}
    for n in ast.walk(test):
        if isinstance(n, ast.Attribute):
            kinds = reads.setdefault(n.attr, set())
            kinds.add("self" if self_name and isinstance(n.value, ast.Name) and n.value.id == self_name
                      else "other")
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and \
                len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str):
            kinds = reads.setdefault(n.args[1].value, set())
            root = n.args[0].id if isinstance(n.args[0], ast.Name) else None
            kinds.add("self" if self_name and root == self_name else "other")
    return reads


def _enum_operands(test) -> set[str]:
    """Upper-case names used as enum values or bit flags in a test: compared by ``==``/``!=``/``is``/``in`` with
    something that is not a literal (``self.state == NEW``, ``msg.type == MSG_INVOKE``), or masked with ``&``/``|``
    (``flags & FLAGS_ONEWAY``, ``events & READ``). A setting compared with a literal (``config.SERVERTYPE ==
    "thread"``) is not one."""
    out = set()

    def upper(x):
        nm = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else None
        return nm if nm and _UPPER.match(nm) else None
    for n in ast.walk(test):
        if isinstance(n, ast.Compare) and all(isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot, ast.In, ast.NotIn))
                                              for op in n.ops):
            ops = [n.left, *n.comparators]
            for i, x in enumerate(ops):
                others = [y for j, y in enumerate(ops) if j != i]
                for el in (x.elts if isinstance(x, (ast.Tuple, ast.List, ast.Set)) else [x]):
                    nm = upper(el)
                    if nm and any(not isinstance(y, ast.Constant) for y in others):
                        out.add(nm)                     # ``msg.type in (MSG_INVOKE, MSG_PING)`` too
        elif isinstance(n, ast.BinOp) and isinstance(n.op, (ast.BitAnd, ast.BitOr)):
            for x in (n.left, n.right):
                if upper(x):
                    out.add(upper(x))
    return out


_CONVERT = {"int", "float", "bool", "str", "max", "min", "abs", "round", "frozenset", "tuple", "list", "set", "getattr"}


def _carries(value, param: str) -> bool:
    """``value`` is the parameter's own value, maybe converted or defaulted (``x``, ``not x``, ``x or 5``,
    ``float(x)``, ``x if x is not None else 5``), not an object built from it (``PoolContext(workers, x)``)."""
    for n in ast.walk(value):
        if isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in _CONVERT):
            return False
    return True


def _tier(defs: list[dict]) -> int:
    """How much an option looks like a setting a user makes: a flag or environment variable, a settings constant,
    a keyword of an exported class or function, anything else."""
    kinds = {d["kind"] for d in defs}
    if kinds & {"cli", "env"}:
        return 1                                   # ranked with settings: the race state they guard decides
    if any(d["kind"] == "config" and (_UPPER.match(d["entry"].rsplit(".", 1)[-1]) or _SETTINGS.search(d["entry"]))
           for d in defs):
        return 1
    if any(d["kind"] == "keyword" and d.get("exported") and d.get("constructor") for d in defs):
        return 1                                   # a constructor keyword of an exported class (Pool(task_limit=))
    if any(d["kind"] == "keyword" and d.get("exported") for d in defs):
        return 2
    return 3


def _distinctive(name: str) -> bool:
    """A name specific enough to match by name alone, outside the code it flows through: ``task_limit``,
    ``NS_AUTOCLEAN``; never ``queue``, ``limit``, ``store``."""
    return bool(_UPPER.match(name)) or ("_" in name.strip("_") and len(name) >= 8)


_KIND_ORDER = {"cli": 0, "env": 1, "config": 2, "keyword": 3}


def _short(text: str, n: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 3] + "..."


class _Opt:
    def __init__(self, name: str):
        self.name = name
        self.defs: list[dict] = []
        self.attrs: set[str] = set()                  # attribute tokens, anywhere
        self.args_attrs: set[str] = set()             # a flag's dest, read on a parsed-arguments object only
        self.local: dict[str, set[str]] = {}          # function q -> name tokens there
        self.param_names: set[str] = set()            # a parameter of this name, in any function, is a token
        self.guards: list[dict] = []
        self.key_q: set[str] = set()                  # defining functions of its keyword defs
        self.ctor_q: set[str] = set()                 # ... that are constructors (``__init__`` or ``init``)
        self.key_cls: set[str] = set()                # their classes ("" for a module-level function)
        self.precise: int = 0                         # guards reading it where it is configured

    def add_def(self, kind: str, default: str, where: str, entry: str, **kw) -> None:
        d = {"kind": kind, "default": default, "defined_at": where, "entry": entry, **kw}
        if d not in self.defs:
            self.defs.append(d)


class _Extractor:
    def __init__(self, facts):
        self.eng = facts._engine
        self.e = self.eng.e
        self.facts = facts
        self.script = set(getattr(facts, "script_files", []) or [])
        self.opts: dict[str, _Opt] = {}
        self.fns = {q: f for q, f in self.e.fns.items() if self._package(f.f)}
        by_short: dict[str, list[str]] = {}
        for c in self.e.classes:
            by_short.setdefault(c.rsplit(".", 1)[-1], []).append(c)
        self.class_by_short = {k: v[0] for k, v in by_short.items() if len(v) == 1}

    def _package(self, f) -> bool:
        return f.rel not in self.script and _not_test(f.dotted)

    def opt(self, name: str) -> _Opt:
        return self.opts.setdefault(name, _Opt(name))

    def where(self, f, line: int) -> str:
        return f"{f.rel}:{line}"

    # -- definitions -----------------------------------------------------------------------------
    def keywords(self) -> None:
        for q, fn in sorted(self.fns.items()):
            node = fn.node
            owner = fn.cls.rsplit(".", 1)[-1] if fn.cls else ""
            if fn.outer or owner.startswith("_") or (node.name.startswith("_") and node.name != "__init__"):
                continue                                   # a public function, method or constructor only
            a = node.args
            pos = a.posonlyargs + a.args
            pairs = list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + \
                [(x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
            for arg, d in pairs:
                if arg.arg in _SKIP_PARAMS or arg.arg.startswith("_"):
                    continue
                o = self.opt(arg.arg)
                entry = q[:-len(".__init__")] if node.name == "__init__" else q
                exported = _exported(self.e, fn.cls) if fn.cls else _exported(self.e, q)
                o.add_def("keyword", ast.unparse(d), self.where(fn.f, node.lineno), entry, exported=exported,
                          constructor=node.name == "__init__")
                o.key_q.add(q)
                o.key_cls.add(fn.cls or "")
                if node.name in ("__init__", "init"):
                    o.ctor_q.add(q)
                self._follow_param(o, fn, arg.arg, depth=0)

    def _follow_param(self, o: _Opt, fn, param: str, depth: int) -> None:
        """The tokens a parameter's value reaches in ``fn``: its name there, attributes stored from it, and the
        parameters of project constructors and functions it is passed to (three levels)."""
        o.local.setdefault(fn.q, set()).add(param)
        if _distinctive(param):
            o.param_names.add(param)              # the same name handed on positionally (``task_limit``)
            o.attrs.add(param)                    # and read as a field (``params.task_limit``, ``adj.x``)
        for n in _own(fn.node):
            if isinstance(n, ast.Assign) and param in _names(n.value)[0] and _carries(n.value, param):
                for t in n.targets:
                    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == fn.self_name:
                        o.attrs.add(t.attr)
            if depth < 3 and isinstance(n, ast.Call):
                callee = None
                for kw in n.keywords:
                    if kw.arg and isinstance(kw.value, ast.Name) and kw.value.id == param:
                        callee = callee or self._callee(n.func, fn)
                        if callee is not None and kw.arg in callee.params and callee.q not in o.local:
                            self._follow_param(o, callee, kw.arg, depth + 1)
                for i, a in enumerate(n.args):
                    if isinstance(a, ast.Name) and a.id == param:
                        callee = callee or self._callee(n.func, fn)
                        pos = [p for p in (callee.positional if callee is not None else []) if p != callee.self_name]
                        if callee is not None and i < len(pos) and callee.q not in o.local:
                            self._follow_param(o, callee, pos[i], depth + 1)

    def _callee(self, func, fn):
        """A project function or class's ``__init__`` a call names (by its last name, when unique)."""
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
        if name is None:
            return None
        cls = self.class_by_short.get(name)
        if cls is not None:
            init = self.e.lookup(cls, "__init__") if hasattr(self.e, "lookup") else None
            return self.e.fns.get(init) if init else None
        mod = fn.f.dotted
        return self.e.fns.get(f"{mod}.{name}")

    def cli_and_env(self) -> None:
        trees = [(f, f.tree) for f in self.e.files.values() if self._package(f)]
        for f, tree in trees:
            module_consts: dict[int, str] = {}
            for st in tree.body:
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    module_consts[id(st.value)] = st.targets[0].id
                    enum_like = isinstance(st.value, ast.Constant) and isinstance(st.value.value, str) and \
                        st.value.value.lower() == st.targets[0].id.lower()
                    if _UPPER.match(st.targets[0].id) and _literal(st.value) and not enum_like:
                        o = self.opt(st.targets[0].id)
                        o.add_def("config", ast.unparse(st.value), self.where(f, st.lineno),
                                  f"{f.dotted}.{st.targets[0].id}")
                        o.attrs.add(st.targets[0].id)
                        o.param_names.add(st.targets[0].id)
            for n in ast.walk(tree):
                if not isinstance(n, (ast.Call, ast.Subscript)):
                    continue
                if isinstance(n, ast.Subscript):
                    if ast.unparse(n.value) == "os.environ" and isinstance(n.slice, ast.Constant) and \
                            isinstance(n.slice.value, str):
                        o = self.opt(n.slice.value)
                        o.add_def("env", "(required)", self.where(f, n.lineno), f"os.environ[{n.slice.value!r}]")
                        o.attrs.add(n.slice.value)
                    continue
                fname = ast.unparse(n.func)
                if fname.endswith("add_argument") and n.args and isinstance(n.args[0], ast.Constant) and \
                        str(n.args[0].value).startswith("-"):
                    flags = [a.value for a in n.args if isinstance(a, ast.Constant) and str(a.value).startswith("-")]
                    long = next((x for x in flags if x.startswith("--")), flags[0])
                    kws = {k.arg: k.value for k in n.keywords if k.arg}
                    dest = kws["dest"].value if isinstance(kws.get("dest"), ast.Constant) else \
                        long.lstrip("-").replace("-", "_")
                    action = kws["action"].value if isinstance(kws.get("action"), ast.Constant) else ""
                    default = ast.unparse(kws["default"]) if "default" in kws else \
                        ("False" if action == "store_true" else "True" if action == "store_false" else "None")
                    o = self.opt(dest)
                    o.add_def("cli", default, self.where(f, n.lineno), long, flag=long)
                    (o.attrs if _distinctive(dest) else o.args_attrs).add(dest)
                    o.param_names.add(dest)
                elif re.search(r"(^|\.)option$", fname) and "click" in f.source and n.args and \
                        isinstance(n.args[0], ast.Constant) and str(n.args[0].value).startswith("--"):
                    long = n.args[0].value
                    dest = long.lstrip("-").replace("-", "_")
                    kws = {k.arg: k.value for k in n.keywords if k.arg}
                    o = self.opt(dest)
                    o.add_def("cli", ast.unparse(kws["default"]) if "default" in kws else "None",
                              self.where(f, n.lineno), long, flag=long)
                    (o.attrs if _distinctive(dest) else o.args_attrs).add(dest)
                    o.param_names.add(dest)
                elif fname in ("os.environ.get", "os.getenv", "environ.get", "getenv") or (
                        "env" in fname.lower() and n.args and isinstance(n.args[0], ast.Constant) and
                        isinstance(n.args[0].value, str) and _UPPER.match(n.args[0].value)):
                    if not (n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                        continue
                    var = n.args[0].value
                    default = ast.unparse(n.args[-1]) if len(n.args) > 1 else \
                        next((ast.unparse(k.value) for k in n.keywords if k.arg == "default"), "None")
                    const = module_consts.get(id(n))
                    o = self.opt(const or var)
                    o.add_def("env", default, self.where(f, n.lineno), f"${var}", env=var)
                    o.attrs.add(const or var)
                    o.param_names.add(const or var)

    def settings_classes(self) -> None:
        for cls, c in sorted(self.e.classes.items()):
            if not self._package(c.f):
                continue
            if not _SETTINGS.search(cls.rsplit(".", 1)[-1]):
                # any other class: a class-body literal with a distinctive name is a class-level setting a user may
                # override on a subclass or instance (``join_timeout = 5``)
                for st in c.node.body:
                    if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name) \
                            and _distinctive(st.targets[0].id) and not st.targets[0].id.startswith("_") \
                            and _literal(st.value):
                        o = self.opt(st.targets[0].id)
                        o.add_def("config", ast.unparse(st.value), self.where(c.f, st.lineno),
                                  f"{cls}.{st.targets[0].id}")
                        o.attrs.add(st.targets[0].id)
                continue
            for st in c.node.body:
                tgt, val = None, None
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    tgt, val = st.targets[0].id, st.value
                elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
                    tgt, val = st.target.id, st.value
                if tgt and not tgt.startswith("_") and val is not None and (_literal(val) or isinstance(
                        val, (ast.Name, ast.Attribute))):
                    o = self.opt(tgt)
                    o.add_def("config", ast.unparse(val), self.where(c.f, st.lineno), f"{cls}.{tgt}")
                    o.attrs.add(tgt)
            for name, q in c.methods.items():
                fn = self.e.fns.get(q)
                if fn is None or not fn.self_name:
                    continue
                for n in _own(fn.node):
                    if isinstance(n, ast.Assign) and _literal(n.value):
                        for t in n.targets:
                            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and \
                                    t.value.id == fn.self_name and not t.attr.startswith("_"):
                                o = self.opt(t.attr)
                                o.add_def("config", ast.unparse(n.value), self.where(c.f, n.lineno),
                                          f"{cls}.{t.attr}")
                                o.attrs.add(t.attr)

    def getters(self) -> None:
        """A method that only returns ``self.<token>`` (``ErrorInterceptor.should_catch``) reads that token: its
        name, called on any receiver, is a token too."""
        for o in self.opts.values():
            for q, fn in self.fns.items():
                b = fn.node.body
                b = b[1:] if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) else b
                if fn.self_name and len(b) == 1 and isinstance(b[0], ast.Return) and \
                        isinstance(b[0].value, ast.Attribute) and b[0].value.attr in o.attrs and \
                        isinstance(b[0].value.value, ast.Name) and b[0].value.value.id == fn.self_name:
                    o.attrs.add(fn.node.name)

    # -- guards ----------------------------------------------------------------------------------
    def guards(self) -> None:
        by_attr: dict[str, list[_Opt]] = {}
        by_param: dict[str, list[_Opt]] = {}
        by_args: dict[str, list[_Opt]] = {}
        for o in self.opts.values():
            for a in o.args_attrs:
                by_args.setdefault(a, []).append(o)
            for a in o.attrs:
                by_attr.setdefault(a, []).append(o)
            for p in o.param_names:
                by_param.setdefault(p, []).append(o)
        for q, fn in sorted(self.fns.items()):
            local: dict[str, set] = {}                     # name -> options it holds in this function
            lprec: dict[str, set] = {}                     # ... held precisely
            for o in self.opts.values():
                for nm in o.local.get(q, ()):
                    local.setdefault(nm, set()).add(o.name)
                    if q in o.ctor_q or q not in o.key_q:
                        lprec.setdefault(nm, set()).add(o.name)
            for p in fn.params:
                for o in by_param.get(p, ()):
                    local.setdefault(p, set()).add(o.name)
                    if _UPPER.match(p):
                        lprec.setdefault(p, set()).add(o.name)
            for a, os_ in by_attr.items():                 # module constants read by bare name
                if a in fn.f.names or a in getattr(fn.f, "module_assigns", {}):
                    for o in os_:
                        if _UPPER.match(a):
                            local.setdefault(a, set()).add(o.name)
                            lprec.setdefault(a, set()).add(o.name)
            nodes = sorted(_own(fn.node), key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0)))
            for n in nodes:                                 # locals bound from an option
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and \
                        _carries(n.value, ""):                # the option's value, not a call given it
                    names, attrs = _names(n.value)
                    held = set().union(*(local.get(x, set()) for x in names)) | \
                        {o.name for a in attrs for o in by_attr.get(a, ())}
                    if held:
                        local.setdefault(n.targets[0].id, set()).update(held)
                        reads = _attr_reads(n.value, fn.self_name)
                        for name in held:
                            if self._tokens_precise(self.opts[name], names, reads, q, fn, lprec,
                                                    for_guard=False):
                                lprec.setdefault(n.targets[0].id, set()).add(name)
            for n in nodes:
                kind = "branch"
                if isinstance(n, (ast.If, ast.While, ast.IfExp, ast.Assert)):
                    tests = [n.test]
                elif isinstance(n, ast.Return) and isinstance(n.value, (ast.BoolOp, ast.Compare)) or \
                        isinstance(n, ast.Return) and isinstance(n.value, ast.UnaryOp) and \
                        isinstance(n.value.op, ast.Not):
                    tests = [n.value]                       # a predicate (``readable()``: return not (...))
                elif isinstance(n, ast.comprehension):
                    tests = list(n.ifs)
                elif isinstance(n, ast.Call):
                    # a timing use: the value bounds a wait or a timer (``join(self.join_timeout)``,
                    # ``call_later(self.commit_interval, ...)``, ``timeout=self.worker_timeout``)
                    kind = "timing"
                    callee = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                    if callee == "join" and isinstance(n.func, ast.Attribute) and \
                            isinstance(n.func.value, (ast.Constant, ast.JoinedStr)):
                        continue                            # ``", ".join(names)``: a string, no wait
                    tests = [a for a in n.args if callee in _TIMING] + \
                        [k.value for k in n.keywords if k.arg and _TIMING_KW.search(k.arg)]
                else:
                    continue
                for test in tests:
                    if kind == "branch":
                        enum_ops = _enum_operands(test)
                    names, attrs = _names(test)
                    hit = set().union(*(local.get(x, set()) for x in names)) | \
                        {o.name for a in attrs for o in by_attr.get(a, ())} | \
                        {o.name for x in ast.walk(test) if isinstance(x, ast.Attribute) and
                         isinstance(x.value, ast.Name) and x.value.id in _ARGS for o in by_args.get(x.attr, ())}
                    reads = _attr_reads(test, fn.self_name) if hit else {}
                    lo = getattr(n, "lineno", None) or getattr(test, "lineno", 0)
                    hi = (getattr(n, "end_lineno", lo) or lo) if kind == "branch" else lo
                    for name in hit:
                        if kind == "branch" and _UPPER.match(name) and name in enum_ops and \
                                all(d["kind"] == "config" for d in self.opts[name].defs):
                            continue                          # ``state == CLOSE``: an enum value, not a setting
                        o = self.opts[name]
                        o.guards.append({"function": q, "at": self.where(fn.f, lo), "kind": kind,
                                         "test": _short(ast.unparse(test if kind == "branch" else n)),
                                         "lines": (lo, hi)})
                        if any(d["kind"] != "keyword" for d in o.defs) or \
                                self._tokens_precise(o, names, reads, q, fn, lprec):
                            o.precise += 1

    def _tokens_precise(self, o: _Opt, names: set[str], reads: dict[str, set[str]], q: str, fn,
                        lprec: dict[str, set], for_guard: bool = True) -> bool:
        """Whether ``names``/``reads`` read option ``o`` where it is configured (module docstring, "What it
        guards"): a guard in a defining constructor, a chain-local name outside the defining functions, its own
        object's stored attribute, or a distinctive name. Anything else (another object's attribute, another
        function's same-named parameter, a per-call parameter in its own method, a pure observer) is evidence
        only: the guard is recorded but does not list a keyword-only option."""
        if for_guard and fn.node.name in _OBSERVER_DUNDER:
            return False
        if q in o.ctor_q:
            return True
        for x in names:
            if o.name in lprec.get(x, ()):
                return True
        for a, kinds in reads.items():
            if a not in o.attrs:
                continue
            if "self" in kinds and fn.cls and fn.cls in o.key_cls and q not in o.key_q:
                return True
            if _distinctive(a):
                return True
        return False

    # -- reach -----------------------------------------------------------------------------------
    def reach(self) -> None:
        acc: dict[str, list[tuple[int, str]]] = {}
        for c in self.facts.candidates:
            seen = set()
            for a in list(c.accesses) + [x for p in c.pairs for x in p]:
                k = (a.function, a.line)
                if k in seen:
                    continue
                seen.add(k)
                acc.setdefault(a.function, []).append((a.line, c.state))
        for o in self.opts.values():
            items, fns = set(), set()
            for g in o.guards:
                q, (lo, hi) = g["function"], g["lines"]
                fns.add(q)
                for line, st in acc.get(q, ()):
                    if lo <= line <= hi:
                        items.add(st)
                fn = self.e.fns.get(q)
                for targets, line, *_ in (fn.calls if fn is not None else ()):
                    if lo <= line <= hi:
                        for t in targets:
                            for _line, st in acc.get(t, ()):
                                items.add(st)
            o.reach = {"items": sorted(items), "functions": sorted(fns)}


#: F1 is not asked on Go trees. Option answers drive specs only through guard substitution (effects.py),
#: and the Go extractor reads no guards: asking would be theater. All findings assume code defaults.
GO_F1_VERDICT = ("F1 is not asked on Go trees: option values cannot drive specs without guards, and the Go "
                 "extractor reads none. All findings assume code defaults.")

NODE_F1_VERDICT = ("F1 is not asked on Node trees: option values cannot drive specs without guards, and the Node "
                   "extractor reads none. All findings assume code defaults.")


def go_option_checklist() -> dict:
    """The F1 verdict for a Go tree (no detectors: see ``GO_F1_VERDICT``). Same shape as a checklist."""
    return {"options": [], "verdict": GO_F1_VERDICT,
            "question": {"id": "F1", "subject": "option:<name>", "question": GO_F1_VERDICT, "options": [],
                         "default": "code defaults",
                         "answer_with": "no options are asked on Go trees (see verdict)"}}


def node_option_checklist() -> dict:
    """The F1 verdict for a Node tree (no detectors: see ``NODE_F1_VERDICT``). Same shape as a checklist."""
    return {"options": [], "verdict": NODE_F1_VERDICT,
            "question": {"id": "F1", "subject": "option:<name>", "question": NODE_F1_VERDICT, "options": [],
                         "default": "code defaults",
                         "answer_with": "no options are asked on Node trees (see verdict)"}}


def option_checklist(facts, functions: list[str] | None = None, limit: int | None = None) -> dict:
    """The F1 options checklist (module docstring). ``functions``: keep only options guarding one of these functions
    or reaching the state they access. Every option that guards a branch where it is configured is listed (a
    keyword-only option needs a precise guard; flags, environment and settings constants list on any guard);
    those with reach first."""
    x = _Extractor(facts)
    x.keywords()
    x.cli_and_env()
    x.settings_classes()
    x.getters()
    x.guards()
    x.reach()
    rows = []
    for o in x.opts.values():
        if not o.guards or not o.defs:
            continue
        if all(d["kind"] == "keyword" for d in o.defs) and not o.precise:
            continue                              # keyword-only, read only where it is not
                                                  # configured (another object's attribute, a per-call parameter
                                                  # tested in its own method): evidence, not a checklist option
        fset = set(functions or ())
        if fset and not (fset & set(o.reach["functions"])):
            continue
        defs = sorted(o.defs, key=lambda d: (d["default"] in ("None", "(required)"), _KIND_ORDER.get(d["kind"], 9)))
        d0 = defs[0]
        rows.append({"name": o.name, "kind": d0["kind"], "default": d0["default"], "defined_at": d0["defined_at"],
                     "entry": d0["entry"], **({"flag": next(d["flag"] for d in defs if "flag" in d)} if any("flag" in d for d in defs) else {}),
                     **({"env": d0["env"]} if "env" in d0 else {}),
                     "also_defined": [dict(d) for d in defs[1:6]],
                     "guards": [{k: v for k, v in g.items() if k != "lines"} for g in o.guards[:8]],
                     "guard_count": len(o.guards), "reach": o.reach, "tier": _tier(defs)})
    rows.sort(key=lambda r: (not r["reach"]["items"], r["tier"], -len(r["reach"]["items"]), -r["guard_count"],
                             r["name"]))
    modelled = [r for r in rows if r["reach"]["items"]]
    shown = rows if limit is None else rows[:limit]
    return {"options": shown, "count": len(rows), "guarding_modelled_state": len(modelled),
            "note": ("read statically: an option is a keyword default of a public entry point, a command-line flag, "
                     "an environment variable or a settings constant that some branch test reads; 'reach' lists the "
                     "race-candidate state accessed under that branch. A guard matched by name is evidence, not "
                     "proof: a keyword-only option is listed only when some guard reads it where it is configured "
                     "(a defining constructor, a call chain, its own object's stored attribute, a distinctive "
                     "name); per-call parameters tested in their own method are not checklist options.")}


def f1_question(checklist: dict, top: int = 25) -> dict:
    """The F1 question of the first look: the options that guard modelled state (else the most-guarding ones)."""
    rows = [r for r in checklist["options"] if r["reach"]["items"]] or checklist["options"]
    rows = rows[:top]
    listing = ", ".join(f"{r.get('flag') or r['name']} = {r['default']}" for r in rows)
    return {"id": "F1", "subject": "option:<name>",
            "question": (f"These options change behaviour in the code we will model: {listing or '(none found)'}. "
                         "Which do you set to non-default values, and to what?"),
            "options": [r["name"] for r in rows],
            "default": "code defaults: a finding that needs a non-default value gets its own cfg, labelled "
                       "'needs X (off by default)'",
            "answer_with": f"answer_question(root, 'option:<name>') per option, or options: in {STATE}/answers.yaml"}
