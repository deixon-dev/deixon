# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> What deixon stores

*Level L2 · Audience: users with a tree deixon has touched · Time: 10 min · Prereqs: none · Next: [sharing-between-repositories.md](sharing-between-repositories.md)*

Everything deixon writes **into a tree** lives in state folders: `.deixon/` beside the code it
describes (per module) and at the tree root (shared state). The complete inventory is the
`STATE_KINDS` table in the engine, and the `state_inventory` tool lists what is actually
present under a tree, with class, size and writer.

The one thing that is not in a tree is a call's **scratch**, which is not state at all: it is
bounded — with the exceptions named under "what bounded means" below — deleted when the call ends,
and lives under `~/.cache/deixon/tmp` (see
[Scratch: the run pool](#scratch-the-run-pool-not-in-your-tree) below).

## The classes

| class | meaning | examples |
|---|---|---|
| `decision` | person-decided; reviews read it from the base | `answers.yaml`, `policy.yaml`, `deployment/`, `scenarios.jsonl` |
| `repo` | belongs with the code | specs, `slices/`, `workflow/`, `findings.jsonl`, `judge.jsonl` (recorded judge calls), `sim-log.jsonl` and `sim-log.archive.jsonl` (below) |
| `contract` | shared across modules or teams | `interfaces/`, `greenfield_pins.json`, `findings/` (the finding contract's store: one entry per fingerprint with its sightings, the round records, and the append-only disposition log) |
| `cache` | rebuildable; safe to delete | `cache/`, `sim-log.lock` |
| `scratch` | one call's working space; never committed, deleted when the call ends | the run pool, below |

No secrets live under a state folder. The driver private key stays where it was made, and the judge API
key stays in its file outside any checkout: only the choice to use it is recorded, in `policy.yaml`.

## Where things live

One map; the `STATE_KINDS` table above is the complete inventory it summarises.

| thing | where |
|---|---|
| a module's specs (`*.tla`/`*.cfg`, `mapping.json`) | `<module dir>/.deixon/`, beside the module's code |
| published interfaces | `<root>/.deixon/interfaces/<bundle>/` |
| golden pointer vs store | `<pkg>/.deixon/golden.json` holds `{"store", "pkg"}` — the path to the store, not the store; the store itself is the file you chose (`golden.json` by convention, anywhere you commit it), with `<store>.history/` beside it |
| `sim-log.jsonl`, `sim-log.archive.jsonl` | `<root>/.deixon/sim-log.jsonl` and, beside it, `<root>/.deixon/sim-log.archive.jsonl` (below) |
| `policy.yaml`, `answers.yaml` | `<root>/.deixon/policy.yaml`, `<root>/.deixon/answers.yaml` |
| `deployment/` | `<root>/.deixon/deployment/<service>/<profile>.json` |
| `scenarios.feature` | written to the caller's `out_dir` (or the hand-off folder `.deixon/handoff/<name>/`), not under `.deixon/` by default: `export_acceptance_scenarios` takes `out_dir`; its companion `scenarios.json` lands beside it |
| the catalogue | inside the installed package, `src/deixon_engine/catalogue/` (`meta_patterns.yaml`, `bundles.yaml`) — shipped with the wheel, never written into your tree |

## The SIM log

`sim-log.jsonl` is one append-only file per tree, at `<root>/.deixon/sim-log.jsonl`,
written only from artefacts you already produced: your disposition rulings
(`findings/dispositions.jsonl`) and golden intake (your `golden_review` accept).
Changing your mind is a new line that supersedes the old one, not an edit.
Compaction is the file's one rewrite: `sim_compact` moves superseded lines to
`<root>/.deixon/sim-log.archive.jsonl` verbatim and leaves a digest line recording
how many moved and their checksum, so an audit can prove what moved by hashing
the archive's last `folded` lines against the latest digest; the live entries
stay. Every writer of the log, and the compaction, holds one lock
(`<root>/.deixon/sim-log.lock`, left in place), so an entry written while a
compaction runs waits and lands after it: nothing is lost. If a compaction is
interrupted between its two writes, the re-run appends the same lines to the
archive again, so the archive can hold more lines than the digests count; the
latest digest still checks against the archive's tail. The archive travels with
the log: commit or move them together. When the digests count more folded lines
than the archive holds (or the archive is gone), `sim_compact` refuses by name,
and so does a SIM read point whenever a folded line would come back, until the
archive is restored.
Run it when superseded lines pile up.
The log records; **it never decides and never approves** — an entry beside a
proposal is tuning memory, not a yes. Reports surface the 10 most recent live
entries for the problem at hand as `same-problem tuning memory: <ids>`, with
`, and N more` when entries spill, or `none` when there are none, so a later
proposal can be read against what you ruled before.

## What you can delete, move, or commit

- Delete `cache/` any time; it is rebuilt on demand.
- Delete `~/.cache/deixon/tmp` when no call is running: it holds no state, and the next call
  recreates the pool. Never delete it while a run is live — that run's scratch goes with it.
- Commit specs and interfaces with the code: a clone that brings the module brings its
  spec. Decision files (`answers.*`, `policy.yaml`) are also worth committing once the
  person has ruled: they record judgement, and reviews diff them.
- `root_id` identifies the tree to a registry. Do not commit it knowingly: two clones
  sharing one id read as one tree. If a clone shares one, delete the file; a fresh id
  is generated on next use.
- Golden stores keep per-approval history beside the file (`<store>.history/`),
  newest wins. The file itself stays the current snapshot.

## Scratch: the run pool (not in your tree)

The calls that take a run work in a run directory of their own under `~/.cache/deixon/tmp/run-<id>/` —
110 of the 123 tools, the ones that take a tree and run something against it. The call's `TMPDIR`,
`TMP`, `TEMP` and `GOTMPDIR` point there, so TLC metadata, JVM scratch, Apalache out-dirs and a Go
build's work directory all land inside it instead of in the shared system temp. **Thirteen tools take no
run**: `read_skill`, `note_stateless`, `prerequisites`, `driver_envelope_info`, `redact_issue_bundle`,
`review_issue_bundle`, `verify_issue_repro`, `tla_check`, `alloy_check`, `analyse_requirements`,
`begin_run`, `export_acceptance_scenarios` and `assumption_check`. Two of those are the checker tools:
`tla_check` and `alloy_check` write their TLC and Alloy scratch in the shared OS temp, outside the pool,
outside the per-run quota and outside every bound on this page. `DX_HOME` moves the whole root;
`DEIXON_RUN_POOL` moves only the pool.

| path | what it is |
|---|---|
| `tmp/run-<id>/` | one live call's scratch; `run.json` is its record |
| `tmp/run-<id>/run.json` | the ownership token: the owner's pid and its start token, the deadline, and the checker group a reap is allowed to kill |
| `tmp/kept/<id>/` | a kept call's scratch, moved here and named by the refusal |
| `runs/<pid>-<id>.json` | one file per live call — what an admission reads across processes |
| `locks/` | the pool slots, the admission lock, and the prune/reap locks |

A successful call deletes its directory. A failed one is kept — moved to `tmp/kept/` — only when it has
something to keep: **a checker it launched, a refusal that names its own scratch, or
`DX_KEEP_ARTIFACTS=1`**. Every other refusal deletes the directory and says `run_dir_kept: false`; in
both cases the refusal names the path (`run_dir`). `DX_KEEP_ARTIFACTS=1` also keeps a successful call's
scratch. `tmp/kept/` is pruned oldest-first under its cap, anything older than seven days goes, and the
newest directory is never dropped.

A call that is **killed** leaves its directory for the *next* engine start: a `SIGKILL` runs no cleanup,
so the cleaner is the next engine process, and it reads the dead call's own `run.json`. What it does at
that start is a rule, not a deadline. It **kills the recorded checker group at once**, so nothing of a
dead call keeps writing; and it **deletes the directory at once when no refusal names it** — a crash
files no refusal, so *kill a run, its temp is gone* holds at the next start. A directory whose refusal
names it (a run closed by a quota crossing) is the exception: it is kept until its deadline, because the
refusal cites that path and the directory is the evidence. The ledger entry
(`runs/<pid>-<id>.json`) is the record that always waits: it stands until the deadline in both cases, so
the reservation still counts against the pool while an orphaned writer might still be out there.

Until that start, the dead call is not merely lingering — it is **unbounded**. A checker without the
launcher can outlive its engine, and a `SIGKILL` leaves no supervisor and no sampler, so nothing enforces
the run's quota and the directory grows without limit: measured against a 1 MiB allowance, 2 MiB at the
kill and 27 MiB 0.6 seconds later. `DEADLINE_S` (4,500 seconds, 75 minutes) is the window a *kept*
directory waits for; it is not a bound on a crashed one's growth.

The bounds, and the knob that sets each:

| knob | default | what it bounds |
|---|---|---|
| `DX_RUN_TMP_MB` | 1024 | one run directory, in MiB |
| `DX_RUN_TMP_ENTRIES` | 200000 | one run directory, in entries |
| `DX_RUN_TMP_TICK` | 5 | how often the sampler measures, in seconds |
| `DX_TMP_RATE_MBPS` | 500 | the write rate the overshoot allowance assumes |
| `DX_POOL_SLOTS` | 6 | concurrent run directories on the machine |
| `DX_KEPT_MB` | 4096 | `tmp/kept/` |
| `DX_HOST_RESERVE_MB` | 10240 | free space a launch may not eat into |
| `DX_TMP_POOL_GB` | 10 | the pool's steady-state occupancy |
| `DX_POOL_WAIT` | 60 | how long an admission waits before refusing, in seconds |
| `DX_HOME` | `~/.cache/deixon` | the root of all of it |

Three relations hold between those numbers, and a start that breaks one is refused with the
numbers named: `DX_KEPT_MB` must be at least `DX_RUN_TMP_MB + DX_RUN_TMP_TICK ×
DX_TMP_RATE_MBPS` (one kept directory has to fit under the cap that governs it);
`DX_POOL_SLOTS × DX_RUN_TMP_MB + DX_KEPT_MB` must not exceed `DX_TMP_POOL_GB × 1024` (the cap
has to be the cap it claims); and every knob above must be positive **except `DX_POOL_WAIT`, which may
be 0** — an admission that refuses at once instead of waiting. A launch is admitted only when
the volume can absorb what the admitted runs may *still* write, plus the launching run's whole
headroom, plus `kept/`'s remaining headroom, plus the host reserve — so a busy volume refuses a
launch rather than filling the disk, and names the numbers it compared.

What "bounded" means here, exactly, and what it does not bound. **Mid-flight on macOS and Linux**,
where a crossing kills the checker's whole process group. **At each launch on Windows**, where there is
no process group and a grandchild can outlive the kill. **Not over a checker orphaned by an engine
`SIGKILL`, until the next engine start**: the sampler died with its engine, so the per-run quota has
nothing enforcing it in that window, and the stop is the next start's group kill and delete above (that
is what the crash paragraph's magnitude is about — it is not bounded by a number). And the engine bounds
the environment it hands a child, not what the child does with it: a program that overrides
`TMPDIR`/`TMP`/`TEMP`/`GOTMPDIR` for its own children is outside this bound.

## Shared across repositories

Contracts shared between repositories live in a registry folder outside any repo
(see [sharing-between-repositories.md](sharing-between-repositories.md)). With no
registry configured, everything behaves exactly as above.

## Appendix: configuration reference

Defaults are the engine's (`survey/policy.py`, `deploy/answers.py`); absent = default.
A `first_look` value weaker than the default counts only with the person's yes —
otherwise the default is used and the report says so; never narrow the scan by hand.

| key | default | effect |
|---|---|---|
| `first_look.depth_slices` / `checker_seconds` | 3 / 600 | depth-check allowance; total checker seconds for layer 3 |
| `first_look.depth_threshold` | 1.5 | at/above: chosen, skipped with a reason, or screened-falsified; below needs a reason |
| `first_look.screen_slices` | 50 | screened before depth; default 50 scales (top 10% per track, floor 50), an explicit non-50 number is literal, `all` reads every proposal, 0 disables |
| `first_look.structural_depth_slices` / `structural_screen_slices` | 2 / `all` | structural track's own depth budget; `all` screens at most 25 |
| `first_look.depth_fraction` / `depth_max` / `reserved_severity_slot` | absent, which in a full read means point-one-five / thirty / true | full read only: depth budget `max(depth_slices, ceil(f × survivors))`, its cap, and one slot for the most severe survivor; absent = off / no cap / off |
| `sweep.every_days` / `sweep.modules_per_sweep` | 14 / 2 | a module unexamined this long is due; this many modules per sweep |
| `golden.max_behind_commits` / `golden.max_behind_days` | absent (no horizon) | past either, a review's golden block claims nothing about the approved golden; re-approve at the landed tip |
| `judge.enabled` / `backends` / `provider`+`model` / `budget_tokens` | false / `[hand-back]` / absent / absent | direct-model choice, written from your answer; provider and model come as a pair or neither; absent cap = engine default |
| `judge.allow_uncalibrated` / `uncalibrated_requires_consensus` | false / true | a tabled judgment + untested model may answer only flagged, and only with corroborating runs when consensus is on |
| `registry` / `evidence.*` | none / static-only | shared-contracts folder (see sharing guide); evidence is retired — static-only, a policy recording another choice is ignored |

`answers.yaml` (frozen at run start; without `decided_by.client` it is refused): `deployment` names the conditions verdicts are read under (`confirm: true` confirms once no dimension is unknown); `evidence`/`judge` mirror `policy.yaml`'s minus `decided_by` (judge backends default to all three when absent); `sharing`/`usage`/`start_method`/`process_target`/`process_lock`/`loop` answer deployment questions per class, object, or function (`usage` also: `close_concurrent`, who runs the loop); `options` sets non-default values — `_unlisted: default` evaluates unlisted guards at their code default; `progress`/`failure`: what must return, which failures must be survived; `scope` — `unused` drops a module's proposals/confirmations, most specific wins; `scenarios.accepted`: 12-hex digests accepted headlessly, each with the person's quoted words as `{digest, quote}` (a bare digest accepts but holds done with `transcription-unquoted`; listed in the done report); `questions`: answers `ask_user` by id; `reentrant`: per resource `refuse` / `serialize` / `independent-resources`, never defaulted — unanswered stays open.

| name | preset | purpose |
|---|---|---|
| `DX_MEM_LIMIT_MB` / `DX_HEAVY_SLOTS` / `DX_JAVA_HEAP_MB` | 4096 / 2 / 4096 | memory ceiling (`0` disables the first, passes no `-Xmx` for the third); machine-wide heavy extract slots (`0` disables) |
| `DEIXON_JAVA` / `JAVA_HOME`, `DEIXON_GO` | unset | JDK and Go binaries to use (else install locations / `PATH`); validated before use |
| `DX_GO_EXTRACT`, `DX_JAVA_EXTRACT_JAR`, `DX_JAVA_REPLAY_JAR`, `APALACHE_MC` | unset | extractor/replay jars and the Apalache binary to use instead of the built/downloaded ones; a named `APALACHE_MC` that is not executable refuses |
| `DX_JAVA_CACHE` / `DX_GO_CACHE` / `DX_NODE_CACHE` / `DX_LEAN_CACHE` | on | per-language extractor caches; `=0` disables that cache |
| `DX_STDIO_EOF_GRACE_S` | 0.5 | seconds the stdio loop gets to return by itself after stdin EOF before the process leaves anyway |
| `DEIXON_HOME`, `XDG_CACHE_HOME` | unset | `DEIXON_HOME` is the `DX_HOME` alias fallback; else the root is `$XDG_CACHE_HOME/deixon`, else `~/.cache/deixon` |
| `DEIXON_CHECKER_REGISTRY` | `<home>/checkers` | where fetched checkers are registered/found |
| `DEIXON_PYTHON`, `DEIXON_TOUCHED=0` | unset | interpreter baked into an installed hook; `=0` turns the hook's touched-slice section off (it proposes on the whole package instead) |
| `DEIXON_VERIFIER`, `DEIXON_RELEASE_RECEIPT`, `DEIXON_RECEIPT_COMMAND`, `DEIXON_RELEASE_WHEEL[_SHA256]`, `DEIXON_EVALS_REPO` | unset | release-receipt family for hook install: with no verifier configured install is refused; the receipt defaults beside the verifier (or under `DEIXON_EVALS_REPO`) |

Run-pool knobs are tabled under [Scratch: the run pool](#scratch-the-run-pool-not-in-your-tree);
`DX_TOOLS_DIR`, `DX_PROGRESS`, `DX_LEAN_EXTRACT`, `DEIXON_JUDGE_*`, `DEIXON_READER_COMMAND`,
`DEIXON_DRIVER_*`, `DEIXON_REGISTRY`, `DEIXON_GUARD`/`DEIXON_REVIEW`, `GH_TOKEN` are
documented where they bite (getting-started, field guide, lean audit, bot teams, sharing, use-cases).
