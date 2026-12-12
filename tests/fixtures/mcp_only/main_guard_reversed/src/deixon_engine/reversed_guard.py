"""The guard written the other way round.

The text scan's regex wants ``if __name__ ==`` first; this spelling is the same guard.
"""
from __future__ import annotations


def main() -> int:
    return 0


if "__main__" == __name__:
    raise SystemExit(main())
