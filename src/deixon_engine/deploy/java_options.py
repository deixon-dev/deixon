"""The F1 options checklist on Java, read from the Java facts.

An **option read** is a call row reading a setting by name, its first argument a string literal or a project
``static final`` constant bound to one: ``System.getProperty``, ``Boolean.getBoolean``, ``Integer.getInteger``,
``Long.getLong`` (``property``); ``System.getenv`` (``env``); any other ``get*Property`` / ``get*Prop`` call
(``key``: ``cfg.getStringProperty(PROP_INSTANCE_ID)``). Its default is the call's second argument, when
it has one. Its **tokens**: the names the call's line assigns (``defs`` rows), a field the call initialises (which a guard may
also read qualified), and for a constant argument the constant as the call writes it. An option is **listed** when a branch test (``guards`` rows) reads a token or contains
the call; its **reach** is the race candidates' state accessed on the guarded lines, and the guarding functions. The
rows have ``deploy/options.option_checklist``'s shape, so ``f1_question`` and the ``option:<name>`` answers apply.
Name matching over-approximates, as in Python: a guard is evidence, not proof.
"""
from __future__ import annotations

import re

PROPERTY = {"getProperty": "System", "getBoolean": "Boolean", "getInteger": "Integer", "getLong": "Long"}
KEY = re.compile(r"^get\w*Prop(?:erty)?$")
_FIRST = re.compile(r"\(\s*(\"(?:[^\"\\]|\\.)*\"|[A-Za-z_][\w.]*)\s*([,)])")
_KIND_ORDER = {"property": 0, "env": 1, "key": 2}


def _kind(method: str, text: str) -> str | None:
    owner = PROPERTY.get(method)
    if owner and (text.startswith(owner + ".") or text.startswith("java.lang." + owner + ".")):
        return "property"
    if method == "getenv" and (text.startswith("System.") or text.startswith("java.lang.System.")):
        return "env"
    return "key" if KEY.match(method) else None


def _constants(raw: dict) -> dict[str, list[tuple[str, str]]]:
    """A ``static final`` field bound to a string literal: its simple name -> [(class, value)]."""
    out: dict[str, list[tuple[str, str]]] = {}
    for c in raw["classes"]:
        for f in c["fields"]:
            init = (f.get("init") or "").strip()
            if f.get("static") and f.get("final") and re.fullmatch(r"\"[^\"]*\"", init):
                out.setdefault(f["name"], []).append((c["name"], init[1:-1]))
    return out


def _resolve(arg: str, fn: str, consts: dict) -> str | None:
    """The value of the constant ``arg`` names, read from ``fn``: a qualified name's own class (``C.X`` or
    ``p.C.X``); else the calling function's class or an enclosing one; else the only constant of that name."""
    owner, _, simple = arg.rpartition(".")
    hits = consts.get(simple, [])
    if owner:
        hits = [h for h in hits if h[0] == owner or h[0].endswith("." + owner)] or hits
    cls = fn.rsplit(".", 1)[0]
    while cls:
        mine = [v for k, v in hits if k == cls]
        if mine:
            return mine[0]
        cls = cls.rpartition(".")[0]
    values = {v for _, v in hits}
    return values.pop() if len(values) == 1 else None


def _default(text: str, start: int) -> str:
    """The text of the call's second argument, from the first argument's end at ``start``, or "(none)"."""
    if text[start] != ",":
        return "(none)"
    depth, i = 0, start + 1
    for i in range(start + 1, len(text)):
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch == "," and depth == 0:
            break
    return text[start + 1:i].strip() or "(none)"


