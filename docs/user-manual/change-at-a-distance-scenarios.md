# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Scenarios: bugs a change brings into code it did not touch

*Level L2 (deep) · Audience: users reviewing changes · Time: 1 hour+ · Prereqs: [java-external-state-failure-model-run.md](java-external-state-failure-model-run.md) · Next: the [blog series](https://deixon-dev.github.io/deixon-blog/) for deeper worked runs*

A fix or a feature can look correct in its own diff and still break code somewhere else. A new thread pool reaches an
old method that assumed one thread. A new write path skips the method that kept two maps in step. A lock added to fix
one race closes a cycle with a lock taken three modules away. This guide walks through eleven such scenarios on small
Java projects. For each one it shows:
- what deixon flags when you review the change;
- what you, or your agent, model;
- what the checkers and the static confirmation conclude.

It also says plainly where deixon does not help.

**Every result here is from a real run.** `tools/dev/scenarios/run.py` builds each scenario's two trees and calls
deixon's MCP tools in-process. The scenarios themselves are in `tools/dev/scenarios/<id>/` (base code, the change,
the agent's specs). Run them yourself:

```bash
python3 tools/dev/scenarios/run.py /tmp/deixon-scenarios-mine
```

Each scenario's `summary.json` and every tool's full result under `out/` land in that directory. Static only:
nothing in a scenario is compiled or run.

Read the Java walkthrough (`java-first-user-walkthrough.md`) first. It covers installing and configuring deixon
and the tools used below.

## Why these bugs, and why they slip through

The scenarios come from published studies and post-mortems:
- **Fixes often go wrong.** Yin et al. ("How Do Fixes Become Bugs?", ESEC/FSE 2011) found that 14.8% to 24.4% of
  sampled post-release fixes in four operating systems were themselves incorrect. Concurrency fixes were the worst, at
  39%. Many incorrect fixes came from developers who had never touched the affected files.
- **Concurrency fixes introduce concurrency bugs.** Lu et al. ("Learning from Mistakes", ASPLOS 2008) report that 17
  of 57 Mozilla concurrency bugs had a buggy patch before the right one. 5 of those patches introduced new concurrency
  bugs. Most deadlocks were fixed by giving up a lock, which the authors flag as a source of new atomicity bugs. Almost
  all of their bugs need only two threads, so a change that adds a second thread is usually enough to expose one.
- **Bugs sit where separately written parts meet.** In TaxDC (ASPLOS 2016), most distributed concurrency bugs involve
  several protocols. In Sieve (OSDI 2022), many Kubernetes controller bugs come from acting on a stale view of state
  that some other part maintains.
- **Structural invariants have no single home.** Data constraints in web applications drift across layers and versions
  (Yang et al., ICSE 2020). Integrity enforced only in application code is bypassed by any path that does not go
  through it (Bailis et al., "Feral Concurrency Control", SIGMOD 2015).
- **Incidents follow the same shapes:**
  - a permission change doubled a metadata query's rows past a limit in another service (Cloudflare, Nov 2025);
  - a key-rotation job removed a key that live tokens still used (Azure AD, Mar 2021);
  - a race fix that added a lock deadlocked with memory reclaim and CPU hotplug, and was reverted (Linux zswap,
    2025);
  - a delayed worker's check-then-write applied a stale plan (AWS DynamoDB name system, October twenty twenty-five).

What these have in common: **the code that breaks is not in the diff**, so review of the diff cannot see it.
deixon's part is to point at that code, to check a model of it, and to confirm a counterexample against the real
source.

## What deixon does with a change

Reviewing a change, `review_diff(base, head, service, store)` and the lazy check (`src/deixon_engine/skills/review-diff.md`) do the following:

1. **Touched proposals.** The slice proposals of the head tree that the change reaches. Each says how:
   - **"writes its state":** a changed function writes the slice's state;
   - **"new with this change":** the slice exists only after the change, its state covered by no proposal before it.
     This is how a new thread pool reaching old code shows up;
   - **"in its functions":** a changed function is one of the slice's functions.
2. **The lazy check.** By default it writes a skeleton for the first three unscreened touched proposals, for you to
   refine into a property. Then `confirm_on_both` classes the pair of verdicts:
   - **introduced:** confirmed after the change, not before;
   - **fixed:** confirmed before, not after;
   - **existing:** confirmed on both sides;
   - **neither**, or **open:** a side is uncertain.
3. **Your specs and models.** Every spec and Alloy model in the bundle is re-checked on both sides. Anything violated
   before and clean after is listed under `restores`; clean before and violated after, under `breaks`. Beside that,
   each paired TLA+ spec whose base and head checks are both modelled gets a behaviour comparison
   (`equivalence`): whether every head trace stays within the base trace set. A clean result reads
   "behaviour-preserving within bounds" — with the bounds (the cfg constants) named, never as unqualified
   equivalence. A diverging trace confirmed against both versions' code is reported as an introduced
   break; one that cannot be confirmed on either side stays model-level, and a pair whose specs do not
   share the identity mapping is named as omitted rather than passed or failed.
4. **Drift and unmodelled change:**
   - **drift:** code changed under a spec that did not change;
   - **unmodelled:** changed code that no spec cites.

   Each unmodelled entry names its symbol, module and kind, whether it post-dates the base,
   any proposal (with its status), and a reason (such as `fold-in-failed`, `post-date`, or
   `never-proposed`).

   **Read "unmodelled" as a prompt, not noise.** In the two scenarios the review does not flag at all
   (S2, S4), it is the first line that points at the problem — beside `stale_models`, which names the
   model the new path leaves incomplete.

## The scenarios at a glance

| id | mechanism (research) | flagged at review | your part | result |
|---|---|---|---|---|
| T1 | a new caller from a new thread reaches lazy init | **yes**, 2 new proposals; the lazy check takes them | refine the skeleton | **introduced**, statically confirmed |
| T2 | a lock narrowed to fix a deadlock splits a check from its act (Lu 2008) | **yes**, a split-critical-section pattern proposal on `balance`, touched by `withdraw`; the lazy check takes it | refine the skeleton; each side keeps its own `@at` lines | **introduced** |
| T3 | a lock added for a race fix closes a lock-order cycle (zswap) | **yes**, a lock-order-cycle pattern proposal naming both orders; the lazy check takes it | refine the skeleton into the two orders | **deadlock confirmed**, with the sharing condition |
| T4 | redundant workers let an older plan overwrite a newer one (DynamoDB DNS) | **yes**, 1 new proposal | refine the skeleton | **introduced** |
| T5 | a new reload closes the connection a worker holds (lifetime shortened) | **yes**, 2 new proposals; the lazy check takes the race one | refine the skeleton | head confirmed; class **open** (see why) |
| T6 | a per-call object promoted to shared | a structural proposal, touched — but the race is on both sides | read the "one shared object" condition | **existing**: a limit, explained below |
| S1 | a new import path bypasses the method that keeps the total | yes, as a race on `items` | add the new path to the class's model | the model **breaks** |
| S2 | a rotation job deletes a key tokens still use (Azure AD) | no ("0 of 0"); "unmodelled: run" and `stale_models` | the same | **breaks**: a dangling key |
| S3 | a rename updates the user but not the by-name index | yes, a structural proposal on the two maps, touched by `rename` | the same | **breaks**: a stale index |
| S4 | a new enum state falls into a switch's `default` | no ("0 of 1": one proposal, untouched); "unmodelled: refund" and `stale_models` | the same | **breaks**: a refunded order ships |
| S5 | a new revoke path does not invalidate the cache | yes, a structural proposal on grants + cache, touched by `revoke` | the same | **breaks**: a revoked permission still allowed |

## Temporal scenarios

Each scenario is a small project, `base/`, and one change, `head/`. The agent's specs are in `specs/`. "Statically
confirmed" means `confirm_counterexample` checked every step of TLC's trace against the source: which threads and
pools reach each step, which locks are held, and what each step writes. The code is never run to reach a verdict.

### T1. A new caller from a new thread reaches lazy initialisation

**The pattern.** The most common case in Lu et al.'s study needs just two threads. Code written for one thread works
until a second one arrives. The change that adds the second thread is somewhere else.

**Base** (`t1-lazy-init/base`). `Settings.get` loads its cache on first use: `if (cache == null) { cache = load(); }`.
Only the scheduler's refresh job calls it, on `Executors.newSingleThreadScheduledExecutor()`.

**The change** adds `WebHandler`, which serves requests on `Executors.newFixedThreadPool(8)` and reads the
scheduler's `Settings`. No existing file changes.

**Review.** It reports "0 of 2 proposal(s) on the head tree involve a touched symbol; 2 new with this change". The
proposals are `t1.Settings.cache` and `t1.Settings.loads`, both "new with this change". The lazy check wrote the
skeletons `SettingsCache` and `SettingsLoads`.

**The spec** (`SettingsLoad.tla`): two threads check `cache`, then load. The property is that settings load at most
once. TLC's trace: both threads see `cache = 0`, both load, `loads` reaches 2.

**`confirm_on_both`: introduced.**
- **Before:** refuted. "run only in pool:t1.Scheduler.start$lambda@12:37, which is one thread: it cannot interrupt
  itself".
- **After:** confirmed. The scheduler's job and the web pool are different contexts that can run at once.

**Lesson.** The review found this by itself, with no spec yet. The feature added an execution context, and the new
proposals are on the old code that context reaches.

### T2. A lock narrowed to fix a deadlock splits a check from its act

**The pattern.** Lu et al. found most deadlocks were fixed by giving up a lock acquisition, and that this can create an
atomicity bug. Some developers accepted that risk knowingly.

**Base.** `Ledger.withdraw` checks the balance and subtracts it inside one `synchronized (lock)` block, then calls a
listener while still holding the lock. The listener is the deadlock risk.

**The fix** releases the lock before the listener. It reads the balance in one block, checks it outside, and writes
`balance = seen - amount` in a second block. Each access is still locked.

**Review.** It reports "2 of 2 proposal(s) on the head tree involve a touched symbol". The race detector looks for
conflicting accesses with no common lock, and every access to `balance` here holds `lock` — but the pattern track
fires anyway: "Static bug pattern: split-critical-section in t2.Ledger.withdraw: t2.Ledger.balance is read under
t2.Ledger.lock at line 12 and written under t2.Ledger.lock again at line 18: the lock is released between the check
and the act". The proposal is flagged "writes its state", touched by `withdraw`, beside a structural proposal on the
same state. The review also lists **"unmodelled: t2.Ledger.withdraw (t2): no spec cites it"**, and the lazy check
wrote the skeletons `LedgerBalance` and `LedgerStruct`.

**The spec** refines the skeleton. The fix changed the modelled function itself, so each side gets its own `@at` lines
(`specs/base/LedgerWithdraw.tla`, `specs/head/LedgerWithdraw.tla`). Two withdrawals of 60 from 100; the property is
`NoLostWithdrawal == balance = 100 - 60 * paid`. TLC's trace: both read 100, both write, and the balance ends at 40
with two withdrawals paid.

**Confirmed on each side: introduced.**
- **Before:** refuted. "step 0 (1 Read)'s thread is parked at …Ledger.java:14 holding t2.Ledger.lock, which step 1
  (2 Read) holds at …:11: the interrupting step would block (lock identity by name)".
- **After:** confirmed. It carries the condition: "an executor of 8 workers: two of its tasks run at once when
  Payments.pay is called again, from the user's threads, while one runs".

**Lesson.** An atomicity bug where every access holds a lock still gets a proposal: the pattern track looks for the
split critical section. When a change rewrites a method's locking, refine the skeleton and check it on both sides;
the fix changed the modelled function itself, so each side keeps its own `@at` lines.

### T3. A lock added for a race fix closes a lock-order cycle

**The pattern.** In Linux zswap, a race fix wrapped compression in `cpus_read_lock()`, which deadlocked with memory
reclaim and CPU hotplug elsewhere. It was reverted. Lock order is a whole-program property, and the other half of the
cycle is in code the fix did not touch.

**Base.** `Cache.evict` takes `cacheLock`, then calls `Stats.recordEviction`, which takes `statsLock`.
`Stats.snapshot` takes only `statsLock`.

**The fix.** `snapshot` now also reads the cache's size, under `cacheLock`, inside `statsLock`. That is the opposite
order.

**Review.** It reports "1 of 1 proposal(s) on the head tree involve a touched symbol": a deadlock-pattern proposal on
`t3.Cache.cacheLock` — "lock-order-cycle in t3.Cache.evict: locks taken in a cycle of 2: t3.Cache.cacheLock then
t3.Stats.statsLock in t3.Cache.evict; t3.Stats.statsLock then t3.Cache.cacheLock in t3.Stats.snapshot" — flagged "in
its functions", touched by `snapshot`. The review also lists **"unmodelled: t3.Stats.snapshot (t3): no spec cites
it"**, and the lazy check wrote the skeleton `CacheCacheLock`.

**The spec** refines the skeleton (`CacheStatsDeadlock.tla`, with the lock fields tagged `@code t3.Cache.cacheLock`
and `@code t3.Stats.statsLock`). Each thread takes its outer lock, then waits for the other's. TLC reports a
**deadlock** after `evict` holds `cacheLock` and `snapshot` holds `statsLock`.

**Confirmed after the change.** The verdict carries a condition: "reached only from the user's own threads (caller
context): this needs two user threads, or processes, acting on one object (the sharing assumption)". `evict` and
`snapshot` are public, and nothing in the tree starts a thread for them. Whether two of your threads call them on one
cache at once is a question for you, so the deadlock holds on that condition.

