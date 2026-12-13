"""Code-mode change review."""

from ..errors import Refusal


class ReviewRefused(Refusal):
    """The review refuses the change: its spec edits are not justified by the diff, its interfaces cannot be read,
    or an approved golden property newly confirms a defect. ``review`` raises it; ``review_diff`` returns it as a
    refusal."""


__all__ = ["ReviewRefused"]
