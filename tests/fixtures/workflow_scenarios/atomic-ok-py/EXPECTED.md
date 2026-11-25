# atomic-ok-py: expected verdicts

The control for atomicity-drift-py: the same read-then-write shape, with a call
between the two points, but one lock held at both. Not splittable.

- `check_binding`: bound all three; unbound code [`vault.Vault.__init__`,
  `vault.Vault._audit`].
- `drift_check`: `candidates` []. The Withdraw read and write hold the same lock, so
  the GIL switch point between them cannot interleave another holder.
