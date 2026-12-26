"""Lazy split models (S3d): one splittable action, two steps, two threads.

For a splittable drift candidate, a mechanical variant of specs-R: the action split at
its located steps (read, then write) with a per-thread pc and read temps over a fixed
two-thread domain. Other actions interleave globally; specs-R's properties are
re-checked on the split. A violation is statically confirmed against the code and
carries a NOT EXECUTED test outline; a split no property observes is recorded harmless
with its bounds (two threads, one operation each).

The fixed two-thread domain (string literals, no new CONSTANT) keeps specs-R's cfg
working unchanged. Read temps capture what the read point reads in the code (the
facts at the read line), so the write step reuses stale values exactly where the code
does. The agent completes the mechanical split as in model-slice; the split lint holds
any completion to the same bar (every other definition identical; Next/Init/vars
extended only with the split's steps and state).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from ..errors import Refusal

THREADS = ("t1", "t2")
Q = '"'  # TLA+ strings quote with ", built this way to keep f-strings readable
READ_ST, WRITE_ST, DONE_ST = "r", "w", "done"


class SplitRefused(Refusal):
    """The split was refused: nothing splittable, an unsupported action shape, an
    invalid completion, or a broken base."""


def _string_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each TLA+ string literal (backslash escapes honored)."""
    spans, i, n = [], 0, len(text)
    while i < n:
        if text[i] == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            spans.append((i, min(j + 1, n)))
            i = spans[-1][1]
        else:
            i += 1
    return spans


def _in_spans(spans: list[tuple[int, int]], s: int, e: int) -> bool:
    return any(a < e and s < b for a, b in spans)


def _no_strings(text: str) -> str:
    """Text with string literals blanked (identifiers inside them are not references)."""
    out = list(text)
    for s, e in _string_spans(text):
        for i in range(s, e):
            out[i] = " " if out[i] != "\n" else "\n"
    return "".join(out)


def _idents(body: str) -> set[str]:
    from ..tla.text import identifiers
    return identifiers(_no_strings(body))


def _callsites(body: str, action: str) -> tuple[list[tuple[int, int, str | None]], bool]:
    """Whole-word occurrences of ``action`` in ``body`` with their balanced argument
    lists: (start, end, args text or None when bare), plus whether an argument list
    was unparseable. String contents never match."""
    spans = _string_spans(body)
    out, bad = [], False
    for m in re.finditer(rf"\b{re.escape(action)}\b", body):
        if _in_spans(spans, m.start(), m.end()):
            continue
        j = m.end()
        while j < len(body) and body[j] in " \t\n":
            j += 1
        if j < len(body) and body[j] == "(":
            depth, k, instr, esc = 0, j, False, False
            while k < len(body):
                ch = body[k]
                if instr:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        instr = False
                elif ch == '"':
                    instr = True
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            if depth != 0:
                bad = True
                continue
            out.append((m.start(), k + 1, body[j + 1:k]))
        else:
            out.append((m.start(), m.end(), None))
    return out, bad


def _fresh(base: str, taken: set[str]) -> str:
    cand, i = base, 2
    while cand in taken:
        cand, i = f"{base}{i}", i + 1
    return cand


def _substitute(conj: str, pairs: list[tuple[str, str]]) -> str:
    """Replace whole-word variables outside strings and primed occurrences."""
    if not pairs:
        return conj
    spans = _string_spans(conj)
    repl = dict(pairs)
    out, last = [], 0
    for m in re.finditer(r"[A-Za-z_]\w*", conj):
        name = m.group(0)
        primed = conj[m.end():m.end() + 1] == "'"
        if name in repl and not primed and not _in_spans(spans, m.start(), m.end()):
            out.append(conj[last:m.start()] + repl[name])
            last = m.end()
    out.append(conj[last:])
    return "".join(out)


