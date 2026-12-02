# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Guide: a Java own slice under a failure model (a ticket lock and its server)

*Level L2 · Audience: from-code users · Time: 45 min · Prereqs: [java-first-user-walkthrough.md](java-first-user-walkthrough.md) · Next: [change-at-a-distance-scenarios.md](change-at-a-distance-scenarios.md)*

This Java walk-through builds on the [first-user walkthrough](java-first-user-walkthrough.md). It
adds three things:
- a slice the proposer cannot see, recorded as an **own slice**;
- the **temporal questions** (F4 progress, F5 failure model) shaping the skeleton;
- **external state:** the ticket server's tickets.

Every command below ran against the tree printed in §1; outputs are quoted verbatim.

## 1. The tree

A lock on the office printer: each client takes a numbered ticket from the ticket server and waits
until its ticket is the lowest outstanding one. The server is a separate deployment — only the
client is in the tree:

`pom.xml` (a minimal Java module), and `src/main/java/lease/TicketLock.java`:

```java
package lease;

/**
 * A lock on the office printer: each client takes a numbered ticket from the ticket server and waits
 * until its ticket is the lowest outstanding one. The server is a separate deployment; only this
 * client is in the tree.
 */
public class TicketLock {
    private final TicketServer server;
    private boolean held = false;

    public TicketLock(TicketServer server) {
        this.server = server;
    }

    /** Take a ticket and wait until it is the lowest outstanding one. */
    public void acquire(String owner) throws InterruptedException {
        int ticket = server.take(owner);
        while (server.lowest() != ticket) {
            Thread.sleep(50);
        }
        held = true;
    }

    public void release(String owner) {
        server.free(owner);
        held = false;
    }

    public boolean isHeld() {
        return held;
    }
}
```

`TicketServer` is deliberately absent: the lock's real state lives in a system the analysis never
sees, the way a ZooKeeper-backed lock's state lives outside the client tree.

## 2. Propose, screen, and add your own slice

`propose_slices` gives 1 scored proposal (`sl-10073439fe`, on `lease.TicketLock.held`) and 1
structural one (`sl-55218a41cd`, on `held` and `server`). The race facts see the client's belief
flag; the ticket ownership it mirrors is on the server, out of reach.

So screen both proposals, then record the lock as an own slice. An own slice displaces scored
proposals, so `choose_slices` refuses until the scored top rank is chosen or skipped — skip both
with reasons, since the own slice models them with the server state:

```text
own = [{description: "TicketLock: mutual exclusion and acquire progress across a ticket-server partition",
        functions: [lease.TicketLock.acquire, lease.TicketLock.release],
        property: "mutual exclusion",
        reason: "the lock state lives in the ticket server, outside this tree; the race facts only see the local held flag"}]
```

The screen verdicts, with reasons: the race on `held` is "a real race on the flag, but the flag
only mirrors the server"; the structural slice is "lock-shaped state; the protocol is modelled as
an own slice instead". The recorded slice id is `own-6b54130bb0`.

## 3. Answer the temporal questions

`temporal_questions(root)` lists F4 (operations that should return) and F5 (failures to survive):

- F4 asks about `lease.TicketLock.acquire` — "a call that waits for, or ends, work" — with best
  guess "yes (the library's own threads, loop and timers serve it)".
- F5 lists every failure kind (`worker_kill`, `conn_drop`, `partition`, `peer_restart`,
  `process_restart`, `hostile_peer`, `sigterm`), each with best guess "no: nothing in the code
  suggests it".

Answer through `answer_question`, which asks a person, or place `<root>/.deixon/answers.yaml`
before the run and call `begin_run` first — a file placed
mid-run never counts. This run's file:

```yaml
decided_by: {client: ticket-lock-guide, by: maintainer, at: "2026-11-25"}
progress:
  lease.TicketLock.acquire: "yes"
failure:
  partition: "yes"
```

A partition here is the server losing a live ticket: the holder keeps believing it holds the lock.

## 4. Generate the skeleton

`generate_skeleton(root, "lease", slice="own-6b54130bb0", module="TicketLockSession", write=True)`.

It declares `held` with its `@code` tag, plus a placeholder per function. The answers shape it:

- F4 on `Acquire`: "callers expect acquire to return (answered by ticket-lock-guide): under weak
  fairness in Fairness, with a candidate property there";
- F5's `PeerSilent` placeholder: "a peer goes silent with no TCP error (a partition or a stalled
  peer)";
- a `Fairness` definition with weak fairness on `Acquire` and the commented candidates
  `AcquireReturns` and `AcquireNotStuck`.

The spec goes to `<root>/.deixon/`, beside the module's `pom.xml`.

## 5. Refine

- **Variables:**
  - `held` keeps its generated `@code` tag, per client;
  - the server's tickets are `@external`, naming the client calls that change them
    (`lease.TicketLock.acquire`, `lease.TicketLock.release`) — name the calls in this tree, never
    the server's own methods, which the index cannot resolve;
  - each client's drawn number is `@code lease.TicketLock.acquire.ticket`;
  - the next ticket number and the drop count are `@ghost`; `pc` gains a server role `s` so the
    failure step parses.
- **Client steps:** `Take` (draw a ticket), `Check` (lowest ticket holds), `Release`.
- **The failure:** `Drop` removes the current holder's ticket on the server and leaves `held`
  alone. It is bounded by `MaxDrops` and never fair. It replaces the generated `PeerSilent`: this
  partition's effect is a lost ticket, not a silent peer.
- **Fairness deleted:** the skeleton's own note says to keep weak fairness only on steps the
  library's own threads take, and a caller is not fair — these steps are all caller-driven, so the
  `Fairness` conjunct and its candidates go.
- **Properties:** `MutualExclusion` (an invariant: at most one client believes it holds the lock).
- **One cfg per question:** main (`MaxDrops = 1`), `_control` (`MaxDrops = 0`, `@control`: the
  partition never drops).

## 6. The verdicts

| cfg | verdict |
|---|---|
| main (`MaxDrops = 1`) | **violated**, `MutualExclusion`, in 6 states: c1 takes ticket 0 and holds; c2 takes ticket 1; the partition drops 0; c2 checks, is lowest, holds — with c1's belief still set |
| `_control` (`MaxDrops = 0`) | **clean.** Each property is shown able to fail (`MutualExclusion` by dropping `Check`'s guard); the drop action is dead, as the control intends |

## 7. What it means

- **The violation is a protocol shape, not a code bug.** If the server can lose a live ticket, two
  clients believe they hold the lock. Whether it can is a question about the server's expiry
  policy, for the person — work under the lock needs fencing (a token checked by the resource) or
  a re-check before acting.
- **Still model-level, by construction.** `confirm_counterexample` gives **uncertain** on the main
  cfg, for reasons that name the boundary honestly:
  - "environment step Drop: its action names no project function (another system acting, or a
    failure); it is not compared to the code";
  - the `Take` steps write external state their code region cannot show ("makes 2 call(s) with no
    known target");
  - it depends on the caller-context assumption: "this needs two user threads, or processes,
    acting on one object (the sharing assumption)".
- **Name pc labels after the action each thread runs next.** A first version parked holders at
  `held`, which names no located action; renaming it `release` placed them and removed one
  uncertain reason.
