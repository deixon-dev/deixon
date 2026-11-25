"""Unpack a ``git archive`` of the code under review into a scratch folder, safely.

A repository may hold symlinks to absolute paths or outside its own tree. Unpacking those
unfiltered lets the scanned tree point the analysis at files outside it; unpacking with
tarfile's ``data`` filter alone (the default from Python 3.14) raises on the first such link
and aborts the whole review or guard run. Here the ``data`` filter applies to every member and
a member it refuses is skipped, not fatal: such links are never code the analysis needs.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path


def extract_tree(archive: bytes, dst: Path) -> list[str]:
    """Unpack the tar bytes of ``git archive`` into ``dst``; return the names skipped as unsafe."""
    skipped: list[str] = []

    def keep_safe(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
        try:
            return tarfile.data_filter(member, path)
        except tarfile.FilterError:
            skipped.append(member.name)
            return None

    dst.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
        tf.extractall(dst, filter=keep_safe)
    return skipped
