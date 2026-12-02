"""Static confirmation of an Alloy code-model counterexample.

A temporal confirmation replays a TLC trace against threads, locks and switch
points. A structural model has none of those: its counterexample is one bad
configuration of fields after a trace of ``Op_`` steps. This module checks that
configuration against the code, statically:

1. **mapping** — every atom and field in the violating instance resolves through
   the model's ``-- @code`` tags to index symbols; anything unmapped is
   ``uncertain``, never confirmed;
2. **steps** — each trace step is attributed to the ``Op_`` whose frame it fits
   (the fields it changes), and that op's method must exist, write the fields
   the step changes, and be invocable (called in-tree, or public);
3. **refutes** — a violation that needs a write nothing performs, or a state a
   coded guard makes impossible, is ``refuted`` (closed-world over the index).

Verdicts: ``confirmed`` (everything mapped and reachable), ``refuted`` (a
contradiction with zero unknowns — an unknown beats a local contradiction),
``uncertain`` (the default). No ``by_runtime``: structural verdicts do not vary
by runtime. Op-sequence adjacency (whether two consecutive ops are ever called
in that order) is beyond the per-op bound and recorded under ``not_checked``.
"""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

from .alloy.text import AlloyModel, load_model
from .confirm import Check, Confirmation, ConfirmRefused
from .errors import Refusal

KINDS = ("mapping", "reachability", "effects", "shape")

NOT_CHECKED = ("op-sequence adjacency beyond the per-op bound: consecutive attributed ops are "
               "each checked invocable, never checked called in that order")


class ConfirmAlloyRefused(Refusal):
    """The Alloy counterexample cannot be confirmed statically as given."""


def _sig_name(label: str) -> str:
    return label[5:] if label.startswith("this/") else label


def trace_states(instance: dict) -> list[tuple[str, dict[str, list[str]]]]:
    """The State-trace of an instance: [(atom, {field: [values]})] in order.

    Skeleton-trace models (``skeleton/alloy.py``) order ``State`` with
    ``util/ordering``; the order comes from its ``First``/``Next`` relations.
    A model with no ordered ``State`` sig has no trace here (``[]``).
    """
    sigs = {_sig_name(k): [t[0] for t in v] for k, v in (instance.get("sigs") or {}).items()}
    fields: dict[str, dict[str, list[list[str]]]] = {}
    first, nxt = None, {}
    for k, ts in (instance.get("fields") or {}).items():
        sig, _, f = _sig_name(k).rpartition(".")
        if "/" in sig:
            if f == "First" and ts:
                first = ts[0][-1]
            elif f == "Next":
                nxt = {t[-2]: t[-1] for t in ts}
            continue
        fields.setdefault(sig, {})[f] = ts
    order = [first] if first else []
    while order and order[-1] in nxt and nxt[order[-1]] not in order:
        order.append(nxt[order[-1]])
    if "State" not in sigs or len(order) < 1:
        return []
    out = []
    for a in order:
        vals: dict[str, list[str]] = {}
        for f, ts in fields.get("State", {}).items():
            vals[f] = ["->".join(t[1:]) for t in ts if t and t[0] == a]
        out.append((a, vals))
    return out


def op_frames(model: AlloyModel) -> dict[str, set[str]]:
    """Each ``Op_`` predicate's framed (unchanged) fields, from ``s2.<f> = s.<f>`` lines."""
    frames: dict[str, set[str]] = {}
    for p in model.of("pred"):
        if not p.name.startswith("Op_"):
            continue
        # a frame line is exactly `s2.f = s.f` (then `and`/end-of-line): the
        # lookahead keeps `s2.items = s.items + e` (a change) out of the frame
        frames[p.name] = set(re.findall(r"s2\.(\w+)\s*=\s*s\.\1(?=\s*(?:and\b|$))", p.body,
                                        flags=re.MULTILINE))
    return frames


def code_refs(model: AlloyModel) -> dict[str, list[str]]:
    """Paragraph name -> its ``-- @code`` refs (facts, preds, and the trace fact's op cites)."""
    return {p.name or p.kind: list(p.tags.code) for p in model.paragraphs if p.tags.code}


