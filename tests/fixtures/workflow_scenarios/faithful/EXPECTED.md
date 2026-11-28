# faithful: expected verdicts

The implementation matches specs-R. No drift of any kind.

- `check_binding`: bound actions `[Deposit, Query, Withdraw]`; `unbound_actions` [];
  `unbound_code` [`vault.Vault.__init__`] (the constructor is covered by no tag; S3e
  scopes it). Every `@code`/`@at` resolves; no refusal.
- `drift_check`: `candidates` []. Checked per action: guards match (`bal` tested where
  the model constrains it), writes match (Deposit/Withdraw prime `bal`, Query primes
  nothing and writes nothing), atomicity clean (each action's read and write are
  adjacent with no call between: no GIL switch point; judged under CPython GIL thread
  rules with no deployment model, stated as an assumption).
- `export_handoff` (after the test answers the `@inputs none` and three `@local`
  confirmations and accepts the three scenarios): succeeds. The package holds
  `HANDOFF.md`, `requirements.md` (byte-equal to the source), `scenarios.feature` and
  `scenarios.json` (byte-equal to `export_acceptance_scenarios` on the same spec:
  S1 Deposit, S2 Withdraw; the stuttering Query action is skipped by the exporter),
  and no `.tla`/`.als` file. Active specs-R is recorded.
- `refine_done` on this spec with everything answered and accepted: done, no reasons.