**Lesson.** When a change adds an acquisition, the pattern track looks for the lock-order cycle it closes against the
existing orders. Refine the skeleton into the two orders and check; the sharing condition still needs your answer.

### T4. Redundant workers let an older plan overwrite a newer one

**The pattern.** In the AWS DynamoDB DNS incident (Oct 2025), several redundant workers each checked that their plan
was newer than the one applied, then wrote it. One delayed worker's check went stale, and it overwrote a newer plan.
Running more workers for availability is what made the race possible.

**Base.** `Dns.apply(generation)` does `if (generation > applied) { applied = generation; }`. `Enactor` runs it on
`Executors.newSingleThreadExecutor()`.

**The change** is one line in `Enactor`: `Executors.newFixedThreadPool(3)`, "for availability". `Dns` does not change.

**Review.** It reports "1 new with this change": `t4.Dns.applied`. The lazy check wrote `DnsApplied`.

**The spec** (`PlanApply.tla`): two workers apply plans 1 and 2. The property is that the applied generation never goes
backwards. TLC's trace: both checks pass, plan 2 is written, then plan 1 overwrites it (`applied` moves from two to one).

**`confirm_on_both`: introduced.**
- **Before:** refuted, "…which is one thread: it cannot interrupt itself".
- **After:** confirmed.