def op_param_names(model: AlloyModel) -> dict[str, list[str]]:
    """Op_ name -> its non-State/Thread params (a parametric op can run vacuously)."""
    out: dict[str, list[str]] = {}
    for p in model.of("pred"):
        if not p.name.startswith("Op_"):
            continue
        head = model.text[p.start:p.end].split("{", 1)[0]
        m = re.search(r"\[(.*)\]", head, re.S)
        params = []
        if m:
            for part in m.group(1).split(","):
                bits = part.split(":")
                if len(bits) == 2 and bits[0].strip() not in ("s", "s2", "t"):
                    params.append(bits[0].strip())
        out[p.name] = params
    return out


_VARIANT_SUFFIXES = {"throw", "throws", "throwing", "raising", "fail", "failing", "failure", "error",
                     "retry", "partial", "interrupt", "interrupted", "cancelled"}


def _resolve_op_method(index, cls: str, short: str) -> tuple[str | None, str]:
    """The method an op names: exact, else the stem of a ``_<variant>`` suffix.

    ``Op_unregister_throw`` reads as ``unregister`` + a throw-path variant, named in the
    returned suffix; anything outside the fixed variant vocabulary resolves exactly or not
    at all (``Op_add_all`` never silently means ``add``). (None, tried) when nothing resolves.
    """
    sym = index.resolve(f"{cls}.{short}")
    if sym is not None and sym.kind in ("method", "function"):
        return short, ""
    if "_" in short:
        stem, _, suffix = short.rpartition("_")
        if suffix in _VARIANT_SUFFIXES:
            sym = index.resolve(f"{cls}.{stem}")
            if sym is not None and sym.kind in ("method", "function"):
                return stem, suffix
    return None, short


def _class_of(index, refs: list[str]) -> tuple[str | None, list[Check]]:
    """The one class the resolved method refs share, else (None, [uncertain checks])."""
    checks: list[Check] = []
    owners: dict[str, str] = {}
    for ref in refs:
        sym = index.resolve(ref)
        if sym is None:
            checks.append(Check("mapping", "uncertain",
                                f"-- @code cites {ref}, which resolves to nothing in the code index",
                                {"ref": ref}))
            continue
        if sym.kind not in ("method", "function"):
            checks.append(Check("mapping", "uncertain",
                                f"-- @code cites {ref}, which is a {sym.kind}, not a method",
                                {"ref": ref, "kind": sym.kind}))
            continue
        owner = sym.name.rsplit(".", 1)[0]
        osym = index.resolve(owner)
        if osym is None or osym.kind != "class":
            checks.append(Check("mapping", "uncertain",
                                f"-- @code cites {ref}, whose owner {owner} is not a class",
                                {"ref": ref}))
            continue
        owners[osym.name] = ref
    if checks:
        return None, checks
    if len(set(owners)) != 1:
        return None, [Check("mapping", "uncertain",
                            "-- @code cites methods of several classes "
                            f"({', '.join(sorted(owners))}); one confirmation covers one class",
                            {"owners": sorted(owners)})]
    [(cls, _)] = owners.items()
    return cls, []


def _class_states(facts, cls: str) -> dict[str, set[str]]:
    """Attribute -> qualified states, from every access naming the class's states.

    Owner-based, not location-based: a subclass method writing an
    inherited field, or any reader of the attribute, confirms it exists. Only
    the mapping reads this; writes are still attributed per method.
    """
    out: dict[str, set[str]] = {}
    prefix = cls + "."
    for d in (facts.functions or {}).values():
        for a in d.get("accesses", []) or []:
            st = a.get("state", "")
            if st.startswith(prefix):
                out.setdefault(st.rsplit(".", 1)[-1], set()).add(st)
    return out


def _writes_of(facts, qualified: set[str]) -> list[tuple[str, int]]:
    """(function, line) of every write to one of the qualified states, anywhere in the index."""
    out = []
    for q, d in (facts.functions or {}).items():
        for a in d.get("accesses", []) or []:
            if a.get("state") in qualified and a.get("rw") == "write":
                out.append((q, a.get("line")))
    return out


def _callers_of(facts, method: str) -> list[tuple[str, int]]:
    """(function, line) of every resolved in-tree call of the method."""
    out = []
    for q, d in (facts.functions or {}).items():
        for c in d.get("calls", []) or []:
            if method in (c.get("targets") or []):
                out.append((q, c.get("line")))
    return out


_CMP = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b,
        ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
        ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b}


