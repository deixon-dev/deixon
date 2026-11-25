"""Path guards and value flow within one Python function, from its AST
(``queries.Guard`` and ``queries.Flow``).

**Guards** (``guards_at``): the branch tests that decide whether a line runs, innermost first:
- the ``if`` holding it (polarity True in its body; False in its ``else``/``elif`` chain, each ``elif`` its own guard);
- a ``while`` holding it (True), a ``for`` holding it (its iterable, kind ``for``);
- a ternary holding it (True in its body, False in its ``orelse``);
- a ``match`` arm (its pattern's source, kind ``match``);
- every earlier statement of an enclosing block that is ``if c:`` with a body that always leaves the block
  (``return``, ``raise``, ``continue``, ``break``) and no ``else``: kind ``exit``, polarity False (the rest runs only
  when ``c`` is false).
A ``try`` / ``with`` holds lines without guarding them.

**Flow** (``flows_between``): does a value read of ``state`` (a dotted name, ``self.x``) on ``read_line`` reach the
right-hand side of its write on ``write_line``? Straight-line definitions between the two lines are followed:
- ``yes`` when the right-hand side reads ``state`` itself, or a local whose last definition before the write uses
  the read (directly or through further locals);
- ``no`` when every name the right-hand side reads is a local with a definition between the lines, and none of them
  uses the read;
- ``unknown`` otherwise: a call on the right-hand side, a local defined in a branch or loop between the lines, an
  augmented assignment of another name, or anything not seen.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class Guard:
    function: str
    line: int
    end: int
    kind: str                 # if | else | while | for | ternary | exit | match | select | select-default
    polarity: bool            # the line runs with the test true
    text: str
    reads: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    group: int | None = None  # select stmt line linking arms (Go only)
    comm: str = ""            # recv | send | "" (Go select arms)


@dataclass
class Flow:
    answer: str               # yes | no | unknown
    via: list[str] = field(default_factory=list)
    why: str = ""


_LEAVES = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def _dotted(e: ast.AST) -> str | None:
    if isinstance(e, ast.Name):
        return e.id
    if isinstance(e, ast.Attribute):
        base = _dotted(e.value)
        return f"{base}.{e.attr}" if base else None
    return None


def _reads(e: ast.AST) -> list[str]:
    out = []
    for n in ast.walk(e):
        if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(getattr(n, "ctx", None), ast.Load):
            d = _dotted(n)
            if d and d not in out:
                out.append(d)
    return out


def _calls(e: ast.AST) -> list[str]:
    out = []
    for n in ast.walk(e):
        if isinstance(n, ast.Call):
            d = _dotted(n.func) or "?"
            if d not in out:
                out.append(d)
    return out


def _guard(fn: str, test: ast.AST, kind: str, polarity: bool, src: str | None) -> Guard:
    text = (ast.get_source_segment(src, test) if src else None) or ast.unparse(test)
    return Guard(fn, test.lineno, getattr(test, "end_lineno", test.lineno), kind, polarity, text, _reads(test),
                 _calls(test))


def _holds(node: ast.AST, line: int) -> bool:
    return node.lineno <= line <= (getattr(node, "end_lineno", None) or node.lineno)


def _in_block(stmts: list[ast.stmt], line: int) -> bool:
    return any(_holds(s, line) for s in stmts)


def _leaves(stmts: list[ast.stmt]) -> bool:
    """The block always leaves its enclosing block: it ends in a return, raise, continue or break."""
    return bool(stmts) and isinstance(stmts[-1], _LEAVES)


def guards_at(fn: ast.FunctionDef | ast.AsyncFunctionDef, line: int, *, name: str = "", src: str | None = None
              ) -> list[Guard]:
    """The guards deciding whether ``line`` of ``fn`` runs, innermost first (the module docstring)."""
    out: list[Guard] = []

    def block(stmts: list[ast.stmt]) -> None:
        for s in stmts:
            if not _holds(s, line):
                # an earlier early exit guards the rest of this block, negated
                if s.lineno < line and isinstance(s, ast.If) and not s.orelse and _leaves(s.body):
                    out.append(_guard(name, s.test, "exit", False, src))
                continue
            stmt(s)
            return

    def stmt(s: ast.stmt) -> None:
        if isinstance(s, ast.If):
            if _holds(s.test, line):
                expr(s.test)
                return
            if _in_block(s.body, line):
                out.append(_guard(name, s.test, "if", True, src))
                block(s.body)
            elif _in_block(s.orelse, line):
                out.append(_guard(name, s.test, "else", False, src))
                block(s.orelse)
            return
        if isinstance(s, ast.While):
            if _in_block(s.body, line):
                out.append(_guard(name, s.test, "while", True, src))
                block(s.body)
            elif _in_block(s.orelse, line):
                out.append(_guard(name, s.test, "while", False, src))
                block(s.orelse)
            else:
                expr(s.test)
            return
        if isinstance(s, (ast.For, ast.AsyncFor)):
            if _in_block(s.body, line):
                out.append(_guard(name, s.iter, "for", True, src))
                block(s.body)
            elif _in_block(s.orelse, line):
                block(s.orelse)
            return
        if isinstance(s, ast.Match):
            for case in s.cases:
                if _in_block(case.body, line):
                    out.append(Guard(name, case.pattern.lineno, case.pattern.end_lineno or case.pattern.lineno,
                                     "match", True, ast.unparse(case.pattern), _reads(s.subject), []))
                    block(case.body)
                    return
            return
        for f in ("body", "orelse", "finalbody", "handlers"):     # try / with: hold lines without guarding them
            sub = getattr(s, f, None)
            if isinstance(sub, list) and sub and _in_block(sub, line):
                if f == "handlers":
                    h = next(h for h in sub if _holds(h, line))
                    block(h.body)
                else:
                    block(sub)
                return
        expr(s)

    def expr(e: ast.AST) -> None:
        for n in ast.walk(e):
            if isinstance(n, ast.IfExp):
                if _holds(n.body, line) and not _holds(n.test, line):
                    out.append(_guard(name, n.test, "ternary", True, src))
                elif _holds(n.orelse, line) and not _holds(n.test, line):
                    out.append(_guard(name, n.test, "ternary", False, src))

    block(fn.body)
    return list(reversed(out))


def accessors(cls: ast.ClassDef) -> tuple[dict[str, str], dict[str, str]]:
    """(getters, setters) of a class, method name -> ``self.F``: a getter's body (its docstring aside) is
    ``return self.F``; a setter's is ``self.F = p`` for its one parameter ``p`` besides ``self``."""
    getters, setters = {}, {}
    for m in cls.body:
        if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = m.body[1:] if m.body and isinstance(m.body[0], ast.Expr) and isinstance(m.body[0].value, ast.Constant) \
            else m.body
        params = [a.arg for a in m.args.args]
        if len(body) != 1 or not params:
            continue
        st = body[0]
        if isinstance(st, ast.Return) and st.value is not None and (d := _dotted(st.value)) and \
                d.startswith(params[0] + ".") and d.count(".") == 1:
            getters[m.name] = "self." + d.split(".", 1)[1]
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and len(params) == 2 and \
                isinstance(st.value, ast.Name) and st.value.id == params[1] and \
                (d := _dotted(st.targets[0])) and d.startswith(params[0] + ".") and d.count(".") == 1:
            setters[m.name] = "self." + d.split(".", 1)[1]
    return getters, setters


