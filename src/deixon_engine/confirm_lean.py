"""Static confirmation of a TLC counterexample on Lean code.

The shared query-driven orchestration (``confirm_java.confirm_through_queries``), answered for Lean by
``queries.LeanQueries``: same checks, Lean's tag, the Lean memory model, and Lean's kind note. ``@at`` locations are
plain-fragment-only in v0 (``within`` needs a Python parse and refuses on Lean files).
"""

from __future__ import annotations

from pathlib import Path

from .confirm import Confirmation, ConfirmRefused
from .confirm_java import confirm_through_queries
from .queries import LMM, CodeQueries


def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,
                           pc_var: str = "pc") -> Confirmation:
    """The Lean entry: the shared query-driven confirmation with Lean's tag, memory model and kind note."""
    from .index.lean_text import is_weak_raw
    raw = getattr(getattr(q, "r", None), "raw", None)
    if not isinstance(raw, dict) or not raw:
        raise ConfirmRefused("confirmation needs elaborated facts but the query carries no facts "
                             "document — re-run with facts present")
    if is_weak_raw(raw):
        raise ConfirmRefused("these facts were read as text (weak grade: proposes only): confirmation "
                             "needs elaborated facts — have the tree's owner export them (option D step 2) "
                             "and re-run")
    return confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="lean", memmodel=LMM,
                                   kind_note="not decided for Lean: the whole-call re-check is Python's")