def _early_return_guards(tree: ast.Module, cls_short: str, meth_short: str) -> list[tuple[str, str, int]]:
    """(field, test-source, line) of early-return single-field literal guards in the method.

    Only this shape: ``if <self.f | f> <cmp> <int literal>: return ...`` with a
    body of exactly one ``return``. Anything richer is not a refute (F5's fence).
    """
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != cls_short:
            continue
        for item in node.body:
            if not isinstance(item, ast.FunctionDef) or item.name != meth_short:
                continue
            for st in ast.walk(item):
                if not isinstance(st, ast.If) or len(st.body) != 1 or \
                        not isinstance(st.body[0], ast.Return):
                    continue
                t = st.test
                if not isinstance(t, ast.Compare) or len(t.ops) != 1 or len(t.comparators) != 1:
                    continue
                if type(t.ops[0]) not in _CMP or not isinstance(t.comparators[0], ast.Constant) or \
                        not isinstance(t.comparators[0].value, int):
                    continue
                recv = t.left
                if isinstance(recv, ast.Attribute) and isinstance(recv.value, ast.Name) and \
                        recv.value.id == "self":
                    out.append((recv.attr, ast.unparse(t), st.lineno))
                elif isinstance(recv, ast.Name):
                    out.append((recv.id, ast.unparse(t), st.lineno))
    return out


def _partial_premise(tree: ast.Module, cls_short: str, short: str, changed: set[str],
                     mapped: dict, accesses: list) -> str | None:
    """An interrupt premise for a partial-path op, or None.

    An ``async`` method whose claimed (``changed``) writes precede an ``await``
    with further self-field writes after it models a throw/interrupt path
    (an unregister): confirmed modulo that premise, recorded, never silent.
    Sync methods stay out (any call may raise — would spam every helper call).
    """
    fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls_short:
            fn = next((m for m in node.body
                       if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == short), None)
    if fn is None or not isinstance(fn, ast.AsyncFunctionDef):
        return None
    awaits = sorted(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Await))
    if not awaits:
        return None
    want = set().union(*[mapped[f] for f in changed if f in mapped]) if changed else set()
    ew = [a.get("line", 0) for a in accesses
          if a.get("rw") == "write" and a.get("state") in want]
    ow = [(a.get("line", 0), a.get("state")) for a in accesses
          if a.get("rw") == "write" and a.get("state") not in want
          and isinstance(a.get("state"), str) and "." in (a.get("state") or "")]
    if not ew:
        return None
    first, rest = min(ew), sorted((ln, st) for ln, st in ow if ln is not None)
    hit = [(ln, st) for ln, st in rest if any(first < a < ln for a in awaits)]
    if not hit:
        return None
    ln, st = hit[0]
    return (f"{short} is async: the op claims only {{{', '.join(sorted(changed))}}} but the method "
            f"also writes {st} after an await (line {ln}); confirmed modulo the op modeling an "
            f"interrupted (throw-path) run")


