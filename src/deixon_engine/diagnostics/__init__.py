"""Issue reporting: a tool problem becomes a shippable bundle, never a leak.

An agent (or the person) that hits a tool bug collects context locally,
minimizes an isolated repro, redacts every project token, verifies the
redacted bundle still fails identically, shows it to the person, and only
then — with two recorded approvals — files a GitHub issue with a context
zip. Raw (unredacted) bytes never leave the machine: the zip is built
from the redacted tree only and scanned before it ships.
"""

from ..errors import Refusal


class IssueRefused(Refusal):
    """An issue bundle was refused: unapproved, changed since approval, leaking, or unverified."""
