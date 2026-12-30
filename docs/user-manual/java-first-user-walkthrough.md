# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Walkthrough: a first-time user, a Java project, seven journeys

*Level L2 · Audience: first-time from-code users (Java) · Time: ~1 hour · Prereqs: [getting-started.md](getting-started.md) · Next: [java-external-state-failure-model-run.md](java-external-state-failure-model-run.md)*

This walkthrough follows one person using deixon for the first time, on a small hypothetical Java project called
`tix`. Every tool result quoted below is real. `tools/dev/walkthrough/tix.py` records the run: it builds the project
commit by commit and calls each MCP tool in-process. Run it yourself:

```bash
python3 tools/dev/walkthrough/tix.py /tmp/deixon-walkthrough-mine
```

**The run quoted here** is the script's output: the summary in `summary.json` with the lines quoted below, each
tool's full result under `out/`, the `tix/` git repository, and the `trees/` each review compares.
- **Commit hashes:** they differ in every run, because they carry the commit time. The results do not.

**Static only.** Nothing in `tix` is compiled, built or run, here or in any journey. deixon reads the source and
runs only the model checkers (TLC, Alloy) on the specs.

**In short:**

| journey | what deixon did | evidence reached |
|---|---|---|
| 3. first check | proposed the race; TLC found the double booking; confirmed against the code | **statically confirmed**, filed as a bug |
| 4. temporal fix | the new lock refutes the old counterexample; the review flags the spec drift | the pair classes **fixed** |
| 5. structural fix | the agent asked for the class's Alloy skeleton; Alloy showed the counterexample; the review re-checked the model | model-level (an Alloy result is not confirmed against code) |
| 6. feature, new temporal bug | the review flags the two races the feature creates in unchanged code; the lazy check takes them | **introduced**, statically confirmed |
| 7. feature, new structural bug | flagged at review (structural proposal, and `reparent`'s stated precondition); the lazy check's Alloy models class it **introduced** | model-level |

## The project

`tix` books seats. Version 0.1 (commit `087ff31`) has six classes in `com.example.tix`. The full sources are in
`tools/dev/walkthrough/java/` (`*.v1.java`).

- **`BookingService`** (public). `book(seat, customer)` submits a task to an 8-thread pool
  (`Executors.newFixedThreadPool(8)`). The task calls `SeatMap.reserve`, then hands an audit line to a one-thread
  executor (`Executors.newSingleThreadExecutor()`), which calls `AuditLog.append`.
- **`SeatMap`**: a `HashMap` from seat to customer.

  ```java
  boolean reserve(String seat, String customer) {
      if (holder.containsKey(seat)) {
          return false;
      }
      holder.put(seat, customer);
      return true;
  }
  ```

- **`AuditLog`**: an `ArrayList` of entries and an `int count`. `append` adds an entry and does `count = count + 1`.
  At 0.1 only the audit thread calls it, which is safe.
- **`Venue`** (public, every method `synchronized`). Two maps describe one layout: `sectionOf` (seat to section) and
  `seatsIn` (section to seats). `moveSeat(seat, toSection)` adds the seat to the new section and repoints
  `sectionOf`.
- **`TierTree`** (public, every method `synchronized`): price tiers under `"base"`, kept as `parentOf`. Its
  `reparent(tier, parent)` says "the new parent must not be the tier itself or below it", but does not check it.
- **`Promotions`**: `end(tier)` calls `reparent(tier, "base")`, which always meets that rule.

Two bugs are in 0.1 on purpose:
- **temporal:** two pool threads can both pass `reserve`'s check for one seat, and both customers are told they have
  it;
- **structural:** `moveSeat` never removes the seat from its old section, so a moved seat is in two sections.

## Journey 1: install deixon

deixon is this repository's engine, run as an MCP server; this walkthrough uses its code mode.

1. **Prerequisites.** Python 3.12 or later, with `mcp>=2`, `pydantic>=2` and `pyyaml>=6`. Java 17 or later on `PATH`,
   for TLC, Alloy and the Java extractor.
2. **The engine.** Install the 0.8.0 release wheel into a virtualenv: `gh release download v0.8.0 -R
   deixon-dev/deixon -p "*.whl"`, then `pip install ./deixon_engine-*-py3-none-any.whl` (or from
   a checkout with `pip install /path/to/deixon`; `pip install deixon-engine` follows the package index, which
   lags the release). TLC and Alloy are not bundled: they
   download on first use, hash-verified, into `~/.cache/deixon`.
3. **Register the server** in your project, in `tix/.mcp.json`:

   ```json
   {"mcpServers": {"deixon": {
       "command": "python3", "args": ["-m", "deixon_engine.mcp"],
       "env": {"PYTHONPATH": "<deixon checkout>/src"}}}}
   ```

   With an installed wheel, leave out `env`.
4. **Open a Claude Code session in `tix`** and approve the `deixon` server when asked. The server loads the engine
   once, when the session starts.
5. **Give the agent the skills.** They ship inside the installed package, under
   `deixon_engine/skills/` (in a checkout: `src/deixon_engine/skills/`), and the
   server hands them to the agent itself:
   - `first-look.md`: the first check;
   - `model-slice.md`: turning a skeleton into a spec, TLA+ or Alloy;
   - `review-diff.md`: reviewing a change;
   - `alloy-authoring.md`: writing an Alloy model.

   Only if your client hides resources and prompts, find them with `python -c "import deixon_engine, os; print(os.path.join(os.path.dirname(deixon_engine.__file__), 'skills'))"`,
   then point the agent at them, for example: "follow <that dir>/first-look.md".

**Check it.** The `prerequisites` tool returned `{"ok": true, "problems": []}`.

## Journey 2: configure

Configuration is not a separate file you write. The first check asks for what it needs. Optional files under
`tix/.deixon/` change the defaults:
- **`policy.yaml`**, the budget:
  - `first_look.depth_slices`: the number of slices modelled in depth (default 3);
  - `first_look.screen_slices` (default 50);
  - `first_look.checker_seconds` (default 600).
- **`answers.yaml`**: answers to the questions below, kept with the code.

**The deployment questions.** `propose_deployment_model(root, "tix")` found no deployment files, and asked two
questions under the profile `library`:
- "Which JVM runs this code? …"
- "Is this a library? Which applications use it, and how do they call it: from several threads at once, from an async
  event loop, or from one thread only?"

The tool asks these by MCP elicitation: a form only you can answer, never the agent. As surveyed
November 2026, these forms show in the clients whose docs state elicitation support — Claude Code,
ChatGPT, Cursor, and VS Code / GitHub Copilot (see the [client survey](client-support.md)).
In this run nobody answered, so
every later verdict says the library model is unconfirmed, and the checks use `profile="library"`.

## Journey 3: the first check

The agent follows `first-look.md`.

**The census.** `census_report` counted one package, 6 code files, 7 lock sites (the `synchronized` methods), 2 workers
(the two pool starts), 1 check-then-act (`AuditLog.count`), 3 execution contexts and 1 race candidate. It also says
what Java cannot count: "Java: no detector for SQL writes, state machines, retries, timeouts, consumers or in-process
state; those counts are 0 by absence, not measured". `reserve`'s check-then-put is a container operation, which
the census's check-then-act rule does not count. The proposer finds it.

**The proposals.** `propose_slices(root, limit=null)` returned one race proposal and two structural ones:

| id | track | state | written by |
|---|---|---|---|
| `sl-48e0f05a58` | scored #1 | `SeatMap.holder` | `SeatMap.reserve` |
| `sl-140e3a185f` | structural #1 | `TierTree.parentOf`, `TierTree.tiers` | `TierTree.addTier`, `TierTree.reparent` |
| `sl-11ec472d87` | structural #2 | `Venue.seatsIn`, `Venue.sectionOf` | `Venue.addSeat`, `Venue.moveSeat` |

The race proposal's property is "mutual exclusion". There is no race proposal for `AuditLog`, since one thread writes
it — right for races. The structural track proposes what the race track cannot see: `TierTree` (a parent link with a
stated tree invariant) and `Venue` (two maps written together, with a stated one-section invariant).

**Choose and screen.** `choose_slices` needs a screen verdict, with a reason, for every proposal in scope — all three.
The agent screens the race a survivor ("reserve checks containsKey then puts on a plain HashMap, and
BookingService.book runs it on an 8-thread pool: two requests for one seat can both see it free") and chooses it for
depth now. The two structural slices are survivors too, deferred with reasons: each is modelled in its own journey
(`Venue` in journey 5, `TierTree` in journey 7), not in this check.

**The skeleton.** `generate_skeleton(root, "com.example.tix", slice="sl-48e0f05a58", write=True)` wrote
`.deixon/SeatMapHolder.tla`, with coverage `covered`. It holds:
- a variable `holder`, tagged `@code com.example.tix.SeatMap.holder`;
- one `FALSE` placeholder action each for `reserve` and `holderOf`.

**The agent refines it** (`model-slice.md`):
- two threads;
- `Check(t)` at the `containsKey` line and `Put(t)` at the `put` line, each with an `@at` tag naming its line;
- ghost variables for what each thread saw and who was told yes;
- the property `OneHolder == Cardinality(granted) <= 1`: a seat is granted to at most one customer.

The result is `tools/dev/walkthrough/specs/SeatMapHolder.bug.tla`.

**Check.** `module_check(..., "SeatMapHolder", "SeatMapHolder.cfg", profile="library")` reports **violated**,
`OneHolder`, in five states:

```text
1. start: holder = 0, sawFree = <<FALSE, FALSE>>, granted = {}
2. Check(1) [code: com.example.tix.SeatMap.reserve]: sawFree -> <<TRUE, FALSE>>
3. Check(2) [code: com.example.tix.SeatMap.reserve]: sawFree -> <<TRUE, TRUE>>
4. Put(1) [code: com.example.tix.SeatMap.reserve]: holder: 0 -> 1; granted: {} -> {1}
5. Put(2) [code: com.example.tix.SeatMap.reserve]: holder: 1 -> 2; granted: {1} -> {1, 2}
```

**Confirm against the code.** `confirm_counterexample` checks each step of the trace against the source, without
running it.
- **Writes:** `holder` is written at `SeatMap.reserve:15`.
- **Locks:** no lock is held at both steps.
- **Contexts:** "run only in pool:…BookingService.book$lambda@15:28: an executor of 8 workers: two of its tasks run
  at once when BookingService.book is called again, from the user's threads, while one runs".

The verdict is **confirmed**, at the evidence level "statically confirmed" (`8a28dd016aaf`). The context condition
goes under `depends_on`: it holds when `book` is called again while a task runs, which is what a booking service is
for.

**Report.** `report_finding(..., status="bug", catalogue="mutual-exclusion", confirmation_id=...)` recorded "Two
bookings can both get one seat" as a **bug**, evidence "statically confirmed". The agent commits the specs and the
records (`607b03a`).

## Journey 4: fix the temporal bug

**The fix** (`c5b3ef7`): `reserve` and `holderOf` become `synchronized`.

**Review.** `review_diff(base, head, "tix", profile="library")`, where base and head are the trees before and after
the fix (the call also takes `store`, the golden store to judge the change against; without one it reads the
repository's registered pointer, and its `golden` block says what it claims), reports:
- **touched:** `SeatMap.reserve`, `SeatMap.holderOf`;
- **drift:** "com.example.tix.SeatMap.reserve changed, but .deixon/SeatMapHolder.tla did not". The spec still
  models the old code, so its re-check at head is still `violated`;
- **touched proposals:** none ("0 of 2 proposal(s) on the head tree involve a touched symbol"). With the lock,
  the race candidate is gone; the two structural proposals are untouched.

**Is the old counterexample gone?** `confirm_on_both` confirms the same spec on both trees:
- **head: refuted.** "step 0 (1 Check)'s thread is parked at src/main/java/com/example/tix/SeatMap.java:15 holding
  monitor:com.example.tix.SeatMap, which step 1 (2 Check) holds at …:12: the interrupting step would block (lock
  identity by name)";
- **base: confirmed;**
- **class: fixed.**

**The spec follows the fix** (`db20338`). The agent adds the monitor as a variable, tagged
`@code monitor:com.example.tix.SeatMap`. It is taken at the check and released after the put
(`specs/SeatMapHolder.fixed.tla`). `module_check` gives **clean**, and `OneHolder` is shown able to fail: dropping
`Put`'s guard breaks it. A clean result from a property that could not fail would say nothing.

## Journey 5: fix the structural bug

**The first check already proposed it.** The structural slice `sl-11ec472d87` names `Venue`'s two maps, written
together, with the class's stated one-section invariant — deferred in journey 3, taken up now. The agent asks for the
class's Alloy skeleton and refines it on its own reading of the code.

**The skeleton.** `generate_alloy_skeleton(root, "com.example.tix.Venue", "consistency-coherence")` gives:
- a `State` with `sectionOf: Elem -> lone Elem` and `seatsIn: Elem -> lone Elem`, plus a note: name the key and
  value sigs, and use `Elem -> set Elem` for a map of collections (as `seatsIn` is);
- one `Op_` predicate per public method (`addSeat`, `moveSeat`, `sectionOf`, `seatsInSection`), with frame
  conditions;
- a trace fact citing those operations (`-- @code com.example.tix.Venue.addSeat …`);
- a `NoDangling` assert with its claim slot.

**The agent refines it** (`specs/VenueStruct.bug.als`):
- sigs `Seat` and `Section`, with `sectionOf: Seat -> lone Section` and `seatsIn: Section -> set Seat`;
- `Op_addSeat` (the seat must be new, as its comment says) and `Op_moveSeat`, written as the code does them;
- the claim "every seat is in exactly one section's seat set, and sectionOf names that section", which is
  `all s: State | s.seatsIn = ~(s.sectionOf)`.

**Check.** `alloy_check(model, mode="code")` reports **violated**, `NoDangling`, and returns the counterexample:

```text
order: State$0 < State$1 < State$2 < State$3
State$0: sectionOf = {}; seatsIn = {}
State$1: sectionOf = {Seat$0->Section$1}; seatsIn = {Section$1->Seat$0}
State$2: sectionOf = {Seat$0->Section$1}; seatsIn = {Section$1->Seat$0}
State$3: sectionOf = {Seat$0->Section$0}; seatsIn = {Section$0->Seat$0, Section$1->Seat$0}
Seat = {Seat$0}; Section = {Section$0, Section$1}
```

The seat is moved to `Section$0` and stays in `Section$1`.

**Report.** "A moved seat stays in its old section" is a `model-level finding`, catalogue `consistency-coherence`. An
Alloy result is not confirmed against the code, so it stays model-level (`7cd964e`). Today's engine would confirm
this step with `confirm_alloy_instance` instead of leaving it model-level.

**The fix** (`3cc6547`). `moveSeat` first removes the seat from its current section. The model's `Op_moveSeat`
follows, and `alloy_check` gives **clean**, with `NoDangling` shown able to fail ("drop fact Trace").

**Review of the fix**:
- the review flags the `Venue` structural proposal ("1 of 2 proposal(s) on the head tree involve a touched symbol",
  "writes its state", touched by `moveSeat`);
- it re-checks `VenueStruct.als` with `SeatMapHolder.tla`: violated at base, clean at head;
- the model's diff is "changed pred Op_moveSeat";
- `restores` lists `NoDangling`;
- there is no drift, because the model changed with the code.

## Journey 6: a feature that adds a temporal bug to existing code

**The feature** (`414f051`) adds one file and changes no existing one (diffstat paraphrased):

```text
src/main/java/com/example/tix/RefundService.java | 19 +++++++++++++++++++
 a single file changed, 19 insertions(+)
```

`RefundService` runs refunds on its own pool, `Executors.newFixedThreadPool(4)`, and records each refund in the
booking service's audit log: `refunds.submit(() -> audit.append(…))`. Now the unchanged `AuditLog.append` runs on
the audit thread and on the refund pool at once. `count = count + 1` can lose an update, and two `ArrayList.add`
calls can corrupt the list.

**Before and after.** `propose_slices` on the tree before the feature finds only the two structural proposals
(`TierTree`, `Venue`). On the tree after it, it finds two new scored ones, both on the old, unchanged code:

| id | track | state | written by |
|---|---|---|---|
| `sl-99aaa749c7` | scored #1 | `AuditLog.count` | `AuditLog.append` |
| `sl-d9a5e59d73` | scored #2 | `AuditLog.entries` | `AuditLog.append` |

**The review flags them.** `review_diff`'s touched proposals: "0 of 4 proposal(s) on the head tree involve a
touched symbol; 2 new with this change". Both are listed with `how` "new with this change: no proposal before it
covers its state". The feature touched none of `append`'s lines, so only the "new with this change" rule sees them.

**The lazy check takes them** (`review-diff.md` runs it by default). `lazy_check` wrote the skeletons `AuditLogCount`
and `AuditLogEntries`, one for each new proposal.

**The agent refines `AuditLogCount`** (`specs/AuditLogCount.tla`):
- two threads, a load at the `entries.add` line and a store at `count = count + 1`;
- the property `NoLostCount`: once both appends return, `count` is 2.

`confirm_on_both` then gives:
- **head: confirmed** (`180a24da2a67`, statically confirmed): "step 0 (1 Load) can run in
  pool:…BookingService.book$lambda@15:28$lambda@17:29 while step 1 (2 Load) runs in
  pool:…RefundService.refund$lambda@17:31", with no lock held at both;
- **base: refuted:** both steps "run only in pool:…book$lambda@15:28$lambda@17:29, which is one thread: it cannot
  interrupt itself";
- **class: introduced.** The feature brought the race into code it did not touch.

The confirmation names its condition: the two contexts "act on one shared object: the facts pair contexts by class,
not by instance". Here they do, since `RefundService` takes the booking service's own log.

**The control.** The same spec with the race removed (`specs/AuditLogCountControl.tla`: no load while another thread
is between its load and store) is **clean**. So the violation needs the interleaving.

**The fix** (`e526499`): `append` and `count` become `synchronized`.

## Journey 7: a feature that adds a structural bug to existing code

**The feature** (`eed1630`) adds one file and changes no existing one (diffstat paraphrased):

```text
src/main/java/com/example/tix/TierImporter.java | 23 +++++++++++++++++++++++
 a single file changed, 23 insertions(+)
```

`TierImporter.apply(lines)` applies a pricing team's "tier,newParent" moves through the existing
`TierTree.reparent`. `reparent` checks only that both tiers exist, and the importer checks nothing. So one line can
put a tier under itself, or under one of its own children. `rootOf` then loops forever. No model or slice of
`TierTree` existed before.

**What deixon reports** (on this journey's trees):
- **`propose_slices`, before and after:** a structural proposal for `TierTree` (`sl-140e3a185f`).
  - Rules: parent link (`parentOf` maps a tier to a tier, and `tiers` is the set of tiers), co-write (`addTier`
    writes both fields), and its doc's invariant, "Price tiers form a tree under "base"…".
  - Pattern `hierarchy-containment`. Partial writer: `reparent`, which writes `parentOf` only. Outside caller:
    `Promotions.end`.
- **`review_diff`:** "1 of 2 proposal(s) on the head tree involve a touched symbol":
  - the proposal is flagged, touched by `TierImporter.apply`, now a second outside caller of `reparent`;
  - `precondition_calls` lists the new call `TierImporter.apply` → `TierTree.reparent`, with its doc's sentence "The
    new parent must not be the tier itself or below it." (kind `argument`).
- **`lazy_check`:** the slice is structural, so it writes `TierTreeStruct.als`, the Alloy skeleton of `TierTree`
  under `hierarchy-containment`, on both trees.

**The agent's part.** The agent turns the skeletons into each tree's model. The claim is the doc's invariant,
"following parents from any tier reaches base", `all s: State, t: s.tiers | t not in t.^(s.parentOf)`.
- **The base model** (`specs/TierTreeStruct.base.als`) has `addTier` and `Promotions.end`'s move as the only ways in.
- **The head model** (`specs/TierTreeStruct.head.als`) adds the importer's move, cited `@code
  com.example.tix.TierImporter.apply`. That move keeps only what `reparent` checks: both tiers exist.

`alloy_on_both(base_root, head_root, base_model, head_model, "sl-140e3a185f")` then gives:
- base **holds**, head **violated** (`ProperTree`), class **introduced**;
- a counterexample whose last state is `parentOf = {Tier$0->Tier$0}`: a tier made its own parent;
- a record in the lazy log, so the next `review_diff` shows the proposal as `lazy-checked: introduced`.

The finding is **model-level**. Under the static-only rulings a structural finding is never reproduced on code. The
fix is in the caller, or in `reparent`: refuse a parent that is the tier or below it.

## What the journeys show

Each journey exercises one part of the tool, on purpose:

- **Journey 1:** the checkers and the Java extractor ship inside the package; the skills ship beside them.
- **Journey 3:** the Java census counts what Java can count and names what it cannot; a race between two workers of
  one pool confirms with its condition under `depends_on`.
- **Journey 4:** a Java `synchronized` monitor has its spec tag (`@code monitor:<Class>`, `<Class>.class`, or a lock
  field); the same spec confirmed on both trees classes the pair `fixed`.
- **Journeys 5 and 7:** `generate_alloy_skeleton` writes maps as functions with a cited trace; `alloy_check` returns
  the counterexample one line per state; `review_diff` re-checks models on both sides with `restores` and `breaks`;
  the structural track proposes the classes, the lazy check takes structural proposals, and `alloy_on_both` classes
  the pair.
- **Journey 6:** a feature that adds an execution context to unchanged code is flagged through "new with this change"
  proposals, which the lazy check takes.
- **Journey 7:** a new call into a method whose doc states a precondition is listed under `precondition_calls`; a
  model the change leaves incomplete is named under `stale_models`.
