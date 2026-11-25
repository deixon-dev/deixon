# not-implemented: expected verdicts

`Withdraw` carries `@req R2` but no `@code`/`@at`: the binding does not say where the
code implements it. (The implementation still has `withdraw`; S3 cannot know that.)

- `check_binding`: bound actions [`Deposit`, `Query`]; `unbound_actions` [`Withdraw`];
  `unbound_code` [`vault.Vault.__init__`, `vault.Vault.withdraw`]. No refusal: an
  unbound action is reported, not a broken tag.
- `drift_check`: one candidate: kind `not-implemented`, action `Withdraw`, requirement
  ids [`R2`], blocking. Deposit and Query are clean.
