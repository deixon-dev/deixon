"""Interfaces, refinement and neighbours.

- **Publishing** an interface records what it covers: the exported operations its
  ``@code`` tags model, whether it is partial, and a version (a digest of its text).
  Publishing is refused for a module not in this clone, for a file under a client's
  ``assumed/`` directory, and for an interface whose variables the module spec does not
  declare (the refinement mapping is the identity).
- **Refinement** is checked by TLC as a ``PROPERTY``: a wrapper module extends the module
  spec, instantiates the interface by name, and asserts the interface's specification.
- **Clients import, never copy**: a client spec may change a neighbour's variables only
  through the neighbour interface's operators (``lint_client_imports``).
- **Neighbours** of a spec are read from its ``INSTANCE`` lines: a published interface, a
  client-side assumed interface, or (when nothing is instantiated for a module the slice
  touches) unconstrained. Every verdict lists them.
- **Profiles**: ``apply_profile`` binds a spec to a deployment model — the number of
  in-process copies becomes the ``Instances`` constant and the database platform module is
  the one the model's isolation level names.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..checker.tlc import TLCRun, run_sany, run_tlc
from ..deploy.model import DB_ISOLATION_MODULE, DeploymentModel
from ..driver.identity import resolve_decided_by
from ..errors import PromotionBlocked, Refusal, SpecError
from ..index.python import CodeIndex, build_index, bundle_name
from ..layout import get_or_create_root_id, interface_dir, module_spec_dir, platform_dir, registry_for
from ..layout import pin_override, pin_overrides, tree_interface_dir, tree_state_path
from ..registry.folder import check_storable, pins_for_client
from ..survey.coverage import module_specs
from ..lints.findings import Finding
from ..tla.cfg import TlcConfig, load_cfg
from ..tla.text import TlaModule, identifiers, load_module, primed_variables, read_module, top_level_conjuncts
from ..verdict import Verdict
from ..layout import STATE, state_path


class PublishRefused(Refusal):
    pass


_INSTANCE = re.compile(r"^INSTANCE\s+(\w+)")


def instances(mod: TlaModule) -> dict[str, str]:
    """alias -> instantiated module name, for ``Alias == INSTANCE M ...`` definitions."""
    out = {}
    for name, d in mod.definitions.items():
        m = _INSTANCE.match(d.body)
        if m:
            out[name] = m.group(1)
    return out


def dependants(root: str | Path, provider: str) -> list[dict]:
    """Every client pinning ``provider``'s interface: client, root id, version, time.

    Without a registry the tree's record answers (its ``clients`` map); with one, the
    registry's ``pins.jsonl`` (latest pin per client wins). ``root`` only provides the
    registry config (any tree sharing it)."""
    reg = registry_for(root)
    if reg is None:
        rec = read_record(Path(root), provider)
        return [{"client": c, "client_root_id": None, "version": v, "at": None}
                for c, v in sorted((rec.clients if rec else {}).items())]
    latest: dict[str, dict] = {}
    for rec in reg.read_jsonl(("pins.jsonl",)):
        if rec.get("provider") == provider and rec.get("client") and rec.get("version"):
            latest[rec["client"]] = rec
    return [{"client": c, "client_root_id": r.get("client_root_id"), "version": r["version"],
             "at": r.get("at")} for c, r in sorted(latest.items())]


def stale_dependants(root: str | Path, provider: str, version: str) -> list[dict]:
    """The dependants whose pin is not ``version``: the re-check list."""
    return [d for d in dependants(root, provider) if d["version"] != version]


def library(index: CodeIndex, client: tuple[str, ...] | None = None) -> list[Path]:
    """Directories TLC searches: every published interface, the client's assumptions, the platform.

    With a registry configured, the registry's pinned versions come first (the
    client's pin, else LATEST), ahead of the tree's own copies. Without one, this is exactly
    the search path used before registries."""
    dirs = []
    reg = registry_for(index.root)
    if reg is not None:
        dirs += _registry_lib_dirs(reg, index, client)
    base = tree_state_path(index.root, "interfaces")
    if base.is_dir():
        dirs += sorted(p for p in base.iterdir() if p.is_dir())
    if client is not None:
        for m in client:
            if m not in index.modules:
                continue  # pin keys may name out-of-clone clients; only real ones have assumed dirs
            a = module_spec_dir(index, (m,)) / "assumed"
            if a.is_dir():
                dirs += sorted(p for p in a.iterdir() if p.is_dir())
    return dirs + [platform_dir()]


def _registry_lib_dirs(reg, index: CodeIndex, client: tuple[str, ...] | None) -> list[Path]:
    pins = pins_for_client(reg, bundle_name(client)) if client is not None else {}
    out = []
    ibase = reg.root / "interfaces"
    if not ibase.is_dir():
        return out
    for bdir in sorted(p for p in ibase.iterdir() if p.is_dir()):
        version = pin_override(bdir.name) or pins.get(bdir.name)
        if version is None:
            try:
                version = (bdir / "LATEST").read_text().strip() or None
            except OSError:
                version = None
        if version is not None and (bdir / version).is_dir():
            out.append(bdir / version)
    return out


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


@dataclass
class InterfaceRecord:
    bundle: str
    module: str
    version: str
    partial: bool
    operations: list[str]
    unmodelled: list[str]
    clients: dict[str, str]          # client bundle -> version it pins
    owner: str | None = None         # the team that owns the interface
    root_id: str | None = None       # the publishing tree; set on registry copies only

    def path(self, root: Path) -> Path:
        return tree_interface_dir(root, self.bundle) / "interface.json"


def read_record(root: Path, bundle: str) -> InterfaceRecord | None:
    p = interface_dir(root, bundle) / "interface.json"
    return InterfaceRecord(**json.loads(p.read_text())) if p.exists() else None


def interface_file_of(bundle_dir: Path) -> Path | None:
    """The bundle dir's one interface spec: None when empty; ValueError naming every file
    when several (callers turn that into refusal — review's ReviewRefused, composition's
    SpecError — never a guess at which file the interface is)."""
    tla = sorted(bundle_dir.glob("*.tla")) if bundle_dir.is_dir() else []
    if len(tla) > 1:
        raise ValueError(f"interface dir holds several specs ({', '.join(p.name for p in tla)})")
    return tla[0] if tla else None


def tree_read_record(root: Path, bundle: str) -> InterfaceRecord | None:
    """Tree-local pin record; None when the tree has no ``interface.json``.

    Raises ValueError when the file exists but is unreadable or invalid (not JSON,
    wrong shape, clients not a map): callers turn that into refusal or an unknown-flag.
    """
    p = tree_interface_dir(root, bundle) / "interface.json"
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        raise ValueError(f"interface.json for {bundle} is unreadable ({exc})") from exc
    try:
        rec = InterfaceRecord(**data) if isinstance(data, dict) else None
    except TypeError:
        rec = None
    if rec is None or not isinstance(rec.clients, dict):
        raise ValueError(f"interface.json for {bundle} is not a pin record")
    return rec


def _tree_json(rec: InterfaceRecord) -> dict:
    """The tree-copy serialization: the schema from before registries, exactly (``root_id`` lives on registry
    copies only, so an older engine reading this tree never sees an unknown field)."""
    return {k: v for k, v in rec.__dict__.items() if k != "root_id"}


def publish_interface(index: CodeIndex, bundle: tuple[str, ...], tla: str | Path, *,
                      module_spec: str | Path | None = None, owner: str | None = None) -> InterfaceRecord:
    tla = Path(tla).resolve()
    if any(m not in index.modules for m in bundle):
        raise PublishRefused(f"{bundle_name(bundle)} is not in this clone; only its owner can publish its "
                             "interface")
    if "assumed" in tla.parts:
        raise PublishRefused("an assumed interface is the client's obligation, never published")
    iface = load_module(tla)
    if module_spec is not None:
        spec = load_module(module_spec)
        missing = [v for v in iface.variables if v not in spec.variables]
        if missing:
            raise PublishRefused(f"interface variables {missing} are not variables of {spec.name}; the refinement "
                                 "mapping is the identity, so the module spec must declare them")
    # an interface may build on other published interfaces (never on a client's assumed ones)
    sany = run_sany(tla, library=library(index))
    if not sany.ok:
        raise PublishRefused(f"the interface does not parse: {'; '.join(sany.errors[:3])}")
    exported = sorted(op for m in bundle for op in index.modules[m].exported)
    refs = [r for d in iface.definitions.values() for r in d.tags.code]
    unresolved = sorted({r for r in refs if index.resolve(r) is None})
    if unresolved:
        raise PublishRefused(f"@code tags that resolve to nothing in the code index: {unresolved}")
    modelled = sorted({index.resolve(r).name for r in refs} & set(exported))
    text = tla.read_text()
    old = read_record(index.root, bundle_name(bundle))
    rec = InterfaceRecord(bundle_name(bundle), iface.name, _digest(text), len(modelled) < len(exported),
                          modelled, [op for op in exported if op not in modelled], old.clients if old else {},
                          owner or (old.owner if old else None))
    dest = tree_interface_dir(index.root, bundle)
    if dest.is_dir():
        stale = sorted(p.name for p in dest.glob("*.tla") if p.name != tla.name)
        if stale:
            raise PublishRefused(f"interface dir holds stale spec(s) {stale} beside {tla.name}; remove the "
                                 "stale file(s) or publish under the old name")
    dest.mkdir(parents=True, exist_ok=True)
    if tla.parent != dest:
        shutil.copyfile(tla, dest / tla.name)
    rec.path(index.root).write_text(json.dumps(_tree_json(rec), indent=1, sort_keys=True))
    reg = registry_for(index.root)
    if reg is not None:
        check_storable("contract")
        vdir = ("interfaces", bundle_name(bundle), rec.version)
        reg.put_immutable(vdir + (tla.name,), text.encode("utf-8"))
        reg_rec = dict(rec.__dict__)
        reg_rec["root_id"] = get_or_create_root_id(index.root)
        reg.put_immutable(vdir + ("interface.json",),
                          json.dumps(reg_rec, indent=1, sort_keys=True).encode("utf-8"))
        if not reg.exists(("interfaces", bundle_name(bundle), "LATEST")):
            reg.put_mutable(("interfaces", bundle_name(bundle), "LATEST"), rec.version.encode("utf-8"))
    return rec


def bind_client(root: Path, provider: str, client: str) -> InterfaceRecord:
    """Record that ``client`` relies on ``provider``'s interface, pinning its current version.

    ``root`` is the client tree. Without a registry the pin lands in the tree's record, as
    always; with one it is appended to the registry's ``pins.jsonl`` (``by`` arrives
    with the decided_by record)."""
    rec = read_record(root, provider)
    if rec is None:
        raise Refusal(f"{provider} has published no interface")
    reg = registry_for(root)
    if reg is not None:
        check_storable("contract")
        reg.append_jsonl(("pins.jsonl",), {"client": client,
                                          "client_root_id": get_or_create_root_id(root),
                                          "provider": provider, "version": rec.version,
                                          "at": datetime.now(timezone.utc).isoformat(),
                                          "by": resolve_decided_by(root)})
        return rec
    rec.clients[client] = rec.version
    rec.path(root).write_text(json.dumps(_tree_json(rec), indent=1, sort_keys=True))
    return rec


def _published_qualifier(reg, client: tuple[str, ...] | None, bundle: str) -> str:
    """``published``, naming the registry reference when one served."""
    if reg is None:
        return "published"
    version = pin_override(bundle)
    if version is None and client is not None:
        version = pins_for_client(reg, bundle_name(client)).get(bundle)
    if version is None:
        try:
            version = (reg.root / "interfaces" / bundle / "LATEST").read_text().strip() or None
        except OSError:
            version = None
    if version is None or not (reg.root / "interfaces" / bundle / version).is_dir():
        return "published"
    return f"published (reg:interfaces/{bundle}@{version})"


def neighbours_of(index: CodeIndex, mod: TlaModule, *, touched: list[str] = (),
                  client: tuple[str, ...] | None = None) -> dict[str, str]:
    """Neighbour bundle -> published | assumed | unconstrained, from the spec's INSTANCE lines.

    ``touched`` names modules the slice involves that the spec instantiates nothing for:
    they are unconstrained, and the verdict says so. With a registry configured,
    a published neighbour names the reference the check used (the client's pin, else LATEST).
    """
    out: dict[str, str] = {}
    base = state_path(index.root, "interfaces")
    reg = registry_for(index.root)
    for alias, name in sorted(instances(mod).items()):
        if (platform_dir() / f"{name}.tla").exists():
            continue
        hit, depth = None, 1
        if base.is_dir():
            hit = next((p for p in base.glob(f"*/{name}.tla")), None)
            if hit is None and reg is not None:
                hit = next((p for p in base.glob(f"*/*/{name}.tla")), None)
                depth = 2
        if hit is not None:
            bundle = hit.parent.name if depth == 1 else hit.parent.parent.name
            try:
                interface_file_of(hit.parent)
            except ValueError as exc:
                raise SpecError(f"{bundle}: {exc}; remove the stale file(s) so checks read one interface")
            out[bundle] = _published_qualifier(reg, client, bundle)
            continue
        assumed = next((p for p in index.root.rglob(f"{STATE}/assumed/*/{name}.tla")), None)
        if assumed is not None:
            out[assumed.parent.name] = "assumed"
        else:
            raise SpecError(f"{mod.name} instantiates {name}, which is neither a published interface, an assumed "
                            "one, nor a platform module")
    for t in touched:
        out.setdefault(t, "unconstrained")
    return out


_BOX_ACTION = re.compile(r"\[\]\s*\[\s*([A-Za-z_]\w*)\s*\]_")


def spec_actions(mod: TlaModule) -> set[str] | None:
    """Definitions that are (part of) the spec's next-state relation: everything reachable from
    ``Next`` or from the ``N`` of a ``[][N]_v`` formula. None when the module names no such
    relation, so the caller cannot tell an action from a property."""
    roots = {m.group(1) for d in mod.definitions.values() for m in _BOX_ACTION.finditer(d.body)}
    roots = {r for r in roots | {"Next"} if r in mod.definitions}
    if not roots:
        return None
    seen, todo = set(), list(roots)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        todo += [i for i in identifiers(mod.definitions[n].body) if i in mod.definitions and i not in seen]
    return seen


def lint_client_imports(mod: TlaModule, *, lib: list[Path]) -> list[Finding]:
    """A client changes a neighbour's variables only through the neighbour's interface operators.

    A write is a primed neighbour variable in an action of the spec (``spec_actions``). A
    primed variable in a definition the next-state relation never uses — an action property
    such as ``[][x' # x => ...]_v`` — only reads the next state, and is not a write."""
    found = []
    owned: dict[str, str] = {}
    for alias, name in instances(mod).items():
        path = next((Path(d) / f"{name}.tla" for d in lib if (Path(d) / f"{name}.tla").exists()), None)
        if path is None or Path(path).parent == platform_dir():
            continue
        for v in load_module(path).variables:
            owned[v] = name
    if not owned:
        return found
    actions = spec_actions(mod)
    for n, d in sorted(mod.definitions.items()):
        if actions is not None and n not in actions:
            continue
        body = re.sub(r"UNCHANGED\s*(<<[^>]*>>|\w+)", "", d.body)
        for v in sorted(primed_variables(body) & set(owned)):
            found.append(Finding("CLIENT-WRITES-NEIGHBOUR", f"{n} sets {v}' directly; {v} belongs to "
                                 f"{owned[v]}, so change it only through that interface's operators",
                                 f"line {d.line}"))
    return found


def refinement_wrapper(mod: TlaModule, iface: TlaModule) -> str:
    spec_def = next((n for n in iface.definitions if re.search(r"\[\]\s*\[", iface.definitions[n].body)), None)
    if spec_def is None:
        raise SpecError(f"interface {iface.name} defines no specification of the form Init /\\ [][Next]_v")
    return (f"---- MODULE {mod.name}_Refines ----\n"
            f"\\* generated by deixon_engine: {mod.name} refines {iface.name} (identity mapping)\n"
            f"EXTENDS {mod.name}\n"
            f"Iface == INSTANCE {iface.name}\n"
            f"RefinesInterface == Iface!{spec_def}\n"
            f"====\n")


def check_refinement(module: str | Path, cfg: str | Path, interface: str | Path, *, profile: str,
                     neighbours: dict[str, str] | None = None, lib: list[Path] | None = None,
                     timeout: float = 300) -> tuple[Verdict, TLCRun]:
    """Does the module spec imply its own interface? Checked by TLC as a PROPERTY."""
    mod, iface = load_module(module), load_module(interface)
    missing = [v for v in iface.variables if v not in mod.variables]
    if missing:
        raise SpecError(f"{iface.name}'s variables {missing} are not variables of {mod.name}")
    conf = load_cfg(cfg)
    rcfg = TlcConfig(specification=conf.specification or "Spec", constants=dict(conf.constants),
                     properties=["RefinesInterface"])
    with tempfile.TemporaryDirectory(prefix="dxe-ref-") as d:
        dpath = Path(d)
        shutil.copyfile(module, dpath / f"{mod.name}.tla")
        (dpath / f"{mod.name}_Refines.tla").write_text(refinement_wrapper(mod, iface))
        (dpath / f"{mod.name}_Refines.cfg").write_text(rcfg.render())
        run = run_tlc(dpath / f"{mod.name}_Refines.tla", dpath / f"{mod.name}_Refines.cfg", timeout=timeout,
                      library=[Path(interface).resolve().parent] + list(lib or []))
    if run.outcome == "error":
        raise SpecError(f"TLC could not check refinement of {iface.name} by {mod.name}: {run.message}")
    outcome = {"clean": "clean", "property": "violated", "invariant": "violated", "deadlock": "deadlock",
               "timeout": "timeout"}[run.outcome]
    detail = (f"{mod.name} refines {iface.name}" if outcome == "clean" else
              f"{mod.name} does NOT refine {iface.name}: a step changes the interface's state in a way no "
              "interface operation allows")
    v = Verdict(tool="tlc", outcome=outcome, subject=f"{mod.name} refines {iface.name}", bounds=dict(conf.constants),
                profile=profile, neighbours=dict(neighbours or {}), violated="RefinesInterface"
                if outcome == "violated" else None, detail=detail, distinct_states=run.distinct_states)
    return v, run


def version_refinement_wrapper(head_name: str, base_name: str, base_spec_def: str) -> str:
    """The wrapper that checks one spec's traces sit inside another's: the head spec
    extended, the base spec (staged under a private name) instantiated by identity.
    Same shape as ``refinement_wrapper`` (``EXTENDS`` + ``INSTANCE`` + the spec as a
    ``PROPERTY``), pointed at the base spec instead of an interface."""
    return (f"---- MODULE {head_name}_Eqv ----\n"
            f"\\* generated by deixon_engine: every trace of {head_name} stays within "
            f"the base spec {base_name} (identity mapping)\n"
            f"EXTENDS {head_name}\n"
            f"Base == INSTANCE {base_name}Base\n"
            f"RefinesBase == Base!{base_spec_def}\n"
            f"====\n")


def _spec_parts(mod: TlaModule, spec_def: str) -> tuple[str, str]:
    """The ``Init`` and ``Next`` names a spec definition ``Init /\\ [][Next]_vars`` names. The three-way
    union must disjoin the two specs' next-state relations at the action level (TLC checks a single
    ``I!Spec`` refinement, and rejects a disjunction of two temporal specs), so the union module needs
    each side's init and next by name.

    Only that exact two-conjunct form is representable. A further top-level conjunct — an extra safety
    invariant ``[]Inv`` or a liveness ``WF/SF`` — would be silently dropped by the union's Init/Next
    disjoin, over-approximating ``base ∪ delta``, so a spec that carries one is refused (naming the
    dropped conjunct) rather than weakened."""
    body = mod.definitions[spec_def].body
    next_m = re.search(r"\[\]\s*\[(\w+)\]_", body)
    if next_m is None:
        raise SpecError(f"{mod.name}'s {spec_def} names no action in its [][N]_v form")
    conjuncts = top_level_conjuncts(body)
    init_name = conjuncts[0].strip()
    if not re.fullmatch(r"[A-Za-z_]\w*", init_name):
        raise SpecError(f"{mod.name}'s {spec_def} names no Init conjunct before [][Next]_v")
    next_conjuncts = [c.strip() for c in conjuncts
                      if re.fullmatch(r"\[\]\s*\[(\w+)\]_.+", c.strip(), re.S)]
    extra = [c.strip() for c in conjuncts
             if c.strip() != init_name and c.strip() not in next_conjuncts]
    if len(conjuncts) != 2 or len(next_conjuncts) != 1 or extra:
        dropped = extra or [c.strip() for c in conjuncts if c.strip() != init_name]
        raise SpecError(
            f"{mod.name}'s {spec_def} carries a conjunct the three-way union cannot represent: "
            f"{', '.join(repr(e) for e in dropped)}. The union disjoins only Init /\\ [][Next]_vars, so "
            f"an extra safety invariant or liveness would be silently dropped and over-approximate "
            f"base ∪ delta; refused rather than weakened")
    return init_name, next_m.group(1)


def _union_refinement_module(union_name: str, base_name: str, delta_name: str,
                             base_init: str, base_next: str, delta_init: str, delta_next: str,
                             variables: list[str], extends: list[str]) -> str:
    """The union module for the three-way check: its ``Spec`` is ``base ∪ delta`` — two
    ``INSTANCE``s disjoined at the action level (init and next), so the outer wrapper can refine it
    with TLC's single-``I!Spec`` refinement form. The base and delta specs share the head's identity
    mapping, so both instances read the same variables."""
    vars_text = ", ".join(variables)
    ext = f"EXTENDS {', '.join(extends)}\n" if extends else ""
    return (f"---- MODULE {union_name} ----\n"
            f"\\* generated by deixon_engine: the interface the head refines is base ∪ delta "
            f"(two INSTANCEs disjoined)\n"
            f"{ext}"
            f"VARIABLES {vars_text}\n"
            f"Base == INSTANCE {base_name}\n"
            f"Delta == INSTANCE {delta_name}\n"
            f"Init == Base!{base_init} \\/ Delta!{delta_init}\n"
            f"Next == Base!{base_next} \\/ Delta!{delta_next}\n"
            f"vars == <<{vars_text}>>\n"
            f"Spec == Init /\\ [][Next]_vars\n"
            f"====\n")


def _delta_refinement_wrapper(head_name: str, union_name: str) -> str:
    """The outer three-way wrapper (slice c): the head spec refines the union module whose spec is
    ``base ∪ delta``. The head's traces must stay inside the base spec or the delta requirement
    model, so a behaviour outside the base trace set is justified when the delta spec allows it."""
    return (f"---- MODULE {head_name}_Eqv ----\n"
            f"\\* generated by deixon_engine: every trace of {head_name} stays within the base spec "
            f"or the delta requirement model (identity mapping)\n"
            f"EXTENDS {head_name}\n"
            f"Union == INSTANCE {union_name}\n"
            f"RefinesBaseOrDelta == Union!Spec\n"
            f"====\n")


def check_version_equivalence(base_spec: str | Path, head_spec: str | Path, cfg: str | Path, *,
                              profile: str, neighbours: dict[str, str] | None = None,
                              lib: list[Path] | None = None, timeout: float = 300,
                              delta_spec: str | Path | None = None) -> tuple[Verdict, TLCRun, str]:
    """Do the head spec's traces stay within the base spec's (head subset of base)?

    Checked by TLC as a ``PROPERTY`` over the head spec, with the base spec staged
    under a private name (``<Base>Base``) and instantiated by identity — the same
    wrapper shape ``check_refinement`` uses for a module against its interface,
    generalised to a base spec as the "interface". The identity mapping is the
    caller's to own: this function refuses when either side's variables are not the
    other's, or when the base defines no ``Init /\\ [][Next]_v`` specification,
    rather than passing or failing a pair the wrapper cannot mean.

    ``delta_spec`` (slice c) names a delta requirement model spec. When given, the head's traces
    must stay within ``base ∪ delta``: the base and the delta are staged under private names and
    instantiated by identity, and the head refines their disjunction. For a bug fix the delta is
    empty (``None``) and the check collapses to rec1's ``head ⊆ base``. A delta spec that does not
    share the head's identity mapping, or whose ``Spec`` is not exactly ``Init /\\ [][Next]_vars``
    (an extra safety invariant or liveness conjunct would be silently dropped, over-approximating
    ``base ∪ delta``), is refused, never silently dropped. The same exact-form refusal is applied
    to the base spec's ``Spec`` before the union is built.

    Returns ``(verdict, run, base_module_name)``. A ``clean`` verdict is bounded by
    the cfg's constants (carried on the verdict); it means only that no diverging
    trace was found within those bounds under the identity mapping.
    """
    base, head = load_module(base_spec), load_module(head_spec)
    missing = [v for v in base.variables if v not in head.variables]
    extra = [v for v in head.variables if v not in base.variables]
    if missing or extra:
        raise SpecError(f"the base and head specs do not share the identity mapping: "
                        f"base variables missing from the head spec: {missing}; "
                        f"head variables missing from the base spec: {extra}")
    spec_def = next((n for n, d in base.definitions.items() if re.search(r"\[\]\s*\[", d.body)), None)
    if spec_def is None:
        raise SpecError(f"base spec {base.name} defines no specification of the form Init /\\ [][Next]_v")
    delta: TlaModule | None = None
    delta_spec_def: str | None = None
    if delta_spec is not None:
        delta = load_module(delta_spec)
        dmissing = [v for v in delta.variables if v not in head.variables]
        dextra = [v for v in head.variables if v not in delta.variables]
        if dmissing or dextra:
            raise SpecError(f"the delta and head specs do not share the identity mapping: "
                            f"delta variables missing from the head spec: {dmissing}; "
                            f"head variables missing from the delta spec: {dextra}")
        delta_spec_def = next((n for n, d in delta.definitions.items() if re.search(r"\[\]\s*\[", d.body)), None)
        if delta_spec_def is None:
            raise SpecError(f"delta spec {delta.name} defines no specification of the form Init /\\ [][Next]_v")
    conf = load_cfg(cfg)
    prop = "RefinesBaseOrDelta" if delta_spec is not None else "RefinesBase"
    rcfg = TlcConfig(specification=conf.specification or "Spec", constants=dict(conf.constants),
                     properties=[prop])
    base_private = f"{base.name}Base"
    with tempfile.TemporaryDirectory(prefix="dxe-eqv-") as d:
        dpath = Path(d)
        shutil.copyfile(head_spec, dpath / f"{head.name}.tla")
        base_text = Path(base_spec).read_text()
        base_text = re.sub(rf"(-{{4,}}\s*MODULE\s+){re.escape(base.name)}\b",
                           rf"\g<1>{base_private}", base_text, count=1)
        (dpath / f"{base_private}.tla").write_text(base_text)
        libdirs = [Path(head_spec).resolve().parent, Path(base_spec).resolve().parent]
        if delta is not None:
            delta_private = f"{delta.name}Delta"
            delta_text = Path(delta_spec).read_text()
            delta_text = re.sub(rf"(-{{4,}}\s*MODULE\s+){re.escape(delta.name)}\b",
                                rf"\g<1>{delta_private}", delta_text, count=1)
            (dpath / f"{delta_private}.tla").write_text(delta_text)
            libdirs.append(Path(delta_spec).resolve().parent)
            union_name = f"{head.name}Union"
            base_init, base_next = _spec_parts(base, spec_def)
            delta_init, delta_next = _spec_parts(delta, delta_spec_def)
            union = _union_refinement_module(union_name, base_private, delta_private,
                                             base_init, base_next, delta_init, delta_next,
                                             base.variables,
                                             sorted(set(base.extends) | set(delta.extends)))
            (dpath / f"{union_name}.tla").write_text(union)
        wrapper = _delta_refinement_wrapper(head.name, union_name) \
            if delta is not None else version_refinement_wrapper(head.name, base.name, spec_def)
        (dpath / f"{head.name}_Eqv.tla").write_text(wrapper)
        (dpath / f"{head.name}_Eqv.cfg").write_text(rcfg.render())
        run = run_tlc(dpath / f"{head.name}_Eqv.tla", dpath / f"{head.name}_Eqv.cfg", timeout=timeout,
                      library=libdirs + list(lib or []), deadlock=False)
    if run.outcome == "error":
        raise SpecError(f"TLC could not check that {head.name}'s traces stay within "
                        f"{base.name}{' or ' + delta.name if delta is not None else ''}: {run.message}")
    outcome = {"clean": "clean", "property": "violated", "invariant": "violated", "deadlock": "deadlock",
               "timeout": "timeout"}[run.outcome]
    if delta is not None:
        detail = (f"{head.name} traces stay within {base.name} or {delta.name} within bounds "
                  f"{dict(conf.constants)}"
                  if outcome == "clean" else
                  f"{head.name} has a trace neither {base.name} nor the delta requirement model "
                  f"{delta.name} allows: an unjustified new behaviour")
        subject = f"{head.name} traces within {base.name} or {delta.name}"
    else:
        detail = (f"{head.name} traces stay within {base.name} within bounds {dict(conf.constants)}"
                  if outcome == "clean" else
                  f"{head.name} has a trace {base.name} does not allow: a head behaviour outside the base "
                  "trace set")
        subject = f"{head.name} traces within {base.name}"
    v = Verdict(tool="tlc", outcome=outcome,
                subject=subject,
                bounds=dict(conf.constants), profile=profile, neighbours=dict(neighbours or {}),
                violated=prop if outcome == "violated" else None,
                detail=detail, distinct_states=run.distinct_states)
    return v, run, base.name


def apply_profile(text: str, cfg: TlcConfig, model: DeploymentModel) -> tuple[str, TlcConfig, list[str]]:
    """Bind a module spec to a deployment profile: copies of in-process state and the database module.

    Returns the module text and cfg to check, and notes the verdict must carry (what the
    profile asks for that the spec does not model).
    """
    notes = []
    mod = read_module(text)
    out = TlcConfig(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                       for k, v in cfg.__dict__.items()})
    declared = str(cfg.constants.get("Instances", "")).strip()
    if declared.isdigit() and getattr(model, "cfg_copies", None) is None:
        # the cfg's own Instances is bound here for every caller (first_look_report, review), not only the MCP
        # tools: never a silent override
        model, diff = model.bound_to_cfg(int(declared))
        if diff:
            notes.append(diff)
    copies, why = model.checked_copies()
    if "Instances" in mod.constants:
        out.constants["Instances"] = str(copies)
        notes.append(f"Instances = {copies}: {why}")
    elif copies > 1:
        notes.append(f"the profile runs {why}, but the spec has no Instances constant: in-process state is "
                     "modelled as shared, which hides multi-instance bugs")
    iso = model.get("db_isolation")
    target = DB_ISOLATION_MODULE.get(iso)
    for alias, name in instances(mod).items():
        if name.startswith("Db_"):
            if target is None:
                notes.append(f"isolation {iso or 'unknown'} has no platform module; kept {name}")
            elif name != target:
                text = re.sub(rf"\bINSTANCE\s+{name}\b", f"INSTANCE {target}", text)
                notes.append(f"{alias}: {name} -> {target} (profile isolation {iso})")
    for pm in model.platform_modules():
        if not pm.startswith("Db_") and pm not in instances(mod).values():
            notes.append(f"the profile implies {pm}, which the spec does not instantiate: the verdict does not "
                         f"cover it")
    return text, out, notes


_RECHECK_SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "target", "build", "dist"})


