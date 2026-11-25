# vacuous-carry: expected verdicts

specs-R's `NoOverdraft` "carried" as `bal >= -1000000000`: it holds on specs-I but no
bounded falsification can break it (a billion below every reachable state), so it is
unrefuted and counts as NOT carried.

- `carry_properties`: `NoOverdraft` is missing (carried-nowhere falsifiable).
- `golden_approve` is refused while it is missing.
