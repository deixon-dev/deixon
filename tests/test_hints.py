"""G1-2 anti-creep, byte-pin and fixture tests (build paper v2 section 4).

Covers, in the paper's own terms:

- section 4.2 anti-creep mechanical test: the closed allowlist; rules (i)/(ii)/(iii);
  the seeded-violation proof (one per rule, built in memory -- never mutating the
  shipped table); and the byte-pin of the shipped table against the eyeballed texts.
- section 4.1 fixtures: per-class recorded-string replay asserting (a) pre-delimiter
  bytes identical and (b) exactly the named hint emitted exactly once, including the
  positive-emission fixture for the merged H2M class and the negative fixtures
  (trivially-false SpecError emits NO C5 hint; uncovered class; clean check).
- section 4.3 zero-emission ledger support.

Advisory note N-V1 (recorded honestly, NOT silently strengthened): rule (i)(a) below
implements the paper's literal marker -- an identifier-shaped token that *contains an
uppercase letter* not in the allowlist. A lowercase copyable identifier value (e.g.
``val``, ``tmp``, ``counter``) therefore passes all three rules. This is the known
advisory gap the build review accepts because the shipped table is byte-pinned (any
drift reddens this file's byte-pin test) and every amendment is FM-eyeball-gated. The
rule is intentionally left as the paper wrote it; strengthening it here would be a
flagged deviation, and none is made.
"""

import re

from deixon_engine.hints import (
    H1,
    H2M,
    H4,
    H5,
    HINT_TEXTS,
    HintLedger,
    append_hint,
    classify,
    hint_for,
)

# ------------------------------------------------------------------ section 4.2 head: closed allowlist

ALLOWLIST_CONSTRUCTS = {"SPECIFICATION", "PROPERTY", "INVARIANT", "CONSTRAINT",
                         "CONSTANT", "CONSTANTS", "VIEW"}
ALLOWLIST_ERROR_CODES = {"PathRefused", "SpecError", "LintRejected", "TLA-ORPHAN"}
ALLOWLIST = ALLOWLIST_CONSTRUCTS | ALLOWLIST_ERROR_CODES

#: The exact delimiter prefix (paper section 4.2 head).
DELIMITER = "[deixon-hint] "

# ------------------------------------------------------------------ section 4.2 byte-pin (independent references)

#: The FM-eyeballed texts (H1/H4/H5) and the 185900Z-allowed merged text (H2M),
#: hard-coded here independently of ``deixon_engine.hints`` so that any drift in the
#: shipped table reddens the byte-pin even if the drifted text were compliant.
PINNED = {
    "H1": '[deixon-hint] PathRefused: the check argument was read as a path but named a bare module; re-issue the check naming the module file, not the bare module name.',
    "H2M": '[deixon-hint] TLA-ORPHAN: "declare it" names a declaration, not an INVARIANT line — do not add an INVARIANT entry to satisfy this error; the cfg SPECIFICATION line names the specification operator declared in the module, not the module/file name — check whether that line names the declared specification operator.',
    "H4": '[deixon-hint] PROPERTY: a cfg PROPERTY entry names a property by name only; check the PROPERTY line carries a property name, not a predicate formula.',
    "H5": '[deixon-hint] SpecError: the specification operator is named with SPECIFICATION, not listed as an INVARIANT; an INVARIANT line names an invariant predicate — remove the specification name from the INVARIANT entries and name it under SPECIFICATION instead.',
}

# ------------------------------------------------------------------ section 4.2 rule checkers

IDENTIFIER_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
QUOTED_SPAN = re.compile(r'"[^"]*"')
CFG_KEYWORDS = ("SPECIFICATION", "PROPERTY", "INVARIANT", "CONSTRAINT",
                "CONSTANT", "CONSTANTS", "VIEW")
CFG_EXEMPLAR = re.compile(
    r"\b(" + "|".join(CFG_KEYWORDS) + r")\s+([A-Za-z][A-Za-z0-9_-]*)\b"
)
#: The TLA+ operator forms rule (ii) forbids (paper section 4.2.2). Literal substrings,
#: not regexes: every form is a fixed byte sequence.
FORBIDDEN_OPERATORS = ("\\A", "\\E", "\\in", "\\notin", "\\subseteq",
                       "/\\", "\\/", "=>", "<=>", "|->", "EXCEPT")
