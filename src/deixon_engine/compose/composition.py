"""Composition specs, assumed interfaces, and per-module requirements.

- A **composition spec** states properties no single module owns. It instantiates
  **published interfaces only** (and platform modules); instantiating a module spec, or an
  assumed interface, is refused, and it changes state only through the interfaces'
  operators. Each module can refine its own interface while the composition is wrong.
- An **assumed interface** is a client's obligation on a provider that is not in the
  clone. When the provider publishes its real interface, ``check_assumption`` checks that
  the real one implies the assumption (TLC, identity mapping on shared names). If it does
  not, the client relied on something the provider never promised.
- **Per-module requirements** (section 6.4): a module spec carries only the requirements
  of its own section of the requirements document; requirements outside any module
  section span modules and are carried by composition specs.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from ..checker.tlc import TLCRun, run_tlc
from ..errors import LintRejected, SpecError
from ..refine.requirements import Requirements
from ..gates import check_tla
from ..index.python import bundle_name
from ..layout import pin_override, platform_dir, registry_for, tree_state_path
from ..lints.findings import Finding
from ..registry.folder import pins_for_client
from ..tla.cfg import TlcConfig
from ..tla.text import TlaModule, load_module
from ..verdict import Verdict
from .interfaces import _published_qualifier, instances, lint_client_imports


def _interface_dirs(root: Path, client: tuple[str, ...] | None = None) -> list[Path]:
    """Interface directories: with a registry, the pinned (else LATEST) version
    dirs first, then the tree's own copies; without one, exactly the tree's copies."""
    dirs = []
    reg = registry_for(root)
    if reg is not None:
        pins = pins_for_client(reg, bundle_name(client)) if client is not None else {}
        ibase = reg.root / "interfaces"
        if ibase.is_dir():
            for bdir in sorted(p for p in ibase.iterdir() if p.is_dir()):
                version = pin_override(bdir.name) or pins.get(bdir.name)
                if version is None:
                    try:
                        version = (bdir / "LATEST").read_text().strip() or None
                    except OSError:
                        version = None
                if version is not None and (bdir / version).is_dir():
                    dirs.append(bdir / version)
    base = tree_state_path(root, "interfaces")
    if base.is_dir():
        dirs += sorted(p for p in base.iterdir() if p.is_dir())
    return dirs


def lint_composition(mod: TlaModule, root: Path,
                   client: tuple[str, ...] | None = None) -> list[Finding]:
    found = []
    published = {p.stem: d.name for d in _interface_dirs(root, client) for p in d.glob("*.tla")}
    platform = {p.stem for p in platform_dir().glob("*.tla")}
    for alias, name in sorted(instances(mod).items()):
        if name in platform:
            continue
        if name not in published:
            found.append(Finding("COMPOSITION-NOT-INTERFACE", f"{alias} instantiates {name}, which is not a published "
                                 "interface; a composition spec composes interfaces only"))
    found += lint_client_imports(mod, lib=_interface_dirs(root, client) + [platform_dir()])
    return found


def check_composition(spec: str | Path, cfg: str | Path, *, root: str | Path, profile: str = "none",
                      timeout: float = 300, falsify: bool = True,
                      client: tuple[str, ...] | None = None) -> tuple[Verdict, TLCRun]:
    root = Path(root)
    mod = load_module(spec)
    findings = lint_composition(mod, root, client)
    if findings:
        raise LintRejected(findings)
    reg = registry_for(root)
    published: dict[str, str] = {}
    for d in _interface_dirs(root, client):
        bundle = d.parent.name if d.parent.parent.name == "interfaces" else d.name
        for p in d.glob("*.tla"):
            published.setdefault(p.stem, bundle)
    neighbours = {}
    for n in instances(mod).values():
        if n in published:
            bundle = published[n]
            neighbours[bundle] = _published_qualifier(reg, client, bundle) if reg is not None else "published"
    return check_tla(spec, cfg, profile=profile, neighbours=neighbours, timeout=timeout, falsify=falsify,
                     library=_interface_dirs(root, client) + [platform_dir()])


def _renamed(text: str, old: str, new: str) -> str:
    return re.sub(rf"(-{{4,}}\s*MODULE\s+){re.escape(old)}\b", rf"\g<1>{new}", text, count=1)


def check_assumption(assumed: str | Path, published: str | Path, constants: dict[str, str], *,
                     timeout: float = 120) -> tuple[bool, TLCRun]:
    """Does the provider's published interface imply the client's assumed one?

    Returns (implied, run). The two usually share a module name, so the assumption is
    checked under a private name. A step the published interface allows but the assumption
    forbids is the counterexample: something the client relied on that was never promised.
    """
    a, p = load_module(assumed), load_module(published)
    missing = [v for v in a.variables if v not in p.variables]
    if missing:
        raise SpecError(f"the assumption names state the published interface does not have: {missing}")
    spec_a = next((n for n, d in a.definitions.items() if re.search(r"\[\]\s*\[", d.body)), None)
    spec_p = next((n for n, d in p.definitions.items() if re.search(r"\[\]\s*\[", d.body)), None)
    if spec_a is None or spec_p is None:
        raise SpecError("both interfaces need a specification of the form Init /\\ [][Next]_v")
    with tempfile.TemporaryDirectory(prefix="dxe-assume-") as d:
        dpath = Path(d)
        shutil.copyfile(published, dpath / f"{p.name}.tla")
        (dpath / f"Assumed_{a.name}.tla").write_text(_renamed(Path(assumed).read_text(), a.name, f"Assumed_{a.name}"))
        (dpath / "AssumptionCheck.tla").write_text(
            f"---- MODULE AssumptionCheck ----\nEXTENDS {p.name}\nAssumed == INSTANCE Assumed_{a.name}\n"
            f"Promised == Assumed!{spec_a}\n====\n")
        (dpath / "AssumptionCheck.cfg").write_text(TlcConfig(specification=spec_p, constants=dict(constants),
                                                             properties=["Promised"]).render())
        # an interface has no end state of its own, so a deadlock says nothing about implication
        run = run_tlc(dpath / "AssumptionCheck.tla", dpath / "AssumptionCheck.cfg", timeout=timeout,
                      library=[platform_dir()], deadlock=False)
    if run.outcome == "error":
        raise SpecError(f"TLC could not compare the assumption with the published interface: {run.message}")
    return run.outcome == "clean", run


def lint_module_requirements(mod: TlaModule, reqs: Requirements, *, module: str | None) -> list[Finding]:
    """A module spec (``module`` = its section name) carries only that section's requirements; a
    composition spec (``module=None``) carries only requirements outside any module section."""
    found = []
    for name, d in sorted(mod.definitions.items()):
        for rid in d.tags.req:
            r = reqs.items.get(rid)
            if r is None:
                continue
            if module is None and r.module is not None:
                found.append(Finding("REQ-OWNED-BY-MODULE", f"{name} carries {rid}, which belongs to module "
                                     f"{r.module}: put it in that module's spec", f"line {d.line}"))
            elif module is not None and r.module != module:
                where = f"module {r.module}" if r.module else "the cross-module requirements"
                found.append(Finding("REQ-OTHER-MODULE", f"{name} carries {rid}, which belongs to {where}, not "
                                     f"{module}", f"line {d.line}"))
    return found
