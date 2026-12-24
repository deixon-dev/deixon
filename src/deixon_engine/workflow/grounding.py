"""E2 grounding checks : ``@grounded`` targets resolve, the feature
instances its interfaces instead of re-stating them, and named golden
properties are re-checked with the feature composed.

Requirements prose may carry the
markers too (``@grounded`` on a requirement sentence); unlisted goldens are
additionally verified automatically (cfg listing is still flagged); and partial
coverage is disclosed per target. All additions are additive: existing keys and
refusal behavior are unchanged."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from ..errors import Refusal

_GOLDEN_AUTO_TIMEOUT = 120


class GroundingRefused(Refusal):
    """Grounding cannot be checked: files outside the feature, an unknown
    interface operation, an unaccepted golden property, or a restated copy
    where an INSTANCE belongs."""


def _interfaces(root: Path) -> dict[str, Path]:
    """Published interface module name -> its .tla (the store composition reads)."""
    from ..layout import state_path
    base = state_path(root, "interfaces")
    out = {}
    if base.is_dir():
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            for p in sorted(d.glob("*.tla")):
                out.setdefault(p.stem, p)
    return out


def _accepted(store: Path) -> set[str]:
    try:
        data = json.loads(store.read_text())
    except (OSError, ValueError) as exc:
        raise GroundingRefused(f"golden store {store} is unreadable: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("properties"), list):
        raise GroundingRefused(f"golden store {store} names no accepted properties")
    return {str(p.get("id")) for p in data["properties"] if isinstance(p, dict) and p.get("id")}


def _prose_targets(requirements: str | Path) -> dict[str, str]:
    """Requirement id -> ``@grounded`` target for prose markers (a requirement may name what grounds it). At most one marker each."""
    from ..refine.requirements import read_requirements
    reqs = read_requirements(Path(requirements).read_text())
    out = {}
    for rid, r in reqs.items.items():
        if len(r.grounded) > 1:
            raise GroundingRefused(f"{rid}: at most one @grounded marker (found {len(r.grounded)})")
        for g in r.grounded:
            if g.startswith("golden:"):
                name = g[len("golden:"):]
                if re.fullmatch(r"[A-Za-z]\w*", name or ""):
                    out[rid] = g
                    break
            elif ":" in g:
                iface, op = g.split(":", 1)
                if re.fullmatch(r"[A-Za-z]\w*", iface or "") and re.fullmatch(r"[A-Za-z]\w*", op or ""):
                    out[rid] = g
                    break
            raise GroundingRefused(f"{rid}: malformed @grounded target {g!r}: want <interface>:<operation> "
                                   "or golden:<property>")
    return out


def _partial_notes(root: Path, resolved: list) -> dict[str, str]:
    """Per-target coverage notes (a verdict on a partial interface
    says so). No record, or a partial one, is noted; fully modelled stays quiet."""
    from ..compose.interfaces import read_record
    out = {}
    for target, path in resolved:
        name = target.split(":", 1)[0]
        rec = read_record(root, path.parent.name)
        if rec is not None and not rec.partial:
            continue
        if rec is None:
            out[target] = f"{name} has no interface record: treated as partial"
        else:
            out[target] = (f"{name} is partial: models {', '.join(rec.operations) or 'nothing'}; "
                           f"unmodelled: {', '.join(rec.unmodelled) or 'nothing'}")
    return out


def _golden_auto(module: str | Path, cfg: str | Path, golden_id: str, spec_file: Path, *,
                library: list) -> str:
    """Verify one golden with the feature composed, without requiring the agent
    to wire it into the cfg: the feature spec plus the golden's definition,
    checked alone. Returns holds | violated | uncheckable: ..."""
    from ..checker.tlc import run_tlc
    from ..tla.cfg import TlcConfig, load_cfg
    from ..tla.text import load_module
    conf = load_cfg(cfg)
    feat = load_module(module)
    defn = load_module(spec_file).definitions.get(golden_id)
    if defn is None:
        return f"uncheckable: {golden_id} is not defined in {spec_file.name}"
    name, i = f"Gold{golden_id}", 0
    while name in feat.definitions:
        i += 1
        name = f"Gold{golden_id}{i}"
    text = Path(module).read_text()
    stalk = f"\n{name} == {defn.body}\n"
    text = text.replace("====\n", stalk + "====\n", 1) if "====\n" in text else text + stalk
    temporal = re.search(r"\[\]\s*\[", defn.body) is not None
    with tempfile.TemporaryDirectory(prefix="dxe-gold-") as d:
        dpath = Path(d)
        (dpath / Path(module).name).write_text(text)
        (dpath / Path(cfg).name).write_text(TlcConfig(
            specification=conf.specification, init=conf.init, next=conf.next,
            invariants=[] if temporal else [name], properties=[name] if temporal else [],
            constants=dict(conf.constants), symmetry=conf.symmetry).render())
        run = run_tlc(dpath / Path(module).name, dpath / Path(cfg).name,
                      timeout=_GOLDEN_AUTO_TIMEOUT, library=library)
    if run.outcome in ("invariant", "property") and run.violated == name:
        return "violated"
    if run.outcome == "clean":
        return "holds"
    return f"uncheckable: {run.outcome}: {(run.message or '')[:120]}"


def _read_intent(intent_path: str | Path) -> dict:
    """Read and schema-check the intent record; a bad or invalid one is a grounding refusal, never a guess."""
    from ..survey.intent import validate_intent
    p = Path(intent_path)
    if not p.is_file():
        raise GroundingRefused(f"intent is not a file: {intent_path}")
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        raise GroundingRefused(f"cannot read intent {intent_path}: {exc}") from None
    errors = validate_intent(rec)
    if errors:
        raise GroundingRefused("invalid intent: " + "; ".join(errors))
    return rec


def _delta_property_names(module: str | Path, cfg: str | Path) -> set[str]:
    """The delta requirement model's properties: TLA+ invariants and properties carrying ``@req``."""
    from .carry import specs_r_obligations
    return set(specs_r_obligations(module, cfg))


