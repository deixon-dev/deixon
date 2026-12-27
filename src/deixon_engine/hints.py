"""G1-2 mappable additive solver hints (narrowed).

A deterministic, purely-textual appendage: when a check returns one of exactly
four covered error classes, ONE ``[deixon-hint]`` line is appended strictly after
the verbatim solver/engine output block, naming the misused *construct kind* and
never supplying Init/guard/UNCHANGED content (G1-2 build paper v2 sections 1-3).

Triggers are specific-recorded-pattern matches over the recorded error strings of
G1-2 build paper v2 section 1.1 -- never a generic code match. Default is
silence: an error matching no covered class gets no hint. Emission priority is
C2+C3 (merged TLA-ORPHAN-SPECIFICATION) > C5 (SPEC-AS-INVARIANT) > C4
(CFG-PROPERTY-NAME-ONLY) > C1 (PATH-BARE-MODULE) (paper section 2.2).

The shipped hint table is a closed constant. Its four texts are byte-identical to
the FM-eyeballed texts (H1/H4/H5) and the 185900Z-allowed merged text (H2M); any
drift from the pinned strings reddens tests/test_hints.py's byte-pin, so eyeball
sign-off cannot silently lapse. Amendments to the table require an FM D4 eyeball
plus the paper section-4.2 amendment; the anti-creep rules (i)/(ii)/(iii) are
enforced mechanically in tests/test_hints.py.

Composed with -- never replacing -- the two vacuity layers: hints are diagnostic
text on error returns only; they refuse nothing, lift nothing, count as no agent
action, and are never worded to suggest satisfying ``PlaceholderRefused``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: The shipped hint table (closed constant). Byte-pinned in tests/test_hints.py
#: against the eyeballed/ALLOWED texts; do not edit without an FM D4 eyeball and
#: the section-4.2 amendment.
H1 = '[deixon-hint] PathRefused: the check argument was read as a path but named a bare module; re-issue the check naming the module file, not the bare module name.'
H2M = '[deixon-hint] TLA-ORPHAN: "declare it" names a declaration, not an INVARIANT line — do not add an INVARIANT entry to satisfy this error; the cfg SPECIFICATION line names the specification operator declared in the module, not the module/file name — check whether that line names the declared specification operator.'
H4 = '[deixon-hint] PROPERTY: a cfg PROPERTY entry names a property by name only; check the PROPERTY line carries a property name, not a predicate formula.'
H5 = '[deixon-hint] SpecError: the specification operator is named with SPECIFICATION, not listed as an INVARIANT; an INVARIANT line names an invariant predicate — remove the specification name from the INVARIANT entries and name it under SPECIFICATION instead.'

HINT_TEXTS = {
    "H1": H1,
    "H2M": H2M,
    "H4": H4,
    "H5": H5,
}

#: Emission priority (paper section 2.2): merged > C5 > C4 > C1. Each row is
#: (class id, hint label, specific recorded trigger pattern). The patterns are
#: frozen from the recorded error strings of paper section 1.1; C4's pattern is
#: the model-quoted recorded string (grade-flagged there), not a verbatim engine
#: field.
_COVERED = (
    ("C2+C3", "H2M", "TLA-ORPHAN"),
    ("C5", "H5", "is not a state predicate"),
    ("C4", "H4", "PROPERTY = is listed more than once"),
    ("C1", "H1", "not a path that exists"),
)


def classify(output: str) -> tuple[str, str, str] | None:
    """(class id, hint label, hint text) for the first covered class in priority
    order, or None when no covered pattern matches.

    Pure and deterministic: the same input bytes always yield the same result; no
    model call, no state, no configuration switch.
    """
    for class_id, label, pattern in _COVERED:
        if pattern in output:
            return class_id, label, HINT_TEXTS[label]
    return None


def hint_for(output: str) -> str | None:
    """The hint text for ``output``, or None (silence: no covered class matched)."""
    match = classify(output)
    return match[2] if match is not None else None


def append_hint(output: str, ledger: "HintLedger | None" = None) -> str:
    """``output`` with one ``[deixon-hint]`` line appended strictly after it, or
    unchanged when no covered class matched.

    Pre-delimiter bytes are untouched by construction: the returned string is
    exactly ``output + "\n" + text + "\n"``. Records the emission on ``ledger``
    when one is given (section 4.3 zero-emission ledger).
    """
    match = classify(output)
    if match is None:
        return output
    class_id, label, text = match
    if ledger is not None:
        ledger.record(class_id, label, text)
    return output + "\n" + text + "\n"


@dataclass(frozen=True)
class HintEmission:
    """One emitted hint, as the section-4.3 replay ledger records it."""

    class_id: str
    label: str
    text: str
    char_count: int
    #: The model tokenizer's count for this hint, filled by the replay harness
    #: (section 5.2). The engine has no tokenizer, so it leaves this None.
    token_count: int | None = None


@dataclass
class HintLedger:
    """Per-run emission ledger (paper section 4.3 / 5.2): counts emissions
    explicitly, including zero, so a zero-emission run is never reported as a
    silent pass.

    A run with zero emissions is reported ``VACUOUS PASS -- 0 emissions, no G1-2
    signal`` (``vacuous_verdict()``), never as "G1-2 replay success".
    """

    emissions: list[HintEmission] = field(default_factory=list)

    def record(self, class_id: str, label: str, text: str,
               token_count: int | None = None) -> HintEmission:
        emission = HintEmission(class_id=class_id, label=label, text=text,
                                char_count=len(text), token_count=token_count)
        self.emissions.append(emission)
        return emission

    def count(self) -> int:
        return len(self.emissions)

    def is_vacuous(self) -> bool:
        return self.count() == 0

    @staticmethod
    def vacuous_verdict() -> str:
        return "VACUOUS PASS — 0 emissions, no G1-2 signal"
