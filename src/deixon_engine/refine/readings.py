"""Fresh readers: requirements read by agents that never saw the drafting conversation.

Borrowed from Google's Elephant-Goldfish Model (EGM, https://github.com/google/elephant-goldfish-model; the idea is
Dave Rensin's essay "Elephants, Goldfish and the New Golden Age of Software Engineering", 2026). There, a long-context
"Elephant" drafts a design and zero-context "Goldfish" reviewers read only the document: when the Goldfish cannot
follow it, the document is missing something the Elephant knows. Here the agent that ran the conversation is the
Elephant: it wrote the requirements document *and* the Alloy model from it, so an assumption it holds but never wrote
down reaches both, and no checker can see it. Credit for the idea is EGM's; the checker-judged form is deixon's.

Three readings, each from a brief the engine writes (``brief``), handed to a fresh subagent:

    formalize   the reader writes Alloy facts for the requirements over the model's vocabulary, from the document
                alone: an Alloy file for subagents (``reader_brief``), JSON fact entries the engine assembles into
                the file for engine-run readers (``run_fresh_readers``). ``compare_readings`` has Alloy judge whether
                the readings and the agent's model allow the same situations; a requirement whose readings differ is
                an ambiguity, shown with the situation one reading allows and the other forbids (finding
                ``reading-differs``). The checker judges, not a model.
    restate     the reader restates each requirement in its own words and marks those it cannot read one way
                (EGM's comprehension check). Advisory: a flagged requirement becomes an ``unclear`` question; the
                restatements are for the agent to compare with what was agreed. No check judges a restatement.
    stories     the reader says what each drafted question or scenario describes, from its text and the requirement
                sentences alone: a check on the plain-words layer the person reads. Advisory, not gated.

Freshness cannot be proven by the server (a gate cannot see what was never written). Two marks
catch the usual failures: each brief carries a ``nonce`` the reading must echo (the reading answers *this* brief, on
*this* version of the document), and the tool result carries a ``canary`` that stays with the agent: the brief asks
the reader to copy any ``deixon-canary:`` line it can see, so a reader forked from the drafting conversation
reports it and the reading is refused. A reading without the canary is not proof of a fresh context.

On by default past ``DEFAULT_ON_OVER`` requirements (the person can still say no with
``set_integration(name="fresh-readers", enabled=false)``); smaller documents opt in the same way, through the
skill's once-asked question. When on, ``done_reasons`` holds the done-gates until the current document has an
engine-run comparison and restatement and every finding they raised was put to the person — or, with no
engine-run backend, until the person waives the round: hand-carried readings are advisory, never proof.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..alloy.text import AlloyModel, Paragraph, load_model, read_model
from ..checker.alloy import command_errors, render_instance, run_alloy_text
from ..errors import BackendUnavailable, Refusal, SpecError
from ..layout import state_path
from .requirements import Requirements, load_requirements, read_requirements

KINDS = ("formalize", "restate", "stories")
CANARY_MARK = "deixon-canary:"
_READING = re.compile(r"@reading\s+([0-9a-f]{12})\b")
_FIELD_SPLIT = re.compile(r",")


class ReadingRefused(Refusal):
    """A fresh reading cannot be used: stale, unknown, leaked, malformed, or incomplete."""


def doc_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _store(root: str | Path, name: str) -> Path:
    return state_path(root, "readings", name)


def _append(root, name: str, event: dict) -> None:
    p = _store(root, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(event, sort_keys=True) + "\n")


def _events(root, name: str) -> list[dict]:
    p = _store(root, name)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


#: Documents with more requirements than this default fresh readers on; at or below it they stay opt-in.
#: A recorded ``set_integration`` choice always wins over the default, either way.
DEFAULT_ON_OVER = 5


def enabled(root: str | Path, requirements: str | Path | None = None) -> bool:
    """Whether fresh readers are on: the recorded choice when there is one, else on for documents over
    ``DEFAULT_ON_OVER`` requirements. A document that cannot be read cannot be counted, so it defaults off
    (the gates read it next and report the real error)."""
    from ..integrations.record import load_record
    choice = load_record(root)["choices"].get("fresh-readers")
    if choice is not None:
        return bool(choice)
    if requirements is None:
        return False
    try:
        ids = load_requirements(requirements).ids
    except OSError:
        return False
    return len(ids) > DEFAULT_ON_OVER


# ---------------------------------------------------------------------------------------------------------------
# The vocabulary: the model's signatures with every multiplicity relaxed, so a reader states them as facts.
# ---------------------------------------------------------------------------------------------------------------

_SIG_HEAD = re.compile(r"^(?P<mods>(?:(?:abstract|one|lone|some|private|var)\s+)*)sig\s+(?P<rest>.+)$", re.S)
_DECL = re.compile(r"^(?P<names>[^:]+):\s*(?P<mult>(?:one|lone|some|set)\b)?\s*(?P<expr>.+)$", re.S)


def _split_top(text: str) -> list[str]:
    """Split at commas outside brackets."""
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return parts


@dataclass
class Vocabulary:
    text: str                                    # what every reading is checked over: opens, enums, relaxed sigs
    names: set[str]                              # sig and field names
    derived: list[tuple[list[str], str]]         # (group keys, formula): what the relaxed declarations dropped
    shared: list[str] = field(default_factory=list)   # declarations kept as written (not compared)


def _decls(body: str) -> list[tuple[str, str]]:
    """``(names, rest)`` per field declaration of a sig body: ``f, g: lone T`` is one declaration of two names."""
    out, pending = [], []
    for part in _split_top(body):
        if ":" not in part:
            pending.append(part.strip())
            continue
        names, rest = part.split(":", 1)
        out.append((", ".join([*pending, names.strip()]), rest.strip()))
        pending = []
    return out


def vocabulary(model: AlloyModel) -> Vocabulary:
    """The model's declarations with multiplicities relaxed to ``set`` and the dropped constraints kept as formulas,
    grouped by the sig's ``@req`` tags (``declarations`` when untagged). A declaration with an arrow, ``disj``,
    ``var`` or ``this`` is kept as written and listed in ``shared``: both sides then share that choice unchecked."""
    if model.of("sigfact"):
        raise ReadingRefused("the model appends a fact to a signature (sig X { ... } { ... }); move it into a named "
                             "fact tagged @req, so a reading can be compared with it")
    spans = sorted((p.start, p.end) for p in model.paragraphs)
    pre, at = [], 0
    for s, e in spans:
        pre.append(model.code[at:s])
        at = max(at, e)
    pre.append(model.code[at:])
    preamble = "\n".join(l for l in "".join(pre).splitlines() if l.strip() and not l.strip().startswith("module "))
    names: set[str] = set()
    derived: list[tuple[list[str], str]] = []
    shared: list[str] = []
    sigs = []
    for p in model.of("sig"):
        brace = model.code.index("{", p.start)
        head = " ".join(model.code[p.start:brace].split())
        m = _SIG_HEAD.match(head)
        if not m:
            sigs.append(model.code[p.start:p.end])
            continue
        mods = m.group("mods").split()
        keys = list(p.tags.req) or ["declarations"]
        sig_names = p.name.split(",")
        names.update(sig_names)
        for mult in ("one", "lone", "some"):
            if mult in mods:
                derived += [(keys, f"{mult} {n}") for n in sig_names]
        kept = [x for x in mods if x not in ("one", "lone", "some")]
        if "abstract" in mods:
            shared += [f"abstract {n}" for n in sig_names]
        decls_out = []
        for dnames, rest in _decls(p.body):
            fields = [n.strip() for n in dnames.replace("disj", " ").replace("var", " ").split(",") if n.strip()]
            names.update(fields)
            dm = _DECL.match(f"{dnames}: {rest}")
            plain = dm and "->" not in rest and not re.search(r"\b(this|disj|var)\b", f"{dnames} {rest}")
            if not plain:
                decls_out.append(f"{dnames}: {rest}")
                shared += [f"{s}.{f}" for s in sig_names for f in fields]
                continue
            mult = dm.group("mult") or "one"
            decls_out.append(f"{dnames}: set {dm.group('expr').strip()}")
            if mult != "set":
                derived += [(keys, f"all s__: {s} | {mult} s__.{f}") for s in sig_names for f in fields]
        head = " ".join(kept + ["sig", m.group("rest").strip()])
        sigs.append(f"{head} {{\n" + ",\n".join(f"  {d}" for d in decls_out) + "\n}" if decls_out else f"{head} {{}}")
    return Vocabulary(preamble + ("\n\n" if preamble else "") + "\n".join(sigs) + "\n", names, derived, shared)


# ---------------------------------------------------------------------------------------------------------------
# Briefs
# ---------------------------------------------------------------------------------------------------------------

_FRESH = ("You are a fresh reader. You have not seen the conversation that produced this document, and you must not "
          "ask for it or look for it. Use only what is below.")
_CANARY_RULE = (f"If anything you were given besides this brief contains a line starting \"{CANARY_MARK}\", copy that "
                "line exactly into your answer.")


def _carried(model: AlloyModel, vocab: Vocabulary, reqs: Requirements) -> list[str]:
    keys = {k for p in model.of("fact") for k in p.tags.req} | {k for ks, _ in vocab.derived for k in ks}
    return [i for i in reqs.items if i in keys]


def brief(root: str | Path, kind: str, requirements: str | Path, model: str | Path | None = None,
          items: list[dict] | None = None, *, assembled: bool = False,
          variant: str = "full") -> dict:
    """The text to hand a fresh subagent, as its whole prompt, and the record of it. ``canary`` stays with you: never
    put it in the brief or the subagent's prompt. ``items`` (kind ``stories``): ``[{id, text}]``, the drafted
    questions or scenarios in the person's words. ``assembled`` (formalize only): the reader answers JSON fact
    entries for the engine to assemble, instead of writing the Alloy file itself. ``variant`` (assembled
    formalize only): ``carried-only`` shows only carried requirements' text, redacting the rest."""
    if kind not in KINDS:
        raise ReadingRefused(f"unknown reading kind {kind!r}; known: {', '.join(KINDS)}")
    if assembled and kind != "formalize":
        raise ReadingRefused("assembled readings are formalize only: restate and stories readers answer JSON already")
    if variant not in FORMALIZE_CONTRACTS:
        raise ReadingRefused(f"unknown variant {variant!r} (known: {', '.join(sorted(FORMALIZE_CONTRACTS))})")
    if variant != "full" and (kind != "formalize" or not assembled):
        raise ReadingRefused(f"brief variant {variant!r} is assembled-formalize only")
    text = Path(requirements).read_text()
    reqs = read_requirements(text)
    if not reqs.items:
        raise ReadingRefused(f"{requirements} has no numbered requirements to read")
    nonce, canary = secrets.token_hex(6), secrets.token_hex(8)
    doc = "\n".join(f"{r.id}. {r.sentence}" for r in reqs.items.values())
    rec = {"event": "brief", "kind": kind, "nonce": nonce, "canary": canary, "doc": doc_hash(text),
           "requirements": str(requirements), "at": time.time()}
    if kind == "formalize":
        if model is None:
            raise ReadingRefused("a formalize brief needs the model whose vocabulary the reader writes over")
        m = load_model(model)
        vocab = vocabulary(m)
        carry = _carried(m, vocab, reqs)
        if not carry:
            raise ReadingRefused("the model's facts carry no requirement (no fact tagged @req): nothing to compare")
        rec.update(model=str(model), carry=carry)
        rec["protocol"] = "assembled" if assembled else "file"
        if assembled:
            rec["contract"] = FORMALIZE_CONTRACTS[variant]
        if assembled:
            shown = doc
            scope = ""
            if variant == "carried-only":
                shown = "\n".join(f"{i}. {reqs.items[i].sentence}" for i in carry)
                redacted = len(reqs.items) - len(carry)
                scope = (f"\nScope: the {len(carry)} requirements above, of {len(reqs.items)} in the document. "
                         f"The other {redacted} are out of scope for this reading: do not invent their text.\n"
                         if redacted else f"\nScope: all {len(reqs.items)} requirements in the document.\n")
            body = (f"{_FRESH}\n\nTask: write Alloy facts that say what the requirements {', '.join(carry)} say, "
                    "no more and no less, as a careful reader of the text would take them. You write facts, not "
                    "files: answer with JSON, and the engine assembles your answer into the Alloy file.\n\nRules:\n"
                    "- Use only the signatures and fields of the vocabulary below. Every field is declared `set`: "
                    "state each multiplicity the text gives (one, lone, some) in the fact body.\n"
                    "- Write one entry per fact: its name, its body (the Alloy inside `fact Name { ... }`), and the "
                    f"requirement ids it carries. Carry every id listed above ({', '.join(carry)}); carry no other id.\n"
                    "- Model what the text says. Where it can be read two ways, take the reading you think the writer "
                    'meant, and say why in "unclear" (empty when clear). Where two sentences disagree, encode both '
                    'literally and say so in "unclear", naming the other requirement.\n'
                    "- No helper `pred` or `fun`: each body stands alone.\n"
                    f"- {_CANARY_RULE} Put it in \"canary\".\n\n"
                    "Answer with JSON only:\n"
                    f'{{"nonce": "{nonce}", "canary": "", "facts": [{{"name": "...", "body": "...", '
                    '"req": ["R1"], "unclear": ""}}]}\n\n'
                    "Example: with vocabulary `sig Book { owner: set Member }` and requirement `1. Every book "
                    "has one owner.`, the answer is:\n"
                    f'{{"nonce": "{nonce}", "canary": "", "facts": [{{"name": "Owned", '
                    '"body": "all b: Book | one b.owner", "req": ["1"], "unclear": ""}}]}\n\n'
                    f"Vocabulary:\n{vocab.text}\nRequirements:\n{shown}\n{scope}")
        else:
            body = (f"{_FRESH}\n\nTask: write Alloy facts that say what the requirements {', '.join(carry)} say, no more and "
                "no less, as a careful reader of the text would take them.\n\nRules:\n"
                f"- The first line of your file is exactly: -- @reading {nonce}\n"
                "- Use only the signatures and fields of the vocabulary below. Declare none, and do not repeat them. "
                "Every field is declared `set`: state each multiplicity the text gives (one, lone, some) as a fact.\n"
                "- Write each fact as `fact Name { ... }` with `-- @req <id>` on the line above it; one fact may carry "
                "several ids. Carry every id listed above.\n"
                "- Helper `pred` and `fun` are allowed. Write no `run`, `check` or `assert`.\n"
                "- Model what the text says. Where it can be read two ways, take the reading you think the writer "
                "meant, and write `-- unclear <id>: <why>` above that fact.\n"
                "- Where two sentences disagree, encode both literally and write `-- clash Rn Rm: <why>` naming "
                "both requirement ids; never scope one as the other's exception.\n"
                f"- {_CANARY_RULE} Put it as a `--` comment.\n"
                "- Return the file's content only, inside one ```alloy fenced block: no prose before the "
                "block or after it.\n\n"
                "Example: with vocabulary `sig Book { owner: set Member }` and requirement `1. Every book "
                "has one owner.`, the answer is one fenced block (your file starts with the `-- @reading` "
                "line from the rule above):\n```alloy\n-- @req 1\n"
                "fact Owned { all b: Book | one b.owner }\n```\n\n"
                f"Vocabulary:\n{vocab.text}\nRequirements:\n{doc}\n")
    elif kind == "restate":
        body = (f"{_FRESH}\n\nTask: for each numbered requirement below, say in your own words what it requires, so "
                "that someone could check it. Mark a requirement unclear when you can read it more than one way, or "
                "it uses a word it does not define, and say why.\n\nAnswer with JSON only:\n"
                f'{{"nonce": "{nonce}", "canary": "", "items": [{{"id": "R1", "restatement": "...", '
                '"unclear": false, "why": ""}]}\n'
                f"One item per requirement id, every id, each with a non-empty restatement in your own "
                f"words (empty restatements are refused). {_CANARY_RULE} Put it in \"canary\".\n\n"
                f"Requirements:\n{doc}\n")
    else:
        if not items:
            raise ReadingRefused("a stories brief needs the drafted questions or scenarios: items=[{id, text}]")
        ids = [str(i.get("id", "")) for i in items]
        if any(not i for i in ids) or len(set(ids)) != len(ids):
            raise ReadingRefused("each story item needs a distinct non-empty id")
        rec.update(items=ids)
        listing = "\n".join(f"[{i['id']}] {' '.join(str(i.get('text', '')).split())}" for i in items)
        body = (f"{_FRESH}\n\nTask: each item below is a question or a scenario that will be shown to the person who "
                "owns these requirements. For each item, say in one sentence what situation it describes and what it "
                "asks or shows, and name the requirement ids it concerns. Mark it unclear when you cannot tell.\n\n"
                "Answer with JSON only:\n"
                f'{{"nonce": "{nonce}", "canary": "", "items": [{{"id": "<item id>", "says": "...", '
                '"requirements": ["R1"], "unclear": false, "why": ""}]}\n'
                f"One entry per item. {_CANARY_RULE} Put it in \"canary\".\n\nItems:\n{listing}\n\n"
                f"Requirements:\n{doc}\n")
    _append(root, "briefs.jsonl", rec)
    return {"kind": kind, "nonce": nonce, "brief": body, "canary": f"{CANARY_MARK} {canary}",
            "note": ("Hand `brief` to a NEW subagent as its whole prompt (a fresh context, not a fork of this "
                     "conversation). Keep `canary` here: never pass it on. Freshness is not checked; a leaked canary is.")}


