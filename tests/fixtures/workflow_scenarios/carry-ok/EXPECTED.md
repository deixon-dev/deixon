# carry-ok: expected verdicts

specs-R's `NoOverdraft` carried into specs-I as `NoOverdraft_I`: it holds on
specs-I and falsification refutes it (dropping the guard breaks it).

- `carry_properties`: `NoOverdraft` is carried (by `NoOverdraft_I`, falsifiable).
- `golden_review` accepts + `golden_approve` succeeds (no `@req` property missing);
  the approval records the workflow receipt.
- `archive_specs_r(E1)` moves the specs-R module + cfg and clears the active record.