**Lesson.** Changing an executor's size changes which code can run concurrently. The proposal that appears is on code
the diff does not show.

**A note on timing.** The incident needed a long retry delay to widen the window. A static model has no clock, so any
gap between check and write is possible in it. deixon reports the race whether the window is a microsecond or a
minute.

### T5. A new reload closes the connection a worker still holds

**The pattern.** Shortening an object's lifetime ("close the old one") races with users that captured it earlier. Qin
et al. (PLDI 2020) found 22 Rust bugs fixed by adjusting lifetimes.

**Base.** `Conn.send` checks `!closed`, then sends. Nothing calls `Conn.close`.

**The change** adds `Reloader`, which closes the connection every hour on its own scheduled thread.

**Review.** It reports "0 of 3 proposal(s) on the head tree involve a touched symbol; 2 new with this change":
the race on `t5.Conn.closed`, and a structural proposal on the new `Reloader` class. The lazy check wrote `ConnClosed`
for the race one; it refuses the structural one — `Reloader` holds no container or scalar state to relate, so a
structural skeleton has nothing to say.

**The spec** (`ConnClose.tla`): a sender checks and then sends, and the reloader closes. The property is that a send
that passed the check happens on an open connection. TLC: the check passes, then the close lands before the send.

**`confirm_on_both`: open.**
- **After:** confirmed.
- **Before:** uncertain. "step 1 (r Close): its functions are reached from no execution context the facts know".