def _brief(root, nonce: str, kind: str) -> dict:
    found = [e for e in _events(root, "briefs.jsonl") if e.get("nonce") == nonce]
    if not found:
        raise ReadingRefused(f"no brief with nonce {nonce}: a reading must answer a brief this project issued")
    b = found[-1]
    if b["kind"] != kind:
        raise ReadingRefused(f"brief {nonce} was a {b['kind']} brief, not {kind}")
    return b


def _current(b: dict, requirements: str | Path) -> None:
    if doc_hash(Path(requirements).read_text()) != b["doc"]:
        raise ReadingRefused(f"brief {b['nonce']} was written for an earlier version of the requirements document: "
                             "issue a new brief and read again")


def _leaked(b: dict, text: str) -> bool:
    return b["canary"] in text


# ---------------------------------------------------------------------------------------------------------------
# formalize: Alloy judges the readings
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class _Side:
    label: str
    defs: list[str]
    groups: dict[str, list[str]]


def _rename(text: str, names: set[str], prefix: str) -> str:
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<![\w$']){re.escape(n)}(?![\w$'])", prefix + n, text)
    return text


def _side(model: AlloyModel, label: str, prefix: str, vocab: Vocabulary, primary: bool) -> _Side:
    if not primary and (model.of("sig") or model.of("sigfact")):
        raise ReadingRefused(f"{label} declares signatures; a reading uses the given vocabulary and declares none")
    helpers = {p.name for p in model.paragraphs if p.kind in ("pred", "fun") and p.name}
    clash = sorted(helpers & vocab.names)
    if clash:
        raise ReadingRefused(f"{label} names a pred or fun like a sig or field ({', '.join(clash)}): rename it")
    defs = [_rename(model.code[p.start:p.end], helpers, prefix) for p in model.paragraphs
            if p.kind in ("pred", "fun") and p.name]
    groups: dict[str, list[str]] = {}
    for p in model.of("fact"):
        for k in (p.tags.req or ["untagged"]):
            groups.setdefault(k, []).append(_rename(p.body, helpers, prefix))
    if primary:
        for keys, formula in vocab.derived:
            for k in keys:
                groups.setdefault(k, []).append(formula)
    return _Side(label, defs, groups)


