# requirement-wrong: expected verdicts

The tree starts as strengthening (the code tests `open`, the requirement does not
mention it). The person answers the drift with "the requirement is wrong": R2 is
edited to require an open vault and specs-R is regenerated (the fixed
`resolved-Vault.tla`, as the S1 loop would write it). S3 re-run on the regenerated
specs-R is clean.

- Before: `drift_check` reports `guard-differs` on Withdraw (non-blocking).
- The `drift` question is answered "The requirement is wrong" (recorded with who
  answered).
- After applying `resolved-requirements.md` + `resolved-Vault.tla`: `drift_check`
  reports no candidates.

Scope: the resolved spec is drift-fixture-scoped (S1-cleanliness of a regenerated
spec is the agent loop's job, not checked here).