Before the change nothing calls `close()`, so the "before" side cannot be confirmed or refuted, and the class is open,
not introduced. Read it as: the race exists after the change, and the code before the change never closed the
connection at all.

### T6. A per-call object promoted to a shared field: a limit

**The pattern.** Caching a non-thread-safe helper "for performance" makes one object shared across request threads.

**Base.** `Pages.serve` makes a `new Renderer()` for every request on an eight-thread pool.

**The change** keeps one `Renderer` in a field and reuses it.

**What deixon says.** The proposal on `t6.Renderer.length` exists **before and after**. The review flags a
structural proposal on the renderer state as touched ("1 of 2 proposal(s) on the head tree involve a touched
symbol", "in its functions"), but the race is on both sides, and `confirm_on_both` classes it **existing**. Both
sides are confirmed, with the same confirmation id.

**Why.** deixon's facts pair execution contexts by class, not by object. It cannot tell "a new `Renderer` per
request" from "one shared `Renderer`". It reports the race both times, and every cross-context confirmation lists the
condition "act on one shared object: the facts pair contexts by class, not by instance". Here that condition is
false before the change and true after it.

**Lesson.** When a change turns a per-call object into a shared one, an `existing` class does not mean "nothing
changed". Read the confirmation's condition against the code.

## Structural scenarios

These break a relationship that existing code relies on. They are checked with Alloy, through
`generate_alloy_skeleton` and `alloy_check`. An Alloy counterexample is a model-level finding until
`confirm_alloy_instance` confirms it against the source as a structural defect. The Java walkthrough's
journeys 5 (a moved seat left in its old section) and 7 (a tier made its own parent) are two more of this kind.

Each structural scenario starts with **an Alloy model of the class already in the repository**. The agent wrote it
when the class was first modelled, and it holds on the base code. The scenarios show what review does with that model
when a change adds a new path, and what happens once the agent adds the path to it.

### S1. A new import path bypasses the method that keeps the total

**The pattern.** A new bulk or import path writes the data directly, skipping the method that maintained a derived
value. Rails' `counter_cache` drifts this way when `update_all` or raw SQL skip callbacks.

**Base.** `Order.addItem` adds the item and adds its price to `total`, under the order's monitor. The model
`OrderStruct.als` says the total equals the items (each priced 1), and holds.

**The change** adds `OrderImport.load`, which does `order.items.addAll(items)`.

**Review.** It flags `s1.Order.items` as "writes its state", touched by `s1.OrderImport.load`. The reason is a **race**:
the new path writes `items` without the order's lock. The structural break is not what it saw. It also lists
**"unmodelled: s1.OrderImport.load"**, and `stale_models` names `OrderStruct.als` with the new path: the model does
not contain it. The existing model is re-checked and stays **clean** on both sides, because it does not contain the
new path.

**Your part.** Add the new path to the model as `Op_importItem`, with `@code s1.OrderImport.load` cited by the trace.
`alloy_check` reports **violated**, `Holds`:

```text
State$0: items = {}; total = {0}
State$1: items = {Item$2}; total = {0}
State$2: items = {Item$1, Item$2}; total = {1}
State$3: items = {Item$0, Item$1, Item$2}; total = {1}
```

The review, run again with the updated model, lists `breaks: Holds` (clean before, violated after). The model's diff
is "changed pred step, new pred Op_importItem".

### S2. A rotation job deletes a key that live tokens still reference

**The pattern.** In the Azure AD incident (Mar 2021), automated key rotation removed a key that was still referenced,
and token validation failed across services. A delete path was added without checking who refers to the thing it
deletes.

**Base.** `KeyStore.add` and `Tokens.issue` (a token signed with a live key). The model `KeyStruct.als` says every
token's key is in the store, and holds.

**The change** adds `KeyRotation.run`, which removes the oldest key.

**Review.** It reports "0 of 0 proposal(s) on the head tree involve a touched symbol": no race flag. There is none
to raise — `run` holds `synchronized (store)` while the store's methods hold the store's own monitor, and at runtime
both are the same object's monitor. The facts record that lock under both names (`monitor:store` and
`monitor:s2.KeyStore`), so the two sides compare as holding a lock in common. The cues are "unmodelled:
s2.KeyRotation.run" and `stale_models`, which names `KeyStruct.als` with the new path. The existing model stays
clean.