def _module_idents(mod) -> set[str]:
    from ..tla.text import identifiers
    out = set(mod.definitions) | set(mod.variables) | set(mod.constants)
    for d in mod.definitions.values():
        out |= identifiers(d.body)
    return out


def _box_vars(spec_body: str) -> str | None:
    """The V in ``[][E]_V`` (a plain defined name), or None."""
    m = re.search(r"\[\]\s*\[", spec_body)
    if not m:
        return None
    depth, i = 1, m.end()
    while i < len(spec_body) and depth:
        depth += {"[": 1, "]": -1}.get(spec_body[i], 0)
        i += 1
    if depth:
        return None
    m2 = re.match(r"\s*_\s*([A-Za-z_]\w*)", spec_body[i:])
    return m2.group(1) if m2 else None


def _capture_vars(q, rfn: str, rline: int, variables: dict) -> set[str]:
    """Model variables the code reads at the read point (the facts there), through
    their bindings. These are what the read step snapshots into temps."""
    got = set()
    for var, refs in variables.items():
        for ref in refs:
            if ref.startswith("sql:"):
                continue
            if any(s.function == rfn and s.line == rline for s in q.reads(rfn, ref)):
                got.add(var)
    return got


def _def_span(mod, name: str) -> tuple[int, int]:
    """(start, end) offsets covering a definition and its comment block above (line
    comments and blanks upward to the first code line; a block comment above refuses
    in the caller, since its attachment is unclear)."""
    d = mod.definitions[name]
    lines = mod.text.splitlines(keepends=True)
    i = d.line - 1
    while i > 0 and (not lines[i - 1].strip() or
                     re.match(r"\s*\\\*", lines[i - 1])):
        i -= 1
    start = sum(len(l) for l in lines[:i])
    return start, d.body_end