def returners(cls: ast.ClassDef) -> dict[str, str]:
    """Method name -> ``self.F`` for each method with exactly one
    ``return`` of a value, whose value the flow algorithm shows to carry a read of exactly one ``self.F``."""
    out: dict[str, str] = {}
    for _ in range(3):        # a returner's rows read a further returner's call, down to CHAIN_DEPTH levels
        found = {}
        for m in cls.body:
            if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            rets = [n for n in ast.walk(m) if isinstance(n, ast.Return) and n.value is not None]
            if len(rets) != 1:
                continue
            ret = rets[0]
            inner = {k: v for k, v in out.items() if k != m.name}
            c = _self_call(ret.value)
            reads, calls = ([inner[c]], []) if c in inner else (_reads(ret.value), _calls(ret.value))
            rows = sorted(flow_rows(m, inner) + [(ret.lineno, ["@ret"], reads, calls, True)], key=lambda r: r[0])
            fields = sorted({u for r in rows for u in r[2] if u.startswith("self.") and u.count(".") == 1})
            hits = [f for f in fields if flows_over(rows, m.lineno, ret.lineno, {f}, written={"@ret"}).answer == "yes"]
            if len(hits) == 1:
                found[m.name] = hits[0]
        if found == out:
            break
        out = found
    return out