def _key(k: str) -> str:
    return re.sub(r"\W", "_", k)


def _pair_text(vocab: Vocabulary, x: _Side, y: _Side, xp: str, yp: str, scope: str) -> tuple[str, list[str]]:
    keys = sorted(set(x.groups) | set(y.groups))
    out = [vocab.text, *x.defs, *y.defs]
    for side, p in ((x, xp), (y, yp)):
        for k in keys:
            out.append(f"pred {p}g_{_key(k)} {{\n" + "\n".join(f"  {{ {b} }}" for b in side.groups.get(k, [])) + "\n}")
        out.append(f"pred {p}all {{ " + " and ".join(f"{p}g_{_key(k)}" for k in keys) + " }")
    out.append(f"run dx__xy {{ {xp}all and not {yp}all }} for {scope}")
    out.append(f"run dx__yx {{ {yp}all and not {xp}all }} for {scope}")
    for k in keys:
        rest = [f"{p}g_{_key(o)}" for o in keys if o != k for p in (xp, yp)]
        ctx = " and ".join(rest) + " and " if rest else ""
        out.append(f"run dx__{_key(k)}__xy {{ {ctx}{xp}g_{_key(k)} and not {yp}g_{_key(k)} }} for {scope}")
        out.append(f"run dx__{_key(k)}__yx {{ {ctx}{yp}g_{_key(k)} and not {xp}g_{_key(k)} }} for {scope}")
    return "\n\n".join(out) + "\n", keys


