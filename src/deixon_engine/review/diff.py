"""Review a change: base tree → head tree.

1. **What the diff touches**: code symbols whose source changed (by digest), the modules
   they belong to, and deployment files.
2. **The gate**: in a spec changed by the diff, a generated element must equal what the
   skeleton generator produces from the head code, re-targeting an existing element's
   ``@code`` symbols needs one of them touched by the diff, and an action may not change
   without citing a ``@code`` symbol. A body-only edit to an existing hand-written element
   whose ``@code`` symbols did not change is a spec-only edit: the review classifies it
   (checks both sides, reports the plain-words diff and origin) rather than refusing it.
   A generated element claimed as ``@origin agent`` without touched code is still refused.
   A spec whose cited code is absent from one tree is reported ``unmodelled`` with the
   missing symbols named, never refused or read as clean.
3. **Re-check each changed module** at head: its own properties under the profile, and
   refinement of its published interface. Properties are compared with base: a property
   violated at base and holding at head is one the change **restores**; the reverse, one
   it **breaks**. A property sentence (a declared property's body) that changed without
   moving a verdict is classified ``introduced`` at the head that carries the new text
   only when both sides are modelled (neither refused), with the plain-words diff
   naming the edit. Beside that comparison, each paired spec whose base and head
   checks are both modelled also gets the version-to-version behaviour comparison
   (``review/equivalence.py``): whether every head trace stays within the base trace
   set, reported within the cfg's bounds as behaviour-preserving or as a diverging
   trace confirmed against both versions' code. Only a confirmed divergence joins
   ``implications`` (a breaks-style entry); an unconfirmed divergence stays
   model-level and a pair with no shared identity mapping is named as omitted in
   the ``equivalence`` lines — neither passes, and neither owes a report sentence.
4. **The interface-stability stop rule**: if every changed module still refines an
   interface the diff did not change, its clients are unaffected and the review stops.
5. Otherwise every client spec instantiating a changed interface is re-checked against
   the head interface, and clients outside this clone are listed with the version they pin.
   A listed client whose pin is not the provider's current version (the head interface
   text's digest; an edit without a republish is marked an unpublished interface edit) is flagged in
   ``stale_pins`` (a WARN, never a refusal); every handed-off re-check is an open item
   in ``handoffs``, with the still-open ones in ``pending_handoffs``
   (``review/handoffs.py``).
6. **A deployment change is a change to review**: when deployment files change, the
   deployment model is re-proposed for base and head, and every module spec is re-checked
   under each profile whose model changed. The head model is unconfirmed until a person
   confirms it.

Reported alongside: the spec diff in plain words, mapping drift (code changed under a
spec element that did not change), unmodelled change (code no spec cites) and any
``assumed_callee_touched`` flag (a change touched a callee an ``@assume`` tag anchors to:
a flag, never a refusal), the slice proposals the change
touches, in every track, unscreened first (``review/touched.py``), and the **golden** block
(``review/golden.py``): what the approved golden claims about this change, exactly which store bytes it was made
with, and the items that warn — or refuse it. With no store the block says so first; with a store holding no curated
property it says nothing in the review can refuse the change; and a curated property that held at approval and
confirms a defect at head, the base being clean, refuses the review (``ReviewRefused``). The review never writes the
store.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..compose.check import check_module_spec
from ..compose.interfaces import check_refinement, instances, interface_file_of, library, tree_read_record
from ..compose.interfaces import _digest as _iface_digest
from ..deploy.infer import propose
from ..errors import LintRejected, Refusal
from ..index.python import CodeIndex, bundle_name
from ..index.tree import tree_index
from ..skeleton import tagged_forms
from ..skeleton.tla import generate as generate_skeleton
from .implications import alloy_entry, tla_entry
from .equivalence import check_pair as _check_equivalence
from .equivalence import three_way_omitted_line as _three_way_omitted
from .handoffs import handoff_rows, pending as pending_handoffs, stale_lines
from .preconditions import call_facts, precondition_calls
from .stale import stale_models
from .touched import base_proposals, touched_proposals
from ..survey.coverage import module_specs, spec_code_refs
from ..tla.cfg import read_cfg
from ..tla.text import TlaModule, read_module, top_level_conjuncts
from ..layout import STATE, tree_interface_dir
from . import ReviewRefused
from .provenance import UNREQUESTED_CHANGE, provenance

DEPLOY_SUFFIXES = (".yaml", ".yml")
_MODELLED = ("clean", "violated", "deadlock", "unmodelled")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# -- 1. what the diff touches --------------------------------------------------------------

def touched_symbols(base: CodeIndex, head: CodeIndex) -> list[str]:
    out = []
    for name in sorted(set(base.symbols) | set(head.symbols)):
        b, h = base.symbols.get(name), head.symbols.get(name)
        kind = (h or b).kind
        if kind == "module":
            continue
        if b is None or h is None or b.digest != h.digest:
            out.append(name)
    return out


def changed_files(base_root: Path, head_root: Path, suffixes: tuple[str, ...]) -> list[str]:
    def files(root):
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
                if p.is_file() and p.suffix in suffixes and STATE not in p.parts and ".git" not in p.parts}
    b, h = files(base_root), files(head_root)
    return sorted(k for k in set(b) | set(h) if b.get(k) != h.get(k))


# -- 2. spec diff in plain words, and the gate ---------------------------------------------

def _kind(name: str, mod: TlaModule, cfg_declared: set[str]) -> str:
    if name in cfg_declared:
        return "property"
    d = mod.definitions[name]
    if "'" in d.body or "UNCHANGED" in d.body:
        return "action"
    return "definition"


def spec_diff(base_text: str | None, head_text: str | None, base_cfg: str = "", head_cfg: str = "") -> list[str]:
    """Plain-words differences between two versions of a spec, sorted (deterministic)."""
    if base_text is None and head_text is None:
        return []
    if base_text is None:
        return [f"new spec {read_module(head_text).name}"]
    if head_text is None:
        return [f"spec {read_module(base_text).name} removed"]
    b, h = read_module(base_text), read_module(head_text)
    bc, hc = read_cfg(base_cfg), read_cfg(head_cfg)
    declared = set(bc.declared()) | set(hc.declared())
    out = []
    for name in sorted(set(b.definitions) | set(h.definitions)):
        bd, hd = b.definitions.get(name), h.definitions.get(name)
        if bd is None:
            out.append(f"new {_kind(name, h, declared)} {name}: {_norm(hd.body)}")
            continue
        if hd is None:
            out.append(f"{_kind(name, b, declared)} {name} removed")
            continue
        if _norm(bd.body) == _norm(hd.body) and bd.params == hd.params:
            continue
        kind = _kind(name, h, declared)
        bparts = {_norm(p) for p in top_level_conjuncts(bd.body)}
        hparts = {_norm(p) for p in top_level_conjuncts(hd.body)}
        if len(bparts) > 1 or len(hparts) > 1:
            for p in sorted(bparts - hparts):
                out.append(f"{kind} {name} no longer requires: {p}")
            for p in sorted(hparts - bparts):
                out.append(f"{kind} {name} now requires: {p}")
        else:
            out.append(f"{kind} {name} changed: {_norm(bd.body)} -> {_norm(hd.body)}")
    for inv in sorted(set(bc.invariants) - set(hc.invariants)):
        out.append(f"invariant {inv} no longer checked")
    for inv in sorted(set(hc.invariants) - set(bc.invariants)):
        out.append(f"invariant {inv} now checked")
    for p in sorted(set(bc.properties) ^ set(hc.properties)):
        out.append(f"property {p} {'now' if p in hc.properties else 'no longer'} checked")
    for k in sorted(set(bc.constants) | set(hc.constants)):
        if bc.constants.get(k) != hc.constants.get(k):
            out.append(f"constant {k}: {bc.constants.get(k)} -> {hc.constants.get(k)}")
    return out



def _changed_properties(base_text: str, head_text: str, base_cfg: str, head_cfg: str) -> list[str]:
    """Declared properties whose definition text (or parameter list) differs between the two sides.

    A declared property is one the cfg names as an invariant or property, so the comparison covers
    both the module spec and its cfg declaration; an added, removed or re-worded property counts.
    Unreadable text or cfg yields [] rather than guessing.
    """
    try:
        b, h = read_module(base_text), read_module(head_text)
        declared = set(read_cfg(base_cfg).declared()) | set(read_cfg(head_cfg).declared())
    except Exception:
        return []
    out = []
    for name in sorted(declared):
        bd, hd = b.definitions.get(name), h.definitions.get(name)
        if bd is None and hd is None:
            continue
        if bd is None or hd is None or bd.params != hd.params or _norm(bd.body) != _norm(hd.body):
            out.append(name)
    return out

_REGENERATE = re.compile(r"^\\\*\s*regenerate with: functions=(\S*)(?: state=(\S*))?\s*$", re.M)


def _regenerated(head_text: str, head: CodeIndex, bundle: tuple[str, ...], model=None) -> TlaModule | None:
    """What the generator produces from the head code for this spec, or None when that cannot be known.

    A per-slice skeleton records its arguments (``regenerate with:``): it is regenerated as that
    slice, under the review's deployment model. Comparing it with the whole-bundle skeleton refused a faithful
    slice regeneration whenever the slice's ``vars`` or actions differed from the bundle's. A per-slice spec written
    before the header line existed cannot be regenerated faithfully, so it gets no comparison (its elements still
    answer to their ``@code`` symbols)."""
    if "GENERATED by deixon_engine skeleton" not in head_text:
        return None
    m = _REGENERATE.search(head_text)
    if m:
        functions = [f for f in m.group(1).split(",") if f]
        state = [s for s in (m.group(2) or "").split(",") if s] or None
        return read_module(generate_skeleton(head, bundle, model, functions=functions,
                                             module=read_module(head_text).name, state=state).text)
    if "Per-slice skeleton" in head_text:
        return None
    return read_module(generate_skeleton(head, bundle, model).text)


def gate_spec_edits(base_text: str | None, head_text: str, touched: set[str], head: CodeIndex,
                    bundle: tuple[str, ...], model=None) -> list[str]:
    """Reasons the head spec's edits are not allowed by this diff (empty when they are). ``model``: the review's
    deployment model, which the skeleton was generated under (its platform lines and ``Instances`` follow it).

    Body-only edits to an existing hand-written element whose ``@code`` symbols are unchanged are
    **allowed** and classified by the review (both sides are checked; the spec diff and origins say
    what moved) — a spec-only edit is a verdict to report, not a refusal. Still refused: a changed
    generated element that differs from the generator, an existing element re-targeting its ``@code``
    symbols (or claiming a generated element as agent) with no touched code, an added/removed
    element whose ``@code`` symbols were not touched, and a changed action citing no ``@code`` symbol."""
    if base_text is None:
        return []
    b, h = read_module(base_text), read_module(head_text)
    problems = []
    regenerated = _regenerated(head_text, head, bundle, model)

    def resolves_touched(refs):
        return any((s := head.resolve(r)) is not None and s.name in touched for r in refs) or \
            any(r in touched for r in refs)
    for name in sorted(set(b.definitions) | set(h.definitions)):
        bd, hd = b.definitions.get(name), h.definitions.get(name)
        if bd is not None and hd is not None and _norm(bd.body) == _norm(hd.body):
            continue
        d = hd or bd
        if d.tags.origin == "generated":
            if regenerated is not None and hd is not None:
                g = regenerated.definitions.get(name)
                if g is None or _norm(g.body) != _norm(hd.body):
                    problems.append(f"generated element {name} differs from what the generator produces from the "
                                    "head code; mark it @origin agent if it was refined")
            continue
        brefs = sorted(set(bd.tags.code if bd else []))
        hrefs = sorted(set(hd.tags.code if hd else []))
        refs = sorted(set(brefs) | set(hrefs))
        if bd is not None and hd is not None and brefs == hrefs:
            if (bd.tags.origin == "generated") != (hd.tags.origin == "generated") and not resolves_touched(refs):
                problems.append(f"{name} changed its @origin to {hd.tags.origin or 'none'}, but none of its "
                                f"@code symbols ({', '.join(refs)}) was touched by this diff")
            elif not refs and _kind(name, h, set()) == "action":
                problems.append(f"action {name} changed and cites no @code symbol, so the diff cannot justify it")
            # else: a body-only edit of an existing element with unchanged @code symbols is classified.
        else:
            if brefs != hrefs and not resolves_touched(refs):
                problems.append(f"{name} changed its @code symbols ({', '.join(brefs) or '(none)'} -> "
                                f"{', '.join(hrefs) or '(none)'}), which the diff cannot justify")
            elif refs and not resolves_touched(refs):
                problems.append(f"{name} changed, but none of its @code symbols ({', '.join(refs)}) was "
                                "touched by this diff")
            if not refs and _kind(name, h if hd else b, set()) == "action":
                problems.append(f"action {name} changed and cites no @code symbol, so the diff cannot justify it")
    return problems


# -- the review ----------------------------------------------------------------------------

_ALS_MODULE = re.compile(r"^\s*module\s+([A-Za-z_][\w/]*)", re.M)


def _spec_key(path: Path) -> tuple | None:
    """A renamed spec's pairing key. TLA checkers require module-name==filename, so a working
    rename changes both: pair by the cfg's declared properties (minus ``TypeOK``), the comparable
    unit breaks/restores is computed over. Alloy has no such rule, so a file rename keeps its
    ``module`` line: pair by it. None when there is nothing comparable (no properties, no module
    line, unreadable)."""
    if path.suffix == ".als":
        try:
            m = _ALS_MODULE.search(path.read_text(errors="replace"))
        except OSError:
            return None
        return ("als", m.group(1)) if m else None
    from ..tla.cfg import read_cfg
    try:
        names = frozenset(n for n in read_cfg(path.with_suffix(".cfg").read_text()).declared()
                          if n != "TypeOK")
    except Exception:
        return None               # best effort: an unreadable cfg simply does not pair
    return ("tla", names) if names else None


def _fold_claims(root: str | Path) -> dict[str, str]:
    """Skipped proposal id -> folded_into target, newest record winning (choices.jsonl)."""
    from ..layout import state_path
    out: dict[str, str] = {}
    f = state_path(root, "slices", "choices.jsonl")
    for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        for s in rec.get("skipped") or ():
            if isinstance(s, dict) and s.get("id") and s.get("folded_into"):
                out[s["id"]] = s["folded_into"]
    return out


def _fold_failures(folds: dict[str, str], hprops: list[dict] | None, cited: dict) -> set[str]:
    """Folded symbols whose fold-in claim already fails: skipped as covered by a target whose
    specs exist yet cite nothing of them. A target with no specs yet is pending, not failed."""
    if not folds or hprops is None:
        return set()
    hby = {p["id"]: p for p in hprops}
    out = set()
    for sid, tgt in folds.items():
        tfuncs = hby.get(tgt, {}).get("functions", [])
        if tfuncs and any(f in cited for f in tfuncs):
            sfuncs = hby.get(sid, {}).get("functions", [])
            out.update(f for f in sfuncs if f not in cited)
    return out


def _unmodelled_detail(syms: list[tuple[str, str, str]], base_symbols, proposals: list[dict],
                       fold_failed: frozenset = frozenset()) -> list[dict]:
    """Structured unmodelled report (report-and-continue: never a refusal). One entry per touched
    function/method no spec cites: the symbol, its kind (consumers filter noise like lambdas),
    whether it post-dates the base tree, the covering proposal if any, and the reason no spec
    covers it: fold-in-failed (skipped as folded into a modelled proposal whose specs cite
    nothing of it), never-proposed, post-date, proposed-unexamined, below-cutoff-survivor,
    screened-out (falsified), skipped, lazy-examined, drift-queued, or chosen-but-tag-free."""
    out = []
    for sym, module, kind in sorted(syms):
        post_date = sym not in base_symbols
        if sym in fold_failed:
            out.append({"symbol": sym, "module": module, "kind": kind, "post_date": post_date,
                        "proposal": None, "proposal_status": None, "reason": "fold-in-failed"})
            continue
        cover = sorted((p for p in proposals if sym in (p.get("functions") or ())), key=lambda p: p["id"])
        if not cover:
            reason = "post-date" if post_date else "never-proposed"
            out.append({"symbol": sym, "module": module, "kind": kind, "post_date": post_date,
                        "proposal": None, "proposal_status": None, "reason": reason})
            continue
        p = cover[0]
        st = p.get("status") or "unscreened"
        if st == "chosen":
            reason = "chosen-but-tag-free"
        elif st == "screened: falsified":
            reason = "screened-out"
        elif st.startswith("screened:"):
            reason = "below-cutoff-survivor"
        elif st.startswith("skipped:"):
            reason = "skipped"
        elif st.startswith("lazy-checked:"):
            reason = "lazy-examined"
        elif st == "drift-queued":
            reason = "drift-queued"
        else:
            reason = "proposed-unexamined"
        out.append({"symbol": sym, "module": module, "kind": kind, "post_date": post_date,
                    "proposal": p["id"], "proposal_status": st, "reason": reason})
    return out


def pair_renamed_specs(hs: dict[str, Path], bs: dict[str, Path]) -> dict[str, str]:
    """Head relpath -> base relpath for specs present on exactly one side with equal pairing keys
    (a rename). Unique matches only: zero or several candidates pair nothing, so an ambiguous
    rename stays a deletion plus an addition rather than a wrong differential. Same suffix and
    same bundle only; cross-bundle moves are out of scope."""
    out: dict[str, str] = {}
    base_only = sorted(k for k in bs if k not in hs)
    for h in sorted(k for k in hs if k not in bs):
        if Path(h).suffix not in (".tla", ".als"):
            continue
        key = _spec_key(hs[h])
        if key is None:
            continue
        cands = [b for b in base_only if Path(b).suffix == Path(h).suffix and _spec_key(bs[b]) == key]
        if len(cands) == 1:
            out[h] = cands[0]
            base_only.remove(cands[0])
    return out


@dataclass
class ModuleReview:
    bundle: str
    specs: dict[str, list[str]] = field(default_factory=dict)          # spec path -> plain-words diff
    checks: dict[str, dict] = field(default_factory=dict)              # spec path -> head verdict summary
    base_checks: dict[str, dict] = field(default_factory=dict)
    renamed: dict[str, str] = field(default_factory=dict)              # head relpath -> base relpath, paired across
                                                                       # a rename when relpaths differ (audited here)
    restores: list[str] = field(default_factory=list)
    breaks: list[str] = field(default_factory=list)
    interface: dict = field(default_factory=dict)
    # per checked TLA+ spec, whose failure it is: resolved (base fails, head holds), introduced (base holds,
    # head fails or the head receives a changed property sentence), pre-existing (both fail), unmodelled
    # (cited code is absent on one side) or no-base (head fails, no base check to compare)
    origins: dict[str, str] = field(default_factory=dict)
    origin_reasons: dict[str, str] = field(default_factory=dict)       # why an origin was assigned
    # version-to-version behaviour comparison per paired spec (review/equivalence.py): spec path ->
    # its line dict (equivalent / diverges / diverges-unconfirmed / omitted, always with bounds)
    equivalence: dict[str, dict] = field(default_factory=dict)


def _summary(v) -> dict:
    return {"outcome": v.outcome, "violated": v.violated, "strength": v.strength()}


def _stale_refs(spec: Path, index) -> list[str]:
    """The spec's ``@code`` references that name nothing in this tree's code index (a deleted or renamed
    symbol). Uses the same ``tagged_forms.names_code`` rule as the lint, so a tagged form is never stale."""
    if index is None or spec.suffix != ".tla":
        return []
    return sorted({r for r in spec_code_refs(spec) if not tagged_forms.names_code(index, r)})


def _check(index, bundle, spec: Path, model, touched_mods=(), keep: dict | None = None):
    try:
        v, run, notes = check_module_spec(index, bundle, spec, spec.with_suffix(".cfg"), model, falsify=False,
                                          touched=list(touched_mods))
        if keep is not None:                      # the run behind the verdict, for its implications
            keep["run"] = run
        return _summary(v)
    except LintRejected as exc:
        stale = _stale_refs(spec, index)
        if stale and all(f.code == "TAG-CODE-UNKNOWN" for f in exc.findings):
            # a side whose cited code is gone is a named, modelled outcome, not a refusal and not clean
            return {"outcome": "unmodelled", "violated": None,
                    "strength": "not modelled: the spec cites code this tree does not contain",
                    "stale_cites": stale,
                    "reason": f"the spec cites code this tree does not contain: {', '.join(stale)}"}
        return {"refused": str(exc)}
    except Refusal as exc:
        return {"refused": str(exc)}


_ALS_BLOCK = re.compile(r"^\s*(?:(?:one|lone|some|abstract|private)\s+)*(sig|pred|fun|fact|assert|check|run)\b\s*"
                        r"([A-Za-z_][\w']*)?", re.M)


def als_blocks(text: str) -> dict[tuple[str, str], str]:
    """An Alloy model's top-level blocks, (kind, name) -> text up to the next block, less the comment lines
    just above that block (they introduce it). An
    unnamed fact or command is named by its place among its kind (``fact #2``)."""
    ms = list(_ALS_BLOCK.finditer(text))
    out, n = {}, {}
    for i, m in enumerate(ms):
        kind = m.group(1)
        n[kind] = n.get(kind, 0) + 1
        name = m.group(2) or f"#{n[kind]}"
        lines = text[m.start():ms[i + 1].start() if i + 1 < len(ms) else len(text)].rstrip().splitlines()
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith(("--", "//"))):
            lines.pop()                           # a comment above the next block is that block's
        out[(kind, name)] = "\n".join(lines)
    return out