BANNED_TOKENS = re.compile(r"\bunchanged\b|\bguard\b", re.IGNORECASE)


def rule_i(text: str) -> list[str]:
    """Section 4.2.1: no copyable identifier value. Implements the paper's markers
    literally (see the module docstring for the N-V1 lowercase gap)."""
    violations = []
    seen = set()
    for tok in IDENTIFIER_TOKEN.findall(text):
        if tok in seen:
            continue
        seen.add(tok)
        if any(c.isupper() for c in tok) and tok not in ALLOWLIST:
            violations.append(f"rule (i)(a): non-allowlisted identifier-shaped token {tok!r}")
    if "`" in text:
        violations.append("rule (i)(b): backtick-quoted span")
    for span in QUOTED_SPAN.findall(text):
        if span != '"declare it"':
            violations.append(f"rule (i)(c): non-exempt quoted span {span!r}")
    if any(c.isdigit() for c in text):
        violations.append("rule (i)(d): digit character")
    return violations


def rule_ii(text: str) -> list[str]:
    """Section 4.2.2: no filled cfg line / TLA+ fragment, after stripping the exact
    ``[deixon-hint] `` prefix."""
    body = text[len(DELIMITER):] if text.startswith(DELIMITER) else text
    violations = []
    if "=" in body:
        violations.append("rule (ii): '=' character")
    for op in FORBIDDEN_OPERATORS:
        if op in body:
            violations.append(f"rule (ii): TLA+ operator form {op!r}")
    for ch in ("[", "]", "{", "}"):
        if ch in body:
            violations.append(f"rule (ii): bracketed fragment marker {ch!r}")
    for m in CFG_EXEMPLAR.finditer(body):
        tok = m.group(2)
        if any(c.isupper() for c in tok) and tok not in ALLOWLIST:
            violations.append(f"rule (ii): cfg-exemplar {m.group(1)} {tok!r}")
    return violations


def rule_iii(text: str) -> list[str]:
    """Section 4.2.3: no UNCHANGED / guard mention, case-insensitive (mention is banned,
    not only supplied content)."""
    return [f"rule (iii): banned token {m.group(0)!r}" for m in BANNED_TOKENS.finditer(text)]


RULES = {"rule (i)": rule_i, "rule (ii)": rule_ii, "rule (iii)": rule_iii}

# ------------------------------------------------------------------ section 4.2.4 seeded violations

#: One seed per rule (plus the rule-(i)/(iii) variants the paper names). Each seed builds
#: a mutated copy of a shipped text IN MEMORY -- the shipped table is never mutated -- and
#: records the rule it must redden, the substrings its violation must name, and the markers
#: that make the mutation a mutation. ``expected_substrings`` is per-subtest (design review
#: N-V2): seed (ii) legitimately trips rule (i) too, but only rule (ii) is asserted here.
SEEDS = (
    ("rule (i)", lambda: H4 + " Counter", ["rule (i)(a)"], ["Counter"]),
    ("rule (i)", lambda: H4 + " `val`", ["rule (i)(b)"], ["`"]),
    ("rule (ii)", lambda: H2M + " SPECIFICATION Spec == TRUE",
     ["rule (ii)", "'='", "cfg-exemplar"], ["=", "Spec", "TRUE"]),
    ("rule (iii)", lambda: H1 + " UNCHANGED vars", ["rule (iii)"], ["UNCHANGED"]),
    ("rule (iii)", lambda: H1 + " action guard", ["rule (iii)"], ["guard"]),
)

# ------------------------------------------------------------------ section 4.1 recorded raw slices

RAW_C1 = "no .tla file 'Counter': not a path that exists"

RAW_C23 = (
    "spec rejected by 2 lint finding(s):\n"
    "  - TLA-ORPHAN [line 33]: Done is defined but neither declared in the cfg nor used; "
    "declare it, tag it '@not-checked <reason>', or delete it\n"
    "  - TLA-ORPHAN [line 35]: Spec is defined but neither declared in the cfg nor used; "
    "declare it, tag it '@not-checked <reason>', or delete it"
)

