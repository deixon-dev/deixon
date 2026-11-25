# oversell: expected verdicts

Two reserves can overlap: both read the stock before either writes, so the second
write clobbers the first while both count as sold. The conservation invariant
observes it.

- `drift_check` (GIL profile): one candidate: kind `splittable`, action `Reserve`,
  requirement ids [`R1`], blocking, certain. Guards match (`stock` tested where the
  model constrains it; the ghost-`sold` conjunct is not compared); writes match
  (`stock` written; ghost `sold` unchecked by design); Query is clean.
- `split_skeleton(Reserve)`: a mechanical split with a per-thread pc and read temps
  over two threads, one operation each (bound, recorded). Other actions, properties,
  Init (modulo pc/tmp inits), Next (modulo the split steps) and the constant
  declarations are unchanged modulo the documented carve-outs.
- `check_split`: TLC violates `NoOversell` on the split; the trace confirms
  statically (a race through the `_audit` call's switch point); the drift carries a
  NOT EXECUTED python test outline naming `reserve` and `shop.py`.
- `StockBounded` (a liveness property) is reported not checked, never judged (D3).