def als_diff(base_text: str | None, head_text: str | None) -> list[str]:
    """Plain-words differences between two versions of an Alloy model, by top-level block, sorted."""
    if base_text == head_text:
        return []
    if base_text is None:
        m = re.search(r"^\s*module\s+([\w/]+)", head_text or "", re.M)
        return [f"new model {m.group(1) if m else '?'}"]
    if head_text is None:
        return ["model removed"]
    b, h = als_blocks(base_text), als_blocks(head_text)
    out = [f"new {k} {n}" for k, n in sorted(set(h) - set(b))] + \
          [f"removed {k} {n}" for k, n in sorted(set(b) - set(h))] + \
          [f"changed {k} {n}" for k, n in sorted(set(b) & set(h)) if b[(k, n)] != h[(k, n)]]
    return sorted(out) or ["changed outside its blocks (module header or comments)"]


def _check_als(model: Path, keep: dict | None = None) -> dict:
    from ..gates import check_alloy
    try:
        v, commands = check_alloy(model, profile="none", neighbours={}, mode="code", falsify=False)
        if keep is not None:                      # the commands behind the verdict (their instances)
            keep["commands"] = commands
        return _summary(v)
    except Refusal as exc:
        return {"refused": str(exc)}
    except Exception as exc:                      # a lint rejection or a solver failure: recorded, the review goes on
        return {"refused": f"{type(exc).__name__}: {exc}"}