def _self_call(e: ast.AST) -> str | None:
    """The method name of ``self.m(...)``, else None."""
    if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and isinstance(e.func.value, ast.Name) and \
            e.func.value.id == "self":
        return e.func.attr
    return None


def _assigns(stmts: list[ast.stmt]):
    """(line, target names, value, straight) for each assignment, in order; ``straight`` False inside a branch or
    loop."""
    def walk(ss, straight):
        for s in ss:
            if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None:
                targets = s.targets if isinstance(s, ast.Assign) else [s.target]
                names = [d for t in targets for d in [_dotted(t)] if d]
                yield s.lineno, names, s.value, straight, False
            elif isinstance(s, ast.AugAssign):
                d = _dotted(s.target)
                if d:
                    yield s.lineno, [d], ast.BinOp(left=ast.Name(d, ast.Load()), op=s.op, right=s.value), straight, True
            for f in ("body", "orelse", "finalbody"):
                sub = getattr(s, f, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                    yield from walk(sub, False)
            for h in getattr(s, "handlers", []) or []:
                yield from walk(h.body, False)
    yield from walk(stmts, True)


def flows_between(fn: ast.FunctionDef | ast.AsyncFunctionDef, read_line: int, write_line: int, state: str,
                  getters: dict[str, str] | None = None, setters: dict[str, str] | None = None) -> Flow:
    """Does a value read of ``state`` on ``read_line`` reach its write on ``write_line`` (the module docstring)?
    With the class's ``accessors``, ``v = self.get_x()`` reads ``self.x``, and ``self.set_x(e)`` writes
    ``self.x`` from ``e``."""
    return flows_over(flow_rows(fn, getters, setters), read_line, write_line, {state})


def flow_rows(fn: ast.FunctionDef | ast.AsyncFunctionDef, getters: dict[str, str] | None = None,
              setters: dict[str, str] | None = None) -> list[tuple]:
    """The flow rows of ``fn``, in source order (``flows_between``; the caller-to-callee flow reads a caller's and a callee's)."""
    getters, setters = getters or {}, setters or {}
    rows = []
    for ln, names, value, straight, _ in _assigns(fn.body):
        m = _self_call(value)
        if m in getters:
            rows.append((ln, names, [getters[m]], [], straight))
        else:
            rows.append((ln, names, _reads(value), _calls(value), straight))
    for n in ast.walk(fn):
        if isinstance(n, ast.Expr) and (m := _self_call(n.value)) in setters and len(n.value.args) == 1:
            arg = n.value.args[0]
            m2 = _self_call(arg)
            reads, calls = ([getters[m2]], []) if m2 in getters else (_reads(arg), _calls(arg))
            rows.append((n.lineno, [setters[m]], reads, calls, True))
    rows.sort(key=lambda r: r[0])
    return rows


def flows_over(rows: list[tuple], read_line: int, write_line: int, states: set[str],
               written: set[str] | None = None) -> Flow:
    """The flow algorithm over plain definition rows ``(line, names, reads, calls, straight)``, in source order: Python's
    from its AST (``flows_between``), Java's from the extractor's ``defs``. ``states`` are the names the state
    goes by (``x`` and ``this.x`` for a Java field). ``written`` names what the write row defines, when it is not
    the state itself (a callee's field written from a parameter, a call's argument)."""
    shown = sorted(written or states)[-1]
    if write_line < read_line:
        return Flow("unknown", why="the write comes before the read")
    write = next((r for r in rows if r[0] == write_line and set(r[1]) & (written or states)), None)
    if write is None:
        return Flow("unknown", why=f"no write of {shown} on line {write_line}")
    if read_line == write_line:
        return Flow("yes", why=f"the write's right-hand side reads {shown}") if set(write[2]) & states else \
            Flow("unknown", why="no read of the state on the write's line")
    between = [r for r in rows if read_line <= r[0] < write_line]
    # which locals hold the read: defined on the read line from the state, then followed forward
    tainted: dict[str, list[str] | None] = {}
    for ln, names, uses, calls, straight in between:
        if calls and not (set(uses) & states or set(uses) & set(tainted)):
            # a local made by a call may carry the state the callee reads: whether it does is not known
            for n in names:
                tainted[n] = None
            continue
        if calls and (set(uses) & states or set(uses) & set(tainted)):
            for n in names:
                tainted.pop(n, None)
            if not straight:
                return Flow("unknown", why=f"line {ln} passes the read through a call")
            for n in names:
                tainted[n] = None          # a call's result: whether it carries the read is not known
            continue
        hit = [u for u in uses if u in states or (u in tainted and tainted[u] is not None)]
        for n in names:
            if hit:
                tainted[n] = ([] if hit[0] in states else tainted[hit[0]]) + [n]
            elif n in tainted:
                if not straight:
                    return Flow("unknown", why=f"{n} is redefined in a branch or loop on line {ln}")
                del tainted[n]
    _, _, uses, calls, _ = write
    if calls:
        return Flow("unknown", why=f"the write on line {write_line} goes through a call")
    if set(uses) & states:
        return Flow("yes", why=f"the write's right-hand side reads {shown} itself")
    if not uses:                                   # a constant, a literal: it cannot carry the read
        return Flow("no", why=f"the write on line {write_line} reads nothing: a value that cannot be the one read")
    for u in uses:
        if u in tainted:
            if tainted[u] is None:
                return Flow("unknown", why=f"{u} comes from a call on the read")
            return Flow("yes", via=tainted[u], why=f"through {' -> '.join(tainted[u])}")
    defined = {n for _, names, _, _, straight in between if straight for n in names}
    if uses and all(u in defined for u in uses):
        return Flow("no", why=f"{', '.join(uses)} {'is' if len(uses) == 1 else 'are'} defined between the read and "
                              "the write without it")
    return Flow("unknown", why=f"{', '.join(u for u in uses if u not in defined) or 'the value'} is not seen between "
                               "the read and the write")


def flows_through_call(caller_rows: list[tuple], read_line: int, states: set[str], calls: list[tuple],
                       callee_rows: list[tuple], callee_start: int, params: list[str], write_line: int,
                       written: set[str]) -> Flow:
    """Does the value read on ``read_line`` of the caller reach the
    callee's write on ``write_line`` through an argument? ``calls`` are the caller's calls to the callee, ``(line,
    [(reads, calls) per argument])``. ``yes`` when exactly one argument position carries the read into a parameter that
    reaches the write; ``unknown`` otherwise, never ``no``: the callee may read the state itself."""
    calls = [c for c in calls if c[0] >= read_line and len(c[1]) == len(params)]
    if len(calls) != 1:
        return Flow("unknown", why=f"{len(calls)} calls to the callee after the read with its arity, not one")
    line, args = calls[0]
    hits = []
    for i, p in enumerate(params):
        if any(p in r[1] for r in callee_rows):
            continue                                   # the parameter is redefined: its value is not the argument's
        inner = flows_over(callee_rows, callee_start, write_line, {p}, written=written)
        if inner.answer != "yes":
            continue
        reads, cs = args[i]
        rows = sorted(caller_rows + [(line, ["@arg"], list(reads), list(cs), True)], key=lambda r: r[0])
        outer = flows_over(rows, read_line, line, states, written={"@arg"})
        if outer.answer == "yes":
            hits.append((i, p, outer, inner))
    if len(hits) != 1:
        return Flow("unknown", why=f"{len(hits)} argument positions carry the read into the write, not one")
    i, p, outer, inner = hits[0]
    via = list(outer.via) + [p] + list(inner.via)
    return Flow("yes", via=via, why=f"through argument {i + 1} of the call on line {line}, parameter {p}")


CHAIN_DEPTH = 3       # at most three calls from the read's function to the write's


def _arg_positions(rows: list[tuple], start: int, states: set[str], calls: list[tuple], arity: int,
                   after: int | None = None) -> tuple[int, list[int]] | None:
    """(the call's line, the argument positions the value ``states`` holds on ``start`` reaches) for the one call
    of ``calls`` with ``arity`` arguments (on or after ``after``); None unless there is exactly one."""
    calls = [c for c in calls if len(c[1]) == arity and (after is None or c[0] >= after)]
    if len(calls) != 1:
        return None
    line, args = calls[0]
    hit = []
    for i, (reads, cs) in enumerate(args):
        rs = sorted(rows + [(line, ["@arg"], list(reads), list(cs), True)], key=lambda r: r[0])
        if flows_over(rs, start, line, states, written={"@arg"}).answer == "yes":
            hit.append(i)
    return line, hit


def flows_through_chain(caller_rows: list[tuple], read_line: int, states: set[str], first_calls: list[tuple],
                        middles: list[dict], callee: dict) -> Flow:
    """The read carried down a chain of calls, through one argument
    position at each hop, into the callee's write. ``middles`` are the functions between, each ``{rows, start, params,
    calls}`` (``calls``: its calls to the next function); ``callee`` is ``{rows, start, params, write_line, written}``.
    ``yes`` only when each hop carries the value through exactly one position; ``unknown`` otherwise, never ``no``."""
    frames = middles + [callee]
    got = _arg_positions(caller_rows, read_line, states, first_calls, len(frames[0]["params"]), after=read_line)
    if got is None or len(got[1]) != 1:
        return Flow("unknown", why="the read does not reach exactly one argument of exactly one call down the chain")
    lines, path = [got[0]], []
    pos = got[1][0]
    for k, m in enumerate(middles):
        p = m["params"][pos]
        if any(p in r[1] for r in m["rows"]):
            return Flow("unknown", why=f"parameter {p} is redefined in the chain")
        nxt = _arg_positions(m["rows"], m["start"], {p}, m["calls"], len(frames[k + 1]["params"]))
        if nxt is None or len(nxt[1]) != 1:
            return Flow("unknown", why=f"parameter {p} does not reach exactly one argument of exactly one call")
        path.append(p)
        lines.append(nxt[0])
        pos = nxt[1][0]
    p = callee["params"][pos]
    if any(p in r[1] for r in callee["rows"]):
        return Flow("unknown", why=f"parameter {p} is redefined in the chain")
    inner = flows_over(callee["rows"], callee["start"], callee["write_line"], {p}, written=callee["written"])
    if inner.answer != "yes":
        return Flow("unknown", why=f"parameter {p} does not reach the write: {inner.why}")
    path.append(p)
    return Flow("yes", via=path + list(inner.via),
                why=f"down a chain of {len(lines)} calls (lines {', '.join(map(str, lines))}), through {' -> '.join(path)}")


def unique_chain(start: str, end: str, callees) -> list[str] | None:
    """The functions strictly between ``start`` and ``end`` on the one call path of 2 to ``CHAIN_DEPTH`` calls
    (``callees(f)``: the project functions ``f`` calls); None when there is none or more than one."""
    paths: list[list[str]] = []

    def walk(f: str, path: list[str]) -> None:
        if len(path) >= CHAIN_DEPTH:
            return
        for t in sorted(set(callees(f))):
            if t == end and path:
                paths.append(list(path))
            elif t != end and t != start and t not in path:
                walk(t, path + [t])
    walk(start, [])
    return paths[0] if len(paths) == 1 else None