def _instantiates(spec: Path, module: str) -> bool:
    try:
        return module in instances(read_module(spec.read_text(errors="replace"), spec)).values()
    except (OSError, ValueError):
        return False


def recheck_plan(client_tree: str | Path, provider: str, version: str) -> dict:
    """The checks to run in the client tree against ``provider@version``.

    Module specs instantiating the provider's interface module get ``module_check``
    entries, composition specs instantiating it get ``composition_check`` entries (a
    ``refinement_check`` entry would be wrong: a provider change cannot break a client's
    refinement of its own interface; the review's client re-checks use the same two).
    Lists them; ``promote`` runs them."""
    tree = Path(client_tree)
    reg = registry_for(tree)
    if reg is None:
        raise Refusal(f"no registry configured for {tree}")
    rec_path = reg.root / "interfaces" / provider / version / "interface.json"
    if not rec_path.is_file():
        raise Refusal(f"{provider}@{version} is not published in the registry at {reg.root}")
    module = json.loads(rec_path.read_text())["module"]
    index = build_index(tree)
    checks: list[dict] = []
    module_files: set[Path] = set()
    for b in index.bundles:
        for spec in module_specs(index, b):
            module_files.add(spec.resolve())
            if spec.suffix == ".tla" and spec.with_suffix(".cfg").is_file() \
                    and _instantiates(spec, module):
                checks.append({"tool": "module_check", "bundle": bundle_name(b),
                               "module": spec.as_posix(), "cfg": spec.with_suffix(".cfg").as_posix()})
    skip = _RECHECK_SKIP_DIRS | {STATE}
    for spec in sorted(tree.rglob("*.tla")):
        try:
            rel = spec.relative_to(tree)
        except ValueError:
            continue
        if any(part in skip for part in rel.parts) or spec.resolve() in module_files:
            continue
        if spec.with_suffix(".cfg").is_file() and _instantiates(spec, module):
            checks.append({"tool": "composition_check", "bundle": None,
                           "module": spec.as_posix(), "cfg": spec.with_suffix(".cfg").as_posix()})
    return {"provider": provider, "version": version, "module": module,
            "client_tree": str(tree), "checks": checks}


