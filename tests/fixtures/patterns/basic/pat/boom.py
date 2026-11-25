"""Importing this module fails: the detectors must never import the analysed code."""

raise RuntimeError("pat.boom was imported: the pattern detectors must stay static")


def bad_closure(items, out):
    for item in items:
        out.append(lambda: item)