def split_skeleton(root: str | Path, module: str | Path, cfg: str | Path,
                   action: str) -> dict:
    """Write the mechanical split of ``action``: per-thread read/write steps over two
    threads, with read temps for what the read point reads. Refuses when S3c reports
    no splittable drift with located points for the action, and when the action's
    shape is beyond mechanical splitting (read-only, disjunctive, multi-site, or
    referenced outside Next)."""
    from ..checker.tlc import run_sany
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module, top_level_conjuncts
    from .binding import language_of
    from .drift import drift_check, queries_for
    root = Path(root)
    for label, p in (("specs-R module", Path(module)), ("specs-R cfg", Path(cfg))):
        if not p.is_file():
            raise SplitRefused(f"{label} is not a file: {p}")
    mod, conf = load_module(module), load_cfg(cfg)
    if action not in mod.definitions:
        raise SplitRefused(f"unknown action {action!r} in {Path(module).name}")
    drift = drift_check(root, module, cfg)
    cands = [c for c in drift["candidates"]
             if c["kind"] == "splittable" and c["action"] == action and c.get("points")]
    if not cands:
        raise SplitRefused(f"no splittable drift with located points for {action}: S3d "
                           "splits S3c candidates")
    d = mod.definitions[action]
    from ..tla.text import top_level_disjuncts
    # Read-only actions never reach here: S3c pairs need writes, so no candidate
    # exists for them and the check above refuses first.
    if len(top_level_disjuncts(d.body)) > 1:
        raise SplitRefused(f"cannot split {action}: disjunctive actions split per branch, "
                           "which is not mechanical")
    if d.params and not re.fullmatch(r"\(\s*[A-Za-z_]\w*(\s*,\s*[A-Za-z_]\w*)*\s*\)", d.params):
        raise SplitRefused(f"cannot split {action}: operator-form parameters are not mechanical")
    next_name = conf.next or "Next"
    if next_name not in mod.definitions:
        raise SplitRefused("the next-state relation is not a named definition: split needs "
                           "a named Next")
    nbody = mod.definitions[next_name].body
    sites, bad_call = _callsites(nbody, action)
    if bad_call:
        raise SplitRefused(f"cannot parse an argument list at {action} in {next_name}")
    if not sites:
        raise SplitRefused(f"{action} never fires in {next_name}")
    if len(sites) > 1:
        raise SplitRefused(f"{action} appears {len(sites)} times in {next_name}: split needs "
                           "one call site")
    for name, dd in mod.definitions.items():
        if name in (action, next_name):
            continue
        if action in _idents(dd.body):
            raise SplitRefused(f"{action} is referenced in {name} (fairness, helper call): "
                               "splitting it would break that definition")
    spec = mod.definitions.get(conf.specification or "Spec")
    if spec is None:
        raise SplitRefused("no Spec definition: the split keeps Spec byte-identical")
    vars_name = _box_vars(spec.body)
    if vars_name is None or vars_name not in mod.definitions:
        raise SplitRefused("Spec is not Init /\\ [][Next]_vars with a named vars tuple")
    language = language_of(root)
    q, _ = queries_for(root, language)
    pts = cands[0]["points"]
    captured = _capture_vars(q, pts["read"]["function"], pts["read"]["line"],
                             drift["variables"])
    if not captured:
        raise SplitRefused(f"nothing bound is read at the read point "
                           f"({pts['read']['file']}:{pts['read']['line']}): no temps to split")
    taken = _module_idents(mod)
    params = [p.strip() for p in d.params[1:-1].split(",")] if d.params else []
    t = "t"
    if t in taken or t in params:
        raise SplitRefused("name clash: the spec already uses t")
    pc = "pc"
    if pc in taken:
        raise SplitRefused("name clash: the spec already uses pc")
    tmps = {}
    for var in sorted(captured):
        if f"tmp_{var}" in taken:
            raise SplitRefused(f"name clash: the spec already uses tmp_{var}")
        tmps[var] = f"tmp_{var}"
    ptmps = {}
    for p in params:
        if f"tmp_{p}" in taken or f"tmp_{p}" in tmps.values():
            raise SplitRefused(f"name clash: the spec already uses tmp_{p}")
        ptmps[p] = f"tmp_{p}"
    read_name = _fresh(f"{action}Read", taken)
    taken |= {read_name}
    write_name = _fresh(f"{action}Write", taken)
    guards, updates, frames = [], [], []
    for part in top_level_conjuncts(d.body):
        if part.startswith("UNCHANGED"):
            frames.append(part)
        elif "'" in part:
            updates.append(part)
        else:
            guards.append(part)
    # updates is non-empty whenever a candidate exists (the pair needs writes).
    dom = "{" + ", ".join(f'"{x}"' for x in THREADS) + "}"
    targs = f"({t}{', ' + d.params[1:-1] if d.params else ''})"
    conj = lambda xs: "\n    /\\ ".join(xs)  # noqa: E731 (all-leading bullets, gq1 style)
    # Read runs once per operation (pc r->w) and snapshots the captured state and the
    # call's parameters (params are fixed per call in the code, so the write step must
    # reuse the read's values, never requantify them).
    read_conj = [f"{pc}[{t}] = {Q}{READ_ST}{Q}"]
    read_conj += guards
    read_conj += [f"{tmps[v]}' = [{tmps[v]} EXCEPT ![{t}] = {v}]" for v in sorted(captured)]
    for p in params:
        read_conj.append(f"{ptmps[p]}' = [{ptmps[p]} EXCEPT ![{t}] = {p}]")
    read_conj.append(f"{pc}' = [{pc} EXCEPT ![{t}] = {Q}{WRITE_ST}{Q}]")
    read_conj.append(f"UNCHANGED <<{', '.join(mod.variables)}>>")
    read_body = conj(read_conj)
    sub = [(v, f"{tmps[v]}[{t}]") for v in sorted(captured)]
    sub += [(p, f"{ptmps[p]}[{t}]") for p in params]
    write_conj = [f"{pc}[{t}] = {Q}{WRITE_ST}{Q}"]
    write_conj += [_substitute(u, sub) for u in updates] + frames
    all_tmps = [tmps[v] for v in sorted(captured)] + [ptmps[p] for p in params]
    write_conj.append(f"UNCHANGED <<{', '.join(all_tmps)}>>")
    write_conj.append(f"{pc}' = [{pc} EXCEPT ![{t}] = {Q}{DONE_ST}{Q}]")
    write_body = conj(write_conj)
    # binding tags travel with their steps: @req/@code to both, first @at to Read and
    # last @at to Write (confirm locates one line per step); the rest is recorded dropped.
    # @at lines are copied verbatim, so occurrence/within/quoting survive intact.
    tags = d.tags
    code_line = f"@code {' '.join(tags.code)}" if tags.code else ""
    at_lines = [ln for ln in d.comment.splitlines() if re.match(r"\s*\\\*\s*@at\b", ln)]
    if len(at_lines) != len(tags.at):
        raise SplitRefused("cannot map the action's @at lines for the split steps")
    dropped = sorted({k for k, v in [("origin", tags.origin), ("ghost", tags.ghost),
                                     ("external", tags.external), ("input", tags.input),
                                     ("unknown", tags.unknown), ("inputs", tags.inputs),
                                     ("local", tags.local), ("saturation", tags.saturation),
                                     ("not-checked", tags.not_checked),
                                     ("question", tags.question)]
                      if v} | ({"bound"} if tags.bound else set()))
    # the source's origin, as plain words (a second @origin tag would replace the step's own): the placeholder
    # census counts a step as the agent's only when its source was (survey/coverage.py placeholder_census)
    source_origin = tags.origin or "agent"
    def _step_comment(at_line):
        lines = [f"\\* Mechanical split of {action} (S3d), source origin {source_origin}.", "\\* @origin generated"]
        if tags.req:
            lines.append(f"\\* @req {' '.join(tags.req)}")
        if code_line:
            lines.append(f"\\* {code_line}")
        if at_line is not None:
            lines.append(at_line.strip())
        return "\n".join(lines) + "\n"
    middles = at_lines[1:-1] if len(at_lines) > 2 else []
    read_def = (f"{_step_comment(at_lines[0] if at_lines else None)}"
                f"{read_name}{targs} ==\n    /\\ {read_body}\n")
    write_def = (f"{_step_comment(at_lines[-1] if at_lines else None)}"
                 f"{write_name}({t}) ==\n    /\\ {write_body}\n")
    text = mod.text
    edits = []
    dstart, dend = _def_span(mod, action)
    edits.append((dstart, dend, read_def + "\n" + write_def.rstrip("\n")))
    # VARIABLES: a new block after the existing declaration (SANY accepts several).
    mvars = re.search(r"(?m)^\s*VARIABLES\b(.*)$", text)
    if not mvars:
        raise SplitRefused("no VARIABLES declaration to extend")
    if mvars.group(1).strip():
        anchor = mvars.end() + 1
    else:
        rest = text[mvars.end():]
        m2 = re.match(r"\n((?:[ \t]*\S.*\n?)*)", rest)
        anchor = mvars.end() + (m2.end(1) if m2 else 1)
    new_vars = [pc] + [tmps[v] for v in sorted(captured)] + [ptmps[p] for p in params]
    edits.append((anchor, anchor,
                  f"\\* Split scaffolding, never compared to the code.\n"
                  f"\\* @ghost {' '.join(new_vars)}\n"
                  f"VARIABLES {', '.join(new_vars)}\n"))
    # vars tuple, Init, Next.
    vdef = mod.definitions[vars_name]
    m = re.search(r"<<(.*)>>", vdef.body, re.S)
    if not m:
        raise SplitRefused(f"{vars_name} is not a tuple: cannot extend it")
    vb = vdef.body_start
    edits.append((vb + m.end(1), vb + m.end(1), f", {', '.join(new_vars)}"))
    init_name = conf.init or "Init"
    if init_name not in mod.definitions:
        raise SplitRefused(f"no {init_name} definition to extend")
    idef = mod.definitions[init_name]
    iextra = [f"{pc} = [{t} \\in {dom} |-> {Q}{READ_ST}{Q}]"]
    iextra += [f"{tmps[v]} = [{t} \\in {dom} |-> {v}]" for v in sorted(captured)]
    # Param temps start at 0, never read: the read step always writes them before any
    # write step runs (pc-gated), so the value is unreachable.
    iextra += [f"{ptmps[p]} = [{t} \\in {dom} |-> 0]" for p in params]
    edits.append((idef.body_start, idef.body_end,
                  f"({mod.text[idef.body_start:idef.body_end]}) /\\ " + " /\\ ".join(iextra)))
    ndef = mod.definitions[next_name]
    s, e, args = sites[0]
    inner = f"{read_name}({t}{', ' + args if args is not None else ''}) \\/ " \
            f"{write_name}({t})"
    new_call = f"(\\E {t} \\in {dom} : {inner})"
    nstart = ndef.body_start
    edits.append((nstart + s, nstart + e, new_call))
    # module header.
    mh = re.search(r"(?m)^---- MODULE (\w+) ----", text)
    if not mh:
        raise SplitRefused("no module header to rename")
    split_name = f"{mod.name}{action}Split"
    edits.append((mh.start(1), mh.end(1), split_name))
    all_tmp_names = [tmps[v] for v in sorted(captured)] + [ptmps[p] for p in params]
    marker = (f"\\* split: action={action} pc={pc} "
              f"tmps={','.join(all_tmp_names)} "
              f"threads={','.join(THREADS)}\n")
    hend = mh.end() + (1 if text[mh.end():mh.end() + 1] == "\n" else 0)
    edits.append((hend, hend, marker))
    for srt, end, new in sorted(edits, reverse=True):
        text = text[:srt] + new + text[end:]
    from ..survey.coverage import CENSUS_LINE
    if CENSUS_LINE.search(text):
        # the split adds steps: a generated header's census line is taken afresh, as a merge takes it
        from ..skeleton.tla import with_census_line
        text = with_census_line(text)
    out = Path(module).parent / f"{split_name}.tla"
    out.write_text(text)
    from ..checker.tlc import run_sany
    sany = run_sany(out)
    if not sany.ok:
        raise SplitRefused(f"the emitter produced invalid TLA+: {'; '.join(sany.errors[:3])}")
    from ..tla.text import load_module as _load
    reasons = split_lint(mod, _load(out), conf, action)
    if reasons:
        raise SplitRefused("the emitter broke its own lint: " + "; ".join(reasons))
    return {"module": str(out), "split": split_name, "action": action,
            "steps": [read_name, write_name], "threads": list(THREADS),
            "pc": pc, "tmps": tmps, "param_tmps": ptmps,
            "bounds": {"threads": list(THREADS), "operations_per_thread": 1},
            "dropped_tags": dropped, "dropped_middle_ats": len(middles)}


