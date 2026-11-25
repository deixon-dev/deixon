"""Per-system overlay: a repo-carried file adding whole bundles.

The universal core (``catalogue/bundles.yaml``) stays untouched; a team, company,
or personal repo adds its own change-shapes in e.g. ``.deixon/overlay.yaml``::

    overlay: {name: my-team}          # optional meta
    bundles: [...]                     # same shape as the core file

Checked extensions: overlay bundles pass the core validator, must not collide
with core ids, and may only reference existing catalogue properties (new
properties join via universal blessing, enforced by the real-id check). There
is no core override and no core disable. ``weights`` is reserved and refused:
ranking-weight changes need a measurement fixed in advance, with full replay.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from .bundles import Bundle, BundleError, _bundles_from_data, load_bundles


def load_overlay(path: str | Path, core: tuple[Bundle, ...] | None = None) -> tuple[Bundle, ...]:
    """Validate and load an overlay file. Collisions, weights, and invalid bundles refuse loudly."""
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or not isinstance(data.get("bundles"), list):
        raise BundleError(f"{path}: expected mapping with 'bundles' list")
    if data.get("weights") is not None:
        raise BundleError(f"{path}: overlay 'weights' not yet supported: ranking weights need "
                          "a measurement fixed in advance, with full replay")
    extra = _bundles_from_data(data["bundles"], str(path))
    core_ids = {b.id for b in (load_bundles() if core is None else core)}
    for b in extra:
        if b.id in core_ids:
            raise BundleError(f"{path}: overlay bundle id '{b.id}' collides with a core bundle: "
                              "core bundles cannot be overridden")
    return extra


def with_overlay(path: str | Path | None) -> tuple[Bundle, ...]:
    """Core bundles plus the overlay at ``path`` (core alone when None)."""
    core = load_bundles()
    return core if path is None else core + load_overlay(path, core)