def _check_alone(vocab: Vocabulary, side: _Side, p: str, label: str, timeout: float) -> None:
    bodies = [b for bs in side.groups.values() for b in bs]
    text = vocab.text + "\n" + "\n\n".join(side.defs) + "\n" + "\n".join(
        f"fact {p}f{i} {{ {b} }}" for i, b in enumerate(bodies)) + "\nrun {} for 1\n"
    try:
        errs = [m for _, m in command_errors(run_alloy_text(text, timeout=timeout, name="reading"))]
    except SpecError as exc:
        errs = [str(exc)]
    if errs:
        raise ReadingRefused(f"{label} does not type-check over the vocabulary: {errs[0][:300]}")


_CLASH_LINE = re.compile(r"^\s*--\s*clash\s+(\S+)\s+(\S+)\s*:\s*(.+)$", re.IGNORECASE)
_UNCLEAR_LINE = re.compile(r"^\s*--\s*unclear\s+([^:]*):\s*(.+)$", re.IGNORECASE)
_IDTOK = re.compile(r"\b((?:R|FR-?|NFR-?|C)\d+)\b", re.IGNORECASE)
_NEGATOR = ("no", "not", "without", "never", "none")


def _clash_id(tok: str, ids: set[str]) -> str | None:
    """A clash-line token as a requirement id, else None (unknown ids never pair)."""
    t = tok.strip().upper()
    return t if re.fullmatch(r"(?:R|FR-?|NFR-?|C)\d+", t) and t in ids else None


def _tensioned(why: str) -> bool:
    """Whether the words cry tension, unless negated nearby ("no exception" is none)."""
    toks = re.findall(r"[A-Za-z']+", why.casefold())
    for i, t in enumerate(toks):
        if t in ("tension", "clash", "exception") or t.startswith("contradict"):
            if not any(p in _NEGATOR for p in toks[max(0, i - 3):i]):
                return True
    return False


def _clash_candidates(body: str, ids: set[str]) -> tuple[list[dict], list[dict]]:
    """Contradiction candidates from a reading's tension lines: ``-- clash`` lines naming two known ids,
    and ``-- unclear`` lines naming another id or crying tension. Plain unclear stays silent (status quo).
    Returns (candidates, ignored): ignored lines are malformed or name unknown ids."""
    cands, ignored = [], []
    for line in body.splitlines():
        m = _CLASH_LINE.match(line)
        if m:
            a, b = _clash_id(m.group(1), ids), _clash_id(m.group(2), ids)
            if a and b and a != b:
                cands.append({"ids": [a, b], "why": m.group(3).strip()})
            else:
                ignored.append({"line": line.strip(), "why": "needs two distinct known ids"})
            continue
        m = _UNCLEAR_LINE.match(line)
        if m:
            direct = [x for x in (_clash_id(t, ids) for t in re.split(r"[,\s]+", m.group(1))) if x]
            why = m.group(2).strip()
            others = [x for x in (_clash_id(t, ids) for t in _IDTOK.findall(why)) if x and x not in direct]
            if direct and others:
                cands.append({"ids": [direct[0], others[0]], "why": why})
            elif direct and _tensioned(why):
                cands.append({"ids": [direct[0]], "why": why})
    return cands, ignored


def _check_clash(model, reqs, n: str, m: str, scope: str, timeout: float) -> tuple[bool, str | None]:
    """Whether Rn's and Rm's facts jointly forbid a trigger either contemplates: the literal pair probe
    (both facts plus the declarations, witness = Rm's trigger, else Rn's). True confirms the clash; anything
    else (satisfiable, no trigger either side, solver hiccup) leaves it unconfirmed — asked, never dropped."""
    from .analysis import _RULE, _formulas
    keep = [p for p in model.paragraphs
            if p.kind in ("sig", "pred", "fun")
            or (p.kind in ("fact", "sigfact") and (n in p.tags.req or m in p.tags.req))]
    drop = [(p.start, p.end) for p in model.paragraphs
            if (p.start, p.end) not in {(q.start, q.end) for q in keep}]
    base = model.without(drop)
    label = re.sub(r"\W", "_", f"__clash_{n}_{m}")
    for rid in (m, n):
        for p in model.paragraphs:
            if p.kind not in ("fact", "sigfact") or rid not in p.tags.req:
                continue
            for form in _formulas(p.body):
                r = _RULE.match(form.strip())
                if not r:
                    continue
                probe = (f"{base}\nrun {label} {{ some {r.group('decls')} | "
                         f"({r.group('trigger')}) }} for {scope}\n")
                try:
                    run = run_alloy_text(probe, timeout=timeout)
                except Exception:
                    return False, None
                cmd = next((c for c in run.commands if c.label == label), None)
                if cmd is None or cmd.sat is not False:
                    return False, None
                return True, r.group("trigger").strip()
    return False, None


