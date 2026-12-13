"""The change guard :
canonical proposal forms, report ranking/rendering, and the just-in-time
before/after gate over a golden store."""

# the one resolver for a repository's store, and the refusal that keeps it from overwriting one
from .pointer import PointerRefused, golden_of, register_store  # noqa: F401

__all__ = ["PointerRefused", "golden_of", "register_store"]
