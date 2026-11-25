# EXPECTED

E0 recovery (`recover_requirements`) over the prepared findings log:

- The `bug` finding (statically confirmed race in `ledger.transfer`)
  becomes stub R1: sentence drafted from the catalogue pattern summary,
  `@code` ref `ledger.transfer`, source finding index 0.
- The `model-level finding` (settle) is NOT recovered (only confirmed
  properties — `bug` / deterministic defect — become requirements).
- Numbering is R1, R2, … in log order. Withdrawal records are skipped.
- Empty log (or no log): no stubs, no refusal.

The E0 end-to-end (first look → model → confirm → report → recover →
accept → golden) is agent behavior, not asserted here.