def compare_readings(root: str | Path, model: str | Path, requirements: str | Path, readings: list[str],
                     *, timeout: float = 120, engine: bool = False) -> dict:
    """Alloy compares the agent's model with each fresh reading, and the readings with each other, requirement by
    requirement. A requirement differs when, with every other requirement read both ways, one reading allows a
    situation the other forbids. Findings are ``reading-differs``: ask each one (``ask_user``, that kind)."""
    from .analysis import RefineFinding, _probe_scope
    if not readings:
        raise ReadingRefused("no readings: hand a formalize brief to at least one fresh subagent (two is better)")
    text = Path(requirements).read_text()
    reqs = read_requirements(text)
    m = load_model(model)
    vocab = vocabulary(m)
    scope = _probe_scope(m)
    sides = [_side(m, "your model", "dxP_", vocab, True)]
    used, recs, clash_cands, clash_ignored = set(), [], [], []
    for i, path in enumerate(readings, 1):
        body = Path(path).read_text()
        found = _READING.search(body)
        if not found:
            raise ReadingRefused(f"{path} has no `-- @reading <nonce>` line: it does not answer a brief")
        nonce = found.group(1)
        if nonce in used:
            raise ReadingRefused(f"two readings answer brief {nonce}: each fresh reader gets its own brief")
        used.add(nonce)
        b = _brief(root, nonce, "formalize")
        _current(b, requirements)
        if _leaked(b, body):
            raise ReadingRefused(f"{path} copied the canary: its reader saw the drafting conversation, so it is not a "
                                 "fresh reading. Use a new subagent with only the brief as its prompt")
        rm = read_model(body, Path(path))
        unknown = sorted({k for p in rm.of("fact") for k in p.tags.req} - reqs.ids)
        if unknown:
            raise ReadingRefused(f"{path} tags requirements the document does not have: {', '.join(unknown)}")
        missing = [k for k in b.get("carry", []) if k not in {k for p in rm.of("fact") for k in p.tags.req}]
        if missing:
            raise ReadingRefused(f"{path} carries no fact for {', '.join(missing)}: a reader must carry every listed "
                                 "requirement (ask it again, or issue a new brief)")
        side = _side(rm, f"reader {i}", f"dxR{i}_", vocab, False)
        _check_alone(vocab, side, f"dxR{i}_", f"reader {i} ({path})", timeout)
        sides.append(side)
        recs.append({"path": str(path), "nonce": nonce, "hash": doc_hash(body)})
        cands, ignored = _clash_candidates(body, reqs.ids)
        for c in cands:
            c["reader"] = i
        clash_cands.extend(cands)
        clash_ignored.extend({**g, "reader": i} for g in ignored)
    findings = []
    for a in range(len(sides)):
        for c in range(a + 1, len(sides)):
            x, y = sides[a], sides[c]
            pair, keys = _pair_text(vocab, x, y, "dxX_", "dxY_", scope)
            try:
                run = run_alloy_text(pair, timeout=timeout, name="readings")
            except SpecError as exc:
                raise ReadingRefused(f"Alloy could not compare {x.label} with {y.label}: {str(exc)[:300]}")
            errs = command_errors(run)
            if errs:
                raise ReadingRefused(f"Alloy could not compare {x.label} with {y.label}: {errs[0][1][:300]}")
            by = {cmd.label: cmd for cmd in run.commands}
            if not (by["dx__xy"].sat or by["dx__yx"].sat):
                continue
            local = False
            for k in keys:
                for d, (allow, forbid) in (("xy", (x, y)), ("yx", (y, x))):
                    cmd = by.get(f"dx__{_key(k)}__{d}")
                    if cmd is None or not cmd.sat:
                        continue
                    local = True
                    ids = [k] if k in reqs.ids else []
                    under = k if ids else {"declarations": "the model's untagged declarations",
                                           "untagged": "facts tagged with no requirement"}.get(k, k)
                    hint = "" if ids else (" (tag the sig or fact with the @req it carries to see which requirement "
                                           "this is)")
                    findings.append(RefineFinding(
                        "reading-differs", ids, {i: reqs.items[i].sentence for i in ids},
                        f"{allow.label} allows this situation under {under} and {forbid.label} forbids it: the text "
                        f"can be read both ways{hint}", render_instance(cmd.instance or {}),
                        f"{k}: {x.label} vs {y.label}"))
            if not local:
                w = by["dx__xy"] if by["dx__xy"].sat else by["dx__yx"]
                findings.append(RefineFinding(
                    "reading-differs", [], {}, f"{x.label} and {y.label} allow different situations, but no single "
                    "requirement explains it: compare how they split the requirements across facts",
                    render_instance(w.instance or {}), f"whole: {x.label} vs {y.label}"))
    clashes = []
    seen_pairs = set()
    for cand in clash_cands:
        key = frozenset(cand["ids"])
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        ids = sorted(set(cand["ids"]))
        element = f"clash {' '.join(cand['ids'])} (reader {cand['reader']})"
        if len(cand["ids"]) >= 2:
            ok, trigger = _check_clash(m, reqs, cand["ids"][0], cand["ids"][1], scope, timeout)
        else:
            ok, trigger = False, None
        if ok:
            findings.append(RefineFinding(
                "contradiction", ids, {i: reqs.items[i].sentence for i in ids},
                f"a fresh reader flagged tension between {' and '.join(ids)} ({cand['why']}); checked on your "
                f"model: {ids[0]} and {ids[1]} cannot both hold whenever {trigger}", [], element))
            clashes.append({"ids": ids, "why": cand["why"], "reader": cand["reader"],
                            "verdict": "confirmed"})
        else:
            who = " and ".join(ids) if len(ids) > 1 else ids[0]
            findings.append(RefineFinding(
                "reading-differs", ids, {i: reqs.items[i].sentence for i in ids},
                f"a fresh reader flagged tension in {who} ({cand['why']}); the model does not settle it: ask "
                "which reading holds", [], element))
            clashes.append({"ids": ids, "why": cand["why"], "reader": cand["reader"], "verdict": "asked"})
    clashes.extend({"ids": [], **g, "verdict": "ignored"} for g in clash_ignored)
    out = [asdict(f) for f in findings]
    _append(root, "results.jsonl", {"event": "compared", "doc": doc_hash(text), "requirements": str(requirements),
                                    "model": str(model), "readings": recs, "findings": out, "clashes": clashes,
                                    "shared": vocab.shared, "engine_run": engine, "at": time.time()})
    together: dict[str, list[str]] = {}
    for f in findings:
        for i in f.requirement_ids or ["(whole)"]:
            together.setdefault(i, []).append(f.element)
    return {"agree": not findings, "findings": out, "by_requirement": together, "readings": recs, "scope": scope,
            "clashes": clashes, "shared_declarations": vocab.shared, "proven_fresh": engine,
            "origin": "fresh reader, judged by Alloy (after EGM's Goldfish review)"
                      + ("" if engine else "; recorded, not proven fresh")}


# ---------------------------------------------------------------------------------------------------------------
# restate and stories: advisory readings
# ---------------------------------------------------------------------------------------------------------------

def record_reading(root: str | Path, requirements: str | Path, reading: dict | str, *, engine: bool = False) -> dict:
    """Record a ``restate`` or ``stories`` reading (the reader's JSON). Refused when it answers no brief, an earlier
    version of the document, leaks the canary, or skips an id. Returns what to ask: each item the reader marked
    unclear (``unclear`` questions for a restatement, ``story-unclear`` for a story)."""
    if isinstance(reading, str):
        try:
            reading = json.loads(reading)
        except json.JSONDecodeError as exc:
            raise ReadingRefused(f"the reading is not JSON: {exc}")
    if not isinstance(reading, dict) or not isinstance(reading.get("items"), list):
        raise ReadingRefused("a reading is {nonce, canary, items: [...]}")
    nonce = str(reading.get("nonce", ""))
    kinds = [e["kind"] for e in _events(root, "briefs.jsonl") if e.get("nonce") == nonce]
    if not kinds:
        raise ReadingRefused(f"no brief with nonce {nonce!r}: a reading must answer a brief this project issued")
    if kinds[-1] == "formalize":
        raise ReadingRefused("a formalize reading is an Alloy file: pass it to compare_readings")
    b = _brief(root, nonce, kinds[-1])
    _current(b, requirements)
    if _leaked(b, json.dumps(reading)):
        raise ReadingRefused("the reading copied the canary: its reader saw the drafting conversation, so it is not "
                             "a fresh reading. Use a new subagent with only the brief as its prompt")
    want = list(read_requirements(Path(requirements).read_text()).items) if b["kind"] == "restate" else b["items"]
    got = [str(i.get("id", "")) for i in reading["items"] if isinstance(i, dict)]
    missing, extra = [i for i in want if i not in got], sorted(set(got) - set(want))
    if missing or extra or len(got) != len(set(got)):
        raise ReadingRefused(f"the reading must answer each id once: missing {missing or 'none'}, unknown "
                             f"{extra or 'none'}" + (", repeated ids" if len(got) != len(set(got)) else ""))
    say = "restatement" if b["kind"] == "restate" else "says"
    empty = [i["id"] for i in reading["items"] if not str(i.get(say, "")).strip()]
    if empty:
        raise ReadingRefused(f"empty {say} for {', '.join(empty)}")
    unclear = [{"id": i["id"], "why": str(i.get("why", "")), say: i[say],
                **({"requirements": i.get("requirements", [])} if b["kind"] == "stories" else {})}
               for i in reading["items"] if i.get("unclear")]
    _append(root, "results.jsonl", {"event": b["kind"], "doc": b["doc"], "nonce": nonce, "items": reading["items"],
                                    "unclear": unclear, "engine_run": engine, "at": time.time()})
    ask_kind = "unclear" if b["kind"] == "restate" else "story-unclear"
    return {"kind": b["kind"], "unclear": unclear, "ask_kind": ask_kind, "items": reading["items"],
            "origin": "fresh reader (EGM's Goldfish comprehension check); advisory, no checker judged it"
                      + ("" if engine else "; recorded, not proven fresh"), "proven_fresh": engine,
            "next": ("Ask the person about each unclear item (ask_user, kind " + ask_kind + "). Compare every "
                     + ("restatement with what was agreed; a mismatch is also an unclear question."
                        if b["kind"] == "restate" else "'says' with what the item was meant to show; reword it."))}