**With `Op_rotate` added:** violated. The last state has `keys = {}` while
`uses = {Token$0->Key$0, Token$1->Key$0}`: both tokens refer to a deleted key. The review lists `breaks: Holds`.

### S3. A rename updates the user but not the by-name index

**The pattern.** A second index is maintained by the original write path and missed by a new one. Park et al. (MSR
2012) found that later "supplementary" patches mostly repair places a first fix forgot.

**Base.** `Users.register` puts both `nameOf` and the `byName` index that `login` reads. The model `UsersStruct.als`
says `byName` is the inverse of `nameOf`.

**The change** adds `rename`, which updates `nameOf` only.

**Review.** It reports "1 of 1 proposal(s) on the head tree involve a touched symbol": a structural proposal on
`s3.Users.byName` and `s3.Users.nameOf`, flagged "writes its state", touched by `rename`. Everything is under the
monitor, so there is no race — the structural track points at the relationship instead. The review also lists
**"unmodelled: s3.Users.rename"** and `stale_models` (`UsersStruct.als` with the new path); the existing model stays
clean.

**With `Op_rename` added:** violated:

```text
State$1: nameOf = {User$0->Name$1}; byName = {Name$1->User$0}
State$2: nameOf = {User$0->Name$0}; byName = {Name$1->User$0}
```

