# atomic-ok-java: expected verdicts

The control for atomicity-drift-java: the same read-then-write shape with a call
between the two points, but one `synchronized` region held at both. Not splittable.

- `check_binding`: bound all three; unbound code [`vault.Vault.audit`].
- `drift_check`: one candidate, `splittable` for the unguarded `Deposit` (as in the
  drift tree). `Withdraw` is clean: its read and write hold the same monitor, so no
  interleaving can slip between them. The delta between the trees is the lock.