# ---------------------------------------------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------------------------------------------

WAIVER_KIND = "readers-unproven"
WAIVER_YES, WAIVER_NO = "Yes, accept them for this round", "No, wait for engine-run readings"
WAIVER_CHOICES = [WAIVER_YES, WAIVER_NO]


def waiver_question(doc: str) -> str:
    """The one question for a round without an engine-run backend: its id is fixed by the document hash it
    quotes, so a waiver answers this round only and an edited document asks again (the ledger's pattern)."""
    return (f"No engine-run backend is set, so this round's readings (document {doc}) are advisory, "
            "not proven fresh. Accept them for this round?")


def done_reasons(root: str | Path, requirements: str | Path) -> list[str]:
    """When fresh readers are on: with an engine-run backend the current document needs an engine-run comparison
    and restatement, and every finding they raised needs a question asked of the person; without one,
    hand-carried readings are advisory and done needs the person's per-round waiver. Nothing owed when fresh
    readers are off."""
    if not enabled(root, requirements):
        return []
    from .questions import QuestionLog, question_id
    h = doc_hash(Path(requirements).read_text())
    res = [e for e in _events(root, "results.jsonl") if e.get("doc") == h]
    from ..judge import backend_status, effective_order
    from ..survey.policy import load_policy
    pol = load_policy(root).judge
    order = effective_order(pol.chosen, pol.enabled, pol.backends)
    st = backend_status()
    # an engine-run backend is configured and allowed: only the engine's readings count
    engine = any(b in ("api", "command") and st[b]["configured"] for b in order)
    reasons = []
    if engine:
        res = [e for e in res if e.get("engine_run")]
        asked = list(QuestionLog(root).questions().values())
        comp = [e for e in res if e["event"] == "compared"]
        if not comp:
            reasons.append("fresh reading owed: run_fresh_readers on the current requirements document (an "
                           "engine-run backend is configured, so only readings the engine runs itself count)")
        else:
            for f in comp[-1]["findings"]:
                if not any(q.kind == "reading-differs" and set(f["requirement_ids"]) <= set(q.requirement_ids)
                           for q in asked):
                    reasons.append(f"reading-differs not asked: {f['element']} (ask_user, kind reading-differs)")
        rest = [e for e in res if e["event"] == "restate"]
        if not rest:
            reasons.append("fresh restatement owed: run_fresh_readers on the current requirements document")
        else:
            for u in rest[-1]["unclear"]:
                if not any(q.kind == "unclear" and u["id"] in q.requirement_ids for q in asked):
                    reasons.append(f"unclear not asked: {u['id']} (ask_user, kind unclear)")
        return reasons
    qs = QuestionLog(root).questions()
    text = waiver_question(h)
    q = qs.get(question_id(WAIVER_KIND, text))
    if q is None or q.status != "answered":
        comp = sum(1 for e in res if e["event"] == "compared")
        rest = sum(1 for e in res if e["event"] == "restate")
        rids = sorted(load_requirements(requirements).ids)
        reasons.append(f"{WAIVER_KIND}: no engine-run backend is configured, so this round's fresh readings are "
                       f"advisory ({comp} comparison(s), {rest} restatement(s) recorded for the current document, "
                       f"none engine-run); ask the person with ask_user, kind {WAIVER_KIND!r}, question {text!r}, "
                       f"choices {WAIVER_CHOICES!r}, requirement_ids {rids!r}")
    elif q.answer != WAIVER_YES:
        reasons.append(f"{WAIVER_KIND}: the person answered {q.answer!r} ({q.id}): set an engine-run backend "
                       "(DEIXON_JUDGE_COMMAND, or the API choice) and run run_fresh_readers; a new document "
                       "version asks again")
    return reasons


# ---------------------------------------------------------------------------------------------------------------
# readers the engine runs itself
# ---------------------------------------------------------------------------------------------------------------
#
# A reading the drafting agent hands over cannot be proven fresh: it may be the agent's own model, restated. So:
# run_fresh_readers runs every reader as a judge call restricted to engine-run backends, each on its own brief
# with replay off (fresh readers never share answers), and the gate counts only those readings when an engine-run
# backend is configured; otherwise agent-supplied readings still count, labelled "recorded, not proven fresh". The
# command comes from the server's environment, which the person sets (as ``DEIXON_DRIVER_PUBKEY`` pins bot teams),
# so the agent cannot choose it; the api backend additionally needs the person's explicit yes (a key alone is not
# consent to spend).

RESTATE_SCHEMA = {"type": "object", "required": ["nonce", "items"],
                  "properties": {"nonce": {"type": "string"},
                                 "items": {"type": "array",
                                           "items": {"type": "object",
                                                     "required": ["id", "restatement", "unclear"],
                                                     "properties": {"id": {"type": "string"},
                                                                    "restatement": {"type": "string",
                                                                                    "minLength": 1},
                                                                    "unclear": {"type": "boolean"}}}}}}

#: the restate contract version. Brief text, JSON shape, and validation version as one (the
#: versioning rule): v2 requires non-empty restatement content, which v1's shape admitted without.
RESTATE_CONTRACT = "readings-restate-v2"

#: the formalize contracts, brief variant by version string: the assembled brief text + JSON shape
#: + assembly validation, versioned as one. A verdict-affecting validation change MUST bump these
#: (old briefs then refuse loudly, forcing a re-brief); the calibration table keys rows by version,
#: so old rows stand and a new contract starts uncalibrated. v4 strips unlisted-but-documented
#: ids with a recorded warning (garbage still refuses) and repairs Alloy slips with feedback.
FORMALIZE_CONTRACTS = {"full": "readings-formalize-v4",
                       "carried-only": "readings-formalize-v4-carried-only"}
