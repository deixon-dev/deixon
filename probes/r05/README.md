# R-05 build 1: the gate-seam traces

The committed probe suite for R-05 build 1 (design
`docs/developer/0.8.0-r05-gate-seams.md` on the design branch, plus the FM
stop note: the P-E1 §6.1 row is taken in trace form, and the suite plus its
outputs is the branch artifact). No engine file moves here; the probes read
the checkout and run every case in fresh scratch space.

Layout:

- `a_shapes.py` — Item A fixtures: constructed `from_inputs` tables, twin
  and shaped publisher sources, the guard pin, direct-call and settrace
  helpers.
- `probe_a.py` — §11.1: the four unreadable-source shapes, each quoted
  beside the readable twin with its deciding lines.
- `probe_a_mut.py` — §11.3-A and §11.6-A: the forced-default, restored-file
  and spin-removed rows; §11.4-A: the three A controls twice,
  byte-identical.
- `b_bundles.py` — Item B fixtures: one tiny constructed bundle per §1.2
  site plus the §5 controls (engine-free, shared with the mutation runs).
- `probe_b.py` — §11.2: every B site with its deciding line; §11.4-B: the
  three B controls twice, byte-identical.
- `probe_b_mut.py`, `b_mut_worker.py` — §11.3-B and §11.6-B: each guard or
  filter removed on a scratch copy of the engine, the row's bundle run
  against the copy in a subprocess; the structure-deleted control runs.
- `run_all.py` — runs the suite in order, writes `out/`, checks every row
  green and present, scrubs the outputs for leaked paths.
- `out/` — the taken outputs: one JSON-rows file per probe plus
  `summary.json` with the per-gate counts and the checkout id.

Re-run: `python3 probes/r05/run_all.py` from the checkout root. Exit status
is 0 iff every row is green. Each probe also runs alone and prints its own
rows. A re-anchored tree fails the guard and overlay pins loudly instead of
tracing the wrong lines.