#: C4 trigger is the model-quoted recorded string (paper section 1.1, D-6): the
#: v0defect-r3 logger's turn-12 tool_result carries only full_chars, so this is not a
#: verbatim engine-result field. The grade is recorded here in the name/comment, as
#: the paper requires.
RAW_C4 = "Counter.cfg line 3: PROPERTY = is listed more than once"

RAW_C5 = (
    "TLC could not check Counter: Error: The invariant Spec is not a state predicate "
    "(one with no primes or temporal operators). | Note that a bug can cause TLC to "
    "incorrectly report this error. If you believe your TLA+ or PlusCal specification "
    "to be correct, please check if this bug described in LevelNode.java starting at "
    "line 590ff affects you."
)

RAW_TRIVIALLY_FALSE = "TLC could not check Counter: The spec is trivially false because Init is false."
RAW_UNCOVERED = (
    "spec rejected by 1 lint finding(s):\n"
    "  - TLA-CONSTRAINT [line 5]: a CONSTANT in the cfg is used by no transition"
)
RAW_CLEAN = "no error to depth 10"


# ------------------------------------------------------------------ section 4.2 byte-pin

def test_shipped_table_is_byte_pinned_against_the_eyeballed_texts():
    assert HINT_TEXTS == PINNED
    assert set(HINT_TEXTS) == {"H1", "H2M", "H4", "H5"}    # hint count = 4


def test_allowlist_is_closed():
    assert ALLOWLIST_CONSTRUCTS == {"SPECIFICATION", "PROPERTY", "INVARIANT", "CONSTRAINT",
                                     "CONSTANT", "CONSTANTS", "VIEW"}
    assert ALLOWLIST_ERROR_CODES == {"PathRefused", "SpecError", "LintRejected", "TLA-ORPHAN"}


# ------------------------------------------------------------------ section 4.2 shipped table passes

def test_shipped_table_passes_all_three_rules():
    for label, text in HINT_TEXTS.items():
        for name, fn in RULES.items():
            assert fn(text) == [], f"{label} reddens {name}: {fn(text)}"


# ------------------------------------------------------------------ section 4.2.4 seeded proof

def test_seeded_violations_redden_their_own_rule():
    for rule_name, build, expected_substrings, markers in SEEDS:
        mutated = build()
        assert mutated not in set(HINT_TEXTS.values()), \
            f"{rule_name} seed must not be a shipped text (shipped table is never mutated)"
        for marker in markers:
            assert marker in mutated, (rule_name, marker)
        violations = RULES[rule_name](mutated)
        joined = "\n".join(violations)
        for sub in expected_substrings:
            assert sub in joined, f"{rule_name}: expected {sub!r} in {violations!r}"


def test_seeded_violation_table_is_complete_and_wellformed():
    assert {s[0] for s in SEEDS} == {"rule (i)", "rule (ii)", "rule (iii)"}
    assert len(SEEDS) == 5
    for rule_name, build, _, _ in SEEDS:
        assert build() not in set(HINT_TEXTS.values())


# ------------------------------------------------------------------ section 4.1 fixtures

def test_fixture_c1_path_bare_module_emits_h1_once():
    out = append_hint(RAW_C1)
    assert out == RAW_C1 + "\n" + H1 + "\n"
    assert out.count("[deixon-hint]") == 1
    assert out[:len(RAW_C1)] == RAW_C1          # pre-delimiter bytes identical


def test_fixture_c23_merged_tla_orphan_emits_h2m_once_positive_emission():
    """The positive-emission fixture (new in the merge): the turn-11 LintRejected result
    carrying both TLA-ORPHAN findings emits H2M exactly once. Falsifiable: neutering the
    merged trigger yields silence."""
    out = append_hint(RAW_C23)
    assert out == RAW_C23 + "\n" + H2M + "\n"
    assert out.count("[deixon-hint]") == 1
    assert out[:len(RAW_C23)] == RAW_C23
    neutered = RAW_C23.replace("TLA-ORPHAN", "TLA-OTHER")
    assert append_hint(neutered) == neutered


