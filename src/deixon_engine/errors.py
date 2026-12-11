"""Exceptions the engine raises when it refuses something.

Every refusal is a ``Refusal`` subclass so tests (GOVERNANCE.md Rule 2) can find each gate
and require a negative test for it.
"""


class Refusal(Exception):
    """A gate refused the request. The message says why and what would satisfy it."""


class UnknownMode(Refusal):
    """An Alloy mode that is neither code nor requirements mode: never read as either."""


class BackendUnavailable(Refusal):
    """A checker backend (Java, a solver JAR) could not run. Never a pass (Rule 5)."""


class LintRejected(Refusal):
    """A spec failed one or more lints, so no verdict may be produced from it."""

    def __init__(self, findings):
        self.findings = list(findings)
        lines = "\n".join(f"  - {f}" for f in self.findings)
        super().__init__(f"spec rejected by {len(self.findings)} lint finding(s):\n{lines}")


class PromotionRefused(Refusal):
    """A predicate may not become a fact (Alloy authoring rules 1 and 10)."""


class SpecError(Refusal):
    """The checker could not process the spec (parse, semantic or configuration error)."""


class AlloyNameRefused(SpecError):
    """A model names a field, signature or argument with an Alloy keyword: Alloy cannot parse it, and
    the name is the author's to change, so the model is refused with the name rather than run."""


class RegistryFormatRefused(Refusal):
    """A registry folder is missing, malformed, or newer than this engine."""


class VersionImmutable(Refusal):
    """Different bytes were offered to an already-written registry version."""

    def __init__(self, rel):
        self.rel = tuple(rel)
        super().__init__(
            f"registry entry {'/'.join(self.rel)} is immutable once written: "
            "refusing different bytes")


class RegistryLockRefused(Refusal):
    """A registry whose lock cannot be taken: advisory locks do not work there."""


class PromotionBlocked(Refusal):
    """A promotion refused: a dependant's re-check fails or is unknown, unwaived."""


class RegistryKindRefused(Refusal):
    """A state class reached the registry writer that must never be stored there."""

    def __init__(self, class_):
        self.class_ = class_
        super().__init__(
            f"state class {class_!r} must never be stored in a registry: cache is "
            "rebuildable and secrets never leave their tree")


class UndeclaredState(Refusal):
    """A state path with no ``layout.STATE_KINDS`` entry: an engine bug, or a new kind to declare."""

    def __init__(self, parts):
        self.parts = tuple(parts)
        super().__init__(
            f"undeclared state path {list(parts)!r}: no layout.STATE_KINDS entry matches it. "
            "Declare the kind (or fix the caller) in src/deixon_engine/layout.py.")


class BudgetExhausted(Exception):
    """A mutant loop ran out of wall-clock budget. Internal control flow, always
    caught where the deadline was set: ``partial`` holds what completed,
    ``skipped`` names what never started, so the caller reports honestly."""

    def __init__(self, partial=None, skipped=None):
        self.partial = partial if partial is not None else []
        self.skipped = list(skipped or [])
        super().__init__(f"budget exhausted: {len(self.skipped)} checks skipped")
