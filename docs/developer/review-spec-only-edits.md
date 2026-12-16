# Review classification for spec-only edits and deleted cited code

This note records three review classifications that used to be left as `xfail` in
`tests/test_review_fault_pairs.py`, and the refusal-rule change one of them required.

## 1. A changed property sentence is an origin

`review/diff.py` compares a declared TLA+ property's definition text (body and parameters)
between base and head, using the cfg's declared properties. When no verdict-driven origin
applies, both sides were modelled (outcome in `clean`, `violated`, `deadlock` or
`unmodelled`), and the property text changed, the head carrying the new sentence is
classified `introduced`, with `origin_reasons[spec] = "property text changed: <names>"`
and the plain-words `specs[spec]` line still showing both texts. A side that was refused
keeps its refusal visible in `checks` and gets no origin from the property-text fallback.
No `breaks`/`restores` entry is invented because no verdict moved. The relation is symmetric: the reversed review also sees
a changed sentence at its head, so it also reports `introduced` rather than claiming a
verdict-driven `resolved`.

## 2. A side whose cited code is deleted is `unmodelled`, not refused

When `check_module_spec` rejects a TLA+ spec solely with `TAG-CODE-UNKNOWN` findings because
its `@code` symbols are absent from that tree's code index, `_check` records
`{"outcome": "unmodelled", "stale_cites": [...], "reason": "the spec cites code this tree
does not contain: ..."}` instead of `{"refused": ...}`. The side is never called clean and
the missing symbols are named. Origins compare it with the modelled opposite side: a clean
base and an unmodelled head is `introduced`; an unmodelled base and a clean head is
`resolved`. No property break or restore is fabricated for the unmodelled side.

## 3. A body-only spec edit is classified instead of refused (refusal rule changed)

**Old contract:** `gate_spec_edits` refused the whole review whenever a changed agent
element had none of its `@code` symbols touched by the code diff.

**New contract:** an existing hand-written element whose `@code` references are unchanged may
change its body with no code diff. The review runs both checks and reports the plain-words
diff and verdicts/origins (so a spec-only edit that breaks a property is classified
`introduced`/`breaks` and reversed `resolved`/`restores`, instead of being hidden behind a
refusal). The gate still refuses, because these unjustified edits cannot be classified as a
faithful spec change:

- a changed generated element that differs from what the generator produces from head code;
- an existing element that re-targets its `@code` symbols, or claims a generated element as
  `@origin agent`, when none of those symbols was touched by the code diff;
- an added or removed `@code`-bearing element whose `@code` symbols were not touched,
  or an added or removed action with no `@code` symbol; an added or removed pure
  definition or declared property with no `@code` and not an action passes the gate
  (pre-existing behaviour, unchanged by this commit);
- a changed action that cites no `@code` symbol.

This is narrower than the old refusal, not silent: every allowed spec-only edit is surfaced
in the review's `specs` diff and its base/head `checks`/`origins`; only generated-element,
retargeting and untagged-action edits keep the hard refusal. `docs/developer/spec-production.md`
and the `review-diff` skill state the same rule.