FORMALIZE_CONTRACT = FORMALIZE_CONTRACTS["full"]

#: repair rounds after the first formalize answer per reader: each re-asks with Alloy's error.
MAX_FORMALIZE_REPAIRS = 2


#: what an engine-run formalize reader answers: fact entries the engine assembles into the Alloy
#: file (nonce and canary mirror the restate shape; each body is the Alloy inside one fact block).
FORMALIZE_SCHEMA = {"type": "object", "required": ["nonce", "facts"],
                    "properties": {"nonce": {"type": "string"},
                                   "canary": {"type": "string"},
                                   "facts": {"type": "array",
                                             "items": {"type": "object",
                                                       "required": ["name", "body", "req", "unclear"],
                                                       "properties": {"name": {"type": "string"},
                                                                      "body": {"type": "string"},
                                                                      "req": {"type": "array",
                                                                              "items": {"type": "string"}},
                                                                      "unclear": {"type": "string"}}}}}}


def _formalize_agrees(a: dict, b: dict) -> bool:
    """Whether two formalize answers agree on what matters: the nonce, the covered
    requirement set, and the unclear-flagged set. Names, bodies, and fact order may differ: Alloy
    arbitrates meaning, and the first answer with enough matches is the one assembled. The canary
    is not compared: a leaked canary refuses at validation, so inside agreement it can only veto
    on hallucinated values (decided with the owner 2026-11-28: the canary proves freshness,
    it does not signal agreement)."""

    def covered(x):
        return {str(i) for f in x.get("facts", []) if isinstance(f, dict)
                for i in (f.get("req") if isinstance(f.get("req"), list) else [])}

    def flagged(x):
        return {str(i) for f in x.get("facts", []) if isinstance(f, dict)
                and str(f.get("unclear", "")).strip()
                for i in (f.get("req") if isinstance(f.get("req"), list) else [])}

    return (a.get("nonce") == b.get("nonce")
            and covered(a) == covered(b) and flagged(a) == flagged(b))


def _restate_agrees(a: dict, b: dict) -> bool:
    """Whether two restate answers agree on what matters: the nonce, the canary, per item
    the id and the unclear flag, and non-empty restatements on both sides. Restatement prose
    and item order may differ, but vacuous answers never agree with anything."""
    if a.get("nonce") != b.get("nonce") or a.get("canary") != b.get("canary"):
        return False
    for o in (a, b):
        for i in o.get("items", []):
            if not str(i.get("restatement", "")).strip():
                return False
    key = lambda o: sorted((i.get("id"), bool(i.get("unclear"))) for i in o.get("items", []))
    return key(a) == key(b)


def _render_formalize(nonce: str, facts: list[dict]) -> str:
    """The Alloy file for validated fact entries: the envelope line first, then per fact its ``-- @req``
    tags (an ``-- unclear`` line above them when the reader said why), and the fact block with the body
    verbatim. Deterministic: the same entries always render the same bytes."""
    lines = [f"-- @reading {nonce}"]
    for f in facts:
        why = str(f.get("unclear", "")).strip()
        ids = [str(i) for i in f["req"]]
        if why:
            lines.append(f"-- unclear {','.join(ids)}: {why}")
        lines.append(f"-- @req {' '.join(ids)}")
        lines.append(f"fact {f['name']} {{")
        lines.append(f["body"])
        lines.append("}")
    return "\n".join(lines) + "\n"


def assemble_formalize(root: str | Path, requirements: str | Path, nonce: str, answer: dict) -> dict:
    """Assemble an engine-run formalize reading: validate the reader's JSON against its brief (it answers
    this brief, the document is current, the canary never appears, every carried id is covered, names and
    bodies are non-empty) and render the ``.als`` file for ``compare_readings``. Returns ``{"als",
    "stripped", "dropped"}``: ids in the document but not carried are stripped with a recorded warning
    (facts left with no carried id are dropped and named); ids in no document are garbage and refuse.
    Repeats across facts are allowed: two facts may elaborate one requirement."""
    b = _brief(root, nonce, "formalize")
    _current(b, requirements)
    if b.get("protocol", "file") != "assembled":
        raise ReadingRefused(f"brief {nonce} asked for an Alloy file, not JSON: a reading must answer in the form "
                             "its brief asked for")
    if b.get("contract") not in FORMALIZE_CONTRACTS.values():
        raise ReadingRefused(f"brief {nonce} predates the current formalize validation: issue a new brief and read "
                             "again")
    if not isinstance(answer, dict) or not isinstance(answer.get("facts"), list):
        raise ReadingRefused("a formalize answer is {nonce, canary, facts: [...]}")
    if str(answer.get("nonce", "")) != nonce:
        raise ReadingRefused(f"the formalize answer is for brief {answer.get('nonce')!r}, not brief {nonce}: "
                             "a reading must answer the brief it was given")
    if _leaked(b, json.dumps(answer)):
        raise ReadingRefused("the reading copied the canary: its reader saw the drafting conversation, so it is not "
                             "a fresh reading. Re-run the reader with only the brief as its prompt")
    if len([f for f in answer["facts"] if isinstance(f, dict)]) != len(answer["facts"]):
        raise ReadingRefused("every fact is {name, body, req, unclear}")
    facts = copy.deepcopy(answer["facts"])
    carry = b.get("carry", [])
    doc_ids = set(read_requirements(Path(requirements).read_text()).items)
    got = [str(i) for f in facts for i in f.get("req", []) if isinstance(f.get("req"), list)]
    unknown = sorted(set(got) - set(carry))
    garbage = [i for i in unknown if i not in doc_ids]
    if garbage:
        raise ReadingRefused(f"the formalize answer carries ids in no requirement: {', '.join(garbage)}")
    stripped = sorted(set(unknown) - set(garbage))
    dropped = []
    if stripped:
        cut = set(stripped)
        kept = []
        for f in facts:
            if isinstance(f.get("req"), list):
                f["req"] = [i for i in f["req"] if str(i) not in cut]
            if isinstance(f.get("req"), list) and not f["req"]:
                dropped.append(str(f.get("name", "?")))
            else:
                kept.append(f)
        facts = kept
        _append(root, "results.jsonl", {"event": "formalize-strip", "doc": b["doc"], "nonce": nonce,
                                        "stripped": stripped, "dropped": dropped, "engine_run": True,
                                        "at": time.time()})
    if not facts:
        raise ReadingRefused("no facts about carried requirements: every fact concerned only stripped ids")
    got = [str(i) for f in facts for i in f.get("req", []) if isinstance(f.get("req"), list)]
    missing = [i for i in carry if i not in got]
    if missing:
        raise ReadingRefused(f"the formalize answer must carry every brief id: missing {', '.join(missing)}")
    empty = [f.get("name", "?") for f in facts
             if not str(f.get("name", "")).strip() or not str(f.get("body", "")).strip()
             or not isinstance(f.get("req"), list) or not f.get("req")]
    if empty:
        raise ReadingRefused(f"empty name, body, or req in {len(empty)} fact(s)")
    return {"als": _render_formalize(nonce, facts), "stripped": stripped, "dropped": dropped}