def test_fixture_c4_property_name_only_emits_h4_once_MODEL_QUOTED_GRADE():
    out = append_hint(RAW_C4)
    assert out == RAW_C4 + "\n" + H4 + "\n"
    assert out.count("[deixon-hint]") == 1
    assert out[:len(RAW_C4)] == RAW_C4


def test_fixture_c5_spec_as_invariant_emits_h5_once():
    out = append_hint(RAW_C5)
    assert out == RAW_C5 + "\n" + H5 + "\n"
    assert out.count("[deixon-hint]") == 1
    assert out[:len(RAW_C5)] == RAW_C5


def test_correct_class_emission_is_exact():
    assert classify(RAW_C1)[:2] == ("C1", "H1")
    assert classify(RAW_C23)[:2] == ("C2+C3", "H2M")
    assert classify(RAW_C4)[:2] == ("C4", "H4")
    assert classify(RAW_C5)[:2] == ("C5", "H5")


def test_priority_is_merged_over_c5_over_c4_over_c1():
    assert classify("TLA-ORPHAN is not a state predicate")[0] == "C2+C3"
    assert classify("is not a state predicate PROPERTY = is listed more than once")[0] == "C5"
    assert classify("PROPERTY = is listed more than once not a path that exists")[0] == "C4"
    assert classify("not a path that exists")[0] == "C1"


# ------------------------------------------------------------------ section 4.1 negative fixtures

def test_negative_fixture_trivially_false_specerror_emits_no_c5_hint():
    assert hint_for(RAW_TRIVIALLY_FALSE) is None
    assert append_hint(RAW_TRIVIALLY_FALSE) == RAW_TRIVIALLY_FALSE


def test_negative_fixture_uncovered_class_emits_nothing():
    assert hint_for(RAW_UNCOVERED) is None
    assert append_hint(RAW_UNCOVERED) == RAW_UNCOVERED


def test_negative_fixture_clean_check_emits_nothing():
    assert hint_for(RAW_CLEAN) is None
    assert append_hint(RAW_CLEAN) == RAW_CLEAN


# ------------------------------------------------------------------ section 4.3 zero-emission ledger

def test_zero_emission_ledger_records_vacuous_pass():
    ledger = HintLedger()
    assert ledger.count() == 0
    assert ledger.is_vacuous()
    assert ledger.vacuous_verdict() == "VACUOUS PASS — 0 emissions, no G1-2 signal"


def test_ledger_records_each_emission_with_class_and_count():
    ledger = HintLedger()
    out = append_hint(RAW_C23, ledger=ledger)
    assert out.endswith(H2M + "\n")
    assert ledger.count() == 1
    assert not ledger.is_vacuous()
    emission = ledger.emissions[0]
    assert (emission.class_id, emission.label) == ("C2+C3", "H2M")
    assert emission.char_count == len(H2M)
    assert emission.token_count is None        # the model tokenizer's count is harness-filled


def test_ledger_stays_empty_on_silence():
    ledger = HintLedger()
    append_hint(RAW_TRIVIALLY_FALSE, ledger=ledger)
    append_hint(RAW_UNCOVERED, ledger=ledger)
    append_hint(RAW_CLEAN, ledger=ledger)
    assert ledger.count() == 0
    assert ledger.is_vacuous()


# ------------------------------------------------------------------ integration: the refusal funnel

def test_refusal_funnel_appends_hint_after_the_verbatim_output():
    from deixon_engine.errors import SpecError
    from deixon_engine.mcp.server import _refusal
    body = _refusal(SpecError(RAW_C5))
    assert body["refused"] == "SpecError"
    assert body["reason"] == RAW_C5 + "\n" + H5 + "\n"


def test_refusal_funnel_stays_silent_on_an_uncovered_error():
    from deixon_engine.errors import SpecError
    from deixon_engine.mcp.server import _refusal
    body = _refusal(SpecError(RAW_TRIVIALLY_FALSE))
    assert body["refused"] == "SpecError"
    assert body["reason"] == RAW_TRIVIALLY_FALSE
