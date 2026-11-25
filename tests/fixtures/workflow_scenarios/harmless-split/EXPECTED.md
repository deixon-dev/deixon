# harmless-split: expected verdicts

Same tree as atomicity-drift-py (a withdraw split by a lock release): S3c flags it
splittable, but no requirement property observes the interleaving, so the split holds.

- `drift_check` (GIL profile): one candidate: kind `splittable`, action `Withdraw`,
  requirement ids [`R2`], blocking, certain.
- `split_skeleton(Withdraw)`: mechanical split as specified (per-thread pc and read
  temps, two threads one operation each).
- `check_split`: TLC violates nothing on the split; the split is recorded harmless
  with its bounds (two threads, one Withdraw each). No drift, no outline.