def split_marker(text: str) -> dict | None:
    """The emitter's breadcrumb (``\\* split: action= pc= tmps= threads=``), or None."""
    m = re.search(r"(?m)^\s*\\\*\s*split:\s*(.*)$", text)
    if not m:
        return None
    out = {}
    for part in m.group(1).split():
        k, _, v = part.partition("=")
        out[k] = v
    if not out.get("action") or not out.get("pc"):
        return None
    out["tmps"] = out.get("tmps", "").split(",") if out.get("tmps") else []
    out["threads"] = out.get("threads", "").split(",") if out.get("threads") else []
    return out


def _norm(body: str) -> str:
    """Whitespace-collapsed outside strings (bodies compared across edits)."""
    spans = _string_spans(body)
    out, last = [], 0
    for s, e in spans + [(len(body), len(body))]:
        out.append(re.sub(r"\s+", " ", body[last:s]).strip())
        if e > s and body[s:s + 1] == '"':
            out.append(body[s:e])
        last = e
    return " ".join(x for x in out if x)


def split_lint(base, split, conf, action: str) -> list[str]:
    """Reasons a split is not a faithful variant of its base: the split action must be
    replaced by new steps, every other definition identical, Next/Init/vars extended
    only with the split's steps and state, and new state split-local. Empty passes."""
    from ..tla.text import top_level_conjuncts
    reasons = []
    next_name, init_name = conf.next or "Next", conf.init or "Init"
    tup = spec_tuple(base)
    skip = {next_name, init_name} | ({tup} if tup else set())
    removed = set(base.definitions) - set(split.definitions)
    if removed != {action}:
        reasons.append(f"definitions removed or renamed besides {action}: "
                       f"{sorted(removed - {action}) or 'none removed, ' + action + ' kept'}")
    new = sorted(set(split.definitions) - set(base.definitions))
    if not new:
        reasons.append("no split steps added")
    for name in sorted(set(base.definitions) & set(split.definitions)):
        if name in skip:
            continue
        if _norm(base.definitions[name].body) != _norm(split.definitions[name].body):
            reasons.append(f"{name} changed outside the split action")
    if tup is not None and tup in split.definitions:
        old_ids = _idents(base.definitions[tup].body)
        new_ids = _idents(split.definitions[tup].body)
        if not old_ids <= new_ids:
            reasons.append(f"{tup} lost: {sorted(old_ids - new_ids)}")
    nbase = base.definitions.get(next_name)
    nsplit = split.definitions.get(next_name)
    if nbase is None or nsplit is None:
        reasons.append(f"{next_name} missing on one side")
        nbase = None
    else:
        before = {i for i in _idents(nbase.body) if i in base.definitions}
        after = {i for i in _idents(nsplit.body) if i in split.definitions}
        if not set(new) <= after:
            reasons.append(f"split steps missing from Next: {sorted(set(new) - after)}")
        if action in after:
            reasons.append(f"{action} still fires in the split Next")
        if not (before - {action}) <= after:
            reasons.append(f"Next lost steps: {sorted((before - {action}) - after)}")
        if not after <= (before - {action}) | set(new):
            reasons.append(f"Next gained steps: {sorted(after - (before - {action}) - set(new))}")
    b, s = base.definitions.get(init_name), split.definitions.get(init_name)
    if b is None or s is None:
        reasons.append(f"{init_name} missing on one side")
    else:
        def _flat(body):
            out = set()
            for c in top_level_conjuncts(_unwrap(body)):
                inner = _unwrap(c)
                if inner != c.strip():
                    out |= {_norm(x) for x in top_level_conjuncts(inner)}
                else:
                    out.add(_norm(c))
            return out
        if not _flat(b.body) <= _flat(s.body):
            reasons.append(f"Init lost conjuncts: {sorted(_flat(b.body) - _flat(s.body))}")
    added_vars = set(split.variables) - set(base.variables)
    for name in sorted(set(split.definitions) - set(new) - skip):
        used = _idents(split.definitions[name].body) & added_vars
        if used:
            reasons.append(f"{name} uses new split state {sorted(used)}")
    actions = {n for n in base.definitions if nbase is not None and n in _idents(nbase.body)}
    for name in new:
        called = _idents(split.definitions[name].body) & set(base.definitions)
        called -= {action}
        if called & (actions - {action}):
            reasons.append(f"split step {name} calls another action: "
                           f"{sorted(called & (actions - {action}))}")
    marker = split_marker(split.text)
    if marker is None:
        reasons.append("the split marker (split: action= pc= tmps= threads=) is missing")
    elif marker.get("action") != action:
        reasons.append(f"the split marker names {marker.get('action')}, not {action}")
    return reasons


