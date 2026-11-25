"""The dxfacts contract: the inputs ``propose_slices`` takes, as plain JSON, so that a code
index and concurrency facts produced by another language's extractor feed the same downstream code."""
from .contract import VERSION, Inputs, dump, dumps, load, loads

__all__ = ["VERSION", "Inputs", "dump", "dumps", "load", "loads"]
