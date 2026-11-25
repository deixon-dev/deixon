"""Static confirmation of a TLC counterexample on Go code.

The shared query-driven orchestration (``confirm_java.confirm_through_queries``), answered for Go by
``queries.GoQueries``: same checks, Go's tag, the Go memory model, and Go's kind note. ``@at`` locations are
plain-fragment-only in v0 (``within`` needs a Python parse and refuses on Go files).
"""

from __future__ import annotations

from pathlib import Path

from .confirm import Confirmation
from .confirm_java import confirm_through_queries
from .queries import GMM, CodeQueries


def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,
                           pc_var: str = "pc") -> Confirmation:
    """The Go entry: the shared query-driven confirmation with Go's tag, memory model and kind note."""
    return confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="go", memmodel=GMM,
                                   kind_note="not decided for Go: the whole-call re-check is Python's")
