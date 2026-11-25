"""Check a module spec as code mode does: under a deployment profile, against its neighbours.

The one path from a module spec to a verdict on a codebase: the spec is bound to the
profile (``apply_profile``), the client-imports lint runs, every ``@code`` tag must resolve
in the code index, and then ``gates.check_tla`` lints, runs, and falsifies. The verdict
carries the profile line (with what the profile implies but the spec does not model) and
every neighbour's representation.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from ..checker.tlc import TLCRun
from ..deploy.model import DeploymentModel
from ..errors import LintRejected
from ..gates import check_tla
from ..index.python import CodeIndex
from ..survey.coverage import spec_code_refs
from ..skeleton import tagged_forms
from ..tla.cfg import TlcConfig, load_cfg
from ..tla.text import load_module, read_module
from ..verdict import Verdict
from .interfaces import apply_profile, library, lint_client_imports, neighbours_of


def _bind(module: Path, cfg: Path, model: DeploymentModel | None) -> tuple[str, TlcConfig, str, list[str]]:
    """The module text and cfg bound to the profile, the profile label, and the notes."""
    text, conf = module.read_text(), load_cfg(cfg)
    if model is not None:
        text, conf, notes = apply_profile(text, conf, model)
        return text, conf, model.label(), notes
    return text, conf, "none", ["no deployment model: checked as a single process; multi-instance and crash "
                                "behaviour are not covered"]


def _stage(module: Path, cfg: Path, text: str, conf: TlcConfig, dpath: Path) -> tuple[Path, Path]:
    for f in module.parent.glob("*.tla"):
        if f.name != module.name:
            shutil.copyfile(f, dpath / f.name)
    # the module's other cfgs too: a property checked by a sibling cfg is not an orphan here
    for f in module.parent.glob("*.cfg"):
        if f.name != cfg.name:
            shutil.copyfile(f, dpath / f.name)
    (dpath / module.name).write_text(text)
    (dpath / cfg.name).write_text(conf.render())
    return dpath / module.name, dpath / cfg.name


def module_complete_schedule(index: CodeIndex, client: tuple[str, ...], module: str | Path, cfg: str | Path,
                             model: DeploymentModel | None) -> list[tuple[str, str]]:
    """``repro.complete_schedule`` on the module spec as ``check_module_spec`` checks it: bound to the
    profile, with the client's library. A deadlock reproduction's control."""
    from ..repro import complete_schedule
    module, cfg = Path(module), Path(cfg)
    text, conf, _, _ = _bind(module, cfg, model)
    with tempfile.TemporaryDirectory(prefix="dxe-ctl-") as d:
        m, c = _stage(module, cfg, text, conf, Path(d))
        return complete_schedule(m, c, library=library(index, client))


def check_module_spec(index: CodeIndex, client: tuple[str, ...], module: str | Path, cfg: str | Path,
                      model: DeploymentModel | None, *, touched: list[str] = (), timeout: float = 300,
                      falsify: bool = True, backend: str = "auto",
                      apalache_length: int = 10,
                      apalache_timeout: float | None = None) -> tuple[Verdict, TLCRun, list[str]]:
    module, cfg = Path(module), Path(cfg)
    text, conf, profile, notes = _bind(module, cfg, model)
    mod = read_module(text, module)
    lib = library(index, client)
    findings = lint_client_imports(mod, lib=lib)
    if findings:
        raise LintRejected(findings)
    refs = spec_code_refs(module)
    # a tagged form (``X:iter``, ``X:tmp``, ``X:len``, ``<library.Class>:ended``, ``<function>.<name>.<attr>``,
    # ``<library.Class.method>``) is cited too when it names something in the code (skeleton item 3;
    # ``skeleton/tagged_forms.py``). The coverage map decides "stale" with the same rule
    resolved = {r for r in refs if tagged_forms.names_code(index, r)}
    neighbours = neighbours_of(index, mod, touched=list(touched), client=client)
    with tempfile.TemporaryDirectory(prefix="dxe-mod-") as d:
        m, c = _stage(module, cfg, text, conf, Path(d))
        verdict, run = check_tla(m, c,
                                 profile=profile + ("; " + "; ".join(notes) if notes else ""),
                                 neighbours=neighbours, code_symbols=resolved, timeout=timeout,
                                 falsify=falsify, library=lib, code_root=index.root, code_index=index,
                                 backend=backend, apalache_length=apalache_length,
                                 apalache_timeout=apalache_timeout)
    return verdict, run, notes