def _eval_guard(test: str, field: str, value: int) -> bool | None:
    """The guard test on a pre-state value (ints only); None when not evaluable.

    The test must name ``field`` (``self.f`` or ``f``): a value is never
    evaluated against another field's test.
    """
    try:
        tree = ast.parse(test, mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(tree, ast.Compare) or type(tree.ops[0]) not in _CMP:
        return None
    left = tree.left
    names = isinstance(left, ast.Attribute) and isinstance(left.value, ast.Name) and \
        left.value.id == "self" and left.attr == field
    names = names or (isinstance(left, ast.Name) and left.id == field)
    if not names or not isinstance(tree.comparators[0], ast.Constant):
        return None
    return _CMP[type(tree.ops[0])](value, tree.comparators[0].value)


def _scope_of(command_text: str, bitwidth: int) -> str:
    m = re.search(r"\bfor\b(.+)$", command_text or "")
    scope = m.group(1).strip() if m else "default scope"
    # the helper reports bitwidth -1 when the command types no Int; print nothing then
    return f"{scope}; {bitwidth} Int" if bitwidth and bitwidth > 0 else scope


def _int_of(values: list[str]) -> int | None:
    if len(values) != 1:
        return None
    try:
        return int(values[0])
    except ValueError:
        return None


def confirm_alloy_instance(index, facts, model: str | Path, label: str, *,
                           timeout: float = 300) -> Confirmation:
    """Statically confirm the counterexample to ``label`` in the Alloy code model.

    Runs ``check_alloy`` (mode ``"code"``), maps the violating instance through
    the model's ``-- @code`` tags, attributes each trace step to an ``Op_`` by
    its frame, and checks every step against the index. Raises
    ``ConfirmAlloyRefused`` when the label names no violated check (nothing to
    confirm) and ``LintRejected``/``SpecError`` from the check itself.
    """
    from .index.lean_text import is_weak_facts
    if facts is None:
        raise ConfirmRefused("confirmation needs elaborated facts but no facts were provided — "
                             "re-run with facts present")
    if is_weak_facts(facts):
        raise ConfirmRefused("these facts were read as text (weak grade: proposes only): confirmation "
                             "needs elaborated facts — have the tree's owner export them (option D step 2) "
                             "and re-run")
    from .gates import check_alloy
    path = Path(model)
    text = path.read_text()
    _, commands = check_alloy(path, profile="none", neighbours={}, mode="code", timeout=timeout)
    cmd = next((c for c in commands if c.label == label and c.check), None)
    if cmd is None:
        raise ConfirmAlloyRefused(f"{path.name} has no check named {label!r}")
    if not cmd.counterexample or not cmd.instance:
        raise ConfirmAlloyRefused(f"check {label} of {path.name} has no counterexample; nothing to confirm")
    scope = _scope_of(cmd.command, cmd.bitwidth)
    parsed = load_model(path)
    checks: list[Check] = []
    refs = [r for rs in code_refs(parsed).values() for r in rs]
    cls, bad = _class_of(index, refs)
    checks.extend(bad)
    states = trace_states(cmd.instance)
    if not states:
        checks.append(Check("shape", "uncertain",
                            "the instance carries no ordered State trace; only skeleton-trace models "
                            "(util/ordering over State) are confirmed", {}))
    mapped: dict[str, set[str]] = {}
    if cls is not None and states:
        all_fields = sorted({f for _, vals in states for f in vals})
        states_map = _class_states(facts, cls)
        for f in all_fields:
            if f not in states_map:
                checks.append(Check("mapping", "uncertain",
                                    f"State.{f} has no attribute in {cls}: no method of the class "
                                    "reads or writes it", {"field": f}))
            else:
                mapped[f] = states_map[f]
        if mapped and len(mapped) == len(all_fields):
            checks.append(Check("mapping", "pass",
                                f"every State field maps to {cls}: "
                                + ", ".join(f"{f} -> {sorted(q)[0]}" for f, q in sorted(mapped.items())),
                                {"fields": sorted(mapped)}))
    frames = op_frames(parsed)
    op_changed = {op: ({f for _, vals in states for f in vals} - fr) for op, fr in frames.items()}
    op_params = op_param_names(parsed)
    cited_shorts = {r.rsplit(".", 1)[-1] for r in refs}
    trees: dict[str, ast.Module] = {}
    attributed = 0
    assumptions: list[str] = []
    for i in range(len(states) - 1):
        pre_a, pre = states[i]
        post_a, post = states[i + 1]
        changed = sorted(f for f in set(pre) | set(post) if pre.get(f) != post.get(f))
        if not changed:
            # a stutter attributes only to the one all-frame op, and only when no
            # parametric op could have run vacuously; anything else stays an unattributed pass
            still = sorted(op for op, ch in op_changed.items() if not ch)
            vacuous = any(op_params.get(op) for op in op_changed if op_changed[op])
            if len(still) == 1 and not vacuous:
                op = still[0]
            else:
                checks.append(Check("shape", "pass",
                                    f"step {i} ({pre_a} -> {post_a}): stutter, no field changes",
                                    {"step": i}))
                continue
            cands = [op]
        else:
            cands = sorted(op for op, ch in op_changed.items() if ch == set(changed))
        if changed and len(cands) != 1:
            why = "no Op_ frame changes exactly" if not cands else "several Op_ frames change"
            checks.append(Check("shape", "uncertain",
                                f"step {i} ({pre_a} -> {post_a}) changes {{{', '.join(changed)}}}; {why} "
                                f"that set ({', '.join(cands) or 'none'})",
                                {"step": i, "changed": changed}))
            continue
        op = cands[0]
        short = op[3:]
        checks.append(Check("shape", "pass", f"step {i} ({pre_a} -> {post_a}) runs {op} (frame fit)",
                            {"step": i, "op": op}))
        attributed += 1
        if cls is None:
            continue
        short, variant = _resolve_op_method(index, cls, short)
        if short is None:
            checks.append(Check("mapping", "uncertain",
                                f"{op} names no method of {cls}"
                                + (f" (tried {variant})" if variant else ""), {"op": op}))
            continue
        method = f"{cls}.{short}"
        msym = index.resolve(method)
        if variant:
            checks.append(Check("mapping", "pass",
                                f"{op} read as {method} ({variant}-path variant)", {"op": op}))
        if short not in cited_shorts:
            checks.append(Check("mapping", "uncertain",
                                f"step {i} runs {op}, outside the Trace's -- @code cites",
                                {"step": i, "op": op}))
        fn = (facts.functions or {}).get(method, {})
        written = {a.get("state") for a in fn.get("accesses", []) or [] if a.get("rw") == "write"}
        if not changed:
            # the soundness dual: an attributed stutter's method must write nothing modeled
            extra = sorted(f for f, q in mapped.items() if q & written)
            if extra:
                checks.append(Check("effects", "uncertain",
                                    f"step {i} changes nothing but {method} writes "
                                    f"{{{', '.join(extra)}}}: the op frames what the code changes",
                                    {"step": i, "method": method}))
            else:
                checks.append(Check("effects", "pass",
                                    f"step {i}: {method} writes nothing modeled (omission as coded)",
                                    {"step": i, "method": method}))
        if all(f in mapped and mapped[f] & written for f in changed):
            checks.append(Check("effects", "pass",
                                f"step {i}: {method} writes {{{', '.join(changed)}}}",
                                {"step": i, "method": method}))
        for f in changed:
            if f not in mapped:
                continue                      # already uncertain under mapping
            if not _writes_of(facts, mapped[f]):
                checks.append(Check("effects", "refuted",
                                    f"step {i} needs a write to {sorted(mapped[f])[0]}, which nothing "
                                    "in the indexed tree writes (closed-world over the index)",
                                    {"step": i, "field": f}))
            elif not (mapped[f] & written):
                sites = "; ".join(f"{q}:{ln}" for q, ln in _writes_of(facts, mapped[f])[:3])
                checks.append(Check("effects", "uncertain",
                                    f"step {i} changes {f}, which {method} never writes "
                                    f"(written at {sites})", {"step": i, "field": f}))
        callers = _callers_of(facts, method)
        if callers or not short.startswith("_"):
            checks.append(Check("reachability", "pass",
                                f"{method} is invocable"
                                + (f" (called at {callers[0][0]}:{callers[0][1]})" if callers
                                   else " (public)"), {"method": method}))
        else:
            checks.append(Check("reachability", "uncertain",
                                f"{method} is private and never called in the indexed tree",
                                {"method": method}))
        if msym.file not in trees:
            try:
                trees[msym.file] = index.source_ast(msym.file)
            except Exception:                            # noqa: BLE001 - unparsed file: no guard refute
                trees[msym.file] = None
        tree = trees[msym.file]
        if tree is not None:
            cls_short = cls.rsplit(".", 1)[-1]
            if changed:
                prem = _partial_premise(tree, cls_short, short, set(changed), mapped,
                                        fn.get("accesses", []) or [])
                if prem is not None and prem not in assumptions:
                    assumptions.append(prem)
            for gf, test, line in _early_return_guards(tree, cls_short, short):
                v = _int_of(pre.get(gf, []))
                if v is None:
                    continue
                if _eval_guard(test, gf, v) is True and post != pre:
                    checks.append(Check("effects", "refuted",
                                        f"{method}:{line} returns early when `{test}`; the pre-state has "
                                        f"{gf} = {v}, so the step to {post_a} cannot run",
                                        {"step": i, "guard": test, "line": line}))
    n_refuted = sum(1 for c in checks if c.status == "refuted")
    n_uncertain = sum(1 for c in checks if c.status == "uncertain")
    if n_refuted and not n_uncertain:
        verdict = "refuted"
    elif n_uncertain or not attributed:
        verdict = "uncertain"
    else:
        verdict = "confirmed"
    reasons = [f"within scope {scope}: {len(states)}-state trace, {attributed} attributed step(s)"]
    reasons += [c.reason for c in checks if c.status != "pass"]
    cid = hashlib.sha256((text + "\n" + label).encode()).hexdigest()[:12]
    return Confirmation(id=cid, subject=path.stem, violated=label, outcome="counterexample",
                        runtime="none", verdict=verdict, reasons=reasons, schedule=[], locations={},
                        preemptions=[], effects=checks, variables=[], assumptions=assumptions, uncertain=[],
                        depends_on=[], by_runtime={}, not_checked=[NOT_CHECKED],
                        evidence="statically confirmed" if verdict == "confirmed" else "",
                        kind="structural",
                        kind_reason="a field configuration, not a schedule: no thread runs it")
