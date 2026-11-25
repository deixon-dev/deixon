# atomicity-drift-java: expected verdicts

The Java shape of the split: `withdraw` reads `bal` into a local, calls out, then
writes back from the stale local. No monitor is held.

- `check_binding`: bound all three; unbound code [`vault.Vault.audit`].
- `drift_check`: two candidates: kind `splittable` for `Withdraw` (requirement ids
  [`R2`], blocking) and for `Deposit` (a true check-then-act under the Java memory
  model: two deposits can jointly overshoot MaxBal). Guards and writes match; Query
  is clean.
