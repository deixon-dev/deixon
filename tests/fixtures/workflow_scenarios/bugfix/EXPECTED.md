# EXPECTED

`property_fails_on_golden` over the golden specs-I for R3/NoOverdraft:

- buggy: the property FAILS (counterexample: withdraw at balance 0 reaches
  -1), and the counterexample is statically confirmed against `buggy.py`
  (the guard `>= 0` and the decrement both located). The report's bug is
  reproduced at the model level and confirmed in code.
- fixed: the property HOLDS (no counterexample). Same property, same
  bounds, the fix applied.

The Q&A route (requirement wrong → requirement change) is agent behavior,
not asserted here.