`login` still finds the user under the old name. The review lists `breaks: Holds`.

### S4. A new order state falls into a switch's `default` branch

**The pattern.** A value added to an enum, where some `switch` elsewhere has a `default` branch written for the old
values. Java 21's exhaustive `switch` exists for this reason.

**Base.** `Status { OPEN, PAID }`. `Fulfillment.process` ships every order that is not `OPEN` (`default: ship`). The
model `OrderFlow.als` says an order ships only when it is paid, and holds.

**The change** adds `REFUNDED` and `Orders.refund`.

**Review.** It reports "0 of 1 proposal(s) on the head tree involve a touched symbol": one proposal exists, but the
change does not touch it. The cues are **"unmodelled: s4.Orders.refund"** (and the enum's initialiser) and
`stale_models` (`OrderFlow.als` with the new path). `Fulfillment` is not in the diff at all.

**With `Op_refund` added:** violated. The order goes `Open`, `Paid`, `Refunded`, then into `shipped`: a refunded
order ships. The review lists `breaks: Holds`.

### S5. A new revoke path does not invalidate the permission cache

**The pattern.** A cache is maintained on the write paths that existed when it was added, and a later path forgets it.
Facebook's 2010 outage is the cache-and-source pair seen from the repair side.

**Base.** `Perms.grant` updates the grants and the cache that `authorize` reads. The model `PermsStruct.als` says the
cache equals the grants.

**The change** adds `revoke`, which removes the grant only.

**Review.** It reports "1 of 1 proposal(s) on the head tree involve a touched symbol": a structural proposal on
`s5.Perms.cached` and `s5.Perms.granted`, flagged "writes its state", touched by `revoke`. The review also lists
**"unmodelled: s5.Perms.revoke"** and `stale_models` (`PermsStruct.als` with the new path); the existing model stays
clean.

**With `Op_revoke` added:** violated. The last state has `granted = {}` and `cached = {User$0->Perm$0}`, so a revoked
permission is still allowed. The review lists `breaks: Holds`.

### What the structural scenarios show

- **A model you already have does not protect you by itself.** It describes the code paths it was written for. A new
  path is not in it, so the review's re-check stays clean.
- **The cues are "unmodelled" and `stale_models`.** A new function that writes state your model is about appears in
  "unmodelled": `OrderImport.load`, `KeyRotation.run`, `Users.rename`, `Orders.refund`, `Perms.revoke`. `stale_models`
  goes one further and names the model the new path leaves incomplete. Add the path to the model as an operation,
  cite it in the trace's `@code`, and run `alloy_check`. The review then says whether the change breaks the model's
  assertion.
- **When the new path also races** (S1), the review flags it as a touched proposal. That is a temporal flag that
  happens to point at the right code. When both sides hold the same lock (S2), there is no race and no flag — which
  is correct.
- **The structural track proposes the relationship.** S3 and S5 are flagged through structural proposals on the state
  the change writes, not through races. Writing the model, and adding the new path to it, is still your part — as is
  noticing that a new caller breaks an existing method's stated precondition (the walkthrough's journey 7).

## Mechanisms this guide does not cover

The research found these mechanisms. deixon's static, per-process models do not address them today:
- **Retry storms and metastable failures** (Bronson et al., HotOS 2021; Huang et al., OSDI 2022). The cause is the
  aggregate behaviour of many clients, not an interleaving in one process.
- **Resource limits crossed by scale**, such as the per-peer thread count in AWS Kinesis (Nov 2020). These involve
  counts and operating-system limits, not code paths.
- **Mixed versions during a rolling upgrade** (Zhang et al., SOSP 2021). Two versions of the code meet through
  persistent data or messages.
- **Data- or configuration-triggered failures**, such as the Cloudflare and Google Cloud incidents. The new state
  arrives as data, and the code path was already there.
- **Network partitions and failover windows**, such as GitHub's split brain (Oct 2018).

