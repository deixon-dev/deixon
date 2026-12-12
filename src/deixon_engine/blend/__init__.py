"""The blend slice: the instruction half of a tree, the tool it names, and the code that acts on it.

0.7.0's first neurosymbolic slice (the agent-instruction-slices design, rev 3; its construct scope is
``0.7.0-neurosymbolic-support.md`` rev 3). A neurosymbolic system is one whose behaviour is a
**blend** of agent instructions and code, in any proportion from 0% to 100%, and there is **no correspondence
between the two to check**. So this module models the blend's obligation half — a readable instruction boundary
that imposes obligations, at least one named skill/tool whose invocation can change state or reach an external
effect, and production code implementing that invocation or its guarded action — and it reports a gap, a
contradiction or a structural defect attributable to either half, each stated against one quoted obligation and
one located code path.

It is **not** a detector for "is neurosymbolic": the owner's classification rule governs, and a tree outside what
this reads is a scope note, never a verdict about the tree. It never says an instruction set and a codebase
correspond or fail to correspond, never scores prose quality, never runs the user's agent, tool or server, and
never reports that a model obeys an instruction.

:func:`instruction_slices` returns the record for one review-root; it is the slice's one entry point, and
it is reached through the importable API rather than a command of its own.
"""

from .errors import REFUSAL_CODES, BlendRefused, Refused
from .report import instruction_slices, summary

__all__ = ["instruction_slices", "summary", "Refused", "BlendRefused", "REFUSAL_CODES"]
