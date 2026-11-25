# write-drift: expected verdicts

`query` writes `bal`, which the model leaves unprimed (`UNCHANGED vars`).

- `check_binding`: as faithful.
- `drift_check`: one candidate: kind `write-extra`, action `Query`, requirement ids
  [`R4`], state `bal`, blocking. No other candidate: guards match everywhere, no
  read-before-write split (the spurious write shares its line with its read), Deposit
  and Withdraw are clean.
