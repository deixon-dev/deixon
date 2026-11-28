An invoice totaler, modelled end to end in requirements mode, at two points:

- `first_pass/`: the model and requirements (R1-R11) as first written. Invoices hold one
  line of at most 20, so R9's trigger (a total over 20) cannot happen, which the analysis
  reports on the assert and on the Totals fact's second formula.
- `corrected/`: the model and requirements (R1-R12), after multi-line invoices were allowed
  (R9's trigger is reachable) and the rounding rule R12 was added with its two example checks.
