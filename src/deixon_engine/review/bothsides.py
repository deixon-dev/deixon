"""Both-sides differential checks for drifted slices.

When the tripwire flags a previously unmodeled slice, the agent completes specs for both sides:
the head spec modeling head code, the base spec modeling base code. Each side is checked
independently (the base tree is exported; verdicts never read across sides), then compared.
Property text is never transplanted or mapped: a base verdict is only meaningful when its spec
was authored for base code, so cross-side name issues cannot arise by construction.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from ..errors import Refusal
from ..gitexport import extract_tree

_KNOWN = ("clean", "violated", "deadlock")
_MODELLED_LIKE = ("clean", "violated", "deadlock", "unmodelled")


def _export(repo: Path, ref: str, dst: Path) -> None:
    r = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref],
                       capture_output=True, timeout=120)
    if r.returncode != 0:
        raise Refusal(f"git archive {ref} failed: {r.stderr.decode()[:300]}")
    dst.mkdir(parents=True, exist_ok=True)
    extract_tree(r.stdout, dst)


def _bundle_for(index, spec: Path):
    """The bundle whose spec directory holds ``spec`` (comparisons are per bundle)."""
    from ..survey.coverage import module_specs
    spec = spec.resolve()
    for b in index.bundles:
        try:
            files = module_specs(index, b)
        except Exception:
            continue
        if any(spec == Path(f).resolve() or spec.parent == Path(f).resolve().parent for f in files):
            return b
    raise Refusal(f"{spec} is not a module spec of a known bundle")


def _model_for(models: dict, profile: str | None):
    return models.get(profile or ("prod" if "prod" in models else next(iter(sorted(models)), None)))


def _direction(head: dict, base: dict) -> str:
    if "refused" in head or "refused" in base:
        return "unknown"
    ho, bo = head.get("outcome"), base.get("outcome")
    if ho not in _KNOWN or bo not in _KNOWN:
        return "unknown"
    failed = ("violated", "deadlock")
    if ho in failed and bo == "clean":
        return "breaks"
    if ho == "clean" and bo in failed:
        return "restores"
    if ho in failed and bo in failed:
        return "pre-existing"
    return "same"


def _properties(cfgp: Path) -> list[str]:
    from ..tla.cfg import read_cfg
    return [n for n in read_cfg(cfgp.read_text()).declared() if n != "TypeOK"]


def diff_check_slice(repo: str | Path, base_ref: str, spec: str | Path, base_spec: str | Path,
                     service: str, profile: str | None = None) -> dict:
    """Check a drifted slice on both sides and compare verdicts.

    ``spec`` is the completed head spec in the working tree, ``base_spec`` the same slice
    authored for base code (copy the head spec and adapt the drifted parts: the tripwire's
    skeleton diff says exactly what moved); each side's cfg sits next to its spec, same stem.
    ``base_ref`` names the base commit in ``repo``. Each side is checked against its own tree,
    ungated as the review does; reports ``head``, ``base``, and ``direction``
    (breaks/restores/same/pre-existing/unknown). Refuses when either side names no properties
    beyond TypeOK: TypeOK alone proves no behavior change.
    """
    from ..deploy.infer import propose
    from ..index.tree import tree_index
    from ..review.diff import _check
    repo = Path(repo).resolve()
    spec, bspec = Path(spec).resolve(), Path(base_spec).resolve()
    for side, p in (("head", spec), ("base", bspec)):
        try:
            p.relative_to(repo)
        except ValueError:
            raise Refusal(f"{side} spec is outside the repo: {p}")
        cp = p.with_suffix(".cfg")
        if not p.is_file() or not cp.is_file():
            raise Refusal(f"{side} spec and its cfg must exist: {p} + {cp.name}")
        if not _properties(cp):
            raise Refusal(f"{side} cfg {cp} names no properties to compare "
                          f"(TypeOK alone proves no behavior change)")
    head_index = tree_index(repo)
    head_outcome = _check(head_index, _bundle_for(head_index, spec), spec,
                          _model_for(propose(repo, service, index=head_index), profile))
    with tempfile.TemporaryDirectory(prefix="dxe-bothsides-") as d:
        broot = Path(d) / "base"
        _export(repo, base_ref, broot)
        for src in (bspec, bspec.with_suffix(".cfg")):
            dst = broot / src.relative_to(repo)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        mspec = broot / bspec.relative_to(repo)
        base_index = tree_index(broot)
        base_outcome = _check(base_index, _bundle_for(base_index, mspec), mspec,
                              _model_for(propose(broot, service, index=base_index), profile))
        # Version-to-version behaviour comparison (review/equivalence.py, the same line
        # the review emits): head traces within base traces, beside the direction. It runs
        # here, while the base export still exists: the base spec is staged inside it, so
        # its confirmation reads base code; the head spec is checked against the working
        # tree. An unmodelled or refused side has no trace set to compare and gets no line.
        eq = None
        if (head_outcome.get("outcome") in _MODELLED_LIKE and base_outcome.get("outcome") in _MODELLED_LIKE
                and head_outcome.get("outcome") != "unmodelled" and base_outcome.get("outcome") != "unmodelled"):
            try:
                from ..review.equivalence import check_pair
                eq = check_pair(mspec, spec, spec.with_suffix(".cfg"),
                                base_index=base_index, head_index=head_index,
                                profile=profile or "none")
            except Exception as exc:
                eq = {"status": "omitted", "reason": f"{type(exc).__name__}: {exc}"}
    out = {"head": head_outcome, "base": base_outcome,
           "direction": _direction(head_outcome, base_outcome)}
    if eq is not None:
        out["equivalence"] = {kk: vv for kk, vv in eq.items() if kk not in ("run", "entry")}
        if eq.get("entry") is not None:
            out["equivalence"]["entry"] = eq["entry"]
            # the omitted/why text lives on the entry (equivalence.reason), beside the
            # status here, as the review's per-spec line carries it
            nested = (eq["entry"].get("equivalence") or {}).get("reason")
            if nested and "reason" not in out["equivalence"]:
                out["equivalence"]["reason"] = nested
    return out
