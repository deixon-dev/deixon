# atomicity-drift-node: expected verdicts

The Node shape of the split: `withdraw` reads `bal`, suspends at `await`, then
writes from the stale local. No lock exists on the loop.

- `check_binding`: bound all three; unbound code [`vault.audit`].
- `drift_check`: two candidates: kind `splittable` for `Withdraw` (requirement ids
  [`R2`], blocking; the Node memory model lets another task run at the await, and no
  lock covers the two points) and for `Deposit` (the Node interleaving answer is
  unconditional, so its synchronous read-then-write shape splits too; S3d refines).
  Guards and writes match; Query is clean.