def _unwrap(body: str) -> str:
    """One balanced outer paren layer off (the emitter parenthesizes extended Init)."""
    s = body.strip()
    if not (s.startswith("(") and s.endswith(")")):
        return body
    depth = 0
    for i, ch in enumerate(s):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and i < len(s) - 1:
            return body
    return s[1:-1]


def spec_tuple(mod) -> str | None:
    """The vars-tuple name from ``Spec == Init /\\ [][Next]_vars`` (any Spec shape)."""
    spec = mod.definitions.get("Spec")
    return _box_vars(spec.body) if spec is not None else None


def check_split(root: str | Path, module: str | Path, cfg: str | Path,
                split_module: str | Path, *, service: str | None = None,
                profile: str | None = None) -> dict:
    """Run specs-R's safety properties against a split (S3d's check). A violation is
    statically confirmed against the code and returns a drift with a NOT EXECUTED test
    outline; a split no property observes is recorded harmless with its bounds.
    Liveness properties are reported not checked, never judged."""
    from ..checker.tlc import run_sany
    from ..falsify import type_invariants
    from ..refine.behaviour import _run
    from ..tla.cfg import TlcConfig, load_cfg
    from ..tla.text import load_module
    root = Path(root)
    for label, p in (("specs-R module", Path(module)), ("specs-R cfg", Path(cfg)),
                     ("split module", Path(split_module))):
        if not p.is_file():
            raise SplitRefused(f"{label} is not a file: {p}")
    sany = run_sany(split_module)
    if not sany.ok:
        raise SplitRefused(f"the split does not parse: {'; '.join(sany.errors[:3])}")
    base, split, conf = load_module(module), load_module(split_module), load_cfg(cfg)
    marker = split_marker(split.text)
    if marker is None:
        raise SplitRefused("not a split: the split marker is missing")
    if (reasons := split_lint(base, split, conf, marker["action"])):
        raise SplitRefused("the split breaks its lint:\n" + "\n".join(f"  - {r}" for r in reasons))
    from .drift import drift_check
    drift = drift_check(root, module, cfg, service, profile)
    cands = [c for c in drift["candidates"]
             if c["kind"] == "splittable" and c["action"] == marker["action"] and c.get("points")]
    if not cands:
        raise SplitRefused(f"no splittable drift for {marker['action']} now: the code or the "
                           f"binding changed since; re-run S3")
    candidate = cands[0]
    base_cfg = dict(specification=conf.specification, init=conf.init, next=conf.next,
                    constants=dict(conf.constants))
    types = type_invariants(base, conf)
    stuck = _run(base, TlcConfig(**base_cfg, invariants=list(types)), deadlock=True,
                 library=None, timeout=120)
    if stuck.outcome == "deadlock":
        raise SplitRefused("specs-R itself deadlocks: settle S1 before splitting")
    stuck = _run(split, TlcConfig(**base_cfg, invariants=list(types)), deadlock=True,
                 library=None, timeout=120)
    if stuck.outcome == "deadlock":
        raise SplitRefused("the split deadlocks: the completion is broken")
    skipped = [{"property": p, "reason": "not checked: liveness"} for p in conf.properties]
    violated = []
    for inv in conf.invariants:
        run = _run(split, TlcConfig(**base_cfg, invariants=list(types) + [inv]),
                   deadlock=False, library=None, timeout=120)
        if run.outcome == "invariant" and run.violated == inv:
            violated.append((inv, run))
    if not violated:
        rec = {"module": str(split_module), "base": str(module), "action": marker["action"],
               "verdict": "holds", "bounds": {"threads": marker["threads"],
                                              "operations_per_thread": 1},
               "candidate": candidate,
               "checked": list(conf.invariants), "skipped": skipped, "at": time.time()}
        _record_split(root, rec)
        return {"verdict": "holds", "harmless": True, "split": split.name,
                "bounds": rec["bounds"], "checked": rec["checked"], "skipped": skipped,
                "recorded": True}
    inv, run = violated[0]
    if inv in types:
        raise SplitRefused(f"the split breaks {inv} (a type bound): the completion is broken")
    return _confirmed_drift(root, base, split, conf, cfg, marker, inv, run, service,
                            profile, [v for v, _ in violated[1:]], skipped)


