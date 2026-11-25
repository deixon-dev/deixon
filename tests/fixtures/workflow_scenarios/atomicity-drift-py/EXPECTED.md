# atomicity-drift-py: expected verdicts

`withdraw` reads `bal` under the lock, releases it, then writes from the stale local:
the model's atomic step is splittable in the code.

- `check_binding`: bound all three (Withdraw carries two `@at` lines); unbound code
  [`vault.Vault.__init__`, `vault.Vault._audit`].
- `drift_check`: one candidate: kind `splittable`, action `Withdraw`, requirement ids
  [`R2`], read line holding the lock, write line holding nothing, a GIL switch point
  between them (the `_audit` call), blocking. Guards and writes match; Deposit and
  Query are clean.
