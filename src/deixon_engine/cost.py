"""Per-run cost reporting: one additive ``cost`` block for long-tool results.

Four numbers, each read from the counter that already owns it — this module measures nothing itself:

- ``wall_seconds``: this tool call's wall time, from its progress tracker (``progress``);
- ``judge``: recorded judge calls and tokens, from ``judge.spend``;
- ``peak_rss_mb`` / ``peak_rss_limit_mb``: the process peak and its ceiling, from ``memguard``;
- ``context_bytes_served``: skill text, skill lists and startup instructions handed to the
  agent, from the ``skills`` byte counter.

Long tools (``propose_slices``, ``first_look_report``) and ``judge_status`` append the block under
``"cost"``. No existing field moves, and budgets, guards and refusals are untouched: the block is
read-only reporting.
"""

from __future__ import annotations

from pathlib import Path


def wall_seconds() -> float | None:
    """This tool call's wall seconds from its progress tracker, or None outside a tracked call.

    The tracker is the tool's own (``progress.track`` binds it), so the reading, taken when the
    cost block is built at the end of the call, covers the call. Rounded to two decimals.
    """
    from . import progress

    tr = progress.current_tracker.get()
    if tr is None:
        return None
    elapsed = tr.elapsed()
    if elapsed is None:
        return None
    return round(elapsed, 2)


def summary(root: str | Path | None = None) -> dict:
    """The additive ``cost`` block: wall time, judge spend, peak RSS with its ceiling, and
    context bytes served. ``root`` scopes the judge spend (``judge.spend``); without it the
    ``judge`` cell is None. A missing judge log reads as zero calls (``spend`` says so)."""
    from . import memguard
    from .mcp.skills import served_bytes

    judge = None
    if root is not None:
        from .judge import spend
        judge = spend(root)
    return {"wall_seconds": wall_seconds(),
            "judge": judge,
            "peak_rss_mb": round(memguard.peak_rss_mb(), 1),
            "peak_rss_limit_mb": memguard.limit_mb(),
            "context_bytes_served": served_bytes()}