STALE = "stale-context"


def _grounded_store(root: Path) -> Path:
    from ..layout import state_path
    return state_path(root, "grounded.json")


def _doc_key(root: Path, doc: str | Path) -> str:
    p = Path(doc).resolve()
    try:
        return str(p.relative_to(Path(root).resolve()))
    except ValueError:
        return str(p)


def _golden_digest(store: Path, golden_id: str) -> str | None:
    """The accepted property record for ``golden_id`` in ``store``, hashed; None when it is gone."""
    import hashlib
    try:
        data = json.loads(store.read_text())
    except (OSError, ValueError):
        return None
    for p in (data.get("properties") or []) if isinstance(data, dict) else []:
        if isinstance(p, dict) and str(p.get("id")) == golden_id:
            return hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
    return None


def _current(root: Path, target: str, rec: dict) -> tuple[str | None, str | None]:
    """(path, digest) of ``target`` as it resolves now; (None, None) when it no longer resolves.
    An interface is its resolved ``.tla`` (``content_sha``: whitespace never moves it); a
    registry-routed interface resolves into its version directory, so a re-publication moves
    the path. A golden is its accepted property record in the store the check read."""
    from .active import content_sha
    head, _, tail = target.partition(":")
    if head == "golden":
        store = Path(rec.get("path") or "")
        return str(store), _golden_digest(store, tail)
    p = _interfaces(root).get(head)
    if p is None or not p.is_file():
        return None, None
    return str(p.resolve()), content_sha(p)


def _record_grounded(root: Path, keys: list[str], targets: list[str], store: Path | None) -> None:
    """Write once, after every check passed: the digest of each target, under each key."""
    entries = {}
    for t in targets:
        rec = {"path": str(Path(store).resolve())} if t.startswith("golden:") and store else {}
        path, digest = _current(root, t, rec)
        if digest is not None:
            entries[t] = {"path": path, "sha": digest}
    p = _grounded_store(root)
    try:
        data = json.loads(p.read_text()) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for k in keys:
        data[k] = {"targets": entries}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def stale_context(root: str | Path, requirements: str | Path,
                  module: str | Path | None = None) -> list[str]:
    """``stale-context`` reasons: a ``@grounded`` target whose interface was re-published, or
    whose golden was re-approved, since ``check_grounding`` recorded it for this requirements
    document (or, for spec-side markers, this feature spec). It catches a changed contract,
    not drifted code: a code change nobody re-publishes moves no hash. Re-running
    ``check_grounding`` clears it."""
    root = Path(root)
    p = _grounded_store(root)
    try:
        data = json.loads(p.read_text()) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        return []
    keys = [_doc_key(root, requirements)] + ([_doc_key(root, module)] if module is not None else [])
    targets: dict[str, dict] = {}
    for k in keys:
        rec = data.get(k)
        if isinstance(rec, dict) and isinstance(rec.get("targets"), dict):
            for t, e in rec["targets"].items():
                if isinstance(e, dict):
                    targets.setdefault(t, e)
    out = []
    for t, e in sorted(targets.items()):
        path, digest = _current(root, t, e)
        if digest is None:
            why = "it no longer resolves"
        elif path != e.get("path") or digest != e.get("sha"):
            why = "re-approved" if t.startswith("golden:") else "re-published"
        else:
            continue
        out.append(f"{STALE}: {t} changed since check_grounding ({why}); re-run check_grounding "
                   "on the feature spec")
    return out