Timeouts and asynchronous code are partly covered. A model can include a timeout's alternative path, and Python's
asyncio event loops have their own switch rules (`model-slice.md`, "One event loop"). Java's `CompletableFuture`
callback threading is modelled only as far as the extractor resolves it.

## Behaviors these scenarios pin

Each scenario above pins a behavior the review relies on:
1. **Atomicity under locks** (T2). The pattern track proposes a slice when a change splits a read and a dependent
   write of the same field into two critical sections (`split-critical-section`).
2. **Lock-order cycles in Java** (T3). The pattern track proposes a slice when a change adds an acquisition that
   orders two locks against an existing opposite order (`lock-order-cycle`).
3. **Stale models** (S1–S5). When a new function writes state that a model's `@code` cites but the model does not
   name the function, the review's `stale_models` names the model and the new path — for all five, including S5,
   whose `revoke` writes through `granted.getOrDefault(…).remove(…)`.
4. **Lock identity for `synchronized (x)`** (S2). The facts record the monitor under the variable's name and its
   type, so a `synchronized (store)` block and the store's own `synchronized` methods compare as the same lock, and
   no false race is proposed.

## How to work a change, in short

1. **Run `review_diff`, and let the lazy check take the touched proposals.** Refine each skeleton into a property and
   run `confirm_on_both`. Read the class, and read the conditions under `depends_on`.
2. **Read "unmodelled".** For each changed or new function listed there, ask two questions:
   - Does it change locking or lock order? Then refine the pattern skeleton the lazy check wrote (T2, T3).
   - Does it write state an Alloy model is about? Then add it to the model (S1–S5). The review's `stale_models` names
     these for you.
3. **When a change adds a thread, a pool or a scheduled task,** expect proposals "new with this change", and check
   them (T1, T4, T5).
4. **When a class says existing, but the change shares an object that was not shared before,** read the confirmation's
   "one shared object" condition against the code (T6).
5. **Run the control** before you report a confirmation: the spec with the race removed must hold
   (`review-diff.md`).

## Sources

Studies:
- Yin et al., "How Do Fixes Become Bugs?", ESEC/FSE 2011: https://www.eecg.utoronto.ca/~yuan/papers/incorrect_fix_abstract.html
- Lu et al., "Learning from Mistakes", ASPLOS 2008: https://www.cs.columbia.edu/~junfeng/08fa-e6998/sched/readings/concurrency-bugs.pdf
- Qin et al., Rust memory and thread safety, PLDI 2020: https://songlh.github.io/paper/rust-study.pdf
- Leesatapornwongsa et al., TaxDC, ASPLOS 2016
- Sun et al., Sieve, OSDI 2022: https://www.usenix.org/conference/osdi22/presentation/sun
- Yang et al., data constraints in web applications, ICSE 2020: https://par.nsf.gov/biblio/10162185
- Bailis et al., "Feral Concurrency Control", SIGMOD 2015: https://amplab.cs.berkeley.edu/wp-content/uploads/2015/06/feral-sigmod2015.pdf
- Park et al., supplementary bug fixes, MSR 2012 / EMSE 2016
- Bronson et al., HotOS 2021, and Huang et al., OSDI 2022, metastable failures: https://www.usenix.org/conference/osdi22/presentation/huang-lexiang
- Zhang et al., upgrade failures, SOSP 2021: https://www.cs.purdue.edu/homes/yonglezh/pub/upgrade-sosp21.pdf

Incidents:
- Cloudflare, 18 Nov 2025: https://blog.cloudflare.com/18-november-2025-outage/
- Azure AD key rotation, Mar 2021: https://s3.documentcloud.org/documents/20515443/authentication-errors-across-multiple-microsoft-services-tracking-id-ln01-p8z.pdf
- Linux zswap revert: https://lkml.iu.edu/hypermail/linux/kernel/2501.0/06216.html
- AWS DynamoDB DNS, Oct 2025: https://aws.amazon.com/message/101925/
- AWS Kinesis, Nov 2020: https://aws.amazon.com/message/11201/
- Facebook, Sep 2010: https://engineering.fb.com/2010/09/23/uncategorized/more-details-on-today-s-outage/
- GitHub, Oct 2018: https://github.blog/2018-10-30-oct21-post-incident-analysis/

A few figures above come from abstracts or summaries, not the full papers:
- Yin et al.'s percentages;
- TaxDC's shares;
- Park et al.'s supplementary-fix rates.