def stale_cites(model: Path, index) -> list[str]:
    """The model's ``-- @code`` refs that resolve nowhere in the index (renamed or
    deleted code the model still cites). Sorted, deduped; [] when all resolve (or no index)."""
    if index is None:
        return []
    from ..alloy.text import load_model
    refs = [r for p in load_model(model).paragraphs for r in p.tags.code]
    return sorted({r for r in refs if index.resolve(r) is None})


def _review_als(mr, k: str, head: Path, base: Path | None, implications: list | None = None,
                head_index=None, base_index=None, checks: dict | None = None) -> None:
    """One Alloy model of a reviewed bundle: its diff, its check at head and base, and what it restores or
    breaks (the TLA+ rule). Each restore or break also gets its implications entry."""
    mr.specs[k] = als_diff(base.read_text(errors="replace") if base else None, head.read_text(errors="replace"))
    hk, bk = {}, {}
    mr.checks[k] = _check_als(head, hk)
    stale = stale_cites(head, head_index)
    if stale and isinstance(mr.checks[k], dict):
        mr.checks[k]["stale_cites"] = stale
    if base is None:
        if checks is not None:
            checks[k] = {"head": mr.checks[k], "head_commands": hk.get("commands")}
        return
    mr.base_checks[k] = _check_als(base, bk)
    if checks is not None:
        checks[k] = {"head": mr.checks[k], "base": mr.base_checks[k], "head_commands": hk.get("commands")}
    bo, ho = mr.base_checks[k], mr.checks[k]
    if bo.get("outcome") == "violated" and ho.get("outcome") == "clean":
        mr.restores.append(bo.get("violated"))
        for a in str(bo.get("violated") or "").split(", "):
            if implications is not None and a:
                implications.append(alloy_entry(a, "restores", k, bk.get("commands"), base, base_index))
    if bo.get("outcome") == "clean" and ho.get("outcome") == "violated":
        mr.breaks.append(ho.get("violated"))
        for a in str(ho.get("violated") or "").split(", "):
            if implications is not None and a:
                implications.append(alloy_entry(a, "breaks", k, hk.get("commands"), head, head_index))