def check_grounding(root: str | Path, feature: str, module: str | Path, cfg: str | Path,
                    store: str | Path | None = None,
                    requirements: str | Path | None = None,
                    intent: str | Path | None = None) -> dict:
    """Verify a feature's grounding and run its composed check.

    Refuses feature files outside ``.deixon/features/<name>/``, ``@grounded``
    targets naming no published operation or no accepted golden property, and a
    feature that re-states an interface instead of instancing it. Runs the
    feature's composition check; named golden properties listed in its cfg count
    as re-checked, named-but-unlisted ones are flagged (and additionally verified
    automatically). Requirements prose may carry ``@grounded`` markers too
    (``requirements``); partial coverage is disclosed per target.

    ``intent`` (the change-intent record) extends grounding to the delta
    requirement model (piece b): a feature item's ``property`` binding must name
    one of the delta model's ``@req`` properties (the refined specs-R), and each
    such item's ``requirements`` link is reported alongside. A feature item whose
    property names nothing in the delta model is refused, never assumed.
    """
    from ..compose.composition import check_composition
    from ..compose.interfaces import instances
    from ..refine.features import check_inside
    from ..layout import platform_dir
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module

    root = Path(root)
    home_dir = check_inside(root, feature, module, cfg)
    mod_path, cfg_path = Path(module), Path(cfg)
    mod = load_module(mod_path)
    conf = load_cfg(cfg_path)
    targets = sorted({t for d in mod.definitions.values() for t in d.tags.grounded})
    prose = _prose_targets(requirements) if requirements is not None else {}
    targets = sorted(set(targets) | set(prose.values()))
    ifaces = _interfaces(root)
    instanced = set(instances(mod).values())
    grounded, missing_iface, restated, resolved = [], [], [], []
    for target in targets:
        head, _, tail = target.partition(":")
        if head != "golden":
            if head not in ifaces:
                missing_iface.append(target)
                continue
            ops = set(load_module(ifaces[head]).definitions)
            if tail not in ops:
                raise GroundingRefused(
                    f"@grounded {target!r}: interface {head} publishes no operation {tail!r}")
            if head not in instanced:
                restated.append(head)
            grounded.append({"target": target, "source": "published"})
            resolved.append((target, ifaces[head]))
    if missing_iface:
        raise GroundingRefused(
            f"@grounded names unpublished interface(s): {', '.join(missing_iface)}")
    if restated:
        raise GroundingRefused(
            f"the feature re-states {', '.join(sorted(set(restated)))} instead of instancing "
            f"it (INSTANCE is the check against the real behaviour)")
    accepted: set[str] = set()
    golden_targets = sorted({t.split(":", 1)[1] for t in targets if t.startswith("golden:")})
    golden_specs: dict[str, str] = {}
    if golden_targets:
        if store is None:
            raise GroundingRefused("the feature names golden properties but no golden store was given")
        accepted = _accepted(Path(store))
        unknown = [g for g in golden_targets if g not in accepted]
        if unknown:
            raise GroundingRefused(
                f"@grounded names golden propertie(s) never accepted: {', '.join(unknown)}")
        try:
            data = json.loads(Path(store).read_text())
            golden_specs = {str(p.get("id")): str(p.get("spec", "")) for p in data.get("properties", [])
                            if isinstance(p, dict) and p.get("id")}
        except (OSError, ValueError):
            golden_specs = {}
    checked = set(conf.invariants + conf.properties)
    rechecked = [g for g in golden_targets if g in checked]
    not_rechecked = [g for g in golden_targets if g not in checked]
    verdict, _run = check_composition(mod_path, cfg_path, root=root)
    out = {"grounded": grounded, "rechecked": rechecked, "not_rechecked": not_rechecked,
           "outcome": verdict.outcome,
           "violated": verdict.violated if verdict.outcome == "violated" else None}
    if prose:
        out["grounded_reqs"] = {rid: prose[rid] for rid in sorted(prose)}
    if partial := _partial_notes(root, resolved):
        out["partial"] = partial
    if not_rechecked and store is not None:
        lib = sorted({p.parent for p in list(ifaces.values())} | {home_dir}) + [platform_dir()]
        auto = {}
        for g in not_rechecked:
            spec = golden_specs.get(g)
            auto[g] = _golden_auto(mod_path, cfg_path, g, Path(store).parent / spec, library=lib) \
                if spec else f"uncheckable: store names no spec for {g}"
        out["golden_auto"] = auto
    if any((home_dir / n).exists() for n in ("model.als",)) or \
            any(home_dir.glob("*.als")):
        out["alloy"] = "stated context only: Alloy has no interfaces yet, so the Alloy side is not grounded"
    if intent is not None:
        delta = _delta_property_names(mod_path, cfg_path)
        items: dict[str, dict] = {}
        for it in _read_intent(intent).get("items") or []:
            prop = it.get("property")
            if not isinstance(prop, dict) or prop.get("kind") != "feature":
                continue
            pid = prop.get("id")
            grounded = isinstance(pid, str) and pid in delta
            if not grounded:
                raise GroundingRefused(
                    f"intent item '{it['id']}' is not grounded: its property {pid!r} names no "
                    f"@req property of the delta requirement model")
            items[it["id"]] = {"property": pid, "requirements": it.get("requirements"),
                               "grounded": True}
        out["intent_items"] = items
    keys = [_doc_key(root, mod_path)] + ([_doc_key(root, requirements)] if requirements is not None else [])
    _record_grounded(root, keys, targets, Path(store) if store is not None else None)
    return out
