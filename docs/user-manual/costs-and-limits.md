# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Costs and limits

*Level L2 · Audience: regular users watching what a run spends · Time: 10 min · Prereqs: [getting-started.md](getting-started.md) · Next: [key-concepts.md](key-concepts.md)*

Every long tool result carries what the run spent to produce it. This page says what each
number means, where the engine's counting stops and your agent's begins, what caps the
spending, and how to lower each cost. Every mechanism below names its code; the cost block
itself is built by `cost.summary` (`src/deixon_engine/cost.py`) and pinned by
`tests/test_cost.py`.

## The cost block

`propose_slices`, `first_look_report` and `judge_status` append a `cost` object to their
result. It is additive: no existing field moves, and the block changes no budget, guard or
refusal. The shape below is an example, not a transcript:

```json
"cost": {
  "wall_seconds": 41.07,
  "judge": {"calls": 2, "tokens_in": 3200, "tokens_out": 410, "cost_usd": null},
  "peak_rss_mb": 812.4,
  "peak_rss_limit_mb": 4096,
  "context_bytes_served": 34912
}
```

## What each number means

- `wall_seconds`: the tool call's wall time in seconds, read from its own progress tracker
  (`progress.Tracker.elapsed`) when the block is built at the end of the call. Fast calls
  that stay silent still time themselves. Outside a tracked call — today only
  `judge_status` — it is null.
- `judge`: recorded judge usage for this root (`judge.spend`): how many narrow model calls
  were recorded, with their input and output tokens. `cost_usd` is a number only with a
  metered backend; otherwise null. A root with no recorded calls reads as zeroes.
- `peak_rss_mb`: the engine process's peak resident memory in megabytes
  (`memguard.peak_rss_mb`, from `ru_maxrss`). `peak_rss_limit_mb` beside it is the ceiling
  in force (see below), so the two read as a fraction.
- `context_bytes_served`: skill text, skill lists and startup instructions the server has
  handed to the agent so far in this process (`mcp/skills.py` counter). Each skill read
  counts its UTF-8 encoded bytes; the `read_skill` list counts its JSON bytes; the server counts
  the startup instructions once per server.

## The agent-side boundary

The block counts what the engine spent and served, not what your agent spent receiving it:

- The agent's own model calls, tokens and context window are outside it. `context_bytes_served`
  is bytes the server handed over; what the agent's model consumed is the agent's business.
- MCP envelopes and transport bytes are outside it: only the skill payloads and the
  instructions are counted.
- `peak_rss_mb` is the engine process alone (`RUSAGE_SELF`). Checker and extractor
  subprocess JVMs have their own heaps and are not in this number.

## Budgets

Budgets cap spending before it happens; the cost block reports actuals after. Three matter:

- Judge tokens: each narrow call runs against a token budget, default 50000
  (`judge.DEFAULT_BUDGET_TOKENS`); the recorded choice can set its own
  (`what-deixon-stores.md` lists the stored fields). The `judge` cell shows what the
  recorded calls used.
- Checker time: the first look checks depth slices within `checker_seconds`, default 600
  (`survey/policy.py`), over `depth_slices`, default 3. Pairs unchanged since their last
  recorded check are not re-run: their verdicts are marked `cached` and cost no budget.
  The report's own `budget` object carries the spend; `wall_seconds` covers the whole call.
- Money: only the `cost_usd` cell, and only with a metered backend. Unmetered backends
  report tokens, not money.

## The ceiling

One ceiling guards the host: `DX_MEM_LIMIT_MB`, default 4096 (`memguard.limit_mb`; `0`
disables it). A watchdog thread reads the process's peak RSS, and past the ceiling the
engine answers a JSON refusal instead of growing (`memguard.refusal`; the watchdog and
the main-thread check are covered in `tests/test_memguard.py`). Before heavy indexing the
engine also pre-flights the tree against a file budget — 500 indexable files per GB of
ceiling (`memguard.FILE_BUDGET_PER_GB`), so 2000 indexable files at the default — and refuses above
it in under a second rather than grinding into the ceiling (`memguard.TreeTooLarge`).

## How to lower each cost

- Wall time: scope to a module root (a package directory) instead of the whole tree, so
  the index and the checks cover less. Re-runs are cheaper than first runs: unchanged
  pairs answer from the cache.
- Judge tokens: the default choice is hand-back, which records no model calls. When direct
  calls are on, identical calls replay from the record instead of calling again — except
  with `DEIXON_JUDGE_FRESH` set — so repeated sweeps over unchanged input spend nothing
  new (`judge.judge`).
- Peak memory: scope to a module root, as for wall time. Raising `DX_MEM_LIMIT_MB` lifts
  the ceiling; it does not lower use.
- Context bytes: read each skill once per session and re-read only when its sha256
  changes (the `read_skill` list carries the hashes). The instructions arrive once per
  session on their own; nothing needs re-reading there.