def java_option_checklist(raw: dict, facts, functions: list[str] | None = None, limit: int | None = None) -> dict:
    consts = _constants(raw)
    cand = {a.state for c in facts.candidates for a in c.accesses}
    defs = raw.get("defs") or {}
    opts: dict[str, dict] = {}
    for f in raw["functions"]:
        for c in f["calls"]:
            m, text = c.get("method") or "", c.get("text") or ""
            kind = _kind(m, text)
            if kind is None:
                continue
            at = text.rfind(m + "(")
            a = _FIRST.search(text, at)
            if a is None or a.start() != at + len(m):
                continue
            arg = a.group(1)
            name = arg[1:-1] if arg.startswith('"') else _resolve(arg, f["q"], consts)
            if not name:
                continue
            o = opts.setdefault(name, {"name": name, "defs": [], "tokens": set(), "calls": set(), "guards": []})
            o["defs"].append({"kind": kind, "default": _default(text, a.end(2) - 1),
                              "defined_at": f"{f['file']}:{c['line']}", "entry": f["q"]})
            o["calls"].add(text)
            if not arg.startswith('"'):
                o["tokens"].add(arg)                  # the constant, as the call writes it
            for d in defs.get(f["file"], []):
                if d["line"] == c["line"]:
                    o["tokens"] |= {n.rsplit(".", 1)[-1] for n in d["names"]}
    for cl in raw["classes"]:
        for fd in cl["fields"]:
            for o in opts.values():
                if any(t in (fd.get("init") or "") for t in o["calls"]):
                    o["tokens"].add(fd["name"])
                    o.setdefault("fields", set()).add(fd["name"])     # a field may be read qualified too
    by_file: dict[str, list] = {}
    for f in raw["functions"]:
        by_file.setdefault(f["file"], []).append(f)
    for file, rows in (raw.get("guards") or {}).items():
        for g in rows:
            for o in opts.values():
                fields = o.get("fields", set())
                hit = any(r in o["tokens"] or r.removeprefix("this.") in o["tokens"]
                          or ("." in r and r.rsplit(".", 1)[-1] in fields) for r in g["reads"])
                if not (hit or any(t in g["text"] for t in o["calls"])):
                    continue
                fn = min((f for f in by_file.get(file, []) if f["start"] <= g["line"] <= f["end"]),
                         key=lambda f: f["end"] - f["start"], default=None)
                items = sorted({x["state"] for x in (fn or {}).get("accesses", [])
                                if g["gov"][0] <= x["line"] <= g["gov"][1] and x["state"] in cand})
                o["guards"].append({"function": fn["q"] if fn else file, "line": g["line"], "test": g["text"],
                                    "items": items})
    rows = []
    fset = set(functions or ())
    for o in opts.values():
        if not o["guards"]:
            continue
        reach = {"items": sorted({i for g in o["guards"] for i in g["items"]}),
                 "functions": sorted({g["function"] for g in o["guards"]})}
        if fset and not fset & set(reach["functions"]):
            continue
        ds = sorted(o["defs"], key=lambda d: (d["default"] == "(none)", _KIND_ORDER[d["kind"]], d["defined_at"]))
        d0 = ds[0]
        rows.append({"name": o["name"], "kind": d0["kind"], "default": d0["default"], "defined_at": d0["defined_at"],
                     "entry": d0["entry"], **({"env": o["name"]} if d0["kind"] == "env" else {}),
                     "also_defined": [dict(d) for d in ds[1:6]],
                     "guards": [{k: v for k, v in g.items() if k != "items"} for g in o["guards"][:8]],
                     "guard_count": len(o["guards"]), "reach": reach, "tier": _KIND_ORDER[d0["kind"]]})
    rows.sort(key=lambda r: (not r["reach"]["items"], r["tier"], -len(r["reach"]["items"]), -r["guard_count"],
                             r["name"]))
    shown = rows if limit is None else rows[:limit]
    return {"options": shown, "count": len(rows), "guarding_modelled_state": sum(bool(r["reach"]["items"]) for r in rows),
            "note": ("read statically from the Java facts: an option is a system property, an environment "
                     "variable or a property key (a get*Property call with a literal or constant key) that some "
                     "branch test reads; 'reach' lists the race-candidate state accessed under that branch. A guard "
                     "matched by name is evidence, not proof.")}
