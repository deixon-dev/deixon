#!/usr/bin/env python3
"""R-05 §6.1-B mutation worker: one bundle on one engine tree, one JSON row.

Runs in a subprocess of ``probe_b_mut.py`` with ``R05_ENGINE_SRC`` pointing
at a copied, patched engine tree (or the checkout for shipped-tree rows).
Usage: ``b_mut_worker.py <tag> <bundle> [bundle-arg or -]``. The worker
asserts it imports the engine the caller named, then prints the traced row.
No absolute path is printed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

TAG = sys.argv[1]
BUNDLE_KEY = sys.argv[2]
BUNDLE_ARG = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] != "-" else None

sys.path.insert(0, str(Path(__file__).resolve().parent))

import probe_b  # noqa: E402

engine = Path(probe_b.conc.__file__).resolve().as_posix()
want = Path(os.environ.get("R05_ENGINE_SRC", probe_b.ROOT / "src")).resolve()
assert engine.startswith(want.as_posix()), engine
row = probe_b.run_bundle(BUNDLE_KEY, bundle=BUNDLE_ARG, tag="m-" + TAG)
row.update({"mut": TAG, "bundle": BUNDLE_KEY,
            "copied_tree": "mut-" in engine})
print(json.dumps(row))
