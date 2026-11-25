# EXPECTED

Bound part (vault.py + Vault.tla): no drift — the faithful binding holds;
`Deposit`/`Withdraw`/`Query` bound, guards and writes match.

S3e (unbound code: `ledger.transfer`, `ledger.run_batch`, `ledger.settle`):

- `transfer` runs in worker threads (`run_batch`), reads then writes shared
  `balances` with no lock. Expected: a slice proposal touching it; a
  model-level finding draft against the race catalogue pattern (no slice is
  generated or checked — lazy precedent: the agent models and confirms);
  an `unbound-behaviour` question (Specify it / Accept it as outside the
  requirements).
- `settle` is listed as unbound code with an `unbound-behaviour` question and
  no finding (read-only, no proposal).
- `run_batch` is the threading driver; it may share `transfer`'s proposal.
  It MUST NOT get a finding of its own.

Bound-only control (same tree without `ledger.py`): the drift report carries
no S3e section (no proposals, no questions, no findings).
