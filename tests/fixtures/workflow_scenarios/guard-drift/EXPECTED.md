# guard-drift: expected verdicts

`withdraw` lost its `bal > 0` guard.

- `check_binding`: as faithful (bound all three; unbound code [`vault.Vault.__init__`]).
- `drift_check`: one candidate: kind `guard-missing`, action `Withdraw`, requirement
  ids [`R2`], the model conjunct `bal > 0` over `bal`, blocking. No other candidate:
  writes match, the same-line read-modify-write is not splittable, Deposit and Query
  are clean.
