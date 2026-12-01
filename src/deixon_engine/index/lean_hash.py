"""Lake's file content hash, replicated byte-exact.

Lake records a per-source hash in each module's ``.trace`` file and rebuilds
when it changes; ``index.lean`` re-verifies those hashes to refuse stale
trees (Fact A). The hash is ``mixHash(1723, MurmurHash64A(bytes, seed=11))``
over the file bytes with ``CRLF`` normalized to ``LF``, formatted ``%016x``:

- ``mixHash``/MurmurHash64A: ``src/runtime/hash.h`` + ``src/runtime/hash.cpp``
  at toolchain 4.36.0 (``lean::hash``; the ``k ^= m`` step differs from stock
  MurmurHash64A's block mix — see the source, not memory).
- the nil-wrap (1723 = ``Hash.nil``), the seed (11) and the CRLF rule
  (``TextFilePath``) were fitted empirically; ``tests/test_lean_hash.py``
  pins 8 recorded pairs plus a live agreement check against the real
  toolchain, so a Lake hash change fails loudly here instead of silently
  passing or refusing every tree.

Residual: non-UTF-8 sources. Lake reads text, this reads bytes; if such a
tree ever builds, it refuses (loud) instead of verifying.
"""

from __future__ import annotations

import struct

_M64 = 0xFFFFFFFFFFFFFFFF
_M = 0xC6A4A7935BD1E995
_R = 47


def _mix(h: int, k: int) -> int:
    """``lean::hash`` (``src/runtime/hash.h``): the ``mixHash`` step."""
    k = (k * _M) & _M64
    k ^= k >> _R
    k ^= _M
    h ^= k
    return (h * _M) & _M64


def _murmur64a(data: bytes, seed: int) -> int:
    """MurmurHash64A (``src/runtime/hash.cpp``), over ``data`` with ``seed``."""
    h = (seed ^ (len(data) * _M)) & _M64
    n = len(data) // 8
    for i in range(n):
        (k,) = struct.unpack_from("<Q", data, i * 8)
        k = (k * _M) & _M64
        k ^= k >> _R
        k = (k * _M) & _M64
        h ^= k
        h = (h * _M) & _M64
    tail = data[n * 8:]
    if tail:
        t = 0
        for i, b in enumerate(tail):
            t |= b << (8 * i)
        h ^= t
        h = (h * _M) & _M64
    h ^= h >> _R
    h = (h * _M) & _M64
    h ^= h >> _R
    return h


def file_hash_int(data: bytes) -> int:
    """Lake's recorded hash of a source file's bytes, as an int (``TextFilePath`` semantics)."""
    return _mix(1723, _murmur64a(data.replace(b"\r\n", b"\n"), 11))


def file_hash(data: bytes) -> str:
    """Lake's recorded hash of a source file's bytes, ``%016x`` (module ``.trace`` inputs)."""
    return "%016x" % file_hash_int(data)


def import_hash(olean: bytes) -> str:
    """A trace's ``<Dep>:importAllArts`` entry: the nil-wrapped content hash of the dep's olean.

    Only the olean feeds it (imports need nothing else); verified against real traces
    (``tests/test_lean_hash.py`` pins the composition on live artifacts)."""
    return "%016x" % _mix(1723, file_hash_int(olean))


def source_hash_int(data: bytes) -> int:
    """Our own source-content hash (option D step 2): Lean's builtin ``ByteArray`` hash,
    MurmurHash64A over exact bytes with seed 11 (no line-ending normalization — both sides
    hash what they read; the ``_mix`` fold from 7 is the ``Array`` hash, not this one). The
    metaprogram records it per source in ``source_hashes``; ingestion recomputes it. Pinned
    against the toolchain (``tests/test_lean_hash.py``)."""
    return _murmur64a(data, 11)