def _refinement_under(spec: Path, iface: Path, model, lib):
    """Refinement checked under the deployment profile, like the module's own properties."""
    import tempfile
    from ..compose.interfaces import apply_profile
    from ..tla.cfg import load_cfg
    text, cfg = spec.read_text(errors="replace"), load_cfg(spec.with_suffix(".cfg"))
    if model is not None:
        text, cfg, _ = apply_profile(text, cfg, model)
    with tempfile.TemporaryDirectory(prefix="dxe-rev-") as d:
        m, c = Path(d) / spec.name, Path(d) / spec.with_suffix(".cfg").name
        m.write_text(text)
        c.write_text(cfg.render())
        v, _ = check_refinement(m, c, iface, profile=model.label() if model else "none", lib=lib)
    return v


def _interface_path(root: Path, bundle: tuple[str, ...]) -> Path | None:
    """The bundle's interface spec, from the tree's own copy: review compares trees, and the
    registry-routed path would read shared LATEST bytes for both sides. Refuses when several
    specs are present rather than guessing which one the interface is. Multi-.tla dirs refuse
    here (one-tla-per-dir design) instead of comparing an arbitrary first member plus the json."""
    try:
        return interface_file_of(tree_interface_dir(root, bundle_name(bundle)))
    except ValueError as exc:
        raise ReviewRefused(f"{bundle_name(bundle)}: {exc}; remove the stale file(s) so review "
                            "reads one interface")


def _iface_json_bytes(root: Path, bundle: tuple[str, ...]):
    """interface.json bytes, None when missing, or a fresh sentinel when unreadable (never equal)."""
    p = tree_interface_dir(root, bundle_name(bundle)) / "interface.json"
    try:
        return p.read_text(errors="replace") if p.exists() else None
    except OSError:
        return object()


def _interface_bytes(root: Path, bundle: tuple[str, ...]) -> tuple:
    """A bundle's interface bytes for change detection: every .tla name+bytes plus the json
    bytes. Never refuses (unlike _interface_path): lets the scan skip unchanged bundles
    before resolving any path, so a stale dir nobody touched refuses nothing."""
    d = tree_interface_dir(root, bundle_name(bundle))
    tla = sorted((p.name, p.read_bytes()) for p in d.glob("*.tla")) if d.is_dir() else []
    return (tla, _iface_json_bytes(root, bundle))


def _clients_of(index: CodeIndex, iface_module: str) -> list[tuple[tuple[str, ...], Path]]:
    out = []
    for b in index.bundles:
        for spec in module_specs(index, b):
            if spec.suffix == ".tla" and iface_module in instances(read_module(spec.read_text(errors="replace"), spec)).values():
                out.append((b, spec))
    return out


