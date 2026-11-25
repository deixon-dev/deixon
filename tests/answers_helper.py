"""Tests that place an answers file as the person does, before the run.

In the code mode the file counts only when the run began with it (forge/frozen.py). ``person_froze`` stands in for
the person's freeze command (``python -m deixon_engine.forge.frozen <root>``) run when the file is placed; a
test that rewrites the file is a person placing a new file before a fresh run, so the old record is reset first.
"""
from pathlib import Path

from deixon_engine.forge import frozen as F


def person_froze(root) -> dict:
    rec = F._store(root)
    if rec.exists():
        rec.unlink()
    return F.freeze(root, source="person")