def _record_split(root: Path, rec: dict) -> None:
    from ..layout import state_path
    import json
    p = state_path(root, "workflow", "splits.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def _confirmed_drift(root, base, split, conf, cfg_path, marker, inv, run, service,
                     profile, others, skipped) -> dict:
    """Confirm one violation statically and render the drift, or report it unconfirmed."""
    from ..deploy.model import gil_specialisation
    from ..index.python import build_index
    from ..outline import outline_test
    from ..repro import FindingLog
    from .binding import language_of
    from .drift import runtime_for
    from ..errors import Refusal as _Refusal
    language = language_of(root)
    model, runtime = (None, "unknown") if service is None else _model_of(root, service, profile)
    subject = f"{split.name}.{inv}"
    spec, cfg = str(split.path), str(cfg_path)
    try:
        if language == "java":
            from ..confirm_java import confirm_counterexample as confirm_lang
            from ..queries import JavaQueries
            conf_out = confirm_lang(JavaQueries(root), run, spec, cfg, subject=subject)
        elif language == "go":
            from ..confirm_go import confirm_counterexample as confirm_lang
            from ..queries import GoQueries
            conf_out = confirm_lang(GoQueries(root), run, spec, cfg, subject=subject)
        elif language == "node":
            from ..confirm_node import confirm_counterexample as confirm_lang
            from ..queries import NodeQueries
            conf_out = confirm_lang(NodeQueries(root), run, spec, cfg, subject=subject)
        elif language == "lean":
            from ..confirm_lean import confirm_counterexample as confirm_lang
            from ..queries import LeanQueries
            conf_out = confirm_lang(LeanQueries(root), run, spec, cfg, subject=subject)
        else:
            from ..confirm import confirm_counterexample as confirm_lang
            index = build_index(root)
            conf_out = confirm_lang(index, run, spec, cfg, runtime=runtime,
                                    subject=subject, deployment=model,
                                    gil_profile=gil_specialisation(model) if model else None)
    except _Refusal as exc:
        return {"verdict": "violated-unconfirmed", "violated": inv, "split": split.name,
                "confirmation": None, "confirmation_id": None,
                "other_violations": others, "skipped": skipped,
                "note": f"{inv} fails on the split but confirmation refuses ({exc}): "
                        "a model-level finding, not a confirmed drift"}
    FindingLog(root).record_confirmation(conf_out)
    rec = conf_out.to_dict()
    if conf_out.verdict != "confirmed":
        return {"verdict": "violated-unconfirmed", "violated": inv, "split": split.name,
                "confirmation": rec, "confirmation_id": conf_out.id,
                "other_violations": others, "skipped": skipped,
                "note": f"{inv} fails on the split but the trace is {conf_out.verdict}: "
                        "a model-level finding, not a confirmed drift"}
    d = base.definitions.get(marker["action"], None)
    req = list(d.tags.req) if d is not None else []
    outline = outline_test(rec, language)
    return {"verdict": "violated", "violated": inv, "split": split.name,
            "confirmation": rec, "confirmation_id": conf_out.id,
            "other_violations": others, "skipped": skipped,
            "drift": {"kind": "splittable", "action": marker["action"], "req": req,
                      "confirmed": True, "blocking": True,
                      "reason": f"S3d: {inv} fails on the split and the trace confirms "
                                f"against the code ({rec.get('kind', 'race')})",
                      "outline": outline}}


def _model_of(root, service, profile):
    from ..deploy.model import python_runtime
    from ..deploy.store import DeploymentStore
    model = DeploymentStore(str(root)).load(service, profile)
    return model, python_runtime(model)