def _texts(p: Path | None) -> tuple[str, str | None] | None:
    """A spec's text and its cfg's text: a change to either is a change to the spec."""
    if p is None:
        return None
    cfg = p.with_suffix(".cfg")
    return p.read_text(errors="replace"), (cfg.read_text(errors="replace") if cfg.exists() else None)


def _relpath(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def review(base_root: str | Path, head_root: str | Path, *, service: str, profile: str | None = None,
           store: str | Path | None = None, git_root: str | Path | None = None,
           head_ref: str | None = None, intent: str | Path | None = None,
           delta_spec: str | Path | None = None) -> dict:
    """The review (module docstring). The head's code is reviewed against the base's person-decided state
    (``layout.decisions_from``), and the head's edits to that state are listed as ``decision_changes``. Results
    carry ``origin`` and the review counts them in ``origins``.

    ``store``: the golden store to judge the change against (a file path). Absent, the repository's registered pointer
    is read (``guard.golden_of``). ``git_root``/``head_ref`` name the repository and commit the two trees came from,
    when they came from git: an export carries no history, and the golden's ancestry cannot be read from one.
    ``intent`` (slice d): the change's intent record, whose items the review's findings are mapped to in the
    ``provenance`` block — a finding no item requests is labelled ``unrequested change``. Absent, the block is
    ``None`` and nothing is mapped; an unreadable or invalid record refuses the review.
    ``delta_spec`` (slice c): the delta requirement model spec (a TLA+ module, its cfg beside it) that justifies a
    feature's new behaviour. When given, the equivalence line becomes the three-way ``head ⊆ base ∪ delta`` check
    and an unjustified new behaviour is reported as a side-effect candidate. When a feature item expects a delta and
    none is given, the line is omitted, never silently read as rec1's head ⊆ base."""
    from ..layout import decisions_from
    from .decisions import decision_changes
    from .report import report_template
    base_root, head_root = Path(base_root).resolve(), Path(head_root).resolve()
    with decisions_from(head_root, base_root):
        out = _review(base_root, head_root, service=service, profile=profile, store=store,
                      git_root=git_root, head_ref=head_ref, intent=intent, delta_spec=delta_spec)
    out["decision_changes"] = decision_changes(base_root, head_root)
    out["origins"] = _origins(out)
    out["report_template"] = report_template(out)
    out["next"] = ("submit this review's plain-words report via check_review_report "
                   "(report_template is the entry skeleton)")
    return out


def _origins(out: dict) -> dict:
    """Counts by origin over the module re-checks and the touched proposals, plus the provenance block's
    ``unrequested change`` findings, and one summary line."""
    counts: dict[str, int] = {}
    for m in out.get("modules") or []:
        for o in (m.get("origins") or {}).values():
            counts[o] = counts.get(o, 0) + 1
    for p in (out.get("touched_proposals") or {}).get("proposals") or []:
        if p.get("origin"):
            counts[p["origin"]] = counts.get(p["origin"], 0) + 1
    for f in (out.get("provenance") or {}).get("findings", {}).get("proposals") or []:
        if f.get("origin") == UNREQUESTED_CHANGE:
            counts[UNREQUESTED_CHANGE] = counts.get(UNREQUESTED_CHANGE, 0) + 1
    for f in (out.get("provenance") or {}).get("findings", {}).get("implications") or []:
        if f.get("origin") == UNREQUESTED_CHANGE:
            counts[UNREQUESTED_CHANGE] = counts.get(UNREQUESTED_CHANGE, 0) + 1
    order = ("introduced", "touched", "resolved", "pre-existing", "no-base", UNREQUESTED_CHANGE)
    line = ", ".join(f"{counts[o]} {o}" for o in order if counts.get(o)) or "nothing to attribute"
    return {"counts": counts, "summary": line}


def _read_intent(intent: str | Path) -> dict:
    """Read and schema-check the change's intent record; a missing, unreadable or invalid one is a
    review refusal, never a guess (slice d: the provenance map cannot be built from a bad record)."""
    from ..survey.intent import validate_intent
    p = Path(intent)
    if not p.is_file():
        raise ReviewRefused(f"intent is not a file: {intent}")
    try:
        rec = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ReviewRefused(f"cannot read intent {intent}: {exc}") from exc
    errors = validate_intent(rec)
    if errors:
        raise ReviewRefused("invalid intent: " + "; ".join(errors))
    return rec


def _expects_delta(intent_record: dict | None) -> bool:
    """Whether the intent's items demand a delta requirement model: a feature item binds to a
    falsifiable property that must be justified by the delta (slice b), so the three-way check owes
    a ``head ⊆ base ∪ delta`` line. A bug-fix intent expects no delta and collapses to rec1."""
    return intent_record is not None and any(
        isinstance(it.get("property"), dict) and it["property"].get("kind") == "feature"
        for it in intent_record.get("items") or [])


def _resolve_delta(head_root: Path, delta_spec: str | Path | None) -> Path | None:
    """The delta requirement model spec as a resolved path, relative to the head tree unless absolute."""
    if delta_spec is None:
        return None
    p = Path(delta_spec)
    return p.resolve() if p.is_absolute() else (head_root / p).resolve()


def _review(base_root: Path, head_root: Path, *, service: str, profile: str | None = None,
            store: str | Path | None = None, git_root: str | Path | None = None,
            head_ref: str | None = None, intent: str | Path | None = None,
            delta_spec: str | Path | None = None) -> dict:
    base, head = tree_index(base_root), tree_index(head_root)        # a Java tree's own index
    intent_record = _read_intent(intent) if intent is not None else None
    delta_path = _resolve_delta(head_root, delta_spec)
    expects_delta = _expects_delta(intent_record)
    checks: dict[str, dict] = {}          # reviewed spec relpath -> its checks and runs, reused by the golden block
    touched = touched_symbols(base, head)
    tset = set(touched)
    touched_modules = sorted({(head.symbols.get(s) or base.symbols.get(s)).module for s in touched})
    deploy_changes = changed_files(base_root, head_root, DEPLOY_SUFFIXES)
    head_models = propose(head_root, service, index=head)
    base_models = propose(base_root, service, index=base)
    prof = profile or ("prod" if "prod" in head_models else next(iter(sorted(head_models)), None))
    model = head_models.get(prof)
    base_model = base_models.get(prof)

    # specs changed or under touched modules
    spec_bundles = []
    for b in head.bundles:
        hs = {_relpath(head_root, p): p for p in module_specs(head, b)}
        bs = {_relpath(base_root, p): p for p in module_specs(base, b)} if all(m in base.modules for m in b) else {}
        changed_specs = sorted(k for k in set(hs) | set(bs) if _texts(hs.get(k)) != _texts(bs.get(k)))
        # an interface-only change reviews too: clients pin the text, so a new, changed or
        # deleted contract is news even when no code moved (byte-compared, like module specs)
        if all(m in base.modules for m in b) and \
                _interface_bytes(base_root, b) == _interface_bytes(head_root, b):
            iface_differs = False             # unchanged interface: no path needed, no refusal
        else:
            hi0 = _interface_path(head_root, b)
            bi0 = _interface_path(base_root, b) if all(m in base.modules for m in b) else None
            iface_differs = (hi0.read_text(errors="replace") if hi0 else None) != \
                (bi0.read_text(errors="replace") if bi0 else None) or \
                _iface_json_bytes(head_root, b) != _iface_json_bytes(base_root, b)
        if changed_specs or any(m in touched_modules for m in b) or iface_differs:
            spec_bundles.append((b, hs, bs, changed_specs))

    # 2. the gate, before anything is checked
    problems = []
    renames: dict[tuple, dict[str, str]] = {}
    for b, _hs, _bs, _changed in spec_bundles:
        hi = _interface_path(head_root, b)
        if hi is None:
            continue
        try:
            rec = tree_read_record(head_root, bundle_name(b))
        except ValueError as exc:
            raise ReviewRefused(f"{exc}; restore it from version control — do not re-publish, "
                                "which would drop the pins")
        if rec is None:
            raise ReviewRefused(f"{bundle_name(b)}: interface.json is missing alongside {hi.name}; restore "
                                "it from version control — do not re-publish, which would drop the pins")
    for b, hs, bs, changed in spec_bundles:
        renames[b] = pair_renamed_specs(hs, bs)
        for k in changed:
            if k.endswith(".tla") and k in hs:
                bpath = bs[k] if k in bs else (bs[renames[b][k]] if k in renames[b] else None)
                problems += [f"{k}: {p}" for p in gate_spec_edits(bpath.read_text(errors="replace") if bpath else None,
                                                                  hs[k].read_text(errors="replace"), tset, head, b,
                                                                  model)]
    if problems:
        raise ReviewRefused("the head specs change elements this diff does not justify:\n- " + "\n- ".join(problems))

    modules: list[ModuleReview] = []
    implications: list[dict] = []                 # one entry per property broken or restored
    stop_reasons, client_rechecks, out_of_clone = [], [], []
    stale_pins, handoffs = [], []
    for b, hs, bs, changed in spec_bundles:
        mr = ModuleReview(bundle_name(b))
        mr.renamed = renames[b]
        for k in sorted(hs):
            bpath = bs[k] if k in bs else (bs[renames[b][k]] if k in renames[b] else None)
            if k.endswith(".als"):                        # Alloy models are diffed and re-checked too
                _review_als(mr, k, hs[k], bpath, implications, head_index=head, base_index=base, checks=checks)
                continue
            if not k.endswith(".tla"):
                continue
            cfg_h = hs[k].with_suffix(".cfg")
            cfg_b = bpath.with_suffix(".cfg") if bpath else None
            mr.specs[k] = spec_diff(bpath.read_text(errors="replace") if bpath else None, hs[k].read_text(errors="replace"),
                                    cfg_b.read_text(errors="replace") if cfg_b and cfg_b.exists() else "",
                                    cfg_h.read_text(errors="replace") if cfg_h.exists() else "")
            if not cfg_h.exists():
                continue
            hk, bk = {}, {}
            mr.checks[k] = _check(head, b, hs[k], model, keep=hk)
            checks[k] = {"head": mr.checks[k], "head_run": hk.get("run")}
            if bpath is not None and cfg_b and cfg_b.exists():
                mr.base_checks[k] = _check(base, b, bpath, base_model, keep=bk)
                checks[k]["base"], checks[k]["base_run"] = mr.base_checks[k], bk.get("run")
                bo, ho = mr.base_checks[k], mr.checks[k]
                failed = ("violated", "deadlock")     # a deadlock is the failure of deadlock-freedom

                def name(o):
                    return o.get("violated") or "deadlock-freedom"
                if bo.get("outcome") in failed and ho.get("outcome") == "clean":
                    mr.restores.append(name(bo))
                    mr.origins[k] = "resolved"
                    implications.append(tla_entry(name(bo), "restores", k, "resolved", bk.get("run"), bpath, base))
                if bo.get("outcome") == "clean" and ho.get("outcome") in failed:
                    mr.breaks.append(name(ho))
                    mr.origins[k] = "introduced"
                    implications.append(tla_entry(name(ho), "breaks", k, "introduced", hk.get("run"), hs[k], head))
                if bo.get("outcome") in failed and ho.get("outcome") in failed:
                    mr.origins[k] = "pre-existing"
                if k not in mr.origins and bo.get("outcome") == "clean" and ho.get("outcome") == "unmodelled":
                    mr.origins[k] = "introduced"
                    mr.origin_reasons[k] = ho.get("reason") or "head side not modelled: cited code absent"
                if k not in mr.origins and bo.get("outcome") == "unmodelled" and ho.get("outcome") == "clean":
                    mr.origins[k] = "resolved"
                    mr.origin_reasons[k] = bo.get("reason") or "base side not modelled: cited code absent"
                if k not in mr.origins and bo.get("outcome") == ho.get("outcome") == "unmodelled":
                    mr.origins[k] = "pre-existing"
                    mr.origin_reasons[k] = ho.get("reason") or "both sides not modelled: cited code absent"
                # a changed property sentence is itself an origin, but only when both sides were
                # modelled: a refused side keeps its refusal visible and is not given an origin here
                if k not in mr.origins and all(o.get("outcome") in _MODELLED for o in (bo, ho)):
                    btext = bpath.read_text(errors="replace") if bpath else None
                    changed = _changed_properties(btext, hs[k].read_text(errors="replace"),
                                                  cfg_b.read_text(errors="replace") if cfg_b and cfg_b.exists() else "",
                                                  cfg_h.read_text(errors="replace") if cfg_h.exists() else "") \
                        if btext is not None else []
                    if changed:
                        mr.origins[k] = "introduced"
                        mr.origin_reasons[k] = f"property text changed: {', '.join(changed)}"
                # version-to-version behaviour comparison: head traces within base traces,
                # beside restores/breaks, never instead of them (equivalence.py). With a delta
                # (slice c) the question becomes head traces within base ∪ delta, and an unjustified
                # new behaviour is a side-effect candidate. Modelled sides only: a refused or
                # unmodelled side has no trace set to compare.
                if (bo.get("outcome") in _MODELLED and ho.get("outcome") in _MODELLED
                        and bo.get("outcome") != "unmodelled" and ho.get("outcome") != "unmodelled"):
                    if expects_delta and delta_path is None:
                        # a feature item expects a delta requirement model; without one the line
                        # is omitted, never silently read as rec1's head ⊆ base.
                        eq = {"status": "omitted",
                              "entry": _three_way_omitted(
                                  k, "a feature item expects a delta requirement model, but no "
                                      "delta_spec was given")}
                    else:
                        try:
                            eq = _check_equivalence(bpath, hs[k], cfg_h, base_index=base,
                                                    head_index=head,
                                                    profile=model.label() if model else "none",
                                                    lib=library(head, b),
                                                    delta_spec=delta_path)
                        except Exception as exc:      # the review goes on; the line names why
                            entry = _three_way_omitted(k, f"{type(exc).__name__}: {exc}") \
                                if expects_delta or delta_path is not None else \
                                {"property": "HeadTracesWithinBase", "effect": "omitted",
                                 "spec": k, "origin": None, "lang": "tla",
                                 "claim": "every behaviour the head spec allows is allowed by the base spec (head traces within the base trace set, within bounds)",
                                 "claim_missing": False, "counterexample": None, "code": [],
                                 "test_outline": None,
                                 "test_outline_reason": "no diverging trace: the subset check was not run",
                                 "in_words_owed": "one sentence in the person's domain words: why no behaviour comparison was made for this pair",
                                 "equivalence": {"status": "omitted", "bounds": {},
                                                 "reason": f"{type(exc).__name__}: {exc}"}}
                            eq = {"status": "omitted", "entry": entry}
                    mr.equivalence[k] = {kk: vv for kk, vv in eq.items() if kk != "run"}
                    if eq.get("status") in ("diverges", "side-effect-candidate"):
                        implications.append(eq["entry"])
                        if k not in mr.origins:
                            mr.origins[k] = "introduced"
                            mr.origin_reasons[k] = (
                                "head has a behaviour neither the base spec nor the delta requirement "
                                "model allows (confirmed against the head code)" if eq.get("status") == "side-effect-candidate" else
                                "head has a behaviour the base spec does not allow "
                                "(confirmed against both versions' code)")
                    # diverges-unconfirmed, side-effect-candidate and omitted stay named in
                    # mr.equivalence only (design s2/s4): only a confirmed divergence or a
                    # confirmed side-effect candidate joins implications.

            elif mr.checks[k].get("outcome") in ("violated", "deadlock"):
                mr.origins[k] = "no-base"
            elif mr.checks[k].get("outcome") == "unmodelled":
                mr.origins[k] = "no-base"
                mr.origin_reasons[k] = mr.checks[k].get("reason") or "head side not modelled: cited code absent"
        # 3-5. refinement and the stop rule
        hi, bi = _interface_path(head_root, b), _interface_path(base_root, b)
        if hi is not None:
            tla_changed = bi is None or bi.read_text(errors="replace") != hi.read_text(errors="replace")
            pins_changed = _iface_json_bytes(head_root, b) != _iface_json_bytes(base_root, b)
            iface_changed = tla_changed or pins_changed
            refines = True
            for k in sorted(hs):
                if k.endswith(".tla") and hs[k].with_suffix(".cfg").exists() and \
                        set(read_module(hi.read_text(errors="replace")).variables) <= set(read_module(hs[k].read_text(errors="replace")).variables):
                    try:
                        v = _refinement_under(hs[k], hi, model, library(head, b))
                        mr.interface[k] = _summary(v)
                        refines = refines and v.outcome == "clean"
                    except Refusal as exc:
                        mr.interface[k] = {"refused": str(exc)}
                        refines = False
            mr.interface["changed"] = iface_changed
            mr.interface["refined"] = refines
            if not iface_changed and refines:
                stop_reasons.append(f"{bundle_name(b)}: interface unchanged and still refined; clients unaffected")
            else:
                why = "interface changed" if tla_changed else ("interface pins changed" if pins_changed
                                                               else "module no longer refines its interface")
                iname = read_module(hi.read_text(errors="replace")).name
                for cb, cspec in _clients_of(head, iname):
                    if cb == b:
                        continue
                    if not cspec.with_suffix(".cfg").exists():
                        continue                        # cfg-less specs are diffed, not checked (main loop)
                    res = _check(head, cb, cspec, model)
                    client_rechecks.append({"client": bundle_name(cb), "spec": _relpath(head_root, cspec),
                                            "because": f"{bundle_name(b)}: {why}", "head": res})
                rec = tree_read_record(head_root, bundle_name(b))
                named = {c: p for c, p in sorted((rec.clients if rec else {}).items())
                         if not all(m in head.modules for m in c.split("+"))}
                for client, pin in named.items():
                    out_of_clone.append(f"{client} (pins {pin}) is not in this clone and needs re-checking "
                                        f"against {bundle_name(b)}'s new interface")
                # current follows the head interface text, not only the record: an edit
                # without a republish is current at its edited text (review/handoffs.py)
                published = rec.version if rec else None
                current = _iface_digest(hi.read_text(errors="replace"))
                handoffs += handoff_rows(bundle_name(b), current, named, published)
                stale_pins += stale_lines(bundle_name(b), current, named, published)
        elif bi is not None:
            mr.interface["changed"] = True
            mr.interface["deleted"] = True
            mr.interface["refined"] = False
            iname = read_module(bi.read_text(errors="replace")).name
            for cb, cspec in _clients_of(head, iname):
                if cb == b:
                    continue
                if not cspec.with_suffix(".cfg").exists():
                    continue                            # cfg-less specs are diffed, not checked (main loop)
                res = _check(head, cb, cspec, model)
                client_rechecks.append({"client": bundle_name(cb), "spec": _relpath(head_root, cspec),
                                        "because": f"{bundle_name(b)}: interface deleted", "head": res})
            try:
                rec = tree_read_record(base_root, bundle_name(b))
            except ValueError:
                rec = None
            if rec is None:
                out_of_clone.append(f"{bundle_name(b)}: base pin registry unavailable; out-of-clone clients "
                                    "unknown")
            named = {c: p for c, p in sorted((rec.clients if rec else {}).items())
                     if not all(m in head.modules for m in c.split("+"))}
            for client, pin in named.items():
                out_of_clone.append(f"{client} (pins {pin}) is not in this clone and needs re-checking: "
                                    f"{bundle_name(b)}'s interface was deleted")
            handoffs += handoff_rows(bundle_name(b), None, named)
            stale_pins += stale_lines(bundle_name(b), None, named)
        modules.append(mr)

    # drift and unmodelled change
    cited: dict[str, list[str]] = {}
    for b in head.bundles:
        for spec in module_specs(head, b):
            for r in spec_code_refs(spec):
                s = head.resolve(r)
                if s is not None:
                    cited.setdefault(s.name, []).append(_relpath(head_root, spec))
    by_spec: dict[str, set] = {}                  # what each model cites, for the stale-model flag
    for sym, specs in cited.items():
        for sp in specs:
            by_spec.setdefault(sp, set()).add(sym)
    drift, unmodelled = [], []
    assumed_callee_touched: list[str] = []
    unmodelled_syms = []
    for sym in touched:
        if sym in cited:
            specs_changed = any(cs in ms.specs and ms.specs[cs] for ms in modules for cs in cited[sym])
            if not specs_changed:
                drift.append(f"{sym} changed, but {', '.join(sorted(set(cited[sym])))} did not")
        else:
            s = head.symbols.get(sym) or base.symbols.get(sym)
            if s.kind in ("function", "method"):
                unmodelled.append(f"{sym} ({s.module}): no spec cites it")
                unmodelled_syms.append((sym, s.module, s.kind))

    # audited assumptions (compose/assumptions.py): a touched symbol that an @assume tag
    # anchors to is flagged, never a refusal -- the anchored callee may be behaviour-
    # preserving, and the flag is the person's cue to re-check the assumption.
    try:
        from ..compose.assumptions import assumed_callees
        for row in assumed_callees(head_root, head):
            sym = head.resolve(row["callee"]) or base.resolve(row["callee"])
            callee = sym.name if sym is not None else row["callee"]
            if callee in tset and row["callee"] not in assumed_callee_touched:
                assumed_callee_touched.append(
                    f"{callee} changed, but {row['spec']} ({row['definition']}) assumes its "
                    f"behaviour ({row['interface']}); re-check the @assume")
    except Exception:                             # the flag block must not refuse the review
        assumed_callee_touched = []

    head_facts = None                             # the head tree's call facts, built once
    if touched:
        try:
            head_facts = call_facts(head_root, head)
        except Exception:                         # each flag says why it is unavailable
            head_facts = None

    # 6. deployment
    deployment = {}
    if deploy_changes:
        for p in sorted(set(base_models) | set(head_models)):
            bm, hm = base_models.get(p), head_models.get(p)
            bv = {k: v.value for k, v in bm.values.items()} if bm else {}
            hv = {k: v.value for k, v in hm.values.items()} if hm else {}
            diffs = sorted(f"{k}: {bv.get(k) or '(none)'} -> {hv.get(k) or '(none)'}" for k in set(bv) | set(hv)
                           if bv.get(k) != hv.get(k))
            if not diffs:
                continue
            rechecks = {}
            for b in head.bundles:
                for spec in module_specs(head, b):
                    if spec.suffix == ".tla" and spec.with_suffix(".cfg").exists():
                        k = _relpath(head_root, spec)
                        before = _check(base, b, base_root / k, bm) if (base_root / k).exists() else None
                        after = _check(head, b, spec, hm)
                        rechecks[k] = {"base": before, "head": after,
                                       "breaks": after.get("violated") if before and before.get("outcome") == "clean"
                                       and after.get("outcome") == "violated" else None}
            deployment[p] = {"changes": diffs, "head_model": hm.label() if hm else None,
                             "confirmation": "owed: the changed deployment model must be confirmed by a person",
                             "rechecks": rechecks}

    from .baseline import attach_skeletons
    from .touched import head_proposals
    bprops = base_proposals(base_root, base)
    try:
        hprops = head_proposals(head_root, head)
    except Exception:
        hprops = None                   # touched_proposals retries, then notes why not
    tp = touched_proposals(head_root, head, touched, proposals=hprops, base_proposals=bprops)
    if hprops is not None:
        attach_skeletons(tp["proposals"], hprops, bprops, base, head, base_model, model)
    detail = _unmodelled_detail(unmodelled_syms, base.symbols, tp["proposals"],
                                frozenset(_fold_failures(_fold_claims(head_root), hprops, cited)))
    provenance_block = provenance(
        intent_record["items"],
        proposals=tp["proposals"],
        implications=implications,
        grounds=None,
        root=str(base_root)) if intent_record is not None else None
    return {
        "base": str(base_root), "head": str(head_root),
        "touched": {"symbols": touched, "modules": touched_modules, "deployment_files": deploy_changes},
        "profile": model.label() if model else "none",
        "modules": [asdict(m) for m in modules],
        "stop_rule": stop_reasons,
        "client_rechecks": client_rechecks,
        "out_of_clone_clients": out_of_clone,
        "stale_pins": stale_pins,
        "handoffs": handoffs,
        "pending_handoffs": pending_handoffs(head_root),
        "restores": sorted({p for m in modules for p in m.restores}),
        "breaks": sorted({p for m in modules for p in m.breaks}),
        "implications": implications,
        "drift": drift,
        "assumed_callee_touched": sorted(set(assumed_callee_touched)),
        "unmodelled": unmodelled,
        "unmodelled_detail": detail,
        "deployment": deployment,
        "touched_proposals": tp,
        "precondition_calls": precondition_calls(base_root, head_root, base, head, touched, head=head_facts),
        "stale_models": _stale(by_spec, head_facts, touched),
        "provenance": provenance_block,
        "golden": _golden(base_root, head_root, store=store, git_root=git_root, head_ref=head_ref,
                          hprops=hprops, checks=checks, head_index=head),
    }


def _golden(base_root: Path, head_root: Path, *, store, git_root, head_ref, hprops, checks, head_index) -> dict:
    """The review's golden block (``review/golden.py``): what the store claims about this change, on which bytes, and
    the items that warn — or refuse it. One resolver, and the review never writes the store."""
    from . import golden
    path, source, pkg = golden.resolve(head_root, store)
    keys = None if hprops is None else {"|".join(sorted(p["state"])) for p in hprops if p.get("state")}
    return golden.assess(
        base_root, head_root, path, source=source, pkg=pkg, git_root=git_root or head_root,
        head_sha=head_ref, head_keys=keys, checks=checks, head_index=head_index,
        proposals_note=None if hprops is not None else "the head tree's proposals could not be made")


def _stale(by_spec: dict[str, set], head_facts, touched) -> dict:
    """The models the change leaves incomplete (``review/stale.py``)."""
    if not touched:
        return {"models": [], "note": "the change touches no symbol"}
    if not by_spec:
        return {"models": [], "note": "no spec in the head tree cites code"}
    if head_facts is None:
        return {"models": [], "note": "call facts unavailable on the head tree"}
    flags = stale_models(by_spec, head_facts[0], touched)
    return {"models": flags, "note": f"{len(flags)} touched function(s) write a model's state, or call a writer of "
                                     f"it, without the model naming them; {len(by_spec)} model(s) checked"}


def review_git(repo: str | Path, base_ref: str, head_ref: str, *, service: str, profile: str | None = None,
               subdir: str = "", store: str | Path | None = None,
               intent: str | Path | None = None,
               delta_spec: str | Path | None = None) -> dict:
    """Review two commits of a git repository. Each is exported with ``git archive`` into a
    temporary directory (no worktree), then reviewed as two trees. ``store`` is judged against the repository,
    whose history is what places the approval in this change (an export carries none). ``intent`` is the
    change's intent record for the ``provenance`` block (slice d). ``delta_spec`` is the delta requirement
    model for the three-way review (slice c)."""
    import subprocess
    import tempfile
    from ..gitexport import extract_tree
    repo = Path(repo).resolve()
    head_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{head_ref}^{{commit}}"],
                              capture_output=True, text=True).stdout.strip() or None
    with tempfile.TemporaryDirectory(prefix="dxe-review-") as d:
        roots = []
        for name, ref in (("base", base_ref), ("head", head_ref)):
            r = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref],
                               capture_output=True, timeout=120)
            if r.returncode != 0:
                raise ReviewRefused(f"git archive {ref} failed: {r.stderr.decode()[:300]}")
            dest = Path(d) / name
            extract_tree(r.stdout, dest)
            roots.append(dest / subdir if subdir else dest)
        out = review(roots[0], roots[1], service=service, profile=profile, store=store,
                     git_root=repo, head_ref=head_sha, intent=intent, delta_spec=delta_spec)
        out["base"], out["head"] = f"{repo}@{base_ref}", f"{repo}@{head_ref}"
        return out