def _recheck_verdict(outcome: str) -> str:
    if outcome == "clean":
        return "pass"
    if outcome in ("violated", "deadlock"):
        return "fail"
    return "inconclusive"


def promote(root: str | Path, provider: str, version: str,
            client_trees: dict[str, str | Path] | None = None, timeout: float = 300) -> dict:
    """Move ``provider``'s LATEST to ``version``, after its stale dependants re-check.

    For each dependant pinned to something else whose tree is given (keyed by client
    root id): waived for this version (a ``recheck`` waiver in that tree) skips its
    checks, else ``recheck_plan`` runs there — ``module_check`` and ``composition_check``
    under the dependant's own pin key, with the candidate version overriding pins — and
    any fail or unknown blocks. Dependants with
    no tree given are reported ``unverified`` (a folder registry cannot reach them; a
    hosted backend would run them instead of listing them). Refuses ``PromotionBlocked``
    while any verified re-check fails or is unknown unwaived, and ``Refusal`` without a
    registry, for an unpublished version, or when a client tree configures a different
    registry. Idempotent: promoting the current LATEST succeeds with no writes.
    """
    from .check import check_module_spec
    from .composition import check_composition
    from ..workflow.active import read_waivers
    root = Path(root)
    reg = registry_for(root)
    if reg is None:
        raise Refusal(f"promotion needs a registry: none configured for {root}")
    if not (reg.root / "interfaces" / provider / version).is_dir():
        raise Refusal(f"{provider}@{version} is not published in the registry at {reg.root}")
    client_trees = client_trees or {}
    rechecked: dict[str, dict] = {}
    waived: list[str] = []
    unverified: list[str] = []
    for dep in stale_dependants(root, provider, version):
        tree = client_trees.get(dep.get("client_root_id") or "")
        if tree is None:
            unverified.append(dep["client"])
            continue
        tree = Path(tree)
        treg = registry_for(tree)
        if treg is None or treg.root != reg.root:
            raise Refusal(f"client tree {tree} does not share this registry")
        if any(r.get("subject") == "recheck" and r.get("provider") == provider
               and r.get("version") == version for r in read_waivers(tree)):
            waived.append(dep["client"])
            continue
        plan = recheck_plan(tree, provider, version)
        pin = tuple(dep["client"].split("+"))
        index = build_index(tree)
        results = []
        with pin_overrides({provider: version}):
            for check in plan["checks"]:
                if check["tool"] == "module_check":
                    try:
                        v, _, _ = check_module_spec(index, pin, Path(check["module"]), Path(check["cfg"]),
                                                    None, falsify=False, timeout=timeout)
                        from ..skeleton.tla import require_agent_action
                        require_agent_action(Path(check["module"]), v.outcome)
                        results.append({"tool": check["tool"], "module": check["module"],
                                        "outcome": v.outcome, "verdict": _recheck_verdict(v.outcome)})
                    except Refusal as exc:
                        results.append({"tool": check["tool"], "module": check["module"],
                                        "outcome": f"refused: {exc}", "verdict": "inconclusive"})
                else:
                    try:
                        v, _ = check_composition(Path(check["module"]), Path(check["cfg"]),
                                                 root=tree, falsify=False, timeout=timeout, client=pin)
                        results.append({"tool": check["tool"], "module": check["module"],
                                        "outcome": v.outcome, "verdict": _recheck_verdict(v.outcome)})
                    except Refusal as exc:
                        results.append({"tool": check["tool"], "module": check["module"],
                                        "outcome": f"refused: {exc}", "verdict": "inconclusive"})
        verdict = "pass"
        if not results:
            verdict = "inconclusive"
        elif any(r["verdict"] == "fail" for r in results):
            verdict = "fail"
        elif any(r["verdict"] == "inconclusive" for r in results):
            verdict = "inconclusive"
        rechecked[dep["client"]] = {"verdict": verdict, "checks": results}
    blocking = {c: v for c, v in rechecked.items() if v["verdict"] in ("fail", "inconclusive")}
    if blocking:
        detail = "; ".join(f"{c}: {v['verdict']} ({len(v['checks'])} checks)" for c, v in sorted(blocking.items()))
        raise PromotionBlocked(
            f"not promoting {provider}@{version}: {detail}. Re-check in each tree, fix or waive "
            f"(a recheck waiver in that tree), then promote again"
            + (f"; unverified (no tree given): {', '.join(sorted(unverified))}" if unverified else ""))
    latest_path = reg.root / "interfaces" / provider / "LATEST"
    try:
        previous = latest_path.read_text().strip() or None
    except OSError:
        previous = None
    if previous != version:
        reg.put_mutable(("interfaces", provider, "LATEST"), version.encode("utf-8"))
    return {"provider": provider, "version": version, "previous": previous,
            "rechecked": rechecked, "waived": sorted(waived), "unverified": sorted(unverified)}