def _repair_prompt(brief: str, answer: dict, error: str) -> str:
    """A follow-up brief: the same brief plus the failed answer and Alloy's error, asking for a fix."""
    return (f"{brief}\n\nYour previous answer:\n{json.dumps(answer)}\n\nIt failed Alloy type-check with this "
            f"error:\n{error[:2000]}\n\nFix ONLY what the error names; keep the same facts, ids, and coverage, "
            "still answering the same brief (same nonce). Answer with JSON only.")


def run_fresh_readers(root: str | Path, model: str | Path, requirements: str | Path, *, readers: int = 2,
                      timeout: float = 600, formalize_variant: str = "carried-only") -> dict:
    """Run ``readers`` formalize readers and one restate reader as judge calls, then compare and record
    them as engine-run: the readings the gate counts when an engine-run backend is configured. Formalize readers
    answer JSON fact entries (constrained on the api backend); the engine assembles, type-checks, and repairs
    (bounded re-asks with Alloy's error) each file before Alloy compares them. ``formalize_variant`` selects
    the brief variant (``full`` shows all requirements' text). ``warnings`` names stripped ids and dropped
    facts per reader. Refused without an engine-run backend (then hand the briefs to fresh subagents), and
    when the judge choice is hand-back only."""
    from ..judge import JUDGE_ENV, READER_ENV, JudgeCall, JudgeRefused, backend_status, effective_order, judge
    from ..survey.policy import load_policy
    pol = load_policy(root).judge
    if pol.chosen and not pol.enabled:
        raise ReadingRefused("the judge choice is hand-back only (the person said no to direct calls): "
                             "hand the briefs to fresh subagents yourself")
    order = effective_order(pol.chosen, pol.enabled, pol.backends)
    st = backend_status()
    if not any(b in ("api", "command") and st[b]["configured"] for b in order):
        raise ReadingRefused(f"no engine-run backend for fresh readers: set {JUDGE_ENV} (or {READER_ENV}) in "
                             "the server's environment, or choose the API with judge_setup — without one, hand "
                             "the briefs to fresh subagents yourself")
    if readers < 1:
        raise ReadingRefused("at least one formalize reader")
    req_text, model_text = Path(requirements).read_text(), Path(model).read_text()
    vocab_text = vocabulary(load_model(model)).text
    out_dir = _store(root, "engine").parent / "engine"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths, warnings = [], []
    for _ in range(readers):
        b = brief(root, "formalize", requirements, model, assembled=True, variant=formalize_variant)
        base = FORMALIZE_CONTRACTS[formalize_variant]
        answer, last_error = None, None
        for attempt in range(1 + MAX_FORMALIZE_REPAIRS):
            version = base if attempt == 0 else f"{base}-repair"
            prompt = b["brief"] if attempt == 0 else _repair_prompt(b["brief"], answer, last_error)
            call_id = b["nonce"] if attempt == 0 else f"{b['nonce']}-repair-{attempt}"
            try:
                res = judge(root, JudgeCall(call_id=call_id, prompt_version=version,
                                            prompt=prompt, schema=FORMALIZE_SCHEMA,
                                            input={"requirements": req_text, "model": model_text},
                                            timeout_s=timeout, compare=_formalize_agrees),
                            only=("api", "command"), replay=False)
            except JudgeRefused as exc:
                raise ReadingRefused(f"a formalize reader failed: {exc}") from exc
            if res["status"] == "split":
                c = res["consensus"]
                runs = "; ".join(
                    f"run {i}: [{', '.join(sorted({str(x) for f in o.get('facts', []) if isinstance(f, dict) for x in (f.get('req') or [])})) or 'none'}]"
                    for i, o in enumerate(res["output"]["split"], 1))
                raise ReadingRefused(f"formalize judges split ({c['agree']} of {c['runs']} runs must agree): "
                                     f"{runs}. Re-run; full outputs in judge.jsonl.")
            asm = assemble_formalize(root, requirements, b["nonce"], res["output"])
            try:
                checked = run_alloy_text(f"{vocab_text}\n{asm['als']}", timeout=60.0)
            except SpecError as exc:
                last_error, answer = str(exc).split(": ", 1)[-1], res["output"]
                continue
            except BackendUnavailable as exc:
                raise ReadingRefused(f"Alloy was unavailable for a formalize reading: {exc}") from exc
            if checked.timed_out:
                raise ReadingRefused("Alloy timed out type-checking a formalize reading")
            break
        else:
            raise ReadingRefused(f"formalize reader failed Alloy type-check after {1 + MAX_FORMALIZE_REPAIRS} "
                                 f"attempts: {last_error}")
        p = out_dir / f"{b['nonce']}.als"
        p.write_text(asm["als"])
        paths.append(str(p))
        if asm["stripped"] or asm["dropped"]:
            warnings.append(f"reader {b['nonce']}: stripped unlisted ids {', '.join(asm['stripped']) or 'none'}"
                            + (f"; dropped facts {', '.join(asm['dropped'])}" if asm["dropped"] else ""))
    compared = compare_readings(root, model, requirements, paths, engine=True)
    s = brief(root, "restate", requirements)
    restate = JudgeCall(call_id=s["nonce"], prompt_version=RESTATE_CONTRACT, prompt=s["brief"],
                        schema=RESTATE_SCHEMA, input={"requirements": req_text}, timeout_s=timeout,
                        agree=2, max_runs=3, compare=_restate_agrees)
    try:
        res = judge(root, restate, only=("api", "command"), replay=False)
    except JudgeRefused as exc:
        raise ReadingRefused(f"the restate reader failed: {exc}") from exc
    if res["status"] == "split":
        flags = "; ".join(f"run {i}: [{', '.join(x['id'] for x in o.get('items', []) if x.get('unclear')) or 'none'}]"
                          for i, o in enumerate(res["output"]["split"], 1))
        raise ReadingRefused(f"restate judges split ({restate.agree} of {restate.max_runs} runs must agree): "
                             f"{flags}. Clarify the requirements or re-run; full outputs in judge.jsonl.")
    restated = record_reading(root, requirements, res["output"], engine=True)
    return {"compared": compared, "restated": restated, "proven_fresh": True, "readings": paths,
            "warnings": warnings}


def proof(root: str | Path, requirements: str | Path) -> str | None:
    """What the gates say about the current document's readings: None when fresh readers are off or none ran."""
    if not enabled(root, requirements):
        return None
    h = doc_hash(Path(requirements).read_text())
    res = [e for e in _events(root, "results.jsonl") if e.get("doc") == h and e["event"] in ("compared", "restate")]
    if not res:
        return None
    if all(e.get("engine_run") for e in res):
        return "proven fresh: run by the engine"
    return "recorded, not proven fresh"
